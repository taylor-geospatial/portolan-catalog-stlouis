"""Source manifest for the St. Louis open data mirror.

Single source of truth mapping each collection to where its data comes from.
Every dataset traces back to a page on https://www.stlouis-mo.gov/data/ —
`portal_page` is that page; extraction pulls from the city's ArcGIS servers
where a live service exists (better metadata + the city's own symbology),
otherwise from the portal's static download.
"""

import re

PORTAL = "https://www.stlouis-mo.gov/data/datasets/dataset.cfm?id="

# type: "arcgis" → portolan extract arcgis --raw; "static" → download.sh
SOURCES = {
    "parcels": {
        "title": "Parcels",
        "type": "arcgis",
        "service": "https://maps8.stlouis-mo.gov/arcgis/rest/services/PDA/PARCELS_PUBLIC/MapServer",
        "layers": None,  # single-layer service
        "portal_page": PORTAL + "82",
        "department": "Assessor's Office",
    },
    "neighborhoods": {
        "title": "Neighborhood Boundaries",
        "type": "arcgis",
        "service": "https://maps6.stlouis-mo.gov/arcgis/rest/services/PublicDataStore/NEIGHBORHOOD_BOUNDARIES/FeatureServer",
        "layers": None,
        "portal_page": PORTAL + "85",
        "department": "Planning and Urban Design",
    },
    "wards": {
        "title": "Ward Boundaries (2020)",
        # The Hosted ward FeatureServer is incomplete (10 of 14 wards);
        # the portal's shapefile download has all 14.
        "type": "static",
        "url": "https://static.stlouis-mo.gov/open-data/planning/wards/wards_2020.zip",
        "portal_page": PORTAL + "131",
        "department": "Planning and Urban Design",
    },
    "city-boundary": {
        "title": "City Boundary",
        "type": "arcgis",
        "service": "https://maps8.stlouis-mo.gov/arcgis/rest/services/STLOUIS/BOUNDARIES/MapServer",
        "layers": "City Limits",
        "portal_page": PORTAL + "67",
        "department": "Information Technology Services Agency",
    },
    "city-blocks": {
        "title": "City Blocks",
        "type": "arcgis",
        "service": "https://maps8.stlouis-mo.gov/arcgis/rest/services/STLOUIS/BOUNDARIES/MapServer",
        "layers": "City Blocks",
        "portal_page": PORTAL + "12",
        "department": "Assessor's Office",
    },
    "streets": {
        "title": "City Streets",
        "type": "arcgis",
        "service": "https://maps8.stlouis-mo.gov/arcgis/rest/services/SLDC/Streets/FeatureServer",
        "layers": "STREETS",
        "portal_page": PORTAL + "68",
        "department": "Streets - Director's Office",
    },
    # DEAD UPSTREAM (checked 2026-12-12): the "Parks" polygon layer this used
    # to extract is gone from PARKS/Reservable_Park_Amenities — that
    # FeatureServer now serves exactly one layer, id 0 "Reservable
    # Amenities" (esriGeometryPoint), with no polygon layer at any id or
    # name. A folder/service sweep of every maps8 and maps9 ArcGIS folder
    # found no renamed replacement (PDA/Recreation_Centers is points, not
    # park boundaries; CDA/PARKS__REC____FORESTRY_INVESTMENTS is capital
    # projects, not parcels). The portal's static download
    # (data-files/parks.zip, still linked from dataset.cfm?id=46) is
    # reachable but Last-Modified 2013-05-30 — 116 rows, same TEXT_/ACRES/
    # NEW_CLASS schema, a strict subset of what the August 2026 extract
    # already has (117 rows). It is not a fresher source, it is an older
    # snapshot of the same data this mirror already published, so switching
    # to it would be a regression, not a refresh. No working upstream
    # exists; `tools/fetch.py` skips this collection (status below) and the
    # August 2026 extract already in `catalog/leisure-and-culture/parks`
    # stays authoritative until the city stands up a new service.
    "parks": {
        "title": "City Parks",
        "type": "arcgis",
        "status": "dead",
        "status_note": ("Parks polygon layer removed from the "
                         "PARKS/Reservable_Park_Amenities FeatureServer; no "
                         "renamed replacement found in any maps8/maps9 "
                         "folder (checked 2026-12-12). Static "
                         "data-files/parks.zip is reachable but dated "
                         "2013-05-30 and older than the data already "
                         "published here."),
        "service": "https://maps9.stlouis-mo.gov/arcgis/rest/services/PARKS/Reservable_Park_Amenities/FeatureServer",
        "layers": "Parks",
        "portal_page": PORTAL + "46",
        "department": "Parks",
    },
    "police-districts": {
        "title": "Police District Boundaries",
        "type": "arcgis",
        "service": "https://maps8.stlouis-mo.gov/arcgis/rest/services/STLOUIS/POLICE_DISTRICT/FeatureServer",
        "layers": None,
        "portal_page": PORTAL + "83",
        "department": "Police Department",
    },
    "election-precincts": {
        "title": "Election Wards & Precincts",
        "type": "static",
        "url": "https://static.stlouis-mo.gov/open-data/BOEC/Precincts_Current.zip",
        "portal_page": PORTAL + "124",
        "department": "Board of Election Commissioners",
    },
    "zoning": {
        "title": "Zoning",
        "type": "arcgis",
        "service": "https://maps9.stlouis-mo.gov/arcgis/rest/services/PDA/Zoning/MapServer",
        "layers": "Zoning",
        "portal_page": PORTAL + "78",
        "department": "Planning and Urban Design",
    },
    "historic-districts": {
        "title": "Historic Districts",
        "type": "arcgis",
        "service": "https://maps8.stlouis-mo.gov/arcgis/rest/services/PDA/Historic_Districts/MapServer",
        "layers": None,
        "portal_page": PORTAL + "73",
        "department": "Planning and Urban Design",
    },
    "city-trees": {
        "title": "City Trees (Planting Sites)",
        "type": "arcgis",
        "service": "https://maps9.stlouis-mo.gov/arcgis/rest/services/FORESTRY/FORESTRY_TREES/MapServer",
        "layers": "CITY_TREES_ALL_SITES",
        "portal_page": PORTAL + "121",
        "department": "Forestry",
    },
    "tif-districts": {
        "title": "Tax Increment Financing (TIF) Districts",
        "type": "arcgis",
        "service": "https://maps8.stlouis-mo.gov/arcgis/rest/services/SLDC/TIF_Districts/FeatureServer",
        "layers": "Districts TIF",
        "portal_page": PORTAL + "56",
        "department": "St. Louis Development Corporation",
    },
    "opportunity-zones": {
        "title": "Qualified Opportunity Zones",
        "type": "arcgis",
        "service": "https://maps8.stlouis-mo.gov/arcgis/rest/services/SLDC/Opportunity_Zones/FeatureServer",
        "layers": "Opportunity Zones",
        "portal_page": PORTAL + "59",
        "department": "St. Louis Development Corporation",
    },
    "lra-property": {
        "title": "LRA Property",
        "type": "arcgis",
        "service": "https://maps8.stlouis-mo.gov/arcgis/rest/services/SLDC/SLDC_Real_Estate/FeatureServer",
        "layers": "LRA Inventory",
        "portal_page": PORTAL + "30",
        "department": "St. Louis Development Corporation",
    },
    "community-improvement-districts": {
        "title": "Community Improvement Districts (CIDs)",
        "type": "static",
        "url": "https://static.stlouis-mo.gov/open-data/SLDC/TAXING-DISTRICTS/CID/STLCIDs.geojson",
        "portal_page": PORTAL + "58",
        "department": "St. Louis Development Corporation",
    },
    "special-business-districts": {
        "title": "Special Business Districts (SBDs)",
        "type": "static",
        "url": "https://static.stlouis-mo.gov/open-data/SLDC/TAXING-DISTRICTS/SBD/STLSBDs_Shapefile.zip",
        "portal_page": PORTAL + "62",
        "department": "St. Louis Development Corporation",
    },
    "tax-abated-parcels": {
        "title": "Tax-abated Parcels",
        "type": "static",
        "url": "https://static.stlouis-mo.gov/open-data/SLDC/TAX-ABATEMENT/taxabatedparcels.geojson",
        "portal_page": PORTAL + "61",
        "department": "St. Louis Development Corporation",
    },
    "csb-311-requests": {
        "title": "CSB Service Requests (311)",
        "type": "static",
        "url": "https://www.stlouis-mo.gov/data/upload/data-files/csb.zip",
        "portal_page": PORTAL + "5",
        "department": "Neighborhood Stabilization / CSB",
    },
    "bike-infrastructure": {
        "title": "Bike Infrastructure",
        "type": "arcgis",
        "service": "https://maps8.stlouis-mo.gov/arcgis/rest/services/PDA/Biking_Infrastructure_Map/MapServer",
        "layers": None,  # all five layers, merged with a source_layer column
        "portal_page": "https://maps8.stlouis-mo.gov/arcgis/rest/services/PDA/Biking_Infrastructure_Map/MapServer",
        "department": "Planning and Urban Design",
    },
    "forest-park-trees": {
        "title": 'Forest Park Trees',
        "type": 'arcgis',
        "service": 'https://maps8.stlouis-mo.gov/arcgis/rest/services/FORESTRY/FOREST_PARK_TREES/FeatureServer',
        "layers": 'FOREST_PARK_TREES',
        "portal_page": 'https://www.stlouis-mo.gov/data/datasets/dataset.cfm?id=123',
        "department": 'Forestry',
    },
    "siren-locations": {
        "title": 'Siren Locations',
        "type": 'arcgis',
        # maps6 STREETS/Sirens is stopped; the BPS firehouses+sirens service
        # carries the same siren points.
        "service": 'https://maps8.stlouis-mo.gov/arcgis/rest/services/BPS/City_of_St__Louis_Firehouses_and_Outdoor_Warning_Sirens1/MapServer',
        "layers": 'Outdoor Warning Siren Locations',
        "portal_page": 'https://www.stlouis-mo.gov/data/datasets/dataset.cfm?id=132',
        "department": 'City Emergency Management Agency',
    },
    "schools": {
        "title": 'City Public Schools',
        "type": 'arcgis',
        "service": 'https://maps8.stlouis-mo.gov/arcgis/rest/services/PDA/Schools/FeatureServer',
        "layers": None,
        "portal_page": 'https://www.stlouis-mo.gov/data/datasets/dataset.cfm?id=125',
        "department": 'Planning and Urban Design',
    },
    "floodplain": {
        "title": 'Floodplain',
        "type": 'arcgis',
        "service": 'https://maps8.stlouis-mo.gov/arcgis/rest/services/STLOUIS/Floodplain/MapServer',
        "layers": None,
        "portal_page": 'https://maps8.stlouis-mo.gov/arcgis/rest/services/STLOUIS/Floodplain/MapServer',
        "department": 'Information Technology Services Agency',
    },
    "port-authority-district": {
        "title": 'Port Authority District',
        "type": 'arcgis',
        "service": 'https://maps8.stlouis-mo.gov/arcgis/rest/services/SLDC/Port_Authority_District_Boundary/FeatureServer',
        "layers": None,
        "portal_page": 'https://www.stlouis-mo.gov/data/datasets/dataset.cfm?id=55',
        "department": 'St. Louis Development Corporation',
    },
    "wards-2010": {
        "title": 'Ward Boundaries (2010)',
        "type": 'static',
        "url": 'https://static.stlouis-mo.gov/open-data/planning/wards/wards_2010.zip',
        "portal_page": 'https://www.stlouis-mo.gov/data/datasets/dataset.cfm?id=131',
        "department": 'Planning and Urban Design',
    },
    "land-use": {
        "title": 'Strategic Land Use Plan',
        "type": 'arcgis',
        "service": 'https://services6.arcgis.com/HZXbCkpCSqbGd0vK/arcgis/rest/services/Strategic_Land_Use_Plan/FeatureServer',
        "layers": None,
        "portal_page": 'https://www.stlouis-mo.gov/data/datasets/dataset.cfm?id=78',
        "department": 'Planning and Urban Design',
    },
    "lead-service-lines": {
        "title": 'Lead Service Line Inventory',
        "type": 'arcgis',
        "service": 'https://services6.arcgis.com/HZXbCkpCSqbGd0vK/arcgis/rest/services/STLWD_LSLI__Read_Only_View/FeatureServer',
        "layers": None,
        "portal_page": 'https://stlcity.maps.arcgis.com/home/item.html?id=80c69343cc2d418fb1796a342a863aac',
        "department": 'Water Division',
    },
    "market-value-analysis": {
        "title": '2024 Market Value Analysis',
        "type": 'arcgis',
        "service": 'https://services6.arcgis.com/HZXbCkpCSqbGd0vK/arcgis/rest/services/2024_Market_Value_Analysis/FeatureServer',
        "layers": None,
        "portal_page": 'https://stlcity.maps.arcgis.com/home/item.html?id=e71e3ebca1f345a4b7db134d30c5d9ff',
        "department": 'Community Development Administration',
    },
    "vacancy-composite": {
        "title": 'Parcel Vacancy Composite',
        "type": 'arcgis',
        "service": 'https://services6.arcgis.com/HZXbCkpCSqbGd0vK/arcgis/rest/services/SLDC_SLDC_Tol_Def_Vac_NP/FeatureServer',
        "layers": None,
        "portal_page": 'https://stlcity.maps.arcgis.com/home/item.html?id=98a6f429617546be9d9b467c5ad1dafc',
        "department": 'St. Louis Development Corporation',
    },
    "polling-places": {
        "title": 'Polling Centers',
        "type": 'arcgis',
        "service": 'https://services6.arcgis.com/HZXbCkpCSqbGd0vK/arcgis/rest/services/Polling_Centers_WFL1/FeatureServer',
        "layers": None,
        "portal_page": 'https://stlcity.maps.arcgis.com/home/item.html?id=87bc5cf8db58428295792e690397ed75',
        "department": 'Board of Election Commissioners',
    },
    "election-results-nov-2024": {
        "title": 'November 2024 Election Results by Precinct',
        "type": 'arcgis',
        # the geocoded dve layer carries no attribute data; the vote-totals
        # table has the real per-precinct, per-contest results (tabular,
        # joins election-precincts by precinct name).
        "service": 'https://services6.arcgis.com/HZXbCkpCSqbGd0vK/arcgis/rest/services/Nov24_Detailed_Vote_Totals_Test/FeatureServer',
        "layers": None,
        "table": True,
        "portal_page": 'https://stlcity.maps.arcgis.com/home/item.html?id=6e72fa855cd445f7af37d79615f602d0',
        "department": 'Board of Election Commissioners',
    },
    "tornado-damage-2025": {
        "title": 'May 2025 Tornado Damage',
        "type": 'arcgis',
        "service": 'https://services6.arcgis.com/HZXbCkpCSqbGd0vK/arcgis/rest/services/NS_Tornado_Map_WFL1/FeatureServer',
        "layers": None,
        "portal_page": 'https://stlcity.maps.arcgis.com/home/item.html?id=d2f73ad3cd2b434b91c6eacaef94df32',
        "department": 'City Emergency Management Agency',
    },
    "flood-controls": {
        "title": 'Flood Controls',
        "type": 'arcgis',
        "service": 'https://services6.arcgis.com/HZXbCkpCSqbGd0vK/arcgis/rest/services/Flood_Controls_WFL1/FeatureServer',
        "layers": None,
        "portal_page": 'https://stlcity.maps.arcgis.com/home/item.html?id=4a08499ad4054caca42215e4c51aac0e',
        "department": 'Board of Public Service',
    },
    "neighborhood-organizations": {
        "title": 'Neighborhood Organizations',
        "type": 'arcgis',
        "service": 'https://services6.arcgis.com/HZXbCkpCSqbGd0vK/arcgis/rest/services/Neighborhood_Organizations/FeatureServer',
        "layers": None,
        "portal_page": 'https://stlcity.maps.arcgis.com/home/item.html?id=ac198aeb9592458b8591c7258e719ad1',
        "department": 'Neighborhood Stabilization / CSB',
    },
    "property-taxes": {
        "title": 'Property Taxes',
        "type": "static",
        "url": 'https://www.stlouis-mo.gov/data/upload/data-files/prcl.zip',
        "portal_page": "https://www.stlouis-mo.gov/data/datasets/dataset.cfm?id=3",
        "department": "Assessor's Office",
    },
    "electrical-permits": {
        "title": 'Electrical Permits',
        "type": "static",
        "url": 'https://www.stlouis-mo.gov/data/upload/data-files/electrical-permits.zip',
        "portal_page": "https://www.stlouis-mo.gov/data/datasets/dataset.cfm?id=51",
        "department": 'Building Commissioner',
    },
    "mechanical-permits": {
        "title": 'Mechanical Permits',
        "type": "static",
        "url": 'https://www.stlouis-mo.gov/data/upload/data-files/mechanical-permits.zip',
        "portal_page": "https://www.stlouis-mo.gov/data/datasets/dataset.cfm?id=52",
        "department": 'Building Commissioner',
    },
    "plumbing-permits": {
        "title": 'Plumbing Permits',
        "type": "static",
        "url": 'https://www.stlouis-mo.gov/data/upload/data-files/plumbing-permits.zip',
        "portal_page": "https://www.stlouis-mo.gov/data/datasets/dataset.cfm?id=53",
        "department": 'Building Commissioner',
    },
    # Demolition Permits (portal id 24) publishes no zip/CSV like its sibling
    # permit families — its only machine-readable distribution is this live
    # feed behind the city's permit-status site, which the dataset page
    # itself lists as "API/Web Service". Verified: GetDemolitionPermits
    # ignores every query parameter tried (?all, ?days, ?StartDate...) and
    # always answers the same ~24-row set of currently pending/recent
    # applications — it is the "last 30 days" queue, not a historical
    # archive. There is no endpoint for full history; the portal's own
    # years/neighborhoods/30-days dashboards are pre-aggregated charts with
    # no row-level download either.
    "demolition-permits": {
        "title": 'Demolition Permits',
        "type": "static",
        "url": 'https://www.stlcitypermits.com/API/Demolition/GetDemolitionPermits',
        "live_snapshot": True,
        "portal_page": PORTAL + "24",
        "department": 'Building Commissioner',
    },
    # Building Permits (portal id 1) is the one dataset on the portal with
    # *no* machine-readable distribution at all: its 5 listed distributions
    # are all format "Website" (dashboards), confirmed by fetching the
    # dataset page directly — no zip, no CSV, no API/Web Service entry, and
    # GetBuildingPermits/GetPermits-style guesses against
    # stlcitypermits.com all 404. The richest real thing the city publishes
    # is its own "Building Permits By Neighborhood" dashboard table: one row
    # per neighborhood with the city's own pre-aggregated total number,
    # total value, and average days-to-issue for 2021-2026 (the page's
    # default range). That table — scraped verbatim, same technique as the
    # `crime` collection's SLMPD index scrape — is what this collection
    # mirrors; there is no row-level permit data to ship.
    "building-permits": {
        "title": 'Building Permits',
        "type": "static",
        "url": 'https://www.stlouis-mo.gov/data/dashboards/building-permits/neighborhoods.cfm',
        "dashboard_scrape": True,
        "portal_page": PORTAL + "1",
        "department": 'Building Commissioner',
    },
    "street-permits": {
        "title": 'Street Permits',
        "type": "static",
        "url": 'https://www.stlouis-mo.gov/data/upload/data-files/streets/street-permits.csv',
        "portal_page": "https://www.stlouis-mo.gov/data/datasets/dataset.cfm?id=17",
        "department": 'Streets - Street Division',
    },
    "occupancy-permits": {
        "title": 'Occupancy Permits',
        "type": "static",
        "url": 'https://www.stlouis-mo.gov/data/upload/data-files/occupancy-permits.zip',
        "portal_page": "https://www.stlouis-mo.gov/data/datasets/dataset.cfm?id=6",
        "department": 'Building Commissioner',
    },
    "animal-bites": {
        "title": 'Animal Bites',
        "type": "static",
        "url": 'https://static.stlouis-mo.gov/open-data/HEALTH/ANIMAL-CONTROL/ANIMAL_BITES.csv',
        "portal_page": "https://www.stlouis-mo.gov/data/datasets/dataset.cfm?id=130",
        "department": 'Environmental Health Services',
    },
    "parcels-history": {
        "title": "Parcels (Historical, 1997-2020)",
        "type": "static",
        "urls": ["https://static.stlouis-mo.gov/open-data/assessor/legacy/stl_parcels_1997-2000.zip",
                 "https://static.stlouis-mo.gov/open-data/assessor/legacy/stl_parcels_2001-2005.zip",
                 "https://static.stlouis-mo.gov/open-data/assessor/legacy/stl_parcels_2006-2010.zip",
                 "https://static.stlouis-mo.gov/open-data/assessor/legacy/stl_parcels_2011-2015.zip",
                 "https://static.stlouis-mo.gov/open-data/assessor/legacy/stl_parcels_2016-2020.zip"],
        "url": "https://static.stlouis-mo.gov/open-data/assessor/legacy/stl_parcels_1997-2000.zip",
        "portal_page": "https://www.stlouis-mo.gov/data/datasets/dataset.cfm?id=82",
        "department": "Assessor's Office",
    },
    "crime": {
        "title": "Crime (NIBRS)",
        "type": "static",
        "url": "https://www.slmpd.org/crime_stats.shtml",
        "crime_scrape": True,
        "portal_page": "https://www.stlouis-mo.gov/data/datasets/dataset.cfm?id=69",
        "department": "Metropolitan Police Department",
    },
    "historic-landmarks": {
        "title": "Historic Landmarks",
        "type": "arcgis",
        "service": "https://maps8.stlouis-mo.gov/arcgis/rest/services/PDA/Historic_Landmarks/FeatureServer",
        "layers": "Historic Sites",
        "portal_page": "https://maps8.stlouis-mo.gov/arcgis/rest/services/PDA/Historic_Landmarks/FeatureServer",
        "department": "Planning and Urban Design",
    },
    "zip-codes": {
        "title": "ZIP Codes",
        "type": "arcgis",
        "service": "https://maps8.stlouis-mo.gov/arcgis/rest/services/STLOUIS/BOUNDARIES/MapServer",
        "layers": "Zip Codes",
        "portal_page": "https://maps8.stlouis-mo.gov/arcgis/rest/services/STLOUIS/BOUNDARIES/MapServer",
        "department": "Information Technology Services Agency",
    },
    "parking-meters": {
        "title": "Parking Meters",
        "type": "arcgis",
        "service": "https://maps8.stlouis-mo.gov/arcgis/rest/services/STREETS/ParkingServices/MapServer",
        "layers": "PARKING_METERS",
        "portal_page": "https://maps8.stlouis-mo.gov/arcgis/rest/services/STREETS/ParkingServices/MapServer",
        "department": "Streets - Director's Office",
    },
    "street-sweeping": {
        "title": "Street Sweeping Schedule",
        "type": "arcgis",
        "service": "https://maps8.stlouis-mo.gov/arcgis/rest/services/STREETS/Street_Sweeping/MapServer",
        "layers": "Street Sweeping Area Schedule",
        "portal_page": "https://maps8.stlouis-mo.gov/arcgis/rest/services/STREETS/Street_Sweeping/MapServer",
        "department": "Streets - Street Division",
    },
    "business-licenses": {
        "title": "Business Licenses",
        "type": "arcgis",
        "service": "https://maps8.stlouis-mo.gov/arcgis/rest/services/SLDC/Business_Licenses_as_of_October_2025/FeatureServer",
        "layers": None,
        "portal_page": "https://maps8.stlouis-mo.gov/arcgis/rest/services/SLDC/Business_Licenses_as_of_October_2025/FeatureServer",
        "department": "St. Louis Development Corporation",
    },
    "tax-sales": {
        "title": "Tax Sales",
        "type": "arcgis",
        "service": "https://maps8.stlouis-mo.gov/arcgis/rest/services/SLDC/Tax_Sales/FeatureServer",
        "layers": "Tax Sales",
        "portal_page": "https://maps8.stlouis-mo.gov/arcgis/rest/services/SLDC/Tax_Sales/FeatureServer",
        "department": "St. Louis Development Corporation",
    },
    "property-sales": {
        "title": "Property Sales",
        "type": "static",
        "url": "https://www.stlouis-mo.gov/data/upload/data-files/prclsale.zip",
        "portal_page": PORTAL + "31",
        "department": "Assessor's Office",
    },
    # Building Inspections - Existing Structures (portal id 11): unlike
    # demolition-permits/building-permits, this dataset DOES have a working
    # row-level JSON API — GetExistingStructureInspections, listed on the
    # dataset page as "API/Web Service". Verified 2026-12-12: a sibling
    # endpoint on the same page, GetAllInspectionsReporting, documents
    # itself as "only a 90-day search of data, forward or backward" and
    # every StartDate/EndDate/InspectionTypeID/CurrentResult parameter tried
    # against GetExistingStructureInspections was ignored (same response,
    # same size) — so this is a rolling recent-activity window (observed:
    # the last ~30 days), not a historical archive, same live-snapshot
    # pattern as demolition-permits. There is no endpoint for the complaint
    # history before that window.
    "building-inspections": {
        "title": "Building Inspections - Existing Structures",
        "type": "static",
        "url": "https://www.stlcitypermits.com/API/HCES/GetExistingStructureInspections",
        "live_snapshot": True,
        "portal_page": PORTAL + "11",
        "department": "Building Commissioner",
    },
    # Housing Conservation Inspections (portal id 113): same API family and
    # same live-snapshot caveat as building-inspections above —
    # GetHousingConservationInspections is the dataset's only row-level
    # distribution, ignores query parameters, and returns a rolling ~30-day
    # window. It is genuinely row-level inspection data (address, parcel
    # handle, violations, current result), not the district-level
    # HouseConsDist code parcels already carries, so it adds information
    # beyond that column rather than duplicating it.
    "housing-conservation-inspections": {
        "title": "Housing Conservation Inspections",
        "type": "static",
        "url": "https://www.stlcitypermits.com/API/HCES/GetHousingConservationInspections",
        "live_snapshot": True,
        "portal_page": PORTAL + "113",
        "department": "Building Commissioner",
    },
    # Vacant Buildings (portal id 108): the dataset page lists only
    # GetAllVacantBuildings and GetVacantBuildingOverview as distributions
    # (both "API/Web Service"). GetAllVacantBuildings timed out on every
    # attempt (60s, 300s, 500s) — unusable, consistent with this portal
    # often having no working bulk download. GetVacantBuildingOverview
    # instead returns a per-parcel-handle object (9,162 handles as of
    # 2026-12-12) with cumulative counts — months on the list, minor/major
    # violations, CSB complaints, unpaid fee balance — keyed by the
    # Building Division's own registry, not a rolling date window like the
    # inspections feeds above, so it is NOT flagged live_snapshot: it is a
    # full current snapshot of every parcel ever on the list, just with no
    # historical versioning. Distinct from vacancy-composite (SLDC/Tolemi's
    # classification composite of 12 datasets, STREET_ADD/PROPERTY_T/
    # TOLEMI_DEF schema): this is the Building Division's own
    # fee-and-violation registry, with no equivalent columns there.
    "vacant-buildings": {
        "title": "Vacant Buildings",
        "type": "static",
        "url": "https://www.stlcitypermits.com/API/VacantBuilding/GetVacantBuildingOverview",
        "portal_page": PORTAL + "108",
        "department": "Building Commissioner",
    },
}


