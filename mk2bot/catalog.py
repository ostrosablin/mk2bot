from __future__ import annotations

from collections import Counter
from html import escape
from typing import Iterable, Sequence, TypeVar

from mk2lib.cards import Card, Establishment, Landmark
from mk2lib.const import ActivationOrder, LandmarkKind
from mk2lib.effects import (
    EarnFromActivePlayer,
    EarnFromBank,
    EarnFromBankCombo,
    ExchangeEstablishments,
    TakeFromAllOpponents,
    TakeHalfIfElevenOrMore,
)
from mk2lib.game import MachiKoroGame
from mk2lib.player import Player

from .i18n import Translator


TURN_ORDER_ICONS = {
    ActivationOrder.OTHER_TURN: "🟥",
    ActivationOrder.ANY_TURN: "🟦",
    ActivationOrder.OWN_TURN: "🟩",
    ActivationOrder.OWN_TURN_MAJOR: "🟪",
}

LANDMARK_KIND_ICONS = {
    LandmarkKind.ANY_TURN_INFINITE: "🧡",
    LandmarkKind.OWN_TURN_ONCE: "🩵",
    LandmarkKind.OWN_TURN_INFINITE: "💜",
    LandmarkKind.OWN_TURN_INSTAWIN: "❤️",
}

CATEGORY_ICONS = {
    "food": "☕️",
    "shop": "🏪",
    "gear": "⚙️",
    "agriculture": "🌾",
    "flower": "🌷",
    "fruit": "🍎",
    "major": "🏛",
    "combo": "💥",
}

LANDMARK_ICONS = {
    "publisher": "🖨️",
    "airport": "✈️",
    "museum": "🖼️",
    "exhibit_hall": "🗿",
    "temple": "⛩️",
    "tv_station": "📺",
    "loan_office": "🏦",
    "park": "🌳",
    "tech_startup": "💻",
    "french_restaurant": "🍷",
    "shopping_mall": "🛍️",
    "launch_pad": "🚀",
    "soda_bottling_plant": "🥤",
    "charterhouse": "🚛",
    "radio_tower": "🗼",
    "amusement_park": "🎡",
    "private_club": "🎩",
    "forge": "🏭",
    "city_hall": "🏛️",
    "renovation_company": "🧹",
    "farmers_market": "🧺",
    "moving_company": "📦",
    "observatory": "🔭",
}

PROMO_CARDS = {"private_club", "city_hall", "renovation_company"}

CARD_NAMES = {
    "wheat_field": "Wheat Field",
    "sushi_bar": "Sushi Bar",
    "business_center": "Business Center",
    "flower_shop": "Flower Shop",
    "cafe": "Cafe",
    "bakery": "Bakery",
    "flower_garden": "Flower Garden",
    "vineyard": "Vineyard",
    "forest": "Forest",
    "convenience_store": "Convenience Store",
    "corn_field": "Corn Field",
    "food_warehouse": "Food Warehouse",
    "family_restaurant": "Family Restaurant",
    "shopping_district": "Shopping District",
    "hamburger_stand": "Hamburger Stand",
    "furniture_factory": "Furniture Factory",
    "stadium": "Stadium",
    "winery": "Winery",
    "apple_orchard": "Apple Orchard",
    "mine": "Mine",
    "publisher": "Publisher",
    "airport": "Airport",
    "museum": "Museum",
    "exhibit_hall": "Exhibit Hall",
    "temple": "Temple",
    "tv_station": "TV Station",
    "loan_office": "Loan Office",
    "park": "Park",
    "tech_startup": "Tech Startup",
    "french_restaurant": "French Restaurant",
    "shopping_mall": "Shopping Mall",
    "launch_pad": "Launch Pad",
    "soda_bottling_plant": "Soda Bottling Plant",
    "charterhouse": "Charterhouse",
    "radio_tower": "Radio Tower",
    "amusement_park": "Amusement Park",
    "private_club": "Private Club",
    "forge": "Forge",
    "city_hall": "City Hall",
    "renovation_company": "Renovation Company",
    "farmers_market": "Farmers Market",
    "moving_company": "Moving Company",
    "observatory": "Observatory",
}

LANDMARK_EFFECTS = {
    "publisher": "👥💰1×🏪",
    "airport": "⏭️🏗️:🏦💰5",
    "museum": "👥💰3×🏛",
    "exhibit_hall": "½👥💰≥11",
    "temple": "🎲🎲=:👥💰2",
    "tv_station": "👥💰1×☕️",
    "loan_office": "🏛💵−2",
    "park": "🌍💰⚖️",
    "tech_startup": "🎲12:🏦💰8",
    "french_restaurant": "👥💰2",
    "shopping_mall": "🏪💰+1",
    "launch_pad": "🏆",
    "soda_bottling_plant": "☕️💰+1",
    "charterhouse": "2🎲·∅💰:🏦💰3",
    "radio_tower": "🔂",
    "amusement_park": "🎲🎲=:🔂",
    "private_club": "👥(🏛=2):💰5",
    "forge": "⚙️💰+1",
    "city_hall": "1🎲·∅💰:🏦💰2",
    "renovation_company": "🎲6:🏦💰1×☕️",
    "farmers_market": "🌾💰+1",
    "moving_company": "🎲🎲=:🃏➡️◀️👤",
    "observatory": "🚀💵−5",
}

