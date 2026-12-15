from datetime import date, datetime, timedelta

import pytest

from wordle_club.results import TORONTO, Result, Submission
from wordle_club.stats import period_start, streaks, summarize
from wordle_club.store import Conflict, Store

DAY = date(2026, 12, 14)


def submission(*pairs, day=DAY, recap=True, hour=None):
    observed = (
        datetime.combine(day, datetime.min.time(), TORONTO).replace(hour=hour) if hour else None
    )
    return Submission(day, tuple(Result(*pair) for pair in pairs), recap, observed)


def test_reimport_edit_and_delete_are_idempotent(store):
    store.ingest(1, submission((101, 2), (102, None)))
    store.ingest(1, submission((101, 2), (102, None)))
    assert len(store.scores()) == 2
    store.ingest(1, submission((101, 4)))
    assert [(r["user_id"], r["guesses"]) for r in store.scores()] == [(101, 4)]
    store.delete_message(1)
    assert store.scores() == []


def test_conflicting_recaps_rollback_without_losing_previous_data(store):
    store.ingest(1, submission((101, 2)))
    with pytest.raises(Conflict):
        store.ingest(2, submission((101, 4)))
    assert store.scores()[0]["guesses"] == 2
    assert store.db.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 1


def test_recap_overrides_share_and_preserves_matching_timestamp(store):
    store.ingest(1, submission((101, 2), recap=False, hour=23))
    store.ingest(2, submission((101, 2)))
    assert len(store.scores()) == 1
    assert store.scores()[0]["observed_at"].hour == 23
    store.ingest(2, submission((101, 4)))
    assert store.scores()[0]["guesses"] == 4
    assert store.scores()[0]["observed_at"] is None


def test_daily_ties_averages_failures_distribution_and_periods(store):
    store.ingest(1, submission((101, 2), (102, 2), (103, None)))
    store.ingest(2, submission((101, 4), (102, 6), (103, 3), day=DAY + timedelta(days=1)))
    players = {p["user_id"]: p for p in summarize(store.scores(), None, DAY + timedelta(days=1))}
    assert players[101]["wins"] == 1
    assert players[102]["wins"] == 1
    assert players[103]["wins"] == 1
    assert players[101]["average"] == 3
    assert players[103]["average"] == 3
    assert players[103]["solve_rate"] == 0.5
    assert players[103]["distribution"]["X"] == 1
    assert len(summarize(store.scores(), DAY + timedelta(days=1), DAY + timedelta(days=1))) == 3
    assert summarize(store.scores(), date(2027, 1, 1), date(2027, 1, 2)) == []
    assert period_start("month", DAY) == date(2026, 12, 1)
    assert period_start("today", DAY) == DAY
    assert period_start("all", DAY) is None


def test_sole_solver_requires_recap_and_only_one_success(store):
    store.ingest(1, submission((101, 3), recap=False))
    assert summarize(store.scores(), None, DAY)[0]["sole_saves"] == 0
    store.ingest(2, submission((101, 3), (102, None)))
    assert summarize(store.scores(), None, DAY)[0]["sole_saves"] == 1
    store.ingest(2, submission((101, 3), (102, 4)))
    assert all(p["sole_saves"] == 0 for p in summarize(store.scores(), None, DAY))


def test_late_rescue_requires_recap_and_times_for_all_successes(store):
    store.ingest(1, submission((101, 3), recap=False, hour=23))
    assert summarize(store.scores(), None, DAY)[0]["late_rescues"] == 0
    store.ingest(2, submission((101, 3), (102, None)))
    assert summarize(store.scores(), None, DAY)[0]["late_rescues"] == 1
    store.ingest(2, submission((101, 3), (102, 4)))
    assert all(p["late_rescues"] == 0 for p in summarize(store.scores(), None, DAY))
    store.ingest(3, submission((102, 4), recap=False, hour=18))
    assert all(p["late_rescues"] == 0 for p in summarize(store.scores(), None, DAY))


def test_streaks_break_at_missing_days_and_keep_yesterday_alive(store):
    for i, offset in enumerate([0, 1, 3, 4, 5]):
        store.ingest(i, submission((101, 2), day=DAY + timedelta(days=offset)))
    assert streaks(store.scores(), DAY + timedelta(days=6)) == (3, 3)
    assert streaks(store.scores(), DAY + timedelta(days=7)) == (0, 3)


def test_rotation_survives_restarts_and_serves_each_member_once(tmp_path):
    path = str(tmp_path / "scores.sqlite3")
    db = Store(path)
    for user in [101, 102, 103]:
        assert db.add_member(user)
        assert not db.add_member(user)
    first = db.assign(DAY)
    db.close()
    db = Store(path)
    assert db.assign(DAY) == first
    turns = [db.assign(DAY + timedelta(days=i)) for i in range(3)]
    assert set(turns) == {101, 102, 103}
    assert db.assign(DAY + timedelta(days=3)) != turns[-1]
    db.close()


def test_leaving_removes_queued_turn_but_not_existing_assignment(store):
    for user in [101, 102]:
        store.add_member(user)
    assigned = store.assign(DAY)
    assert store.remove_member(assigned)
    assert store.assign(DAY) == assigned
    assert store.assign(DAY + timedelta(days=1)) != assigned
    store.remove_member(next(iter(store.members())))
    assert store.assign(DAY + timedelta(days=2)) is None


def test_notification_claim_persists_and_cannot_send_twice(store):
    assert store.claim_notice(DAY, "assignment")
    assert not store.claim_notice(DAY, "assignment")
    assert store.uncertain_notices() == 1
    store.finish_notice(DAY, "assignment", "sent")
    assert store.uncertain_notices() == 0
