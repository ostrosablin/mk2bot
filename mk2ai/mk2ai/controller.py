from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Protocol

from mk2lib.game import MachiKoroGame

from .actions import Action, legal_actions


class Controller(Protocol):
    def choose_action(self, game: MachiKoroGame) -> Action: ...


@dataclass(slots=True)
class RandomController:
    seed: int | None = None
    _rng: random.Random = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._rng = random.Random(self.seed)

    def choose_action(self, game: MachiKoroGame) -> Action:
        return self._rng.choice(legal_actions(game))
