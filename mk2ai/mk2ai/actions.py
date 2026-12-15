from __future__ import annotations

from dataclasses import dataclass
from typing import TypeAlias, cast

from mk2lib.const import GameState
from mk2lib.game import MachiKoroGame
from mk2lib.player import Player


@dataclass(frozen=True, slots=True)
class RollAction:
    dual: bool


@dataclass(frozen=True, slots=True)
class BuildAction:
    card_name: str | None


@dataclass(frozen=True, slots=True)
class ExchangeAction:
    opponent_id: int | None
    card_given: str | None
    card_taken: str | None

    @classmethod
    def skip(cls) -> ExchangeAction:
        return cls(None, None, None)

    @property
    def is_skip(self) -> bool:
        return self.opponent_id is None


@dataclass(frozen=True, slots=True)
class GiveAction:
    card_name: str


Action: TypeAlias = RollAction | BuildAction | ExchangeAction | GiveAction


def current_player(game: MachiKoroGame) -> Player:
    return cast(Player, game.players[game.current_player])


def legal_actions(game: MachiKoroGame) -> list[Action]:
    player = current_player(game)
    if game.state == GameState.ON_ROLL:
        return [RollAction(False), RollAction(True)]
    if game.state == GameState.ON_BUILD:
        options = [] if game.market is None else game.market.can_build(player)
        build_actions: list[Action] = [BuildAction(card.name) for card in options]
        build_actions.append(BuildAction(None))
        return build_actions
    if game.state == GameState.ON_ESTABLISHMENT_EXCHANGE:
        actions: list[Action] = [ExchangeAction.skip()]
        given_names = sorted({card.name for card in player.establishments})
        for opponent in game.players:
            if opponent is player:
                continue
            taken_names = sorted({card.name for card in opponent.establishments})
            for given in given_names:
                for taken in taken_names:
                    actions.append(ExchangeAction(opponent.player_id, given, taken))
        return actions
    if game.state == GameState.ON_ESTABLISHMENT_GIVE:
        return [
            GiveAction(name)
            for name in sorted({card.name for card in player.establishments})
        ]
    raise ValueError(f"No decisions are available in state {game.state.name}")


def apply_action(game: MachiKoroGame, action: Action) -> bool:
    player = current_player(game)
    if isinstance(action, RollAction):
        return bool(game.roll_dice(player, dual=action.dual))
    if isinstance(action, BuildAction):
        return bool(game.build_card(player, action.card_name))
    if isinstance(action, ExchangeAction):
        if action.is_skip:
            return bool(game.dont_exchange_establishments(player))
        assert action.opponent_id is not None
        assert action.card_given is not None
        assert action.card_taken is not None
        return bool(
            game.exchange_establishments(
                player,
                action.opponent_id,
                action.card_given,
                action.card_taken,
            )
        )
    if isinstance(action, GiveAction):
        return bool(game.give_establishment(player, action.card_name))
    raise TypeError(f"Unsupported action: {action!r}")


def clone_game(game: MachiKoroGame) -> MachiKoroGame:
    return cast(MachiKoroGame, MachiKoroGame.deserialize(game.serialize()))
