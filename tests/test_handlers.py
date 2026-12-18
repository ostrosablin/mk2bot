from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from unittest.mock import AsyncMock

import pytest
from aiogram import Router
from aiogram.types import CallbackQuery, Chat, Dice as TelegramDice, Message, User
from mk2lib.const import GameState
from mk2lib.dice import Dice
from mk2lib.mk2deck import ALL_CARDS

from mk2bot.handlers import create_router
from mk2bot.i18n import Localizer
from mk2bot.keyboards import Action, GameCallback
from mk2bot.models import PlayerIdentity
from mk2bot.panels import PanelManager
from mk2bot.repository import save_game
from mk2bot.screens import PanelRenderer
from mk2bot.service import GameService
from mk2bot.telegram_dice import TelegramDiceRoller


def outgoing_message(message_id: int, text: str = "") -> Message:
    return Message(
        message_id=message_id,
        chat=Chat(id=-100, type="group"),
        date=datetime.now(),
        text=text,
    )


def native_dice(message_id: int, value: int) -> Message:
    return outgoing_message(message_id).model_copy(
        update={"dice": TelegramDice(emoji="🎲", value=value)}
    )


@pytest.mark.asyncio
async def test_roll_callback_uses_native_dice_and_replaces_panel_after_events(
    service: GameService, alice: PlayerIdentity, bob: PlayerIdentity
) -> None:
    created = await service.create_lobby(-100, alice)
    assert created.game_id is not None
    game_id = created.game_id
    joined = await service.join(-100, bob, game_id, created.revision)
    toggled = await service.toggle_setting(
        -100, alice, game_id, joined.revision, "random"
    )
    started = await service.start(-100, alice, game_id, toggled.revision)
    revision = started.revision
    for identity in (alice, bob, alice, bob, alice, bob):
        skipped = await service.build(-100, identity, game_id, revision, None)
        assert skipped.ok
        revision = skipped.revision

    bot = AsyncMock()
    bot.send_dice.side_effect = [native_dice(100, 6), native_dice(101, 5)]
    bot.delete_message.return_value = True
    next_message_id = 1

    async def send_message(chat_id: int, text: str, **kwargs: object) -> Message:
        nonlocal next_message_id
        result = outgoing_message(next_message_id, text)
        next_message_id += 1
        return result

    bot.send_message.side_effect = send_message
    localizer = Localizer()
    renderer = PanelRenderer(localizer, "https://example.com")
    panels = PanelManager(bot, service, renderer, localizer)
    roller = TelegramDiceRoller(bot, cleanup_delay=60)
    router = create_router(service, panels, localizer, roller)
    handler = router.callback_query.handlers[0].callback

    query = AsyncMock(spec=CallbackQuery)
    query.message = outgoing_message(77)
    query.from_user = User(id=1, is_bot=False, first_name="Alice")
    query.answer = AsyncMock()
    callback_data = GameCallback(
        action=Action.ROLL2.value, game_id=game_id, revision=revision
    )
    try:
        await handler(query, callback_data)
    finally:
        await roller.close()

    snapshot = await service.snapshot(game_id)
    assert snapshot and snapshot.game.dice
    assert snapshot.game.dice.dice == 6
    assert snapshot.game.dice.dice2 == 5
    assert snapshot.game.dice.sum == 11
    assert bot.send_dice.await_count == 2
    query.answer.assert_awaited_once()
    bot.edit_message_text.assert_not_called()
    bot.delete_message.assert_awaited_with(-100, 77)
    assert snapshot.panel.message_id is not None
    assert snapshot.panel.message_id != 77


@pytest.mark.asyncio
async def test_start_and_status_replace_active_panel(
    service: GameService, alice: PlayerIdentity
) -> None:
    created = await service.create_lobby(-100, alice)
    assert created.ok and created.game_id is not None
    router, panels, _ = private_router(service)
    handler = next(
        item for item in router.message.handlers if item.callback.__name__ == "start"
    ).callback
    message = AsyncMock(spec=Message)
    message.chat = Chat(id=-100, type="group")
    message.answer = AsyncMock()

    await handler(message)
    await handler(message)

    assert panels.publish_and_deliver.await_count == 2
    for call in panels.publish_and_deliver.await_args_list:
        assert call.args[0].game_id == created.game_id
        assert call.kwargs["replace"] is True
    message.answer.assert_not_called()


