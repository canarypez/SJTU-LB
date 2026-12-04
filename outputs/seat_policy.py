"""Candidate selection and persistent per-date attempt control for the C200 booking."""
import sqlite3
from datetime import datetime, timedelta, timezone

BEIJING = timezone(timedelta(hours=8))
class Attempts:
    """Serialize workers and retain uncertain submissions for order reconciliation."""

    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.execute("""CREATE TABLE IF NOT EXISTS attempts (
            day TEXT PRIMARY KEY, status TEXT NOT NULL, next_check INTEGER NOT NULL
        )""")

    def claim_poll(self, day, timestamp, interval=120):
        with self.db:
            cursor = self.db.execute("""INSERT INTO attempts VALUES (?, 'poll', ?)
                ON CONFLICT(day) DO UPDATE SET next_check=excluded.next_check
                WHERE status='poll' AND next_check <= ?""",
                (day.isoformat(), timestamp + interval, timestamp))
        return cursor.rowcount == 1

    def begin_submit(self, day):
        with self.db:
            cursor = self.db.execute("""UPDATE attempts SET status='uncertain'
                WHERE day=? AND status='poll'""", (day.isoformat(),))
        return cursor.rowcount == 1

    def reconcile(self, day, confirmed, timestamp):
        with self.db:
            self.db.execute("""UPDATE attempts SET status=?, next_check=?
                WHERE day=? AND status='uncertain'""",
                ("booked" if confirmed else "poll", timestamp, day.isoformat()))
