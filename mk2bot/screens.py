from __future__ import annotations

from dataclasses import dataclass
from html import escape
from time import time

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from mk2lib.cards import Card, Establishment, Landmark
from mk2lib.const import GameState
from mk2lib.game import MachiKoroGame
from mk2lib.mk2deck import ALL_CARDS
from mk2lib.player import Player

from .bots import BotDifficulty, is_bot_id
from .catalog import (
    DICE_FACES,
    activation_description,
    activation_text,
    card_name,
    compact_card_label,
    format_card_block,
    full_description,
    grouped_city_cards,
    paginate,
    place_label,
)
from .i18n import Localizer, Translator
from .keyboards import Action, callback_button
from .models import DeckCategory, Screen, UiState
from .service import Snapshot


Rows = list[list[InlineKeyboardButton]]


@dataclass(slots=True)
class RenderedPanel:
    text: str
    reply_markup: InlineKeyboardMarkup


class PanelRenderer:
    def __init__(self, localizer: Localizer, rules_urls: dict[str, str] | str):
        self.localizer = localizer
        self.rules_urls = (
            {"en": rules_urls, "ru": rules_urls}
            if isinstance(rules_urls, str)
            else rules_urls
        )

    def rules_url(self, locale: str) -> str:
        return self.rules_urls.get(locale, self.rules_urls["en"])

    def private_welcome(self, locale: str) -> RenderedPanel:
        tr = self.localizer.translator(locale)
        rows = [
            [
                callback_button(tr.gettext("🌍 Language"), Action.LANGUAGE),
                InlineKeyboardButton(
                    text=tr.gettext("📖 Rules"), url=self.rules_url(locale)
                ),
            ]
        ]
        return RenderedPanel(
            tr.gettext(
                "Hello! 👋 I'm <b>Machi Koro 2</b> bot.\n"
                "If you want to play with friends, add me to a group first and use 🚀 /start there."
            ),
            InlineKeyboardMarkup(inline_keyboard=rows),
        )

    def private_game(self, locale: str) -> RenderedPanel:
        tr = self.localizer.translator(locale)
        rows = [
            [callback_button(tr.gettext("🏙️ Create lobby"), Action.CREATE)],
            [
                callback_button(tr.gettext("🌍 Language"), Action.LANGUAGE),
                InlineKeyboardButton(
                    text=tr.gettext("📖 Rules"), url=self.rules_url(locale)
                ),
            ],
        ]
        return RenderedPanel(
            tr.gettext(
                "<b>🏙️ Machi Koro 2</b>\n"
                "Create a lobby to play against computer opponents.\n"
                "If you want to play with friends, add me to a group first and use 🚀 /start there."
            ),
            InlineKeyboardMarkup(inline_keyboard=rows),
        )

    def main(self, locale: str) -> RenderedPanel:
        tr = self.localizer.translator(locale)
        rows = [
            [callback_button(tr.gettext("🏙️ Create lobby"), Action.CREATE)],
            [
                callback_button(tr.gettext("🌍 Language"), Action.LANGUAGE),
                InlineKeyboardButton(
                    text=tr.gettext("📖 Rules"), url=self.rules_url(locale)
                ),
            ],
        ]
        return RenderedPanel(
            tr.gettext(
                "<b>🏙️ Machi Koro 2</b>\nCreate a lobby or change the language."
            ),
            InlineKeyboardMarkup(inline_keyboard=rows),
        )

    def language(self, locale: str, snapshot: Snapshot | None = None) -> RenderedPanel:
        tr = self.localizer.translator(locale)
        record = None if snapshot is None else snapshot.record
        rows = [
            [
                callback_button("🇬🇧 English", Action.SET_LANGUAGE, record, "en"),
                callback_button("🇷🇺 Русский", Action.SET_LANGUAGE, record, "ru"),
            ]
        ]
        if snapshot is not None:
            rows.append(
                [callback_button(tr.gettext("◀️ Back"), Action.REFRESH, record)]
            )
        return RenderedPanel(
            tr.gettext("🌍 <b>Choose language</b>"),
            InlineKeyboardMarkup(inline_keyboard=rows),
        )

    def render(self, snapshot: Snapshot) -> RenderedPanel:
        screen = snapshot.panel.view.screen
        if screen == Screen.CONFIRM:
            return self._confirm(snapshot)
        if snapshot.record.lifecycle.value == "lobby" and screen != Screen.PLAYERS:
            return self._lobby(snapshot)
        if screen == Screen.MARKET:
            return self._market(snapshot)
        if screen == Screen.CITY:
            return self._city(snapshot)
        if screen == Screen.PLAYERS:
            return self._players(snapshot)
        if screen == Screen.CARD:
            return self._card(snapshot)
        if screen == Screen.EXCHANGE:
            return self._exchange(snapshot)
        if screen == Screen.GIVE:
            return self._give(snapshot)
        if screen == Screen.RESULTS:
            return self._results(snapshot)
        return self._status(snapshot)

    @staticmethod
    def _name(snapshot: Snapshot, user_id: int) -> str:
        raw = snapshot.names.get(user_id, f"#{user_id}")
        return escape(raw[:24])

    def _tr(self, snapshot: Snapshot) -> Translator:
        return self.localizer.translator(snapshot.locale)

    @staticmethod
    def _current(game: MachiKoroGame) -> Player:
        return game.players[game.current_player]

    def _header(self, snapshot: Snapshot) -> str:
        game = snapshot.game
        current = self._current(game)
        initial = (
            f" · 🏗️{4 - current.initial_build_turns}/3"
            if current.initial_build_turns
            else ""
        )
        dice = ""
        if game.dice is not None:
            first = DICE_FACES[game.dice.dice]
            second = game.dice.dice2
            faces = first if second is None else f"{first}+{DICE_FACES[second]}"
            dice = f"\n🎲 {faces} = {game.dice.sum}"
        return (
            f"🔂 {self._tr(snapshot).gettext('Round {number}', number=game.round)}"
            f" · {self._name(snapshot, current.player_id)}"
            f" · 💰{current.coins} · 🏛{len(current.landmarks)}/3{initial}{dice}"
        )

    def _navigation(self, snapshot: Snapshot) -> Rows:
        record = snapshot.record
        tr = self._tr(snapshot)
        view = snapshot.panel.view
        active_screen = view.screen
        if active_screen == Screen.PLAYERS:
            active_screen = Screen.STATUS
        elif active_screen == Screen.CARD and view.return_screen in (
            Screen.MARKET,
            Screen.CITY,
        ):
            active_screen = view.return_screen
        rows: Rows = [
            [
                callback_button(
                    self._selected(
                        tr.gettext("🛒 Market"), active_screen == Screen.MARKET
                    ),
                    Action.MARKET,
                    record,
                ),
                callback_button(
                    self._selected(tr.gettext("🏙 City"), active_screen == Screen.CITY),
                    Action.CITY,
                    record,
                ),
                callback_button(
                    self._selected(
                        tr.gettext("👥 Status"), active_screen == Screen.STATUS
                    ),
                    Action.STATUS,
                    record,
                ),
            ]
        ]
        if view.screen in (Screen.MARKET, Screen.CITY):
            rows.append(
                [
                    callback_button(
                        self._selected("1–6", view.category == DeckCategory.LOW),
                        Action.CATEGORY,
                        record,
                        DeckCategory.LOW.value,
                    ),
                    callback_button(
                        self._selected("7–12", view.category == DeckCategory.HIGH),
                        Action.CATEGORY,
                        record,
                        DeckCategory.HIGH.value,
                    ),
                    callback_button(
                        self._selected("🏛", view.category == DeckCategory.LANDMARKS),
                        Action.CATEGORY,
                        record,
                        DeckCategory.LANDMARKS.value,
                    ),
                ]
            )
        return rows

    @staticmethod
    def _selected(label: str, selected: bool) -> str:
        return f"▸{label}" if selected else label

    def _turn_actions(self, snapshot: Snapshot) -> Rows:
        game = snapshot.game
        record = snapshot.record
        tr = self._tr(snapshot)
        if game.state == GameState.ON_ROLL:
            return [
                [
                    callback_button(tr.gettext("🎲 1 die"), Action.ROLL1, record),
                    callback_button(tr.gettext("🎲🎲 2 dice"), Action.ROLL2, record),
                ]
            ]
        if game.state == GameState.ON_BUILD:
            return [
                [
                    callback_button(
                        tr.gettext("⏭️ Skip construction"), Action.SKIP_BUILD, record
                    )
                ]
            ]
        return []

    def _utility(self, snapshot: Snapshot) -> Rows:
        record = snapshot.record
        tr = self._tr(snapshot)
        rows: Rows = []
        if snapshot.panel.view.screen == Screen.STATUS:
            management = [
                callback_button(tr.gettext("🚪 Leave"), Action.CONFIRM, record, "leave"),
                callback_button(
                    tr.gettext("👮❌ End game"), Action.CONFIRM, record, "cancel"
                ),
            ]
            rows.append(management)
            rows.append(
                [callback_button(tr.gettext("👥 Cities & players"), Action.PLAYERS, record)]
            )
        controls = []
        view = snapshot.panel.view
        details_screens = {
            Screen.MARKET: GameState.ON_BUILD,
            Screen.EXCHANGE: GameState.ON_ESTABLISHMENT_EXCHANGE,
            Screen.GIVE: GameState.ON_ESTABLISHMENT_GIVE,
        }
        if details_screens.get(view.screen) == snapshot.game.state:
            action_icon = "🏗️" if view.screen == Screen.MARKET else "🃏"
            controls.append(
                callback_button(
                    action_icon if view.details_mode else "📖",
                    Action.DETAILS_MODE,
                    record,
                )
            )
        controls.extend(
            [
                callback_button("🔄", Action.REFRESH, record),
                callback_button("🌍", Action.LANGUAGE, record),
            ]
        )
        rows.append(controls)
        return rows

    def _standard(
        self, snapshot: Snapshot, body: str, content_rows: Rows | None = None
    ) -> RenderedPanel:
        rows = self._navigation(snapshot) + (content_rows or [])
        rows += self._turn_actions(snapshot) + self._utility(snapshot)
        return RenderedPanel(
            f"{self._header(snapshot)}\n\n{body}",
            InlineKeyboardMarkup(inline_keyboard=rows),
        )

    def _lobby(self, snapshot: Snapshot) -> RenderedPanel:
        tr = self._tr(snapshot)
        record = snapshot.record
        game = snapshot.game
        player_lines = []
        for player in game.players:
            marker = (
                "👮 "
                if player.player_id == game.owner_id
                else "" if is_bot_id(player.player_id) else "👤 "
            )
            player_lines.append(
                f"{marker}{self._name(snapshot, player.player_id)}"
            )
        players = "\n".join(player_lines)
        body = tr.gettext(
            "<b>🏙️ Lobby · {count}/5</b>\n{players}\n\n🔀 Random order: {random}\n✨ Promo cards: {promo}",
            count=len(game.players),
            players=players,
            random="✅" if record.randomize_players else "❌",
            promo="✅" if record.use_promo else "❌",
        )
        rows: Rows = []
        is_private = record.chat_id > 0
        if not is_private:
            rows.append([callback_button(tr.gettext("🎮 Join"), Action.JOIN, record)])
        rows.append(
            [
                callback_button(
                    tr.gettext("🔀 Random: {state}", state="✅" if record.randomize_players else "❌"),
                    Action.TOGGLE,
                    record,
                    "random",
                ),
                callback_button(
                    tr.gettext("✨ Promo: {state}", state="✅" if record.use_promo else "❌"),
                    Action.TOGGLE,
                    record,
                    "promo",
                ),
            ]
        )
        bots = [player for player in game.players if is_bot_id(player.player_id)]
        if (
            snapshot.bots_available
            and len(bots) < snapshot.bot_limit
            and len(game.players) < 5
        ):
            rows.append(
                [
                    callback_button(
                        f"🤖{level.medal}{tr.gettext(level.label)}",
                        Action.ADD_BOT,
                        record,
                        level.value,
                    )
                    for level in BotDifficulty
                ]
            )
        if bots:
            rows.append(
                [callback_button("❌🤖", Action.REMOVE_BOT, record)]
            )
        rows.extend(
            [
                [callback_button(tr.gettext("🚀 Start game"), Action.START, record)],
                [
                    callback_button(tr.gettext("👥 Players"), Action.PLAYERS, record),
                    callback_button(tr.gettext("🚪 Leave"), Action.CONFIRM, record, "leave"),
                ],
                [
                    callback_button(tr.gettext("❌ Cancel lobby"), Action.CONFIRM, record, "cancel"),
                    callback_button("🌍", Action.LANGUAGE, record),
                ],
            ]
        )
        return RenderedPanel(body, InlineKeyboardMarkup(inline_keyboard=rows))

    def _market_cards(self, snapshot: Snapshot) -> list[Card]:
        market = snapshot.game.market
        if market is None:
            return []
        category = snapshot.panel.view.category
        source = {
            DeckCategory.LOW: market.dealt_low,
            DeckCategory.HIGH: market.dealt_high,
            DeckCategory.LANDMARKS: market.dealt_landmarks,
        }[category]
        return sorted(
            source.values(),
            key=lambda card: (
                min(card.activation_numbers) if isinstance(card, Establishment) else 99,
                card.name,
            ),
        )

    def _market(self, snapshot: Snapshot) -> RenderedPanel:
        tr = self._tr(snapshot)
        record = snapshot.record
        current = self._current(snapshot.game)
        cards = self._market_cards(snapshot)
        page_cards, page, pages = paginate(cards, snapshot.panel.view.page)
        body = tr.gettext("🛒 <b>Market</b> · 💰{coins}", coins=current.coins)
        if page_cards:
            body += "\n" + format_card_block(
                [(card, card.quantity) for card in page_cards],
                tr,
                game=snapshot.game,
                buyer=current,
            )
        rows: Rows = []
        show_details = (
            snapshot.game.state != GameState.ON_BUILD
            or snapshot.panel.view.details_mode
        )
        for card in page_cards:
            label = compact_card_label(card, tr)
            if show_details:
                rows.append(
                    [
                        callback_button(
                            f"ℹ️ {label}", Action.CARD, record, card.name
                        )
                    ]
                )
                continue
            price = card.get_real_price(snapshot.game, current)
            icon = "🏗️" if price is not None and current.can_afford(price) else "🔒"
            price_text = "—" if price is None else str(price)
            rows.append(
                [
                    callback_button(
                        f"{icon} {label} · 💵{price_text}",
                        Action.BUILD,
                        record,
                        card.name,
                    )
                ]
            )
        rows += self._page_buttons(snapshot, page, pages)
        return self._standard(snapshot, body, rows)

    def _city(self, snapshot: Snapshot) -> RenderedPanel:
        tr = self._tr(snapshot)
        game = snapshot.game
        current = self._current(game)
        player_id = snapshot.panel.view.player_id
        player = game.player_map.get(player_id or current.player_id, current)
        cards = grouped_city_cards(player, snapshot.panel.view.category.value)
        page_cards, page, pages = paginate(cards, snapshot.panel.view.page)
        body = tr.gettext(
            "🏙 <b>{player}</b> · 💰{coins} · 🏛{landmarks}/3",
            player=self._name(snapshot, player.player_id),
            coins=player.coins,
            landmarks=len(player.landmarks),
        )
        if page_cards:
            body += "\n" + format_card_block(page_cards, tr, include_cost=False)
        else:
            body += "\n" + tr.gettext("No cards in this category yet.")
        rows: Rows = []
        for card, quantity in page_cards:
            rows.append(
                [
                    callback_button(
                        f"ℹ️ {card_name(card, tr)}",
                        Action.CARD,
                        snapshot.record,
                        card.name,
                    )
                ]
            )
        rows += self._page_buttons(snapshot, page, pages)
        return self._standard(snapshot, body, rows)

    def _page_buttons(self, snapshot: Snapshot, page: int, pages: int) -> Rows:
        if pages <= 1:
            return []
        return [
            [
                callback_button("◀️", Action.PAGE, snapshot.record, str(max(0, page - 1))),
                callback_button(f"{page + 1}/{pages}", Action.REFRESH, snapshot.record),
                callback_button(
                    "▶️", Action.PAGE, snapshot.record, str(min(pages - 1, page + 1))
                ),
            ]
        ]

    def _status(self, snapshot: Snapshot) -> RenderedPanel:
        tr = self._tr(snapshot)
        game = snapshot.game
        phase = {
            GameState.ON_ROLL: "🎲 Roll dice",
            GameState.ON_BUILD: "🏗️ Build one card or skip",
            GameState.ON_ESTABLISHMENT_EXCHANGE: "🔁 Establishment exchange",
            GameState.ON_ESTABLISHMENT_GIVE: "📦 Establishment transfer",
        }.get(game.state, "🏙️ Machi Koro 2")
        lines = [f"<b>{tr.gettext(phase)}</b>"]
        for player in game.players:
            marker = "🔂" if player is self._current(game) else "👤"
            lines.append(
                f"{marker} {self._name(snapshot, player.player_id)}"
                f" · 💰{player.coins} · 🏛{len(player.landmarks)}/3"
            )
        if game.active_effects:
            effects = sorted({card.name for card in game.active_effects.values()})
            lines.append(
                tr.gettext(
                    "🧡 Active landmark effects: {effects}",
                    effects=", ".join(card_name(name, tr) for name in effects),
                )
            )
        return self._standard(snapshot, "\n".join(lines))

    def _players(self, snapshot: Snapshot) -> RenderedPanel:
        tr = self._tr(snapshot)
        record = snapshot.record
        game = snapshot.game
        lines = [tr.gettext("👥 <b>Players</b>")]
        rows: Rows = []
        for player in game.players:
            lines.append(
                f"👤 {self._name(snapshot, player.player_id)}"
                f" · 💰{player.coins} · 🏛{len(player.landmarks)}/3"
            )
            row = [
                callback_button(
                    f"🏙 {self._name(snapshot, player.player_id)}",
                    Action.CITY,
                    record,
                    str(player.player_id),
                )
            ]
            if not is_bot_id(player.player_id):
                row.append(
                    callback_button(
                        "👮🚪",
                        Action.CONFIRM,
                        record,
                        f"kick.{player.player_id}",
                    )
                )
            rows.append(row)
        if game.state == GameState.NOT_STARTED:
            rows.append(
                [callback_button(tr.gettext("◀️ Back"), Action.BACK, record)]
            )
            return RenderedPanel(
                "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)
            )
        return self._standard(snapshot, "\n".join(lines), rows)

    @staticmethod
    def _details_quantity(snapshot: Snapshot, card_id: str) -> int:
        view = snapshot.panel.view
        current = PanelRenderer._current(snapshot.game)
        player = None
        if view.return_screen == Screen.GIVE:
            player = current
        elif view.return_screen == Screen.EXCHANGE:
            if view.exchange_taken is not None:
                player = current
            elif view.exchange_opponent is not None:
                player = snapshot.game.player_map.get(view.exchange_opponent)
        if player is None:
            return 1
        return sum(card.name == card_id for card in player.establishments)

    def _card(self, snapshot: Snapshot) -> RenderedPanel:
        tr = self._tr(snapshot)
        record = snapshot.record
        card_id = snapshot.panel.view.card_name
        if card_id is None or card_id not in ALL_CARDS:
            return self._status(snapshot)
        card = ALL_CARDS[card_id]
        current = self._current(snapshot.game)
        quantity = self._details_quantity(snapshot, card_id)
        body = format_card_block([(card, quantity)], tr, game=snapshot.game, buyer=current)
        if isinstance(card, Establishment):
            body += (
                f"\n🎲 {activation_text(card)} · "
                f"{escape(activation_description(card, tr))}"
            )
        if isinstance(card, Landmark):
            price = card.get_real_price(snapshot.game, current)
            body += "\n" + tr.gettext(
                "Your current price: {price}", price="🔒" if price is None else f"💵{price}"
            )
        body += "\n" + escape(full_description(card, tr))
        rows: Rows = []
        market = snapshot.game.market
        available = market is not None and any(
            card_id in section
            for section in (market.dealt_low, market.dealt_high, market.dealt_landmarks)
        )
        if available and snapshot.game.state == GameState.ON_BUILD:
            price = card.get_real_price(snapshot.game, current)
            rows.append(
                [
                    callback_button(
                        tr.gettext(
                            "🏗️ Build · 💵{price}", price="—" if price is None else price
                        ),
                        Action.BUILD,
                        record,
                        card.name,
                    )
                ]
            )
        rows.append([callback_button(tr.gettext("◀️ Back"), Action.BACK, record)])
        return self._standard(snapshot, body, rows)

    @staticmethod
    def _establishment_counts(player: Player) -> list[tuple[Establishment, int]]:
        return [
            (card, quantity)
            for category in ("low", "high")
            for card, quantity in grouped_city_cards(player, category)
            if isinstance(card, Establishment)
        ]

    def _choice_button(
        self,
        snapshot: Snapshot,
        card: Establishment,
        action: Action,
        quantity: int,
    ) -> InlineKeyboardButton:
        details = snapshot.panel.view.details_mode
        label = compact_card_label(card, self._tr(snapshot), quantity)
        return callback_button(
            f"{'ℹ️' if details else '🃏'} {label}",
            Action.CARD if details else action,
            snapshot.record,
            card.name,
        )

    def _exchange(self, snapshot: Snapshot) -> RenderedPanel:
        tr = self._tr(snapshot)
        record = snapshot.record
        game = snapshot.game
        view = snapshot.panel.view
        current = self._current(game)
        body = tr.gettext(
            "🔁 <b>Establishment exchange</b>\nRemaining: {count}",
            count=current.exchange_establishments,
        )
        rows: Rows = []
        if view.exchange_opponent is None:
            body += "\n" + tr.gettext("Choose an opponent:")
            for opponent in game.players:
                if opponent is current or not opponent.establishments:
                    continue
                rows.append(
                    [
                        callback_button(
                            f"👥 {self._name(snapshot, opponent.player_id)}",
                            Action.EXCHANGE_OPPONENT,
                            record,
                            str(opponent.player_id),
                        )
                    ]
                )
        elif view.exchange_taken is None:
            opponent = game.player_map[view.exchange_opponent]
            body += "\n" + tr.gettext(
                "Opponent: {player}. Choose a card to take:",
                player=self._name(snapshot, opponent.player_id),
            )
            for card, quantity in self._establishment_counts(opponent):
                rows.append(
                    [
                        self._choice_button(
                            snapshot, card, Action.EXCHANGE_TAKEN, quantity
                        )
                    ]
                )
        else:
            opponent = game.player_map[view.exchange_opponent]
            body += "\n" + tr.gettext(
                "You take {taken} from {player}. Choose your establishment:",
                taken=card_name(view.exchange_taken, tr),
                player=self._name(snapshot, opponent.player_id),
            )
            for card, quantity in self._establishment_counts(current):
                rows.append(
                    [
                        self._choice_button(
                            snapshot, card, Action.EXCHANGE_GIVEN, quantity
                        )
                    ]
                )
        if view.exchange_opponent is not None:
            rows.append(
                [
                    callback_button(
                        tr.gettext("◀️ Back"), Action.EXCHANGE_BACK, record
                    )
                ]
            )
        rows.append(
            [
                callback_button(
                    tr.gettext("⏭️ Skip all exchanges"), Action.EXCHANGE_SKIP, record
                )
            ]
        )
        rows += self._utility(snapshot)
        return RenderedPanel(
            f"{self._header(snapshot)}\n\n{body}",
            InlineKeyboardMarkup(inline_keyboard=rows),
        )

    def _give(self, snapshot: Snapshot) -> RenderedPanel:
        tr = self._tr(snapshot)
        current = self._current(snapshot.game)
        previous = snapshot.game.players[
            (snapshot.game.current_player - 1) % len(snapshot.game.players)
        ]
        body = tr.gettext(
            "📦 <b>Mandatory transfer</b>\nChoose an establishment to give to {player}:",
            player=self._name(snapshot, previous.player_id),
        )
        rows = [
            [self._choice_button(snapshot, card, Action.GIVE, quantity)]
            for card, quantity in self._establishment_counts(current)
        ]
        rows += self._utility(snapshot)
        return RenderedPanel(
            f"{self._header(snapshot)}\n\n{body}",
            InlineKeyboardMarkup(inline_keyboard=rows),
        )

    def _confirm(self, snapshot: Snapshot) -> RenderedPanel:
        tr = self._tr(snapshot)
        view = snapshot.panel.view
        messages = {
            "leave": "Leave this game?",
            "cancel": "Cancel this game? This cannot be undone.",
            "kick": "Remove this player from the game?",
        }
        body = tr.gettext(messages.get(view.confirm_action or "", "Confirm action"))
        if view.confirm_action == "kick" and view.confirm_target:
            body += f"\n👤 {self._name(snapshot, int(view.confirm_target))}"
        rows = [
            [
                callback_button(tr.gettext("✅ Yes"), Action.CONFIRM_YES, snapshot.record),
                callback_button(tr.gettext("❌ No"), Action.CONFIRM_NO, snapshot.record),
            ]
        ]
        return RenderedPanel(body, InlineKeyboardMarkup(inline_keyboard=rows))

    def _results(self, snapshot: Snapshot) -> RenderedPanel:
        tr = self._tr(snapshot)
        lines = [tr.gettext("🏁 <b>Final scores</b>")]
        scores = snapshot.game.get_scores()
        last_place = max(scores, default=0)
        for place, players in scores.items():
            for player in players:
                lines.append(
                    f"{place_label(place, last_place)} {self._name(snapshot, player.player_id)}"
                    f" · 🏛{len(player.landmarks)} · 💰{player.coins}"
                )
        rows = [
            [callback_button(tr.gettext("🏙️ Create new lobby"), Action.CREATE)],
            [callback_button("🌍", Action.LANGUAGE)],
        ]
        return RenderedPanel(
            "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)
        )
