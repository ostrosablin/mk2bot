from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from importlib import metadata
from time import time

import aiosqlite

from mk2lib.const import GameState
from mk2lib.dice import Dice
from mk2lib.events import OwnerChanged
from mk2lib.game import MachiKoroGame
from mk2lib.player import Player

from .ai import AIGateway
from .bots import (
    MAX_BOT_SLOTS,
    BotDifficulty,
    bot_difficulty,
    bot_identity,
    bot_slot,
    is_bot_id,
    localized_player_names,
    make_bot_id,
)
from .db import Database
from .events import drain_events, project_events
from .i18n import Localizer, normalize_locale
from .models import (
    ActionOutcome,
    DeckCategory,
    GameRecord,
    Lifecycle,
    Notice,
    PanelRecord,
    PlayerIdentity,
    Screen,
    UiState,
)
from .repository import (
    add_outbox,
    get_active_game,
    get_game,
    get_language,
    get_panel,
    get_player_names,
    insert_game,
    list_active_games,
    save_game,
    save_panel,
    set_language,
    sync_game_players,
    upsert_user,
)
from .rng import RandomSource, SecureRandomSource, roll_dice


Operation = Callable[
    [GameRecord, MachiKoroGame, PanelRecord], list[Notice] | None
]


@dataclass(slots=True)
class Snapshot:
    record: GameRecord
    panel: PanelRecord
    game: MachiKoroGame
    names: dict[int, str]
    locale: str
    bot_limit: int = 0
    bots_available: bool = False

    @property
    def is_ai_turn(self) -> bool:
        return bool(
            self.record.lifecycle == Lifecycle.ACTIVE
            and is_bot_id(self.game.players[self.game.current_player].player_id)
        )


