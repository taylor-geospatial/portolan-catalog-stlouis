#!/usr/bin/env python3
"""Build the St. Louis STAC Gazetteer v1.0.0 cloud-native search index.

Produces `catalog/government/stlouis-gazetteer/stlouis-gazetteer.parquet`: a
byte-wise UTF-8 sorted Parquet keyed on `name_norm`, written in 4,096-row row
groups so a browser can binary-search it over plain HTTP Range requests with
no server and no database — the index 314maps' search box reads. Alongside it
this writes the collection's `collection.json`, `README.md` and `AGENTS.md`,
and links the collection into `catalog/government/catalog.json`.

The index is assembled from this mirror's own *published* collections (read
over HTTPS from Source Cooperative, not from local files — the parquet in
`catalog/` is a gitignored artifact that need not be present), plus the
St. Louis County mirror's municipal boundaries and the USDOT National Address
Database for the surrounding region.

Conformance (see https://cholmes.github.io/stac-gazetteer/gazetteer/v1.0.0/):
the sort is on the UTF-8 *bytes* of `name_norm`, never locale collation, and
`name_norm` is produced by exactly `nfd-strip-marks-lower/1`. Both are
asserted here before the file is written, because no STAC validator can check
either one.

Run (full build, ~15 min, mostly remote reads):

    python3 tools/build_gazetteer.py

Dev iteration against small remote samples:

    python3 tools/build_gazetteer.py --dev --no-nad
"""

import argparse
import hashlib
import json
import re
import shutil
import struct
import tempfile
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parent.parent
CATALOG_ROOT = ROOT / "catalog"
GROUP = "government"
COLLECTION_ID = "stlouis-gazetteer"
COLLECTION_PATH_ID = f"{GROUP}/{COLLECTION_ID}"
COLLECTION_DIR = CATALOG_ROOT / GROUP / COLLECTION_ID

# Published mirrors. Inputs are read from these URLs, not from catalog/:
# the parquet files there are generated, gitignored artifacts.
BASE = "https://data.source.coop/tge-labs/st-louis-open-data-mirror"
COUNTY_BASE = "https://data.source.coop/tge-labs/st-louis-county-open-data-mirror"
NAD_URL = ("https://parquetry.geomermaids.com/addresses/nad/r24/"
           "state=MO/addresses.parquet")
NAD_CATALOG = "https://parquetry.geomermaids.com/addresses/catalog/nad/collection.json"
BROWSER = "https://research.taylorgeospatial.org/stlouis-data-browser"
PORTAL = "https://www.stlouis-mo.gov/data/"
REPO = "https://github.com/taylor-geospatial/portolan-catalog-stlouis"

ROW_GROUP_ROWS = 4096

# City limits, from urban-development-and-planning/city-boundary.
CITY_BBOX = [-90.320522, 38.531907, -90.166409, 38.774362]
# The index covers the metro region, because the county's ~88 municipalities
# and the NAD address supplement reach well past the city line.
REGION_BBOX = [-90.75, 38.35, -89.95, 38.95]
# Sanity gate on every row's bbox: a little wider than REGION_BBOX, so a
# boundary polygon that straddles the edge is kept but a coordinate that
# never belonged here (0,0, state plane feet, swapped axes) is dropped.
VALID_BBOX = (-90.9, 38.2, -89.8, 39.1)

WHITESPACE_RE = re.compile(r"\s+")

# Tokens that stay upper-case through smart_title. The city's layers are
# ALL CAPS; these are the ones Title Case would mangle.
UPPER_TOKENS = {
    "MO", "US", "I", "II", "III", "IV", "SLPS", "SLU", "UMSL", "SLATE",
    "N", "S", "E", "W", "NE", "NW", "SE", "SW", "LRA", "SLDC", "CWE",
    "MSD", "LLC", "YMCA", "YWCA", "KIPP", "STL", "NGA", "VA", "IHM",
    "MLK", "CAJT", "JR", "SR",
}

# Street-type abbreviation, one spelling per type across every source. The
# city's parcels say AV/LA, its street centerlines say AVE/LN, and NAD spells
# them out (Avenue/Lane) — all three land on the USPS short form, so a typed
# suffix matches whatever layer the row came from.
ST_TYPE = {
    "AV": "Ave", "AVE": "Ave", "AVENUE": "Ave",
    "ST": "St", "STREET": "St",
    "BLVD": "Blvd", "BOULEVARD": "Blvd",
    "PL": "Pl", "PLACE": "Pl",
    "DR": "Dr", "DRIVE": "Dr",
    "CT": "Ct", "COURT": "Ct",
    "RD": "Rd", "ROAD": "Rd",
    "LA": "Ln", "LN": "Ln", "LANE": "Ln",
    "TER": "Ter", "TERR": "Ter", "TERRACE": "Ter",
    "PLZ": "Plz", "PLAZA": "Plz",
    "PKY": "Pkwy", "PKWY": "Pkwy", "PARKWAY": "Pkwy",
    "CIR": "Cir", "CIRCLE": "Cir",
    "SQ": "Sq", "SQUARE": "Sq",
    "HWY": "Hwy", "HIGHWAY": "Hwy",
    "ALY": "Aly", "ALLEY": "Aly",
    "EXPY": "Expy", "EXPRESSWAY": "Expy",
    "TRL": "Trl", "TRAIL": "Trl",
    "WAY": "Way", "WALK": "Walk", "MALL": "Mall", "ROW": "Row",
    "RUN": "Run", "LOOP": "Loop", "PASS": "Pass", "PATH": "Path",
    "BEND": "Bend", "COVE": "Cv", "CROSSING": "Xing", "POINT": "Pt",
    "RIDGE": "Rdg", "VALLEY": "Vly", "MANOR": "Mnr", "TRACE": "Trce",
    "BRIDGE": "Bridge", "SPUR": "Spur", "ESTATE": "Est", "VIEW": "Vw",
    "MEADOWS": "Mdws", "HILL": "Hl", "CREEK": "Crk", "PARK": "Park",
    "VILLAGE": "Vlg", "RR": "RR",
}

DIRECTION = {
    "N": "N", "S": "S", "E": "E", "W": "W",
    "NE": "NE", "NW": "NW", "SE": "SE", "SW": "SW",
    "NORTH": "N", "SOUTH": "S", "EAST": "E", "WEST": "W",
    "NORTHEAST": "NE", "NORTHWEST": "NW",
    "SOUTHEAST": "SE", "SOUTHWEST": "SW",
}

# Source ids written into the index's `source` column: this catalog's own
# collection ids, and a stable id per outside source.
SRC_COUNTY_MUNIS = "st-louis-county/urban-planning/municipal-boundaries"
SRC_NAD = "usdot-nad-r24"
SRC_PLACES = "stl-places"


def normalize_gazetteer_name(text: str) -> str:
    """Exact stac-gazetteer nfd-strip-marks-lower/1 normalization.

    NFD -> strip combining marks (Unicode category M*) -> lowercase
    -> keep only [\\p{L}\\p{N} '-] -> collapse whitespace -> trim.
    """
    nfd = unicodedata.normalize("NFD", text)
    stripped = "".join(ch for ch in nfd if not unicodedata.category(ch).startswith("M"))
    lowered = stripped.lower()
    cleaned = "".join(
        ch if (ch.isalnum() or ch in (" ", "'", "-")) else " "
        for ch in lowered
    )
    return WHITESPACE_RE.sub(" ", cleaned).strip()


