#!/usr/bin/env python3
"""Turn Metro Transit's static GTFS feed into two staged GeoParquet extracts.

GTFS is the one source in this catalog that is not already a geospatial
format: it is a zip of CSVs with lat/lon columns in `stops.txt` and
`shapes.txt` and no geometry anywhere else. This script downloads the feed
once, then derives two collections from it with DuckDB:

  transit-stops   one Point per `stops.txt` row, with the routes and trips
                  that serve it counted from stop_times/trips/routes
  transit-routes  one LineString per route *and direction* — the longest
                  `shapes.txt` shape its trips use — with the route's own
                  `routes.txt` attributes and its trip counts

Both carry a `weekday_trips` column counted on one reference service date,
`REFERENCE_WEEKDAY` below: the first Wednesday at least seven days after the
feed's earliest `calendar.txt` start date that no `calendar_dates.txt`
exception touches. The seven-day offset matters — this feed habitually
carries the outgoing schedule's last week alongside the incoming one (two
MetroLink route id pairs, one per service period), and a reference day inside
the first week would count the schedule that is about to end. Trips on every
service day in the feed are counted separately as `trips_total`, so a route
that runs only in the outgoing period is still visible as nonzero there.

The feed publishes no `feed_info.txt`, so there is no `feed_version` to
record. What identifies this snapshot instead is the archive's ETag and
sha2-256 (both stable across requests) and the `calendar.txt` service
window; `Last-Modified` on metrostlouis.org is *not* usable — it reports the
time of the request, so it changes on every fetch while the bytes do not.
The feed summary is written to staging/gtfs-cache/feed-info.json for
write_metadata.py and make_agents.py to quote.

Usage: python3 tools/fetch_gtfs.py [collection-id ...]   (default: both).
Normally invoked via tools/fetch.py.
"""

import datetime as dt
import hashlib
import json
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from sources import GTFS_FEED_URL, SOURCES

ROOT = Path(__file__).resolve().parent.parent
STAGING = ROOT / "staging"
CACHE = STAGING / "gtfs-cache"

# The GTFS route_type values this feed uses, with the spec's own names
# (https://gtfs.org/documentation/schedule/reference/#routestxt). Nothing is
# invented here: 2 is "Rail" and 3 is "Bus" in the specification, and Metro
# uses 2 for the two MetroLink light-rail lines.
ROUTE_TYPE_NAMES = {
    "0": "Tram, Streetcar, Light rail",
    "1": "Subway, Metro",
    "2": "Rail",
    "3": "Bus",
    "4": "Ferry",
    "5": "Cable tram",
    "6": "Aerial lift",
    "7": "Funicular",
    "11": "Trolleybus",
    "12": "Monorail",
}
# Coarse mode label used by the styles and the `modes` column: which of the
# spec names above counts as rail rather than road.
RAIL_TYPES = {"0", "1", "2", "12"}

# Metro's service area is bi-state: MetroBus runs into St. Clair County,
# Illinois and MetroLink's Blue/Red lines reach Shiloh-Scott, so the feed's
# own extent is far wider than the city collections' bbox. This is the
# regional sanity box (lon -90.8..-89.7, lat 38.3..39.0) — the same idea as
# assemble.assert_lonlat, tightened from "somewhere on Earth" to "somewhere
# in the St. Louis metro", which is what catches a swapped lat/lon pair or a
# stray 0,0 row that a global range check waves through.
METRO_BBOX = (-90.8, 38.3, -89.7, 39.0)

UA = {"User-Agent": "portolan-catalog-stlouis (+https://github.com/"
                    "taylor-geospatial/portolan-catalog-stlouis)"}

GTFS_FILES = ("agency.txt", "calendar.txt", "calendar_dates.txt",
              "routes.txt", "shapes.txt", "stop_times.txt", "stops.txt",
              "trips.txt")

# Whether this process has already pulled the archive (see download()).
_FETCHED = False