class GameService:
    def __init__(
        self,
        database: Database,
        random_source: RandomSource | None = None,
        inactivity_timeout: float = 1800,
        singleplayer_bots: int = 0,
        group_bots: int = 0,
        ai_gateway: AIGateway | None = None,
        localizer: Localizer | None = None,
    ):
        if singleplayer_bots not in range(5) or group_bots not in range(5):
            raise ValueError("Bot limits must be between 0 and 4")
        self.database = database
        self.random_source = random_source or SecureRandomSource()
        self.inactivity_timeout = inactivity_timeout
        self.singleplayer_bots = singleplayer_bots
        self.group_bots = group_bots
        self.ai = ai_gateway or AIGateway()
        self.localizer = localizer or Localizer()
        self._locks: dict[int, asyncio.Lock] = {}
        try:
            self.engine_version = metadata.version("mk2lib")
        except metadata.PackageNotFoundError:
            self.engine_version = "unknown"

    def _lock(self, chat_id: int) -> asyncio.Lock:
        return self._locks.setdefault(chat_id, asyncio.Lock())

    def bot_limit(self, chat_id: int) -> int:
        return self.singleplayer_bots if chat_id > 0 else self.group_bots

    def bots_enabled(self, chat_id: int) -> bool:
        return bool(self.ai.available and self.bot_limit(chat_id))

    async def snapshot(self, game_id: int) -> Snapshot | None:
        connection = self.database.connection
        record = await get_game(connection, game_id)
        if record is None:
            return None
        panel = await get_panel(connection, game_id)
        if panel is None:
            raise RuntimeError(f"Game {game_id} has no panel")
        game = MachiKoroGame.deserialize(record.engine_data)
        locale = await get_language(connection, record.chat_id)
        names = localized_player_names(
            await get_player_names(connection, game_id),
            self.localizer.translator(locale),
            (player.player_id for player in game.players),
        )
        return Snapshot(
            record=record,
            panel=panel,
            game=game,
            names=names,
            locale=locale,
            bot_limit=self.bot_limit(record.chat_id),
            bots_available=self.ai.available,
        )

    async def active_snapshot(self, chat_id: int) -> Snapshot | None:
        record = await get_active_game(self.database.connection, chat_id)
        return None if record is None else await self.snapshot(record.game_id)

    async def create_lobby(
        self,
        chat_id: int,
        identity: PlayerIdentity,
        single_player: bool = False,
    ) -> ActionOutcome:
        if single_player and not self.bots_enabled(chat_id):
            return ActionOutcome(False, None, errors=[Notice("bots_disabled")])
        async with self._lock(chat_id), self.database.transaction() as connection:
            await upsert_user(connection, identity)
            existing = await get_active_game(connection, chat_id)
            if existing is not None:
                return ActionOutcome(
                    False,
                    existing.game_id,
                    existing.revision,
                    errors=[Notice("game_in_progress")],
                )
            game = MachiKoroGame(identity.user_id, timeout=self.inactivity_timeout)
            if single_player:
                game.join(make_bot_id(BotDifficulty.MEDIUM, 1))
            notices, errors = project_events(drain_events(game))
            if errors or not game.events.empty():
                raise RuntimeError("Unexpected errors while creating a lobby")
            now = time()
            record = GameRecord(
                game_id=0,
                chat_id=chat_id,
                engine_data=game.serialize(),
                lifecycle=Lifecycle.LOBBY,
                revision=1,
                use_promo=True,
                randomize_players=True,
                engine_version=self.engine_version,
                created_at=now,
                updated_at=now,
            )
            panel = PanelRecord(
                game_id=0,
                chat_id=chat_id,
                message_id=None,
                view=UiState(screen=Screen.LOBBY, player_id=identity.user_id),
            )
            await insert_game(connection, record, identity, panel)
            await self._sync_bot_users(connection, game)
            await sync_game_players(connection, record, game)
            await add_outbox(
                connection,
                record.game_id,
                chat_id,
                [notice for notice in notices if notice.kind != "game_created"],
            )
            return ActionOutcome(True, record.game_id, record.revision, True)

    @staticmethod
    async def _sync_bot_users(
        connection: aiosqlite.Connection, game: MachiKoroGame
    ) -> None:
        for player in game.players:
            if bot_difficulty(player.player_id) is not None:
                await upsert_user(connection, bot_identity(player.player_id))

    @staticmethod
    def _ensure_human_owner(game: MachiKoroGame) -> None:
        humans = [player for player in game.players if not is_bot_id(player.player_id)]
        if not humans:
            if not game.state.is_game_ended:
                game.cancel(game.owner_id)
            return
        if game.state.is_game_ended or not is_bot_id(game.owner_id):
            return
        old_owner = game.player_map[game.owner_id]
        new_owner = humans[0]
        game.owner_id = new_owner.player_id
        game.emit_event(OwnerChanged(oldowner=old_owner, newowner=new_owner))

    async def _execute(
        self,
        chat_id: int,
        identity: PlayerIdentity,
        operation: Operation,
        game_id: int = 0,
        revision: int = 0,
    ) -> ActionOutcome:
        async with self._lock(chat_id), self.database.transaction() as connection:
            await upsert_user(connection, identity)
            record = (
                await get_active_game(connection, chat_id)
                if not game_id
                else await get_game(connection, game_id)
            )
            if (
                record is None
                or record.chat_id != chat_id
                or record.lifecycle not in (Lifecycle.LOBBY, Lifecycle.ACTIVE)
            ):
                return ActionOutcome(
                    False, game_id or None, errors=[Notice("no_game")]
                )
            if game_id and game_id != record.game_id or revision and revision != record.revision:
                return ActionOutcome(
                    False,
                    record.game_id,
                    record.revision,
                    errors=[Notice("stale")],
                )
            panel = await get_panel(connection, record.game_id)
            if panel is None:
                raise RuntimeError(f"Game {record.game_id} has no panel")
            game = MachiKoroGame.deserialize(record.engine_data)
            previous_state = game.state
            previous_player = game.players[game.current_player].player_id
            failure = operation(record, game, panel)
            if failure is None:
                self._ensure_human_owner(game)
            notices, errors = project_events(drain_events(game))
            if failure is not None:
                return ActionOutcome(
                    False,
                    record.game_id,
                    record.revision,
                    errors=errors + failure,
                )
            if not game.events.empty():
                raise RuntimeError("Event queue must be empty before serialization")
            record.engine_data = game.serialize()
            record.lifecycle = self._lifecycle(game.state)
            record.revision += 1
            record.updated_at = time()
            await save_game(connection, record)
            await self._sync_bot_users(connection, game)
            await sync_game_players(connection, record, game)
            panel.view = self._next_view(
                panel.view, game, previous_state, previous_player
            )
            panel.desired_revision += 1
            await save_panel(connection, panel)
            await add_outbox(connection, record.game_id, chat_id, notices)
            return ActionOutcome(True, record.game_id, record.revision, True)

    @staticmethod
    def _lifecycle(state: GameState) -> Lifecycle:
        if state == GameState.NOT_STARTED:
            return Lifecycle.LOBBY
        if state == GameState.FINISHED:
            return Lifecycle.FINISHED
        if state == GameState.CANCELLED:
            return Lifecycle.CANCELLED
        return Lifecycle.ACTIVE

    @staticmethod
    def _next_view(
        view: UiState,
        game: MachiKoroGame,
        previous_state: GameState,
        previous_player: int,
    ) -> UiState:
        current = game.players[game.current_player].player_id
        was_confirmation = view.screen == Screen.CONFIRM
        if previous_state != game.state or previous_player != current:
            view.details_mode = False
        view.confirm_action = None
        view.confirm_target = None
        view.return_screen = None
        view.card_name = None
        if game.state.is_game_ended:
            view.screen = Screen.RESULTS
            return view
        if game.state == GameState.NOT_STARTED:
            view.screen = Screen.LOBBY
            return view
        if game.state == GameState.ON_ESTABLISHMENT_EXCHANGE:
            view.screen = Screen.EXCHANGE
            view.exchange_opponent = None
            view.exchange_taken = None
            return view
        if game.state == GameState.ON_ESTABLISHMENT_GIVE:
            view.screen = Screen.GIVE
            return view
        view.exchange_opponent = None
        view.exchange_taken = None
        if game.state == GameState.ON_ROLL:
            view.screen = Screen.STATUS
        elif game.state == GameState.ON_BUILD:
            if (
                previous_state != game.state
                or previous_player != current
                or was_confirmation
            ):
                view.screen = Screen.MARKET
                view.page = 0
                view.player_id = current
        return view

    async def active_ai_game_ids(self) -> list[int]:
        records = await list_active_games(self.database.connection)
        return [
            record.game_id
            for record in records
            if record.lifecycle == Lifecycle.ACTIVE
            and is_bot_id(
                record.engine_data["players"][record.engine_data["current_player"]][
                    "player_id"
                ]
            )
        ]

    async def advance_ai(self, game_id: int) -> ActionOutcome:
        initial = await self.snapshot(game_id)
        if initial is None:
            return ActionOutcome(False, game_id, errors=[Notice("no_game")])
        chat_id = initial.record.chat_id
        async with self._lock(chat_id):
            record = await get_game(self.database.connection, game_id)
            if record is None or record.lifecycle != Lifecycle.ACTIVE:
                return ActionOutcome(False, game_id, errors=[Notice("no_game")])
            game = MachiKoroGame.deserialize(record.engine_data)
            if not is_bot_id(game.players[game.current_player].player_id):
                return ActionOutcome(True, game_id, record.revision)
            panel = await get_panel(self.database.connection, game_id)
            if panel is None:
                raise RuntimeError(f"Game {game_id} has no panel")
            previous_state = game.state
            previous_player = game.players[game.current_player].player_id
            self._ensure_human_owner(game)
            steps = 0
            while (
                not game.state.is_game_ended
                and is_bot_id(game.players[game.current_player].player_id)
            ):
                if steps >= 1000:
                    raise RuntimeError(
                        f"AI turn chain exceeded 1000 actions in game {game_id}"
                    )
                bot_id = game.players[game.current_player].player_id
                humans = [
                    player for player in game.players if not is_bot_id(player.player_id)
                ]
                if not humans:
                    self._ensure_human_owner(game)
                    break
                if not self.ai.available or bot_difficulty(bot_id) is None:
                    owner_id = humans[0].player_id
                    game.owner_id = owner_id
                    if not game.kick(owner_id, bot_id):
                        raise RuntimeError(f"Could not remove unavailable bot {bot_id}")
                else:
                    seed = (
                        (game_id << 32)
                        ^ (record.revision << 12)
                        ^ (steps << 8)
                        ^ (-bot_id)
                    )
                    action = await asyncio.to_thread(
                        self.ai.choose, game, bot_id, seed
                    )
                    if not self.ai.apply(
                        game,
                        bot_id,
                        action,
                        lambda dual: roll_dice(self.random_source, dual),
                    ):
                        raise RuntimeError(
                            f"mk2ai produced an illegal action {action!r} for bot {bot_id}"
                        )
                steps += 1
                self._ensure_human_owner(game)
            notices, errors = project_events(drain_events(game))
            if errors:
                raise RuntimeError(f"AI turn produced engine errors: {errors!r}")
            async with self.database.transaction() as connection:
                fresh = await get_game(connection, game_id)
                if fresh is None or fresh.revision != record.revision:
                    raise RuntimeError(f"Game {game_id} changed during AI processing")
                record.engine_data = game.serialize()
                record.lifecycle = self._lifecycle(game.state)
                record.revision += 1
                record.updated_at = time()
                await save_game(connection, record)
                await self._sync_bot_users(connection, game)
                await sync_game_players(connection, record, game)
                panel.view = self._next_view(
                    panel.view, game, previous_state, previous_player
                )
                panel.desired_revision += 1
                await save_panel(connection, panel)
                await add_outbox(connection, game_id, chat_id, notices)
            return ActionOutcome(True, game_id, record.revision, True)

    async def join(
        self, chat_id: int, identity: PlayerIdentity, game_id: int, revision: int
    ) -> ActionOutcome:
        return await self._execute(
            chat_id,
            identity,
            lambda record, game, panel: None if game.join(identity.user_id) else [],
            game_id,
            revision,
        )

    async def add_bot(
        self,
        chat_id: int,
        identity: PlayerIdentity,
        game_id: int,
        revision: int,
        difficulty: str,
    ) -> ActionOutcome:
        try:
            level = BotDifficulty(difficulty)
        except ValueError:
            return ActionOutcome(
                False, game_id, revision, errors=[Notice("unknown_action")]
            )

        def operation(
            record: GameRecord, game: MachiKoroGame, panel: PanelRecord
        ) -> list[Notice] | None:
            if game.state != GameState.NOT_STARTED:
                return [Notice("wrong_state")]
            if not self._can_admin(game, identity.user_id):
                return [self._owner_error(game, identity.user_id)]
            limit = self.bot_limit(record.chat_id)
            if not self.ai.available or not limit:
                return [Notice("bots_disabled")]
            bots = [player for player in game.players if is_bot_id(player.player_id)]
            if len(bots) >= limit:
                return [Notice("bots_limit", {"limit": limit})]
            if len(game.players) >= 5:
                return [Notice("room_full")]
            used_slots = {
                slot
                for player in bots
                if (slot := bot_slot(player.player_id)) is not None
            }
            slot = next(
                (slot for slot in range(1, MAX_BOT_SLOTS + 1) if slot not in used_slots),
                None,
            )
            if slot is None:
                return [Notice("bots_limit", {"limit": limit})]
            return None if game.join(make_bot_id(level, slot)) else []

        return await self._execute(
            chat_id, identity, operation, game_id, revision
        )

    async def remove_last_bot(
        self,
        chat_id: int,
        identity: PlayerIdentity,
        game_id: int,
        revision: int,
    ) -> ActionOutcome:
        def operation(
            record: GameRecord, game: MachiKoroGame, panel: PanelRecord
        ) -> list[Notice] | None:
            if game.state != GameState.NOT_STARTED:
                return [Notice("wrong_state")]
            if not self._can_admin(game, identity.user_id):
                return [self._owner_error(game, identity.user_id)]
            bots = [player for player in game.players if is_bot_id(player.player_id)]
            if not bots:
                return [Notice("no_bots")]
            return None if game.kick(identity.user_id, bots[-1].player_id) else []

        return await self._execute(
            chat_id, identity, operation, game_id, revision
        )

    async def start(
        self, chat_id: int, identity: PlayerIdentity, game_id: int, revision: int
    ) -> ActionOutcome:
        def operation(
            record: GameRecord, game: MachiKoroGame, panel: PanelRecord
        ) -> list[Notice] | None:
            if record.chat_id > 0 and not any(
                is_bot_id(player.player_id) for player in game.players
            ):
                return [Notice("bot_required")]
            return (
                None
                if game.start(
                    identity.user_id,
                    use_promo=record.use_promo,
                    randomize_players=record.randomize_players,
                )
                else []
            )

        return await self._execute(chat_id, identity, operation, game_id, revision)

    async def toggle_setting(
        self,
        chat_id: int,
        identity: PlayerIdentity,
        game_id: int,
        revision: int,
        setting: str,
    ) -> ActionOutcome:
        return await self._execute(
            chat_id,
            identity,
            self._toggle_operation(identity.user_id, setting),
            game_id,
            revision,
        )

    def _toggle_operation(self, user_id: int, setting: str) -> Operation:
        def operation(
            record: GameRecord, game: MachiKoroGame, panel: PanelRecord
        ) -> list[Notice] | None:
            if game.state != GameState.NOT_STARTED:
                return [Notice("wrong_state")]
            if not self._can_admin(game, user_id):
                return [self._owner_error(game, user_id)]
            if setting == "promo":
                record.use_promo = not record.use_promo
            elif setting == "random":
                record.randomize_players = not record.randomize_players
            else:
                return [Notice("unknown_action")]
            return None

        return operation

    @staticmethod
    def _can_admin(game: MachiKoroGame, user_id: int) -> bool:
        if user_id not in game.player_map:
            return False
        return bool(
            user_id == game.owner_id or time() - game.last_op >= game.timeout
        )

    @staticmethod
    def _owner_error(game: MachiKoroGame, user_id: int) -> Notice:
        if user_id not in game.player_map:
            return Notice("not_in_game")
        remains = max(0, int(game.timeout - (time() - game.last_op)))
        return Notice("owner_only", {"seconds": remains})

    async def validate_roll(
        self,
        chat_id: int,
        identity: PlayerIdentity,
        game_id: int,
        revision: int,
    ) -> ActionOutcome:
        async with self._lock(chat_id), self.database.transaction() as connection:
            await upsert_user(connection, identity)
            record = await get_game(connection, game_id)
            if (
                record is None
                or record.chat_id != chat_id
                or record.lifecycle != Lifecycle.ACTIVE
            ):
                return ActionOutcome(False, game_id, errors=[Notice("no_game")])
            if revision != record.revision:
                return ActionOutcome(
                    False,
                    record.game_id,
                    record.revision,
                    errors=[Notice("stale")],
                )
            game = MachiKoroGame.deserialize(record.engine_data)
            current = game.players[game.current_player].player_id
            if current != identity.user_id:
                return ActionOutcome(
                    False,
                    record.game_id,
                    record.revision,
                    errors=[Notice("not_your_turn", {"player_id": current})],
                )
            if game.state != GameState.ON_ROLL:
                return ActionOutcome(
                    False,
                    record.game_id,
                    record.revision,
                    errors=[Notice("wrong_state")],
                )
            return ActionOutcome(True, record.game_id, record.revision)

    async def roll(
        self,
        chat_id: int,
        identity: PlayerIdentity,
        game_id: int,
        revision: int,
        dual: bool,
        dice: Dice | None = None,
    ) -> ActionOutcome:
        if dice is not None:
            values = (dice.dice, dice.dice2)
            if dice.dual != dual or any(
                value is not None and value not in range(1, 7) for value in values
            ):
                raise ValueError("Invalid externally supplied dice")

        def operation(
            record: GameRecord, game: MachiKoroGame, panel: PanelRecord
        ) -> list[Notice] | None:
            rolled = dice or roll_dice(self.random_source, dual)
            return None if game.roll_dice(identity.user_id, dual, rolled) else []

        return await self._execute(chat_id, identity, operation, game_id, revision)

    async def build(
        self,
        chat_id: int,
        identity: PlayerIdentity,
        game_id: int,
        revision: int,
        card_name: str | None,
    ) -> ActionOutcome:
        return await self._execute(
            chat_id,
            identity,
            lambda record, game, panel: (
                None if game.build_card(identity.user_id, card_name) else []
            ),
            game_id,
            revision,
        )

    async def exchange(
        self,
        chat_id: int,
        identity: PlayerIdentity,
        game_id: int,
        revision: int,
        card_given: str,
    ) -> ActionOutcome:
        def operation(
            record: GameRecord, game: MachiKoroGame, panel: PanelRecord
        ) -> list[Notice] | None:
            opponent = panel.view.exchange_opponent
            taken = panel.view.exchange_taken
            if opponent is None or taken is None:
                return [Notice("no_selection")]
            return (
                None
                if game.exchange_establishments(
                    identity.user_id, opponent, card_given, taken
                )
                else []
            )

        return await self._execute(chat_id, identity, operation, game_id, revision)

    async def skip_exchange(
        self, chat_id: int, identity: PlayerIdentity, game_id: int, revision: int
    ) -> ActionOutcome:
        return await self._execute(
            chat_id,
            identity,
            lambda record, game, panel: (
                None if game.dont_exchange_establishments(identity.user_id) else []
            ),
            game_id,
            revision,
        )

    async def give(
        self,
        chat_id: int,
        identity: PlayerIdentity,
        game_id: int,
        revision: int,
        card_name: str,
    ) -> ActionOutcome:
        return await self._execute(
            chat_id,
            identity,
            lambda record, game, panel: (
                None if game.give_establishment(identity.user_id, card_name) else []
            ),
            game_id,
            revision,
        )

    async def confirm(
        self, chat_id: int, identity: PlayerIdentity, game_id: int, revision: int
    ) -> ActionOutcome:
        def operation(
            record: GameRecord, game: MachiKoroGame, panel: PanelRecord
        ) -> list[Notice] | None:
            action = panel.view.confirm_action
            target = panel.view.confirm_target
            if action == "leave":
                return None if game.leave(identity.user_id) else []
            if action == "cancel":
                return None if game.cancel(identity.user_id) else []
            if action == "kick" and target is not None:
                if is_bot_id(int(target)):
                    return [Notice("bot_protected")]
                return None if game.kick(identity.user_id, int(target)) else []
            return [Notice("unknown_action")]

        return await self._execute(chat_id, identity, operation, game_id, revision)

    async def navigate(
        self,
        chat_id: int,
        identity: PlayerIdentity,
        game_id: int,
        action: str,
        value: str = "",
    ) -> ActionOutcome:
        async with self._lock(chat_id), self.database.transaction() as connection:
            await upsert_user(connection, identity)
            record = await get_game(connection, game_id)
            if record is None or record.chat_id != chat_id:
                return ActionOutcome(False, game_id, errors=[Notice("no_game")])
            panel = await get_panel(connection, game_id)
            if panel is None:
                raise RuntimeError(f"Game {game_id} has no panel")
            game = MachiKoroGame.deserialize(record.engine_data)
            view = panel.view
            current = game.players[game.current_player].player_id
            error = self._apply_navigation(game, view, identity.user_id, action, value)
            if error is not None:
                return ActionOutcome(
                    False, record.game_id, record.revision, errors=[error]
                )
            panel.desired_revision += 1
            await save_panel(connection, panel)
            return ActionOutcome(True, record.game_id, record.revision, True)

    @staticmethod
    def _apply_navigation(
        game: MachiKoroGame,
        view: UiState,
        user_id: int,
        action: str,
        value: str,
    ) -> Notice | None:
        current = game.players[game.current_player].player_id
        if action == "market":
            view.screen = Screen.MARKET
            view.player_id = current
        elif action == "details_mode":
            details_screen = {
                GameState.ON_BUILD: Screen.MARKET,
                GameState.ON_ESTABLISHMENT_EXCHANGE: Screen.EXCHANGE,
                GameState.ON_ESTABLISHMENT_GIVE: Screen.GIVE,
            }.get(game.state)
            if view.screen != details_screen:
                return Notice("wrong_state")
            view.details_mode = not view.details_mode
        elif action == "status":
            view.screen = Screen.STATUS
        elif action == "players":
            view.screen = Screen.PLAYERS
        elif action == "city":
            view.player_id = int(value) if value else current
            if view.player_id not in game.player_map:
                return Notice("not_in_game")
            view.screen = Screen.CITY
        elif action == "category":
            view.category = DeckCategory(value)
            view.page = 0
        elif action == "page":
            view.page = max(0, int(value))
        elif action == "card":
            view.return_screen = view.screen
            view.card_name = value
            view.screen = Screen.CARD
        elif action == "back":
            view.screen = view.return_screen or (
                Screen.LOBBY if game.state == GameState.NOT_STARTED else Screen.STATUS
            )
            view.return_screen = None
            view.card_name = None
        elif action == "exchange_opponent":
            if game.state != GameState.ON_ESTABLISHMENT_EXCHANGE:
                return Notice("wrong_state")
            if user_id != current:
                return Notice("not_your_turn", {"player_id": current})
            view.exchange_opponent = int(value)
            view.exchange_taken = None
            view.screen = Screen.EXCHANGE
        elif action == "exchange_taken":
            if game.state != GameState.ON_ESTABLISHMENT_EXCHANGE:
                return Notice("wrong_state")
            if user_id != current:
                return Notice("not_your_turn", {"player_id": current})
            if view.exchange_opponent is None:
                return Notice("no_selection")
            view.exchange_taken = value
            view.screen = Screen.EXCHANGE
        elif action == "exchange_back":
            if game.state != GameState.ON_ESTABLISHMENT_EXCHANGE:
                return Notice("wrong_state")
            if user_id != current:
                return Notice("not_your_turn", {"player_id": current})
            if view.exchange_taken is not None:
                view.exchange_taken = None
            elif view.exchange_opponent is not None:
                view.exchange_opponent = None
            else:
                return Notice("unknown_action")
            view.screen = Screen.EXCHANGE
        elif action == "confirm":
            confirm_action, separator, target = value.partition(".")
            view.confirm_action = confirm_action
            view.confirm_target = target if separator else None
            view.return_screen = view.screen
            view.screen = Screen.CONFIRM
        elif action == "confirm_cancel":
            view.confirm_action = None
            view.confirm_target = None
            view.screen = view.return_screen or (
                Screen.LOBBY if game.state == GameState.NOT_STARTED else Screen.STATUS
            )
            view.return_screen = None
        elif action == "refresh":
            pass
        else:
            return Notice("unknown_action")
        return None

    async def set_chat_language(
        self, chat_id: int, language_code: str
    ) -> int | None:
        locale = normalize_locale(language_code)
        async with self._lock(chat_id), self.database.transaction() as connection:
            await set_language(connection, chat_id, locale)
            record = await get_active_game(connection, chat_id)
            if record is not None:
                panel = await get_panel(connection, record.game_id)
                if panel is not None:
                    panel.desired_revision += 1
                    await save_panel(connection, panel)
            return None if record is None else record.game_id