def smart_title(text: str) -> str:
    """Convert ALL-CAPS civic/address text to clean Title Case preserving acronyms."""
    s = WHITESPACE_RE.sub(" ", (text or "").strip())
    if not s:
        return ""
    if any(ch.islower() for ch in s):
        return s
    parts: list[str] = []
    for tok in s.split(" "):
        clean_tok = tok.strip(",.")
        if clean_tok.upper() in UPPER_TOKENS:
            parts.append(tok.upper())
        elif re.match(r"^\d+(ST|ND|RD|TH)$", clean_tok, re.IGNORECASE):
            parts.append(tok.lower())
        elif "'" in tok:
            sub = tok.split("'")
            parts.append("'".join(p.capitalize() if p else "" for p in sub))
        else:
            parts.append(tok.capitalize())
    return " ".join(parts)


def clean(value: Any) -> str:
    """Trimmed text, with the city's ' ' / '<Null>' placeholders as empty."""
    s = WHITESPACE_RE.sub(" ", str(value or "").strip())
    if s in ("", "<Null>", "Null", "NULL", "Not stated", "0"):
        return ""
    return s


def street_type(value: Any) -> str:
    s = clean(value)
    if not s:
        return ""
    return ST_TYPE.get(s.upper(), smart_title(s))


def direction(value: Any) -> str:
    s = clean(value)
    if not s:
        return ""
    return DIRECTION.get(s.upper(), smart_title(s))


def street_name(pre: Any, name: Any, suffix: Any, post: Any) -> str:
    """One spelling of a street: `N Market St`, `Delmar Blvd`, `Dr Dr W`."""
    parts = [direction(pre), smart_title(clean(name)), street_type(suffix),
             direction(post)]
    return " ".join(p for p in parts if p)


def valid_bbox(xmin: Any, ymin: Any, xmax: Any,
               ymax: Any) -> tuple[float, float, float, float] | None:
    try:
        x0, y0, x1, y1 = float(xmin), float(ymin), float(xmax), float(ymax)
    except (TypeError, ValueError):
        return None
    lo_x, lo_y, hi_x, hi_y = VALID_BBOX
    if not (lo_x <= x0 <= x1 <= hi_x and lo_y <= y0 <= y1 <= hi_y):
        return None
    return (round(x0, 6), round(y0, 6), round(x1, 6), round(y1, 6))


