"""One persistent SQLite file, one operator-run worker, pure calculations only."""

import hashlib
import json
import sqlite3
from contextlib import closing
from importlib.machinery import SourceFileLoader
from pathlib import Path
from uuid import UUID


class Conflict(Exception):
    """This owner already used the request ID for different work."""


READONLY_ROLLBACK = getattr(sqlite3, "SQLITE_READONLY_ROLLBACK", 776)
MODEL = Path(__file__).with_name("calculation.py")
REVISION = hashlib.sha256(MODEL.read_bytes()).hexdigest()


def check_source():
    # Detect a stale bytecode cache even for a same-size edit in the same second.
    source = MODEL.read_bytes()
    loader = SourceFileLoader(f"{__package__}.calculation", str(MODEL))
    if hashlib.sha256(source).hexdigest() != REVISION or loader.get_code(
        loader.name
    ) != loader.source_to_code(source, str(MODEL)):
        raise RuntimeError("Restart from a clean copy of the approved calculation.")


def owner_key(owner: int | UUID) -> str:
    """Keep the authenticated ID type distinct across SQLite round trips."""
    if type(owner) is int and 0 < owner < 2**63:
        return f"int:{owner}"
    if type(owner) is UUID:
        return f"uuid:{owner}"
    raise ValueError("Expected a positive signed 64-bit integer or a UUID.")


def encode(value):
    if type(value) is not dict or not value:
        raise ValueError("Expected a nonempty JSON object.")
    data = json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))
    if len(data) > 65536 or json.loads(data) != value:
        raise ValueError("Expected a JSON object up to 64 KiB.")
    return data


class Jobs:
    def __init__(self, path):
        self.path = Path(path)
        if not self.path.is_absolute():
            raise ValueError("Use the same absolute path for the app and worker.")
        self.revision = REVISION

    def connect(self, mode="rw"):
        uri = self.path.as_uri() + "?mode=" + mode
        return closing(sqlite3.connect(uri, uri=True))

    def init(self):
        self.path.touch(mode=0o600, exist_ok=False)
        with self.connect() as db:
            db.execute("""
                CREATE TABLE app_jobs (
                    owner TEXT NOT NULL, request_id TEXT NOT NULL,
                    revision TEXT NOT NULL, payload TEXT NOT NULL, result TEXT,
                    UNIQUE(owner, request_id)
                )
            """)

    def _fetch_one(self, sql, params):
        try:
            with self.connect("ro") as db:
                return db.execute(sql, params).fetchone()
        except sqlite3.OperationalError as exc:
            if getattr(exc, "sqlite_errorcode", None) != READONLY_ROLLBACK:
                raise
        # Let SQLite roll back an interrupted write without creating a missing file.
        with self.connect("rw") as db:
            return db.execute(sql, params).fetchone()

    def read(self, owner, key):
        identity = owner_key(owner)
        row = self._fetch_one(
            """
            SELECT revision, payload, result FROM app_jobs
            WHERE owner=? AND request_id=?
        """,
            (identity, key),
        )
        if row is None:
            return None
        version, payload, result = row
        receipt = {
            "id": key,
            "revision": version,
            "state": "pending",
            "inputSha256": hashlib.sha256(payload.encode()).hexdigest(),
        }
        if result is not None:
            receipt.update(state="succeeded", result=json.loads(result))
        return receipt

    def submit(self, owner, key, payload):
        identity = owner_key(owner)
        data = encode(payload)
        with self.connect() as db, db:
            db.execute(
                """
                INSERT INTO app_jobs (owner, request_id, revision, payload)
                VALUES (?, ?, ?, ?) ON CONFLICT(owner, request_id) DO NOTHING
            """,
                (identity, key, self.revision, data),
            )
            saved = db.execute(
                """
                SELECT revision, payload FROM app_jobs WHERE owner=? AND request_id=?
            """,
                (identity, key),
            ).fetchone()
            if saved != (self.revision, data):
                raise Conflict
        return self.read(owner, key)

    def work_one(self):
        job = self._fetch_one(
            """
            SELECT owner, request_id, payload FROM app_jobs
            WHERE result IS NULL AND revision=? ORDER BY rowid LIMIT 1
        """,
            (self.revision,),
        )
        return self._run(job)

    def has_other_pending(self):
        """Report whether another revision has pending work, without write access."""
        with self.connect("ro") as db:
            return (
                db.execute(
                    """
                SELECT 1 FROM app_jobs WHERE result IS NULL AND revision<>? LIMIT 1
            """,
                    (self.revision,),
                ).fetchone()
                is not None
            )

    def _run(self, job):
        if not job:
            return False

        check_source()
        from .calculation import calculate

        owner, key, data = job
        answer = encode(calculate(json.loads(data)))
        check_source()
        with self.connect() as db, db:
            saved = db.execute(
                """
                UPDATE app_jobs SET result=?
                WHERE owner=? AND request_id=? AND revision=? AND payload=? AND result IS NULL
            """,
                (answer, owner, key, self.revision, data),
            )
            if saved.rowcount != 1:
                # Another worker may have finished this exact calculation first.
                same_answer = db.execute(
                    """
                    SELECT 1 FROM app_jobs
                    WHERE owner=? AND request_id=? AND revision=? AND payload=? AND result=?
                    """,
                    (owner, key, self.revision, data, answer),
                ).fetchone()
                if same_answer:
                    return False
                raise RuntimeError(
                    "Queue changed during work. Check the saved receipt."
                )
        return True
