from __future__ import annotations

import pytest

from mk2lib.const import GameState
from mk2lib.dice import Dice
from mk2lib.game import MachiKoroGame

from mk2ai import (
    BuildAction,
    ExchangeAction,
    GiveAction,
    HeuristicController,
    RollAction,
    apply_action,
    clone_game,
    legal_actions,
)

from .helpers import add_card, set_decision_state, set_market


def test_roll_decision_is_immutable_and_source_state_is_untouched(
    game: MachiKoroGame,
) -> None:
    player = set_decision_state(game, GameState.ON_ROLL)
    before = game.serialize()
    assert legal_actions(game) == [RollAction(False), RollAction(True)]
    action = HeuristicController().choose_action(game)
    assert isinstance(action, RollAction)
    assert game.serialize() == before
    assert game.players[game.current_player] is player


@pytest.mark.parametrize("card_name", ["bakery", None])
def test_build_actions_apply(game: MachiKoroGame, card_name: str | None) -> None:
    set_market(game, low=("bakery",))
    action = BuildAction(card_name)
    assert action in legal_actions(game)
    assert apply_action(clone_game(game), action)


def test_every_exchange_action_is_legal(game: MachiKoroGame) -> None:
    player = set_decision_state(game, GameState.ON_ESTABLISHMENT_EXCHANGE, dice=Dice(6, None))
    opponent = game.players[1]
    add_card(player, "flower_shop")
    add_card(opponent, "forest")
    player.exchange_establishments = 1
    actions = legal_actions(game)
    assert ExchangeAction.skip() in actions
    assert ExchangeAction(-2, "flower_shop", "forest") in actions
    for action in actions:
        assert apply_action(clone_game(game), action)


def test_every_give_action_is_legal(game: MachiKoroGame) -> None:
    player = set_decision_state(game, GameState.ON_ESTABLISHMENT_GIVE, dice=Dice(2, 2))
    add_card(player, "bakery")
    add_card(player, "flower_shop")
    assert legal_actions(game) == [GiveAction("bakery"), GiveAction("flower_shop")]
    for action in legal_actions(game):
        assert apply_action(clone_game(game), action)


def test_terminal_state_has_no_action(game: MachiKoroGame) -> None:
    game.state = GameState.FINISHED
    with pytest.raises(ValueError):
        legal_actions(game)
