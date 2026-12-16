#!/usr/bin/env python3
"""Materialize join-derived PMTiles for tabular collections.

The catalog keeps parcel/precinct-joinable datasets as plain (non-geo)
Parquet — exactly what the source publishes — but each ships a PMTiles
visual built by actually performing the documented join, so the map shows
the data without anyone having to run the join themselves. AGENTS.md in
each collection spells out the same join for reproducing a GeoParquet /
GeoPackage / Shapefile.

Join modes:
  rows      — one feature per table row, geometry from the joined collection
  summary   — one feature per geometry, carrying per-geometry attributes
              that repeat across rows (e.g. precinct turnout)
  aggregate — one feature per geometry with a computed row count

Each join result is also installed as spec GeoParquet at
catalog/<rel>/<id>-joined.parquet. PORTO-FMT-062 requires the collection to
reference the GeoParquet its PMTiles are built from, so the joined file is
published next to the tiles rather than left in scratch.

Usage: python3 tools/make_joined_pmtiles.py [--no-tiles] [collection-id ...]
       --no-tiles rebuilds and installs the joined GeoParquet without
       re-running tippecanoe (tile bytes stay untouched).
"""

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from sources import coll_rel  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "catalog"
SCRATCH = ROOT / "staging" / "joined"

PERMIT_SELECT = ("t.HANDLE, t.APPTYPE, t.APPDESCRIPTION, "
                 "TRY_CAST(substr(t.ISSUEDATE, 1, 4) AS INT) AS PERMIT_YEAR, "
                 "TRY_CAST(t.ESTPROJECTCOST AS DOUBLE) AS ESTPROJECTCOST")

# Demolition permits carry no ISSUEDATE/ESTPROJECTCOST (it is a live
# stlcitypermits.com feed, not the per-year CSV the other permit families
# ship — see sources.py); PERMIT_YEAR is parsed from CurrentResultDate so the
# same permit_styles() year-stepped legend still applies, even though this
# feed only ever spans the last ~30 days of activity.
DEMOLITION_SELECT = (
    "t.ProjectHandle AS HANDLE, t.PermitID, t.ContractorCompanyName, "
    "t.ProjectAddress, t.ProjectNeighborhood, t.OwnerName, "
    "t.CurrentResult, t.CurrentResultDate, "
    "TRY_CAST(substr(t.CurrentResultDate::VARCHAR, 1, 4) AS INT) AS PERMIT_YEAR, "
    "t.DemolitionPermitTotalFee")

# The building-permits-by-neighborhood dashboard spells a few neighborhood
# names differently from the neighborhoods collection's own NHD_NAME
# (verified against the published collection): plural vs singular, a
# hyphen, and one dropped "The". Normalizing punctuation/case/space first
# resolves the rest; "Unknown"/"Unknown City"/"Outside of City" rows are the
# dashboard's own catch-alls for permits with no mapped neighborhood and are
# left unmatched on purpose.
BUILDING_NEIGHBORHOOD_ALIAS = """CASE t.Neighborhood
    WHEN 'Bellefontaine/Calvary Cemeteries' THEN 'Bellefontaine/Calvary Cemetery'
    WHEN 'Northampton' THEN 'North Hampton'
    WHEN 'The Greater Ville' THEN 'Greater Ville'
    ELSE t.Neighborhood END"""