def sha256_multihash(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return "1220" + h.hexdigest()


def read_parquet_footer_metadata_bytes(path: Path) -> int:
    with path.open("rb") as f:
        f.seek(-8, 2)
        tail = f.read(8)
    if tail[4:] != b"PAR1":
        raise ValueError(f"{path} does not end with PAR1 magic")
    thrift_len = struct.unpack("<I", tail[:4])[0]
    return int(thrift_len) + 8


# --------------------------------------------------------------------------
# Row collection
# --------------------------------------------------------------------------

class Index:
    """The rows of the index, with the reference builder's dedupe rules."""

    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []
        self.seen_keys: set[tuple[str, int, str]] = set()
        self.seen_addr_norm: set[str] = set()
        # (name_norm, level) of every row so far, and of the curated rows
        # alone: a curated row yields to a boundary layer that already
        # published that name, and shuts out generated rows that would
        # repeat it later with a different parent_name.
        self.level_names: set[tuple[str, int]] = set()
        self.exclusive: set[tuple[str, int]] = set()
        self.dropped_unnamed = 0
        self.counts: dict[str, int] = {}

    def add(
        self,
        *,
        name: str,
        level: int,
        feature_id: str,
        source: str,
        bbox: tuple[float, float, float, float] | None,
        parent_name: str | None = None,
        feature_class: str = "place",
        alt_of: str | None = None,
        dedupe_addr: bool = False,
        curated: bool = False,
    ) -> bool:
        clean_name = WHITESPACE_RE.sub(" ", (name or "").strip())
        if not clean_name:
            self.dropped_unnamed += 1
            return False
        if bbox is None:
            return False
        name_norm = normalize_gazetteer_name(clean_name)
        if len(name_norm) < 2:
            return False
        parent = WHITESPACE_RE.sub(" ", (parent_name or "").strip()) or None
        at_level = (name_norm, int(level))
        if curated:
            if at_level in self.level_names:
                return False
            self.exclusive.add(at_level)
        elif at_level in self.exclusive:
            return False
        if dedupe_addr:
            if name_norm in self.seen_addr_norm:
                return False
            self.seen_addr_norm.add(name_norm)
        key = (name_norm, level, (parent or "").lower())
        if key in self.seen_keys:
            return False
        self.seen_keys.add(key)
        self.level_names.add(at_level)
        self.rows.append({
            "name": clean_name,
            "name_norm": name_norm,
            "level": int(level),
            "feature_id": str(feature_id),
            "bbox": {
                "xmin": float(bbox[0]),
                "ymin": float(bbox[1]),
                "xmax": float(bbox[2]),
                "ymax": float(bbox[3]),
            },
            "country": "US",
            "parent_name": parent,
            "source": source,
            "class": feature_class,
            "alt_of": alt_of,
        })
        self.counts[source] = self.counts.get(source, 0) + 1
        return True


def connect(memory_limit: str) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs")
    con.execute(f"SET memory_limit='{memory_limit}'")
    con.execute("SET enable_progress_bar=false")
    return con


def bbox_column(con: duckdb.DuckDBPyConnection, url: str) -> str:
    """The covering-bbox column's name, which differs across the mirrors.

    The city mirror writes `bbox`, the county mirror `geometry_bbox`. Reading
    the struct instead of the geometry means the geometry column's bytes are
    never fetched at all.
    """
    cur = con.execute(f"SELECT * FROM read_parquet('{url}') LIMIT 0")
    names = [d[0] for d in cur.description]
    for candidate in ("bbox", "geometry_bbox"):
        if candidate in names:
            return candidate
    raise RuntimeError(f"{url}: no covering bbox column (have {names[:8]}…)")


def collect_rows(con: duckdb.DuckDBPyConnection, *, places_path: Path | None,
                 with_nad: bool, dev: bool) -> Index:
    idx = Index()
    lim = " LIMIT 500" if dev else ""

    def bb(url: str) -> str:
        return bbox_column(con, url)

    # ---------------- Level 0: municipalities ----------------
    url = f"{BASE}/urban-development-and-planning/city-boundary/city-boundary.parquet"
    col = bb(url)
    for x0, y0, x1, y1 in con.execute(
            f"SELECT {col}.xmin, {col}.ymin, {col}.xmax, {col}.ymax "
            f"FROM read_parquet('{url}')").fetchall():
        # The layer's only attribute is its own ArcGIS layer name
        # ('--CITY_LIMIT_BOUND_2002--'), so the name is the city's.
        idx.add(name="St. Louis", level=0, feature_id="city-st-louis",
                source="urban-development-and-planning/city-boundary",
                bbox=valid_bbox(x0, y0, x1, y1),
                parent_name="City of St. Louis, MO", feature_class="city")
        idx.add(name="City of St. Louis", level=0,
                feature_id="city-st-louis-alt",
                source="urban-development-and-planning/city-boundary",
                bbox=valid_bbox(x0, y0, x1, y1),
                parent_name="City of St. Louis, MO", feature_class="city",
                alt_of="city-st-louis")

    # The county's municipalities: regional coverage, one row per name
    # (the layer is multi-part, 126 polygons over 88 names).
    url = f"{COUNTY_BASE}/urban-planning/municipal-boundaries/municipal-boundaries.parquet"
    col = bb(url)
    for muni, code, x0, y0, x1, y1 in con.execute(f"""
        SELECT trim(MUNICIPALITY), any_value(MUNICODE),
               min({col}.xmin), min({col}.ymin), max({col}.xmax), max({col}.ymax)
        FROM read_parquet('{url}')
        WHERE MUNICIPALITY IS NOT NULL AND trim(MUNICIPALITY) <> ''
        GROUP BY trim(MUNICIPALITY)
    """).fetchall():
        idx.add(name=smart_title(str(muni)), level=0,
                feature_id=f"stlco-muni-{clean(code) or normalize_gazetteer_name(str(muni))[:24]}",
                source=SRC_COUNTY_MUNIS, bbox=valid_bbox(x0, y0, x1, y1),
                parent_name="St. Louis County, MO",
                feature_class="municipality")

    # ---------------- Level 1: districts ----------------
    url = f"{BASE}/urban-development-and-planning/neighborhoods/neighborhoods.parquet"
    col = bb(url)
    for num, name, x0, y0, x1, y1 in con.execute(
            f"SELECT NHD_NUM, NHD_NAME, {col}.xmin, {col}.ymin, {col}.xmax, {col}.ymax "
            f"FROM read_parquet('{url}') WHERE NHD_NAME IS NOT NULL").fetchall():
        idx.add(name=str(name).strip(), level=1, feature_id=f"nhd-{num}",
                source="urban-development-and-planning/neighborhoods",
                bbox=valid_bbox(x0, y0, x1, y1),
                parent_name="Neighborhood · St. Louis",
                feature_class="neighborhood")

    # Wards carry their redistricting vintage in the label: the 2020 map has
    # 14 wards, the 2010 map 28, and both are live references in city data.
    for rel, ward_col, vintage, prefix in [
        ("government/wards", "district", "2020", "ward20"),
        ("government/wards-2010", "Ward", "2010", "ward10"),
    ]:
        url = f"{BASE}/{rel}/{rel.split('/')[-1]}.parquet"
        col = bb(url)
        for ward, x0, y0, x1, y1 in con.execute(
                f'SELECT "{ward_col}", {col}.xmin, {col}.ymin, {col}.xmax, {col}.ymax '
                f'FROM read_parquet(\'{url}\') WHERE "{ward_col}" IS NOT NULL').fetchall():
            w = str(ward).strip().lstrip("0") or "0"
            bbox = valid_bbox(x0, y0, x1, y1)
            fid = f"{prefix}-{w}"
            idx.add(name=f"Ward {w} ({vintage})", level=1, feature_id=fid,
                    source=rel, bbox=bbox,
                    parent_name=f"Ward · {vintage} map · St. Louis",
                    feature_class="ward")

    url = f"{BASE}/government/zip-codes/zip-codes.parquet"
    col = bb(url)
    for zcta, x0, y0, x1, y1 in con.execute(
            f"SELECT ZCTA, {col}.xmin, {col}.ymin, {col}.xmax, {col}.ymax "
            f"FROM read_parquet('{url}') WHERE ZCTA IS NOT NULL").fetchall():
        z = str(zcta).strip()
        bbox = valid_bbox(x0, y0, x1, y1)
        idx.add(name=f"ZIP {z}", level=1, feature_id=f"zip-{z}",
                source="government/zip-codes", bbox=bbox,
                parent_name="ZIP Code · St. Louis", feature_class="zip")
        idx.add(name=z, level=1, feature_id=f"zip-{z}-num",
                source="government/zip-codes", bbox=bbox,
                parent_name="ZIP Code · St. Louis", feature_class="zip",
                alt_of=f"zip-{z}")

    # Precincts are published as 'W 2 P 3'; both that and the spelled-out
    # form are things people type.
    url = f"{BASE}/government/election-precincts/election-precincts.parquet"
    col = bb(url)
    for name, gid, x0, y0, x1, y1 in con.execute(
            f"SELECT name, globalid, {col}.xmin, {col}.ymin, {col}.xmax, {col}.ymax "
            f"FROM read_parquet('{url}') WHERE name IS NOT NULL").fetchall():
        raw = clean(name)
        if not raw:
            continue
        bbox = valid_bbox(x0, y0, x1, y1)
        m = re.match(r"^W\s*(\d+)\s*P\s*(\d+)$", raw, re.IGNORECASE)
        fid = f"precinct-{normalize_gazetteer_name(raw).replace(' ', '')}"
        display = f"Ward {m.group(1)} Precinct {m.group(2)}" if m else raw
        idx.add(name=display, level=1, feature_id=fid,
                source="government/election-precincts", bbox=bbox,
                parent_name="Election precinct · St. Louis",
                feature_class="precinct")
        if m:
            idx.add(name=raw, level=1, feature_id=f"{fid}-short",
                    source="government/election-precincts", bbox=bbox,
                    parent_name="Election precinct · St. Louis",
                    feature_class="precinct", alt_of=fid)

    url = f"{BASE}/urban-development-and-planning/historic-districts/historic-districts.parquet"
    col = bb(url)
    for name, dtype, dnum, x0, y0, x1, y1 in con.execute(
            f"SELECT DISNAME, DIS_TYPE, DIS_NUM, {col}.xmin, {col}.ymin, "
            f"{col}.xmax, {col}.ymax FROM read_parquet('{url}') "
            f"WHERE DISNAME IS NOT NULL").fetchall():
        nm = clean(name)
        if not nm:
            continue
        kind = clean(dtype)
        idx.add(name=nm, level=1,
                feature_id=f"histdist-{clean(dnum) or normalize_gazetteer_name(nm)[:28]}",
                source="urban-development-and-planning/historic-districts",
                bbox=valid_bbox(x0, y0, x1, y1),
                parent_name=(f"{kind} historic district · St. Louis" if kind
                             else "Historic district · St. Louis"),
                feature_class="historic_district")

    url = f"{BASE}/law-safety-and-justice/police-districts/police-districts.parquet"
    col = bb(url)
    for distno, x0, y0, x1, y1 in con.execute(
            f"SELECT DISTNO, {col}.xmin, {col}.ymin, {col}.xmax, {col}.ymax "
            f"FROM read_parquet('{url}') WHERE DISTNO IS NOT NULL").fetchall():
        d = clean(distno)
        idx.add(name=f"Police District {d}", level=1,
                feature_id=f"policedist-{d}",
                source="law-safety-and-justice/police-districts",
                bbox=valid_bbox(x0, y0, x1, y1),
                parent_name="Police district · St. Louis",
                feature_class="police_district")

    # ---------------- Level 2: curated places, POIs, streets ----------------
    # Curated landmarks come first so a hand-written bbox and label beat a
    # generated one for the same name.
    if places_path and places_path.exists():
        for i, pl in enumerate(json.loads(places_path.read_text())):
            b, c = pl.get("b"), pl.get("c")
            if b and len(b) == 4:
                bbox = valid_bbox(b[0], b[1], b[2], b[3])
            elif c and len(c) == 2:
                bbox = valid_bbox(c[0], c[1], c[0], c[1])
            else:
                bbox = None
            k = str(pl.get("k") or "landmark")
            lvl = (0 if k in ("city", "municipality")
                   else 1 if k in ("zip", "neighborhood", "ward", "district",
                                   "precinct", "historic_district")
                   else 2)
            idx.add(name=str(pl.get("n") or ""), level=lvl,
                    feature_id=str(pl.get("id") or f"curated-{i}"),
                    source=SRC_PLACES, bbox=bbox,
                    parent_name=str(pl.get("sub") or "St. Louis, MO"),
                    feature_class=k, curated=True)

    url = f"{BASE}/urban-development-and-planning/historic-landmarks/historic-landmarks.parquet"
    col = bb(url)
    for sid, name, addr, x0, y0, x1, y1 in con.execute(
            f"SELECT SITE_ID, SITE_NAME, SITE_ADDR, {col}.xmin, {col}.ymin, "
            f"{col}.xmax, {col}.ymax FROM read_parquet('{url}') "
            f"WHERE SITE_NAME IS NOT NULL{lim}").fetchall():
        nm = clean(name)
        if not nm:
            continue
        where = smart_title(clean(addr))
        idx.add(name=nm, level=2,
                feature_id=f"landmark-{clean(sid) or normalize_gazetteer_name(nm)[:28]}",
                source="urban-development-and-planning/historic-landmarks",
                bbox=valid_bbox(x0, y0, x1, y1),
                parent_name=(f"Historic landmark · {where}" if where
                             else "Historic landmark · St. Louis"),
                feature_class="landmark")

    url = f"{BASE}/leisure-and-culture/parks/parks.parquet"
    col = bb(url)
    for pid, name, pclass, x0, y0, x1, y1 in con.execute(
            f"SELECT PARK_ID, TEXT_, CLASS, {col}.xmin, {col}.ymin, "
            f"{col}.xmax, {col}.ymax FROM read_parquet('{url}') "
            f"WHERE TEXT_ IS NOT NULL{lim}").fetchall():
        nm = clean(name)
        if not nm:
            continue
        kind = clean(pclass)
        idx.add(name=nm, level=2,
                feature_id=f"park-{clean(pid) or normalize_gazetteer_name(nm)[:28]}",
                source="leisure-and-culture/parks",
                bbox=valid_bbox(x0, y0, x1, y1),
                parent_name=(f"{kind} park · St. Louis" if kind
                             else "Park · St. Louis"),
                feature_class="park")

    url = f"{BASE}/education-and-training/schools/schools.parquet"
    col = bb(url)
    for i, (name, system, x0, y0, x1, y1) in enumerate(con.execute(
            f"SELECT USER_School_Name, USER_School_System, {col}.xmin, "
            f"{col}.ymin, {col}.xmax, {col}.ymax FROM read_parquet('{url}') "
            f"WHERE USER_School_Name IS NOT NULL{lim}").fetchall()):
        nm = clean(name)
        if not nm:
            continue
        system_name = clean(system)
        idx.add(name=nm, level=2, feature_id=f"school-{i}",
                source="education-and-training/schools",
                bbox=valid_bbox(x0, y0, x1, y1),
                parent_name=(f"{system_name} school · St. Louis" if system_name
                             else "School · St. Louis"),
                feature_class="school")

    # Overture places: not city data (AGENTS.md rule 6), carried here because
    # they are what people search for by name. Highest confidence first, so
    # the kept row for a repeated brand name is the best-attested one.
    url = f"{BASE}/business-and-industry/overture-places/overture-places.parquet"
    col = bb(url)
    x0b, y0b, x1b, y1b = CITY_BBOX
    for oid, name, cat, x0, y0, x1, y1 in con.execute(f"""
        SELECT id, names.primary, basic_category,
               {col}.xmin, {col}.ymin, {col}.xmax, {col}.ymax
        FROM read_parquet('{url}')
        WHERE names.primary IS NOT NULL AND trim(names.primary) <> ''
          AND confidence >= 0.5
          AND {col}.xmin >= {x0b} AND {col}.xmax <= {x1b}
          AND {col}.ymin >= {y0b} AND {col}.ymax <= {y1b}
        ORDER BY confidence DESC{lim}
    """).fetchall():
        nm = clean(name)
        if not nm:
            continue
        category = clean(cat).replace("_", " ")
        idx.add(name=nm, level=2, feature_id=f"overture-{oid}",
                source="business-and-industry/overture-places",
                bbox=valid_bbox(x0, y0, x1, y1),
                parent_name=(f"{smart_title(category)} · St. Louis" if category
                             else "Place · St. Louis"),
                feature_class="poi")

    # Streets: one row per distinct name, bbox = envelope of every segment
    # carrying it.
    url = f"{BASE}/transportation-infrastructure-and-utilities/streets/streets.parquet"
    col = bb(url)
    street_rows = con.execute(f"""
        WITH parts AS (
            SELECT nullif(trim(Street_Name_Pre_Directional), '') AS pre,
                   trim(Street) AS st,
                   nullif(trim(Street_Name_Post_Type), '') AS typ,
                   nullif(trim(Street_Name_Post_Direction), '') AS sufd,
                   {col} AS bb
            FROM read_parquet('{url}')
            WHERE Street IS NOT NULL AND trim(Street) NOT IN ('', '<Null>')
        )
        SELECT pre, st, typ, sufd,
               min(bb.xmin), min(bb.ymin), max(bb.xmax), max(bb.ymax), count(*)
        FROM parts
        GROUP BY pre, st, typ, sufd
    """).fetchall()
    for i, (pre, st, typ, sufd, x0, y0, x1, y1, nseg) in enumerate(street_rows):
        display = street_name(pre, st, typ, sufd)
        if len(display) < 2:
            continue
        bbox = valid_bbox(x0, y0, x1, y1)
        fid = f"street-{i}"
        idx.add(name=display, level=2, feature_id=fid,
                source="transportation-infrastructure-and-utilities/streets",
                bbox=bbox, parent_name="Street · St. Louis",
                feature_class="street")
        # The city's own spelling of the suffix, when it differs from the
        # standard one ('Pointview Ln' indexed, 'Pointview La' also typed).
        raw = " ".join(p for p in [direction(pre), smart_title(clean(st)),
                                   smart_title(clean(typ)),
                                   direction(sufd)] if p)
        if raw and normalize_gazetteer_name(raw) != normalize_gazetteer_name(display):
            idx.add(name=raw, level=2, feature_id=f"{fid}-raw",
                    source="transportation-infrastructure-and-utilities/streets",
                    bbox=bbox, parent_name="Street · St. Louis",
                    feature_class="street", alt_of=fid)

    # ---------------- Level 3: addresses ----------------
    # Primary: the city's own parcel situs addresses.
    url = f"{BASE}/urban-development-and-planning/parcels/parcels.parquet"
    col = bb(url)
    parcel_rows = con.execute(f"""
        SELECT LowAddrNum, nullif(trim(LowAddrSuf), '') AS lowsuf,
               HighAddrNum, nullif(trim(HighAddrSuf), '') AS highsuf,
               nullif(trim(StPreDir), '') AS pre, trim(StName) AS st,
               nullif(trim(StType), '') AS typ,
               nullif(trim(StSufDir), '') AS sufd,
               ZIP, ParcelId, HANDLE,
               {col}.xmin, {col}.ymin, {col}.xmax, {col}.ymax
        FROM read_parquet('{url}')
        WHERE StName IS NOT NULL AND trim(StName) <> ''
          AND LowAddrNum IS NOT NULL AND LowAddrNum > 0{lim}
    """).fetchall()
    for (low, lowsuf, high, highsuf, pre, st, typ, sufd, zipcode,
         parcel_id, handle, x0, y0, x1, y1) in parcel_rows:
        street = street_name(pre, st, typ, sufd)
        if not street:
            continue
        bbox = valid_bbox(x0, y0, x1, y1)
        z = clean(zipcode)[:5]
        parent = f"St. Louis, MO {z}" if z else "St. Louis, MO"
        tail = f", {parent}"
        low_house = f"{int(low)}{clean(lowsuf)}"
        fid = f"parcel-{clean(parcel_id) or clean(handle) or low_house}"
        primary = idx.add(name=f"{low_house} {street}{tail}", level=3,
                          feature_id=fid,
                          source="urban-development-and-planning/parcels",
                          bbox=bbox, parent_name=parent,
                          feature_class="address", dedupe_addr=True)
        # A parcel addressed as a range (a block face, an apartment house)
        # also gets its range form, so '1500-1598 Market St' is findable.
        if high and int(high) > 0 and int(high) != int(low):
            high_house = f"{int(high)}{clean(highsuf)}"
            idx.add(name=f"{low_house}-{high_house} {street}{tail}", level=3,
                    feature_id=f"{fid}-range",
                    source="urban-development-and-planning/parcels",
                    bbox=bbox, parent_name=parent, feature_class="address",
                    alt_of=fid if primary else None, dedupe_addr=True)

    # Supplement: USDOT National Address Database, release 24, Missouri,
    # clipped to the metro region. Parcels win every name collision because
    # they are added first and address rows dedupe on name_norm.
    if with_nad:
        rx0, ry0, rx1, ry1 = REGION_BBOX
        nad_rows = con.execute(f"""
            WITH pts AS (
                SELECT nullif(trim(AddNo_Full), '') AS num,
                       St_PreDir AS pre, trim(St_Name) AS st,
                       St_PosTyp AS typ, St_PosDir AS sufd,
                       coalesce(nullif(Inc_Muni, 'Unincorporated'),
                                nullif(Post_City, 'Not stated')) AS city,
                       nullif(trim(Zip_Code), '') AS zip,
                       UUID AS uid, bbox AS bb
                FROM read_parquet('{NAD_URL}')
                WHERE bbox.xmin BETWEEN {rx0} AND {rx1}
                  AND bbox.ymin BETWEEN {ry0} AND {ry1}
                  AND St_Name IS NOT NULL AND trim(St_Name) <> ''
                  AND AddNo_Full IS NOT NULL AND trim(AddNo_Full) <> ''
            )
            SELECT num, pre, st, typ, sufd, city, zip, any_value(uid),
                   min(bb.xmin), min(bb.ymin), max(bb.xmax), max(bb.ymax)
            FROM pts
            GROUP BY num, pre, st, typ, sufd, city, zip{lim}
        """).fetchall()
        for (num, pre, st, typ, sufd, city, zipcode, uid,
             x0, y0, x1, y1) in nad_rows:
            street = street_name(pre, st, typ, sufd)
            house = clean(num)
            if not street or not house:
                continue
            city_name = smart_title(clean(city)) or "St. Louis County"
            if city_name.lower() in ("saint louis", "st louis"):
                city_name = "St. Louis"
            z = clean(zipcode)[:5]
            parent = f"{city_name}, MO {z}" if z else f"{city_name}, MO"
            idx.add(name=f"{house} {street}, {parent}", level=3,
                    feature_id=f"nad-{clean(uid) or normalize_gazetteer_name(house + street)[:32]}",
                    source=SRC_NAD, bbox=valid_bbox(x0, y0, x1, y1),
                    parent_name=parent, feature_class="address",
                    dedupe_addr=True)

    # Sort strictly by UTF-8 byte order on name_norm, then level, then name
    idx.rows.sort(key=lambda r: (r["name_norm"].encode("utf-8"), r["level"],
                                 r["name"].encode("utf-8")))
    return idx


# --------------------------------------------------------------------------
# Writing
# --------------------------------------------------------------------------

TABLE_COLUMNS = [
    {"name": "name", "type": "string",
     "description": "Display name or formatted street address."},
    {"name": "name_norm", "type": "string",
     "description": "Normalized sort key (nfd-strip-marks-lower/1), sorted "
                    "byte-wise UTF-8 ascending."},
    {"name": "level", "type": "int32",
     "description": "Gazetteer hierarchy level: 0=municipality, "
                    "1=neighborhood/ward/ZIP/precinct/district, "
                    "2=street/landmark/park/school/place, 3=street address."},
    {"name": "feature_id", "type": "string",
     "description": "Stable feature identifier from the source layer."},
    {"name": "bbox", "type": "struct",
     "description": "WGS84 (EPSG:4326) bounding box struct "
                    "{xmin, ymin, xmax, ymax} as float32."},
    {"name": "country", "type": "string",
     "description": "ISO country code (US)."},
    {"name": "parent_name", "type": "string",
     "description": "Parent municipality, ZIP, or feature-type context for "
                    "dropdown display."},
    {"name": "source", "type": "string",
     "description": "Catalog collection id supplying this gazetteer row."},
    {"name": "class", "type": "string",
     "description": "Feature class (address, street, city, municipality, "
                    "neighborhood, ward, zip, precinct, historic_district, "
                    "police_district, landmark, park, school, poi)."},
    {"name": "alt_of", "type": "string",
     "description": "Primary feature_id when this row is an alternate name "
                    "alias."},
]


def write_parquet(rows: list[dict[str, Any]], path: Path) -> None:
    # Verify strict non-decreasing UTF-8 byte order before anything is
    # written: this is the one property the whole design rests on and no
    # STAC validator can check it.
    prev = b""
    for i, r in enumerate(rows):
        cur = r["name_norm"].encode("utf-8")
        if cur < prev:
            raise AssertionError(f"Sort order violation at row {i}: {cur!r} < {prev!r}")
        prev = cur

    bbox_type = pa.struct([
        pa.field("xmin", pa.float32(), nullable=False),
        pa.field("ymin", pa.float32(), nullable=False),
        pa.field("xmax", pa.float32(), nullable=False),
        pa.field("ymax", pa.float32(), nullable=False),
    ])
    schema = pa.schema([
        pa.field("name", pa.string(), nullable=False),
        pa.field("name_norm", pa.string(), nullable=False),
        pa.field("level", pa.int32(), nullable=False),
        pa.field("feature_id", pa.string(), nullable=False),
        pa.field("bbox", bbox_type, nullable=False),
        pa.field("country", pa.string(), nullable=False),
        pa.field("parent_name", pa.string(), nullable=True),
        pa.field("source", pa.string(), nullable=False),
        pa.field("class", pa.string(), nullable=False),
        pa.field("alt_of", pa.string(), nullable=True),
    ])
    table = pa.Table.from_pydict(
        {k: [r[k] for r in rows] for k in
         ("name", "name_norm", "level", "feature_id", "bbox", "country",
          "parent_name", "source", "class", "alt_of")},
        schema=schema,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(
        table,
        path,
        compression="zstd",
        compression_level=3,
        row_group_size=ROW_GROUP_ROWS,
        use_dictionary=["level", "country", "parent_name", "source", "class"],
        write_statistics=["name_norm"],
        write_page_index=False,
    )


def parquet_stats(path: Path) -> dict[str, Any]:
    pf = pq.ParquetFile(path)
    num_rgs = pf.metadata.num_row_groups
    # Row-group min/max on name_norm is what the browser binary-searches; a
    # group without statistics, or one out of order, breaks the search.
    prev_min = b""
    for rg in range(num_rgs):
        stats = pf.metadata.row_group(rg).column(1).statistics
        if stats is None or not stats.has_min_max:
            raise AssertionError(f"Row group {rg} missing name_norm min/max statistics")
        rg_min = str(stats.min).encode("utf-8")
        if rg_min < prev_min:
            raise AssertionError(f"Row group {rg} min {rg_min!r} < prev {prev_min!r}")
        prev_min = rg_min
    return {
        "rows": pf.metadata.num_rows,
        "row_groups": num_rgs,
        "file_size": path.stat().st_size,
        "footer_bytes": read_parquet_footer_metadata_bytes(path),
        "checksum": sha256_multihash(path),
    }


def write_collection(idx: Index, stats: dict[str, Any], now_iso: str) -> None:
    n = stats["rows"]
    levels = sorted({r["level"] for r in idx.rows})
    data_asset = {
        "href": f"./{COLLECTION_ID}.parquet",
        "type": "application/vnd.apache.parquet",
        "title": "St. Louis sorted gazetteer index (Parquet)",
        "description": (
            "Plain Parquet with no geometry column: a names index sorted "
            "byte-wise UTF-8 on `name_norm` in "
            f"{ROW_GROUP_ROWS:,}-row row groups, so a client can binary-search "
            "it with HTTP Range requests and never download the file."),
        "roles": ["data", "gazetteer-index"],
        "file:size": stats["file_size"],
        "file:checksum": stats["checksum"],
        "table:row_count": n,
        "table:columns": TABLE_COLUMNS,
        "gazetteer:feature_id_column": "feature_id",
        "gazetteer:row_groups": stats["row_groups"],
        "gazetteer:row_group_rows": ROW_GROUP_ROWS,
        "gazetteer:footer_metadata_bytes": stats["footer_bytes"],
    }
    collection = {
        "type": "Collection",
        "id": COLLECTION_PATH_ID,
        "stac_version": "1.1.0",
        "stac_extensions": [
            "https://cholmes.github.io/stac-gazetteer/gazetteer/v1.0.0/schema.json",
            "https://schemas.portolan-sdi.org/portolan/v0.3.0/schema.json",
            "https://stac-extensions.github.io/file/v2.1.0/schema.json",
            "https://stac-extensions.github.io/table/v1.2.0/schema.json",
            "https://stac-extensions.github.io/themes/v1.0.0/schema.json",
        ],
        "title": "St. Louis Gazetteer & Address Index",
        "description": (
            "A searchable names index for the St. Louis region: "
            f"{n:,} municipalities, neighborhoods, wards, ZIP codes, election "
            "precincts, historic districts, police districts, landmarks, "
            "parks, schools, places, street names and street addresses, each "
            "with a bounding box. Derived from this mirror's own collections "
            "(city boundary, neighborhoods, wards 2020 and 2010, ZIP codes, "
            "election precincts, historic districts and landmarks, police "
            "districts, parks, schools, Overture places, street centerlines "
            "and parcel situs addresses), the St. Louis County mirror's "
            "municipal boundaries, and the USDOT National Address Database "
            "(release 24, Missouri) for addresses outside the city line. "
            "Follows the STAC Gazetteer extension v1.0.0: rows ascend by the "
            "UTF-8 bytes of `name_norm` (normalization "
            "`nfd-strip-marks-lower/1`) in "
            f"{ROW_GROUP_ROWS:,}-row row groups, so a browser can prefix-search "
            "it over HTTP Range requests with no server, no database and no "
            "full download. Not an official city geocoder: parcel and "
            "centerline addresses are as the city publishes them, and the "
            "Overture rows are Overture's data, not the city's."),
        "license": "other",
        "keywords": [
            "gazetteer", "geocoding", "addresses", "place names", "search",
            "St. Louis", "stac-gazetteer",
        ],
        "providers": [
            {
                "name": "City of St. Louis — Information Technology Services Agency",
                "roles": ["producer", "licensor"],
                "url": PORTAL,
            },
            {
                "name": "St. Louis County — Office of Geographic Information Systems",
                "roles": ["producer"],
                "url": "https://data-stlcogis.opendata.arcgis.com/",
            },
            {
                "name": "U.S. Department of Transportation — National Address Database",
                "roles": ["producer"],
                "url": "https://www.transportation.gov/gis/national-address-database",
            },
            {
                "name": "Overture Maps Foundation",
                "roles": ["producer"],
                "url": "https://overturemaps.org/",
            },
            {
                "name": "TGE Labs",
                "roles": ["processor", "host"],
                "url": REPO,
            },
        ],
        "extent": {
            "spatial": {"bbox": [[round(v, 6) for v in REGION_BBOX]]},
            "temporal": {"interval": [[now_iso, now_iso]]},
        },
        "updated": now_iso,
        "themes": [{
            "scheme": "https://www.stlouis-mo.gov/data/topics/",
            "concepts": [{"id": "government", "title": "Government"}],
        }],
        "gazetteer:levels": levels,
        "gazetteer:normalization": "nfd-strip-marks-lower/1",
        "gazetteer:sort": ["name_norm", "level"],
        "gazetteer:dropped_unnamed": idx.dropped_unnamed,
        "table:row_count": n,
        "table:columns": TABLE_COLUMNS,
        "assets": {COLLECTION_ID: data_asset},
        "links": [
            {"rel": "root", "href": "../../catalog.json",
             "type": "application/json",
             "title": "City of St. Louis Open Data (Cloud-Native Mirror)"},
            {"rel": "parent", "href": "../catalog.json",
             "type": "application/json", "title": "Government"},
            {"rel": "describedby", "href": "./README.md",
             "type": "text/markdown",
             "title": "Human-readable documentation"},
            {"rel": "agents", "href": "./AGENTS.md", "type": "text/markdown",
             "title": "Agent/LLM usage guide"},
            {"rel": "license", "href": PORTAL, "type": "text/html",
             "title": "City of St. Louis open data portal — no explicit "
                      "license is published for the city layers this index "
                      "is derived from"},
            {"rel": "via", "href": PORTAL, "type": "text/html",
             "title": "City of St. Louis open data portal"},
            {"rel": "via", "href": NAD_CATALOG, "type": "application/json",
             "title": "USDOT National Address Database r24 (GeoParquet, "
                      "Geomermaids) — the address supplement"},
            {"rel": "describedby",
             "href": "https://cholmes.github.io/stac-gazetteer/gazetteer/v1.0.0/",
             "type": "text/html",
             "title": "STAC Gazetteer extension v1.0.0"},
        ],
    }
    COLLECTION_DIR.mkdir(parents=True, exist_ok=True)
    (COLLECTION_DIR / "collection.json").write_text(
        json.dumps(collection, indent=2, ensure_ascii=False) + "\n")


def level_table(idx: Index) -> str:
    by_level: dict[int, int] = {}
    for r in idx.rows:
        by_level[r["level"]] = by_level.get(r["level"], 0) + 1
    labels = {
        0: "Municipalities — the city and the county's incorporated places",
        1: "Neighborhoods, wards (2020 and 2010), ZIP codes, election "
           "precincts, historic districts, police districts",
        2: "Street names, historic landmarks, parks, schools, places",
        3: "Street addresses",
    }
    lines = ["| Level | What it holds | Rows |", "|---|---|---|"]
    for lvl in sorted(by_level):
        lines.append(f"| {lvl} | {labels.get(lvl, 'other')} | {by_level[lvl]:,} |")
    return "\n".join(lines)


def source_table(idx: Index) -> str:
    lines = ["| Source | Rows |", "|---|---|"]
    for src, cnt in sorted(idx.counts.items(), key=lambda kv: -kv[1]):
        lines.append(f"| `{src}` | {cnt:,} |")
    return "\n".join(lines)


def write_docs(idx: Index, stats: dict[str, Any], now_iso: str) -> None:
    n = stats["rows"]
    parquet_url = f"{BASE}/{COLLECTION_PATH_ID}/{COLLECTION_ID}.parquet"
    collection_url = f"{BASE}/{COLLECTION_PATH_ID}/collection.json"
    browser_url = f"{BROWSER}/#/{COLLECTION_PATH_ID}/collection.json"
    size_mb = stats["file_size"] / 1e6

    readme = f"""# St. Louis Gazetteer & Address Index

A searchable names index for the St. Louis region — {n:,} rows, each a name
and a bounding box — built from this mirror's own collections plus the
St. Louis County municipal boundaries and the USDOT National Address
Database. Explore it in the
[St. Louis data browser]({browser_url}).

![st-louis](https://img.shields.io/badge/st--louis-blue) ![gazetteer](https://img.shields.io/badge/gazetteer-blue) ![geocoding](https://img.shields.io/badge/geocoding-blue) ![addresses](https://img.shields.io/badge/addresses-blue) ![search](https://img.shields.io/badge/search-blue)

*Working with this data from code or an LLM agent? Read [AGENTS.md](AGENTS.md) — fields, quirks, and runnable queries.*

This is a [STAC Gazetteer v1.0.0](https://cholmes.github.io/stac-gazetteer/gazetteer/v1.0.0/)
index: the rows ascend by the **UTF-8 bytes** of `name_norm` (not locale
collation) in {ROW_GROUP_ROWS:,}-row row groups, and every row group's
`name_norm` minimum and maximum are in the Parquet footer. A client reads the
{stats['footer_bytes']:,}-byte footer once, binary-searches those statistics, and
fetches the one row group that can hold a prefix — so prefix search runs in a
browser over plain HTTP Range requests, with no server, no database, and
without downloading the {size_mb:.1f} MB file. This is the index the
[314maps](https://github.com/taylor-geospatial/portolan-catalog-stlouis)
search box reads.

Not an official city geocoder. Addresses are the city's published parcel
situs values and NAD's points, neither corrected here.

## Index Layout

- **File**: `{COLLECTION_ID}.parquet` ({size_mb:.2f} MB, zstd)
- **Sort**: `name_norm` ascending by UTF-8 byte order, then `level`
- **Normalization**: `nfd-strip-marks-lower/1` — NFD, strip combining marks,
  lowercase, keep only letters/digits/space/apostrophe/hyphen, collapse
  whitespace, trim
- **Row groups**: {stats['row_groups']:,} × {ROW_GROUP_ROWS:,} rows
  (~{stats['file_size'] / max(stats['row_groups'], 1) / 1024:.0f} KB each)
- **Footer metadata**: {stats['footer_bytes']:,} bytes

{level_table(idx)}

## Spatial Coverage

- **Bounding Box**: {REGION_BBOX}

The city's own layers cover the city; the county municipal boundaries and the
NAD address supplement extend the index across the surrounding region.

## Schema

| Column | Type | Description |
|--------|------|-------------|
""" + "\n".join(
        f"| {c['name']} | {c['type']} | {c['description']} |"
        for c in TABLE_COLUMNS
    ) + f"""

## Files

| File | Size | Checksum |
|------|------|----------|
| ./{COLLECTION_ID}.parquet | {size_mb:.1f} MB | {stats['checksum'][:14]}... |

## Quick Start

Prefix search, the way the browser does it — the `>=`/`<` range on the sorted
column lets DuckDB skip every row group but one:

```sql
INSTALL httpfs; LOAD httpfs;
SELECT name, class, parent_name, bbox
FROM read_parquet('{parquet_url}')
WHERE name_norm >= 'soulard' AND name_norm < 'soulard~'
ORDER BY level
LIMIT 10;
```

An address prefix. Parcels are indexed at the house number the city
addresses them by, so `1200 market` finds City Hall's parcel; a number the
city does not use (`1520 market`, inside the block range the city publishes
as `1500-1598 Market St`) has no row, because nothing is interpolated here:

```sql
INSTALL httpfs; LOAD httpfs;
SELECT name, class, parent_name
FROM read_parquet('{parquet_url}')
WHERE name_norm >= '1200 market' AND name_norm < '1200 market~'
LIMIT 5;
```

## Rows per source

{source_table(idx)}

## STAC Metadata

- **root**: `../../catalog.json`
- **parent**: `../catalog.json`
- **collection**: `{collection_url}`

## Source

Derived from the collections listed above, read from their published copies in
this mirror and in the
[St. Louis County mirror](https://data.source.coop/tge-labs/st-louis-county-open-data-mirror/catalog.json),
plus the [USDOT National Address Database]({NAD_CATALOG}) release 24.

## Processing Notes

Built by `tools/build_gazetteer.py`. Each source's name field is read as
published, cleaned of the city's ` ` and `<Null>` placeholders, and title-cased
only where the source is ALL CAPS; nothing is renamed and no name is invented.
Street-type suffixes are the one normalization applied to the text: the city's
parcels spell them `AV`/`LA`, its centerlines `AVE`/`LN`/`PKY` and NAD
`Avenue`/`Lane`/`Parkway`, so all three are written in one USPS short form
(`Ave`, `Ln`, `Pkwy`) — otherwise the same street is three different strings
and a typed suffix matches only one of them. Where a centerline's own
spelling differs from that form it is also kept, as an `alt_of` alias row.

Names are deduplicated on (`name_norm`, `level`, `parent_name`); addresses
additionally collapse to one row per distinct `name_norm`, with the city's
parcels inserted before the NAD supplement so a city address always comes from
city data. Street rows carry the envelope of every centerline segment with
that name. Every row's bounding box is range-checked against the region before
it is written, and the file's sort order and per-row-group statistics are
asserted after it is written.

## Attribution

City of St. Louis — Information Technology Services Agency; St. Louis County
Office of Geographic Information Systems; U.S. Department of Transportation,
National Address Database, release 24; Overture Maps Foundation.

## License

[other]({PORTAL}) — the City of St. Louis publishes no explicit license for
its data; NAD is a work of the U.S. federal government; Overture places are
ODbL. Consult each source for terms.

## Contact

Chris Holmes <cholmes@9eo.org>
"""
    (COLLECTION_DIR / "README.md").write_text(readme)

    agents = f"""# AGENTS.md — St. Louis Gazetteer & Address Index

A [STAC Gazetteer v1.0.0](https://cholmes.github.io/stac-gazetteer/gazetteer/v1.0.0/)
names index for the St. Louis region: {n:,} rows, no geometry column, one
bounding box per name.

- **Parquet**: `{parquet_url}`
- **Collection**: `{collection_url}`
- **Rows**: {n:,} in {stats['row_groups']:,} row groups × {ROW_GROUP_ROWS:,} rows
- **Footer metadata**: {stats['footer_bytes']:,} bytes (`gazetteer:footer_metadata_bytes`)
- **Sort guarantee**: strictly non-decreasing on the **UTF-8 bytes** of
  `name_norm` (`nfd-strip-marks-lower/1`), then `level`. Byte order, never
  locale collation.
- **Coordinates**: `bbox` struct (`xmin`, `ymin`, `xmax`, `ymax`), WGS84
  (EPSG:4326), float32.

## Access

```sql
INSTALL httpfs; LOAD httpfs;  -- DuckDB
SELECT * FROM '{parquet_url}' LIMIT 5;
```

Search by prefix, not by `LIKE`: a `>=`/`<` range on `name_norm` is what makes
the row-group statistics prunable, so one row group is read instead of the
whole file.

```sql
INSTALL httpfs; LOAD httpfs;
SELECT name, level, class, parent_name, bbox
FROM read_parquet('{parquet_url}')
WHERE name_norm >= 'market st' AND name_norm < 'market st~'
ORDER BY level, name
LIMIT 10;
```

Normalize the query the same way the column was built — NFD, strip combining
marks, lowercase, keep only letters, digits, space, apostrophe and hyphen,
collapse whitespace — or a prefix with punctuation in it will miss.

{level_table(idx)}

Rank results by `level` (a municipality before a street before an address),
and use `parent_name` as the dropdown subtitle. `alt_of` marks an alias row
(`63103` for `ZIP 63103`, `W 2 P 3` for `Ward 2 Precinct 3`, the centerline's
`Forest Park Pky` for `Forest Park Pkwy`) — fold aliases onto their primary
before displaying, or the same place appears twice.

## Quirks

- Addresses are one row per distinct normalized name. A parcel addressed as a
  range also has a `1500-1598 Market St` row; a house number inside that
  range has no row of its own unless some other source has a point there.
- `source` says which collection a row came from. The Overture rows are
  Overture Maps Foundation data, not the city's (see the catalog's rule on
  `overture-*` collections), and the NAD rows are USDOT's.
- NAD has essentially no coverage inside the city limits — the city's parcels
  carry that, and NAD fills in the county and the exurbs.
- A NAD row's city is NAD's `Inc_Muni`, or its `Post_City` where NAD says
  `Unincorporated`. So `… , St. Louis, MO 63117` on a NAD row is the *postal*
  city; unincorporated St. Louis County addresses read that way. Rows inside
  the city limits come from `urban-development-and-planning/parcels`.
- The parks layer is the city's, and stale in places; `leisure-and-culture/parks`
  documents it.

## Links

- [View in the data browser]({browser_url})
- [Browse on Source Cooperative](https://source.coop/tge-labs/st-louis-open-data-mirror/{COLLECTION_PATH_ID}/)
- [STAC Gazetteer extension](https://cholmes.github.io/stac-gazetteer/gazetteer/v1.0.0/)

## Provenance

Derived index, not a mirror of one upstream file: built by
`tools/build_gazetteer.py` from the collections in the table above, the
St. Louis County mirror's `urban-planning/municipal-boundaries`, and the USDOT
National Address Database release 24 (Missouri), clipped to the region. Built
{now_iso}.
"""
    (COLLECTION_DIR / "AGENTS.md").write_text(agents)


def link_into_group_catalog(title: str) -> bool:
    """Add the collection's child link to government/catalog.json, once.

    Inserted before the `overture-*` children, which this catalog keeps last
    because they are not city data.
    """
    path = CATALOG_ROOT / GROUP / "catalog.json"
    cat = json.loads(path.read_text())
    href = f"./{COLLECTION_ID}/collection.json"
    if any(l.get("href") == href for l in cat["links"]):
        return False
    link = {"rel": "child", "href": href, "type": "application/json",
            "title": title}
    children = [i for i, l in enumerate(cat["links"]) if l["rel"] == "child"]
    overture = [i for i in children
                if "/overture-" in l_href(cat["links"][i])]
    at = (overture[0] if overture else children[-1] + 1) if children else len(cat["links"])
    cat["links"].insert(at, link)
    path.write_text(json.dumps(cat, indent=2, ensure_ascii=False) + "\n")
    return True


def l_href(link: dict[str, Any]) -> str:
    return str(link.get("href") or "")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--places", type=Path,
                    default=Path("/u/cholmes/314maps/work/314maps/public/data/stl_places.json"),
                    help="curated places JSON ({k,n,sub,id,c,b} rows)")
    ap.add_argument("--no-nad", action="store_true",
                    help="skip the National Address Database supplement")
    ap.add_argument("--dev", action="store_true",
                    help="LIMIT every large query — for fast iteration")
    ap.add_argument("--work-dir", type=Path, default=None,
                    help="build the parquet here, then copy it into the "
                         "collection (default: a temp dir)")
    ap.add_argument("--memory-limit", default="48GB", help="DuckDB memory_limit")
    args = ap.parse_args()

    con = connect(args.memory_limit)
    places = args.places if args.places and args.places.exists() else None
    if args.places and not places:
        print(f"! curated places not found at {args.places} — building without them")
    idx = collect_rows(con, places_path=places, with_nad=not args.no_nad,
                       dev=args.dev)
    print(f"collected {len(idx.rows):,} rows")

    work_dir = args.work_dir or Path(tempfile.mkdtemp(prefix="gazetteer-"))
    work_dir.mkdir(parents=True, exist_ok=True)
    work_pq = work_dir / f"{COLLECTION_ID}.parquet"
    write_parquet(idx.rows, work_pq)
    stats = parquet_stats(work_pq)

    final_pq = COLLECTION_DIR / f"{COLLECTION_ID}.parquet"
    COLLECTION_DIR.mkdir(parents=True, exist_ok=True)
    if work_pq.resolve() != final_pq.resolve():
        shutil.copy2(work_pq, final_pq)

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    write_collection(idx, stats, now_iso)
    write_docs(idx, stats, now_iso)
    added = link_into_group_catalog("St. Louis Gazetteer & Address Index")

    by_level: dict[int, int] = {}
    for r in idx.rows:
        by_level[r["level"]] = by_level.get(r["level"], 0) + 1
    print(json.dumps({
        "rows": stats["rows"],
        "by_level": {str(k): v for k, v in sorted(by_level.items())},
        "by_source": dict(sorted(idx.counts.items(), key=lambda kv: -kv[1])),
        "dropped_unnamed": idx.dropped_unnamed,
        "file_size": stats["file_size"],
        "row_groups": stats["row_groups"],
        "footer_metadata_bytes": stats["footer_bytes"],
        "checksum": stats["checksum"],
        "parquet": str(final_pq),
        "group_catalog_link_added": added,
    }, indent=2))


if __name__ == "__main__":
    main()
