from __future__ import annotations

from dataclasses import replace

import pytest
from mk2lib.game import MachiKoroGame
from mk2lib.mk2deck import ALL_CARDS

from mk2bot.catalog import (
    card_name,
    format_card,
    full_description,
    grouped_city_cards,
    paginate,
)
from mk2bot.i18n import Localizer
from mk2bot.keyboards import Action, GameCallback


@pytest.fixture(scope="module")
def localizer() -> Localizer:
    return Localizer()


@pytest.mark.parametrize("locale", ["en", "ru"])
@pytest.mark.parametrize("card_id", list(ALL_CARDS))
def test_all_cards_have_compact_localized_rendering(
    localizer: Localizer, locale: str, card_id: str
) -> None:
    translator = localizer.translator(locale)
    card = ALL_CARDS[card_id]
    rendered = format_card(card, translator, quantity=2)
    lines = rendered.splitlines()
    assert len(lines) == 2
    assert "×2" in lines[0]
    assert "→" in lines[1]
    assert full_description(card, translator)
    assert len(lines[1]) <= 45


def test_card_names_and_activation_ranges(localizer: Localizer) -> None:
    russian = localizer.translator("ru")
    english = localizer.translator("en")
    assert card_name("family_restaurant", russian) == "Ресторан"
    assert card_name("family_restaurant", english) == "Family Restaurant"
    restaurant = format_card(ALL_CARDS["family_restaurant"], english)
    burger = format_card(ALL_CARDS["hamburger_stand"], english)
    assert "🎲9-10" in restaurant
    assert "🎲8" in burger
    assert restaurant.splitlines()[1].index("→") == burger.splitlines()[1].index("→")
    assert "🏦💰6" in format_card(ALL_CARDS["mine"], english)


def test_landmark_dynamic_price_and_discounts(localizer: Localizer) -> None:
    game = MachiKoroGame(1)
    buyer = game.players[0]
    buyer.have_loan_office = True
    game.active_effects.clear()
    launch_pad = ALL_CARDS["launch_pad"]
    observatory = ALL_CARDS["observatory"]
    observatory.effect.trigger(game, observatory, buyer, buyer)
    rendered = format_card(
        launch_pad, localizer.translator("en"), game=game, buyer=buyer
    )
    assert "▸45/38/25=38" in rendered


def test_city_grouping_and_pagination() -> None:
    game = MachiKoroGame(1)
    player = game.players[0]
    for name in ("cafe", "cafe", "bakery", "mine", "mine"):
        player.add_card(replace(ALL_CARDS[name], quantity=1))
    low = grouped_city_cards(player, "low")
    high = grouped_city_cards(player, "high")
    assert [(card.name, count) for card, count in low] == [("bakery", 1), ("cafe", 2)]
    assert [(card.name, count) for card, count in high] == [("mine", 2)]
    page, current, pages = paginate(list(range(12)), 99)
    assert current == 2
    assert pages == 3
    assert page == [10, 11]


def test_callback_data_fits_telegram_limit() -> None:
    for card_id in ALL_CARDS:
        packed = GameCallback(
            action=Action.BUILD.value,
            game_id=2**31 - 1,
            revision=2**31 - 1,
            value=card_id,
        ).pack()
        assert len(packed.encode("utf-8")) <= 64
        assert GameCallback.unpack(packed).value == card_id
    kick = GameCallback(
        action=Action.CONFIRM.value,
        game_id=2**31 - 1,
        revision=2**31 - 1,
        value="kick.9223372036854775807",
    ).pack()
    assert len(kick.encode("utf-8")) <= 64
    assert GameCallback.unpack(kick).value == "kick.9223372036854775807"


def test_russian_ui_and_plural_forms(localizer: Localizer) -> None:
    translator = localizer.translator("ru")
    assert translator.gettext("🛒 Market") == "🛒 Рынок"
    assert translator.gettext("🎲🎲 2 dice") == "🎲🎲 2 кубика"
    translated = translator.ngettext(
        "Only the administrator can do this. Retry in {n} minute.",
        "Only the administrator can do this. Retry in {n} minutes.",
        2,
    )
    assert translated.endswith("2 минуты.")
