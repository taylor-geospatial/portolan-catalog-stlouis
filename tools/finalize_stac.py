#!/usr/bin/env python3
"""Finalize STAC metadata to Portolan spec v0.3.0.

Runs after `portolan add`. Patches what the CLI doesn't yet emit:
- property-sales: hand-authored tabular collection (the CLI can't track
  geometry-less parquet yet)
- titles/descriptions from .portolan/metadata.yaml
- portolan + file extension pins; parquet media type
- providers (producer = city department, host last), license "other",
  rel license + via links to the portal dataset page, mirror `updated`
- pmtiles links get pmtiles:layers; style assets get titles, and the
  default style gets roles ["style", "default"] (spec PR #97)
- file:size + file:checksum (sha2-256 multihash) on every asset
- temporal extents; strips self links

Idempotent: safe to re-run after any add/readme cycle.
"""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from sources import SOURCES, GROUPS, GROUP_TITLES, GROUP_OF, coll_rel, linkify
from make_joined_pmtiles import JOINS

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "catalog"
SYNC = (ROOT / "staging" / "synced.txt").read_text().strip()


def coll_synced(coll_id: str, coll: dict) -> str:
    """When this collection was last pulled from its source (PORTO-CORE-057).

    `staging/synced.txt` records when the last *fetch run* happened, not
    when each collection was pulled, so using it for every collection
    backdates nothing but forward-dates everything: a run that re-extracts
    8 of 67 collections would claim all 67 were synced today.

    `tools/fetch.py` stamps each collection's own fetch time into
    `staging/<id>/dataset-info.json`, so prefer that. With neither that
    file nor an `updated` already in the collection, fall back to the run
    time — that only happens for a collection being created.
    """
    info = ROOT / "staging" / coll_id / "dataset-info.json"
    if info.exists():
        d = json.loads(info.read_text())
        # A failed fetch still writes dataset-info with the run's time.
        # Nothing was synced, so that time is not this collection's; the
        # data on disk is whatever the last good run produced.
        if d.get("fetch", {}).get("status") == "ok" and d.get("synced"):
            return d["synced"]
    return coll.get("updated") or SYNC


def newest_updated(*paths) -> str:
    """The newest `updated` among the given catalog/collection files."""
    stamps = []
    for p in paths:
        for f in p:
            try:
                u = json.loads(f.read_text()).get("updated")
            except (OSError, ValueError):
                continue
            if u:
                stamps.append(u)
    return max(stamps) if stamps else SYNC

PORTOLAN_SCHEMA = "https://schemas.portolan-sdi.org/portolan/v0.3.0/schema.json"
FILE_EXT = "https://stac-extensions.github.io/file/v2.1.0/schema.json"
TABLE_EXT = "https://stac-extensions.github.io/table/v1.2.0/schema.json"
WML_EXT = "https://stac-extensions.github.io/web-map-links/v1.3.0/schema.json"
PARQUET_TYPE = "application/vnd.apache.parquet"

HOST = {
    "name": "TGE Labs",
    "roles": ["host"],
    "url": "https://github.com/taylor-geospatial/portolan-catalog-stlouis",
}

THEMES_EXT = "https://stac-extensions.github.io/themes/v1.0.0/schema.json"
TOPIC_SCHEME = "https://www.stlouis-mo.gov/data/topics/"
# The portal's own main-topic assignments (scraped from the 12 topic pages)
MAIN_TOPICS = json.loads((Path(__file__).parent.parent / "docs" / "portal-main-topics.json").read_text())
# The portal's own per-dataset tags
PORTAL_TAGS = json.loads((Path(__file__).parent.parent / "docs" / "portal-topics-tags.json").read_text())


def slugify(s: str) -> str:
    return "".join(c if c.isalnum() else "-" for c in s.lower()).strip("-").replace("--", "-")

DESCRIPTIONS = json.loads((ROOT / "docs" / "portal-descriptions.json").read_text())
DESCRIPTIONS.update(json.loads(
    (ROOT / "docs" / "overture-descriptions.json").read_text()))
DESCRIPTIONS.update(json.loads(
    (ROOT / "docs" / "census-descriptions.json").read_text()))
DESCRIPTIONS.update(json.loads(
    (ROOT / "docs" / "transit-descriptions.json").read_text()))
_cn = ROOT / "docs" / "column-notes.json"
COLUMN_NOTES = json.loads(_cn.read_text()) if _cn.exists() else {}
# Harvested from the city services' own field aliases and coded-value
# domains (tools/harvest_field_notes.py); used only where the researched
# notes above have no entry.
_acn = ROOT / "docs" / "column-notes-arcgis.json"
ARCGIS_NOTES = json.loads(_acn.read_text()) if _acn.exists() else {}

# The Overture themes share most of their schema, so their glosses live in
# their own file with three scopes — _shared, _base_theme, per-collection —
# merged by overture_notes() below rather than repeated ten times.
_ocn = ROOT / "docs" / "overture-column-notes.json"
OVERTURE_COLUMN_NOTES = json.loads(_ocn.read_text()) if _ocn.exists() else {}


def overture_notes(coll_id: str, theme: str) -> dict:
    """Column glosses for one Overture collection, most specific winning."""
    notes = dict(OVERTURE_COLUMN_NOTES.get("_shared", {}))
    if theme == "base":
        notes.update(OVERTURE_COLUMN_NOTES.get("_base_theme", {}))
    notes.update(OVERTURE_COLUMN_NOTES.get(coll_id, {}))
    return notes

# The city's own files, with the size and checksum of the bytes it served at
# sync time (tools/fetch_source_meta.py). Absent on a fresh clone that has not
# run that script yet, in which case collections simply get no source assets.
_sc = ROOT / "sources" / "source_checksums.json"
SOURCE_CHECKSUMS = json.loads(_sc.read_text())["collections"] if _sc.exists() else {}

# Arrow → table-extension-ish type names already handled by CLI; for the
# hand-authored tabular collection we map duckdb types.
DUCK_TO_TABLE = {
    "BIGINT": "int64", "INTEGER": "int32", "SMALLINT": "int16",
    "DOUBLE": "double", "FLOAT": "float", "VARCHAR": "string",
    "BOOLEAN": "boolean", "DATE": "date", "TIMESTAMP": "timestamp",
}


