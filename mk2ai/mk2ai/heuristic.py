from __future__ import annotations

import random
from dataclasses import dataclass, field

from mk2lib.const import GameState
from mk2lib.game import MachiKoroGame

from .actions import (
    Action,
    BuildAction,
    RollAction,
    apply_action,
    clone_game,
    current_player,
    legal_actions,
)
from .evaluation import PositionEvaluator
from .state import PublicMarket


@dataclass(frozen=True, slots=True)
class ScoredAction:
    action: Action
    score: float


@dataclass(slots=True)
class HeuristicController:
    noise: float = 0.0
    seed: int | None = None
    evaluator: PositionEvaluator = field(default_factory=PositionEvaluator)
    _rng: random.Random = field(init=False, repr=False)

    def __post_init__(self) -> None:
        if self.noise < 0:
            raise ValueError("Noise must be non-negative")
        self._rng = random.Random(self.seed)

    def choose_action(self, game: MachiKoroGame) -> Action:
        ranked = self.rank_actions(game)
        if not self.noise:
            return ranked[0].action
        return max(
            ranked,
            key=lambda item: item.score + self._rng.gauss(0.0, self.noise),
        ).action

    def rank_actions(self, game: MachiKoroGame) -> list[ScoredAction]:
        market = PublicMarket.from_game(game)
        perspective_id = current_player(game).player_id
        if game.state == GameState.ON_ROLL:
            ranked = [
                ScoredAction(
                    RollAction(dual),
                    self._expected_roll_value(game, perspective_id, market, dual),
                )
                for dual in (False, True)
            ]
        else:
            ranked = self._rank_deterministic(game, perspective_id, market)
        return sorted(ranked, key=lambda item: item.score, reverse=True)

    def _rank_deterministic(
        self,
        game: MachiKoroGame,
        perspective_id: int,
        market: PublicMarket,
    ) -> list[ScoredAction]:
        ranked = []
        for action in legal_actions(game):
            simulated = clone_game(game)
            if not apply_action(simulated, action):
                raise RuntimeError(f"Generated illegal action: {action!r}")
            visible_market = market
            if isinstance(action, BuildAction):
                visible_market = market.after_build(action.card_name)
            score = self.evaluator.evaluate(simulated, perspective_id, visible_market)
            ranked.append(ScoredAction(action, score))
        return ranked

    def _expected_roll_value(
        self,
        game: MachiKoroGame,
        perspective_id: int,
        market: PublicMarket,
        dual: bool,
    ) -> float:
        from .dice import dice_outcomes

        value = 0.0
        for outcome in dice_outcomes(dual):
            simulated = clone_game(game)
            player = current_player(simulated)
            if not simulated.roll_dice(player, dual=dual, dice=outcome.as_dice()):
                raise RuntimeError(f"Generated illegal roll: {outcome!r}")
            value += outcome.probability * self._continuation_value(
                simulated, perspective_id, market
            )
        return value

    def _continuation_value(
        self,
        game: MachiKoroGame,
        perspective_id: int,
        market: PublicMarket,
    ) -> float:
        simulated = game
        for _ in range(16):
            if simulated.state not in (
                GameState.ON_ESTABLISHMENT_EXCHANGE,
                GameState.ON_ESTABLISHMENT_GIVE,
            ):
                return self.evaluator.evaluate(simulated, perspective_id, market)
            ranked = self._rank_deterministic(simulated, perspective_id, market)
            best = ranked[0].action
            next_state = clone_game(simulated)
            if not apply_action(next_state, best):
                raise RuntimeError(f"Generated illegal continuation: {best!r}")
            simulated = next_state
        raise RuntimeError("Mandatory continuation did not converge")
