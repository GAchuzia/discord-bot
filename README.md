# Wordle Club

A Python Discord bot that keeps a Wordle leaderboard for a group of friends. It reads the existing Wordle app's daily recap, imports past results, and maintains one interactive dashboard message. Volunteers can join a shuffled ATC rotation to take responsibility for getting the day's Wordle solved.

[Build it from scratch](GUIDE.md) explains the Python, Discord, database, statistics, dashboard, and scheduling code step by step.

## Dashboard

The bot uses a native Discord embed, so it follows each reader's Discord theme. It does not host a website or generate an image of a table.

```text
🟩 Wordle Club
Group streak: … days · Longest: …
Today's ATC: @volunteer
This month · America/Toronto

Leaderboard
1. @player · … wins
   ↳ … avg · …% solved · … ones / … twos

Results · Dec 14
@player · 2/6
@player · X/6

[Today / This month / All time ▾]
[Previous] [Next] [Refresh] [My stats]
```

Five players appear per leaderboard page. Period changes on the shared message are visible to everyone. `/leaderboard` opens a private copy instead.

## Run locally

Requires Python 3.11 or newer and [uv](https://docs.astral.sh/uv/getting-started/installation/).

```bash
uv sync --locked
cp .env.example .env
```

Fill in `.env` using the [Discord setup instructions](GUIDE.md#step-3-create-a-discord-application). Keep the token private. Enable **Message Content Intent**, install the bot in a test server, and grant it these permissions in the Wordle channel:

- View Channel
- Read Message History
- Send Messages
- Embed Links

The installation needs the `bot` and `applications.commands` scopes. Do not grant Administrator. The bot does not need Server Members intent, permission to manage messages, or permission to send messages in other channels.

Start one bot process:

```bash
uv run python -m wordle_club
```

In the test server, run `/setup-dashboard`. You need **Manage Server** permission for setup, imports, and status. Pin the dashboard manually if you want it near the top of the channel.

## Configure the bot

| Environment variable | Meaning |
| --- | --- |
| `DISCORD_TOKEN` | Your new bot's secret token |
| `DISCORD_GUILD_ID` | The one server this installation serves |
| `WORDLE_CHANNEL_ID` | The channel containing Wordle results and the dashboard |
| `WORDLE_APP_ID` | Application ID of the existing Wordle app; not your new bot |
| `DATABASE_PATH` | SQLite file, default `data/wordle.sqlite3` |

Server, channel, and application IDs must be positive integers. The bot only accepts automated result messages from the configured Wordle app. Human Wordle share text is attributed to its author. Do not use a personal Discord account token.

## Use the commands

| Command | Who | What it does |
| --- | --- | --- |
| `/setup-dashboard` | Admin | Creates the shared dashboard in the configured channel |
| `/leaderboard` | Anyone | Opens a private interactive dashboard |
| `/stats member:` | Anyone | Shows a player's all-time results; defaults to yourself |
| `/atc join` | Anyone | Adds yourself to the volunteer roster |
| `/atc leave` | Anyone | Removes yourself from future turns; today's assignment remains |
| `/atc roster` | Anyone | Lists volunteers and today's assignment |
| `/import-history limit:1000` | Admin | Imports the most recent 1,000 channel messages |
| `/import-history before:MESSAGE_ID` | Admin | Imports an older batch |
| `/status` | Admin | Shows recorded player-days, the last rejected source, and notification uncertainty |
| `/forget-source message_id:` | Admin | Removes a stored source deleted or made invalid while offline |

Imports scan all messages in each batch but only store recognized results. The response includes the oldest scanned message ID to use as `before` for the next batch. A batch can contain up to 5,000 messages. Start with a small batch in your real channel to verify the app's message format and permissions.

Repeated imports do not duplicate scores. Recap messages are authoritative over individual shares for the same player and puzzle date. Conflicting authoritative recaps are rejected rather than silently selecting one. Live edits and deletions update stored results. Re-import affected history after edits that happened while the bot was offline; reconnect catch-up reads new messages, not past edits. For an offline deletion or a now-invalid edited source, use `/forget-source` with its original message ID. An existing message can return on a later import.

## Scoring rules

- Lowest successful guess count wins the day. Tied players each receive a daily win.
- Main ranking is daily wins, then average guesses, then user ID for stable ordering.
- Average guesses includes successful solves only. Solve rate includes recorded failures. Not posting is not counted as a failure.
- Player stats include the distribution of `1/6` through `6/6` and `X/6`.
- A sole-solver day requires a recap and exactly one successful player among recorded results.
- Group streaks count consecutive puzzle dates with at least one successful result. Missing dates break the recorded streak.
- Today remains provisional. Your existing Wordle app's streak number is not copied into the bot's calculated streak.

All dates and notifications use **America/Toronto**, with midnight as the deadline. Recaps saying "yesterday's results" belong to the local date before their original Discord creation time, even when imported much later. English recaps are supported. Other languages and other timezones are not implemented.

## ATC schedule

Volunteers receive one turn each in a shuffled round before the next round starts. A round boundary avoids assigning the previous day's ATC again when at least two volunteers remain. New volunteers enter the next round. Leaving removes queued turns but does not erase an existing daily assignment.

- **9 a.m. Toronto:** assign and ping today's ATC
- **9 p.m. Toronto:** ping that ATC once if no successful result is recorded for today

The timer checks once a minute. If the bot reconnects after a scheduled hour, it can send that day's missed notification late. It does not assign historical ATC turns for downtime days. Keep one process running, on a machine that stays awake, with persistent storage.

## What Discord does not tell us

The supplied daily recap provides scores but not solve times. "Was playing" and "1 finished game of Wordle" do not prove a successful solve. Image-only grids and activity metadata are not interpreted.

The bot can record timestamped, copyable individual results such as `Wordle 1,234 3/6`. An app result also needs exactly one Discord player mention. The displayed **observed late rescues** statistic counts the first recorded successful share after 11 p.m. only when a daily recap exists and every recorded successful player has a matching same-day timestamp. Edited individual results do not establish timing.

This measures sharing time, not the actual solve time. Historical recap-only days have unknown timing; zero observed rescues does not prove a player never rescued the streak. The 9 p.m. reminder says "no successful solve is confirmed" because a solve might not be visible until tomorrow's recap. Full automatic late-rescue detection for the existing Wordle activity is unverified and may not be possible from its public messages.

## Check the code

```bash
uv run pytest -q
uv run ruff check --isolated --select E4,E7,E9,F,I .
uv run ruff format --isolated --line-length 100 --check .
```

Tests exercise parsing, imports, deduplication, edited and deleted results, tied wins, streaks, partial timing evidence, restart-safe rotation, embed limits, and notification scheduling. Discord network calls are replaced in tests; the app's real payload and server permissions still need live verification.

## Store and recover data

SQLite stores Discord user IDs, message IDs, scores, dates, observed share timestamps, and the ATC state. It does not store message bodies, avatars, tokens, or Wordle guesses. Names and mentions are rendered by Discord. Do not commit the database or `.env`.

Stop the process before copying `data/wordle.sqlite3` for a backup or restoring it. A missing database creates an empty installation, including an empty roster and dashboard reference. Restore the backup rather than starting a second bot against a new file by accident.

A notification is reserved before Discord receives it. If sending fails or the process crashes at that point, the bot does not blindly resend and risk duplicate pings. `/status` counts uncertain/failed sends; check the channel and send a manual reminder if needed.

## License

[MIT](LICENSE).
