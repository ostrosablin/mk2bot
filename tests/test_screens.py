from __future__ import annotations

from dataclasses import replace

import pytest
from mk2lib.const import GameState
from mk2lib.mk2deck import ALL_CARDS

from mk2bot.catalog import compact_card_label
from mk2bot.i18n import Localizer
from mk2bot.keyboards import Action, GameCallback
from mk2bot.models import DeckCategory, PlayerIdentity, Screen, UiState
from mk2bot.screens import PanelRenderer
from mk2bot.service import GameService, Snapshot


async def started_snapshot(
    service: GameService, alice: PlayerIdentity, bob: PlayerIdentity
) -> Snapshot:
    created = await service.create_lobby(-100, alice)
    assert created.ok and created.game_id is not None
    joined = await service.join(-100, bob, created.game_id, created.revision)
    assert joined.ok
    started = await service.start(-100, alice, created.game_id, joined.revision)
    assert started.ok
    snapshot = await service.snapshot(created.game_id)
    assert snapshot is not None
    snapshot.game.players[snapshot.game.current_player].initial_build_turns = 0
    return snapshot


def renderer() -> PanelRenderer:
    return PanelRenderer(Localizer(), "https://example.com/rules")


@pytest.mark.asyncio
async def test_roll_market_info_buttons_include_card_names(
    service: GameService, alice: PlayerIdentity, bob: PlayerIdentity
) -> None:
    snapshot = await started_snapshot(service, alice, bob)
    snapshot.game.state = GameState.ON_ROLL
    snapshot.panel.view.screen = Screen.MARKET

    rendered = renderer().render(snapshot)
    buttons = [
        button
        for row in rendered.reply_markup.inline_keyboard
        for button in row
        if button.callback_data
        and GameCallback.unpack(button.callback_data).action == Action.CARD.value
    ]
    market = snapshot.game.market
    assert market is not None
    translator = Localizer().translator(snapshot.locale)
    expected = {
        f"ℹ️ {compact_card_label(card, translator)}"
        for card in market.dealt_low.values()
    }

    assert len(buttons) == 5
    assert {button.text for button in buttons} == expected


@pytest.mark.asyncio
async def test_all_status_phases_are_translated(
    service: GameService, alice: PlayerIdentity, bob: PlayerIdentity
) -> None:
    snapshot = await started_snapshot(service, alice, bob)
    snapshot.locale = "ru"
    snapshot.panel.view.screen = Screen.STATUS
    phases = {
        GameState.ON_ROLL: "🎲 Бросьте кубики",
        GameState.ON_BUILD: "🏗️ Постройте одну карту или пропустите",
        GameState.ON_ESTABLISHMENT_EXCHANGE: "🔁 Обмен предприятиями",
        GameState.ON_ESTABLISHMENT_GIVE: "📦 Передача предприятия",
    }

    for state, expected in phases.items():
        snapshot.game.state = state
        rendered = renderer().render(snapshot)
        assert f"<b>{expected}</b>" in rendered.text


@pytest.mark.asyncio
async def test_results_panel_replaces_silver_with_lollipop_for_two_players(
    service: GameService, alice: PlayerIdentity, bob: PlayerIdentity
) -> None:
    snapshot = await started_snapshot(service, alice, bob)
    snapshot.game.player_map[alice.user_id].have_launch_pad = True
    snapshot.game.state = GameState.FINISHED
    snapshot.panel.view.screen = Screen.RESULTS

    rendered = renderer().render(snapshot)

    assert "🥇 1. Alice" in rendered.text
    assert "🍭 2. Bob" in rendered.text
    assert "🥈" not in rendered.text


@pytest.mark.asyncio
async def test_panel_names_are_not_user_mentions(
    service: GameService, alice: PlayerIdentity, bob: PlayerIdentity
) -> None:
    snapshot = await started_snapshot(service, alice, bob)

    for screen in (Screen.STATUS, Screen.MARKET, Screen.CITY, Screen.PLAYERS):
        snapshot.panel.view.screen = screen
        rendered = renderer().render(snapshot)
        assert "tg://user" not in rendered.text
        assert "<a href=" not in rendered.text


