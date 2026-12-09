"""Candidate selection and persistent per-date attempt control for the C200 booking."""
import sqlite3
from datetime import datetime, timedelta, timezone

BEIJING = timezone(timedelta(hours=8))
START = "10:00"
# Indexed by the reservation date's weekday, starting with Monday.
WEEKDAY_START = ("12:00", "15:50", START, "12:00", None, START, START)
END = "22:30"
# West numbers are scoped to the west room, independent of its displayed prefix.
PRIORITY = (
    [("中区M", "071")]
    + [("中区M", f"{n:03}") for n in range(9, 76) if n != 71]
    + [("西区", f"{n:03}") for n in range(1, 34)]
)


def first_available(available):
    return next((seat for seat in PRIORITY if seat in available), None)


def booking_date(now):
    local = now.astimezone(BEIJING)
    return local.date() + timedelta(days=int((local.hour, local.minute) >= (21, 55)))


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