# ---------------------------------------------------------------------------
# MSD combined-sewer-overflow area — not a city-portal dataset at all. The
# Metropolitan St. Louis Sewer District (MSD) is not a City of St. Louis
# department, and this layer is not on stlouis-mo.gov/data: it is Missouri
# Department of Natural Resources' own statewide "CSO_Areas" ArcGIS service,
# which carries the combined-sewer-system extent for the five Missouri
# authorities that operate one (MSD, plus Macon, Kansas City, St. Joseph).
# `type` stays "arcgis" so fetch.py/assemble.py's existing ArcGIS path
# extracts it exactly like any city service (same `portolan extract arcgis
# --raw` call, verified against this host 2026-12-12); `external: True`
# tells write_metadata.py/finalize_stac.py to attribute Missouri DNR/MSD
# instead of "City of St. Louis", the same way the Overture/census/GTFS
# families are marked not-city-data. `assemble.py` keeps only the
# "Metropolitan St. Louis Sewer District" feature (the LRA='YES' filtering
# pattern, applied to CA_NAME) — the service's other four jurisdictions
# are out of scope for this catalog. Service CRS is NAD83 UTM 15N
# (EPSG:26915); `to_4326` reprojects it like any other ArcGIS extract.
# Nothing is clipped to the city line: MSD's combined-sewer area is larger
# than St. Louis city (it reaches into inner St. Louis County), the same
# "don't clip a regional agency's own extent" rule as transit-stops/routes.
# ---------------------------------------------------------------------------

