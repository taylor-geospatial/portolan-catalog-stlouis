# Agent guide — portolan-catalog-stlouis

Cloud-native mirror of City of St. Louis open data. The published catalog
lives in `catalog/` and is synced 1:1 to
`s3://us-west-2.opendata.source.coop/tge-labs/st-louis-open-data-mirror`
(public: `https://data.source.coop/tge-labs/st-louis-open-data-mirror`).

## The rules

1. **`catalog/` is generated.** STAC json, READMEs, styles, thumbnails all
   come from the pipeline (`tools/`, run order in README.md). Fix the
   generator, not the output.
2. **Never invent metadata.** Descriptions come verbatim from the portal
   (`docs/portal-descriptions.json`); zoning district names come from the
   city's own ArcGIS renderer labels. If a fact isn't in the source, leave
   it out.
3. **`tools/sources.py` is the source of truth** for what each collection
   is and where it comes from. Change sources there, then re-run
   fetch → assemble → add → finalize.
   `SOURCE_FILES` in the same file lists the city's own downloadable
   originals per collection; they become `source`-role assets whose hrefs
   point at stlouis-mo.gov, not at this mirror. Only list files that really
   are that layer — the portal bundles unrelated downloads on shared dataset
   pages. A live ArcGIS service is an API, not a download, so it gets a
   `rel: via` link instead; pinning a checksum to a query endpoint would
   rot on the next upstream edit. After changing `SOURCE_FILES`, re-run
   `tools/fetch_source_meta.py` — remote assets carry the size and digest of
   the bytes the city actually served, never a guess.
4. **Spec target**: Portolan v0.3.0. The schema URI is pinned in
   `tools/finalize_stac.py` (`PORTOLAN_SCHEMA`) and `tests/test_catalog.py`.
   PMTiles assets carry `roles: ["visual"]`, never `data` (PORTO-FMT-062),
   and each join-derived collection publishes its joined GeoParquet as a
   second `data` asset (`<id>-joined.parquet`, built by
   `tools/make_joined_pmtiles.py`) so the tiles reference the GeoParquet
   they are rendered from.
5. **Legends**: portolan-browser reads only the first `fill` layer's
   `fill-color` (`match`/`step`). Data-driven styles must lead with an
   inert `fill-opacity: 0` legend layer — `tools/make_styles.py` does this;
   keep it that way.
