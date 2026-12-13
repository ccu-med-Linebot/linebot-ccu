"""Everything the LINE bot keeps between messages.

`Store` is the interface. `SqliteStore` keeps it in one local file for tests and local development;
`line_store_pg.PostgresStore` keeps it in Supabase (Postgres + Storage) for the hosted bot.
`make_store()` picks one from STORE (sqlite by default, or postgres).

Data model, the same in both backends:
- users: LINE user id -> family and role (caregiver or patient), language, the caregiver's home family,
  and a pending leave request.
- families: caregiver, patient and the current invite. Each family has one caregiver and at most one patient.
- state: per-family key/value strings (draft, active, mode, reminder_settings, ...).
- photos: JPEG bytes per (family, schedule, drug) with their sha256 and source (caregiver or tfda).
- doses: one row per reminder: slot, due (ISO text), reminded, confirmed, alerted, cancelled.
- receipts: LINE message and webhook event ids already handled (purged after a week).
- cache: shared bytes by key, e.g. resized TFDA reference photos.
"""

import hashlib
import os
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Protocol
from uuid import uuid4

ROOT = Path(__file__).resolve().parent
INVITE_SECONDS = 900
LEAVE_SECONDS = 300
DOSE_FIELDS = ("id", "slot", "due", "reminded", "confirmed", "alerted", "cancelled", "confirmed_at")


class MissingObject(KeyError):
    """A stored photo or cache object does not exist."""


def invite_digest(code: str) -> str:
    return hashlib.sha256(code.upper().encode()).hexdigest()


def new_invite_code() -> str:
    return secrets.token_hex(5).upper()


class Store(Protocol):
    # Families and membership
    def membership(self, user: str) -> tuple[str, str] | None: ...
    def members(self, family: str) -> dict[str, str]: ...
    def families(self) -> list[str]: ...  # every family that has a caregiver
    def register(self, caregiver: str) -> str: ...
    def invite(self, caregiver: str) -> str | None: ...
    def join(self, user: str, code: str) -> str | None: ...
    def request_leave(self, user: str) -> str: ...
    def leave(self, user: str, nonce: str, family: str, role: str) -> bool: ...
    # Per-user language
    def language(self, user: str) -> str | None: ...
    def set_language(self, user: str, language: str) -> None: ...
    # Per-family state
    def get(self, family: str, key: str) -> str | None: ...
    def update(self, family: str, values: dict[str, str] | None = None, delete: tuple[str, ...] = ()) -> None: ...
    # Photos
    def put_photo(self, family: str, schedule_id: str, drug_id: str, image: bytes, source: str = "caregiver") -> None: ...
    def get_photo(self, family: str, schedule_id: str, drug_id: str) -> bytes | None: ...
    def photos(self, family: str, schedule_id: str) -> dict[str, dict]: ...  # drug_id -> {sha256, source}
    def delete_photos(self, family: str, schedule_id: str, drug_ids: list[str] | None = None) -> None: ...
    def keep_photos(self, family: str, schedule_ids: set[str]) -> None: ...  # delete every other schedule's
    def copy_photos(self, family: str, source_id: str, target_id: str) -> None: ...
    # Doses
    def dose(self, family: str, dose_id: str) -> dict | None: ...
    def add_dose(self, family: str, dose_id: str, slot: str, due: str) -> bool: ...
    def revive_dose(self, family: str, dose_id: str, slot: str, due: str) -> None: ...
    def doses(self, family: str, **equal) -> list[dict]: ...  # sorted by due
    def update_dose(self, family: str, dose_id: str, fields: dict, require: dict | None = None) -> bool: ...
    def cancel_open_doses(self, family: str) -> None: ...  # unconfirmed and not yet alerted
    # Image receipts and shared cache
    def receipt_seen(self, family: str, message_id: str) -> bool: ...
    def add_receipt(self, family: str, message_id: str) -> bool: ...  # False if it was already there
    def purge_receipts(self, days: int = 7) -> None: ...
    def cache_get(self, key: str) -> bytes | None: ...
    def cache_put(self, key: str, value: bytes) -> None: ...