MSD_CSO_SOURCE = "https://gis.dnr.mo.gov/host/rest/services/waste/CSO_Areas/MapServer"

SOURCES["msd-cso-areas"] = {
    "title": "MSD Combined Sewer Overflow Areas",
    "type": "arcgis",
    "service": MSD_CSO_SOURCE,
    "layers": None,
    # No portal/dataset page exists for this layer — the service itself,
    # exactly the convention already used for floodplain/zip-codes/
    # historic-landmarks, whose portal_page is also their own ArcGIS
    # service URL.
    "portal_page": MSD_CSO_SOURCE,
    "department": "Metropolitan St. Louis Sewer District",
    "external": True,
    "producer": "Missouri Department of Natural Resources",
    "producer_url": "https://dnr.mo.gov/",
    "attribution": ("Missouri Department of Natural Resources, Missouri "
                    "Office of Geospatial Information; feature selected: "
                    "Metropolitan St. Louis Sewer District"),
    "license_url": MSD_CSO_SOURCE,
}


# ---------------------------------------------------------------------------
# Area Schools — NCES public + private K-12 schools with grade levels, for
# the City of St. Louis AND St. Louis County. Federal data, like the
# `demographics/` census family (AGENTS.md rule 7), but deliberately placed
# in `education-and-training` next to the city's own `schools` facility
# registry rather than in the demographics sub-catalog: this is the
# education topic's county+grade-level universe, the thing `schools` itself
# says it lacks (its AGENTS.md: "neither the mirrored extract nor the
# upstream ArcGIS layer carries a grade/level column").
#
# Two NCES products, different vintages, merged into one collection:
#   - Public: "Public School Characteristics 2024-25" (NCES EDGE program,
#     built on the Common Core of Data), served as a CSV export of the
#     ArcGIS Hub item below. The plain convenience download links on the
#     dataset page 400; the ArcGIS Hub export API (`.../csv?redirect=
#     true&layers=1`) is the one that actually serves bytes (verified
#     2026-12-13).
#   - Private: "Private School Universe Survey (PSS) 2023-24" public-use
#     data (Institute of Education Sciences), a zipped CSV with a codebook
#     PDF decoding its coded grade-level and level-of-instruction columns.
#     PSS is biennial (IES: "a biennial data collection"); the next
#     collection covers 2025-26.
#
# `type` stays "static" (fetch.py's generic download path handles both
# files; `area_schools_fetch: True` below swaps in a dedicated fetch
# function because the public URL's only "filename" is a query string).
# `external: True` attributes NCES/IES rather than a city department, same
# mechanism as msd-cso-areas. License: both are federal works, public
# domain under 17 U.S.C. §105 — attested directly in the ArcGIS Hub item's
# own `licenseInfo` field, which points at resources.data.gov's open-
# licenses page (verified 2026-12-13: `curl .../items/<id>?f=json` →
# licenseInfo contains that URL). The PSS/IES page states no license of its
# own, but it is the same federal agency's work under the same statute, so
# the same citation applies (researched, not assumed per-page).
#
# tools/assemble.py builds the merged GeoParquet directly with DuckDB
# spatial (ST_Point from each file's lon/lat columns, grade/level decoded
# in SQL) rather than fetch.py's generic CSV path — the two sources need a
# union and a shared level/grade vocabulary before they are one collection.
# ---------------------------------------------------------------------------

