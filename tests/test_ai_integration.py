from __future__ import annotations

import asyncio
from datetime import datetime
from unittest.mock import AsyncMock

import pytest
from aiogram.types import CallbackQuery, Chat, Message, User
from mk2ai.actions import (
    BuildAction,
    ExchangeAction,
    GiveAction,
    RollAction,
)
from mk2ai.controller import RandomController
from mk2lib.const import GameState

from mk2bot.ai_queue import AITurnQueue
from mk2bot.bots import is_bot_id
from mk2bot.db import Database
from mk2bot.events import render_notice
from mk2bot.handlers import create_router
from mk2bot.i18n import Localizer
from mk2bot.keyboards import Action, GameCallback
from mk2bot.models import ActionOutcome, Lifecycle, PlayerIdentity
from mk2bot.panels import PanelManager
from mk2bot.repository import get_pending_outbox, save_game
from mk2bot.screens import PanelRenderer
from mk2bot.service import GameService, Snapshot


class FixedRandom:
    def d6(self) -> int:
        return 3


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

    bot.send_message.side_effect = send_message
    bot.delete_message.return_value = True
    return bot


def panel_manager(bot: AsyncMock, service: GameService) -> PanelManager:
    localizer = Localizer()
    return PanelManager(
        bot,
        service,
        PanelRenderer(localizer, "https://example.com/rules"),
        localizer,
    )


async def saved_singleplayer_ai_turn(
    database: Database, alice: PlayerIdentity
) -> tuple[GameService, int, int]:
    service = GameService(
        database, random_source=FixedRandom(), singleplayer_bots=4
    )
    created = await service.create_lobby(42, alice, single_player=True)
    assert created.ok and created.game_id is not None
    toggled = await service.toggle_setting(
        42, alice, created.game_id, created.revision, "random"
    )
    started = await service.start(42, alice, created.game_id, toggled.revision)
    human = await service.build(42, alice, created.game_id, started.revision, None)
    assert human.ok
    snapshot = await service.snapshot(created.game_id)
    assert snapshot is not None and snapshot.is_ai_turn
    return service, created.game_id, human.revision


async def perform_human_action(
    service: GameService,
    snapshot: Snapshot,
    action: object,
) -> None:
    chat_id = snapshot.record.chat_id
    game_id = snapshot.record.game_id
    revision = snapshot.record.revision
    identity = PlayerIdentity(1, "Alice")
    if isinstance(action, RollAction):
        outcome = await service.roll(
            chat_id, identity, game_id, revision, action.dual
        )
    elif isinstance(action, BuildAction):
        outcome = await service.build(
            chat_id, identity, game_id, revision, action.card_name
        )
    elif isinstance(action, ExchangeAction):
        if action.is_skip:
            outcome = await service.skip_exchange(
                chat_id, identity, game_id, revision
            )
        else:
            assert action.opponent_id is not None
            assert action.card_given is not None
            assert action.card_taken is not None
            selected = await service.navigate(
                chat_id,
                identity,
                game_id,
                "exchange_opponent",
                str(action.opponent_id),
            )
            assert selected.ok
            selected = await service.navigate(
                chat_id, identity, game_id, "exchange_taken", action.card_taken
            )
            assert selected.ok
            outcome = await service.exchange(
                chat_id, identity, game_id, revision, action.card_given
            )
    elif isinstance(action, GiveAction):
        outcome = await service.give(
            chat_id, identity, game_id, revision, action.card_name
        )
    else:
        raise TypeError(action)
    assert outcome.ok, outcome.errors


@pytest.mark.asyncio
async def test_ai_chain_is_saved_once_and_ai_panel_is_suppressed(
    database: Database, alice: PlayerIdentity
) -> None:
    service, game_id, human_revision = await saved_singleplayer_ai_turn(
        database, alice
    )
    service.singleplayer_bots = 0
    bot = make_bot()
    panels = panel_manager(bot, service)
    await panels.publish(game_id, force=True, replace=True)
    bot.send_message.assert_not_called()

    outcome = await service.advance_ai(game_id)
    assert outcome.ok
    snapshot = await service.snapshot(game_id)
    assert snapshot is not None
    assert not snapshot.is_ai_turn
    assert snapshot.record.revision == human_revision + 1
    assert snapshot.game.players[snapshot.game.current_player].player_id == 1
    bot_player = next(
        player for player in snapshot.game.players if is_bot_id(player.player_id)
    )
    assert len(bot_player.establishments) == 1

    pending = await get_pending_outbox(database.connection, game_id)
    notices = [notice for item in pending for notice in item.notices]
    built = [notice for notice in notices if notice.kind == "card_built"]
    assert built[-1].args["player_id"] == bot_player.player_id
    translator = Localizer().translator(snapshot.locale)
    rendered = [render_notice(notice, translator, snapshot.names) for notice in notices]
    assert any(bot_player.player_id == notice.args.get("player_id") for notice in built)
    assert not any(
        f"tg://user?id={bot_player.player_id}" in line for line in rendered
    )


