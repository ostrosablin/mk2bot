from __future__ import annotations

import pytest

from mk2lib.const import Effect, GameState
from mk2lib.dice import Dice
from mk2lib.game import MachiKoroGame

from mk2ai import (
    BuildAction,
    EvaluationWeights,
    ExchangeAction,
    GiveAction,
    HeuristicController,
    PositionEvaluator,
    RollAction,
    apply_action,
    clone_game,
)
from mk2ai.dice import DiceOutcome

from .helpers import add_card, card, scored_action, set_decision_state, set_market


def test_flower_shop_is_valued_through_flower_garden_synergy(
    game: MachiKoroGame,
) -> None:
    controller = HeuristicController()
    player = game.players[0]
    player.coins = 5
    set_market(game, low=("bakery", "flower_shop"))
    ranked = controller.rank_actions(game)
    unsupported = scored_action(ranked, BuildAction("flower_shop")).score
    bakery = scored_action(ranked, BuildAction("bakery")).score
    assert bakery > unsupported

    add_card(player, "flower_garden")
    add_card(player, "flower_garden")
    ranked = controller.rank_actions(game)
    supported = scored_action(ranked, BuildAction("flower_shop")).score
    assert supported > unsupported
    assert ranked[0].action == BuildAction("flower_shop")


def test_zero_combo_activation_matches_city_hall_compensation_rules(
    game: MachiKoroGame,
) -> None:
    player = set_decision_state(game, GameState.ON_ROLL)
    add_card(player, "flower_shop")
    game.active_effects[Effect.NO_EARN_COMPENSATION_ONE_DICE] = card("city_hall")
    outcome = DiceOutcome(6, False, False, 1 / 6)
    evaluator = PositionEvaluator()
    estimated = evaluator._outcome_deltas(game, player, outcome)[player.player_id]
    simulated = clone_game(game)
    assert simulated.roll_dice(
        simulated.players[0], dual=False, dice=Dice(6, None)
    )
    actual = simulated.players[0].coins - player.coins
    assert actual == 2
    assert estimated == actual


@pytest.mark.parametrize("dice", [Dice(6, None), Dice(2, 4)])
def test_renovation_without_food_does_not_block_compensation(
    game: MachiKoroGame,
    dice: Dice,
) -> None:
    player = set_decision_state(game, GameState.ON_ROLL)
    game.active_effects[Effect.GET_COIN_FOR_EACH_FOOD_IF_ROLLED_6] = card(
        "renovation_company"
    )
    compensation = (
        Effect.NO_EARN_COMPENSATION_TWO_DICE
        if dice.dual
        else Effect.NO_EARN_COMPENSATION_ONE_DICE
    )
    game.active_effects[compensation] = card(
        "charterhouse" if dice.dual else "city_hall"
    )
    outcome = DiceOutcome(dice.sum, dice.double, dice.dual, 1.0)
    evaluator = PositionEvaluator(
        EvaluationWeights(dual_mode_compensation=True)
    )
    estimated = evaluator._outcome_deltas(game, player, outcome)[player.player_id]
    simulated = clone_game(game)
    assert simulated.roll_dice(simulated.players[0], dual=dice.dual, dice=dice)
    actual = simulated.players[0].coins - player.coins
    assert estimated == actual


@pytest.mark.parametrize(
    "landmark_names",
    [(), ("city_hall",), ("charterhouse",), ("city_hall", "charterhouse")],
)
@pytest.mark.parametrize("dice", [Dice(4, None), Dice(2, 1), Dice(2, 2)])
def test_no_income_compensation_matches_dice_mode_rules(
    game: MachiKoroGame,
    landmark_names: tuple[str, ...],
    dice: Dice,
) -> None:
    player = set_decision_state(game, GameState.ON_ROLL)
    for name in landmark_names:
        effect = (
            Effect.NO_EARN_COMPENSATION_ONE_DICE
            if name == "city_hall"
            else Effect.NO_EARN_COMPENSATION_TWO_DICE
        )
        game.active_effects[effect] = card(name)
    outcome = DiceOutcome(dice.sum, dice.double, dice.dual, 1.0)
    evaluator = PositionEvaluator(
        EvaluationWeights(dual_mode_compensation=True)
    )
    estimated = evaluator._outcome_deltas(game, player, outcome)[player.player_id]
    simulated = clone_game(game)
    assert simulated.roll_dice(simulated.players[0], dual=dice.dual, dice=dice)
    actual = simulated.players[0].coins - player.coins
    assert estimated == actual


