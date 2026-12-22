"""Local transaction model for P06. Stores coordination metadata only."""
import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Literal

from pydantic import Field

from .contracts import Message, UTC
from .evidence import Scope
from .projections import State


TERMINAL = {"completed", "failed", "rejected", "cancelled"}


class Stale(RuntimeError):
    """The caller no longer owns the latest runnable revision."""


class Event(Message):
    seq: int = Field(gt=0)
    at: UTC
    type: Literal["transition", "decision", "cancellation"]
    state: State
    summary_redacted: Literal["queued", "claimed", "reclaimed", "saved", "cancel_requested",
                              "cancelled", "automation_revoked"]


@dataclass(frozen=True)
class Lease:
    scope: Scope
    worker: str
    epoch: int
    revision: int
    expires: float
    recovery: bool


class Journal:
    """Small SQLite test adapter. One row is both the claim and the dispatch intent."""

    def __init__(self, path: Path | str = ":memory:", clock: Callable[[], float] = time.time):
        self.clock = clock
        self._lock = Lock()
        self._db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS jobs (
                run_id TEXT PRIMARY KEY, owner TEXT NOT NULL, state TEXT NOT NULL,
                revision INTEGER NOT NULL DEFAULT 0, epoch INTEGER NOT NULL DEFAULT 0,
                worker TEXT, expires REAL, cancelling INTEGER NOT NULL DEFAULT 0,
                revoked INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS history (
                run_id TEXT NOT NULL, seq INTEGER NOT NULL, event TEXT NOT NULL,
                PRIMARY KEY(run_id, seq)
            );
        """)

    def close(self):
        self._db.close()

    @contextmanager
    def _transaction(self, write=True) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                yield self._db
                self._db.commit()
            except BaseException:
                self._db.rollback()
                raise

    @staticmethod
    def _row(db, scope):
        row = db.execute("SELECT * FROM jobs WHERE run_id=? AND owner=?",
                         (scope.run_id, scope.owner_id)).fetchone()
        if row is None:
            raise PermissionError("unknown run")
        return row

    def _append(self, db, scope, kind, summary) -> Event:
        row = self._row(db, scope)
        event = Event(schema_version="1.0.0", run_id=scope.run_id, seq=row["revision"] + 1,
                      at=datetime.fromtimestamp(self.clock(), timezone.utc), type=kind,
                      state=row["state"], summary_redacted=summary)
        db.execute("UPDATE jobs SET revision=? WHERE run_id=?", (event.seq, scope.run_id))
        db.execute("INSERT INTO history VALUES (?,?,?)",
                   (scope.run_id, event.seq, event.model_dump_json()))
        return event

    def enqueue(self, scope: Scope) -> Event:
        with self._transaction() as db:
            db.execute("INSERT INTO jobs(run_id,owner,state) VALUES (?,?,'queued')",
                       (scope.run_id, scope.owner_id))
            return self._append(db, scope, "transition", "queued")

    def due(self) -> list[Scope]:
        """Internal dispatcher retries unclaimed work even after a lost queue message."""
        with self._transaction(False) as db:
            rows = db.execute("""
                SELECT run_id, owner FROM jobs WHERE cancelling=0 AND
                ((state='queued' AND worker IS NULL) OR (worker IS NOT NULL AND expires<=?))
            """, (self.clock(),))
            return [Scope(run_id=r["run_id"], owner_id=r["owner"]) for r in rows]

    def expire_cancellations(self):
        with self._transaction(False) as db:
            pending = db.execute("""
                SELECT run_id, owner FROM jobs WHERE cancelling=1 AND expires<=?
            """, (self.clock(),)).fetchall()
        for row in pending:
            self.cancel(Scope(run_id=row["run_id"], owner_id=row["owner"]))

    @staticmethod
    def _ttl(seconds):
        if type(seconds) is not int or not 1 <= seconds <= 3600:
            raise ValueError("lease duration outside supported range")
        return seconds

    def claim(self, scope: Scope, worker: str, seconds: int) -> Lease:
        if not worker.strip():
            raise ValueError("missing worker identity")
        with self._transaction() as db:
            row = self._row(db, scope)
            now = self.clock()
            recovery = row["worker"] is not None
            if (row["cancelling"] or (recovery and row["expires"] > now)
                    or (not recovery and row["state"] != "queued")):
                raise Stale("job unavailable")
            expires = now + self._ttl(seconds)
            db.execute("UPDATE jobs SET epoch=epoch+1,worker=?,expires=? WHERE run_id=?",
                       (worker, expires, scope.run_id))
            event = self._append(db, scope, "decision", "reclaimed" if recovery else "claimed")
            return Lease(scope, worker, row["epoch"] + 1, event.seq, expires, recovery)

    def _owned(self, db, lease):
        row = self._row(db, lease.scope)
        if (row["worker"] != lease.worker or row["epoch"] != lease.epoch
                or row["expires"] is None or row["expires"] <= self.clock()):
            raise Stale("lease lost")
        return row

    def _current(self, db, lease):
        row = self._owned(db, lease)
        if row["revision"] != lease.revision or row["cancelling"]:
            raise Stale("reload durable policy before continuing")
        return row

    def renew(self, lease: Lease, seconds: int) -> Lease:
        with self._transaction() as db:
            self._current(db, lease)
            expires = self.clock() + self._ttl(seconds)
            db.execute("UPDATE jobs SET expires=? WHERE run_id=?", (expires, lease.scope.run_id))
            return Lease(lease.scope, lease.worker, lease.epoch, lease.revision, expires, lease.recovery)

    def save(self, lease: Lease, state: State) -> Lease | None:
        """Persist an already validated graph state, never an arbitrary run document."""
        if state in ("queued", "cancelled"):
            raise ValueError("use enqueue or cancellation protocol")
        with self._transaction() as db:
            self._current(db, lease)
            db.execute("UPDATE jobs SET state=? WHERE run_id=?", (state, lease.scope.run_id))
            event = self._append(db, lease.scope, "transition", "saved")
            if state in TERMINAL or state == "awaiting_approval":
                db.execute("UPDATE jobs SET worker=NULL,expires=NULL WHERE run_id=?", (lease.scope.run_id,))
                return None
            return Lease(lease.scope, lease.worker, lease.epoch, event.seq, lease.expires, lease.recovery)

    def revoke(self, scope: Scope) -> None:
        with self._transaction() as db:
            row = self._row(db, scope)
            if not row["revoked"]:
                db.execute("UPDATE jobs SET revoked=1 WHERE run_id=?", (scope.run_id,))
                self._append(db, scope, "decision", "automation_revoked")

    def policy(self, scope: Scope) -> tuple[bool, bool]:
        with self._transaction(False) as db:
            row = self._row(db, scope)
            return bool(row["cancelling"]), bool(row["revoked"])

    def cancel(self, scope: Scope, *, acknowledged: Lease | None = None) -> None:
        """Fence stale writes immediately. Finalize after acknowledgment or lease expiry."""
        with self._transaction() as db:
            row = self._row(db, scope)
            if row["state"] in TERMINAL:
                return
            if acknowledged is not None:
                if acknowledged.scope != scope or not row["cancelling"]:
                    raise Stale("invalid acknowledgment")
                self._owned(db, acknowledged)
            if not row["cancelling"]:
                db.execute("UPDATE jobs SET cancelling=1 WHERE run_id=?", (scope.run_id,))
                self._append(db, scope, "cancellation", "cancel_requested")
            if acknowledged is not None or row["worker"] is None or row["expires"] <= self.clock():
                db.execute("UPDATE jobs SET state='cancelled',worker=NULL,expires=NULL WHERE run_id=?",
                           (scope.run_id,))
                self._append(db, scope, "cancellation", "cancelled")

    def replay(self, scope: Scope, after: int = 0, limit: int = 100) -> list[Event]:
        if type(after) is not int or after < 0 or type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("invalid replay window")
        with self._transaction(False) as db:
            row = self._row(db, scope)
            if after > row["revision"]:
                raise Stale("cursor ahead of journal")
            records = db.execute("SELECT event FROM history WHERE run_id=? AND seq>? ORDER BY seq LIMIT ?",
                                 (scope.run_id, after, limit))
            events = [Event.model_validate_json(r["event"]) for r in records]
            if len(events) != min(limit, row["revision"] - after) or any(
                e.run_id != scope.run_id or e.seq != seq for seq, e in enumerate(events, after + 1)
            ):
                raise Stale("history gap")
            return events