@pytest.mark.asyncio
async def test_build_market_uses_full_width_compact_purchase_buttons(
    service: GameService, alice: PlayerIdentity, bob: PlayerIdentity
) -> None:
    snapshot = await started_snapshot(service, alice, bob)
    snapshot.panel.view.screen = Screen.MARKET
    snapshot.panel.view.details_mode = False

    rendered = renderer().render(snapshot)
    build_rows = [
        row
        for row in rendered.reply_markup.inline_keyboard
        if any(
            button.callback_data
            and GameCallback.unpack(button.callback_data).action == Action.BUILD.value
            for button in row
        )
    ]
    mode_buttons = [
        button
        for row in rendered.reply_markup.inline_keyboard
        for button in row
        if button.callback_data
        and GameCallback.unpack(button.callback_data).action == Action.DETAILS_MODE.value
    ]
    market = snapshot.game.market
    assert market is not None
    current = snapshot.game.players[snapshot.game.current_player]
    translator = Localizer().translator(snapshot.locale)
    expected = {
        f"🏗️ {compact_card_label(card, translator)} · "
        f"💵{card.get_real_price(snapshot.game, current)}"
        for card in market.dealt_low.values()
    }

    assert len(build_rows) == 5
    assert all(len(row) == 1 for row in build_rows)
    assert {row[0].text for row in build_rows} == expected
    assert len(mode_buttons) == 1
    assert mode_buttons[0].text == "📖"


@pytest.mark.asyncio
async def test_landmark_purchase_button_has_icon_and_discounted_price(
    service: GameService, alice: PlayerIdentity, bob: PlayerIdentity
) -> None:
    snapshot = await started_snapshot(service, alice, bob)
    market = snapshot.game.market
    assert market is not None
    market.dealt_landmarks = {
        "airport": replace(ALL_CARDS["airport"], quantity=1)
    }
    current = snapshot.game.players[snapshot.game.current_player]
    current.have_loan_office = True
    current.coins = 100
    snapshot.panel.view.screen = Screen.MARKET
    snapshot.panel.view.category = DeckCategory.LANDMARKS

    rendered = renderer().render(snapshot)
    build_rows = [
        row
        for row in rendered.reply_markup.inline_keyboard
        if any(
            button.callback_data
            and GameCallback.unpack(button.callback_data).action == Action.BUILD.value
            for button in row
        )
    ]

    assert len(build_rows) == 1
    assert len(build_rows[0]) == 1
    assert build_rows[0][0].text == "🏗️ 🧡✈️ Airport · 💵10"


@pytest.mark.asyncio
async def test_details_mode_survives_navigation_and_resets_next_turn(
    service: GameService, alice: PlayerIdentity, bob: PlayerIdentity
) -> None:
    snapshot = await started_snapshot(service, alice, bob)
    game_id = snapshot.record.game_id
    outcome = await service.navigate(-100, alice, game_id, "details_mode")
    assert outcome.ok
    outcome = await service.navigate(-100, alice, game_id, "category", "landmarks")
    assert outcome.ok

    selected = await service.snapshot(game_id)
    assert selected is not None
    assert selected.panel.view.details_mode
    assert selected.panel.view.category == DeckCategory.LANDMARKS
    market = selected.game.market
    assert market is not None
    card_id = next(iter(market.dealt_landmarks))
    await service.navigate(-100, alice, game_id, "card", card_id)
    await service.navigate(-100, alice, game_id, "back")

    returned = await service.snapshot(game_id)
    assert returned is not None
    assert returned.panel.view.screen == Screen.MARKET
    assert returned.panel.view.category == DeckCategory.LANDMARKS
    assert returned.panel.view.details_mode
    rendered = renderer().render(returned)
    info_rows = [
        row
        for row in rendered.reply_markup.inline_keyboard
        if any(
            button.callback_data
            and GameCallback.unpack(button.callback_data).action == Action.CARD.value
            for button in row
        )
    ]
    assert len(info_rows) == 5
    assert all(len(row) == 1 for row in info_rows)
    assert all(row[0].text.startswith("ℹ️ ") for row in info_rows)
    assert all("💵" not in row[0].text for row in info_rows)

    identities = {alice.user_id: alice, bob.user_id: bob}
    current_id = returned.game.players[returned.game.current_player].player_id
    built = await service.build(
        -100, identities[current_id], game_id, returned.record.revision, None
    )
    assert built.ok
    after_turn = await service.snapshot(game_id)
    assert after_turn is not None
    assert not after_turn.panel.view.details_mode


