from __future__ import annotations

import queue
from html import escape
from typing import Iterable

from mk2lib.events import (
    AlreadyInGame,
    CanBuild,
    CanExchangeEstablishments,
    CannotExchangeWithSelf,
    CardBuilt,
    CardUnavailable,
    DealtCardsToMarket,
    DiceRolled,
    ErrorEvent,
    EstablishmentExchanged,
    EstablishmentGiven,
    Event,
    FinalScores,
    GameCreated,
    GameEnded,
    GameInProgress,
    GameStarted,
    GetExtraTurn,
    GetOneCoinBecauseHadNoMoney,
    MoneyDivided,
    MoneyEarned,
    MoneyTaken,
    MustGiveEstablishment,
    NewLandmarkEffectActivated,
    NoGameInProgress,
    NotEnoughMoney,
    NotEnoughPlayers,
    NotInGame,
    NotYourTurn,
    OnlyOwnerOperation,
    OwnerChanged,
    PlayerHasNoSuchCard,
    PlayerJoined,
    PlayerLeft,
    RoomIsFull,
    SkipBuild,
    SkipExchangeEstablishments,
    StateSwitch,
    TurnBegins,
    TurnSkipped,
    WrongState,
)
from mk2lib.game import MachiKoroGame
from mk2lib.mk2deck import ALL_CARDS

from .bots import is_bot_id
from .catalog import DICE_FACES, card_name, full_description, place_label
from .i18n import Translator
from .models import Notice


SILENT_EVENTS = (
    StateSwitch,
    CanBuild,
    CanExchangeEstablishments,
    DealtCardsToMarket,
)


def drain_events(game: MachiKoroGame) -> list[Event]:
    events: list[Event] = []
    while True:
        try:
            events.append(game.events.get_nowait())
        except queue.Empty:
            return events


def project_events(events: Iterable[Event]) -> tuple[list[Notice], list[Notice]]:
    notices: list[Notice] = []
    errors: list[Notice] = []
    for event in events:
        if isinstance(event, ErrorEvent):
            errors.append(_project_error(event))
            continue
        notice = _project_event(event)
        if notice is not None:
            notices.append(notice)
    return notices, errors


def _project_error(event: ErrorEvent) -> Notice:
    if isinstance(event, WrongState):
        return Notice("wrong_state")
    if isinstance(event, NotYourTurn):
        return Notice("not_your_turn", {"player_id": event.expected_player.player_id})
    if isinstance(event, NotInGame):
        return Notice("not_in_game")
    if isinstance(event, GameInProgress):
        return Notice("game_in_progress")
    if isinstance(event, NoGameInProgress):
        return Notice("no_game")
    if isinstance(event, CardUnavailable):
        return Notice(
            "card_prohibited" if event.prohibited else "card_unavailable",
            {"card_name": event.card_name},
        )
    if isinstance(event, NotEnoughMoney):
        return Notice(
            "not_enough_money",
            {"card_name": event.card_name, "price": event.card_price},
        )
    if isinstance(event, PlayerHasNoSuchCard):
        return Notice("no_such_card", {"card_name": event.card_name})
    if isinstance(event, AlreadyInGame):
        return Notice("already_in_game")
    if isinstance(event, RoomIsFull):
        return Notice("room_full")
    if isinstance(event, NotEnoughPlayers):
        return Notice("not_enough_players")
    if isinstance(event, OnlyOwnerOperation):
        return Notice(
            "owner_only", {"seconds": max(0, int(event.inactivity_remains))}
        )
    if isinstance(event, CannotExchangeWithSelf):
        return Notice("exchange_with_self")
    raise TypeError(f"Unsupported error event: {event!r}")