@pytest.mark.asyncio
async def test_queue_recovers_saved_ai_turn_after_service_restart(
    database: Database, alice: PlayerIdentity
) -> None:
    _, game_id, _ = await saved_singleplayer_ai_turn(database, alice)
    recovered_service = GameService(
        database, random_source=FixedRandom(), singleplayer_bots=0
    )
    bot = make_bot()
    panels = panel_manager(bot, recovered_service)
    queue = AITurnQueue(recovered_service, panels)
    await queue.start()
    try:
        await asyncio.wait_for(queue.join(), timeout=10)
    finally:
        await queue.close()
    snapshot = await recovered_service.snapshot(game_id)
    assert snapshot is not None
    assert not snapshot.is_ai_turn
    assert snapshot.game.players[snapshot.game.current_player].player_id == 1
    panel_messages = [
        call.kwargs["text"]
        for call in bot.send_message.await_args_list
        if call.kwargs.get("reply_markup") is not None
    ]
    assert len(panel_messages) == 1
    assert "Market" in panel_messages[0]


@pytest.mark.asyncio
async def test_missing_ai_kicks_current_bot_and_keeps_human_game(
    database: Database, alice: PlayerIdentity, bob: PlayerIdentity
) -> None:
    service = GameService(database, group_bots=2)
    created = await service.create_lobby(-100, alice)
    assert created.ok and created.game_id is not None
    joined = await service.join(-100, bob, created.game_id, created.revision)
    added = await service.add_bot(
        -100, alice, created.game_id, joined.revision, "hard"
    )
    toggled = await service.toggle_setting(
        -100, alice, created.game_id, added.revision, "random"
    )
    started = await service.start(-100, alice, created.game_id, toggled.revision)
    assert started.ok
    snapshot = await service.snapshot(created.game_id)
    assert snapshot is not None
    bot_index = next(
        index
        for index, player in enumerate(snapshot.game.players)
        if is_bot_id(player.player_id)
    )
    bot_id = snapshot.game.players[bot_index].player_id
    snapshot.game.current_player = bot_index
    snapshot.game.state = GameState.ON_BUILD
    snapshot.game.players[bot_index].initial_build_turns = 0
    snapshot.record.engine_data = snapshot.game.serialize()
    async with database.transaction() as connection:
        await save_game(connection, snapshot.record)

    service.ai.available = False
    outcome = await service.advance_ai(created.game_id)
    assert outcome.ok
    restored = await service.snapshot(created.game_id)
    assert restored is not None
    assert restored.record.lifecycle == Lifecycle.ACTIVE
    assert bot_id not in restored.game.player_map
    assert not restored.is_ai_turn
    assert len(restored.game.players) == 2
    assert restored.game.owner_id == alice.user_id
    pending = await get_pending_outbox(database.connection, created.game_id)
    assert any(
        notice.kind == "player_left" and notice.args["player_id"] == bot_id
        for item in pending
        for notice in item.notices
    )


@pytest.mark.asyncio
async def test_last_human_leaving_cancels_game_with_bots(
    database: Database, alice: PlayerIdentity
) -> None:
    service = GameService(database, singleplayer_bots=4)
    created = await service.create_lobby(42, alice, single_player=True)
    assert created.ok and created.game_id is not None
    added = await service.add_bot(
        42, alice, created.game_id, created.revision, "easy"
    )
    started = await service.start(42, alice, created.game_id, added.revision)
    assert started.ok
    confirmed = await service.navigate(
        42, alice, created.game_id, "confirm", "leave"
    )
    assert confirmed.ok
    left = await service.confirm(42, alice, created.game_id, started.revision)
    assert left.ok
    snapshot = await service.snapshot(created.game_id)
    assert snapshot is not None
    assert snapshot.record.lifecycle == Lifecycle.CANCELLED
    assert not any(not is_bot_id(player.player_id) for player in snapshot.game.players)