def download(refresh: bool = False) -> dict:
    """Fetch and unpack the feed into CACHE; return the archive's identity.

    The whole feed is 3.7 MB, so it is downloaded in one request rather than
    the ranged chunks the city's own host needs.
    """
    global _FETCHED
    CACHE.mkdir(parents=True, exist_ok=True)
    zip_path = CACHE / "google_transit.zip"
    # Both collections come from one archive, so fetch it once per process
    # and reuse it for the second — but a *new* run must go back to the
    # agency, or `tools/fetch.py transit-stops` would quietly re-derive from
    # a stale cache and still stamp the run's time into dataset-info.json.
    if refresh or not _FETCHED or not zip_path.exists():
        req = urllib.request.Request(GTFS_FEED_URL, headers=UA)
        with urllib.request.urlopen(req, timeout=180) as r:
            etag = (r.headers.get("ETag") or "").strip('"')
            encoded = r.headers.get("Content-Encoding")
            declared = r.headers.get("Content-Length")
            body = r.read()
        # A dropped connection reads as a clean EOF, so a short download
        # would otherwise be hashed and published as if it were the feed.
        if declared and not encoded and len(body) != int(declared):
            raise OSError(f"truncated: read {len(body):,} bytes, "
                          f"Content-Length said {int(declared):,}")
        zip_path.write_bytes(body)
        (CACHE / "etag.txt").write_text(etag + "\n")
        _FETCHED = True
    etag = (CACHE / "etag.txt").read_text().strip() \
        if (CACHE / "etag.txt").exists() else ""
    sha = hashlib.sha256(zip_path.read_bytes()).hexdigest()

    feed_dir = CACHE / "feed"
    if feed_dir.exists():
        shutil.rmtree(feed_dir)
    feed_dir.mkdir()
    with zipfile.ZipFile(zip_path) as z:
        members = sorted(i.filename for i in z.infolist() if not i.is_dir())
        z.extractall(feed_dir)
        # Each member's own timestamp is when the agency's scheduling system
        # wrote that table — the closest thing this feed has to a build date.
        built = max(dt.datetime(*i.date_time) for i in z.infolist()
                    if not i.is_dir())
    missing = [f for f in GTFS_FILES if not (feed_dir / f).exists()]
    if missing:
        raise RuntimeError(f"feed is missing {', '.join(missing)}")
    return {
        "url": GTFS_FEED_URL,
        "etag": etag,
        "sha256": sha,
        "bytes": zip_path.stat().st_size,
        "files": members,
        "built": built.date().isoformat(),
        "has_feed_info": "feed_info.txt" in members,
    }


def duck(sql: str, load_spatial: bool = False):
    prefix = "INSTALL spatial; LOAD spatial; " if load_spatial else ""
    r = subprocess.run(["duckdb", "-json", "-c", prefix + sql],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-700:])
    return json.loads(r.stdout or "[]")


def run(sql: str) -> None:
    r = subprocess.run(["duckdb", "-c", "INSTALL spatial; LOAD spatial; " + sql],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-900:])


def csv(name: str) -> str:
    """read_csv over one feed file, every column as text.

    all_varchar is deliberate: GTFS ids are strings even when they look like
    integers (`route_id` 20008B next to 19943), and `stop_lat` arrives with a
    leading space in this feed. Columns are cast where they are used.
    """
    return (f"read_csv('{CACHE / 'feed' / name}', header=true, "
            f"all_varchar=true)")


DOW = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday",
       "sunday"]


def reference_weekday() -> tuple[str, dict]:
    """The service date `weekday_trips` is counted on, and the feed's window.

    See the module docstring: the first Wednesday at least seven days after
    the earliest calendar.txt start date, skipping any date a
    calendar_dates.txt exception touches. Deterministic, so the column means
    the same thing on every rebuild of a given feed.
    """
    cal = duck(f"SELECT min(start_date) a, max(end_date) b FROM {csv('calendar.txt')}")[0]
    first, last = cal["a"], cal["b"]
    exceptions = {r["date"] for r in
                  duck(f"SELECT DISTINCT date FROM {csv('calendar_dates.txt')}")}
    d = dt.date.fromisoformat(f"{first[:4]}-{first[4:6]}-{first[6:]}")
    end = dt.date.fromisoformat(f"{last[:4]}-{last[4:6]}-{last[6:]}")
    d += dt.timedelta(days=7)
    while d.weekday() != 2:  # Wednesday
        d += dt.timedelta(days=1)
    while d.strftime("%Y%m%d") in exceptions and d <= end:
        d += dt.timedelta(days=7)
    if d > end:
        raise RuntimeError("no exception-free Wednesday inside the feed's "
                           "service window")
    window = {"service_start": f"{first[:4]}-{first[4:6]}-{first[6:]}",
              "service_end": f"{last[:4]}-{last[4:6]}-{last[6:]}"}
    return d.strftime("%Y%m%d"), window


