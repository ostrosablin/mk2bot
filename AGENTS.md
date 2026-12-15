# AGENTS.md

Guidance for coding agents and contributors working in this repository.

## Scope and repository layout

This file applies to the repository root and all subdirectories unless a more specific `AGENTS.md` is added.

The workspace contains three Python packages:

- `mk2bot/`: the Telegram application. Requires Python 3.11+ and uses aiogram 3, aiosqlite, Babel, and `mk2lib`.
- `mk2ai/`: optional, independently packaged controllers and evaluators. Requires Python 3.11+ and depends only on the public `mk2lib` API. Its README contains detailed algorithm documentation.

The root pytest configuration adds the repository root and `mk2ai/` to `PYTHONPATH`. Install the packages editable when developing so runtime imports match test imports.

## Setup and commands

Use an activated virtual environment, or replace `python` with `.venv/bin/python` in these commands.

```bash
python -m pip install mk2lib -e ./mk2ai -e '.[tests,linting]'
```

Run checks from the repository root:

```bash
# Bot tests and strict typing
python -m pytest
python -m mypy mk2bot

# AI tests and strict typing
python -m pytest -q mk2ai/tests
python -m mypy mk2ai/mk2ai --config-file mk2ai/pyproject.toml
```

Run the checks for every package changed. For bot changes, the full root suite is the standard verification. Run focused tests while iterating, then the applicable full suites before finishing. Do not treat import checks or compilation as substitutes for behavioral tests.

Tests must not contact Telegram or require `MK2BOT_TOKEN`. Use the existing in-memory database fixtures, deterministic random sources, and aiogram mocks.

## Architecture and boundaries

### Rules and game state

- `mk2lib` is the authority for legal actions, prices, payments, card effects, turn transitions, and victory. Do not duplicate those rules in Telegram handlers, renderers, or bot-side shortcuts.
- `GameService` in `mk2bot/service.py` coordinates game mutations. The normal mutation path is: acquire the per-chat lock, open a database transaction, deserialize the engine state, apply one operation, drain and project every engine event, then save game state, players, panel state, and outbox notices atomically.
- The engine event queue must be empty before serialization. Add explicit projection and rendering support for every new event or error type.
- `GameRecord.revision` implements optimistic concurrency for callbacks. Preserve stale-panel rejection and increment revisions exactly once per committed game mutation.
- Navigation changes `PanelRecord.view`; it should not invent game-state changes. Screen transitions after engine actions belong in `GameService._next_view`.
- The database enforces one lobby or active game per chat. Preserve this invariant when changing lifecycle handling.

### Persistence

- `db.py` owns the SQLite schema and transaction wrapper. `repository.py` owns row serialization and queries. `models.py` contains persisted domain records and UI state.
- Engine state is stored as JSON from `MachiKoroGame.serialize()` and restored with `deserialize()`. Keep the stored `engine_version` meaningful.
- Use `Database.transaction()` for related writes. Do not perform partial game, panel, player, and outbox updates in separate transactions.
- Schema changes need a migration strategy; `CREATE TABLE IF NOT EXISTS` does not migrate existing databases. `PRAGMA user_version` is available for schema versioning.
- Tests use `:memory:` or temporary paths. Avoid test writes to the default `mk2bot.db`.

### Telegram and rendering

- `handlers.py` translates commands and `GameCallback` values into service calls. Keep business rules out of handlers.
- `screens.py` renders a `Snapshot`; `keyboards.py` builds callback data. Rendering must be side-effect free and must tolerate persisted UI state from earlier revisions.
- `panels.py` owns panel edits, content hashes, desired/rendered revisions, outbox retries, and recovery. Preserve recovery behavior after restarts and Telegram failures.
- Route Telegram API operations through `TelegramRateLimiter` where the existing boundary does so. Respect `TelegramRetryAfter` and avoid unbounded notification or panel tasks.
- Panels are suppressed while a computer player is acting. Publish the resulting state after the AI chain finishes.
- Human dice values come from Telegram's `sendDice`; computer rolls use the configured random source. Tests can supply explicit `Dice` values through the service.
- Panel text uses HTML parse mode. Escape player names, card names, and other dynamic text with the existing helpers. Keep messages within Telegram limits.

### Computer players

- Keep `mk2ai` optional. Human-only group games must still work when the import is unavailable; bot configuration is independently limited to 0–4 computer players per chat.
- Bot identity encoding and difficulty mapping belong in `bots.py`. Do not replace encoded negative player IDs with Telegram user IDs.
- `ai_queue.py` schedules and recovers pending AI turns. `GameService.advance_ai()` executes consecutive computer actions and commits the chain once, checking that the database revision did not change during processing.
- Expensive controller selection runs with `asyncio.to_thread`. Do not move blocking heuristic search onto the event loop.
- AI action execution must go through `mk2lib`. A controller returning an illegal action is an error, not a state to repair in the UI.
- `mk2ai` controllers are stateless between decisions. Simulations clone games with serialization and must not mutate the source game.
- Serialized engine state includes deck order. AI evaluation must use only information visible to the player; use `PublicMarket` rather than hidden deck state. Preserve deterministic seeds and test new search logic for source-state immutability and hidden-information leaks.

## Coding conventions

- Match the existing module structure and naming. The code uses `from __future__ import annotations`, typed functions, slot dataclasses, `StrEnum`, and async context managers.
- Root and AI mypy configurations are strict. The root configuration deliberately excludes `mk2ai/`; type-check this package in it's own scope.
- Keep dependencies within the version ranges in the relevant `pyproject.toml`. Confirm an import or API exists before relying on it.
- Add tests beside the existing tests for the package being changed. Reuse fixtures and helpers rather than creating parallel test infrastructure.
- Preserve deterministic behavior in tests by injecting clocks, sleep functions, random sources, and seeds as existing modules do.
- Prefer focused changes. Update comments, docstrings, README configuration, and this file when behavior they describe changes.
- Do not commit runtime databases, caches, or generated test output. The gettext `.po` and compiled `.mo` catalogs are intentional package files and should remain synchronized.

## Localization

English source strings are gettext message IDs. Russian translations are in `mk2bot/locales/ru/LC_MESSAGES/messages.po`; the compiled `messages.mo` is shipped with the package.

For all user-facing additions or changes:

1. Route strings through `Translator.gettext()` or `ngettext()` as appropriate.
2. Preserve named placeholders and escape dynamic HTML values before interpolation.
3. Update the Russian `.po` catalog and compile it:

   ```bash
   pybabel compile -d mk2bot/locales -D messages
   ```

4. Exercise both English and Russian in tests, including plural forms and dynamic card or player names where relevant.

Adding another language also requires locale normalization and language-selection UI changes; adding files alone is insufficient.

## Documentation and delivery checklist

Before completing a change:

- Verify the affected user or developer workflow, not only static imports.
- Run the relevant test suites and strict mypy commands listed above.
- Check both game persistence and Telegram rendering when changing their boundary.
- Update `README.md` for setup, configuration, commands, or user-facing behavior changes.
- Update `AGENTS.md` when package boundaries, commands, or architecture invariants change.
- Inspect version-control status and remove only artifacts created by your own checks.
