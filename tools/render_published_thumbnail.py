#!/usr/bin/env python3
"""Render thumbnail.jpg for one or more collections against PUBLISHED data.

This is a CI-only sibling of the portolan-thumbnails skill's render_one.sh /
read_collection.py / buildstyle.py. Those scripts require a local checkout
(read_collection.py refuses a remote href outright, and buildstyle.py opens
the PMTiles file with plain open()). Neither assumption holds on a GitHub
Actions runner: this repo's data artifacts (*.parquet, *.pmtiles) are
gitignored build by-products, never committed, so the runner has nothing but
the git tree. This script reads the collection's *published* collection.json
and style over HTTPS instead, reads the PMTiles header with an HTTP Range
request, and points chiitiler's style sources at the published PMTiles URL
directly -- the same "pmtiles://https://..." pattern tools/make_thumbnails.sh
already relies on for the Overture collections' remote theme archives.

Why this exists rather than editing tools/make_thumbnails.sh: that script
(a) assumes `[ -f "$PM" ]` -- a local tiles file -- for every non-Overture
collection, (b) writes thumbnail.png with the repo's older framing heuristic,
whereas the thumbnail-role asset convention this repo is moving to (see
msd-cso-areas) is a gitignored `<id>.thumb.jpg`. Reusing it would have meant
rewriting most of it anyway; a small dedicated script was clearer than
threading a "remote mode" through a bash script that was never designed for
it.

Usage:
    python3 tools/render_published_thumbnail.py GROUP/ID [GROUP/ID ...]

Environment:
    BASE_URL    published catalog base (default: the st-louis mirror)
    PORT        chiitiler port (default: 13579)
    OUT_DIR     where to write <id>.thumb.jpg + manifest.json (default: ./thumb-out)
    SIZE        render size in px (default: 1024)
    QUALITY     jpeg quality (default: 90)
    BASEMAP_URL raster basemap tile template (default: Esri World_Light_Gray_Base,
                the same key-free default tools/make_thumbnails.sh uses)
    NO_BASEMAP  set to "1" for a plain white background, no network basemap calls
"""
import hashlib
import json
import math
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE_URL = os.environ.get(
    "BASE_URL", "https://data.source.coop/tge-labs/st-louis-open-data-mirror"
)
PORT = os.environ.get("PORT", "13579")
OUT_DIR = os.environ.get("OUT_DIR", "thumb-out")
SIZE = int(os.environ.get("SIZE", "1024"))
QUALITY = int(os.environ.get("QUALITY", "90"))
NO_BASEMAP = os.environ.get("NO_BASEMAP") == "1"
BASEMAP_URL = os.environ.get(
    "BASEMAP_URL",
    "https://services.arcgisonline.com/ArcGIS/rest/services/Canvas/"
    "World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}",
)
BASEMAP_OPACITY = float(os.environ.get("BASEMAP_OPACITY", "0.55"))

FRAMES_PATH = os.path.join(os.path.dirname(__file__), "thumbnail_frames.json")

# --- frame.py's full-extent math, ported for collections with no entry in
# thumbnail_frames.json. Kept intentionally small: this is a fallback, not a
# replacement for the skill's own frame.py when a human is picking strategy.
R = 6378137.0
EARTH_CIRC = 40075016.686
TARGET_ASPECT, MARGIN, MAX_CONTEXT = 1.5, 0.05, 2.5


def mx(lon):
    return math.radians(lon) * R


def my(lat):
    lat = max(min(lat, 85.05112878), -85.05112878)
    return R * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def inv_mx(x):
    return math.degrees(x / R)


def inv_my(y):
    return math.degrees(2 * math.atan(math.exp(y / R)) - math.pi / 2)


def full_extent_frame(bbox, size_px=1024):
    """Returns (bbox_str, effective_zoom), mirroring frame.py's report()."""
    w, s, e, n = bbox
    x0, x1, y0, y1 = mx(w), mx(e), my(s), my(n)
    dx, dy = (x1 - x0) * MARGIN, (y1 - y0) * MARGIN
    x0, x1, y0, y1 = x0 - dx, x1 + dx, y0 - dy, y1 + dy
    dataW, dataH = x1 - x0, y1 - y0
    if dataW / dataH < TARGET_ASPECT:
        pad = (min(dataH * TARGET_ASPECT, dataW * MAX_CONTEXT) - dataW) / 2
        if pad > 0:
            x0, x1 = x0 - pad, x1 + pad
    elif dataW / dataH > TARGET_ASPECT:
        pad = (min(dataW / TARGET_ASPECT, dataH * MAX_CONTEXT) - dataH) / 2
        if pad > 0:
            y0, y1 = y0 - pad, y1 + pad
    span = max(x1 - x0, y1 - y0)
    zoom = math.log2(EARTH_CIRC * size_px / (256 * span))
    bbox_str = "%.6f,%.6f,%.6f,%.6f" % (inv_mx(x0), inv_my(y0), inv_mx(x1), inv_my(y1))
    return bbox_str, zoom


def fetch_json(url):
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.load(r)


def fetch_range(url, n):
    req = urllib.request.Request(url, headers={"Range": "bytes=0-%d" % (n - 1)})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read(n)


