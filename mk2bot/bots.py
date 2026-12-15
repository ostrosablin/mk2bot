from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum

from .i18n import Translator
from .models import PlayerIdentity

BOT_ID_OFFSET = 1_000_000
MAX_BOT_SLOTS = 4
RESERVED_DIFFICULTIES = 5


class BotDifficulty(StrEnum):
    HARD = "hard"
    MEDIUM = "medium"
    EASY = "easy"

    @property
    def code(self) -> int:
        return {
            BotDifficulty.HARD: 1,
            BotDifficulty.MEDIUM: 2,
            BotDifficulty.EASY: 3,
        }[self]

    @property
    def medal(self) -> str:
        return {
            BotDifficulty.HARD: "🥇",
            BotDifficulty.MEDIUM: "🥈",
            BotDifficulty.EASY: "🥉",
        }[self]

    @property
    def noise(self) -> float:
        return {
            BotDifficulty.HARD: 0.0,
            BotDifficulty.MEDIUM: 15.0,
            BotDifficulty.EASY: 50.0,
        }[self]

    @property
    def label(self) -> str:
        return {
            BotDifficulty.HARD: "Hard",
            BotDifficulty.MEDIUM: "Medium",
            BotDifficulty.EASY: "Easy",
        }[self]


def decode_bot_id(player_id: int) -> tuple[int, int] | None:
    encoded = -player_id - BOT_ID_OFFSET
    difficulty, slot = divmod(encoded, 10)
    if (
        player_id < 0
        and 1 <= difficulty <= RESERVED_DIFFICULTIES
        and 1 <= slot <= MAX_BOT_SLOTS
    ):
        return difficulty, slot
    return None


def is_bot_id(player_id: int) -> bool:
    return decode_bot_id(player_id) is not None


def bot_difficulty(player_id: int) -> BotDifficulty | None:
    decoded = decode_bot_id(player_id)
    if decoded is None:
        return None
    code = decoded[0]
    return next((level for level in BotDifficulty if level.code == code), None)


def bot_slot(player_id: int) -> int | None:
    decoded = decode_bot_id(player_id)
    return None if decoded is None else decoded[1]


def make_bot_id(difficulty: BotDifficulty, slot: int) -> int:
    if slot not in range(1, MAX_BOT_SLOTS + 1):
        raise ValueError("Bot slot must be between 1 and 4")
    return -(BOT_ID_OFFSET + difficulty.code * 10 + slot)


def bot_name(
    player_id: int,
    translator: Translator,
    *,
    numbered: bool = False,
) -> str:
    difficulty = bot_difficulty(player_id)
    slot = bot_slot(player_id)
    if difficulty is None or slot is None:
        return f"#{player_id}"
    label = translator.gettext(difficulty.label)
    suffix = f" #{slot}" if numbered else ""
    return f"🤖{difficulty.medal} {label}{suffix}"


def bot_identity(player_id: int) -> PlayerIdentity:
    difficulty = bot_difficulty(player_id)
    if difficulty is None:
        raise ValueError(f"Unsupported bot ID {player_id}")
    slot = bot_slot(player_id)
    suffix = f" #{slot}" if slot is not None else ""
    return PlayerIdentity(
        player_id,
        f"🤖{difficulty.medal} {difficulty.label}{suffix}",
    )


def localized_player_names(
    names: dict[int, str],
    translator: Translator,
    active_player_ids: Iterable[int] | None = None,
) -> dict[int, str]:
    numbered_ids = names if active_player_ids is None else active_player_ids
    numbered = sum(is_bot_id(player_id) for player_id in numbered_ids) > 1
    return {
        player_id: (
            bot_name(player_id, translator, numbered=numbered)
            if bot_difficulty(player_id) is not None
            else name
        )
        for player_id, name in names.items()
    }
