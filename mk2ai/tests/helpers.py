from __future__ import annotations

from dataclasses import replace
from queue import SimpleQueue
from typing import cast

from mk2lib.cards import Card, Establishment, Landmark
from mk2lib.const import GameState
from mk2lib.dice import Dice
from mk2lib.game import MachiKoroGame
from mk2lib.mk2deck import ALL_CARDS
from mk2lib.player import Player


def card(name: str, quantity: int = 1) -> Card:
    return replace(ALL_CARDS[name], quantity=quantity)


def add_card(player: Player, name: str) -> None:
    player.add_card(cast(Establishment | Landmark, card(name)))


def set_market(
    game: MachiKoroGame,
    *,
    low: tuple[str, ...] = (),
    high: tuple[str, ...] = (),
    landmarks: tuple[str, ...] = (),
) -> None:
    assert game.market is not None
    game.market.dealt_low.clear()
    game.market.dealt_high.clear()
    game.market.dealt_landmarks.clear()
    for name in low:
        game.market.dealt_low[name] = replace(ALL_CARDS[name], quantity=1)
    for name in high:
        game.market.dealt_high[name] = replace(ALL_CARDS[name], quantity=1)
    for name in landmarks:
        game.market.dealt_landmarks[name] = replace(ALL_CARDS[name], quantity=1)


def set_decision_state(
    game: MachiKoroGame,
    state: GameState,
    *,
    player_index: int = 0,
    dice: Dice | None = None,
) -> Player:
    game.current_player = player_index
    game.state = state
    game.dice = dice
    game.events = SimpleQueue()
    player = game.players[player_index]
    player.initial_build_turns = 0
    return player


def make_game() -> MachiKoroGame:
    game = MachiKoroGame(-1)
    game.join(-2)
    assert game.start(-1, use_promo=True, randomize_players=False)
    set_decision_state(game, GameState.ON_BUILD)
    return game


def scored_action(ranked, action):
    return next(item for item in ranked if item.action == action)
