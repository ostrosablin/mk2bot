from __future__ import annotations

from html import escape

import pytest
from mk2lib.cards import Landmark
from mk2lib.game import MachiKoroGame
from mk2lib.mk2deck import ALL_CARDS

from mk2bot.catalog import full_description
from mk2bot.events import drain_events, project_events, render_notice
from mk2bot.i18n import Localizer
from mk2bot.models import Notice


@pytest.mark.parametrize("locale", ["en", "ru"])
@pytest.mark.parametrize("card_id", ["airport", "loan_office"])
def test_landmark_activation_includes_description_and_scope(
    locale: str, card_id: str
) -> None:
    card = ALL_CARDS[card_id]
    assert isinstance(card, Landmark)
    game = MachiKoroGame(1)
    drain_events(game)
    card.effect.trigger(game, card, game.players[0], game.players[0])
    notices, errors = project_events(drain_events(game))
    assert not errors
    assert len(notices) == 1
    translator = Localizer().translator(locale)

    rendered = render_notice(notices[0], translator, {})

    assert escape(full_description(card, translator)) in rendered
    expected_scope = {
        ("airport", "en"): "All players:",
        ("airport", "ru"): "Все игроки:",
        ("loan_office", "en"): "Only you:",
        ("loan_office", "ru"): "Только вы:",
    }[(card_id, locale)]
    assert expected_scope in rendered
    assert "effect activated" not in rendered.lower()
    assert "эффект активирован" not in rendered.lower()


@pytest.mark.parametrize(
    "locale, expected",
    [
        ("en", "💸 Alice → Bob: 2💰 (out of 5) · Cafe"),
        ("ru", "💸 Alice → Bob: 2💰 (из 5) · Кафе"),
    ],
)
def test_money_taken_shows_partial_payment_without_implying_debt(
    locale: str, expected: str
) -> None:
    notice = Notice(
        "money_taken",
        {
            "card_name": "Cafe",
            "from_id": 1,
            "to_id": 2,
            "owed": 5,
            "taken": 2,
        },
    )
    translator = Localizer().translator(locale)

    rendered = render_notice(notice, translator, {1: "Alice", 2: "Bob"})

    assert rendered == expected


@pytest.mark.parametrize(
    "player_count, expected_icons",
    [
        (2, ["🥇", "🍭"]),
        (3, ["🥇", "🥈", "🍭"]),
        (4, ["🥇", "🥈", "🥉", "🍭"]),
        (5, ["🥇", "🥈", "🥉", "🍭", "🍭"]),
    ],
)
def test_final_scores_icons_for_two_to_five_players(
    player_count: int, expected_icons: list[str]
) -> None:
    notice = Notice(
        "final_scores",
        {
            "finished": True,
            "scores": [
                {"place": place, "player_ids": [place]}
                for place in range(1, player_count + 1)
            ],
        },
    )
    translator = Localizer().translator("en")
    names = {place: f"Player {place}" for place in range(1, player_count + 1)}

    lines = render_notice(notice, translator, names).splitlines()[1:]

    assert [line.split()[0] for line in lines] == expected_icons
    assert [line.split()[1] for line in lines] == [
        f"{place}." for place in range(1, player_count + 1)
    ]


def test_final_scores_tied_players_share_place_icon() -> None:
    translator = Localizer().translator("en")
    tied_last = Notice(
        "final_scores",
        {
            "scores": [
                {"place": 1, "player_ids": [1]},
                {"place": 2, "player_ids": [2, 3]},
            ]
        },
    )
    all_tied = Notice(
        "final_scores",
        {"scores": [{"place": 1, "player_ids": [1, 2, 3]}]},
    )

    last_text = render_notice(tied_last, translator, {1: "Alice", 2: "Bob", 3: "Carol"})
    tied_text = render_notice(all_tied, translator, {1: "Alice", 2: "Bob", 3: "Carol"})

    assert "🥇 1. Alice" in last_text
    assert "🍭 2. Bob, Carol" in last_text
    assert "🥈" not in last_text
    assert "🥇 1. Alice, Bob, Carol" in tied_text
    assert "🍭" not in tied_text


@pytest.mark.parametrize("locale", ["en", "ru"])
def test_only_turn_start_contains_escaped_user_mention(locale: str) -> None:
    game = MachiKoroGame(1)
    game.join(2)
    drain_events(game)
    assert game.start(1, randomize_players=False)
    notices, errors = project_events(drain_events(game))
    assert not errors
    translator = Localizer().translator(locale)
    names = {1: "Vitaly <Ostrosablin> & Co", 2: "Bob"}

    rendered = "\n".join(
        render_notice(notice, translator, names) for notice in notices
    )

    expected = (
        '<a href="tg://user?id=1">Vitaly &lt;Ostrosablin&gt; &amp; Co</a>'
    )
    assert expected in rendered
    assert rendered.count("<a href=") == 1
    assert rendered.count("tg://user?id=") == 1


def test_double_roll_suffix_has_no_extra_equals_sign() -> None:
    notice = Notice(
        "dice_rolled",
        {
            "player_id": 1,
            "dice": 3,
            "dice2": 3,
            "sum": 6,
            "double": True,
        },
    )
    rendered = render_notice(
        notice, Localizer().translator("en"), {1: "Alice"}
    )
    assert rendered == "🎲 Alice: ⚂ + ⚂ = 6 · 🎲🎲"
    assert not rendered.endswith("=")