AREA_SCHOOLS_PUBLIC_URL = ("https://hub.arcgis.com/api/download/v1/items/"
                           "5cd68dad64f641f6b847367493e92657/csv"
                           "?redirect=true&layers=1")
AREA_SCHOOLS_PUBLIC_PAGE = ("https://data-nces.opendata.arcgis.com/datasets/"
                            "nces::public-school-characteristics-current")
AREA_SCHOOLS_PSS_URL = "https://nces.ed.gov/surveys/pss/zip/pss2324_pu_csv.zip"
AREA_SCHOOLS_PSS_PAGE = (
    "https://ies.ed.gov/use-work/resource-library/resource/other-resource/"
    "2023-24-private-school-universe-survey-pss-public-use-data")
AREA_SCHOOLS_CODEBOOK = "https://nces.ed.gov/surveys/pss/pdf/codebook2023_24.pdf"
NCES_OPEN_LICENSE_URL = "https://resources.data.gov/open-licenses/"

SOURCES["area-schools"] = {
    "title": "Area Schools — Public and Private, with Grade Levels (NCES)",
    "type": "static",
    "url": AREA_SCHOOLS_PUBLIC_URL,
    "urls": [AREA_SCHOOLS_PUBLIC_URL, AREA_SCHOOLS_PSS_URL],
    "area_schools_fetch": True,
    "portal_page": AREA_SCHOOLS_PUBLIC_PAGE,
    "department": "National Center for Education Statistics (NCES)",
    "external": True,
    "producer": ("National Center for Education Statistics (NCES), "
                "Institute of Education Sciences, U.S. Department of "
                "Education"),
    "producer_url": "https://nces.ed.gov/",
    "attribution": ("U.S. Department of Education — National Center for "
                    "Education Statistics (NCES)"),
    "license_url": NCES_OPEN_LICENSE_URL,
}


# ---------------------------------------------------------------------------
# Tornado Assistance — FEMA DR-4877 Individual and Households Program (IHP)
# valid registrations for the May 16, 2025 St. Louis tornado. Federal data,
# like area-schools/msd-cso-areas above — not a city-portal dataset, and not
# an ArcGIS/static-file download: OpenFEMA's **v2** REST API
# (`IndividualsAndHouseholdsProgramValidRegistrations`; v1 404s — see
# NOTES-data-findings.md), paginated with OData `$filter`/`$top`/`$skip`.
#
# `disasterNumber eq 4877` alone returns every county FEMA attached to this
# disaster; the storm's damage path crossed the city/county line, so this
# pulls BOTH St. Louis city (`fips eq '29510'`, 14,716 rows) AND St. Louis
# County (`fips eq '29189'`, 1,483 rows) in one filtered query — 16,199 rows
# total (measured 2026-12-13; 112 more rows carry some other county's fips
# and are excluded). `type` stays "static" (`openfema_fetch: True` swaps in
# a dedicated paginated fetch, same mechanism as `area_schools_fetch`).
#
# No checksummable `source` asset: unlike area-schools' two flat-file
# downloads, this is a live, filtered, paginated query against a dataset
# FEMA keeps refreshing until the disaster closes out (rule 3's "pinning a
# checksum to a query endpoint would rot" reasoning) — `rel: via` only,
# pointing at the OpenFEMA dataset page, which also carries the field-level
# data dictionary this collection's column notes are sourced from.
#
# `censusGeoid` is the 12-character Census Block Group GEOID FEMA geocodes
# from the applicant's damaged-dwelling address — NOT the same as `fips`,
# the applicant's self-reported county: 1,699 of the 14,716 city (fips
# 29510) rows geocode into a St. Louis *County* (29189-prefixed) block
# group, and 327 more are FEMA's own `NO_INTERSECT` (address did not fall
# within any Census geography) — see AGENTS.md. The `-joined` block-group
# aggregate (tools/make_joined_pmtiles.py) keys strictly on `censusGeoid`
# against `acs-block-groups`, which is scoped to the city, so county-
# geocoded and NO_INTERSECT rows have no geometry there and are not part of
# the mapped aggregate; they remain in the full tabular file.
# ---------------------------------------------------------------------------

OPENFEMA_IHP_BASE = ("https://www.fema.gov/api/open/v2/"
                     "IndividualsAndHouseholdsProgramValidRegistrations")
OPENFEMA_IHP_DATASET_PAGE = ("https://www.fema.gov/openfema-data-page/"
                             "individuals-and-households-program-valid-"
                             "registrations-v2")
FEMA_DISASTER_NUMBER = 4877
FEMA_FIPS = ("29510", "29189")  # St. Louis city, St. Louis County
FEDERAL_OPEN_LICENSE_URL = "https://resources.data.gov/open-licenses/"

SOURCES["tornado-assistance"] = {
    "title": "Tornado Assistance Registrations (FEMA DR-4877)",
    "type": "static",
    "url": OPENFEMA_IHP_BASE,
    "openfema_fetch": True,
    # No single GET returns the whole dataset — the server caps each
    # response at 1000-10000 rows regardless of $top (confirmed
    # 2026-12-13) — so this is exempt from the "every url gets a source
    # asset" check the same way crime_scrape/dashboard_scrape are
    # (tests/test_catalog.py check_source_manifest).
    "paginated_query": True,
    "portal_page": OPENFEMA_IHP_DATASET_PAGE,
    "department": "Federal Emergency Management Agency (FEMA)",
    "external": True,
    "producer": "Federal Emergency Management Agency (FEMA)",
    "producer_url": "https://www.fema.gov/",
    "attribution": "Federal Emergency Management Agency (FEMA) — OpenFEMA",
    "license_url": FEDERAL_OPEN_LICENSE_URL,
}