def test_details_mode_ui_state_is_backward_compatible() -> None:
    state = UiState(details_mode=True)
    serialized = state.serialize()
    assert UiState.deserialize(serialized).details_mode
    del serialized["details_mode"]
    assert not UiState.deserialize(serialized).details_mode
    serialized["market_details"] = True
    assert UiState.deserialize(serialized).details_mode


@pytest.mark.asyncio
async def test_primary_navigation_marks_active_section(
    service: GameService, alice: PlayerIdentity, bob: PlayerIdentity
) -> None:
    snapshot = await started_snapshot(service, alice, bob)
    snapshot.locale = "ru"
    translator = Localizer().translator("ru")
    cases = (
        (Screen.MARKET, "🛒 Market"),
        (Screen.CITY, "🏙 City"),
        (Screen.STATUS, "👥 Status"),
        (Screen.PLAYERS, "👥 Status"),
    )

    for screen, label in cases:
        snapshot.panel.view.screen = screen
        snapshot.panel.view.return_screen = None
        rendered = renderer().render(snapshot)
        navigation = rendered.reply_markup.inline_keyboard[0]
        selected = f"▸{translator.gettext(label)}"
        assert sum(button.text == selected for button in navigation) == 1
        assert sum(button.text.startswith("▸") for button in navigation) == 1

    market = snapshot.game.market
    assert market is not None
    snapshot.panel.view.screen = Screen.CARD
    snapshot.panel.view.return_screen = Screen.MARKET
    snapshot.panel.view.card_name = next(iter(market.dealt_low))
    rendered = renderer().render(snapshot)
    navigation = rendered.reply_markup.inline_keyboard[0]
    assert navigation[0].text == "▸🛒 Рынок"
    assert sum(button.text.startswith("▸") for button in navigation) == 1


