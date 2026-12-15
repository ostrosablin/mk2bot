from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from mk2bot.db import Database
from mk2bot.models import PlayerIdentity
from mk2bot.service import GameService


@pytest.fixture
async def database() -> AsyncIterator[Database]:
    db = Database(":memory:")
    await db.connect()
    try:
        yield db
    finally:
        await db.close()


@pytest.fixture
def service(database: Database) -> GameService:
    return GameService(database)


@pytest.fixture
def alice() -> PlayerIdentity:
    return PlayerIdentity(1, "Alice", "alice")


@pytest.fixture
def bob() -> PlayerIdentity:
    return PlayerIdentity(2, "Bob", "bob")


@pytest.fixture
def carol() -> PlayerIdentity:
    return PlayerIdentity(3, "Carol", "carol")