# ---------------------------------------------------------------------------
# Mortgage Lending — FFIEC/CFPB Home Mortgage Disclosure Act (HMDA) Loan
# Application Register (LAR), St. Louis city (county FIPS 29510). Federal
# data, same "not a city dataset" family as tornado-assistance above.
#
# Source: the FFIEC HMDA Data Browser's CSV export API, one static file per
# filing year (`?years=<Y>&counties=29510`). The endpoint 301-redirects
# (NOTES-data-findings.md) — `curl -L` or a plain urllib GET without
# redirect-following returns a 180-byte stub, not the CSV.
#
# Years: 2022-2025 only, not the full 2019-2025 range evaluated. HMDA
# switched applicants' `census_tract` numbering from 2010-vintage to
# 2020-vintage Census tracts starting with the 2022 filing year (measured
# 2026-12-13: county 29510's distinct tract set for 2022 and 2025 are
# IDENTICAL; 2019 and 2021 each differ from 2025 by 4 tracts that were
# renumbered in the 2020 Census). `acs-tracts` here is GENZ2024 (2020-
# vintage) geometry, so 2019-2021 rows would silently mis-join ~4 tracts'
# worth of loans onto the wrong (now-dissolved) tract polygons. 2022-2025 is
# tract-vintage-consistent with `acs-tracts` and small (~15.8 MB combined,
# 41,481 rows) — shipped as one collection with a `year` column
# (`activity_year`) rather than 2025-only, for the trend depth a single
# year can't give.
#
# Column curation keeps the public LAR schema's equity-relevant columns:
# derived_race/derived_ethnicity/derived_sex (CFPB's own single-category
# aggregates — not the 5-slot applicant_race-1..5/ethnicity-1..5 raw
# fields, which this collection drops), action_taken (decoded in column
# notes — 1 Loan originated / 2 Approved not accepted / 3 Denied / 4
# Withdrawn / 5 Closed incomplete / 6 Purchased loan / 7 Preapproval denied
# / 8 Preapproval approved not accepted), denial_reason-1..4, loan/tract
# economics. No applicant-identifying fields exist in the public LAR at
# all (HMDA's privacy-protection rules already strip name/address/exact
# age — applicant_age ships pre-banded, e.g. "25-34").
#
# `type` stays "static" (`hmda_fetch: True` swaps in a dedicated
# multi-year fetch). Unlike tornado-assistance, each year's CSV IS a
# checksummable `source` asset (SOURCE_FILES below): a published HMDA LAR
# year is a fixed historical file, not a live filtered query.
# ---------------------------------------------------------------------------

HMDA_CSV_BASE = "https://ffiec.cfpb.gov/v2/data-browser-api/view/csv"
HMDA_COUNTY_FIPS = "29510"
HMDA_YEARS = (2022, 2023, 2024, 2025)
HMDA_FIELDS_PAGE = ("https://ffiec.cfpb.gov/documentation/publications/"
                    "loan-level-datasets/lar-data-fields")


def hmda_csv_url(year: int) -> str:
    return f"{HMDA_CSV_BASE}?years={year}&counties={HMDA_COUNTY_FIPS}"


SOURCES["mortgage-lending"] = {
    "title": "Mortgage Lending (HMDA LAR) — St. Louis City",
    "type": "static",
    "url": hmda_csv_url(HMDA_YEARS[-1]),
    "urls": [hmda_csv_url(y) for y in HMDA_YEARS],
    "hmda_fetch": True,
    "portal_page": HMDA_FIELDS_PAGE,
    "department": "Federal Financial Institutions Examination Council (FFIEC)",
    "external": True,
    "producer": ("Federal Financial Institutions Examination Council "
                "(FFIEC) / Consumer Financial Protection Bureau (CFPB)"),
    "producer_url": "https://ffiec.cfpb.gov/",
    "attribution": "FFIEC / Consumer Financial Protection Bureau (CFPB) — HMDA",
    "license_url": FEDERAL_OPEN_LICENSE_URL,
}


# ---------------------------------------------------------------------------
# Overture Maps collections — NOT City of St. Louis data.
#
# St. Louis extracts of the Overture Maps Foundation's global open datasets
# (https://overturemaps.org), included to demonstrate blending other
# St. Louis-relevant open data into the catalog. GeoParquet is extracted from
# Overture's release bucket over the same bbox as the city-boundary
# collection; PMTiles are NOT built here — each collection references
# Overture's own release-pinned global theme tiles, so the visual layer stays
# byte-identical to what explore.overturemaps.org serves.
#
# `types` lists the theme's type= partitions merged into the collection (a
# multi-type merge carries an `overture_type` column, like the multi-layer
# ArcGIS merges carry `source_layer`). `docs` is the Overture schema guide
# for the theme — the closest thing to a portal page, used for rel: via and
# license links. Licenses are per-theme, from
# https://docs.overturemaps.org/attribution/.
# ---------------------------------------------------------------------------

OVERTURE_RELEASE = "2026-11-18.0"
OVERTURE_S3 = f"s3://overturemaps-us-west-2/release/{OVERTURE_RELEASE}"
# Overture removes old tile builds from its bucket (it keeps about four
# releases), so the global tiles cannot stay pinned to a release once it
# ages out. 2026-07-22.0 — the release this catalog was extracted from
# before this bump — was deleted upstream entirely (data AND tiles both
# 404), which is what forced this re-extract. Bumping both constants to the
# same, currently-live release (checked against the S3 release and
# overturemaps-extras tiles listings) means the extract and the tiles it
# links to are no longer out of step; a future bump that can only move the
# tiles forward (because the matching data release aged out of the bucket
# first) would reintroduce the gap, and every place that states the release
# names that mismatch when it happens.
OVERTURE_TILES_RELEASE = "2026-11-18.0"
OVERTURE_TILES = ("https://overturemaps-extras-us-west-2.s3.us-west-2"
                  f".amazonaws.com/tiles/{OVERTURE_TILES_RELEASE}")

OVERTURE_SOURCES = {
    "overture-buildings": {
        "title": "Overture Buildings",
        "type": "overture",
        "theme": "buildings",
        "types": ["building", "building_part"],
        "docs": "https://docs.overturemaps.org/guides/buildings/",
        "license": "ODbL-1.0",
    },
    "overture-addresses": {
        "title": "Overture Addresses",
        "type": "overture",
        "theme": "addresses",
        "types": ["address"],
        "docs": "https://docs.overturemaps.org/guides/addresses/",
        # The addresses theme aggregates open government address datasets;
        # each source keeps its own open license, recorded per feature in
        # the `sources` column.
        "license": "other",
    },
    "overture-transportation": {
        "title": "Overture Transportation",
        "type": "overture",
        "theme": "transportation",
        "types": ["segment", "connector"],
        "docs": "https://docs.overturemaps.org/guides/transportation/",
        "license": "ODbL-1.0",
    },
    "overture-places": {
        "title": "Overture Places",
        "type": "overture",
        "theme": "places",
        "types": ["place"],
        "docs": "https://docs.overturemaps.org/guides/places/",
        # Mixed permissive sources (CDLA-Permissive-2.0, Apache-2.0, CC0);
        # no single SPDX id covers the theme.
        "license": "other",
    },
    "overture-divisions": {
        "title": "Overture Divisions",
        "type": "overture",
        "theme": "divisions",
        "types": ["division", "division_area", "division_boundary"],
        "docs": "https://docs.overturemaps.org/guides/divisions/",
        "license": "ODbL-1.0",
    },
    "overture-infrastructure": {
        "title": "Overture Infrastructure",
        "type": "overture",
        "theme": "base",
        "types": ["infrastructure"],
        "docs": "https://docs.overturemaps.org/guides/base/",
        "license": "ODbL-1.0",
    },
    "overture-land": {
        "title": "Overture Land",
        "type": "overture",
        "theme": "base",
        "types": ["land"],
        "docs": "https://docs.overturemaps.org/guides/base/",
        "license": "ODbL-1.0",
    },
    "overture-land-cover": {
        "title": "Overture Land Cover",
        "type": "overture",
        "theme": "base",
        "types": ["land_cover"],
        "docs": "https://docs.overturemaps.org/guides/base/",
        "license": "ODbL-1.0",
    },
    "overture-land-use": {
        "title": "Overture Land Use",
        "type": "overture",
        "theme": "base",
        "types": ["land_use"],
        "docs": "https://docs.overturemaps.org/guides/base/",
        "license": "ODbL-1.0",
    },
    "overture-water": {
        "title": "Overture Water",
        "type": "overture",
        "theme": "base",
        "types": ["water"],
        "docs": "https://docs.overturemaps.org/guides/base/",
        "license": "ODbL-1.0",
    },
}

SOURCES.update(OVERTURE_SOURCES)


# ---------------------------------------------------------------------------
# Census & demographics (wave 6) — federal and third-party data, not the
# city's. Six collections in the `demographics` group:
#
#   acs-block-groups / acs-tracts — American Community Survey 2020–2024
#     5-year estimates, pulled from the table-based Summary File (no API key;
#     the Data API now requires one). Every estimate ships with its margin of
#     error (90% confidence level, per Census publication practice) and the
#     headline medians/rates with a coefficient of variation.
#   lodes-jobs / lodes-commutes — LEHD LODES 8 (2023): block-level jobs
#     aggregated to block groups, plus home→work flows.
#   holc-redlining — 1930s HOLC security grades for St. Louis, from the
#     University of Richmond's Mapping Inequality project (via the
#     cboettig/mappinginequality GeoParquet on Source Cooperative).
#   cdc-places — CDC PLACES model-based health estimates per tract.
#
# Geometries come from the 2024 cartographic boundary files (GENZ2024), not
# TIGER/Line: TIGER extends block groups into the Mississippi channel, the
# 500k CB files clip to the shoreline. 2024 vintage matches ACS 2020–2024.
# Bumping ACS_RELEASE or LODES_YEAR means re-running
# fetch_census → assemble → finalize so data, metadata and styles move in
# lockstep.
# ---------------------------------------------------------------------------

