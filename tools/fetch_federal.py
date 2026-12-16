#!/usr/bin/env python3
"""Fetch the two federal, non-portal sources: FEMA OpenFEMA and FFIEC HMDA.

Mirrors the fetch_census.py / fetch_gtfs.py pattern (own module, imported
from fetch.py's generic `fetch_static` dispatch via a `*_fetch: True` flag
in sources.py — the same mechanism as `area_schools_fetch`) rather than
squeezing paginated-API and multi-file-download logic into fetch.py itself.

tornado-assistance: OpenFEMA v2 IndividualsAndHouseholdsProgramValidRegistrations,
  paged with OData $filter/$top/$skip (the API has no bulk-download file).
mortgage-lending: FFIEC HMDA LAR CSV export, one GET per filing year.
"""

import hashlib
import json
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STAGING = ROOT / "staging"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch_tornado_assistance(coll_id: str, src: dict) -> dict:
    """Page the OpenFEMA v2 IHP registrations API for DR-4877.

    One combined OData filter pulls both St. Louis city (fips 29510) and
    St. Louis County (fips 29189) rows in the same paged query — see the
    long comment above this collection's entry in sources.py for why both
    counties and why no checksummed `source` asset. $top above 1000 is not
    honored (verified 2026-12-13: a $top=10000 request still returns
    exactly 10000 rows), so this pages at 1000 with $skip, ordered by `id`
    for a stable cursor.
    """
    from sources import FEMA_DISASTER_NUMBER, FEMA_FIPS, OPENFEMA_IHP_BASE

    data_dir = STAGING / coll_id / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    fips_clause = " or ".join(f"fips eq '{f}'" for f in FEMA_FIPS)
    filt = f"disasterNumber eq {FEMA_DISASTER_NUMBER} and ({fips_clause})"
    top = 1000
    skip = 0
    rows = []
    print(f"→ {coll_id}: paging OpenFEMA ({filt})")
    while True:
        qs = urllib.parse.urlencode({
            "$filter": filt, "$top": top, "$skip": skip, "$orderby": "id",
        })
        url = f"{OPENFEMA_IHP_BASE}?{qs}"
        data = None
        for attempt in range(4):
            try:
                with urllib.request.urlopen(url, timeout=120) as r:
                    data = json.load(r)
                break
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
                print(f"    retry {attempt} ({e})")
                time.sleep(2 * (attempt + 1))
        if data is None:
            return {"status": "failed",
                    "error": f"OpenFEMA request failed after retries at skip={skip}"}
        recs = data.get("IndividualsAndHouseholdsProgramValidRegistrations", [])
        rows += recs
        if len(recs) < top:
            break
        skip += top

    out = data_dir / "tornado-assistance.jsonl"
    with open(out, "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    return {"status": "ok", "rows": len(rows), "file": out.name,
            "sha256": sha256(out), "bytes": out.stat().st_size}


def fetch_hmda(coll_id: str, src: dict) -> dict:
    """Download one FFIEC HMDA LAR CSV per filing year.

    The data-browser CSV endpoint 301-redirects (NOTES-data-findings.md);
    urllib.request.urlopen follows redirects by default (the `curl -L`
    trap is a curl-specific gotcha), so a plain GET here is fine as long as
    nothing strips the redirect handling.
    """
    data_dir = STAGING / coll_id / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    digests = []
    for url in src["urls"]:
        years = urllib.parse.parse_qs(urllib.parse.urlparse(url).query).get("years", ["?"])[0]
        fname = f"hmda_{years}.csv"
        dest = data_dir / fname
        print(f"→ {coll_id}: downloading {url}")
        try:
            with urllib.request.urlopen(url, timeout=180) as r:
                with open(dest, "wb") as f:
                    shutil.copyfileobj(r, f)
        except Exception as e:  # noqa: BLE001
            return {"status": "failed", "error": f"{fname}: {e}"}
        digests.append({"file": fname, "sha256": sha256(dest),
                        "bytes": dest.stat().st_size})
    return {"status": "ok", "files": [d["file"] for d in digests],
            "digests": digests}
