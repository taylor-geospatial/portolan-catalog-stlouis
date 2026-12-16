#!/usr/bin/env python3
"""Assemble catalog/<id>/<id>.parquet from staged sources.

Every output is converted with gpio (geoparquet.io) to spec-conformant
GeoParquet: zstd, covering bbox with stats, Hilbert row order. Tabular
sources get plain Parquet via gpio --allow-no-geometry. Exception: the
311 CSV still goes through ogr2ogr because gpio's CSV reader drops rows
with empty lat/lon and we deliberately keep the ~18k coordinate-less
requests as null-geometry rows. City renderer styles extracted from ArcGIS are copied
into catalog/<id>/styles/city-renderer.json for make_styles.py to finish
(it injects the pmtiles source URL and legend layers).

Usage: python3 tools/assemble.py [collection-id ...]   (default: all)
"""

import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from sources import SOURCES, coll_rel

ROOT = Path(__file__).resolve().parent.parent
STAGING = ROOT / "staging"
CATALOG = ROOT / "catalog"

GEO_LCO = [
    "-lco", "COMPRESSION=ZSTD",
    "-lco", "WRITE_COVERING_BBOX=YES",
    "-lco", "SORT_BY_BBOX=YES",
    "-lco", "ROW_GROUP_SIZE=20000",
]


def run(cmd: list) -> None:
    proc = subprocess.run([str(c) for c in cmd], capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"{' '.join(str(c) for c in cmd)}\n{proc.stderr[-800:]}")


def restore_stats(path) -> None:
    """Rewrite with pyarrow to guarantee row-group min/max statistics.

    GDAL's Parquet writer drops stats on the bbox covering column when any
    rows have null geometry (spec/rashid PTL-DAT-007 requires them). pyarrow
    preserves the `geo` schema metadata and row order.
    """
    import pyarrow.parquet as pq
    t = pq.read_table(path)
    pq.write_table(t, path, compression="zstd", row_group_size=20000,
                   write_statistics=True)


def geo_crs(path) -> str | None:
    """The `geo` metadata CRS of a GeoParquet file, as "AUTHORITY:CODE".

    None means the file declares no CRS, which GeoParquet defines as
    OGC:CRS84 — already what we want, so nothing to reproject.
    """
    import json
    import pyarrow.parquet as pq
    raw = (pq.read_schema(path).metadata or {}).get(b"geo")
    if not raw:
        return None
    geo = json.loads(raw.decode())
    crs = geo.get("columns", {}).get(
        geo.get("primary_column", "geometry"), {}).get("crs")
    if crs is None:
        return None
    if isinstance(crs, str):          # e.g. "EPSG:3857", "OGC:CRS84"
        return crs
    ident = crs.get("id") or {}       # PROJJSON
    auth, code = ident.get("authority"), ident.get("code")
    return f"{auth}:{code}" if auth and code else None


# GeoParquet spellings that already mean WGS84 lon/lat.
WGS84 = {"OGC:CRS84", "EPSG:4326"}


def assert_lonlat(path) -> None:
    """Fail when a supposedly-WGS84 file holds coordinates that are not.

    This is the backstop for the whole CRS question. `gpio convert
    geoparquet` has been seen to drop a PROJJSON CRS it did not recognise
    (EPSG:6455 on lead-service-lines) while leaving the projected
    coordinates alone, so the file then *claims* CRS84 and lies. Tiles
    built from such a file come out empty, which is easy to miss. A range
    check on the coordinates cannot be fooled that way.
    """
    out = subprocess.run(
        ["duckdb", "-noheader", "-list", "-c",
         "INSTALL spatial; LOAD spatial; "
         "SELECT min(ST_XMin(geometry)), max(ST_XMax(geometry)), "
         "min(ST_YMin(geometry)), max(ST_YMax(geometry)) "
         f"FROM read_parquet('{path}') WHERE geometry IS NOT NULL"],
        capture_output=True, text=True)
    if out.returncode != 0 or not out.stdout.strip():
        return  # no geometry to judge (tabular, or all-null)
    xmin, xmax, ymin, ymax = (float(v) for v in out.stdout.strip().split("|"))
    if not (-180 <= xmin and xmax <= 180 and -90 <= ymin and ymax <= 90):
        raise RuntimeError(
            f"{path.name}: coordinates are not lon/lat after assembly "
            f"(x {xmin:.1f}..{xmax:.1f}, y {ymin:.1f}..{ymax:.1f}). The "
            "source CRS was probably dropped rather than reprojected.")


def to_4326(path, declared: str | None = None) -> str | None:
    """Reproject `path` to WGS84 in place unless it is already there.

    The city's ArcGIS services answer in their own native CRS — MO State
    Plane East (ESRI:102696) for the maps8/maps9 services, Web Mercator or
    Illinois East for others — and `portolan extract arcgis --raw` keeps
    whatever it is given. Tiles and every documented lon/lat query need
    WGS84, so normalize here rather than trusting the source.

    `declared` is the CRS read from the *staged source* before conversion.
    Pass it: the conversion step can lose a CRS it does not recognise, and
    then `path` claims CRS84 while holding projected coordinates. Returns
    the CRS it converted from, or None when nothing was needed.
    """
    src_crs = declared or geo_crs(path)
    if src_crs is None or src_crs in WGS84:
        return None
    tmp = path.parent / f".{path.stem}.4326.parquet"
    run(["gpio", "convert", "reproject", path, tmp,
         "-s", src_crs, "-d", "EPSG:4326"])
    tmp.replace(path)
    # `convert reproject` can drop the `geo` schema block. rename_geom
    # rebuilds it, but only for a column still named "geom"; a parquet
    # source already calls its column "geometry", so catch that here
    # instead of letting a geo-less file reach make_pmtiles.
    import pyarrow.parquet as pq
    if (pq.read_schema(path).metadata or {}).get(b"geo") is None:
        raise RuntimeError(
            f"{path.name}: reprojection from {src_crs} dropped the `geo` "
            "schema metadata; downstream tiling needs it")
    return src_crs


