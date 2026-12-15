from __future__ import annotations

import secrets
from typing import Protocol

from mk2lib.dice import Dice


class RandomSource(Protocol):
    def d6(self) -> int: ...


class SecureRandomSource:
    def d6(self) -> int:
        return secrets.randbelow(6) + 1


def roll_dice(source: RandomSource, dual: bool) -> Dice:
    first = source.d6()
    second = source.d6() if dual else None
    if first not in range(1, 7) or (second is not None and second not in range(1, 7)):
        raise ValueError("Random source returned a value outside 1..6")
    return Dice(first, second)
