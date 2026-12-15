from datetime import date, timedelta

import discord

from .stats import period_start, streaks, summarize
from .store import Store

PERIODS = {"today": "Today", "month": "This month", "all": "All time"}


def build_dashboard(store: Store, today: date, period: str = "month", page: int = 0):
    scores = store.scores(end=today)
    players = summarize(scores, period_start(period, today), today)
    pages = max(1, (len(players) + 4) // 5)
    page = max(0, min(page, pages - 1))
    current, longest = streaks(scores, today)
    atc = store.assignment(today)
    embed = discord.Embed(title="🟩 Wordle Club", colour=0x538D4E)
    embed.description = (
        f"**Group streak:** {current} days · **Longest:** {longest}\n"
        f"**Today's ATC:** {f'<@{atc}>' if atc else 'No assignment yet'}\n"
        f"**{PERIODS[period]}** · {today:%b %d, %Y} · America/Toronto"
    )
    lines = []
    for rank, player in enumerate(players[page * 5 : (page + 1) * 5], page * 5 + 1):
        average = f"{player['average']:.2f}" if player["average"] else "—"
        lines.append(
            f"**{rank}.** <@{player['user_id']}> · **{player['wins']} wins**\n"
            f"↳ {average} avg · {player['solve_rate']:.0%} solved · "
            f"{player['distribution']['1']} ones / {player['distribution']['2']} twos"
        )
    embed.add_field(name="Leaderboard", value="\n\n".join(lines) or "No results yet.", inline=False)
    today_results = [r for r in scores if r["day"] == today]
    recent_day = today if today_results else today - timedelta(days=1)
    recent = [r for r in scores if r["day"] == recent_day]
    result_lines = [f"<@{r['user_id']}> · {r['guesses'] or 'X'}/6" for r in recent]
    embed.add_field(
        name=f"Results · {recent_day:%b %d}",
        value="\n".join(result_lines[:15]) or "No recorded results.",
        inline=False,
    )
    if len(result_lines) > 15:
        embed.add_field(
            name="More players", value="Use `/stats` for individual results.", inline=False
        )
    embed.set_footer(
        text=(
            f"Page {page + 1}/{pages} · Tied scores share a win · Today's standings are provisional\n"
            "Streak covers recorded history. Recaps do not reveal solve times."
        )
    )
    return embed, page, pages


def player_stats(store: Store, user_id: int, today: date):
    players = summarize(store.scores(end=today), None, today)
    player = next((p for p in players if p["user_id"] == user_id), None)
    embed = discord.Embed(title="Player stats · All time", colour=0x538D4E)
    if not player:
        embed.description = "No recorded results for this player."
        return embed
    average = f"{player['average']:.2f}" if player["average"] else "—"
    embed.description = (
        f"<@{user_id}>\n**{player['wins']} daily wins** · {player['played']} played\n"
        f"{average} average guesses on solves · {player['solve_rate']:.0%} solve rate"
    )
    distribution = []
    for guess, count in player["distribution"].items():
        distribution.append(f"`{guess}/6` {'🟩' * min(count, 12)} {count}")
    embed.add_field(name="Guess distribution", value="\n".join(distribution), inline=False)
    embed.add_field(name="Sole-solver days", value=str(player["sole_saves"]))
    embed.add_field(name="Observed late rescues", value=str(player["late_rescues"]))
    embed.add_field(
        name="Timing coverage", value="Partial; recap-only days have unknown timing.", inline=False
    )
    embed.set_footer(
        text=(
            "Late rescue: first recorded successful share after 11 p.m.; all successful players "
            "need timestamps and the day needs a recap. Actual solve times are unknown."
        )
    )
    return embed
