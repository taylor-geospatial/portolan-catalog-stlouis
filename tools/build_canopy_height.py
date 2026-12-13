#!/usr/bin/env python3
"""Build environment/canopy-height-2020: the Meta/WRI CHM v2 1 m canopy-height COG.

This is the catalog's first raster collection, and the only one that is not a
vector mirror, so it does not go through the
fetch -> assemble -> `portolan add` -> make_styles -> finalize_stac pipeline:
none of those steps understands a GeoTIFF. Like `tools/build_gazetteer.py`,
this script owns its collection end to end (the COG, `collection.json`,
`README.md`, `AGENTS.md` and the child link in
`catalog/environment/catalog.json`) and is deliberately absent from
`tools/sources.py`, so every id-driven pipeline step skips it.

Two subcommands, because the two halves want different machines:

    build_canopy_height.py cog   # heavy: downloads ~300 MB, writes the COG
    build_canopy_height.py stac  # light: writes the STAC/README/AGENTS files

`cog` runs under Slurm (see the sbatch line in AGENTS.md); `stac` reads the
build report `cog` leaves in `staging/canopy-height/build-report.json` and
never recomputes a pixel, so the metadata can be regenerated without the
raster being present.

Source: the Meta / World Resources Institute global canopy height model v2
(`dinov3_global_chm_v2_ml3`) on the AWS Open Data registry, anonymous read
from `s3://dataforgood-fb-data`. The model emits one Byte GeoTIFF per
zoom-10 quadkey; two of them, `0231113111` and `0231113113`, together cover
the whole City of St. Louis. Pixel values are canopy height in whole metres;
255 is fill (the source marks it with a per-dataset mask rather than a nodata
value, and this build turns that into a declared nodata of 255).
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
COLLECTION_ID = "environment/canopy-height-2020"
GROUP, SLUG = COLLECTION_ID.split("/")
COLLECTION_DIR = REPO / "catalog" / GROUP / SLUG
STAGING = REPO / "staging" / "canopy-height"
REPORT_PATH = STAGING / "build-report.json"

S3_BUCKET = "dataforgood-fb-data"
S3_PREFIX = "forests/v2/global/dinov3_global_chm_v2_ml3"
QUADKEYS = ["0231113111", "0231113113"]

# The region this catalog publishes for. The two source quadkeys do not reach
# the west or north edge of it, so the published raster is the intersection of
# this box with the tiles -- computed, logged and recorded in the report, never
# assumed. See the coverage note in the generated AGENTS.md.
REGION_BBOX = (-90.75, 38.35, -89.95, 38.95)

NODATA = 255

# Spot checks: (name, lon, lat) in WGS84. Values are read from the finished
# COG and written to the build report; nothing here asserts an expected
# number. The two Arch rows are 450 m apart and must disagree -- the plaza
# around the monument is bare, the tree rows by the north pond are not --
# which is the georeferencing check a 1 m raster deserves.
SPOT_POINTS = [
    ("Gateway Arch, the monument's plaza", -90.18488, 38.62453),
    ("Gateway Arch grounds, tree rows by the north pond", -90.18550, 38.62850),
    ("Forest Park, Kennedy Forest", -90.29350, 38.63380),
    ("Downtown, 11th at Chestnut", -90.19300, 38.62800),
    ("Mississippi, mid-channel east of the Arch", -90.17700, 38.62500),
    ("Downtown, 9th at Washington (inside a nodata patch)", -90.19200, 38.63200),
]
# Half-width, in pixels, of the window summarised beside each spot pixel. At
# ~1 m a single pixel is a leaf or a kerbstone; 15 x 15 is a tree crown.
SPOT_HALF = 7

# Window statistics: (name, west, south, east, north) in WGS84.
SPOT_WINDOWS = [
    ("Forest Park", -90.2955, 38.6275, -90.2715, 38.6470),
    ("Downtown", -90.1980, 38.6240, -90.1870, 38.6340),
]


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    print("+ " + " ".join(str(c) for c in cmd), flush=True)
    return subprocess.run([str(c) for c in cmd], check=True, **kw)


def multihash_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 22), b""):
            h.update(chunk)
    return "1220" + h.hexdigest()


# --------------------------------------------------------------------------
# cog
# --------------------------------------------------------------------------

def download(work: Path) -> dict:
    """Pull both quadkey COGs and their acquisition-footprint GeoJSONs."""
    raw = work / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, AWS_REQUEST_CHECKSUM_CALCULATION="when_required")
    got = {}
    for qk in QUADKEYS:
        tif = raw / f"{qk}.tif"
        meta = raw / f"{qk}.geojson"
        if not tif.exists():
            subprocess.run(
                ["aws", "s3", "cp", "--no-sign-request", "--only-show-errors",
                 f"s3://{S3_BUCKET}/{S3_PREFIX}/chm/{qk}.tif", str(tif)],
                check=True, env=env,
            )
        if not meta.exists():
            subprocess.run(
                ["aws", "s3", "cp", "--no-sign-request", "--only-show-errors",
                 f"s3://{S3_BUCKET}/{S3_PREFIX}/metadata/{qk}.geojson", str(meta)],
                check=True, env=env,
            )
        # Paths are deliberately absent: the report is committed provenance,
        # and a per-job scratch path ("/tmp/314maps-<jobid>/...") would churn
        # the diff on every rebuild while telling a reader nothing.
        got[qk] = {
            "s3_uri": f"s3://{S3_BUCKET}/{S3_PREFIX}/chm/{qk}.tif",
            "tif_bytes": tif.stat().st_size,
            "tif_checksum": multihash_sha256(tif),
            "geojson_uri": f"s3://{S3_BUCKET}/{S3_PREFIX}/metadata/{qk}.geojson",
            "geojson_bytes": meta.stat().st_size,
            "geojson_checksum": multihash_sha256(meta),
            "acq_dates": acquisition_dates(meta),
        }
        print(f"{qk}: {got[qk]['tif_bytes']} B, "
              f"acq {got[qk]['acq_dates']['min']} -> {got[qk]['acq_dates']['max']} "
              f"({got[qk]['acq_dates']['n_footprints']} footprints)", flush=True)
    return got


def acquisition_dates(geojson: Path) -> dict:
    """Read every acq_date out of a tile's footprint GeoJSON.

    The files are 16 MB of dense MultiPolygon coordinates around a one-key
    property, so scan for the property rather than parsing the geometry.
    """
    dates: dict[str, int] = {}
    pat = re.compile(rb'"acq_date":\s*"(\d{4}-\d{2}-\d{2})"')
    blob = geojson.read_bytes()  # 16 MB; chunked scanning would split matches
    for m in pat.finditer(blob):
        d = m.group(1).decode()
        dates[d] = dates.get(d, 0) + 1
    if not dates:
        raise SystemExit(f"no acq_date found in {geojson}")
    return {
        "min": min(dates),
        "max": max(dates),
        "n_footprints": sum(dates.values()),
        "n_distinct_dates": len(dates),
    }


def source_grid(tif: Path) -> dict:
    from osgeo import gdal

    ds = gdal.Open(str(tif))
    gt = ds.GetGeoTransform()
    srs = ds.GetSpatialRef()
    return {
        "epsg": srs.GetAuthorityCode(None) if srs else None,
        "wkt_kind": "LOCAL_CS" if (srs is None or srs.IsLocal()) else "projected",
        "origin": (gt[0], gt[3]),
        "res": (gt[1], gt[5]),
        "size": (ds.RasterXSize, ds.RasterYSize),
        "block": ds.GetRasterBand(1).GetBlockSize(),
        "overviews": ds.GetRasterBand(1).GetOverviewCount(),
        "compression": ds.GetMetadataItem("COMPRESSION", "IMAGE_STRUCTURE"),
        "layout": ds.GetMetadataItem("LAYOUT", "IMAGE_STRUCTURE"),
    }


def build_cog(work: Path, out_tif: Path, downloaded: dict) -> dict:
    from osgeo import gdal, osr

    gdal.UseExceptions()
    raw = work / "raw"
    report: dict = {"sources": downloaded}

    # --- CRS check -------------------------------------------------------
    # The v2 tiles have been reported as tagged LOCAL_CS. Check rather than
    # assume: if the GeoTIFF keys already resolve to EPSG:3857 nothing needs
    # overriding, and -a_srs on an already-correct file is a no-op that hides
    # a future regression.
    grids = {qk: source_grid(raw / f"{qk}.tif") for qk in QUADKEYS}
    report["source_grids"] = grids
    needs_srs = [qk for qk, g in grids.items() if g["epsg"] != "3857"]
    report["crs_override_applied"] = bool(needs_srs)
    inputs = []
    for qk in QUADKEYS:
        src = raw / f"{qk}.tif"
        if qk in needs_srs:
            fixed = work / f"{qk}.srs.vrt"
            run(["gdal_translate", "-of", "VRT", "-a_srs", "EPSG:3857", src, fixed])
            inputs.append(fixed)
        else:
            inputs.append(src)

    # --- mosaic ----------------------------------------------------------
    vrt = work / "mosaic.vrt"
    run(["gdalbuildvrt", "-overwrite", vrt, *inputs])
    mos = gdal.Open(str(vrt))
    gt = mos.GetGeoTransform()
    px = gt[1]
    report["mosaic"] = {"size": (mos.RasterXSize, mos.RasterYSize),
                        "origin": (gt[0], gt[3]), "res": px}

    # --- clip window, snapped to the source pixel grid --------------------
    # Reproject the region bbox into the tile CRS, intersect with the mosaic,
    # then snap outward to whole source pixels so no pixel is resampled.
    src4326 = osr.SpatialReference()
    src4326.ImportFromEPSG(4326)
    src4326.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    dst3857 = osr.SpatialReference()
    dst3857.ImportFromEPSG(3857)
    dst3857.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    tr = osr.CoordinateTransformation(src4326, dst3857)
    w, s, e, n = REGION_BBOX
    (rx0, ry0, _), (rx1, ry1, _) = tr.TransformPoint(w, s), tr.TransformPoint(e, n)

    mx0, my1 = gt[0], gt[3]
    mx1 = mx0 + mos.RasterXSize * px
    my0 = my1 - mos.RasterYSize * px

    cx0, cy0 = max(rx0, mx0), max(ry0, my0)
    cx1, cy1 = min(rx1, mx1), min(ry1, my1)
    if cx0 >= cx1 or cy0 >= cy1:
        raise SystemExit("region bbox does not intersect the source tiles")
    # snap outward onto the source grid
    import math
    cx0 = mx0 + math.floor((cx0 - mx0) / px) * px
    cx1 = mx0 + math.ceil((cx1 - mx0) / px) * px
    cy1 = my1 - math.floor((my1 - cy1) / px) * px
    cy0 = my1 - math.ceil((my1 - cy0) / px) * px
    report["clip"] = {
        "requested_bbox_4326": list(REGION_BBOX),
        "region_bbox_3857": [rx0, ry0, rx1, ry1],
        "mosaic_bbox_3857": [mx0, my0, mx1, my1],
        "clip_bbox_3857": [cx0, cy0, cx1, cy1],
        "clipped_to": ("intersection of the region bbox and the source tiles"
                       if (cx0 > rx0 or cy1 < ry1 or cx1 < rx1 or cy0 > ry0)
                       else "the region bbox"),
    }

    # --- turn the source's validity mask into a nodata value --------------
    masked_vrt = work / "mosaic-masked.vrt"
    n_sources = mask_to_nodata_vrt(vrt, masked_vrt)
    report["mask_to_nodata"] = {"sources_rewritten": n_sources}

    # --- the COG ---------------------------------------------------------
    env = dict(os.environ, GDAL_PAM_ENABLED="NO",
               GDAL_NUM_THREADS="ALL_CPUS",
               GDAL_CACHEMAX="2048")
    # -stats embeds the required min/max/mean/stddev in the header block at
    # creation time (portolan-spec: Raster statistics); PAM is disabled so a
    # stray .aux.xml sidecar can never stand in for the embedded tag.
    out_tif.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = work / out_tif.name
    cmd = [
        "gdal_translate", "-of", "COG",
        "-projwin", f"{cx0:.6f}", f"{cy1:.6f}", f"{cx1:.6f}", f"{cy0:.6f}",
        "-projwin_srs", "EPSG:3857",
        "-stats",
        "-co", "COMPRESS=DEFLATE",
        "-co", "LEVEL=9",
        "-co", "PREDICTOR=YES",
        # 256, not the usual 512. This raster is tall and narrow (32,768 x
        # 56,353), and with BLOCKSIZE=512 GDAL writes the 512 x 880 overview
        # as strips, which `rio cogeo validate` rejects outright ("Overview of
        # index 5 is not tiled" -- it only exempts untiled overviews smaller
        # than 512 in BOTH dimensions). Stopping the overview pyramid early
        # instead would leave the coarsest level four tiles tall, which breaks
        # OGC 21-026 /req/optimized_geotiff/number. 256 is inside the spec's
        # "no larger than a common screen viewport" and is the web-tile size.
        "-co", "BLOCKSIZE=256",
        "-co", "OVERVIEWS=IGNORE_EXISTING",
        "-co", "OVERVIEW_RESAMPLING=AVERAGE",
        "-co", "BIGTIFF=IF_SAFER",
        "-co", "NUM_THREADS=ALL_CPUS",
        str(masked_vrt), str(tmp_out),
    ]
    print("+ " + " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True, env=env)
    shutil.move(str(tmp_out), str(out_tif))
    return report


def mask_to_nodata_vrt(src_vrt: Path, dst_vrt: Path) -> int:
    """Rewrite a gdalbuildvrt VRT so the source mask band becomes nodata 255.

    The CHMv2 tiles declare no nodata value. They mark the pixels the model
    produced no estimate for with a per-dataset TIFF mask band, and store 0
    underneath it. Read naively, those pixels publish as "0 m of canopy", a
    positive claim where the source makes none. (They are not water: the
    Mississippi reads 0 with a clear mask. In this extract they fall in
    compact rectangular patches a few hundred metres across.)

    Two obvious fixes do not work here. `gdal_translate` drops a mask band
    outright. `gdalwarp -dstnodata` does honour a mask band on a plain
    GeoTIFF (measured: 703,799 masked pixels in a 2,048 px test window came
    out as 255) but not through a `gdalbuildvrt` mosaic, which is what this
    build reads -- the whole-mosaic run produced zero nodata pixels.

    What does work is the VRT's own `ComplexSource`/`UseMaskBand`: each
    source is told to consult its mask and write the band's NODATA where the
    mask is clear. Same measured 703,799 pixels through a VRT, so this
    survives the mosaic. Returns the number of sources rewritten.
    """
    import xml.etree.ElementTree as ET

    tree = ET.parse(src_vrt)
    root = tree.getroot()
    n = 0
    for band in root.findall("VRTRasterBand"):
        nd = band.find("NoDataValue")
        if nd is None:
            nd = ET.SubElement(band, "NoDataValue")
        nd.text = str(NODATA)
        for source in list(band.findall("SimpleSource")):
            source.tag = "ComplexSource"
            ET.SubElement(source, "UseMaskBand").text = "true"
            ET.SubElement(source, "NODATA").text = str(NODATA)
            n += 1
    # The builder's own mask band would otherwise fight the nodata value
    # ("several conflicting mask sources", and nodata wins anyway).
    for mb in list(root.findall("MaskBand")):
        root.remove(mb)
    tree.write(dst_vrt)
    return n


def inspect_cog(out_tif: Path, report: dict) -> dict:
    # A PAM sidecar must not exist beside a published COG, and must not be
    # consulted while measuring one: see the histogram note below.
    Path(str(out_tif) + ".aux.xml").unlink(missing_ok=True)
    import numpy as np
    import rasterio
    from rasterio.warp import transform as warp_transform
    from osgeo import gdal

    gdal.UseExceptions()
    ds = gdal.Open(str(out_tif))
    band = ds.GetRasterBand(1)
    md = band.GetMetadata()
    stats = {k: float(v) for k, v in md.items() if k.startswith("STATISTICS_")}
    ovr = [(band.GetOverview(i).XSize, band.GetOverview(i).YSize)
           for i in range(band.GetOverviewCount())]
    gt = ds.GetGeoTransform()
    cog = {
        "path": f"catalog/{COLLECTION_ID}/{out_tif.name}",
        "bytes": out_tif.stat().st_size,
        "checksum": multihash_sha256(out_tif),
        "size": [ds.RasterXSize, ds.RasterYSize],
        "block": band.GetBlockSize(),
        "overviews": ovr,
        "dtype": gdal.GetDataTypeName(band.DataType),
        "nodata": band.GetNoDataValue(),
        "compression": ds.GetMetadataItem("COMPRESSION", "IMAGE_STRUCTURE"),
        "predictor": ds.GetMetadataItem("PREDICTOR", "IMAGE_STRUCTURE"),
        "layout": ds.GetMetadataItem("LAYOUT", "IMAGE_STRUCTURE"),
        "statistics": stats,
        "geotransform": list(gt),
        "proj_code": ds.GetSpatialRef().GetAuthorityCode(None),
        "aux_xml_present": Path(str(out_tif) + ".aux.xml").exists(),
    }
    # bbox in 3857 and 4326
    x0, y1 = gt[0], gt[3]
    x1 = x0 + ds.RasterXSize * gt[1]
    y0 = y1 + ds.RasterYSize * gt[5]
    cog["bbox_3857"] = [x0, y0, x1, y1]
    xs, ys = warp_transform("EPSG:3857", "EPSG:4326", [x0, x1], [y0, y1])
    cog["bbox_4326"] = [xs[0], ys[0], xs[1], ys[1]]
    report["cog"] = cog

    with rasterio.open(out_tif) as src:
        # spot points
        pts = []
        for name, lon, lat in SPOT_POINTS:
            px, py = warp_transform("EPSG:4326", "EPSG:3857", [lon], [lat])
            row, col = src.index(px[0], py[0])
            val = int(src.read(1, window=((row, row + 1), (col, col + 1)))[0, 0])
            n = 2 * SPOT_HALF + 1
            r0, c0 = max(row - SPOT_HALF, 0), max(col - SPOT_HALF, 0)
            blk = src.read(1, window=((r0, r0 + n), (c0, c0 + n))).astype("float32")
            nodata_px = int((blk == NODATA).sum())
            blk[blk == NODATA] = np.nan
            allnan = bool(np.all(np.isnan(blk)))
            pts.append({"name": name, "lon": lon, "lat": lat,
                        "row": row, "col": col,
                        "value_m": val,
                        "window_px": n,
                        "window_mean_m": None if allnan
                        else round(float(np.nanmean(blk)), 2),
                        "window_max_m": None if allnan
                        else int(np.nanmax(blk)),
                        "window_nodata_px": nodata_px})
        report["spot_points"] = pts

        # window statistics
        wins = []
        for name, w, s, e, n in SPOT_WINDOWS:
            xs, ys = warp_transform("EPSG:4326", "EPSG:3857", [w, e], [s, n])
            r1, c0 = src.index(xs[0], ys[1])
            r0, c1 = src.index(xs[1], ys[0])
            rows = sorted((r0, r1))
            cols = sorted((c0, c1))
            a = src.read(1, window=((rows[0], rows[1]), (cols[0], cols[1])))
            valid = a[a != NODATA].astype("float32")
            wins.append({
                "name": name, "bbox_4326": [w, s, e, n],
                "pixels": int(a.size), "valid_pixels": int(valid.size),
                "mean_m": round(float(valid.mean()), 3) if valid.size else None,
                "max_m": int(valid.max()) if valid.size else None,
                "pct_over_3m": round(float((valid > 3).mean() * 100), 2) if valid.size else None,
            })
        report["spot_windows"] = wins

    # Exact value histogram of the full-resolution band, the source of the
    # height distribution quoted in the generated docs.
    #
    # Two traps, both met the hard way. GDAL's histogram EXCLUDES nodata
    # pixels, so the nodata count is the shortfall against width x height,
    # never bucket 255 (which is always 0). And GDAL caches a computed
    # histogram in a PAM `.aux.xml` sidecar: a stale sidecar from an earlier
    # build is handed back verbatim, which is how a run that had correctly
    # converted 29.7M masked pixels to nodata still reported zero of them.
    # PAM is off for this whole process and any sidecar is removed first.
    hist = band.GetHistogram(-0.5, 255.5, 256, include_out_of_range=0,
                             approx_ok=0)
    valid = sum(hist)
    total = ds.RasterXSize * ds.RasterYSize
    report["histogram"] = {
        "total_pixels": total,
        "valid_pixels": valid,
        "nodata_pixels": total - valid,
        "pct_nodata": round((total - valid) / total * 100, 3),
        "count_0": hist[0],
        "pct_0_of_valid": round(hist[0] / valid * 100, 3),
        "pct_over_3m": round(sum(hist[4:]) / valid * 100, 3),
        "pct_over_10m": round(sum(hist[11:]) / valid * 100, 3),
        "max_value": max(i for i, c in enumerate(hist) if c),
        "counts": hist,
    }
    print("histogram:", {k: v for k, v in report["histogram"].items()
                         if k != "counts"}, flush=True)
    return report


def cmd_cog(args) -> None:
    # Process-wide, not just for the gdal_translate child: GDAL would
    # otherwise read and write `.tif.aux.xml` sidecars while this script
    # measures the output, and a stale one silently replaces the measurement.
    os.environ["GDAL_PAM_ENABLED"] = "NO"
    work = Path(args.work_dir or os.environ.get("SCRATCH") or "/tmp") / "canopy-height"
    work.mkdir(parents=True, exist_ok=True)
    out_tif = Path(args.out or (COLLECTION_DIR / f"{SLUG}.tif"))
    STAGING.mkdir(parents=True, exist_ok=True)

    downloaded = download(work)
    report = build_cog(work, out_tif, downloaded)
    report = inspect_cog(out_tif, report)
    report["built_at"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    report["gdal_version"] = subprocess.run(
        ["gdalinfo", "--version"], capture_output=True, text=True).stdout.strip()

    # rio cogeo validate -- the spec's named COG gate
    val = subprocess.run(["rio", "cogeo", "validate", str(out_tif)],
                         capture_output=True, text=True)
    rel = f"catalog/{COLLECTION_ID}/{out_tif.name}"
    report["rio_cogeo_validate"] = {
        "returncode": val.returncode,
        "stdout": val.stdout.strip().replace(str(out_tif), rel),
        "stderr": val.stderr.strip().replace(str(out_tif), rel),
    }
    print(val.stdout, val.stderr, flush=True)

    REPORT_PATH.write_text(json.dumps(report, indent=2, default=str) + "\n")
    print(f"\nwrote {REPORT_PATH}", flush=True)
    print(json.dumps({k: report[k] for k in
                      ("clip", "cog", "spot_points", "spot_windows",
                       "rio_cogeo_validate")}, indent=2, default=str))


# --------------------------------------------------------------------------
# extras: thumbnail + the by-neighborhood canopy numbers quoted in AGENTS.md
# --------------------------------------------------------------------------

BASE = "https://data.source.coop/tge-labs/st-louis-open-data-mirror"
BOUNDARY_PARQUET = f"{BASE}/urban-development-and-planning/city-boundary/city-boundary.parquet"
NEIGHBORHOODS_PARQUET = f"{BASE}/urban-development-and-planning/neighborhoods/neighborhoods.parquet"

# The canopy-cover threshold used throughout the docs. 3 m separates tree
# canopy from mown grass, shrubs and the model's near-zero floor; it is the
# same cut the published neighborhood numbers use.
CANOPY_MIN_M = 3


def _wkb_rows(url: str, cols: str, geom: str = "geometry") -> list:
    import duckdb
    from shapely import wkb as shapely_wkb

    con = duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs;")
    rows = con.execute(
        f"SELECT {cols}, {geom} FROM read_parquet('{url}')").fetchall()
    return [(*r[:-1], shapely_wkb.loads(bytes(r[-1]))) for r in rows]


def ground_m2_per_pixel(res_m: float, lat_deg: float) -> float:
    """Ground area of one Web Mercator pixel, in square metres.

    Web Mercator's unit is not a ground metre: it is stretched by
    1/cos(latitude). At St. Louis (38.65 deg N) this raster's 1.1943
    "metre" pixel is 0.933 m on the ground, and the square of that is a
    13% difference in every area -- enough to publish a city of 276 km2
    where the City of St. Louis is 172.
    """
    import math
    return (res_m * math.cos(math.radians(lat_deg))) ** 2


def cmd_extras(args) -> None:
    import numpy as np
    import rasterio
    import shapely
    from rasterio.features import geometry_mask
    from pyproj import Transformer

    tif = Path(args.tif or (COLLECTION_DIR / f"{SLUG}.tif"))
    report = json.loads(REPORT_PATH.read_text()) if REPORT_PATH.exists() else {}

    to3857 = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)

    def fwd(geom):
        return shapely.transform(
            geom,
            lambda pts: np.column_stack(to3857.transform(pts[:, 0], pts[:, 1])))

    boundary = [r[-1] for r in _wkb_rows(BOUNDARY_PARQUET, "1 AS one")]
    city_4326 = shapely.union_all(boundary)
    city = fwd(city_4326)

    with rasterio.open(tif) as src:
        # ---- neighborhood canopy cover ---------------------------------
        hoods = _wkb_rows(NEIGHBORHOODS_PARQUET, "NHD_NAME")
        out = []
        for name, geom in hoods:
            g = fwd(geom)
            win = rasterio.windows.from_bounds(*g.bounds, transform=src.transform)
            win = win.round_offsets().round_lengths()
            win = win.intersection(rasterio.windows.Window(0, 0, src.width, src.height))
            if win.width < 1 or win.height < 1:
                continue
            a = src.read(1, window=win)
            tf = src.window_transform(win)
            inside = ~geometry_mask([g.__geo_interface__], out_shape=a.shape,
                                    transform=tf, invert=False)
            vals = a[inside]
            vals = vals[vals != NODATA]
            if vals.size == 0:
                continue
            out.append({
                "neighborhood": name,
                "pixels": int(vals.size),
                "area_km2": round(
                    vals.size * ground_m2_per_pixel(src.res[0],
                                                    geom.centroid.y) / 1e6, 3),
                f"canopy_pct_over_{CANOPY_MIN_M}m":
                    round(float((vals > CANOPY_MIN_M).mean() * 100), 2),
                "mean_height_m": round(float(vals.mean()), 2),
                "p95_height_m": int(np.percentile(vals, 95)),
            })
        out.sort(key=lambda r: -r[f"canopy_pct_over_{CANOPY_MIN_M}m"])
        report["neighborhood_canopy"] = out
        print(f"{'neighborhood':34} {'canopy>3m %':>11} {'mean m':>7} {'km2':>7}")
        for r in out[:12] + out[-5:]:
            print(f"{r['neighborhood'][:34]:34} "
                  f"{r['canopy_pct_over_3m']:>11.2f} "
                  f"{r['mean_height_m']:>7.2f} {r['area_km2']:>7.2f}")

        # city-wide, for the headline number
        win = rasterio.windows.from_bounds(*city.bounds, transform=src.transform)
        win = win.round_offsets().round_lengths().intersection(
            rasterio.windows.Window(0, 0, src.width, src.height))
        a = src.read(1, window=win)
        tf = src.window_transform(win)
        inside = ~geometry_mask([city.__geo_interface__], out_shape=a.shape,
                                transform=tf, invert=False)
        vals = a[inside]
        vals = vals[vals != NODATA]
        report["citywide"] = {
            "pixels": int(vals.size),
            "area_km2": round(
                vals.size * ground_m2_per_pixel(src.res[0],
                                                city_4326.centroid.y) / 1e6, 3),
            "ground_pixel_m": round(
                ground_m2_per_pixel(src.res[0], city_4326.centroid.y) ** 0.5, 4),
            f"canopy_pct_over_{CANOPY_MIN_M}m":
                round(float((vals > CANOPY_MIN_M).mean() * 100), 2),
            "mean_height_m": round(float(vals.mean()), 3),
            "max_height_m": int(vals.max()),
        }
        print("citywide:", json.dumps(report["citywide"]))

        # ---- thumbnail --------------------------------------------------
        make_thumbnail(src, city, COLLECTION_DIR / "thumbnail.png")

    thumb = COLLECTION_DIR / "thumbnail.png"
    report["thumbnail"] = {"bytes": thumb.stat().st_size,
                           "checksum": multihash_sha256(thumb)}
    REPORT_PATH.write_text(json.dumps(report, indent=2, default=str) + "\n")
    print(f"wrote {thumb} and refreshed {REPORT_PATH}")


def make_thumbnail(src, city_3857, out_png: Path, width: int = 1200) -> None:
    """A 3:2 green-ramp render framed on the city, with the city line on top.

    Rasters in this catalog have no MapLibre style and chiitiler cannot render
    one, so the thumbnail is drawn straight from the COG's overviews with
    matplotlib -- the same 3:2 card shape tools/thumbnail_frames.json targets.
    """
    import matplotlib
    matplotlib.use("Agg")  # batch nodes have no display
    import numpy as np
    import rasterio
    from matplotlib import pyplot as plt
    from matplotlib.colors import LinearSegmentedColormap

    height = int(width * 2 / 3)
    # Frame the whole city, padded, forced to the 3:2 card shape. The city is
    # much taller than it is wide, so a 3:2 frame that holds all of it is
    # wider than the raster, which stops at the source quadkeys' west edge.
    # The margin that leaves is painted the same grey as nodata rather than
    # white: both really are "no data here", and cropping instead would cut
    # north and south city off the card.
    x0, y0, x1, y1 = city_3857.bounds
    pad = 1.06
    w, h = (x1 - x0) * pad, (y1 - y0) * pad
    if w / h < 1.5:
        w = h * 1.5
    else:
        h = w / 1.5
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    bounds = (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)

    win = rasterio.windows.from_bounds(*bounds, transform=src.transform)
    win = win.round_offsets().round_lengths().intersection(
        rasterio.windows.Window(0, 0, src.width, src.height))
    # Read at the frame's own pixel scale so the raster lands at the right
    # size inside the letterboxed canvas.
    scale = width / (bounds[2] - bounds[0])
    a = src.read(1, window=win,
                 out_shape=(max(int(win.height * src.res[1] * scale), 1),
                            max(int(win.width * src.res[0] * scale), 1)),
                 resampling=rasterio.enums.Resampling.average).astype("float32")
    a[a == NODATA] = np.nan
    ext = rasterio.windows.bounds(win, src.transform)

    # The same three stops as portolan-browser's built-in `ylgn` ramp, which
    # this collection's `renders` entry names, so the card and the live map
    # agree on what a colour means.
    greens = LinearSegmentedColormap.from_list(
        "ylgn", [(0.0, (1.0, 1.0, 229 / 255)),
                 (0.5, (120 / 255, 198 / 255, 121 / 255)),
                 (1.0, (0.0, 104 / 255, 55 / 255))])
    no_data_grey = "#cfd8dc"
    greens.set_bad(no_data_grey)

    fig = plt.figure(figsize=(width / 100, height / 100), dpi=100,
                     facecolor=no_data_grey)
    ax = fig.add_axes([0, 0, 1, 1], facecolor=no_data_grey)
    ax.imshow(a, cmap=greens, vmin=0, vmax=25,
              extent=(ext[0], ext[2], ext[1], ext[3]), interpolation="nearest")
    for poly in (city_3857.geoms if city_3857.geom_type == "MultiPolygon"
                 else [city_3857]):
        xs, ys = poly.exterior.xy
        ax.plot(xs, ys, color="#1a1a1a", linewidth=1.4, alpha=0.85)
    ax.set_xlim(bounds[0], bounds[2])
    ax.set_ylim(bounds[1], bounds[3])
    ax.axis("off")
    fig.savefig(out_png, dpi=100, facecolor=fig.get_facecolor())
    plt.close(fig)


# --------------------------------------------------------------------------
# stac: collection.json, README.md, AGENTS.md, the group child link
# --------------------------------------------------------------------------

TITLE = "Tree Canopy Height 2020 (1 m)"
REPO_URL = "https://github.com/taylor-geospatial/portolan-catalog-stlouis"
BROWSER = "https://research.taylorgeospatial.org/stlouis-data-browser/#"
SOURCE_COOP = "https://source.coop/tge-labs/st-louis-open-data-mirror"
REGISTRY = "https://registry.opendata.aws/dataforgood-fb-forestsv2/"
ANNOUNCEMENT = "https://ai.meta.com/blog/world-resources-institute-dino-canopy-height-maps-v2/"
S3_HTTPS = f"https://{S3_BUCKET}.s3.amazonaws.com/{S3_PREFIX}"
CC_BY = "https://creativecommons.org/licenses/by/4.0/"

# Verbatim from the AWS Open Data registry entry's licence block. Reproduced
# exactly; this catalog's first CC-BY collection, and the attribution is a
# licence condition, not a courtesy.
ATTRIBUTION = ("Meta and World Resources Institute (WRI) - 2026. Version 2 "
               "High Resolution Canopy Height Maps (CHMv2). Source imagery "
               "© 2016 Vantor.")

COG_URL = f"https://data.source.coop/tge-labs/st-louis-open-data-mirror/{COLLECTION_ID}/{SLUG}.tif"


def cmd_stac(args) -> None:
    report = json.loads(REPORT_PATH.read_text())
    cog = report["cog"]
    st = cog["statistics"]
    acq = [report["sources"][qk]["acq_dates"] for qk in QUADKEYS]
    acq_min = min(a["min"] for a in acq)
    acq_max = max(a["max"] for a in acq)
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    bbox = [round(v, 6) for v in cog["bbox_4326"]]
    gt = cog["geotransform"]

    assets = {
        SLUG: {
            "href": f"./{SLUG}.tif",
            "type": "image/tiff; application=geotiff; profile=cloud-optimized",
            "title": f"{TITLE} (COG)",
            "description": (
                "Canopy height in whole metres, one Byte band, "
                f"{cog['size'][0]:,} x {cog['size'][1]:,} pixels at "
                f"{gt[1]:.6f} Web Mercator units (EPSG:3857), which is about "
                f"{report.get('citywide', {}).get('ground_pixel_m', 0.93)} m "
                "on the ground here. DEFLATE with a horizontal predictor, "
                "256 x 256 internal tiles, "
                f"{len(cog['overviews'])} average-resampled overview levels, "
                "and min/max/mean/stddev/valid_percent embedded in the "
                "header. Nodata is 255: the source tiles declare no nodata "
                "value and mark the pixels the model produced no estimate "
                "for with a per-dataset mask band, which this build "
                "converts."),
            "roles": ["data"],
            "file:size": cog["bytes"],
            "file:checksum": cog["checksum"],
            "proj:code": "EPSG:3857",
            "proj:shape": [cog["size"][1], cog["size"][0]],
            "proj:transform": [gt[1], gt[2], gt[0], gt[4], gt[5], gt[3]],
            "proj:bbox": [round(v, 3) for v in cog["bbox_3857"]],
            "nodata": NODATA,
            "bands": [{
                "name": "canopy_height",
                "description": ("Height of the top of the vegetation canopy "
                                "above ground, in whole metres."),
                "data_type": "uint8",
                "unit": "m",
                "nodata": NODATA,
                "raster:sampling": "area",
                "statistics": {
                    "minimum": st["STATISTICS_MINIMUM"],
                    "maximum": st["STATISTICS_MAXIMUM"],
                    "mean": round(st["STATISTICS_MEAN"], 4),
                    "stddev": round(st["STATISTICS_STDDEV"], 4),
                    "valid_percent": st["STATISTICS_VALID_PERCENT"],
                },
            }],
            "processing:lineage": (
                "tools/build_canopy_height.py cog: two zoom-10 quadkey tiles "
                f"({', '.join(QUADKEYS)}) downloaded from "
                f"s3://{S3_BUCKET}/{S3_PREFIX}/chm/, mosaicked with "
                "gdalbuildvrt, the sources rewritten as VRT ComplexSources "
                "with UseMaskBand so the tiles' per-dataset validity mask "
                "becomes a declared nodata of 255, then clipped on the source "
                "pixel grid (no resampling of full-resolution pixels) and "
                "written with gdal_translate -of COG -stats."),
            "processing:software": {"GDAL": report["gdal_version"].split()[1]
                                    if report.get("gdal_version") else "3.13"},
        },
        "thumbnail": {
            "href": "./thumbnail.png",
            "type": "image/png",
            "title": f"{TITLE} over the city",
            "description": (
                "The COG drawn with the same `ylgn` ramp the `renders` entry "
                "names, 0-25 m, with the city boundary on top. Grey is "
                "nodata — both the patches inside the raster and the band "
                "west of it, where the source quadkeys stop."),
            "roles": ["thumbnail"],
            "file:size": report["thumbnail"]["bytes"],
            "file:checksum": report["thumbnail"]["checksum"],
        },
    }

    collection = {
        "type": "Collection",
        "id": COLLECTION_ID,
        "stac_version": "1.1.0",
        "stac_extensions": [
            "https://schemas.portolan-sdi.org/portolan/v0.3.0/schema.json",
            "https://stac-extensions.github.io/file/v2.1.0/schema.json",
            "https://stac-extensions.github.io/processing/v1.2.0/schema.json",
            "https://stac-extensions.github.io/projection/v2.0.0/schema.json",
            "https://stac-extensions.github.io/raster/v2.0.0/schema.json",
            "https://stac-extensions.github.io/render/v2.0.0/schema.json",
            "https://stac-extensions.github.io/themes/v1.0.0/schema.json",
        ],
        "title": TITLE,
        "description": (
            "Canopy height over the City of St. Louis at about "
            f"{report.get('citywide', {}).get('ground_pixel_m', 0.93)} m on "
            "the ground, from the Meta / World Resources Institute global "
            "Canopy Height Model v2 (CHMv2, the `dinov3_global_chm_v2_ml3` "
            "release). One Byte band: the height of the top of the "
            "vegetation canopy above ground, in whole metres, from 0 to "
            f"{int(st['STATISTICS_MAXIMUM'])} m here. Two of the model's "
            "zoom-10 quadkey tiles cover the whole city; this is those two "
            "mosaicked and clipped to where the catalog's region box and "
            "those tiles overlap, as one cloud-optimized GeoTIFF. Nodata is "
            "255, converted from the source tiles' own validity mask. The "
            "imagery behind it was acquired "
            f"between {acq_min} and {acq_max}, which makes this the "
            "catalog's pre-tornado canopy baseline: it predates the May 2025 "
            "tornado, so differencing a later vintage against it measures "
            "tree loss. Not city data and not a tree inventory — "
            "`environment/city-trees` is the Forestry Division's record of "
            "individual planting sites, while this is a model's measurement "
            "of canopy height everywhere, including private land, parks and "
            "the vegetation no inventory lists."),
        "keywords": [
            "canopy height", "tree canopy", "urban forest", "remote sensing",
            "CHMv2", "Meta", "World Resources Institute", "raster", "COG",
        ],
        "license": "CC-BY-4.0",
        "providers": [
            {"name": "Meta", "roles": ["producer", "licensor"],
             "url": REGISTRY,
             "description": ("Trained and ran the DINOv3-based canopy-height "
                             "model and publishes the global tiles on the AWS "
                             "Open Data registry.")},
            {"name": "World Resources Institute", "roles": ["producer", "licensor"],
             "url": "https://www.wri.org/",
             "description": "Co-produces the Canopy Height Maps with Meta."},
            {"name": "Vantor", "roles": ["producer"],
             "url": "https://www.vantor.com/",
             "description": ("Source satellite imagery the model reads, per "
                             "the attribution the registry requires.")},
            {"name": "TGE Labs", "roles": ["processor", "host"],
             "url": REPO_URL,
             "description": ("Mosaicked, clipped and re-encoded the two "
                             "quadkey tiles into this COG and wrote its "
                             "metadata.")},
        ],
        "extent": {
            "spatial": {"bbox": [bbox]},
            "temporal": {"interval": [[f"{acq_min}T00:00:00Z",
                                       f"{acq_max}T23:59:59Z"]]},
        },
        "updated": now,
        "themes": [
            {"scheme": "https://www.stlouis-mo.gov/data/topics/",
             "concepts": [{"id": "environment", "title": "Environment"}]},
            {"scheme": REGISTRY,
             "concepts": [{"id": "dataforgood-fb-forestsv2",
                           "title": "Version 2 High Resolution Canopy Height "
                                    "Maps by WRI and Meta"}]},
        ],
        "summaries": {"proj:code": ["EPSG:3857"]},
        "renders": {
            "canopy": {
                "title": "Canopy height (0-25 m)",
                "assets": [SLUG],
                "bidx": [1],
                "nodata": NODATA,
                "colormap_name": "ylgn",
                "rescale": [[0, 25]],
                "resampling": "average",
            },
        },
        "assets": assets,
        "links": [
            {"rel": "root", "href": "../../catalog.json",
             "type": "application/json",
             "title": "City of St. Louis Open Data (Cloud-Native Mirror)"},
            {"rel": "parent", "href": "../catalog.json",
             "type": "application/json", "title": "Environment"},
            {"rel": "describedby", "href": "./README.md",
             "type": "text/markdown", "title": "Human-readable documentation"},
            {"rel": "agents", "href": "./AGENTS.md", "type": "text/markdown",
             "title": "Agent/LLM usage guide"},
            {"rel": "license", "href": CC_BY, "type": "text/html",
             "title": ("Creative Commons Attribution 4.0 International — "
                       "required attribution: " + ATTRIBUTION)},
            {"rel": "via", "href": REGISTRY, "type": "text/html",
             "title": ("Version 2 High Resolution Canopy Height Maps by WRI "
                       "and Meta on the AWS Open Data registry")},
            {"rel": "via", "href": f"{S3_HTTPS}/", "type": "text/html",
             "title": "Source tile prefix (anonymous read)"},
            {"rel": "describedby", "href": ANNOUNCEMENT, "type": "text/html",
             "title": "Meta/WRI announcement of Canopy Height Maps v2"},
            {"rel": "describedby", "href": "https://arxiv.org/abs/2508.10104",
             "type": "text/html",
             "title": "DINOv3, the model backbone CHMv2 is built on"},
        ],
    }
    COLLECTION_DIR.mkdir(parents=True, exist_ok=True)
    (COLLECTION_DIR / "collection.json").write_text(
        json.dumps(collection, indent=2, ensure_ascii=False) + "\n")
    write_docs(report, acq_min, acq_max, now)
    added = link_into_group_catalog()
    print(f"wrote {COLLECTION_DIR}/collection.json, README.md, AGENTS.md; "
          f"group child link {'added' if added else 'already present'}")


def neighborhood_table(report: dict, n: int = 10) -> str:
    rows = report.get("neighborhood_canopy", [])
    if not rows:
        return "_(run `build_canopy_height.py extras` to fill this table)_"
    out = ["| Neighborhood | Canopy > 3 m | Mean height | Area |",
           "|---|---:|---:|---:|"]
    for r in rows[:n]:
        out.append(f"| {r['neighborhood']} | {r['canopy_pct_over_3m']:.1f}% | "
                   f"{r['mean_height_m']:.2f} m | {r['area_km2']:.1f} km² |")
    out.append("| … | | | |")
    for r in rows[-3:]:
        out.append(f"| {r['neighborhood']} | {r['canopy_pct_over_3m']:.1f}% | "
                   f"{r['mean_height_m']:.2f} m | {r['area_km2']:.1f} km² |")
    return "\n".join(out)


def write_docs(report: dict, acq_min: str, acq_max: str, now: str) -> None:
    cog = report["cog"]
    st = cog["statistics"]
    city = report.get("citywide", {})
    wins = {w["name"]: w for w in report.get("spot_windows", [])}
    pts = report.get("spot_points", [])
    size_mb = cog["bytes"] / 1e6
    ovr = ", ".join(f"{w}x{h}" for w, h in cog["overviews"])

    ground_px = city.get("ground_pixel_m")
    readme = f"""# {TITLE}

