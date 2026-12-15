from __future__ import annotations

import pytest
from mk2lib.const import GameState

from mk2bot.i18n import Localizer
from mk2bot.keyboards import Action, GameCallback
from mk2bot.models import PlayerIdentity, Screen
from mk2bot.screens import PanelRenderer
from mk2bot.service import GameService


async def make_game(
    service: GameService, started: bool
) -> tuple[int, int, dict[int, PlayerIdentity]]:
    identities = {
        1: PlayerIdentity(1, "Alice"),
        2: PlayerIdentity(2, "Bob"),
        3: PlayerIdentity(3, "Carol"),
    }
    created = await service.create_lobby(-100, identities[1])
    assert created.ok and created.game_id is not None
    game_id = created.game_id
    revision = created.revision
    for user_id in (2, 3):
        joined = await service.join(-100, identities[user_id], game_id, revision)
        assert joined.ok
        revision = joined.revision
    if started:
        toggled = await service.toggle_setting(
            -100, identities[1], game_id, revision, "random"
        )
        assert toggled.ok
        revision = toggled.revision
        outcome = await service.start(-100, identities[1], game_id, revision)
        assert outcome.ok
        revision = outcome.revision
    return game_id, revision, identities


@pytest.mark.parametrize(
    "started, action, actor_id, target_id, expected_state, expected_screen, expected_count",
    [
        pytest.param(False, "cancel", 1, None, GameState.CANCELLED, Screen.RESULTS, 3, id="cancel-lobby"),
        pytest.param(False, "leave", 1, None, GameState.CANCELLED, Screen.RESULTS, 3, id="owner-leaves-lobby"),
        pytest.param(False, "leave", 2, None, GameState.NOT_STARTED, Screen.LOBBY, 2, id="player-leaves-lobby"),
        pytest.param(False, "kick", 1, 2, GameState.NOT_STARTED, Screen.LOBBY, 2, id="kick-from-lobby"),
        pytest.param(True, "cancel", 1, None, GameState.CANCELLED, Screen.RESULTS, 3, id="cancel-active-game"),
        pytest.param(True, "leave", 2, None, GameState.ON_BUILD, Screen.MARKET, 2, id="noncurrent-player-leaves"),
        pytest.param(True, "leave", 1, None, GameState.ON_BUILD, Screen.MARKET, 2, id="current-owner-leaves"),
        pytest.param(True, "kick", 1, 2, GameState.ON_BUILD, Screen.MARKET, 2, id="kick-noncurrent-player"),
        pytest.param(True, "kick", 1, 1, GameState.ON_BUILD, Screen.MARKET, 2, id="kick-current-player"),
    ],
)
@pytest.mark.asyncio
async def test_all_confirmation_flows_render_cancel_and_execute(
    service: GameService,
    started: bool,
    action: str,
    actor_id: int,
    target_id: int | None,
    expected_state: GameState,
    expected_screen: Screen,
    expected_count: int,
) -> None:
    game_id, revision, identities = await make_game(service, started)
    actor = identities[actor_id]
    origin = Screen.LOBBY
    if action == "kick":
        origin = Screen.PLAYERS
        assert (await service.navigate(-100, actor, game_id, "players")).ok
    elif started:
        origin = Screen.STATUS
        assert (await service.navigate(-100, actor, game_id, "status")).ok
    value = action if target_id is None else f"{action}.{target_id}"
    assert (await service.navigate(-100, actor, game_id, "confirm", value)).ok

    renderer = PanelRenderer(Localizer(), "https://example.com")
    snapshot = await service.snapshot(game_id)
    assert snapshot and snapshot.panel.view.screen == Screen.CONFIRM
    confirmation = renderer.render(snapshot)
    expected_texts = {
        "cancel": "Cancel this game?",
        "leave": "Leave this game?",
        "kick": "Remove this player from the game?",
    }
    assert expected_texts[action] in confirmation.text
    assert [
        GameCallback.unpack(button.callback_data).action
        for row in confirmation.reply_markup.inline_keyboard
        for button in row
        if button.callback_data
    ] == [Action.CONFIRM_YES.value, Action.CONFIRM_NO.value]

    declined = await service.navigate(-100, actor, game_id, "confirm_cancel")
    assert declined.ok
    snapshot = await service.snapshot(game_id)
    assert snapshot and snapshot.panel.view.screen == origin
    assert snapshot.panel.view.confirm_action is None
    assert snapshot.panel.view.confirm_target is None

    assert (await service.navigate(-100, actor, game_id, "confirm", value)).ok
    confirmed = await service.confirm(-100, actor, game_id, revision)
    assert confirmed.ok, confirmed.errors
    snapshot = await service.snapshot(game_id)
    assert snapshot and snapshot.game.state == expected_state
    assert snapshot.panel.view.screen == expected_screen
    assert len(snapshot.game.players) == expected_count
    assert "Confirm" not in renderer.render(snapshot).text
