"""Firestore + Cloud Storage backend for line_store.Store (STORE=firestore).

Firestore (Native mode):
  users/{lineUserId}            family, role, language, home, leave_nonce, leave_expires
  families/{family}             caregiver, patient, invite, expires, state{key: value}
  families/{family}/doses/{id}  slot, due, reminded, confirmed, alerted, cancelled, confirmed_at
  families/{family}/photos/{schedule_id}__{drug_id}   schedule_id, drug_id, sha256, source, path
  families/{family}/receipts/{message_id}             expire_at (TTL policy deletes old ones)
  invites/{sha256(code)}        family, expires
Cloud Storage bucket (PHOTO_BUCKET):
  families/{family}/{schedule_id}/{drug_id}.jpg       photo bytes
  cache/{key}                                         shared bytes, e.g. TFDA reference photos

Credentials come from the environment (the Cloud Run service account, or
`gcloud auth application-default login` locally). FIRESTORE_EMULATOR_HOST is honoured.
"""

import hashlib
import os
import secrets
import time
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from google.api_core.exceptions import AlreadyExists, NotFound
from google.cloud import firestore
from google.cloud.firestore_v1.base_query import FieldFilter

from line_store import DOSE_FIELDS, INVITE_SECONDS, LEAVE_SECONDS, invite_digest, new_invite_code

RECEIPT_DAYS = 7


