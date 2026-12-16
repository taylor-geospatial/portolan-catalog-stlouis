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

## Environment

`portolan` CLI (uv tool, editable from ~/repos/portolan-cli, with
gpio-pmtiles), GDAL ≥ 3.9 with Parquet driver (conda-forge; Ubuntu's
gdal-bin lacks it), tippecanoe, duckdb, mdbtools, Node 20/22/24 (not 23)
for chiitiler thumbnails.
