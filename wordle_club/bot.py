import asyncio
import logging
from dataclasses import replace
from datetime import date, datetime, timezone

import discord
from discord import app_commands
from discord.ext import tasks

from .config import Config
from .dashboard import PERIODS, build_dashboard, player_stats
from .results import TORONTO, InvalidResult, parse_message
from .store import Conflict, Store

log = logging.getLogger(__name__)


def message_text(message: discord.Message) -> str:
    parts = [message.content]
    for embed in message.embeds:
        parts.extend([embed.title or "", embed.description or ""])
        for field in embed.fields:
            parts.extend([field.name, field.value])
    return "\n".join(parts)


def is_source(message: discord.Message, config: Config) -> bool:
    if not message.guild or message.guild.id != config.guild_id:
        return False
    if message.channel.id != config.channel_id:
        return False
    if message.author.bot:
        return (message.application_id or message.author.id) == config.wordle_app_id
    return not message.webhook_id


class DashboardView(discord.ui.View):
    def __init__(self, bot: "WordleBot", *, shared=True, period="month", page=0):
        super().__init__(timeout=None if shared else 300)
        self.bot, self.shared, self.period, self.page = bot, shared, period, page
        self.period_select.placeholder = PERIODS[period]

    async def update(self, interaction: discord.Interaction, period=None, step=0):
        await interaction.response.defer()
        async with self.bot.dashboard_lock:
            if self.shared:
                self.period = self.bot.store.get("dashboard_period", "month")
                self.page = self.bot.store.get("dashboard_page", 0)
            self.period = period or self.period
            self.page = 0 if period else self.page + step
            embed, self.page, _ = build_dashboard(
                self.bot.store, self.bot.today(), self.period, self.page
            )
            if self.shared:
                self.bot.store.set("dashboard_period", self.period)
                self.bot.store.set("dashboard_page", self.page)
            await interaction.edit_original_response(
                embed=embed,
                view=DashboardView(
                    self.bot, shared=self.shared, period=self.period, page=self.page
                ),
                allowed_mentions=discord.AllowedMentions.none(),
            )

    @discord.ui.select(
        custom_id="wordle:period",
        options=[
            discord.SelectOption(label=label, value=value) for value, label in PERIODS.items()
        ],
    )
    async def period_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        await self.update(interaction, period=select.values[0])

    @discord.ui.button(label="Previous", custom_id="wordle:previous", row=1)
    async def previous(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.update(interaction, step=-1)

    @discord.ui.button(label="Next", custom_id="wordle:next", row=1)
    async def next_page(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.update(interaction, step=1)

    @discord.ui.button(label="Refresh", custom_id="wordle:refresh", row=1)
    async def refresh(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.update(interaction)

    @discord.ui.button(label="My stats", custom_id="wordle:stats", row=1)
    async def stats(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(
            embed=player_stats(self.bot.store, interaction.user.id, self.bot.today()),
            ephemeral=True,
        )

    async def on_error(self, interaction, error, item):
        log.error("Dashboard interaction failed: %s", type(error).__name__)
        text = "The dashboard could not update. Try again or ask an admin to check `/status`."
        if interaction.response.is_done():
            await interaction.followup.send(text, ephemeral=True)
        else:
            await interaction.response.send_message(text, ephemeral=True)


class CommandTree(app_commands.CommandTree):
    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.guild_id != self.client.config.guild_id:
            await interaction.response.send_message(
                "Use this bot in its configured server.", ephemeral=True
            )
            return False
        if not self.client.source_channel:
            await interaction.response.send_message(
                "The Wordle channel is not ready. Try again shortly.", ephemeral=True
            )
            return False
        return True


class WordleBot(discord.Client):
    def __init__(self, config: Config):
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(intents=intents, allowed_mentions=discord.AllowedMentions.none())
        self.config = config
        self.store = Store(config.database)
        self.tree = CommandTree(self)
        self.dashboard_lock = asyncio.Lock()
        self.import_lock = asyncio.Lock()
        self.source_channel = None
        register_commands(self)

    @staticmethod
    def today():
        return datetime.now(TORONTO).date()

    async def setup_hook(self):
        self.add_view(DashboardView(self))
        guild = discord.Object(id=self.config.guild_id)
        self.tree.copy_global_to(guild=guild)
        await self.tree.sync(guild=guild)
        self.clock.start()

    async def on_ready(self):
        try:
            self.source_channel = await self.fetch_channel(self.config.channel_id)
            if not isinstance(self.source_channel, discord.TextChannel):
                raise ValueError("WORDLE_CHANNEL_ID must identify a server text channel")
            if self.source_channel.guild.id != self.config.guild_id:
                raise ValueError("WORDLE_CHANNEL_ID must belong to DISCORD_GUILD_ID")
            log.info("Connected; watching the configured Wordle channel")
            await self.catch_up()
            await self.refresh_dashboard()
        except ValueError as error:
            self.source_channel = None
            log.error("%s", error)
        except discord.HTTPException as error:
            self.source_channel = None
            log.error(
                "Startup catch-up failed: %s; check permissions and reconnect", type(error).__name__
            )

    async def record(self, message: discord.Message):
        if not is_source(message, self.config):
            return "ignored"
        try:
            submission = parse_message(
                message_text(message),
                message.created_at,
                message.author.id,
                from_app=message.author.bot,
            )
            if submission:
                if message.edited_at and not submission.recap:
                    submission = replace(submission, observed_at=None)
                self.store.ingest(message.id, submission)
                return "recorded"
            self.store.delete_message(message.id)
            return "ignored"
        except (InvalidResult, Conflict, OverflowError) as error:
            # Store IDs and a fixed category, never message content or exception payloads.
            self.store.set(
                "last_rejected", {"message_id": message.id, "reason": type(error).__name__}
            )
            log.warning("Source message rejected: %s", type(error).__name__)
            return "rejected"

    async def catch_up(self):
        async with self.import_lock:
            cursor = self.store.get("cursor")
            if not cursor and self.source_channel:
                latest = [message async for message in self.source_channel.history(limit=1)]
                if latest:
                    self.store.set("cursor", latest[0].id)
            elif self.source_channel:
                async for message in self.source_channel.history(
                    limit=None, after=discord.Object(id=cursor), oldest_first=True
                ):
                    await self.record(message)
                    self.store.set("cursor", message.id)

    async def on_message(self, message):
        if not self.source_channel or not is_source(message, self.config):
            return
        # Catch-up owns the cursor while it walks history in message order.
        async with self.import_lock:
            result = await self.record(message)
            self.store.set("cursor", max(message.id, self.store.get("cursor", 0)))
        if result == "recorded":
            await self.refresh_dashboard()

    async def on_raw_message_edit(self, payload):
        if payload.channel_id != self.config.channel_id or not self.source_channel:
            return
        try:
            message = await self.source_channel.fetch_message(payload.message_id)
            if not is_source(message, self.config):
                return
            async with self.import_lock:
                result = await self.record(message)
            if result != "rejected":
                await self.refresh_dashboard()
        except discord.NotFound:
            pass

    async def on_raw_message_delete(self, payload):
        if payload.channel_id == self.config.channel_id:
            self.store.delete_message(payload.message_id)
            await self.refresh_dashboard()

    async def on_raw_bulk_message_delete(self, payload):
        if payload.channel_id == self.config.channel_id:
            for message_id in payload.message_ids:
                self.store.delete_message(message_id)
            await self.refresh_dashboard()

    async def refresh_dashboard(self):
        message_id = self.store.get("dashboard_message_id")
        if not message_id or not self.source_channel:
            return
        async with self.dashboard_lock:
            period = self.store.get("dashboard_period", "month")
            embed, page, _ = build_dashboard(
                self.store, self.today(), period, self.store.get("dashboard_page", 0)
            )
            try:
                message = self.source_channel.get_partial_message(message_id)
                await message.edit(embed=embed, view=DashboardView(self, period=period, page=page))
            except discord.NotFound:
                self.store.set("dashboard_message_id", None)
                log.warning("Dashboard was deleted; run /setup-dashboard")
            except discord.HTTPException as error:
                log.error("Dashboard update failed: %s", type(error).__name__)

    async def notify(self, day: date, kind: str, content: str, user_id: int):
        if not self.store.claim_notice(day, kind):
            return
        try:
            await self.source_channel.send(
                content,
                allowed_mentions=discord.AllowedMentions(
                    users=[discord.Object(id=user_id)], roles=False, everyone=False
                ),
            )
        except discord.HTTPException:
            self.store.finish_notice(day, kind, "failed")
            log.error("ATC notification failed; inspect /status before sending a manual reminder")
        except OSError:
            log.error("ATC notification outcome uncertain; check /status and channel history")
        else:
            self.store.finish_notice(day, kind, "sent")

    async def tick(self, now: datetime):
        local = now.astimezone(TORONTO)
        day = local.date()
        if not self.is_ready() or not self.source_channel or self.import_lock.locked():
            return
        atc = self.store.assign(day) if local.hour >= 9 else self.store.assignment(day)
        if atc and local.hour >= 9:
            await self.notify(
                day,
                "assignment",
                f"🎯 <@{atc}>, you're today's ATC. Make sure Wordle is solved "
                "and a result is shared before midnight Toronto time.",
                atc,
            )
        if atc and local.hour >= 21:
            solved = any(r["guesses"] for r in self.store.scores(day, day))
            if not solved:
                await self.notify(
                    day,
                    "reminder",
                    f"🌙 <@{atc}>, no successful solve is confirmed for today. "
                    "Check with the group before midnight. The Wordle app may "
                    "not expose results until tomorrow's recap.",
                    atc,
                )
        await self.refresh_dashboard()

    @tasks.loop(minutes=1)
    async def clock(self):
        try:
            await self.tick(datetime.now(timezone.utc))
        except (discord.HTTPException, OSError, Conflict) as error:
            log.error("Scheduled update failed: %s", type(error).__name__)

    @clock.before_loop
    async def before_clock(self):
        await self.wait_until_ready()

    async def close(self):
        self.clock.cancel()
        await super().close()
        self.store.close()


def register_commands(bot: WordleBot):
    @bot.tree.command(name="leaderboard", description="Open a private Wordle dashboard")
    async def leaderboard(interaction: discord.Interaction):
        embed, _, _ = build_dashboard(bot.store, bot.today())
        await interaction.response.send_message(
            embed=embed, view=DashboardView(bot, shared=False), ephemeral=True
        )

    @bot.tree.command(name="stats", description="See a player's scores and streak saves")
    async def stats(interaction: discord.Interaction, member: discord.Member | None = None):
        await interaction.response.send_message(
            embed=player_stats(bot.store, (member or interaction.user).id, bot.today()),
            ephemeral=True,
        )

    @bot.tree.command(name="setup-dashboard", description="Post the shared dashboard in Wordle")
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.checks.has_permissions(manage_guild=True)
    async def setup_dashboard(interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        async with bot.dashboard_lock:
            if bot.store.get("dashboard_message_id"):
                await interaction.followup.send(
                    "A dashboard already exists. Delete it before replacing it."
                )
                return
            embed, _, _ = build_dashboard(bot.store, bot.today())
            message = await bot.source_channel.send(embed=embed, view=DashboardView(bot))
            bot.store.set("dashboard_message_id", message.id)
            bot.store.set("dashboard_period", "month")
            bot.store.set("dashboard_page", 0)
        await interaction.followup.send(f"Dashboard created: {message.jump_url}. You can pin it.")

    atc = app_commands.Group(name="atc", description="Join or leave the Wordle ATC rotation")

    @atc.command(name="join", description="Volunteer for the shuffled ATC rotation")
    async def join(interaction: discord.Interaction):
        added = bot.store.add_member(interaction.user.id)
        await interaction.response.send_message(
            "You're in. New members enter when the next round begins."
            if added
            else "You're already in the ATC roster.",
            ephemeral=True,
        )

    @atc.command(name="leave", description="Leave future ATC rotations")
    async def leave(interaction: discord.Interaction):
        removed = bot.store.remove_member(interaction.user.id)
        await interaction.response.send_message(
            "You left the roster. An existing assignment for today stays yours."
            if removed
            else "You're not in the ATC roster.",
            ephemeral=True,
        )

    @atc.command(name="roster", description="Show volunteers and today's ATC")
    async def roster(interaction: discord.Interaction):
        members = bot.store.members()
        assigned = bot.store.assignment(bot.today())
        text = "\n".join(f"<@{i}>" for i in members) or "No volunteers yet. Use `/atc join`."
        await interaction.response.send_message(
            text[:1800] + (f"\nToday's ATC: <@{assigned}>" if assigned else ""), ephemeral=True
        )

    bot.tree.add_command(atc)

    @bot.tree.command(name="import-history", description="Import past Wordle results (admin)")
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.describe(before="Optional message ID: import older messages before this ID")
    async def import_history(
        interaction: discord.Interaction,
        limit: app_commands.Range[int, 1, 5000] = 1000,
        before: str | None = None,
    ):
        if before and (not before.isdecimal() or int(before) <= 0):
            await interaction.response.send_message(
                "Before must be a positive message ID.", ephemeral=True
            )
            return
        if bot.import_lock.locked():
            await interaction.response.send_message("An import is already running.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        counts = {"recorded": 0, "ignored": 0, "rejected": 0}
        oldest = None
        async with bot.import_lock:
            async for message in bot.source_channel.history(
                limit=limit,
                before=discord.Object(id=int(before)) if before else None,
                oldest_first=False,
            ):
                oldest = message.id
                counts[await bot.record(message)] += 1
        await bot.refresh_dashboard()
        await interaction.followup.send(
            f"Import: {counts['recorded']} result messages, {counts['ignored']} ignored, "
            f"{counts['rejected']} rejected.\n"
            + (
                f"To continue older history, use `/import-history before:{oldest}`. "
                if oldest
                else "No older messages found. "
            )
            + "Repeat imports do not duplicate scores.",
            ephemeral=True,
        )

    @bot.tree.command(
        name="forget-source", description="Remove a deleted or incorrect source (admin)"
    )
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.checks.has_permissions(manage_guild=True)
    async def forget_source(interaction: discord.Interaction, message_id: str):
        if not message_id.isdecimal() or int(message_id) <= 0:
            await interaction.response.send_message(
                "Provide a positive source message ID.", ephemeral=True
            )
            return
        await interaction.response.defer(ephemeral=True)
        async with bot.import_lock:
            bot.store.delete_message(int(message_id))
        await bot.refresh_dashboard()
        await interaction.followup.send(
            "Stored source removed. If it still exists, a future import will read it again.",
            ephemeral=True,
        )

    @bot.tree.command(name="status", description="Check import and notification health (admin)")
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.checks.has_permissions(manage_guild=True)
    async def status(interaction: discord.Interaction):
        rejection = bot.store.get("last_rejected")
        text = (
            f"Recorded player-days: {len(bot.store.scores())}\n"
            f"Uncertain/failed notifications: {bot.store.uncertain_notices()}\n"
            f"Last rejected message: {rejection or 'None'}\n"
            "Recaps cannot establish solve times. Finished-game activity is not a score."
        )
        await interaction.response.send_message(text, ephemeral=True)

    @bot.tree.error
    async def command_error(interaction, error):
        if isinstance(error, app_commands.MissingPermissions):
            text = "This command requires Manage Server permission."
        else:
            log.error("Command failed: %s", type(error).__name__)
            text = "The command failed. Check bot permissions and `/status`, then try again."
        if interaction.response.is_done():
            await interaction.followup.send(text, ephemeral=True)
        else:
            await interaction.response.send_message(text, ephemeral=True)
