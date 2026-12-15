import json
import random
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

from .results import Submission


class Conflict(ValueError):
    pass


class Store:
    def __init__(self, path: str):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY, day TEXT NOT NULL, recap INTEGER NOT NULL,
                observed_at TEXT
            );
            CREATE TABLE IF NOT EXISTS results (
                message_id INTEGER REFERENCES messages(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL, guesses INTEGER CHECK(guesses BETWEEN 1 AND 6),
                PRIMARY KEY(message_id, user_id)
            );
            CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS roster (user_id INTEGER PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS turns (day TEXT PRIMARY KEY, user_id INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS notices (
                day TEXT NOT NULL, kind TEXT NOT NULL, status TEXT NOT NULL,
                PRIMARY KEY(day, kind)
            );
        """)
        self.db.commit()

    @contextmanager
    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise

    def close(self):
        self.db.close()

    def get(self, key: str, default=None):
        row = self.db.execute("SELECT value FROM state WHERE key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def _set(self, key: str, value):
        self.db.execute(
            "INSERT INTO state VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, json.dumps(value)),
        )

    def set(self, key: str, value):
        with self.transaction():
            self._set(key, value)

    def ingest(self, message_id: int, submission: Submission):
        with self.transaction():
            self.db.execute("DELETE FROM messages WHERE id = ?", (message_id,))
            self.db.execute(
                "INSERT INTO messages VALUES (?, ?, ?, ?)",
                (
                    message_id,
                    submission.day.isoformat(),
                    submission.recap,
                    submission.observed_at.isoformat() if submission.observed_at else None,
                ),
            )
            self.db.executemany(
                "INSERT INTO results VALUES (?, ?, ?)",
                [(message_id, r.user_id, r.guesses) for r in submission.results],
            )
            self.scores(submission.day, submission.day)

    def delete_message(self, message_id: int):
        with self.transaction():
            self.db.execute("DELETE FROM messages WHERE id = ?", (message_id,))

    def scores(self, start: date | None = None, end: date | None = None) -> list[dict]:
        start_text = start.isoformat() if start else None
        end_text = end.isoformat() if end else None
        rows = self.db.execute(
            """SELECT m.day, m.recap, m.observed_at, r.user_id, r.guesses
               FROM messages m JOIN results r ON r.message_id = m.id
               WHERE (? IS NULL OR m.day >= ?) AND (? IS NULL OR m.day <= ?)
               ORDER BY m.day, r.user_id, m.recap DESC""",
            (start_text, start_text, end_text, end_text),
        ).fetchall()
        grouped: dict[tuple, list] = {}
        for row in rows:
            grouped.setdefault((row["day"], row["user_id"]), []).append(row)
        scores = []
        for (day, user_id), entries in grouped.items():
            authoritative = [r for r in entries if r["recap"]] or entries
            guesses = {r["guesses"] for r in authoritative}
            if len(guesses) != 1:
                raise Conflict(f"Conflicting scores for player {user_id} on {day}")
            score = guesses.pop()
            observed = [
                datetime.fromisoformat(r["observed_at"])
                for r in entries
                if r["observed_at"] and r["guesses"] == score
            ]
            scores.append(
                {
                    "day": date.fromisoformat(day),
                    "user_id": user_id,
                    "guesses": score,
                    "recap": any(r["recap"] for r in entries),
                    "observed_at": min(observed) if observed else None,
                }
            )
        return scores

    def add_member(self, user_id: int) -> bool:
        with self.transaction():
            return (
                self.db.execute("INSERT OR IGNORE INTO roster VALUES (?)", (user_id,)).rowcount > 0
            )

    def remove_member(self, user_id: int) -> bool:
        with self.transaction():
            queue = self.get("atc_queue", [])
            self._set("atc_queue", [i for i in queue if i != user_id])
            return self.db.execute("DELETE FROM roster WHERE user_id = ?", (user_id,)).rowcount > 0

    def members(self) -> list[int]:
        return [r[0] for r in self.db.execute("SELECT user_id FROM roster ORDER BY user_id")]

    def assignment(self, day: date) -> int | None:
        row = self.db.execute(
            "SELECT user_id FROM turns WHERE day = ?", (day.isoformat(),)
        ).fetchone()
        return row[0] if row else None

    def assign(self, day: date) -> int | None:
        with self.transaction():
            existing = self.assignment(day)
            if existing is not None:
                return existing
            members = self.members()
            if not members:
                return None
            queue = [i for i in self.get("atc_queue", []) if i in members]
            if not queue:
                queue = random.sample(members, k=len(members))
                previous = self.assignment(day - timedelta(days=1))
                if len(queue) > 1 and queue[0] == previous:
                    queue[0], queue[1] = queue[1], queue[0]
            user_id = queue.pop(0)
            self._set("atc_queue", queue)
            self.db.execute("INSERT INTO turns VALUES (?, ?)", (day.isoformat(), user_id))
            return user_id

    def claim_notice(self, day: date, kind: str) -> bool:
        with self.transaction():
            return (
                self.db.execute(
                    "INSERT OR IGNORE INTO notices VALUES (?, ?, 'pending')",
                    (day.isoformat(), kind),
                ).rowcount
                > 0
            )

    def finish_notice(self, day: date, kind: str, status: str):
        with self.transaction():
            self.db.execute(
                "UPDATE notices SET status=? WHERE day=? AND kind=?",
                (status, day.isoformat(), kind),
            )

    def uncertain_notices(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM notices WHERE status != 'sent'").fetchone()[0]
