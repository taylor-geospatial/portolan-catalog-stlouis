#!/usr/bin/env python3
"""Generate MapLibre styles for every geo collection.

Each collection gets 3-5 styles: a default, data-driven variants surfacing
the attributes found in profiling (docs/data-profile.json), and — where the
city's ArcGIS renderer was extracted — the city's own cartography. Style
choices are documented per style in metadata.description.

Legend rule: portolan-browser derives a legend from the FIRST `fill` layer's
`fill-color` expression (match/step only — never line-color/circle-color, and
never interpolate). Every data-driven style therefore leads with an inert
legend layer: a fill with the classification expression and fill-opacity 0.
Constant-color styles carry no legend (nothing to classify). Same workaround
as portolan-catalog-trimet and portolan-nl (portolan-browser#13).

Zoning district names come from the city's own ArcGIS renderer labels; street
class codes are left as codes (the source does not decode them).
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from sources import coll_rel

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "catalog"
STAGING = ROOT / "staging"

# Public glyph source, matching the CARTO basemaps the browser ships with, so
# label layers render the same standalone as they do in the browser.
GLYPHS = "https://tiles.basemaps.cartocdn.com/fonts/{fontstack}/{range}.pbf"

# City palette, sampled from stlouis-mo.gov
BLUE = "#1e526b"
DARK = "#174054"
RED = "#c03221"
GREEN = "#538400"
LIGHTBLUE = "#a8d4e8"
ORANGE = "#e89d07"
INK = "#1A1A1A"
GRAY = "#9aa3a8"
LIGHT = "#dfe6ea"

# Categorical ramp anchored on the city palette
CAT = [BLUE, RED, GREEN, ORANGE, "#7c5295", "#4a9d9c", "#b5651d", "#8b3a62",
       LIGHTBLUE, "#6b7f2a", "#c98bab", "#585f63"]

# Distinct-fill palette for adjacent polygons (repeating sets): mid-saturation
# so white boundaries and labels stay readable.
POLY = ["#7fb3d0", "#e2a76f", "#95c68f", "#d98d8d", "#a99bd0",
        "#c9b970", "#8fc6c0", "#d093b5", "#b0a377", "#9cb0e0",
        "#e0b394", "#88b8a3", "#c99ac0", "#adc487"]

# Bolder, saturated palette (wards) so wards and precincts read differently.
BOLD = ["#1e6f9c", "#c0392b", "#1e8449", "#d68910", "#6c3483",
        "#148f77", "#a04000", "#884ea0", "#2874a6", "#7d8f2f",
        "#b03a5b", "#3b6f43", "#b7752c", "#4a5d8f"]


def repeat_fill(prop_num_expr, n=10):
    """Repeating color sets keyed on a numeric expression modulo n."""
    expr = ["match", ["%", prop_num_expr, n]]
    for i in range(n):
        expr += [i, POLY[i % len(POLY)]]
    expr.append(GRAY)
    return expr


def match(prop, mapping, fallback=GRAY):
    expr = ["match", ["get", prop]]
    for k, v in mapping.items():
        expr += [k, v]
    expr.append(fallback)
    return expr


def match_on(inp, mapping, fallback=GRAY):
    """`match` over an arbitrary input expression rather than a bare field.

    Used where one legend entry has to cover several raw values — the 311
    STATUS column carries both "CLOSED" and "Closed" — so the input is
    normalized (e.g. ["upcase", ["get", "STATUS"]]) and the legend shows one
    entry per real state instead of one per spelling.
    """
    expr = ["match", inp]
    for k, v in mapping.items():
        expr += [k, v]
    expr.append(fallback)
    return expr


def step(prop, base, stops, to_number=False):
    """stops: flat [threshold, color, ...] applied at >= threshold."""
    inp = ["to-number", ["get", prop]] if to_number else ["get", prop]
    expr = ["step", inp, base]
    for i in range(0, len(stops), 2):
        expr += [stops[i], stops[i + 1]]
    return expr


def style(coll_id, name, description, layers, legend=None, no_legend=False):
    """no_legend marks styles whose colors are deliberately arbitrary
    (repeating sets to tell neighbors apart) — nothing to put in a legend."""
    if legend is not None:
        layers = [{
            "id": f"{coll_id}-legend",
            "type": "fill",
            "source": "data",
            "source-layer": coll_id,
            "paint": {"fill-color": legend, "fill-opacity": 0},
        }] + layers
    meta = {"description": description}
    if no_legend:
        meta["legend"] = "none"
    obj = {
        "version": 8,
        "name": name,
        "metadata": meta,
        "sources": {"data": {"type": "vector",
                             "url": f"pmtiles://../{coll_id}.pmtiles"}},
        "layers": layers,
    }
    # A symbol layer draws nothing without a glyph source. The browser inherits
    # one from whichever basemap is loaded, but a style asset should also
    # render on its own (thumbnails, any other client), so name one.
    if any(l["type"] == "symbol" for l in layers):
        obj["glyphs"] = GLYPHS
    return obj


def fill(coll_id, color, opacity=0.55, outline=INK, lid="fill"):
    return {"id": lid, "type": "fill", "source": "data", "source-layer": coll_id,
            "paint": {"fill-color": color, "fill-opacity": opacity,
                      "fill-outline-color": outline}}


def line(coll_id, color, width=1.5, lid="line", dash=None, opacity=1.0):
    paint = {"line-color": color, "line-width": width, "line-opacity": opacity}
    if dash:
        paint["line-dasharray"] = dash
    return {"id": lid, "type": "line", "source": "data", "source-layer": coll_id,
            "paint": paint}


def circle(coll_id, color, radius=3, lid="circle", opacity=0.85, stroke=None,
           filt=None):
    paint = {"circle-color": color, "circle-radius": radius,
             "circle-opacity": opacity}
    if stroke:
        paint["circle-stroke-color"] = stroke
        paint["circle-stroke-width"] = 0.5
    layer = {"id": lid, "type": "circle", "source": "data",
             "source-layer": coll_id, "paint": paint}
    if filt is not None:
        layer["filter"] = filt
    return layer


def label(coll_id, prop, size=11, minzoom=10):
    return {"id": "labels", "type": "symbol", "source": "data",
            "source-layer": coll_id, "minzoom": minzoom,
            "layout": {"text-field": ["get", prop],
                       "text-font": ["Noto Sans Regular"],
                       "text-size": size, "text-max-width": 9},
            "paint": {"text-color": INK, "text-halo-color": "#FFFFFF",
                      "text-halo-width": 1.2}}


def zoom_radius(base):
    return ["interpolate", ["linear"], ["zoom"],
            10, base * 0.4, 13, base, 16, base * 2.2]


def recent_cutoff(coll_id, column, days):
    """ISO cutoff `days` back from where the collection's data actually ends.

    Anchored on the data, not on wall-clock now, so the window still holds
    data when a refresh lags. The anchor is capped at build time because
    these feeds carry a few future-dated rows (311 has a single request
    booked three weeks out); an uncapped max would slide the window past
    everything real and paint an empty map.

    The tiles carry these columns as ISO strings ("2026-03-22 11:37:03"),
    which order lexicographically, so the style can compare them directly
    with >= and needs no date support in the expression language.
    """
    import datetime
    import duckdb
    pq = CATALOG / coll_rel(coll_id) / f"{coll_id}.parquet"
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    anchor = duckdb.connect().execute(
        f"SELECT max(CAST({column} AS TIMESTAMP)) FROM read_parquet('{pq}') "
        f"WHERE CAST({column} AS TIMESTAMP) <= TIMESTAMP '{now:%Y-%m-%d %H:%M:%S}'"
    ).fetchone()[0]
    if anchor is None:
        raise RuntimeError(f"{coll_id}: no usable {column} to anchor on")
    return (anchor - datetime.timedelta(days=days)).strftime("%Y-%m-%d")


STYLES = {}  # coll_id -> {filename(no .json): (style_obj, is_default)}


def emit(coll_id, filename, obj, default=False):
    STYLES.setdefault(coll_id, {})[filename] = (obj, default)


# --------------------------------------------------------------------------
# parcels — 134,362 polygons; assessed value, vacancy, year built
# --------------------------------------------------------------------------
ASD = step("AsdTotal", "#eef3f6",
           [1600, "#c6dbe8", 7700, "#8fbdd6", 25600, "#5591b5",
            44400, "#2d6a8e", 91300, DARK])
YEAR = ["step", ["get", "FirstYearBuilt"], "#d9dee1",
        1800, "#4a2d78", 1900, "#7c5295", 1946, "#b085c9",
        1976, "#e0a8e0", 2001, RED]
# VacantLot uses Access-style booleans: -1 true, 0 false
VAC = ["match", ["get", "VacantLot"], 0, LIGHT, -1, RED, GRAY]

emit("parcels", "default", style(
    "parcels", "All parcels",
    "Every parcel in the city: quiet fill with hairline lot lines — the "
    "base reference view of the assessor's parcel layer.",
    [fill("parcels", "#f4f1ea", 0.85, "#b8b2a6"),
     line("parcels", "#8f8878", 0.3, lid="lots")]), default=True)
emit("parcels", "style-assessed-value", style(
    "parcels", "Assessed value",
    "Total assessed value (AsdTotal) in quintile steps — the city's wealth "
    "geography, from north-side disinvestment to the Central West End.",
    [fill("parcels", ASD, 0.8, "#ffffff00")], legend=ASD))
emit("parcels", "style-vacant-lots", style(
    "parcels", "Vacant lots",
    "The assessor's VacantLot flag (23,238 parcels): the vacancy crescent in "
    "red against occupied parcels.",
    [fill("parcels", VAC, 0.75)], legend=VAC))
emit("parcels", "style-year-built", style(
    "parcels", "Year built",
    "FirstYearBuilt in era steps (unknown, pre-1900, 1900-45, 1946-75, "
    "1976-2000, 2001+): the city's growth rings.",
    [fill("parcels", YEAR, 0.8)], legend=YEAR))
CITY_PARCELS = fill("parcels", "#e9ffbe", 1.0, "#6e6e6e")
emit("parcels", "style-city-assessor", style(
    "parcels", "City assessor map",
    "The city's own parcel symbology, extracted from the "
    "PDA/PARCELS_PUBLIC ArcGIS renderer.",
    [CITY_PARCELS]))

# --------------------------------------------------------------------------
# zoning — 126,945 polygons; LAYER = district letter, names from city renderer
# --------------------------------------------------------------------------
ZONE_NAMES = {  # verbatim from the city's ArcGIS renderer labels
    "A": "A Single-Family Residential Dwelling District",
    "B": "B Two-Family Dwelling District",
    "C": "C Multiple-Family Dwelling District",
    "D": "D Multiple-Family Dwelling District",
    "E": "E Multiple-Family Dwelling District",
    "F": "F Neighborhood Commercial District",
    "G": "G Local Commercial and Office District",
    "H": "H Area Commercial District",
    "I": "I Central Business District",
    "J": "J Industrial District",
    "K": "K Unrestricted District",
    "L": "L Jefferson Memorial District",
}
ZONE_COLORS = {
    "A": "#a6c96a", "B": "#7fb356", "C": "#538400", "D": "#3f6600",
    "E": "#2d4a00", "F": "#e9b84e", "G": "#e89d07", "H": "#c97b1d",
    "I": RED, "J": "#7c5295", "K": "#8b6f5e", "L": LIGHTBLUE,
}
ZONE = match("LAYER", ZONE_COLORS)

# parcels carry the same zoning letters on the assessor record
PARCEL_ZONE = match("Zoning", ZONE_COLORS)
emit("parcels", "style-zoning", style(
    "parcels", "Zoning district",
    "Each parcel colored by its zoning letter from the assessor record, "
    "using the city's official district names (A Single-Family through "
    "L Jefferson Memorial).",
    [fill("parcels", PARCEL_ZONE, 0.75, "#ffffff00")], legend=PARCEL_ZONE))
ZGROUP = ["match", ["get", "LAYER"],
          "A", GREEN, "B", GREEN, "C", GREEN, "D", GREEN, "E", GREEN,
          "F", ORANGE, "G", ORANGE, "H", ORANGE,
          "I", RED, "J", "#7c5295", "K", "#8b6f5e", "L", LIGHTBLUE, GRAY]

emit("zoning", "default", style(
    "zoning", "Zoning districts",
    "Parcel-level zoning colored by the twelve district letters, with the "
    "city's official district names (from the city's own map renderer) in "
    "the legend.",
    [fill("zoning", ZONE, 0.75, "#ffffff00")], legend=ZONE), default=True)
emit("zoning", "style-broad-use", style(
    "zoning", "Residential / commercial / industrial",
    "Districts grouped into broad uses: residential A-E green, commercial "
    "F-H orange, Central Business red, Industrial purple, Unrestricted "
    "brown, Jefferson Memorial light blue.",
    [fill("zoning", ZGROUP, 0.7, "#ffffff00")], legend=ZGROUP))
emit("zoning", "style-boundaries", style(
    "zoning", "District boundaries",
    "Zoning outlines only, for overlaying on imagery or the parcel fabric.",
    [line("zoning", DARK, 0.6)]))

# --------------------------------------------------------------------------
# city-trees — 135,241 points; condition, size, species, planting sites
# --------------------------------------------------------------------------
COND = match("CONDITION", {
    "Excellent": "#1a6b1a", "Very Good": "#2e8b2e", "Good": GREEN,
    "Fair": "#c9c93e", "Poor": ORANGE, "Critical": "#d05f27",
    "Dead": RED, "Stump": "#8b6f5e", "N/A": LIGHT})
SIZE_COLOR = step("DBH", "#c8e6c9", [2, "#8fce8f", 6, GREEN, 14, "#2d6a2d", 24, "#0f3d0f"])
PLANT = match("COMMON", {"Vacant": ORANGE}, GREEN)
SPECIES = match("COMMON", {
    "Maple, Red": RED, "Pear, Callery": "#e8c4d8", "Oak, Pin": "#7c5295",
    "Maple, Sugar": ORANGE, "Redbud": "#c98bab", "Linden, Littleleaf": "#4a9d9c",
    "Ash, Green": GREEN, "Ash, White": "#a6c96a", "Vacant": LIGHT})

emit("city-trees", "default", style(
    "city-trees", "Street trees",
    "All 135,241 tree and planting sites managed by Forestry, sized by zoom.",
    [circle("city-trees", GREEN, zoom_radius(2.5), stroke="#FFFFFF")]),
    default=True)
emit("city-trees", "style-condition", style(
    "city-trees", "Tree condition",
    "Forestry's condition rating from Excellent (dark green) through Dead "
    "(red) and Stump (brown); N/A is mostly vacant planting sites.",
    [circle("city-trees", COND, zoom_radius(2.5), stroke="#FFFFFF")],
    legend=COND))
emit("city-trees", "style-size", style(
    "city-trees", "Trunk diameter",
    "DBH (diameter at breast height, inches) in quartile steps 2/6/14/24 — "
    "darker means older, bigger canopy.",
    [circle("city-trees", SIZE_COLOR, zoom_radius(2.5), stroke="#FFFFFF")],
    legend=SIZE_COLOR))
emit("city-trees", "style-planting-sites", style(
    "city-trees", "Vacant planting sites",
    "31,994 sites recorded as Vacant (orange) against existing trees "
    "(green) — where the next street tree could go.",
    [circle("city-trees", PLANT, zoom_radius(2.5))], legend=PLANT))
emit("city-trees", "style-species", style(
    "city-trees", "Common species",
    "The eight most common species; everything else gray. Callery pear and "
    "green ash tell maintenance stories (invasives, emerald ash borer).",
    [circle("city-trees", SPECIES, zoom_radius(2.5))], legend=SPECIES))

# --------------------------------------------------------------------------
# csb-311-requests — 1.48M points since 2008
# --------------------------------------------------------------------------
GROUPS = match("GROUP", {
    "Trash/Debris/Green Waste": "#8b6f5e", "Right of Way Issues": GRAY,
    "Trees": GREEN, "Vehicles": "#7c5295", "Street Lights": ORANGE,
    "Weeds/Grass": "#a6c96a", "Animals": "#c98bab",
    "Street Sign/Painting": LIGHTBLUE}, LIGHT)
# STATUS is written in two cases ("CLOSED" and "Closed", "CANCEL" and
# "Cancel"), which the old match listed as separate branches — so the legend
# showed each state twice and had nothing for the open ones, which all fell
# to the fallback and painted red with no entry to explain them. Upcasing the
# input folds the spellings together; the open states are then enumerated so
# the legend accounts for every colour on the map. Keys are the city's own
# values, upcased, not relabelled. Open states lead, closed and cancelled
# last: the backlog is the point of the style.
OPEN = match_on(["upcase", ["get", "STATUS"]], {
    "NEW": RED,                 # 7,869
    "PENDING": ORANGE,          # 8,001
    "DISPTCH": BLUE,            # 10,564
    "INSPECT": LIGHTBLUE,       # 1,820
    "SCHEDULED": GREEN,         # 750
    "ON HOLD": "#7c5295",       # 113
    "CANCEL": "#cfd6da",        # 82,540
    "CLOSED": LIGHT,            # 1,406,033
}, GRAY)
CALLER = match("CALLERTYPE", {
    "WEB": BLUE, "PHONE": GREEN, "NSO": ORANGE, "INDETERMINATE": LIGHT,
    "TWITTER": LIGHTBLUE, "EMAIL": "#7c5295"}, GRAY)

emit("csb-311-requests", "default", style(
    "csb-311-requests", "311 service requests",
    "1.48 million Citizens' Service Bureau requests since 2008, as a dense "
    "point field.",
    [circle("csb-311-requests", BLUE,
            ["interpolate", ["linear"], ["zoom"], 8, 1.6, 12, 2.2, 16, 4.5],
            opacity=0.75, stroke="#FFFFFF")]), default=True)
emit("csb-311-requests", "style-category", style(
    "csb-311-requests", "Request category",
    "The eight biggest request groups — trash/debris leads with 400k, then "
    "right-of-way, trees, vehicles, street lights.",
    [circle("csb-311-requests", GROUPS, zoom_radius(1.8), opacity=0.6)],
    legend=GROUPS))
emit("csb-311-requests", "style-open", style(
    "csb-311-requests", "Open vs. resolved",
    "Where a request sits in the workflow: new, pending, dispatched, out "
    "for inspection, scheduled or on hold — against the 1.4M already "
    "closed (light) and 83k cancelled (gray). Status spellings vary in "
    "the source and are folded together here.",
    [circle("csb-311-requests", OPEN, zoom_radius(1.8), opacity=0.55)],
    legend=OPEN))
CSB_RECENT = recent_cutoff("csb-311-requests", "DATETIMEINIT", 30)
emit("csb-311-requests", "style-recent", style(
    "csb-311-requests", "Last 30 days",
    f"Only requests opened since {CSB_RECENT}, coloured by category — the "
    "current month of work instead of eighteen years of it. The window is "
    "measured from where the data ends, not from today, so it stays "
    "populated between refreshes; rebuild the styles to move it.",
    [circle("csb-311-requests", GROUPS, zoom_radius(3.0), opacity=0.85,
            stroke="#FFFFFF",
            filt=[">=", ["get", "DATETIMEINIT"], CSB_RECENT])],
    legend=GROUPS))
emit("csb-311-requests", "style-channel", style(
    "csb-311-requests", "Reporting channel",
    "How requests arrive: web vs. phone vs. NSO staff vs. the Twitter era.",
    [circle("csb-311-requests", CALLER, zoom_radius(1.8), opacity=0.55)],
    legend=CALLER))

# --------------------------------------------------------------------------
# streets — 19,858 lines; Class codes, suffix
# --------------------------------------------------------------------------
CLASSW = ["match", ["get", "Class"],
          "A31", 3.0, "A41", 1.2, "A61", 2.0, "A62", 2.0, "A63", 2.0,
          "A73", 2.4, 1.0]
CLASSC = match("Class", {
    "A31": RED, "A41": GRAY, "A61": ORANGE, "A62": ORANGE,
    "A63": ORANGE, "A73": BLUE})
SUFFIX = match("Street_Name_Post_Type", {
    "AVE": BLUE, "ST": RED, "BLVD": ORANGE, "DR": GREEN,
    "PL": "#7c5295", "RD": "#8b6f5e", "LN": "#4a9d9c", "CT": "#c98bab"}, LIGHT)

emit("streets", "default", style(
    "streets", "City streets",
    "The street centerline network, weighted by the source Class code "
    "(arterials heavier).",
    [line("streets", DARK, CLASSW)]), default=True)
emit("streets", "style-class", style(
    "streets", "Street class",
    "The source Class codes as-is (A31 red, A73 blue, A6x orange, A41 local "
    "gray). The city does not publish a decode; codes follow Census "
    "feature-class conventions.",
    [line("streets", CLASSC, CLASSW)], legend=CLASSC))
emit("streets", "style-suffix", style(
    "streets", "Avenue, Street, or Boulevard?",
    "Streets colored by their name suffix — St. Louis's east-west Avenues "
    "vs. north-south Streets grid pattern pops out.",
    [line("streets", SUFFIX, 1.4)], legend=SUFFIX))

# --------------------------------------------------------------------------
# parks — 117 polygons; class, acreage
# --------------------------------------------------------------------------
PCLASS = match("NEW_CLASS", {
    "Neighborhood": GREEN, "Community": "#2e8b2e", "Regional": "#0f5d0f",
    "Mini": "#a6c96a", "Special Use": ORANGE, "Cemetery": "#8b6f5e",
    "Independent": "#4a9d9c", "Commemorative": "#c98bab", "Not City": GRAY})
PSIZE = step("ACRES", "#c8e6c9", [4, "#8fce8f", 14, GREEN, 100, "#0f3d0f"])

emit("parks", "default", style(
    "parks", "City parks",
    "All 117 city parks in park green with labels.",
    [fill("parks", GREEN, 0.6, "#2d4a00"), label("parks", "TEXT_", 11, 11)]),
    default=True)
emit("parks", "style-class", style(
    "parks", "Park classification",
    "The Parks Department's classification: neighborhood, community, "
    "regional, mini, special-use, cemeteries.",
    [fill("parks", PCLASS, 0.7, "#ffffff00")], legend=PCLASS))
emit("parks", "style-size", style(
    "parks", "Park size",
    "Acreage steps (4 / 14 / 100+): Forest Park's 1,293 acres anchors the "
    "dark end.",
    [fill("parks", PSIZE, 0.75, "#ffffff00")], legend=PSIZE))

# --------------------------------------------------------------------------
# neighborhoods — 88 polygons
# --------------------------------------------------------------------------
NBR_NUM = ["step", ["to-number", ["get", "NHD_NUM"]], "#dbe8f0",
           20, "#a8d4e8", 40, "#6ba3c4", 60, "#3d7a9e", 80, DARK]

NBR_FILL = repeat_fill(["get", "NHD_NUM"], 10)
emit("neighborhoods", "default", style(
    "neighborhoods", "Neighborhoods",
    "The 88 official neighborhoods, each tinted from a repeating ten-color "
    "set so adjacent neighborhoods read apart, with name labels. Colors "
    "carry no meaning.",
    [fill("neighborhoods", NBR_FILL, 0.65, "#FFFFFF"),
     line("neighborhoods", "#FFFFFF", 1.2),
     label("neighborhoods", "NHD_NAME", 11, 10)], no_legend=True),
    default=True)
emit("neighborhoods", "style-number", style(
    "neighborhoods", "Neighborhood number",
    "Official neighborhood numbers in steps of 20 — numbering runs roughly "
    "south to north, so the gradient traces the city's geography.",
    [fill("neighborhoods", NBR_NUM, 0.75, "#ffffff"),
     line("neighborhoods", "#FFFFFF", 0.8)], legend=NBR_NUM))
emit("neighborhoods", "style-boundaries", style(
    "neighborhoods", "Boundaries only",
    "Just the lines, for overlays.",
    [line("neighborhoods", BLUE, 2.0)]))

# --------------------------------------------------------------------------
# wards — 14 polygons (2020 redistricting, effective 2023)
# --------------------------------------------------------------------------
def ward_match(get_expr):
    expr = ["match", get_expr]
    for i in range(14):
        expr += [str(i + 1), POLY[i]]
    expr.append(GRAY)
    return expr


def ward_match_bold(get_expr):
    expr = ["match", get_expr]
    for i in range(14):
        expr += [str(i + 1), BOLD[i]]
    expr.append(GRAY)
    return expr


WARD = ward_match_bold(["get", "DISTRICT"])
emit("wards", "default", style(
    "wards", "Wards (2020)",
    "The fourteen wards from 2020 redistricting in bold saturated colors "
    "with heavy dark borders, labeled — deliberately weightier than the "
    "pastel precinct map.",
    [fill("wards", WARD, 0.72, DARK), line("wards", DARK, 2.5),
     label("wards", "NAME", 13, 9)], legend=WARD), default=True)
emit("wards", "style-boundaries", style(
    "wards", "Ward boundaries",
    "Outlines only.", [line("wards", RED, 2.0)]))
emit("wards", "style-subtle", style(
    "wards", "Subtle wards",
    "Light tint for use under other data.",
    [fill("wards", LIGHTBLUE, 0.18, BLUE), line("wards", BLUE, 1.0)]))

# --------------------------------------------------------------------------
# city-boundary — 1 polygon
# --------------------------------------------------------------------------
emit("city-boundary", "default", style(
    "city-boundary", "City boundary",
    "The city limits — St. Louis is an independent city, in no county "
    "since 1876.",
    [line("city-boundary", RED, 2.5)]), default=True)
emit("city-boundary", "style-filled", style(
    "city-boundary", "Filled",
    "Boundary with a light tint.",
    [fill("city-boundary", LIGHTBLUE, 0.2, RED), line("city-boundary", RED, 2.0)]))
emit("city-boundary", "style-dashed", style(
    "city-boundary", "Dashed context line",
    "Dashed outline for basemap-heavy contexts.",
    [line("city-boundary", DARK, 2.0, dash=[3, 2])]))

# --------------------------------------------------------------------------
# city-blocks — 5,857 polygons; historic block numbering
# --------------------------------------------------------------------------
BLOCKNUM = ["step", ["to-number", ["get", "Name"]], "#e3ecf1",
            1000, "#b9d3e2", 2500, "#88b3cd", 4000, "#5591b5", 5500, DARK]
emit("city-blocks", "default", style(
    "city-blocks", "City blocks",
    "Every numbered block as a readable unit: semi-transparent city-blue "
    "fill, white borders, and the block number labeled at high zoom.",
    [fill("city-blocks", "#5b8db0", 0.45, "#FFFFFF"),
     line("city-blocks", "#FFFFFF", 1.0),
     label("city-blocks", "Name", 10, 14)]), default=True)
emit("city-blocks", "style-block-number", style(
    "city-blocks", "Block numbering",
    "Block numbers in steps — numbering began downtown by the river and "
    "grew outward, so the gradient replays the city's expansion.",
    [fill("city-blocks", BLOCKNUM, 0.8, "#FFFFFF")], legend=BLOCKNUM))
emit("city-blocks", "style-by-ward", style(
    "city-blocks", "Blocks by ward (2010)",
    "Blocks tinted by their 2010 ward (WARD10, repeating colors) with "
    "block-number labels — see which ward each block sat in.",
    [fill("city-blocks", repeat_fill(["get", "WARD10"], 10), 0.65, "#FFFFFF"),
     line("city-blocks", "#FFFFFF", 0.6),
     label("city-blocks", "Name", 10, 14)], no_legend=True))
emit("city-blocks", "style-by-precinct", style(
    "city-blocks", "Blocks by precinct (2010)",
    "Blocks tinted by 2010 precinct (PRECINCT10, repeating colors), "
    "labeled with the block number.",
    [fill("city-blocks", repeat_fill(["get", "PRECINCT10"], 12), 0.65, "#FFFFFF"),
     line("city-blocks", "#FFFFFF", 0.6),
     label("city-blocks", "Name", 10, 14)], no_legend=True))
emit("city-blocks", "style-by-census-tract", style(
    "city-blocks", "Blocks by census tract (2010)",
    "Blocks tinted by 2010 census tract (CensTract10, repeating colors), "
    "labeled with the block number.",
    [fill("city-blocks", repeat_fill(["to-number", ["get", "CensTract10"]], 14), 0.65, "#FFFFFF"),
     line("city-blocks", "#FFFFFF", 0.6),
     label("city-blocks", "Name", 10, 14)], no_legend=True))

# --------------------------------------------------------------------------
# police-districts — 6 polygons
# --------------------------------------------------------------------------
PD = match("DISTNO", {"1": CAT[0], "2": CAT[1], "3": CAT[2],
                      "4": CAT[3], "5": CAT[4], "6": CAT[5]})
emit("police-districts", "default", style(
    "police-districts", "Police districts",
    "The six SLMPD districts, one color each, labeled by number.",
    [fill("police-districts", PD, 0.5, "#FFFFFF"),
     line("police-districts", "#FFFFFF", 1.2),
     label("police-districts", "DISTNO", 14, 9)], legend=PD), default=True)
emit("police-districts", "style-boundaries", style(
    "police-districts", "District boundaries",
    "Outlines only.", [line("police-districts", DARK, 2.0)]))
emit("police-districts", "style-subtle", style(
    "police-districts", "Subtle districts",
    "Light tint for underlays.",
    [fill("police-districts", LIGHTBLUE, 0.2, BLUE), line("police-districts", BLUE, 1.0)]))

# --------------------------------------------------------------------------
# election-precincts — 209 polygons; names like "W 8 P 5"
# --------------------------------------------------------------------------
# Precinct names encode the ward: "W 8 P 5" → ward "8". slice/index-of are
# valid style-spec v8 string expressions (MapLibre GL JS and Native).
PRECINCT_WARD = ward_match(
    ["slice", ["get", "name"], 2, ["index-of", " P", ["get", "name"]]])
emit("election-precincts", "default", style(
    "election-precincts", "Precincts by ward",
    "The 209 current voting precincts colored by their ward (from the "
    "precinct name, 'W <ward> P <precinct>'), labeled. Same ward colors as "
    "the wards collection.",
    [fill("election-precincts", PRECINCT_WARD, 0.6, "#FFFFFF"),
     line("election-precincts", "#FFFFFF", 0.8),
     label("election-precincts", "name", 10, 12)], legend=PRECINCT_WARD),
    default=True)
emit("election-precincts", "style-boundaries", style(
    "election-precincts", "Precinct boundaries",
    "Outlines only.", [line("election-precincts", "#7c5295", 1.2)]))
emit("election-precincts", "style-tint", style(
    "election-precincts", "Tinted precincts",
    "Solid light fill for reference.",
    [fill("election-precincts", "#e8e0f0", 0.6, "#7c5295")]))

# --------------------------------------------------------------------------
# historic-districts — 109 polygons; DIS_TYPE
# --------------------------------------------------------------------------
HD = match("DIS_TYPE", {"National": BLUE, "Local": RED,
                        "Certified Local": ORANGE, "Landmark": "#7c5295"})
HD_LOCAL = match("DIS_TYPE", {"National": LIGHT, "Local": RED,
                              "Certified Local": RED, "Landmark": RED})
emit("historic-districts", "default", style(
    "historic-districts", "Historic districts",
    "All 109 districts by designation: National Register (85), Local, "
    "Certified Local, Landmark.",
    [fill("historic-districts", HD, 0.55, "#FFFFFF")], legend=HD),
    default=True)
emit("historic-districts", "style-local-protection", style(
    "historic-districts", "Local protection",
    "Districts with local regulatory teeth (local/certified/landmark) in "
    "red against advisory National Register listings (light).",
    [fill("historic-districts", HD_LOCAL, 0.6, GRAY)], legend=HD_LOCAL))
emit("historic-districts", "style-boundaries", style(
    "historic-districts", "District boundaries",
    "Outlines with labels.",
    [line("historic-districts", "#7c5295", 1.5),
     label("historic-districts", "DISNAME", 10, 12)]))

# --------------------------------------------------------------------------
# tif-districts — 191 polygons; Incentive_Status
# --------------------------------------------------------------------------
TIF = match("Incentive_Status", {
    "Active": GREEN, "Terminated": GRAY, "Retired": LIGHTBLUE,
    "Never Approved": LIGHT, "On Hold": ORANGE, "MODESA": "#7c5295"})
TIF_ACTIVE = match("Incentive_Status", {"Active": RED}, LIGHT)
emit("tif-districts", "default", style(
    "tif-districts", "TIF districts by status",
    "All 191 tax-increment-financing districts: 110 active (green), plus "
    "terminated, retired, never-approved, on-hold, and one MODESA.",
    [fill("tif-districts", TIF, 0.6, "#FFFFFF")], legend=TIF), default=True)
emit("tif-districts", "style-active", style(
    "tif-districts", "Active TIFs",
    "Just the 110 active districts in red — where increment capture is "
    "happening now.",
    [fill("tif-districts", TIF_ACTIVE, 0.6, GRAY)], legend=TIF_ACTIVE))
emit("tif-districts", "style-boundaries", style(
    "tif-districts", "District boundaries",
    "Outlines only.", [line("tif-districts", ORANGE, 1.5)]))

# --------------------------------------------------------------------------
# opportunity-zones — 16 polygons
# --------------------------------------------------------------------------
emit("opportunity-zones", "default", style(
    "opportunity-zones", "Opportunity zones",
    "The 16 federally designated Qualified Opportunity Zone tracts.",
    [fill("opportunity-zones", ORANGE, 0.5, "#b57506"),
     line("opportunity-zones", "#b57506", 1.2)]), default=True)
emit("opportunity-zones", "style-labeled", style(
    "opportunity-zones", "Labeled zones",
    "Zones with their district names.",
    [fill("opportunity-zones", ORANGE, 0.4, "#b57506"),
     label("opportunity-zones", "District_Name", 10, 10)]))
emit("opportunity-zones", "style-boundaries", style(
    "opportunity-zones", "Zone boundaries",
    "Outlines only.", [line("opportunity-zones", ORANGE, 2.0)]))

# --------------------------------------------------------------------------
# community-improvement-districts — 98 polygons; Active flag
# --------------------------------------------------------------------------
CID = match("Active", {"Y": GREEN, "N": GRAY}, LIGHT)
emit("community-improvement-districts", "default", style(
    "community-improvement-districts", "CIDs by status",
    "The 98 community improvement districts: 70 active (green), 21 "
    "inactive (gray), 7 unrecorded (light).",
    [fill("community-improvement-districts", CID, 0.6, "#FFFFFF")],
    legend=CID), default=True)
emit("community-improvement-districts", "style-labeled", style(
    "community-improvement-districts", "Labeled CIDs",
    "Districts with names.",
    [fill("community-improvement-districts", GREEN, 0.4, "#2d4a00"),
     label("community-improvement-districts", "Name", 10, 11)]))
emit("community-improvement-districts", "style-boundaries", style(
    "community-improvement-districts", "District boundaries",
    "Outlines only.", [line("community-improvement-districts", GREEN, 1.5)]))

# --------------------------------------------------------------------------
# special-business-districts — 22 polygons; Active flag
# --------------------------------------------------------------------------
SBD = match("Active", {"Y": BLUE, "N": GRAY}, LIGHT)
emit("special-business-districts", "default", style(
    "special-business-districts", "SBDs by status",
    "The 22 special business districts by active status.",
    [fill("special-business-districts", SBD, 0.6, "#FFFFFF")], legend=SBD),
    default=True)
emit("special-business-districts", "style-labeled", style(
    "special-business-districts", "Labeled SBDs",
    "Districts with names.",
    [fill("special-business-districts", BLUE, 0.4, DARK),
     label("special-business-districts", "Name", 10, 11)]))
emit("special-business-districts", "style-boundaries", style(
    "special-business-districts", "District boundaries",
    "Outlines only.", [line("special-business-districts", BLUE, 1.5)]))

# --------------------------------------------------------------------------
# tax-abated-parcels — 1,440 polygons; abatement years 2001-2025
# --------------------------------------------------------------------------
ABATE_START = step("AbatementStartYear", LIGHT,
                   [2001, "#c6dbe8", 2011, "#8fbdd6", 2016, "#5591b5",
                    2021, DARK])
ABATE_END = step("AbatementEndYear", GRAY, [2026, GREEN])
emit("tax-abated-parcels", "default", style(
    "tax-abated-parcels", "Abatements by start year",
    "1,440 parcels with active real-estate tax abatements, stepped by when "
    "the abatement began (2001-2025).",
    [fill("tax-abated-parcels", ABATE_START, 0.75, "#FFFFFF")],
    legend=ABATE_START), default=True)
emit("tax-abated-parcels", "style-expiring", style(
    "tax-abated-parcels", "Still abated after 2026?",
    "Green where the abatement runs past 2026, gray where it has expired "
    "or expires this year.",
    [fill("tax-abated-parcels", ABATE_END, 0.75, "#FFFFFF")],
    legend=ABATE_END))
emit("tax-abated-parcels", "style-solid", style(
    "tax-abated-parcels", "All abated parcels",
    "Every abated parcel in one color, for overlay on the parcel fabric.",
    [fill("tax-abated-parcels", RED, 0.6, "#FFFFFF")]))

# --------------------------------------------------------------------------
# lra-property — 9,467 polygons; Status / Usage / Property_Source
# --------------------------------------------------------------------------
LRA_STATUS = match("Status", {
    "Available": GREEN, "Greenspace Hold": "#4a9d9c", "CDA Option": ORANGE,
    "Development Hold": ORANGE, "Legal Hold": "#7c5295", "SOLD": LIGHTBLUE,
    "SOLD (RORE)": LIGHTBLUE, "Unavailable": GRAY})
LRA_USE = match("Usage", {
    "Vacant Lot": ORANGE, "vacant lot": ORANGE, "Residential": BLUE,
    "residential": BLUE, "Mixed-Use": "#7c5295", "Commercial": RED,
    "Condo": LIGHTBLUE})
LRA_SRC = match("Property_Source", {
    "Tax Suit": BLUE, "Donations": GREEN, "Donation": GREEN,
    "Tax Sale": ORANGE, "TAX SALE": ORANGE, "CDA": "#7c5295",
    "HUD Donations": "#4a9d9c"})
emit("lra-property", "default", style(
    "lra-property", "LRA inventory by status",
    "The Land Reutilization Authority's 9,467 parcels — the nation's "
    "oldest land bank — mostly Available (green), with holds, options, "
    "and recent sales.",
    [fill("lra-property", LRA_STATUS, 0.7, "#FFFFFF"),
     line("lra-property", LRA_STATUS, 1.2)], legend=LRA_STATUS),
    default=True)
emit("lra-property", "style-usage", style(
    "lra-property", "Lot usage",
    "What sits on each LRA parcel: 8,000 vacant lots (orange) vs. "
    "residential structures (blue), commercial (red), mixed-use (purple).",
    [fill("lra-property", LRA_USE, 0.7, "#FFFFFF")], legend=LRA_USE))
emit("lra-property", "style-source", style(
    "lra-property", "How the LRA got it",
    "Acquisition path: tax foreclosure suits dominate (blue), plus "
    "donations (green), tax sales (orange), CDA transfers (purple).",
    [fill("lra-property", LRA_SRC, 0.7, "#FFFFFF")], legend=LRA_SRC))
emit("lra-property", "style-solid", style(
    "lra-property", "All LRA parcels",
    "One color for overlaying on other data.",
    [fill("lra-property", RED, 0.55, "#FFFFFF")]))


# Fields the ingest renamed on the way into the tiles. The city's renderers
# key on the service's own column names; where the tiles carry the same values
# under a different name, point the renderer at that instead of losing it.
TILE_FIELD_RENAMES = {"lra-property": {"Case_Status": "Status"}}


def tile_fields(coll_id: str) -> set:
    """Attribute names actually present in a collection's PMTiles."""
    p = CATALOG / coll_rel(coll_id) / f"{coll_id}.pmtiles"
    if not p.exists():
        return set()
    try:
        from pmtiles.reader import MmapSource, Reader
    except ImportError:
        return set()
    with open(p, "rb") as f:
        meta = Reader(MmapSource(f)).metadata()
    layers = meta.get("vector_layers") or json.loads(
        meta.get("json", "{}")).get("vector_layers", [])
    return {k for l in layers for k in (l.get("fields") or {})}