def _project_event(event: Event) -> Notice | None:
    if isinstance(event, SILENT_EVENTS):
        return None
    if isinstance(event, GameCreated):
        return Notice("game_created", {"player_id": event.owner.player_id})
    if isinstance(event, GameStarted):
        return Notice(
            "game_started",
            {
                "player_ids": [player.player_id for player in event.turn_order],
                "use_promo": event.use_promo,
                "randomize": event.randomize_players,
            },
        )
    if isinstance(event, PlayerJoined):
        return Notice("player_joined", {"player_id": event.player.player_id})
    if isinstance(event, PlayerLeft):
        return Notice(
            "player_left",
            {
                "player_id": event.player.player_id,
                "initiator_id": event.initiator.player_id,
                "during_game": event.during_game,
            },
        )
    if isinstance(event, DiceRolled):
        return Notice(
            "dice_rolled",
            {
                "player_id": event.player.player_id,
                "dice": event.dice.dice,
                "dice2": event.dice.dice2,
                "sum": event.dice.sum,
                "double": event.dice.double,
            },
        )
    if isinstance(event, MoneyTaken):
        return Notice(
            "money_taken",
            {
                "card_name": event.reason.name,
                "from_id": event.from_user.player_id,
                "to_id": event.to_user.player_id,
                "owed": event.owed,
                "taken": event.taken,
            },
        )
    if isinstance(event, MoneyEarned):
        return Notice(
            "money_earned",
            {
                "card_name": event.reason.name,
                "player_id": event.user.player_id,
                "earned": event.earned,
            },
        )
    if isinstance(event, MoneyDivided):
        return Notice(
            "money_divided",
            {
                "players": event.players,
                "total": event.total_coins,
                "from_bank": event.from_bank,
                "coins": event.coins,
            },
        )
    if isinstance(event, GetOneCoinBecauseHadNoMoney):
        return Notice("broke_coin", {"player_id": event.user.player_id})
    if isinstance(event, TurnBegins):
        return Notice(
            "turn_begins",
            {
                "player_id": event.player.player_id,
                "round": event.round_number,
                "extra": event.extra,
                "initial": event.initial,
            },
        )
    if isinstance(event, TurnSkipped):
        return Notice("turn_skipped", {"player_id": event.player.player_id})
    if isinstance(event, CardBuilt):
        return Notice(
            "card_built",
            {
                "player_id": event.buyer.player_id,
                "card_name": event.card.name,
                "price": event.price_paid,
            },
        )
    if isinstance(event, SkipBuild):
        return Notice(
            "build_skipped",
            {"player_id": event.player.player_id, "cannot_buy": event.cannot_buy},
        )
    if isinstance(event, GetExtraTurn):
        return Notice(
            "extra_turn",
            {"player_id": event.player.player_id, "no_effect": event.no_effect},
        )
    if isinstance(event, NewLandmarkEffectActivated):
        return Notice(
            "landmark_effect",
            {
                "card_name": event.landmark.name,
                "builder_only": event.builder_only,
            },
        )
    if isinstance(event, MustGiveEstablishment):
        return Notice(
            "must_give",
            {"from_id": event.from_user.player_id, "to_id": event.to_user.player_id},
        )
    if isinstance(event, SkipExchangeEstablishments):
        return Notice("exchange_skipped", {"player_id": event.player.player_id})
    if isinstance(event, EstablishmentGiven):
        return Notice(
            "establishment_given",
            {
                "from_id": event.from_user.player_id,
                "to_id": event.to_user.player_id,
                "card_name": event.establishment.name,
            },
        )
    if isinstance(event, EstablishmentExchanged):
        return Notice(
            "establishment_exchanged",
            {
                "from_id": event.from_user.player_id,
                "to_id": event.to_user.player_id,
                "given": event.establishment_given.name,
                "taken": event.establishment_taken.name,
            },
        )
    if isinstance(event, OwnerChanged):
        return Notice(
            "owner_changed",
            {"old_id": event.oldowner.player_id, "new_id": event.newowner.player_id},
        )
    if isinstance(event, GameEnded):
        return Notice(
            "game_ended",
            {
                "player_id": event.player.player_id,
                "finished": event.finished,
                "launch_pad": event.launch_pad,
                "cancelled": event.cancelled,
                "owner_left": event.owner_left,
                "not_enough_players": event.not_enough_players,
            },
        )
    if isinstance(event, FinalScores):
        return Notice(
            "final_scores",
            {
                "finished": event.finished,
                "scores": [
                    {
                        "place": place,
                        "player_ids": [player.player_id for player in players],
                    }
                    for place, players in event.scores.items()
                ],
            },
        )
    raise TypeError(f"Unsupported event: {event!r}")


