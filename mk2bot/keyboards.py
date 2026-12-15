from __future__ import annotations

from enum import StrEnum

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardButton

from .models import GameRecord


class Action(StrEnum):
    CREATE = "cr"
    LANGUAGE = "ln"
    SET_LANGUAGE = "sl"
    JOIN = "jo"
    ADD_BOT = "ab"
    REMOVE_BOT = "rb"
    TOGGLE = "tg"
    START = "st"
    ROLL1 = "r1"
    ROLL2 = "r2"
    BUILD = "bu"
    SKIP_BUILD = "sk"
    MARKET = "ma"
    DETAILS_MODE = "mm"
    CITY = "ci"
    STATUS = "ss"
    PLAYERS = "pl"
    CATEGORY = "ca"
    PAGE = "pa"
    CARD = "cd"
    BACK = "ba"
    EXCHANGE_OPPONENT = "xo"
    EXCHANGE_GIVEN = "xg"
    EXCHANGE_TAKEN = "xt"
    EXCHANGE_BACK = "xb"
    EXCHANGE_SKIP = "xs"
    GIVE = "gi"
    CONFIRM = "cf"
    CONFIRM_YES = "cy"
    CONFIRM_NO = "cn"
    REFRESH = "re"


class GameCallback(CallbackData, prefix="m"):
    action: str
    game_id: int = 0
    revision: int = 0
    value: str = ""


def callback_button(
    text: str,
    action: Action,
    record: GameRecord | None = None,
    value: str = "",
) -> InlineKeyboardButton:
    return InlineKeyboardButton(
        text=text,
        callback_data=GameCallback(
            action=action.value,
            game_id=0 if record is None else record.game_id,
            revision=0 if record is None else record.revision,
            value=value,
        ).pack(),
    )