class FirestoreStore:
    def __init__(self, project=None, *, prefix="", bucket=None):
        project = project or os.environ.get("GOOGLE_CLOUD_PROJECT")
        self.db = firestore.Client(project=project)
        self.prefix = prefix
        if bucket is None:
            from google.cloud import storage
            bucket = storage.Client(project=project).bucket(os.environ["PHOTO_BUCKET"])
        self.bucket = bucket

    def col(self, name):
        return self.db.collection(self.prefix + name)

    def user(self, user):
        return self.col("users").document(user)

    def family(self, family):
        return self.col("families").document(family)

    # Families and membership

    def membership(self, user):
        data = self.user(user).get().to_dict() or {}
        return (data["family"], data["role"]) if data.get("family") else None

    def members(self, family):
        data = self.family(family).get().to_dict() or {}
        return {role: data[role] for role in ("caregiver", "patient") if data.get(role)}

    def families(self):
        docs = self.col("families").where(filter=FieldFilter("caregiver", ">", "")).stream()
        return sorted(doc.id for doc in docs)

    def register(self, caregiver):
        @firestore.transactional
        def run(tx):
            ref = self.user(caregiver)
            data = ref.get(transaction=tx).to_dict() or {}
            if data.get("family"):
                return data["family"]
            home = data.get("home") or uuid4().hex
            tx.set(ref, {"family": home, "role": "caregiver", "home": home}, merge=True)
            tx.set(self.family(home), {"caregiver": caregiver, "patient": None}, merge=True)
            return home
        return run(self.db.transaction())

    def invite(self, caregiver):
        @firestore.transactional
        def run(tx):
            user = self.user(caregiver).get(transaction=tx).to_dict() or {}
            if user.get("role") != "caregiver" or not user.get("family"):
                return None
            ref = self.family(user["family"])
            family = ref.get(transaction=tx).to_dict() or {}
            if family.get("patient"):
                return None
            code = new_invite_code()
            digest, expires = invite_digest(code), int(time.time()) + INVITE_SECONDS
            if family.get("invite"):
                tx.delete(self.col("invites").document(family["invite"]))
            tx.set(self.col("invites").document(digest), {"family": user["family"], "expires": expires})
            tx.update(ref, {"invite": digest, "expires": expires})
            return code
        return run(self.db.transaction())

    def join(self, user, code):
        digest = invite_digest(code)

        @firestore.transactional
        def run(tx):
            uref, iref = self.user(user), self.col("invites").document(digest)
            if (uref.get(transaction=tx).to_dict() or {}).get("family"):
                return None
            invite = iref.get(transaction=tx).to_dict()
            if not invite or invite["expires"] <= time.time():
                return None
            fref = self.family(invite["family"])
            family = fref.get(transaction=tx).to_dict() or {}
            if family.get("patient") or family.get("invite") != digest:
                return None
            tx.delete(iref)
            tx.update(fref, {"invite": None, "expires": None, "patient": user})
            tx.set(uref, {"family": invite["family"], "role": "patient", "leave_nonce": None, "leave_expires": None},
                   merge=True)
            if family.get("caregiver"):
                tx.set(self.user(family["caregiver"]), {"leave_nonce": None, "leave_expires": None}, merge=True)
            return invite["family"]
        return run(self.db.transaction())

    def request_leave(self, user):
        nonce = secrets.token_hex(12)
        self.user(user).set({"leave_nonce": nonce, "leave_expires": int(time.time()) + LEAVE_SECONDS}, merge=True)
        return nonce

    def leave(self, user, nonce, family, role):
        @firestore.transactional
        def run(tx):
            data = self.user(user).get(transaction=tx).to_dict() or {}
            if (data.get("family"), data.get("role")) != (family, role) or data.get("leave_nonce") != nonce \
                    or (data.get("leave_expires") or 0) <= time.time():
                return False
            fref = self.family(family)
            members = fref.get(transaction=tx).to_dict() or {}
            if members.get("invite"):
                tx.delete(self.col("invites").document(members["invite"]))
            cleared = {"leave_nonce": None, "leave_expires": None}
            leaving = [members.get("caregiver"), members.get("patient")] if role == "caregiver" else [user]
            for member in filter(None, (members.get("caregiver"), members.get("patient"))):
                gone = {"family": None, "role": None} if member in leaving else {}
                tx.set(self.user(member), {**cleared, **gone}, merge=True)
            gone = {"caregiver": None, "patient": None} if role == "caregiver" else {"patient": None}
            tx.update(fref, {"invite": None, "expires": None, **gone})
            return True
        return run(self.db.transaction())

    # Language

    def language(self, user):
        return (self.user(user).get().to_dict() or {}).get("language")

    def set_language(self, user, language):
        self.user(user).set({"language": language}, merge=True)

    # Per-family state

    def get(self, family, key):
        return ((self.family(family).get().to_dict() or {}).get("state") or {}).get(key)

    def update(self, family, values=None, delete=()):
        changes = {f"state.{key}": firestore.DELETE_FIELD for key in delete}
        changes.update({f"state.{key}": value for key, value in (values or {}).items()})
        if not changes:
            return
        try:
            self.family(family).update(changes)
        except NotFound:
            self.family(family).set({"state": values or {}}, merge=True)

    # Photos

    def photo_docs(self, family, schedule_id=None):
        query = self.family(family).collection("photos")
        if schedule_id is not None:
            query = query.where(filter=FieldFilter("schedule_id", "==", schedule_id))
        return list(query.stream())

    def put_photo(self, family, schedule_id, drug_id, image, source="caregiver"):
        path = f"families/{family}/{schedule_id}/{drug_id}.jpg"
        self.bucket.blob(path).upload_from_string(image, content_type="image/jpeg")
        self.family(family).collection("photos").document(f"{schedule_id}__{drug_id}").set({
            "schedule_id": schedule_id, "drug_id": drug_id, "path": path, "source": source,
            "sha256": hashlib.sha256(image).hexdigest()})

    def get_photo(self, family, schedule_id, drug_id):
        doc = self.family(family).collection("photos").document(f"{schedule_id}__{drug_id}").get()
        if not doc.exists:
            return None
        try:
            return self.bucket.blob(doc.get("path")).download_as_bytes()
        except NotFound:
            return None

    def photos(self, family, schedule_id):
        return {d.get("drug_id"): {"sha256": d.get("sha256"), "source": d.get("source")}
                for d in self.photo_docs(family, schedule_id)}

    def _drop(self, doc):
        try:
            self.bucket.blob(doc.get("path")).delete()
        except NotFound:
            pass
        doc.reference.delete()

    def delete_photos(self, family, schedule_id, drug_ids=None):
        for doc in self.photo_docs(family, schedule_id):
            if drug_ids is None or doc.get("drug_id") in drug_ids:
                self._drop(doc)

    def keep_photos(self, family, schedule_ids):
        for doc in self.photo_docs(family):
            if doc.get("schedule_id") not in schedule_ids:
                self._drop(doc)

    def copy_photos(self, family, source_id, target_id):
        for doc in self.photo_docs(family, source_id):
            image = self.get_photo(family, source_id, doc.get("drug_id"))
            if image is not None:
                self.put_photo(family, target_id, doc.get("drug_id"), image, source=doc.get("source"))

    # Doses

    def doses_col(self, family):
        return self.family(family).collection("doses")

    @staticmethod
    def _dose(doc):
        data = doc.to_dict()
        return {"id": doc.id, **{field: data.get(field) for field in DOSE_FIELDS if field != "id"}}

    def dose(self, family, dose_id):
        doc = self.doses_col(family).document(dose_id).get()
        return self._dose(doc) if doc.exists else None

    @staticmethod
    def _new_dose(slot, due):
        return {"slot": slot, "due": due, "reminded": False, "confirmed": False, "alerted": False,
                "cancelled": False, "confirmed_at": None}

    def add_dose(self, family, dose_id, slot, due):
        try:
            self.doses_col(family).document(dose_id).create(self._new_dose(slot, due))
            return True
        except AlreadyExists:
            return False

    def revive_dose(self, family, dose_id, slot, due):
        ref = self.doses_col(family).document(dose_id)

        @firestore.transactional
        def run(tx):
            doc = ref.get(transaction=tx)
            if not doc.exists:
                tx.set(ref, self._new_dose(slot, due))
                return
            data = doc.to_dict()
            if data["cancelled"] and not (data["reminded"] or data["confirmed"] or data["alerted"]):
                tx.update(ref, {"due": due, "cancelled": False})
        run(self.db.transaction())

    def doses(self, family, **equal):
        unknown = set(equal) - set(DOSE_FIELDS)
        if unknown:
            raise ValueError(f"unknown dose fields {unknown}")
        query = self.doses_col(family)
        for field, value in equal.items():
            query = query.where(filter=FieldFilter(field, "==", value))
        return sorted((self._dose(doc) for doc in query.stream()), key=lambda dose: dose["due"])

    def update_dose(self, family, dose_id, fields, require=None):
        ref = self.doses_col(family).document(dose_id)

        @firestore.transactional
        def run(tx):
            doc = ref.get(transaction=tx)
            if not doc.exists:
                return False
            data = doc.to_dict()
            if any(data.get(field) != value for field, value in (require or {}).items()):
                return False
            tx.update(ref, dict(fields))
            return True
        return run(self.db.transaction())

    def cancel_open_doses(self, family):
        query = (self.doses_col(family).where(filter=FieldFilter("confirmed", "==", False))
                 .where(filter=FieldFilter("alerted", "==", False)))
        batch = self.db.batch()
        for count, doc in enumerate(query.stream(), 1):
            batch.update(doc.reference, {"cancelled": True})
            if count % 400 == 0:
                batch.commit()
                batch = self.db.batch()
        batch.commit()

    # Receipts and cache

    def receipt_seen(self, family, message_id):
        return self.family(family).collection("receipts").document(message_id).get().exists

    def add_receipt(self, family, message_id):
        expire_at = datetime.now(timezone.utc) + timedelta(days=RECEIPT_DAYS)
        self.family(family).collection("receipts").document(message_id).set({"expire_at": expire_at})

    def cache_get(self, key):
        try:
            return self.bucket.blob(f"cache/{key}").download_as_bytes()
        except NotFound:
            return None

    def cache_put(self, key, value):
        self.bucket.blob(f"cache/{key}").upload_from_string(value)
