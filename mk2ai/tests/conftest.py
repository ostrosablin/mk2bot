from __future__ import annotations

import pytest

from mk2lib.game import MachiKoroGame

from .helpers import make_game


@pytest.fixture
def game() -> MachiKoroGame:
    return make_game()
