#!/usr/bin/env python3
"""Generate AGENTS.md for the catalog root and every collection.

Structure: overview (portal text) → access (runnable DuckDB against the
published URL) → key fields → quirks → joins/related. The per-collection
NOTES below hold the human knowledge gathered during the build (profiling
results, join keys, source quirks); everything else templates from
collection.json.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from sources import SOURCES, coll_rel

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "catalog"
BASE = "https://data.source.coop/tge-labs/st-louis-open-data-mirror"
COG_TYPE = "image/tiff; application=geotiff; profile=cloud-optimized"
# Human-facing markdown links use source.coop so pages render in the browser
BROWSE = "https://source.coop/tge-labs/st-louis-open-data-mirror"
BROWSER = "https://research.taylorgeospatial.org/stlouis-data-browser"
DESCRIPTIONS = json.loads((ROOT / "docs" / "portal-descriptions.json").read_text())
DESCRIPTIONS.update(json.loads(
    (ROOT / "docs" / "overture-descriptions.json").read_text()))
DESCRIPTIONS.update(json.loads(
    (ROOT / "docs" / "transit-descriptions.json").read_text()))

# fields: worth-knowing columns; quirks: caveats found in profiling;
# joins: cross-collection recipes; example: an extra worked query.
NOTES = {
    "parcels": {
        "fields": {
            "HANDLE": "assessor parcel handle — the city-wide parcel join key",
            "ParcelId": "10-digit parcel id (same as AsrParcelId elsewhere)",
            "OWNERNAME": "current owner",
            "AsdTotal": "total assessed value (dollars)",
            "VacantLot": "Access-style boolean: -1 vacant, 0 not",
            "FirstYearBuilt": "0 means unknown (28k parcels)",
            "NBRHD": "neighborhood number (joins neighborhoods.NHD_NUM)",
            "WARD": "current ward number",
            "Zoning": "zoning code on the parcel record — mostly the same "
                      "A-L letters as the zoning collection's LAYER, but "
                      "carries an undocumented 'EH' value on 45 parcels "
                      "that is not one of those letters and has no legend "
                      "entry anywhere",
        },
        "quirks": "134,362 parcels. Owner addresses and legal descriptions are "
                  "as-recorded by the assessor; casing is inconsistent. Many "
                  "numeric codes (OwnerCode, AsrClassCode, SpecParcelType) have "
                  "no published decode.",
        "joins": "property-sales.AsrParcelId = parcels.ParcelId; "
                 "tax-abated-parcels and lra-property share HANDLE; "
                 "neighborhoods via NBRHD = NHD_NUM; wards via WARD.",
    },
    "demolition-permits": {
        "fields": {
            "ProjectHandle": "parcel handle — joins to parcels.HANDLE",
            "CurrentResult": "application status: Draft, Pending "
                             "Application, Pending Approval, Issued, "
                             "Canceled",
            "CurrentResultDate": "date CurrentResult was last set",
            "ProjectX": "ESRI:102696 (MO State Plane East, feet) — not "
                       "reprojected; join ProjectHandle to map this data",
            "ProjectY": "ESRI:102696 (MO State Plane East, feet) — not "
                       "reprojected; join ProjectHandle to map this data",
        },
        "quirks": "Unlike the other permit families, the portal has no "
                  "zip/CSV for this dataset — this collection mirrors the "
                  "live stlcitypermits.com feed directly. Every query "
                  "parameter tried (?all, ?days, ?StartDate...) was "
                  "ignored; it is a live snapshot of currently pending/"
                  "recent applications, not a historical archive. 23 of "
                  "24 rows' ProjectHandle join to parcels.HANDLE.",
        "joins": "ProjectHandle = parcels.HANDLE (parcel handle).",
        "example": (
            "INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs;\n"
            "WITH path AS (\n"
            "  SELECT ST_Transform(geometry, 'OGC:CRS84', 'EPSG:26915', always_xy := true) g\n"
            f"  FROM '{BASE}/law-safety-and-justice/tornado-damage-2025/tornado-damage-2025.parquet'\n"
            "  WHERE source_layer = 'Nws Dat Damage Paths'\n"
            "),\n"
            "demo AS (\n"
            "  SELECT t.ProjectAddress, t.ProjectNeighborhood,\n"
            "    ST_Transform(ST_Centroid(p.geometry), 'OGC:CRS84', 'EPSG:26915', always_xy := true) c\n"
            f"  FROM '{BASE}/housing/demolition-permits/demolition-permits.parquet' t\n"
            f"  JOIN '{BASE}/urban-development-and-planning/parcels/parcels.parquet' p\n"
            "    ON t.ProjectHandle = p.HANDLE\n"
            ")\n"
            "-- distance from each joined permit to the May 16, 2025 EF3 tornado path\n"
            "SELECT demo.ProjectAddress, round(ST_Distance(demo.c, path.g)) AS meters_from_path\n"
            "FROM demo, path ORDER BY meters_from_path LIMIT 5;\n"
            "-- 2026-12-12: 4 of 23 joined rows within 2 km; closest 1,129 m (622 N Skinker, West End)"),
    },
    "building-permits": {
        "fields": {
            "Neighborhood": "neighborhood name as published on the "
                           "portal's by-neighborhood dashboard",
            "TotalNumber": "total building permits, 2021-2026 (the "
                          "dashboard's default range)",
            "TotalValue": "total permit dollar value, same range",
            "AvgDaysToIssue": "average days from application to "
                              "issuance, same range",
        },
        "quirks": "The portal has no zip/CSV and no API for this "
                  "dataset — every one of its 5 distributions is an HTML "
                  "dashboard. This collection scrapes the richest one "
                  "verbatim (one row per neighborhood, already "
                  "aggregated by the city); there is no row-level "
                  "permit data published anywhere for Building Permits. "
                  "88 of 91 rows join to neighborhoods.NHD_NAME after "
                  "normalizing a few spelling differences (see AGENTS.md "
                  "in this collection); Outside of City/Unknown/Unknown "
                  "City are the dashboard's own catch-alls and don't.",
        "joins": "Neighborhood (normalized) = neighborhoods.NHD_NAME "
                 "(normalized) — exact alias map in this collection's "
                 "AGENTS.md.",
    },
    "zoning": {
        "fields": {"LAYER": "district letter A-L; official names are in the "
                            "default style legend (from the city's renderer)"},
        "quirks": "Parcel-level zoning (126,945 features). Overlay districts "
                  "(CUP/FBD/SUD) live on a separate service layer not mirrored "
                  "here yet. The LAYER codes here (A-L) are this collection's "
                  "own districts, enumerated in the default style legend. A "
                  "related but different field, parcels.Zoning, carries a "
                  "value 'EH' on 45 parcels that has no entry in that legend "
                  "and no known decode — it is not one of this collection's "
                  "LAYER codes, so it cannot be looked up here; left "
                  "undocumented rather than guessed.",
        "joins": "Spatial join to parcels, or parcels.Zoning carries a code "
                 "per parcel record.",
    },
    "city-trees": {
        "fields": {
            "COMMON": "common name; the literal value 'Vacant' marks an empty "
                      "planting site (31,994 of them)",
            "DBH": "trunk diameter (inches) at breast height",
            "CONDITION": "Excellent..Dead, Stump; N/A mostly = vacant sites",
            "LOCATION_TYPE": "Easement (street trees), Park, Median",
        },
        "quirks": "135,241 records = trees AND empty planting sites; filter "
                  "COMMON <> 'Vacant' for actual trees.",
        "claim_checks": [
            f"SELECT 'vacant planting sites no longer 31,994' AS drifted\n"
            f"FROM (SELECT count(*) FILTER (COMMON = 'Vacant') AS v\n"
            f"      FROM '{BASE}/environment/city-trees/city-trees.parquet')\n"
            f"WHERE v <> 31994;"],
        "joins": "Address fields (STREET_NUM, STREET) join loosely to parcel "
                 "situs addresses.",
    },
    "csb-311-requests": {
        "fields": {
            "REQUESTID": "request id",
            "DATETIMEINIT": "opened (2008-09 through present)",
            "GROUP": "category (37 values; trash/debris is the biggest)",
            "STATUS": "CLOSED/CANCEL/open-ish states; case varies by era",
            "PROBADDRESS": "problem address",
            "NEIGHBORHOOD": "neighborhood number (joins neighborhoods.NHD_NUM)",
            "WARD": "ward at time of request",
        },
        "quirks": "1,518,085 rows; 18,244 have no usable coordinates (geometry "
                  "IS NULL) — they remain in the table, so tabular counts and "
                  "map counts differ. Coordinates were Web-Mercator SRX/SRY in "
                  "the source, reprojected to WGS84; ~500 points falling "
                  "outside the (buffered) city boundary were nulled. Status "
                  "casing varies (CLOSED vs Closed).",
        "claim_checks": [
            f"SELECT 'csb-311-requests counts drifted from 1,518,085 rows / "
            f"18,244 NULL-geometry' AS drifted\n"
            f"FROM (SELECT count(*) AS n, count(*) FILTER (geometry IS NULL) AS g\n"
            f"      FROM '{BASE}/government/csb-311-requests/csb-311-requests.parquet')\n"
            f"WHERE n <> 1518085 OR g <> 18244;"],
        "joins": "PROBADDRESS matches parcel situs addresses (fuzzy); "
                 "NEIGHBORHOOD = neighborhoods.NHD_NUM; WARD = wards.DISTRICT.",
    },
    "property-sales": {
        "fields": {
            "AsrParcelId": "parcel id — joins parcels.ParcelId",
            "SaleDate": "text m/d/yy from the source MDB",
            "SalePrice": "dollars; 0 on many non-market transfers",
            "SaleType": "code; SaleTypeDescr carries the source's own decode",
        },
        "quirks": "191,829 sales from the assessor's Access database "
                  "(PrclSale table). Dates are 2-digit-year strings — parse "
                  "with strptime('%m/%d/%y %H:%M:%S') and sanity-check the "
                  "century. No geometry: join to parcels for mapping.",
        "joins": "parcels via AsrParcelId = ParcelId (10-digit, zero-padded).",
        "example": (
            "-- median sale price by neighborhood, 2020s market sales\n"
            f"SELECT n.NHD_NAME, median(s.SalePrice) mp, count(*) n_sales\n"
            f"FROM '{BASE}/housing/property-sales/property-sales.parquet' s\n"
            f"JOIN '{BASE}/urban-development-and-planning/parcels/parcels.parquet' p ON s.AsrParcelId = p.ParcelId\n"
            f"JOIN '{BASE}/urban-development-and-planning/neighborhoods/neighborhoods.parquet' n ON p.NBRHD = n.NHD_NUM\n"
            "WHERE s.SalePrice > 1000 AND strptime(s.SaleDate, '%m/%d/%y %H:%M:%S') >= DATE '2020-01-01'\n"
            "GROUP BY 1 ORDER BY 2 DESC LIMIT 15;"),
    },
    "lra-property": {
        "fields": {
            "Handle": "parcel handle — joins parcels.HANDLE",
            "Status": "Available (8,762) / holds / SOLD / Unavailable",
            "Usage": "Vacant Lot vs Residential etc. — case varies, use ILIKE",
            "Property_Source": "how the LRA acquired it (Tax Suit dominates)",
        },
        "quirks": "The source service layer contains every city parcel with an "
                  "LRA flag; this collection is the LRA='YES' subset (9,467).",
        "claim_checks": [
            f"SELECT 'LRA counts drifted from 9,467 rows / 8,762 Available' AS drifted\n"
            f"FROM (SELECT count(*) AS n, count(*) FILTER (Status = 'Available') AS a\n"
            f"      FROM '{BASE}/housing/lra-property/lra-property.parquet')\n"
            f"WHERE n <> 9467 OR a <> 8762;"],
        "joins": "parcels via Handle = HANDLE.",
    },
    "neighborhoods": {
        "fields": {"NHD_NUM": "official number", "NHD_NAME": "official name"},
        "joins": "parcels.NBRHD, csb-311-requests.NEIGHBORHOOD, and "
                 "city-blocks.NBRHD all carry NHD_NUM.",
    },
    "wards": {
        "fields": {"DISTRICT": "ward number as string", "NAME": "ward name",
                   "POPULATION": "2020 census population, with race columns"},
        "quirks": "The 14 wards from 2020 redistricting (effective 2023); "
                  "older datasets reference the previous 28 wards (WARD10 "
                  "columns elsewhere).",
    },
    "streets": {
        "fields": {"Street_Name_Full": "full name",
                   "Class": "source class code (A31/A41/A6x/A73, no published decode)"},
    },
    "tif-districts": {
        "fields": {"Incentive_Status": "Active (110) / Terminated / Retired / "
                                       "Never Approved / On Hold / MODESA"},
    },
    "tax-abated-parcels": {
        "fields": {"HANDLE": "joins parcels.HANDLE",
                   "AbatementStartYear": "2001-2025",
                   "AbatementEndYear": "when the abatement runs out"},
    },
    "historic-districts": {
        "fields": {"DISNAME": "district name",
                   "DIS_TYPE": "National (85) / Local / Certified Local / Landmark"},
    },
    "election-precincts": {
        "fields": {"name": "'W <ward> P <precinct>'"},
        "quirks": "The BOE FeatureServers reject paged queries, so this comes "
                  "from the static shapefile (reprojected from MO State Plane "
                  "East to WGS84).",
    },
    "parks": {"fields": {"TEXT_": "park name", "ACRES": "official acreage",
                         "NEW_CLASS": "park classification"},
              "quirks": "**Known issue, checked 2026-12-12: upstream is "
                        "dead.** The ArcGIS layer this was extracted from "
                        "(PARKS/Reservable_Park_Amenities, layer \"Parks\") "
                        "no longer exists — that FeatureServer now serves "
                        "only a point layer of reservable amenities, not "
                        "park boundaries. A sweep of every maps8/maps9 "
                        "ArcGIS folder found no renamed replacement. The "
                        "portal's static download (parks.zip) is reachable "
                        "but dated 2013-05-30, older and smaller (116 rows) "
                        "than the extract already published here. With no "
                        "working upstream, this collection stays frozen at "
                        "its last successful sync below; see "
                        "`tools/sources.py` (the `parks` entry's `status`) "
                        "for the fetch-side handling.",
              "joins": "Spatial: ST_Within against neighborhoods or wards; "
                       "city-trees LOCATION_TYPE = 'Park' points fall "
                       "inside these polygons."},
    "crime": {
        "fields": {
            "IncidentNum": "SLMPD incident number — rows are offenses, "
                           "several can share one incident",
            "IncidentDate": "date reported; the merged files span "
                            "2005-2026, dense from 2021 on",
            "NIBRS": "FBI NIBRS offense code; NIBRSCategory is its name",
            "CrimeAgainst": "Person / Property / Society",
            "NbhdNum": "neighborhood number (joins neighborhoods.NHD_NUM)",
            "District": "SLMPD police district (joins "
                        "police-districts.DISTNO)",
            "keep": "pipeline flag: true when coordinates were valid and "
                    "inside the (buffered) city boundary",
        },
        "quirks": "One row per offense, not per incident — count DISTINCT "
                  "IncidentNum for incident-level figures, or filter on "
                  "IncidentTopSRS_UCR for the hierarchy-rule top offense. "
                  "6,977 rows have NULL geometry (keep = false): table "
                  "counts exceed map counts. SLMPD posts one CSV per "
                  "month; a month's file can carry late-reported incidents "
                  "from years earlier.",
        "claim_checks": [
            f"SELECT 'crime NULL-geometry count no longer 6,977' AS drifted\n"
            f"FROM (SELECT count(*) FILTER (geometry IS NULL) AS g\n"
            f"      FROM '{BASE}/law-safety-and-justice/crime/crime.parquet')\n"
            f"WHERE g <> 6977;"],
        "joins": "NbhdNum = neighborhoods.NHD_NUM; District = "
                 "police-districts.DISTNO; spatial joins to block groups "
                 "power the ambient-population rates in the demographics "
                 "group AGENTS.md.",
    },
    "schools": {
        "fields": {
            "USER_School_Name": "school name",
            "USER_School_System": "Public / Charter / Parochial / "
                                  "Independent, plus 'Public - *' program "
                                  "variants",
        },
        "quirks": "The portal description mentions grades and ages, but "
                  "neither the mirrored extract nor the upstream ArcGIS "
                  "layer carries a grade/level column; school level cannot "
                  "be derived from this data. For grade levels, see the "
                  "sibling `area-schools` collection in this same group — "
                  "the NCES universe (public + private, city + county), "
                  "with level and grade span. This layer is the city's "
                  "own facility registry instead: it is not clipped to "
                  "public-only or city-only, but it has no county, no "
                  "private schools, and no grades.",
        "joins": "Spatial to neighborhoods and wards. Higher ed is not in "
                 "this layer: the us-federal-data registry catalog's "
                 "education/ipeds_institutions collection carries the "
                 "city's colleges and universities — filter county_geoid "
                 "= '29510' "
                 "(data.source.coop/portolan-mirrors/us-federal-data).",
    },
    "area-schools": {
        "fields": {
            "level": "elementary / middle / high / combined / "
                     "prekindergarten / other — derived from grade span, "
                     "not copied from either source's own label: see "
                     "Quirks",
            "grade_low": "normalized lowest grade: PK, K, or 1-12",
            "grade_high": "normalized highest grade: PK, K, or 1-12",
            "type": "public or private",
            "source_id": "NCESSCH (public, 12-digit numeric string) or "
                         "PPIN (private, letter-prefixed) — the two id "
                         "spaces never collide",
            "county_fips": "29510 St. Louis city, 29189 St. Louis County",
            "city": "true for 29510, false for 29189",
            "school_level_source": "the source's own level label, kept "
                                   "for comparison: public SCHOOL_LEVEL "
                                   "verbatim, private LEVEL2 decoded "
                                   "(Elementary/Middle, Secondary/High, "
                                   "Combined/Other)",
            "vintage": "2024-25 for public rows, 2023-24 for private rows "
                      "— the two sources are not the same school year",
        },
        "quirks": "`level` is derived from the grade span, not copied "
                  "verbatim from either source: a school is 'combined' "
                  "whenever its lowest grade is PK/K and its highest is "
                  "grade 7 or above (the task's own examples are K-8 and "
                  "PK-12) — this is deliberate, because trusting the "
                  "source labels directly would call most K-8 parochial "
                  "schools 'elementary'. 106 of 154 private schools (69%) "
                  "are 'combined' by this rule; only 23 of 379 public "
                  "schools (6%) are. Three private rows are 'ungraded' "
                  "(LOGR2024/HIGR2024 = 1) and carry a NULL grade_low/"
                  "grade_high; their level falls back to the decoded "
                  "LEVEL2 label. Transitional kindergarten and "
                  "transitional first grade (3 of 154 private rows) have "
                  "no slot in the PK/K/1-12 vocabulary; they map to the "
                  "nearest adjacent band (PK and K respectively) — a "
                  "researched judgment call, not an NCES-stated "
                  "equivalence.",
        "joins": "Spatial to neighborhoods, wards, and the city boundary "
                 "(29189 rows extend past it into the county — this "
                 "collection is not clipped to the city line). The city's "
                 "own `schools` collection, in this same group, is the "
                 "facility registry without grade levels or county "
                 "coverage; cross-reference its AGENTS.md. Higher ed is "
                 "out of scope here too, same as `schools`: see "
                 "us-federal-data's education/ipeds_institutions.",
        "example": (
            "-- Nearest elementary, middle, and high school to a point in "
            "Soulard. ST_Distance_Sphere has read this catalog's lon/lat "
            "in the wrong axis order in testing (root AGENTS.md); "
            "transform to a metric CRS first instead.\n"
            "INSTALL httpfs; LOAD httpfs; INSTALL spatial; LOAD spatial;\n"
            "WITH pt AS (\n"
            "  SELECT ST_Transform(ST_Point(-90.2075, 38.6095),\n"
            "         'EPSG:4326', 'EPSG:26915', always_xy := true) AS geom\n"
            "),\n"
            "s AS (\n"
            "  SELECT level, name,\n"
            "         ST_Transform(geometry, 'EPSG:4326', 'EPSG:26915',\n"
            "                      always_xy := true) AS geom_m\n"
            "  FROM 'https://data.source.coop/tge-labs/st-louis-open-data-"
            "mirror/education-and-training/area-schools/area-schools."
            "parquet'\n"
            "  WHERE level IN ('elementary', 'middle', 'high')\n"
            ")\n"
            "SELECT level, name,\n"
            "       ST_Distance(geom_m, (SELECT geom FROM pt)) AS meters\n"
            "FROM s\n"
            "QUALIFY row_number() OVER (PARTITION BY level ORDER BY meters) = 1\n"
            "ORDER BY level;\n\n"
            "-- Counts by level x type (the combined-school prevalence above)\n"
            "SELECT level, type, count(*) FROM "
            "'https://data.source.coop/tge-labs/st-louis-open-data-mirror/"
            "education-and-training/area-schools/area-schools.parquet'\n"
            "GROUP BY 1, 2 ORDER BY 2, 3 DESC;"
        ),
    },
    "tornado-assistance": {
        "fields": {
            "censusGeoid": "FEMA's geocode of the damaged dwelling — a "
                           "12-character Census block group GEOID, "
                           "'NO_INTERSECT' when unmappable. Joins to "
                           "acs-block-groups.geoid, NOT the same as `fips`",
            "fips": "applicant-reported county (29510 city, 29189 county) "
                   "— can disagree with censusGeoid's county: see Quirks",
            "ownRent_desc / residenceType_desc": "decoded from FEMA's own "
                                                 "code list — ownRent raw "
                                                 "codes O/R, residenceType "
                                                 "raw codes A/B/C/H/M/N/O/"
                                                 "TH/T/ALF/MIL/CD/CF",
            "ihpAmount / haAmount / onaAmount": "approved assistance "
                                                "dollars: total IHP, "
                                                "Housing Assistance, Other "
                                                "Needs Assistance",
            "destroyed": "FEMA's determination that the home was "
                        "destroyed — 113 of 14,716 city registrations",
            "rpfvl / ppfvl": "FEMA-verified real/personal property loss "
                             "value in dollars (does not include land)",
        },
        "quirks": (
            "16,199 rows: 14,716 St. Louis city (fips 29510) + 1,483 "
            "St. Louis County (fips 29189) — one combined OpenFEMA query, "
            "since the storm's damage path crossed the city/county line. "
            "`censusGeoid` (FEMA's address geocode) disagrees with the "
            "applicant's self-reported `fips` for a real share of rows: "
            "of the 14,716 city registrations, 12,657 geocode into a city "
            "block group, 1,699 geocode into a St. Louis *County* block "
            "group (addresses near the line), and 327 are FEMA's own "
            "`NO_INTERSECT`. `tornado-assistance-joined` keys on "
            "censusGeoid against the city-scoped acs-block-groups, so "
            "those 2,026 rows are not part of the mapped aggregate — "
            "they remain in the full tabular file. 292 of the city's 314 "
            "block groups have at least one registration."
        ),
        "joins": (
            "`censusGeoid` = acs-block-groups.geoid (attribute join, not "
            "spatial — no centroid risk here; see "
            "tornado-assistance-joined, built with this exact join). "
            "Cross-reference `law-safety-and-justice/tornado-damage-2025` "
            "in this same group (NWS/NOAA damage-path polygons) for a "
            "second, independently-sourced view of the same event."
        ),
        "example": (
            "-- Registrations + total IHP $ by neighborhood, via block-group\n"
            "-- centroids (measured 2026-12-13; real numbers, not estimates).\n"
            "-- Top 5 by registration count:\n"
            "--   Greater Ville    1,473 regs   $9,092,554   31 destroyed\n"
            "--   O'Fallon         1,285 regs   $6,517,548    8 destroyed\n"
            "--   Penrose            928 regs   $4,104,121    4 destroyed\n"
            "--   Academy             876 regs   $4,336,933   10 destroyed\n"
            "--   The Ville           875 regs   $5,245,313   35 destroyed\n"
            "INSTALL httpfs; LOAD httpfs; INSTALL spatial; LOAD spatial;\n"
            "WITH bg AS (\n"
            "  SELECT geoid, ST_Centroid(geometry) AS centroid\n"
            f"  FROM '{BASE}/demographics/acs-block-groups/acs-block-groups.parquet'\n"
            "),\n"
            "bg_nbhd AS (\n"
            "  SELECT bg.geoid, n.NHD_NAME\n"
            "  FROM bg LEFT JOIN "
            f"'{BASE}/urban-development-and-planning/neighborhoods/neighborhoods.parquet' n\n"
            "    ON ST_Within(bg.centroid, n.geometry)\n"
            ")\n"
            "SELECT coalesce(bn.NHD_NAME, 'No BG match') AS neighborhood,\n"
            "       count(*) AS n_registrations, sum(r.ihpAmount) AS total_ihp,\n"
            "       count(*) FILTER (r.destroyed) AS n_destroyed\n"
            f"FROM '{BASE}/law-safety-and-justice/tornado-assistance/tornado-assistance.parquet' r\n"
            "LEFT JOIN bg_nbhd bn ON bn.geoid = r.censusGeoid\n"
            "GROUP BY 1 ORDER BY 2 DESC LIMIT 10;\n\n"
            "-- Uninsured share among owner-occupied damage registrations:\n"
            "-- 7,096 owner + homeDamage rows, 3,181 (44.8%) report no\n"
            "-- homeowners insurance.\n"
            "SELECT count(*) AS n_owner_damage,\n"
            "       count(*) FILTER (NOT homeOwnersInsurance) AS n_uninsured,\n"
            "       round(100.0 * count(*) FILTER (NOT homeOwnersInsurance)\n"
            "             / count(*), 1) AS pct_uninsured\n"
            f"FROM '{BASE}/law-safety-and-justice/tornado-assistance/tornado-assistance.parquet'\n"
            "WHERE ownRent = 'O' AND homeDamage;\n\n"
            "-- Destroyed-structures map: block groups by count destroyed\n"
            "-- (113 destroyed city-wide; The Ville 35, Greater Ville 31,\n"
            "-- Kingsway East 12 are the top three neighborhoods).\n"
            "SELECT geoid, n_destroyed, geometry\n"
            f"FROM '{BASE}/law-safety-and-justice/tornado-assistance/tornado-assistance-joined.parquet'\n"
            "WHERE n_destroyed > 0 ORDER BY n_destroyed DESC;"
        ),
    },
    "mortgage-lending": {
        "fields": {
            "census_tract": "11-digit Census tract GEOID, 2020 vintage "
                            "(2022+ filing years only — see Quirks). "
                            "Joins to acs-tracts.geoid",
            "action_taken / action_taken_desc": "1 Loan originated, 2 "
                                                "Approved not accepted, 3 "
                                                "Denied, 4 Withdrawn, 5 "
                                                "Closed incomplete, 6 "
                                                "Purchased loan, 7/8 "
                                                "preapproval outcomes",
            "derived_race / derived_ethnicity / derived_sex": "CFPB's own "
                "single-category aggregates — use these, not the raw "
                "5-slot applicant_race-1..5 fields (not carried here)",
            "denial_reason-1..4": "up to 4 reasons per denial, FFIEC's "
                                  "code list (1 Debt-to-income, 3 Credit "
                                  "history, 4 Collateral, ...)",
            "loan_amount / property_value / income": "dollars (income in "
                                                      "thousands); "
                                                      "income/property_value "
                                                      "are banded/rounded "
                                                      "by HMDA's own "
                                                      "privacy rules",
        },
        "quirks": (
            "41,481 rows, filing years 2022-2025 — NOT 2019-2025. HMDA's "
            "`census_tract` switched from 2010-vintage to 2020-vintage "
            "Census tracts starting with the 2022 filing year (measured "
            "2026-12-13: county 29510's distinct tract set is IDENTICAL "
            "between 2022 and 2025; 2019 and 2021 each differ from 2025 "
            "by 4 renumbered tracts). `acs-tracts` here is 2020-vintage "
            "(GENZ2024), so 2022-2025 is the tract-vintage-consistent "
            "range; mixing in 2019-2021 would silently mis-join those 4 "
            "tracts onto the wrong, now-dissolved polygons."
        ),
        "joins": (
            "`census_tract` = acs-tracts.geoid (attribute join — see "
            "mortgage-lending-joined, one row per tract per year). "
            "**Flagship: denial rate by 1937 HOLC grade.** `holc-redlining` "
            "carries no tract GEOID at all (127 polygons keyed on "
            "area_id/grade only), so this is NOT a key join — it must be "
            "a spatial overlay. Assigning each tract to the HOLC grade at "
            "its CENTROID silently gives a split tract's *entire* loan "
            "count to one grade; the areal-weighted method below splits "
            "each tract's counts across every grade it actually overlaps, "
            "proportional to overlap area. The two methods give similar "
            "but not identical answers (measured 2026-12-13, 2022-2025 "
            "combined, tracts transformed to EPSG:26915 for area):\n\n"
            "| grade | centroid denial rate | areal-weighted denial rate |\n"
            "|---|---|---|\n"
            "| A | 13.1% (6 tracts, 3,103 orig / 469 denied) | 15.9% |\n"
            "| B | 21.8% (38 tracts, 8,077 / 2,247) | 21.7% |\n"
            "| C | 23.1% (25 tracts, 4,923 / 1,482) | 23.6% |\n"
            "| D | 21.4% (18 tracts, 2,862 / 778) | 21.5% |\n"
            "| ungraded | 25.6% (17 tracts, 2,775 / 954) | 20.9% |\n\n"
            "The areal method narrows the ungraded-vs-graded gap (25.6% "
            "-> 20.9%) and raises grade A (13.1% -> 15.9%) — exactly the "
            "direction you'd expect once split tracts stop being fully "
            "credited to whichever grade happens to contain the centroid."
        ),
        "example": (
            "-- Flagship: denial rate by HOLC grade, areal-weighted overlay.\n"
            "-- holc-redlining has no tract key, so this overlays geometry:\n"
            "-- each tract's loan counts are split across every HOLC grade\n"
            "-- it overlaps, weighted by the overlap's share of the tract's\n"
            "-- area (computed in EPSG:26915, not WGS84 degrees).\n"
            "INSTALL httpfs; LOAD httpfs; INSTALL spatial; LOAD spatial;\n"
            "CREATE TEMP TABLE hmda AS\n"
            "  SELECT census_tract AS geoid,\n"
            "         count(*) FILTER (action_taken = '1') AS n_orig,\n"
            "         count(*) FILTER (action_taken = '3') AS n_denial\n"
            f"  FROM '{BASE}/housing/mortgage-lending/mortgage-lending.parquet'\n"
            "  GROUP BY 1;\n"
            "CREATE TEMP TABLE tracts AS\n"
            "  SELECT geoid,\n"
            "         ST_Transform(geometry, 'EPSG:4326', 'EPSG:26915', always_xy := true) AS geom_m,\n"
            "         ST_Area(ST_Transform(geometry, 'EPSG:4326', 'EPSG:26915', always_xy := true)) AS area_m2\n"
            f"  FROM '{BASE}/demographics/acs-tracts/acs-tracts.parquet';\n"
            "CREATE TEMP TABLE holc_by_grade AS\n"
            "  SELECT grade, ST_Union_Agg(ST_Transform(geometry, 'EPSG:4326', 'EPSG:26915', always_xy := true)) AS geom_m\n"
            f"  FROM '{BASE}/demographics/holc-redlining/holc-redlining.parquet'\n"
            "  WHERE grade IS NOT NULL GROUP BY grade;\n"
            "CREATE TEMP TABLE graded_weights AS\n"
            "  SELECT t.geoid, h.grade,\n"
            "         ST_Area(ST_Intersection(t.geom_m, h.geom_m)) / t.area_m2 AS w\n"
            "  FROM tracts t CROSS JOIN holc_by_grade h\n"
            "  WHERE ST_Intersects(t.geom_m, h.geom_m);\n"
            "CREATE TEMP TABLE weights AS\n"
            "  SELECT geoid, grade, w FROM graded_weights\n"
            "  UNION ALL\n"
            "  SELECT t.geoid, 'ungraded' AS grade,\n"
            "         1.0 - coalesce((SELECT sum(w) FROM graded_weights g WHERE g.geoid = t.geoid), 0) AS w\n"
            "  FROM tracts t;\n"
            "SELECT grade,\n"
            "       round(100.0 * sum(wt.w * h.n_denial) / nullif(sum(wt.w * h.n_orig) + sum(wt.w * h.n_denial), 0), 1) AS denial_rate_pct\n"
            "FROM weights wt JOIN hmda h ON h.geoid = wt.geoid\n"
            "GROUP BY grade ORDER BY grade;\n"
            "-- -> A 15.9, B 21.7, C 23.6, D 21.5, ungraded 20.9\n\n"
            "-- Simpler centroid version (the mis-attribution trap this\n"
            "-- flagship is built to avoid — see Joins above for why it\n"
            "-- differs): join each tract's centroid to whichever HOLC\n"
            "-- polygon contains it, then group/count normally.\n"
            "SELECT geoid,\n"
            "       (SELECT h.grade FROM holc_by_grade h\n"
            "        WHERE ST_Contains(h.geom_m, ST_Centroid(t.geom_m)) LIMIT 1) AS grade\n"
            "FROM tracts t;"
        ),
    },
    "city-blocks": {
        "fields": {"Name": "city block number (string); numbering grew "
                           "outward from the riverfront",
                   "BLOCK_HANDLE": "block handle; parcels.CityBlock relates"},
    },
    "community-improvement-districts": {
        "fields": {"Name": "district name", "Active": "Y (70) / N (21) / blank"}},
    "special-business-districts": {
        "fields": {"Name": "district name", "Active": "Y/N"}},
    "opportunity-zones": {"fields": {"District_Name": "zone name"}},
    "police-districts": {"fields": {"DISTNO": "district number 1-6 (string)"}},
    "city-boundary": {"quirks": "One polygon. St. Louis is an independent "
                                "city — inside no county since 1876; its "
                                "county-equivalent FIPS is 29510, the key "
                                "into any national county-level dataset."},
    "floodplain": {
        "joins": "Spatial against parcels or block groups for exposure "
                 "counts. For the disaster history behind the zones, the "
                 "us-federal-data registry catalog's hazards/"
                 "fema_disaster_declarations collection lists every "
                 "federal declaration touching the city — filter "
                 "county_geoid = '29510'; severe storms and floods lead "
                 "(data.source.coop/portolan-mirrors/us-federal-data).",
    },
    "port-authority-district": {
        "joins": "The river trade the district exists for is quantified in "
                 "the us-federal-data registry catalog: transport/"
                 "usace_ports ranks St. Louis City Port 57th nationally at "
                 "8.2M short tons (CY 2022), with St. Louis County at 136th "
                 "(data.source.coop/portolan-mirrors/us-federal-data).",
    },
    "lead-service-lines": {
        "fields": {
            "address": "service address",
            "utilstatus": "utility-side status, domain-coded: 0 Unknown, 1 Lead, 2 Non-Lead, 3 Galvanized Requiring Replacement",
            "custstatus": "customer-side status, same domain",
            "utilmaterial": "pipe material, domain-coded (109 Lead, 84 Copper, 89 Galvanized, 0 Unknown...)",
        },
        "quirks": "EPA-mandated lead service line inventory from the Water "
                  "Division AGOL org; 112,950 address points, actively "
                  "maintained. Material/status fields are numeric domain "
                  "codes — the decode lives in the default styles and in "
                  "staging/extracts/lead-service-lines/layer-metadata.json.",
        "joins": "address matches parcel situs addresses (fuzzy).",
    },
    "election-results-nov-2024": {
        "fields": {
            "F_Precinct": "precinct name",
            "Contest_Title": "contest",
            "Choice_Name": "candidate/choice",
            "Total_Votes": "votes (also Election_Day/Absentee/Provisional splits)",
            "Turnout_Percentage": "precinct turnout",
        },
        "quirks": "24,030 rows = precinct x contest x choice for the "
                  "November 5, 2024 general election. Tabular — join "
                  "election-precincts on precinct name for mapping.",
        "joins": "election-precincts.name relates to F_Precinct (both use "
                 "'W <ward> P <precinct>' style names; normalize whitespace).",
    },
    "vacancy-composite": {
        "fields": {"STREET_ADD": "address", "PROPERTY_T": "Land or Structure",
                   "TOLEMI_DEF": "vacancy classification", "PID1": "parcel id"},
        "quirks": "SLDC/Tolemi BuildingBlocks export (2025-01); 20,694 "
                  "parcels flagged vacant by at least one indicator.",
        "joins": "PID1/PID2 relate to parcels.ParcelId.",
    },
    "market-value-analysis": {
        "fields": {"geoid": "census block group GEOID",
                   "MVACluster": "market cluster A (strongest) - I (weakest)"},
        "quirks": "Reinvestment Fund 2024 MVA at block-group level; ~30 "
                  "market indicator columns.",
    },
    "wards-2010": {
        "quirks": "The 28-ward map in force 2011-2022 — the geography that "
                  "WARD10 columns elsewhere (city-blocks, parcels) reference."},
    "neighborhood-organizations": {
        "quirks": "A 2020 snapshot (source: 'as exported 6-20-20'); "
                  "contacts and activity status age accordingly."},
    "tornado-damage-2025": {
        "quirks": "NWS Damage Assessment Toolkit record of the May 16, 2025 "
                  "EF-3 tornado: one damage-path polygon plus 286 surveyed "
                  "points (source_layer distinguishes them)."},
    "building-inspections": {
        "fields": {
            "ProjectHandle": "parcel handle — joins to parcels.HANDLE",
            "InspectionType": "'ES - Complaint' dominates (1,127 of 1,277); "
                              "'ES - 5-16-25 Tornado' (74) flags the "
                              "post-tornado inspection sweep",
            "CurrentResult": "status in the city's permit-tracking system, "
                             "e.g. Violation Letter, Structural "
                             "Condemnation, Notice to Secure, Abated",
            "ProjectX": "ESRI:102696 (MO State Plane East, feet) — not "
                       "reprojected; join ProjectHandle to map this data",
            "ProjectY": "ESRI:102696 (MO State Plane East, feet) — not "
                       "reprojected; join ProjectHandle to map this data",
        },
        "quirks": "Unlike demolition-permits/building-permits, this "
                  "dataset has a working row-level API "
                  "(GetExistingStructureInspections), but every query "
                  "parameter tried was ignored: it is a rolling ~30-day "
                  "snapshot of complaint-based inspections (observed "
                  "2026-11-11 to 2026-12-11), not a historical archive — "
                  "same caveat as demolition-permits. 1,277 of 1,277 rows' "
                  "ProjectHandle join to parcels.HANDLE.",
        "joins": "ProjectHandle = parcels.HANDLE (parcel handle).",
        "example": (
            "-- The May 16, 2025 EF-3 tornado's inspection sweep, by\n"
            "-- neighborhood (dedupe parcels first: a HANDLE can repeat\n"
            "-- across condo/sub-account rows, which would otherwise fan\n"
            "-- out the join).\n"
            "-- Verified 2026-12-12: Academy 34, Greater Ville 10,\n"
            "-- Fountain Park 9, O'Fallon 6 — the tornado's own path.\n"
            "INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs;\n"
            "WITH p AS (\n"
            "  SELECT HANDLE, any_value(NBRHD) AS NBRHD\n"
            f"  FROM '{BASE}/urban-development-and-planning/parcels/parcels.parquet'\n"
            "  GROUP BY HANDLE)\n"
            "SELECT n.NHD_NAME, count(*) AS n_tornado_inspections\n"
            f"FROM '{BASE}/housing/building-inspections/building-inspections.parquet' t\n"
            "JOIN p ON t.ProjectHandle = p.HANDLE\n"
            f"JOIN '{BASE}/urban-development-and-planning/neighborhoods/neighborhoods.parquet' n\n"
            "  ON p.NBRHD = n.NHD_NUM\n"
            "WHERE t.InspectionType = 'ES - 5-16-25 Tornado'\n"
            "GROUP BY 1 ORDER BY 2 DESC LIMIT 8;"),
    },
    "housing-conservation-inspections": {
        "fields": {
            "ProjectHandle": "parcel handle — joins to parcels.HANDLE",
            "InspectionType": "always 'Housing Conservation' in this feed",
            "CurrentResult": "status, e.g. Certificate Issued, Certificate "
                             "Denial Letter - Major Violations, No Entry",
        },
        "quirks": "Same API family and live-snapshot caveat as "
                  "building-inspections: GetHousingConservationInspections "
                  "ignores every query parameter and returns a rolling "
                  "~30-day window (observed 2026-11-11 to 2026-12-12), not "
                  "a historical archive. This is genuinely row-level data "
                  "— more than parcels.HouseConsDist, which only says "
                  "whether a parcel sits in a housing conservation "
                  "district, not whether or when it was inspected. 1,407 "
                  "of 1,413 rows' ProjectHandle join to parcels.HANDLE.",
        "joins": "ProjectHandle = parcels.HANDLE (parcel handle).",
        "example": (
            "-- Inspection volume and certificate-denial rate by\n"
            "-- neighborhood (parcels deduped first — see\n"
            "-- building-inspections' AGENTS.md for why).\n"
            "-- Verified 2026-12-12: Central West End leads at 152\n"
            "-- inspections; Dutchtown and Tower Grove South carry the\n"
            "-- highest denial counts (13, 12).\n"
            "INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs;\n"
            "WITH p AS (\n"
            "  SELECT HANDLE, any_value(NBRHD) AS NBRHD\n"
            f"  FROM '{BASE}/urban-development-and-planning/parcels/parcels.parquet'\n"
            "  GROUP BY HANDLE)\n"
            "SELECT n.NHD_NAME, count(*) AS n_inspections,\n"
            "       count(*) FILTER (t.CurrentResult LIKE 'Certificate Denial%') AS n_denials\n"
            f"FROM '{BASE}/housing/housing-conservation-inspections/housing-conservation-inspections.parquet' t\n"
            "JOIN p ON t.ProjectHandle = p.HANDLE\n"
            f"JOIN '{BASE}/urban-development-and-planning/neighborhoods/neighborhoods.parquet' n\n"
            "  ON p.NBRHD = n.NHD_NUM\n"
            "GROUP BY 1 ORDER BY 2 DESC LIMIT 8;"),
    },
    "vacant-buildings": {
        "fields": {
            "ParcelHandle": "parcel handle — joins to parcels.HANDLE; the "
                            "source API's dictionary key, promoted to a "
                            "column here",
            "mo": "undocumented by the source; inferred (0-366 observed) "
                 "to be months on the vacant-building list",
            "vmin": "undocumented; inferred (0-37 observed) to be minor "
                   "violations",
            "vmaj": "undocumented; inferred (0-54 observed) to be major "
                   "violations",
            "csb": "undocumented; inferred (0-4 observed) to be a CSB "
                  "complaint count, not a yes/no flag",
            "unpd": "undocumented; inferred ($0-$9,450 observed, 2,415 of "
                   "9,162 nonzero) to be unpaid registration fees/fines",
        },
        "quirks": "The only working distribution for this dataset "
                  "(GetAllVacantBuildings) timed out on every attempt; "
                  "this collection mirrors GetVacantBuildingOverview "
                  "instead, a JSON object keyed by parcel handle rather "
                  "than an array of rows — each key was promoted to a "
                  "ParcelHandle column. Unlike the inspection feeds above, "
                  "this is NOT a rolling date window: it is the Building "
                  "Division's current per-parcel registry, 9,162 parcels "
                  "as of this sync, with no historical versioning. 9,113 "
                  "of 9,162 rows' ParcelHandle join to parcels.HANDLE.",
        "joins": "ParcelHandle = parcels.HANDLE (parcel handle).",
        "example": (
            "-- Unpaid fees and major violations by neighborhood\n"
            "-- (parcels deduped first — see building-inspections'\n"
            "-- AGENTS.md for why).\n"
            "-- Verified 2026-12-12: Jeff Vanderlou leads at $594,150\n"
            "-- unpaid across 355 vacant parcels; O'Fallon, Greater\n"
            "-- Ville, Wells Goodfellow, and Penrose follow — all\n"
            "-- North St. Louis.\n"
            "INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs;\n"
            "WITH p AS (\n"
            "  SELECT HANDLE, any_value(NBRHD) AS NBRHD\n"
            f"  FROM '{BASE}/urban-development-and-planning/parcels/parcels.parquet'\n"
            "  GROUP BY HANDLE)\n"
            "SELECT n.NHD_NAME, count(*) AS n_vacant,\n"
            "       sum(t.unpd) AS total_unpaid, sum(t.vmaj) AS total_major_violations\n"
            f"FROM '{BASE}/urban-development-and-planning/vacant-buildings/vacant-buildings.parquet' t\n"
            "JOIN p ON t.ParcelHandle = p.HANDLE\n"
            f"JOIN '{BASE}/urban-development-and-planning/neighborhoods/neighborhoods.parquet' n\n"
            "  ON p.NBRHD = n.NHD_NUM\n"
            "GROUP BY 1 ORDER BY 3 DESC LIMIT 8;"),
    },
    "msd-cso-areas": {
        "fields": {
            "CA_NAME": "always 'Metropolitan St. Louis Sewer District' in "
                       "this collection — the service's other four "
                       "jurisdictions were filtered out before publishing",
            "SHAPE_Area": "polygon area in square meters, as the service "
                         "computes it (EPSG:26915)",
        },
        "quirks": "Missouri DNR's statewide service, not a city dataset "
                  "(see the description) — one polygon kept from its five. "
                  "99.3% of St. Louis city's area (170.3 of 171.6 km²) "
                  "falls inside this MSD combined-sewer extent, which is "
                  "itself larger than the city (226.4 km²) — it reaches "
                  "into inner St. Louis County, and nothing here is "
                  "clipped to the city line.",
        "joins": "Spatial only — no shared key with city layers. "
                 "ST_Intersects/ST_Within against parcels or neighborhoods "
                 "flags which fall inside the combined-sewer area.",
        "example": (
            "-- Share of the city's own area inside the MSD combined-sewer\n"
            "-- extent, computed in EPSG:26915 (meters).\n"
            "-- Verified 2026-12-12: 99.3% (170.3 of 171.6 km2); the CSO\n"
            "-- area itself is 226.4 km2, larger than the city.\n"
            "INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs;\n"
            "WITH city AS (\n"
            "  SELECT ST_Transform(geometry, 'OGC:CRS84', 'EPSG:26915', always_xy := true) g\n"
            f"  FROM '{BASE}/urban-development-and-planning/city-boundary/city-boundary.parquet'),\n"
            "cso AS (\n"
            "  SELECT ST_Transform(geometry, 'OGC:CRS84', 'EPSG:26915', always_xy := true) g\n"
            f"  FROM '{BASE}/environment/msd-cso-areas/msd-cso-areas.parquet')\n"
            "SELECT round(ST_Area((SELECT g FROM city)) / 1e6, 1) AS city_km2,\n"
            "       round(ST_Area((SELECT g FROM cso)) / 1e6, 1) AS cso_km2,\n"
            "       round(100.0 * ST_Area(ST_Intersection((SELECT g FROM city), (SELECT g FROM cso)))\n"
            "             / ST_Area((SELECT g FROM city)), 1) AS pct_city_in_cso;"),
    },
}

# Overture collections share most quirks; per-collection extras below.
_OVERTURE_COMMON = (
    "Overture Maps Foundation data, not the city's — see the description. "
    "`id` is a GERS id (stable across Overture releases); `sources` records "
    "the upstream dataset per feature; struct/list columns (names, sources) "
    "are nested Parquet — DuckDB reads them natively. Geometries crossing "
    "the bbox edge are clipped to it.")
NOTES.update({
    "overture-buildings": {
        "fields": {
            "height": "measured height in meters — present on ~89% of "
                      "St. Louis footprints (median 4.4 m)",
            "num_floors": "floor count where known",
            "subtype": "building use (residential, commercial…) — mostly "
                       "null here",
            "overture_type": "building or building_part",
            "has_parts": "true when building_part rows carry the detail",
        },
        "quirks": _OVERTURE_COMMON,
        "joins": "Spatial join to parcels for assessor attributes; "
                 "overture-addresses points fall inside most footprints.",
    },
    "overture-transportation": {
        "fields": {
            "overture_type": "segment (roads/rail, lines) or connector "
                             "(intersections, points)",
            "class": "road class (motorway…footway) or rail gauge",
            "connectors": "list of connector GERS ids along each segment — "
                          "the routing graph",
            "speed_limits": "nested speed rules, possibly time-scoped",
        },
        "quirks": _OVERTURE_COMMON + " Connectors carry almost no "
                  "attributes; the graph meaning lives on segments.",
        "joins": "segment.connectors[] = connector.id rebuilds the graph.",
    },
    "overture-places": {
        "fields": {
            "basic_category": "flat category (restaurant, bar…)",
            "confidence": "0-1 — Overture's certainty the place exists",
            "operating_status": "open / closed markers",
        },
        "quirks": _OVERTURE_COMMON + " Compare against the city's "
                  "business-licenses collection for ground truth.",
    },
    "overture-addresses": {
        "fields": {"number": "street number", "street": "street name",
                   "postcode": "ZIP", "unit": "unit where present"},
        "quirks": _OVERTURE_COMMON,
        "joins": "Spatial join to parcels or overture-buildings; "
                 "fuzzy-match street+number against city permit tables.",
    },
    "overture-divisions": {
        "fields": {
            "overture_type": "division (label point) / division_area "
                             "(polygon) / division_boundary (line)",
            "subtype": "country, region, county, locality, neighborhood, "
                       "microhood",
            "population": "on division points where known",
        },
        "quirks": _OVERTURE_COMMON + " The country and region areas are "
                  "bbox clips of the full US/Missouri/Illinois polygons.",
        "joins": "Compare neighborhood areas with the city's neighborhoods "
                 "collection (spatial join).",
    },
    "overture-infrastructure": {
        "fields": {"subtype": "transportation, barrier, transit, power…",
                   "class": "finer class within the subtype"},
        "quirks": _OVERTURE_COMMON,
    },
    "overture-land": {
        "fields": {"subtype": "tree, forest, shrub, grass, sand, rock, "
                              "wetland", "class": "finer class"},
        "quirks": _OVERTURE_COMMON + " 61k of the 64k features are "
                  "individual tree points from OSM.",
        "joins": "Compare tree points with city-trees and "
                 "forest-park-trees (Forestry's inventories).",
    },
    "overture-land-cover": {
        "fields": {"subtype": "forest, shrub, grass, crop, wetland, "
                              "barren, urban"},
        "quirks": _OVERTURE_COMMON + " Derived from ESA WorldCover 10m "
                  "rasters, so polygons are pixel-edged.",
    },
    "overture-land-use": {
        "fields": {"subtype": "park, managed, residential, golf…",
                   "class": "the underlying OSM landuse value"},
        "quirks": _OVERTURE_COMMON,
        "joins": "Contrast with the city's own land-use (Strategic Land "
                 "Use Plan) and zoning collections.",
    },
    "overture-water": {
        "fields": {"subtype": "river, lake, pond, stream, canal, "
                              "human_made (pools)…",
                   "is_intermittent": "seasonal water",
                   "is_salt": "salt water"},
        "quirks": _OVERTURE_COMMON,
    },
})

# Census-family collections share the GEOID quirks; the MOE rules apply
# only to the ACS survey collections (LODES is administrative counts and
# carries no margins — saying otherwise there was just noise).
_CENSUS_COMMON = (
    "Federal or third-party data, not the city's — see the description. "
    "GEOID join keys: a block group id is 12 digits, its tract is the "
    "first 11 (`left(geoid, 11)`), and everything in the city starts "
    "`29510`.")
_ACS_COMMON = (
    " ACS estimates carry `*_moe` margins of error at the 90% "
    "confidence level — at block-group scale the margin often rivals the "
    "estimate, so treat any `*_cv` above 0.30 as unreliable and aggregate "
    "before concluding. Suppressed estimates are NULL (never zero): "
    "exclude them, don't count them. Medians cannot be summed or averaged "
    "into larger areas.")
NOTES.update({
    "acs-block-groups": {
        "fields": {
            "geoid": "12-digit block group GEOID — the family's join key",
            "tract": "11-digit tract GEOID, joins acs-tracts and cdc-places",
            "median_hh_income": "with _moe and _cv companions (B19013)",
            "pct_hh_no_vehicle": "zero-vehicle households, % (B25044)",
            "pct_people_of_color": "100 − pct_white_nh (B03002)",
            "pct_below_poverty": "income-to-poverty ratio < 1.00 (C17002)",
            "pct_rent_burdened": "renters paying 30%+ of income (B25070)",
            "pct_no_internet": "households with no internet (B28002)",
        },
        "quirks": _CENSUS_COMMON + _ACS_COMMON + " 53 of 314 block groups have NULL "
                  "median income (too few sample households). Block groups "
                  "with large group quarters (dorms, prisons) distort "
                  "household rates — check acs-tracts.group_quarters_pop.",
        "claim_checks": [
            f"SELECT 'null-income block groups is no longer 53 of 314' AS drifted\n"
            f"FROM (SELECT count(*) FILTER (median_hh_income IS NULL) AS a, count(*) AS b\n"
            f"      FROM '{BASE}/demographics/acs-block-groups/acs-block-groups.parquet')\n"
            f"WHERE a <> 53 OR b <> 314;"],
        "joins": "Spatially join city points (crime, 311, permits via "
                 "parcels) with ST_Within(pt, geometry), then GROUP BY "
                 "geoid. `tract` joins acs-tracts and cdc-places without "
                 "geometry. lodes-jobs and lodes-commutes share `geoid`. "
                 "Beyond the city: the us-census-catalog registry mirror "
                 "(data.source.coop/portolan-mirrors/us-census-catalog) "
                 "publishes the same ACS indicators for every US block "
                 "group — its block-groups collections share this `geoid`, "
                 "so St. Louis values can be ranked against the metro "
                 "(county prefix `29189`, Illinois side `17163`) or the "
                 "nation. See the demographics group AGENTS.md for a "
                 "validated query.",
        "example": (
            "-- Income quintile vs. car-free households: the equity gradient\n"
            "SELECT income_q, round(avg(pct_hh_no_vehicle), 1) AS pct_no_car\n"
            "FROM (\n"
            "  SELECT ntile(5) OVER (ORDER BY median_hh_income) AS income_q,\n"
            "         pct_hh_no_vehicle\n"
            f"  FROM '{BASE}/demographics/acs-block-groups/acs-block-groups.parquet'\n"
            "  WHERE median_hh_income IS NOT NULL)\n"
            "GROUP BY income_q ORDER BY income_q;"),
    },
    "acs-tracts": {
        "fields": {
            "geoid": "11-digit tract GEOID",
            "pct_uninsured": "no health insurance coverage (B27001)",
            "pct_with_disability": "civilian noninstitutionalized (B18101)",
            "group_quarters_pop": "institutional population flag (B26001)",
            "median_hh_income_black": "race-iterated income (B19013B) — "
                                      "tract is the finest level it exists",
        },
        "quirks": _CENSUS_COMMON + _ACS_COMMON + " This collection exists because these "
                  "tables have no block-group release. Race-iterated "
                  "medians are noisy even at tract level — check the _cv.",
        "joins": "acs-block-groups.tract = geoid; cdc-places.geoid = geoid. "
                 "The us-census-catalog registry mirror's tracts/tract-* "
                 "collections carry the same indicators for all ~85k US "
                 "tracts under the same `geoid` — the national context for "
                 "any city value (demographics group AGENTS.md has a "
                 "validated percentile query).",
    },
    "lodes-jobs": {
        "fields": {
            "geoid": "12-digit block group GEOID",
            "jobs_total": "jobs located here (workplace side, WAC C000)",
            "workers_resident": "employed residents (residence side, RAC)",
            "jobs_earn_low": "≤ $1,250/month; _mid, _high for the rest",
        },
        "quirks": _CENSUS_COMMON + " Administrative counts, not survey "
                  "estimates — no MOEs. Zero-filled: every block group is "
                  "present. jobs_total ≫ workers_resident marks a job "
                  "center whose daytime population dwarfs its census count.",
        "joins": "geoid = acs-block-groups.geoid — divide anything by "
                 "residents + jobs for ambient-population rates. This is "
                 "LODES 2023; the us-census-tiger registry catalog "
                 "(parquetry.geomermaids.com/census/catalog/catalog.json) "
                 "carries a LODES 2024 release and the raw TIGER/Line 2026 "
                 "boundary layers the city catalog does not mirror.",
    },
    "lodes-commutes": {
        "fields": {
            "home_geoid": "where the workers live (12-digit BG)",
            "work_geoid": "where their jobs are (12-digit BG)",
            "jobs": "workers with this home→work pair (S000)",
            "home_in_city": "with work_in_city, splits inbound/outbound/"
                            "internal flows",
        },
        "quirks": _CENSUS_COMMON + " Tabular — join a geoid to "
                  "acs-block-groups for geometry. Includes out-of-state "
                  "residents working in Missouri (Illinois commuters), but "
                  "NOT St. Louis residents working out of state, per the "
                  "LODES file structure.",
        "joins": "home_geoid / work_geoid = acs-block-groups.geoid = "
                 "lodes-jobs.geoid.",
        "example": (
            "-- Where do low-earnings workers employed downtown live?\n"
            "SELECT home_geoid, sum(jobs_earn_low) AS low_wage_workers\n"
            f"FROM '{BASE}/demographics/lodes-commutes/lodes-commutes.parquet'\n"
            "WHERE work_geoid LIKE '295101256%'  -- downtown tracts\n"
            "GROUP BY 1 ORDER BY 2 DESC LIMIT 10;"),
    },
    "holc-redlining": {
        "fields": {
            "grade": "A best / B still desirable / C declining / D "
                     "hazardous (redlined); one polygon is ungraded NULL",
            "label": "area id from the original map sheet (e.g. D4)",
            "fill": "the 1930s map's own hex color for the grade",
        },
        "quirks": "Mapping Inequality (University of Richmond) data, not "
                  "the city's — 1930s HOLC survey polygons, CC BY-NC-SA "
                  "4.0 (non-commercial; the one collection here with a "
                  "restrictive license). Boundaries were hand-drawn on "
                  "1930s street maps: expect slivers against modern "
                  "geographies.",
        "joins": "Spatial: ST_Within(ST_Centroid(bg.geometry), holc"
                 ".geometry) assigns each modern block group its 1930s "
                 "grade for persistence analysis.",
    },
    "cdc-places": {
        "fields": {
            "geoid": "11-digit tract GEOID",
            "foodinsecu": "food insecurity, % of adults (with _lo/_hi "
                          "95% confidence limits)",
            "lacktrpt": "lacked reliable transportation, % of adults",
            "casthma": "current asthma, % of adults",
            "access2": "no health insurance 18-64 — cross-check "
                       "acs-tracts.pct_uninsured",
        },
        "quirks": "CDC model-based small-area estimates, not direct "
                  "measurements of St. Louis residents: use for ranking "
                  "tracts and pattern-finding, not as precise local "
                  "values. Every measure has _lo/_hi 95% confidence "
                  "limits. Measure data years mix 2022 and 2023 (see "
                  "column descriptions).",
        "joins": "geoid = acs-tracts.geoid = acs-block-groups.tract. The "
                 "national tract release this extract comes from is also "
                 "on the registry: us-federal-data/health/places_tract "
                 "(data.source.coop/portolan-mirrors/us-federal-data) — "
                 "same measures, every US tract, for national comparison.",
    },
})

# Metro Transit (GTFS). Shared quirks first: these two are the catalog's
# only bi-state collections, and everything in them is a published
# schedule rather than an observation.
_GTFS_COMMON = (
    "Bi-State Development Agency dba Metro's data, not the city's — see "
    "the description. It is derived from Metro's static GTFS feed, so every "
    "count here describes the **published schedule**, not service actually "
    "operated. The feed carries no `feed_info.txt` and therefore no "
    "`feed_version`; the snapshot is identified by the archive's ETag and "
    "sha2-256 and by the `calendar.txt` window, which is this collection's "
    "temporal extent. Nothing is clipped to the city line: Metro is a "
    "bi-state agency and the network runs from Chesterfield Valley, "
    "Missouri to Shiloh-Scott, Illinois, so joins against city layers need "
    "a spatial filter, not an assumption. `weekday_trips` counts one "
    "reference service date (stated in README.md's processing notes) with "
    "`calendar_dates.txt` holiday exceptions applied; `trips_total` counts "
    "every service day in the feed.")

NOTES.update({
    "transit-stops": {
        "fields": {
            "stop_id": "GTFS stop id — the key stop_times.txt references; "
                       "`stop_code` (what riders see) is identical here",
            "stop_name": "`STREET @ CROSS STREET` plus NB/SB/EB/WB, or a "
                         "transit centre / MetroLink station name",
            "wheelchair_boarding": "1 = boardable by a rider in a "
                                   "wheelchair, 2 = not possible, NULL = "
                                   "unknown (one stop)",
            "n_routes": "distinct routes calling here; 4,672 of 5,215 "
                        "stops have exactly one",
            "routes_served": "their route_short_names, numeric first",
            "modes": "bus or rail — never both, see quirks",
            "weekday_trips": "trips on the reference weekday (max 361, "
                             "North Hanley Transit Center)",
            "trips_total": "trips on every service day in the feed",
        },
        "quirks": _GTFS_COMMON + " `modes` is only ever `bus` or `rail`: "
                  "Metro gives MetroLink platforms their own stop ids and "
                  "publishes no `parent_station`, so a station and the bus "
                  "stops outside it are separate rows — counting rail and "
                  "bus stops as distinct places is correct here, but "
                  "treating them as distinct *locations* is not.",
        "joins": "Spatial, always — there is no shared key with the city's "
                 "layers. Transform to EPSG:26915 before any distance "
                 "work: ST_Transform(geometry, 'EPSG:4326', 'EPSG:26915', "
                 "always_xy := true), then ST_DWithin in metres. "
                 "`transit-routes` joins by route_short_name, but that name "
                 "is not unique (Metro numbers its Missouri and Illinois "
                 "route sets from 1 independently).",
        "example": (
            "-- Transit access to the land bank: how many LRA vacant lots\n"
            "-- sit within 400 m of a Metro stop, and of a frequent one.\n"
            "-- Aggregate per lot, not per lot/stop pair: most lots have\n"
            "-- several stops in range, so a bare join counts pairs.\n"
            "-- Verified 2026-12-12: 7,993 vacant lots, 7,626 within 400 m,\n"
            "-- 2,846 within 400 m of a stop with 50+ weekday trips.\n"
            "INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs;\n"
            "WITH s AS (\n"
            "  SELECT ST_Transform(geometry, 'EPSG:4326', 'EPSG:26915',\n"
            "                      always_xy := true) AS g, weekday_trips\n"
            f"  FROM '{BASE}/transportation-infrastructure-and-utilities/"
            "transit-stops/transit-stops.parquet'),\n"
            "lra AS (\n"
            "  SELECT row_number() OVER () AS lot_id,\n"
            "         ST_Transform(ST_Centroid(geometry), 'EPSG:4326',\n"
            "                      'EPSG:26915', always_xy := true) AS g\n"
            f"  FROM '{BASE}/housing/lra-property/lra-property.parquet'\n"
            "  WHERE Usage ILIKE 'vacant lot'),\n"
            "near AS (\n"
            "  SELECT l.lot_id, max(s.weekday_trips) AS best_weekday_trips\n"
            "  FROM lra l JOIN s ON ST_DWithin(l.g, s.g, 400)\n"
            "  GROUP BY 1)\n"
            "SELECT (SELECT count(*) FROM lra)          AS vacant_lots,\n"
            "       count(*)                            AS within_400m,\n"
            "       count(*) FILTER (best_weekday_trips >= 50)\n"
            "                                           AS near_frequent\n"
            "FROM near;"),
        "claim_checks": [
            # Returns rows only if the stop counts quoted above have drifted
            # from the published file — i.e. after a feed change.
            f"SELECT count(*) AS stops,\n"
            f"       count(*) FILTER (n_routes = 1) AS single_route\n"
            f"FROM '{BASE}/transportation-infrastructure-and-utilities/"
            "transit-stops/transit-stops.parquet'\n"
            "HAVING count(*) <> 5215\n"
            "    OR count(*) FILTER (n_routes = 1) <> 4672;",
        ],
    },
    "transit-routes": {
        "fields": {
            "route_id": "GTFS route id — the unique key; "
                        "`route_short_name` is not unique",
            "route_type": "GTFS mode code: 3 = Bus, 2 = Rail (MetroLink)",
            "mode": "derived coarse split, bus or rail",
            "direction_id": "0 or 1; the spec gives them no fixed meaning, "
                            "read `direction_headsign`",
            "shape_id": "the alignment published here — the longest of the "
                        "direction's shapes",
            "n_shapes": "shape variants set aside; > 1 means short-turns "
                        "or deviations are not shown",
            "length_km": "length of the published line, measured in "
                         "EPSG:26915",
            "route_color": "Metro publishes FFFFFF for all 59 bus routes; "
                           "only MetroLink has real colors",
            "weekday_trips": "trips on the reference weekday; 0 for the "
                             "four route records of the other schedule "
                             "period",
        },
        "quirks": _GTFS_COMMON + " One row per (route_id, direction_id) — "
                  "122 rows over 63 route records. Metro publishes the "
                  "MetroLink Blue and Red lines as two route records each, "
                  "one per schedule period in the feed, so each line "
                  "appears up to four times and four route-directions have "
                  "`weekday_trips = 0`. Filter `weekday_trips > 0` for the "
                  "network in service on the reference date. A GTFS shape "
                  "approximates the path a vehicle follows; it is not a "
                  "survey of the right-of-way, so it will not line up "
                  "exactly with the city's `streets` centerlines.",
        "joins": "`transit-stops` by route_short_name (not unique — prefer "
                 "a spatial join, or rebuild the exact membership from the "
                 "feed's trips.txt/stop_times.txt). Spatially: against "
                 "`streets` for the corridors a route follows, and against "
                 "`acs-block-groups.pct_commute_transit` to compare "
                 "supplied service with reported transit commuting.",
        "example": (
            "-- Where the scheduled network is densest: route-kilometres\n"
            "-- inside each city neighborhood, counting only the route\n"
            "-- records in service on the reference weekday.\n"
            "-- Verified 2026-12-12: Central West End 48.4 km, Downtown\n"
            "-- West 47.1, Baden 28.3, Midtown 22.7.\n"
            "INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs;\n"
            "SELECT n.NHD_NAME,\n"
            "       round(sum(ST_Length(ST_Transform(\n"
            "         ST_Intersection(r.geometry, n.geometry),\n"
            "         'EPSG:4326', 'EPSG:26915', always_xy := true)) / 1000),\n"
            "         1) AS route_km\n"
            f"FROM '{BASE}/transportation-infrastructure-and-utilities/"
            "transit-routes/transit-routes.parquet' r\n"
            f"JOIN '{BASE}/urban-development-and-planning/neighborhoods/"
            "neighborhoods.parquet' n\n"
            "  ON ST_Intersects(r.geometry, n.geometry)\n"
            "WHERE r.weekday_trips > 0\n"
            "GROUP BY 1 ORDER BY 2 DESC LIMIT 10;"),
        "claim_checks": [
            # Returns rows only if the route-record counts quoted above have
            # drifted from the published file — i.e. after a feed change.
            f"SELECT count(*) AS route_directions,\n"
            f"       count(DISTINCT route_id) AS route_records,\n"
            f"       count(*) FILTER (weekday_trips = 0) AS off_period\n"
            f"FROM '{BASE}/transportation-infrastructure-and-utilities/"
            "transit-routes/transit-routes.parquet'\n"
            "HAVING count(*) <> 122\n"
            "    OR count(DISTINCT route_id) <> 63\n"
            "    OR count(*) FILTER (weekday_trips = 0) <> 4;",
        ],
    },
})


# Documented joins for the tabular collections whose PMTiles are
# join-materialized (kept in sync with tools/make_joined_pmtiles.py JOINS).
from make_joined_pmtiles import JOINS  # noqa: E402


def join_section(coll_id: str) -> list:
    if coll_id not in JOINS:
        return []
    spec = JOINS[coll_id]
    right = spec["right"]
    right_url = f"{BASE}/{coll_rel(right)}/{right}.parquet"
    left_url = f"{BASE}/{coll_rel(coll_id)}/{coll_id}.parquet"
    sql = (
        f"INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs;\n"
        f"COPY (\n"
        f"  SELECT {spec['select']}, p.geometry\n"
        f"  FROM '{left_url}' t\n"
        f"  JOIN '{right_url}' p\n"
        f"    ON {spec['on']}\n")
    if spec["mode"] == "aggregate":
        sql += f"  GROUP BY {spec.get('group', 'p.NHD_NAME, p.geometry')}\n"
    elif spec["mode"] == "summary":
        sql += f"  GROUP BY {spec['group']}\n"
    sql += f") TO '{coll_id}-geo.parquet' (FORMAT PARQUET, COMPRESSION ZSTD);"
    return [
        "## Reproduce the geometry join",
        "",
        "This collection is published as plain (non-geo) Parquet, exactly as "
        f"the city publishes it; its map layer (`{coll_id}.pmtiles`) is "
        f"materialized by joining to `{right}`. To build your own GeoParquet:",
        "",
        "```sql", sql, "```",
        "",
        "Then convert as needed:",
        "",
        "```bash",
        f"gpio convert geoparquet {coll_id}-geo.parquet {coll_id}-geo-optimized.parquet",
        f"gpio convert geopackage {coll_id}-geo.parquet {coll_id}.gpkg",
        f"gpio convert shapefile {coll_id}-geo.parquet {coll_id}.shp",
        "```",
        "",
    ]


def collection_agents(coll_id: str) -> str:
    src = SOURCES[coll_id]
    coll = json.loads((CATALOG / coll_rel(coll_id) / "collection.json").read_text())
    notes = NOTES.get(coll_id, {})
    desc = DESCRIPTIONS.get(coll_id, {}).get("description", "")
    n = coll.get("table:row_count", "?")
    geom = coll.get("geoparquet:geometry_type")
    geom_list = coll.get("geoparquet:geometry_types")
    if not geom and geom_list:
        geom = "mixed — " + ", ".join(geom_list)
    url = f"{BASE}/{coll_rel(coll_id)}/{coll_id}.parquet"

    out = [f"# AGENTS.md — {src['title']}", ""]
    out += [f"{desc}" if desc else src["title"], ""]
    out += [f"{n:,} rows" .replace(",", " ") if isinstance(n, int) else str(n)]
    out[-1] = (f"{n:,} rows; geometry: {geom} (WGS84 lon/lat unless noted)."
               if geom else f"{n:,} rows; tabular (no geometry).")
    out += ["", "## Access", "", "```sql",
            "INSTALL httpfs; LOAD httpfs;  -- DuckDB",
            f"SELECT * FROM '{url}' LIMIT 5;", "```", ""]
    local_pm = CATALOG / coll_rel(coll_id) / f"{coll_id}.pmtiles"
    if geom and src["type"] == "overture" and not local_pm.exists():
        from sources import OVERTURE_RELEASE, OVERTURE_TILES, \
            OVERTURE_TILES_RELEASE
        if OVERTURE_TILES_RELEASE == OVERTURE_RELEASE:
            tiles_rel_note = f"The tiles are the same release, {OVERTURE_TILES_RELEASE}."
        else:
            tiles_rel_note = (
                f"The tiles are release {OVERTURE_TILES_RELEASE}, "
                f"newer than the {OVERTURE_RELEASE} extract — Overture "
                "removes older tile builds from its bucket.")
        out += [f"PMTiles for maps: Overture's own global theme tiles at "
                f"`{OVERTURE_TILES}/{src['theme']}.pmtiles` "
                f"(layers {', '.join('`' + t + '`' for t in src['types'])}), "
                f"styled by `styles/*.json` — `styles/default.json` is the "
                "default. Not clipped to St. Louis: only the Parquet is the "
                f"extract. {tiles_rel_note}", ""]
    elif geom:
        out += [f"PMTiles for maps: `{BASE}/{coll_rel(coll_id)}/{coll_id}.pmtiles` "
                f"(layer `{coll_id}`), styled by `styles/*.json` — "
                "`styles/default.json` is the default.", ""]
    fields = notes.get("fields")
    if fields:
        out += ["## Key fields", ""]
        out += [f"- `{k}` — {v}" for k, v in fields.items()]
        out += [""]
    out += ["Full schema: `table:columns` in collection.json.", ""]
    if notes.get("quirks"):
        out += ["## Quirks", "", notes["quirks"], ""]
    # Contradiction queries for the hand-written numbers above: each
    # returns rows only when the claim has drifted from the published
    # data. tests/check_published_docs.py runs them in CI.
    for chk in notes.get("claim_checks", []):
        out += ["<!-- claim-check", chk, "-->", ""]
    if notes.get("joins"):
        out += ["## Joins", "", notes["joins"], ""]
    out += join_section(coll_id)
    if notes.get("example"):
        out += ["## Example", "", "```sql", notes["example"], "```", ""]
    rel = coll_rel(coll_id)
    if src["type"] == "overture":
        from sources import OVERTURE_RELEASE, OVERTURE_S3
        out += ["## Links", "",
                f"- [View on the data browser]({BROWSER}/#/{rel}/collection.json) "
                "— map, styles, legends, downloads",
                f"- [Browse on Source Cooperative]({BROWSE}/{rel}/) — rendered "
                "README and file listing",
                f"- [Overture {src['theme']} theme guide]({src['docs']}) "
                "— what the theme models, how Overture builds it, how to "
                "query it",
                ] + [
                f"- [Overture schema reference: {t}]"
                f"(https://docs.overturemaps.org/schema/reference/"
                f"{src['theme']}/{t}/) — every field of the `{t}` feature type"
                for t in src["types"]
                ] + [
                "", "## Provenance", "",
                f"St. Louis-bbox extract of the [Overture Maps Foundation]"
                f"(https://overturemaps.org/) {src['theme']} theme, release "
                f"{OVERTURE_RELEASE} "
                f"(`{OVERTURE_S3}/theme={src['theme']}/`) — **not** City of "
                f"St. Louis data. License: {src['license']} (see "
                "[Overture attribution](https://docs.overturemaps.org/attribution/)). "
                f"Synced {coll.get('updated', '')}.", ""]
        return "\n".join(out)
    if src["type"] == "gtfs":
        from sources import GTFS_DEV_PAGE, GTFS_FEED_URL, GTFS_SPEC
        from write_metadata import gtfs_feed_info
        feed = gtfs_feed_info()
        snapshot = ""
        if feed:
            snapshot = (
                f" Feed snapshot: ETag `{feed.get('etag', '')}`, sha2-256 "
                f"`{feed.get('sha256', '')}`, tables last written "
                f"{feed.get('built', '')}, `calendar.txt` service window "
                f"{feed.get('service_start', '')} to "
                f"{feed.get('service_end', '')}, reference weekday "
                f"{feed.get('reference_weekday', '')}.")
        out += ["## Links", "",
                f"- [View on the data browser]({BROWSER}/#/{rel}/collection.json) "
                "— map, styles, legends, downloads",
                f"- [Browse on Source Cooperative]({BROWSE}/{rel}/) — rendered "
                "README and file listing",
                f"- [Metro Transit developer resources]({GTFS_DEV_PAGE}) — "
                "where the feed is published, and its Terms of Use",
                f"- [GTFS Schedule reference]({GTFS_SPEC}) — the "
                "specification every source field here comes from",
                "", "## Provenance", "",
                f"Derived by this mirror from the static GTFS feed published "
                f"by {src['attribution']} — **not** City of St. Louis data. "
                f"Source: {GTFS_FEED_URL}. License: {src['license']} — Metro "
                f"grants \"non-exclusive, limited and revocable rights to "
                f"use, reproduce, and redistribute\" the data under the "
                f"Terms of Use at {src['license_url']}, and provides it \"on "
                f"an 'as is' and 'as available' basis\".{snapshot} "
                f"Synced {coll.get('updated', '')}.", ""]
        return "\n".join(out)
    if src["type"] == "census":
        from write_metadata import census_source_url
        out += ["## Links", "",
                f"- [View on the data browser]({BROWSER}/#/{rel}/collection.json) "
                "— map, styles, legends, downloads",
                f"- [Browse on Source Cooperative]({BROWSE}/{rel}/) — rendered "
                "README and file listing",
                f"- [{src['attribution']} documentation]({src['docs']})",
                "", "## Provenance", "",
                f"Published by {src['attribution']} — **not** City of "
                f"St. Louis data; St. Louis extract by this mirror. Source: "
                f"{census_source_url(src['dataset'])}. License: "
                f"{src['license']} ({src['license_url']}). "
                f"Synced {coll.get('updated', '')}.", ""]
        return "\n".join(out)
    if coll_id == "area-schools":
        from sources import (AREA_SCHOOLS_CODEBOOK, AREA_SCHOOLS_PSS_PAGE,
                             AREA_SCHOOLS_PSS_URL, AREA_SCHOOLS_PUBLIC_PAGE,
                             AREA_SCHOOLS_PUBLIC_URL)
        out += ["## Links", "",
                f"- [View on the data browser]({BROWSER}/#/{rel}/collection.json) "
                "— map, styles, legends, downloads",
                f"- [Browse on Source Cooperative]({BROWSE}/{rel}/) — rendered "
                "README and file listing",
                f"- [NCES Public School Characteristics]({AREA_SCHOOLS_PUBLIC_PAGE}) "
                "— public schools, ArcGIS Hub dataset page",
                f"- [NCES Private School Universe Survey (PSS)]({AREA_SCHOOLS_PSS_PAGE}) "
                "— private schools, IES Resource Library",
                f"- [PSS codebook]({AREA_SCHOOLS_CODEBOOK}) — decodes the "
                "private side's coded grade-level columns",
                "", "## Provenance", "",
                f"Merged by this mirror from two NCES products — **not** "
                "City of St. Louis data. Public: "
                f"[Public School Characteristics 2024-25]({AREA_SCHOOLS_PUBLIC_URL}) "
                "(NCES EDGE/Common Core of Data), St. Louis city + county, "
                "open schools only. Private: "
                f"[PSS 2023-24]({AREA_SCHOOLS_PSS_URL}) public-use data "
                "(IES), Missouri, St. Louis city + county. Both are federal "
                f"works, public domain under 17 U.S.C. § 105 ({src['license_url']}). "
                f"Synced {coll.get('updated', '')}.", ""]
        return "\n".join(out)
    if coll_id == "tornado-assistance":
        from sources import OPENFEMA_IHP_DATASET_PAGE
        out += ["## Links", "",
                f"- [View on the data browser]({BROWSER}/#/{rel}/collection.json) "
                "— map, styles, legends, downloads",
                f"- [Browse on Source Cooperative]({BROWSE}/{rel}/) — rendered "
                "README and file listing",
                f"- [OpenFEMA dataset page & field dictionary]"
                f"({OPENFEMA_IHP_DATASET_PAGE})",
                "", "## Provenance", "",
                "FEMA's OpenFEMA v2 API — **not** City of St. Louis data. "
                f"Source: {OPENFEMA_IHP_DATASET_PAGE}. Federal work, public "
                f"domain under 17 U.S.C. § 105 ({src['license_url']}). "
                f"Synced {coll.get('updated', '')}.", ""]
        return "\n".join(out)
    if coll_id == "mortgage-lending":
        from sources import HMDA_FIELDS_PAGE, HMDA_YEARS
        out += ["## Links", "",
                f"- [View on the data browser]({BROWSER}/#/{rel}/collection.json) "
                "— map, styles, legends, downloads",
                f"- [Browse on Source Cooperative]({BROWSE}/{rel}/) — rendered "
                "README and file listing",
                f"- [FFIEC HMDA LAR data fields]({HMDA_FIELDS_PAGE})",
                "- [FFIEC HMDA Data Browser](https://ffiec.cfpb.gov/data-browser/)",
                "", "## Provenance", "",
                "FFIEC/CFPB HMDA Loan Application Register — **not** City "
                f"of St. Louis data. Filing years {HMDA_YEARS[0]}-"
                f"{HMDA_YEARS[-1]}. No explicit per-dataset license found; "
                f"a federal work, treated as public domain ({src['license_url']}). "
                f"Synced {coll.get('updated', '')}.", ""]
        return "\n".join(out)
    if src.get("external"):
        # msd-cso-areas: not a City of St. Louis dataset or portal page —
        # same reasoning as the overture/gtfs/census branches above.
        out += ["## Links", "",
                f"- [View on the data browser]({BROWSER}/#/{rel}/collection.json) "
                "— map, styles, legends, downloads",
                f"- [Browse on Source Cooperative]({BROWSE}/{rel}/) — rendered "
                "README and file listing",
                f"- [Source ArcGIS service]({src['service']}) — Missouri "
                "DNR's statewide CSO_Areas layer; this layer has no portal "
                "dataset page",
                "", "## Provenance", "",
                f"Mirror of one feature from [{src['title']}]({src['service']}), "
                f"published by {src['producer']} — **not** City of "
                f"St. Louis data. Source: {src['service']}. No explicit "
                "license is published — see the source service. "
                f"Synced {coll.get('updated', '')}.", ""]
        return "\n".join(out)
    out += ["## Links", "",
            f"- [View on the data browser]({BROWSER}/#/{rel}/collection.json) "
            "— map, styles, legends, downloads",
            f"- [Browse on Source Cooperative]({BROWSE}/{rel}/) — rendered "
            "README and file listing",
            f"- [Source dataset]({src['portal_page']}) on the City of "
            "St. Louis open data portal",
            "", "## Provenance", "",
            f"Mirror of [{src['title']}]({src['portal_page']}) from the City "
            f"of St. Louis; source: {src.get('service') or src.get('url')}. "
            "No explicit license is published — see the source page. "
            f"Synced {coll.get('updated', '')}.", ""]
    return "\n".join(out)


# Counts the root AGENTS quotes, computed from the built catalog at
# generation time so they cannot drift from the data.
def _row_count(coll_id: str) -> int:
    f = CATALOG / coll_rel(coll_id) / "collection.json"
    return json.loads(f.read_text()).get("table:row_count")


def _count(sql: str) -> int:
    import subprocess
    out = subprocess.run(["duckdb", "-noheader", "-list", "-c", sql],
                         capture_output=True, text=True)
    return int(out.stdout.strip())


def root_agents() -> str:
    """The catalog-root AGENTS.md.

    Built here rather than at import time: every number in it is counted
    from the built catalog, including one DuckDB query against a parquet
    file, and `catalog/**/*.parquet` is a gitignored artifact. Computing
    them at import made the whole module unimportable on a clone that had
    not run the pipeline — which is every CI run and every scoped rebuild
    of a single collection.
    """
    # Counted rather than stated: the catalog has grown from the original 20.
    collection_files = list(CATALOG.glob("*/*/collection.json"))
    n_collections = len(collection_files)
    # Count from the committed collection.json's own `rel: pmtiles` link
    # rather than globbing `*.pmtiles` on disk: the tiles themselves are a
    # gitignored build artifact, so a clone with no local build (same
    # quirk `_count` above works around) would otherwise undercount to 0.
    n_tiled = sum(
        1 for f in collection_files
        if any(link.get("rel") == "pmtiles"
               for link in json.loads(f.read_text()).get("links", []))
    )
    # environment/canopy-height-2020 is a raster, not GeoParquet. Counted
    # from its COG media type so the sentence below never claims a
    # cloud-optimized GeoTIFF is a parquet file.
    n_raster = sum(
        1 for f in collection_files
        if any(a.get("type") == COG_TYPE for a in
               json.loads(f.read_text()).get("assets", {}).values())
    )
    n_vector = n_collections - n_raster
    formats = ("GeoParquet and PMTiles" if n_tiled == n_vector
               else f"GeoParquet, {n_tiled} of them also as PMTiles")
    raster_clause = ""
    if n_raster:
        raster_clause = (
            f", and {n_raster} as "
            f"{'a cloud-optimized GeoTIFF' if n_raster == 1 else 'cloud-optimized GeoTIFFs'}")
    parcels_n = _row_count("parcels")
    # Prefer the local build artifact; fall back to the published URL so a
    # root-AGENTS.md-only regen works on a clone with no local parquet
    # (`catalog/**/*.parquet` is gitignored).
    local_311 = CATALOG / "government" / "csb-311-requests" / "csb-311-requests.parquet"
    src_311 = str(local_311) if local_311.exists() else f"{BASE}/government/csb-311-requests/csb-311-requests.parquet"
    null_geom_311 = _count(
        f"INSTALL httpfs; LOAD httpfs; SELECT count(*) FROM '{src_311}' "
        "WHERE geometry IS NULL")
    return f"""# AGENTS.md — City of St. Louis Open Data (Cloud-Native Mirror)