def retarget_fields(coll_id: str, s: dict) -> None:
    """Reconcile an extracted renderer with the attributes in the tiles.

    Renamed fields are followed; a field that survives nowhere leaves its
    `match` unmatchable, so every feature would fall to the default color.
    When the renderer paints every class the same anyway (the city does this
    where the categories are informational only), collapse to that one color
    rather than leaving a fake legend behind.
    """
    have = tile_fields(coll_id)
    if not have:
        return
    renames = TILE_FIELD_RENAMES.get(coll_id, {})

    def walk(node):
        if isinstance(node, list):
            if len(node) == 2 and node[0] == "get" and node[1] in renames:
                node[1] = renames[node[1]]
            for x in node:
                walk(x)
        elif isinstance(node, dict):
            for x in node.values():
                walk(x)

    walk(s.get("layers", []))

    def missing(expr):
        return (isinstance(expr, list) and expr and expr[0] == "match"
                and isinstance(expr[1], list) and expr[1][0] == "get"
                and expr[1][1] not in have)

    for layer in list(s.get("layers", [])):
        for prop, expr in list(layer.get("paint", {}).items()):
            if not missing(expr):
                continue
            colors = set(expr[3:-1:2])
            if len(colors) == 1:
                layer["paint"][prop] = colors.pop()
                print(f"  ! {coll_id}: {expr[1][1]} not in tiles; renderer "
                      f"paints one color, collapsed {prop} to a constant")
            else:
                print(f"  ! {coll_id}: {expr[1][1]} not in tiles; {prop} "
                      f"cannot be honored")
    # A legend layer whose expression just collapsed is no longer a legend.
    s["layers"] = [l for l in s["layers"]
                   if not (l["id"].endswith("-legend")
                           and isinstance(l.get("paint", {}).get("fill-color"), str))]