def active_services(date: str) -> str:
    """SQL CTE body: the service_ids running on `date` (YYYYMMDD).

    calendar.txt gives the weekly pattern and the date range;
    calendar_dates.txt overrides it per date — exception_type 2 removes a
    service, 1 adds one. Both are applied, which is what keeps Christmas and
    New Year's Day out of the weekday counts.
    """
    dow = DOW[dt.date.fromisoformat(f"{date[:4]}-{date[4:6]}-{date[6:]}").weekday()]
    return f"""
      SELECT service_id FROM {csv('calendar.txt')}
       WHERE start_date <= '{date}' AND end_date >= '{date}' AND {dow} = '1'
      EXCEPT
      SELECT service_id FROM {csv('calendar_dates.txt')}
       WHERE date = '{date}' AND exception_type = '2'
      UNION
      SELECT service_id FROM {csv('calendar_dates.txt')}
       WHERE date = '{date}' AND exception_type = '1'
    """


# route_short_name sorted the way a rider reads a route list: 1, 2, 4, …, 11,
# 94, then the lettered ones (MLB, MLR, 12X).
SHORT_NAME_ORDER = ("TRY_CAST(route_short_name AS INTEGER) NULLS LAST, "
                    "route_short_name")


def mode_case(col: str = "r.route_type") -> str:
    rail = ", ".join(f"'{t}'" for t in sorted(RAIL_TYPES))
    return f"CASE WHEN {col} IN ({rail}) THEN 'rail' ELSE 'bus' END"


def type_name_case(col: str = "route_type") -> str:
    whens = " ".join(f"WHEN '{k}' THEN '{v}'"
                     for k, v in ROUTE_TYPE_NAMES.items())
    return f"CASE {col} {whens} ELSE 'Unknown' END"


def stops_sql(out: Path, ref: str) -> str:
    return f"""
    COPY (
      WITH active AS ({active_services(ref)}),
      -- One row per (stop, route): which routes call at each stop at all.
      stop_routes AS (
        SELECT st.stop_id, t.route_id, r.route_type, r.route_short_name,
               {mode_case()} AS mode
        FROM {csv('stop_times.txt')} st
        JOIN {csv('trips.txt')} t USING (trip_id)
        JOIN {csv('routes.txt')} r USING (route_id)
        GROUP BY 1, 2, 3, 4, 5
      ),
      stop_route_agg AS (
        SELECT stop_id,
               count(*) AS n_routes,
               count(*) FILTER (mode = 'bus') AS n_bus_routes,
               count(*) FILTER (mode = 'rail') AS n_rail_routes,
               string_agg(DISTINCT route_short_name, ', '
                          ORDER BY {SHORT_NAME_ORDER}) AS routes_served
        FROM stop_routes GROUP BY 1
      ),
      stop_trips AS (
        SELECT st.stop_id,
               count(DISTINCT st.trip_id) AS trips_total,
               count(DISTINCT st.trip_id)
                 FILTER (t.service_id IN (SELECT service_id FROM active))
                 AS weekday_trips
        FROM {csv('stop_times.txt')} st
        JOIN {csv('trips.txt')} t USING (trip_id)
        GROUP BY 1
      )
      SELECT
        s.stop_id,
        s.stop_code,
        s.stop_name,
        s.stop_desc,
        TRY_CAST(s.wheelchair_boarding AS INTEGER) AS wheelchair_boarding,
        COALESCE(a.n_routes, 0)::INTEGER       AS n_routes,
        COALESCE(a.n_bus_routes, 0)::INTEGER   AS n_bus_routes,
        COALESCE(a.n_rail_routes, 0)::INTEGER  AS n_rail_routes,
        a.routes_served,
        CASE WHEN COALESCE(a.n_rail_routes, 0) > 0
                   AND COALESCE(a.n_bus_routes, 0) > 0 THEN 'bus+rail'
             WHEN COALESCE(a.n_rail_routes, 0) > 0 THEN 'rail'
             WHEN COALESCE(a.n_bus_routes, 0) > 0 THEN 'bus'
             ELSE 'none' END                   AS modes,
        COALESCE(tr.weekday_trips, 0)::INTEGER AS weekday_trips,
        COALESCE(tr.trips_total, 0)::INTEGER   AS trips_total,
        ST_Point(TRY_CAST(s.stop_lon AS DOUBLE),
                 TRY_CAST(s.stop_lat AS DOUBLE)) AS geometry
      FROM {csv('stops.txt')} s
      LEFT JOIN stop_route_agg a USING (stop_id)
      LEFT JOIN stop_trips tr USING (stop_id)
      WHERE TRY_CAST(s.stop_lon AS DOUBLE) IS NOT NULL
        AND TRY_CAST(s.stop_lat AS DOUBLE) IS NOT NULL
      -- Deterministic row order. assemble.py re-sorts to Hilbert anyway,
      -- but this staged parquet is committed, and DuckDB's parallel
      -- aggregation does not promise a stable order — without this, an
      -- unchanged feed still produced a different file on every run.
      ORDER BY s.stop_id
    ) TO '{out}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 20000)
    """


