from __future__ import annotations

import asyncio

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from mk2lib.dice import Dice

from .telegram_limits import TelegramRateLimiter


class TelegramDiceRoller:
    def __init__(
        self,
        bot: Bot,
        cleanup_delay: float = 12,
        rate_limiter: TelegramRateLimiter | None = None,
    ):
        self.bot = bot
        self.cleanup_delay = cleanup_delay
        self.rate_limiter = rate_limiter or TelegramRateLimiter(
            group_limit=0, private_interval=0, global_interval=0
        )
        self._cleanup_tasks: set[asyncio.Task[None]] = set()

    async def roll(self, chat_id: int, dual: bool) -> Dice:
        messages = await asyncio.gather(
            *(
                self.rate_limiter.run(
                    chat_id,
                    lambda: self.bot.send_dice(chat_id=chat_id, emoji="🎲"),
                )
                for _ in range(2 if dual else 1)
            )
        )
        values = []
        for message in messages:
            if message.dice is None:
                raise RuntimeError("Telegram sendDice response has no dice value")
            values.append(message.dice.value)
        dice = Dice(values[0], values[1] if dual else None)
        self._schedule_cleanup(chat_id, [message.message_id for message in messages])
        return dice

    def _schedule_cleanup(self, chat_id: int, message_ids: list[int]) -> None:
        task = asyncio.create_task(self._cleanup(chat_id, message_ids))
        self._cleanup_tasks.add(task)
        task.add_done_callback(self._cleanup_tasks.discard)

    async def _cleanup(self, chat_id: int, message_ids: list[int]) -> None:
        await asyncio.sleep(self.cleanup_delay)
        for message_id in message_ids:
            try:
                await self.rate_limiter.run(
                    chat_id,
                    lambda: self.bot.delete_message(chat_id, message_id),
                    content=False,
                )
            except TelegramAPIError:
                pass

    async def close(self) -> None:
        tasks = list(self._cleanup_tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