def _esri_symbols(rend: dict):
    """[(value, symbol)] for a simple or uniqueValue polygon renderer.

    `value` is None for a simple renderer, else the field1 value the symbol
    applies to. Both the modern `uniqueValueGroups` shape and the legacy
    `uniqueValueInfos` shape appear across the city's servers.
    """
    if rend.get("type") == "simple":
        return [(None, rend.get("symbol") or {})]
    out = []
    for group in rend.get("uniqueValueGroups") or []:
        for cls in group.get("classes") or []:
            for values in cls.get("values") or []:
                out.append((values[0], cls.get("symbol") or {}))
    for info in rend.get("uniqueValueInfos") or []:
        out.append((info.get("value"), info.get("symbol") or {}))
    return out


def _rgba_hex(color) -> str:
    r, g, b = (color or [0, 0, 0, 0])[:3]
    return f"#{r:02x}{g:02x}{b:02x}"


def rescue_hollow_fill(coll_id: str, s: dict) -> bool:
    """Restate a hollow ESRI polygon symbol's outline as a MapLibre line layer.

    The city draws its boundary layers (wards, ZIP codes, police districts,
    the city limits, some historic districts) as a fully transparent
    `esriSFSSolid` fill plus a colored outline. The extractor keeps the fill
    and drops the outline, and `fill-outline-color` draws nothing at
    `fill-opacity: 0` — so those styles rendered blank. Rebuild the outline
    from the renderer's own colors and widths. Where the fill alpha varies by
    class, restore that too rather than flattening every class to invisible.
    """
    meta = STAGING / "extracts" / coll_id / "layer-metadata.json"
    layers = s.get("layers", [])
    fills = [l for l in layers if l.get("type") == "fill"]
    # Only polygon styles can be blanked this way: a point or line collection's
    # zero-opacity fill is the inert legend layer, and its circles/lines draw
    # perfectly well on their own.
    if not fills or any(l.get("type") != "fill" for l in layers):
        return False
    if any(l.get("paint", {}).get("fill-opacity") != 0.0 for l in fills):
        return False

    if not meta.exists():
        # No renderer metadata kept: fall back to the color the extractor
        # already wrote as the (unrenderable) fill outline.
        outline = fills[0].get("paint", {}).get("fill-outline-color")
        if not isinstance(outline, str):
            return False
        s["layers"].append({
            "id": f"{coll_id}-outline", "type": "line", "source": "data",
            "source-layer": coll_id,
            "paint": {"line-color": outline, "line-width": 1},
        })
        return True

    rend = (json.loads(meta.read_text()).get("drawingInfo") or {}).get("renderer") or {}
    field = rend.get("field1")
    symbols = [(v, sym) for v, sym in _esri_symbols(rend) if sym.get("outline")]
    if not symbols:
        return False

    def by_value(pick, default):
        """Constant when every class agrees, else a match on field1."""
        vals = {v: pick(sym) for v, sym in symbols}
        uniq = set(vals.values())
        if len(uniq) == 1:
            return uniq.pop()
        expr = ["match", ["get", field]]
        for v, got in vals.items():
            expr += [v, got]
        expr.append(default)
        return expr

    s["layers"].append({
        "id": f"{coll_id}-outline", "type": "line", "source": "data",
        "source-layer": coll_id,
        "paint": {
            "line-color": by_value(lambda sym: _rgba_hex(sym["outline"].get("color")), GRAY),
            # ESRI widths are points; MapLibre wants pixels.
            "line-width": by_value(
                lambda sym: round(sym["outline"].get("width", 1) * 4 / 3, 2), 1),
        },
    })
    # Classes the city fills solid should stay filled — only the hollow ones
    # are meant to be invisible.
    alphas = {v: (sym.get("color") or [0, 0, 0, 0])[3] for v, sym in _esri_symbols(rend)}
    if field and any(a for a in alphas.values()):
        expr = ["match", ["get", field]]
        for v, a in alphas.items():
            expr += [v, round(a / 255 * 0.6, 2)]
        expr.append(0)
        fills[0].setdefault("paint", {})["fill-opacity"] = expr
    return True


def renderer_colors(style: dict) -> set:
    """The distinct colours a city renderer actually paints its features.

    Only the data-driven branches and flat paint values of the *visible*
    layers count. Strokes and halos are excluded: a grey dot with a white
    outline is still one colour's worth of information. Fewer than two means
    every feature looks the same, whatever the renderer's category list says.
    """
    out = set()
    for layer in style.get("layers", []):
        if layer.get("paint", {}).get("fill-opacity") == 0:
            continue                      # the inert legend layer
        for prop in ("fill-color", "line-color", "circle-color"):
            v = layer.get("paint", {}).get(prop)
            if isinstance(v, str):
                out.add(v.lower())
            elif isinstance(v, list) and v and v[0] == "match":
                # ["match", input, label, out, label, out, ..., fallback].
                # Count the per-category outputs only. The fallback paints
                # whatever the renderer did not name, so counting it would
                # make a nine-category grey renderer look two-coloured.
                out.update(x.lower() for x in v[3:-1:2]
                           if isinstance(x, str) and x.startswith("#"))
            elif isinstance(v, list) and v and v[0] == "step":
                out.update(x.lower() for x in v[2:] if isinstance(x, str)
                           and x.startswith("#"))
    return out


def normalize_city_renderers(only: set | None = None) -> None:
    """Finish the styles extracted from the city's ArcGIS renderers.

    The extractor writes the renderer's layers but no tile source URL, and
    knows nothing about the browser's legend mechanism. Inject the pmtiles
    source and, for data-driven renderers, the inert legend fill layer.

    Boundary layers (wards, ZIP codes, police districts, the city limits) are
    published by the city as *hollow* polygons: a fully transparent
    `esriSFSSolid` fill plus a colored outline. `fill-outline-color` renders
    nothing when `fill-opacity` is 0, so those styles came out blank. Restate
    the renderer's own outline as a line layer — same color, straight from the
    service, nothing invented.
    """
    for f in sorted(CATALOG.glob("*/*/styles/city-renderer.json")):
        coll_id = f.parent.parent.name
        if only and coll_id not in only:
            continue
        s = json.loads(f.read_text())
        s.setdefault("sources", {}).setdefault("data", {})
        s["sources"]["data"] = {"type": "vector",
                                "url": f"pmtiles://../{coll_id}.pmtiles"}
        s.setdefault("metadata", {}).setdefault(
            "description",
            "The city's own symbology, extracted from the source ArcGIS "
            "renderer.")
        s["name"] = s.get("name") or "City renderer"
        if s["name"] in ("Simple Style", "Categorical Style"):
            s["name"] = "City renderer"

        retarget_fields(coll_id, s)

        def expr(layer, prop):
            v = layer.get("paint", {}).get(prop)
            return v if isinstance(v, list) and v and v[0] in ("match", "step") else None

        legend = None
        for layer in s.get("layers", []):
            layer["source-layer"] = coll_id
            layer.setdefault("source", "data")
            for prop in ("fill-color", "line-color", "circle-color"):
                legend = legend or expr(layer, prop)
        first = s["layers"][0] if s.get("layers") else None
        needs_legend = legend is not None and not (
            first and first.get("type") == "fill" and expr(first, "fill-color"))
        if needs_legend:
            s["layers"] = [{
                "id": f"{coll_id}-legend", "type": "fill", "source": "data",
                "source-layer": coll_id,
                "paint": {"fill-color": legend, "fill-opacity": 0},
            }] + s["layers"]
        rescued = rescue_hollow_fill(coll_id, s)

        # Drop a renderer that tells a reader nothing. The city publishes a
        # single-symbol renderer for most layers, and for schools a nine-way
        # `match` whose every branch is the same grey. Either way the style
        # paints one flat colour and the browser shows no legend, so offering
        # it as a choice beside our own styles is worse than not offering it:
        # the reader picks "City renderer", gets undifferentiated dots, and
        # learns nothing. Our `default` style covers the same ground better.
        # This is not inventing metadata — it is declining to publish a
        # rendering that carries none.
        if len(renderer_colors(s)) < 2:
            f.unlink()
            print(f"– dropped {coll_id}/styles/city-renderer.json "
                  f"(single symbol: no categories, no legend)")
            continue

        f.write_text(json.dumps(s, indent=2) + "\n")
        print(f"✓ normalized {coll_id}/styles/city-renderer.json"
              f"{' (outline rescued)' if rescued else ''}")


def main() -> None:
    # Collection ids on the command line restrict the run to them, the way
    # fetch.py / assemble.py / make_pmtiles.py already do. Without that,
    # adding one collection also re-walks every city renderer in the
    # catalog, and the renderer pass is the one step here that deletes
    # files.
    only = set(sys.argv[1:])
    total = 0
    for coll_id, styles in STYLES.items():
        if only and coll_id not in only:
            continue
        d = CATALOG / coll_rel(coll_id) / "styles"
        if not (CATALOG / coll_rel(coll_id)).exists():
            print(f"✗ no collection dir: {coll_id}")
            continue
        d.mkdir(exist_ok=True)
        defaults = [f for f, (_, dflt) in styles.items() if dflt]
        assert len(defaults) == 1, f"{coll_id}: need exactly 1 default, got {defaults}"
        for fname, (obj, _) in styles.items():
            (d / f"{fname}.json").write_text(json.dumps(obj, indent=2) + "\n")
            total += 1
        print(f"✓ {coll_id}: {len(styles)} styles (default: {defaults[0]})")
    print(f"{total} styles written")
    normalize_city_renderers(only)


# --------------------------------------------------------------------------
# bike-infrastructure — 2,387 lines across five source layers
# --------------------------------------------------------------------------
BIKE_TYPE = match("BikeFacilityType", {
    "Separated Bike Lane": "#0f5d0f", "Buffered Bike Lane": GREEN,
    "Bike Lane": "#7fb356", "Bike Blvd": "#4a9d9c",
    "Multi-Use Path": "#7c5295", "Shared Lane Markings": ORANGE,
    "Shared Lane": "#e2a76f", "Climbing Lane": LIGHTBLUE,
    "Share the Road Sign": GRAY}, "#b0a377")
BIKE_NET = match("source_layer", {
    "Bike Facilities": BLUE, "Brickline Greenway And Hodiamont Trail": RED,
    "Park Paths": GREEN, "Multi Use Path": "#7c5295",
    "Planned And Funded Major Bike Facility Projects": ORANGE})
BIKE_PLANNED = match("source_layer", {
    "Planned And Funded Major Bike Facility Projects": RED}, LIGHT)

emit("bike-infrastructure", "default", style(
    "bike-infrastructure", "Bike facilities by type",
    "Every bike facility colored by the city's own facility types — from "
    "separated and buffered lanes (greens) through paint-only shared-lane "
    "markings (orange). Protection level reads as green-to-orange.",
    [line("bike-infrastructure", BIKE_TYPE, 2.2)], legend=BIKE_TYPE),
    default=True)
emit("bike-infrastructure", "style-network", style(
    "bike-infrastructure", "Network layers",
    "The five source layers: street bike facilities, the Brickline Greenway "
    "and Hodiamont Trail, park paths, multi-use paths, and planned/funded "
    "major projects.",
    [line("bike-infrastructure", BIKE_NET, 2.2)], legend=BIKE_NET))
emit("bike-infrastructure", "style-planned", style(
    "bike-infrastructure", "Planned projects",
    "The nine planned and funded major bike facility projects in red over "
    "the existing network (light).",
    [line("bike-infrastructure", BIKE_PLANNED, 2.4)], legend=BIKE_PLANNED))

# --------------------------------------------------------------------------
# Wave 2 collections (2026-08): AGOL finds + remaining portal datasets
# --------------------------------------------------------------------------

# lead-service-lines — 112,950 address points; domain codes from the service
LSLI_STATUS_LABELS = {  # verbatim ArcGIS domain: code → name
    0: "Unknown", 1: "Lead", 2: "Non-Lead",
    3: "Galvanized Requiring Replacement"}
LSLI_STATUS = match("utilstatus_desc", {
    "Lead": RED, "Galvanized Requiring Replacement": ORANGE,
    "Non-Lead": GREEN, "Unknown": GRAY}, LIGHT)
LSLI_CUST = match("custstatus_desc", {
    "Lead": RED, "Galvanized Requiring Replacement": ORANGE,
    "Non-Lead": GREEN, "Unknown": GRAY}, LIGHT)
# Only the materials the inventory actually records — no Polyethylene or
# Asbestos Cement rows exist in the data.
LSLI_MAT = match("utilmaterial_desc", {
    "Lead": RED, "Galvanized Pipe": ORANGE, "Copper": GREEN,
    "Ductile Iron": "#4a9d9c", "Cast Iron": "#7c5295",
    "Polyvinyl Chloride": LIGHTBLUE, "Brass": "#c98bab",
    "Unknown": GRAY}, LIGHT)
emit("lead-service-lines", "default", style(
    "lead-service-lines", "Utility-side service line status",
    "Every water service line by the utility-side status from the Water "
    "Division's EPA lead inventory: Lead red, Galvanized-requiring-"
    "replacement orange, Non-Lead green, Unknown gray (names decoded "
    "from the service's own coded-value domain).",
    [circle("lead-service-lines", LSLI_STATUS, zoom_radius(2.2),
            stroke="#FFFFFF")], legend=LSLI_STATUS), default=True)
