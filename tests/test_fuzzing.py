from __future__ import annotations

import random
from pathlib import Path

import pytest
from mk2lib.const import GameState
from mk2lib.dice import Dice
from mk2lib.game import MachiKoroGame

from mk2bot.db import Database
from mk2bot.events import render_notice
from mk2bot.i18n import Localizer
from mk2bot.models import ActionOutcome, PlayerIdentity
from mk2bot.repository import get_pending_outbox, mark_outbox_sent
from mk2bot.screens import PanelRenderer
from mk2bot.service import GameService


async def consume_outbox(service: GameService, game_id: int, locale: str) -> None:
    snapshot = await service.snapshot(game_id)
    assert snapshot
    translator = Localizer().translator(locale)
    pending = await get_pending_outbox(service.database.connection, game_id)
    for item in pending:
        for notice in item.notices:
            assert render_notice(notice, translator, snapshot.names)
        async with service.database.transaction() as connection:
            await mark_outbox_sent(connection, item.outbox_id)


async def play_random_game(database_path: Path, seed: int) -> int:
    rng = random.Random(seed)
    database = Database(str(database_path))
    await database.connect()
    service = GameService(database)
    renderer = PanelRenderer(Localizer(), "https://example.com")
    identities = {
        user_id: PlayerIdentity(user_id, f"Player {user_id}")
        for user_id in range(1, rng.randint(2, 5) + 1)
    }
    players = list(identities.values())
    created = await service.create_lobby(-1000 - seed, players[0])
    assert created.ok and created.game_id is not None
    game_id = created.game_id
    revision = created.revision
    chat_id = -1000 - seed
    for player in players[1:]:
        joined = await service.join(chat_id, player, game_id, revision)
        assert joined.ok, joined.errors
        revision = joined.revision
    if seed % 2:
        toggled = await service.toggle_setting(
            chat_id, players[0], game_id, revision, "random"
        )
        assert toggled.ok
        revision = toggled.revision
    if seed == 19:
        toggled = await service.toggle_setting(
            chat_id, players[0], game_id, revision, "promo"
        )
        assert toggled.ok
        revision = toggled.revision
    started = await service.start(chat_id, players[0], game_id, revision)
    assert started.ok, started.errors
    revision = started.revision
    steps = 0
    try:
        while steps < 3000:
            snapshot = await service.snapshot(game_id)
            assert snapshot and snapshot.game.events.empty()
            game = snapshot.game
            if game.state.is_game_ended:
                return steps
            current = game.players[game.current_player]
            actor = identities[current.player_id]
            outcome: ActionOutcome
            if game.state == GameState.ON_BUILD:
                options = game.market.can_build(current) if game.market else []
                if not options or rng.random() < 0.25:
                    card_name = None
                else:
                    card_name = rng.choice(options).name
                outcome = await service.build(
                    chat_id, actor, game_id, revision, card_name
                )
            elif game.state == GameState.ON_ROLL:
                valid = await service.validate_roll(
                    chat_id, actor, game_id, revision
                )
                assert valid.ok, valid.errors
                dual = rng.choice((False, True))
                dice = Dice(rng.randint(1, 6), rng.randint(1, 6) if dual else None)
                outcome = await service.roll(
                    chat_id, actor, game_id, revision, dual, dice
                )
            elif game.state == GameState.ON_ESTABLISHMENT_EXCHANGE:
                if rng.random() < 0.2:
                    outcome = await service.skip_exchange(
                        chat_id, actor, game_id, revision
                    )
                else:
                    opponents = [
                        player
                        for player in game.players
                        if player is not current and player.establishments
                    ]
                    assert opponents
                    opponent = rng.choice(opponents)
                    given = rng.choice(current.establishments).name
                    taken = rng.choice(opponent.establishments).name
                    selected = await service.navigate(
                        chat_id,
                        actor,
                        game_id,
                        "exchange_opponent",
                        str(opponent.player_id),
                    )
                    assert selected.ok, selected.errors
                    selected = await service.navigate(
                        chat_id, actor, game_id, "exchange_taken", taken
                    )
                    assert selected.ok, selected.errors
                    outcome = await service.exchange(
                        chat_id, actor, game_id, revision, given
                    )
            elif game.state == GameState.ON_ESTABLISHMENT_GIVE:
                assert current.establishments
                outcome = await service.give(
                    chat_id,
                    actor,
                    game_id,
                    revision,
                    rng.choice(current.establishments).name,
                )
            else:
                raise AssertionError(f"Unexpected stable state {game.state}")
            assert outcome.ok, (seed, steps, game.state, outcome.errors)
            revision = outcome.revision
            steps += 1
            locale = "ru" if steps % 2 else "en"
            await consume_outbox(service, game_id, locale)
            if steps % 7 == 0:
                snapshot = await service.snapshot(game_id)
                assert snapshot
                snapshot.locale = locale
                rendered = renderer.render(snapshot)
                assert rendered.text
                assert len(rendered.text) <= 4096
            if steps % 17 == 0:
                await database.close()
                database = Database(str(database_path))
                await database.connect()
                service = GameService(database)
        raise AssertionError(f"Game {seed} did not finish within 3000 actions")
    finally:
        await database.close()


@pytest.mark.parametrize("seed", [7, 19, 43])
@pytest.mark.asyncio
async def test_full_games_survive_restarts(tmp_path: Path, seed: int) -> None:
    steps = await play_random_game(tmp_path / f"game-{seed}.db", seed)
    assert steps > 20
