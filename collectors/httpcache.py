"""A small caching HTTP client.

Every response is written to ``data/cache/`` keyed by the request, so a rebuild
after a network failure reuses what was already fetched, and the test suite can
run the collectors against the same bytes the site was built from. Nothing here
invents data: a cache miss with no network is an error, not a guess.

``requests`` rather than urllib on purpose: Devpost sits behind a CDN that
rejects urllib's TLS fingerprint with a 403 while accepting the same request
from requests, and a collector that quietly degrades to "date-only" for every
hackathon would be a worse radar than one honest request.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "data" / "cache"
UA = "DeadlineRadar/1.0 (student hackathon project; https://github.com/jin010511/deadline-radar)"

# Politeness: one request at a time, with a fixed gap between them.
_last = [0.0]
GAP = float(os.environ.get("DR_HTTP_GAP", "0.35"))


class FetchError(RuntimeError):
    pass


def _key(method: str, url: str, body: bytes | None) -> str:
    h = hashlib.sha256()
    h.update(method.encode())
    h.update(b"\0")
    h.update(url.encode())
    if body:
        h.update(b"\0")
        h.update(body)
    return h.hexdigest()[:24]


def _paths(key: str) -> tuple[Path, Path]:
    return CACHE / f"{key}.body", CACHE / f"{key}.json"


def fetch(url: str, *, json_body: dict | None = None, timeout: int = 30,
          retries: int = 3, max_age: float | None = None, offline: bool = False) -> str:
    """Return the response body as text, from cache when it is fresh enough."""
    CACHE.mkdir(parents=True, exist_ok=True)
    method = "POST" if json_body is not None else "GET"
    body = json.dumps(json_body).encode() if json_body is not None else None
    key = _key(method, url, body)
    body_path, meta_path = _paths(key)

    if body_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
        age = time.time() - meta.get("fetched_at", 0)
        if offline or (max_age is not None and age <= max_age):
            meta["cache_hits"] = meta.get("cache_hits", 0) + 1
            meta_path.write_text(json.dumps(meta, indent=1), encoding="utf-8")
            return body_path.read_text(encoding="utf-8")
        if offline:
            return body_path.read_text(encoding="utf-8")

    if offline:
        raise FetchError(f"offline and not cached: {url}")

    last_err: Exception | None = None
    session = requests.Session()
    # Only a User-Agent. Devpost's CDN refuses requests that carry a hand-written
    # Accept header (403), and the default requests headers are accepted.
    session.headers.update({"User-Agent": UA})
    for attempt in range(retries):
        wait = GAP - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        try:
            resp = session.request(method, url, json=json_body, timeout=timeout)
        except requests.RequestException as err:
            last_err = err
            time.sleep(1.5 * (attempt + 1))
            continue
        finally:
            _last[0] = time.time()

        if 200 <= resp.status_code < 300:
            text = resp.text
            body_path.write_text(text, encoding="utf-8")
            meta_path.write_text(json.dumps({
                "url": url, "method": method, "status": resp.status_code,
                "fetched_at": time.time(), "bytes": len(text.encode()),
            }, indent=1), encoding="utf-8")
            return text
        last_err = FetchError(f"HTTP {resp.status_code} for {url}")
        if resp.status_code in (403, 404, 410):
            break  # retrying the same refusal is just noise
        time.sleep(1.5 * (attempt + 1))

    raise FetchError(f"{url}: {last_err}")


def fetch_json(url: str, *, json_body: dict | None = None, **kw) -> dict:
    return json.loads(fetch(url, json_body=json_body, **kw))