def test_single_die_avoids_concentrated_high_red_cards(
    game: MachiKoroGame,
) -> None:
    player = set_decision_state(game, GameState.ON_ROLL)
    opponent = game.players[1]
    player.coins = 20
    add_card(opponent, "sushi_bar")
    for _ in range(3):
        add_card(opponent, "family_restaurant")
        add_card(opponent, "hamburger_stand")
    set_market(game)
    ranked = HeuristicController().rank_actions(game)
    assert ranked[0].action == RollAction(False)
    assert scored_action(ranked, RollAction(False)).score > scored_action(
        ranked, RollAction(True)
    ).score


def test_two_dice_unlock_high_income_engine(game: MachiKoroGame) -> None:
    player = set_decision_state(game, GameState.ON_ROLL)
    player.coins = 10
    add_card(player, "corn_field")
    add_card(player, "mine")
    set_market(game)
    assert HeuristicController().choose_action(game) == RollAction(True)


def test_business_center_takes_engine_card_for_unsupported_combo(
    game: MachiKoroGame,
) -> None:
    player = set_decision_state(
        game, GameState.ON_ESTABLISHMENT_EXCHANGE, dice=Dice(6, None)
    )
    opponent = game.players[1]
    player.exchange_establishments = 1
    add_card(player, "flower_shop")
    add_card(opponent, "forest")
    set_market(game)
    action = HeuristicController().choose_action(game)
    assert action == ExchangeAction(-2, "flower_shop", "forest")


def test_moving_company_accounts_for_recipient_synergy(
    game: MachiKoroGame,
) -> None:
    player = set_decision_state(
        game, GameState.ON_ESTABLISHMENT_GIVE, dice=Dice(2, 2)
    )
    opponent = game.players[1]
    add_card(player, "flower_shop")
    add_card(player, "bakery")
    for _ in range(5):
        add_card(opponent, "flower_garden")
    set_market(game)
    assert HeuristicController().choose_action(game) == GiveAction("bakery")


def test_airport_makes_skipping_a_dead_combo_valuable(
    game: MachiKoroGame,
) -> None:
    player = game.players[0]
    player.coins = 5
    game.active_effects[Effect.SKIP_BUILD_FOR_5_COINS] = card("airport")
    set_market(game, low=("flower_shop",))
    controller = HeuristicController()
    assert controller.choose_action(game) == BuildAction(None)
    simulated = clone_game(game)
    assert apply_action(simulated, BuildAction(None))
    assert simulated.player_map[-1].coins == 10


def test_launch_pad_stacked_discount_is_used_for_immediate_win(
    game: MachiKoroGame,
) -> None:
    player = game.players[0]
    player.coins = 18
    player.have_loan_office = True
    add_card(player, "loan_office")
    add_card(player, "airport")
    game.active_effects[Effect.LAUNCH_PAD_DISCOUNT] = card("observatory")
    set_market(game, landmarks=("launch_pad",))
    assert card("launch_pad").get_real_price(game, player) == 18
    controller = HeuristicController()
    assert controller.choose_action(game) == BuildAction("launch_pad")
    simulated = clone_game(game)
    assert apply_action(simulated, BuildAction("launch_pad"))
    assert simulated.state == GameState.FINISHED
    assert simulated.player_map[-1].is_winner()


def test_evaluation_does_not_read_undealt_card_order(game: MachiKoroGame) -> None:
    player = game.players[0]
    player.coins = 5
    set_market(game, low=("bakery",), high=("forest",))
    first = HeuristicController().rank_actions(game)
    reordered = clone_game(game)
    assert reordered.market is not None
    reordered.market.est_low.reverse()
    reordered.market.est_high.reverse()
    second = HeuristicController().rank_actions(reordered)
    assert first == second


def test_serialized_state_produces_identical_ranking(game: MachiKoroGame) -> None:
    player = game.players[0]
    player.coins = 8
    add_card(player, "flower_garden")
    set_market(game, low=("bakery", "flower_shop"), landmarks=("airport",))
    controller = HeuristicController()
    assert controller.rank_actions(game) == controller.rank_actions(clone_game(game))


def test_noise_is_reproducible_without_changing_ranked_utilities(
    game: MachiKoroGame,
) -> None:
    player = game.players[0]
    player.coins = 5
    set_market(game, low=("bakery", "flower_shop", "vineyard"))
    first = HeuristicController(noise=25, seed=91)
    second = HeuristicController(noise=25, seed=91)
    assert first.rank_actions(game) == second.rank_actions(game)
    assert first.choose_action(game) == second.choose_action(game)