emit("lead-service-lines", "style-customer-side", style(
    "lead-service-lines", "Customer-side status",
    "Same classification for the customer-owned side of each service line.",
    [circle("lead-service-lines", LSLI_CUST, zoom_radius(2.2),
            stroke="#FFFFFF")], legend=LSLI_CUST))
emit("lead-service-lines", "style-material", style(
    "lead-service-lines", "Pipe material",
    "Utility-side pipe material, decoded from the service's own domain: "
    "Lead red, Galvanized orange, Copper green, iron teal/purple, "
    "plastics light, Unknown gray.",
    [circle("lead-service-lines", LSLI_MAT, zoom_radius(2.2))],
    legend=LSLI_MAT))

# market-value-analysis — 314 block groups, MVA clusters A (strongest) - I
MVA = match("MVACluster", {
    "A": "#1a6b1a", "B": "#2e8b2e", "C": "#7fb356", "D": "#c9c93e",
    "E": "#e8c46a", "F": ORANGE, "G": "#d0752e", "H": "#c0392b", "I": "#8b1a1a"})
emit("market-value-analysis", "default", style(
    "market-value-analysis", "MVA cluster",
    "The 2024 Market Value Analysis housing-market clusters, A (strongest "
    "markets, dark green) through I (most distressed, dark red), by census "
    "block group.",
    [fill("market-value-analysis", MVA, 0.72, "#FFFFFF"),
     line("market-value-analysis", "#FFFFFF", 0.8)], legend=MVA), default=True)
MVA_PRICE = step("MSP2123_CA", "#eef3f6",
                 [50000, "#c6dbe8", 100000, "#8fbdd6", 175000, "#5591b5",
                  250000, "#2d6a8e", 350000, DARK])
emit("market-value-analysis", "style-sale-price", style(
    "market-value-analysis", "Median sale price 2021-23",
    "Census-adjusted median sale price (MSP2123_CA) in steps from under "
    "$50k to over $350k.",
    [fill("market-value-analysis", MVA_PRICE, 0.8, "#FFFFFF")],
    legend=MVA_PRICE))
MVA_VAC = step("PVacBuild", "#eef3f6",
               [0.02, "#e8c46a", 0.05, ORANGE, 0.1, "#d0752e", 0.2, RED])
emit("market-value-analysis", "style-vacancy-rate", style(
    "market-value-analysis", "Vacant building share",
    "Share of buildings vacant (PVacBuild) in steps: under 2 percent "
    "through over 20 percent.",
    [fill("market-value-analysis", MVA_VAC, 0.8, "#FFFFFF")],
    legend=MVA_VAC))

# vacancy-composite — 20,694 parcels, Tolemi vacancy classification
VAC_TYPE = match("PROPERTY_T", {"Land": ORANGE, "Structure": RED})
VAC_DEF = match("TOLEMI_DEF", {
    "LRA-Owned Vacant Lot": "#e2a76f",
    "Private Vacant Lot": ORANGE,
    "Northside Regeneration Vacant Lot": "#c9b970",
    "BD Vacant Building Registry - Residential": RED,
    "Structural Condemnation and No Occupancy": "#8b1a1a",
    "LRA-Owned Building": "#c0392b"}, GRAY)
emit("vacancy-composite", "default", style(
    "vacancy-composite", "Vacant land vs structures",
    "SLDC's parcel-level vacancy composite: 13,987 vacant lots (orange) "
    "and 6,707 vacant structures (red).",
    [fill("vacancy-composite", VAC_TYPE, 0.75, "#FFFFFF")],
    legend=VAC_TYPE), default=True)
emit("vacancy-composite", "style-source", style(
    "vacancy-composite", "Vacancy classification",
    "The composite's own top classes: LRA lots, private lots, Northside "
    "Regeneration lots, vacant-building registry, condemnations; smaller "
    "combined classes gray.",
    [fill("vacancy-composite", VAC_DEF, 0.75, "#FFFFFF")], legend=VAC_DEF))
VAC_YEAR = ["step", ["get", "YEAR_BUILT"], "#d9dee1",
            1, "#4a2d78", 1880, "#7c5295", 1900, "#b085c9", 1930, "#e0a8e0",
            1960, RED]
emit("vacancy-composite", "style-year-built", style(
    "vacancy-composite", "Vacant stock by year built",
    "Year built of the vacant stock in era steps; 0 or unknown light gray "
    "— most of the vacancy crescent predates 1930.",
    [fill("vacancy-composite", VAC_YEAR, 0.75, "#FFFFFF")], legend=VAC_YEAR))

# land-use — 11,567 SLUP polygons
# The data's SLUP_LATES codes include OA and RCA (not OGPA/SPCA, which
# never occur); the source publishes codes only, so codes are the labels.
SLUP = match("SLUP_LATES", {
    "NPA": "#a6c96a", "NCA": GREEN, "NDA": "#3f6600", "IPDA": "#7c5295",
    "SMUA": ORANGE, "BIPA": "#e8c46a", "BIDA": "#d0752e", "ROSPDA": "#4a9d9c",
    "OA": "#88b8a3", "RCA": LIGHTBLUE}, GRAY)
emit("land-use", "default", style(
    "land-use", "Strategic land use categories",
    "The Strategic Land Use Plan by its category codes (NPA neighborhood "
    "preservation is the bulk; the source publishes codes only).",
    [fill("land-use", SLUP, 0.72, "#ffffff00")], legend=SLUP), default=True)
SLUP_STATUS = match("Status", {"Original": LIGHT, "Amended": ORANGE,
                               "Amendment": RED})
emit("land-use", "style-amendments", style(
    "land-use", "Plan amendments",
    "Where the 2005 plan has been amended (orange/red) against untouched "
    "Original designations (light).",
    [fill("land-use", SLUP_STATUS, 0.72, "#ffffff00")], legend=SLUP_STATUS))
emit("land-use", "style-boundaries", style(
    "land-use", "Category boundaries",
    "Outlines only.", [line("land-use", DARK, 0.6)]))

# forest-park-trees — 15,450 trees
FP_COND = match("Condition", {
    "Excellent": "#1a6b1a", "Good": GREEN,
    "Fair": "#c9c93e", "Poor": ORANGE, "Critical": "#d05f27",
    "Dead": RED, "Stump": "#8b6f5e"}, LIGHT)
FP_SIZE = step("DBH", "#c8e6c9", [6, "#8fce8f", 15, GREEN, 30, "#2d6a2d"])
emit("forest-park-trees", "default", style(
    "forest-park-trees", "Forest Park trees",
    "All 15,450 inventoried trees in Forest Park, sized by zoom.",
    [circle("forest-park-trees", GREEN, zoom_radius(2.2), stroke="#FFFFFF")]),
    default=True)
emit("forest-park-trees", "style-condition", style(
    "forest-park-trees", "Tree condition",
    "Condition rating from Excellent (dark green) to Dead (red).",
    [circle("forest-park-trees", FP_COND, zoom_radius(2.2),
            stroke="#FFFFFF")], legend=FP_COND))
emit("forest-park-trees", "style-size", style(
    "forest-park-trees", "Trunk diameter",
    "DBH steps at 6, 15, and 30 inches — the park's veteran canopy in "
    "dark green.",
    [circle("forest-park-trees", FP_SIZE, zoom_radius(2.2),
            stroke="#FFFFFF")], legend=FP_SIZE))

# schools — 133 points
# Every USER_School_System value present in the data, counts as of the
# 2026-12-09 extract: Public 66, Charter 31, Parochial 17, Independent 10,
# then five specialty programs of 1-2 schools each, and one NULL. The four
# sectors keep the catalog's usual hues; the specialty programs get hues
# chosen for separation rather than family resemblance, because at one or
# two points apiece a shade-of-blue ramp is indistinguishable on a map.
# The city's own renderer paints all of these a single grey, so it tells a
# reader nothing — see the city-renderer note in make_styles' docstring.
SCHOOLS_SYS = match("USER_School_System", {
    "Public": BLUE,
    "Charter": ORANGE,
    "Parochial": "#7c5295",
    "Independent": "#4a9d9c",
    "Public - Alternative": "#c1121f",
    "Public - College & Career Readiness": "#588157",
    "Public - ESOL": "#e07a5f",
    "Public - Early Childood Center": "#3d5a80",
    "Public - Special Education": "#9c6644"}, GRAY)
emit("schools", "default", style(
    "schools", "City schools",
    "The 133 school locations, labeled.",
    [circle("schools", BLUE, zoom_radius(4), stroke="#FFFFFF"),
     label("schools", "USER_School_Name", 10, 12)]), default=True)
emit("schools", "style-system", style(
    "schools", "By school system",
    "Colored by the source's school-system field.",
    [circle("schools", SCHOOLS_SYS, zoom_radius(4), stroke="#FFFFFF")],
    legend=SCHOOLS_SYS))
emit("schools", "style-plain", style(
    "schools", "Locations only",
    "Unlabeled points for overlays.",
    [circle("schools", DARK, zoom_radius(3.5), stroke="#FFFFFF")]))

# floodplain — 329 FEMA zones
FLOOD = match("FLD_ZONE", {
    "AE": BLUE, "0.2 PCT ANNUAL CHANCE FLOOD HAZARD": LIGHTBLUE,
    "X PROTECTED BY LEVEE": "#4a9d9c"}, GRAY)
emit("floodplain", "default", style(
    "floodplain", "Flood zones",
    "FEMA flood zones: AE 1-percent-annual-chance in blue, 0.2-percent in "
    "light blue, levee-protected X zones teal.",
    [fill("floodplain", FLOOD, 0.55, "#FFFFFF")], legend=FLOOD), default=True)
emit("floodplain", "style-sfha", style(
    "floodplain", "Special flood hazard area",
    "Just the regulatory SFHA (SFHA_TF = T) in blue against the rest.",
    [fill("floodplain", ["match", ["get", "SFHA_TF"], "T", BLUE, LIGHT],
          0.6, "#FFFFFF")],
    legend=["match", ["get", "SFHA_TF"], "T", BLUE, LIGHT]))
emit("floodplain", "style-boundaries", style(
    "floodplain", "Zone boundaries",
    "Outlines only.", [line("floodplain", BLUE, 1.2)]))

# port-authority-district — 1 polygon
emit("port-authority-district", "default", style(
    "port-authority-district", "Port Authority District",
    "The Port Authority District boundary along the Mississippi riverfront.",
    [fill("port-authority-district", "#4a9d9c", 0.4, "#2d6a68"),
     line("port-authority-district", "#2d6a68", 2.0)]), default=True)
emit("port-authority-district", "style-outline", style(
    "port-authority-district", "Outline",
    "Boundary line only.", [line("port-authority-district", "#2d6a68", 2.5)]))
emit("msd-cso-areas", "default", style(
    "msd-cso-areas", "MSD Combined Sewer Overflow Area",
    "The combined-sewer extent of the Metropolitan St. Louis Sewer "
    "District, one polygon selected from Missouri DNR's statewide "
    "CSO_Areas service (the other four features are other Missouri "
    "jurisdictions, not mirrored here).",
    [fill("msd-cso-areas", "#6a4c93", 0.3, "#432a63"),
     line("msd-cso-areas", "#432a63", 2.0)]), default=True)
emit("msd-cso-areas", "style-outline", style(
    "msd-cso-areas", "Outline",
    "Boundary line only.", [line("msd-cso-areas", "#432a63", 2.5)]))
emit("msd-cso-areas", "style-dashed", style(
    "msd-cso-areas", "Dashed context line",
    "For overlay on other layers without obscuring them.",
    [line("msd-cso-areas", "#432a63", 2.0, dash=[3, 2])]))

emit("port-authority-district", "style-dashed", style(
    "port-authority-district", "Dashed context line",
    "Dashed outline for overlays.",
    [line("port-authority-district", "#2d6a68", 2.0, dash=[3, 2])]))

# wards-2010 — the previous 28 wards
W10 = repeat_fill(["get", "Ward"], 14)
emit("wards-2010", "default", style(
    "wards-2010", "Wards (2010)",
    "The 28 aldermanic wards in force 2011-2022, repeating colors, labeled "
    "— the geography most older city datasets (WARD10 columns) reference.",
    [fill("wards-2010", W10, 0.6, "#FFFFFF"), line("wards-2010", "#FFFFFF", 1.0),
     label("wards-2010", "Ward", 11, 10)], no_legend=True), default=True)
emit("wards-2010", "style-boundaries", style(
    "wards-2010", "Ward boundaries",
    "Outlines only.", [line("wards-2010", "#7c5295", 1.6)]))
emit("wards-2010", "style-subtle", style(
    "wards-2010", "Subtle wards",
    "Light tint for underlays.",
    [fill("wards-2010", LIGHT, 0.3, "#7c5295"), line("wards-2010", "#7c5295", 0.8)]))

# siren-locations — 58 outdoor warning sirens
emit("siren-locations", "default", style(
    "siren-locations", "Outdoor warning sirens",
    "The 58 outdoor warning sirens, in alert red.",
    [circle("siren-locations", RED, zoom_radius(7), stroke="#FFFFFF")]),
    default=True)
SIREN_OWNER = ["match", ["get", "PROPERTY_OWNER"],
               "CITY OF ST LOUIS", BLUE, "City of St Louis", BLUE, ORANGE]
emit("siren-locations", "style-ownership", style(
    "siren-locations", "Site ownership",
    "Sirens on city-owned property (blue) vs. other owners (orange).",
    [circle("siren-locations", SIREN_OWNER, zoom_radius(5),
            stroke="#FFFFFF")], legend=SIREN_OWNER))
emit("siren-locations", "style-plain", style(
    "siren-locations", "Locations only",
    "Neutral points for overlays.",
    [circle("siren-locations", DARK, zoom_radius(4), stroke="#FFFFFF")]))

# polling-places — 152 polling centers
# disabledentry is free text naming the accessible entrance ("Door #8 off
# John Ave."), with the literal string 'None' on 88 of 152 centers;
# cityWideVoting is a 0/1 smallint — neither column ever holds Yes/No.
POLL_ACCESS = match("disabledentry", {"None": GRAY}, GREEN)
POLL_CITYWIDE = match("cityWideVoting", {1: BLUE, 0: LIGHT}, LIGHT)
emit("polling-places", "default", style(
    "polling-places", "Polling centers",
    "The 152 polling centers, labeled.",
    [circle("polling-places", "#7c5295", zoom_radius(4.5), stroke="#FFFFFF"),
     label("polling-places", "pollingPlace", 10, 12)]), default=True)
emit("polling-places", "style-accessible", style(
    "polling-places", "Accessible entry",
    "Centers whose record names an accessible entrance (green); gray where "
    "the record reads 'None'.",
    [circle("polling-places", POLL_ACCESS, zoom_radius(4.5),
            stroke="#FFFFFF")], legend=POLL_ACCESS))
emit("polling-places", "style-citywide", style(
    "polling-places", "Citywide voting sites",
    "Centers where any city voter can vote (1, blue) against precinct-bound "
    "sites (0, light); the source records the flag as 0/1.",
    [circle("polling-places", POLL_CITYWIDE, zoom_radius(4.5),
            stroke="#FFFFFF")], legend=POLL_CITYWIDE))

# tornado-damage-2025 — NWS damage path + 286 survey points
TORN_EF = ["match", ["get", "efscale"],
           "EF0", "#c9c93e", "EF1", ORANGE, "EF2", "#d0752e", "EF3", RED,
           "EF4", "#8b1a1a", GRAY]
emit("tornado-damage-2025", "default", style(
    "tornado-damage-2025", "Damage survey",
    "The NWS damage-assessment record of the May 16, 2025 tornado: the "
    "damage path with 286 surveyed damage points colored by EF-scale "
    "rating.",
    [fill("tornado-damage-2025", "#e8c46a", 0.25, "#b57506"),
     line("tornado-damage-2025", "#b57506", 1.5),
     circle("tornado-damage-2025", TORN_EF, zoom_radius(3.5),
            stroke="#FFFFFF")], legend=TORN_EF), default=True)
TORN_LAYER = match("source_layer", {
    "Nws Dat Damage Paths": ORANGE, "Nws Dat Damage Pnts": RED})
emit("tornado-damage-2025", "style-layers", style(
    "tornado-damage-2025", "Path vs points",
    "The damage path polygon (orange) and the individual survey points "
    "(red).",
    [fill("tornado-damage-2025", "#e8c46a", 0.3, "#b57506"),
     circle("tornado-damage-2025", RED, zoom_radius(3))], legend=TORN_LAYER))
emit("tornado-damage-2025", "style-path", style(
    "tornado-damage-2025", "Damage path",
    "The tornado track alone.",
    [fill("tornado-damage-2025", ORANGE, 0.35, "#b57506"),
     line("tornado-damage-2025", "#b57506", 2.0)]))

# flood-controls — 42 floodwall segments + 29 closure points
FLOODC = match("source_layer", {
    "Stlouis Gis Floodwall": BLUE, "Streets Dbo Flood Control": RED})
emit("flood-controls", "default", style(
    "flood-controls", "Floodwall and closures",
    "The riverfront floodwall (blue lines) with its 29 closure structures "
    "(red points).",
    [line("flood-controls", BLUE, 2.5),
     circle("flood-controls", RED, zoom_radius(4), stroke="#FFFFFF")],
    legend=FLOODC), default=True)
FLOOD_STAGE = ["step", ["to-number", ["get", "FLOOD_STAGE"]], GRAY,
               1, GREEN, 30, "#c9c93e", 38, ORANGE, 46, RED]
emit("flood-controls", "style-closing-stage", style(
    "flood-controls", "Closure flood stage",
    "Closure structures stepped by the river stage at which they close "
    "(feet on the St. Louis gage).",
    [circle("flood-controls", FLOOD_STAGE, zoom_radius(4.5),
            stroke="#FFFFFF"), line("flood-controls", LIGHT, 1.5)],
    legend=FLOOD_STAGE))
emit("flood-controls", "style-plain", style(
    "flood-controls", "Structures only",
    "Neutral rendering for overlays.",
    [line("flood-controls", DARK, 2.0),
     circle("flood-controls", DARK, zoom_radius(3.5))]))

