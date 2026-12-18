from __future__ import annotations

import asyncio
from datetime import datetime
from unittest.mock import AsyncMock

import pytest
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import EditMessageText
from aiogram.types import Chat, Message

from mk2bot.i18n import Localizer
from mk2bot.keyboards import Action, GameCallback
from mk2bot.models import ActionOutcome, PlayerIdentity
from mk2bot.panels import PanelManager
from mk2bot.repository import get_panel, get_pending_outbox
from mk2bot.screens import PanelRenderer
from mk2bot.service import GameService


def make_bot() -> AsyncMock:
    bot = AsyncMock()
    next_id = 1

    async def send_message(chat_id: int, text: str, **kwargs: object) -> Message:
        nonlocal next_id
        message = Message(
            message_id=next_id,
            chat=Chat(id=chat_id, type="group"),
            date=datetime.now(),
            text=text,
        )
        next_id += 1
        return message

    async def edit_message_text(
        chat_id: int, message_id: int, text: str, **kwargs: object
    ) -> Message:
        return Message(
            message_id=message_id,
            chat=Chat(id=chat_id, type="group"),
            date=datetime.now(),
            text=text,
        )

    bot.send_message.side_effect = send_message
    bot.edit_message_text.side_effect = edit_message_text
    bot.delete_message.return_value = True
    return bot


def manager(bot: AsyncMock, service: GameService) -> PanelManager:
    localizer = Localizer()
    renderer = PanelRenderer(localizer, "https://example.com/rules")
    return PanelManager(bot, service, renderer, localizer)


@pytest.mark.asyncio
async def test_notice_replaces_panel_while_notice_free_update_edits(
    service: GameService, alice: PlayerIdentity, bob: PlayerIdentity
) -> None:
    bot = make_bot()
    panels = manager(bot, service)
    created = await service.create_lobby(-100, alice)
    assert created.game_id is not None
    await panels.publish_and_deliver(created, origin_message_id=40)

    bot.edit_message_text.assert_awaited_once()
    assert bot.edit_message_text.await_args is not None
    assert bot.edit_message_text.await_args.kwargs["message_id"] == 40
    bot.delete_message.assert_not_called()
    panel = await get_panel(service.database.connection, created.game_id)
    assert panel and panel.message_id == 40

    joined = await service.join(-100, bob, created.game_id, created.revision)
    await panels.publish_and_deliver(joined, origin_message_id=panel.message_id)
    sent_texts = [call.kwargs["text"] for call in bot.send_message.await_args_list]
    assert len(sent_texts) == 2
    assert "joined the game" in sent_texts[0]
    assert "Lobby" in sent_texts[1]
    bot.edit_message_text.assert_awaited_once()
    bot.delete_message.assert_awaited_once_with(-100, 40)
    panel = await get_panel(service.database.connection, created.game_id)
    assert panel and panel.message_id == 2
    assert panel.rendered_revision == panel.desired_revision


@pytest.mark.asyncio
async def test_navigation_without_public_events_edits_panel(
    service: GameService, alice: PlayerIdentity
) -> None:
    bot = make_bot()
    panels = manager(bot, service)
    created = await service.create_lobby(-100, alice)
    assert created.game_id is not None
    await panels.publish_and_deliver(created)
    bot.send_message.reset_mock()

    refreshed = await service.navigate(-100, alice, created.game_id, "players")
    assert refreshed.ok
    await panels.publish_and_deliver(refreshed, origin_message_id=1)

    bot.edit_message_text.assert_awaited_once()
    assert bot.edit_message_text.await_args is not None
    assert bot.edit_message_text.await_args.kwargs["message_id"] == 1
    bot.send_message.assert_not_called()
    bot.delete_message.assert_not_called()
    panel = await get_panel(service.database.connection, created.game_id)
    assert panel and panel.message_id == 1
    assert panel.rendered_revision == panel.desired_revision


@pytest.mark.asyncio
async def test_failed_action_only_returns_toast_without_replacement(
    service: GameService, alice: PlayerIdentity, bob: PlayerIdentity
) -> None:
    bot = make_bot()
    panels = manager(bot, service)
    created = await service.create_lobby(-100, alice)
    assert created.game_id is not None
    await panels.publish_and_deliver(created)
    calls_before = bot.method_calls.copy()
    duplicate = await service.join(-100, bob, created.game_id, created.revision + 1)
    assert not duplicate.ok

    await panels.publish_and_deliver(duplicate, origin_message_id=1)
    assert bot.method_calls == calls_before


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error_message",
    ["Bad Request: message to edit not found", "Bad Request: message is too old"],
)
async def test_background_recovery_can_edit_and_falls_back_to_send(
    service: GameService, alice: PlayerIdentity, error_message: str
) -> None:
    bot = make_bot()
    panels = manager(bot, service)
    created = await service.create_lobby(-100, alice)
    assert created.game_id is not None
    await panels.publish_and_deliver(created)
    bot.send_message.reset_mock()

    refreshed = await service.navigate(-100, alice, created.game_id, "players")
    assert refreshed.ok
    await panels.publish(created.game_id)
    bot.edit_message_text.assert_awaited_once()
    bot.send_message.assert_not_called()

    await service.navigate(-100, alice, created.game_id, "back")
    method = EditMessageText(chat_id=-100, message_id=1, text="old")
    bot.edit_message_text.side_effect = TelegramBadRequest(
        method=method, message=error_message
    )
    await panels.publish(created.game_id)
    bot.send_message.assert_awaited_once()
    bot.delete_message.assert_awaited_once_with(-100, 1)
    panel = await get_panel(service.database.connection, created.game_id)
    assert panel and panel.message_id == 2