ACS_RELEASE = "2024"  # ACS 5-year vintage: 2020–2024 estimates
ACS_SF = ("https://www2.census.gov/programs-surveys/acs/summary_file/"
          f"{ACS_RELEASE}/table-based-SF")
CB_SHP = "https://www2.census.gov/geo/tiger/GENZ2024/shp"
LODES_YEAR = "2023"
LODES_BASE = "https://lehd.ces.census.gov/data/lodes/LODES8/mo"
PLACES_API = "https://data.cdc.gov/resource/cwsq-ngmh"
HOLC_PARQUET = ("https://data.source.coop/cboettig/mappinginequality/"
                "mappinginequality.parquet")
CENSUS_LICENSE_URL = ("https://www.census.gov/topics/research/"
                      "research-transparency-public-access/open-data.html")

CENSUS_SOURCES = {
    "acs-block-groups": {
        "title": "ACS Demographics — Block Groups",
        "type": "census",
        "dataset": "acs-bg",
        "docs": "https://www.census.gov/programs-surveys/acs.html",
        "attribution": "U.S. Census Bureau",
        "license": "other",
        "license_url": CENSUS_LICENSE_URL,
    },
    "acs-tracts": {
        "title": "ACS Demographics — Tracts",
        "type": "census",
        "dataset": "acs-tract",
        "docs": "https://www.census.gov/programs-surveys/acs.html",
        "attribution": "U.S. Census Bureau",
        "license": "other",
        "license_url": CENSUS_LICENSE_URL,
    },
    "lodes-jobs": {
        "title": "LODES Jobs",
        "type": "census",
        "dataset": "lodes-jobs",
        "docs": "https://lehd.ces.census.gov/data/",
        "attribution": "U.S. Census Bureau",
        "license": "other",
        "license_url": CENSUS_LICENSE_URL,
    },
    "lodes-commutes": {
        "title": "LODES Commute Flows",
        "type": "census",
        "dataset": "lodes-od",
        "docs": "https://lehd.ces.census.gov/data/",
        "attribution": "U.S. Census Bureau",
        "license": "other",
        "license_url": CENSUS_LICENSE_URL,
    },
    "holc-redlining": {
        "title": "HOLC Redlining Grades (1930s)",
        "type": "census",
        "dataset": "holc",
        "docs": "https://dsl.richmond.edu/panorama/redlining/",
        "attribution": "Mapping Inequality, Digital Scholarship Lab, "
                       "University of Richmond",
        "license": "CC-BY-NC-SA-4.0",
        "license_url": "https://creativecommons.org/licenses/by-nc-sa/4.0/",
    },
    "cdc-places": {
        "title": "CDC PLACES Health Measures",
        "type": "census",
        "dataset": "places",
        "docs": "https://www.cdc.gov/places/",
        "attribution": "Centers for Disease Control and Prevention",
        "license": "other",
        "license_url": "https://www.cdc.gov/other/agencymaterials.html",
    },
}

SOURCES.update(CENSUS_SOURCES)


# ---------------------------------------------------------------------------
# Metro Transit (GTFS) — not city data either.
#
# Two collections in the transportation group, both derived from one file:
# the static General Transit Feed Specification archive that Bi-State
# Development Agency dba Metro publishes on its developer-resources page.
# Bi-State is a bi-state compact agency, not a city department, and its
# service area covers St. Louis city, St. Louis County and the Illinois
# Metro East — so these collections are deliberately WIDER than every city
# layer here, and nothing about them is clipped to the city line.
#
# GTFS is the one source in this catalog that arrives as neither a
# geospatial format nor a live service: it is a zip of CSVs. `tools/
# fetch_gtfs.py` downloads it and derives points from stops.txt and
# LineStrings from shapes.txt, joining trips/stop_times/routes/calendar for
# the service counts; `dataset` selects which of the two it builds.
#
# The feed carries no feed_info.txt, so there is no feed_version to pin. The
# archive's ETag and sha2-256 identify the snapshot instead (both stable
# across requests, unlike Last-Modified, which this host sets to the time of
# the request). A new feed means re-running
# fetch_gtfs → assemble → make_pmtiles → finalize in lockstep, plus
# tools/fetch_source_meta.py --refresh transit-stops transit-routes so the
# source asset's digest matches the bytes the agency is serving now.
#
# License: Metro grants a "non-exclusive, limited and revocable" right to
# use, reproduce and redistribute the data under the Terms of Use quoted on
# the developer page — not a standard open licence, so SPDX "other", with
# that page as the license link.
# ---------------------------------------------------------------------------

# The URL the developer page publishes. It 301s to
# https://gtfs.metrostlouis.org/google_transit.zip, which serves the same
# bytes; the documented entry point is the one recorded here.
GTFS_FEED_URL = "https://www.metrostlouis.org/Transit/google_transit.zip"
GTFS_DEV_PAGE = "https://www.metrostlouis.org/developer-resources/"
GTFS_SPEC = "https://gtfs.org/documentation/schedule/reference/"
GTFS_AGENCY = "Bi-State Development Agency dba Metro (Metro Transit)"

GTFS_SOURCES = {
    "transit-stops": {
        "title": "Metro Transit Stops",
        "type": "gtfs",
        "dataset": "stops",
        "url": GTFS_FEED_URL,
        "docs": GTFS_DEV_PAGE,
        "attribution": GTFS_AGENCY,
        "license": "other",
        "license_url": GTFS_DEV_PAGE,
    },
    "transit-routes": {
        "title": "Metro Transit Routes",
        "type": "gtfs",
        "dataset": "routes",
        "url": GTFS_FEED_URL,
        "docs": GTFS_DEV_PAGE,
        "attribution": GTFS_AGENCY,
        "license": "other",
        "license_url": GTFS_DEV_PAGE,
    },
}

SOURCES.update(GTFS_SOURCES)


# ---------------------------------------------------------------------------
# The city's own files, published as `source`-role assets on each collection.
#
# formats.md: "A mirror SHOULD also include the original data as an asset when
# it is directly downloadable (not just an API)." So a Shapefile zip, GeoJSON
# or CSV the city serves gets an asset pointing straight at stlouis-mo.gov —
# the mirror never becomes the only way to reach the original. An ArcGIS
# service is an API, not a download, so it stays a `rel: via` link instead;
# pinning size and checksum to a live query endpoint would rot on the next
# upstream edit.
#
# `primary: True` marks the file this collection was actually built from
# (cross-checked against SOURCES by tests/test_catalog.py). The rest are the
# city's alternate distributions of the same layer, listed because a consumer
# may want the Shapefile's exact field widths or the CSV's raw text.
#
# Only files that are genuinely THIS layer are listed. The portal bundles
# unrelated downloads on shared dataset pages — par.zip and codes.zip (lookup
# tables) on the zoning page, LRA_OFFERS.csv on the LRA page, CADDrawings.zip
# on the blocks page — and those belong to other datasets or to no collection
# here, so listing them as this collection's source would be a lie. Two
# candidates were dropped because the city no longer serves them:
# STLSBDs.geojson (404) and STL-Police-Districts-2014-2.zip (0-byte HTML).
# ---------------------------------------------------------------------------

SF_STATIC = "https://static.stlouis-mo.gov/open-data"
SF_FILES = "https://www.stlouis-mo.gov/data/upload/data-files"