def multihash(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return "1220" + h.hexdigest()


# Glosses for columns the joins compute; everything else reuses the note of
# the column it carries over (docs/column-notes.json, own or joined collection).
DERIVED_NOTES = {
    "PERMIT_YEAR": "Year parsed from the permit's ISSUEDATE.",
    "SALE_YEAR": "Year parsed from SaleDate.",
    "PricePerSqFt": ("SalePrice divided by the joined parcel's LANDAREA, "
                     "rounded to two decimals."),
    "SaleTypeDescr": ("Sale type name joined from the source MDB's "
                      "CdSaleType lookup table."),
    "n_permits": "Count of this table's rows joined to the neighborhood.",
    "n_registrations": "Count of tornado-assistance registrations whose censusGeoid matches this block group.",
    "total_ihp_amount": "Sum of ihpAmount over the matched registrations, in dollars.",
    "n_destroyed": "Count of matched registrations with destroyed = true.",
    "pct_uninsured_owners": "Of matched registrations with ownRent = 'O' (owner), the percentage reporting no homeowners insurance.",
    "n_originations": "Count of mortgage-lending rows with action_taken = 1 (loan originated) for this tract and year.",
    "n_denials": "Count of mortgage-lending rows with action_taken = 3 (application denied) for this tract and year.",
    "denial_rate_pct": "n_denials divided by (n_originations + n_denials), as a percentage.",
    "median_loan_amount": "Median loan_amount among originated loans (action_taken = 1) for this tract and year, in dollars.",
    "year": "HMDA activity_year this row aggregates (one row per tract per year, 2022-2025).",
    "NHD_NAME": "Neighborhood name from the neighborhoods collection.",
    "name": "Precinct name from the election-precincts collection.",
    "Pres_Harris": "Sum of Total_Votes over choices naming HARRIS.",
    "Pres_Trump": "Sum of Total_Votes over choices naming TRUMP.",
    "Pres_Dem_TwoPartyShare": ("Pres_Harris divided by Pres_Harris plus "
                               "Pres_Trump."),
    "bbox": ("Per-row bounding box of the geometry (the GeoParquet "
             "covering column)."),
}

# Structural GeoParquet columns, same meaning in every collection.
GEO_COLUMN_NOTES = {
    "geometry": "Feature geometry (WGS84, WKB encoding).",
    "bbox": DERIVED_NOTES["bbox"],
    "geometry_bbox": DERIVED_NOTES["bbox"],
}


def joined_columns(coll_id: str, joined: Path, right: str) -> list:
    """table:columns for a joined parquet, glossed from existing notes."""
    cols = duck(f"SELECT column_name n, column_type t "
                f"FROM (DESCRIBE SELECT * FROM '{joined}')")
    out = []
    for c in cols:
        col = {"name": c["n"], "type": DUCK_TO_TABLE.get(c["t"], c["t"].lower())}
        if c["n"] == "geometry":
            col["description"] = (f"Geometry of the joined {right} feature "
                                  "(WGS84).")
        else:
            note = (COLUMN_NOTES.get(coll_id, {}).get(c["n"])
                    or COLUMN_NOTES.get(right, {}).get(c["n"])
                    or DERIVED_NOTES.get(c["n"]))
            if note:
                col["description"] = linkify(note)
        out.append(col)
    return out


def set_portolan_ext(ext: set) -> set:
    """One Portolan schema URI per object: drop stale versions, pin v0.3.0."""
    return {e for e in ext
            if "schemas.portolan-sdi.org/portolan/" not in e} | {PORTOLAN_SCHEMA}


def duck(sql: str):
    r = subprocess.run(["duckdb", "-json", "-c", sql], capture_output=True, text=True)
    return json.loads(r.stdout or "[]")


def stamp_asset(coll_dir: Path, href: str, asset: dict) -> None:
    p = (coll_dir / href).resolve()
    if p.exists():
        asset["file:size"] = p.stat().st_size
        asset["file:checksum"] = multihash(p)


def portal_link_title(url: str) -> str:
    """Name the page honestly — a third of these are not dataset.cfm pages."""
    if "dataset.cfm" in url:
        return "Dataset page on the City of St. Louis open data portal"
    if "maps.arcgis.com" in url:
        return "Dataset page in the city's ArcGIS Online organization"
    return "Source ArcGIS service — this layer has no portal dataset page"


def source_assets(coll_id: str) -> dict:
    """The city's own files as `source`-role assets, pointing upstream.

    `source` and not `data`: core.md scopes `data` to the cloud-native
    primary, and a client filtering on it should land on the GeoParquet, not
    on a zipped Shapefile. The role also tells rashid these bytes live on a
    server this catalog does not control, so the cloud-native format and
    range-request checks do not apply to them.
    """
    out = {}
    for e in SOURCE_CHECKSUMS.get(coll_id, []):
        a = {
            "href": e["url"],
            "type": e["type"],
            "title": e["title"],
            "roles": ["source"],
            "file:size": e["size"],
            "file:checksum": e["checksum"],
        }
        note = e.get("description")
        origin = ("The file this collection was built from."
                  if e.get("primary") else
                  "The city's own alternate distribution of this layer.")
        # Not everything the city publishes sits on a city domain — the crime
        # files are SLMPD's own, on slmpd.org.
        host = e["url"].split("/")[2]
        a["description"] = (
            f"{note + ' ' if note else ''}{origin} Served upstream by "
            f"{host}, not by this mirror; size and checksum are of the bytes "
            f"it served at the sync time in `updated`.")
        out[e["key"]] = a
    return out


def ensure_link(links: list, rel: str, href: str, type_: str, title: str | None = None, **extra) -> None:
    for l in links:
        if l["rel"] == rel and l["href"] == href:
            l.update({"type": type_, **extra})
            if title:
                l["title"] = title
            return
    l = {"rel": rel, "href": href, "type": type_, **extra}
    if title:
        l["title"] = title
    links.append(l)


def _is_tabular(cid: str) -> bool:
    pq = CATALOG / coll_rel(cid) / f"{cid}.parquet"
    if not pq.exists():
        return False
    import pyarrow.parquet as _pq
    names = _pq.read_schema(pq).names
    return "geometry" not in names and "geom" not in names


TABULAR = [c for c in SOURCES if _is_tabular(c)]


def build_tabular(cid: str) -> None:
    coll_dir = CATALOG / coll_rel(cid)
    pq = coll_dir / f"{cid}.parquet"
    cols = duck(f"SELECT column_name n, column_type t FROM (DESCRIBE SELECT * FROM '{pq}')")
    dates = None
    if cid == "property-sales":
        dates = duck(f"SELECT min(strptime(SaleDate, '%m/%d/%y %H:%M:%S'))::VARCHAR a, "
                     f"max(strptime(SaleDate, '%m/%d/%y %H:%M:%S'))::VARCHAR b FROM '{pq}' "
                     f"WHERE SaleDate IS NOT NULL")
    elif cid == "election-results-nov-2024":
        dates = [{"a": "2024-11-05 00:00:00", "b": "2024-11-05 00:00:00"}]
    elif cid == "property-taxes":
        # BillYear is 0 where the source leaves it unset — exclude those rows
        dates = duck(f"SELECT min(BillYear)::VARCHAR || '-01-01 00:00:00' a, "
                     f"max(BillYear)::VARCHAR || '-12-31 23:59:59' b "
                     f"FROM '{pq}' WHERE BillYear > 0")
    elif cid in ("demolition-permits", "building-inspections",
                 "housing-conservation-inspections"):
        # Live stlcitypermits.com snapshot: CurrentResultDate is the only
        # date column and it covers the span of this sync's pull, not a
        # fixed historical range (see AGENTS.md).
        dates = duck(f"SELECT min(CurrentResultDate)::VARCHAR || ' 00:00:00' a, "
                     f"max(CurrentResultDate)::VARCHAR || ' 00:00:00' b "
                     f"FROM '{pq}' WHERE CurrentResultDate IS NOT NULL")
    elif cid == "building-permits":
        # Scraped from the portal's own dashboard, whose default range is
        # 2021-2026 — there is no per-row date to derive this from.
        dates = [{"a": "2021-01-01 00:00:00", "b": "2026-12-31 23:59:59"}]
    elif cid == "tornado-assistance":
        # declarationDate is a constant (2025-06-09, the one DR-4877
        # declaration) — a point-in-time extent, same pattern as
        # election-results-nov-2024's single Election Day.
        dates = duck(f"SELECT min(declarationDate)::VARCHAR a, "
                     f"max(declarationDate)::VARCHAR b FROM '{pq}'")
    elif cid == "mortgage-lending":
        dates = [{"a": "2022-01-01 00:00:00", "b": "2025-12-31 23:59:59"}]
    n = duck(f"SELECT count(*) c FROM '{pq}'")[0]["c"]
    # The joined GeoParquet defines the collection's real footprint; fall
    # back to the city bbox when no join exists (rashid PTL-DAT-005).
    city_bbox = [-90.320522, 38.531907, -90.166409, 38.774362]
    joined = coll_dir / f"{cid}-joined.parquet"
    if joined.exists():
        bb = duck(
            "INSTALL spatial; LOAD spatial; "
            f"SELECT min(ST_XMin(geometry)) a, min(ST_YMin(geometry)) b, "
            f"max(ST_XMax(geometry)) c, max(ST_YMax(geometry)) d "
            f"FROM '{joined}' WHERE geometry IS NOT NULL")
        if bb and bb[0].get("a") is not None:
            city_bbox = [bb[0]["a"], bb[0]["b"], bb[0]["c"], bb[0]["d"]]
    coll = {
        "type": "Collection",
        "id": coll_rel(cid),
        "stac_version": "1.1.0",
        "stac_extensions": [TABLE_EXT],
        "description": "placeholder",  # filled by common pass below
        "license": "other",
        "extent": {
            "spatial": {"bbox": [city_bbox]},
            "temporal": {"interval": [[None, None]]},
        },
        "table:row_count": n,
        "table:columns": [
            {"name": c["n"], "type": DUCK_TO_TABLE.get(c["t"], c["t"].lower()),
             **({"description": linkify(COLUMN_NOTES[cid][c["n"]])}
                if COLUMN_NOTES.get(cid, {}).get(c["n"]) else {})}
            for c in cols
        ],
        "links": [
            {"rel": "root", "href": "../../catalog.json", "type": "application/json"},
            {"rel": "parent", "href": "../catalog.json", "type": "application/json"},
            {"rel": "describedby", "href": "./README.md", "type": "text/markdown"},
            {"rel": "agents", "href": "./AGENTS.md", "type": "text/markdown"},
        ],
        "assets": {
            cid: {
                "href": f"./{cid}.parquet",
                "type": PARQUET_TYPE,
                "roles": ["data"],
                "title": f"{SOURCES[cid]['title']} (Parquet)",
            }
        },
    }
    if dates and dates[0].get("a"):
        # SaleDate strings parse with 2-digit years; clamp obvious overflow
        a, b = dates[0]["a"], dates[0]["b"]
        coll["extent"]["temporal"]["interval"] = [
            [a.replace(" ", "T") + "Z", b.replace(" ", "T") + "Z"]]
    coll_dir.joinpath("collection.json").write_text(json.dumps(coll, indent=2) + "\n")
    print(f"✓ {cid} collection.json authored (tabular)")


OVERTURE_ATTRIBUTION = "https://docs.overturemaps.org/attribution/"
OVERTURE_SCHEMA_REF = "https://docs.overturemaps.org/schema/reference"


def schema_ref(theme: str, feature_type: str) -> str:
    """Overture's per-feature-type schema reference page.

    Every (theme, type) pair in OVERTURE_SOURCES resolves under this pattern —
    checked against the docs sitemap, including the base theme, whose types
    live at base/<type>/ rather than under a theme of their own.
    """
    return f"{OVERTURE_SCHEMA_REF}/{theme}/{feature_type}/"
def finalize_collection(coll_id: str) -> None:
    coll_dir = CATALOG / coll_rel(coll_id)
    f = coll_dir / "collection.json"
    coll = json.loads(f.read_text())
    src = SOURCES[coll_id]
    if src["type"] == "overture":
        finalize_overture(coll_id, coll_dir, f, coll, src)
        return
    if src["type"] == "census":
        finalize_census(coll_id, coll_dir, f, coll, src)
        return
    if src["type"] == "gtfs":
        finalize_gtfs(coll_id, coll_dir, f, coll, src)
        return
    meta_desc = linkify(DESCRIPTIONS.get(coll_id, {}).get("description") or "")

    coll["id"] = coll_rel(coll_id)
    coll["title"] = src["title"]
    if meta_desc:
        coll["description"] = meta_desc
    elif coll.get("description", "").startswith("Collection:"):
        coll["description"] = src["title"]

    ext = set_portolan_ext(set(coll.get("stac_extensions", [])))
    ext.update({FILE_EXT, TABLE_EXT})
    ext.add(THEMES_EXT)
    has_pmtiles = (coll_dir / f"{coll_id}.pmtiles").exists()
    if has_pmtiles:
        ext.add(WML_EXT)
    coll["stac_extensions"] = sorted(ext)

    coll["license"] = "other"
    coll["updated"] = coll_synced(coll_id, coll)

    # Portal main topics as STAC themes; portal tags as keywords (verbatim —
    # the browser's topic browse and tag cloud read these).
    topics = MAIN_TOPICS.get(coll_id, [])
    themes = []
    if topics:
        themes.append({
            "scheme": TOPIC_SCHEME,
            "concepts": [{"id": slugify(t), "title": t} for t in sorted(topics)],
        })
    # Department preserved as a second scheme now that the hierarchy is
    # topic-based — plus a keyword, so the tag filter answers
    # "everything from the Assessor's Office". msd-cso-areas is not a city
    # department (external: True — see sources.py), so it gets a producer
    # scheme instead of the city departments one.
    dept = src["department"]
    if src.get("external"):
        themes.append({
            "scheme": src["producer_url"],
            "concepts": [{"id": slugify(src["producer"]), "title": src["producer"]}],
        })
    else:
        themes.append({
            "scheme": "https://www.stlouis-mo.gov/government/departments/",
            "concepts": [{"id": slugify(dept), "title": dept}],
        })
    coll["themes"] = themes
    tags = list(PORTAL_TAGS.get(coll_id, {}).get("tags", []))
    if dept not in tags:
        tags.append(dept)
    coll["keywords"] = tags

    # Researched column meanings (docs/column-notes.json) → table:columns
    notes = COLUMN_NOTES.get(coll_id, {})
    harvested = ARCGIS_NOTES.get(coll_id, {})
    if coll.get("table:columns"):
        for col in coll["table:columns"]:
            if col["name"] in notes:
                col["description"] = linkify(notes[col["name"]])
            elif col["name"] in GEO_COLUMN_NOTES:
                col.setdefault("description", GEO_COLUMN_NOTES[col["name"]])
            elif col["name"] in harvested:
                col.setdefault("description", harvested[col["name"]])

    # Recompute the spatial extent from the parquet itself — the CLI's
    # tracked extent can go stale when files are rewritten out from under it.
    pq = coll_dir / f"{coll_id}.parquet"
    if pq.exists() and coll_id not in TABULAR:
        bb = duck(
            "INSTALL spatial; LOAD spatial; "
            f"SELECT min(ST_XMin(geometry)) a, min(ST_YMin(geometry)) b, "
            f"max(ST_XMax(geometry)) c, max(ST_YMax(geometry)) d "
            f"FROM '{pq}' WHERE geometry IS NOT NULL")
        if bb and bb[0].get("a") is not None:
            coll.setdefault("extent", {}).setdefault("spatial", {})["bbox"] = [
                [bb[0]["a"], bb[0]["b"], bb[0]["c"], bb[0]["d"]]]
    # Same reason as the extent above: the count the CLI tracked can outlive
    # the file. Wards said 10 long after the source moved off the Hosted
    # FeatureServer (10 of 14 wards) to the portal shapefile that has all 14.
    if pq.exists():
        rc = duck(f"SELECT count(*) AS n FROM '{pq}'")
        if rc:
            coll["table:row_count"] = rc[0]["n"]
            # Counts every row in the GeoParquet, including the ones kept
            # deliberately with null geometry (311 has ~18k requests the city
            # never geocoded), so it tracks the row count rather than the
            # number of non-null geometries.
            if "geoparquet:feature_count" in coll:
                coll["geoparquet:feature_count"] = rc[0]["n"]
    if src.get("external"):
        coll["providers"] = [
            {"name": src["producer"], "roles": ["producer", "licensor"],
             "url": src["producer_url"]},
            HOST,
        ]
    else:
        coll["providers"] = [
            {"name": f"City of St. Louis — {src['department']}",
             "roles": ["producer", "licensor"],
             "url": src["portal_page"]},
            HOST,
        ]

    # `via`/`license` are rebuilt from scratch rather than topped up: when a
    # collection switches source (wards moved off the Hosted FeatureServer,
    # which only carried 10 of 14 wards, to the portal shapefile), a
    # merely-additive ensure_link would leave the abandoned service linked
    # as the origin. Same reasoning covers `license`: `portolan add` seeds a
    # brand-new collection's license link from the catalog root's
    # placeholder metadata, and a merely-additive ensure_link would leave
    # that placeholder (https://www.stlouis-mo.gov/data/) sitting alongside
    # the real one once this pass adds it.
    links = [l for l in coll.get("links", [])
             if l["rel"] not in ("self", "via", "license")]
    ensure_link(links, "describedby", "./README.md", "text/markdown")
    ensure_link(links, "agents", "./AGENTS.md", "text/markdown")
    ensure_link(links, "license", src["portal_page"], "text/html",
                portal_link_title(src["portal_page"]))
    ensure_link(links, "via", src["portal_page"], "text/html",
                portal_link_title(src["portal_page"]))
    if src["type"] == "arcgis" and src["service"] != src["portal_page"]:
        ensure_link(links, "via", src["service"], "text/html",
                    "Source ArcGIS service")
    if coll_id == "area-schools":
        # Two distinct NCES products feed this merged collection; the
        # generic license/via links above cover the public side
        # (portal_page). Relabel those honestly — portal_link_title's
        # defaults assume a city dataset.cfm page or an ArcGIS service,
        # neither of which this is — and add an explicit via link for the
        # private side (PSS/IES), which the generic pass above never sees.
        from sources import AREA_SCHOOLS_PSS_PAGE
        for l in links:
            if l["href"] == src["portal_page"] and l["rel"] in ("license", "via"):
                l["title"] = ("NCES Public School Characteristics — "
                              "dataset landing page (ArcGIS Hub)")
        ensure_link(links, "via", AREA_SCHOOLS_PSS_PAGE, "text/html",
                    "NCES Private School Universe Survey (PSS) — "
                    "public-use data (IES Resource Library)")
    if src.get("dashboard_scrape"):
        # Not a downloadable file (see sources.py) — the dashboard page
        # itself is the real origin of this collection's data, and it is
        # not byte-stable enough to carry a `source` asset's checksum.
        ensure_link(links, "via", src["url"], "text/html",
                    "Building Permits By Neighborhood — the city's own "
                    "dashboard table this collection mirrors verbatim")
    if src.get("crime_scrape"):
        # The real origin is SLMPD's own index, not the portal page that
        # points at it; without this the published record names neither.
        ensure_link(links, "via", src["url"], "text/html",
                    "SLMPD crime statistics — the monthly NIBRS CSV index")
    if has_pmtiles and not any(l["rel"] == "pmtiles" for l in links):
        links.append({"rel": "pmtiles", "href": f"./{coll_id}.pmtiles",
                      "type": "application/vnd.pmtiles"})
    for l in links:
        if l["rel"] == "pmtiles":
            l["pmtiles:layers"] = [coll_id]
            l.setdefault("type", "application/vnd.pmtiles")
        if l["rel"] == "root":
            l["href"] = "../../catalog.json"
            l.setdefault("type", "application/json")
            l["title"] = "City of St. Louis Open Data (Cloud-Native Mirror)"
        if l["rel"] == "parent":
            l["href"] = "../catalog.json"
            l.setdefault("type", "application/json")
            l["title"] = GROUP_TITLES[GROUP_OF[coll_id]]
    coll["links"] = links

    # Assets: media types, titles, default style role, size+checksum
    assets = coll.get("assets", {})
    if has_pmtiles and not any(
            a.get("href", "").endswith(".pmtiles") for a in assets.values()):
        assets[f"{coll_id}-tiles"] = {
            "href": f"./{coll_id}.pmtiles", "type": "application/vnd.pmtiles",
            "roles": ["visual"], "title": f"{src['title']} (PMTiles)"}
    # `portolan add --pmtiles` (CLI 0.10) writes its own `<id>.thumb.jpg`
    # and an asset for it; this catalog's thumbnails are `thumbnail.png`
    # from tools/make_thumbnails.sh (or the GH Actions render workflow for
    # a new collection), so the CLI's jpg asset must not outlive its file —
    # same rule the gtfs/census/overture finalize passes already apply,
    # missing here until a brand-new generic collection hit it.
    th = assets.get("thumbnail")
    if th and not (coll_dir / th["href"].lstrip("./")).exists():
        del assets["thumbnail"]
    if (coll_dir / "thumbnail.png").exists() and "thumbnail" not in assets:
        assets["thumbnail"] = {
            "href": "./thumbnail.png", "type": "image/png",
            "roles": ["thumbnail"],
            "title": f"{src['title']} rendered with the default style",
        }
    styles_dir = coll_dir / "styles"
    style_files = sorted(styles_dir.glob("*.json")) if styles_dir.exists() else []
    # Make sure every style file has an asset entry
    for sf in style_files:
        key = f"styles/{sf.stem}"
        if key not in assets:
            assets[key] = {"href": f"./styles/{sf.name}",
                           "type": "application/vnd.mapbox.style+json",
                           "roles": ["style"]}
    # ...and that no asset outlives its file. make_styles drops a city
    # renderer that paints every feature one colour, so the entry it left
    # behind would otherwise point at a 404.
    have = {f"styles/{sf.stem}" for sf in style_files}
    for key in [k for k in assets
                if k.startswith("styles/") and k not in have]:
        del assets[key]
    joined = coll_dir / f"{coll_id}-joined.parquet"
    if joined.exists():
        right = JOINS[coll_id]["right"]
        assets[f"{coll_id}-joined"] = {
            **assets.get(f"{coll_id}-joined", {}),
            "href": f"./{coll_id}-joined.parquet",
            "type": PARQUET_TYPE,
            "roles": ["data"],
            "title": f"{src['title']} joined to {right} (GeoParquet)",
            "description": (
                f"The documented join of this table with the {right} "
                "collection's geometries, materialized as spec GeoParquet. "
                "The PMTiles are built from this file, and AGENTS.md states "
                "the same join for reproducing it."),
            # Asset-level table metadata: the joined schema differs from the
            # collection's own (tabular) columns, and rashid reads geometry
            # evidence for PORTO-FMT-062 from table:primary_geometry here.
            "table:primary_geometry": "geometry",
            "table:row_count": duck(
                f"SELECT count(*) c FROM '{joined}'")[0]["c"],
            "table:columns": joined_columns(coll_id, joined, right),
        }
    for key, a in assets.items():
        href = a.get("href", "")
        if href.endswith(".parquet"):
            a["type"] = PARQUET_TYPE
            a.setdefault("title", f"{src['title']} (GeoParquet)")
            a.setdefault("roles", ["data"])
            if key == coll_id:
                a.setdefault("description", (
                    "Plain Parquet with no geometry column, as the city "
                    "publishes this data. AGENTS.md states the join that "
                    "maps it." if coll_id in TABULAR else
                    "Spec GeoParquet: WGS84, zstd compression, Hilbert row "
                    "order, bbox covering column with row-group statistics."))
        elif href.endswith(".pmtiles"):
            a.setdefault("title", f"{src['title']} (PMTiles)")
            # PORTO-FMT-062: tiles are the visual layer, never the data
            a["roles"] = sorted((set(a.get("roles", [])) - {"data"}) | {"visual"})
            a.setdefault("description", (
                "Vector tiles built from the joined GeoParquet in this "
                "collection, for map display." if coll_id in JOINS else
                "Vector tiles built from this collection's GeoParquet, "
                "for map display."))
        elif href.endswith(".json") and "styles/" in href:
            sf = coll_dir / href.lstrip("./")
            if sf.exists():
                style_obj = json.loads(sf.read_text())
                a["title"] = style_obj.get("name", sf.stem)
                desc = (style_obj.get("metadata") or {}).get("description")
                if desc:
                    a["description"] = desc
            roles = set(a.get("roles", [])) | {"style"}
            if href.endswith("/default.json"):
                roles.add("default")
            else:
                roles.discard("default")
            a["roles"] = sorted(roles)
        elif key == "thumbnail":
            a.setdefault("title",
                         f"{src['title']} rendered with the default style")
            a.setdefault("description",
                         "The default style rendered over the collection's "
                         "extent, for catalog browsing.")
        stamp_asset(coll_dir, href, a)
    # A README asset would list its own checksum in its own Files table, so
    # it goes stale the moment `portolan readme` runs — and it duplicated the
    # `describedby` link, which is how the spec exposes the README anyway.
    # Only 3 of the 51 ever had one; now none do.
    assets.pop("documentation", None)
    # Rebuilt, not merged, so a file the city stops serving stops being
    # advertised here (STLSBDs.geojson went 404 between syncs).
    assets = {k: v for k, v in assets.items() if not k.startswith("source")}
    src_assets = source_assets(coll_id)
    assets.update(src_assets)
    coll["assets"] = assets

    f.write_text(json.dumps(coll, indent=2) + "\n")
    n_styles = len(style_files)
    print(f"✓ {coll_id}: {n_styles} style assets, "
          f"{len(src_assets)} source files, "
          f"{'pmtiles' if has_pmtiles else 'tabular'}")


def finalize_overture(coll_id: str, coll_dir, f, coll: dict, src: dict) -> None:
    """Overture collections: Overture provider/license, remote theme PMTiles.

    The tiles asset points at Overture's own release-pinned global tiles —
    nothing tiled locally — so it gets the S3-reported size but no checksum
    (the files run 19-195 GB; a checksum of bytes this catalog neither
    serves nor could re-hash would be theater).
    """
    from sources import (OVERTURE_RELEASE, OVERTURE_S3, OVERTURE_TILES,
                         OVERTURE_TILES_RELEASE)
    coll["id"] = coll_rel(coll_id)
    coll["title"] = src["title"]
    coll["description"] = DESCRIPTIONS[coll_id]["description"]

    ext = set_portolan_ext(set(coll.get("stac_extensions", [])))
    ext.update({FILE_EXT, TABLE_EXT, THEMES_EXT, WML_EXT})
    coll["stac_extensions"] = sorted(ext)

    coll["license"] = src["license"]
    coll["updated"] = coll_synced(coll_id, coll)
    # The data is a snapshot of one Overture release; its date is the
    # collection's temporal extent.
    rel_date = OVERTURE_RELEASE.split(".")[0]
    coll.setdefault("extent", {})["temporal"] = {
        "interval": [[f"{rel_date}T00:00:00Z", f"{rel_date}T00:00:00Z"]]}

    # Topic theme = the catalog this collection lives in (our assignment —
    # these are not portal datasets), plus the Overture theme as its own
    # scheme so "everything from Overture's base theme" is answerable.
    group_title = GROUP_TITLES[GROUP_OF[coll_id]]
    coll["themes"] = [
        {"scheme": TOPIC_SCHEME,
         "concepts": [{"id": slugify(group_title), "title": group_title}]},
        {"scheme": "https://docs.overturemaps.org/guides/",
         "concepts": [{"id": src["theme"],
                       "title": f"Overture {src['theme']} theme"}]},
    ]
    coll["keywords"] = ["overture", "Overture Maps Foundation", src["theme"]] + [
        t.replace("_", " ") for t in src["types"]]

    # Researched column meanings (docs/overture-column-notes.json), wording
    # from Overture's own schema and theme guides.
    notes = overture_notes(coll_id, src["theme"])
    missing = []
    for col in coll.get("table:columns", []):
        if col["name"] in notes:
            col["description"] = linkify(notes[col["name"]])
        else:
            missing.append(col["name"])
    if missing:
        # A vintage bump that adds a column should say so rather than ship a
        # blank Description cell in the README.
        print(f"  ! {coll_id}: no column note for {', '.join(missing)}")

    pq = coll_dir / f"{coll_id}.parquet"
    if pq.exists():
        bb = duck(
            "INSTALL spatial; LOAD spatial; "
            f"SELECT min(ST_XMin(geometry)) a, min(ST_YMin(geometry)) b, "
            f"max(ST_XMax(geometry)) c, max(ST_YMax(geometry)) d "
            f"FROM '{pq}' WHERE geometry IS NOT NULL")
        if bb and bb[0].get("a") is not None:
            coll.setdefault("extent", {}).setdefault("spatial", {})["bbox"] = [
                [bb[0]["a"], bb[0]["b"], bb[0]["c"], bb[0]["d"]]]
        rc = duck(f"SELECT count(*) AS n FROM '{pq}'")
        if rc:
            coll["table:row_count"] = rc[0]["n"]
            if "geoparquet:feature_count" in coll:
                coll["geoparquet:feature_count"] = rc[0]["n"]

    coll["providers"] = [
        {"name": "Overture Maps Foundation",
         "roles": ["producer", "licensor"],
         "url": "https://overturemaps.org/"},
        HOST,
    ]

    # Addresses is the one Overture collection with locally built tiles —
    # the global addresses tileset has no St. Louis coverage (see
    # OVERTURE_LOCAL in make_pmtiles.py). Local archive present ⇒ local
    # link/asset, exactly like a city collection.
    local_pm = coll_dir / f"{coll_id}.pmtiles"
    if local_pm.exists():
        tiles_url = f"./{coll_id}.pmtiles"
        pm_layers = [coll_id]
    else:
        tiles_url = f"{OVERTURE_TILES}/{src['theme']}.pmtiles"
        pm_layers = list(src["types"])
    links = [l for l in coll.get("links", [])
             if l["rel"] not in ("self", "via", "pmtiles")]
    ensure_link(links, "describedby", "./README.md", "text/markdown")
    ensure_link(links, "agents", "./AGENTS.md", "text/markdown")
    ensure_link(links, "license", OVERTURE_ATTRIBUTION, "text/html",
                "Overture attribution and licensing")
    # Overture's own docs describe this data, so they are `describedby`, not
    # `via`. `via` is provenance — where the bytes came from (the S3 release
    # below) — and typing Overture's excellent theme guide as provenance both
    # misreads it and buries it. A second describedby beside ./README.md is
    # legal (rashid's PTL-FIL-003 needs one that resolves to the sibling
    # README, not the only one).
    ensure_link(links, "describedby", src["docs"], "text/html",
                f"Overture {src['theme']} theme guide")
    for t in src["types"]:
        ensure_link(links, "describedby", schema_ref(src["theme"], t),
                    "text/html",
                    f"Overture schema reference: {t}")
    # rashid's PTL-PRO-001 requires text/html on every via link, even when
    # the target is a parquet prefix rather than a page.
    ensure_link(links, "via",
                f"{OVERTURE_S3}/theme={src['theme']}/",
                "text/html",
                f"Overture release {OVERTURE_RELEASE} GeoParquet "
                f"(theme={src['theme']}) on S3")
    links.append({"rel": "pmtiles", "href": tiles_url,
                  "type": "application/vnd.pmtiles",
                  "pmtiles:layers": pm_layers})
    for l in links:
        if l["rel"] == "root":
            l["href"] = "../../catalog.json"
            l.setdefault("type", "application/json")
            l["title"] = "City of St. Louis Open Data (Cloud-Native Mirror)"
        if l["rel"] == "parent":
            l["href"] = "../catalog.json"
            l.setdefault("type", "application/json")
            l["title"] = GROUP_TITLES[GROUP_OF[coll_id]]
    coll["links"] = links

    assets = coll.get("assets", {})
    if local_pm.exists():
        tiles = {
            "href": tiles_url,
            "type": "application/vnd.pmtiles",
            "roles": ["visual"],
            "title": f"{src['title']} (PMTiles)",
            "description": (
                "Vector tiles built from this collection's own clipped "
                "GeoParquet — Overture's global addresses tileset has no "
                "St. Louis coverage, so this mirror tiles the theme "
                "locally."),
        }
        stamp_asset(coll_dir, tiles_url, tiles)
    else:
        if OVERTURE_TILES_RELEASE == OVERTURE_RELEASE:
            tiles_note = (
                f"Overture's global vector tiles for the {src['theme']} "
                f"theme, release {OVERTURE_TILES_RELEASE} — the same "
                "release the GeoParquet extract above comes from.")
        else:
            tiles_note = (
                f"Overture's global vector tiles for the {src['theme']} "
                f"theme, release {OVERTURE_TILES_RELEASE} — newer than the "
                f"{OVERTURE_RELEASE} GeoParquet extract, because Overture "
                "removes older tile builds from its bucket.")
        tiles = {
            "href": tiles_url,
            "type": "application/vnd.pmtiles",
            "roles": ["visual"],
            "title": f"Overture {src['theme']} theme (PMTiles, global)",
            "description": (
                f"{tiles_note} Served from the Overture Maps Foundation's "
                "public bucket, not from this mirror, and not clipped to "
                "St. Louis. The styles select this collection's layers "
                f"({', '.join(src['types'])}) from them."),
        }
        # No file:size here, deliberately. These are a convenience link to
        # Overture's own whole-planet tileset, not bytes this catalog
        # stores, and each is 19–195 GB; recording them inflated the
        # catalog's size rollup by orders of magnitude across 9
        # collections. tests/test_catalog.py forbids it.
        tiles.pop("file:size", None)
    assets[f"{coll_id}-tiles"] = tiles
    if (coll_dir / "thumbnail.png").exists() and "thumbnail" not in assets:
        assets["thumbnail"] = {
            "href": "./thumbnail.png", "type": "image/png",
            "roles": ["thumbnail"],
            "title": f"{src['title']} rendered with the default style",
        }
    styles_dir = coll_dir / "styles"
    style_files = sorted(styles_dir.glob("*.json")) if styles_dir.exists() else []
    for sf in style_files:
        key = f"styles/{sf.stem}"
        if key not in assets:
            assets[key] = {"href": f"./styles/{sf.name}",
                           "type": "application/vnd.mapbox.style+json",
                           "roles": ["style"]}
    # ...and that no asset outlives its file. make_styles drops a city
    # renderer that paints every feature one colour, so the entry it left
    # behind would otherwise point at a 404.
    have = {f"styles/{sf.stem}" for sf in style_files}
    for key in [k for k in assets
                if k.startswith("styles/") and k not in have]:
        del assets[key]
    for key, a in assets.items():
        href = a.get("href", "")
        if href.endswith(".parquet"):
            a["type"] = PARQUET_TYPE
            a.setdefault("title", f"{src['title']} (GeoParquet)")
            a.setdefault("roles", ["data"])
            a.setdefault("description",
                         "St. Louis bounding-box extract of this Overture "
                         "theme's release GeoParquet, geometries clipped to "
                         "the box.")
        elif key == "thumbnail":
            a.setdefault("title",
                         f"{src['title']} rendered with the default style")
            a.setdefault("description",
                         "The default style rendered over the collection's "
                         "extent, for catalog browsing.")
        elif href.endswith(".json") and "styles/" in href:
            sf = coll_dir / href.lstrip("./")
            if sf.exists():
                style_obj = json.loads(sf.read_text())
                a["title"] = style_obj.get("name", sf.stem)
                desc = (style_obj.get("metadata") or {}).get("description")
                if desc:
                    a["description"] = desc
            roles = set(a.get("roles", [])) | {"style"}
            if href.endswith("/default.json"):
                roles.add("default")
            else:
                roles.discard("default")
            a["roles"] = sorted(roles)
        stamp_asset(coll_dir, href, a)
    coll["assets"] = assets

    f.write_text(json.dumps(coll, indent=2) + "\n")
    origin = "local" if local_pm.exists() else "remote Overture"
    print(f"✓ {coll_id}: {len(style_files)} style assets, {origin} "
          f"pmtiles ({src['theme']})")


# Per-dataset facts for the census family. Temporal extents are the data's
# own reference periods: ACS 5-year estimates describe 2020-2024, LODES the
# 2023 job year, PLACES models BRFSS 2022-2023 responses, and the HOLC maps
# were created in the 1930s.
CENSUS_META = {
    "acs-bg": {
        "provider": ("U.S. Census Bureau",
                     "https://www.census.gov/programs-surveys/acs.html"),
        "interval": ["2020-01-01T00:00:00Z", "2024-12-31T23:59:59Z"],
        "program": ("acs", "American Community Survey"),
        "keywords": ["census", "ACS", "American Community Survey",
                     "demographics", "income", "poverty", "equity"],
    },
    "acs-tract": {
        "provider": ("U.S. Census Bureau",
                     "https://www.census.gov/programs-surveys/acs.html"),
        "interval": ["2020-01-01T00:00:00Z", "2024-12-31T23:59:59Z"],
        "program": ("acs", "American Community Survey"),
        "keywords": ["census", "ACS", "American Community Survey",
                     "health insurance", "disability", "demographics"],
    },
    "lodes-jobs": {
        "provider": ("U.S. Census Bureau — Longitudinal Employer-Household "
                     "Dynamics", "https://lehd.ces.census.gov/"),
        "interval": ["2023-01-01T00:00:00Z", "2023-12-31T23:59:59Z"],
        "program": ("lodes", "LEHD Origin-Destination Employment Statistics"),
        "keywords": ["census", "LEHD", "LODES", "jobs", "employment"],
    },
    "lodes-od": {
        "provider": ("U.S. Census Bureau — Longitudinal Employer-Household "
                     "Dynamics", "https://lehd.ces.census.gov/"),
        "interval": ["2023-01-01T00:00:00Z", "2023-12-31T23:59:59Z"],
        "program": ("lodes", "LEHD Origin-Destination Employment Statistics"),
        "keywords": ["census", "LEHD", "LODES", "commutes",
                     "origin-destination"],
    },
    "holc": {
        "provider": ("Mapping Inequality, Digital Scholarship Lab, "
                     "University of Richmond",
                     "https://dsl.richmond.edu/panorama/redlining/"),
        "interval": ["1930-01-01T00:00:00Z", "1939-12-31T23:59:59Z"],
        "program": ("mapping-inequality", "Mapping Inequality"),
        "keywords": ["redlining", "HOLC", "Mapping Inequality", "history",
                     "equity"],
    },
    "places": {
        "provider": ("Centers for Disease Control and Prevention",
                     "https://www.cdc.gov/places/"),
        "interval": ["2022-01-01T00:00:00Z", "2023-12-31T23:59:59Z"],
        "program": ("places", "CDC PLACES"),
        "keywords": ["CDC", "PLACES", "health", "small-area estimation"],
    },
}


def finalize_census(coll_id: str, coll_dir, f, coll: dict, src: dict) -> None:
    """Census-family collections: federal/third-party provider and license,
    local PMTiles like city collections (except the tabular commute flows),
    reference-period temporal extents, column notes into table:columns.
    """
    meta = CENSUS_META[src["dataset"]]
    coll["id"] = coll_rel(coll_id)
    coll["title"] = src["title"]
    coll["description"] = DESCRIPTIONS[coll_id]["description"]
    # The retile step stamped the tiles' web-mercator CRS at collection level,
    # where assets inherit it — the parquet is EPSG:4326 (rashid PTL-DAT-005).
    coll.pop("proj:epsg", None)

    has_pmtiles = (coll_dir / f"{coll_id}.pmtiles").exists()
    ext = set_portolan_ext(set(coll.get("stac_extensions", [])))
    ext.update({FILE_EXT, TABLE_EXT, THEMES_EXT})
    if has_pmtiles:
        ext.add(WML_EXT)
    coll["stac_extensions"] = sorted(ext)

    coll["license"] = src["license"]
    coll["updated"] = coll_synced(coll_id, coll)
    coll.setdefault("extent", {})["temporal"] = {
        "interval": [list(meta["interval"])]}

    group_title = GROUP_TITLES[GROUP_OF[coll_id]]
    prog_id, prog_title = meta["program"]
    coll["themes"] = [
        {"scheme": TOPIC_SCHEME,
         "concepts": [{"id": slugify(group_title), "title": group_title}]},
        {"scheme": src["docs"],
         "concepts": [{"id": prog_id, "title": prog_title}]},
    ]
    coll["keywords"] = meta["keywords"]

    notes = COLUMN_NOTES.get(coll_id, {})
    harvested = ARCGIS_NOTES.get(coll_id, {})
    if coll.get("table:columns"):
        for col in coll["table:columns"]:
            if col["name"] in notes:
                col["description"] = linkify(notes[col["name"]])
            elif col["name"] in GEO_COLUMN_NOTES:
                col.setdefault("description", GEO_COLUMN_NOTES[col["name"]])
            elif col["name"] in harvested:
                col.setdefault("description", harvested[col["name"]])

    pq = coll_dir / f"{coll_id}.parquet"
    if pq.exists() and coll_id not in TABULAR:
        bb = duck(
            "INSTALL spatial; LOAD spatial; "
            f"SELECT min(ST_XMin(geometry)) a, min(ST_YMin(geometry)) b, "
            f"max(ST_XMax(geometry)) c, max(ST_YMax(geometry)) d "
            f"FROM '{pq}' WHERE geometry IS NOT NULL")
        if bb and bb[0].get("a") is not None:
            coll.setdefault("extent", {}).setdefault("spatial", {})["bbox"] = [
                [bb[0]["a"], bb[0]["b"], bb[0]["c"], bb[0]["d"]]]
    if pq.exists():
        rc = duck(f"SELECT count(*) AS n FROM '{pq}'")
        if rc:
            coll["table:row_count"] = rc[0]["n"]
            if "geoparquet:feature_count" in coll:
                coll["geoparquet:feature_count"] = rc[0]["n"]

    name, url = meta["provider"]
    coll["providers"] = [
        {"name": name, "roles": ["producer", "licensor"], "url": url},
        HOST,
    ]

    links = [l for l in coll.get("links", [])
             if l["rel"] not in ("self", "via")]
    ensure_link(links, "describedby", "./README.md", "text/markdown")
    ensure_link(links, "agents", "./AGENTS.md", "text/markdown")
    ensure_link(links, "license", src["license_url"], "text/html",
                f"{name} — data license and terms")
    ensure_link(links, "via", src["docs"], "text/html",
                f"{prog_title} documentation")
    from write_metadata import census_source_url
    data_url = census_source_url(src["dataset"])
    if data_url != src["docs"]:
        # text/html even for a parquet target: rashid's PTL-PRO-001 requires
        # it on every via link.
        ensure_link(links, "via", data_url, "text/html",
                    f"{prog_title} source data")
    if has_pmtiles and not any(l["rel"] == "pmtiles" for l in links):
        links.append({"rel": "pmtiles", "href": f"./{coll_id}.pmtiles",
                      "type": "application/vnd.pmtiles"})
    for l in links:
        if l["rel"] == "pmtiles":
            l["pmtiles:layers"] = [coll_id]
            l.setdefault("type", "application/vnd.pmtiles")
        if l["rel"] == "root":
            l["href"] = "../../catalog.json"
            l.setdefault("type", "application/json")
            l["title"] = "City of St. Louis Open Data (Cloud-Native Mirror)"
        if l["rel"] == "parent":
            l["href"] = "../catalog.json"
            l.setdefault("type", "application/json")
            l["title"] = group_title
    coll["links"] = links

    assets = coll.get("assets", {})
    if has_pmtiles and not any(
            a.get("href", "").endswith(".pmtiles") for a in assets.values()):
        assets[f"{coll_id}-tiles"] = {
            "href": f"./{coll_id}.pmtiles", "type": "application/vnd.pmtiles",
            "roles": ["visual"], "title": f"{src['title']} (PMTiles)"}
    if (coll_dir / "thumbnail.png").exists() and "thumbnail" not in assets:
        assets["thumbnail"] = {
            "href": "./thumbnail.png", "type": "image/png",
            "roles": ["thumbnail"],
            "title": f"{src['title']} rendered with the default style",
        }
    styles_dir = coll_dir / "styles"
    style_files = sorted(styles_dir.glob("*.json")) if styles_dir.exists() else []
    for sf in style_files:
        key = f"styles/{sf.stem}"
        if key not in assets:
            assets[key] = {"href": f"./styles/{sf.name}",
                           "type": "application/vnd.mapbox.style+json",
                           "roles": ["style"]}
    # ...and that no asset outlives its file. make_styles drops a city
    # renderer that paints every feature one colour, so the entry it left
    # behind would otherwise point at a 404.
    have = {f"styles/{sf.stem}" for sf in style_files}
    for key in [k for k in assets
                if k.startswith("styles/") and k not in have]:
        del assets[key]
    for key, a in assets.items():
        href = a.get("href", "")
        if href.endswith(".parquet"):
            a["type"] = PARQUET_TYPE
            a.setdefault("title", f"{src['title']} (GeoParquet)")
            a.setdefault("roles", ["data"])
            if key == coll_id:
                a.setdefault("description", (
                    "Plain Parquet with no geometry column. AGENTS.md "
                    "states the join that maps it." if coll_id in TABULAR
                    else
                    "Spec GeoParquet: WGS84, zstd compression, Hilbert row "
                    "order, bbox covering column with row-group statistics."))
        elif href.endswith(".pmtiles"):
            a.setdefault("title", f"{src['title']} (PMTiles)")
            # PORTO-FMT-062: tiles are the visual layer, never the data
            a["roles"] = sorted((set(a.get("roles", [])) - {"data"}) | {"visual"})
            a.setdefault("description",
                         "Vector tiles built from this collection's "
                         "GeoParquet, for map display.")
        elif href.endswith(".json") and "styles/" in href:
            sf = coll_dir / href.lstrip("./")
            if sf.exists():
                style_obj = json.loads(sf.read_text())
                a["title"] = style_obj.get("name", sf.stem)
                desc = (style_obj.get("metadata") or {}).get("description")
                if desc:
                    a["description"] = desc
            roles = set(a.get("roles", [])) | {"style"}
            if href.endswith("/default.json"):
                roles.add("default")
            else:
                roles.discard("default")
            a["roles"] = sorted(roles)
        elif key == "thumbnail":
            a.setdefault("title",
                         f"{src['title']} rendered with the default style")
            a.setdefault("description",
                         "The default style rendered over the collection's "
                         "extent, for catalog browsing.")
        stamp_asset(coll_dir, href, a)
    # Same reasoning as the city path: a README asset lists its own checksum
    # in its own Files table, so it goes stale the moment `portolan readme`
    # runs — the `describedby` link is how the spec exposes the README.
    assets.pop("documentation", None)
    coll["assets"] = assets

    f.write_text(json.dumps(coll, indent=2) + "\n")
    print(f"✓ {coll_id}: {len(style_files)} style assets, "
          f"{'local pmtiles' if has_pmtiles else 'tabular'} (census)")


def finalize_gtfs(coll_id: str, coll_dir, f, coll: dict, src: dict) -> None:
    """Metro Transit collections: Bi-State as producer, the feed's own window
    as the temporal extent, local PMTiles like a city collection, and the
    agency's GTFS archive republished as a `source` asset.

    The temporal extent is the one honest answer for a schedule: a GTFS feed
    describes the service it is valid for, so the extent is `calendar.txt`'s
    span (recorded by fetch_gtfs), not the day it was downloaded — that is
    what `updated` says.
    """
    from sources import GTFS_DEV_PAGE, GTFS_FEED_URL, GTFS_SPEC
    from write_metadata import gtfs_feed_info
    coll["id"] = coll_rel(coll_id)
    coll["title"] = src["title"]
    coll["description"] = DESCRIPTIONS[coll_id]["description"]

    has_pmtiles = (coll_dir / f"{coll_id}.pmtiles").exists()
    ext = set_portolan_ext(set(coll.get("stac_extensions", [])))
    ext.update({FILE_EXT, TABLE_EXT, THEMES_EXT})
    if has_pmtiles:
        ext.add(WML_EXT)
    coll["stac_extensions"] = sorted(ext)

    coll["license"] = src["license"]
    coll["updated"] = coll_synced(coll_id, coll)
    feed = gtfs_feed_info()
    if feed.get("service_start") and feed.get("service_end"):
        coll.setdefault("extent", {})["temporal"] = {"interval": [[
            f"{feed['service_start']}T00:00:00Z",
            f"{feed['service_end']}T23:59:59Z"]]}

    group_title = GROUP_TITLES[GROUP_OF[coll_id]]
    coll["themes"] = [
        {"scheme": TOPIC_SCHEME,
         "concepts": [{"id": slugify(group_title), "title": group_title}]},
        {"scheme": "https://gtfs.org/",
         "concepts": [{"id": "gtfs-schedule",
                       "title": "GTFS Schedule"}]},
    ]
    coll["keywords"] = ["GTFS", "transit", "public transportation",
                        "Metro Transit", "MetroBus", "MetroLink",
                        "Bi-State Development Agency"]

    notes = COLUMN_NOTES.get(coll_id, {})
    missing = []
    for col in coll.get("table:columns", []):
        if col["name"] in notes:
            col["description"] = linkify(notes[col["name"]])
        elif col["name"] in GEO_COLUMN_NOTES:
            col.setdefault("description", GEO_COLUMN_NOTES[col["name"]])
        else:
            missing.append(col["name"])
    if missing:
        # A feed that grows a column should say so rather than ship a blank
        # Description cell in the README (same rule as the Overture path).
        print(f"  ! {coll_id}: no column note for {', '.join(missing)}")

    pq = coll_dir / f"{coll_id}.parquet"
    if pq.exists():
        bb = duck(
            "INSTALL spatial; LOAD spatial; "
            f"SELECT min(ST_XMin(geometry)) a, min(ST_YMin(geometry)) b, "
            f"max(ST_XMax(geometry)) c, max(ST_YMax(geometry)) d "
            f"FROM '{pq}' WHERE geometry IS NOT NULL")
        if bb and bb[0].get("a") is not None:
            coll.setdefault("extent", {}).setdefault("spatial", {})["bbox"] = [
                [bb[0]["a"], bb[0]["b"], bb[0]["c"], bb[0]["d"]]]
        rc = duck(f"SELECT count(*) AS n FROM '{pq}'")
        if rc:
            coll["table:row_count"] = rc[0]["n"]
            if "geoparquet:feature_count" in coll:
                coll["geoparquet:feature_count"] = rc[0]["n"]

    coll["providers"] = [
        {"name": "Bi-State Development Agency dba Metro (Metro Transit)",
         "roles": ["producer", "licensor"],
         "url": GTFS_DEV_PAGE},
        HOST,
    ]

    links = [l for l in coll.get("links", [])
             if l["rel"] not in ("self", "via")]
    ensure_link(links, "describedby", "./README.md", "text/markdown")
    ensure_link(links, "agents", "./AGENTS.md", "text/markdown")
    ensure_link(links, "license", GTFS_DEV_PAGE, "text/html",
                "Metro Transit developer resources — GTFS Terms of Use")
    # The GTFS specification defines every source field in this collection,
    # so it describes the data; `via` stays provenance (the feed archive).
    ensure_link(links, "describedby", GTFS_SPEC, "text/html",
                "GTFS Schedule reference — the specification these fields "
                "come from")
    ensure_link(links, "via", GTFS_DEV_PAGE, "text/html",
                "Metro Transit developer resources — where the feed is "
                "published")
    # text/html even though the target is a zip: rashid's PTL-PRO-001
    # requires it on every via link.
    ensure_link(links, "via", GTFS_FEED_URL, "text/html",
                "Metro Transit static GTFS feed — the archive this "
                "collection is derived from")
    if has_pmtiles and not any(l["rel"] == "pmtiles" for l in links):
        links.append({"rel": "pmtiles", "href": f"./{coll_id}.pmtiles",
                      "type": "application/vnd.pmtiles"})
    for l in links:
        if l["rel"] == "pmtiles":
            l["pmtiles:layers"] = [coll_id]
            l.setdefault("type", "application/vnd.pmtiles")
        if l["rel"] == "root":
            l["href"] = "../../catalog.json"
            l.setdefault("type", "application/json")
            l["title"] = "City of St. Louis Open Data (Cloud-Native Mirror)"
        if l["rel"] == "parent":
            l["href"] = "../catalog.json"
            l.setdefault("type", "application/json")
            l["title"] = group_title
    coll["links"] = links

    assets = coll.get("assets", {})
    if has_pmtiles and not any(
            a.get("href", "").endswith(".pmtiles") for a in assets.values()):
        assets[f"{coll_id}-tiles"] = {
            "href": f"./{coll_id}.pmtiles", "type": "application/vnd.pmtiles",
            "roles": ["visual"], "title": f"{src['title']} (PMTiles)"}
    # `portolan add --pmtiles` (CLI 0.10) writes its own `<id>.thumb.jpg` and
    # an asset for it. This catalog's thumbnails are `thumbnail.png` from
    # tools/make_thumbnails.sh, so the CLI's jpg is removed — and the asset
    # must not outlive the file, or the published record advertises a 404.
    # Same rule as the style cleanup below.
    th = assets.get("thumbnail")
    if th and not (coll_dir / th["href"].lstrip("./")).exists():
        del assets["thumbnail"]
    if (coll_dir / "thumbnail.png").exists() and "thumbnail" not in assets:
        assets["thumbnail"] = {
            "href": "./thumbnail.png", "type": "image/png",
            "roles": ["thumbnail"],
            "title": f"{src['title']} rendered with the default style",
        }
    styles_dir = coll_dir / "styles"
    style_files = sorted(styles_dir.glob("*.json")) if styles_dir.exists() else []
    for sf in style_files:
        key = f"styles/{sf.stem}"
        if key not in assets:
            assets[key] = {"href": f"./styles/{sf.name}",
                           "type": "application/vnd.mapbox.style+json",
                           "roles": ["style"]}
    have = {f"styles/{sf.stem}" for sf in style_files}
    for key in [k for k in assets
                if k.startswith("styles/") and k not in have]:
        del assets[key]
    for key, a in assets.items():
        href = a.get("href", "")
        if href.endswith(".parquet"):
            a["type"] = PARQUET_TYPE
            a.setdefault("title", f"{src['title']} (GeoParquet)")
            a.setdefault("roles", ["data"])
            if key == coll_id:
                a.setdefault("description", (
                    "Spec GeoParquet: WGS84, zstd compression, Hilbert row "
                    "order, bbox covering column with row-group statistics. "
                    "Derived from the agency's GTFS archive — see the "
                    "processing notes in README.md."))
        elif href.endswith(".pmtiles"):
            a.setdefault("title", f"{src['title']} (PMTiles)")
            # PORTO-FMT-062: tiles are the visual layer, never the data
            a["roles"] = sorted((set(a.get("roles", [])) - {"data"}) | {"visual"})
            a.setdefault("description",
                         "Vector tiles built from this collection's "
                         "GeoParquet, for map display.")
        elif href.endswith(".json") and "styles/" in href:
            sf = coll_dir / href.lstrip("./")
            if sf.exists():
                style_obj = json.loads(sf.read_text())
                a["title"] = style_obj.get("name", sf.stem)
                desc = (style_obj.get("metadata") or {}).get("description")
                if desc:
                    a["description"] = desc
            roles = set(a.get("roles", [])) | {"style"}
            if href.endswith("/default.json"):
                roles.add("default")
            else:
                roles.discard("default")
            a["roles"] = sorted(roles)
        elif key == "thumbnail":
            a.setdefault("title",
                         f"{src['title']} rendered with the default style")
            a.setdefault("description",
                         "The default style rendered over the collection's "
                         "extent, for catalog browsing.")
        stamp_asset(coll_dir, href, a)
    assets.pop("documentation", None)
    # Rebuilt, not merged, for the same reason as the city path.
    assets = {k: v for k, v in assets.items() if not k.startswith("source")}
    src_assets = source_assets(coll_id)
    assets.update(src_assets)
    coll["assets"] = assets

    f.write_text(json.dumps(coll, indent=2) + "\n")
    print(f"✓ {coll_id}: {len(style_files)} style assets, "
          f"{len(src_assets)} source files, "
          f"{'local pmtiles' if has_pmtiles else 'no tiles'} (gtfs)")


def finalize_root() -> None:
    f = CATALOG / "catalog.json"
    cat = json.loads(f.read_text())
    cat["stac_extensions"] = sorted(set_portolan_ext(set(cat.get("stac_extensions", []))))
    # The root is as fresh as its freshest collection, not as fresh as the
    # run that touched it.
    cat["updated"] = newest_updated(CATALOG.glob("*/*/collection.json"))
    # Size rollup over the bytes this catalog actually stores: assets with
    # a relative href. Remote assets — Overture's release-pinned global
    # basemap tiles, and the `source` assets pointing at the city's own
    # downloads — carry a file:size that is not ours to count.
    size = count = 0
    colls = sorted(CATALOG.glob("*/*/collection.json"))
    for p in colls:
        for a in (json.loads(p.read_text()).get("assets") or {}).values():
            if not str(a.get("href", "")).startswith("./"):
                continue
            count += 1
            size += a.get("file:size", 0)
    cat["portolan:total_size_bytes"] = size
    cat["portolan:asset_count"] = count
    cat["portolan:collection_count"] = len(colls)
    cat["providers"] = [
        {"name": "City of St. Louis", "roles": ["producer", "licensor"],
         "url": "https://www.stlouis-mo.gov/data/"},
        HOST,
    ]
    cat["license"] = "other"
    # vcs/issues are rebuilt from scratch rather than topped up: ensure_link
    # matches on (rel, href), so a repo move (href changes) would otherwise
    # leave the old link in place alongside the new one instead of replacing
    # it — the same reasoning as the `via` rebuild in finalize_collection.
    links = [l for l in cat.get("links", [])
             if l["rel"] not in ("self", "vcs", "issues")]
    ensure_link(links, "license", "https://www.stlouis-mo.gov/data/", "text/html",
                "City of St. Louis open data portal")
    ensure_link(links, "via", "https://www.stlouis-mo.gov/data/", "text/html",
                "City of St. Louis open data portal")
    # Catalog logo per portolan-spec#136: the city's own fleur-de-lis, the
    # same SVG the data browser uses for its wordmark and favicon.
    ensure_link(links, "icon", "./_assets/fleur-de-lis.svg", "image/svg+xml",
                "City of St. Louis")
    # The repository that builds this catalog, and where to report problems.
    ensure_link(links, "vcs",
                "https://github.com/taylor-geospatial/portolan-catalog-stlouis",
                "text/html", "Source repository (pipeline and metadata)")
    ensure_link(links, "issues",
                "https://github.com/taylor-geospatial/portolan-catalog-stlouis/issues",
                "text/html", "Report a problem with this catalog")
    # children are the department catalogs
    links = [l for l in links if l["rel"] != "child"]
    for g in GROUPS:
        if (CATALOG / g / "catalog.json").exists():
            links.append({"rel": "child", "href": f"./{g}/catalog.json",
                          "type": "application/json", "title": GROUP_TITLES[g]})
    for l in links:
        if l["rel"] == "root":
            l.setdefault("type", "application/json")
    cat["links"] = links
    f.write_text(json.dumps(cat, indent=2) + "\n")
    print("✓ catalog.json finalized")


# One lucide glyph per topic group, served from catalog/_assets/icons/ and
# linked with rel:"icon" — the convention us-federal-data already uses, so a
# browser that reads one catalog's icons reads this one's too. The glyphs are
# lucide-static (ISC); the choices mirror the slug-to-icon map that
# stlouis-data-browser carries in src/utils/stlHome.js, so the hosted browser
# and a generic STAC browser show the same symbol for a group.
GROUP_ICONS = {
    "business-and-industry": "briefcase",
    "community": "users",
    "demographics": "chart-line",
    "education-and-training": "graduation-cap",
    "environment": "leaf",
    "government": "landmark",
    "health": "heart-pulse",
    "housing": "house",
    "law-safety-and-justice": "shield",
    "leisure-and-culture": "trees",
    "transportation-infrastructure-and-utilities": "route",
    "urban-development-and-planning": "map",
}


def finalize_group(group: str) -> None:
    from sources import GROUP_CAPTIONS
    f = CATALOG / group / "catalog.json"
    if not f.exists():
        return
    cat = json.loads(f.read_text())
    cat["stac_extensions"] = sorted(set_portolan_ext(set(cat.get("stac_extensions", []))))
    # Same rule as the root: the newest collection in this group.
    cat["updated"] = newest_updated((CATALOG / group).glob("*/collection.json"))
    # A group catalog created bare by `portolan add` arrives with no title
    # and a "Catalog: <slug>" description; fill both from sources.py so a
    # new group (demographics) matches the established ones.
    cat["title"] = GROUP_TITLES[group]
    if not cat.get("description") or cat["description"].startswith("Catalog:"):
        cat["description"] = GROUP_CAPTIONS[group]
    links = [l for l in cat["links"] if l["rel"] not in ("child", "self")]
    ensure_link(links, "describedby", "./README.md", "text/markdown")
    ensure_link(links, "agents", "./AGENTS.md", "text/markdown")
    glyph = GROUP_ICONS.get(group)
    if glyph and (CATALOG / "_assets" / "icons" / f"lucide-{glyph}.svg").exists():
        links = [l for l in links if l.get("rel") != "icon"]
        links.append({"rel": "icon",
                      "href": f"../_assets/icons/lucide-{glyph}.svg",
                      "type": "image/svg+xml",
                      "title": f"{GROUP_TITLES[group]} icon"})
    for cid in GROUPS[group]:
        if (CATALOG / group / cid / "collection.json").exists():
            links.append({"rel": "child", "href": f"./{cid}/collection.json",
                          "type": "application/json", "title": SOURCES[cid]["title"]})
    # A collection that is deliberately not in sources.py still belongs in
    # its group catalog. `government/stlouis-gazetteer` is derived rather
    # than mirrored (AGENTS.md rule 8), so it has no SOURCES entry — and
    # rebuilding `child` links from GROUPS alone silently deleted its link
    # on the next finalize run. Carry over any collection directory on disk
    # that GROUPS does not name, titled from its own collection.json.
    named = set(GROUPS[group])
    for d in sorted((CATALOG / group).iterdir()):
        cj = d / "collection.json"
        if not d.is_dir() or d.name in named or not cj.exists():
            continue
        links.append({"rel": "child", "href": f"./{d.name}/collection.json",
                      "type": "application/json",
                      "title": json.loads(cj.read_text()).get("title", d.name)})
    cat["links"] = links
    f.write_text(json.dumps(cat, indent=2) + "\n")


def fix_geometry_types() -> None:
    """Make geoparquet:geometry_type agree with the parquet it describes.

    `portolan add` collapses the parquet geo metadata's geometry_types list
    to its first element (portolan-cli metadata/geoparquet.py), which
    labeled six mixed-geometry Overture collections "LineString" while the
    data is mostly polygons and points. For a single-type file keep the
    scalar; for a mixed file replace it with the full list under
    geoparquet:geometry_types, read from the file's own geo metadata.
    """
    import pyarrow.parquet as pq_mod
    for f in sorted(CATALOG.glob("*/*/collection.json")):
        coll = json.loads(f.read_text())
        if "geoparquet:geometry_type" not in coll and \
                "geoparquet:geometry_types" not in coll:
            continue
        pq = f.parent / f"{f.parent.name}.parquet"
        if not pq.exists():
            continue
        md = pq_mod.read_schema(pq).metadata or {}
        if b"geo" not in md:
            continue
        geo = json.loads(md[b"geo"])
        col = geo.get("columns", {}).get(geo.get("primary_column", "geometry"), {})
        types = sorted(col.get("geometry_types") or [])
        if not types:
            continue
        before = (coll.get("geoparquet:geometry_type"),
                  coll.get("geoparquet:geometry_types"))
        if len(types) == 1:
            coll["geoparquet:geometry_type"] = types[0]
            coll.pop("geoparquet:geometry_types", None)
        else:
            coll.pop("geoparquet:geometry_type", None)
            coll["geoparquet:geometry_types"] = types
        after = (coll.get("geoparquet:geometry_type"),
                 coll.get("geoparquet:geometry_types"))
        if before != after:
            f.write_text(json.dumps(coll, indent=2) + "\n")
            print(f"✓ geometry types: {f.parent.name} -> "
                  f"{after[0] or ', '.join(after[1])}")


def main() -> None:
    # Collection ids on the command line restrict the collection pass to
    # them, the way fetch.py / assemble.py / make_pmtiles.py already do.
    # Group and root catalogs are always rebuilt — they are derived from the
    # collection.json files on disk, so they stay correct either way, and
    # they are the only place a newly added collection's child link and the
    # catalog's rollup counts can come from.
    only = set(sys.argv[1:])
    for cid in TABULAR:
        if only and cid not in only:
            continue
        build_tabular(cid)
    for coll_id in SOURCES:
        if only and coll_id not in only:
            continue
        if (CATALOG / coll_rel(coll_id) / "collection.json").exists():
            finalize_collection(coll_id)
        else:
            print(f"✗ missing: {coll_id}")
    for group in GROUPS:
        finalize_group(group)
    finalize_root()
    fix_geometry_types()


if __name__ == "__main__":
    main()