LANDMARK_DESCRIPTIONS = {
    "publisher": "Once when built: take 1 coin from each opponent for each of their 🏪 establishments.",
    "airport": "All players: whenever you skip construction, including when you cannot afford anything, earn 5 coins from the bank.",
    "museum": "Once when built: take 3 coins from each opponent for each of their landmarks.",
    "exhibit_hall": "Once when built: take half of their coins, rounded down, from each opponent who has at least 11 coins.",
    "temple": "All players: when you roll a double, take 2 coins from each opponent.",
    "tv_station": "Once when built: take 1 coin from each opponent for each of their ☕️ establishments.",
    "loan_office": "Only you: your landmarks cost 2 fewer coins. Build this only if you are the only player without landmarks.",
    "park": "Once when built: pool all players' coins and distribute them evenly. The bank adds coins to round each share up.",
    "tech_startup": "All players: when you roll a total of 12, earn 8 coins from the bank.",
    "french_restaurant": "Once when built: take 2 coins from each opponent.",
    "shopping_mall": "All players: each of your 🏪 establishments earns 1 additional coin when it activates.",
    "launch_pad": "You win immediately after building this landmark.",
    "soda_bottling_plant": "All players: each of your ☕️ establishments earns 1 additional coin when it activates.",
    "charterhouse": "All players: if you roll two dice and earn no coins, earn 3 coins from the bank.",
    "radio_tower": "Once when built: take an extra turn after this one. Extra turns do not stack.",
    "amusement_park": "All players: when you roll a double, take an extra turn after this one. Extra turns do not stack.",
    "private_club": "Once when built: take 5 coins from each opponent who has exactly two landmarks.",
    "forge": "All players: each of your ⚙️ establishments earns 1 additional coin when it activates.",
    "city_hall": "All players: if you roll one die and earn no coins, earn 2 coins from the bank.",
    "renovation_company": "All players: when you roll a total of 6, earn 1 coin from the bank for each of your ☕️ establishments.",
    "farmers_market": "All players: each of your 🌾 establishments earns 1 additional coin when it activates.",
    "moving_company": "All players: when you roll a double, you must give one of your establishments to the previous player.",
    "observatory": "All players: your Launch Pad costs 5 fewer coins. This discount stacks with Loan Office.",
}

DICE_FACES = ("", "⚀", "⚁", "⚂", "⚃", "⚄", "⚅")
T = TypeVar("T")


def place_label(place: int, last_place: int) -> str:
    if place == 1:
        icon = "🥇"
    elif place == last_place:
        icon = "🍭"
    else:
        icon = {2: "🥈", 3: "🥉"}.get(place, "🍭")
    return f"{icon} {place}."


def card_name(card: Card | str, translator: Translator) -> str:
    name = card if isinstance(card, str) else card.name
    return translator.gettext(CARD_NAMES.get(name, name.replace("_", " ").title()))


def activation_text(card: Establishment) -> str:
    first = min(card.activation_numbers)
    last = max(card.activation_numbers)
    return str(first) if first == last else f"{first}-{last}"


def compact_card_label(
    card: Card, translator: Translator, quantity: int = 1
) -> str:
    count = f" ×{quantity}" if quantity > 1 else ""
    if isinstance(card, Establishment):
        icons = f"{TURN_ORDER_ICONS[card.order]}{CATEGORY_ICONS[card.category]}"
        return (
            f"{icons} {card_name(card, translator)}{count} · "
            f"🎲{activation_text(card)}"
        )
    if isinstance(card, Landmark):
        icons = f"{LANDMARK_KIND_ICONS[card.kind]}{LANDMARK_ICONS[card.name]}"
        return f"{icons} {card_name(card, translator)}{count}"
    raise TypeError(f"Unsupported card: {card!r}")


def establishment_effect(card: Establishment) -> str:
    effect = card.effect
    if isinstance(effect, EarnFromBank):
        return f"🏦💰{effect.income}"
    if isinstance(effect, EarnFromActivePlayer):
        return f"👤💰{effect.amount}"
    if isinstance(effect, EarnFromBankCombo):
        return f"🏦💰{effect.income}×{CATEGORY_ICONS[effect.category.value]}"
    if isinstance(effect, ExchangeEstablishments):
        return "👤🃏🔁🃏👥"
    if isinstance(effect, TakeHalfIfElevenOrMore):
        return "½👥💰≥11"
    if isinstance(effect, TakeFromAllOpponents):
        return f"👥💰{effect.amount}"
    raise TypeError(f"Unsupported establishment effect: {effect!r}")