SOURCE_FILES = {
    "parcels": [
        {"key": "source-shapefile", "url": f"{SF_STATIC}/ASSESSOR/PARCELS.zip",
         "title": "Parcels — the Assessor's zipped Shapefile"},
        {"key": "source-csv", "url": f"{SF_STATIC}/PLANNING/parcels/parcels-basic-info.csv",
         "title": "Parcels — basic info as CSV",
         "description": "One row per parcel with the headline attributes, no geometry."},
    ],
    # The five era zips moved off data-files/ to assessor/legacy/ (seen
    # 2026-12-09, Last-Modified 2026-10-26). Byte counts are identical to
    # the ones captured at data-files/, so only the path changed. The old
    # path now 404s — but HEAD there answers 200 with Content-Length: 0,
    # so probe these with a ranged GET, never HEAD.
    "parcels-history": [
        {"key": "source-1997-2000", "primary": True,
         "url": f"{SF_STATIC}/assessor/legacy/stl_parcels_1997-2000.zip",
         "title": "Historical parcels 1997–2000 (zipped Shapefiles)"},
        {"key": "source-2001-2005", "primary": True,
         "url": f"{SF_STATIC}/assessor/legacy/stl_parcels_2001-2005.zip",
         "title": "Historical parcels 2001–2005 (zipped Shapefiles)"},
        {"key": "source-2006-2010", "primary": True,
         "url": f"{SF_STATIC}/assessor/legacy/stl_parcels_2006-2010.zip",
         "title": "Historical parcels 2006–2010 (zipped Shapefiles)"},
        {"key": "source-2011-2015", "primary": True,
         "url": f"{SF_STATIC}/assessor/legacy/stl_parcels_2011-2015.zip",
         "title": "Historical parcels 2011–2015 (zipped Shapefiles)"},
        {"key": "source-2016-2020", "primary": True,
         "url": f"{SF_STATIC}/assessor/legacy/stl_parcels_2016-2020.zip",
         "title": "Historical parcels 2016–2020 (zipped Shapefiles)"},
        {"key": "source-csv-2017-2025", "url": f"{SF_STATIC}/assessor/Parcels-CSV-2017-2025.zip",
         "title": "Parcel attributes 2017–2025 (zipped CSVs)",
         "description": "The later, CSV-only continuation of the series; not "
                        "merged into this collection, which stops at 2020."},
    ],
    "neighborhoods": [
        {"key": "source-shapefile", "url": f"{SF_STATIC}/planning/neighborhoods/neighborhoods.zip",
         "title": "Neighborhood boundaries (zipped Shapefile)"},
    ],
    "city-boundary": [
        {"key": "source-shapefile", "url": f"{SF_FILES}/stl_boundary.zip",
         "title": "City boundary (zipped Shapefile)"},
    ],
    "city-blocks": [
        {"key": "source-shapefile", "url": f"{SF_FILES}/blocks_shape.zip",
         "title": "City blocks (zipped Shapefile)"},
    ],
    "streets": [
        {"key": "source-shapefile", "url": f"{SF_FILES}/streets.zip",
         "title": "City streets (zipped Shapefile)"},
    ],
    "parks": [
        {"key": "source-shapefile", "url": f"{SF_FILES}/parks.zip",
         "title": "City parks (zipped Shapefile)"},
    ],
    "zoning": [
        {"key": "source-shapefile", "url": f"{SF_FILES}/zoning.zip",
         "title": "Zoning districts (zipped Shapefile)"},
    ],
    "land-use": [
        {"key": "source-shapefile", "url": f"{SF_FILES}/SLUPShapefiles2019.zip",
         "title": "Strategic Land Use Plan 2019 (zipped Shapefiles)",
         "description": "The 2019 SLUP shapefiles. The collection itself "
                        "mirrors the 2025 plan from the live service."},
    ],
    "historic-districts": [
        {"key": "source-shapefile", "url": f"{SF_FILES}/historic_dist.zip",
         "title": "Historic districts (zipped Shapefile)"},
    ],
    "city-trees": [
        {"key": "source-geojson", "url": f"{SF_STATIC}/FORESTRY/CITY_TREES.geojson",
         "title": "City trees (GeoJSON)"},
        {"key": "source-shapefile", "url": f"{SF_STATIC}/FORESTRY/CITY_TREES.zip",
         "title": "City trees (zipped Shapefile)"},
    ],
    "tif-districts": [
        {"key": "source-geojson", "url": f"{SF_STATIC}/SLDC/INCENTIVES/TIF/STLTIFs.geojson",
         "title": "TIF districts (GeoJSON)"},
        {"key": "source-shapefile", "url": f"{SF_STATIC}/SLDC/INCENTIVES/TIF/STLTIFs_Shapefile.zip",
         "title": "TIF districts (zipped Shapefile)"},
        {"key": "source-csv", "url": f"{SF_STATIC}/SLDC/INCENTIVES/TIF/STLTIFs.csv",
         "title": "TIF districts (CSV, no geometry)"},
    ],
    "opportunity-zones": [
        {"key": "source-geojson", "url": f"{SF_FILES}/OpportunityZones.geojson",
         "title": "Opportunity zones (GeoJSON)"},
        {"key": "source-shapefile", "url": f"{SF_FILES}/OpportunityZones.zip",
         "title": "Opportunity zones (zipped Shapefile)"},
    ],
    "lra-property": [
        {"key": "source-csv", "url": f"{SF_STATIC}/SLDC/REAL-ESTATE/LRA_INVENTORY.csv",
         "title": "LRA inventory (CSV, no geometry)"},
        {"key": "source-csv-available", "url": f"{SF_STATIC}/SLDC/REAL-ESTATE/LRA_INVENTORY_AVAILABLE.csv",
         "title": "LRA inventory — available properties only (CSV, no geometry)"},
    ],
    "community-improvement-districts": [
        {"key": "source", "primary": True,
         "url": f"{SF_STATIC}/SLDC/TAXING-DISTRICTS/CID/STLCIDs.geojson",
         "title": "Community improvement districts (GeoJSON)"},
        {"key": "source-shapefile", "url": f"{SF_STATIC}/SLDC/TAXING-DISTRICTS/CID/STLCIDs_Shapefile.zip",
         "title": "Community improvement districts (zipped Shapefile)"},
    ],
    "special-business-districts": [
        {"key": "source", "primary": True,
         "url": f"{SF_STATIC}/SLDC/TAXING-DISTRICTS/SBD/STLSBDs_Shapefile.zip",
         "title": "Special business districts (zipped Shapefile)"},
    ],
    "tax-abated-parcels": [
        {"key": "source", "primary": True,
         "url": f"{SF_STATIC}/SLDC/TAX-ABATEMENT/taxabatedparcels.geojson",
         "title": "Tax-abated parcels (GeoJSON)"},
        {"key": "source-shapefile", "url": f"{SF_STATIC}/SLDC/TAX-ABATEMENT/taxabatedparcels.zip",
         "title": "Tax-abated parcels (zipped Shapefile)"},
    ],
    "wards": [
        {"key": "source", "primary": True,
         "url": f"{SF_STATIC}/planning/wards/wards_2020.zip",
         "title": "Ward boundaries 2020 (zipped Shapefile)"},
    ],
    "wards-2010": [
        {"key": "source", "primary": True,
         "url": f"{SF_STATIC}/planning/wards/wards_2010.zip",
         "title": "Ward boundaries 2010 (zipped Shapefile)"},
    ],
    "election-precincts": [
        {"key": "source", "primary": True,
         "url": f"{SF_STATIC}/BOEC/Precincts_Current.zip",
         "title": "Current election precincts (zipped Shapefile)"},
    ],
    "csb-311-requests": [
        {"key": "source", "primary": True, "url": f"{SF_FILES}/csb.zip",
         "title": "Citizens' Service Bureau requests (zipped CSVs, one per year)"},
    ],
    "property-taxes": [
        {"key": "source", "primary": True, "url": f"{SF_FILES}/prcl.zip",
         "title": "Property taxes (zipped Microsoft Access database)"},
    ],
    "property-sales": [
        {"key": "source", "primary": True, "url": f"{SF_FILES}/prclsale.zip",
         "title": "Property sales (zipped Microsoft Access database)"},
    ],
    "electrical-permits": [
        {"key": "source", "primary": True, "url": f"{SF_FILES}/electrical-permits.zip",
         "title": "Electrical permits (zipped CSV)"},
    ],
    "mechanical-permits": [
        {"key": "source", "primary": True, "url": f"{SF_FILES}/mechanical-permits.zip",
         "title": "Mechanical permits (zipped CSV)"},
    ],
    "plumbing-permits": [
        {"key": "source", "primary": True, "url": f"{SF_FILES}/plumbing-permits.zip",
         "title": "Plumbing permits (zipped CSV)"},
    ],
    "demolition-permits": [
        {"key": "source", "primary": True,
         "url": 'https://www.stlcitypermits.com/API/Demolition/GetDemolitionPermits',
         "title": "Demolition permits — current/pending applications "
                  "(JSON, live feed; the portal lists no historical bulk "
                  "download for this dataset)"},
    ],
    # Building Permits: deliberately NOT in SOURCE_FILES (no `source`
    # asset) — verified 2026-12-12 that the dashboard page itself is not
    # byte-stable across requests (a per-request CSRF token and a "page
    # generated" timestamp are embedded in the HTML even though the data
    # table is unchanged), so a pinned file:checksum on it would never
    # validate on the next sync. Same reasoning as rule 3's live-ArcGIS-
    # service case: this is a live rendering, not a downloadable file, so
    # it gets a `rel: via` link instead (added in finalize_stac.py).
    "occupancy-permits": [
        {"key": "source", "primary": True, "url": f"{SF_FILES}/occupancy-permits.zip",
         "title": "Occupancy permits (zipped CSV)"},
    ],
    "street-permits": [
        {"key": "source", "primary": True, "url": f"{SF_FILES}/streets/street-permits.csv",
         "title": "Street permits (CSV)"},
    ],
    "animal-bites": [
        {"key": "source", "primary": True,
         "url": f"{SF_STATIC}/HEALTH/ANIMAL-CONTROL/ANIMAL_BITES.csv",
         "title": "Animal bites (CSV)"},
    ],
    "building-inspections": [
        {"key": "source", "primary": True,
         "url": 'https://www.stlcitypermits.com/API/HCES/GetExistingStructureInspections',
         "title": "Building inspections — existing structures, rolling "
                  "~30-day window (JSON, live feed; the portal lists no "
                  "historical bulk download for this dataset)"},
    ],
    "housing-conservation-inspections": [
        {"key": "source", "primary": True,
         "url": 'https://www.stlcitypermits.com/API/HCES/GetHousingConservationInspections',
         "title": "Housing conservation inspections, rolling ~30-day "
                  "window (JSON, live feed; the portal lists no "
                  "historical bulk download for this dataset)"},
    ],
    "vacant-buildings": [
        {"key": "source", "primary": True,
         "url": 'https://www.stlcitypermits.com/API/VacantBuilding/GetVacantBuildingOverview',
         "title": "Vacant buildings — per-parcel overview counts (JSON, "
                  "live feed; GetAllVacantBuildings, the portal's other "
                  "listed distribution, timed out on every attempt)"},
    ],
    # Not a city file, but the same rule applies: the agency's own GTFS
    # archive is directly downloadable, so it is published as a `source`
    # asset pointing at metrostlouis.org and this mirror never becomes the
    # only route to it. Both transit collections are derived from this one
    # file, so both list it.
    "transit-stops": [
        {"key": "source", "primary": True, "url": GTFS_FEED_URL,
         "title": "Metro Transit static GTFS feed (zip of CSVs)",
         "description": "The whole feed, not just this collection's slice — "
                        "stops.txt is one of its eight files, and the stop "
                        "geometry here is derived from it."},
    ],
    "transit-routes": [
        {"key": "source", "primary": True, "url": GTFS_FEED_URL,
         "title": "Metro Transit static GTFS feed (zip of CSVs)",
         "description": "The whole feed, not just this collection's slice — "
                        "the route lines here are derived from shapes.txt "
                        "joined through trips.txt."},
    ],
    # Crime is the one collection whose source file list is not fixed: SLMPD
    # posts a new monthly CSV on crime_stats.shtml and the mirror picks up
    # whatever is there at sync time. tools/fetch_source_meta.py scrapes the
    # index and writes the month-by-month entries into the checksum sidecar.
    "crime": "scrape",
    # Not city files, but both are genuinely directly downloadable — the
    # same "source role when it's a real download, not just an API" rule
    # that covers the city's own SOURCE_FILES applies to NCES. Both are
    # `primary` because the collection is built from both, not one plus an
    # alternate distribution of the same layer.
    "area-schools": [
        {"key": "source-public", "primary": True,
         "url": AREA_SCHOOLS_PUBLIC_URL,
         "title": "NCES Public School Characteristics 2024-25 — ArcGIS Hub "
                  "CSV export (public schools, all states)"},
        {"key": "source-private", "primary": True,
         "url": AREA_SCHOOLS_PSS_URL,
         "title": "NCES Private School Universe Survey (PSS) 2023-24 "
                  "public-use data — zipped CSV (private schools, all "
                  "states)"},
    ],
    # tornado-assistance is deliberately NOT here — see the comment above
    # its SOURCES entry: OpenFEMA's filtered, paginated query is a live
    # endpoint FEMA keeps refreshing, not a fixed downloadable file, so it
    # gets a `rel: via` link only (finalize_stac.py).
    #
    # Each HMDA filing year IS a fixed historical file once published
    # (unlike OpenFEMA's live query above), so every year this collection
    # merges gets its own checksummed `source` asset.
    "mortgage-lending": [
        {"key": f"source-{y}", "primary": True, "url": hmda_csv_url(y),
         "title": f"FFIEC HMDA LAR {y} — St. Louis city (CSV)"}
        for y in HMDA_YEARS
    ],
}

