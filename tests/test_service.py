from __future__ import annotations

from dataclasses import replace

import pytest
from mk2lib.const import GameState
from mk2lib.dice import Dice
from mk2lib.mk2deck import ALL_CARDS

from mk2bot.models import PlayerIdentity, Screen
from mk2bot.repository import save_game
from mk2bot.service import GameService


async def start_two_player_game(
    service: GameService, alice: PlayerIdentity, bob: PlayerIdentity
) -> tuple[int, int]:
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
    return game_id, started.revision


async def finish_initial_building(
    service: GameService,
    game_id: int,
    revision: int,
    identities: dict[int, PlayerIdentity],
) -> int:
    for _ in range(6):
        snapshot = await service.snapshot(game_id)
        assert snapshot is not None
        current = snapshot.game.players[snapshot.game.current_player].player_id
        outcome = await service.build(
            -100, identities[current], game_id, revision, None
        )
        assert outcome.ok, outcome.errors
        revision = outcome.revision
    return revision


@pytest.mark.asyncio
async def test_lobby_rules_and_duplicate_actions(
    service: GameService, alice: PlayerIdentity, bob: PlayerIdentity
) -> None:
    created = await service.create_lobby(-100, alice)
    assert created.ok and created.game_id is not None
    duplicate_lobby = await service.create_lobby(-100, bob)
    assert not duplicate_lobby.ok
    assert duplicate_lobby.errors[-1].kind == "game_in_progress"

    too_early = await service.start(-100, alice, created.game_id, created.revision)
    assert not too_early.ok
    assert too_early.errors[-1].kind == "not_enough_players"
    assert too_early.revision == created.revision

    joined = await service.join(-100, bob, created.game_id, created.revision)
    assert joined.ok
    duplicate_join = await service.join(-100, bob, created.game_id, joined.revision)
    assert not duplicate_join.ok
    assert duplicate_join.revision == joined.revision
    stale_join = await service.join(-100, bob, created.game_id, created.revision)
    assert stale_join.errors[-1].kind == "stale"


@pytest.mark.asyncio
async def test_initial_building_native_dice_and_stale_double_click(
    service: GameService, alice: PlayerIdentity, bob: PlayerIdentity
) -> None:
    game_id, revision = await start_two_player_game(service, alice, bob)
    identities = {1: alice, 2: bob}
    snapshot = await service.snapshot(game_id)
    assert snapshot and snapshot.game.state == GameState.ON_BUILD
    assert snapshot.game.events.empty()

    revision = await finish_initial_building(
        service, game_id, revision, identities
    )
    snapshot = await service.snapshot(game_id)
    assert snapshot and snapshot.game.state == GameState.ON_ROLL
    current_id = snapshot.game.players[snapshot.game.current_player].player_id
    actor = identities[current_id]
    other = bob if current_id == 1 else alice

    invalid = await service.validate_roll(-100, other, game_id, revision)
    assert not invalid.ok
    assert invalid.errors[-1].kind == "not_your_turn"

    rolled = await service.roll(
        -100, actor, game_id, revision, True, Dice(6, 6)
    )
    assert rolled.ok, rolled.errors
    repeated = await service.roll(
        -100, actor, game_id, revision, True, Dice(1, 1)
    )
    assert not repeated.ok
    assert repeated.errors[-1].kind == "stale"

    restored = await service.snapshot(game_id)
    assert restored and restored.game.dice is not None
    assert restored.game.dice.sum == 12
    assert restored.game.dice.double
    assert restored.game.events.empty()


