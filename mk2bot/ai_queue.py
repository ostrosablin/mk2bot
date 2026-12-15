from __future__ import annotations

import asyncio
import logging
from collections.abc import Coroutine
from typing import TYPE_CHECKING, Any

from .models import ActionOutcome
from .service import GameService

if TYPE_CHECKING:
    from .panels import PanelManager

logger = logging.getLogger(__name__)


class AITurnQueue:
    def __init__(self, service: GameService, panels: PanelManager) -> None:
        self.service = service
        self.panels = panels
        self._queue: asyncio.Queue[int] = asyncio.Queue()
        self._scheduled: set[int] = set()
        self._tasks: set[asyncio.Task[None]] = set()
        self._delivery_tasks: set[asyncio.Task[None]] = set()

    def schedule(self, game_id: int) -> None:
        if game_id in self._scheduled:
            return
        self._scheduled.add(game_id)
        self._queue.put_nowait(game_id)

    async def start(self) -> None:
        if self._tasks:
            return
        self._start_task(self._worker())
        self._start_task(self._recovery_loop())
        await self.recover()

    def _start_task(self, coroutine: Coroutine[Any, Any, None]) -> None:
        task = asyncio.create_task(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def recover(self) -> None:
        for game_id in await self.service.active_ai_game_ids():
            self.schedule(game_id)

    async def _worker(self) -> None:
        while True:
            game_id = await self._queue.get()
            try:
                outcome = await self.service.advance_ai(game_id)
                if outcome.ok and outcome.changed:
                    self._schedule_delivery(outcome)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Could not process AI turn for game %s", game_id)
            finally:
                self._scheduled.discard(game_id)
                self._queue.task_done()

    def _schedule_delivery(self, outcome: ActionOutcome) -> None:
        task = asyncio.create_task(self._deliver(outcome))
        self._delivery_tasks.add(task)
        task.add_done_callback(self._delivery_tasks.discard)

    async def _deliver(self, outcome: ActionOutcome) -> None:
        try:
            await self.panels.publish_and_deliver(outcome)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Could not deliver AI result for game %s", outcome.game_id)

    async def _recovery_loop(self) -> None:
        while True:
            await asyncio.sleep(15)
            try:
                await self.recover()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Could not scan for pending AI turns")

    async def join(self) -> None:
        await self._queue.join()
        while self._delivery_tasks:
            await asyncio.gather(*list(self._delivery_tasks))

    async def close(self) -> None:
        tasks = list(self._tasks) + list(self._delivery_tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks.clear()
        self._delivery_tasks.clear()
        self._scheduled.clear()
