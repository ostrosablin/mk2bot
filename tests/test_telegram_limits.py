from __future__ import annotations

import asyncio

import pytest
from aiogram.exceptions import TelegramRetryAfter
from aiogram.methods import SendMessage

from mk2bot.telegram_limits import TelegramRateLimiter


@pytest.mark.asyncio
async def test_retry_after_waits_and_retries_operation() -> None:
    clock = 0.0
    delays: list[float] = []

    async def sleep(delay: float) -> None:
        nonlocal clock
        delays.append(delay)
        clock += delay

    limiter = TelegramRateLimiter(
        group_limit=0,
        global_interval=0,
        sleep=sleep,
        clock=lambda: clock,
    )
    attempts = 0

    async def operation() -> str:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise TelegramRetryAfter(
                method=SendMessage(chat_id=-100, text="test"),
                retry_after=2,
                message="Too Many Requests: retry after 2",
            )
        return "ok"

    assert await limiter.run(-100, operation) == "ok"
    assert attempts == 2
    assert delays == [2]


@pytest.mark.asyncio
async def test_first_half_of_window_is_immediate_and_per_chat() -> None:
    clock = 0.0
    delays: list[float] = []

    async def sleep(delay: float) -> None:
        nonlocal clock
        delays.append(delay)
        clock += delay

    limiter = TelegramRateLimiter(
        global_interval=0,
        safety_margin=0,
        sleep=sleep,
        clock=lambda: clock,
    )

    async def operation() -> None:
        return None

    for _ in range(10):
        await limiter.run(-100, operation)
    await limiter.run(-200, operation)
    assert delays == []
    assert clock == 0


@pytest.mark.asyncio
async def test_progressive_delays_reach_window_boundary_and_reset_after_idle() -> None:
    clock = 0.0
    delays: list[float] = []

    async def sleep(delay: float) -> None:
        nonlocal clock
        delays.append(delay)
        clock += delay

    limiter = TelegramRateLimiter(
        global_interval=0,
        safety_margin=0,
        sleep=sleep,
        clock=lambda: clock,
    )

    async def operation() -> None:
        return None

    for _ in range(20):
        await limiter.run(-100, operation)
    assert len(delays) == 10
    assert all(delay > 0 for delay in delays)
    assert all(first < second for first, second in zip(delays, delays[1:]))
    assert clock == pytest.approx(60)

    clock += 61
    await limiter.run(-100, operation)
    assert len(delays) == 10


@pytest.mark.asyncio
async def test_control_requests_bypass_waiting_content_queue() -> None:
    clock = 0.0
    waiting = asyncio.Event()
    release = asyncio.Event()

    async def sleep(delay: float) -> None:
        nonlocal clock
        waiting.set()
        await release.wait()
        clock += delay

    limiter = TelegramRateLimiter(
        group_limit=1,
        global_interval=0,
        safety_margin=0,
        sleep=sleep,
        clock=lambda: clock,
    )

    async def operation() -> str:
        return "content"

    await limiter.run(-100, operation)
    pending = asyncio.create_task(limiter.run(-100, operation))
    await asyncio.wait_for(waiting.wait(), timeout=1)

    async def control() -> str:
        return "control"

    assert await asyncio.wait_for(
        limiter.run(-100, control, content=False), timeout=1
    ) == "control"
    release.set()
    assert await pending == "content"
    assert clock == 60
