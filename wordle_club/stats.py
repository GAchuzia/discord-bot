from collections import defaultdict
from datetime import date, timedelta

from .results import TORONTO


def summarize(scores: list[dict], start: date | None, end: date) -> list[dict]:
    players = {}
    days = defaultdict(list)
    for score in scores:
        if score["day"] > end or (start and score["day"] < start):
            continue
        days[score["day"]].append(score)
        player = players.setdefault(
            score["user_id"],
            {
                "user_id": score["user_id"],
                "played": 0,
                "solved": 0,
                "wins": 0,
                "total_guesses": 0,
                "sole_saves": 0,
                "late_rescues": 0,
                "distribution": {str(i): 0 for i in range(1, 7)} | {"X": 0},
            },
        )
        player["played"] += 1
        guesses = score["guesses"]
        player["distribution"][str(guesses) if guesses else "X"] += 1
        if guesses:
            player["solved"] += 1
            player["total_guesses"] += guesses
    for results in days.values():
        successes = [r for r in results if r["guesses"] is not None]
        if not successes:
            continue
        best = min(r["guesses"] for r in successes)
        for result in successes:
            if result["guesses"] == best:
                players[result["user_id"]]["wins"] += 1
        # Sole-solver credit waits for an authoritative daily recap.
        if len(successes) == 1 and any(r["recap"] for r in results):
            players[successes[0]["user_id"]]["sole_saves"] += 1
        if any(r["recap"] for r in results) and all(r["observed_at"] for r in successes):
            earliest = min(successes, key=lambda r: r["observed_at"])
            if earliest["observed_at"].astimezone(TORONTO).hour == 23:
                players[earliest["user_id"]]["late_rescues"] += 1
    for player in players.values():
        player["average"] = player["total_guesses"] / player["solved"] if player["solved"] else None
        player["solve_rate"] = player["solved"] / player["played"]
    return sorted(
        players.values(),
        key=lambda p: (
            -p["wins"],
            p["average"] if p["average"] is not None else float("inf"),
            p["user_id"],
        ),
    )


def streaks(scores: list[dict], today: date) -> tuple[int, int]:
    days = sorted({r["day"] for r in scores if r["guesses"] and r["day"] <= today})
    longest = run = 0
    previous = None
    for day in days:
        run = run + 1 if previous and day == previous + timedelta(days=1) else 1
        longest = max(longest, run)
        previous = day
    current = run if previous in (today, today - timedelta(days=1)) else 0
    return current, longest


def period_start(period: str, today: date) -> date | None:
    if period == "today":
        return today
    if period == "month":
        return today.replace(day=1)
    return None
