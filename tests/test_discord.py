import asyncio
from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord

from wordle_club.bot import DashboardView, WordleBot, is_source, message_text
from wordle_club.config import Config
from wordle_club.dashboard import build_dashboard, player_stats
from wordle_club.results import Result, Submission

CONFIG = Config("test-only", 1, 2, 3, ":memory:")


def message(content="", *, bot=True, app_id=3, channel=2, guild=1, message_id=10):
    return SimpleNamespace(
        content=content,
        embeds=[],
        guild=SimpleNamespace(id=guild),
        channel=SimpleNamespace(id=channel),
        author=SimpleNamespace(id=3 if bot else 101, bot=bot),
        application_id=app_id,
        webhook_id=None,
        id=message_id,
        created_at=datetime(2026, 12, 15, 15, tzinfo=timezone.utc),
        edited_at=None,
    )


def test_only_configured_server_channel_and_app_are_read():
    assert is_source(message(), CONFIG)
    assert is_source(message(bot=False), CONFIG)
    assert not is_source(message(app_id=4), CONFIG)
    assert not is_source(message(channel=4), CONFIG)
    assert not is_source(message(guild=4), CONFIG)


def test_embed_text_is_available_without_image_recognition():
    msg = message("header")
    embed = discord.Embed(title="title", description="description")
    embed.add_field(name="scores", value="2/6: <@101>")
    msg.embeds = [embed]
    assert message_text(msg) == "header\ntitle\ndescription\nscores\n2/6: <@101>"


def test_dashboard_paginates_within_discord_limits_and_stats_show_unknown_timing(store):
    day = date(2026, 12, 14)
    store.ingest(1, Submission(day, tuple(Result(10**17 + i, 3) for i in range(50)), True, None))
    embed, page, pages = build_dashboard(store, day, "all", 2)
    assert page == 2 and pages == 10
    assert "<@100000000000000010>" in embed.fields[0].value
    assert all(len(f.value) <= 1024 for f in embed.fields)
    assert len(embed) < 6000
    assert "unknown" in player_stats(store, 10**17, day).fields[-1].value


def test_commands_and_persistent_controls_register_without_a_connection():
    async def run():
        bot = WordleBot(CONFIG)
        assert {c.name for c in bot.tree.get_commands()} == {
            "leaderboard",
            "stats",
            "setup-dashboard",
            "atc",
            "import-history",
            "status",
            "forget-source",
        }
        assert DashboardView(bot).is_persistent()
        await bot.close()

    asyncio.run(run())


def test_activity_is_ignored_and_recaps_are_recorded():
    async def run():
        bot = WordleBot(CONFIG)
        assert (
            await bot.record(message("hamnahQ was playing\n1 finished game of Wordle")) == "ignored"
        )
        assert await bot.record(message("Here are yesterday's results:\n2/6: <@101>")) == "recorded"
        assert bot.store.scores()[0]["guesses"] == 2
        assert await bot.record(message("Here are yesterday's results:\n2/6: @name")) == "rejected"
        assert bot.store.scores()[0]["guesses"] == 2
        await bot.close()

    asyncio.run(run())


def test_scheduler_pings_only_atc_and_deduplicates_across_ticks():
    async def run():
        bot = WordleBot(CONFIG)
        bot.source_channel = SimpleNamespace(send=AsyncMock())
        bot.is_ready = lambda: True
        bot.store.add_member(101)
        await bot.tick(datetime(2026, 12, 15, 13, tzinfo=timezone.utc))
        assert bot.source_channel.send.await_count == 0
        await bot.tick(datetime(2026, 12, 15, 14, tzinfo=timezone.utc))
        await bot.tick(datetime(2026, 12, 15, 14, 1, tzinfo=timezone.utc))
        assert bot.source_channel.send.await_count == 1
        call = bot.source_channel.send.call_args
        assert "<@101>" in call.args[0]
        assert call.kwargs["allowed_mentions"].everyone is False
        await bot.tick(datetime(2026, 12, 16, 2, tzinfo=timezone.utc))
        await bot.tick(datetime(2026, 12, 16, 2, 1, tzinfo=timezone.utc))
        assert bot.source_channel.send.await_count == 2
        assert "no successful solve is confirmed" in bot.source_channel.send.call_args.args[0]
        await bot.close()

    asyncio.run(run())


def test_scheduler_skips_reminder_when_a_success_is_known_and_handles_dst():
    async def run():
        bot = WordleBot(CONFIG)
        bot.source_channel = SimpleNamespace(send=AsyncMock())
        bot.is_ready = lambda: True
        bot.store.add_member(101)
        day = date(2026, 7, 15)
        bot.store.ingest(1, Submission(day, (Result(101, 2),), False, None))
        await bot.tick(datetime(2026, 7, 15, 13, tzinfo=timezone.utc))
        assert bot.source_channel.send.await_count == 1
        await bot.tick(datetime(2026, 7, 16, 1, tzinfo=timezone.utc))
        assert bot.source_channel.send.await_count == 1
        await bot.close()

    asyncio.run(run())