# neighborhood-organizations — 103 org boundaries (2020 snapshot)
ORG_ACTIVE = match("active", {"Yes": GREEN, "No": RED, "Unknown": GRAY}, LIGHT)
ORG_501 = match("F501c3", {"Yes": BLUE, "No": ORANGE}, GRAY)
emit("neighborhood-organizations", "default", style(
    "neighborhood-organizations", "Organizations by activity",
    "The 103 neighborhood organizations as of the 2020 export: active "
    "(green), inactive (red), unknown (gray).",
    [fill("neighborhood-organizations", ORG_ACTIVE, 0.55, "#FFFFFF"),
     label("neighborhood-organizations", "labelForMap", 10, 12)],
    legend=ORG_ACTIVE), default=True)
emit("neighborhood-organizations", "style-501c3", style(
    "neighborhood-organizations", "501(c)(3) status",
    "Organizations with nonprofit status (blue) vs. without (orange).",
    [fill("neighborhood-organizations", ORG_501, 0.55, "#FFFFFF")],
    legend=ORG_501))
emit("neighborhood-organizations", "style-boundaries", style(
    "neighborhood-organizations", "Coverage boundaries",
    "Outlines only.", [line("neighborhood-organizations", "#7c5295", 1.4)]))

# --------------------------------------------------------------------------
# Wave 3 (2026-08): joined-PMTiles tabular collections + animal bites
# The tabular collections keep non-geo parquet as their data asset; these
# styles drive the join-materialized PMTiles (tools/make_joined_pmtiles.py).
# --------------------------------------------------------------------------

PERMIT_YEAR = ["step", ["get", "PERMIT_YEAR"], LIGHT,
               1990, "#c6dbe8", 2000, "#8fbdd6", 2010, "#5591b5",
               2015, "#2d6a8e", 2020, DARK]
PERMIT_RECENT = ["step", ["get", "PERMIT_YEAR"], LIGHT, 2020, RED]

def permit_styles(cid, what):
    emit(cid, "default", style(
        cid, f"{what} by year",
        f"Parcels with {what.lower()}, stepped by permit year (joined to "
        "the parcels layer on HANDLE; a parcel appears once per permit).",
        [fill(cid, PERMIT_YEAR, 0.7, "#ffffff00")], legend=PERMIT_YEAR),
        default=True)
    emit(cid, "style-recent", style(
        cid, "Permits since 2020",
        "Parcels with activity since 2020 in red against the older record.",
        [fill(cid, PERMIT_RECENT, 0.7, "#ffffff00")], legend=PERMIT_RECENT))
    emit(cid, "style-solid", style(
        cid, "All permitted parcels",
        "Every joined parcel in one color, for overlays.",
        [fill(cid, BLUE, 0.55, "#ffffff00")]))

permit_styles("electrical-permits", "Electrical permits")
permit_styles("mechanical-permits", "Mechanical permits")
permit_styles("plumbing-permits", "Plumbing permits")
permit_styles("occupancy-permits", "Occupancy permits")
permit_styles("demolition-permits", "Demolition permits")

# --------------------------------------------------------------------------
# demolition-permits — live stlcitypermits.com snapshot, joined to parcels.
# The permit_styles() call above reuses the year-stepped legend with
# CurrentResultDate standing in for ISSUEDATE; this status-colored view adds
# the thing the other permit families don't carry: where a demolition
# currently sits in the pipeline.
# --------------------------------------------------------------------------
DEMO_STATUS = match("CurrentResult", {
    "Draft": GRAY, "Pending Application": "#e2a76f",
    "Pending Approval": ORANGE, "Issued": RED, "Canceled": "#9aa3a8"})
emit("demolition-permits", "style-status", style(
    "demolition-permits", "Current status",
    "Parcels with a pending or recently resolved demolition application, "
    "colored by status in the city's permit-tracking system — this feed is "
    "a live snapshot, not a historical log.",
    [fill("demolition-permits", DEMO_STATUS, 0.75, "#ffffff00")],
    legend=DEMO_STATUS))

# --------------------------------------------------------------------------
# building-permits — the portal's own by-neighborhood dashboard totals,
# scraped verbatim (no row-level data exists for this dataset) and joined
# to the neighborhoods collection. Same shape as street-permits' choropleth.
# --------------------------------------------------------------------------
BUILDING_N = step("TotalNumber", "#eef3f6",
                  [50, "#c6dbe8", 150, "#8fbdd6", 400, "#5591b5", 1000, DARK])
BUILDING_VALUE = step("TotalValue", "#eef3f6",
                      [5000000, "#c6dbe8", 20000000, "#8fbdd6",
                       50000000, "#2d6a8e", 150000000, DARK], to_number=True)
BUILDING_DAYS = step("AvgDaysToIssue", "#eef3f6",
                     [14, "#fee8c8", 21, "#fdbb84", 37, "#e34a33", 60, "#990000"],
                     to_number=True)
emit("building-permits", "default", style(
    "building-permits", "Building permits by neighborhood",
    "Building permits aggregated to neighborhoods — the portal's only "
    "distribution for this dataset is this pre-aggregated dashboard table, "
    "scraped verbatim: total permit count per neighborhood, 2021-2026.",
    [fill("building-permits", BUILDING_N, 0.75, "#FFFFFF"),
     line("building-permits", "#FFFFFF", 0.8)], legend=BUILDING_N),
    default=True)
emit("building-permits", "style-value", style(
    "building-permits", "Total permit value",
    "Total dollar value of building permits per neighborhood, 2021-2026 — "
    "the tornado corridor's share of the city's rebuilding spend reads "
    "clearly here even in this aggregate view.",
    [fill("building-permits", BUILDING_VALUE, 0.75, "#FFFFFF"),
     line("building-permits", "#FFFFFF", 0.8)], legend=BUILDING_VALUE))
emit("building-permits", "style-days-to-issue", style(
    "building-permits", "Average days to issue",
    "Average days from application to issuance per neighborhood — yellow "
    "(fast) to dark red (slow), light to heavy review/inspection load.",
    [fill("building-permits", BUILDING_DAYS, 0.75, "#FFFFFF"),
     line("building-permits", "#FFFFFF", 0.8)], legend=BUILDING_DAYS))
emit("building-permits", "style-solid", style(
    "building-permits", "Covered neighborhoods",
    "Every neighborhood with a building-permit total in the dashboard.",
    [fill("building-permits", LIGHTBLUE, 0.4, BLUE)]))

# --------------------------------------------------------------------------
# building-inspections / housing-conservation-inspections — live
# stlcitypermits.com snapshots (rolling ~30-day window, see AGENTS.md),
# joined to parcels on ProjectHandle -> HANDLE. Same shape as
# demolition-permits above: current-status choropleth.
# --------------------------------------------------------------------------
INSPECTION_STATUS = match("CurrentResult", {
    "": GRAY,
    "Violation Letter": ORANGE,
    "Notice to Secure": "#e2a76f",
    "Structural Condemnation": RED,
    "Condemned for Occupancy": RED,
    "Abated": GREEN,
    "Complied": GREEN,
    "Closed : User Error": GREEN,
    "Certificate Issued": GREEN,
    "Certificate Issued w/Minor Violations": "#8fbdd6",
    "Certificate Denial Letter - Major Violations": RED,
    "Abandoned": "#9aa3a8",
})

def inspection_styles(cid, what):
    emit(cid, "default", style(
        cid, f"{what} by current status",
        f"Parcels with a {what.lower()} in this rolling ~30-day feed, "
        "colored by the city's current status for it (joined to the "
        "parcels layer on HANDLE; a parcel appears once per inspection "
        "record) — not a historical log.",
        [fill(cid, INSPECTION_STATUS, 0.75, "#ffffff00")],
        legend=INSPECTION_STATUS), default=True)
    emit(cid, "style-solid", style(
        cid, "All inspected parcels",
        "Every joined parcel in one color, for overlays.",
        [fill(cid, BLUE, 0.55, "#ffffff00")]))

inspection_styles("building-inspections", "complaint-based inspection")
inspection_styles("housing-conservation-inspections",
                  "housing conservation inspection")

# --------------------------------------------------------------------------
# vacant-buildings — the Building Division's own per-parcel registry
# (GetVacantBuildingOverview, see sources.py), joined to parcels on
# ParcelHandle -> HANDLE. Unlike the inspections above this is NOT a
# rolling window: every parcel ever on the list, so these choropleths
# reflect cumulative violations/fees, not recent activity.
# --------------------------------------------------------------------------
VACANT_UNPD = step("unpd", "#eef3f6",
                   [1, "#fee8c8", 500, "#fdbb84", 2000, "#e34a33",
                    5000, "#990000"], to_number=True)
VACANT_VMAJ = step("vmaj", "#eef3f6",
                   [1, "#c6dbe8", 3, "#8fbdd6", 8, "#5591b5", 20, DARK],
                   to_number=True)
emit("vacant-buildings", "default", style(
    "vacant-buildings", "Unpaid fees and fines",
    "Vacant buildings joined to their parcel, stepped by the unpaid "
    "balance the source API records against the property (undocumented "
    "field, inferred meaning — see AGENTS.md).",
    [fill("vacant-buildings", VACANT_UNPD, 0.75, "#ffffff00")],
    legend=VACANT_UNPD), default=True)
emit("vacant-buildings", "style-violations", style(
    "vacant-buildings", "Major violations",
    "Stepped by the count of major violations recorded against the "
    "property (undocumented field, inferred meaning — see AGENTS.md).",
    [fill("vacant-buildings", VACANT_VMAJ, 0.75, "#ffffff00")],
    legend=VACANT_VMAJ))
emit("vacant-buildings", "style-solid", style(
    "vacant-buildings", "All listed parcels",
    "Every parcel on the Building Division's vacant-buildings list, one "
    "color, for overlays.",
    [fill("vacant-buildings", BLUE, 0.55, "#ffffff00")]))

TAX_ASD = step("AsdTotal", "#eef3f6",
               [1600, "#c6dbe8", 7700, "#8fbdd6", 25600, "#5591b5",
                44400, "#2d6a8e", 91300, DARK])
TAX_LAND = step("AsdLand", "#eef3f6",
                [500, "#d9f0d3", 2000, "#a6dba0", 5000, "#5aae61",
                 15000, "#1b7837"])
emit("property-taxes", "default", style(
    "property-taxes", "Assessed total",
    "The assessor's tax roll joined to parcel geometry: total assessed "
    "value in quintile steps.",
    [fill("property-taxes", TAX_ASD, 0.8, "#ffffff00")], legend=TAX_ASD),
    default=True)
emit("property-taxes", "style-land-value", style(
    "property-taxes", "Assessed land value",
    "Land-only assessed value (AsdLand) in steps — land value geography "
    "without improvements.",
    [fill("property-taxes", TAX_LAND, 0.8, "#ffffff00")], legend=TAX_LAND))
emit("property-taxes", "style-solid", style(
    "property-taxes", "Tax roll parcels",
    "Every joined parcel in one color.",
    [fill("property-taxes", BLUE, 0.5, "#ffffff00")]))

SALE_PRICE = step("SalePrice", "#eef3f6",
                  [10000, "#c6dbe8", 60000, "#8fbdd6", 150000, "#5591b5",
                   300000, "#2d6a8e", 600000, DARK])
SALE_YEAR = ["step", ["get", "SALE_YEAR"], LIGHT,
             1990, "#c6dbe8", 2000, "#8fbdd6", 2010, "#5591b5", 2020, RED]
emit("property-sales", "default", style(
    "property-sales", "Sale price",
    "Recorded sales joined to parcel geometry, stepped by sale price; a "
    "parcel appears once per sale.",
    [fill("property-sales", SALE_PRICE, 0.75, "#ffffff00")],
    legend=SALE_PRICE), default=True)
emit("property-sales", "style-year", style(
    "property-sales", "Sale year",
    "Sales stepped by decade, 2020s in red.",
    [fill("property-sales", SALE_YEAR, 0.75, "#ffffff00")], legend=SALE_YEAR))
PPSF = step("PricePerSqFt", "#eef3f6",
            [1, "#c6dbe8", 4, "#8fbdd6", 10, "#5591b5", 25, "#2d6a8e",
             60, DARK], to_number=True)
emit("property-sales", "style-price-per-sqft", style(
    "property-sales", "Price per square foot",
    "Sale price divided by the parcel's lot area — the cleanest way to "
    "compare land value across parcel sizes (steps at $1, $4, $10, $25, "
    "$60 per sq ft of lot).",
    [fill("property-sales", PPSF, 0.78, "#ffffff00")], legend=PPSF))
emit("property-sales", "style-solid", style(
    "property-sales", "All sold parcels",
    "Every parcel with a recorded sale.",
    [fill("property-sales", GREEN, 0.5, "#ffffff00")]))

STREET_N = step("n_permits", "#eef3f6",
                [50, "#c6dbe8", 250, "#8fbdd6", 750, "#5591b5", 1500, DARK])
emit("street-permits", "default", style(
    "street-permits", "Street permits by neighborhood",
    "Street-permit records aggregated to neighborhoods (the source lists "
    "neighborhood names, not parcels): count of permits per neighborhood.",
    [fill("street-permits", STREET_N, 0.75, "#FFFFFF"),
     line("street-permits", "#FFFFFF", 0.8)], legend=STREET_N), default=True)
emit("street-permits", "style-boundaries", style(
    "street-permits", "Neighborhood outlines",
    "Outlines only.", [line("street-permits", BLUE, 1.2)]))
emit("street-permits", "style-solid", style(
    "street-permits", "Covered neighborhoods",
    "Neighborhoods with any street permit.",
    [fill("street-permits", LIGHTBLUE, 0.4, BLUE)]))

TURNOUT = ["step", ["get", "Turnout_Percentage"], "#f5e6e6",
           30, "#e8c4c4", 45, "#c98b8b", 55, "#8b3a3a", 65, "#5a1a1a"]
REGV = step("Registered_Voters", "#eef3f6",
            [500, "#c6dbe8", 1000, "#8fbdd6", 1500, "#5591b5", 2000, DARK])
emit("election-results-nov-2024", "default", style(
    "election-results-nov-2024", "Turnout by precinct",
    "November 2024 general election turnout percentage by precinct "
    "(precinct-level summary of the vote-totals table, joined to precinct "
    "geometry).",
    [fill("election-results-nov-2024", TURNOUT, 0.78, "#FFFFFF"),
     line("election-results-nov-2024", "#FFFFFF", 0.6)], legend=TURNOUT),
    default=True)
PRES_SHARE = ["step", ["get", "Pres_Dem_TwoPartyShare"], "#8b1a1a",
              0.5, "#e8c4c4", 0.7, "#a8c4e0", 0.85, "#4575b4", 0.95, "#1a3a6b"]
emit("election-results-nov-2024", "style-presidential", style(
    "election-results-nov-2024", "Presidential two-party share",
    "Harris share of the two-party presidential vote by precinct (Harris "
    "and Trump votes only; steps at 50, 70, 85, and 95 percent — red "
    "below 50).",
    [fill("election-results-nov-2024", PRES_SHARE, 0.8, "#FFFFFF"),
     line("election-results-nov-2024", "#FFFFFF", 0.6)], legend=PRES_SHARE))
emit("election-results-nov-2024", "style-registered", style(
    "election-results-nov-2024", "Registered voters",
    "Registered voters per precinct in steps.",
    [fill("election-results-nov-2024", REGV, 0.78, "#FFFFFF")], legend=REGV))
emit("election-results-nov-2024", "style-ballots", style(
    "election-results-nov-2024", "Ballots cast",
    "Ballots cast per precinct.",
    [fill("election-results-nov-2024",
          step("Ballots_Cast", "#eef3f6",
               [300, "#c6dbe8", 600, "#8fbdd6", 900, "#5591b5", 1200, DARK]),
          0.78, "#FFFFFF")],
    legend=step("Ballots_Cast", "#eef3f6",
                [300, "#c6dbe8", 600, "#8fbdd6", 900, "#5591b5", 1200, DARK])))

BITES = match("ANIMAL_TYPE", {
    "Dog": "#8b3a2e", "dog": "#8b3a2e", "small dog": "#8b3a2e",
    "Cat": ORANGE, "Wildlife": GREEN,
    "Unknown or not provided": GRAY}, GRAY)
emit("animal-bites", "default", style(
    "animal-bites", "Animal bites",
    "Reported animal bites since 2008 as points (Web-Mercator coordinates "
    "in the source, reprojected).",
    [circle("animal-bites", "#8b3a2e", zoom_radius(2.6), stroke="#FFFFFF")]),
    default=True)
emit("animal-bites", "style-animal", style(
    "animal-bites", "By animal",
    "Dogs (brown, 5,300+), cats (orange), wildlife (green), unknown gray.",
    [circle("animal-bites", BITES, zoom_radius(2.6), stroke="#FFFFFF")],
    legend=BITES))
emit("animal-bites", "style-plain", style(
    "animal-bites", "Locations only",
    "Neutral points for overlays.",
    [circle("animal-bites", DARK, zoom_radius(2.2))]))

# --------------------------------------------------------------------------
# Final wave (2026-08): parcels history, crime, sweep picks
# --------------------------------------------------------------------------

ERA = match("era", {"1997": "#4a2d78", "2000": "#7c5295", "2005": "#b085c9",
                    "2010": "#5591b5", "2015": "#2d6a8e",
                    "2016-2020": DARK}, LIGHT)
emit("parcels-history", "default", style(
    "parcels-history", "Parcels by era",
    "Five-year snapshots of the city's parcel boundaries (the map shows "
    "1997, 2000, 2005, 2010, 2015, and 2016-2020; the full Parquet holds "
    "every yearly snapshot, 3.1M rows).",
    [line("parcels-history", ERA, 0.5)], legend=ERA), default=True)
emit("parcels-history", "style-1997", style(
    "parcels-history", "Parcels in 1997",
    "The oldest snapshot alone — compare against the current parcels "
    "collection to see consolidation and demolition.",
    [line("parcels-history",
          ["match", ["get", "era"], "1997", "#4a2d78", "#00000000"], 0.7)],
    legend=["match", ["get", "era"], "1997", "#4a2d78", "#00000000"]))
emit("parcels-history", "style-2020", style(
    "parcels-history", "Parcels in 2016-2020",
    "The newest snapshot in the archive (published as a single 2016-2020 "
    "era file).",
    [line("parcels-history",
          ["match", ["get", "era"], "2016-2020", DARK, "#00000000"], 0.7)],
    legend=["match", ["get", "era"], "2016-2020", DARK, "#00000000"]))

HIST_ZONE_1997 = ["case",
    ["==", ["get", "era"], "1997"],
    match("ZONING1", ZONE_COLORS), "#00000000"]
