from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher

from .ai_queue import AITurnQueue
from .config import Settings
from .db import Database
from .handlers import create_router
from .i18n import Localizer
from .panels import PanelManager
from .screens import PanelRenderer
from .service import GameService
from .telegram_dice import TelegramDiceRoller
from .telegram_limits import TelegramRateLimiter


async def run() -> None:
    settings = Settings.from_env()
    database = Database(settings.database_path)
    await database.connect()
    bot = Bot(settings.token)
    localizer = Localizer()
    service = GameService(
        database,
        inactivity_timeout=settings.inactivity_timeout,
        singleplayer_bots=settings.singleplayer_bots,
        group_bots=settings.group_bots,
        localizer=localizer,
    )
    renderer = PanelRenderer(
        localizer, {"ru": settings.rules_url_ru, "en": settings.rules_url_en}
    )
    panels = PanelManager(
        bot,
        service,
        renderer,
        localizer,
        TelegramRateLimiter(
            group_limit=settings.group_rate_limit,
            group_window=settings.group_rate_window,
            soft_fraction=settings.group_rate_soft_fraction,
            safety_margin=settings.rate_safety_margin,
        ),
    )
    ai_queue = AITurnQueue(service, panels)
    dice_roller = TelegramDiceRoller(
        bot, rate_limiter=panels.rate_limiter
    )
    dispatcher = Dispatcher()
    dispatcher.include_router(
        create_router(service, panels, localizer, dice_roller, ai_queue)
    )
    await ai_queue.start()
    recovery_task = asyncio.create_task(panels.recovery_loop())
    try:
        await dispatcher.start_polling(bot)
    finally:
        recovery_task.cancel()
        await asyncio.gather(recovery_task, return_exceptions=True)
        await ai_queue.close()
        await dice_roller.close()
        await database.close()
        await bot.session.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run())


if __name__ == "__main__":
    main()