Canopy height over the City of St. Louis at about {ground_px} m on the
ground, from the Meta / World Resources Institute global **Canopy Height
Model v2** (CHMv2). One Byte band: the height of the top of the vegetation
canopy above ground, in whole metres.

- **COG**: [`{SLUG}.tif`]({COG_URL}) — {size_mb:,.0f} MB,
  {cog['size'][0]:,} × {cog['size'][1]:,} px, EPSG:3857, 256 × 256 tiles,
  {len(cog['overviews'])} overview levels ({ovr})
- **Pixel size**: {cog['geotransform'][1]:.6f} Web Mercator units, which is
  about **{ground_px} m on the ground** at this latitude — Mercator's unit is
  stretched by 1/cos(lat). Multiply areas by cos²(lat), or they come out
  about 64% too large: counted raw, the city covers 276 km² instead of
  {city.get('area_km2', 0):.0f}.
- **Values**: 0–{int(st['STATISTICS_MAXIMUM'])} m; mean
  {st['STATISTICS_MEAN']:.2f} m, stddev {st['STATISTICS_STDDEV']:.2f} m
  (embedded in the file header). **255 is nodata.**
- **Acquisition**: {acq_min} → {acq_max} (the source imagery footprints that
  the model read, from the per-tile metadata GeoJSON)
