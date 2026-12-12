"""Local family membership and single-use LINE invitations."""
import hashlib
import secrets
import sqlite3
import time
from contextlib import closing
from uuid import uuid4


class Families:
    def __init__(self, root):
        root.mkdir(parents=True, exist_ok=True)
        self.path = root / "line_families.sqlite3"
        with closing(self.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS families(
                    id TEXT PRIMARY KEY, invite TEXT UNIQUE, expires INTEGER);
                CREATE TABLE IF NOT EXISTS members(
                    user TEXT PRIMARY KEY, family TEXT NOT NULL REFERENCES families(id),
                    role TEXT NOT NULL, UNIQUE(family, role));
                CREATE TABLE IF NOT EXISTS caregiver_homes(
                    user TEXT PRIMARY KEY, family TEXT NOT NULL UNIQUE REFERENCES families(id));
                INSERT OR IGNORE INTO caregiver_homes SELECT user,family FROM members WHERE role='caregiver';
                CREATE TABLE IF NOT EXISTS leave_requests(
                    user TEXT PRIMARY KEY, nonce TEXT NOT NULL, expires INTEGER NOT NULL);
            """)

    def connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def membership(self, user):
        with closing(self.connect()) as db:
            return db.execute("SELECT family, role FROM members WHERE user=?", (user,)).fetchone()

    def members(self, family):
        with closing(self.connect()) as db:
            return dict(db.execute("SELECT role,user FROM members WHERE family=?", (family,)))

    def register(self, caregiver, patient=None, family=None):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if patient is not None:
                # Existing chat pairings take precedence over the optional legacy configuration.
                members = dict(db.execute("SELECT role,user FROM members WHERE family=?", (family,)))
                if members == {"caregiver": caregiver, "patient": patient}:
                    return family
                if members or db.execute("SELECT 1 FROM caregiver_homes WHERE user=?", (caregiver,)).fetchone() or db.execute("SELECT 1 FROM members WHERE user IN (?,?)",
                                         (caregiver, patient)).fetchone():
                    return None
            row = db.execute("SELECT family FROM members WHERE user=?", (caregiver,)).fetchone()
            if row:
                return row[0]
            home = db.execute("SELECT family FROM caregiver_homes WHERE user=?", (caregiver,)).fetchone()
            if home:
                family = home[0]
            else:
                family = family or uuid4().hex
                db.execute("INSERT INTO families(id) VALUES(?)", (family,))
                db.execute("INSERT INTO caregiver_homes VALUES(?,?)", (caregiver, family))
            db.execute("INSERT INTO members VALUES(?,?,'caregiver')", (caregiver, family))
            if patient:
                db.execute("INSERT INTO members VALUES(?,?,'patient')", (patient, family))
            return family

    def invite(self, caregiver):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT family FROM members WHERE user=? AND role='caregiver'
                AND family NOT IN (SELECT family FROM members WHERE role='patient')""", (caregiver,)).fetchone()
            if not row:
                return None
            code = secrets.token_hex(5).upper()
            db.execute("UPDATE families SET invite=?,expires=? WHERE id=?",
                       (self.digest(code), int(time.time()) + 900, row[0]))
            return code

    @staticmethod
    def digest(code):
        return hashlib.sha256(code.upper().encode()).hexdigest()

    def join(self, user, code):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM members WHERE user=?", (user,)).fetchone():
                return None
            row = db.execute("SELECT id FROM families WHERE invite=? AND expires>?",
                             (self.digest(code), int(time.time()))).fetchone()
            if not row:
                return None
            db.execute("UPDATE families SET invite=NULL,expires=NULL WHERE id=?", row)
            db.execute("DELETE FROM leave_requests WHERE user=? OR user IN (SELECT user FROM members WHERE family=?)",
                       (user, row[0]))
            db.execute("INSERT INTO members VALUES(?,?,'patient')", (user, row[0]))
            return row[0]


    def request_leave(self, user):
        nonce = secrets.token_hex(12)
        with closing(self.connect()) as db, db:
            db.execute("INSERT OR REPLACE INTO leave_requests VALUES(?,?,?)",
                       (user, nonce, int(time.time()) + 300))
        return nonce

    def leave(self, user, nonce, family, role):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM leave_requests WHERE user=? AND nonce=? AND expires>?",
                              (user, nonce, int(time.time()))).fetchone():
                return False
            if db.execute("SELECT family,role FROM members WHERE user=?", (user,)).fetchone() != (family, role):
                return False
            db.execute("DELETE FROM leave_requests WHERE user IN (SELECT user FROM members WHERE family=?)",
                       (family,))
            db.execute("UPDATE families SET invite=NULL,expires=NULL WHERE id=?", (family,))
            if role == "caregiver":
                db.execute("DELETE FROM members WHERE family=?", (family,))
            else:
                db.execute("DELETE FROM members WHERE user=?", (user,))
            return True