6. **Overture collections are not city data.** The 10 `overture-*`
   collections are St. Louis-bbox extracts of Overture Maps Foundation
   releases (`OVERTURE_SOURCES` in `tools/sources.py`, extracted by
   `tools/fetch_overture.py`; geometries clipped to the box). Their PMTiles
   are Overture's own release-pinned global theme tiles referenced by URL —
   don't build local tiles for them, and never hash the remote archives
   (19–195 GB). One exception, `OVERTURE_LOCAL` in `tools/make_pmtiles.py`:
   `overture-addresses` is tiled locally from its clipped parquet like a
   city collection — the global addresses tileset only exists at z14 and is
   as good as empty here. The gap is in the theme itself: Overture has no
   address data for the City of St. Louis proper; the extract's ~99k points
   are the county/Illinois fringe inside the bbox (densest around
   Wellston), which is why its styles, thumbnail frame, and description all
   point there. Bumping `OVERTURE_RELEASE` means re-running
   fetch_overture → assemble → finalize so parquet, tile URLs, and styles
   move in lockstep. Descriptions live in `docs/overture-descriptions.json`
   (wording from Overture's docs — same never-invent rule) and every
   description says plainly that the data is Overture's, not the city's.
   Overture's own docs are `describedby` links, never `via`: the theme guide
   and one schema-reference page per feature type (a merged collection links
   all of them, so buildings reaches `building_part` too). `via` stays
   provenance — the S3 release prefix. Every reference URL is derived from
   `theme`/`types` by `finalize_stac.schema_ref()` and was checked against
   Overture's docs sitemap.
   Column glosses live in `docs/overture-column-notes.json`, worded from the
   Overture schema's own property descriptions
   (`github.com/OvertureMaps/schema`, `schema/**/*.yaml`) and the theme
   guides. The themes share most of their schema, so the file has three
   scopes merged by `finalize_stac.overture_notes()` — `_shared`,
   `_base_theme`, then per-collection. Every gloss is one line with no pipe
   characters: they land in the README's markdown schema table. A release
   that adds a column prints a `no column note for …` warning at finalize
   rather than shipping a blank Description cell.
7. **Census-family collections are not city data either.** The 6
   `demographics/` collections (`CENSUS_SOURCES` in `tools/sources.py`,
   fetched by `tools/fetch_census.py`) are federal/third-party: ACS
   2020–2024 5-year (block groups + tracts), LODES 2023, HOLC redlining
   (Mapping Inequality, CC BY-NC-SA — the one non-commercial license
   here), CDC PLACES. Unlike Overture they build **local** PMTiles like
   city collections. Non-negotiables: every ACS estimate ships with its
   `*_moe` (90% confidence level) and headline columns a `*_cv`; jam
   values become NULL, never numbers; medians are never aggregated;
   derived rates propagate MOE with the Census Bureau's formulas, not
   naive division. ACS comes from the table-based Summary File (no API
   key — the Data API now requires one); fetch_census pins every table
   line number against the release's own table-shells file, so a vintage
   bump that moves a line fails loudly. Bumping `ACS_RELEASE` /
   `LODES_YEAR` / geometry vintage means re-running
   fetch_census → assemble → make_pmtiles → finalize in lockstep, and the
   CB geometry vintage must match the ACS vintage (GENZ2024 for 2020–2024;
   cartographic boundaries, not TIGER — TIGER extends block groups into
   the Mississippi). Descriptions live in `docs/census-descriptions.json`
   (wording from the agencies' own docs — same never-invent rule); column
   glosses carry their ACS table id in `docs/column-notes.json`.

8. **Metro Transit's two collections are GTFS-derived, and bi-state.**
   `transit-stops` and `transit-routes` (`GTFS_SOURCES` in
   `tools/sources.py`, derived by `tools/fetch_gtfs.py`) come from the
   static GTFS feed that **Bi-State Development Agency dba Metro** publishes
   on its developer-resources page — not city data, and not a city
   department. Two things make them unlike everything else here:
   - **GTFS is not a geospatial format.** It is a zip of CSVs, so the
     geometry is *built*: Points from `stops.txt`, LineStrings from
     `shapes.txt` joined to routes and directions through `trips.txt`. One
     row per (`route_id`, `direction_id`), carrying the **longest** shape
     that direction's trips use (ties: trip count, then `shape_id`) — the
     longest, not the most-used, so a short-turn variant does not truncate
     the published line, with `n_shapes` recording how many were set aside.
     Everything derived is documented column-by-column in
     `docs/column-notes.json`; nothing is dissolved, dropped or invented.
   - **Nothing is clipped to the city line.** Metro's network runs from
     Chesterfield Valley, Missouri to Shiloh-Scott, Illinois, so these are
     the only collections here that cross a state line. `fetch_gtfs`
     range-checks the derived coordinates against `METRO_BBOX`
     (-90.8, 38.3, -89.7, 39.0) rather than the city bbox — the
     `assert_lonlat` idea tightened from "somewhere on Earth" to "somewhere
     in the metro", which is what catches a swapped lat/lon pair that a
     global check waves through. Do not add a city clip.

   The feed has **no `feed_info.txt`**, so there is no `feed_version` to
   pin. The snapshot is identified by the archive's ETag and sha2-256 (both
   stable across requests) and by the `calendar.txt` window, which is the
   collections' temporal extent. **`Last-Modified` on metrostlouis.org is a
   lie** — it reports the time of the request, so it changes on every fetch
   while the bytes do not; never use it to decide whether the feed moved.
   `weekday_trips` counts one deterministic reference service date (the
   first Wednesday ≥ 7 days after the feed's earliest `calendar.txt` start
   that no `calendar_dates.txt` exception touches) with the spec's exception
   rules applied; the 7-day offset exists because the feed carries the
   outgoing schedule's last week beside the incoming one. `trips_total`
   counts every service day instead. A new feed means re-running
   fetch_gtfs → assemble → make_pmtiles → make_styles → finalize in
   lockstep, plus `tools/fetch_source_meta.py --refresh transit-stops
   transit-routes`. Licence is SPDX `other`: Metro grants a
   "non-exclusive, limited and revocable" right to redistribute under the
   Terms of Use on the developer page, which is the `rel: license` target.
   Descriptions live in `docs/transit-descriptions.json` (wording from
   Metro's own page and the GTFS reference — same never-invent rule).

9. **The gazetteer is derived, and owns its own metadata.**
   `government/stlouis-gazetteer` is not a mirror: it is the names index
   314maps' search box binary-searches, built by `tools/build_gazetteer.py`
   from the collections this catalog already publishes (read over HTTPS from
   Source Cooperative, never from `catalog/`, whose parquet is a gitignored
   artifact), plus the St. Louis County mirror's `municipal-boundaries` and
   the USDOT National Address Database r24 for the region outside the city
   line. It is deliberately **not** in `tools/sources.py`, so
   `fetch`/`assemble`/`make_styles`/`finalize_stac`/`make_agents` all skip it;
   its `collection.json`, `README.md`, `AGENTS.md` and its child link in
   `government/catalog.json` are written by `build_gazetteer.py` alone. Re-run
   that script after a sync, and never hand-edit its outputs.
   Two invariants are load-bearing and no validator checks either: rows ascend
   by the **UTF-8 bytes** of `name_norm` (not locale collation), and
   `name_norm` is produced by exactly `nfd-strip-marks-lower/1`. The script
   asserts both, plus per-row-group min/max statistics, before it reports
   success — the browser's range-read binary search is wrong, silently, if
   either slips. Row groups stay at 4,096 rows: bigger groups mean bigger
   range reads for one lookup.

10. **The canopy-height raster is the one COG, and it owns its own
    metadata.** `environment/canopy-height-2020` is the catalog's first and
    only raster: a single cloud-optimized GeoTIFF of 1 m tree-canopy height
    from the Meta / World Resources Institute Canopy Height Model v2
    (`dinov3_global_chm_v2_ml3`, two zoom-10 quadkeys on
    `s3://dataforgood-fb-data`, anonymous read), built by
    `tools/build_canopy_height.py`. Like the gazetteer it is deliberately
    **not** in `tools/sources.py`, so `fetch`/`assemble`/`make_styles`/
    `make_pmtiles`/`finalize_stac`/`write_metadata`/`make_agents` all skip
    it, and its `collection.json`, `README.md`, `AGENTS.md`, `thumbnail.png`
    and its child link in `environment/catalog.json` come from that one
    script. Never hand-edit its outputs. What is different about a raster
    here:
    - **No GeoParquet, no PMTiles, no MapLibre style.** Portolan treats a
      continuous COG carrying embedded min/max statistics as self-rendering
      ("render from source" in core.md), so a style asset is not just
      unnecessary — rashid's `PTL-VIZ-002` *demands* one if the COG carries
      the `visual` role. The asset is `roles: ["data"]` and nothing else.
      The colour ramp lives in the collection's `renders` object
      (`colormap_name: ylgn`, `rescale: [[0, 25]]`), which is what
      portolan-browser's deck.gl COG layer reads. A `renders` entry without
      `rescale` silently saturates: the browser's default is `[0, 1]`, not
      the data range.
    - **Statistics are a MUST, embedded, at creation time.** Built with
      `gdal_translate -of COG -stats` under `GDAL_PAM_ENABLED=NO`, so
      min/max/mean/stddev/valid_percent land in the TIFF's `GDAL_METADATA`
      tag and not in a `.aux.xml` sidecar, which the spec explicitly does
      not accept. `rashid`'s `PTL-DAT-009`/`PTL-DAT-010` check this.
    - **`BLOCKSIZE=256`, not the usual 512.** The raster is tall and narrow
      (32,768 × 56,353). At 512 GDAL writes the 512 × 880 overview as
      strips and `rio cogeo validate` fails it outright; stopping the
      pyramid early instead leaves the coarsest level four tiles tall,
      against OGC 21-026 `/req/optimized_geotiff/number`. 256 satisfies both
      and is inside the spec's "no larger than a common screen viewport".
    - **The source marks nodata with a mask band, not a nodata value**, and
      stores 0 underneath it. Read naively those pixels publish as "0 m of
      canopy" — a positive claim where the source makes none. Two obvious
      fixes do not work: `gdal_translate` drops a mask band outright, and
      `gdalwarp -dstnodata` honours a mask on a plain GeoTIFF (measured:
      703,799 masked pixels in a 2,048 px test window came out as 255) but
      **not through a `gdalbuildvrt` mosaic** — the whole-mosaic run produced
      zero nodata pixels and the mistake was invisible until the build
      counted them. What works is rewriting each VRT source as a
      `ComplexSource` with `<UseMaskBand>true</UseMaskBand>` and
      `<NODATA>255</NODATA>` (`mask_to_nodata_vrt()`), which survives the
      mosaic. The build reports `histogram.count_255_nodata`; if that is 0,
      the mask was lost again.
    - **The region box is wider than the data.** `REGION_BBOX` runs
      -90.75 → -89.95, 38.35 → 38.95, but the two quadkeys only cover
      -90.3516 → -90.0 and 38.2727 → 38.8226. The published extent is the
      *intersection*, computed and recorded in
      `staging/canopy-height/build-report.json` rather than assumed. That
      intersection does cover the whole City of St. Louis. Ten more
      quadkeys (listed in the collection's AGENTS.md) would fill the box.
    - **The COG is gitignored** (`catalog/**/*.tif`), like the parquet and
      the tiles. `tests/test_catalog.py` exempts `.tif` from the LIGHT link
      check alongside them, skips `table:columns` for any collection whose
      assets carry the COG media type, and pins this collection's
      `CC-BY-4.0` in `SELF_OWNED_LICENSE` — the first non-`other` licence
      outside the census family, and the only one with a required
      attribution string (reproduced in README.md and the collection's own
      docs).
    - **`portolan push` cannot publish it.** `portolan push -c <id>` wants a
      per-collection `versions.json`, which a hand-authored collection does
      not have (the gazetteer does not either, and was uploaded directly).
      `build_canopy_height.py publish` uploads the collection plus the
      catalog files a new collection changes, with real Content-Types. Two
      gateway facts it encodes: `AWS_ENDPOINT_URL_STS` is **not** optional
      (without it boto3 signs against real AWS STS and the service-account
      token comes back "not a valid JWT"), and a single-part PUT of the
      232 MB COG gets `413 Request Entity Too Large` — it has to go through
      boto3's managed transfer (multipart), the same path `aws s3 cp` takes,
      even though 232 MB is far inside S3's 5 GB single-part limit.
    - **The group AGENTS.md does not list it**, the same way
      `government/AGENTS.md` does not list the gazetteer:
      `make_agents.group_agents()` is templated from `GROUPS` in
      `sources.py` and would emit a `SELECT * FROM '…canopy-height-2020.parquet'`
      line for a file that does not exist. Leave it out of `GROUPS`.

## Data quirks discovered during the build

- BOE precinct FeatureServers 400 on paged queries — precincts use the
  static shapefile.
- The SLDC "LRA Inventory" service layer contains **every** city parcel
  with an `LRA` yes/no flag; the real inventory is the `LRA='YES'` subset
  (filtered in `tools/assemble.py`).
- 311 CSVs are per-year with mixed encodings (utf-8/cp1252) and ~450 rows
  of garbage coordinates; `tools/fetch.py`/`assemble.py` normalize, merge,
  reproject Web-Mercator SRX/SRY to 4326, and null out-of-bbox points.
- `prclsale.zip` is an Access MDB → `mdb-export` (mdbtools), with the
  MDB's own CdSaleType lookup joined in as `SaleTypeDescr`.
- Parcel join key: `HANDLE` / `ParcelId` on parcels; `AsrParcelId` on
  property-sales.
- **"The city is blocking us" has twice turned out to be DNS.** Confirmed
  2026-12-09: `www.stlouis-mo.gov` resolved to `31.169.123.46` (Amsterdam,
  Cyberzone S.A.) on every plain-UDP query — including queries aimed straight
  at `1.1.1.1`, `8.8.8.8` and `9.9.9.9` — while DNS-over-HTTPS returned the
  real `205.235.232.15`. Every symptom (TCP refusals on 443,
  `SSL_ERROR_SYSCALL`, `ERR_CONNECTION_CLOSED` in the browser, "but it's up
  for everyone else") was a connection to a Dutch machine that does not serve
  the city. No VPN fixes this, because the hijack rides the DNS answer, not
  the route: a verified-US Surfshark exit still failed. `maps8` kept working
  because only `www` was affected, which makes the failure look
  path-specific when it is not. Earlier the same day a **Lantern** VPN was
  doing its own fake-IP interception (`198.18.x.x`); quitting it — quit, not
  disconnect, the packet-tunnel system extension keeps capturing while the UI
  says off — was necessary but not sufficient.

  Before blaming the city, compare plain DNS against DoH:

      dig +short www.stlouis-mo.gov                 # suspect answer
      curl -s -H 'accept: application/dns-json' \
        'https://cloudflare-dns.com/dns-query?name=www.stlouis-mo.gov&type=A'
      curl -s https://api.ipify.org                 # datacenter IP => proxied

  When they disagree, pin the DoH answer and carry on:
  `curl --resolve www.stlouis-mo.gov:443:205.235.232.15 ...`.
- **The host really does cut long transfers, and this part is now confirmed
  separately from the DNS problem.** Against the correct IP, a 129 MB
  `csb.zip` reached HTTP 200 and then died at 47 MB, after which that egress
  IP was refused at TLS for minutes while *small* requests to the same host
  still answered 200. So "sustained load" was a real effect, not only the
  tunnel — but it was never the reason the hosts looked unreachable.
  **Fetch large files in ranged chunks**, not one stream: 4 MiB `Range`
  requests with an `If-Range: <etag>` guard pulled all 330 MB of stale static
  sources without a single failure, where `curl -C -` retry loops made zero
  progress across 40 attempts. The `If-Range` guard is not optional —
  `csb.zip` is regenerated daily (129,400,350 B on Dec 07, 129,469,946 B
  hours later), and resuming across a regeneration silently splices two
  different files into one corrupt archive.
- **The 311 archive `csb.zip` was withdrawn upstream (confirmed 2026-12-16).**
  `https://www.stlouis-mo.gov/data/upload/data-files/csb.zip` answers a hard
  404 on a ranged GET, from the hijack-free IP as well, while its neighbours
  in the same directory (`prclsale.zip`, `par.zip`) still serve 206. The
  portal page (dataset id=5) and the collection's `source` asset both still
  advertise it, so that asset can no longer be byte-verified — rashid reports
  it as "not verified", not as a checksum failure. No replacement was found:
  the per-year CSVs are not published individually at any guessable path, and
  `static.stlouis-mo.gov/open-data/csb/` does not exist. The city's own CSB
  (Open311) API is not a substitute for the archive — it caps responses at
  1,000 records, needs an API key, and its documentation points back at this
  same zip for bulk use. The merged history survives in the
  published `csb-311-requests.parquet`, so the data itself is not at risk,
  but the staged per-year CSVs under `staging/csb-311-requests/data/csb/`
  (gitignored) are now the only copy of the raw originals — do not delete
  them without archiving them first. Treat 311 as frozen at the 2026-12-09
  extract until the city republishes.

- **`HEAD` lies on this host.** A file that is *gone* answers
  `200 OK, Content-Length: 0` from the CMS error handler; only a ranged GET
  (`-r 0-0`) returns the honest `404`. Any freshness survey built on `HEAD`
  reports a deleted file as a zero-byte one — this is how the five
  `parcels-history` source URLs sat dead without being noticed.
- **The ArcGIS extracts arrive in the service's native CRS, not WGS84.**
  `maps8`/`maps9` answer in MO State Plane East (ESRI:102696), the Zoning and
  polling-place services in Web Mercator, and the water division's lead
  service lines in NAD83(2011) Illinois East (EPSG:6455).
  `tools/assemble.py` used to reproject only `.shp` sources and pass parquet
  through, which silently published projected coordinates and produced
  near-empty PMTiles (a few KB). `to_4326` now normalizes every source.
  Two traps inside that: `gpio convert geoparquet` **drops a PROJJSON CRS it
  does not recognise** (seen with EPSG:6455) while leaving the projected
  coordinates in place, so the output *claims* CRS84 and lies — read the CRS
  from the staged source and pass it as `--src-crs`. And because a liar
  cannot be caught by reading metadata, `assert_lonlat` range-checks the
  coordinates after assembly and fails the collection.
- A dropped connection reads as a clean EOF, so a truncated download hashes
  fine and lies. `hash_url` checks the byte count against `Content-Length`;
  rashid's PTL-DAT-001/002 catch anything that slips past.
- `catalog/health/animal-bites`: 6,359 rows but only 217 non-null geometries.
  The city-boundary clip in `assemble.py` nulls ~96% of the geocoded points —
  either the clip is wrong or the source coordinates are not what we assume.
  Unresolved; it predates the source-asset work.
- DuckDB spatial's `ST_Distance_Sphere` read these files' lon/lat in the
  wrong axis order in testing (a longitude step measured as latitude). For
  meters, `ST_Transform(geom, 'EPSG:4326', 'EPSG:26915', always_xy :=
  true)` first, then `ST_Distance`/`ST_DWithin` — the demographics
  AGENTS.md documents this for consumers too.
- Race-iterated ACS tables (B-tables with A–I suffixes) are inconsistently
  published at block-group level: B25003B yes, but B19013B/B17020B/B01001B
  are tract-only. Test empirically (grep the summary-file .dat for
  `^1500000US`) before assuming.
- `portolan add <dir>/ --pmtiles` on a geometry-less parquet drops a stray
  `versions.json` at the catalog root instead of tracking the collection
  (the CLI can't track tabular parquet); lodes-commutes is hand-authored by
  `finalize_stac.build_tabular` like property-sales, and the stray dir was
  deleted.
- `portolan add --pmtiles` builds z0–z8 tiles; the census choropleths need
  z12 for crisp block-group edges, so `tools/make_pmtiles.py` re-tiles
  them (it also skips Overture — rule 6 — and carries per-family
  `--attribution`).
- `leisure-and-culture/parks` upstream is dead (checked 2026-12-12): the
  ArcGIS FeatureServer this used to extract from
  (`PARKS/Reservable_Park_Amenities`) no longer has a "Parks" polygon
  layer — it now serves exactly one layer, a point layer of reservable
  amenities. A sweep of every service in every maps8/maps9 ArcGIS folder
  found no renamed replacement. The portal's static `parks.zip` download
  is reachable but `Last-Modified: 2013-05-30` and a strict subset (116
  rows vs. the current 117) of what's already published here, so
  switching to it would be a regression. `tools/sources.py` marks the
  `parks` entry `"status": "dead"`; `tools/fetch.py` skips it rather than
  clobbering `staging/parks` with a failed extract, and the catalog stays
  frozen at its last successful (August 2026) sync. Revisit if the city
  stands up a new service.
- `parcels.Zoning` carries a value `'EH'` on 45 parcels that is not one of
  the `zoning` collection's A-L `LAYER` codes and has no entry in either
  collection's legend (checked against both `styles/default.json` in
  `urban-development-and-planning/zoning` and `style-zoning.json` in
  `urban-development-and-planning/parcels`). No decode found anywhere on
  the portal; documented as unknown in both collections' AGENTS.md rather
  than guessed.
- **stlcitypermits.com's building/housing-inspection and vacant-building
  APIs are not the uniform family they look like.** `building-inspections`
  (portal id 11, `GetExistingStructureInspections`) and
  `housing-conservation-inspections` (portal id 113,
  `GetHousingConservationInspections`) are real row-level JSON endpoints —
  unlike `demolition-permits`/`building-permits` — but both ignore every
  query parameter and answer a rolling ~30-day window (a sibling endpoint
  on the same dataset page documents itself as "only a 90-day search of
  data, forward or backward"), so they get the same live-snapshot
  treatment, not a historical archive. `vacant-buildings` (portal id 108)
  is different again: its only working endpoint,
  `GetVacantBuildingOverview`, answers a JSON *object* keyed by parcel
  handle — not an array of rows — and is a comprehensive current registry
  with no date window at all, while the dataset page's other listed
  endpoint, `GetAllVacantBuildings`, timed out on every attempt (60s,
  300s, 500s). Its columns (`mo`, `vmin`, `vmaj`, `csb`, `unpd`) carry no
  field descriptions anywhere on the portal; `docs/column-notes.json`
  documents them as inferred from value ranges, not asserted as fact.
- A brand-new collection from `portolan add --pmtiles` seeds its `license`
  link from the catalog root's placeholder metadata
  (`https://www.stlouis-mo.gov/data/`), which a merely-additive
  `ensure_link` left sitting alongside the real one once `finalize_stac.py`
  added it — a second `rel: license` link on the same collection. Fixed by
  rebuilding `license` from scratch in `finalize_collection()`, the same
  way `via` already was.
- A generic ArcGIS service outside stlouis-mo.gov works through the exact
  same `portolan extract arcgis --raw` / `tools/assemble.py` path as a city
  service: `msd-cso-areas` extracts Missouri DNR's statewide `CSO_Areas`
  MapServer (`gis.dnr.mo.gov`) unmodified, then keeps only the
  `CA_NAME = 'Metropolitan St. Louis Sewer District'` feature — the same
  filter-after-extraction pattern as `lra-property`'s `LRA = 'YES'` subset,
  just keyed on a different column. The only real work is attributing it
  correctly: `sources.py` marks it `external: True` so
  `write_metadata.py`/`finalize_stac.py`/`tools/make_agents.py` credit
  Missouri DNR/MSD instead of "City of St. Louis — {department}".
- **East-West Gateway Council of Governments (ewgateway.org) was surveyed
  and skipped.** Its GIS & Maps page offers real downloads, but they are
  large/stale environmental rasters (1m urban land cover, 1.27 GB; 10m
  ecological significance, 12 MB) with two sibling wetlands zips already
  404ing — no MPO-boundary or regional-centers vector layer with a stable
  URL was found, and the previously-indexed `rdx.stldata.org` regional data
  exchange no longer resolves in DNS. Revisit if EWG stands up a proper
  open-data/ArcGIS Hub endpoint.

## Environment

`portolan` CLI (uv tool, editable from ~/repos/portolan-cli, with
gpio-pmtiles), GDAL ≥ 3.9 with Parquet driver (conda-forge; Ubuntu's
gdal-bin lacks it), tippecanoe, duckdb, mdbtools, Node 20/22/24 (not 23)
for chiitiler thumbnails.

`tools/make_thumbnails.sh` needs more than the right Node: chiitiler's
renderer is a native addon (`@ml2drender/node-linux-x64-gnu`) built against
**glibc ≥ 2.29**, so it cannot load on a RHEL 8 / glibc 2.28 host — the
NCSA `rails` login node is one, and it fails with
`/lib64/libm.so.6: version GLIBC_2.29 not found` (`ERR_DLOPEN_FAILED`) the
moment the server starts. Nothing in the style or the PMTiles is at fault.
Render thumbnails on a newer host (or in a container) and commit the PNGs;
rashid's PTL-VIZ-001 is the gate that notices when a geospatial collection
has none.

Also note: `portolan add --pmtiles` (CLI 0.10) writes its own
`<id>.thumb.jpg` beside the tiles and an asset for it. That jpg is a build
by-product — gitignored, and `finalize_stac.py` drops the asset entry so the
published record does not advertise a file this catalog does not keep.