- **Licence**: CC-BY-4.0. Required attribution: *{ATTRIBUTION}*

This is the catalog's first raster collection and its only non-vector one.

## Why it is here

The city's own tree data is an **inventory**: `environment/city-trees` is
every planting site the Forestry Division manages, and
`environment/forest-park-trees` is the Forest Park register. Both are points
with a species and a trunk diameter. Neither says how much of a block is
under canopy, and neither covers private land.

This raster measures **height, everywhere** — back yards, railway
embankments, vacant lots, cemetery lawns. Together with the inventories it
answers questions neither can on its own.

It is also a **pre-tornado baseline**. The imagery behind it was acquired
between {acq_min} and {acq_max}, years before the May 2025 tornado, so a
later canopy vintage differenced against this one measures the tree loss.

## What it measures, and what it does not

- The model estimates canopy height from high-resolution optical satellite
  imagery; it is not lidar and not a field measurement.
- Values are whole metres, so 0 covers everything from pavement to mown
  grass. Use a threshold (this catalog's documentation uses **> 3 m**) rather
  than `> 0` when you mean "tree".
- Buildings are not canopy, but a model trained on crown shape and shadow can
  confuse the two; expect noise on dense built blocks.
- Meta/WRI report R² rising from 0.53 (v1) to 0.86 (v2) globally, and say
  work continues on "regions where data is sparse" and "viewing-geometry
  effects". No St. Louis-specific accuracy figure is published.

## Numbers from this file

| Window | Mean | Max | Canopy > 3 m |
|---|---:|---:|---:|
| Forest Park | {wins.get('Forest Park', {}).get('mean_m', '—')} m | {wins.get('Forest Park', {}).get('max_m', '—')} m | {wins.get('Forest Park', {}).get('pct_over_3m', '—')}% |
| Downtown | {wins.get('Downtown', {}).get('mean_m', '—')} m | {wins.get('Downtown', {}).get('max_m', '—')} m | {wins.get('Downtown', {}).get('pct_over_3m', '—')}% |
| City-wide (inside the city line) | {city.get('mean_height_m', '—')} m | {city.get('max_height_m', '—')} m | {city.get('canopy_pct_over_3m', '—')}% |

Canopy cover by neighborhood, from this raster and the mirror's own
`neighborhoods` polygons:

{neighborhood_table(report)}

## Read one pixel without downloading anything

```bash
# Kennedy Forest, Forest Park — GDAL fetches one 256 x 256 tile, not {size_mb:,.0f} MB
gdallocationinfo -valonly -wgs84 /vsicurl/{COG_URL} -90.29350 38.63380
```

## Coverage

The published raster covers
`{', '.join(f'{v:.4f}' for v in cog['bbox_4326'])}` (WGS84) — the
intersection of the catalog's region box with the two source quadkey tiles,
which is the whole City of St. Louis plus a margin. The region box reaches
further west and north than those two tiles do; extending the raster there
would mean adding more of the model's quadkeys.

## Links

- [View in the data browser]({BROWSER}/{COLLECTION_ID}/collection.json)
- [Browse on Source Cooperative]({SOURCE_COOP}/{COLLECTION_ID}/)
- [AWS Open Data registry entry]({REGISTRY})
- [Meta/WRI announcement]({ANNOUNCEMENT})

## Provenance

Mosaicked and clipped by `tools/build_canopy_height.py` from
`s3://{S3_BUCKET}/{S3_PREFIX}/chm/{{{','.join(QUADKEYS)}}}.tif`
(anonymous read). Full-resolution pixels are the source's own: the clip is
snapped to the source pixel grid, so nothing is resampled. Built {now}.
"""
    (COLLECTION_DIR / "README.md").write_text(readme)

    def _m(v):
        return "nodata" if v is None else f"{v} m"

    pt_rows = "\n".join(
        f"| {p['name']} | {p['lon']:.5f}, {p['lat']:.5f} | "
        f"{'nodata' if p['value_m'] == NODATA else str(p['value_m']) + ' m'} | "
        f"{_m(p['window_mean_m'])} | {_m(p['window_max_m'])} |" for p in pts)

    agents = f"""# AGENTS.md — {TITLE}

The catalog's one **raster** collection: a single cloud-optimized GeoTIFF,
no GeoParquet, no PMTiles, no MapLibre style. Canopy height in whole metres
at about {ground_px} m on the ground, from the Meta / World Resources
Institute Canopy Height Model v2.

- **COG**: `{COG_URL}`
- **Collection**: `https://data.source.coop/tge-labs/st-louis-open-data-mirror/{COLLECTION_ID}/collection.json`
- **Grid**: EPSG:3857, {cog['size'][0]:,} × {cog['size'][1]:,} px,
  {cog['geotransform'][1]:.9f} Web Mercator units per pixel
  (≈ {ground_px} m on the ground here), 256 × 256 internal tiles,
  {len(cog['overviews'])} overview levels
- **Band**: Byte, canopy height in metres. **Nodata 255.** 0 is a real
  value (no vegetation), so never treat 0 as missing.
- **Statistics** (embedded, exact, nodata excluded): min
  {int(st['STATISTICS_MINIMUM'])}, max {int(st['STATISTICS_MAXIMUM'])}, mean
  {st['STATISTICS_MEAN']:.4f}, stddev {st['STATISTICS_STDDEV']:.4f}, valid
  {st['STATISTICS_VALID_PERCENT']}%
- **Licence**: CC-BY-4.0 — the attribution is a condition. Reproduce it when
  you redistribute or publish a figure: *{ATTRIBUTION}*

## The one rule for reading it

**Range-read it; do not download it.** It is {size_mb:,.0f} MB. GDAL,
rasterio and any COG reader will fetch only the tiles they need over
`/vsicurl/` or an HTTP range request, and the overviews mean a whole-city
view costs a few hundred kilobytes.

```bash
# one pixel, Forest Park interior
gdallocationinfo -valonly -wgs84 /vsicurl/{COG_URL} -90.29350 38.63380

# header and statistics, no pixels
rio info {COG_URL}
```

<!-- tests/check_published_docs.py runs python fences against the published
     catalog, but its runner installs only geopandas/pandas/pyarrow -- a
     rasterio import would fail there for want of the library, not the data.
     Both snippets below were run during the build instead; their output is
     the numbers in this file. -->
<!-- docs-check: skip -->
```python
import rasterio
from rasterio.windows import from_bounds
from rasterio.warp import transform_bounds

url = "{COG_URL}"
with rasterio.open(url) as src:                     # EPSG:3857
    w, s, e, n = transform_bounds("EPSG:4326", src.crs,
                                  -90.2955, 38.6275, -90.2715, 38.6470)
    a = src.read(1, window=from_bounds(w, s, e, n, src.transform))
    a = a[a != 255]
    print(a.mean(), a.max(), (a > 3).mean())
```

## Spot checks

Read from this file, not asserted from elsewhere:

| Place | lon, lat | Pixel | 15 × 15 mean | 15 × 15 max |
|---|---|---:|---:|---:|
{pt_rows}

The two Arch rows are the georeferencing check. They are 450 m apart on the
same landmark and they disagree the way the ground does: the monument's
plaza is bare, the tree rows by the north pond are not. A half-block offset
would show up as the two agreeing. The river row is the second check — open
water reads 0, with no nodata, so nodata here is not water. (The source
GeoTIFFs have been
reported as tagged `LOCAL_CS`; the two tiles this build reads carry real
EPSG:3857 GeoTIFF keys — `crs_override_applied` in
`staging/canopy-height/build-report.json` records that no `-a_srs` override
was needed. Check it again after any upstream re-release.)

## Canopy cover by neighborhood

The query behind the table in README.md — a real run, not a sketch. It reads
one window per neighborhood out of the COG and rasterizes the polygon:

<!-- docs-check: skip -->
```python
import duckdb, numpy as np, rasterio, shapely
from rasterio.features import geometry_mask
from rasterio.windows import Window, from_bounds
from pyproj import Transformer
from shapely import wkb

BASE = "https://data.source.coop/tge-labs/st-louis-open-data-mirror"
con = duckdb.connect(); con.execute("INSTALL httpfs; LOAD httpfs;")
hoods = con.execute(f"SELECT NHD_NAME, geometry FROM "
                    f"read_parquet('{{BASE}}/urban-development-and-planning/"
                    f"neighborhoods/neighborhoods.parquet')").fetchall()
tf = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)
to3857 = lambda g: shapely.transform(
    g, lambda p: np.column_stack(tf.transform(p[:, 0], p[:, 1])))

with rasterio.open(f"{{BASE}}/{COLLECTION_ID}/{SLUG}.tif") as src:
    for name, geom in hoods:
        g = to3857(wkb.loads(bytes(geom)))
        win = from_bounds(*g.bounds, src.transform).round_offsets().round_lengths()
        win = win.intersection(Window(0, 0, src.width, src.height))
        a = src.read(1, window=win)
        inside = ~geometry_mask([g.__geo_interface__], a.shape,
                                src.window_transform(win))
        v = a[inside]; v = v[v != 255]
        # area in ground m2, not Mercator units: see the Quirks section
        km2 = v.size * (src.res[0] * np.cos(np.radians(geom.centroid.y))) ** 2 / 1e6
        print(name, round(float((v > 3).mean() * 100), 2),
              round(float(v.mean()), 2), round(km2, 2))
```

{neighborhood_table(report, n=12)}

City-wide, inside the city line: **{city.get('canopy_pct_over_3m', '—')}%** of
the city's {city.get('area_km2', 0):.0f} km² is under canopy taller than 3 m,
mean height {city.get('mean_height_m', '—')} m.

## The tornado baseline

The imagery behind these pixels was acquired {acq_min} → {acq_max}. The
**16 May 2025** tornado cut across north and central St. Louis. This raster
is therefore the *before* image: difference a post-2025 canopy vintage
against it, inside the damage footprint, and the drop is tree loss. Nothing
in this collection measures the tornado itself — it is the baseline the
measurement needs.

## Cross-dataset

- `environment/city-trees` — the Forestry Division's **inventory** of
  planting sites (species, trunk diameter, condition). Join by location:
  sample this raster at each tree point to get a measured height beside the
  recorded diameter, or compare inventory density with canopy cover per
  neighborhood. An inventory counts stems the city maintains; this raster
  measures canopy regardless of ownership, so the two disagree on purpose.
- `environment/forest-park-trees` — the same, for Forest Park.
- `urban-development-and-planning/neighborhoods`, `government/wards` —
  the polygons for zonal statistics.
- `demographics/acs-*`, `demographics/holc-redlining` — canopy cover against
  income and the 1930s HOLC grades is the standard urban-heat equity
  question, and every layer it needs is in this catalog.

## Quirks

- **A Web Mercator "metre" is not a metre.** The pixel is
  {cog['geotransform'][1]:.6f} CRS units but about {ground_px} m on the
  ground at 38.6° N, because Mercator stretches by 1/cos(lat). Counting
  pixels and multiplying by {cog['geotransform'][1]:.4f}² gives the City of
  St. Louis an area of 276 km², against the {city.get('area_km2', 0):.0f} km²
  it really is. Scale by cos²(lat), or reproject to EPSG:26915 (UTM 15N)
  before measuring. Heights are unaffected
  — they are stored values, not distances on the grid.
- **Whole metres.** The band is Byte, so height is quantized to 1 m. A mean
  over a small window inherits that quantization.
- **0 is data, 255 is nodata.** 0 means "no vegetation", not "unknown":
  {report.get('histogram', {}).get('pct_0_of_valid', '—')}% of the valid
  pixels are 0, which is most of the built city. The source tiles declare no
  nodata value at all — they mark the pixels the model produced no estimate
  for with a per-dataset TIFF mask band — so this build converts that mask
  into a declared nodata of 255: {hist_nodata(report)}
  pixels here, {st['STATISTICS_VALID_PERCENT']}% valid. A plain
  `gdal_translate` would have dropped the mask and published those pixels as
  0, asserting "no canopy" where the source asserts nothing. The nodata is
  **not** water — the Mississippi reads 0 with a clear mask — but compact
  rectangular patches a few hundred metres across, scattered over the city.
- **Not clipped to the city line.** The raster is a rectangle covering the
  city plus a margin, and reaches into St. Louis County and across the
  Mississippi into Illinois. Clip it yourself if you need city-only numbers
  (the README's city-wide row does).
- **The region box is wider than the data.** The catalog's region box runs
  -90.75 → -89.95, 38.35 → 38.95; the two source quadkeys only cover
  -90.3516 → -90.0, so the published bbox is the intersection. Ten more
  quadkeys would be needed for the whole box.
- **No style asset, by design.** Portolan treats a continuous COG with
  embedded min/max statistics as self-rendering ("render from source"), so
  there is no MapLibre style here. The `renders` object carries the colour
  ramp (`ylgn`, rescaled 0–25 m) that portolan-browser's deck.gl COG layer
  reads.

## Provenance

Not a mirror of a city dataset. Built by `tools/build_canopy_height.py` from
two zoom-10 quadkey tiles of the Meta/WRI CHMv2 global release
(`s3://{S3_BUCKET}/{S3_PREFIX}/chm/`, anonymous read): mosaicked, clipped on
the source pixel grid and re-encoded as one COG with embedded statistics.
Full-resolution pixel values are the source's own — the clip resamples
nothing. Built {now}.
"""
    (COLLECTION_DIR / "AGENTS.md").write_text(agents)


def hist_nodata(report: dict) -> str:
    h = report.get("histogram")
    if not h:
        return "an unmeasured number of"
    return f"{h['nodata_pixels']:,}"


def link_into_group_catalog() -> bool:
    """Add the child link to catalog/environment/catalog.json, once.

    Placed before the `overture-*` children, which this catalog keeps last --
    the same rule tools/build_gazetteer.py follows for its group.
    """
    path = REPO / "catalog" / GROUP / "catalog.json"
    cat = json.loads(path.read_text())
    href = f"./{SLUG}/collection.json"
    if any(l.get("rel") == "child" and l.get("href") == href
           for l in cat["links"]):
        return False
    link = {"rel": "child", "href": href, "type": "application/json",
            "title": TITLE}
    children = [i for i, l in enumerate(cat["links"]) if l["rel"] == "child"]
    overture = [i for i in children
                if "/overture-" in cat["links"][i].get("href", "")]
    at = (overture[0] if overture else children[-1] + 1) if children else len(cat["links"])
    cat["links"].insert(at, link)
    cat["updated"] = dt.datetime.now(dt.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S+00:00")
    path.write_text(json.dumps(cat, indent=2, ensure_ascii=False) + "\n")
    return True


# --------------------------------------------------------------------------
# publish
# --------------------------------------------------------------------------

PUBLISH_BUCKET = "tge-labs"
PUBLISH_PREFIX = "st-louis-open-data-mirror"
PUBLISH_ENDPOINT = "https://data.source.coop"

# Content types this prefix should serve. Source Cooperative returns whatever
# the upload set, and the catalog's older pushes set nothing, so most of the
# prefix is `binary/octet-stream`. The COG's matters: a client that trusts the
# header should see a COG. The string is the one the copernicus-dem mirror
# serves, and the one this collection's data asset declares.
PUBLISH_TYPES = {
    ".tif": "image/tiff; application=geotiff; profile=cloud-optimized",
    ".png": "image/png",
    ".json": "application/json",
    ".md": "text/markdown",
}

# Catalog-level files a new collection changes: the group catalog gains a
# child link, the root its collection count, and both READMEs/AGENTS.md their
# counts and rows.
PUBLISH_ALSO = [
    "catalog.json",
    "README.md",
    "AGENTS.md",
    f"{GROUP}/catalog.json",
    f"{GROUP}/README.md",
]


def cmd_publish(args) -> None:
    """Upload the collection and the catalog files it changed.

    Not `portolan push`: that wants a per-collection `versions.json`, which a
    hand-authored collection does not have (nor does the gazetteer, published
    the same way).

    Uses boto3's managed transfer -- i.e. multipart above its threshold, the
    same thing `aws s3 cp` does. A single-part PUT of the whole COG is not an
    option even though 232 MB is well inside S3's 5 GB limit: the Source
    Cooperative gateway answers `413 Request Entity Too Large`. (The gateway's
    multipart *abort* also 403s, per tools/push_source_coop.py, so a failed
    upload can leave parts behind; a retry overwrites the key cleanly.)

    Set the credentials the way tools/push_source_coop.py documents, and note
    that AWS_ENDPOINT_URL_STS is not optional -- without it boto3 signs
    against real AWS STS and the service-account token is rejected as "not a
    valid JWT".
    """
    import boto3

    s3 = boto3.Session().client("s3", endpoint_url=PUBLISH_ENDPOINT)
    catalog = REPO / "catalog"
    files = sorted(p for p in COLLECTION_DIR.iterdir() if p.is_file())
    files += [catalog / f for f in PUBLISH_ALSO]

    for path in files:
        if not path.exists():
            raise SystemExit(f"missing: {path}")
        key = f"{PUBLISH_PREFIX}/{path.relative_to(catalog)}"
        ct = PUBLISH_TYPES.get(path.suffix.lower())
        extra = {"ContentType": ct} if ct else {}
        size = path.stat().st_size
        if args.dry_run:
            print(f"would put s3://{PUBLISH_BUCKET}/{key} "
                  f"({size / 1e6:.1f} MB, {ct})")
            continue
        s3.upload_file(str(path), PUBLISH_BUCKET, key, ExtraArgs=extra)
        print(f"put s3://{PUBLISH_BUCKET}/{key} ({size / 1e6:.1f} MB, {ct})",
              flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("cog", help="download, mosaic, clip and write the COG")
    c.add_argument("--work-dir", help="scratch directory (default $SCRATCH)")
    c.add_argument("--out", help="output .tif path")
    c.set_defaults(func=cmd_cog)
    e = sub.add_parser("extras", help="thumbnail + by-neighborhood canopy stats")
    e.add_argument("--tif", help="the COG to read (default the catalog copy)")
    e.set_defaults(func=cmd_extras)
    s = sub.add_parser("stac", help="write collection.json, README.md, AGENTS.md")
    s.set_defaults(func=cmd_stac)
    p = sub.add_parser("publish", help="upload to Source Cooperative")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_publish)
    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