def pmtiles_header(url):
    h = fetch_range(url, 127)
    if h[:7] != b"PMTiles":
        raise SystemExit("%s did not return a PMTiles header (got %r)" % (url, h[:16]))
    return {"min_zoom": h[100], "max_zoom": h[101]}


def resolve_collection(base_url, group_id):
    coll_url = "%s/%s/collection.json" % (base_url.rstrip("/"), group_id)
    c = fetch_json(coll_url)
    assets = c.get("assets", {})

    styles = {k: a for k, a in assets.items() if "style" in (a.get("roles") or [])}
    default = [k for k, a in styles.items() if "default" in (a.get("roles") or [])]
    if default:
        style_key = default[0]
    elif len(styles) == 1:
        style_key = next(iter(styles))
    else:
        raise SystemExit("%s: no style asset carries the default role" % group_id)

    pm_link = next((l for l in c.get("links", []) if l.get("rel") == "pmtiles"), None)
    if pm_link is None:
        raise SystemExit("%s: no rel: pmtiles link" % group_id)

    style_url = urllib.parse.urljoin(coll_url, styles[style_key]["href"])
    pmtiles_url = urllib.parse.urljoin(coll_url, pm_link["href"])
    bbox = c["extent"]["spatial"]["bbox"][0]
    cid = c["id"].split("/")[-1]
    return {
        "collection_url": coll_url,
        "style_url": style_url,
        "pmtiles_url": pmtiles_url,
        "bbox": bbox,
        "id": cid,
    }


def _interpolate_at(stops, x, base=1.0):
    """Evaluate a flattened [x1, y1, x2, y2, ...] interpolate stop list at x."""
    if x <= stops[0]:
        return stops[1]
    n = len(stops) // 2
    for i in range(n - 1):
        x0, y0, x1, y1 = stops[2 * i], stops[2 * i + 1], stops[2 * i + 2], stops[2 * i + 3]
        if x <= x1:
            if x1 == x0:
                t = 0.0
            elif base == 1.0:
                t = (x - x0) / (x1 - x0)
            else:
                t = (base ** (x - x0) - 1) / (base ** (x1 - x0) - 1)
            return y0 + (y1 - y0) * t
    return stops[-1]


def bake_zoom(expr, zoom):
    """Collapse every zoom-based interpolate/step in ``expr`` to a literal.

    The Portolan-cli-generated transit-stops/transit-routes default styles
    multiply a zoom-interpolated scale by a property-interpolated one
    (``["*", ["interpolate", ..., ["zoom"], ...], [...]]``) for
    circle-radius/line-width. MapLibre GL JS tolerates it (it's what the
    live browser catalog renders), but the style spec only allows a "zoom"
    expression as the direct input of a *top-level* step/interpolate --
    nested like this it fails `validateStyleMin` and chiitiler/MapLibre
    Native rejects the whole style with a bare 400 "invalid stylejson",
    with every other collection's style (none of which nest "zoom" this
    way) rendering fine. A thumbnail is one static frame at a known zoom
    (thumbnail_frames.json), so the zoom half of the expression can be
    evaluated once, up front, instead of shipped as an expression at all.
    """
    if not isinstance(expr, list):
        return expr
    if (
        len(expr) >= 4
        and expr[0] == "interpolate"
        and isinstance(expr[1], list)
        and expr[2] == ["zoom"]
    ):
        base = expr[1][1] if expr[1][0] == "exponential" and len(expr[1]) > 1 else 1.0
        stops = [bake_zoom(s, zoom) for s in expr[3:]]
        return _interpolate_at(stops, zoom, base)
    if len(expr) >= 3 and expr[0] == "step" and expr[1] == ["zoom"]:
        value = bake_zoom(expr[2], zoom)
        for i in range(3, len(expr) - 1, 2):
            if zoom >= expr[i]:
                value = bake_zoom(expr[i + 1], zoom)
        return value
    return [bake_zoom(e, zoom) for e in expr]


def build_styles(style, pmtiles_url, minzoom, maxzoom, use_basemap, zoom):
    """Mirror the skill's buildstyle.py, but against a remote PMTiles URL."""
    layers = [l for l in style.get("layers", []) if l.get("type") != "symbol"]
    for layer in layers:
        for block in ("paint", "layout"):
            if block in layer:
                layer[block] = {k: bake_zoom(v, zoom) for k, v in layer[block].items()}

    def pmtiles_source(src=None):
        return {
            "type": (src or {}).get("type", "vector"),
            "tiles": ["pmtiles://%s/{z}/{x}/{y}" % pmtiles_url],
            "minzoom": minzoom,
            "maxzoom": maxzoom,
        }

    sources = {k: pmtiles_source(v) for k, v in style.get("sources", {}).items()}
    sources = sources or {"data": pmtiles_source()}

    white = {"id": "background", "type": "background", "paint": {"background-color": "#ffffff"}}

    # Drop the top-level "glyphs" entry along with the symbol layers it was
    # for: with the layers gone it would otherwise point at a font server
    # the render never uses.
    style = {k: v for k, v in style.items() if k != "glyphs"}

    render = dict(style)
    render["sources"] = dict(sources)
    if use_basemap:
        render["sources"]["basemap"] = {"type": "raster", "tiles": [BASEMAP_URL], "tileSize": 256}
        base_layers = [
            white,
            {"id": "basemap", "type": "raster", "source": "basemap",
             "paint": {"raster-opacity": BASEMAP_OPACITY}},
        ]
    else:
        base_layers = [white]
    render["layers"] = base_layers + layers

    probe = dict(style)
    probe["sources"] = sources
    probe["layers"] = [white] + layers

    blank = {"version": 8, "sources": {}, "layers": [white]}
    return render, probe, blank


