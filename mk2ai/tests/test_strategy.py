from __future__ import annotations

from mk2lib.const import Effect

from mk2ai import PublicMarket, Strategy, infer_strategy

from .helpers import add_card, card, set_market


def test_combo_strategy_is_visible_from_public_cards(game: MachiKoroGame) -> None:
    player = game.players[0]
    for _ in range(2):
        add_card(player, "flower_garden")
    for _ in range(3):
        add_card(player, "flower_shop")
    profile = infer_strategy(game, player)
    assert profile.primary == Strategy.COMBO_ENGINE
    assert profile.combo_synergy > profile.food_pressure


def test_food_attack_strategy_is_visible_from_public_cards(
    game: MachiKoroGame,
) -> None:
    player = game.players[0]
    for _ in range(4):
        add_card(player, "sushi_bar")
        add_card(player, "cafe")
    profile = infer_strategy(game, player)
    assert profile.primary == Strategy.FOOD_ATTACK
    assert profile.food_pressure > 0


def test_launch_pad_rush_uses_only_visible_market_and_real_price(
    game: MachiKoroGame,
) -> None:
    player = game.players[0]
    player.coins = 18
    player.have_loan_office = True
    add_card(player, "loan_office")
    add_card(player, "airport")
    game.active_effects[Effect.LAUNCH_PAD_DISCOUNT] = card("observatory")
    set_market(game, landmarks=("launch_pad",))
    profile = infer_strategy(game, player, PublicMarket.from_game(game))
    assert profile.primary == Strategy.LAUNCH_PAD_RUSH
    assert profile.launch_pad_rush == 1
