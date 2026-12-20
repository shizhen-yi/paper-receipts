"""One logical printer per SQLite database. No implicit creation on reopen."""
from contextlib import contextmanager
from dataclasses import asdict
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3

from .model import Attempt, Blocked, Event, StaleVersion, Step, StorageError, check_id, transition

_SCHEMA = """
CREATE TABLE attempts(
    seq INTEGER PRIMARY KEY,
    id TEXT UNIQUE NOT NULL,
    message TEXT NOT NULL,
    version INTEGER NOT NULL,
    held INTEGER NOT NULL CHECK(held IN (0,1)),
    body TEXT NOT NULL,
    digest TEXT NOT NULL
);
CREATE UNIQUE INDEX single_output ON attempts(held) WHERE held=1;
CREATE TABLE meta(schema_version INTEGER PRIMARY KEY, size INTEGER NOT NULL);
INSERT INTO meta VALUES(1,0);
CREATE TABLE delays(message TEXT PRIMARY KEY, due INTEGER NOT NULL CHECK(due>=0));
"""


def _encode(item):
    item.validate()
    body = json.dumps(asdict(item), sort_keys=True, separators=(",", ":"))
    return (item.attempt, item.message, item.version, int(not item.released),
            body, sha256(body.encode()).hexdigest())


def _decode(row):
    if row is None:
        return None
    try:
        fields = json.loads(row["body"])
        if type(fields["pending"]) is not list:
            raise ValueError()
        fields["pending"] = tuple(fields["pending"])
        item = Attempt(**fields)
        if _encode(item) != tuple(row)[1:]:
            raise ValueError()
        return item
    except (ValueError, TypeError, KeyError, Blocked, RecursionError) as exc:
        raise StorageError("invalid_record") from exc


class Store:
    def __init__(self, path=None, *, create=False):
        self._path = None
        self._conn = None
        self._dead = False
        try:
            if path is None:
                self._conn = sqlite3.connect(":memory:", isolation_level=None)
            else:
                self._path = Path(path).absolute()
                if create:
                    fd = os.open(self._path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                    os.close(fd)
                if self._path.is_symlink() or not self._path.is_file():
                    raise StorageError("missing_or_unsafe_store")
                self._identity = self._file_id()
                self._conn = sqlite3.connect(self._path.as_uri() + "?mode=rw",
                                             uri=True, isolation_level=None, timeout=3)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA synchronous=FULL")
            if path is None or create:
                self._conn.executescript("BEGIN IMMEDIATE;" + _SCHEMA + "COMMIT;")
            if self._conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise StorageError("bad_database")
            with self._transaction():
                pass
        except (OSError, sqlite3.Error, StorageError) as exc:
            self.close()
            raise StorageError("store_unavailable") from exc

    def _file_id(self):
        info = self._path.lstat()
        return info.st_dev, info.st_ino

    def close(self):
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _verify(self):
        # Small teaching dataset: verify every row, including past attempts.
        meta = self._conn.execute("SELECT * FROM meta").fetchall()
        if len(meta) != 1 or tuple(meta[0]) != (1, self._conn.execute(
                "SELECT COUNT(*) FROM attempts").fetchone()[0]):
            raise StorageError("ledger_size_changed")
        last = {}
        held = False
        for row in self._conn.execute("SELECT * FROM attempts ORDER BY seq"):
            item = _decode(row)
            if held or item.previous != last.get(item.message, ""):
                raise StorageError("invalid_history")
            last[item.message] = item.attempt
            held = not item.released

    @contextmanager
    def _transaction(self):
        if self._dead or self._conn is None:
            raise StorageError("store_stopped")
        try:
            if self._path and self._file_id() != self._identity:
                raise StorageError("store_replaced")
            with self._conn:
                self._conn.execute("BEGIN IMMEDIATE")
                self._verify()
                yield
                self._verify()
                if self._path and self._file_id() != self._identity:
                    raise StorageError("store_replaced")
        except (OSError, sqlite3.Error, StorageError) as exc:
            self._dead = True
            raise StorageError("preserve_store_and_stop") from exc

    def _one(self, query, args=()):
        return _decode(self._conn.execute("SELECT * FROM attempts " + query, args).fetchone())

    def get(self, attempt):
        with self._transaction():
            return self._one("WHERE id=?", (attempt,))

    def active(self):
        with self._transaction():
            return self._one("WHERE held=1")

    def latest(self, message):
        with self._transaction():
            return self._one("WHERE message=? ORDER BY seq DESC LIMIT 1", (message,))

    def retry_time(self, message):
        with self._transaction():
            row = self._conn.execute("SELECT due FROM delays WHERE message=?",
                                     (check_id(message),)).fetchone()
            return row[0] if row else 0

    def defer(self, message, until):
        if type(until) is not int or until < 0:
            raise Blocked("invalid_time")
        with self._transaction():
            self._conn.execute("INSERT OR REPLACE INTO delays VALUES(?,?)",
                               (check_id(message), until))

    def reserve(self, message, attempt, owner, *, previous="", approved=False):
        fresh = Attempt(message, attempt, owner, previous=previous)
        values = _encode(fresh)
        with self._transaction():
            old = self._one("WHERE id=?", (attempt,))
            if old:
                if (old.message, old.owner, old.previous) != (message, owner, previous):
                    raise Blocked("attempt_mismatch")
                return Step(old)
            if self._one("WHERE held=1"):
                raise Blocked("paper_or_receipt_pending")
            last = self._one("WHERE message=? ORDER BY seq DESC LIMIT 1", (message,))
            if last:
                if not (approved is True and last.released and last.attempt == previous):
                    raise Blocked("explicit_new_attempt_required")
            elif previous or approved:
                raise Blocked("no_previous_attempt")
            self._conn.execute("INSERT INTO attempts(id,message,version,held,body,digest) "
                               "VALUES(?,?,?,?,?,?)", values)
            self._conn.execute("DELETE FROM delays WHERE message=?", (message,))
            self._conn.execute("UPDATE meta SET size=size+1")
            return Step(fresh, ("claim",))

    def apply(self, attempt: str, event: Event) -> Step:
        with self._transaction():
            before = self._one("WHERE id=?", (attempt,))
            if not before:
                raise Blocked("not_found")
            step = transition(before, event)
            if before != step.after:
                changed = self._conn.execute(
                    "UPDATE attempts SET id=?,message=?,version=?,held=?,body=?,digest=? "
                    "WHERE id=? AND version=?", _encode(step.after) + (attempt, before.version))
                if changed.rowcount != 1:
                    raise StaleVersion("stale_version")
            return step
