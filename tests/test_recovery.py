from __future__ import annotations

import pytest

from mk2bot.models import Lifecycle, PlayerIdentity
from mk2bot.repository import list_dirty_panel_ids, save_game
from mk2bot.service import GameService


@pytest.mark.asyncio
async def test_finished_dirty_panel_is_included_in_recovery(
    service: GameService, alice: PlayerIdentity
) -> None:
    created = await service.create_lobby(-100, alice)
    assert created.game_id is not None
    snapshot = await service.snapshot(created.game_id)
    assert snapshot
    snapshot.record.lifecycle = Lifecycle.FINISHED
    async with service.database.transaction() as connection:
        await save_game(connection, snapshot.record)

    dirty = await list_dirty_panel_ids(service.database.connection)
    assert created.game_id in dirty
