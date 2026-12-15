from __future__ import annotations

import pytest

from mk2bot.bots import (
    BotDifficulty,
    bot_difficulty,
    decode_bot_id,
    is_bot_id,
    make_bot_id,
)
from mk2bot.config import Settings
from mk2bot.db import Database
from mk2bot.i18n import Localizer
from mk2bot.keyboards import Action, GameCallback
from mk2bot.models import PlayerIdentity, Screen
from mk2bot.screens import PanelRenderer
from mk2bot.service import GameService


def test_bot_id_encoding_reserves_all_future_levels() -> None:
    encoded = []
    for level in BotDifficulty:
        for slot in range(1, 5):
            player_id = make_bot_id(level, slot)
            encoded.append(player_id)
            assert decode_bot_id(player_id) == (level.code, slot)
            assert bot_difficulty(player_id) == level
            assert is_bot_id(player_id)
    assert len(set(encoded)) == 12
    assert not is_bot_id(1)
    assert not is_bot_id(-100)
    assert not is_bot_id(make_bot_id(BotDifficulty.HARD, 1) - 10_000)


def test_global_bot_settings_are_read_and_validated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MK2BOT_TOKEN", "test")
    monkeypatch.setenv("MK2BOT_SINGLEPLAYER_BOTS", "4")
    monkeypatch.setenv("MK2BOT_GROUP_BOTS", "2")
    settings = Settings.from_env()
    assert settings.singleplayer_bots == 4
    assert settings.group_bots == 2
    monkeypatch.setenv("MK2BOT_GROUP_BOTS", "5")
    with pytest.raises(RuntimeError, match="between 0 and 4"):
        Settings.from_env()


@pytest.mark.asyncio
async def test_singleplayer_bot_can_be_removed_to_change_difficulty(
    database: Database, alice: PlayerIdentity
) -> None:
    service = GameService(database, singleplayer_bots=4)
    created = await service.create_lobby(42, alice, single_player=True)
    assert created.ok and created.game_id is not None
    snapshot = await service.snapshot(created.game_id)
    assert snapshot is not None
    assert len(snapshot.game.players) == 2
    bot_id = next(
        player.player_id
        for player in snapshot.game.players
        if is_bot_id(player.player_id)
    )
    assert bot_difficulty(bot_id) == BotDifficulty.MEDIUM

    removed = await service.remove_last_bot(
        42, alice, created.game_id, created.revision
    )
    assert removed.ok
    snapshot = await service.snapshot(created.game_id)
    assert snapshot is not None
    assert len(snapshot.game.players) == 1
    cannot_start = await service.start(
        42, alice, created.game_id, removed.revision
    )
    assert not cannot_start.ok
    assert cannot_start.errors[-1].kind == "bot_required"

    added = await service.add_bot(
        42, alice, created.game_id, removed.revision, "hard"
    )
    assert added.ok
    snapshot = await service.snapshot(created.game_id)
    assert snapshot is not None
    hard_id = next(
        player.player_id
        for player in snapshot.game.players
        if is_bot_id(player.player_id)
    )
    assert bot_difficulty(hard_id) == BotDifficulty.HARD
    assert snapshot.names[hard_id] == "🤖🥇 Hard"
    started = await service.start(42, alice, created.game_id, added.revision)
    assert started.ok


@pytest.mark.asyncio
async def test_group_bots_are_opt_in_and_existing_lobby_survives_disable(
    database: Database, alice: PlayerIdentity
) -> None:
    service = GameService(database, group_bots=2)
    created = await service.create_lobby(-100, alice)
    assert created.ok and created.game_id is not None
    snapshot = await service.snapshot(created.game_id)
    assert snapshot is not None
    assert len(snapshot.game.players) == 1

    hard = await service.add_bot(
        -100, alice, created.game_id, created.revision, "hard"
    )
    medium = await service.add_bot(
        -100, alice, created.game_id, hard.revision, "medium"
    )
    limited = await service.add_bot(
        -100, alice, created.game_id, medium.revision, "easy"
    )
    assert not limited.ok
    assert limited.errors[-1].kind == "bots_limit"
    removed = await service.remove_last_bot(
        -100, alice, created.game_id, medium.revision
    )
    assert removed.ok
    service.group_bots = 0
    disabled = await service.add_bot(
        -100, alice, created.game_id, removed.revision, "easy"
    )
    assert not disabled.ok
    assert disabled.errors[-1].kind == "bots_disabled"
    started = await service.start(-100, alice, created.game_id, removed.revision)
    assert started.ok
    snapshot = await service.snapshot(created.game_id)
    assert snapshot is not None
    assert any(is_bot_id(player.player_id) for player in snapshot.game.players)


@pytest.mark.asyncio
async def test_bot_names_and_lobby_controls_are_localized(
    database: Database, alice: PlayerIdentity
) -> None:
    service = GameService(database, singleplayer_bots=4)
    created = await service.create_lobby(42, alice, single_player=True)
    assert created.ok and created.game_id is not None
    added = await service.add_bot(
        42, alice, created.game_id, created.revision, "hard"
    )
    assert added.ok
    await service.set_chat_language(42, "ru")
    snapshot = await service.snapshot(created.game_id)
    assert snapshot is not None
    bot_names = [
        snapshot.names[player.player_id]
        for player in snapshot.game.players
        if is_bot_id(player.player_id)
    ]
    assert bot_names == ["🤖🥈 Средний #1", "🤖🥇 Сложный #2"]

    rendered = PanelRenderer(Localizer(), "https://example.com/rules").render(snapshot)
    assert "🤖 🤖" not in rendered.text
    assert "\n🤖🥈 Средний #1" in rendered.text
    level_buttons = {
        button.text
        for row in rendered.reply_markup.inline_keyboard
        for button in row
        if button.callback_data
        and GameCallback.unpack(button.callback_data).action == Action.ADD_BOT.value
    }
    assert level_buttons == {"🤖🥇Сложный", "🤖🥈Средний", "🤖🥉Лёгкий"}
    assert any(
        button.callback_data
        and GameCallback.unpack(button.callback_data).action == Action.REMOVE_BOT.value
        for row in rendered.reply_markup.inline_keyboard
        for button in row
    )


@pytest.mark.asyncio
async def test_unavailable_ai_disables_new_singleplayer_games(
    database: Database, alice: PlayerIdentity
) -> None:
    service = GameService(database, singleplayer_bots=4)
    service.ai.available = False
    assert not service.bots_enabled(42)
    outcome = await service.create_lobby(42, alice, single_player=True)
    assert not outcome.ok
    assert outcome.errors[-1].kind == "bots_disabled"