@pytest.mark.asyncio
async def test_exchange_choices_have_compact_labels_details_and_back(
    service: GameService, alice: PlayerIdentity, bob: PlayerIdentity
) -> None:
    snapshot = await started_snapshot(service, alice, bob)
    game = snapshot.game
    current = game.players[game.current_player]
    opponent = game.players[(game.current_player + 1) % len(game.players)]
    current.exchange_establishments = 1
    current.add_card(replace(ALL_CARDS["cafe"], quantity=1))
    opponent.add_card(replace(ALL_CARDS["mine"], quantity=1))
    game.state = GameState.ON_ESTABLISHMENT_EXCHANGE
    snapshot.panel.view.screen = Screen.EXCHANGE

    rendered = renderer().render(snapshot)
    assert not any(
        button.callback_data
        and GameCallback.unpack(button.callback_data).action == Action.EXCHANGE_BACK.value
        for row in rendered.reply_markup.inline_keyboard
        for button in row
    )

    snapshot.panel.view.exchange_opponent = opponent.player_id
    rendered = renderer().render(snapshot)
    choice_rows = [
        row
        for row in rendered.reply_markup.inline_keyboard
        if any(
            button.callback_data
            and GameCallback.unpack(button.callback_data).action
            == Action.EXCHANGE_TAKEN.value
            for button in row
        )
    ]
    assert len(choice_rows) == 1
    assert len(choice_rows[0]) == 1
    assert choice_rows[0][0].text == "🃏 🟦⚙️ Mine · 🎲11-12"
    assert any(
        button.callback_data
        and GameCallback.unpack(button.callback_data).action == Action.EXCHANGE_BACK.value
        for row in rendered.reply_markup.inline_keyboard
        for button in row
    )

    snapshot.panel.view.details_mode = True
    rendered = renderer().render(snapshot)
    info_rows = [
        row
        for row in rendered.reply_markup.inline_keyboard
        if any(
            button.callback_data
            and GameCallback.unpack(button.callback_data).action == Action.CARD.value
            for button in row
        )
    ]
    assert len(info_rows) == 1
    assert info_rows[0][0].text == "ℹ️ 🟦⚙️ Mine · 🎲11-12"
    assert not any(
        button.callback_data
        and GameCallback.unpack(button.callback_data).action
        == Action.EXCHANGE_TAKEN.value
        for row in rendered.reply_markup.inline_keyboard
        for button in row
    )

    snapshot.panel.view.screen = Screen.CARD
    snapshot.panel.view.return_screen = Screen.EXCHANGE
    snapshot.panel.view.card_name = "mine"
    card_panel = renderer().render(snapshot)
    assert "Mine" in card_panel.text

    snapshot.panel.view.screen = Screen.EXCHANGE
    snapshot.panel.view.return_screen = None
    snapshot.panel.view.card_name = None
    snapshot.panel.view.details_mode = False
    snapshot.panel.view.exchange_taken = "mine"
    rendered = renderer().render(snapshot)
    given_rows = [
        row
        for row in rendered.reply_markup.inline_keyboard
        if any(
            button.callback_data
            and GameCallback.unpack(button.callback_data).action
            == Action.EXCHANGE_GIVEN.value
            for button in row
        )
    ]
    assert len(given_rows) == 1
    assert given_rows[0][0].text == "🃏 🟥☕️ Cafe · 🎲3"
    assert any(
        button.callback_data
        and GameCallback.unpack(button.callback_data).action == Action.EXCHANGE_BACK.value
        for row in rendered.reply_markup.inline_keyboard
        for button in row
    )


@pytest.mark.asyncio
async def test_give_choices_have_compact_labels_and_details_mode(
    service: GameService, alice: PlayerIdentity, bob: PlayerIdentity
) -> None:
    snapshot = await started_snapshot(service, alice, bob)
    current = snapshot.game.players[snapshot.game.current_player]
    current.add_card(replace(ALL_CARDS["cafe"], quantity=1))
    snapshot.game.state = GameState.ON_ESTABLISHMENT_GIVE
    snapshot.panel.view.screen = Screen.GIVE

    rendered = renderer().render(snapshot)
    give_rows = [
        row
        for row in rendered.reply_markup.inline_keyboard
        if any(
            button.callback_data
            and GameCallback.unpack(button.callback_data).action == Action.GIVE.value
            for button in row
        )
    ]
    assert len(give_rows) == 1
    assert len(give_rows[0]) == 1
    assert give_rows[0][0].text == "🃏 🟥☕️ Cafe · 🎲3"

    snapshot.panel.view.details_mode = True
    rendered = renderer().render(snapshot)
    info_rows = [
        row
        for row in rendered.reply_markup.inline_keyboard
        if any(
            button.callback_data
            and GameCallback.unpack(button.callback_data).action == Action.CARD.value
            for button in row
        )
    ]
    assert len(info_rows) == 1
    assert info_rows[0][0].text == "ℹ️ 🟥☕️ Cafe · 🎲3"
    assert not any(
        button.callback_data
        and GameCallback.unpack(button.callback_data).action == Action.GIVE.value
        for row in rendered.reply_markup.inline_keyboard
        for button in row
    )
    mode_buttons = [
        button
        for row in rendered.reply_markup.inline_keyboard
        for button in row
        if button.callback_data
        and GameCallback.unpack(button.callback_data).action == Action.DETAILS_MODE.value
    ]
    assert len(mode_buttons) == 1
    assert mode_buttons[0].text == "🃏"


