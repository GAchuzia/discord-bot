import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from discord import app_commands

from wordle_club.bot import DashboardView, WordleBot
from wordle_club.config import Config

CONFIG = Config("test-only", 1, 2, 3, ":memory:")


def interaction(*, manage=False):
    return SimpleNamespace(
        guild_id=1,
        user=SimpleNamespace(id=101),
        permissions=SimpleNamespace(manage_guild=manage),
        response=SimpleNamespace(defer=AsyncMock(), send_message=AsyncMock()),
        followup=SimpleNamespace(send=AsyncMock()),
        edit_original_response=AsyncMock(),
    )


def test_admin_commands_enforce_manage_server_at_runtime():
    async def run():
        bot = WordleBot(CONFIG)
        for name in ["setup-dashboard", "import-history", "forget-source", "status"]:
            command = bot.tree.get_command(name)
            assert command.default_permissions.manage_guild
            for check in command.checks:
                with pytest.raises(app_commands.MissingPermissions):
                    check(interaction())
                assert check(interaction(manage=True))
        await bot.close()

    asyncio.run(run())


def test_join_leave_and_private_view_do_not_change_shared_filter():
    async def run():
        bot = WordleBot(CONFIG)
        bot.store.set("dashboard_period", "month")
        atc = bot.tree.get_command("atc")
        await atc.get_command("join").callback(interaction())
        assert bot.store.members() == [101]
        private = DashboardView(bot, shared=False)
        await private.update(interaction(), period="all")
        assert private.period == "all"
        assert bot.store.get("dashboard_period") == "month"
        await atc.get_command("leave").callback(interaction())
        assert bot.store.members() == []
        await bot.close()

    asyncio.run(run())


def test_import_can_be_repeated_and_paged_without_double_counting():
    from test_lifecycle import HistoryChannel, source

    async def run():
        bot = WordleBot(CONFIG)
        bot.source_channel = HistoryChannel([source(10), source(11)])
        command = bot.tree.get_command("import-history")
        first = interaction(manage=True)
        await command.callback(first, limit=100)
        assert len(bot.store.scores()) == 1
        assert "2 result messages" in first.followup.send.call_args.args[0]
        await command.callback(interaction(manage=True), limit=100, before="12")
        assert len(bot.store.scores()) == 1
        await bot.close()

    asyncio.run(run())
