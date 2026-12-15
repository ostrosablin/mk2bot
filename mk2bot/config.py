from __future__ import annotations

import os
from dataclasses import dataclass


DEFAULT_RULES_URL_RU = "https://hobbygames.ru/download/rules/machi-koro-2-rules.pdf"
DEFAULT_RULES_URL_EN = "https://fgbradleys.com/wp-content/uploads/Machi-Koro-2-Rulebook.pdf"


def _bot_limit(name: str) -> int:
    value = int(os.environ.get(name, "0"))
    if value not in range(5):
        raise RuntimeError(f"{name} must be between 0 and 4")
    return value


@dataclass(frozen=True, slots=True)
class Settings:
    token: str
    database_path: str = "mk2bot.db"
    inactivity_timeout: float = 1800
    singleplayer_bots: int = 0
    group_bots: int = 0
    group_rate_limit: int = 20
    group_rate_window: float = 60.0
    group_rate_soft_fraction: float = 0.5
    rate_safety_margin: float = 0.05
    rules_url_ru: str = DEFAULT_RULES_URL_RU
    rules_url_en: str = DEFAULT_RULES_URL_EN

    @classmethod
    def from_env(cls) -> Settings:
        token = os.environ.get("MK2BOT_TOKEN")
        if not token:
            raise RuntimeError("MK2BOT_TOKEN is required")
        return cls(
            token=token,
            database_path=os.environ.get("MK2BOT_DB_PATH", "mk2bot.db"),
            inactivity_timeout=float(os.environ.get("MK2BOT_TIMEOUT", "1800")),
            singleplayer_bots=_bot_limit("MK2BOT_SINGLEPLAYER_BOTS"),
            group_bots=_bot_limit("MK2BOT_GROUP_BOTS"),
            group_rate_limit=int(os.environ.get("MK2BOT_GROUP_RATE_LIMIT", "20")),
            group_rate_window=float(
                os.environ.get("MK2BOT_GROUP_RATE_WINDOW", "60")
            ),
            group_rate_soft_fraction=float(
                os.environ.get("MK2BOT_GROUP_RATE_SOFT_FRACTION", "0.5")
            ),
            rate_safety_margin=float(
                os.environ.get("MK2BOT_RATE_SAFETY_MARGIN", "0.05")
            ),
            rules_url_ru=os.environ.get(
                "MK2BOT_RULES_URL_RU",
                os.environ.get("MK2BOT_RULES_URL", DEFAULT_RULES_URL_RU),
            ),
            rules_url_en=os.environ.get(
                "MK2BOT_RULES_URL_EN", DEFAULT_RULES_URL_EN
            ),
        )
