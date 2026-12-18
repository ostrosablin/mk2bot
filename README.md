# mk2bot

A Telegram bot for playing **Machi Koro 2** in group chats or against computer players in private chats. It uses aiogram 3 for Telegram, SQLite for persistent games, `mk2lib` for the rules engine, and the optional `mk2ai` package for computer players.

Official instance of this bot runs as @machi_koro_2_bot in Telegram.

## Features

- Games for 2–5 players, including the landmark promo pack and configurable turn-order randomization.
- English and Russian interfaces.
- Persistent, resumable games with one active lobby or game per chat.
- A single interactive panel for lobby controls, dice, market, cities, exchanges, and results.
- Native Telegram dice for human rolls.
- Easy, medium, and hard computer players powered by `mk2ai`.
- Background AI processing, panel recovery, notification retries, and Telegram rate limiting.

## Requirements

- Python 3.11 or newer.
- A Telegram bot token from [BotFather](https://t.me/BotFather).
- SQLite, included with Python.

## Installation

Clone the repository, then create and activate a virtual environment in its root:

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
```

For development with the AI, tests, and type checker:

```bash
python -m pip install -e ./mk2ai -e '.[tests,linting]'
```

This installs the corrected `mk2lib>=1.1.3` rules engine. An upstream checkout can still be installed editable when developing the engine itself.

For human-only group games, omit `-e ./mk2ai`. The application detects whether `mk2ai` is available at startup.

## Running

Set the bot token and start long polling:

```bash
export MK2BOT_TOKEN='your-telegram-bot-token'
python -m mk2bot
```

The `mk2bot` console command is equivalent. By default, state is stored in `mk2bot.db` in the current working directory. The database schema is created automatically.

Computer players are installed but disabled until their chat-specific limits are configured. For example:

```bash
export MK2BOT_SINGLEPLAYER_BOTS=1
export MK2BOT_GROUP_BOTS=4
python -m mk2bot
```

Each limit accepts a value from 0 to 4. Private-chat games require computer players; group games can be played entirely by humans.

## Playing

Available commands:

- `/start` — open the main menu or replace the current game panel with a fresh message.
- `/status` — replace the current game panel with a fresh message.
- `/help` — show a short rules summary and a link to the full rules.
- `/language` — choose English or Russian.

In a group, use `/start`, create a lobby, and let the other players join. The lobby administrator can toggle the promo pack and random turn order, add or remove computer players when enabled, and start the game. Use the panel buttons for all subsequent actions.

A player wins by building three landmarks or by building the Launch Pad for an immediate victory. Rules links can be replaced through the configuration below.

## Configuration

Configuration is read from environment variables when the process starts.

| Variable | Default | Purpose |
| --- | --- | --- |
| `MK2BOT_TOKEN` | Required | Telegram bot token. |
| `MK2BOT_DB_PATH` | `mk2bot.db` | SQLite database path. |
| `MK2BOT_TIMEOUT` | `1800` | Lobby administrator inactivity timeout in seconds. |
| `MK2BOT_SINGLEPLAYER_BOTS` | `0` | Maximum computer players in a private game, from 0 to 4. |
| `MK2BOT_GROUP_BOTS` | `0` | Maximum computer players in a group game, from 0 to 4. |
| `MK2BOT_GROUP_RATE_LIMIT` | `20` | Content-message budget per group chat and rate window; `0` disables group content pacing. |
| `MK2BOT_GROUP_RATE_WINDOW` | `60` | Group rate-window length in seconds. |
| `MK2BOT_GROUP_RATE_SOFT_FRACTION` | `0.5` | Fraction of the group budget at which progressive pacing begins. |
| `MK2BOT_RATE_SAFETY_MARGIN` | `0.05` | Extra delay in seconds added to group rate calculations. |
| `MK2BOT_RULES_URL_RU` | Built-in Russian rules URL | Russian rules link. Falls back to `MK2BOT_RULES_URL` when set. |
| `MK2BOT_RULES_URL_EN` | Built-in English rules URL | English rules link. |

The default links are defined in `mk2bot/config.py`. The application does not load `.env` files itself; use the shell or a service manager to provide the environment.

## Project layout

- `mk2bot/` — Telegram handlers, game service, persistence, rendering, localization, AI integration, and delivery recovery.
- `mk2ai/` — independently packaged stateless controllers and position evaluation. See [mk2ai/README.md](mk2ai/README.md) for algorithm details.
- `mk2lib/` — upstream Machi Koro 2 rules engine checkout, with its own package, tests, and documentation.
- `tests/` — bot service, Telegram boundary, recovery, localization, AI integration, and randomized full-game tests.
- `pyproject.toml` — application dependencies, console entry point, pytest settings, and strict mypy settings.

### Application flow

`handlers.py` converts Telegram commands and callbacks into `GameService` operations. The service deserializes a `mk2lib` game, applies an action, projects engine events into notices, and saves the new state and panel metadata in a transaction. `screens.py` and `keyboards.py` render snapshots without changing game state. `panels.py` edits the panel for navigation-only updates and replaces it after public event messages, `/start`, `/status`, or the refresh button, keeping the panel below new chat activity. It falls back to a fresh message when editing fails. Notification delivery, retries, and recovery use the same boundary. `ai_queue.py` schedules computer turns outside the request handler.

## Development and verification

With the virtual environment activated, run from the repository root:

```bash
# Telegram bot tests
python -m pytest

# Telegram bot static typing
python -m mypy mk2bot

# AI tests and static typing
python -m pytest -q mk2ai/tests
python -m mypy mk2ai/mk2ai --config-file mk2ai/pyproject.toml

# Rules engine tests
(cd mk2lib && python -m pytest)
```

Tests use in-memory or temporary SQLite databases and mocked Telegram objects; they do not require a bot token.

### Localization

English text is stored as gettext message IDs in the source. Russian translations live in `mk2bot/locales/ru/LC_MESSAGES/messages.po`, with the compiled `messages.mo` included as package data. After changing translations, compile catalogs with:

```bash
pybabel compile -d mk2bot/locales -D messages
```

Keep source strings, the Russian catalog, and the compiled catalog in sync, and run the localization-sensitive tests before submitting a UI change.

See [AGENTS.md](AGENTS.md) for architecture invariants and contributor workflows.
