from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Lifecycle(StrEnum):
    LOBBY = "lobby"
    ACTIVE = "active"
    FINISHED = "finished"
    CANCELLED = "cancelled"


class Screen(StrEnum):
    MAIN = "main"
    LANGUAGE = "language"
    LOBBY = "lobby"
    STATUS = "status"
    MARKET = "market"
    CITY = "city"
    PLAYERS = "players"
    CARD = "card"
    EXCHANGE = "exchange"
    GIVE = "give"
    CONFIRM = "confirm"
    RESULTS = "results"


class DeckCategory(StrEnum):
    LOW = "low"
    HIGH = "high"
    LANDMARKS = "landmarks"


@dataclass(slots=True)
class PlayerIdentity:
    user_id: int
    full_name: str
    username: str | None = None

    @classmethod
    def from_aiogram(cls, user: Any) -> PlayerIdentity:
        return cls(
            user_id=user.id,
            full_name=user.full_name,
            username=user.username,
        )


@dataclass(slots=True)
class UiState:
    screen: Screen = Screen.MAIN
    category: DeckCategory = DeckCategory.LOW
    page: int = 0
    player_id: int | None = None
    card_name: str | None = None
    details_mode: bool = False
    return_screen: Screen | None = None
    exchange_opponent: int | None = None
    exchange_taken: str | None = None
    confirm_action: str | None = None
    confirm_target: str | None = None

    def serialize(self) -> dict[str, Any]:
        return {
            "screen": self.screen.value,
            "category": self.category.value,
            "page": self.page,
            "player_id": self.player_id,
            "card_name": self.card_name,
            "details_mode": self.details_mode,
            "return_screen": None if self.return_screen is None else self.return_screen.value,
            "exchange_opponent": self.exchange_opponent,
            "exchange_taken": self.exchange_taken,
            "confirm_action": self.confirm_action,
            "confirm_target": self.confirm_target,
        }

    @classmethod
    def deserialize(cls, data: dict[str, Any]) -> UiState:
        return cls(
            screen=Screen(data["screen"]),
            category=DeckCategory(data["category"]),
            page=data["page"],
            player_id=data["player_id"],
            card_name=data["card_name"],
            details_mode=data.get("details_mode", data.get("market_details", False)),
            return_screen=(
                None
                if data.get("return_screen") is None
                else Screen(data["return_screen"])
            ),
            exchange_opponent=data.get("exchange_opponent"),
            exchange_taken=data.get("exchange_taken"),
            confirm_action=data.get("confirm_action"),
            confirm_target=data.get("confirm_target"),
        )


@dataclass(slots=True)
class GameRecord:
    game_id: int
    chat_id: int
    engine_data: dict[str, Any]
    lifecycle: Lifecycle
    revision: int
    use_promo: bool
    randomize_players: bool
    engine_version: str
    created_at: float
    updated_at: float


@dataclass(slots=True)
class PanelRecord:
    game_id: int
    chat_id: int
    message_id: int | None
    view: UiState
    desired_revision: int = 1
    rendered_revision: int = 0
    content_hash: str | None = None


@dataclass(slots=True)
class Notice:
    kind: str
    args: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class OutboxRecord:
    outbox_id: int
    game_id: int
    chat_id: int
    notices: list[Notice]
    attempts: int
    available_at: float


@dataclass(slots=True)
class ActionOutcome:
    ok: bool
    game_id: int | None
    revision: int = 0
    changed: bool = False
    errors: list[Notice] = field(default_factory=list)