def rename_geom(path) -> None:
    """Rename gpio's shapefile geometry column "geom" to "geometry".

    Note: `gpio convert reproject` output can arrive without `geo` schema
    metadata; downstream (make_pmtiles, gpio geojson) requires it. If it is
    missing after the rename, rebuild a minimal GeoParquet 1.1 block."""
    import json as _json
    import pyarrow.parquet as pq
    t = pq.read_table(path)
    if "geom" not in t.schema.names:
        return
    t = t.rename_columns(["geometry" if n == "geom" else n
                          for n in t.schema.names])
    meta = dict(t.schema.metadata or {})
    if b"geo" in meta:
        geo = _json.loads(meta[b"geo"])
        if "geom" in geo.get("columns", {}):
            geo["columns"]["geometry"] = geo["columns"].pop("geom")
        if geo.get("primary_column") == "geom":
            geo["primary_column"] = "geometry"
    else:
        s = None
        # NB: the file on disk still has the pre-rename column name "geom"
        for inner in (f"SELECT ST_GeomFromWKB(geom) g FROM read_parquet('{path}')",
                      f"SELECT geom g FROM read_parquet('{path}')"):
            stats = subprocess.run(
                ["duckdb", "-json", "-c",
                 "INSTALL spatial; LOAD spatial; "
                 "SELECT min(ST_XMin(g)) a, min(ST_YMin(g)) b, "
                 "max(ST_XMax(g)) c, max(ST_YMax(g)) d, "
                 "list(DISTINCT ST_GeometryType(g))::VARCHAR gt "
                 f"FROM ({inner})"],
                capture_output=True, text=True)
            if stats.returncode == 0 and stats.stdout.strip():
                s = _json.loads(stats.stdout)[0]
                break
        if s is None:
            raise RuntimeError(f"geometry stats failed for {path}: {stats.stderr[-200:]}")
        gtypes = sorted({("Multi" + x.strip().upper().replace("MULTI", "").title()
                          if "MULTI" in x.upper() else x.strip().title())
                         for x in s["gt"].strip("[]").split(",")})
        geo = {"version": "1.1.0", "primary_column": "geometry",
               "columns": {"geometry": {
                   "encoding": "WKB", "geometry_types": gtypes, "crs": None,
                   "bbox": [s["a"], s["b"], s["c"], s["d"]],
                   "covering": {"bbox": {
                       "xmin": ["bbox", "xmin"], "ymin": ["bbox", "ymin"],
                       "xmax": ["bbox", "xmax"], "ymax": ["bbox", "ymax"]}}}}}
    meta[b"geo"] = _json.dumps(geo).encode()
    t = t.replace_schema_metadata(meta)
    pq.write_table(t, path, compression="zstd", row_group_size=20000,
                   write_statistics=True)


def prepare_csb(dest: Path) -> None:
    """Merge the per-year 311 CSVs into one WGS84 CSV.

    Web-Mercator SRX/SRY become lon/lat; points outside the buffered city
    boundary (requires catalog/city-boundary to be assembled first) are
    nulled but their rows kept. Reads the per-year CSVs the fetch step
    unpacked into staging/csb-311-requests/data/csb/ and normalizes their
    mixed encodings (utf-8 / cp1252) here, the same way the permit families
    are handled above — nothing upstream of this writes csb-merged.csv.
    """
    data = dest.parent
    src_dir = data / "csb"
    if not src_dir.is_dir():
        raise RuntimeError(f"no unpacked 311 CSVs at {src_dir}; run fetch first")
    norm = data / "csb-utf8"
    norm.mkdir(exist_ok=True)
    years = sorted(src_dir.glob("*.csv"))
    if not years:
        raise RuntimeError(f"no per-year CSVs under {src_dir}")
    for fcsv in years:
        raw = fcsv.read_bytes()
        try:
            txt = raw.decode("utf-8")
        except UnicodeDecodeError:
            txt = raw.decode("cp1252", errors="replace")
        (norm / fcsv.name).write_text(txt, encoding="utf-8")
    print(f"  ↻ csb-311-requests: normalized {len(years)} yearly CSVs")
    merged = norm / "*.csv"
    boundary = CATALOG / coll_rel("city-boundary") / "city-boundary.parquet"
    if not boundary.exists():
        raise RuntimeError("assemble city-boundary before csb-311-requests")
    run(["duckdb", "-c", f"""
        INSTALL spatial; LOAD spatial;
        CREATE TEMP TABLE city AS
          SELECT ST_Buffer(geometry, 0.005) g FROM '{boundary}';
        COPY (
          SELECT * EXCLUDE (SRX, SRY, lon, lat),
            CASE WHEN keep THEN round(lon, 7) END AS lon,
            CASE WHEN keep THEN round(lat, 7) END AS lat
          FROM (
            SELECT *, lon IS NOT NULL AND lat IS NOT NULL
                   AND ST_Contains((SELECT g FROM city), ST_Point(lon, lat)) AS keep
            FROM (
              SELECT *,
                CASE WHEN TRY_CAST(SRX AS DOUBLE) IS NOT NULL AND TRY_CAST(SRY AS DOUBLE) IS NOT NULL AND TRY_CAST(SRX AS DOUBLE) <> 0
                     THEN ST_X(ST_Transform(ST_Point(TRY_CAST(SRX AS DOUBLE), TRY_CAST(SRY AS DOUBLE)), 'EPSG:3857', 'EPSG:4326', always_xy := true)) END AS lon,
                CASE WHEN TRY_CAST(SRX AS DOUBLE) IS NOT NULL AND TRY_CAST(SRY AS DOUBLE) IS NOT NULL AND TRY_CAST(SRX AS DOUBLE) <> 0
                     THEN ST_Y(ST_Transform(ST_Point(TRY_CAST(SRX AS DOUBLE), TRY_CAST(SRY AS DOUBLE)), 'EPSG:3857', 'EPSG:4326', always_xy := true)) END AS lat
              FROM read_csv('{merged}', header=true, all_varchar=true,
                            union_by_name=true, filename=false)
            )
          )
        ) TO '{dest}' (HEADER);
    """])


def find_extract_parquet(coll_id: str) -> Path:
    hits = sorted(p for p in (STAGING / "extracts" / coll_id).rglob("*.parquet")
                  if not p.name.endswith("_filtered.parquet"))
    if not hits:
        raise FileNotFoundError(f"no extracted parquet for {coll_id}")
    if len(hits) > 1:
        raise RuntimeError(f"multiple parquets for {coll_id}: {hits}")
    return hits[0]


def static_source_file(coll_id: str) -> Path:
    """Locate the usable source file among downloaded/unpacked statics."""
    data = STAGING / coll_id / "data"
    # 311 requests ship as per-year CSVs with mixed encodings; fetch step
    # normalizes and merges them into one UTF-8 CSV.
    if coll_id == "csb-311-requests":
        return data / "csb-merged.csv"
    for pattern in ("*.geojson", "*.shp", "*.dbf", "*.csv"):
        hits = sorted(data.rglob(pattern))
        # Ignore macOS zip cruft
        hits = [h for h in hits if "__MACOSX" not in str(h)]
        if hits:
            return hits[0]
    raise FileNotFoundError(f"no usable source file under {data}")