emit("parcels-history", "style-zoning-1997", style(
    "parcels-history", "Zoning in 1997",
    "Each 1997 parcel filled by its zoning letter — compare with the "
    "current parcels collection's zoning view to see three decades of "
    "rezoning.",
    [fill("parcels-history", HIST_ZONE_1997, 0.75, "#ffffff00")],
    legend=match("ZONING1", ZONE_COLORS)))

CRIME_AGAINST = match("CrimeAgainst", {
    "Person": RED, "Property": ORANGE, "Society": "#7c5295",
    "Unspecified": GRAY, "NULL": LIGHT}, LIGHT)
CRIME_CAT = match("NIBRSCategory", {
    "Destruction/Damage/Vandalism of Property": ORANGE,
    "Weapons Law Violations": "#7c5295",
    "Motor Vehicle Theft": "#b5651d",
    "Aggravated Assault": RED,
    "Theft From Motor Vehicle": "#e2a76f",
    "Simple Assault": "#d98d8d",
    "All Other Larceny": "#c9b970",
    "All Other Offenses": GRAY}, LIGHT)
CRIME_GUN = match("FirearmUsed", {"Yes": RED, "No": LIGHT}, GRAY)
emit("crime", "default", style(
    "crime", "Crime against person / property / society",
    "367k NIBRS incidents since 2021, colored by the crime-against "
    "classification: person red, property orange, society purple.",
    [circle("crime", CRIME_AGAINST,
            ["interpolate", ["linear"], ["zoom"], 9, 1.4, 12, 2.2, 16, 4.5],
            opacity=0.65, stroke="#FFFFFF")], legend=CRIME_AGAINST),
    default=True)
emit("crime", "style-category", style(
    "crime", "Offense category",
    "The eight largest NIBRS categories; everything else light gray.",
    [circle("crime", CRIME_CAT,
            ["interpolate", ["linear"], ["zoom"], 9, 1.4, 12, 2.2, 16, 4.5],
            opacity=0.65)], legend=CRIME_CAT))
CRIME_RECENT = recent_cutoff("crime", "IncidentDate", 30)
emit("crime", "style-recent", style(
    "crime", "Last 30 days",
    f"Only incidents on or after {CRIME_RECENT}, coloured by the "
    "crime-against classification — the current month rather than the whole "
    "archive. The window is measured from where the data ends, not from "
    "today, so it stays populated between refreshes; rebuild the styles to "
    "move it. SLMPD posts one CSV a month, so the newest month arrives in "
    "a block.",
    [circle("crime", CRIME_AGAINST,
            ["interpolate", ["linear"], ["zoom"], 9, 2.4, 12, 3.6, 16, 7.0],
            opacity=0.85, stroke="#FFFFFF",
            filt=[">=", ["get", "IncidentDate"], CRIME_RECENT])],
    legend=CRIME_AGAINST))
emit("crime", "style-firearm", style(
    "crime", "Firearm involved",
    "Incidents where a firearm was used, in red.",
    [circle("crime", CRIME_GUN,
            ["interpolate", ["linear"], ["zoom"], 9, 1.4, 12, 2.2, 16, 4.5],
            opacity=0.6)], legend=CRIME_GUN))

LEVEL_COLORS = {
    "elementary": BLUE, "middle": ORANGE, "high": RED,
    "combined": "#7c5295", "prekindergarten": LIGHTBLUE, "other": GRAY}
AREA_SCHOOLS_LEVEL = match("level", LEVEL_COLORS, GRAY)
AREA_SCHOOLS_TYPE = match("type", {"public": BLUE, "private": RED}, GRAY)
emit("area-schools", "default", style(
    "area-schools", "Schools by level",
    "533 public + private K-12 schools in St. Louis city and county, "
    "colored by grade level: elementary blue, middle orange, high red, "
    "combined (K-8, PK-12, etc.) purple, prekindergarten-only light blue. "
    "Combined is common among private schools — many parochial K-8s.",
    [circle("area-schools", AREA_SCHOOLS_LEVEL,
            ["interpolate", ["linear"], ["zoom"], 9, 2.5, 12, 4, 16, 7],
            opacity=0.8, stroke="#FFFFFF")], legend=AREA_SCHOOLS_LEVEL),
    default=True)
emit("area-schools", "style-type", style(
    "area-schools", "Public vs. private",
    "Every school colored by operator type: public blue, private red.",
    [circle("area-schools", AREA_SCHOOLS_TYPE,
            ["interpolate", ["linear"], ["zoom"], 9, 2.5, 12, 4, 16, 7],
            opacity=0.8, stroke="#FFFFFF")], legend=AREA_SCHOOLS_TYPE))
emit("area-schools", "style-public", style(
    "area-schools", "Public schools by level",
    "Public schools only (379 of 533), colored by grade level — the NCES "
    "Common Core of Data universe the city's own `schools` layer does not "
    "carry a level for.",
    [circle("area-schools", AREA_SCHOOLS_LEVEL,
            ["interpolate", ["linear"], ["zoom"], 9, 2.5, 12, 4, 16, 7],
            opacity=0.8, stroke="#FFFFFF", filt=["==", ["get", "type"], "public"])],
    legend=AREA_SCHOOLS_LEVEL))
emit("area-schools", "style-private", style(
    "area-schools", "Private schools by level",
    "Private schools only (154 of 533), colored by grade level — most are "
    "'combined' (106 of 154): parochial schools spanning kindergarten "
    "through 8th grade or beyond are the norm here, not the exception.",
    [circle("area-schools", AREA_SCHOOLS_LEVEL,
            ["interpolate", ["linear"], ["zoom"], 9, 2.5, 12, 4, 16, 7],
            opacity=0.8, stroke="#FFFFFF", filt=["==", ["get", "type"], "private"])],
    legend=AREA_SCHOOLS_LEVEL))

LANDMARK = match("SITE_TYPE", {
    "NR_SITE": BLUE, "CLM_SITE": RED, "NLM_SITE": "#7c5295"}, GRAY)
emit("historic-landmarks", "default", style(
    "historic-landmarks", "Historic sites",
    "512 historic sites: National Register (blue), City Landmarks (red), "
    "National Landmarks (purple) — codes from the source layer.",
    [circle("historic-landmarks", LANDMARK, zoom_radius(4),
            stroke="#FFFFFF")], legend=LANDMARK), default=True)
emit("historic-landmarks", "style-plain", style(
    "historic-landmarks", "Locations only",
    "Neutral points for overlays.",
    [circle("historic-landmarks", "#7c5295", zoom_radius(3.5))]))
emit("historic-landmarks", "style-national-register", style(
    "historic-landmarks", "National Register sites",
    "Just the NR-listed sites.",
    [circle("historic-landmarks",
            ["match", ["get", "SITE_TYPE"], "NR_SITE", BLUE, "#00000000"],
            zoom_radius(4))],
    legend=["match", ["get", "SITE_TYPE"], "NR_SITE", BLUE, "#00000000"]))

# The 5-digit code lives in ZCTA (and, identically, NAME — which is what the
# city's own labelingInfo uses). There is no ZIP column.
emit("zip-codes", "default", style(
    "zip-codes", "ZIP codes labeled",
    "The 30 ZIP code areas touching the city, each labeled with its code.",
    [fill("zip-codes", LIGHTBLUE, 0.35, DARK),
     line("zip-codes", DARK, 1.2),
     label("zip-codes", "ZCTA", 12, 9)], no_legend=True), default=True)
emit("zip-codes", "style-mosaic", style(
    "zip-codes", "ZIP mosaic",
    "Repeating colors so adjacent ZIP areas are easy to tell apart, labeled.",
    [fill("zip-codes", repeat_fill(["to-number", ["get", "ZCTA"]], 10), 0.55,
          "#FFFFFF"),
     line("zip-codes", "#FFFFFF", 1.0),
     label("zip-codes", "ZCTA", 11, 9)], no_legend=True))
emit("zip-codes", "style-boundaries", style(
    "zip-codes", "ZIP boundaries",
    "Outlines only.", [line("zip-codes", DARK, 1.5)]))
emit("zip-codes", "style-subtle", style(
    "zip-codes", "Subtle tint",
    "Pale fill for underlaying other data, with the codes still readable.",
    [fill("zip-codes", LIGHTBLUE, 0.4, GRAY),
     label("zip-codes", "ZCTA", 11, 11)]))

emit("parking-meters", "default", style(
    "parking-meters", "Parking meters",
    "981 parking meters.",
    [circle("parking-meters", BLUE, zoom_radius(2.8), stroke="#FFFFFF")]),
    default=True)
emit("parking-meters", "style-plain", style(
    "parking-meters", "Locations only",
    "Neutral points.", [circle("parking-meters", DARK, zoom_radius(2.4))]))
emit("parking-meters", "style-bold", style(
    "parking-meters", "High-visibility",
    "Larger orange markers.",
    [circle("parking-meters", ORANGE, zoom_radius(4), stroke="#FFFFFF")]))
# STL_Zone is the city's own parking-zone number, 1-9, and every zone holds
# 54-197 meters, so a nine-way categorical reads as real geography rather
# than noise. The values are the zone numbers themselves — nothing invented,
# and nothing to look up.
METER_ZONE = match("STL_Zone", {
    "1": "#1e526b", "2": "#2a7f9e", "3": "#4aa3a2", "4": "#6aa84f",
    "5": "#c9c93e", "6": ORANGE, "7": "#d05f27", "8": "#b5446e",
    "9": "#7c5295"})
emit("parking-meters", "style-zone", style(
    "parking-meters", "By parking zone",
    "Colored by the city's parking-zone number.",
    [circle("parking-meters", METER_ZONE, zoom_radius(3.2),
            stroke="#FFFFFF")],
    legend=METER_ZONE))

# Day_Wk holds compound week-of-month schedules ("First Monday/First
# Tuesday"), never bare weekdays — enumerate the 20 real values, colored by
# the weekday the sweep starts on, so every legend entry exists in the data.
_SWEEP_START = {
    "Monday": BLUE, "Tuesday": GREEN, "Wednesday": ORANGE,
    "Thursday": "#7c5295", "Friday": RED}
_SWEEP_VALUES = [
    "First Friday/Second Monday", "First Monday/First Tuesday",
    "First Monday/Last Friday", "First Thursday/First Friday",
    "First Tuesday/First Wednesday", "First Wednesday/First Thursday",
    "Last Monday/Last Tuesday", "Last Thursday/Last Friday",
    "Last Tuesday/Last Wednesday", "Last Wednesday/Last Thursday",
    "Second Friday/Third Monday", "Second Monday/Second Tuesday",
    "Second Thursday/Second Friday", "Second Tuesday/Second Wednesday",
    "Second Wednesday/Second Thursday", "Third Friday/Last Monday",
    "Third Monday/Third Tuesday", "Third Thursday/Third Friday",
    "Third Tuesday/Third Wednesday", "Third Wednesday/Third Thursday"]
SWEEP_DAY = match("Day_Wk", {
    v: _SWEEP_START[v.split()[1].split("/")[0]] for v in _SWEEP_VALUES}, GRAY)
emit("street-sweeping", "default", style(
    "street-sweeping", "Sweeping schedule",
    "Street sweeping areas colored by the weekday their monthly schedule "
    "starts on (blue Monday through red Friday); each legend entry is the "
    "area's full week-of-month schedule.",
    [fill("street-sweeping", SWEEP_DAY, 0.55, "#FFFFFF"),
     line("street-sweeping", "#FFFFFF", 0.8)], legend=SWEEP_DAY),
    default=True)
emit("street-sweeping", "style-boundaries", style(
    "street-sweeping", "Area boundaries",
    "Outlines only.", [line("street-sweeping", GREEN, 1.2)]))
emit("street-sweeping", "style-labeled", style(
    "street-sweeping", "Routes labeled",
    "Areas with route labels.",
    [fill("street-sweeping", LIGHT, 0.4, GRAY),
     label("street-sweeping", "Route", 10, 12)]))

emit("business-licenses", "default", style(
    "business-licenses", "Business licenses",
    "6,239 licensed businesses as of October 2025.",
    [circle("business-licenses", GREEN, zoom_radius(2.6), stroke="#FFFFFF")]),
    default=True)
emit("business-licenses", "style-plain", style(
    "business-licenses", "Locations only",
    "Neutral points.", [circle("business-licenses", DARK, zoom_radius(2.2))]))
emit("business-licenses", "style-bold", style(
    "business-licenses", "High-visibility",
    "Larger blue markers.",
    [circle("business-licenses", BLUE, zoom_radius(3.6), stroke="#FFFFFF")]))
# Employee count is the one field here a reader can act on. Its range is
# extreme — 0 to 661,000, median 2 — because a few records carry the owner's
# company-wide headcount rather than the licensed site's, so the breaks follow
# the distribution's own quartiles (p50 2, p75 6, p90 20, p95 39, p99 130)
# instead of an even split, which would put every point in one bucket.
# The other candidate columns are unusable: USER_DocType and USER_Status_Cd_
# hold opaque codes (L421408, 62) that the city publishes no lookup for, and
# guessing at their meaning would be inventing metadata.
LICENSE_SIZE = step("USER_Nbr__Of_Employees", "#cfe0ea",
                    [3, "#9ec5da", 7, "#6aa6c6", 20, "#3f82a8",
                     40, "#275f85", 130, DARK], to_number=True)
emit("business-licenses", "style-employees", style(
    "business-licenses", "By employees",
    "Graduated by the licence's reported employee count.",
    [circle("business-licenses", LICENSE_SIZE, zoom_radius(3.0),
            stroke="#FFFFFF")],
    legend=LICENSE_SIZE))

TAXSALE_BID = step("Opening_Bid", "#9fc4da",
                   [1000, "#6ea7c7", 3000, "#4388ad", 7500, "#2a6a8f",
                    15000, DARK], to_number=True)
emit("tax-sales", "default", style(
    "tax-sales", "Tax sale parcels by opening bid",
    "2,200 parcels in tax sale proceedings, stepped by opening bid. "
    "Parcels are small, so an outline keeps them visible zoomed out.",
    [fill("tax-sales", TAXSALE_BID, 0.85, "#FFFFFF"),
     line("tax-sales", TAXSALE_BID, 1.2)], legend=TAXSALE_BID),
    default=True)
emit("tax-sales", "style-solid", style(
    "tax-sales", "All tax-sale parcels",
    "One color for overlays.",
    [fill("tax-sales", RED, 0.6, "#FFFFFF")]))
emit("tax-sales", "style-boundaries", style(
    "tax-sales", "Parcel outlines",
    "Outlines only.", [line("tax-sales", RED, 1.0)]))

# --------------------------------------------------------------------------
# Overture collections — styled against Overture's own remote theme PMTiles.
#
# These sources are NOT local tiles: each style points at the release-pinned
# global theme file on Overture's public bucket, and its layers select the
# collection's own source-layers (the Overture type names) from it. Palettes
# take their cues from explore.overturemaps.org (via
# cholmes/overture-pmtiles-styles) with the same inert-legend-layer mechanism
# as everything else in this catalog. Note the tiles' own zoom windows:
# places and addresses only exist at z14, connectors at z13-14 — those styles
# show nothing until the map is zoomed well in.
# --------------------------------------------------------------------------

from sources import OVERTURE_TILES, SOURCES as _ALL_SOURCES


def ostyle(coll_id, name, description, layers, legend=None, legend_layer=None,
           no_legend=False, local=False):
    """Like style(), but sourced from Overture's remote theme pmtiles.

    local=True instead sources the collection's own clipped tiles (see
    OVERTURE_LOCAL in make_pmtiles.py — addresses, whose global tileset has
    no St. Louis coverage); layers then target source-layer == coll_id.
    """
    theme = _ALL_SOURCES[coll_id]["theme"]
    if legend is not None:
        layers = [{
            "id": f"{coll_id}-legend",
            "type": "fill",
            "source": "data",
            "source-layer": legend_layer or layers[0].get("source-layer"),
            "paint": {"fill-color": legend, "fill-opacity": 0},
        }] + layers
    meta = {"description": description}
    if no_legend:
        meta["legend"] = "none"
    src_url = (f"pmtiles://../{coll_id}.pmtiles" if local
               else f"pmtiles://{OVERTURE_TILES}/{theme}.pmtiles")
    obj = {
        "version": 8,
        "name": name,
        "metadata": meta,
        "sources": {"data": {"type": "vector", "url": src_url}},
        "layers": layers,
    }
    if any(l["type"] == "symbol" for l in layers):
        obj["glyphs"] = GLYPHS
    return obj


def ofill(sl, color, opacity=0.55, outline=INK, lid=None, filt=None):
    l = {"id": lid or f"{sl}-fill", "type": "fill", "source": "data",
         "source-layer": sl,
         "paint": {"fill-color": color, "fill-opacity": opacity,
                   "fill-outline-color": outline}}
    if filt is not None:
        l["filter"] = filt
    return l


def oline(sl, color, width=1.5, lid=None, dash=None, opacity=1.0, filt=None):
    paint = {"line-color": color, "line-width": width, "line-opacity": opacity}
    if dash:
        paint["line-dasharray"] = dash
    l = {"id": lid or f"{sl}-line", "type": "line", "source": "data",
         "source-layer": sl, "paint": paint}
    if filt is not None:
        l["filter"] = filt
    return l


def ocircle(sl, color, radius=3, lid=None, opacity=0.85, stroke=None,
            filt=None, minzoom=None):
    paint = {"circle-color": color, "circle-radius": radius,
             "circle-opacity": opacity}
    if stroke:
        paint["circle-stroke-color"] = stroke
        paint["circle-stroke-width"] = 0.5
    l = {"id": lid or f"{sl}-circle", "type": "circle", "source": "data",
         "source-layer": sl, "paint": paint}
    if filt is not None:
        l["filter"] = filt
    if minzoom is not None:
        l["minzoom"] = minzoom
    return l


def olabel(sl, prop="@name", size=11, minzoom=10, lid=None, filt=None):
    l = {"id": lid or f"{sl}-labels", "type": "symbol", "source": "data",
         "source-layer": sl, "minzoom": minzoom,
         "layout": {"text-field": ["get", prop],
                    "text-font": ["Noto Sans Regular"],
                    "text-size": size, "text-max-width": 9},
         "paint": {"text-color": INK, "text-halo-color": "#FFFFFF",
                   "text-halo-width": 1.2}}
    if filt is not None:
        l["filter"] = filt
    return l


ONLY_POLY = ["==", ["geometry-type"], "Polygon"]
ONLY_LINE = ["==", ["geometry-type"], "LineString"]
ONLY_POINT = ["==", ["geometry-type"], "Point"]

