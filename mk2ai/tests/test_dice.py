from __future__ import annotations

import math

from mk2ai.dice import dice_outcomes


def test_dice_outcomes_cover_exact_probability_space() -> None:
    single = dice_outcomes(False)
    double = dice_outcomes(True)
    assert len(single) == 6
    assert len(double) == 15
    assert math.isclose(sum(outcome.probability for outcome in single), 1.0)
    assert math.isclose(sum(outcome.probability for outcome in double), 1.0)
    assert math.isclose(
        sum(outcome.probability for outcome in double if outcome.double),
        1 / 6,
    )
    assert math.isclose(
        sum(outcome.probability for outcome in double if outcome.total == 7),
        6 / 36,
    )


def test_outcomes_restore_representative_dice() -> None:
    for dual in (False, True):
        for outcome in dice_outcomes(dual):
            dice = outcome.as_dice()
            assert dice.dual is dual
            assert dice.sum == outcome.total
            assert dice.double == outcome.double