def render_clip(style_doc, bbox, size, fmt, quality, out_path):
    body = json.dumps({"style": style_doc}).encode()
    url = "http://localhost:%s/clip.%s?bbox=%s&size=%d&quality=%d" % (
        PORT, fmt, bbox, size, quality,
    )
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            data = r.read()
            status = r.status
    except urllib.error.HTTPError as e:
        data = e.read()
        status = e.code
    with open(out_path, "wb") as f:
        f.write(data)
    return status


def gate1(probe_path, blank_path):
    ph = hashlib.sha256(open(probe_path, "rb").read()).hexdigest()
    bh = hashlib.sha256(open(blank_path, "rb").read()).hexdigest()
    ps, bs = os.path.getsize(probe_path), os.path.getsize(blank_path)
    if ph == bh:
        return "FAIL-empty", ps, bs
    if ps < bs * 1.15:
        return "WARN-sparse", ps, bs
    return "PASS", ps, bs


def main():
    targets = sys.argv[1:]
    if not targets:
        raise SystemExit("usage: render_published_thumbnail.py GROUP/ID [GROUP/ID ...]")

    os.makedirs(OUT_DIR, exist_ok=True)
    frames = json.load(open(FRAMES_PATH))

    manifest = []
    for group_id in targets:
        print("== %s ==" % group_id, flush=True)
        info = resolve_collection(BASE_URL, group_id)
        cid = info["id"]

        frame = frames.get(group_id)
        if frame:
            bbox = frame["bbox"]
            strategy = frame["strategy"]
            zoom = frame["zoom"]
        else:
            bbox, zoom = full_extent_frame(info["bbox"], SIZE)
            strategy = "A-fallback"
            print("  no entry in thumbnail_frames.json; using full-extent fallback")

        hdr = pmtiles_header(info["pmtiles_url"])
        style = fetch_json(info["style_url"])
        use_basemap = not NO_BASEMAP
        render_doc, probe_doc, blank_doc = build_styles(
            style, info["pmtiles_url"], hdr["min_zoom"], hdr["max_zoom"], use_basemap, zoom
        )

        coll_dir = os.path.join(OUT_DIR, group_id)
        os.makedirs(coll_dir, exist_ok=True)
        out_jpg = os.path.join(coll_dir, "%s.thumb.jpg" % cid)
        probe_png = os.path.join(coll_dir, "probe.png")
        blank_png = os.path.join(coll_dir, "blank.png")

        status = render_clip(render_doc, bbox, SIZE, "jpg", QUALITY, out_jpg)
        if status != 200:
            msg = open(out_jpg, "rb").read(2000)
            os.remove(out_jpg)
            # Keep the style that failed, so a bad render is debuggable from
            # the uploaded artifact instead of only from the run's own log.
            with open(os.path.join(coll_dir, "failed-style.json"), "w") as f:
                json.dump(render_doc, f, indent=2)
            print("  FAIL http=%s %r" % (status, msg))
            manifest.append({"collection": group_id, "bbox": bbox, "strategy": strategy,
                              "gate1": "FAIL-http-%s" % status, "error": msg.decode("utf-8", "replace")})
            continue

        render_clip(probe_doc, bbox, 256, "png", 100, probe_png)
        render_clip(blank_doc, bbox, 256, "png", 100, blank_png)
        verdict, probe_size, blank_size = gate1(probe_png, blank_png)
        out_bytes = os.path.getsize(out_jpg)

        print("  gate1=%s probe=%d blank=%d bytes=%d out=%s" %
              (verdict, probe_size, blank_size, out_bytes, out_jpg))

        manifest.append({
            "collection": group_id,
            "id": cid,
            "bbox": bbox,
            "strategy": strategy,
            "gate1": verdict,
            "probe_bytes": probe_size,
            "blank_bytes": blank_size,
            "thumbnail_bytes": out_bytes,
            "thumbnail_path": out_jpg,
            "pmtiles_url": info["pmtiles_url"],
            "style_url": info["style_url"],
        })

    with open(os.path.join(OUT_DIR, "manifest.json"), "w") as f:
        json.dump(manifest, f, indent=2)

    failures = [m for m in manifest if m["gate1"] not in ("PASS", "WARN-sparse")]
    print()
    print("Rendered %d/%d collections" % (len(manifest) - len(failures), len(targets)))
    if failures:
        print("FAILURES:", [m["collection"] for m in failures])
        sys.exit(1)


if __name__ == "__main__":
    main()