def _name(user_id: int, names: dict[int, str]) -> str:
    return escape(names.get(user_id, f"#{user_id}"))


def _mention(user_id: int, names: dict[int, str]) -> str:
    if is_bot_id(user_id):
        return _name(user_id, names)
    return f'<a href="tg://user?id={user_id}">{_name(user_id, names)}</a>'


def _card(card_id: str, translator: Translator) -> str:
    return escape(card_name(card_id, translator))


def render_notice(
    notice: Notice, translator: Translator, names: dict[int, str]
) -> str:
    args = notice.args
    kind = notice.kind
    if kind == "game_created":
        return translator.gettext(
            "🏙️ {player} created a lobby.",
            player=_name(args["player_id"], names),
        )
    if kind == "player_joined":
        return translator.gettext(
            "🎮 {player} joined the game.", player=_name(args["player_id"], names)
        )
    if kind == "game_started":
        order = " → ".join(_name(user_id, names) for user_id in args["player_ids"])
        return translator.gettext(
            "🚀 Game started! Turn order: {order}. Promo: {promo}.",
            order=order,
            promo="✅" if args["use_promo"] else "❌",
        )
    if kind == "dice_rolled":
        first = DICE_FACES[args["dice"]]
        second = args["dice2"]
        faces = first if second is None else f"{first} + {DICE_FACES[second]}"
        double = " · 🎲🎲" if args["double"] else ""
        return translator.gettext(
            "🎲 {player}: {faces} = {total}{double}",
            player=_name(args["player_id"], names),
            faces=faces,
            total=args["sum"],
            double=double,
        )
    if kind == "money_earned":
        return translator.gettext(
            "🏦 {player} +{amount}💰 · {card}",
            player=_name(args["player_id"], names),
            amount=args["earned"],
            card=_card(args["card_name"], translator),
        )
    if kind == "money_taken":
        shortfall = (
            translator.gettext(" (out of {amount})", amount=args["owed"])
            if args["taken"] < args["owed"]
            else ""
        )
        return translator.gettext(
            "💸 {source} → {target}: {amount}💰{shortfall} · {card}",
            source=_name(args["from_id"], names),
            target=_name(args["to_id"], names),
            amount=args["taken"],
            shortfall=shortfall,
            card=_card(args["card_name"], translator),
        )
    if kind == "money_divided":
        return translator.gettext(
            "⚖️ Everyone receives {coins}💰. Pooled: {total}💰; bank adds: {bank}💰.",
            coins=args["coins"],
            total=args["total"],
            bank=args["from_bank"],
        )
    if kind == "broke_coin":
        return translator.gettext(
            "🏦 {player} receives 1💰 because they have no money.",
            player=_name(args["player_id"], names),
        )
    if kind == "turn_begins":
        suffix = (
            " 🔂"
            if args["extra"]
            else f" · 🏗️{args['initial']}/3" if args["initial"] else ""
        )
        return translator.gettext(
            "🔂 Round {round} · {player}'s turn{suffix}",
            round=args["round"],
            player=_mention(args["player_id"], names),
            suffix=suffix,
        )
    if kind == "card_built":
        return translator.gettext(
            "🏗️ {player}: {card} · −{price}💵",
            player=_name(args["player_id"], names),
            card=_card(args["card_name"], translator),
            price=args["price"],
        )
    if kind == "build_skipped":
        reason = " · 🔒" if args["cannot_buy"] else ""
        return translator.gettext(
            "⏭️🏗️ {player} skips construction{reason}",
            player=_name(args["player_id"], names),
            reason=reason,
        )
    if kind == "extra_turn":
        return translator.gettext(
            "🔂 {player} gets an extra turn{suffix}",
            player=_name(args["player_id"], names),
            suffix=" · ⌀" if args["no_effect"] else "",
        )
    if kind == "landmark_effect":
        card = ALL_CARDS[args["card_name"]]
        return translator.gettext(
            "🧡 <b>{card}</b>\n{effect}",
            card=_card(card, translator),
            effect=escape(full_description(card, translator)),
        )
    if kind == "must_give":
        return translator.gettext(
            "📦 {source} must give an establishment to {target}.",
            source=_name(args["from_id"], names),
            target=_name(args["to_id"], names),
        )
    if kind == "exchange_skipped":
        return translator.gettext(
            "🔁 {player} skips all remaining exchanges.",
            player=_name(args["player_id"], names),
        )
    if kind == "establishment_given":
        return translator.gettext(
            "📦 {source} → {target}: {card}",
            source=_name(args["from_id"], names),
            target=_name(args["to_id"], names),
            card=_card(args["card_name"], translator),
        )
    if kind == "establishment_exchanged":
        return translator.gettext(
            "🔁 {source} ↔ {target}: {given} ↔ {taken}",
            source=_name(args["from_id"], names),
            target=_name(args["to_id"], names),
            given=_card(args["given"], translator),
            taken=_card(args["taken"], translator),
        )
    if kind == "player_left":
        return translator.gettext(
            "🚪 {player} left the game.", player=_name(args["player_id"], names)
        )
    if kind == "turn_skipped":
        return translator.gettext(
            "⏭️ {player}'s turn was skipped.", player=_name(args["player_id"], names)
        )
    if kind == "owner_changed":
        return translator.gettext(
            "👮 {player} is the new lobby administrator.",
            player=_name(args["new_id"], names),
        )
    if kind == "game_ended":
        if args["finished"]:
            return translator.gettext(
                "{icon} {player} wins!",
                icon="🚀" if args["launch_pad"] else "🏆",
                player=_name(args["player_id"], names),
            )
        return translator.gettext("❌ Game cancelled.")
    if kind == "final_scores":
        lines = [translator.gettext("🏁 Final scores:")]
        last_place = max((score["place"] for score in args["scores"]), default=0)
        for score in args["scores"]:
            players = ", ".join(
                _name(user_id, names) for user_id in score["player_ids"]
            )
            label = place_label(score["place"], last_place)
            lines.append(f"{label} {players}")
        return "\n".join(lines)
    raise ValueError(f"Unsupported notice: {notice!r}")