@pytest.mark.asyncio
async def test_exchange_draft_survives_reload_and_multiple_exchanges(
    service: GameService, alice: PlayerIdentity, bob: PlayerIdentity
) -> None:
    game_id, revision = await start_two_player_game(service, alice, bob)
    snapshot = await service.snapshot(game_id)
    assert snapshot
    game = snapshot.game
    current = game.players[game.current_player]
    opponent = game.players[1]
    current.initial_build_turns = 0
    current.exchange_establishments = 2
    game.dice = Dice(3, None)
    current.add_card(replace(ALL_CARDS["cafe"], quantity=1))
    current.add_card(replace(ALL_CARDS["bakery"], quantity=1))
    opponent.add_card(replace(ALL_CARDS["mine"], quantity=1))
    opponent.add_card(replace(ALL_CARDS["forest"], quantity=1))
    game.state = GameState.ON_ESTABLISHMENT_EXCHANGE
    snapshot.record.engine_data = game.serialize()
    async with service.database.transaction() as connection:
        await save_game(connection, snapshot.record)

    assert (
        await service.navigate(
            -100, alice, game_id, "exchange_opponent", str(opponent.player_id)
        )
    ).ok
    assert (
        await service.navigate(-100, alice, game_id, "exchange_taken", "mine")
    ).ok
    reloaded = await service.snapshot(game_id)
    assert reloaded and reloaded.panel.view.exchange_taken == "mine"

    assert (await service.navigate(-100, alice, game_id, "exchange_back")).ok
    reloaded = await service.snapshot(game_id)
    assert reloaded and reloaded.panel.view.exchange_taken is None
    assert reloaded.panel.view.exchange_opponent == opponent.player_id
    assert (await service.navigate(-100, alice, game_id, "exchange_back")).ok
    reloaded = await service.snapshot(game_id)
    assert reloaded and reloaded.panel.view.exchange_opponent is None

    assert (
        await service.navigate(
            -100, alice, game_id, "exchange_opponent", str(opponent.player_id)
        )
    ).ok
    assert (
        await service.navigate(-100, alice, game_id, "exchange_taken", "mine")
    ).ok
    assert (await service.navigate(-100, alice, game_id, "details_mode")).ok
    assert (await service.navigate(-100, alice, game_id, "card", "cafe")).ok
    assert (await service.navigate(-100, alice, game_id, "back")).ok
    reloaded = await service.snapshot(game_id)
    assert reloaded and reloaded.panel.view.screen == Screen.EXCHANGE
    assert reloaded.panel.view.exchange_opponent == opponent.player_id
    assert reloaded.panel.view.exchange_taken == "mine"
    assert reloaded.panel.view.details_mode
    assert (await service.navigate(-100, alice, game_id, "details_mode")).ok

    first = await service.exchange(-100, alice, game_id, revision, "cafe")
    assert first.ok, first.errors
    snapshot = await service.snapshot(game_id)
    assert snapshot and snapshot.game.state == GameState.ON_ESTABLISHMENT_EXCHANGE
    assert snapshot.game.players[0].exchange_establishments == 1
    assert snapshot.game.players[0].has_card("mine")
    assert snapshot.game.players[1].has_card("cafe")

    assert (
        await service.navigate(-100, alice, game_id, "exchange_opponent", "2")
    ).ok
    assert (
        await service.navigate(-100, alice, game_id, "exchange_taken", "forest")
    ).ok
    second = await service.exchange(-100, alice, game_id, first.revision, "bakery")
    assert second.ok, second.errors
    snapshot = await service.snapshot(game_id)
    assert snapshot and snapshot.game.state == GameState.ON_BUILD
    assert snapshot.game.players[0].exchange_establishments == 0


@pytest.mark.asyncio
async def test_mandatory_establishment_give(
    service: GameService, alice: PlayerIdentity, bob: PlayerIdentity
) -> None:
    game_id, revision = await start_two_player_game(service, alice, bob)
    snapshot = await service.snapshot(game_id)
    assert snapshot
    game = snapshot.game
    current = game.players[0]
    current.initial_build_turns = 0
    current.give_establishment = True
    current.add_card(replace(ALL_CARDS["cafe"], quantity=1))
    game.state = GameState.ON_ESTABLISHMENT_GIVE
    game.dice = Dice(3, 3)
    snapshot.record.engine_data = game.serialize()
    async with service.database.transaction() as connection:
        await save_game(connection, snapshot.record)

    outcome = await service.give(-100, alice, game_id, revision, "cafe")
    assert outcome.ok, outcome.errors
    restored = await service.snapshot(game_id)
    assert restored and restored.game.state == GameState.ON_BUILD
    assert not restored.game.players[0].has_card("cafe")
    assert restored.game.players[1].has_card("cafe")


