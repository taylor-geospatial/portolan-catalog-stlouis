#!/usr/bin/env python3
"""Write .portolan/metadata.yaml for the catalog root and every collection.

Descriptions come verbatim from the city's dataset pages
(docs/portal-descriptions.json, scraped from the portal) — nothing invented.
The portal publishes no explicit data license, so license is "other" with
license_url pointing at each dataset's portal page.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from sources import SOURCES, SOURCE_FILES, coll_rel, linkify, source_files

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "catalog"
DESCRIPTIONS = json.loads((ROOT / "docs" / "portal-descriptions.json").read_text())
# Overture collections get their own description file — wording drawn from
# Overture's documentation plus the not-city-data demonstration paragraph.
DESCRIPTIONS.update(json.loads(
    (ROOT / "docs" / "overture-descriptions.json").read_text()))
# Census-family descriptions — wording drawn from the Census Bureau, LEHD,
# CDC and Mapping Inequality's own documentation, same never-invent rule.
DESCRIPTIONS.update(json.loads(
    (ROOT / "docs" / "census-descriptions.json").read_text()))
# Metro Transit (GTFS) descriptions — wording drawn from Metro's own
# developer-resources page and the GTFS specification, same never-invent rule.
DESCRIPTIONS.update(json.loads(
    (ROOT / "docs" / "transit-descriptions.json").read_text()))

CONTACT = 'contact:\n  name: "Chris Holmes"\n  email: "cholmes@9eo.org"\n'

ROOT_YAML = f"""\
title: "City of St. Louis Open Data (Cloud-Native Mirror)"
description: |
  Cloud-native mirror of 53 datasets from the
  [City of St. Louis open data portal](https://www.stlouis-mo.gov/data/),
  the city's public ArcGIS servers, and its
  [ArcGIS Online organization](https://stlcity.maps.arcgis.com/): about 6.6
  million features as GeoParquet and PMTiles with STAC metadata, organized
  into 12 topic catalogs. Alongside the city's own data, 10 collections
  tagged `overture` carry St. Louis extracts of the
  [Overture Maps Foundation](https://overturemaps.org/) global datasets —
  buildings, transportation, places, addresses, and more — and a
  `demographics` catalog carries six federal and third-party collections
  (American Community Survey 2020–2024 with margins of error, LODES jobs
  and commute flows, 1930s HOLC redlining grades, CDC PLACES health
  estimates). Two more, `transit-stops` and `transit-routes`, are derived
  from the static GTFS feed that Bi-State Development Agency dba Metro
  publishes for Metro Transit — bus and MetroLink service across the
  bi-state region, so they reach well past the city line. Together they
  demonstrate how a city catalog can blend in other locally relevant open
  data. Explore it in the
  [St. Louis data browser](https://research.taylorgeospatial.org/stlouis-data-browser/),
  [browse the files on Source Cooperative](https://source.coop/tge-labs/st-louis-open-data-mirror),
  or query any file directly with DuckDB — no download needed. Not an
  official city service.
{CONTACT}license: "other"
license_url: "https://www.stlouis-mo.gov/data/"
attribution: "City of St. Louis"
source_url: "https://www.stlouis-mo.gov/data/"
keywords: [st-louis, missouri, open-data, city-government, parcels, boundaries, cloud-native, geoparquet, stac, pmtiles]
processing_notes: |
  Mirrored from the City of St. Louis open data portal and the city's public
  ArcGIS REST services (maps6/maps8/maps9.stlouis-mo.gov). Source formats
  (ArcGIS layers, Shapefile, GeoJSON, CSV, DBF) converted to cloud-native
  GeoParquet and PMTiles.

  Every collection says where its data came from and what was done to it, in
  its own processing notes. Where the city serves a downloadable file, that
  file is published as a `source` asset pointing straight at stlouis-mo.gov,
  with the size and checksum of the bytes it served at sync time — so the
  original stays one click away and this mirror never becomes the only route
  to it. Where the origin is a live ArcGIS service there is no file to link,
  so it is recorded as a `via` link and the extraction command is written out
  in the collection's notes.

  The city publishes no explicit data license; see each dataset's page on the
  portal for its terms and context.
examples:
  - engine: duckdb
    description: "LRA-owned vacant lots per neighborhood, joining two collections remotely"
    code: |
      INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs;
      WITH lots AS (
        SELECT ST_Centroid(geometry) AS pt
        FROM 'https://data.source.coop/tge-labs/st-louis-open-data-mirror/housing/lra-property/lra-property.parquet'
        WHERE Usage ILIKE 'vacant lot')
      SELECT n.NHD_NAME, count(*) AS lra_vacant_lots
      FROM lots
      JOIN 'https://data.source.coop/tge-labs/st-louis-open-data-mirror/urban-development-and-planning/neighborhoods/neighborhoods.parquet' n
        ON ST_Intersects(lots.pt, n.geometry)
      GROUP BY 1 ORDER BY 2 DESC LIMIT 10;
"""


def yq(s: str) -> str:
    """YAML-safe double-quoted scalar."""
    return '"' + s.replace('\\', '\\\\').replace('"', '\\"') + '"'


BASE = "https://data.source.coop/tge-labs/st-louis-open-data-mirror"
BROWSE = "https://source.coop/tge-labs/st-louis-open-data-mirror"
BROWSER = "https://research.taylorgeospatial.org/stlouis-data-browser"

# The column that best summarizes each collection, for the generated
# quick-start example (fallback: plain preview).
EXAMPLE_COL = {
    "parcels": "Zoning", "zoning": "LAYER", "city-trees": "CONDITION",
    "csb-311-requests": '"GROUP"', "streets": "Class",
    "parks": "NEW_CLASS", "historic-districts": "DIS_TYPE",
    "tif-districts": "Incentive_Status", "lra-property": "Status",
    "community-improvement-districts": "Active",
    "special-business-districts": "Active", "wards": "NAME",
    "crime": "NIBRSCategory", "lead-service-lines": "utilstatus_desc",
    "market-value-analysis": "MVACluster", "vacancy-composite": "TOLEMI_DEF",
    "land-use": "SLUP_LATES", "forest-park-trees": "Condition",
    "neighborhood-organizations": "active", "floodplain": "FLD_ZONE",
    "historic-landmarks": "SITE_TYPE", "street-sweeping": "Day_Wk",
    "animal-bites": "ANIMAL_TYPE", "property-sales": "SaleTypeDescr",
    "property-taxes": "BillYear", "electrical-permits": "APPTYPE",
    "mechanical-permits": "APPTYPE", "plumbing-permits": "APPTYPE",
    "occupancy-permits": "APPTYPE", "street-permits": "TYPE",
    "demolition-permits": "CurrentResult", "building-permits": "Neighborhood",
    "building-inspections": "CurrentResult",
    "housing-conservation-inspections": "CurrentResult",
    "vacant-buildings": None,
    "msd-cso-areas": None,
    "election-results-nov-2024": "Contest_Title",
    "parcels-history": "era", "tornado-damage-2025": "efscale",
    "polling-places": "Early_Voting_Available",
    "business-licenses": None, "tax-sales": None,
    "overture-buildings": "subtype", "overture-transportation": "class",
    "overture-places": "basic_category", "overture-addresses": "postcode",
    "overture-divisions": "subtype", "overture-infrastructure": "subtype",
    "overture-land": "subtype", "overture-land-cover": "subtype",
    "overture-land-use": "subtype", "overture-water": "subtype",
    "acs-block-groups": None, "acs-tracts": None, "lodes-jobs": None,
    "lodes-commutes": "work_in_city", "holc-redlining": "grade",
    "cdc-places": None,
    "transit-stops": "modes", "transit-routes": "route_type_name",
    "tornado-assistance": "residenceType_desc",
    "mortgage-lending": "action_taken_desc",
}


def example_block(coll_id: str) -> str:
    from sources import coll_rel
    url = f"{BASE}/{coll_rel(coll_id)}/{coll_id}.parquet"
    col = EXAMPLE_COL.get(coll_id)
    if col:
        code = (f"INSTALL httpfs; LOAD httpfs;\n"
                f"SELECT {col}, count(*) AS n\n"
                f"FROM '{url}'\n"
                f"GROUP BY 1 ORDER BY 2 DESC LIMIT 10;")
        what = f"Count rows by {col.strip(chr(34))}, straight off the published file"
    else:
        code = (f"INSTALL httpfs; LOAD httpfs;\n"
                f"SELECT * FROM '{url}' LIMIT 5;")
        what = "Preview the first rows, straight off the published file"
    lines = ["examples:", "  - engine: duckdb",
             f"    description: {yq(what)}", "    code: |"]
    lines += [f"      {ln}" for ln in code.split("\n")]
    return "\n".join(lines)


# What actually happened to each dataset between the city's server and the
# published Parquet, beyond the common convert-and-tile. Anything that
# changed row counts, column values or coordinates has to be stated, or the
# mirror quietly misrepresents the city's data.
PROCESSING_EXTRA = {
    "parcels-history": "The five era archives were unpacked and concatenated "
        "into one collection with an added `era` column, so a parcel can be "
        "followed across the 1997-2020 series in a single query.",
    "crime": "The monthly files arrive in mixed encodings, so each was "
        "normalized to UTF-8 before they were merged into one table.",
    "csb-311-requests": "The yearly CSVs arrive in mixed UTF-8 and "
        "Windows-1252 and were normalized to UTF-8. Coordinates come as Web "
        "Mercator `SRX`/`SRY` columns and were reprojected to EPSG:4326; "
        "points falling outside the city were set to null rather than "
        "dropped, and the roughly 18,000 requests with no coordinates at all "
        "are kept as null-geometry rows so the counts still match the city's.",
    "property-taxes": "The Access database was unpacked and its `Prcl` table "
        "exported with `mdb-export` before conversion.",
    "property-sales": "The Access database was unpacked and its `PrclSale` "
        "table exported with `mdb-export`, then left-joined to the database's "
        "own `CdSaleType` lookup table so each sale carries a readable "
        "`SaleTypeDescr` instead of a bare code.",
    "street-permits": "The CSV arrives in Windows-1252 and was normalized to "
        "UTF-8.",
    "lra-property": "The SLDC service carries every parcel in the city, not "
        "just the LRA's; this collection is the `LRA = 'YES'` subset.",
    "lead-service-lines": "The service returns coded domain values; the "
        "material and status codes were decoded to their labels using the "
        "service's own domain definitions, alongside the raw codes.",
    "animal-bites": "The city geocodes these to addresses; a handful land "
        "well outside the city, so points were clipped to the city boundary "
        "with a small buffer.",
    "bike-infrastructure": "The service splits the network across five "
        "layers; all five were extracted and merged, with a `source_layer` "
        "column recording which one each feature came from.",
    "election-results-nov-2024": "This is a FeatureServer table rather than a "
        "map layer, so it was paged through `/query` with "
        "`returnGeometry=false` and written straight to Parquet.",
    "land-use": "This mirrors the 2025 Strategic Land Use Plan from the live "
        "service. The 2019 shapefile edition the portal still offers is "
        "linked as a source asset but is not what this collection contains.",
    "wards": "The city's Hosted ward FeatureServer carries only 10 of the 14 "
        "wards, so this collection is built from the portal's shapefile "
        "download, which has all 14.",
    "demolition-permits": "Unlike the other permit families, this dataset "
        "has no zip/CSV download on the portal — its dataset page lists "
        "only an API/Web Service distribution and three dashboard pages. "
        "The API (stlcitypermits.com) was fetched directly: a single JSON "
        "array, converted straight to Parquet. It is a live snapshot of "
        "currently pending and recently resolved applications (confirmed: "
        "every query parameter tried was ignored and the response stayed "
        "the same size), not a historical archive — there is no endpoint "
        "for the city's full demolition-permit history.",
    "building-permits": "This dataset has no zip/CSV download and no API "
        "at all — every one of its five portal distributions is an "
        "interactive HTML dashboard. The richest one, \"Building Permits "
        "By Neighborhood,\" already aggregates to one row per neighborhood "
        "with the city's own totals for 2021-2026 (its default range); that "
        "table was scraped verbatim (same technique as the `crime` "
        "collection's SLMPD index scrape) because there is no row-level "
        "permit data published anywhere for this dataset.",
    "building-inspections": "Unlike demolition-permits/building-permits, "
        "this dataset does have a working row-level API: "
        "GetExistingStructureInspections, fetched directly as a single "
        "JSON array. A sibling endpoint on the same dataset page documents "
        "itself as good for only a 90-day search, and every query "
        "parameter tried against this endpoint was ignored — it is a "
        "rolling recent-activity window (observed: the last ~30 days), "
        "not a historical archive of every complaint-based inspection.",
    "housing-conservation-inspections": "Same API family and the same "
        "live-snapshot caveat as building-inspections: "
        "GetHousingConservationInspections ignores every query parameter "
        "tried and returns a rolling ~30-day window, not a historical "
        "archive. This is genuinely row-level inspection data (address, "
        "parcel handle, violations, current result) — more than the "
        "district-level `HouseConsDist` code already on the parcels "
        "collection, which only says whether a parcel sits in a housing "
        "conservation district at all, not whether or when it was "
        "inspected.",
    "vacant-buildings": "The portal lists two distributions for this "
        "dataset; GetAllVacantBuildings timed out on every attempt (60s, "
        "300s, 500s) and was unusable. GetVacantBuildingOverview instead "
        "answers a JSON object keyed by parcel handle rather than an array "
        "of rows — each key was promoted to a `ParcelHandle` column before "
        "conversion. Unlike the inspection feeds above this is not a "
        "rolling date window: it is the Building Division's current "
        "per-parcel registry (9,162 parcels as of this sync), with no "
        "historical versioning. Several of its columns (`mo`, `vmin`, "
        "`vmaj`, `csb`, `unpd`) are undocumented abbreviations the source "
        "API gives no description for; their meanings here are inferred "
        "from observed value ranges and flagged as such in the column "
        "notes, not asserted as fact.",
}

# msd-cso-areas is not a city-portal dataset (see sources.py); its
# processing notes are built by a dedicated function rather than squeezed
# into the generic PROCESSING_EXTRA/processing_notes() path below, the same
# reasoning as the Overture/census/GTFS families getting their own
# *_processing_notes functions.
def msd_cso_processing_notes() -> str:
    from sources import MSD_CSO_SOURCE
    return (
        "Mirrored from Missouri Department of Natural Resources' own "
        f"statewide ArcGIS service ({MSD_CSO_SOURCE}), not from the City of "
        "St. Louis open data portal — this layer has no portal dataset "
        "page. The service carries one polygon per Missouri authority that "
        "operates a combined sewer system (five as of this sync: "
        "Metropolitan St. Louis Sewer District, Macon, Kansas City, "
        "St. Joseph); this collection keeps only the MSD feature "
        "(`CA_NAME = 'Metropolitan St. Louis Sewer District'`), filtered "
        "after extraction the same way lra-property keeps only its "
        "`LRA = 'YES'` subset.\n\n"
        "Extracted with the Portolan CLI like any city ArcGIS service:\n\n"
        "    portolan extract arcgis \\\n"
        f"      {MSD_CSO_SOURCE} --raw\n\n"
        "The service answers in NAD83 UTM Zone 15N (EPSG:26915); reprojected "
        "to WGS84 the same way as every other ArcGIS extract here "
        "(`to_4326` in tools/assemble.py). Nothing is clipped to the city "
        "line: MSD's combined-sewer area is larger than St. Louis city "
        "(it reaches into inner St. Louis County), the same reasoning the "
        "transit-stops/transit-routes collections use for not clipping "
        "Metro's bi-state network.\n\n"
        "Converted to GeoParquet with gpio — zstd compression, Hilbert row "
        "order, and a covering bbox column with row-group statistics — and "
        "tiled to PMTiles with tippecanoe. The source publishes no field "
        "descriptions beyond its own alias/domain metadata.")


# area-schools is not a city-portal dataset either, and unlike msd-cso-areas
# it merges TWO federal sources with different vintages into one union
# schema — its own dedicated function, not the generic msd_cso text.
def area_schools_processing_notes() -> str:
    from sources import (AREA_SCHOOLS_CODEBOOK, AREA_SCHOOLS_PSS_PAGE,
                         AREA_SCHOOLS_PSS_URL, AREA_SCHOOLS_PUBLIC_PAGE,
                         AREA_SCHOOLS_PUBLIC_URL)
    return (
        "Two NCES products, different vintages, merged into one union "
        "schema — not a city-portal dataset. Public schools: "
        f"[Public School Characteristics 2024-25]({AREA_SCHOOLS_PUBLIC_PAGE}) "
        "(NCES EDGE program, built on the Common Core of Data), filtered to "
        "`CNTY IN ('29189','29510') AND STATUS = '1'` (St. Louis city + "
        "county, open schools only) — 379 rows. Private schools: "
        f"[Private School Universe Survey (PSS) 2023-24]({AREA_SCHOOLS_PSS_PAGE}) "
        "public-use data (Institute of Education Sciences), filtered to "
        "`PSTABB = 'MO' AND PCNTY IN ('189','510')` — 154 rows. Downloaded "
        f"fresh from {AREA_SCHOOLS_PUBLIC_URL} and {AREA_SCHOOLS_PSS_URL} "
        "respectively (the dataset page's plain convenience links 400; the "
        "ArcGIS Hub export API is the one that serves bytes).\n\n"
        "`level` is derived, not copied from either source's own label: "
        "'combined' whenever the lowest grade is PK/K and the highest is "
        "grade 7 or above (catches the many parochial K-8 and PK-12 "
        "schools), otherwise the public SCHOOL_LEVEL (Secondary folded "
        "into 'high') or the private LEVEL/LEVEL2 fields. `grade_low`/"
        "`grade_high` are normalized to PK, K, or 1-12; the private side's "
        f"LOGR2024/HIGR2024 codes are decoded per [the codebook]"
        f"({AREA_SCHOOLS_CODEBOOK}) — transitional kindergarten and "
        "transitional first grade (3 of 154 rows) map to the nearest "
        "adjacent band, PK and K respectively, since this collection's "
        "grade vocabulary has no slot for them. `county_fips` is the "
        "county-equivalent FIPS (29510 St. Louis city, 29189 St. Louis "
        "County); `city` is true for 29510.\n\n"
        "Built directly with DuckDB's spatial extension — ST_Point from "
        "each source's own lon/lat columns — then converted to spec "
        "GeoParquet with gpio (zstd, Hilbert row order, covering bbox) and "
        "tiled to PMTiles with tippecanoe, the same path as every other "
        "point collection here. Both federal works are public domain under "
        "17 U.S.C. § 105; the license link points at the open-licenses "
        "page that statute citation resolves to.")


def tornado_assistance_processing_notes() -> str:
    from sources import FEMA_FIPS, OPENFEMA_IHP_BASE, OPENFEMA_IHP_DATASET_PAGE
    fips_list = " or ".join(f"fips eq '{f}'" for f in FEMA_FIPS)
    return (
        "Not a city-portal dataset: FEMA's OpenFEMA **v2** API "
        f"({OPENFEMA_IHP_DATASET_PAGE}) — v1 of this dataset 404s. Paged "
        "with OData `$filter`/`$top`/`$skip` ($top above 1000 is not "
        "honored by the server):\n\n"
        f"    {OPENFEMA_IHP_BASE}\n"
        f"      ?$filter=disasterNumber eq 4877 and ({fips_list})\n\n"
        "That one filter pulls BOTH St. Louis city (fips 29510, 14,716 "
        "rows) and St. Louis County (fips 29189, 1,483 rows) — the storm's "
        "damage path crossed the city/county line — 16,199 rows total "
        "(measured 2026-12-13; 112 more rows FEMA attaches to disaster "
        "4877 under some other county's fips are excluded).\n\n"
        "Curated from OpenFEMA's ~100-field schema to the columns "
        "documented in `table:columns`: declaration/geography, damage "
        "assessment (destroyed, habitabilityRepairsRequired, roofDamage, "
        "rpfvl/ppfvl), assistance amounts (ihpAmount/haAmount/onaAmount), "
        "insurance flags, and the applicant's ownRent/residenceType, "
        "decoded here from FEMA's own data dictionary into `_desc` "
        "columns alongside the raw codes. Registrations are already "
        "anonymized by FEMA — there is no applicant name, address, or "
        "free-text field anywhere in this source's ~100 columns, so "
        "nothing was dropped for privacy beyond the columns this mirror "
        "simply does not carry.\n\n"
        "`censusGeoid` is FEMA's own address-based geocode of the damaged "
        "dwelling — a 12-character Census Block Group GEOID — and "
        "disagrees with the applicant's self-reported `fips` for a real "
        "fraction of rows: of the 14,716 city (fips 29510) registrations, "
        "12,657 geocode into a city block group, 1,699 geocode into a "
        "St. Louis *County* block group (addresses near the city line), "
        "and 327 are FEMA's own `NO_INTERSECT` (no geocode at all). The "
        "`-joined` block-group aggregate (`tools/make_joined_pmtiles.py`) "
        "keys strictly on `censusGeoid` against `acs-block-groups`, which "
        "is scoped to the city, so county-geocoded and NO_INTERSECT rows "
        "are not part of that mapped aggregate — see AGENTS.md.\n\n"
        "Converted straight to Parquet with DuckDB (no geometry; this is a "
        "tabular source, the same reasoning as lodes-commutes). FEMA "
        "keeps refreshing this dataset's rows until the disaster closes "
        "out, so there is no checksummed `source` asset — see sources.py "
        "rule 3's reasoning for a live, filtered query endpoint — only a "
        f"`rel: via` link to {OPENFEMA_IHP_DATASET_PAGE}.")


def mortgage_lending_processing_notes() -> str:
    from sources import HMDA_FIELDS_PAGE, HMDA_YEARS, hmda_csv_url
    return (
        "Not a city-portal dataset: the FFIEC HMDA Data Browser's CSV "
        "export API, one static file per filing year "
        f"({hmda_csv_url(HMDA_YEARS[0])}, etc.). The endpoint 301-"
        "redirects — a plain GET that does not follow redirects returns a "
        "180-byte stub instead of the CSV (NOTES-data-findings.md); "
        "Python's urllib follows redirects by default, so this is "
        "fetched directly rather than through curl.\n\n"
        f"Years {HMDA_YEARS[0]}-{HMDA_YEARS[-1]} were merged, not the "
        "full 2019-2025 range evaluated: HMDA's `census_tract` switched "
        "from 2010-vintage to 2020-vintage Census tract numbering "
        "starting with the 2022 filing year (measured 2026-12-13: county "
        "29510's distinct tract set is IDENTICAL between 2022 and 2025; "
        "2019 and 2021 each differ from 2025 by 4 tracts renumbered in "
        "the 2020 Census). `acs-tracts` here is GENZ2024 (2020-vintage) "
        f"geometry, so {HMDA_YEARS[0]}-{HMDA_YEARS[-1]} is the "
        "tract-vintage-consistent range; shipping 2019-2021 too would "
        "silently mis-join those 4 tracts' loans onto the wrong "
        "(now-dissolved) tract polygons in the `-joined` aggregate.\n\n"
        "Curated from the public LAR's 99-column schema to the "
        "equity-relevant subset documented in `table:columns`: CFPB's own "
        "single-category `derived_race`/`derived_ethnicity`/`derived_sex` "
        "(not the raw 5-slot applicant_race-1..5/ethnicity-1..5 fields, "
        "which this collection drops), `action_taken` (decoded into "
        "`action_taken_desc` from FFIEC's own code list), denial reasons, "
        "and loan/tract economics. The public LAR carries no "
        "applicant-identifying field at all — no name, address, or exact "
        "age (`applicant_age` ships pre-banded, e.g. \"25-34\") — HMDA's "
        "own privacy-protection rules strip those before publication, so "
        "nothing was dropped here for privacy beyond the columns this "
        "mirror does not carry.\n\n"
        "Converted straight to Parquet with DuckDB (no geometry; `year` "
        "comes from `activity_year`). Each filing year's CSV is a fixed "
        "historical file once published, unlike OpenFEMA's live query "
        "above, so every year is a checksummed `source` asset. Field "
        "meanings are from FFIEC's own [LAR data fields documentation]"
        f"({HMDA_FIELDS_PAGE}).")


# Collections whose Parquet has no geometry of its own, and whose map layer is
# therefore built by running the documented join against a geometry
# collection (tools/make_joined_pmtiles.py).
JOIN_NOTE = {
    "property-taxes": ("parcels", "parcel id"),
    "property-sales": ("parcels", "parcel id"),
    "electrical-permits": ("parcels", "parcel handle"),
    "mechanical-permits": ("parcels", "parcel handle"),
    "plumbing-permits": ("parcels", "parcel handle"),
    "occupancy-permits": ("parcels", "parcel handle"),
    "demolition-permits": ("parcels", "parcel handle"),
    "building-permits": ("neighborhoods", "neighborhood name"),
    "street-permits": ("neighborhoods", "neighborhood name"),
    "election-results-nov-2024": ("election-precincts", "ward and precinct"),
    "building-inspections": ("parcels", "parcel handle"),
    "housing-conservation-inspections": ("parcels", "parcel handle"),
    "vacant-buildings": ("parcels", "parcel handle"),
    "tornado-assistance": ("acs-block-groups", "census block group GEOID"),
    "mortgage-lending": ("acs-tracts", "census tract GEOID"),
}


def format_phrase(coll_id: str) -> str:
    """"zipped Shapefile", "GeoJSON", ... — from the source file's own title."""
    for e in source_files(coll_id):
        if e["primary"] and "(" in e["title"]:
            return e["title"].rsplit("(", 1)[1].rstrip(")")
    return "portal download"


def overture_processing_notes(coll_id: str) -> str:
    from sources import OVERTURE_RELEASE, OVERTURE_S3
    src = SOURCES[coll_id]
    types = src["types"]
    globs = "\n".join(
        f"      {OVERTURE_S3}/theme={src['theme']}/type={t}/*.parquet"
        for t in types)
    paras = [
        f"Extracted from Overture Maps release {OVERTURE_RELEASE} with "
        f"DuckDB, reading the release's GeoParquet straight from Overture's "
        f"public S3 bucket:\n\n{globs}\n\nThe extract keeps every feature "
        f"that intersects the city-boundary collection's bbox "
        f"(-90.3205, 38.5320, -90.1663, 38.7743) — a rectangle, so the "
        f"Illinois shore of the Mississippi is included. Geometries that "
        f"cross the edge of the box are clipped to it (otherwise a feature "
        f"whose bounding box merely touches St. Louis arrives whole — the "
        f"full United States polygon, in the divisions theme's case). No "
        f"other filtering, and no columns were altered; Overture's own "
        f"`bbox` covering column was dropped and rebuilt during conversion."]
    if len(types) > 1:
        paras.append(
            f"The theme's {len(types)} feature types "
            f"({', '.join(types)}) are merged into one collection with an "
            f"`overture_type` column recording which type each feature is.")
    paras.append(
        "Converted to GeoParquet with gpio — zstd compression, Hilbert row "
        "order, and a covering bbox column with row-group statistics, so a "
        "spatial filter can skip most of the file over the network.")
    paras.append(
        "The PMTiles are not built by this mirror: the tiles asset points at "
        "Overture's own release-pinned global tiles for the "
        f"`{src['theme']}` theme — the tiles behind explore.overturemaps.org "
        "— served from Overture's public bucket. The styles here select just "
        "this collection's layers from them. The tiles cover the whole "
        "world, so zooming out shows global data even though the Parquet in "
        "this collection is only the St. Louis extract.")
    return "\n\n".join(paras)


def census_processing_notes(coll_id: str) -> str:
    from sources import ACS_SF, HOLC_PARQUET, LODES_BASE, LODES_YEAR, PLACES_API
    src = SOURCES[coll_id]
    dataset = src["dataset"]
    if dataset in ("acs-bg", "acs-tract"):
        level = ("block group" if dataset == "acs-bg" else "tract")
        return (
            f"Built from the ACS 2020–2024 5-year table-based Summary File "
            f"({ACS_SF}/data/5YRData/): each national table file is one row "
            f"per geography with estimate and margin of error side by side, "
            f"and St. Louis city's rows are the ones whose GEO_ID starts "
            f"with the city's FIPS code. No API key is involved — the Data "
            f"API now requires one, the summary file does not.\n\n"
            f"ACS jam values (sentinels like -666666666 for a median that "
            f"cannot be computed) were converted to nulls. Derived "
            f"percentages propagate margins of error using the Census "
            f"Bureau's own formulas from the ACS Accuracy of the Data "
            f"documentation: sums add in quadrature, proportions use the "
            f"subset formula with the ratio formula as fallback. Headline "
            f"columns carry a coefficient of variation (moe / 1.645 / "
            f"estimate). Every table line number used is checked against "
            f"the release's own table-shells file at fetch time, so a "
            f"vintage bump that moves a line fails loudly instead of "
            f"publishing a mislabeled column.\n\n"
            f"Geometries are the Census Bureau's 2024 cartographic boundary "
            f"{level}s (1:500,000), reprojected to EPSG:4326 with ogr2ogr, "
            f"filtered to county 510, and joined on GEOID. TIGER/Line was "
            f"deliberately not used: it extends {level}s into the "
            f"Mississippi river channel, the cartographic files clip to the "
            f"shoreline.\n\n"
            f"Converted to GeoParquet with gpio — zstd compression, Hilbert "
            f"row order, and a covering bbox column with row-group "
            f"statistics — and tiled to PMTiles with tippecanoe.")
    if dataset == "lodes-jobs":
        return (
            f"Built from LODES 8 Workplace Area Characteristics and "
            f"Residence Area Characteristics for Missouri, {LODES_YEAR} "
            f"({LODES_BASE}/wac/, {LODES_BASE}/rac/, segment S000, job type "
            f"JT00 — all jobs). Block-level counts were aggregated to block "
            f"groups by GEOID prefix (a block's block group is the first 12 "
            f"characters of its 15-character geocode) and joined to the "
            f"2024 cartographic boundary block groups. LODES omits blocks "
            f"with zero jobs, so absent means zero — every one of the "
            f"city's 314 block groups is present, zero-filled where LODES "
            f"has no rows.\n\nConverted to GeoParquet with gpio and tiled "
            f"to PMTiles with tippecanoe.")
    if dataset == "lodes-od":
        return (
            f"Built from the LODES 8 Origin-Destination files for Missouri, "
            f"{LODES_YEAR} ({LODES_BASE}/od/, main + auxiliary, job type "
            f"JT00). The main file covers workers who live and work in "
            f"Missouri; the auxiliary file adds workers living out of state "
            f"with jobs in Missouri, so Illinois-to-St.-Louis commutes are "
            f"included. Kept every block-to-block flow with either end in "
            f"St. Louis city and aggregated to block-group pairs by GEOID "
            f"prefix. St. Louis residents working outside Missouri are not "
            f"covered, per the LODES file structure.\n\nThis collection is "
            f"tabular (no geometry): join home_geoid or work_geoid to "
            f"acs-block-groups to map it.")
    if dataset == "holc":
        return (
            f"Extracted with DuckDB from the Mapping Inequality GeoParquet "
            f"mirrored on Source Cooperative ({HOLC_PARQUET}), keeping the "
            f"polygons where city = 'St. Louis' and state = 'MO' and the "
            f"source's own columns (grade, category, label, land-use flags, "
            f"original map fill color).\n\nConverted to GeoParquet with "
            f"gpio and tiled to PMTiles with tippecanoe.")
    return (
        f"Fetched from the CDC PLACES census-tract release via the Socrata "
        f"API ({PLACES_API}, dataset cwsq-ngmh) filtered to county FIPS "
        f"29510, then pivoted from one-row-per-measure to one-row-per-tract "
        f"with a value, lower and upper 95% confidence limit column per "
        f"measure. All rows are crude prevalence (the only value type CDC "
        f"publishes at tract level; the fetch asserts this). Joined to the "
        f"2024 cartographic boundary tracts on GEOID.\n\nConverted to "
        f"GeoParquet with gpio and tiled to PMTiles with tippecanoe.")


def gtfs_feed_info() -> dict:
    """The snapshot facts tools/fetch_gtfs.py recorded for the current feed.

    Absent on a clone that has not run the fetch yet, in which case the notes
    simply leave the feed identity out rather than guessing at it.
    """
    f = ROOT / "staging" / "gtfs-cache" / "feed-info.json"
    return json.loads(f.read_text()) if f.exists() else {}


def gtfs_processing_notes(coll_id: str) -> str:
    from sources import GTFS_DEV_PAGE, GTFS_FEED_URL, GTFS_SPEC
    src = SOURCES[coll_id]
    feed = gtfs_feed_info()
    paras = [
        f"Derived from Metro Transit's static "
        f"[General Transit Feed Specification]({GTFS_SPEC}) archive, "
        f"downloaded from the agency's "
        f"[developer-resources page]({GTFS_DEV_PAGE}) at {GTFS_FEED_URL} "
        f"(that URL redirects to gtfs.metrostlouis.org, which serves the "
        f"same bytes). GTFS is the one source format in this catalog that is "
        f"not already geospatial — a zip of CSVs with latitude and longitude "
        f"in two of its eight files — so the geometry here is built rather "
        f"than converted."]
    if feed:
        paras.append(
            f"The feed carries no `feed_info.txt`, so it publishes no "
            f"`feed_version`. This snapshot is identified instead by the "
            f"archive's ETag `{feed.get('etag', '')}` and sha2-256 "
            f"`{feed.get('sha256', '')}` ({feed.get('bytes', 0):,} bytes), "
            f"whose tables were last written {feed.get('built', '')}. Its "
            f"`calendar.txt` service window runs "
            f"{feed.get('service_start', '')} to "
            f"{feed.get('service_end', '')}. `Last-Modified` on this host is "
            f"not usable as a version: it reports the time of the request, so "
            f"it changes on every fetch while the bytes do not.")
    if src["dataset"] == "stops":
        paras.append(
            "Every row of `stops.txt` with usable coordinates becomes one "
            "Point from its `stop_lon`/`stop_lat`. The service columns are "
            "counted by joining `stop_times.txt` to `trips.txt` to "
            "`routes.txt`: `n_routes`, `n_bus_routes`, `n_rail_routes` and "
            "`routes_served` describe the distinct routes calling at the "
            "stop, and `modes` summarises the bus/rail mix. No stop was "
            "dropped and no attribute altered; the feed's own "
            "`stop_id`, `stop_code`, `stop_name`, `stop_desc` and "
            "`wheelchair_boarding` are carried through as published.")
    else:
        paras.append(
            "One LineString per (`route_id`, `direction_id`) pair. A GTFS "
            "feed has no route geometry: `shapes.txt` holds ordered points "
            "per `shape_id`, and `trips.txt` is what ties a shape to a route "
            "and direction. A direction commonly has several shapes "
            "(short-turns, deviations, construction reroutes), so one is "
            "picked as representative: the **longest** of the shapes the "
            "direction's trips use, measured after transforming to UTM zone "
            "15N (EPSG:26915), with ties broken by trip count and then by "
            "`shape_id` so the choice is reproducible. The longest rather "
            "than the most-used shape, so the published line covers the "
            "whole route instead of a short-turn variant; `n_shapes` records "
            "how many variants were set aside. Nothing is dissolved or "
            "merged, and the route's `routes.txt` attributes are carried "
            "through as published.")
    if feed:
        paras.append(
            f"`weekday_trips` counts trips scheduled on one reference "
            f"service date, {feed.get('reference_weekday', '')} — the first "
            f"Wednesday at least seven days after the feed's earliest "
            f"`calendar.txt` start date that no `calendar_dates.txt` "
            f"exception touches. The seven-day offset is deliberate: this "
            f"feed habitually carries the outgoing schedule's last week "
            f"beside the incoming one, and a reference day inside the first "
            f"week would count the schedule that is about to end. Service on "
            f"that date is resolved the way the specification says — the "
            f"`calendar.txt` weekly pattern and date range, then "
            f"`calendar_dates.txt` exceptions applied (type 2 removes a "
            f"service, type 1 adds one), which is what keeps Christmas and "
            f"New Year's Day out of the count. `trips_total` counts trips on "
            f"every service day in the feed instead, so a route record "
            f"belonging to the other schedule period is still visible there.")
    paras.append(
        "Converted to GeoParquet with gpio — zstd compression, Hilbert row "
        "order, and a covering bbox column with row-group statistics — and "
        "tiled to PMTiles with tippecanoe. Coordinates are checked against "
        "a St. Louis *metro* bounding box after derivation rather than the "
        "city's: Metro is a bi-state agency and its network crosses into "
        "Illinois, so nothing here is clipped to the city line.")
    paras.append(
        "The agency's own feed archive is published as a `source` asset on "
        "this collection, linked directly to metrostlouis.org — this mirror "
        "never becomes the only way to reach the original.")
    return "\n\n".join(paras)


def processing_notes(coll_id: str) -> str:
    src = SOURCES[coll_id]
    if src["type"] == "overture":
        return overture_processing_notes(coll_id)
    if src["type"] == "census":
        return census_processing_notes(coll_id)
    if src["type"] == "gtfs":
        return gtfs_processing_notes(coll_id)
    if coll_id == "area-schools":
        return area_schools_processing_notes()
    if coll_id == "tornado-assistance":
        return tornado_assistance_processing_notes()
    if coll_id == "mortgage-lending":
        return mortgage_lending_processing_notes()
    if src.get("external"):
        return msd_cso_processing_notes()
    origin = src.get("service") or src.get("url")
    paras = [
        f"Mirrored from the City of St. Louis open data portal "
        f"({src['portal_page']}). Nothing was added to the data and no "
        f"features were dropped except where noted below."
    ]
    if src["type"] == "arcgis":
        layers = f' --layers "{src["layers"]}"' if src.get("layers") else ""
        paras.append(
            "Extracted from the city's own ArcGIS REST service with the "
            "Portolan CLI:\n\n"
            f"    portolan extract arcgis \\\n      {origin}{layers} --raw\n\n"
            "That pages the service's `/query` endpoint for every feature, so "
            "this is the whole layer rather than the display-capped sample a "
            "browser request returns, and it carries across the service's "
            "field aliases. The service's own ESRI renderer was captured at "
            "the same time and is republished here as "
            "`styles/city-renderer.json`, so the map can be drawn in the "
            "city's own symbology.")
        paras.append(
            "The service publishes field aliases and coded-value domains "
            "but no field descriptions. The schema descriptions here come "
            "from those aliases and domains plus researched notes; a column "
            "without a description has no documentation at the source.")
    elif src.get("crime_scrape"):
        paras.append(
            f"SLMPD does not publish a single file or a service — it posts "
            f"one CSV per month on {origin}, and the portal's dataset page "
            f"just points there. The index is read and every CSV it links is "
            f"downloaded, so the mirror carries whatever months were "
            f"published at sync time.")
    else:
        paras.append(
            f"Downloaded from the city's portal: {origin} "
            f"({format_phrase(coll_id)}).")
    if coll_id in PROCESSING_EXTRA:
        paras.append(PROCESSING_EXTRA[coll_id])
    paras.append(
        "Converted to GeoParquet with gpio — zstd compression, Hilbert row "
        "order, and a covering bbox column with row-group statistics, so a "
        "spatial filter can skip most of the file over the network — and "
        "tiled to PMTiles with tippecanoe."
        if coll_id not in JOIN_NOTE else
        "Converted to Parquet with gpio (zstd), keeping the source's own "
        "columns. The city publishes this without geometry, so it stays that "
        "way here.")
    if coll_id in JOIN_NOTE:
        other, key = JOIN_NOTE[coll_id]
        paras.append(
            f"The map layer is a derived product: the PMTiles were built by "
            f"actually running the documented join against the `{other}` "
            f"collection on {key}, so the data can be mapped without anyone "
            f"having to run the join first. The Parquet is unjoined. The "
            f"exact query is in AGENTS.md.")
    if SOURCE_FILES.get(coll_id):
        paras.append(
            "The city's own file(s) are published as `source` assets on this "
            "collection, linked directly to stlouis-mo.gov — this mirror "
            "never becomes the only way to reach the original.")
    return "\n\n".join(paras)


def indent_block(key: str, text: str) -> str:
    lines = [f"{key}: |"]
    for para in text.split("\n"):
        lines.append(f"  {para}" if para else "")
    return "\n".join(lines)


OVERTURE_ATTRIBUTION_URL = "https://docs.overturemaps.org/attribution/"


def overture_yaml(coll_id: str) -> str:
    from sources import OVERTURE_S3, coll_rel
    src = SOURCES[coll_id]
    desc = DESCRIPTIONS[coll_id]["description"]
    linked = (f"{desc} Explore it in the [St. Louis data browser]"
              f"({BROWSER}/#/{coll_rel(coll_id)}/collection.json).")
    kw = ["overture", "overture-maps", src["theme"], "st-louis",
          "open-data"] + [t.replace("_", "-") for t in src["types"]]
    lines = [
        f"title: {yq(src['title'])}",
        f"description: {yq(linked)}",
        CONTACT.rstrip(),
        f"license: {yq(src['license'])}",
        f"license_url: {yq(OVERTURE_ATTRIBUTION_URL)}",
        'attribution: "Overture Maps Foundation"',
        f"source_url: {yq(OVERTURE_S3 + '/theme=' + src['theme'])}",
        f"keywords: [{', '.join(dict.fromkeys(kw))}]",
        indent_block("processing_notes", processing_notes(coll_id)),
        example_block(coll_id),
    ]
    return "\n".join(l for l in lines if l) + "\n"


CENSUS_KEYWORDS = {
    "acs-block-groups": ["census", "acs", "demographics", "income",
                         "poverty", "equity", "block-groups"],
    "acs-tracts": ["census", "acs", "demographics", "health-insurance",
                   "disability", "tracts"],
    "lodes-jobs": ["census", "lehd", "lodes", "jobs", "employment",
                   "block-groups"],
    "lodes-commutes": ["census", "lehd", "lodes", "commutes",
                       "origin-destination"],
    "holc-redlining": ["redlining", "holc", "mapping-inequality", "history",
                       "equity"],
    "cdc-places": ["cdc", "places", "health", "small-area-estimates",
                   "tracts"],
}

def census_source_url(dataset: str) -> str:
    from sources import ACS_SF, HOLC_PARQUET, LODES_BASE, PLACES_API
    return {
        "acs-bg": ACS_SF + "/data/5YRData/",
        "acs-tract": ACS_SF + "/data/5YRData/",
        "lodes-jobs": LODES_BASE,
        "lodes-od": LODES_BASE,
        "holc": HOLC_PARQUET,
        "places": PLACES_API,
    }[dataset]


def census_yaml(coll_id: str) -> str:
    from sources import coll_rel
    src = SOURCES[coll_id]
    desc = DESCRIPTIONS[coll_id]["description"]
    linked = (f"{desc} Explore it in the [St. Louis data browser]"
              f"({BROWSER}/#/{coll_rel(coll_id)}/collection.json).")
    kw = CENSUS_KEYWORDS[coll_id] + ["st-louis", "open-data"]
    lines = [
        f"title: {yq(src['title'])}",
        f"description: {yq(linked)}",
        CONTACT.rstrip(),
        f"license: {yq(src['license'])}",
        f"license_url: {yq(src['license_url'])}",
        f"attribution: {yq(src['attribution'])}",
        f"source_url: {yq(census_source_url(src['dataset']))}",
        f"keywords: [{', '.join(dict.fromkeys(kw))}]",
        indent_block("processing_notes", processing_notes(coll_id)),
        example_block(coll_id),
    ]
    return "\n".join(l for l in lines if l) + "\n"


GTFS_KEYWORDS = {
    "transit-stops": ["transit", "gtfs", "metro-transit", "bi-state",
                      "bus-stops", "metrolink", "public-transportation"],
    "transit-routes": ["transit", "gtfs", "metro-transit", "bi-state",
                       "bus-routes", "metrolink", "public-transportation"],
}


def gtfs_yaml(coll_id: str) -> str:
    from sources import coll_rel
    src = SOURCES[coll_id]
    desc = DESCRIPTIONS[coll_id]["description"]
    linked = (f"{desc} Explore it in the [St. Louis data browser]"
              f"({BROWSER}/#/{coll_rel(coll_id)}/collection.json).")
    kw = GTFS_KEYWORDS[coll_id] + ["st-louis", "open-data"]
    lines = [
        f"title: {yq(src['title'])}",
        f"description: {yq(linked)}",
        CONTACT.rstrip(),
        f"license: {yq(src['license'])}",
        f"license_url: {yq(src['license_url'])}",
        f"attribution: {yq(src['attribution'])}",
        f"source_url: {yq(src['url'])}",
        f"keywords: [{', '.join(dict.fromkeys(kw))}]",
        indent_block("processing_notes", processing_notes(coll_id)),
        example_block(coll_id),
    ]
    return "\n".join(l for l in lines if l) + "\n"


def collection_yaml(coll_id: str) -> str:
    src = SOURCES[coll_id]
    if src["type"] == "overture":
        return overture_yaml(coll_id)
    if src["type"] == "census":
        return census_yaml(coll_id)
    if src["type"] == "gtfs":
        return gtfs_yaml(coll_id)
    desc = DESCRIPTIONS.get(coll_id, {}).get("description", "")
    dept = src["department"]
    kw = ["st-louis", "missouri", "open-data"] + coll_id.split("-")
    from sources import coll_rel
    if src.get("external"):
        # Not a city-portal dataset (msd-cso-areas) — don't claim it was
        # mirrored from the city's portal or attribute it to a city dept.
        linked = (f"{linkify(desc)} Explore it in the "
                  f"[St. Louis data browser]({BROWSER}/#/{coll_rel(coll_id)}/collection.json).")
        attribution = src["attribution"]
        license_url = src["license_url"]
    else:
        linked = (f"{linkify(desc)} Mirrored from [the city's open data portal]"
                  f"({src['portal_page']}); explore it in the "
                  f"[St. Louis data browser]({BROWSER}/#/{coll_rel(coll_id)}/collection.json).")
        attribution = "City of St. Louis — " + dept
        license_url = src["portal_page"]
    lines = [
        f"title: {yq(src['title'])}",
        f"description: {yq(linked if desc else src['title'])}",
        CONTACT.rstrip(),
        'license: "other"',
        f"license_url: {yq(license_url)}",
        f"attribution: {yq(attribution)}",
        f"source_url: {yq(src.get('service') or src.get('url'))}",
        f"keywords: [{', '.join(dict.fromkeys(kw))}]",
        indent_block("processing_notes", processing_notes(coll_id)),
        example_block(coll_id),
    ]
    return "\n".join(l for l in lines if l) + "\n"


def main() -> None:
    # Collection ids on the command line restrict the run to them (and skip
    # the catalog root), the way fetch.py and assemble.py already do — adding
    # one collection should not have to rewrite sixty-nine metadata.yaml
    # files whose parquet may not even be on this clone.
    only = set(sys.argv[1:])
    d = CATALOG / ".portolan"
    d.mkdir(exist_ok=True)
    if not only:
        (d / "metadata.yaml").write_text(ROOT_YAML)
        print("✓ catalog root metadata.yaml")
    for coll_id in SOURCES:
        if only and coll_id not in only:
            continue
        cd = CATALOG / coll_rel(coll_id) / ".portolan"
        if not (CATALOG / coll_rel(coll_id)).exists():
            print(f"✗ missing collection dir: {coll_id}")
            continue
        cd.mkdir(exist_ok=True)
        (cd / "metadata.yaml").write_text(collection_yaml(coll_id))
        print(f"✓ {coll_id}")


if __name__ == "__main__":
    main()