def routes_sql(out: Path, ref: str) -> str:
    # ST_Length over lon/lat degrees is meaningless, so measure in UTM 15N
    # (EPSG:26915) with always_xy — the same transform the demographics
    # AGENTS.md documents for distance work on these files.
    return f"""
    COPY (
      WITH active AS ({active_services(ref)}),
      shape_geom AS (
        SELECT shape_id,
               count(*)::INTEGER AS n_points,
               ST_MakeLine(list(ST_Point(TRY_CAST(shape_pt_lon AS DOUBLE),
                                         TRY_CAST(shape_pt_lat AS DOUBLE))
                                ORDER BY TRY_CAST(shape_pt_sequence AS INTEGER)))
                 AS geometry
        FROM {csv('shapes.txt')}
        WHERE TRY_CAST(shape_pt_lon AS DOUBLE) IS NOT NULL
          AND TRY_CAST(shape_pt_lat AS DOUBLE) IS NOT NULL
        GROUP BY 1
        HAVING count(*) > 1
      ),
      shape_len AS (
        SELECT shape_id, n_points, geometry,
               ST_Length(ST_Transform(geometry, 'EPSG:4326', 'EPSG:26915',
                                      always_xy := true)) AS meters
        FROM shape_geom
      ),
      -- Trips grouped to (route, direction, shape): how often each shape of
      -- a pattern is actually run.
      rds AS (
        SELECT route_id, direction_id, shape_id,
               count(*)::INTEGER AS shape_trips
        FROM {csv('trips.txt')}
        WHERE shape_id IS NOT NULL
        GROUP BY 1, 2, 3
      ),
      -- The representative shape: the longest one the pattern's trips use,
      -- so the published line covers the whole route rather than a
      -- short-turn variant. Ties break on trip count, then shape_id, so the
      -- choice is reproducible.
      pick AS (
        SELECT * FROM (
          SELECT rds.route_id, rds.direction_id, rds.shape_id, rds.shape_trips,
                 sl.n_points, sl.meters, sl.geometry,
                 row_number() OVER (
                   PARTITION BY rds.route_id, rds.direction_id
                   ORDER BY sl.meters DESC, rds.shape_trips DESC, rds.shape_id
                 ) AS rn
          FROM rds JOIN shape_len sl USING (shape_id)
        ) WHERE rn = 1
      ),
      pattern AS (
        SELECT route_id, direction_id,
               count(DISTINCT shape_id)::INTEGER AS n_shapes,
               count(*)::INTEGER AS trips_total,
               count(*) FILTER (
                 service_id IN (SELECT service_id FROM active))::INTEGER
                 AS weekday_trips
        FROM {csv('trips.txt')}
        GROUP BY 1, 2
      ),
      -- The direction's usual destination sign. Not `mode()`: that breaks a
      -- tie arbitrarily, and route 13 direction 0 has two headsigns with
      -- equal trip counts — so `mode()` flipped the published value between
      -- runs on an unchanged feed. Most trips wins, ties alphabetically.
      headsign AS (
        SELECT route_id, direction_id,
               trip_headsign AS direction_headsign
        FROM (
          SELECT route_id, direction_id, trip_headsign,
                 row_number() OVER (
                   PARTITION BY route_id, direction_id
                   ORDER BY count(*) DESC, trip_headsign) AS rn
          FROM {csv('trips.txt')}
          GROUP BY 1, 2, 3
        ) WHERE rn = 1
      ),
      pattern_stops AS (
        SELECT t.route_id, t.direction_id,
               count(DISTINCT st.stop_id)::INTEGER AS n_stops
        FROM {csv('trips.txt')} t
        JOIN {csv('stop_times.txt')} st USING (trip_id)
        GROUP BY 1, 2
      )
      SELECT
        r.route_id,
        r.agency_id,
        r.route_short_name,
        r.route_long_name,
        TRY_CAST(r.route_type AS INTEGER) AS route_type,
        {type_name_case('r.route_type')} AS route_type_name,
        {mode_case()} AS mode,
        r.route_color,
        r.route_text_color,
        '#' || r.route_color AS route_color_hex,
        TRY_CAST(p.direction_id AS INTEGER) AS direction_id,
        hs.direction_headsign,
        p.shape_id,
        pat.n_shapes,
        p.n_points,
        round(p.meters / 1000, 3) AS length_km,
        ps.n_stops,
        pat.weekday_trips,
        pat.trips_total,
        p.geometry
      FROM pick p
      JOIN {csv('routes.txt')} r USING (route_id)
      JOIN pattern pat
        ON pat.route_id = p.route_id
       AND pat.direction_id IS NOT DISTINCT FROM p.direction_id
      LEFT JOIN headsign hs
        ON hs.route_id = p.route_id
       AND hs.direction_id IS NOT DISTINCT FROM p.direction_id
      LEFT JOIN pattern_stops ps
        ON ps.route_id = p.route_id
       AND ps.direction_id IS NOT DISTINCT FROM p.direction_id
      -- Totally ordered, not just readably ordered: `route_short_name` has
      -- duplicates (two route sets numbered from 1, and two route records
      -- per MetroLink line), so `route_id` is what makes the staged file
      -- byte-reproducible run to run. assemble.py re-sorts to Hilbert.
      ORDER BY TRY_CAST(r.route_short_name AS INTEGER) NULLS LAST,
               r.route_short_name, p.direction_id, p.route_id
    ) TO '{out}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 20000)
    """