def assemble(coll_id: str) -> dict:
    src_def = SOURCES[coll_id]
    out_dir = CATALOG / coll_rel(coll_id)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{coll_id}.parquet"

    # Permit families ship as per-year CSVs with mixed encodings — normalize
    # and merge, then plain tabular parquet.
    MULTI_CSV = {"electrical-permits", "mechanical-permits",
                 "plumbing-permits", "occupancy-permits"}
    if coll_id in MULTI_CSV:
        data = STAGING / coll_id / "data"
        src_dir = next(d for d in data.iterdir() if d.is_dir())
        norm = data / "utf8"
        norm.mkdir(exist_ok=True)
        for fcsv in sorted(src_dir.glob("*.csv")):
            raw = fcsv.read_bytes()
            try:
                txt = raw.decode("utf-8")
            except UnicodeDecodeError:
                txt = raw.decode("cp1252", errors="replace")
            (norm / fcsv.name).write_text(txt, encoding="utf-8")
        run(["duckdb", "-c",
             f"COPY (SELECT * FROM read_csv('{norm}/*.csv', union_by_name=true, "
             f"all_varchar=true)) TO '{out}' "
             "(FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 20000)"])
        n = subprocess.run(
            ["duckdb", "-noheader", "-list", "-c", f"SELECT count(*) FROM '{out}'"],
            capture_output=True, text=True).stdout.strip()
        return {"rows": int(n), "tabular": True,
                "source_file": f"{len(list(norm.glob('*.csv')))} yearly CSVs merged"}

    # Tornado Assistance (FEMA DR-4877 IHP registrations): curate OpenFEMA's
    # ~100-field schema down to the analytically useful columns (see the long
    # sources.py comment for the full rationale) and decode the two coded
    # text columns using FEMA's own data dictionary
    # (fema.gov/openfema-data-page/individuals-and-households-program-valid-
    # registrations-v2) rather than shipping bare codes. No PII: the public
    # registrations feed carries no applicant name/address — city/zip and a
    # block-group-level geocode are the finest location on offer, and FEMA's
    # own dictionary confirms every kept field is a count, amount, flag, or
    # coded category, never free text.
    if coll_id == "tornado-assistance":
        raw = STAGING / coll_id / "data" / "tornado-assistance.jsonl"
        run(["duckdb", "-c", f"""
            COPY (
              SELECT
                id, disasterNumber,
                -- A naive TIMESTAMP cast of an ISO "...Z" string silently
                -- applies the session's local time zone (measured
                -- 2026-12-13 on this host: America/Chicago, shifting the
                -- one declarationDate 5 hours into the *previous* day).
                -- Cast through TIMESTAMPTZ -> UTC wall clock instead.
                TRY_CAST(declarationDate AS TIMESTAMPTZ) AT TIME ZONE 'UTC'
                  AS declarationDate,
                county, fips, censusGeoid, censusYear,
                damagedCity, damagedZipCode, grossIncome,
                ownRent,
                CASE ownRent WHEN 'O' THEN 'Owner' WHEN 'R' THEN 'Renter'
                     ELSE NULL END AS ownRent_desc,
                residenceType,
                CASE residenceType
                  WHEN 'A' THEN 'Apartment' WHEN 'B' THEN 'Boat'
                  WHEN 'C' THEN 'Condo' WHEN 'H' THEN 'House/Duplex'
                  WHEN 'M' THEN 'Mobile Home' WHEN 'N' THEN 'Non-Traditional'
                  WHEN 'O' THEN 'Other' WHEN 'TH' THEN 'Townhouse'
                  WHEN 'T' THEN 'Travel Trailer'
                  WHEN 'ALF' THEN 'Assisted Living Facility'
                  WHEN 'MIL' THEN 'Military Housing'
                  WHEN 'CD' THEN 'College Dorm'
                  WHEN 'CF' THEN 'Correctional Facility'
                  ELSE NULL END AS residenceType_desc,
                homeOwnersInsurance, floodInsurance,
                ihpEligible, ihpAmount, haAmount, onaAmount,
                habitabilityRepairsRequired, destroyed,
                roofDamage, rpfvl, ppfvl,
                rentalAssistanceEligible, rentalAssistanceAmount,
                tsaCheckedIn
              FROM read_json_auto('{raw}')
            ) TO '{out}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 20000)
        """])
        n = subprocess.run(
            ["duckdb", "-noheader", "-list", "-c", f"SELECT count(*) FROM '{out}'"],
            capture_output=True, text=True).stdout.strip()
        return {"rows": int(n), "tabular": True,
                "source_file": str(raw.relative_to(ROOT))}

    # Mortgage Lending (HMDA LAR): merge the four filing-year CSVs (2022-2025,
    # chosen for Census-tract-vintage consistency with acs-tracts — see
    # sources.py) and curate the public LAR's 99-column schema down to the
    # equity-relevant subset: derived single-category race/ethnicity/sex,
    # the loan/application action and its decode, denial reasons, loan and
    # tract economics. No applicant-identifying fields exist in the public
    # LAR at all.
    if coll_id == "mortgage-lending":
        data = STAGING / coll_id / "data"
        cols = ("activity_year, lei, state_code, county_code, census_tract, "
               "conforming_loan_limit, derived_loan_product_type, "
               "derived_dwelling_category, derived_ethnicity, derived_race, "
               "derived_sex, action_taken, "
               "CASE action_taken "
               "  WHEN '1' THEN 'Loan originated' "
               "  WHEN '2' THEN 'Application approved but not accepted' "
               "  WHEN '3' THEN 'Application denied' "
               "  WHEN '4' THEN 'Application withdrawn by applicant' "
               "  WHEN '5' THEN 'File closed for incompleteness' "
               "  WHEN '6' THEN 'Purchased loan' "
               "  WHEN '7' THEN 'Preapproval request denied' "
               "  WHEN '8' THEN 'Preapproval request approved but not accepted' "
               "  ELSE NULL END AS action_taken_desc, "
               "purchaser_type, preapproval, loan_type, loan_purpose, "
               "lien_status, loan_amount, loan_to_value_ratio, interest_rate, "
               "rate_spread, hoepa_status, property_value, occupancy_type, "
               "income, debt_to_income_ratio, applicant_age, "
               "\"co-applicant_age\", applicant_age_above_62, "
               "\"denial_reason-1\", \"denial_reason-2\", \"denial_reason-3\", "
               "\"denial_reason-4\", tract_population, "
               "tract_minority_population_percent, "
               "ffiec_msa_md_median_family_income, "
               "tract_to_msa_income_percentage, tract_owner_occupied_units, "
               "tract_one_to_four_family_homes")
        run(["duckdb", "-c", f"""
            COPY (
              SELECT {cols}
              FROM read_csv('{data}/*.csv', union_by_name=true, all_varchar=true)
            ) TO '{out}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 20000)
        """])
        n = subprocess.run(
            ["duckdb", "-noheader", "-list", "-c", f"SELECT count(*) FROM '{out}'"],
            capture_output=True, text=True).stdout.strip()
        return {"rows": int(n), "tabular": True,
                "source_file": f"{len(list(data.glob('*.csv')))} yearly CSVs merged"}

    # Demolition permits: the city publishes no bulk file for this dataset,
    # only the live stlcitypermits.com feed (a ~30-day snapshot of
    # pending/recent applications — see sources.py). One JSON array, straight
    # to tabular parquet; the join to parcels (ProjectHandle -> HANDLE) is
    # what gives it a map layer (tools/make_joined_pmtiles.py).
    if coll_id == "demolition-permits":
        data = STAGING / coll_id / "data"
        raw = data / src_def["url"].rsplit("/", 1)[-1]
        run(["duckdb", "-c",
             f"COPY (SELECT * FROM read_json_auto('{raw}')) TO '{out}' "
             "(FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 20000)"])
        n = subprocess.run(
            ["duckdb", "-noheader", "-list", "-c", f"SELECT count(*) FROM '{out}'"],
            capture_output=True, text=True).stdout.strip()
        return {"rows": int(n), "tabular": True,
                "source_file": "stlcitypermits.com live API (JSON)"}

    # Building inspections / housing conservation inspections: same shape as
    # demolition-permits above — one JSON array from the live stlcitypermits
    # API, straight to tabular parquet. Both are rolling ~30-day snapshots
    # (see sources.py); the join to parcels (ProjectHandle -> HANDLE) is what
    # gives them a map layer (tools/make_joined_pmtiles.py).
    if coll_id in ("building-inspections", "housing-conservation-inspections"):
        data = STAGING / coll_id / "data"
        raw = data / src_def["url"].rsplit("/", 1)[-1]
        run(["duckdb", "-c",
             f"COPY (SELECT * FROM read_json_auto('{raw}')) TO '{out}' "
             "(FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 20000)"])
        n = subprocess.run(
            ["duckdb", "-noheader", "-list", "-c", f"SELECT count(*) FROM '{out}'"],
            capture_output=True, text=True).stdout.strip()
        return {"rows": int(n), "tabular": True,
                "source_file": "stlcitypermits.com live API (JSON)"}

    # Vacant buildings: the only working distribution, GetVacantBuildingOverview,
    # answers a JSON *object* keyed by parcel handle (not an array of rows like
    # every other stlcitypermits feed here) — {"<handle>": {mo, vmin, vmaj,
    # csb, unpd}, ...}. Promote each key to a ParcelHandle column before
    # writing rows, so the result is an ordinary table the rest of the
    # pipeline can treat like any other (joins to parcels on ParcelHandle ->
    # HANDLE, tools/make_joined_pmtiles.py).
    if coll_id == "vacant-buildings":
        import json as _json
        data = STAGING / coll_id / "data"
        raw = data / src_def["url"].rsplit("/", 1)[-1]
        obj = _json.loads(raw.read_text())
        jl = data / "vacant-buildings-rows.jsonl"
        with open(jl, "w") as f:
            for handle, rec in obj.items():
                f.write(_json.dumps({"ParcelHandle": handle, **rec}) + "\n")
        run(["duckdb", "-c",
             f"COPY (SELECT * FROM read_json_auto('{jl}')) TO '{out}' "
             "(FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 20000)"])
        n = subprocess.run(
            ["duckdb", "-noheader", "-list", "-c", f"SELECT count(*) FROM '{out}'"],
            capture_output=True, text=True).stdout.strip()
        return {"rows": int(n), "tabular": True,
                "source_file": "stlcitypermits.com live API (JSON object "
                               "keyed by parcel handle, promoted to rows)"}

    # Building permits: the portal has no bulk file or API at all for this
    # dataset (see sources.py) — the fetch step scraped the portal's own
    # "by neighborhood" dashboard table into a clean CSV. One row per
    # neighborhood, already aggregated by the city; tabular parquet as-is.
    if coll_id == "building-permits":
        data = STAGING / coll_id / "data"
        csv = data / "building-permits-by-neighborhood.csv"
        run(["duckdb", "-c",
             f"COPY (SELECT * FROM read_csv('{csv}', header=true)) TO '{out}' "
             "(FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 20000)"])
        n = subprocess.run(
            ["duckdb", "-noheader", "-list", "-c", f"SELECT count(*) FROM '{out}'"],
            capture_output=True, text=True).stdout.strip()
        return {"rows": int(n), "tabular": True,
                "source_file": str(csv.relative_to(ROOT))}

    # Animal bites carry Web-Mercator SRX/SRY like the 311 data — promote to
    # points, nulling coordinates outside the buffered city boundary.
    if coll_id == "animal-bites":
        data = STAGING / coll_id / "data"
        boundary = CATALOG / coll_rel("city-boundary") / "city-boundary.parquet"
        prepped = data / "animal-bites-4326.csv"
        run(["duckdb", "-c", f"""
            INSTALL spatial; LOAD spatial;
            CREATE TEMP TABLE city AS
              SELECT ST_Buffer(geometry, 0.005) g FROM '{boundary}';
            COPY (
              SELECT * EXCLUDE (SRX, SRY, lon, lat),
                CASE WHEN keep THEN round(lon, 7) END AS lon,
                CASE WHEN keep THEN round(lat, 7) END AS lat
              FROM (
                SELECT *, lon IS NOT NULL AND lat IS NOT NULL
                       AND ST_Contains((SELECT g FROM city), ST_Point(lon, lat)) AS keep
                FROM (
                  SELECT *,
                    CASE WHEN TRY_CAST(SRX AS DOUBLE) IS NOT NULL AND TRY_CAST(SRY AS DOUBLE) IS NOT NULL AND TRY_CAST(SRX AS DOUBLE) <> 0
                         THEN ST_X(ST_Transform(ST_Point(TRY_CAST(SRX AS DOUBLE), TRY_CAST(SRY AS DOUBLE)), 'EPSG:3857', 'EPSG:4326', always_xy := true)) END AS lon,
                    CASE WHEN TRY_CAST(SRX AS DOUBLE) IS NOT NULL AND TRY_CAST(SRY AS DOUBLE) IS NOT NULL AND TRY_CAST(SRX AS DOUBLE) <> 0
                         THEN ST_Y(ST_Transform(ST_Point(TRY_CAST(SRX AS DOUBLE), TRY_CAST(SRY AS DOUBLE)), 'EPSG:3857', 'EPSG:4326', always_xy := true)) END AS lat
                  FROM read_csv('{data}/ANIMAL_BITES.csv', header=true, all_varchar=true)
                )
              )
            ) TO '{prepped}' (HEADER);
        """])
        run(["ogr2ogr", "-f", "Parquet", out, prepped, "-nln", coll_id,
             "-oo", "X_POSSIBLE_NAMES=lon", "-oo", "Y_POSSIBLE_NAMES=lat",
             "-oo", "KEEP_GEOM_COLUMNS=NO",
             "-oo", "AUTODETECT_TYPE=YES", "-oo", "EMPTY_STRING_AS_NULL=YES",
             "-a_srs", "EPSG:4326"] + GEO_LCO)
        restore_stats(out)
        n = subprocess.run(
            ["duckdb", "-noheader", "-list", "-c", f"SELECT count(*) FROM '{out}'"],
            capture_output=True, text=True).stdout.strip()
        return {"rows": int(n), "tabular": False,
                "source_file": "data/ANIMAL_BITES.csv"}

    # Parcels history: five era shapefiles merged with an `era` column.
    if coll_id == "parcels-history":
        data = STAGING / coll_id / "data"
        parts = []
        for shp in sorted(data.rglob("*.shp")):
            if "__MACOSX" in str(shp):
                continue
            m = None
            for seg in str(shp).split("/"):
                if "parcels_" in seg:
                    m = seg.split("parcels_")[-1].replace(".zip", "")
            era = m or shp.stem
            era_pq = data / f"era_{era}.parquet"
            run(["ogr2ogr", "-f", "Parquet", era_pq, shp, "-nln", "p",
                 "-t_srs", "EPSG:4326", "-lco", "COMPRESSION=ZSTD"])
            parts.append((era, era_pq))
        selects = " UNION ALL BY NAME ".join(
            f"SELECT *, '{era}' AS era FROM '{p}'" for era, p in parts)
        merged = data / "history_merged.parquet"
        run(["duckdb", "-c",
             f"INSTALL spatial; LOAD spatial; COPY ({selects}) TO '{merged}' "
             "(FORMAT PARQUET, COMPRESSION ZSTD)"])
        run(["gpio", "convert", "geoparquet", merged, out, "--overwrite"])
        tmp_sorted = out.parent / f".{out.stem}.sorted.parquet"
        run(["gpio", "sort", "hilbert", out, tmp_sorted])
        tmp_sorted.replace(out)
        rename_geom(out)
        restore_stats(out)
        n = subprocess.run(
            ["duckdb", "-noheader", "-list", "-c", f"SELECT count(*) FROM '{out}'"],
            capture_output=True, text=True).stdout.strip()
        return {"rows": int(n), "tabular": False,
                "source_file": f"{len(parts)} era shapefiles merged"}

    # Crime: SLMPD NIBRS CSVs merged; Latitude/Longitude are WGS84 already.
    if coll_id == "crime":
        data = STAGING / coll_id / "data"
        norm = data / "utf8"
        norm.mkdir(exist_ok=True)
        for fcsv in sorted((data / "csv").glob("*.csv")):
            raw = fcsv.read_bytes()
            try:
                txt = raw.decode("utf-8")
            except UnicodeDecodeError:
                txt = raw.decode("cp1252", errors="replace")
            (norm / fcsv.name).write_text(txt, encoding="utf-8")
        boundary = CATALOG / coll_rel("city-boundary") / "city-boundary.parquet"
        prepped = data / "crime-4326.csv"
        run(["duckdb", "-c", f"""
            INSTALL spatial; LOAD spatial;
            CREATE TEMP TABLE city AS
              SELECT ST_Buffer(geometry, 0.005) g FROM '{boundary}';
            COPY (
              -- The bulk 2021-2023 file writes ISO dates; the monthly files
              -- write m/d/Y h:M:S AM/PM. Normalize both to ISO here, or
              -- ogr2ogr's autodetect types the column off the ISO rows and
              -- nulls every US-format one (that lost 48% of the dates).
              SELECT * EXCLUDE (Latitude, Longitude, lon, lat, IncidentDate),
                COALESCE(
                  TRY_CAST(IncidentDate AS DATE),
                  TRY_CAST(TRY_STRPTIME(IncidentDate,
                                        '%m/%d/%Y %I:%M:%S %p') AS DATE)
                ) AS IncidentDate,
                CASE WHEN keep THEN round(lon, 7) END AS lon,
                CASE WHEN keep THEN round(lat, 7) END AS lat
              FROM (
                SELECT *, lon IS NOT NULL AND lat IS NOT NULL
                       AND ST_Contains((SELECT g FROM city), ST_Point(lon, lat)) AS keep
                FROM (
                  SELECT *, TRY_CAST(Longitude AS DOUBLE) AS lon,
                            TRY_CAST(Latitude AS DOUBLE) AS lat
                  FROM read_csv('{norm}/*.csv', union_by_name=true, all_varchar=true)
                )
              )
            ) TO '{prepped}' (HEADER);
        """])
        run(["ogr2ogr", "-f", "Parquet", out, prepped, "-nln", coll_id,
             "-oo", "X_POSSIBLE_NAMES=lon", "-oo", "Y_POSSIBLE_NAMES=lat",
             "-oo", "KEEP_GEOM_COLUMNS=NO",
             "-oo", "AUTODETECT_TYPE=YES", "-oo", "EMPTY_STRING_AS_NULL=YES",
             "-a_srs", "EPSG:4326"] + GEO_LCO)
        restore_stats(out)
        n = subprocess.run(
            ["duckdb", "-noheader", "-list", "-c", f"SELECT count(*) FROM '{out}'"],
            capture_output=True, text=True).stdout.strip()
        return {"rows": int(n), "tabular": False,
                "source_file": "slmpd NIBRS CSVs merged"}

    # Street permits: single CSV with cp1252 bytes — normalize then tabular.
    if coll_id == "street-permits":
        data = STAGING / coll_id / "data"
        raw = (data / "street-permits.csv").read_bytes()
        try:
            txt = raw.decode("utf-8")
        except UnicodeDecodeError:
            txt = raw.decode("cp1252", errors="replace")
        norm = data / "street-permits-utf8.csv"
        norm.write_text(txt, encoding="utf-8")
        run(["duckdb", "-c",
             f"COPY (SELECT * FROM read_csv('{norm}', header=true, all_varchar=true)) "
             f"TO '{out}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 20000)"])
        n = subprocess.run(
            ["duckdb", "-noheader", "-list", "-c", f"SELECT count(*) FROM '{out}'"],
            capture_output=True, text=True).stdout.strip()
        return {"rows": int(n), "tabular": True, "source_file": "data/street-permits.csv"}

    # Property taxes: the assessor's Access DB — export the primary Prcl table.
    if coll_id == "property-taxes":
        data = STAGING / coll_id / "data"
        mdb = next(data.rglob("prcl.mdb"))
        with open(data / "Prcl.csv", "w") as f:
            subprocess.run(["mdb-export", str(mdb), "Prcl"], stdout=f, check=True)
        run(["duckdb", "-c",
             f"COPY (SELECT * FROM read_csv('{data}/Prcl.csv', header=true)) "
             f"TO '{out}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 20000)"])
        n = subprocess.run(
            ["duckdb", "-noheader", "-list", "-c", f"SELECT count(*) FROM '{out}'"],
            capture_output=True, text=True).stdout.strip()
        return {"rows": int(n), "tabular": True,
                "source_file": str(mdb.relative_to(ROOT))}

    # Property sales ship as an Access MDB: export the PrclSale table with
    # the MDB's own CdSaleType lookup joined in (source-faithful decode).
    if coll_id == "property-sales":
        data = STAGING / coll_id / "data"
        mdb = data / "prclsale.mdb"
        if not mdb.exists():
            run(["unzip", "-o", data / "prclsale.zip", "-d", data])
        for t in ("PrclSale", "CdSaleType"):
            with open(data / f"{t}.csv", "w") as f:
                subprocess.run(["mdb-export", str(mdb), t], stdout=f, check=True)
        run(["duckdb", "-c", f"""
            COPY (
              SELECT s.*, t.Descr AS SaleTypeDescr
              FROM read_csv('{data}/PrclSale.csv', header=true) s
              LEFT JOIN read_csv('{data}/CdSaleType.csv', header=true) t USING (SaleType)
            ) TO '{out}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 20000)
        """])
        n = subprocess.run(
            ["duckdb", "-noheader", "-list", "-c", f"SELECT count(*) FROM '{out}'"],
            capture_output=True, text=True).stdout.strip()
        return {"rows": int(n), "tabular": True, "source_file": str(mdb.relative_to(ROOT))}

    # Multi-layer services (bike infrastructure, tornado damage, flood
    # controls…) become one collection: merge the layers with a source_layer
    # column carrying each layer's title.
    n_parts = len([p for p in (STAGING / "extracts" / coll_id).rglob("*.parquet")
                   if not p.name.endswith(("_filtered.parquet", "_merged.parquet"))
                   and p.name != "bike_merged.parquet"]) if src_def["type"] == "arcgis" else 0
    if n_parts > 1:
        parts = sorted(p for p in (STAGING / "extracts" / coll_id).rglob("*.parquet")
                       if not p.name.endswith(("_filtered.parquet", "_merged.parquet"))
                       and p.name != "bike_merged.parquet")
        selects = " UNION ALL BY NAME ".join(
            f"SELECT *, '{p.parent.name.replace('_', ' ').title()}' AS source_layer "
            f"FROM '{p}' WHERE geometry IS NOT NULL AND NOT ST_IsEmpty(geometry)"
            for p in parts)
        merged = STAGING / "extracts" / coll_id / f"{coll_id.replace(chr(45), chr(95))}_merged.parquet"
        run(["duckdb", "-c",
             f"INSTALL spatial; LOAD spatial; COPY ({selects}) TO '{merged}' "
             "(FORMAT PARQUET, COMPRESSION ZSTD)"])
        run(["gpio", "convert", "geoparquet", merged, out, "--overwrite"])
        restore_stats(out)
        city_style = STAGING / "extracts" / coll_id / "styles" / "city-renderer.json"
        if city_style.exists():
            (out_dir / "styles").mkdir(exist_ok=True)
            shutil.copy(city_style, out_dir / "styles" / "city-renderer.json")
        n = subprocess.run(
            ["duckdb", "-noheader", "-list", "-c", f"SELECT count(*) FROM '{out}'"],
            capture_output=True, text=True).stdout.strip()
        return {"rows": int(n), "tabular": False,
                "source_file": f"{len(parts)} layers merged"}

    # Overture, census and GTFS extracts arrive as one staged parquet per
    # collection (tools/fetch_overture.py, tools/fetch_census.py,
    # tools/fetch_gtfs.py) and take the same parquet→gpio path as
    # single-layer ArcGIS extracts: convert, Hilbert sort, restore stats. A
    # geometry-less parquet (lodes-commutes) is picked up by the tabular
    # sniff below.
    if src_def["type"] in ("arcgis", "overture", "census", "gtfs"):
        src = find_extract_parquet(coll_id)
    else:
        src = static_source_file(coll_id)

    # Area schools: NCES public (ArcGIS Hub CSV) + private (PSS zipped CSV)
    # school files, merged into one union schema with a shared level/grade
    # vocabulary. Built directly with DuckDB spatial — ST_Point from each
    # source's own lon/lat columns — the same "duckdb geometry into a fresh
    # parquet, then let the generic gpio/hilbert/restore_stats path below
    # take it from there" pattern lra-property and msd-cso-areas use for
    # their own filtered parquet (keeps `enrollment` a real integer and
    # `city` a real boolean instead of round-tripping them through CSV
    # text, the way the ogr2ogr-from-CSV collections like animal-bites do).
    #
    # Level classification (shared by both sources, grade-span based, not a
    # blind copy of either source's own level label — see AGENTS.md):
    # 'combined' when the lowest grade is PK/K and the highest is >= grade 7
    # (the task's own examples, K-8 and PK-12 — this is what catches the
    # many parochial K-8s). Otherwise: public falls back to its own
    # SCHOOL_LEVEL (Secondary folded into 'high'); private falls back to
    # LEVEL (3-way elementary/high/combined) or, when ungraded
    # (LOGR2024=1), LEVEL2's coarser 3-way label.
    #
    # Grade decode (codebook2023_24.pdf, LOGR2024/HIGR2024): 1=ungraded
    # (-> NULL), 2=PK, 3=KG, 4=transitional kindergarten, 5=transitional
    # first grade, 6..17=grades 1..12 (code - 5). TK and T1 have no place
    # in the PK/K/1-12 vocabulary this collection publishes; TK maps to PK
    # and T1 to K as the nearest adjacent band — a researched judgment
    # call, documented here and in AGENTS.md, not an invented fact. Rare:
    # 3 of 154 filtered private rows.
    if coll_id == "area-schools":
        data = STAGING / coll_id / "data"
        pub_csv = data / "public_school_characteristics.csv"
        priv_csv = data / "pss2324" / "pss2324_pu.csv"
        merged = data / "area-schools-merged.parquet"
        run(["duckdb", "-c", f"""
            INSTALL spatial; LOAD spatial;
            COPY (
              WITH pub AS (
                SELECT
                  trim(SCH_NAME) AS name,
                  'public' AS type,
                  CASE WHEN GSLO IN ('PK','KG') AND
                            (CASE GSHI WHEN 'PK' THEN -1 WHEN 'KG' THEN 0
                                  ELSE TRY_CAST(GSHI AS INT) END) >= 7
                       THEN 'combined'
                       WHEN lower(SCHOOL_LEVEL) = 'secondary' THEN 'high'
                       ELSE lower(SCHOOL_LEVEL)
                  END AS level,
                  CASE GSLO WHEN 'PK' THEN 'PK' WHEN 'KG' THEN 'K'
                       ELSE CAST(TRY_CAST(GSLO AS INT) AS VARCHAR) END AS grade_low,
                  CASE GSHI WHEN 'PK' THEN 'PK' WHEN 'KG' THEN 'K'
                       ELSE CAST(TRY_CAST(GSHI AS INT) AS VARCHAR) END AS grade_high,
                  TRY_CAST(MEMBER AS INT) AS enrollment,
                  NCESSCH AS source_id,
                  CNTY AS county_fips,
                  (CNTY = '29510') AS city,
                  SCHOOL_LEVEL AS school_level_source,
                  '2024-25' AS vintage,
                  ST_Point(TRY_CAST(LONCOD AS DOUBLE), TRY_CAST(LATCOD AS DOUBLE)) AS geometry
                FROM read_csv('{pub_csv}', all_varchar=true)
                WHERE CNTY IN ('29189','29510') AND STATUS = '1'
              ),
              priv_decode AS (
                SELECT *,
                  CASE LOGR2024 WHEN '1' THEN NULL WHEN '2' THEN 'PK' WHEN '3' THEN 'K'
                       WHEN '4' THEN 'PK' WHEN '5' THEN 'K'
                       ELSE CAST(TRY_CAST(LOGR2024 AS INT) - 5 AS VARCHAR) END AS grade_low,
                  CASE HIGR2024 WHEN '1' THEN NULL WHEN '2' THEN 'PK' WHEN '3' THEN 'K'
                       WHEN '4' THEN 'PK' WHEN '5' THEN 'K'
                       ELSE CAST(TRY_CAST(HIGR2024 AS INT) - 5 AS VARCHAR) END AS grade_high,
                  CASE LOGR2024 WHEN '1' THEN NULL WHEN '2' THEN -1 WHEN '3' THEN 0
                       WHEN '4' THEN -1 WHEN '5' THEN 0
                       ELSE TRY_CAST(LOGR2024 AS INT) - 5 END AS grade_low_rank,
                  CASE HIGR2024 WHEN '1' THEN NULL WHEN '2' THEN -1 WHEN '3' THEN 0
                       WHEN '4' THEN -1 WHEN '5' THEN 0
                       ELSE TRY_CAST(HIGR2024 AS INT) - 5 END AS grade_high_rank
                FROM read_csv('{priv_csv}', all_varchar=true)
                WHERE PSTABB = 'MO' AND PCNTY IN ('189','510')
              ),
              priv AS (
                SELECT
                  trim(PINST) AS name,
                  'private' AS type,
                  CASE
                    WHEN grade_low_rank IS NOT NULL AND grade_low_rank <= 0
                         AND grade_high_rank >= 7 THEN 'combined'
                    WHEN grade_low_rank IS NULL THEN
                      CASE LEVEL2 WHEN '1' THEN 'elementary' WHEN '2' THEN 'high'
                           WHEN '3' THEN 'combined' END
                    WHEN LEVEL = '3' THEN 'combined'
                    WHEN LEVEL = '2' THEN 'high'
                    WHEN grade_high_rank <= 5 THEN 'elementary'
                    WHEN grade_low_rank >= 4 AND grade_high_rank <= 8 THEN 'middle'
                    ELSE 'elementary'
                  END AS level,
                  grade_low, grade_high,
                  TRY_CAST(NUMSTUDS AS INT) AS enrollment,
                  PPIN AS source_id,
                  '29' || PCNTY AS county_fips,
                  (PCNTY = '510') AS city,
                  CASE LEVEL2 WHEN '1' THEN 'Elementary/Middle'
                       WHEN '2' THEN 'Secondary/High'
                       WHEN '3' THEN 'Combined/Other' END AS school_level_source,
                  '2023-24' AS vintage,
                  ST_Point(TRY_CAST(LONGITUDE24 AS DOUBLE), TRY_CAST(LATITUDE24 AS DOUBLE)) AS geometry
                FROM priv_decode
              )
              SELECT * FROM pub UNION ALL BY NAME SELECT * FROM priv
            ) TO '{merged}' (FORMAT PARQUET, COMPRESSION ZSTD);
        """])
        src = merged

    # 311 requests carry Web-Mercator SRX/SRY columns — promote to points.
    # The fetch step writes csb-4326.csv: encodings normalized, years merged,
    # coords reprojected to WGS84, and points outside the buffered city
    # boundary nulled (rows kept). lon/lat feed the geometry and are dropped.
    if coll_id == "csb-311-requests":
        src = STAGING / coll_id / "data" / "csb-4326.csv"
        if not src.exists():
            prepare_csb(src)
        cmd = ["ogr2ogr", "-f", "Parquet", out, src, "-nln", coll_id,
               "-oo", "X_POSSIBLE_NAMES=lon", "-oo", "Y_POSSIBLE_NAMES=lat",
               "-oo", "KEEP_GEOM_COLUMNS=NO",
               "-oo", "AUTODETECT_TYPE=YES", "-oo", "EMPTY_STRING_AS_NULL=YES",
               "-a_srs", "EPSG:4326"] + GEO_LCO
        run(cmd)
        restore_stats(out)
        n_check = subprocess.run(
            ["duckdb", "-noheader", "-list", "-c", f"SELECT count(*) FROM '{out}'"],
            capture_output=True, text=True).stdout.strip()
        return {"rows": int(n_check), "tabular": False, "source_file": str(src.relative_to(ROOT))}

    is_tabular = src.suffix in (".dbf", ".csv")
    if not is_tabular and src.suffix == ".parquet":
        # ArcGIS tables arrive as geometry-less parquet
        import pyarrow.parquet as _pq
        names = _pq.read_schema(src).names
        is_tabular = "geometry" not in names and "geom" not in names

    # The SLDC "LRA Inventory" service layer carries every city parcel with
    # an LRA yes/no flag; the LRA inventory is the flagged subset — filter
    # the extract before conversion (plain column filter keeps WKB + geo
    # metadata intact for gpio).
    if coll_id == "lra-property":
        filtered = src.parent / "lra_filtered.parquet"
        # Rehydrate WKB to a GEOMETRY column so duckdb writes proper
        # GeoParquet metadata that gpio can read.
        # LOAD spatial so duckdb reads/writes the geometry column as GEOMETRY
        # with GeoParquet metadata (without it, geometry degrades to BLOB).
        run(["duckdb", "-c",
             "INSTALL spatial; LOAD spatial; "
             f"COPY (SELECT * FROM '{src}' WHERE LRA = 'YES') TO '{filtered}' "
             "(FORMAT PARQUET, COMPRESSION ZSTD)"])
        src = filtered

    # Missouri DNR's CSO_Areas service carries five statewide jurisdictions'
    # combined-sewer extents (MSD, Macon, Kansas City, St. Joseph...); this
    # catalog only mirrors the one relevant to St. Louis. Same filter-before-
    # conversion pattern as lra-property above, keyed on CA_NAME instead.
    if coll_id == "msd-cso-areas":
        filtered = src.parent / "msd_cso_filtered.parquet"
        run(["duckdb", "-c",
             "INSTALL spatial; LOAD spatial; "
             f"COPY (SELECT * FROM '{src}' "
             "WHERE CA_NAME = 'Metropolitan St. Louis Sewer District') "
             f"TO '{filtered}' (FORMAT PARQUET, COMPRESSION ZSTD)"])
        src = filtered

    if is_tabular:
        run(["gpio", "convert", "geoparquet", src, out, "--overwrite",
             "--allow-no-geometry", "--skip-hilbert"])
    else:
        # Read the staged source's CRS before converting — the conversion
        # can drop one it does not recognise (see to_4326).
        staged_crs = geo_crs(src) if src.suffix == ".parquet" else None
        run(["gpio", "convert", "geoparquet", src, out, "--overwrite"])
        # Normalize the CRS before anything depends on the coordinates:
        # city shapefiles ship in MO State Plane East, and the ArcGIS
        # services answer in their own native CRS too (see to_4326).
        was = to_4326(out, staged_crs)
        if was:
            print(f"  ↻ {coll_id}: reprojected {was} → EPSG:4326")
        # gpio names shapefile geometry "geom" — rename to "geometry" for
        # cross-catalog consistency, rebuilding the `geo` block if the
        # reprojection dropped it.
        if src.suffix == ".shp":
            rename_geom(out)
        # gpio's parquet→parquet convert does not re-order rows, and a
        # reprojection does not either; guarantee Hilbert ordering
        # explicitly, in the final CRS (spec PTL-DAT-006).
        if src.suffix == ".parquet" or was:
            tmp_sorted = out.parent / f".{out.stem}.sorted.parquet"
            run(["gpio", "sort", "hilbert", out, tmp_sorted])
            tmp_sorted.replace(out)
        restore_stats(out)
        assert_lonlat(out)

    # Lead service lines: bake the service's own coded-value domains into
    # *_desc columns so styles and legends read as names, not codes.
    if coll_id == "lead-service-lines":
        mat = {0: "Unknown", 81: "Asbestos Cement", 83: "Cast Iron",
               84: "Copper", 88: "Ductile Iron", 89: "Galvanized Pipe",
               93: "Polyethylene", 94: "Polyvinyl Chloride", 109: "Lead",
               110: "Brass"}
        st = {0: "Unknown", 1: "Lead", 2: "Non-Lead",
              3: "Galvanized Requiring Replacement"}
        def case(col, dom):
            whens = " ".join(f"WHEN {k} THEN '{v}'" for k, v in dom.items())
            return f"CASE {col} {whens} ELSE 'Unknown' END"
        tmp_d = out.parent / f".{out.stem}.decoded.parquet"
        run(["duckdb", "-c",
             "INSTALL spatial; LOAD spatial; "
             f"COPY (SELECT *, {case('utilmaterial', mat)} AS utilmaterial_desc, "
             f"{case('custmaterial', mat)} AS custmaterial_desc, "
             f"{case('utilstatus', st)} AS utilstatus_desc, "
             f"{case('custstatus', st)} AS custstatus_desc "
             f"FROM '{out}') TO '{tmp_d}' "
             "(FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 20000)"])
        # duckdb writes GeoParquet 1.0 without covering stats — re-run the
        # gpio conversion to restore a spec-conformant file.
        tmp_g = out.parent / f".{out.stem}.gpio.parquet"
        run(["gpio", "convert", "geoparquet", tmp_d, tmp_g, "--overwrite"])
        tmp_g.replace(out)
        tmp_d.unlink(missing_ok=True)
        restore_stats(out)

    # Carry the extracted city renderer style along, if there is one
    city_style = STAGING / "extracts" / coll_id / "styles" / "city-renderer.json"
    if city_style.exists():
        styles_dir = out_dir / "styles"
        styles_dir.mkdir(exist_ok=True)
        shutil.copy(city_style, styles_dir / "city-renderer.json")

    n = subprocess.run(
        ["duckdb", "-noheader", "-list", "-c", f"SELECT count(*) FROM '{out}'"],
        capture_output=True, text=True,
    ).stdout.strip()
    return {"rows": int(n), "tabular": is_tabular, "source_file": str(src.relative_to(ROOT))}


def main() -> int:
    only = set(sys.argv[1:])
    failures = []
    for coll_id in SOURCES:
        if only and coll_id not in only:
            continue
        try:
            info = assemble(coll_id)
            print(f"✓ {coll_id}: {info['rows']} rows"
                  f"{' (tabular)' if info['tabular'] else ''}  ← {info['source_file']}")
        except Exception as e:  # noqa: BLE001
            failures.append(coll_id)
            print(f"✗ {coll_id}: {e}")
    if failures:
        print(f"\nFAILED: {', '.join(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
