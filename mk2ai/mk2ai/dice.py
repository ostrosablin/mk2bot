from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from mk2lib.dice import Dice


@dataclass(frozen=True, slots=True)
class DiceOutcome:
    total: int
    double: bool
    dual: bool
    probability: float

    def as_dice(self) -> Dice:
        if not self.dual:
            return Dice(self.total, None)
        if self.double:
            value = self.total // 2
            return Dice(value, value)
        for first in range(1, 7):
            second = self.total - first
            if 1 <= second <= 6 and first != second:
                return Dice(first, second)
        raise ValueError(f"Invalid dice outcome: {self!r}")


@lru_cache(maxsize=2)
def dice_outcomes(dual: bool) -> tuple[DiceOutcome, ...]:
    if not dual:
        return tuple(DiceOutcome(total, False, False, 1 / 6) for total in range(1, 7))
    counts = {
        (first + second, first == second): 0
        for first in range(1, 7)
        for second in range(1, 7)
    }
    for first in range(1, 7):
        for second in range(1, 7):
            counts[(first + second, first == second)] += 1
    return tuple(
        DiceOutcome(total, double, True, count / 36)
        for (total, double), count in sorted(counts.items())
        if count
    )


def single_die(total: int) -> Dice:
    if not 1 <= total <= 6:
        raise ValueError(total)
    return Dice(total, None)