# Extension → media type for the source assets above.
SOURCE_MEDIA_TYPES = {
    ".zip": "application/zip",
    ".geojson": "application/geo+json",
    ".json": "application/json",
    ".csv": "text/csv",
    ".cfm": "text/html",
}

# A couple of source URLs carry no file extension to sniff (an API endpoint
# with a plain path) — call those out explicitly rather than falling through
# to octet-stream.
SOURCE_MEDIA_TYPE_OVERRIDES = {
    'https://www.stlcitypermits.com/API/Demolition/GetDemolitionPermits': 'application/json',
    'https://www.stlcitypermits.com/API/HCES/GetExistingStructureInspections': 'application/json',
    'https://www.stlcitypermits.com/API/HCES/GetHousingConservationInspections': 'application/json',
    'https://www.stlcitypermits.com/API/VacantBuilding/GetVacantBuildingOverview': 'application/json',
    # ArcGIS Hub's export API path ends in the literal path segment "csv"
    # (no dot), which the suffix sniff above does not recognize.
    AREA_SCHOOLS_PUBLIC_URL: 'text/csv',
    # Same shape of problem: the HMDA data-browser CSV export's path ends
    # in "csv" with no dot, query params after it.
    **{hmda_csv_url(y): 'text/csv' for y in HMDA_YEARS},
}


def source_media_type(url: str) -> str:
    if url in SOURCE_MEDIA_TYPE_OVERRIDES:
        return SOURCE_MEDIA_TYPE_OVERRIDES[url]
    for ext, mt in SOURCE_MEDIA_TYPES.items():
        if url.lower().split("?")[0].endswith(ext):
            return mt
    return "application/octet-stream"


def source_files(cid: str) -> list:
    """The city's downloadable originals for a collection, primary first.

    Returns [] for the collections that only exist as a live ArcGIS service —
    those get a `rel: via` link instead, since an API is not a download.
    """
    entries = SOURCE_FILES.get(cid)
    if not entries or entries == "scrape":
        return []
    out = [dict(e) for e in entries]
    for e in out:
        e.setdefault("primary", False)
        e["type"] = source_media_type(e["url"])
    return sorted(out, key=lambda e: not e["primary"])


# ---------------------------------------------------------------------------
# Department sub-catalogs (wave 4). Collection ids become POSIX paths
# ("assessor/parcels") per the Portolan nested-catalogs-flat-collections rule.
# ---------------------------------------------------------------------------

GROUPS = {
    "urban-development-and-planning": [
        "parcels", "parcels-history", "city-blocks", "zoning", "land-use",
        "neighborhoods", "historic-districts", "historic-landmarks",
        "port-authority-district", "vacancy-composite", "vacant-buildings",
        "city-boundary",
        "overture-buildings", "overture-addresses", "overture-land-use"],
    "government": [
        "wards", "wards-2010", "election-precincts", "polling-places",
        "election-results-nov-2024", "csb-311-requests", "zip-codes",
        "property-taxes", "overture-divisions"],
    "housing": [
        "lra-property", "property-sales", "market-value-analysis",
        "electrical-permits", "mechanical-permits", "plumbing-permits",
        "occupancy-permits", "demolition-permits", "building-permits",
        "building-inspections", "housing-conservation-inspections",
        "mortgage-lending"],
    "business-and-industry": [
        "tif-districts", "opportunity-zones", "special-business-districts",
        "tax-abated-parcels", "business-licenses", "tax-sales",
        "community-improvement-districts", "overture-places"],
    "transportation-infrastructure-and-utilities": [
        "streets", "street-permits", "parking-meters", "street-sweeping",
        "bike-infrastructure", "transit-stops", "transit-routes",
        "overture-transportation", "overture-infrastructure"],
    "law-safety-and-justice": [
        "police-districts", "crime", "siren-locations",
        "tornado-damage-2025", "tornado-assistance"],
    "environment": [
        "floodplain", "flood-controls", "city-trees", "forest-park-trees",
        "msd-cso-areas",
        "overture-land", "overture-land-cover", "overture-water"],
    "leisure-and-culture": ["parks"],
    "health": ["animal-bites", "lead-service-lines"],
    "community": ["neighborhood-organizations"],
    "education-and-training": ["schools", "area-schools"],
    # Not a portal topic: the census family (federal and third-party
    # demographic data) gets its own sub-catalog rather than being spread
    # across the city's topics — the "not city data" boundary stays visible.
    "demographics": [
        "acs-block-groups", "acs-tracts", "lodes-jobs", "lodes-commutes",
        "holc-redlining", "cdc-places"],
}

# The portal's own topic names and captions (from stlouis-mo.gov/data)
GROUP_TITLES = {
    "urban-development-and-planning": "Urban Development and Planning",
    "government": "Government",
    "housing": "Housing",
    "business-and-industry": "Business and Industry",
    "transportation-infrastructure-and-utilities":
        "Transportation, Infrastructure, and Utilities",
    "law-safety-and-justice": "Law, Safety, and Justice",
    "environment": "Environment",
    "leisure-and-culture": "Leisure and Culture",
    "health": "Health",
    "community": "Community",
    "education-and-training": "Education and Training",
    "demographics": "Demographics",
}

GROUP_CAPTIONS = {
    "urban-development-and-planning": "Land Acquisition, Planning, Preservation, Zoning",
    "government": "Departments, Elected Officials, Voting, Services, Records",
    "housing": "Owning, Renting, Homelessness, Repairs, Financing Programs",
    "business-and-industry": "Assistance, Incentives, Licenses, Regulations, Bids",
    "transportation-infrastructure-and-utilities":
        "Airports, Rail, Public Transit, Vehicles, Utilities, Streets",
    "law-safety-and-justice": "Courts, Emergency Services, Police, Fire, Legal Assistance",
    "environment": "Waste, Recycling, Sustainability, Hazardous Materials",
    "leisure-and-culture": "Arts, Entertainment, Tourism, Cultural Venues, Sports",
    "health": "Immunizations, Nutrition, Animal Control, Preventative Care",
    "community": "Neighborhoods, Marriage, Birth, Immigration, Support",
    "education-and-training": "Adult, Schools, Special and Higher Education, Homeschooling",
    "demographics": "Census, Income, Age, Equity, Jobs, Health — federal and "
                    "third-party data, not the city's",
}

GROUP_OF = {cid: g for g, cids in GROUPS.items() for cid in cids}


def coll_rel(cid: str) -> str:
    """Collection directory path relative to the catalog root."""
    return f"{GROUP_OF[cid]}/{cid}"


# The city writes URLs as bare text in its portal descriptions ("File new
# service request here: https://..."). STAC descriptions and READMEs are
# markdown, and the browser and source.coop render them as such, so a bare URL
# shows up as dead text. Wrap it as a markdown link, keeping the URL as its own
# label so nothing is invented. Skips URLs already linked or in angle brackets.
BARE_URL = re.compile(r"""(?<![(<\[\]])\bhttps?://[^\s<>()\[\]"']+""")


def linkify(text: str) -> str:
    def wrap(m):
        url = m.group(0)
        # Sentence punctuation trailing the URL is not part of it.
        trail = ""
        while url and url[-1] in ".,;:!?":
            trail, url = url[-1] + trail, url[:-1]
        return f"[{url}]({url}){trail}"

    return BARE_URL.sub(wrap, text) if text else text
