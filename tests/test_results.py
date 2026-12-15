from datetime import datetime, timedelta, timezone

import pytest

from wordle_club.results import (
    TORONTO,
    WORDLE_EPOCH,
    InvalidResult,
    parse_message,
)

TIME = datetime(2026, 12, 15, 15, 10, tzinfo=timezone.utc)
RECAP = """Your group is on a 54 day streak! 🔥 Here are yesterday's results:
👑 2/6: <@101>
4/6: <@102>
6/6: <@103>
X/6: <@104>"""


def test_recaps_include_all_scores_and_use_yesterday_in_toronto():
    parsed = parse_message(RECAP, TIME, 99, from_app=True)
    assert parsed.day.isoformat() == "2026-12-14"
    assert [(r.user_id, r.guesses) for r in parsed.results] == [
        (101, 2),
        (102, 4),
        (103, 6),
        (104, None),
    ]
    assert parsed.recap
    assert parsed.observed_at is None


def test_multiple_tied_mentions_and_curly_apostrophe():
    text = "Here are yesterday’s results:\n👑 2/6: <@!101>, <@102>"
    parsed = parse_message(text, TIME, 99, from_app=True)
    assert [r.user_id for r in parsed.results] == [101, 102]


def test_utc_date_does_not_shift_toronto_day():
    parsed = parse_message(RECAP, datetime(2026, 12, 15, 2, tzinfo=timezone.utc), 99, from_app=True)
    assert parsed.day.isoformat() == "2026-12-13"


@pytest.mark.parametrize(
    "text",
    [
        "Here are yesterday's results:\n2/6: @someone",
        "Here are yesterday's results:\n2/6: <@101>, @someone",
        "Here are yesterday's results:\n2/6: <@101>\n3/6: <@101>",
        "Here are yesterday's results:\n7/6: <@101>",
        "Here are yesterday's results:",
    ],
)
def test_unusable_recap_is_rejected_as_a_whole(text):
    with pytest.raises(InvalidResult):
        parse_message(text, TIME, 99, from_app=True)


@pytest.mark.parametrize("score", ["1", "2", "3", "4", "5", "6", "X"])
def test_human_share_uses_author_and_puzzle_date(score):
    puzzle = (TIME.astimezone(TORONTO).date() - WORDLE_EPOCH).days
    parsed = parse_message(f"Wordle {puzzle:,} {score}/6*\n🟩🟩🟩🟩🟩", TIME, 101, from_app=False)
    assert parsed.results[0].user_id == 101
    assert parsed.results[0].guesses == (None if score == "X" else int(score))
    assert parsed.observed_at == TIME


def test_old_share_has_no_observed_solve_time():
    parsed = parse_message("Wordle 1,234 3/6", TIME, 101, from_app=False)
    assert parsed.day == WORDLE_EPOCH + timedelta(days=1234)
    assert parsed.observed_at is None


def test_app_individual_result_needs_an_unambiguous_mention():
    parsed = parse_message("Wordle 1,234 3/6 <@101>", TIME, 99, from_app=True)
    assert parsed.results[0].user_id == 101
    with pytest.raises(InvalidResult):
        parse_message("Wordle 1,234 3/6", TIME, 99, from_app=True)


def test_future_share_is_rejected():
    with pytest.raises(InvalidResult):
        parse_message("Wordle 999999 2/6", TIME, 101, from_app=False)


@pytest.mark.parametrize(
    "text",
    [
        "hamnahQ was playing\n1 finished game of Wordle",
        "hello",
        "Wordle No. 2004",
        "Here are yesterday's results:\n2/6: <@101>",
    ],
)
def test_chat_and_human_recaps_are_not_scores(text):
    assert parse_message(text, TIME, 101, from_app=False) is None
