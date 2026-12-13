"""Official TFDA reference photos for medicines matched in the TFDA lookup.

`tfda.verify()` copies a matched product's photo links into `drug.appearance.image_urls`.
This module downloads one of them, resizes it, and keeps it in the store's shared cache by permit
number, so the caregiver only has to photograph pills that TFDA has no photo for.
"""

import logging
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

import httpx

from f1_prepare.images import thumbnail

ALLOWED_HOST = "mcp.fda.gov.tw"
MAX_BYTES = 5 * 1024 * 1024
TIMEOUT = 15
# TFDA's image server answers 403 to the default python-httpx User-Agent, so name the client.
HEADERS = {"User-Agent": "LINE-Yao/1.0 (medication reminder bot)"}
log = logging.getLogger(__name__)


def allowed(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme == "https" and parts.hostname == ALLOWED_HOST and not parts.username and not parts.password


def fetch(url: str) -> bytes:
    if not allowed(url):
        raise ValueError("not a TFDA photo link")
    data = bytearray()
    with httpx.stream("GET", url, headers=HEADERS, timeout=TIMEOUT, follow_redirects=False) as response:
        response.raise_for_status()
        if not response.headers.get("content-type", "").startswith("image/"):
            raise ValueError("TFDA link did not return an image")
        for chunk in response.iter_bytes():
            data.extend(chunk)
            if len(data) > MAX_BYTES:
                raise ValueError("TFDA photo is too large")
    return bytes(data)


def reference_photo(drug, store) -> bytes | None:
    """Resized TFDA photo for a verified drug, from the cache when possible; None if there is none."""
    if not drug.verified or not drug.tfda_permit:
        return None
    key = f"tfda/{drug.tfda_permit}"
    if cached := store.cache_get(key):
        return cached
    for url in drug.appearance.image_urls[:2]:
        try:
            image = thumbnail(fetch(url))
        except (httpx.HTTPError, ValueError) as error:
            log.warning("TFDA photo unavailable (%s)", type(error).__name__)
            continue
        store.cache_put(key, image)
        return image
    return None


def attach(store, family: str, schedule_id: str, drugs) -> set[str]:
    """Save TFDA photos for drugs that have no photo yet. Returns the drug ids that got one."""
    saved = store.photos(family, schedule_id)
    wanted = [drug for drug in drugs if drug.drug_id not in saved and drug.verified]
    if not wanted:
        return set()
    with ThreadPoolExecutor(max_workers=4) as pool:
        images = list(pool.map(lambda drug: reference_photo(drug, store), wanted))
    attached = set()
    for drug, image in zip(wanted, images):
        if image:
            store.put_photo(family, schedule_id, drug.drug_id, image, source="tfda")
            attached.add(drug.drug_id)
    return attached
