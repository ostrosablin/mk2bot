from __future__ import annotations

from collections.abc import Callable
from typing import Any

from mk2lib.dice import Dice
from mk2lib.game import MachiKoroGame

from .bots import bot_difficulty

try:
    from mk2ai.actions import (
        BuildAction,
        ExchangeAction,
        GiveAction,
        RollAction,
    )
    from mk2ai.heuristic import HeuristicController
except ImportError:
    AI_IMPORT_ERROR: ImportError | None = ImportError("mk2ai is not installed")
else:
    AI_IMPORT_ERROR = None


class AIGateway:
    def __init__(self) -> None:
        self.available = AI_IMPORT_ERROR is None

    def choose(self, game: MachiKoroGame, bot_id: int, seed: int) -> Any:
        if not self.available:
            raise RuntimeError("mk2ai is unavailable") from AI_IMPORT_ERROR
        difficulty = bot_difficulty(bot_id)
        if difficulty is None:
            raise RuntimeError(f"Unsupported bot difficulty for ID {bot_id}")
        controller = HeuristicController(noise=difficulty.noise, seed=seed)
        return controller.choose_action(game)

    def apply(
        self,
        game: MachiKoroGame,
        bot_id: int,
        action: Any,
        dice_factory: Callable[[bool], Dice],
    ) -> bool:
        if not self.available:
            raise RuntimeError("mk2ai is unavailable") from AI_IMPORT_ERROR
        if isinstance(action, RollAction):
            return bool(
                game.roll_dice(
                    bot_id,
                    dual=action.dual,
                    dice=dice_factory(action.dual),
                )
            )
        if isinstance(action, BuildAction):
            return bool(game.build_card(bot_id, action.card_name))
        if isinstance(action, ExchangeAction):
            if action.is_skip:
                return bool(game.dont_exchange_establishments(bot_id))
            return bool(
                game.exchange_establishments(
                    bot_id,
                    action.opponent_id,
                    action.card_given,
                    action.card_taken,
                )
            )
        if isinstance(action, GiveAction):
            return bool(game.give_establishment(bot_id, action.card_name))
        raise TypeError(f"Unsupported mk2ai action: {action!r}")
