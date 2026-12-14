"""Build data/deadlines.json and the subscription feeds.

    python3 -m collectors.build                 # fetch, normalize, write
    python3 -m collectors.build --offline       # rebuild from data/cache only
    python3 -m collectors.build --pages 3 --grants 6   # a smaller slice

A source that fails is recorded as failed in the output rather than dropped
quietly: the page prints which sources answered and when.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from . import devpost, grants, icsgen
from . import normalize as nz

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


def build(pages: int = 10, grant_limit: int = 16, grant_scan: int = 160,
          offline: bool = False) -> dict:
    now = datetime.now(timezone.utc)
    sources: list[dict] = []
    items: list[dict] = []

    for name, label, url, fn in (
        ("devpost", "Devpost", "https://devpost.com/hackathons",
         lambda: devpost.collect(pages=pages, offline=offline)),
        ("grantsgov", "Grants.gov", "https://www.grants.gov/search-results",
         lambda: grants.collect(limit=grant_limit, scan=grant_scan, offline=offline)),
    ):
        try:
            got, meta = fn()
            items.extend(got)
            sources.append({"id": name, "name": label, "url": url, "status": "ok",
                            "items": len(got), "stats": meta,
                            "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
        except Exception as err:  # one dead source must not take the radar down
            sources.append({"id": name, "name": label, "url": url, "status": "failed",
                            "items": 0, "error": f"{type(err).__name__}: {err}",
                            "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})

    items, dropped = nz.dedupe(items)
    items = nz.sort_items(items)

    counts = {"total": len(items)}
    for kind in ("hackathon", "scholarship", "grant"):
        counts[kind] = sum(1 for i in items if i["kind"] == kind)
    counts["instant_precision"] = sum(1 for i in items if i["precision"] == "instant")
    counts["day_precision"] = sum(1 for i in items if i["precision"] == "day")
    counts["closing_within_7_days"] = sum(
        1 for i in items if 0 <= nz.dday(datetime.fromisoformat(i["deadline"]), now)["days"] <= 7)

    payload = {
        "schema": nz.SCHEMA_VERSION,
        "generated_at": now.isoformat(timespec="seconds"),
        "timezone": "Asia/Seoul",
        "sources": sources,
        "counts": counts,
        "dropped_duplicates": dropped,
        "items": items,
    }
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / "deadlines.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                                         encoding="utf-8")
    feeds = icsgen.write_feeds(items, DATA / "feeds", now)
    payload["feeds"] = feeds
    return payload


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", type=int, default=10, help="Devpost listing pages (9 each)")
    ap.add_argument("--grants", type=int, default=16, help="Grants.gov items to keep")
    ap.add_argument("--grant-scan", type=int, default=160, help="Grants.gov rows to inspect")
    ap.add_argument("--offline", action="store_true", help="rebuild from data/cache only")
    args = ap.parse_args()
    out = build(pages=args.pages, grant_limit=args.grants, grant_scan=args.grant_scan,
                offline=args.offline)
    print(json.dumps({"counts": out["counts"], "sources": [(s["id"], s["status"], s["items"]) for s in out["sources"]],
                      "feeds": out.get("feeds")}, indent=1))


if __name__ == "__main__":
    main()
