"""Supabase backend for line_store.Store (STORE=postgres).

Tables live in Postgres schema `line_yao` (DATABASE_URL). Supabase's REST API only exposes the
`public` schema, so these tables are not reachable with the project's anon key.
Photo bytes and the shared TFDA photo cache live in a private Supabase Storage bucket
(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, SUPABASE_BUCKET).

On Render, use Supabase's connection pooler URL (IPv4); the direct connection is IPv6 only.
"""

import hashlib
import os
import re
import secrets
import time
from contextlib import contextmanager
from uuid import uuid4

import httpx
from psycopg_pool import ConnectionPool

from line_store import DOSE_FIELDS, INVITE_SECONDS, LEAVE_SECONDS, MissingObject, invite_digest, new_invite_code

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS families(
    id TEXT PRIMARY KEY, caregiver TEXT, patient TEXT, invite TEXT UNIQUE, expires BIGINT);
CREATE TABLE IF NOT EXISTS users(
    user_id TEXT PRIMARY KEY, family TEXT, role TEXT, language TEXT, home TEXT UNIQUE,
    leave_nonce TEXT, leave_expires BIGINT);
CREATE TABLE IF NOT EXISTS state(
    family TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY(family, key));
CREATE TABLE IF NOT EXISTS photos(
    family TEXT NOT NULL, schedule_id TEXT NOT NULL, drug_id TEXT NOT NULL, sha256 TEXT NOT NULL,
    source TEXT NOT NULL, path TEXT NOT NULL, PRIMARY KEY(family, schedule_id, drug_id));
CREATE TABLE IF NOT EXISTS doses(
    family TEXT NOT NULL, id TEXT NOT NULL, slot TEXT NOT NULL, due TEXT NOT NULL,
    reminded BOOLEAN NOT NULL DEFAULT FALSE, confirmed BOOLEAN NOT NULL DEFAULT FALSE,
    alerted BOOLEAN NOT NULL DEFAULT FALSE, cancelled BOOLEAN NOT NULL DEFAULT FALSE,
    confirmed_at TEXT, PRIMARY KEY(family, id));
CREATE TABLE IF NOT EXISTS receipts(
    family TEXT NOT NULL, id TEXT NOT NULL, created TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY(family, id));
"""


class SupabaseBucket:
    """The few Cloud-Storage-like calls the store needs, over Supabase Storage's REST API."""

    def __init__(self, url, key, bucket, *, transport=None):
        self.base = url.rstrip("/") + "/storage/v1"
        self.name = bucket
        self.client = httpx.Client(timeout=20, transport=transport,
                                   headers={"Authorization": f"Bearer {key}", "apikey": key})

    def ensure(self):
        """Create the private bucket if it does not exist yet."""
        response = self.client.post(f"{self.base}/bucket", json={"id": self.name, "name": self.name, "public": False})
        if response.status_code not in (200, 201, 400, 409):
            response.raise_for_status()

    def blob(self, path):
        return _Blob(self, path)


class _Blob:
    def __init__(self, bucket, path):
        self.bucket, self.url = bucket, f"{bucket.base}/object/{bucket.name}/{path}"
        self.path = path

    def upload_from_string(self, data, content_type="image/jpeg"):
        self.bucket.client.post(self.url, content=data, headers={"Content-Type": content_type, "x-upsert": "true"}
                                ).raise_for_status()

    def download_as_bytes(self):
        response = self.bucket.client.get(self.url)
        if response.status_code in (400, 404):  # Supabase answers 400 "not_found" for missing objects
            raise MissingObject(self.path)
        response.raise_for_status()
        return response.content

    def delete(self):
        self.bucket.client.request("DELETE", f"{self.bucket.base}/object/{self.bucket.name}",
                                   json={"prefixes": [self.path]}).raise_for_status()


def supabase_bucket():
    bucket = SupabaseBucket(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_ROLE_KEY"],
                            os.environ.get("SUPABASE_BUCKET", "line-yao-photos"))
    bucket.ensure()
    return bucket