@pytest.mark.asyncio
async def test_full_singleplayer_game_uses_service_and_ai_actions(
    database: Database, alice: PlayerIdentity
) -> None:
    service = GameService(
        database, random_source=FixedRandom(), singleplayer_bots=1
    )
    created = await service.create_lobby(42, alice, single_player=True)
    assert created.ok and created.game_id is not None
    started = await service.start(42, alice, created.game_id, created.revision)
    assert started.ok
    human = RandomController(seed=81)
    for _ in range(2000):
        snapshot = await service.snapshot(created.game_id)
        assert snapshot is not None
        if snapshot.game.state.is_game_ended:
            assert snapshot.record.lifecycle == Lifecycle.FINISHED
            assert any(player.is_winner() for player in snapshot.game.players)
            return
        if snapshot.is_ai_turn:
            outcome = await service.advance_ai(created.game_id)
            assert outcome.ok
        else:
            action = human.choose_action(snapshot.game)
            await perform_human_action(service, snapshot, action)
    raise AssertionError("Single-player integration game did not finish")


@pytest.mark.asyncio
async def test_private_handler_exposes_create_only_when_ai_is_enabled(
    database: Database, alice: PlayerIdentity
) -> None:
    service = GameService(database, singleplayer_bots=1)
    localizer = Localizer()
    panels = AsyncMock()
    panels.renderer = PanelRenderer(localizer, "https://example.com/rules")
    router = create_router(service, panels, localizer, AsyncMock())
    start_handler = next(
        item for item in router.message.handlers if item.callback.__name__ == "start"
    ).callback
    message = AsyncMock(spec=Message)
    message.chat = Chat(id=42, type="private")
    message.answer = AsyncMock()
    await start_handler(message)
    call = message.answer.await_args
    assert call is not None
    assert "computer opponents" in call.args[0]
    assert "add me to a group first and use 🚀 /start there" in call.args[0]
    assert "добавьте меня в группу" in panels.renderer.private_game("ru").text
    assert any(
        button.callback_data
        and GameCallback.unpack(button.callback_data).action == Action.CREATE.value
        for row in call.kwargs["reply_markup"].inline_keyboard
        for button in row
    )

    callback_handler = router.callback_query.handlers[0].callback
    query = AsyncMock(spec=CallbackQuery)
    query.message = Message(
        message_id=10,
        chat=Chat(id=42, type="private"),
        date=datetime.now(),
        text="menu",
    )
    query.from_user = User(id=1, is_bot=False, first_name="Alice")
    query.answer = AsyncMock()
    await callback_handler(query, GameCallback(action=Action.CREATE.value))
    active = await service.active_snapshot(42)
    assert active is not None
    assert len(active.game.players) == 2
    assert any(is_bot_id(player.player_id) for player in active.game.players)


@pytest.mark.asyncio
async def test_ai_worker_does_not_wait_for_telegram_delivery() -> None:
    service = AsyncMock()
    service.active_ai_game_ids.return_value = []
    second_processed = asyncio.Event()

    async def advance_ai(game_id: int) -> ActionOutcome:
        if game_id == 2:
            second_processed.set()
        return ActionOutcome(True, game_id, 2, True)

    service.advance_ai.side_effect = advance_ai
    panels = AsyncMock()
    delivery_started = asyncio.Event()
    release_delivery = asyncio.Event()

    async def publish_and_deliver(outcome: ActionOutcome) -> None:
        if outcome.game_id == 1:
            delivery_started.set()
            await release_delivery.wait()

    panels.publish_and_deliver.side_effect = publish_and_deliver
    queue = AITurnQueue(service, panels)
    await queue.start()
    try:
        queue.schedule(1)
        await asyncio.wait_for(delivery_started.wait(), timeout=1)
        queue.schedule(2)
        await asyncio.wait_for(second_processed.wait(), timeout=1)
        assert service.advance_ai.await_count == 2
        release_delivery.set()
        await asyncio.wait_for(queue.join(), timeout=1)
    finally:
        release_delivery.set()
        await queue.close()
