from __future__ import annotations

from dataclasses import dataclass

from mk2lib.const import ActivationOrder, Effect, GameState
from mk2lib.effects import (
    EarnFromActivePlayer,
    EarnFromBank,
    EarnFromBankCombo,
    ExchangeEstablishments,
    TakeFromAllOpponents,
    TakeHalfIfElevenOrMore,
)
from mk2lib.game import MachiKoroGame
from mk2lib.mk2deck import ALL_CARDS
from mk2lib.player import Player

from .dice import DiceOutcome, dice_outcomes
from .state import PublicMarket
from .strategy import infer_strategy

WIN_SCORE = 1_000_000.0


@dataclass(frozen=True, slots=True)
class EvaluationWeights:
    horizon: float = 6.0
    first_landmark: float = 145.0
    second_landmark: float = 175.0
    loan_office: float = 16.0
    finish_readiness: float = 110.0
    launch_readiness: float = 32.0
    dual_mode_compensation: bool = True


class PositionEvaluator:
    def __init__(self, weights: EvaluationWeights | None = None) -> None:
        self.weights = weights or EvaluationWeights()

    def evaluate(
        self,
        game: MachiKoroGame,
        perspective_id: int,
        public_market: PublicMarket | None = None,
    ) -> float:
        market = public_market or PublicMarket.from_game(game)
        perspective = game.player_map[perspective_id]
        winners = [player for player in game.players if player.is_winner()]
        if winners or game.state.is_game_ended:
            if perspective in winners:
                return WIN_SCORE
            if winners:
                return -WIN_SCORE
            return 0.0

        turn_deltas = {
            (actor.player_id, dual): self._expected_turn_deltas(game, actor, dual)
            for actor in game.players
            for dual in (False, True)
        }
        modes = {
            actor.player_id: self._preferred_mode(
                actor,
                turn_deltas[actor.player_id, False],
                turn_deltas[actor.player_id, True],
            )
            for actor in game.players
        }
        own_turn_income = {
            actor.player_id: turn_deltas[
                actor.player_id, modes[actor.player_id]
            ][actor.player_id]
            for actor in game.players
        }
        round_income = {
            player.player_id: sum(
                turn_deltas[actor.player_id, modes[actor.player_id]][player.player_id]
                for actor in game.players
            )
            for player in game.players
        }
        values = {
            player.player_id: self._player_value(
                game,
                player,
                market,
                round_income[player.player_id],
                own_turn_income[player.player_id],
            )
            for player in game.players
        }
        opponents = [
            value for player_id, value in values.items() if player_id != perspective_id
        ]
        strongest = max(opponents)
        average = sum(opponents) / len(opponents)
        return values[perspective_id] - (0.65 * strongest + 0.35 * average)

    def _player_value(
        self,
        game: MachiKoroGame,
        player: Player,
        market: PublicMarket,
        round_income: float,
        own_turn_income: float,
    ) -> float:
        landmark_score = self.weights.first_landmark * len(player.landmarks)
        if len(player.landmarks) >= 2:
            landmark_score += self.weights.second_landmark - self.weights.first_landmark
        value: float = (
            player.coins
            + landmark_score
            + self.weights.horizon * round_income
            - self._hoarding_risk(game, player, market)
        )
        if player.have_loan_office:
            value += self.weights.loan_office
        profile = infer_strategy(game, player, market)
        value += self.weights.launch_readiness * profile.launch_pad_rush**2
        if len(player.landmarks) == 2:
            winning_prices = []
            for name in market.landmark_names:
                price = ALL_CARDS[name].get_real_price(game, player)
                if price is not None:
                    winning_prices.append(price)
            if winning_prices:
                target = max(1, min(winning_prices))
                value += self.weights.finish_readiness * min(1, player.coins / target) ** 2
        current = game.players[game.current_player]
        if (
            current is player
            and game.state == GameState.ON_ROLL
            and not player.initial_build_turns
        ):
            value += 3 + 0.5 * max(0.0, own_turn_income)
        return value

    def _hoarding_risk(
        self,
        game: MachiKoroGame,
        player: Player,
        market: PublicMarket,
    ) -> float:
        opponents = [other for other in game.players if other is not player]
        district_count = sum(
            card.name == "shopping_district"
            for opponent in opponents
            for card in opponent.establishments
        )
        activation = 9 / 36
        risk: float = (player.coins // 2) * min(0.75, district_count * activation)
        if player.coins >= 11 and "exhibit_hall" in market.landmark_names:
            affordable = 0
            for opponent in opponents:
                price = ALL_CARDS["exhibit_hall"].get_real_price(game, opponent)
                if price is not None and opponent.coins >= price:
                    affordable += 1
            risk += (player.coins // 2) * min(0.3, affordable * 0.1)
        if "park" in market.landmark_names and game.players:
            average = sum(other.coins for other in game.players) / len(game.players)
            risk += max(0.0, player.coins - average) * 0.06
        if "shopping_district" in market.establishment_counts:
            risk += max(0, player.coins - 10) * 0.025 * len(opponents)
        return risk

    def _preferred_mode(
        self,
        actor: Player,
        single: dict[int, float],
        double: dict[int, float],
    ) -> bool:
        return double[actor.player_id] > single[actor.player_id]

    def _expected_turn_deltas(
        self,
        game: MachiKoroGame,
        actor: Player,
        dual: bool,
    ) -> dict[int, float]:
        totals = {player.player_id: 0.0 for player in game.players}
        for outcome in dice_outcomes(dual):
            deltas = self._outcome_deltas(game, actor, outcome)
            for player_id, delta in deltas.items():
                totals[player_id] += outcome.probability * delta
        return totals

    def _outcome_deltas(
        self,
        game: MachiKoroGame,
        actor: Player,
        outcome: DiceOutcome,
    ) -> dict[int, float]:
        balances = {player.player_id: player.coins for player in game.players}
        deltas = {player.player_id: 0.0 for player in game.players}
        earned = False

        def earn(player: Player, amount: int) -> None:
            nonlocal earned
            if player is actor and amount > 0:
                earned = True
            if amount <= 0:
                return
            balances[player.player_id] += amount
            deltas[player.player_id] += amount

        def transfer(sender: Player, recipient: Player, amount: int) -> None:
            actual = min(balances[sender.player_id], max(0, amount))
            balances[sender.player_id] -= actual
            deltas[sender.player_id] -= actual
            earn(recipient, actual)

        actor_index = game.players.index(actor)
        red_order = [
            game.players[(actor_index - offset) % len(game.players)]
            for offset in range(1, len(game.players))
        ]
        for owner in red_order:
            cards = owner.get_activated_establishments(
                outcome.total, ActivationOrder.OTHER_TURN
            )
            for card in cards:
                if isinstance(card.effect, EarnFromActivePlayer):
                    transfer(
                        actor,
                        owner,
                        card.effect.amount + game.get_gain_modifier(card),
                    )

        forward_order = [
            game.players[(actor_index + offset) % len(game.players)]
            for offset in range(len(game.players))
        ]
        for owner in forward_order:
            orders = [ActivationOrder.ANY_TURN]
            if owner is actor:
                orders.append(ActivationOrder.OWN_TURN)
            for order in orders:
                for card in owner.get_activated_establishments(outcome.total, order):
                    effect = card.effect
                    if isinstance(effect, EarnFromBank):
                        earn(owner, effect.income + game.get_gain_modifier(card))
                    elif isinstance(effect, EarnFromBankCombo):
                        earn(
                            owner,
                            effect.income * owner.count_cards_by_category(effect.category),
                        )

        for card in actor.get_activated_establishments(
            outcome.total, ActivationOrder.OWN_TURN_MAJOR
        ):
            effect = card.effect
            if isinstance(effect, ExchangeEstablishments):
                deltas[actor.player_id] += self._exchange_value(game, actor)
            elif isinstance(effect, TakeFromAllOpponents):
                for opponent in forward_order[1:]:
                    transfer(opponent, actor, effect.amount)
            elif isinstance(effect, TakeHalfIfElevenOrMore):
                for opponent in forward_order[1:]:
                    if balances[opponent.player_id] >= 11:
                        transfer(opponent, actor, balances[opponent.player_id] // 2)

        if outcome.total == 12 and Effect.GET_8_COINS_ON_12_ROLL in game.active_effects:
            earn(actor, 8)
        if (
            outcome.total == 6
            and Effect.GET_COIN_FOR_EACH_FOOD_IF_ROLLED_6 in game.active_effects
        ):
            count = sum(
                card.category == "food" for card in actor.establishments
            )
            if count:
                earn(actor, count)
        if outcome.double and Effect.TAKE_2_COINS_ON_DOUBLE in game.active_effects:
            for opponent in forward_order[1:]:
                transfer(opponent, actor, 2)
        if not earned:
            if self.weights.dual_mode_compensation:
                single_mode = not outcome.dual
                dual_mode = outcome.dual
            else:
                single_mode = not outcome.double
                dual_mode = outcome.double
            if (
                single_mode
                and Effect.NO_EARN_COMPENSATION_ONE_DICE in game.active_effects
            ):
                earn(actor, 2)
            if (
                dual_mode
                and Effect.NO_EARN_COMPENSATION_TWO_DICE in game.active_effects
            ):
                earn(actor, 3)
        return deltas

    def _exchange_value(self, game: MachiKoroGame, actor: Player) -> float:
        if not actor.establishments:
            return 0.0
        opponents = [player for player in game.players if player is not actor]
        if not any(player.establishments for player in opponents):
            return 0.0
        cheapest = min(card.cost for card in actor.establishments)
        best = max(
            card.cost
            for opponent in opponents
            for card in opponent.establishments
        )
        return float(max(0.0, best - cheapest) + 1.0)