def assert_metro_bbox(path: Path, coll_id: str) -> list:
    """Fail when the derived geometries are not in the St. Louis metro.

    assemble.assert_lonlat already rules out projected coordinates, but a
    GTFS feed's lat and lon live in two separate text columns, and swapping
    them (or letting a 0,0 row through) still lands inside -180..180. The
    region is the real invariant worth asserting, and it has to be the
    *bi-state* region: Metro runs into St. Clair County, Illinois, so the
    feed's extent is wider than any city layer's.
    """
    bb = duck("SELECT min(ST_XMin(geometry)) a, min(ST_YMin(geometry)) b, "
              "max(ST_XMax(geometry)) c, max(ST_YMax(geometry)) d "
              f"FROM read_parquet('{path}') WHERE geometry IS NOT NULL",
              load_spatial=True)[0]
    got = [bb["a"], bb["b"], bb["c"], bb["d"]]
    x0, y0, x1, y1 = METRO_BBOX
    if not (x0 <= got[0] and got[2] <= x1 and y0 <= got[1] and got[3] <= y1):
        raise RuntimeError(
            f"{coll_id}: extent {got} falls outside the St. Louis metro box "
            f"{list(METRO_BBOX)} — check the stop_lat/stop_lon (or "
            "shape_pt_lat/shape_pt_lon) column order")
    return got


def fetch_gtfs(coll_id: str, src: dict) -> dict:
    feed = download()
    ref, window = reference_weekday()
    out_dir = STAGING / "extracts" / coll_id
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    out = out_dir / f"{coll_id}.parquet"

    print(f"→ {coll_id}: deriving from GTFS (reference weekday {ref})")
    run(stops_sql(out, ref) if src["dataset"] == "stops"
        else routes_sql(out, ref))
    bbox = assert_metro_bbox(out, coll_id)
    n = duck(f"SELECT count(*) c FROM read_parquet('{out}')")[0]["c"]

    info = {
        **feed,
        "reference_weekday": f"{ref[:4]}-{ref[4:6]}-{ref[6:]}",
        **window,
    }
    (CACHE / "feed-info.json").write_text(json.dumps(info, indent=1) + "\n")
    return {"status": "ok", "rows": n, "feed": info, "bbox": bbox,
            "parquets": [str(out.relative_to(ROOT))]}


def main() -> int:
    only = set(sys.argv[1:])
    failures = []
    for coll_id, src in SOURCES.items():
        if src["type"] != "gtfs" or (only and coll_id not in only):
            continue
        try:
            info = fetch_gtfs(coll_id, src)
        except Exception as e:  # noqa: BLE001
            failures.append(coll_id)
            print(f"  ✗ {coll_id}: {e}")
            continue
        print(f"  ✓ {coll_id}: {info['rows']} rows, bbox "
              f"{[round(v, 4) for v in info['bbox']]}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
