# Build a Discord Wordle dashboard from scratch

This tutorial is for someone who knows a little Python and wants to build a bot their friends can use. You will collect Wordle results, store them in SQLite, calculate a leaderboard, and display an interactive dashboard inside Discord. You will also build an opt-in ATC rotation with scheduled reminders.

The finished implementation is on the `build-wordle-dashboard` branch. Your existing Wordle app still runs the game. This bot reads results and coordinates the group; it does not implement Wordle or log into anyone's account.

## What you will build

The dashboard is one Discord message that the bot edits as results arrive. It has a period selector, page buttons, and a button for the current reader's statistics. Native Discord embeds provide the layout. There is no separate website, browser framework, or image renderer.

The main features are:

- Import English daily recaps from the existing Wordle app
- Record human Wordle share text and supported individual app results
- Rank players by daily wins and show averages and solve rates
- Count sole-solver days and keep incomplete timing evidence separate
- Let people volunteer with `/atc join` and leave with `/atc leave`
- Assign one volunteer at 9 a.m. and remind them at 9 p.m. if a solve is unconfirmed
- Retain scores, rotation order, and dashboard controls across restarts

The tutorial uses America/Toronto with midnight as the deadline. Multi-timezone configuration is an extension, not part of this implementation.

## Contents

1. [Prepare a Python project](#step-1-prepare-a-python-project)
2. [Define the rules and trust boundaries](#step-2-define-the-rules-and-trust-boundaries)
3. [Create a Discord application](#step-3-create-a-discord-application)
4. [Connect a minimal bot](#step-4-connect-a-minimal-bot)
5. [Parse results without Discord](#step-5-parse-results-without-discord)
6. [Store source messages and player results](#step-6-store-source-messages-and-player-results)
7. [Calculate the statistics](#step-7-calculate-the-statistics)
8. [Render the dashboard](#step-8-render-the-dashboard)
9. [Add buttons and private views](#step-9-add-buttons-and-private-views)
10. [Read new messages and import history](#step-10-read-new-messages-and-import-history)
11. [Build the ATC rotation](#step-11-build-the-atc-rotation)
12. [Schedule notifications](#step-12-schedule-notifications)
13. [Test the behavior](#step-13-test-the-behavior)
14. [Run and maintain the bot](#step-14-run-and-maintain-the-bot)
15. [Practice with extensions](#step-15-practice-with-extensions)

## Before you start

You need Python 3.11 or newer, Git, a text editor, and a Discord account that can add applications to a test server. You also need [uv](https://docs.astral.sh/uv/getting-started/installation/) to install the dependencies.

Check the tools in your terminal:

```bash
python3 --version
uv --version
git --version
```

On Windows, your Python command may be `py` rather than `python3`. Commands beginning with `uv run` use the project's interpreter on every platform. The file-copy examples use a Unix shell; use `Copy-Item` instead of `cp` in PowerShell.

If Python functions, dictionaries, or exceptions are unfamiliar, first work through the relevant parts of the [Python tutorial](https://docs.python.org/3/tutorial/). You do not need to finish the whole tutorial before starting this project. You do need to understand how to call a function and inspect its return value.

### Follow the finished code

To run the completed project, clone the repository and select its feature branch:

```bash
git clone https://github.com/GAchuzia/discord-bot.git
cd discord-bot
git switch build-wordle-dashboard
uv sync --locked
```

To learn by building, use a separate empty folder instead. Type each small example, run it, then implement the described behavior. Source links point to the finished files so you can compare your result. The intermediate examples are explicitly marked as temporary where they differ from the completed application.

This branch contains a completed implementation, not a commit for every tutorial step. You can make your own checkpoint commits as you progress. Do not copy `.env` or real channel data into those commits.

## Step 1: Prepare a Python project

Start by creating an environment that belongs to this project. A virtual environment keeps the bot's packages separate from other Python programs on your machine.

In your empty learning folder, initialize the project and install the libraries:

```bash
uv init --bare --name wordle-club --python '>=3.11'
uv add 'discord.py>=2.6,<3' 'python-dotenv>=1,<2'
uv add --dev pytest ruff
mkdir wordle_club tests
```

Create an empty `wordle_club/__init__.py`. That file makes `wordle_club` a Python package. Later, `wordle_club/__main__.py` will make the package runnable with `python -m wordle_club`.

The completed project also declares `tzdata` for Windows. Python's `zoneinfo` reads timezone data from the operating system where available, but Windows may need this package. See the final [project configuration](pyproject.toml) for that conditional dependency.

Create `.gitignore` before adding any credentials:

```gitignore
.venv/
.env
__pycache__/
.pytest_cache/
.ruff_cache/
data/
*.sqlite3
*.sqlite3-*
.DS_Store
```

`pyproject.toml` describes the project and its dependency ranges. `uv.lock` records the resolved dependency versions. Commit both so a later installation can use the same resolution. Do not commit `.venv`; another machine creates its own environment.

Verify that Python can import the Discord library:

```bash
uv run python -c 'import discord; print(discord.__version__)'
```

**Checkpoint:** you see a library version, not `ModuleNotFoundError`. Your working directory contains a project file, lockfile, package directory, and test directory.

Read more about [Python virtual environments](https://docs.python.org/3/tutorial/venv.html) and [uv projects](https://docs.astral.sh/uv/guides/projects/).

## Step 2: Define the rules and trust boundaries

Write down the scoring rules before parsing messages. Otherwise a formatting decision can accidentally become a game rule.

This project uses these definitions:

| Term | Rule |
| --- | --- |
| Daily win | Lowest successful guess count for a puzzle date |
| Tie | Every tied player gets one win |
| Average | Total guesses on successful solves divided by successful solves |
| Solve rate | Successful solves divided by recorded attempts |
| Failure | An explicit `X/6`, not an absent player |
| Sole-solver day | A recap exists and exactly one recorded player succeeded |
| Group streak | Consecutive recorded puzzle dates with a successful solve |
| ATC | A volunteer responsible for making sure the group gets a solve |

The main leaderboard sorts by wins, then successful-solve average. A stable user-ID sort resolves otherwise identical rows for display. That final ordering does not give anyone an extra daily win.

### Separate a puzzle date from a message date

A recap posted Tuesday at 10 a.m. describes Monday. Importing it three months later must still give it Monday's puzzle date.

Use the original Discord creation timestamp, convert it to Toronto time, then subtract one calendar day. Never use the date when the import runs.

For human share text, the puzzle number identifies the date. Standard Wordle numbering starts with puzzle zero on June 19, 2021. A copied share from an older puzzle therefore stays on its original date.

### Separate observations from guesses

The message `1 finished game of Wordle` does not say whether someone won. It also does not necessarily identify the result's puzzle date. Counting it as a solve could suppress an ATC reminder after a failure.

A daily recap reveals scores, but not their times. A result shared at 11:15 p.m. proves that it was shared then; it does not prove that the player solved at 11:15 p.m.

The finished bot labels its limited timing statistic **observed late rescues**. It requires a recap plus matching same-day share timestamps for every successful player in the recorded results. Recap-only history has unknown timing. Do not advertise that statistic as a complete history of actual solve times.

### Keep rules separate from Discord

The finished files have these jobs:

| File | Responsibility |
| --- | --- |
| `results.py` | Parse message text into results |
| `store.py` | Store source data, reconcile scores, retain ATC state |
| `stats.py` | Calculate rankings, distributions, and streaks |
| `dashboard.py` | Turn stored facts into Discord embeds |
| `bot.py` | Connect events, commands, history, controls, and scheduling |
| `config.py` | Load and validate environment settings |
| `__main__.py` | Start the process |

Only the Discord-facing files need a network connection. You can test parsing, scores, and rotation locally with made-up IDs.

**Checkpoint:** you can explain why “no post,” `X/6`, and “finished game” are three different things.

## Step 3: Create a Discord application

Use a test server first. Starting the bot in your friends' channel can send real ATC notifications once people join the roster.

1. Open the [Discord Developer Portal](https://discord.com/developers/applications).
2. Create an application and give it a recognizable name.
3. In its **Bot** settings, create or reset the bot token.
4. Store the token in your local `.env`, never in Python source.
5. Enable **Message Content Intent** in the bot settings.
6. Configure a server installation with the `bot` and `applications.commands` scopes.
7. Grant **View Channel**, **Read Message History**, **Send Messages**, and **Embed Links** in the test channel.
8. Install the application in your test server.

The portal's organization can change. The important settings are the bot token, server installation scopes, channel permissions, and Message Content intent. Do not grant Administrator to avoid understanding permissions.

In Discord, enable **Developer Mode** under its advanced settings. This adds context-menu actions for copying server, channel, message, and user IDs.

Copy `.env.example` to `.env` and fill in its values:

```dotenv
DISCORD_TOKEN=BOT_TOKEN_FROM_PORTAL
DISCORD_GUILD_ID=SERVER_ID
WORDLE_CHANNEL_ID=CHANNEL_ID
WORDLE_APP_ID=EXISTING_WORDLE_APPLICATION_ID
DATABASE_PATH=data/wordle.sqlite3
```

These uppercase values are placeholders. Replace the ID placeholders with their actual numeric values. `WORDLE_APP_ID` identifies the existing Wordle application, not your new scorekeeping bot. Discord's application profile or developer tools may expose this ID; verify it against the app that posts the recaps rather than trusting its display name.

A token acts like a password. If it appears in Git, a screenshot, a chat, or a public terminal log, reset it in the portal. Removing the visible text alone does not make the old token safe.

The final [configuration loader](wordle_club/config.py) reads `.env`, checks the token, and rejects missing or nonpositive IDs. It does not attempt a network request to validate the app's identity. That is part of your live test.

**Checkpoint:** the bot appears in the test server. It can remain offline until you run the Python process. You have not pasted a personal Discord account token anywhere.

Useful references are the [discord.py introduction](https://discordpy.readthedocs.io/en/stable/intro.html) and [intents guide](https://discordpy.readthedocs.io/en/stable/intents.html).

## Step 4: Connect a minimal bot

First prove that your token, permissions, and Python environment work. Do not debug a database and Discord setup at the same time.

Create this temporary `hello.py` at the project root:

```python
import os

import discord
from dotenv import load_dotenv

load_dotenv()
intents = discord.Intents.default()
client = discord.Client(intents=intents)


@client.event
async def on_ready():
    print("Connected to Discord")


client.run(os.environ["DISCORD_TOKEN"])
```

Run the temporary program:

```bash
uv run python hello.py
```

When you see `Connected to Discord`, stop it with Ctrl+C. Delete `hello.py` after the completed package replaces it. Running both bots at once would create two connections for the same application and could duplicate work.

### Understand `async def` and `await`

A Discord bot spends much of its time waiting for network input. An asynchronous function can pause at `await` while other work continues. This allows the bot to wait for Discord messages and still handle button presses or a timer.

`await channel.send(...)` waits for Discord's response. A normal Python function such as the score parser does not need `async`; it calculates a result immediately.

An `asyncio.Lock` protects a sequence that spans an `await`. For example, two commands should not simultaneously replace the same shared dashboard message. The final bot uses one lock for dashboard updates and another for history and message ingestion.

### Build the package entry point

The final startup path is:

```text
python -m wordle_club
    -> __main__.py
    -> Config.from_env()
    -> WordleBot(config)
    -> bot.run(token)
```

Read [the entry point](wordle_club/__main__.py) and [configuration loader](wordle_club/config.py) together. `__main__.py` is deliberately short. The module that starts the application should not also contain scoring rules.

**Checkpoint:** your minimal client connects, disconnects cleanly, and never prints its token. You can explain why `await` belongs on a Discord send but not on integer addition.

Learn more in the [discord.py quickstart](https://discordpy.readthedocs.io/en/stable/quickstart.html) and [Python asyncio documentation](https://docs.python.org/3/library/asyncio.html).

## Step 5: Parse results without Discord

Implement [results.py](wordle_club/results.py) before listening to live messages. A parser is a function you can exercise with ordinary strings.

Use two immutable data classes:

```python
from dataclasses import dataclass
from datetime import date, datetime


@dataclass(frozen=True)
class Result:
    user_id: int
    guesses: int | None


@dataclass(frozen=True)
class Submission:
    day: date
    results: tuple[Result, ...]
    recap: bool
    observed_at: datetime | None
```

`None` represents a failed solve. It is not zero guesses. `frozen=True` prevents later code from silently changing a parsed result in place.

`Submission` groups everything from one source message. A recap can include several players. An individual share includes one player.

### Recognize an authoritative recap

The recap header identifies the message type. A score row identifies the score and player mentions. This expression matches a supported row:

```python
SCORE_LINE = re.compile(
    r"^\s*(?:👑\s*)?([1-6X])/6(?:\*)?\s*:\s*(.+?)\s*$",
    re.I,
)
```

The pieces have distinct jobs:

- `^` and `$` require a complete line
- `\s*` permits whitespace
- `(?:👑\s*)?` permits an optional crown without capturing it
- `([1-6X])` captures a successful guess count or failure
- `(?:\*)?` permits a hard-mode marker
- `(.+?)` captures the player portion after the colon

Discord sends a real mention as `<@1234567890>` or `<@!1234567890>`, even though the client displays a name. Parse those numeric IDs. Names can change, collide, or contain punctuation.

A tied row can contain several mentions. Give each mentioned user the same result. Reject a recap if a player appears twice, a score is unsupported, or a score row contains only a plain name. Do not silently import half a recap and then award a sole-solver day from that incomplete data.

You can exercise the completed parser with fake IDs:

```python
from datetime import datetime, timezone
from wordle_club.results import parse_message

text = "Here are yesterday's results:\n2/6: <@101>\nX/6: <@102>"
parsed = parse_message(
    text,
    datetime(2026, 12, 15, 15, tzinfo=timezone.utc),
    99,
    from_app=True,
)
assert parsed.day.isoformat() == "2026-12-14"
assert parsed.results[0].guesses == 2
assert parsed.results[1].guesses is None
```

The `from_app` argument matters. A human should not gain the ability to post an authoritative recap for everyone by copying the header. `bot.py` establishes which app sent a message before calling the parser.

### Read human shares

A share such as `Wordle 1,234 3/6` supplies a puzzle number and score. Remove commas from the number, add it to the Wordle epoch, and attribute the result to the message author.

For an individual app result, require exactly one raw player mention instead. The app itself is not the player. Ambiguous mentions cause a rejection.

Set `observed_at` only for a share posted on its puzzle's Toronto date. A historical share does not establish a current-day rescue. Reject future puzzle dates rather than putting another timezone's puzzle into this group's standings.

### Convert timestamps before using dates

This conversion is the essential recap-date rule:

```python
from datetime import timedelta
from zoneinfo import ZoneInfo

TORONTO = ZoneInfo("America/Toronto")
day = created_at.astimezone(TORONTO).date() - timedelta(days=1)
```

Do not subtract five hours yourself. Toronto changes between standard time and daylight saving time. `ZoneInfo` handles the offset for the actual timestamp.

**Checkpoint:** run `uv run pytest tests/test_results.py -q`. The tests cover recaps, ties, raw mentions, all scores, historical shares, future puzzles, and activity text that must be ignored.

References: [data classes](https://docs.python.org/3/library/dataclasses.html), [regular expressions](https://docs.python.org/3/library/re.html), and [zoneinfo](https://docs.python.org/3/library/zoneinfo.html).

## Step 6: Store source messages and player results

Use SQLite so scores survive a restart. SQLite runs inside your Python process and writes a file. You do not need a separate database server for this group's workload.

The finished [store.py](wordle_club/store.py) uses six tables:

| Table | Stored facts |
| --- | --- |
| `messages` | Source message ID, puzzle day, recap flag, share timestamp |
| `results` | Players and scores associated with each source message |
| `state` | Dashboard reference, selected period, history cursor, rotation queue |
| `roster` | ATC volunteers |
| `turns` | Persisted daily ATC assignments |
| `notices` | Notification reservations and send status |

### Preserve the source relationship

Keep `messages` and `results` separate. If a recap is edited from four players to three, replacing that source message should remove its old fourth result. If you stored only one cumulative row per player, you would not know which source supplied it.

A foreign key connects the tables:

```sql
CREATE TABLE results (
    message_id INTEGER REFERENCES messages(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL,
    guesses INTEGER CHECK(guesses BETWEEN 1 AND 6),
    PRIMARY KEY(message_id, user_id)
);
```

Enable foreign keys on the connection with `PRAGMA foreign_keys = ON`. SQLite does not infer that setting from the schema declaration alone.

The composite primary key prevents the same source from adding the same player twice. `NULL` guesses represent `X/6`, so a failure can be stored without inventing a seventh guess.

### Make ingestion repeatable

A history import can encounter a message already processed live. The safe result is the same set of scores, not a second daily win.

For each source message, perform these operations in one transaction:

1. Delete the old version of that message.
2. Insert its current parsed metadata.
3. Insert its player results.
4. Reconcile scores for the affected day.
5. Commit if the data is consistent; otherwise roll back.

The final `transaction()` context manager starts `BEGIN IMMEDIATE`, commits when the block succeeds, and rolls back on an exception. The block has no `await`, so another asynchronous task cannot interleave a partial write on the same connection.

### Reconcile overlapping evidence

Several messages can describe the same player and puzzle:

- The player posts a share during the day.
- The Wordle app posts a recap the next morning.
- An admin imports both again.

`Store.scores()` groups by puzzle day and user ID. If a recap exists, its score wins over individual shares. If authoritative messages disagree, the store raises `Conflict` and rolls back the attempted ingestion.

A matching individual share can still contribute its observation timestamp. A share reporting `2/6` must not supply timing evidence for a recap that says the player scored `4/6`.

### Store dates explicitly

SQLite stores ISO date strings such as `2026-12-14`. Their lexical order matches their calendar order. Convert dates with `.isoformat()` before binding them rather than relying on deprecated implicit adapters.

Use SQL placeholders for values:

```python
row = connection.execute(
    "SELECT user_id FROM turns WHERE day = ?",
    (day.isoformat(),),
).fetchone()
```

The comma in `(day.isoformat(),)` makes it a one-element tuple. Do not build SQL by formatting strings from Discord input.

**Checkpoint:** ingest the same message twice and confirm you still have one score. Change its score and confirm it is replaced. Delete the source and confirm its results disappear. These behaviors are exercised in `test_store_stats.py`.

Read the [Python SQLite tutorial](https://docs.python.org/3/library/sqlite3.html#tutorial) and [SQLite foreign-key documentation](https://www.sqlite.org/foreignkeys.html).

## Step 7: Calculate the statistics

Implement statistics as functions over the reconciled score list. [stats.py](wordle_club/stats.py) does not know about Discord messages, tokens, or buttons.

### Accumulate player totals

For each result inside the requested period:

1. Increase the player's recorded attempts.
2. Increase the appropriate distribution bucket.
3. For a successful solve, increase successful solves and total guesses.
4. Group the result by puzzle date for daily comparisons.

The important averages are:

```text
average guesses = guesses on successful solves / successful solves
solve rate      = successful solves / recorded attempts
```

A player with no successful solves has no average. Display a dash, not `0.00`; zero would incorrectly look like an unbeatable score.

Do not turn a missing submission into a failed solve. This bot cannot tell whether someone skipped Wordle, solved without sharing, or was omitted from the available app messages.

### Award tied wins

For each date, select successful results. If none exist, nobody wins. Otherwise find the minimum guess count and award every player at that count one win.

A player who solves in two guesses and another who solves in two guesses both win. Posting earlier does not break that tie.

### Count saves conservatively

A sole-solver day is not final while today's results are still arriving. Require an authoritative recap before awarding it.

For observed late rescues, require all of these:

- An authoritative recap exists for the day
- There is at least one successful result
- Every successful player in the reconciled results has a matching same-day observation timestamp
- The earliest of those timestamps falls in the 11 p.m. hour in Toronto

The earliest timestamp earns the observed rescue. If one successful player's time is absent, the bot cannot know whether the group had an earlier solve. Do not fill that gap with the recap's posting time.

### Calculate streaks from dates

Make a sorted set of successful puzzle dates. Walk the set and increase the run when the next date is exactly one day later. Reset the run when there is a gap. Record the longest run as you go.

The current streak remains alive if the latest successful date is today or yesterday. It falls to zero if the latest success is older. This allows a group to play later today without losing yesterday's active streak immediately after midnight.

An import that covers only part of history gives a partial streak. The existing app's advertised 54-day streak cannot fill missing dates or prove scores for players.

**Checkpoint:** use a fixture where two players tie, one fails, and the next day has a different winner. Check wins, averages, and distributions by hand, then compare them with `summarize()`.

## Step 8: Render the dashboard

[dashboard.py](wordle_club/dashboard.py) turns stored scores into `discord.Embed` objects. An embed is Discord's structured card format: a title, description, fields, color accent, and footer.

Start with this temporary card to learn the API:

```python
import discord

embed = discord.Embed(title="🟩 Wordle Club", colour=0x538D4E)
embed.description = "Group streak: 12 days"
embed.add_field(
    name="Leaderboard",
    value="1. <@101> · 3 wins\n2. <@102> · 2 wins",
    inline=False,
)
```

Those are sample values, not actual server statistics. Replace the fixed text with data from `Store.scores()` and `summarize()` when the card structure works.

### Choose a readable Discord layout

Discord embeds are not HTML. You cannot choose arbitrary CSS, fonts, column widths, or responsive breakpoints. A native card follows the user's Discord theme.

Use a list with one player per short block rather than a wide monospace table. Long display names and phone screens make rigid columns fragile. Mentions also render as readable Discord names without copying names into your database.

The completed card uses:

- A green Wordle accent and a text title
- Streak and today's ATC at the top
- A leaderboard showing five players per page
- Wins, average, solve rate, and one- and two-guess counts
- Today's recorded scores, or yesterday's if today has none
- A footer explaining provisional standings and incomplete history

The card does not rely on color alone. Its labels carry the meaning.

### Respect embed limits

Discord limits individual field values and the combined embed size. Building one field with every player eventually fails even if it works for your first four friends.

The implementation limits leaderboard pages to five players and the recent-results field to 15 results. Previous and Next controls navigate the leaderboard. Tests create a larger synthetic group and check field lengths against Discord's limits.

Do not mistake `len(embed)` for the number of fields. In `discord.py` it reports the combined character count of the relevant text.

### Show the limits of timing data

Player stats display the full guess distribution, sole-solver days, and observed late rescues. A separate timing-coverage field states that recap-only days have unknown timing.

A literal `0` without that explanation would suggest that historical timing had been checked. The label and coverage note are part of correct reporting, not decorative copy.

**Checkpoint:** build an embed from synthetic scores in a Python test. Check the title, player mentions, page bounds, and length of every field before sending it to Discord.

Read about [discord.py embeds](https://discordpy.readthedocs.io/en/stable/api.html#discord.Embed).

## Step 9: Add buttons and private views

A Discord message can have a `discord.ui.View` attached. The view contains buttons and select menus. Each component callback receives an interaction describing who used it.

The completed `DashboardView` in [bot.py](wordle_club/bot.py) provides:

- A Today / This month / All time selector
- Previous and Next page buttons
- A Refresh button
- A My stats button that replies privately

A callback usually needs to acknowledge the interaction promptly. Call `interaction.response.defer()` before work that might take time, then edit the original response or send a follow-up.

### Distinguish shared and private state

There is one shared channel message. If a friend selects All time there, everyone sees All time. Save its selected period and page in SQLite so automatic refreshes do not unexpectedly switch back.

`/leaderboard` sends an ephemeral, private copy. Its view keeps its own period and page in memory. It does not overwrite the shared card's stored state. Private controls expire after five minutes; run the command again for another private view.

`My stats` also sends an ephemeral response, so the channel is not filled with individual reports.

### Make shared controls survive restarts

A persistent Discord view needs stable custom IDs and no timeout. The implementation uses IDs such as `wordle:period` and `wordle:refresh`.

During `setup_hook()`, register a matching view with `self.add_view(...)`. Discord can then route button interactions on the old dashboard to the restarted process. Saving only the message ID is not enough; the component handlers must also be registered.

Private views do not need this persistence. They are temporary responses rather than the group's permanent dashboard.

### Avoid unexpected pings

The bot defaults to `discord.AllowedMentions.none()`. A dashboard can show `<@USER_ID>` as a readable mention without pinging every player every time it refreshes.

ATC notifications explicitly allow only the selected volunteer's user mention. They do not allow `@everyone` or role pings.

**Checkpoint:** in your test server, create a dashboard, use its controls, stop the bot, restart it, and use the same message's controls again. Confirm that `/leaderboard` does not change the shared card's filter.

See [Discord UI views](https://discordpy.readthedocs.io/en/stable/interactions/api.html#discord.ui.View) and [interaction responses](https://discordpy.readthedocs.io/en/stable/interactions/api.html#discord.InteractionResponse).

## Step 10: Read new messages and import history

Wire the tested parser into Discord events only after parsing and storage work locally.

### Filter messages before parsing

`is_source()` accepts messages only from the configured server and channel. Automated messages must also match the configured Wordle application ID. Other bots and unrelated webhooks are ignored.

Do not trust the visible username `Wordle`. A different account can use the same name. The message's application ID, or the bot author ID when no application ID is attached, is the identity check.

Human share text is allowed, but only for the author's own score. It does not receive recap authority.

### Read text and embeds, not images

Discord messages can carry text in several places:

- Main message content
- Embed titles and descriptions
- Embed field names and values

`message_text()` combines those strings for the parser. It does not scrape rendered HTML, read image grids, or interpret internal activity state.

The screenshot you started with is not enough to prove the exact API payload. A live trial with the existing app is still necessary. If the recap exposes only plain names rather than raw mentions, the parser rejects it instead of guessing which member it means.

### Handle edits and deletes

Use raw edit and delete events because the corresponding message may not be in `discord.py`'s in-memory cache.

For an edit, fetch the source message and ingest its replacement. For a deletion, remove that source's stored results. Bulk deletions follow the same rule for each source ID.

An edited individual result loses its observation timestamp. Its original creation time does not prove when the final score text appeared. This avoids turning an early unrelated message edited after 11 p.m. into invented timing evidence.

Ignore edits to the bot's own dashboard. Otherwise editing the dashboard can trigger another dashboard edit and create a feedback loop.

### Import old messages in batches

The admin command `/import-history` scans recent channel history. Its `limit` is a count of messages scanned, not a count of result messages. Ordinary conversations use part of that limit.

After a batch, the command reports recorded, ignored, and rejected counts. It also returns the oldest scanned message ID. Use that as `before` to continue farther back:

```text
/import-history limit:100
/import-history limit:1000 before:OLDEST_MESSAGE_ID
```

`OLDEST_MESSAGE_ID` is the numeric ID returned by the preceding import. Do not paste an entire message URL into that option.

Repeated batches are safe because ingestion replaces source records. Import the same batch again after fixing a parser issue or correcting the Wordle application ID.

### Catch up after a disconnect

The store keeps a cursor for the newest processed live source message. Reconnect catch-up reads newer history in ascending order and advances that cursor as it goes.

A lock prevents live events from racing the history walk. On a fresh installation, the bot establishes a starting cursor; older history is imported explicitly through the admin command.

Catch-up does not discover edits or deletions to old messages that occurred while the bot was offline. Re-import an edited historical range when needed. A deleted offline message cannot be rediscovered by listing history. Use the admin `/forget-source message_id:` command to remove its stored source. That command is also useful for an invalid edit that was rejected while its previous valid record remained intact. If a source still exists, a later import can read it again.

**Checkpoint:** import the same test results twice and verify that the leaderboard does not change the second time. Edit a live recap and confirm it updates. Delete it and confirm its scores disappear unless another source still supplies them.

Read about [message history](https://discordpy.readthedocs.io/en/stable/api.html#discord.TextChannel.history) and [raw events](https://discordpy.readthedocs.io/en/stable/api.html#discord.on_raw_message_edit).

## Step 11: Build the ATC rotation

ATC membership is explicit. A player appearing in a recap does not automatically volunteer them for reminders.

`/atc join` inserts the caller's user ID into `roster`. `/atc leave` removes it. Both commands affect only the caller; they cannot silently enroll another person.

### Use a shuffled round

Independent random choice can pick the same friend repeatedly while skipping someone else for weeks. A shuffled round gives each volunteer one turn before refilling the queue.

The algorithm is:

1. Return today's saved assignment if it exists.
2. Read the current volunteer roster.
3. Remove departed volunteers from the saved queue.
4. If the queue is empty, shuffle the current roster.
5. At a round boundary, avoid repeating yesterday's ATC when possible.
6. Remove the first queued volunteer and save the remaining queue.
7. Insert today's assignment in `turns`.

Save the queue and assignment in the same transaction. Restarting after an assignment must not draw another volunteer.

### Decide what happens when membership changes

The finished behavior is explicit:

- A new volunteer joins the next shuffled round.
- Leaving removes future queued turns.
- Leaving does not cancel an assignment already made for today.
- An empty roster produces no assignment or ATC ping.
- Downtime does not create backdated ATC turns.

There is no handoff command in this version. If someone cannot cover their existing turn, the group arranges coverage in chat. Add a handoff later only after deciding who may initiate it and whether the replacement's future queue position changes.

### Exercise the store directly

You can test a round without Discord:

```python
from datetime import date, timedelta
from wordle_club.store import Store

store = Store(":memory:")
for user_id in (101, 102, 103):
    store.add_member(user_id)
start = date(2026, 12, 15)
turns = [store.assign(start + timedelta(days=i)) for i in range(3)]
assert set(turns) == {101, 102, 103}
assert store.assign(start) == turns[0]
store.close()
```

The exact order varies. The invariant is that the first round contains every member once. Tests should assert that property rather than a lucky order from one random draw.

**Checkpoint:** close and reopen a file-backed store after the first assignment. The assignment and remaining queue must survive. Removing a volunteer must not silently assign today's turn to someone else.

## Step 12: Schedule notifications

`discord.ext.tasks.loop` runs a check every minute. Each check converts the supplied UTC time to Toronto time, determines the local day, and decides which actions are due.

The schedule is:

| Local time | Action |
| --- | --- |
| Before 9 a.m. | No new assignment |
| At or after 9 a.m. | Assign and announce today's ATC if not already announced |
| At or after 9 p.m. | Remind today's ATC if no successful solve is recorded |

A minute-based check is easier to exercise than a program that sleeps until tomorrow's exact second. Pass `now` into `tick()` so tests can supply a fixed winter or summer timestamp.

### Persist notification claims

A process can stop between sending a Discord message and saving that it was sent. Retrying blindly after restart could ping your friend twice.

The implementation reserves `(day, kind)` before sending. The database primary key prevents a second reservation for that same assignment or reminder. After Discord confirms the send, mark the notice `sent`.

There is a trade-off: a crash after reservation but before sending can leave a notification unsent. A network failure can also leave the outcome uncertain. The bot records that state and does not automatically resend. `/status` reports the uncertain/failed count so an admin can check the channel and send a manual reminder.

This is not exactly-once delivery. Explain the trade-off rather than claiming the database makes a remote message send atomic.

### Do not mistake “unknown” for “failed”

The 9 p.m. reminder checks whether a successful result is recorded for today. With recap-only data, the app might reveal today's success tomorrow morning.

The reminder therefore says no successful solve is **confirmed**. It asks the ATC to check with the group. It does not accuse everyone of failing.

The bot does not award a sole-solver day at 9 p.m. A later player could still solve before midnight. That credit waits for recap evidence.

### Handle downtime without a burst of old pings

After reconnecting at noon, the bot can announce today's assignment late. It does not send an assignment for every missed historical day.

After reconnecting after 9 p.m., both today's assignment and its conditional reminder may be due. Persistent reservations prevent the same notices from repeating every minute.

**Checkpoint:** supply winter and summer UTC timestamps that correspond to 9 a.m. Toronto. Confirm one assignment ping, even after a second tick. Add a known success and confirm the 9 p.m. reminder is skipped.

Read the [discord.py task helpers](https://discordpy.readthedocs.io/en/stable/ext/tasks/index.html).

## Step 13: Test the behavior

The tests use synthetic Discord IDs and in-memory or temporary databases. They do not need your token and do not connect to Discord.

Run the suite and style checks:

```bash
uv run pytest -q
uv run ruff check --isolated --select E4,E7,E9,F,I .
uv run ruff format --isolated --line-length 100 --check .
```

`--isolated` keeps a parent directory's lint settings from changing these commands. The selected rules check syntax-related issues, unused imports, and import ordering. Formatting is checked separately.

### Test at each boundary

The existing tests are grouped by responsibility:

| Test file | Main checks |
| --- | --- |
| `test_results.py` | Parsing, dates, mentions, failures, unsupported activity |
| `test_store_stats.py` | Reimports, conflicts, reconciliation, scoring, streaks, saved rotation |
| `test_discord.py` | Source filters, embed text, dashboard limits, command registration, scheduler |
| `test_lifecycle.py` | Reconnect cursor, edit-loop prevention, uncertain sends, source removal |
| `test_commands.py` | Runtime admin permissions, opt-in membership, private filters, repeat imports |

A parser test should pass a string and assert the parsed facts. It should not simulate the whole Discord connection.

A store test should write to a real SQLite database. Mocking SQL calls would only prove that a particular query string was used, not that edits or rollbacks actually work.

A scheduler test should replace the Discord send boundary while keeping the real scheduler and real store. `AsyncMock` stands in for the network call because the caller awaits it.

### Make regressions visible

For every important fix, make the test fail without the behavior it is intended to protect. For example:

1. Temporarily change the win logic so ties award only one winner.
2. Run the tied-win test and see it fail.
3. Restore the correct implementation.
4. Run the suite again.

That failure proves the assertion distinguishes the correct rule from the broken one. A test that passes both versions does not protect the rule.

### Perform a live test separately

Offline tests cannot establish what the existing Wordle app actually sends. Before inviting the group to rely on the bot:

1. Configure the test server and channel IDs.
2. Start one bot process.
3. Run `/setup-dashboard` and inspect the card on desktop and phone.
4. Import a small set of actual recaps.
5. Compare every score with the original messages.
6. Repeat the import and confirm there are no duplicates.
7. Use the same dashboard controls after restarting the process.
8. Join and leave ATC with a test member.
9. Confirm a normal dashboard refresh sends no pings.

Do not change the production system clock to test reminders. Use automated tests for arbitrary times, or test at the scheduled time with volunteers who expect the ping.

**Checkpoint:** all offline checks pass, and the live checklist records what was verified. An untested real app payload remains an explicit unknown.

See [pytest's introduction](https://docs.pytest.org/en/stable/getting-started.html) and [AsyncMock](https://docs.python.org/3/library/unittest.mock.html#unittest.mock.AsyncMock).

## Step 14: Run and maintain the bot

This bot needs a process that stays connected to Discord. GitHub Pages cannot run it, and a scheduled job that runs once daily cannot handle message events or button clicks continuously.

For the first deployment, a computer that stays awake is enough. A small server or your future NAS can run it too. The important requirements are a supported Python version, outbound network access, persistent storage, and one supervised process.

### Start the completed bot

From the project directory, use:

```bash
uv sync --locked
uv run python -m wordle_club
```

The relative database path is resolved from the working directory. Set an absolute `DATABASE_PATH` on a server if the service manager might start it elsewhere.

Configure your service manager to restart the process after a failure, but do not run two copies. Even though notification claims are stored, two copies can race dashboard setup or process overlapping events in ways this single-process design does not promise to support.

### Back up the state

The database contains scores, source IDs, ATC volunteers, queue order, assignments, and notification state. Losing it is more than losing a cached leaderboard.

For a manual backup:

1. Stop the bot.
2. Copy `data/wordle.sqlite3` to your backup location.
3. Verify that the copy exists and has a nonzero size.
4. Restart the bot.

To restore, stop the process and replace its database with the backup before restarting. Do not import the backup into a second live bot accidentally. Keep `.env` in a separate secure backup, not in a public repository.

For online backups, learn SQLite's backup API before copying a database that is being written. This project documents the stop-and-copy path to avoid pretending a live file copy is always sufficient.

### Understand what gets stored

The database stores numeric Discord identifiers, scores, dates, observation timestamps, and rotation state. It does not need avatars, message bodies, actual guessed words, or a list of all server members.

Even though IDs are not display names, they still identify Discord users. Treat the database as private server data. Ask the group before exporting their results elsewhere.

The bot logs fixed event categories rather than full message bodies. `/status` shows a rejected message ID so an admin can inspect the source in Discord.

### Diagnose common failures

| Symptom | Check |
| --- | --- |
| Missing token or invalid ID at startup | Fill in `.env` and run from the project directory |
| Bot connects but sees no message text | Enable Message Content intent in the portal and restart |
| No slash commands | Check the configured guild ID and application installation scopes |
| Imports record nothing | Check channel history permission, Wordle app ID, and English recap format |
| Imports reject score rows | Verify that actual payloads contain raw user mentions and supported scores |
| Buttons stop responding after restart | Check that the process is running and persistent views registered |
| Dashboard disappears | Recreate it with `/setup-dashboard` after deletion is processed |
| Dashboard updates but nobody gets pinged | Normal; only ATC notifications intentionally ping |
| ATC reminder appears after someone played | Activity is not proof of a successful solve; a recap may arrive tomorrow |
| Streak is shorter than the Wordle app's | Import more history and inspect missing puzzle dates |
| A past edit does not appear | Re-import that history range; reconnect only catches newer messages |
| An offline-deleted source still affects scores | Remove its stored record with `/forget-source message_id:` |
| Notice is uncertain or failed | Check channel history before sending a manual replacement |
| All state disappears after redeployment | Put `DATABASE_PATH` on persistent storage and restore the backup |

### Keep public claims aligned with evidence

Do not claim real-server operation from offline tests. A screenshot supplied by a person demonstrates what the Discord client renders, not every field an API sends.

Document which formats you observed during the live test. If the Wordle app changes them, add a synthetic fixture and a failing parser test before changing the parser. Avoid storing a raw message export with your friends' account details in Git.

**Checkpoint:** restart the deployed process and confirm the same scores, dashboard reference, and ATC assignment remain. Test restoring a backup in an offline copy before you need it during an outage.

## Step 15: Practice with extensions

The first version should be useful before it grows. These exercises build on specific boundaries rather than adding a framework for hypothetical scale.

### Add timezone configuration

Replace the hard-coded timezone only after deciding which settings are per installation and which are per server. Update recap dating, current-day selection, scheduler hours, and timestamp-based statistics together.

Test a UTC date that differs from the local date, both daylight-saving transitions, and imports made long after the original message. A settings variable alone is not a completed timezone feature.

### Add an ATC handoff

Decide who may hand off a turn and whether the recipient must consent. Decide whether accepting a handoff consumes their queued turn. Preserve a history of the original assignment rather than erasing it.

Write tests for a repeated button click, a volunteer leaving during the handoff, and a restart between requesting and accepting it.

### Improve timing evidence

Start by inspecting an actual app result that contains a copyable score and player identity. Do not infer outcomes from an image thumbnail or a generic finished-game activity message.

If the app does not expose reliable timing, a separate opt-in command could record a player's declaration. Label it self-reported and keep it distinct from API observations. Do not silently turn reports into verified actual solve times.

### Add longer-term charts

A chart of guess distributions can be useful, but keep a text equivalent in the embed for readers who cannot use the image. Avoid a full web dashboard until the native card no longer meets the group's needs.

### Add more servers

This is a schema and permission change. Every score, source, setting, ATC queue, and notification key needs a server scope. A single global store with several channel IDs would mix groups.

Test tenant isolation before enabling the bot in a second server. Keep the single-server restriction explicit until that work is complete.

## What to learn next

Use the references below when you need deeper explanations of the tools you now used:

- [Python tutorial](https://docs.python.org/3/tutorial/) for functions, modules, classes, and exceptions
- [discord.py documentation](https://discordpy.readthedocs.io/en/stable/) for events and application commands
- [Python asyncio](https://docs.python.org/3/library/asyncio.html) for asynchronous I/O and locks
- [Python SQLite](https://docs.python.org/3/library/sqlite3.html) for transactions and database backups
- [Discord application commands](https://discord.com/developers/docs/interactions/application-commands) for the platform's command model
- [pytest documentation](https://docs.pytest.org/en/stable/) for fixtures and regression tests

You have rebuilt the main path when a real recap becomes stored scores, the dashboard reflects those scores, and the same state survives a restart. Keep the unknowns visible, especially the difference between a recorded share and an actual solve time.