# overture-buildings — 194k footprints; 89% carry a measured height
BLDG_HEIGHT = ["step", ["to-number", ["get", "height"]],
               "#e3e0da",  # no height recorded (to-number(null) = 0)
               1, "#c6dbe8", 5, "#8fbdd6", 7, "#5591b5",
               12, "#2d6a8e", 25, "#174054", 60, RED]
BLDG_SUBTYPE = match("subtype", {
    "residential": "#7fb3d0", "commercial": RED, "industrial": "#585f63",
    "education": ORANGE, "religious": "#7c5295", "civic": "#4a9d9c",
    "medical": "#d98d8d", "entertainment": "#d093b5",
    "transportation": "#b5651d", "service": "#b0a377",
    "outbuilding": "#c9b970", "agricultural": "#6b7f2a"}, LIGHT)

emit("overture-buildings", "default", ostyle(
    "overture-buildings", "Building heights",
    "Every footprint stepped by measured height in meters — light blue "
    "low-rise through dark blue mid-rise, with the 60m+ downtown towers in "
    "red. About nine in ten St. Louis buildings carry a height; the rest "
    "read as gray. Building parts draw on top with the same ramp.",
    [ofill("building", BLDG_HEIGHT, 0.85, "#FFFFFF", filt=ONLY_POLY),
     ofill("building_part", BLDG_HEIGHT, 0.85, "#FFFFFF", filt=ONLY_POLY)],
    legend=BLDG_HEIGHT, legend_layer="building"), default=True)
emit("overture-buildings", "style-explorer", ostyle(
    "overture-buildings", "Explorer footprints",
    "The quiet warm-gray building fill of Overture's own Explorer site — "
    "footprints as basemap texture.",
    [ofill("building", "hsl(31, 35%, 93%)", 1.0, "hsl(31, 35%, 89%)",
           filt=["all", ONLY_POLY, ["!=", ["get", "has_parts"], True]]),
     ofill("building_part", "hsl(31, 35%, 91%)", 1.0, "hsl(31, 35%, 87%)",
           filt=ONLY_POLY)]))
emit("overture-buildings", "style-subtype", ostyle(
    "overture-buildings", "Building use",
    "Footprints colored by Overture's building subtype where one is known — "
    "residential blues, commercial red, education orange. Most St. Louis "
    "buildings have no recorded subtype and stay light gray.",
    [ofill("building", BLDG_SUBTYPE, 0.8, "#FFFFFF", filt=ONLY_POLY)],
    legend=BLDG_SUBTYPE, legend_layer="building"))

# overture-transportation — 72k segments + 112k connectors
ROAD_CLASS = match("class", {
    "motorway": RED, "trunk": "#d95f38", "primary": ORANGE,
    "secondary": "#d4b13f", "tertiary": "#b8b83c",
    "residential": "#9aa3a8", "living_street": "#9aa3a8",
    "unclassified": "#b7bec2", "unknown": "#c2c9cd", "service": "#c9cfd3",
    "footway": "#538400", "path": "#6b7f2a", "steps": "#538400",
    "pedestrian": "#538400", "cycleway": "#0f5d0f", "track": "#b5651d",
    "standard_gauge": "#7c5295", "light_rail": "#8b3a62", "tram": "#c98bab"},
    GRAY)
ROAD_WIDTH = ["match", ["get", "class"],
              "motorway", 3.2, "trunk", 2.8, "primary", 2.4,
              "secondary", 2.0, "tertiary", 1.8,
              "standard_gauge", 1.2, "light_rail", 1.4, 1.0]
NETWORK = match("subtype", {"road": BLUE, "rail": "#7c5295",
                            "water": "#4a9d9c"}, GRAY)

emit("overture-transportation", "default", ostyle(
    "overture-transportation", "Road and rail classes",
    "Every segment colored by Overture's class — motorways red through the "
    "arterial oranges and yellows, residential streets gray, foot and cycle "
    "ways green, rail purple — the full routable network on both sides of "
    "the river.",
    [oline("segment", ROAD_CLASS, ROAD_WIDTH)],
    legend=ROAD_CLASS, legend_layer="segment"), default=True)
emit("overture-transportation", "style-network", ostyle(
    "overture-transportation", "Network by mode",
    "The three Overture subtypes: roads blue, rail purple, waterways teal.",
    [oline("segment", NETWORK, 1.6)],
    legend=NETWORK, legend_layer="segment"))
emit("overture-transportation", "style-topology", ostyle(
    "overture-transportation", "Segments and connectors",
    "The routing graph itself: segments in light gray with every connector "
    "(intersection) as a red point. Connectors only tile at z13+ — zoom in.",
    [oline("segment", GRAY, 1.2, opacity=0.7),
     ocircle("connector", RED, ["interpolate", ["linear"], ["zoom"],
                                13, 1.5, 16, 3.5], stroke="#FFFFFF")]))

# overture-places — 21k POIs, z14 tiles only
PLACE_CAT = match("basic_category", {
    "restaurant": RED, "casual_eatery": "#d95f38", "bar": "#8b3a62",
    "food_and_beverage_store": "#b5651d",
    "christian_place_of_worship": "#7c5295",
    "personal_or_beauty_service": "#d093b5", "home_service": "#b0a377",
    "social_or_community_service": "#4a9d9c",
    "financial_service": "#2874a6", "bank_or_credit_union": "#2874a6",
    "professional_service": "#585f63", "automotive_service": "#9aa3a8",
    "historic_site": ORANGE, "park": GREEN,
    "fashion_and_apparel_store": "#c98bab", "gas_station": "#6b7f2a",
    "real_estate_service": "#7fb3d0"}, LIGHTBLUE)
PLACE_CONF = ["step", ["to-number", ["get", "confidence"]],
              "#c9d2d6", 0.5, "#a8d4e8", 0.75, "#5591b5", 0.9, DARK]

emit("overture-places", "default", ostyle(
    "overture-places", "Places by category",
    "Every place colored by its Overture category — restaurants and bars in "
    "reds, churches purple, services in blues and teals, historic sites "
    "orange. Places tile only at z14: zoom into a neighborhood to see them.",
    [ocircle("place", PLACE_CAT, ["interpolate", ["linear"], ["zoom"],
                                  13, 2.5, 16, 5], stroke="#FFFFFF")],
    legend=PLACE_CAT, legend_layer="place"), default=True)
emit("overture-places", "style-confidence", ostyle(
    "overture-places", "Confidence",
    "Overture's confidence that each place exists and is current, stepped "
    "from pale gray (below 0.5) to dark blue (0.9 and up).",
    [ocircle("place", PLACE_CONF, ["interpolate", ["linear"], ["zoom"],
                                   13, 2.5, 16, 5], stroke="#FFFFFF")],
    legend=PLACE_CONF, legend_layer="place"))

# overture-addresses — 99k address points. The one Overture collection on
# LOCAL tiles: the global addresses tileset has no St. Louis coverage, so
# these styles read the clipped z0-14 archive built by make_pmtiles.py.
emit("overture-addresses", "default", ostyle(
    "overture-addresses", "Address points",
    "Every address point in the box, in the catalog blue. Overture has no "
    "address data for the city proper yet, so the points ring it — the "
    "county and Illinois fringe. Thinned at overview zooms, complete "
    "from z14.",
    [ocircle("overture-addresses", BLUE,
             ["interpolate", ["linear"], ["zoom"], 10, 1, 13, 1.5, 17, 4],
             stroke="#FFFFFF")], local=True),
    default=True)
emit("overture-addresses", "style-postcode", ostyle(
    "overture-addresses", "Postcode mosaic",
    "Repeating colors keyed on ZIP code, so postal boundaries emerge from "
    "the address points themselves. Colors are arbitrary.",
    [ocircle("overture-addresses", repeat_fill(["to-number", ["get", "postcode"]]),
             ["interpolate", ["linear"], ["zoom"], 10, 1, 13, 1.5, 17, 4])],
    legend=repeat_fill(["to-number", ["get", "postcode"]]),
    legend_layer="overture-addresses", no_legend=True, local=True))

# overture-divisions — 283 features across three types. The country and
# region areas are bbox clips of the full US/Missouri/Illinois polygons —
# drawing them stacks two washes of color over the whole frame, so the
# default fills county-and-below only.
DIV_SUBTYPE = match("subtype", {
    "county": ORANGE, "locality": "#7fb3d0", "neighborhood": "#95c68f",
    "microhood": "#c98bab"}, GRAY)
DIV_LOCAL = ["match", ["get", "subtype"],
             ["county", "locality", "neighborhood", "microhood"],
             True, False]

emit("overture-divisions", "default", ostyle(
    "overture-divisions", "Divisions by subtype",
    "Division areas colored by their place in the hierarchy — counties "
    "orange, cities and municipalities blue, neighborhoods green — with "
    "shared boundaries drawn dark and each division's label point named. "
    "The country and region areas (bbox clips of the whole US, Missouri, "
    "and Illinois polygons) are in the data but not drawn here.",
    [ofill("division_area", DIV_SUBTYPE, 0.45, "#FFFFFF",
           filt=["all", ONLY_POLY, DIV_LOCAL]),
     oline("division_boundary", DARK, 1.6),
     olabel("division", minzoom=9)],
    legend=DIV_SUBTYPE, legend_layer="division_area"), default=True)
emit("overture-divisions", "style-neighborhoods", ostyle(
    "overture-divisions", "Overture neighborhoods",
    "Just the neighborhood-level divisions, in repeating colors with labels "
    "— Overture's own neighborhood set for both sides of the river, to hold "
    "against the city's official neighborhood boundaries. Colors are "
    "arbitrary.",
    [ofill("division_area",
           repeat_fill(["length", ["get", "@name"]]), 0.55, "#FFFFFF",
           filt=["all", ONLY_POLY,
                 ["match", ["get", "subtype"],
                  ["neighborhood", "microhood"], True, False]]),
     olabel("division", minzoom=11,
            filt=["match", ["get", "subtype"],
                  ["neighborhood", "microhood"], True, False])],
    no_legend=True))

# overture-infrastructure — 76k features, mixed geometry
INFRA_SUBTYPE = match("subtype", {
    "transportation": "#9aa3a8", "barrier": "#b0a377", "transit": BLUE,
    "pedestrian": GREEN, "waste_management": "#b5651d", "power": ORANGE,
    "emergency": RED, "bridge": "#585f63", "utility": "#7c5295",
    "water": "#4a9d9c", "tower": "#8b3a62", "communication": "#d093b5",
    "pier": "#a99bd0", "airport": "#2874a6"}, GRAY)
GRID = match("subtype", {"power": ORANGE, "communication": "#d093b5",
                         "tower": "#8b3a62", "utility": "#7c5295"}, LIGHT)

emit("overture-infrastructure", "default", ostyle(
    "overture-infrastructure", "Infrastructure by subtype",
    "Everything Overture files under infrastructure, colored by subtype: "
    "transportation gray, barriers tan, transit blue, power orange, "
    "emergency red — polygons, lines, and points all drawn.",
    [ofill("infrastructure", INFRA_SUBTYPE, 0.5, "#FFFFFF", filt=ONLY_POLY),
     oline("infrastructure", INFRA_SUBTYPE, 1.4, filt=ONLY_LINE),
     ocircle("infrastructure", INFRA_SUBTYPE,
             ["interpolate", ["linear"], ["zoom"], 11, 1.5, 15, 3.5],
             filt=ONLY_POINT)],
    legend=INFRA_SUBTYPE, legend_layer="infrastructure"), default=True)
emit("overture-infrastructure", "style-grid", ostyle(
    "overture-infrastructure", "The grid",
    "Power lines orange, utilities purple, towers and communication pink — "
    "the energy and communication network over everything else in light "
    "gray.",
    [oline("infrastructure", GRID, ["match", ["get", "subtype"],
                                    "power", 2.2, "utility", 2.0, 1.0],
           filt=ONLY_LINE),
     ocircle("infrastructure", GRID, 2.5,
             filt=["all", ONLY_POINT,
                   ["match", ["get", "subtype"],
                    ["power", "communication", "tower", "utility"],
                    True, False]])],
    legend=GRID, legend_layer="infrastructure"))

# overture-land — 64k features, 61k of them individual trees
LAND_SUBTYPE = match("subtype", {
    "tree": GREEN, "forest": "#7fb356", "shrub": "#adc487",
    "grass": "#95c68f", "sand": "#e0d59f", "rock": "#b6b1a8",
    "wetland": "#8fc6c0", "physical": "#c9c25e", "land": LIGHT}, GRAY)

# Below z13 Overture's land layer is mostly the bare landmass polygon with
# no subtype at all; unfiltered, the match fallback painted the whole map a
# flat grey wash. Draw only classed features.
emit("overture-land", "default", ostyle(
    "overture-land", "Land by subtype",
    "Physical land surfaces from OSM natural tags — forest, shrub, grass, "
    "sand, rock, wetland as polygons, and 61,000 individual trees as green "
    "points. The trees live at z13+ in the tiles — zoom in to see them.",
    [ofill("land", LAND_SUBTYPE, 0.6, "#FFFFFF",
           filt=["all", ONLY_POLY, ["has", "subtype"]]),
     ocircle("land", LAND_SUBTYPE,
             ["interpolate", ["linear"], ["zoom"], 10, 1, 14, 2.5, 16, 4],
             filt=["all", ONLY_POINT, ["has", "subtype"]])],
    legend=LAND_SUBTYPE, legend_layer="land"), default=True)
emit("overture-land", "style-trees", ostyle(
    "overture-land", "Trees",
    "Only the trees — every individually mapped tree in the box as a green "
    "point, OSM's answer to the city's Forestry inventory.",
    [ocircle("land", GREEN,
             ["interpolate", ["linear"], ["zoom"], 10, 1, 14, 2.5, 16, 4],
             filt=["all", ONLY_POINT, ["==", ["get", "subtype"], "tree"]])]))

# overture-land-cover — 922 WorldCover polygons; Explorer's own palette
# The St. Louis extract carries six of WorldCover's classes — no grass
# polygons in the box, so grass stays out of the legend.
COVER = match("subtype", {
    "forest": "hsl(122, 52%, 76%)", "shrub": "hsl(78, 58%, 80%)",
    "crop": "hsl(62, 62%, 81%)",
    "wetland": "hsl(178, 56%, 80%)", "barren": "hsl(48, 52%, 87%)",
    "urban": "hsl(13, 18%, 85%)"}, LIGHT)

emit("overture-land-cover", "default", ostyle(
    "overture-land-cover", "Land cover",
    "ESA WorldCover surface classes in the Explorer site's own palette — "
    "forest, shrub, crop, wetland, barren, and built-up. Drawn at "
    "full opacity here (the Explorer fades land cover out above z11; a data "
    "collection should not hide its data).",
    [ofill("land_cover", COVER, 0.8, "#FFFFFF")],
    legend=COVER, legend_layer="land_cover"), default=True)

# overture-land-use — 22k polygons
LANDUSE = match("subtype", {
    "park": "#538400", "protected": "#0f5d0f", "recreation": "#7fb356",
    "golf": "#95c68f", "managed": "#b8c9a0", "horticulture": "#adc487",
    "cemetery": "#88b8a3", "agriculture": "#d6c977",
    "developed": "#d0c4b0", "residential": "#e0b394",
    "pedestrian": "#c9b970", "religious": "#c98bab", "education": ORANGE,
    "medical": "#d98d8d", "entertainment": "#d093b5",
    "transportation": "#9aa3a8", "military": "#585f63",
    "construction": "#b5651d", "landfill": "#8b6f47",
    "resource_extraction": "#8b3a62"}, LIGHT)
GREENSPACE = match("subtype", {
    "park": "#538400", "protected": "#0f5d0f", "recreation": "#7fb356",
    "golf": "#95c68f", "cemetery": "#88b8a3"}, LIGHT)

emit("overture-land-use", "default", ostyle(
    "overture-land-use", "Land use by subtype",
    "OSM landuse translated to Overture subtypes — parks and protected land "
    "in greens, residential warm tan, education orange, industrial and "
    "transportation grays.",
    [ofill("land_use", LANDUSE, 0.65, "#FFFFFF")],
    legend=LANDUSE, legend_layer="land_use"), default=True)
emit("overture-land-use", "style-greenspace", ostyle(
    "overture-land-use", "Green space",
    "Parks, protected areas, recreation grounds, golf courses, and "
    "cemeteries in greens; every other use fades to pale gray.",
    [ofill("land_use", GREENSPACE, 0.65, "#FFFFFF")],
    legend=GREENSPACE, legend_layer="land_use"))

# overture-water — 1,145 features: the Mississippi, park lakes, 374 pools
WATER_SUBTYPE = match("subtype", {
    "river": "#1e6f9c", "lake": "#2874a6", "reservoir": "#8fbdd6",
    "pond": "#7fb3d0", "stream": "#5591b5", "canal": "#4a9d9c",
    "water": "#a8d4e8", "human_made": "#c9a0d6", "physical": "#8fc6c0",
    "spring": "#95d0c8"}, LIGHTBLUE)

emit("overture-water", "default", ostyle(
    "overture-water", "Water by subtype",
    "The Mississippi in deep blue, park lakes and ponds lighter, streams and "
    "canals teal — and the city's 374 swimming pools in purple. Lines "
    "(streams, drains) draw as lines, everything else as polygons.",
    [ofill("water", WATER_SUBTYPE, 0.75, "#FFFFFF", filt=ONLY_POLY),
     oline("water", WATER_SUBTYPE, 1.4, filt=ONLY_LINE),
     olabel("water", minzoom=11)],
    legend=WATER_SUBTYPE, legend_layer="water"), default=True)
emit("overture-water", "style-explorer", ostyle(
    "overture-water", "Explorer water",
    "One flat Explorer blue for every water feature — the basemap look.",
    [ofill("water", "hsl(200, 98%, 83%)", 1.0, "hsla(0, 0%, 0%, 0)",
           filt=ONLY_POLY),
     oline("water", "hsl(200, 98%, 83%)", 1.2, filt=ONLY_LINE)]))


# ==========================================================================
# Census family — choropleths over the demographics group. Class breaks are
# round numbers chosen against the actual St. Louis distributions (see each
# style's comment), because step-legend labels come from the break numbers.
# Every visible fill filters on ["has", <field>]: without it MapLibre feeds
# null into `step` and paints the base color, so a suppressed block group
# would masquerade as the lowest class instead of dropping out.
# ==========================================================================