{n_collections} collections mirrored from the [City of St. Louis open data
portal](https://www.stlouis-mo.gov/data/): {n_vector} as {formats}{raster_clause}. Everything is
range-readable over HTTPS — no download needed.

## Access pattern

```sql
INSTALL httpfs; LOAD httpfs; INSTALL spatial; LOAD spatial;  -- DuckDB
SELECT * FROM '{BASE}/urban-development-and-planning/parcels/parcels.parquet' LIMIT 5;
```

Catalog root: `{BASE}/catalog.json`. Every collection has its own
AGENTS.md with fields, quirks, and joins.

## Querying this data with an agent

1. **Read this catalog's AGENTS.md tree** — this file, then the group and
   collection AGENTS.md linked by `rel: agents` on each `catalog.json`/
   `collection.json` — every one carries tested DuckDB queries, join keys,
   and data quirks for that layer.
2. **Load the reading-portolan skill** — the definitive guide for querying
   any Portolan catalog (STAC metadata, DuckDB over GeoParquet/Parquet, COGs,
   PMTiles maps, cross-collection joins). Claude Code:
   `/plugin marketplace add portolan-sdi/portolan-skills` then
   `/plugin install portolan@portolan-skills`. No plugin support? Read it
   raw: https://raw.githubusercontent.com/portolan-sdi/portolan-skills/main/skills/reading-portolan/SKILL.md
   Ground truth for the format is the
   [Portolan specification](https://github.com/portolan-sdi/portolan-spec).
3. Geometry here is WGS84 lon/lat (EPSG:4326); transform to EPSG:26915
   (UTM 15N, meters) before any distance math — see "Read this first" below.
4. Browsing or an LLM-ready summary: the [314maps data browser](https://research.taylorgeospatial.org/314maps/)
   and its [llms.txt](https://research.taylorgeospatial.org/314maps/llms.txt) mirror
   this catalog's data for humans and agents; [registry.portolan-sdi.org](https://registry.portolan-sdi.org)
   lists every other registered Portolan catalog.

## The join graph

`parcels` is the hub ({parcels_n:,} rows):

- `property-sales.AsrParcelId` = `parcels.ParcelId`
- `lra-property.Handle` / `tax-abated-parcels.HANDLE` = `parcels.HANDLE`
- `parcels.NBRHD` = `neighborhoods.NHD_NUM` = `csb-311-requests.NEIGHBORHOOD`
- `parcels.WARD` = `wards.DISTRICT`; spatial joins work for everything else

## Read this first

- All geometry is WGS84 lon/lat (EPSG:4326).
- `csb-311-requests` has {null_geom_311:,} rows with NULL geometry — table counts ≠ map counts.
- Access-style booleans appear as 0/-1 (e.g. `parcels.VacantLot`: -1 = vacant).
- No explicit data license is published by the city; each collection's
  `rel: license` link points at its portal page.
- The 10 `overture-*` collections are NOT city data: they are St. Louis
  bbox extracts of Overture Maps Foundation global datasets (keyword
  `overture`), included to show the catalog blending in outside data. Their
  PMTiles are Overture's own global theme tiles, not files in this catalog
  (except `overture-addresses`, tiled locally — the global addresses
  tileset has no St. Louis coverage).
- The 6 `demographics/` collections are NOT city data either: ACS 2020-2024
  (with margins of error — read a block group's `*_cv` before trusting it),
  LODES 2023 jobs, 1930s HOLC redlining grades (CC BY-NC-SA — the one
  non-commercial license here), and CDC PLACES modeled health estimates.
  GEOIDs join them to each other; spatial joins tie them to everything
  else. The demographics group AGENTS.md has worked cross-dataset queries.
- `transit-stops` and `transit-routes` are NOT city data either, and they
  are the only collections here that are **bi-state**: both are derived
  from the static GTFS feed of Bi-State Development Agency dba Metro, whose
  network runs from Chesterfield Valley, Missouri to Shiloh-Scott,
  Illinois. Nothing in them is clipped to the city line, so a join against
  a city layer needs a spatial filter rather than an assumption. Every
  count in them describes the published schedule, not service operated.
- The catalog is a mirror, not an official city service. `updated` on each
  object is the sync time.

## Beyond the city line: the Portolan registry

St. Louis data stops at the city boundary (FIPS `29510` — the city is its
own county-equivalent). Three other catalogs on the
[Portolan registry](https://github.com/portolan-sdi/portolan-registry) pick
up where it stops, over the same join keys:

- **[US Census demographics](https://data.source.coop/portolan-mirrors/us-census-catalog/catalog.json)**
  (`portolan-mirrors/us-census-catalog`) — the same curated ACS indicators
  as `demographics/` for every US block group, tract, county, state, ZCTA
  and place. Shares `geoid` with the demographics collections: prefix
  `29510` is this city, `29189` is St. Louis County, `17163` is St. Clair
  County on the Illinois side.
- **[US Census TIGER/Line](https://parquetry.geomermaids.com/census/catalog/catalog.json)**
  (`us-census-tiger`) — the raw TIGER 2026 boundary layers this catalog
  does not mirror (county subdivisions, school and legislative districts),
  plus ACS 2024 and LODES 2024 releases.
- **[US Federal Data](https://data.source.coop/portolan-mirrors/us-federal-data/catalog.json)**
  (`portolan-mirrors/us-federal-data`) — county-keyed federal datasets
  where `county_geoid = '29510'` selects the city: FEMA disaster
  declarations, QCEW employment and wages by industry, BEA regional
  accounts, IPEDS colleges, USACE port tonnage, CDC PLACES nationwide.

The demographics group
[AGENTS.md]({BASE}/demographics/AGENTS.md) ends with validated queries
joining this catalog to those three.
"""


# Worked cross-dataset queries for the demographics group AGENTS.md. Every
# query below was run against the built catalog and the result lines are the
# actual output — if a sync changes them materially, re-run and update.
DEMOGRAPHICS_ANALYSIS = f"""## Cross-dataset analysis

The point of this group: census context turns the city's own data into
answers about equity. Every query below runs as-is in DuckDB and was
validated against the published files. Two ground rules first:

- **Distances**: geometry is WGS84 lon/lat. DuckDB's `ST_Distance_Sphere`
  reads coordinates in the wrong axis order for these files (it treated a
  longitude step as latitude in testing), so for meters, transform to UTM
  15N first: `ST_Transform(geom, 'EPSG:4326', 'EPSG:26915', always_xy :=
  true)` — then `ST_Distance`/`ST_DWithin` are in meters.
- **Reliability**: ACS block-group estimates are noisy. Check `*_cv`
  (over 0.30 = unreliable) before leaning on any single block group;
  quintile/grade aggregates like the ones below are the safe pattern.

### 1. Is the LRA land bank racially and economically concentrated?

```sql
INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs;
WITH lra AS (
  SELECT ST_Centroid(geometry) AS pt
  FROM '{BASE}/housing/lra-property/lra-property.parquet'
  WHERE geometry IS NOT NULL),
bg AS (
  SELECT geoid, geometry, population, pct_black, median_hh_income,
         ntile(5) OVER (ORDER BY median_hh_income) AS income_q
  FROM '{BASE}/demographics/acs-block-groups/acs-block-groups.parquet'
  WHERE median_hh_income IS NOT NULL AND population > 0),
counts AS (
  SELECT bg.geoid, any_value(bg.income_q) AS income_q,
         any_value(bg.pct_black) AS pct_black,
         any_value(bg.population) AS population, count(lra.pt) AS n
  FROM bg LEFT JOIN lra ON ST_Within(lra.pt, bg.geometry)
  GROUP BY bg.geoid)
SELECT income_q AS income_quintile,
       round(avg(pct_black), 1) AS avg_pct_black,
       sum(n) AS lra_parcels,
       round(1000.0 * sum(n) / sum(population), 1) AS lra_per_1000_residents
FROM counts GROUP BY 1 ORDER BY 1;
-- 2026-08 sync: quintile 1 (avg 75.6% Black) holds 117.1 LRA parcels per
-- 1,000 residents; quintile 5 (15.6% Black) holds 1.1 — a 100x gradient.
```

### 2. Does 311 response time track income?

```sql
INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs;
WITH bg AS (
  SELECT geoid, geometry, median_hh_income,
         ntile(5) OVER (ORDER BY median_hh_income) AS income_q
  FROM '{BASE}/demographics/acs-block-groups/acs-block-groups.parquet'
  WHERE median_hh_income IS NOT NULL),
req AS (
  SELECT geometry,
         date_diff('day', DATETIMEINIT, DATETIMECLOSED) AS days_to_close
  FROM '{BASE}/government/csb-311-requests/csb-311-requests.parquet'
  WHERE geometry IS NOT NULL AND DATETIMECLOSED IS NOT NULL
    AND DATETIMEINIT >= TIMESTAMP '2023-01-01'
    AND "GROUP" = 'Trash/Debris/Green Waste')
SELECT bg.income_q, count(*) AS requests,
       round(median(req.days_to_close), 1) AS median_days,
       round(avg(req.days_to_close), 1) AS avg_days
FROM req JOIN bg ON ST_Within(req.geometry, bg.geometry)
GROUP BY 1 ORDER BY 1;
-- 2026-08 sync: the median is 3 days in every quintile — but the mean runs
-- 17.2 days (poorest) to 10.6 (richest). Typical service is equal; the
-- long tail of unresolved cases concentrates in poor block groups. Always
-- control for request category: the mix differs by neighborhood.
```

### 3. Where do building permits go?

```sql
INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs;
WITH bg AS (
  SELECT geoid, geometry, housing_units, median_hh_income,
         ntile(5) OVER (ORDER BY median_hh_income) AS income_q
  FROM '{BASE}/demographics/acs-block-groups/acs-block-groups.parquet'
  WHERE median_hh_income IS NOT NULL AND housing_units > 0),
located AS (
  SELECT ST_Centroid(par.geometry) AS pt,
         try_cast(pm.ESTPROJECTCOST AS DOUBLE) AS cost
  FROM '{BASE}/housing/electrical-permits/electrical-permits.parquet' pm
  JOIN '{BASE}/urban-development-and-planning/parcels/parcels.parquet' par
    ON pm.HANDLE = par.HANDLE
  WHERE try_cast(pm.APPDATE AS TIMESTAMP) >= TIMESTAMP '2020-01-01'
    AND try_cast(pm.ESTPROJECTCOST AS DOUBLE) > 0
    AND par.geometry IS NOT NULL),
per_bg AS (
  SELECT bg.geoid, any_value(bg.income_q) AS income_q,
         any_value(bg.housing_units) AS housing_units,
         count(l.pt) AS permits, coalesce(sum(l.cost), 0) AS invested
  FROM bg LEFT JOIN located l ON ST_Within(l.pt, bg.geometry)
  GROUP BY bg.geoid)
SELECT income_q, sum(permits) AS permits,
       round(sum(invested) / 1e6, 1) AS total_millions,
       round(sum(invested) / sum(housing_units)) AS dollars_per_unit
FROM per_bg GROUP BY 1 ORDER BY 1;
-- 2026-08 sync: 6,170 electrical permits since 2020 in the poorest
-- quintile vs 16,431 in the fourth. Dollar totals are lumpier — one
-- hospital project outweighs a neighborhood — so read counts, not dollars,
-- as the disinvestment signal. Same pattern works for plumbing-permits,
-- mechanical-permits, occupancy-permits.
```

### 4. How far are car-free households from food stores?

```sql
INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs;
WITH stores AS (
  SELECT ST_Transform(geometry, 'EPSG:4326', 'EPSG:26915',
                      always_xy := true) AS g
  FROM '{BASE}/business-and-industry/overture-places/overture-places.parquet'
  WHERE basic_category = 'food_and_beverage_store'),
bg AS (
  SELECT geoid, households, pct_hh_no_vehicle,
         ST_Transform(ST_Centroid(geometry), 'EPSG:4326', 'EPSG:26915',
                      always_xy := true) AS c
  FROM '{BASE}/demographics/acs-block-groups/acs-block-groups.parquet'
  WHERE households > 0 AND pct_hh_no_vehicle IS NOT NULL),
nearest AS (
  SELECT bg.geoid, any_value(bg.pct_hh_no_vehicle) AS no_veh,
         min(ST_Distance(bg.c, s.g)) AS dist_m
  FROM bg CROSS JOIN stores s GROUP BY bg.geoid)
SELECT CASE WHEN no_veh >= 20 THEN '20%+ car-free' ELSE 'under 20%' END
         AS bucket,
       count(*) AS bgs,
       round(median(dist_m)) AS median_m_to_food_store,
       round(100.0 * count(*) FILTER (WHERE dist_m <= 400) / count(*), 1)
         AS pct_within_400m
FROM nearest GROUP BY 1 ORDER BY 1;
-- 2026-08 sync: car-free-heavy block groups sit slightly CLOSER to food
-- stores (median 339 m vs 379 m) — car-freeness tracks density. Caveat:
-- Overture's category lumps corner stores with supermarkets, so this
-- measures proximity to any food retail, not to a full grocery.
```

### 5. Do the 1930s redlining grades still predict outcomes?

```sql
INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs;
SELECT h.grade,
       count(*) AS block_groups,
       round(avg(bg.median_hh_income)) AS avg_median_income,
       round(avg(bg.median_home_value)) AS avg_home_value,
       round(avg(bg.pct_vacant_units), 1) AS avg_pct_vacant
FROM '{BASE}/demographics/acs-block-groups/acs-block-groups.parquet' bg
JOIN '{BASE}/demographics/holc-redlining/holc-redlining.parquet' h
  ON ST_Within(ST_Centroid(bg.geometry), h.geometry)
WHERE h.grade IS NOT NULL
GROUP BY 1 ORDER BY 1;
-- 2026-08 sync: A-graded areas average $81,467 median income today,
-- D-graded $54,155 — nine decades after the maps were drawn. ACS vacancy
-- runs 7.7% (A) to 21.7% (C). D's home values are pulled up by
-- now-gentrified downtown-adjacent areas — worth its own follow-up query.
```

### 6. Crime rates without the daytime-population lie

```sql
INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs;
WITH cr AS (
  SELECT geometry
  FROM '{BASE}/law-safety-and-justice/crime/crime.parquet'
  WHERE geometry IS NOT NULL AND CrimeAgainst = 'Person'),
bg AS (
  SELECT a.geoid, a.geometry, a.population, j.jobs_total
  FROM '{BASE}/demographics/acs-block-groups/acs-block-groups.parquet' a
  JOIN '{BASE}/demographics/lodes-jobs/lodes-jobs.parquet' j USING (geoid)),
counts AS (
  SELECT bg.geoid, any_value(bg.population) AS pop,
         any_value(bg.jobs_total) AS jobs, count(cr.geometry) AS crimes
  FROM bg LEFT JOIN cr ON ST_Within(cr.geometry, bg.geometry)
  GROUP BY bg.geoid)
SELECT geoid, crimes, pop, jobs,
       round(1000.0 * crimes / nullif(pop, 0)) AS per_1000_residents,
       round(1000.0 * crimes / (pop + jobs)) AS per_1000_ambient
FROM counts
ORDER BY per_1000_residents DESC NULLS LAST LIMIT 8;
-- 2026-08 sync: block group 295101270002 (341 residents, 2,759 jobs)
-- drops from 1,261 crimes per 1,000 residents to 139 per 1,000 ambient
-- population — a 9x correction. Per-capita crime maps overstate job
-- centers; LODES is the fix.
```

### 7. The city against the nation — other registry catalogs

City data stops at the city line; three
[Portolan registry](https://github.com/portolan-sdi/portolan-registry)
catalogs continue past it on the same keys (see the root AGENTS.md).
The same `geoid` columns index the national
[us-census-catalog](https://data.source.coop/portolan-mirrors/us-census-catalog/catalog.json)
mirror, so any city indicator can be placed in the national distribution:

```sql
INSTALL httpfs; LOAD httpfs;
WITH nation AS (
  SELECT geoid, median_hh_income,
         percent_rank() OVER (ORDER BY median_hh_income) AS natl_pctl
  FROM 'https://data.source.coop/portolan-mirrors/us-census-catalog/tracts/tract-income/tract-income.parquet'
  WHERE median_hh_income IS NOT NULL)
SELECT count(*) AS stl_tracts,
       round(100 * avg(natl_pctl), 1) AS mean_natl_percentile,
       round(100 * quantile_cont(natl_pctl, 0.5), 1) AS median_natl_percentile,
       count(*) FILTER (natl_pctl < 0.10) AS tracts_in_bottom_decile
FROM nation WHERE geoid LIKE '29510%';
-- Against that mirror's ACS 2020-2024 release: the median St. Louis tract
-- sits at the 17th national income percentile, 38 of 103 tracts are in the
-- bottom decile — and the same file puts St. Louis County (prefix 29189)
-- at a median income 60% above the city's. Swap in tract-wellbeing or
-- tract-housing for the same comparison on health or rent.
```

County-keyed federal data joins on `county_geoid = '29510'` — the city's
own FIPS, since it sits in no county. From
[us-federal-data](https://data.source.coop/portolan-mirrors/us-federal-data/catalog.json),
the employment base behind the LODES job counts:

```sql
INSTALL httpfs; LOAD httpfs;
SELECT industry_title, employment, avg_annual_pay
FROM 'https://data.source.coop/portolan-mirrors/us-federal-data/economy/qcew_county/year=2025/qcew_county.parquet'
WHERE geoid = '29510' AND own_code = 5 AND agglvl_code = 74
ORDER BY employment DESC NULLS LAST LIMIT 5;
-- QCEW 2025 (private, county x NAICS sector): health care and social
-- assistance is the city's dominant private industry at 55k jobs paying
-- $83k on average; accommodation/food serves 18k jobs at $33k. Also
-- county-keyed there: FEMA disaster declarations (the flood history
-- behind the floodplain collection), BEA regional accounts, IPEDS
-- colleges, USACE port tonnage, and the national CDC PLACES release this
-- group's cdc-places was extracted from.
```

Other angles these collections support: 311 reporting rate vs
`pct_no_internet` (digital-divide bias in complaint data), commute-flow
maps from `lodes-commutes` joined to block-group geometry, CDC PLACES
`lacktrpt`/`foodinsecu` against transit and vacancy layers, and
`acs-tracts.pct_uninsured` against `cdc-places.access2` (survey vs model
on the same question).
"""


def group_agents(group: str) -> str:
    from sources import GROUPS, GROUP_TITLES
    lines = [f"# AGENTS.md — {GROUP_TITLES[group]}", "",
             f"Department sub-catalog with {len(GROUPS[group])} collections. "
             "Access pattern for each:", "", "```sql",
             "INSTALL httpfs; LOAD httpfs;  -- DuckDB"]
    for cid in GROUPS[group]:
        lines.append(f"-- {SOURCES[cid]['title']}")
        lines.append(f"SELECT * FROM '{BASE}/{group}/{cid}/{cid}.parquet' LIMIT 5;")
    lines += ["```", "",
              "Each collection has its own AGENTS.md with fields, quirks, "
              "and joins. Root catalog: "
              f"`{BASE}/catalog.json`.", ""]
    if group == "demographics":
        lines += [DEMOGRAPHICS_ANALYSIS]
    return "\n".join(lines)


def main() -> None:
    from sources import GROUPS
    # Collection ids on the command line restrict the collection pass to
    # them and skip the catalog root, whose numbers are counted from parquet
    # that a scoped rebuild (or CI) does not have. Group AGENTS.md files are
    # always rewritten: they are templated from sources.py, so a newly added
    # collection has nowhere else to appear.
    only = set(sys.argv[1:])
    if not only:
        (CATALOG / "AGENTS.md").write_text(root_agents())
        print("✓ catalog AGENTS.md")
    for group in GROUPS:
        if (CATALOG / group / "catalog.json").exists():
            (CATALOG / group / "AGENTS.md").write_text(group_agents(group))
    print(f"✓ group AGENTS.md x{len(GROUPS)}")
    for coll_id in SOURCES:
        if only and coll_id not in only:
            continue
        d = CATALOG / coll_rel(coll_id)
        if not (d / "collection.json").exists():
            continue
        (d / "AGENTS.md").write_text(collection_agents(coll_id))
        print(f"✓ {coll_id}")


if __name__ == "__main__":
    main()
