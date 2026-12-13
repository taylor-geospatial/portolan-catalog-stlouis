# City of St. Louis Open Data — Cloud-Native Mirror

**[🗺️ Open the St. Louis data browser](https://research.taylorgeospatial.org/stlouis-data-browser/)** — map
preview, legends, schema, and direct downloads for all 80 collections ·
[Browse on Source Cooperative](https://source.coop/tge-labs/st-louis-open-data-mirror)

A cloud-native mirror of the most-used datasets from the
[City of St. Louis open data portal](https://www.stlouis-mo.gov/data/):
parcels, boundaries, streets, trees, development districts, 311 requests,
and property sales as **GeoParquet** + **PMTiles** with **STAC** metadata,
following the [Portolan spec](https://github.com/portolan-sdi/portolan-spec).
Not an official city service.

- Catalog root: `https://data.source.coop/tge-labs/st-louis-open-data-mirror/catalog.json`
- 80 collections in 12 topic catalogs: 60 city (one regional-agency, three
  federal) datasets (geospatial + parcel-joinable tabular, including 1.48M
  geocoded 311 requests), 10 `overture-*` collections, 6 `demographics/`
  collections, 2 `transit-*` collections, `government/stlouis-gazetteer`,
  and `environment/canopy-height-2020`
- `law-safety-and-justice/tornado-assistance` and `housing/mortgage-lending`
  are two federal, not-city, collections: FEMA DR-4877 Individual
  and Households Program registrations for the May 2025 St. Louis tornado
  (block-group keyed, joined to `demographics/acs-block-groups`) and FFIEC/
  CFPB HMDA mortgage-lending records for St. Louis city, 2022–2025
  (tract-keyed, joined to `demographics/acs-tracts`). Both ship a `-joined`
  GeoParquet + PMTiles companion built by the documented join, the same
  pattern as the permit/sales tabular collections above. Their AGENTS.md
  files carry the areal-vs-centroid HOLC-overlay method for the mortgage
  denial-rate-by-redlining-grade question and the block-group damage-path
  queries for tornado assistance.
- `environment/canopy-height-2020` is the catalog's **only raster**: 1 m
  tree-canopy height over the city from the Meta / World Resources Institute
  Canopy Height Model v2, as a single 232 MB cloud-optimized GeoTIFF (no
  GeoParquet, no PMTiles — a continuous COG with embedded statistics renders
  from source). It is also the only **CC-BY-4.0** collection here, and the
  only one whose licence requires an attribution string. The imagery behind
  it was acquired 2019–2020, which makes it the **pre-tornado canopy
  baseline**: the before-image for the tree loss `tornado-assistance` maps
  the household side of. It measures canopy height everywhere, including
  private land — unlike `environment/city-trees`, which is the Forestry
  Division's inventory of individual planting sites.
- `environment/msd-cso-areas` is likewise not city data: it is Missouri
  Department of Natural Resources' own statewide ArcGIS service, filtered
  to the one feature for the Metropolitan St. Louis Sewer District's
  combined-sewer extent — which is larger than the city itself (226 km² vs.
  172 km²), so nothing here is clipped to the city line either.
- `education-and-training/area-schools` is federal, not city, data: NCES's
  public (Common Core of Data, 2024-25) and private (Private School
  Universe Survey, 2023-24) K-12 school universe for St. Louis city **and**
  county, merged into one union schema with a derived level and grade
  span — the thing the city's own `schools` facility registry in the same
  group lacks. Combined (K-8, PK-12, etc.) is common, especially among
  private schools (106 of 154).
- `transit-stops` and `transit-routes` are the only **bi-state**
  collections here: 5,215 stops and 122 route-directions derived from the
  static [GTFS](https://gtfs.org/documentation/schedule/reference/) feed
  that Bi-State Development Agency dba Metro publishes for
  [Metro Transit](https://www.metrostlouis.org/developer-resources/) —
  MetroBus and MetroLink across St. Louis city, St. Louis County and the
  Illinois Metro East, so they reach from Chesterfield Valley to
  Shiloh-Scott and nothing in them is clipped to the city line. GTFS is a
  zip of CSVs, so this is the one conversion here that *builds* geometry
  rather than reprojecting it: points from `stops.txt`, one LineString per
  route and direction from `shapes.txt` joined through `trips.txt`, plus
  documented service counts (`tools/fetch_gtfs.py`)
- `government/stlouis-gazetteer` is the odd one out: not a mirror of
  anything, but a **search index derived from the collections above**. A
  [STAC Gazetteer v1.0.0](https://cholmes.github.io/stac-gazetteer/gazetteer/v1.0.0/)
  names index — every municipality, neighborhood, ward, ZIP, precinct,
  district, landmark, park, school, place, street name and street address
  with a bounding box — sorted by the UTF-8 bytes of `name_norm` in
  4,096-row row groups, so a browser prefix-searches it with HTTP Range
  requests and never downloads the file. Built by
  `tools/build_gazetteer.py`, which also pulls the St. Louis County
  mirror's municipal boundaries and the USDOT National Address Database
  for the region outside the city line
- The `overture-*` collections are St. Louis-bbox extracts of the
  [Overture Maps Foundation](https://overturemaps.org/) global datasets
  (buildings, transportation, places, addresses, divisions, and the base
  theme) — **not city data**, included to demonstrate blending other
  St. Louis-relevant open data into the catalog. Their map tiles reference
  Overture's own release-pinned global PMTiles rather than files built here
  (except `overture-addresses`, tiled locally — Overture's global address
  tiles have no St. Louis coverage).
- The `demographics/` collections are federal and third-party data — also
  **not city data**: ACS 2020–2024 block groups and tracts (income, age,
  race, poverty, vehicles, commute mode, rent burden, internet — every
  estimate with its margin of error and reliability flags), LODES 2023
  jobs and commute flows, the 1930s HOLC redlining grades from
  [Mapping Inequality](https://dsl.richmond.edu/panorama/redlining/), and
  CDC PLACES modeled health estimates. They exist so the city's own data
  can answer equity questions; the demographics group AGENTS.md carries
  validated cross-dataset queries (land-bank concentration by income
  quintile, redlining persistence, ambient-population crime rates). The
  ACS fetch needs no API key — it reads the Census Bureau's table-based
  Summary File directly (`tools/fetch_census.py`).
- Every geo collection ships 2–5 MapLibre styles with legends — including
  the city's own ArcGIS renderer where the source was a live service, and
  Overture-Explorer-derived palettes for the Overture layers
- Roadmap to mirror *everything* geo and parcel-joinable:
  [docs/full-ingestion-plan.md](docs/full-ingestion-plan.md)

## Quick start

```sql
-- DuckDB: LRA-owned vacant lots by neighborhood, no download needed
INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs;
WITH lots AS (
  SELECT ST_Centroid(geometry) AS pt
  FROM 'https://data.source.coop/tge-labs/st-louis-open-data-mirror/housing/lra-property/lra-property.parquet'
  WHERE Usage ILIKE 'vacant lot'
)
SELECT n.NHD_NAME, count(*) AS lra_vacant_lots
FROM lots
JOIN 'https://data.source.coop/tge-labs/st-louis-open-data-mirror/urban-development-and-planning/neighborhoods/neighborhoods.parquet' n
  ON ST_Intersects(lots.pt, n.geometry)
GROUP BY 1 ORDER BY 2 DESC LIMIT 10;
```

## Repository layout

| Path | Purpose |
|---|---|
| `catalog/` | The published tree — synced 1:1 to Source Cooperative. Parquet/PMTiles are generated, gitignored artifacts. |
| `staging/` | Per-dataset provenance: `dataset-info.json`, downloaded sources (gitignored) |
| `tools/` | The pipeline (see below) |
| `tests/` | Conformance and consistency gates |
| `docs/` | Source inventories, data profile, the full-ingestion plan |

## Pipeline

Run from the repo root, in order. Steps 1, 2, 4, 5, 6 and the AGENTS.md pass
take collection ids as arguments (`python3 tools/assemble.py transit-stops`)
— adding or refreshing one collection does not have to rewrite the other
sixty-nine, whose parquet may not be on this clone:

| Step | Command | What it does |
|---|---|---|
| 1 | `python3 tools/fetch.py` | ArcGIS extracts (`portolan extract arcgis --raw`, incl. city renderer styles + field metadata), static downloads, Overture DuckDB bbox extracts (`tools/fetch_overture.py`), census-family fetches (`tools/fetch_census.py` — no API key), and the Metro Transit GTFS derivation (`tools/fetch_gtfs.py`) into `staging/` |
| 1b | `python3 tools/fetch_source_meta.py` | Size + sha2-256 of the city's own source files → `sources/source_checksums.json` (bytes streamed and discarded) |
| 2 | `python3 tools/assemble.py` | Normalize everything to spec GeoParquet (zstd, covering bbox, Hilbert order) at `catalog/<id>/<id>.parquet` |
| 3 | `portolan add . --pmtiles --datetime <sync>` (in `catalog/`) | STAC collections + PMTiles |
| 4 | `python3 tools/write_metadata.py` | `.portolan/metadata.yaml` from portal text (verbatim descriptions) |
| 5 | `python3 tools/make_styles.py` | 63 MapLibre styles with legends (see the file's docstring for the legend mechanism) |
| 6 | `python3 tools/finalize_stac.py` | Providers, license/via links, default-style roles, checksums, `source` assets pointing upstream, tabular collection |
| 7 | `portolan readme` (in `catalog/`), then `python3 tools/fix_readme_links.py` | Generated READMEs + AGENTS.md; the fix pass repairs the CLI's doubled group prefix in group README child links |
| 8 | `bash tools/make_thumbnails.sh` | chiitiler renders of each default style |
| 9 | `python3 tools/build_gazetteer.py` | The `government/stlouis-gazetteer` search index, its STAC/README/AGENTS, and its child link — reads the **published** collections over HTTPS, so it runs after a sync, not from `staging/` |
| 9b | `python3 tools/build_canopy_height.py cog`, then `extras`, `stac`, `publish` | The `environment/canopy-height-2020` COG, its thumbnail and neighborhood numbers, its STAC/README/AGENTS + child link, and its upload. The `cog` step downloads ~300 MB and writes a 232 MB raster — run it on a batch node, not a login node; `extras` reads the **published** `neighborhoods`/`city-boundary` parquet over HTTPS. `publish` replaces step 11 for this collection: `portolan push -c` needs a per-collection `versions.json` that a hand-authored collection has not got |
| 10 | `python3 tests/run_all.py` | Gates |
| 11 | `portolan push` (in `catalog/`) | Publish to Source Cooperative |

## Licensing

⚠️ The City of St. Louis publishes **no explicit license** for this data.
Each collection links its portal dataset page (`rel: license` / `rel: via`);
consult those pages and the departments for terms. This mirror declares
`license: "other"` throughout.

The non-city collections carry their producers' own terms instead: Overture
per-theme (mostly ODbL-1.0), the census family public-domain except
`holc-redlining` (CC BY-NC-SA 4.0), and the two `transit-*` collections
under Metro's Terms of Use — a "non-exclusive, limited and revocable" right
to use, reproduce and redistribute, with the data provided "as is". Each
collection's `rel: license` link points at the page that states them.

`environment/canopy-height-2020` is **CC-BY-4.0** and is the one collection
here whose licence carries a required attribution. Reproduce it when you
redistribute the raster or publish a figure made from it:

> Meta and World Resources Institute (WRI) - 2026. Version 2 High Resolution
> Canopy Height Maps (CHMv2). Source imagery © 2016 Vantor.

## Related

- Browser: [taylor-geospatial/stlouis-data-browser](https://github.com/taylor-geospatial/stlouis-data-browser)
- Pattern siblings: [portolan-catalog-trimet](https://github.com/cholmes/portolan-catalog-trimet),
  [portolan-nl-catalog](https://github.com/cholmes/portolan-nl-catalog)