@pytest.mark.asyncio
async def test_explicit_replacement_sends_new_and_deletes_old(
    service: GameService, alice: PlayerIdentity
) -> None:
    bot = make_bot()
    panels = manager(bot, service)
    created = await service.create_lobby(-100, alice)
    assert created.game_id is not None
    await panels.publish_and_deliver(created)
    bot.send_message.reset_mock()

    refreshed = await service.navigate(-100, alice, created.game_id, "players")
    assert refreshed.ok
    await panels.publish_and_deliver(refreshed, origin_message_id=1, replace=True)

    bot.edit_message_text.assert_not_called()
    bot.send_message.assert_awaited_once()
    bot.delete_message.assert_awaited_once_with(-100, 1)
    panel = await get_panel(service.database.connection, created.game_id)
    assert panel and panel.message_id == 2
    assert panel.rendered_revision == panel.desired_revision


@pytest.mark.asyncio
async def test_recovery_replaces_panel_after_pending_notice(
    service: GameService, alice: PlayerIdentity, bob: PlayerIdentity
) -> None:
    bot = make_bot()
    panels = manager(bot, service)
    created = await service.create_lobby(-100, alice)
    assert created.game_id is not None
    joined = await service.join(-100, bob, created.game_id, created.revision)
    assert joined.ok
    await panels.publish(created.game_id)
    bot.send_message.reset_mock()

    await panels.recover()

    bot.edit_message_text.assert_not_called()
    sent_texts = [call.kwargs["text"] for call in bot.send_message.await_args_list]
    assert len(sent_texts) == 2
    assert "joined the game" in sent_texts[0]
    assert "Lobby" in sent_texts[1]
    bot.delete_message.assert_awaited_once_with(-100, 1)
    panel = await get_panel(service.database.connection, created.game_id)
    assert panel and panel.message_id == 3


@pytest.mark.asyncio
async def test_lobby_cancel_shows_confirmation_then_results(
    service: GameService, alice: PlayerIdentity
) -> None:
    bot = make_bot()
    panels = manager(bot, service)
    created = await service.create_lobby(-100, alice)
    assert created.game_id is not None
    assert (
        await service.navigate(-100, alice, created.game_id, "confirm", "cancel")
    ).ok

    snapshot = await service.snapshot(created.game_id)
    assert snapshot
    confirmation = panels.renderer.render(snapshot)
    assert "Cancel this game?" in confirmation.text
    actions = [
        GameCallback.unpack(button.callback_data).action
        for row in confirmation.reply_markup.inline_keyboard
        for button in row
        if button.callback_data
    ]
    assert actions == [Action.CONFIRM_YES.value, Action.CONFIRM_NO.value]

    cancelled = await service.confirm(-100, alice, created.game_id, created.revision)
    assert cancelled.ok, cancelled.errors
    snapshot = await service.snapshot(created.game_id)
    assert snapshot
    results = panels.renderer.render(snapshot)
    assert "Final scores" in results.text
    assert any(
        "Create new lobby" in button.text
        for row in results.reply_markup.inline_keyboard
        for button in row
    )
    assert "Lobby ·" not in results.text


@pytest.mark.asyncio
async def test_outbox_claim_prevents_duplicates_across_panel_managers(
    service: GameService,
    alice: PlayerIdentity,
    bob: PlayerIdentity,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created = await service.create_lobby(-100, alice)
    assert created.ok and created.game_id is not None
    joined = await service.join(-100, bob, created.game_id, created.revision)
    assert joined.ok
    bot = make_bot()
    original = get_pending_outbox
    both_read = asyncio.Event()
    reads = 0

    async def synchronized_pending(connection, game_id=None):
        nonlocal reads
        result = await original(connection, game_id)
        if game_id == created.game_id:
            reads += 1
            if reads == 2:
                both_read.set()
            await asyncio.wait_for(both_read.wait(), timeout=1)
        return result

    monkeypatch.setattr("mk2bot.panels.get_pending_outbox", synchronized_pending)
    await asyncio.gather(
        manager(bot, service).deliver_outbox(created.game_id),
        manager(bot, service).deliver_outbox(created.game_id),
    )
    assert reads == 2
    sent_texts = [call.kwargs["text"] for call in bot.send_message.await_args_list]
    assert sum("joined the game" in text for text in sent_texts) == 1
    assert await original(service.database.connection, created.game_id) == []