@pytest.mark.asyncio
async def test_refresh_callback_replaces_active_panel(
    service: GameService, alice: PlayerIdentity
) -> None:
    created = await service.create_lobby(-100, alice)
    assert created.ok and created.game_id is not None
    router, panels, _ = private_router(service)
    handler = router.callback_query.handlers[0].callback
    query = AsyncMock(spec=CallbackQuery)
    query.message = outgoing_message(78)
    query.from_user = User(id=alice.user_id, is_bot=False, first_name="Alice")
    query.answer = AsyncMock()

    await handler(
        query,
        GameCallback(
            action=Action.REFRESH.value,
            game_id=created.game_id,
            revision=created.revision,
        ),
    )

    call = panels.publish_and_deliver.await_args
    assert call is not None
    assert call.args[0].game_id == created.game_id
    assert call.args[1] == 78
    assert call.kwargs["replace"] is True
    query.answer.assert_awaited_once()


def private_message(message_id: int = 1) -> Message:
    return outgoing_message(message_id).model_copy(
        update={"chat": Chat(id=42, type="private")}
    )


def private_router(service: GameService) -> tuple[Router, AsyncMock, AsyncMock]:
    localizer = Localizer()
    renderer = PanelRenderer(localizer, "https://example.com/rules")
    panels = AsyncMock()
    panels.renderer = renderer
    roller = AsyncMock()
    router = create_router(service, panels, localizer, roller)
    return router, panels, roller


@pytest.mark.asyncio
async def test_private_start_shows_only_welcome_language_and_rules(
    service: GameService,
) -> None:
    router, panels, _ = private_router(service)
    handler = next(
        item for item in router.message.handlers if item.callback.__name__ == "start"
    ).callback
    message = AsyncMock(spec=Message)
    message.chat = Chat(id=42, type="private")
    message.answer = AsyncMock()

    await handler(message)

    call = message.answer.await_args
    assert call is not None
    kwargs = call.kwargs
    assert "add me to a group" in call.args[0]
    markup = kwargs["reply_markup"]
    callback_actions = [
        GameCallback.unpack(button.callback_data).action
        for row in markup.inline_keyboard
        for button in row
        if button.callback_data
    ]
    assert callback_actions == [Action.LANGUAGE.value]
    urls = [
        button.url
        for row in markup.inline_keyboard
        for button in row
        if button.url
    ]
    assert urls == ["https://example.com/rules"]
    assert await service.active_snapshot(42) is None
    russian = panels.renderer.private_welcome("ru")
    assert "добавьте меня в группу" in russian.text
    assert "Create lobby" not in russian.text


@pytest.mark.asyncio
async def test_private_game_callback_is_rejected_without_creating_lobby(
    service: GameService,
) -> None:
    router, panels, roller = private_router(service)
    handler = router.callback_query.handlers[0].callback
    query = AsyncMock(spec=CallbackQuery)
    query.message = private_message(10)
    query.from_user = User(id=1, is_bot=False, first_name="Alice")
    query.answer = AsyncMock()

    await handler(
        query,
        GameCallback(action=Action.CREATE.value),
    )

    query.answer.assert_awaited_once()
    answer = query.answer.await_args
    assert answer is not None
    assert "group chats only" in answer.args[0]
    assert answer.kwargs["show_alert"]
    assert await service.active_snapshot(42) is None
    roller.roll.assert_not_called()
    panels.publish_and_deliver.assert_awaited_once()


@pytest.mark.asyncio
async def test_private_language_change_returns_to_welcome(
    service: GameService, alice: PlayerIdentity
) -> None:
    legacy_lobby = await service.create_lobby(42, alice)
    assert legacy_lobby.ok and legacy_lobby.game_id is not None
    router, panels, _ = private_router(service)
    handler = router.callback_query.handlers[0].callback
    query = AsyncMock(spec=CallbackQuery)
    message = AsyncMock(spec=Message)
    message.chat = Chat(id=42, type="private")
    message.message_id = 11
    message.answer = AsyncMock()
    message.delete = AsyncMock()
    query.message = message
    query.from_user = User(id=1, is_bot=False, first_name="Alice")
    query.answer = AsyncMock()

    await handler(
        query,
        GameCallback(
            action=Action.SET_LANGUAGE.value,
            game_id=legacy_lobby.game_id,
            revision=legacy_lobby.revision,
            value="ru",
        ),
    )

    answer = message.answer.await_args
    assert answer is not None
    assert "добавьте меня в группу" in answer.args[0]
    message.delete.assert_awaited_once()
    query.answer.assert_awaited_once()
    panels.publish_and_deliver.assert_not_called()


