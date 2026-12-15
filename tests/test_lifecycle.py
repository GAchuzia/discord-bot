import asyncio
from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
import pytest

from wordle_club.bot import WordleBot
from wordle_club.config import Config

CONFIG = Config("test-only", 1, 2, 3, ":memory:")


def source(message_id, *, edited=False):
    return SimpleNamespace(
        id=message_id,
        content="Here are yesterday's results:\n2/6: <@101>",
        embeds=[],
        guild=SimpleNamespace(id=1),
        channel=SimpleNamespace(id=2),
        author=SimpleNamespace(id=3, bot=True),
        application_id=3,
        webhook_id=None,
        created_at=datetime(2026, 12, 15, 15, tzinfo=timezone.utc),
        edited_at=None,
    )


class HistoryChannel:
    def __init__(self, messages):
        self.messages = messages
        self.requests = []

    async def history(self, **kwargs):
        self.requests.append(kwargs)
        selected = self.messages
        if kwargs.get("after"):
            selected = [m for m in selected if m.id > kwargs["after"].id]
        if kwargs.get("limit") is not None:
            selected = selected[-kwargs["limit"] :]
        for message in selected:
            yield message


def test_first_connection_sets_cursor_and_reconnect_imports_only_new_messages():
    async def run():
        bot = WordleBot(CONFIG)
        channel = HistoryChannel([source(10)])
        bot.source_channel = channel
        await bot.catch_up()
        assert bot.store.get("cursor") == 10
        assert bot.store.scores() == []
        channel.messages.append(source(11))
        await bot.catch_up()
        assert bot.store.get("cursor") == 11
        assert bot.store.scores()[0]["guesses"] == 2
        await bot.close()

    asyncio.run(run())


def test_dashboard_edit_event_is_ignored_instead_of_reediting_itself():
    async def run():
        bot = WordleBot(CONFIG)
        own = source(20)
        own.author = SimpleNamespace(id=4, bot=True)
        own.application_id = 4
        bot.source_channel = SimpleNamespace(fetch_message=AsyncMock(return_value=own))
        bot.refresh_dashboard = AsyncMock()
        await bot.on_raw_message_edit(SimpleNamespace(channel_id=2, message_id=20))
        bot.refresh_dashboard.assert_not_awaited()
        await bot.close()

    asyncio.run(run())


def test_edited_individual_share_cannot_supply_original_creation_time():
    async def run():
        bot = WordleBot(CONFIG)
        msg = source(10)
        msg.content = "Wordle 2,005 2/6"
        msg.author = SimpleNamespace(id=101, bot=False)
        msg.application_id = None
        msg.edited_at = msg.created_at
        assert await bot.record(msg) == "recorded"
        assert bot.store.scores()[0]["observed_at"] is None
        await bot.close()

    asyncio.run(run())


def test_forget_source_command_removes_only_requested_source():
    async def run():
        bot = WordleBot(CONFIG)
        await bot.record(source(10))
        await bot.record(source(11))
        interaction = SimpleNamespace(
            response=SimpleNamespace(defer=AsyncMock()), followup=SimpleNamespace(send=AsyncMock())
        )
        await bot.tree.get_command("forget-source").callback(interaction, "10")
        assert len(bot.store.scores()) == 1
        assert bot.store.db.execute("SELECT id FROM messages").fetchone()[0] == 11
        await bot.close()

    asyncio.run(run())


@pytest.mark.parametrize(
    "failure",
    [
        OSError("connection lost"),
        discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "missing permission"),
    ],
)
def test_failed_notification_is_not_blindly_retried(failure):
    async def run():
        bot = WordleBot(CONFIG)
        bot.source_channel = SimpleNamespace(send=AsyncMock(side_effect=failure))
        await bot.notify(date(2026, 12, 15), "reminder", "hello", 101)
        await bot.notify(date(2026, 12, 15), "reminder", "hello", 101)
        assert bot.source_channel.send.await_count == 1
        assert bot.store.uncertain_notices() == 1
        await bot.close()

    asyncio.run(run())


def test_no_assignment_is_made_during_disconnect_or_history_import():
    async def run():
        bot = WordleBot(CONFIG)
        bot.source_channel = SimpleNamespace(send=AsyncMock())
        bot.store.add_member(101)
        now = datetime(2026, 12, 15, 15, tzinfo=timezone.utc)
        await bot.tick(now)
        assert bot.store.assignment(now.date()) is None
        bot.is_ready = lambda: True
        async with bot.import_lock:
            await bot.tick(now)
        assert bot.store.assignment(now.date()) is None
        await bot.close()

    asyncio.run(run())
