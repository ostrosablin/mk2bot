from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import Router
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from .ai_queue import AITurnQueue
from .bots import is_bot_id
from .events import render_error
from .i18n import Localizer, Translator
from .keyboards import Action, GameCallback
from .models import ActionOutcome, Notice, PlayerIdentity
from .panels import PanelManager
from .repository import get_language
from .screens import RenderedPanel
from .service import GameService
from .telegram_dice import TelegramDiceRoller
from .telegram_limits import TelegramRateLimiter


logger = logging.getLogger(__name__)


NAVIGATION_ACTIONS = {
    Action.MARKET: "market",
    Action.DETAILS_MODE: "details_mode",
    Action.CITY: "city",
    Action.STATUS: "status",
    Action.PLAYERS: "players",
    Action.CATEGORY: "category",
    Action.PAGE: "page",
    Action.CARD: "card",
    Action.BACK: "back",
    Action.EXCHANGE_OPPONENT: "exchange_opponent",
    Action.EXCHANGE_TAKEN: "exchange_taken",
    Action.EXCHANGE_BACK: "exchange_back",
    Action.CONFIRM: "confirm",
    Action.CONFIRM_NO: "confirm_cancel",
    Action.REFRESH: "refresh",
}


def create_router(
    service: GameService,
    panels: PanelManager,
    localizer: Localizer,
    dice_roller: TelegramDiceRoller,
    ai_queue: AITurnQueue | None = None,
) -> Router:
    router = Router()

    async def translator(chat_id: int) -> Translator:
        locale = await get_language(service.database.connection, chat_id)
        return localizer.translator(locale)

    async def answer(message: Message, text: str, **kwargs: Any) -> None:
        operation: Callable[[], Awaitable[Any]] = lambda: message.answer(
            text, **kwargs
        )
        limiter = getattr(panels, "rate_limiter", None)
        if isinstance(limiter, TelegramRateLimiter):
            await limiter.run(message.chat.id, operation)
        else:
            await operation()

    async def delete(message: Message) -> None:
        operation: Callable[[], Awaitable[Any]] = lambda: message.delete()
        limiter = getattr(panels, "rate_limiter", None)
        if isinstance(limiter, TelegramRateLimiter):
            await limiter.run(message.chat.id, operation, content=False)
        else:
            await operation()

    async def show_main(message: Message) -> None:
        locale = await get_language(service.database.connection, message.chat.id)
        is_private = message.chat.type == "private"
        active = await service.active_snapshot(message.chat.id)
        has_bots = active is not None and any(
            is_bot_id(player.player_id) for player in active.game.players
        )
        if active is not None and (
            not is_private or service.bots_enabled(message.chat.id) or has_bots
        ):
            if active.is_ai_turn and ai_queue is not None:
                ai_queue.schedule(active.record.game_id)
            await panels.publish_and_deliver(
                ActionOutcome(True, active.record.game_id, active.record.revision, True),
                replace=True,
            )
            return
        if is_private:
            rendered = (
                panels.renderer.private_game(locale)
                if service.bots_enabled(message.chat.id)
                else panels.renderer.private_welcome(locale)
            )
            await answer(message,
                rendered.text,
                reply_markup=rendered.reply_markup,
                parse_mode=ParseMode.HTML,
            )
            return
        rendered = panels.renderer.main(locale)
        await answer(message,
            rendered.text,
            reply_markup=rendered.reply_markup,
            parse_mode=ParseMode.HTML,
        )

    @router.message(CommandStart())
    @router.message(Command("status"))
    async def start(message: Message) -> None:
        await show_main(message)

    @router.message(Command("help"))
    async def help_command(message: Message) -> None:
        tr = await translator(message.chat.id)
        await answer(message,
            tr.gettext(
                "🏙️ <b>Machi Koro 2</b>\n"
                "Build three landmarks to win, or build the Launch Pad for an instant victory. "
                "Use the panel buttons to inspect cities and the market."
            ),
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text=tr.gettext("📖 Rules"),
                            url=panels.renderer.rules_url(tr.locale),
                        )
                    ]
                ]
            ),
            parse_mode=ParseMode.HTML,
        )

    @router.message(Command("language"))
    async def language_command(message: Message) -> None:
        rendered = panels.renderer.language(
            await get_language(service.database.connection, message.chat.id)
        )
        await answer(message,
            rendered.text,
            reply_markup=rendered.reply_markup,
            parse_mode=ParseMode.HTML,
        )

    async def replace_direct(message: Message, rendered: RenderedPanel) -> None:
        await answer(message,
            rendered.text,
            reply_markup=rendered.reply_markup,
            parse_mode=ParseMode.HTML,
        )
        try:
            await delete(message)
        except TelegramAPIError:
            logger.info("Could not delete superseded menu %s", message.message_id)

    async def finish(
        query: CallbackQuery,
        outcome: ActionOutcome,
        origin_message_id: int,
        replace: bool = False,
    ) -> None:
        chat_id = query.message.chat.id if query.message is not None else 0
        tr = await translator(chat_id)
        names: dict[int, str] = {}
        snapshot = None
        if outcome.game_id is not None:
            snapshot = await service.snapshot(outcome.game_id)
            if snapshot is not None:
                names = snapshot.names
                if snapshot.is_ai_turn and ai_queue is not None:
                    ai_queue.schedule(snapshot.record.game_id)
        error_text = (
            render_error(outcome.errors[-1], tr, names) if outcome.errors else None
        )
        try:
            await panels.publish_and_deliver(
                outcome, origin_message_id, replace=replace
            )
        except TelegramAPIError:
            logger.exception("Could not publish game panel %s", outcome.game_id)
            error_text = tr.gettext(
                "The game was saved, but the panel could not be updated. Use /status."
            )
        try:
            await query.answer(error_text, show_alert=error_text is not None)
        except TelegramBadRequest:
            pass

    @router.callback_query(GameCallback.filter())
    async def callback(query: CallbackQuery, callback_data: GameCallback) -> None:
        if not isinstance(query.message, Message) or query.from_user is None:
            await query.answer()
            return
        message = query.message
        chat_id = message.chat.id
        identity = PlayerIdentity.from_aiogram(query.from_user)
        action = Action(callback_data.action)
        game_id = callback_data.game_id
        revision = callback_data.revision
        value = callback_data.value
        is_private = message.chat.type == "private"

        if action == Action.LANGUAGE:
            active = None if is_private else await service.active_snapshot(chat_id)
            rendered = panels.renderer.language(
                await get_language(service.database.connection, chat_id), active
            )
            await replace_direct(message, rendered)
            await query.answer()
            return

        if action == Action.SET_LANGUAGE:
            active_id = await service.set_chat_language(chat_id, value)
            if is_private:
                active = (
                    None if active_id is None else await service.snapshot(active_id)
                )
                has_bots = active is not None and any(
                    is_bot_id(player.player_id) for player in active.game.players
                )
                if active is not None and (
                    service.bots_enabled(chat_id) or has_bots
                ):
                    outcome = ActionOutcome(True, active_id, revision, True)
                    await finish(query, outcome, message.message_id)
                    return
                rendered = (
                    panels.renderer.private_game(value)
                    if service.bots_enabled(chat_id)
                    else panels.renderer.private_welcome(value)
                )
                await replace_direct(message, rendered)
                await query.answer()
                return
            if active_id is None:
                rendered = panels.renderer.main(value)
                await replace_direct(message, rendered)
                await query.answer()
                return
            outcome = ActionOutcome(True, active_id, revision, True)
            await finish(query, outcome, message.message_id)
            return

        if is_private:
            active = await service.active_snapshot(chat_id)
            has_bots = active is not None and any(
                is_bot_id(player.player_id) for player in active.game.players
            )
            allowed = (
                service.bots_enabled(chat_id)
                if action == Action.CREATE
                else service.bots_enabled(chat_id) or has_bots
            )
            if not allowed:
                outcome = ActionOutcome(False, None, errors=[Notice("group_only")])
                await finish(query, outcome, message.message_id)
                return

        if action == Action.CREATE:
            outcome = await service.create_lobby(
                chat_id, identity, single_player=is_private
            )
        elif action == Action.JOIN:
            outcome = await service.join(chat_id, identity, game_id, revision)
        elif action == Action.ADD_BOT:
            outcome = await service.add_bot(
                chat_id, identity, game_id, revision, value
            )
        elif action == Action.REMOVE_BOT:
            outcome = await service.remove_last_bot(
                chat_id, identity, game_id, revision
            )
        elif action == Action.TOGGLE:
            outcome = await service.toggle_setting(
                chat_id, identity, game_id, revision, value
            )
        elif action == Action.START:
            outcome = await service.start(chat_id, identity, game_id, revision)
        elif action in (Action.ROLL1, Action.ROLL2):
            dual = action == Action.ROLL2
            outcome = await service.validate_roll(
                chat_id, identity, game_id, revision
            )
            if outcome.ok:
                try:
                    dice = await dice_roller.roll(chat_id, dual)
                except TelegramAPIError:
                    outcome = ActionOutcome(
                        False,
                        game_id,
                        revision,
                        errors=[Notice("dice_failed")],
                    )
                else:
                    outcome = await service.roll(
                        chat_id,
                        identity,
                        game_id,
                        revision,
                        dual,
                        dice,
                    )
        elif action == Action.BUILD:
            outcome = await service.build(
                chat_id, identity, game_id, revision, value
            )
        elif action == Action.SKIP_BUILD:
            outcome = await service.build(
                chat_id, identity, game_id, revision, None
            )
        elif action == Action.EXCHANGE_GIVEN:
            outcome = await service.exchange(
                chat_id, identity, game_id, revision, value
            )
        elif action == Action.EXCHANGE_SKIP:
            outcome = await service.skip_exchange(
                chat_id, identity, game_id, revision
            )
        elif action == Action.GIVE:
            outcome = await service.give(
                chat_id, identity, game_id, revision, value
            )
        elif action == Action.CONFIRM_YES:
            outcome = await service.confirm(chat_id, identity, game_id, revision)
        elif action in NAVIGATION_ACTIONS:
            outcome = await service.navigate(
                chat_id,
                identity,
                game_id,
                NAVIGATION_ACTIONS[action],
                value,
            )
        else:
            outcome = ActionOutcome(
                False, game_id, revision, errors=[Notice("unknown_action")]
            )
        await finish(
            query,
            outcome,
            message.message_id,
            replace=action == Action.REFRESH,
        )

    return router
