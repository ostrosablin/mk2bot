from __future__ import annotations

import random
from dataclasses import dataclass
from queue import Empty
from typing import Mapping

from mk2lib.game import MachiKoroGame

from .actions import apply_action, current_player
from .controller import Controller


@dataclass(frozen=True, slots=True)
class MatchResult:
    winner_id: int | None
    actions: int
    turn: int
    final_round: int


def drain_events(game: MachiKoroGame) -> None:
    while True:
        try:
            game.events.get_nowait()
        except Empty:
            return


def play_match(
    controllers: Mapping[int, Controller],
    seed: int,
    *,
    use_promo: bool = True,
    randomize_players: bool = False,
    max_actions: int = 5000,
) -> MatchResult:
    player_ids = list(controllers)
    if not 2 <= len(player_ids) <= 5:
        raise ValueError("A match requires 2 to 5 controllers")
    random.seed(seed)
    game = MachiKoroGame(player_ids[0])
    for player_id in player_ids[1:]:
        if not game.join(player_id):
            raise RuntimeError(f"Player {player_id} could not join")
    if not game.start(player_ids[0], use_promo, randomize_players):
        raise RuntimeError("Game could not start")
    drain_events(game)
    actions = 0
    while not game.state.is_game_ended and actions < max_actions:
        player_id = current_player(game).player_id
        action = controllers[player_id].choose_action(game)
        if not apply_action(game, action):
            raise RuntimeError(f"Controller {player_id} chose illegal action {action!r}")
        drain_events(game)
        actions += 1
    if actions >= max_actions:
        raise RuntimeError(f"Match did not finish within {max_actions} actions")
    winners = [player.player_id for player in game.players if player.is_winner()]
    return MatchResult(
        winners[0] if winners else None,
        actions,
        game.turn,
        game.round,
    )
