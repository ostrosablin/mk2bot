from __future__ import annotations

import asyncio
from datetime import datetime
from unittest.mock import AsyncMock

import pytest
from aiogram.types import Chat, Dice as TelegramDice, Message

from mk2bot.telegram_dice import TelegramDiceRoller


def dice_message(message_id: int, value: int) -> Message:
    return Message(
        message_id=message_id,
        chat=Chat(id=-100, type="group"),
        date=datetime.now(),
        dice=TelegramDice(emoji="🎲", value=value),
    )


@pytest.mark.asyncio
async def test_native_dice_values_are_passed_to_engine_model() -> None:
    bot = AsyncMock()
    bot.send_dice.side_effect = [dice_message(10, 4), dice_message(11, 5)]
    bot.delete_message.return_value = True
    roller = TelegramDiceRoller(bot, cleanup_delay=0)

    dice = await roller.roll(-100, dual=True)
    await asyncio.sleep(0.01)
    await roller.close()

    assert dice.dice == 4
    assert dice.dice2 == 5
    assert dice.sum == 9
    assert bot.send_dice.await_count == 2
    assert bot.delete_message.await_count == 2