class SqliteStore:
    def __init__(self, root: Path):
        root.mkdir(parents=True, exist_ok=True)
        self.path = root / "line_yao.sqlite3"
        with closing(self.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS families(
                    id TEXT PRIMARY KEY, caregiver TEXT, patient TEXT, invite TEXT UNIQUE, expires INTEGER);
                CREATE TABLE IF NOT EXISTS users(
                    user TEXT PRIMARY KEY, family TEXT, role TEXT, language TEXT, home TEXT UNIQUE,
                    leave_nonce TEXT, leave_expires INTEGER);
                CREATE TABLE IF NOT EXISTS state(
                    family TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY(family, key));
                CREATE TABLE IF NOT EXISTS photos(
                    family TEXT NOT NULL, schedule_id TEXT NOT NULL, drug_id TEXT NOT NULL, image BLOB NOT NULL,
                    sha256 TEXT NOT NULL, source TEXT NOT NULL, PRIMARY KEY(family, schedule_id, drug_id));
                CREATE TABLE IF NOT EXISTS doses(
                    family TEXT NOT NULL, id TEXT NOT NULL, slot TEXT NOT NULL, due TEXT NOT NULL,
                    reminded INTEGER NOT NULL DEFAULT 0, confirmed INTEGER NOT NULL DEFAULT 0,
                    alerted INTEGER NOT NULL DEFAULT 0, cancelled INTEGER NOT NULL DEFAULT 0,
                    confirmed_at TEXT, PRIMARY KEY(family, id));
                CREATE TABLE IF NOT EXISTS receipts(
                    family TEXT NOT NULL, id TEXT NOT NULL, created INTEGER NOT NULL, PRIMARY KEY(family, id));
                CREATE TABLE IF NOT EXISTS cache(key TEXT PRIMARY KEY, value BLOB NOT NULL);
            """)

    def connect(self):
        return sqlite3.connect(self.path, timeout=15)

    # Families and membership

    def membership(self, user):
        with closing(self.connect()) as db:
            row = db.execute("SELECT family, role FROM users WHERE user=? AND family IS NOT NULL", (user,)).fetchone()
        return tuple(row) if row else None

    def members(self, family):
        with closing(self.connect()) as db:
            return dict(db.execute("SELECT role, user FROM users WHERE family=?", (family,)))

    def families(self):
        with closing(self.connect()) as db:
            return [row[0] for row in db.execute("SELECT family FROM users WHERE role='caregiver' ORDER BY family")]

    def register(self, caregiver):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT OR IGNORE INTO users(user) VALUES(?)", (caregiver,))
            family, home = db.execute("SELECT family, home FROM users WHERE user=?", (caregiver,)).fetchone()
            if family:
                return family
            if not home:
                home = uuid4().hex
                db.execute("INSERT INTO families(id) VALUES(?)", (home,))
            db.execute("UPDATE users SET family=?, role='caregiver', home=? WHERE user=?", (home, home, caregiver))
            db.execute("UPDATE families SET caregiver=? WHERE id=?", (caregiver, home))
            return home

    def invite(self, caregiver):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT f.id FROM users u JOIN families f ON f.id=u.family
                                WHERE u.user=? AND u.role='caregiver' AND f.patient IS NULL""", (caregiver,)).fetchone()
            if not row:
                return None
            code = new_invite_code()
            db.execute("UPDATE families SET invite=?, expires=? WHERE id=?",
                       (invite_digest(code), int(time.time()) + INVITE_SECONDS, row[0]))
            return code

    def join(self, user, code):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM users WHERE user=? AND family IS NOT NULL", (user,)).fetchone():
                return None
            row = db.execute("SELECT id FROM families WHERE invite=? AND expires>? AND patient IS NULL",
                             (invite_digest(code), int(time.time()))).fetchone()
            if not row:
                return None
            family = row[0]
            db.execute("UPDATE families SET invite=NULL, expires=NULL, patient=? WHERE id=?", (user, family))
            db.execute("INSERT OR IGNORE INTO users(user) VALUES(?)", (user,))
            db.execute("UPDATE users SET family=?, role='patient' WHERE user=?", (family, user))
            db.execute("UPDATE users SET leave_nonce=NULL, leave_expires=NULL WHERE family=?", (family,))
            return family

    def request_leave(self, user):
        nonce = secrets.token_hex(12)
        with closing(self.connect()) as db, db:
            db.execute("INSERT OR IGNORE INTO users(user) VALUES(?)", (user,))
            db.execute("UPDATE users SET leave_nonce=?, leave_expires=? WHERE user=?",
                       (nonce, int(time.time()) + LEAVE_SECONDS, user))
        return nonce

    def leave(self, user, nonce, family, role):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT family, role, leave_nonce, leave_expires FROM users WHERE user=?", (user,)).fetchone()
            if not row or row[:2] != (family, role) or row[2] != nonce or (row[3] or 0) <= time.time():
                return False
            db.execute("UPDATE users SET leave_nonce=NULL, leave_expires=NULL WHERE family=?", (family,))
            db.execute("UPDATE families SET invite=NULL, expires=NULL WHERE id=?", (family,))
            if role == "caregiver":
                db.execute("UPDATE users SET family=NULL, role=NULL WHERE family=?", (family,))
                db.execute("UPDATE families SET caregiver=NULL, patient=NULL WHERE id=?", (family,))
            else:
                db.execute("UPDATE users SET family=NULL, role=NULL WHERE user=?", (user,))
                db.execute("UPDATE families SET patient=NULL WHERE id=?", (family,))
            return True

    # Language

    def language(self, user):
        with closing(self.connect()) as db:
            row = db.execute("SELECT language FROM users WHERE user=?", (user,)).fetchone()
        return row[0] if row else None

    def set_language(self, user, language):
        with closing(self.connect()) as db, db:
            db.execute("INSERT OR IGNORE INTO users(user) VALUES(?)", (user,))
            db.execute("UPDATE users SET language=? WHERE user=?", (language, user))

    # Per-family state

    def get(self, family, key):
        with closing(self.connect()) as db:
            row = db.execute("SELECT value FROM state WHERE family=? AND key=?", (family, key)).fetchone()
        return row[0] if row else None

    def update(self, family, values=None, delete=()):
        with closing(self.connect()) as db, db:
            for key in delete:
                db.execute("DELETE FROM state WHERE family=? AND key=?", (family, key))
            for key, value in (values or {}).items():
                db.execute("INSERT OR REPLACE INTO state VALUES(?,?,?)", (family, key, value))

    # Photos

    def put_photo(self, family, schedule_id, drug_id, image, source="caregiver"):
        with closing(self.connect()) as db, db:
            db.execute("INSERT OR REPLACE INTO photos VALUES(?,?,?,?,?,?)",
                       (family, schedule_id, drug_id, image, hashlib.sha256(image).hexdigest(), source))

    def get_photo(self, family, schedule_id, drug_id):
        with closing(self.connect()) as db:
            row = db.execute("SELECT image FROM photos WHERE family=? AND schedule_id=? AND drug_id=?",
                             (family, schedule_id, drug_id)).fetchone()
        return row[0] if row else None

    def photos(self, family, schedule_id):
        with closing(self.connect()) as db:
            return {drug: {"sha256": digest, "source": source} for drug, digest, source in db.execute(
                "SELECT drug_id, sha256, source FROM photos WHERE family=? AND schedule_id=?", (family, schedule_id))}

    def delete_photos(self, family, schedule_id, drug_ids=None):
        with closing(self.connect()) as db, db:
            if drug_ids is None:
                db.execute("DELETE FROM photos WHERE family=? AND schedule_id=?", (family, schedule_id))
            for drug_id in drug_ids or ():
                db.execute("DELETE FROM photos WHERE family=? AND schedule_id=? AND drug_id=?",
                           (family, schedule_id, drug_id))

    def keep_photos(self, family, schedule_ids):
        with closing(self.connect()) as db, db:
            for (schedule_id,) in db.execute("SELECT DISTINCT schedule_id FROM photos WHERE family=?", (family,)).fetchall():
                if schedule_id not in schedule_ids:
                    db.execute("DELETE FROM photos WHERE family=? AND schedule_id=?", (family, schedule_id))

    def copy_photos(self, family, source_id, target_id):
        with closing(self.connect()) as db, db:
            db.execute("""INSERT OR REPLACE INTO photos SELECT family, ?, drug_id, image, sha256, source
                          FROM photos WHERE family=? AND schedule_id=?""", (target_id, family, source_id))

    # Doses

    @staticmethod
    def _dose(row):
        dose = dict(zip(DOSE_FIELDS, row))
        for flag in ("reminded", "confirmed", "alerted", "cancelled"):
            dose[flag] = bool(dose[flag])
        return dose

    def dose(self, family, dose_id):
        with closing(self.connect()) as db:
            row = db.execute(f"SELECT {','.join(DOSE_FIELDS)} FROM doses WHERE family=? AND id=?",
                             (family, dose_id)).fetchone()
        return self._dose(row) if row else None

    def add_dose(self, family, dose_id, slot, due):
        with closing(self.connect()) as db, db:
            return db.execute("INSERT OR IGNORE INTO doses(family, id, slot, due) VALUES(?,?,?,?)",
                              (family, dose_id, slot, due)).rowcount > 0

    def revive_dose(self, family, dose_id, slot, due):
        """Create the dose, or reopen it if it was cancelled before anything was sent."""
        with closing(self.connect()) as db, db:
            db.execute("""INSERT INTO doses(family, id, slot, due) VALUES(?,?,?,?)
                          ON CONFLICT(family, id) DO UPDATE SET due=excluded.due, cancelled=0
                          WHERE doses.cancelled=1 AND doses.reminded=0 AND doses.confirmed=0 AND doses.alerted=0""",
                       (family, dose_id, slot, due))

    def doses(self, family, **equal):
        unknown = set(equal) - set(DOSE_FIELDS)
        if unknown:
            raise ValueError(f"unknown dose fields {unknown}")
        where = "".join(f" AND {field}=?" for field in equal)
        with closing(self.connect()) as db:
            rows = db.execute(f"SELECT {','.join(DOSE_FIELDS)} FROM doses WHERE family=?{where} ORDER BY due",
                              (family, *(int(v) if isinstance(v, bool) else v for v in equal.values())))
            return [self._dose(row) for row in rows]

    def update_dose(self, family, dose_id, fields, require=None):
        """Set `fields` only when every `require` field still has the given value. True if it changed."""
        sets = ", ".join(f"{field}=?" for field in fields)
        where = "".join(f" AND {field}=?" for field in (require or {}))
        values = [int(v) if isinstance(v, bool) else v for v in (*fields.values(), *(require or {}).values())]
        with closing(self.connect()) as db, db:
            return db.execute(f"UPDATE doses SET {sets} WHERE family=? AND id=?{where}",
                              (*values[:len(fields)], family, dose_id, *values[len(fields):])).rowcount > 0

    def cancel_open_doses(self, family):
        with closing(self.connect()) as db, db:
            db.execute("UPDATE doses SET cancelled=1 WHERE family=? AND confirmed=0 AND alerted=0", (family,))

    # Receipts and cache

    def receipt_seen(self, family, message_id):
        with closing(self.connect()) as db:
            return db.execute("SELECT 1 FROM receipts WHERE family=? AND id=?", (family, message_id)).fetchone() is not None

    def add_receipt(self, family, message_id):
        with closing(self.connect()) as db, db:
            return db.execute("INSERT OR IGNORE INTO receipts VALUES(?,?,?)",
                              (family, message_id, int(time.time()))).rowcount > 0

    def purge_receipts(self, days=7):
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM receipts WHERE created < ?", (int(time.time()) - days * 86400,))

    def cache_get(self, key):
        with closing(self.connect()) as db:
            row = db.execute("SELECT value FROM cache WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def cache_put(self, key, value):
        with closing(self.connect()) as db, db:
            db.execute("INSERT OR REPLACE INTO cache VALUES(?,?)", (key, value))


def make_store() -> Store:
    if os.environ.get("STORE") == "postgres":
        from line_store_pg import PostgresStore
        return PostgresStore()
    return SqliteStore(Path(os.environ.get("LOCAL_DB", ROOT / ".localdb")))