@pytest.mark.asyncio
async def test_owner_timeout_allows_cancellation(
    service: GameService, alice: PlayerIdentity, bob: PlayerIdentity
) -> None:
    created = await service.create_lobby(-100, alice)
    assert created.game_id
    joined = await service.join(-100, bob, created.game_id, created.revision)
    assert joined.ok
    assert (
        await service.navigate(-100, bob, created.game_id, "confirm", "cancel")
    ).ok
    denied = await service.confirm(-100, bob, created.game_id, joined.revision)
    assert not denied.ok
    assert denied.errors[-1].kind == "owner_only"

    snapshot = await service.snapshot(created.game_id)
    assert snapshot
    snapshot.game.last_op -= snapshot.game.timeout + 1
    snapshot.record.engine_data = snapshot.game.serialize()
    async with service.database.transaction() as connection:
        await save_game(connection, snapshot.record)
    allowed = await service.confirm(-100, bob, created.game_id, joined.revision)
    assert allowed.ok, allowed.errors
    cancelled = await service.snapshot(created.game_id)
    assert cancelled and cancelled.game.state == GameState.CANCELLED
    assert cancelled.panel.view.screen == Screen.RESULTS


@pytest.mark.asyncio
async def test_launch_pad_wins_and_finishes_game(
    service: GameService, alice: PlayerIdentity, bob: PlayerIdentity
) -> None:
    game_id, revision = await start_two_player_game(service, alice, bob)
    snapshot = await service.snapshot(game_id)
    assert snapshot and snapshot.game.market
    game = snapshot.game
    current = game.players[0]
    current.initial_build_turns = 0
    current.coins = 100
    game.state = GameState.ON_BUILD
    game.market.dealt_low.clear()
    game.market.dealt_high.clear()
    game.market.dealt_landmarks = {
        "launch_pad": replace(ALL_CARDS["launch_pad"], quantity=1)
    }
    snapshot.record.engine_data = game.serialize()
    async with service.database.transaction() as connection:
        await save_game(connection, snapshot.record)

    outcome = await service.build(-100, alice, game_id, revision, "launch_pad")
    assert outcome.ok, outcome.errors
    finished = await service.snapshot(game_id)
    assert finished and finished.game.state == GameState.FINISHED
    assert finished.game.players[0].is_winner()
    assert finished.panel.view.screen == Screen.RESULTS


@pytest.mark.asyncio
async def test_kicking_noncurrent_player_leaves_build_screen(
    service: GameService,
    alice: PlayerIdentity,
    bob: PlayerIdentity,
    carol: PlayerIdentity,
) -> None:
    created = await service.create_lobby(-100, alice)
    assert created.game_id is not None
    game_id = created.game_id
    joined = await service.join(-100, bob, game_id, created.revision)
    third = await service.join(-100, carol, game_id, joined.revision)
    toggled = await service.toggle_setting(
        -100, alice, game_id, third.revision, "random"
    )
    started = await service.start(-100, alice, game_id, toggled.revision)
    assert started.ok
    assert (
        await service.navigate(-100, alice, game_id, "confirm", "kick.3")
    ).ok
    kicked = await service.confirm(-100, alice, game_id, started.revision)
    assert kicked.ok, kicked.errors

    snapshot = await service.snapshot(game_id)
    assert snapshot and snapshot.game.state == GameState.ON_BUILD
    assert len(snapshot.game.players) == 2
    assert snapshot.panel.view.screen == Screen.MARKET
