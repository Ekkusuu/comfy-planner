"""Which jobs changed since a page last asked, so the job list isn't sent whole after every event (JobStore.changes).

SQLite triggers note every write to the jobs and images tables, whichever code makes it, in a table that lives only as long as
this connection (TEMP: the database file is not touched). A page keeps the `rev` of its last answer and sends it back. A write
by another program (the scripts folder) is not noted: SQLite's data_version moves then, and the whole list is sent again."""
import secrets

from app.db import Database

TABLE = """
CREATE TEMP TABLE IF NOT EXISTS job_changes (job_id INTEGER PRIMARY KEY, rev INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS temp.job_changes_rev ON job_changes (rev);
"""
# one per write: `row` names the job the written row belongs to
TRIGGER = """
CREATE TEMP TRIGGER IF NOT EXISTS {table}_{op}_noted AFTER {op} ON main.{table} BEGIN
    INSERT INTO job_changes (job_id, rev) VALUES ({row}, (SELECT IFNULL(MAX(rev), 0) + 1 FROM job_changes))
    ON CONFLICT (job_id) DO UPDATE SET rev = excluded.rev;
END;
"""
WATCHED = [(table, op, f"{'OLD' if op == 'delete' else 'NEW'}.{column}")
           for table, column in (("jobs", "id"), ("images", "job_id")) for op in ("insert", "update", "delete")]


class JobChanges:
    def __init__(self, db: Database):
        self.db = db
        self.epoch = secrets.token_hex(4)       # a restarted app knows nothing of an older rev
        with db.lock:
            db.conn.executescript(TABLE + "".join(TRIGGER.format(table=t, op=op, row=row) for t, op, row in WATCHED))

    def _scope(self) -> str:
        with self.db.lock:
            version = self.db.conn.execute("PRAGMA data_version").fetchone()[0]
        return f"{self.epoch}.{version}"

    def rev(self) -> str:
        """Where things stand now, to be handed back as `since` later."""
        with self.db.lock:
            latest = self.db.conn.execute("SELECT IFNULL(MAX(rev), 0) FROM job_changes").fetchone()[0]
        return f"{self._scope()}.{latest}"

    def after(self, since: str) -> int | None:
        """The number to report changes after, or None when only the whole list will do (nothing sent yet, the app was
        restarted, or another program wrote to the database)."""
        scope, _, number = (since or "").rpartition(".")
        return int(number) if scope == self._scope() and number.isdigit() else None

    def deleted(self, after: int) -> list[int]:
        """Ids of the jobs that were deleted since then."""
        rows = self.db.rows("""SELECT c.job_id FROM job_changes c LEFT JOIN jobs j ON j.id = c.job_id
                               WHERE c.rev > ? AND j.id IS NULL""", (after,))
        return [r["job_id"] for r in rows]