JOINS = {
    "property-taxes": dict(
        mode="rows", right="parcels", dedupe_key="ParcelId",
        on="t.AsrParcelId = p.ParcelId",
        select="t.AsrParcelId, t.AsdTotal, t.AsdLand, t.AsdImprove, "
               "t.BillYear, t.OwnerName"),
    "property-sales": dict(
        mode="rows", right="parcels", dedupe_key="ParcelId", dedupe_extra="LANDAREA",
        on="t.AsrParcelId = p.ParcelId",
        select="t.AsrParcelId, t.SalePrice, t.SaleTypeDescr, "
               "TRY_CAST(substr(strptime(t.SaleDate, '%m/%d/%y %H:%M:%S')::VARCHAR, 1, 4) AS INT) AS SALE_YEAR, "
               "round(t.SalePrice / NULLIF(p.LANDAREA, 0), 2) AS PricePerSqFt"),
    "electrical-permits": dict(mode="rows", right="parcels", dedupe_key="HANDLE",
                               on="t.HANDLE = p.HANDLE", select=PERMIT_SELECT),
    "mechanical-permits": dict(mode="rows", right="parcels", dedupe_key="HANDLE",
                               on="t.HANDLE = p.HANDLE", select=PERMIT_SELECT),
    "plumbing-permits": dict(mode="rows", right="parcels", dedupe_key="HANDLE",
                             on="t.HANDLE = p.HANDLE", select=PERMIT_SELECT),
    "occupancy-permits": dict(mode="rows", right="parcels", dedupe_key="HANDLE",
                              on="t.HANDLE = p.HANDLE", select=PERMIT_SELECT),
    "demolition-permits": dict(mode="rows", right="parcels", dedupe_key="HANDLE",
                               on="t.ProjectHandle = p.HANDLE", select=DEMOLITION_SELECT),
    "building-inspections": dict(
        mode="rows", right="parcels", dedupe_key="HANDLE",
        on="t.ProjectHandle = p.HANDLE",
        select="t.ProjectHandle AS HANDLE, t.InspectionID, t.InspectionType, "
               "t.ProjectAddress, t.ProjectNeighborhood, t.OwnerName, "
               "t.CurrentResult, t.CurrentResultDate"),
    "housing-conservation-inspections": dict(
        mode="rows", right="parcels", dedupe_key="HANDLE",
        on="t.ProjectHandle = p.HANDLE",
        select="t.ProjectHandle AS HANDLE, t.InspectionID, t.InspectionType, "
               "t.ProjectAddress, t.ProjectNeighborhood, t.OwnerName, "
               "t.CurrentResult, t.CurrentResultDate"),
    "vacant-buildings": dict(
        mode="rows", right="parcels", dedupe_key="HANDLE",
        on="t.ParcelHandle = p.HANDLE",
        select="t.ParcelHandle AS HANDLE, t.mo, t.vmin, t.vmaj, t.csb, t.unpd"),
    "building-permits": dict(
        mode="rows", right="neighborhoods", dedupe_key="NHD_NAME",
        on=f"lower(regexp_replace({BUILDING_NEIGHBORHOOD_ALIAS}, '[^a-zA-Z0-9]', '', 'g')) = "
           f"lower(regexp_replace(p.NHD_NAME, '[^a-zA-Z0-9]', '', 'g'))",
        select="p.NHD_NAME, t.TotalNumber, t.TotalValue, t.AvgDaysToIssue"),
    "street-permits": dict(
        mode="aggregate", right="neighborhoods",
        on="t.NEIGHBORHOOD = p.NHD_NAME",
        select="p.NHD_NAME, count(*) AS n_permits"),
    # Block-group aggregate: attribute join on the FEMA geocode (censusGeoid)
    # against acs-block-groups' own GEOID — not spatial, so there is no
    # centroid-double-count risk here (that trap is specific to
    # holc-redlining, which carries no tract/BG key at all — see AGENTS.md).
    # County-geocoded and NO_INTERSECT rows have no match in acs-block-groups
    # (city-scoped) and are simply absent from this aggregate; see sources.py.
    "tornado-assistance": dict(
        mode="aggregate", right="acs-block-groups",
        on="t.censusGeoid = p.geoid", group="p.geoid, p.geometry",
        select="p.geoid, count(*) AS n_registrations, "
               "sum(t.ihpAmount) AS total_ihp_amount, "
               "count(*) FILTER (t.destroyed) AS n_destroyed, "
               "round(100.0 * count(*) FILTER (t.ownRent = 'O' AND NOT t.homeOwnersInsurance) "
               "/ NULLIF(count(*) FILTER (t.ownRent = 'O'), 0), 1) AS pct_uninsured_owners"),
    # Tract aggregate, one row per tract PER YEAR (2022-2025) — same
    # attribute-join reasoning as tornado-assistance above: census_tract is
    # an 11-digit GEOID, matched directly against acs-tracts.geoid.
    "mortgage-lending": dict(
        mode="aggregate", right="acs-tracts",
        on="t.census_tract = p.geoid",
        group="p.geoid, p.geometry, t.activity_year",
        select="p.geoid, t.activity_year AS year, "
               "count(*) FILTER (t.action_taken = '1') AS n_originations, "
               "count(*) FILTER (t.action_taken = '3') AS n_denials, "
               "round(100.0 * count(*) FILTER (t.action_taken = '3') / "
               "NULLIF(count(*) FILTER (t.action_taken IN ('1','3')), 0), 1) "
               "AS denial_rate_pct, "
               "median(TRY_CAST(t.loan_amount AS DOUBLE)) "
               "FILTER (t.action_taken = '1') AS median_loan_amount"),
    "election-results-nov-2024": dict(
        mode="summary", right="election-precincts",
        on="TRY_CAST(regexp_extract(t.F_Precinct, 'Ward (\\d+)', 1) AS INT) = "
           "TRY_CAST(regexp_extract(p.name, 'W (\\d+) P', 1) AS INT) AND "
           "TRY_CAST(regexp_extract(t.F_Precinct, 'Precinct (\\d+)', 1) AS INT) = "
           "TRY_CAST(regexp_extract(p.name, 'P (\\d+)', 1) AS INT)",
        select="p.name, any_value(t.Registered_Voters) AS Registered_Voters, "
               "any_value(t.Ballots_Cast) AS Ballots_Cast, "
               "TRY_CAST(any_value(t.Turnout_Percentage) AS DOUBLE) AS Turnout_Percentage, "
               "sum(t.Total_Votes) FILTER (t.Choice_Name LIKE '%HARRIS%') AS Pres_Harris, "
               "sum(t.Total_Votes) FILTER (t.Choice_Name LIKE '%TRUMP%') AS Pres_Trump, "
               "round(sum(t.Total_Votes) FILTER (t.Choice_Name LIKE '%HARRIS%') * 1.0 / "
               "NULLIF(sum(t.Total_Votes) FILTER (t.Choice_Name LIKE '%HARRIS%') + "
               "sum(t.Total_Votes) FILTER (t.Choice_Name LIKE '%TRUMP%'), 0), 4) "
               "AS Pres_Dem_TwoPartyShare",
        group="p.name, p.geometry"),
}