def effect_representation(card: Card) -> str:
    if isinstance(card, Establishment):
        return establishment_effect(card)
    if isinstance(card, Landmark):
        return LANDMARK_EFFECTS[card.name]
    raise TypeError(f"Unsupported card: {card!r}")


def _landmark_price(
    card: Landmark, game: MachiKoroGame | None, buyer: Player | None
) -> str:
    prices = ["—" if price is None else str(price) for price in card.cost]
    current_index = len(buyer.landmarks) if buyer is not None else None
    if current_index is not None and current_index < len(prices):
        prices[current_index] = f"▸{prices[current_index]}"
    rendered = "/".join(prices)
    if game is not None and buyer is not None and current_index is not None:
        actual = card.get_real_price(game, buyer)
        base = card.cost[current_index] if current_index < len(card.cost) else None
        if actual is not None and actual != base:
            rendered += f"={actual}"
    return rendered


def format_card(
    card: Card,
    translator: Translator,
    quantity: int = 1,
    include_cost: bool = True,
    game: MachiKoroGame | None = None,
    buyer: Player | None = None,
) -> str:
    promo = "✨" if isinstance(card, Landmark) and card.name in PROMO_CARDS else ""
    count = f" ×{quantity}" if quantity > 1 else ""
    title = f"{promo}{card_name(card, translator)}{count}"
    effect = effect_representation(card)
    if isinstance(card, Establishment):
        roll = activation_text(card)
        price = f" 💵{card.cost}" if include_cost else ""
        return (
            f"{title}\n{TURN_ORDER_ICONS[card.order]}{CATEGORY_ICONS[card.category]}"
            f"{price} 🎲{roll:<5}→{effect}"
        )
    kind = LANDMARK_KIND_ICONS[card.kind]
    icon = LANDMARK_ICONS[card.name]
    price = f" 💶{_landmark_price(card, game, buyer)}" if include_cost else ""
    return f"{title}\n{kind}{icon}{price} →{effect}"


def format_card_block(
    cards: Iterable[tuple[Card, int]],
    translator: Translator,
    include_cost: bool = True,
    game: MachiKoroGame | None = None,
    buyer: Player | None = None,
) -> str:
    content = "\n".join(
        format_card(card, translator, quantity, include_cost, game, buyer)
        for card, quantity in cards
    )
    return f"<pre>{escape(content)}</pre>"


def grouped_city_cards(
    player: Player, category: str
) -> list[tuple[Card, int]]:
    source: list[Card]
    if category == "landmarks":
        source = list(player.landmarks)
    else:
        source = [
            card
            for card in player.establishments
            if (min(card.activation_numbers) <= 6) == (category == "low")
        ]
    counts = Counter(card.name for card in source)
    first_cards = {card.name: card for card in source}
    return sorted(
        ((first_cards[name], count) for name, count in counts.items()),
        key=lambda item: (
            min(item[0].activation_numbers)
            if isinstance(item[0], Establishment)
            else 99,
            item[0].name,
        ),
    )


def paginate(items: Sequence[T], page: int, page_size: int = 5) -> tuple[list[T], int, int]:
    pages = max(1, (len(items) + page_size - 1) // page_size)
    current = max(0, min(page, pages - 1))
    start = current * page_size
    return list(items[start : start + page_size]), current, pages


def full_description(card: Card, translator: Translator) -> str:
    if isinstance(card, Landmark):
        return translator.gettext(LANDMARK_DESCRIPTIONS[card.name])
    effect = card.effect
    if isinstance(effect, EarnFromBank):
        return translator.gettext(
            "Earn {amount} coins from the bank.", amount=effect.income
        )
    if isinstance(effect, EarnFromActivePlayer):
        return translator.gettext(
            "Take {amount} coins from the active player.", amount=effect.amount
        )
    if isinstance(effect, EarnFromBankCombo):
        return translator.gettext(
            "Earn {amount} coins from the bank for each of your establishments with the {icon} symbol.",
            amount=effect.income,
            icon=CATEGORY_ICONS[effect.category.value],
        )
    if isinstance(effect, ExchangeEstablishments):
        return translator.gettext(
            "You may exchange one of your establishments for one establishment of another player. You may skip all remaining exchanges."
        )
    if isinstance(effect, TakeHalfIfElevenOrMore):
        return translator.gettext(
            "Take half of their coins, rounded down, from each opponent who has at least 11 coins."
        )
    if isinstance(effect, TakeFromAllOpponents):
        return translator.gettext(
            "Take {amount} coins from each opponent.", amount=effect.amount
        )
    raise TypeError(f"Unsupported effect: {effect!r}")


def activation_description(card: Establishment, translator: Translator) -> str:
    messages = {
        ActivationOrder.OTHER_TURN: "Activates during opponents' turns.",
        ActivationOrder.ANY_TURN: "Activates during any player's turn.",
        ActivationOrder.OWN_TURN: "Activates during your turn.",
        ActivationOrder.OWN_TURN_MAJOR: "Activates during your turn, after blue and green establishments.",
    }
    return translator.gettext(messages[card.order])
