from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from mk2lib.cards import Establishment
from mk2lib.const import ActivationOrder
from mk2lib.effects import EarnFromActivePlayer, EarnFromBank, EarnFromBankCombo
from mk2lib.game import MachiKoroGame
from mk2lib.mk2deck import ALL_CARDS
from mk2lib.player import Player

from .dice import dice_outcomes
from .state import PublicMarket


class Strategy(StrEnum):
    BALANCED = "balanced"
    ECONOMIC_ENGINE = "economic_engine"
    COMBO_ENGINE = "combo_engine"
    FOOD_ATTACK = "food_attack"
    LANDMARK_RUSH = "landmark_rush"
    LAUNCH_PAD_RUSH = "launch_pad_rush"


@dataclass(frozen=True, slots=True)
class StrategyProfile:
    player_id: int
    primary: Strategy
    economic_power: float
    combo_synergy: float
    food_pressure: float
    landmark_rush: float
    launch_pad_rush: float


def _mixed_activation_probability(number: int) -> float:
    single = sum(
        outcome.probability
        for outcome in dice_outcomes(False)
        if outcome.total == number
    )
    double = sum(
        outcome.probability
        for outcome in dice_outcomes(True)
        if outcome.total == number
    )
    return (single + double) / 2


def _card_power(
    game: MachiKoroGame, owner: Player, card: Establishment
) -> float:
    effect = card.effect
    probability = sum(
        _mixed_activation_probability(number) for number in card.activation_numbers
    )
    if isinstance(effect, EarnFromBank):
        return float(probability * (effect.income + game.get_gain_modifier(card)))
    if isinstance(effect, EarnFromActivePlayer):
        return float(probability * (effect.amount + game.get_gain_modifier(card)))
    if isinstance(effect, EarnFromBankCombo):
        return float(
            probability * effect.income * owner.count_cards_by_category(effect.category)
        )
    return float(probability * card.cost)


def infer_strategy(
    game: MachiKoroGame,
    player: Player,
    public_market: PublicMarket | None = None,
) -> StrategyProfile:
    market = public_market or PublicMarket.from_game(game)
    economic_power = sum(
        _card_power(game, player, card) for card in player.establishments
    )
    food_pressure = sum(
        _card_power(game, player, card)
        for card in player.establishments
        if card.order == ActivationOrder.OTHER_TURN
    )
    combo_synergy = sum(
        _card_power(game, player, card)
        for card in player.establishments
        if isinstance(card.effect, EarnFromBankCombo)
    )
    prices = []
    for name in market.landmark_names:
        card = ALL_CARDS[name]
        price = card.get_real_price(game, player)
        if price is not None and name != "launch_pad":
            prices.append(price)
    readiness = 0.0
    if prices:
        readiness = min(1.0, player.coins / max(1, min(prices)))
    landmark_rush = len(player.landmarks) / 3 + readiness * 0.45
    launch_pad_rush = 0.0
    if "launch_pad" in market.landmark_names:
        launch_price = ALL_CARDS["launch_pad"].get_real_price(game, player)
        if launch_price is not None:
            launch_pad_rush = min(1.0, player.coins / max(1, launch_price))
            launch_pad_rush *= 0.65 + 0.35 * min(1, len(player.landmarks) / 2)
    candidates = {
        Strategy.ECONOMIC_ENGINE: economic_power / 3,
        Strategy.COMBO_ENGINE: combo_synergy / 2,
        Strategy.FOOD_ATTACK: food_pressure / 2,
        Strategy.LANDMARK_RUSH: landmark_rush,
        Strategy.LAUNCH_PAD_RUSH: launch_pad_rush,
    }
    primary = max(candidates, key=lambda strategy: candidates[strategy])
    if candidates[primary] < 0.2:
        primary = Strategy.BALANCED
    return StrategyProfile(
        player.player_id,
        primary,
        economic_power,
        combo_synergy,
        food_pressure,
        landmark_rush,
        launch_pad_rush,
    )