def install_spec_joined(coll_id: str, joined: Path) -> None:
    """Normalize the join result to spec GeoParquet inside the collection."""
    from assemble import restore_stats, run
    out = CATALOG / coll_rel(coll_id) / f"{coll_id}-joined.parquet"
    tmp = SCRATCH / f".{coll_id}-joined.spec.parquet"
    tmp_sorted = SCRATCH / f".{coll_id}-joined.sorted.parquet"
    run(["gpio", "convert", "geoparquet", str(joined), str(tmp)])
    run(["gpio", "sort", "hilbert", str(tmp), str(tmp_sorted)])
    restore_stats(tmp_sorted)
    tmp_sorted.replace(out)
    tmp.unlink(missing_ok=True)
    print(f"  ↳ {out.relative_to(ROOT)}: {out.stat().st_size/1e6:.1f} MB")


def make(coll_id: str, tiles: bool = True) -> None:
    spec = JOINS[coll_id]
    left = CATALOG / coll_rel(coll_id) / f"{coll_id}.parquet"
    right = CATALOG / coll_rel(spec["right"]) / f"{spec['right']}.parquet"
    SCRATCH.mkdir(parents=True, exist_ok=True)
    joined = SCRATCH / f"{coll_id}-joined.parquet"

    if spec["mode"] == "rows":
        # Parcels can repeat a join key (condo/sub-account rows share a
        # HANDLE) — dedupe to one geometry per key so the join cannot fan out.
        dk = spec.get("dedupe_key")
        extra = spec.get("dedupe_extra", "")
        extra_sel = "".join(f", any_value({c}) AS {c}" for c in extra.split(",") if c)
        right_rel = (f"(SELECT {dk}{extra_sel}, any_value(geometry) AS geometry "
                     f"FROM '{right}' GROUP BY {dk})" if dk else f"'{right}'")
        sql = (f"SELECT {spec['select']}, p.geometry FROM '{left}' t "
               f"JOIN {right_rel} p ON {spec['on']}")
    elif spec["mode"] == "aggregate":
        group = spec.get("group", "p.NHD_NAME, p.geometry")
        sql = (f"SELECT {spec['select']}, p.geometry FROM '{left}' t "
               f"JOIN '{right}' p ON {spec['on']} "
               f"GROUP BY {group}")
    else:  # summary
        sql = (f"SELECT {spec['select']}, p.geometry FROM '{left}' t "
               f"JOIN '{right}' p ON {spec['on']} GROUP BY {spec['group']}")

    run = subprocess.run(
        ["duckdb", "-c",
         f"INSTALL spatial; LOAD spatial; COPY ({sql}) TO '{joined}' "
         "(FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 20000)"],
        capture_output=True, text=True)
    if run.returncode != 0:
        raise RuntimeError(f"{coll_id} join: {run.stderr[-400:]}")

    counts = subprocess.run(
        ["duckdb", "-noheader", "-list", "-c",
         f"SELECT count(*) FROM '{joined}'"], capture_output=True, text=True)
    n_joined = int(counts.stdout.strip())
    n_left = int(subprocess.run(
        ["duckdb", "-noheader", "-list", "-c",
         f"SELECT count(*) FROM '{left}'"],
        capture_output=True, text=True).stdout.strip())

    install_spec_joined(coll_id, joined)
    if not tiles:
        print(f"✓ {coll_id}: {n_joined}/{n_left} rows joined (tiles kept)")
        return

    out = CATALOG / coll_rel(coll_id) / f"{coll_id}.pmtiles"
    tmp = CATALOG / coll_rel(coll_id) / f".{coll_id}.tmp.pmtiles"
    gpio = subprocess.Popen(["gpio", "convert", "geojson", str(joined)],
                            stdout=subprocess.PIPE)
    tc = subprocess.run(
        ["tippecanoe", "-P", "-q", "-o", str(tmp), "--force", "-l", coll_id,
         "-Z", "0", "-z", "15", "--maximum-tile-bytes=800000",
         "--drop-densest-as-needed", "--no-simplification-of-shared-nodes",
         "--attribution=City of St. Louis"],
        stdin=gpio.stdout, capture_output=True, text=True)
    gpio.stdout.close()
    gpio.wait()
    if tc.returncode != 0 or gpio.returncode != 0:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"{coll_id} tiles: {tc.stderr[-400:]}")
    tmp.replace(out)
    print(f"✓ {coll_id}: {n_joined}/{n_left} rows joined → "
          f"{out.stat().st_size/1e6:.1f} MB")


def main() -> int:
    args = sys.argv[1:]
    tiles = "--no-tiles" not in args
    only = {a for a in args if not a.startswith("--")}
    failed = []
    for coll_id in JOINS:
        if only and coll_id not in only:
            continue
        try:
            make(coll_id, tiles=tiles)
        except Exception as e:  # noqa: BLE001
            failed.append(coll_id)
            print(f"✗ {coll_id}: {e}")
    if failed:
        print("FAILED:", ", ".join(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