def render_error(
    notice: Notice, translator: Translator, names: dict[int, str]
) -> str:
    args = notice.args
    messages = {
        "wrong_state": "This action is not available in the current phase.",
        "not_in_game": "You are not in this game.",
        "game_in_progress": "There is already an active game in this chat.",
        "no_game": "There is no active game in this chat.",
        "already_in_game": "You have already joined this lobby.",
        "room_full": "The lobby is full (5 players maximum).",
        "not_enough_players": "At least 2 players are required.",
        "exchange_with_self": "You cannot exchange with yourself.",
        "stale": "This panel is outdated. Use the latest one.",
        "unknown_action": "This action is no longer available.",
        "no_selection": "Select an opponent and both establishments first.",
        "not_enough_money": "Not enough coins for this card.",
        "card_unavailable": "This card is not available on the market.",
        "card_prohibited": "The rules do not allow you to build this card now.",
        "no_such_card": "The selected card is no longer in that city.",
        "dice_failed": "Telegram could not roll the dice. Try again.",
        "group_only": "Games are available in group chats only. Add the bot to a group first.",
        "bots_disabled": "Computer players are disabled by the bot administrator.",
        "bots_limit": "The configured computer player limit has been reached.",
        "no_bots": "There are no computer players to remove.",
        "bot_required": "Add a computer player before starting a single-player game.",
        "bot_protected": "Use the lobby controls to remove computer players before the game starts.",
    }
    if notice.kind == "not_your_turn":
        return translator.gettext(
            "It is {player}'s turn now.",
            player=_name(args["player_id"], names),
        )
    if notice.kind == "owner_only":
        minutes = (args["seconds"] + 59) // 60
        return translator.ngettext(
            "Only the administrator can do this. Retry in {n} minute.",
            "Only the administrator can do this. Retry in {n} minutes.",
            minutes,
        )
    message = messages.get(notice.kind)
    if message is None:
        raise ValueError(f"Unsupported error: {notice!r}")
    return translator.gettext(message)