def choro(coll_id, col, color_expr, opacity=0.75):
    """A census choropleth fill: null-safe filter, thin gray boundaries."""
    lyr = fill(coll_id, color_expr, opacity, "#666666")
    lyr["filter"] = ["has", col]
    return lyr


def cstyle(coll_id, name, description, col, expr, opacity=0.75):
    """One-variable choropleth: legend expression = the fill expression."""
    return style(coll_id, name, description,
                 [choro(coll_id, col, expr, opacity),
                  line(coll_id, "#666666", 0.3)],
                 legend=expr)


# acs-block-groups — median income deciles run $28k / $61k / $103k
INCOME = step("median_hh_income", "#eef3f6",
              [30000, "#c6dbe8", 45000, "#8fbdd6", 60000, "#5591b5",
               80000, "#2d6a8e", 110000, DARK])
_income_default = cstyle(
    "acs-block-groups", "Median household income",
    "Median household income per block group, light to dark blue — the "
    "city's north–south income divide in one layer. Block groups whose "
    "estimate is too noisy to trust (coefficient of variation over 0.30) "
    "render faded; the income is real but the margin of error swamps it.",
    "median_hh_income", INCOME)
# The reliability fade: CV > 0.30 drops the fill to a wash. Only the visible
# fill layer — the legend reads fill-color, and `case` is fine in opacity.
_income_default["layers"][1]["paint"]["fill-opacity"] = [
    "case",
    [">", ["coalesce", ["get", "median_hh_income_cv"], 0], 0.3],
    0.3, 0.8]
emit("acs-block-groups", "default", _income_default, default=True)

# Zero-vehicle households: median 16%, p90 44% — the TriMet YlOrRd ramp
NO_CAR = step("pct_hh_no_vehicle", "#FFFFB2",
              [5, "#FECC5C", 10, "#FD8D3C", 20, "#F03B20", 35, "#BD0026"])
emit("acs-block-groups", "no-vehicle", cstyle(
    "acs-block-groups", "Households without a vehicle",
    "Share of households with no vehicle available, yellow to dark red. "
    "Pair with transit and grocery locations: these are the residents for "
    "whom walkable service coverage is not optional.",
    "pct_hh_no_vehicle", NO_CAR))

# Poverty: median 17%, p90 49%
POVERTY = step("pct_below_poverty", "#fef0d9",
               [10, "#fdcc8a", 20, "#fc8d59", 35, "#e34a33", 50, "#b30000"])
emit("acs-block-groups", "poverty", cstyle(
    "acs-block-groups", "Population below poverty",
    "Share of residents below the federal poverty line, cream to dark red.",
    "pct_below_poverty", POVERTY))

# People of color: median 58% citywide, strongly bimodal north/south
POC = step("pct_people_of_color", "#f7f4f9",
           [20, "#d4b9da", 40, "#c994c7", 60, "#df65b0", 80, "#980043"])
emit("acs-block-groups", "race", cstyle(
    "acs-block-groups", "People of color",
    "Share of residents who are not White-alone non-Hispanic. St. Louis's "
    "Delmar Divide appears without drawing a single extra line.",
    "pct_people_of_color", POC))

# Rent burden: median 42% of renter households, p90 81%
RENT_BURDEN = step("pct_rent_burdened", "#edf8fb",
                   [25, "#b3cde3", 40, "#8c96c6", 55, "#8856a7",
                    70, "#810f7c"])
emit("acs-block-groups", "rent-burden", cstyle(
    "acs-block-groups", "Rent-burdened households",
    "Share of renter households paying 30%+ of income on rent, light blue "
    "to purple. The city median block group is already above 40%.",
    "pct_rent_burdened", RENT_BURDEN))

# Transit commuting: median 2.3%, p90 22%
TRANSIT = step("pct_commute_transit", "#f7fcf5",
               [2, "#c7e9c0", 5, "#74c476", 10, "#31a354", 20, "#006d2c"])
emit("acs-block-groups", "transit-commute", cstyle(
    "acs-block-groups", "Commuting by transit",
    "Share of workers commuting by public transportation, white to dark "
    "green. Compare with the no-vehicle style: where car-free households "
    "outnumber transit commuters, service is failing its dependents.",
    "pct_commute_transit", TRANSIT))

# No internet: median 6.5%, p90 28%
NO_NET = step("pct_no_internet", "#ffffcc",
              [5, "#a1dab4", 10, "#41b6c4", 20, "#2c7fb8", 30, "#253494"])
emit("acs-block-groups", "internet", cstyle(
    "acs-block-groups", "Households without internet",
    "Share of households with no internet access, yellow to dark blue — "
    "the digital divide, block group by block group.",
    "pct_no_internet", NO_NET))

# acs-tracts — uninsured: median 8.5%, p90 17%
UNINSURED = step("pct_uninsured", "#fff7ec",
                 [5, "#fdd49e", 10, "#fc8d59", 15, "#d7301f", 20, "#7f0000"])
emit("acs-tracts", "default", cstyle(
    "acs-tracts", "Uninsured population",
    "Share of the civilian noninstitutionalized population with no health "
    "insurance coverage — one of the indicators the Census Bureau only "
    "publishes at tract level.",
    "pct_uninsured", UNINSURED), default=True)

# Disability: median 17%, p90 29%
DISABILITY = step("pct_with_disability", "#f1eef6",
                  [10, "#bdc9e1", 15, "#74a9cf", 20, "#2b8cbe",
                   30, "#045a8d"])
emit("acs-tracts", "disability", cstyle(
    "acs-tracts", "Population with a disability",
    "Share of the civilian noninstitutionalized population with a "
    "disability, light to dark blue.",
    "pct_with_disability", DISABILITY))

# lodes-jobs — median block group holds 122 jobs, downtown peaks at 22,009
JOBS = step("jobs_total", "#f1eef6",
            [100, "#bdc9e1", 500, "#74a9cf", 2000, "#2b8cbe",
             8000, "#045a8d"])
emit("lodes-jobs", "default", cstyle(
    "lodes-jobs", "Jobs by workplace",
    "Where St. Louis works: total jobs located in each block group, light "
    "to dark blue. Downtown, the central corridor and the hospital "
    "campuses carry most of the city's employment.",
    "jobs_total", JOBS), default=True)

# Jobs-to-residents balance, diverging: purple = bedroom, orange = job center
BALANCE = ["step",
           ["/", ["+", ["get", "jobs_total"], 1],
                 ["+", ["get", "workers_resident"], 1]],
           "#5e3c99", 0.5, "#b2abd2", 0.8, "#f7f7f7", 1.25, "#fdb863",
           3, "#e66101"]
emit("lodes-jobs", "balance", cstyle(
    "lodes-jobs", "Jobs vs. resident workers",
    "Jobs located in the block group divided by employed residents living "
    "in it: purple block groups are bedroom areas, orange ones are job "
    "centers with few resident workers. Crime and service rates computed "
    "per residential population overstate risk in orange areas — their "
    "daytime population is far larger than their census count.",
    "jobs_total", BALANCE))

# holc-redlining — the 1930s map's own colors, from the data's `fill` column
HOLC_GRADE = match("grade", {
    "A": "#76a865", "B": "#7cb5bd", "C": "#ffff00", "D": "#d9838d"})
emit("holc-redlining", "default", style(
    "holc-redlining", "HOLC grade (1930s)",
    "The 1930s Home Owners' Loan Corporation security grades in the "
    "original map's own colors: A \"Best\" (green), B \"Still Desirable\" "
    "(blue), C \"Definitely Declining\" (yellow), D \"Hazardous\" (red) — "
    "the redlined areas. One ungraded polygon renders gray.",
    [choro("holc-redlining", "grade", HOLC_GRADE, 0.6),
     line("holc-redlining", "#444444", 0.8),
     label("holc-redlining", "label", minzoom=12)],
    legend=HOLC_GRADE), default=True)

# cdc-places — food insecurity: median 25% of adults, p90 45%
FOOD = step("foodinsecu", "#fef0d9",
            [15, "#fdcc8a", 25, "#fc8d59", 35, "#e34a33", 45, "#b30000"])
emit("cdc-places", "default", cstyle(
    "cdc-places", "Food insecurity",
    "Share of adults reporting food insecurity in the past 12 months — a "
    "CDC PLACES model-based estimate, so read it as a ranking of need, "
    "not a per-tract measurement.",
    "foodinsecu", FOOD), default=True)

# Asthma runs a narrow band (median 12.1%, p90 14.4%) — tight breaks
ASTHMA = step("casthma", "#f7fbff",
              [10, "#c6dbef", 12, "#6baed6", 14, "#2171b5", 16, "#08306b"])
emit("cdc-places", "asthma", cstyle(
    "cdc-places", "Adult asthma",
    "Share of adults with current asthma (CDC PLACES modeled estimate). "
    "The citywide band is narrow, so the breaks are tight — pair with "
    "vacancy and demolition layers for the housing-condition story.",
    "casthma", ASTHMA))


# --------------------------------------------------------------------------
# Metro Transit (GTFS) — 5,215 stop points, 122 route-direction lines
#
# These are the only collections here that are bi-state, so every style is
# built to read at regional zoom as well as at street level. Metro publishes
# `FFFFFF` as the route color for all 59 bus routes, which is why the
# agency's own colors are offered as a secondary style rather than the
# default: a style that honours route_color paints the whole bus network
# white and says nothing. The default colors by mode instead and carries
# frequency in the line width, where the data actually varies.
# --------------------------------------------------------------------------

# Breaks from the published files: stop weekday_trips p25 21, median 29,
# p75 48, p99 142, max 361 (North Hanley Transit Center).
STOP_SERVICE = step("weekday_trips", "#cfd8dc",
                    [20, "#90caf9", 30, "#42a5f5", 50, "#1565c0",
                     100, "#0d2f6b"])
# Radius carries the same number as the color: zoom factor × value factor,
# so a busy transit center stays distinguishable from a one-route flag stop
# at every zoom.
STOP_RADIUS = ["*",
               ["interpolate", ["linear"], ["zoom"], 9, 0.45, 13, 1.0, 16, 2.2],
               ["interpolate", ["linear"], ["get", "weekday_trips"],
                0, 2.0, 30, 3.5, 60, 5.0, 150, 7.0, 361, 10.0]]
STOP_MODE = match("modes", {"bus": BLUE, "rail": RED, "bus+rail": "#7c5295"},
                  GRAY)
# 4,672 of 5,215 stops are served by a single route; the interchanges are
# the tail worth seeing.
STOP_ROUTES = step("n_routes", "#e3eef5",
                   [2, "#9ecae1", 3, "#4a98c9", 5, "#1e526b"])

emit("transit-stops", "default", style(
    "transit-stops", "Stops by weekday service",
    "Every Metro Transit stop, sized and colored by the number of trips "
    "scheduled to call there on a reference weekday. The transit centers "
    "(North Hanley, Central West End, 5th & Missouri, Fairview Heights) "
    "carry 300+ trips a day; the pale single-route flag stops are 4,672 of "
    "the 5,215.",
    [circle("transit-stops", STOP_SERVICE, STOP_RADIUS, opacity=0.9,
            stroke="#FFFFFF"),
     label("transit-stops", "stop_name", size=10, minzoom=15)],
    legend=STOP_SERVICE), default=True)

emit("transit-stops", "style-modes", style(
    "transit-stops", "Bus and rail stops",
    "Bus stops (blue) against the 39 MetroLink platforms (red). Metro gives "
    "rail platforms their own stop ids and publishes no `parent_station`, so "
    "a station and the bus stops outside it are separate points here — no "
    "stop is both.",
    [circle("transit-stops", STOP_MODE, zoom_radius(3.0), opacity=0.85,
            stroke="#FFFFFF")],
    legend=STOP_MODE))

emit("transit-stops", "style-interchanges", style(
    "transit-stops", "Routes per stop",
    "How many routes call at each stop — the transfer points, which is "
    "where a rider's trip either works or does not. Pale is one route, dark "
    "is five or more.",
    [circle("transit-stops", STOP_ROUTES, zoom_radius(3.0), opacity=0.9,
            stroke="#FFFFFF")],
    legend=STOP_ROUTES))

# Routes: weekday_trips p25 19, median 27, p75 39, max 77. Four
# route-directions sit at 0 — the MetroLink route records for the schedule
# period the reference weekday falls outside.
ROUTE_MODE = match("mode", {"rail": "#7c5295", "bus": BLUE}, GRAY)
ROUTE_WIDTH = ["*",
               ["interpolate", ["linear"], ["zoom"], 8, 0.5, 12, 1.0, 16, 2.0],
               ["interpolate", ["linear"], ["get", "weekday_trips"],
                0, 0.8, 20, 1.6, 40, 2.6, 77, 3.8]]
ROUTE_FREQ = step("weekday_trips", "#d7d2e6",
                  [1, "#cfe3b8", 20, "#7fb356", 30, GREEN, 40, "#1f5c12"])

emit("transit-routes", "default", style(
    "transit-routes", "Routes by mode and frequency",
    "The whole scheduled network: MetroLink light rail in purple, MetroBus "
    "in blue, with line width carrying the number of trips scheduled on a "
    "reference weekday. One line per route and direction, so the two "
    "directions of a route sit on top of each other where the alignment is "
    "shared.",
    [line("transit-routes", ROUTE_MODE, ROUTE_WIDTH, opacity=0.85),
     label("transit-routes", "route_short_name", size=10, minzoom=11)],
    legend=ROUTE_MODE), default=True)

emit("transit-routes", "style-frequency", style(
    "transit-routes", "Weekday trips per route",
    "Trips scheduled on the reference weekday, pale green to dark. The "
    "lavender lines are the four route-directions at zero: Metro publishes "
    "the MetroLink Blue and Red lines as two route records each, one per "
    "schedule period, and only one period covers the reference date.",
    [line("transit-routes", ROUTE_FREQ, 2.4)], legend=ROUTE_FREQ))

emit("transit-routes", "style-agency-colors", style(
    "transit-routes", "Metro's own route colors",
    "Each route painted with the `route_color` Metro publishes in its GTFS "
    "feed, over a dark casing. Metro sets that color to white (FFFFFF) for "
    "every one of its 59 bus routes, so the agency's own symbology "
    "distinguishes only the MetroLink Blue (333399) and Red (CC0033) lines "
    "— the reason this is not the default style.",
    [line("transit-routes", "#4a5258", 4.0, lid="casing", opacity=0.9),
     line("transit-routes", ["get", "route_color_hex"], 2.0, opacity=1.0)],
    no_legend=True))


# --------------------------------------------------------------------------
# tornado-assistance — block-group aggregate of FEMA DR-4877 IHP
# registrations (joined on censusGeoid -> acs-block-groups.geoid). 292 of
# the city's 314 block groups have at least one registration; total_ihp
# ranges $0-$3.45M, n_registrations 1-479 (measured from the published
# -joined file).
# --------------------------------------------------------------------------
TORNADO_IHP = step("total_ihp_amount", "#eef3f6",
                   [1000, "#c6dbe8", 10000, "#8fbdd6", 100000, "#5591b5",
                    500000, "#2d6a8e", 1500000, DARK])
TORNADO_N = step("n_registrations", "#eef3f6",
                 [5, "#c6dbe8", 20, "#8fbdd6", 75, "#5591b5", 200, DARK])
TORNADO_DESTROYED = step("n_destroyed", LIGHT,
                         [1, "#f4a582", 3, "#d6604d", 8, "#b2182b", 20, "#67001f"])

emit("tornado-assistance", "default", style(
    "tornado-assistance", "Total IHP assistance by block group",
    "FEMA DR-4877 Individual and Households Program registrations, "
    "aggregated to the block group FEMA's own geocode (censusGeoid) "
    "assigns each registration to, stepped by total approved IHP dollars "
    "(Housing + Other Needs Assistance). Block groups with no registration "
    "are not tiled.",
    [fill("tornado-assistance", TORNADO_IHP, 0.78, "#ffffff00")],
    legend=TORNADO_IHP), default=True)
emit("tornado-assistance", "style-registrations", style(
    "tornado-assistance", "Registrations by block group",
    "Count of valid registrations per block group — where people applied "
    "for help, independent of how much they received.",
    [fill("tornado-assistance", TORNADO_N, 0.78, "#ffffff00")],
    legend=TORNADO_N))
emit("tornado-assistance", "style-destroyed", style(
    "tornado-assistance", "Destroyed structures",
    "Count of registrations FEMA marked `destroyed` per block group — the "
    "closest this dataset comes to a damage-severity map.",
    [fill("tornado-assistance", TORNADO_DESTROYED, 0.8, "#ffffff00")],
    legend=TORNADO_DESTROYED))


# --------------------------------------------------------------------------
# mortgage-lending — tract aggregate of HMDA LAR records (joined on
# census_tract -> acs-tracts.geoid), one feature per tract per year
# (2022-2025). denial_rate_pct ranges 0-100 (median 23.1), n_originations
# 0-224 (measured from the published -joined file). The PMTiles carry all
# four years in one layer; styles key on the most recent, 2025, so the
# rendered map matches a single point in time rather than averaging years.
# --------------------------------------------------------------------------
DENIAL_RATE = step("denial_rate_pct", "#f7f4f2",
                   [10, "#f4d9c9", 20, "#e8a87c", 30, "#d1783f", 45, "#a84a1f",
                    100, "#5c2308"])
LOAN_ORIGINATIONS = step("n_originations", "#eef3f6",
                         [10, "#c6dbe8", 30, "#8fbdd6", 75, "#5591b5", 150, DARK])
YEAR_2025 = ["==", ["get", "year"], "2025"]

emit("mortgage-lending", "default", style(
    "mortgage-lending", "Denial rate by tract (2025)",
    "HMDA LAR applications aggregated to Census tract and filing year, "
    "showing 2025: the share of originated-or-denied applications "
    "(action_taken 1 or 3) that were denied. Filtered to one year so "
    "shade reflects a single lending year, not an average across 2022-2025 "
    "— see AGENTS.md for the multi-year file and the HOLC-overlay query.",
    [{**fill("mortgage-lending", DENIAL_RATE, 0.8, "#ffffff00"), "filter": YEAR_2025}],
    legend=DENIAL_RATE), default=True)
emit("mortgage-lending", "style-originations", style(
    "mortgage-lending", "Loans originated by tract (2025)",
    "Count of originated loans (action_taken = 1) per tract, 2025 only.",
    [{**fill("mortgage-lending", LOAN_ORIGINATIONS, 0.78, "#ffffff00"), "filter": YEAR_2025}],
    legend=LOAN_ORIGINATIONS))


if __name__ == "__main__":
    main()