def check_url(url):
    """Refuse settings that would break the store later in a confusing way."""
    from psycopg.conninfo import conninfo_to_dict
    try:
        params = conninfo_to_dict(url)
    except Exception as error:
        raise ValueError("DATABASE_URL is not a valid Postgres connection string. If the password has "
                         "special characters, percent-encode them.") from error
    if "[YOUR-DATABASE-PASSWORD]" in url or not params.get("password"):
        raise ValueError("DATABASE_URL has no database password yet.")
    if str(params.get("port")) == "6543":
        raise ValueError("Use Supabase's Session pooler (port 5432), not the Transaction pooler (6543): "
                         "the bot keeps per-connection settings.")
    return params


class PostgresStore:
    def __init__(self, url=None, *, schema="line_yao", bucket=None):
        if not re.fullmatch(r"[a-z_][a-z0-9_]*", schema):
            raise ValueError("Invalid schema name.")
        url = url or os.environ["DATABASE_URL"]
        check_url(url)

        def configure(conn):
            # A session-level setting: kept for the life of the connection through Supabase's
            # session pooler. (Startup `options` are not relied on because poolers may reject them.)
            conn.execute(f"SET search_path TO {schema}")
            conn.commit()

        self.pool = ConnectionPool(url, min_size=1, max_size=4, open=True, configure=configure,
                                   kwargs={"prepare_threshold": None})
        with self.pool.connection() as conn:
            conn.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
            conn.execute(SCHEMA_SQL)
        self.bucket = bucket if bucket is not None else supabase_bucket()

    @contextmanager
    def tx(self):
        with self.pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            yield cur

    def one(self, sql, args=()):
        with self.tx() as cur:
            return cur.execute(sql, args).fetchone()

    # Families and membership

    def membership(self, user):
        row = self.one("SELECT family, role FROM users WHERE user_id=%s AND family IS NOT NULL", (user,))
        return tuple(row) if row else None

    def members(self, family):
        with self.tx() as cur:
            return dict(cur.execute("SELECT role, user_id FROM users WHERE family=%s", (family,)).fetchall())

    def families(self):
        with self.tx() as cur:
            return [r[0] for r in cur.execute("SELECT family FROM users WHERE role='caregiver' ORDER BY family")]

    def register(self, caregiver):
        with self.tx() as cur:
            cur.execute("INSERT INTO users(user_id) VALUES(%s) ON CONFLICT DO NOTHING", (caregiver,))
            family, home = cur.execute("SELECT family, home FROM users WHERE user_id=%s FOR UPDATE",
                                       (caregiver,)).fetchone()
            if family:
                return family
            if not home:
                home = uuid4().hex
                cur.execute("INSERT INTO families(id) VALUES(%s)", (home,))
            cur.execute("UPDATE users SET family=%s, role='caregiver', home=%s WHERE user_id=%s", (home, home, caregiver))
            cur.execute("UPDATE families SET caregiver=%s WHERE id=%s", (caregiver, home))
            return home

    def invite(self, caregiver):
        with self.tx() as cur:
            row = cur.execute("""SELECT f.id FROM users u JOIN families f ON f.id=u.family
                                 WHERE u.user_id=%s AND u.role='caregiver' AND f.patient IS NULL
                                 FOR UPDATE OF f""", (caregiver,)).fetchone()
            if not row:
                return None
            code = new_invite_code()
            cur.execute("UPDATE families SET invite=%s, expires=%s WHERE id=%s",
                        (invite_digest(code), int(time.time()) + INVITE_SECONDS, row[0]))
            return code

    def join(self, user, code):
        with self.tx() as cur:
            if cur.execute("SELECT 1 FROM users WHERE user_id=%s AND family IS NOT NULL", (user,)).fetchone():
                return None
            row = cur.execute("""SELECT id FROM families WHERE invite=%s AND expires>%s AND patient IS NULL
                                 FOR UPDATE""", (invite_digest(code), int(time.time()))).fetchone()
            if not row:
                return None
            family = row[0]
            cur.execute("UPDATE families SET invite=NULL, expires=NULL, patient=%s WHERE id=%s", (user, family))
            cur.execute("INSERT INTO users(user_id) VALUES(%s) ON CONFLICT DO NOTHING", (user,))
            cur.execute("UPDATE users SET family=%s, role='patient' WHERE user_id=%s", (family, user))
            cur.execute("UPDATE users SET leave_nonce=NULL, leave_expires=NULL WHERE family=%s", (family,))
            return family

    def request_leave(self, user):
        nonce = secrets.token_hex(12)
        with self.tx() as cur:
            cur.execute("""INSERT INTO users(user_id, leave_nonce, leave_expires) VALUES(%s,%s,%s)
                           ON CONFLICT(user_id) DO UPDATE SET leave_nonce=excluded.leave_nonce,
                           leave_expires=excluded.leave_expires""", (user, nonce, int(time.time()) + LEAVE_SECONDS))
        return nonce

    def leave(self, user, nonce, family, role):
        with self.tx() as cur:
            row = cur.execute("SELECT family, role, leave_nonce, leave_expires FROM users WHERE user_id=%s FOR UPDATE",
                              (user,)).fetchone()
            if not row or tuple(row[:2]) != (family, role) or row[2] != nonce or (row[3] or 0) <= time.time():
                return False
            cur.execute("SELECT 1 FROM families WHERE id=%s FOR UPDATE", (family,))
            cur.execute("UPDATE users SET leave_nonce=NULL, leave_expires=NULL WHERE family=%s", (family,))
            cur.execute("UPDATE families SET invite=NULL, expires=NULL WHERE id=%s", (family,))
            if role == "caregiver":
                cur.execute("UPDATE users SET family=NULL, role=NULL WHERE family=%s", (family,))
                cur.execute("UPDATE families SET caregiver=NULL, patient=NULL WHERE id=%s", (family,))
            else:
                cur.execute("UPDATE users SET family=NULL, role=NULL WHERE user_id=%s", (user,))
                cur.execute("UPDATE families SET patient=NULL WHERE id=%s", (family,))
            return True

    # Language

    def language(self, user):
        row = self.one("SELECT language FROM users WHERE user_id=%s", (user,))
        return row[0] if row else None

    def set_language(self, user, language):
        with self.tx() as cur:
            cur.execute("""INSERT INTO users(user_id, language) VALUES(%s,%s)
                           ON CONFLICT(user_id) DO UPDATE SET language=excluded.language""", (user, language))

    # Per-family state

    def get(self, family, key):
        row = self.one("SELECT value FROM state WHERE family=%s AND key=%s", (family, key))
        return row[0] if row else None

    def update(self, family, values=None, delete=()):
        with self.tx() as cur:
            for key in delete:
                cur.execute("DELETE FROM state WHERE family=%s AND key=%s", (family, key))
            for key, value in (values or {}).items():
                cur.execute("""INSERT INTO state VALUES(%s,%s,%s)
                               ON CONFLICT(family, key) DO UPDATE SET value=excluded.value""", (family, key, value))

    # Photos

    def put_photo(self, family, schedule_id, drug_id, image, source="caregiver"):
        path = f"families/{family}/{schedule_id}/{drug_id}.jpg"
        self.bucket.blob(path).upload_from_string(image, content_type="image/jpeg")
        with self.tx() as cur:
            cur.execute("""INSERT INTO photos VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(family, schedule_id, drug_id)
                           DO UPDATE SET sha256=excluded.sha256, source=excluded.source, path=excluded.path""",
                        (family, schedule_id, drug_id, hashlib.sha256(image).hexdigest(), source, path))

    def get_photo(self, family, schedule_id, drug_id):
        row = self.one("SELECT path FROM photos WHERE family=%s AND schedule_id=%s AND drug_id=%s",
                       (family, schedule_id, drug_id))
        if not row:
            return None
        try:
            return self.bucket.blob(row[0]).download_as_bytes()
        except MissingObject:
            return None

    def photos(self, family, schedule_id):
        with self.tx() as cur:
            return {drug: {"sha256": digest, "source": source} for drug, digest, source in cur.execute(
                "SELECT drug_id, sha256, source FROM photos WHERE family=%s AND schedule_id=%s", (family, schedule_id))}

    def _drop(self, where, args):
        with self.tx() as cur:
            paths = [r[0] for r in cur.execute(f"DELETE FROM photos WHERE {where} RETURNING path", args).fetchall()]
        for path in paths:
            try:
                self.bucket.blob(path).delete()
            except (httpx.HTTPError, MissingObject):
                pass  # the row is gone; an orphaned object is harmless

    def delete_photos(self, family, schedule_id, drug_ids=None):
        if drug_ids is None:
            self._drop("family=%s AND schedule_id=%s", (family, schedule_id))
        elif drug_ids:
            self._drop("family=%s AND schedule_id=%s AND drug_id = ANY(%s)", (family, schedule_id, list(drug_ids)))

    def keep_photos(self, family, schedule_ids):
        self._drop("family=%s AND NOT (schedule_id = ANY(%s))", (family, list(schedule_ids)))

    def copy_photos(self, family, source_id, target_id):
        with self.tx() as cur:
            rows = cur.execute("SELECT drug_id, source FROM photos WHERE family=%s AND schedule_id=%s",
                               (family, source_id)).fetchall()
        for drug_id, source in rows:
            image = self.get_photo(family, source_id, drug_id)
            if image is not None:
                self.put_photo(family, target_id, drug_id, image, source=source)

    # Doses

    def _dose(self, row):
        return dict(zip(DOSE_FIELDS, row))

    def dose(self, family, dose_id):
        row = self.one(f"SELECT {','.join(DOSE_FIELDS)} FROM doses WHERE family=%s AND id=%s", (family, dose_id))
        return self._dose(row) if row else None

    def add_dose(self, family, dose_id, slot, due):
        with self.tx() as cur:
            return cur.execute("INSERT INTO doses(family, id, slot, due) VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                               (family, dose_id, slot, due)).rowcount > 0

    def revive_dose(self, family, dose_id, slot, due):
        with self.tx() as cur:
            cur.execute("""INSERT INTO doses(family, id, slot, due) VALUES(%s,%s,%s,%s)
                           ON CONFLICT(family, id) DO UPDATE SET due=excluded.due, cancelled=FALSE
                           WHERE doses.cancelled AND NOT (doses.reminded OR doses.confirmed OR doses.alerted)""",
                        (family, dose_id, slot, due))

    def doses(self, family, **equal):
        unknown = set(equal) - set(DOSE_FIELDS)
        if unknown:
            raise ValueError(f"unknown dose fields {unknown}")
        where = "".join(f" AND {field}=%s" for field in equal)
        with self.tx() as cur:
            rows = cur.execute(f"SELECT {','.join(DOSE_FIELDS)} FROM doses WHERE family=%s{where} ORDER BY due",
                               (family, *equal.values())).fetchall()
        return [self._dose(row) for row in rows]

    def update_dose(self, family, dose_id, fields, require=None):
        for field in (*fields, *(require or {})):
            if field not in DOSE_FIELDS:
                raise ValueError(f"unknown dose field {field}")
        sets = ", ".join(f"{field}=%s" for field in fields)
        where = "".join(f" AND {field}=%s" for field in (require or {}))
        with self.tx() as cur:
            return cur.execute(f"UPDATE doses SET {sets} WHERE family=%s AND id=%s{where}",
                               (*fields.values(), family, dose_id, *(require or {}).values())).rowcount > 0

    def cancel_open_doses(self, family):
        with self.tx() as cur:
            cur.execute("UPDATE doses SET cancelled=TRUE WHERE family=%s AND NOT confirmed AND NOT alerted", (family,))

    # Receipts and cache

    def receipt_seen(self, family, message_id):
        return self.one("SELECT 1 FROM receipts WHERE family=%s AND id=%s", (family, message_id)) is not None

    def add_receipt(self, family, message_id):
        with self.tx() as cur:
            return cur.execute("INSERT INTO receipts(family, id) VALUES(%s,%s) ON CONFLICT DO NOTHING",
                               (family, message_id)).rowcount > 0

    def purge_receipts(self, days=7):
        with self.tx() as cur:
            cur.execute("DELETE FROM receipts WHERE created < now() - make_interval(days => %s)", (days,))

    @staticmethod
    def _cache_path(key):
        return "cache/" + hashlib.sha256(key.encode()).hexdigest()  # Storage keys must be ASCII

    def cache_get(self, key):
        try:
            return self.bucket.blob(self._cache_path(key)).download_as_bytes()
        except MissingObject:
            return None

    def cache_put(self, key, value):
        self.bucket.blob(self._cache_path(key)).upload_from_string(value)