@pytest.mark.asyncio
async def test_rules_links_are_localized_everywhere(service: GameService) -> None:
    from mk2bot.config import Settings

    settings = Settings(token="test")
    links = {"en": settings.rules_url_en, "ru": settings.rules_url_ru}
    assert links["en"] == "https://fgbradleys.com/wp-content/uploads/Machi-Koro-2-Rulebook.pdf"
    assert links["ru"] == "https://hobbygames.ru/download/rules/machi-koro-2-rules.pdf"
    localizer = Localizer()
    renderer = PanelRenderer(localizer, links)
    panels = AsyncMock()
    panels.renderer = renderer
    router = create_router(service, panels, localizer, AsyncMock())

    for locale, expected_url in links.items():
        for rendered in (renderer.main(locale), renderer.private_welcome(locale)):
            assert any(
                button.url == expected_url
                for row in rendered.reply_markup.inline_keyboard
                for button in row
            )
        await service.set_chat_language(-100, locale)
        handler = next(
            item
            for item in router.message.handlers
            if item.callback.__name__ == "help_command"
        ).callback
        message = AsyncMock(spec=Message)
        message.chat = Chat(id=-100, type="group")
        message.answer = AsyncMock()
        await handler(message)
        call = message.answer.await_args
        assert call is not None
        markup = call.kwargs["reply_markup"]
        assert markup.inline_keyboard[0][0].url == expected_url


@pytest.mark.asyncio
async def test_details_mode_callback_is_dispatched_and_persisted(
    service: GameService, alice: PlayerIdentity, bob: PlayerIdentity
) -> None:
    created = await service.create_lobby(-100, alice)
    assert created.ok and created.game_id is not None
    joined = await service.join(-100, bob, created.game_id, created.revision)
    assert joined.ok
    started = await service.start(-100, alice, created.game_id, joined.revision)
    assert started.ok
    localizer = Localizer()
    panels = AsyncMock()
    panels.renderer = PanelRenderer(localizer, "https://example.com/rules")
    router = create_router(service, panels, localizer, AsyncMock())
    handler = router.callback_query.handlers[0].callback
    query = AsyncMock(spec=CallbackQuery)
    query.message = outgoing_message(80)
    query.from_user = User(id=alice.user_id, is_bot=False, first_name="Alice")
    query.answer = AsyncMock()

    await handler(
        query,
        GameCallback(
            action=Action.DETAILS_MODE.value,
            game_id=created.game_id,
            revision=started.revision,
        ),
    )

    snapshot = await service.snapshot(created.game_id)
    assert snapshot is not None
    assert snapshot.panel.view.details_mode
    query.answer.assert_awaited_once()
    panels.publish_and_deliver.assert_awaited_once()


@pytest.mark.asyncio
async def test_exchange_callbacks_choose_taken_card_before_given_card(
    service: GameService, alice: PlayerIdentity, bob: PlayerIdentity
) -> None:
    created = await service.create_lobby(-100, alice)
    assert created.ok and created.game_id is not None
    game_id = created.game_id
    joined = await service.join(-100, bob, game_id, created.revision)
    assert joined.ok
    toggled = await service.toggle_setting(
        -100, alice, game_id, joined.revision, "random"
    )
    assert toggled.ok
    started = await service.start(-100, alice, game_id, toggled.revision)
    assert started.ok
    snapshot = await service.snapshot(game_id)
    assert snapshot is not None
    game = snapshot.game
    current = game.players[game.current_player]
    opponent = game.players[(game.current_player + 1) % len(game.players)]
    current.initial_build_turns = 0
    current.exchange_establishments = 1
    current.add_card(replace(ALL_CARDS["cafe"], quantity=1))
    opponent.add_card(replace(ALL_CARDS["mine"], quantity=1))
    game.dice = Dice(3, None)
    game.state = GameState.ON_ESTABLISHMENT_EXCHANGE
    snapshot.record.engine_data = game.serialize()
    async with service.database.transaction() as connection:
        await save_game(connection, snapshot.record)

    localizer = Localizer()
    panels = AsyncMock()
    panels.renderer = PanelRenderer(localizer, "https://example.com/rules")
    router = create_router(service, panels, localizer, AsyncMock())
    handler = router.callback_query.handlers[0].callback
    query = AsyncMock(spec=CallbackQuery)
    query.message = outgoing_message(81)
    query.from_user = User(id=alice.user_id, is_bot=False, first_name="Alice")
    query.answer = AsyncMock()

    async def press(action: Action, value: str) -> None:
        await handler(
            query,
            GameCallback(
                action=action.value,
                game_id=game_id,
                revision=started.revision,
                value=value,
            ),
        )

    await press(Action.EXCHANGE_OPPONENT, str(opponent.player_id))
    await press(Action.EXCHANGE_TAKEN, "mine")
    selected = await service.snapshot(created.game_id)
    assert selected is not None
    assert selected.panel.view.exchange_taken == "mine"
    assert selected.game.players[0].has_card("cafe")

    await press(Action.EXCHANGE_GIVEN, "cafe")
    exchanged = await service.snapshot(created.game_id)
    assert exchanged is not None
    assert exchanged.game.players[0].has_card("mine")
    assert exchanged.game.players[1].has_card("cafe")
    assert exchanged.game.state == GameState.ON_BUILD