@pytest.mark.asyncio
async def test_exchange_shows_own_and_opponent_duplicate_counts(
    service: GameService, alice: PlayerIdentity, bob: PlayerIdentity
) -> None:
    snapshot = await started_snapshot(service, alice, bob)
    game = snapshot.game
    current = game.players[game.current_player]
    opponent = game.players[(game.current_player + 1) % len(game.players)]
    current.exchange_establishments = 1
    for _ in range(2):
        current.add_card(replace(ALL_CARDS["cafe"], quantity=1))
    for _ in range(3):
        opponent.add_card(replace(ALL_CARDS["mine"], quantity=1))
    game.state = GameState.ON_ESTABLISHMENT_EXCHANGE
    snapshot.panel.view.screen = Screen.EXCHANGE
    snapshot.panel.view.exchange_opponent = opponent.player_id

    def labels(action: Action) -> list[str]:
        rendered = renderer().render(snapshot)
        return [
            button.text
            for row in rendered.reply_markup.inline_keyboard
            for button in row
            if button.callback_data
            and GameCallback.unpack(button.callback_data).action == action.value
        ]

    assert labels(Action.EXCHANGE_TAKEN) == ["🃏 🟦⚙️ Mine ×3 · 🎲11-12"]
    snapshot.panel.view.details_mode = True
    assert labels(Action.CARD) == ["ℹ️ 🟦⚙️ Mine ×3 · 🎲11-12"]
    snapshot.panel.view.screen = Screen.CARD
    snapshot.panel.view.return_screen = Screen.EXCHANGE
    snapshot.panel.view.card_name = "mine"
    assert "Mine ×3" in renderer().render(snapshot).text

    snapshot.panel.view.screen = Screen.EXCHANGE
    snapshot.panel.view.return_screen = None
    snapshot.panel.view.card_name = None
    snapshot.panel.view.details_mode = False
    snapshot.panel.view.exchange_taken = "mine"
    assert labels(Action.EXCHANGE_GIVEN) == ["🃏 🟥☕️ Cafe ×2 · 🎲3"]
    snapshot.panel.view.details_mode = True
    assert labels(Action.CARD) == ["ℹ️ 🟥☕️ Cafe ×2 · 🎲3"]
    snapshot.panel.view.screen = Screen.CARD
    snapshot.panel.view.return_screen = Screen.EXCHANGE
    snapshot.panel.view.card_name = "cafe"
    assert "Cafe ×2" in renderer().render(snapshot).text


@pytest.mark.asyncio
async def test_give_shows_duplicate_count_on_buttons_and_details(
    service: GameService, alice: PlayerIdentity, bob: PlayerIdentity
) -> None:
    snapshot = await started_snapshot(service, alice, bob)
    current = snapshot.game.players[snapshot.game.current_player]
    for _ in range(2):
        current.add_card(replace(ALL_CARDS["cafe"], quantity=1))
    snapshot.game.state = GameState.ON_ESTABLISHMENT_GIVE
    snapshot.panel.view.screen = Screen.GIVE

    def labels(action: Action) -> list[str]:
        rendered = renderer().render(snapshot)
        return [
            button.text
            for row in rendered.reply_markup.inline_keyboard
            for button in row
            if button.callback_data
            and GameCallback.unpack(button.callback_data).action == action.value
        ]

    assert labels(Action.GIVE) == ["🃏 🟥☕️ Cafe ×2 · 🎲3"]
    snapshot.panel.view.details_mode = True
    assert labels(Action.CARD) == ["ℹ️ 🟥☕️ Cafe ×2 · 🎲3"]
    snapshot.panel.view.screen = Screen.CARD
    snapshot.panel.view.return_screen = Screen.GIVE
    snapshot.panel.view.card_name = "cafe"
    assert "Cafe ×2" in renderer().render(snapshot).text
