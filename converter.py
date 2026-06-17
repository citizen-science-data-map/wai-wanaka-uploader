"""
converter.py
============
Converts WAI Wanaka Excel data sheets into GeoJSON format.

What is GeoJSON?
----------------
GeoJSON is a standard file format for representing geographic features (points,
lines, polygons) alongside their properties (dates, URLs, measurements, etc.).
It is plain text (JSON), which makes it easy to read, store in Git, and load
into web maps like Mapbox.

How this module works:
----------------------
1. You call `convert_dataset(excel_path, dataset_name)`.
2. It reads the relevant sheet from the Excel file using pandas.
3. Each row becomes a GeoJSON "Feature" — a geographic shape with properties.
4. For point datasets (Secchi, Stream, Microplastics), features are Points.
5. For litter surveys with start AND end coordinates, features are Polygons
   (rectangles representing the survey transect area).
6. Returns a list of dicts, each with:
      { "geojson": {...},  "repo_path": "Data/geoJSONs/waiwanaka-xxx.geojson" }

Why return a dict instead of writing to a file?
------------------------------------------------
The original script wrote files to disk and then read them back to upload.
This version keeps everything in memory: we generate the GeoJSON and pass it
directly to github_sync.py, which uploads it. This is cleaner, faster, and
means we never need to worry about file paths across different operating systems.
"""

import math
import pandas as pd
from geopy.distance import geodesic
from shapely.geometry import Polygon, mapping


# ---------------------------------------------------------------------------
# Dataset configuration
# ---------------------------------------------------------------------------
# This dictionary defines the four datasets WAI Wanaka currently tracks.
# Each entry maps a human-readable name to the configuration the converter
# needs: which Excel sheet to read, where to store the GeoJSON in the repo,
# and which columns contain coordinates.

DATASETS = {
    "secchi": {
        "sheet_name": "Secchi",
        "geojson_file": "Data/geoJSONs/waiwanaka-secchi.geojson",
        "lat_col_start": "SurveyAreaLatitudeStart",
        "lon_col_start": "SurveyAreaLongitudeStart",
        "url_col": "url",
    },
    "stream testing": {
        "sheet_name": "Stream",
        "geojson_file": "Data/geoJSONs/waiwanaka-stream-testing.geojson",
        "lat_col_start": "SurveyAreaLatitudeStart",
        "lon_col_start": "SurveyAreaLongitudeStart",
        "url_col": "url",
    },
    "litter intelligence": {
        "sheet_name": "Litter",
        "base_geojson_path": "Data/geoJSONs/waiwanaka-litter-intelligence-",
        "lat_col_start": "SurveyAreaLatitudeStart",
        "lon_col_start": "SurveyAreaLongitudeStart",
        "lat_col_end": "SurveyAreaLatitudeEnd",
        "lon_col_end": "SurveyAreaLongitudeEnd",
        "url_col": "url",
        "types": ["beach", "freshwater", "stormwater", "unknown"],
    },
    "microplastics": {
        "sheet_name": "Microplastics",
        "geojson_file": "Data/geoJSONs/waiwanaka-microplastics.geojson",
        "lat_col_start": "SurveyAreaLatitudeStart",
        "lon_col_start": "SurveyAreaLongitudeStart",
        "url_col": "url",
    },
}


# ---------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------

def build_rectangle_from_line(start_lat, start_lon, end_lat, end_lon, width_m=20):
    """
    Given the start and end coordinates of a survey transect (a line walked
    by a volunteer), create a rectangle polygon that represents the survey area.

    Why a rectangle?
    ----------------
    Litter surveys are conducted along transects — the volunteer walks from
    point A to point B, counting litter within a fixed width on either side.
    A rectangle more accurately represents the area surveyed than a single
    point would.

    Parameters
    ----------
    start_lat, start_lon : float  — WGS84 coordinates of the transect start
    end_lat, end_lon     : float  — WGS84 coordinates of the transect end
    width_m              : float  — total width of the survey corridor in metres

    Returns
    -------
    geometry  : dict   — GeoJSON Polygon geometry
    centroid  : tuple  — (lat, lon) of the rectangle's centre point
    """
    # Calculate the compass bearing of the transect line
    angle = math.atan2(end_lon - start_lon, end_lat - start_lat)

    # Perpendicular angles (left and right of the line of travel)
    perp_left  = angle + math.pi / 2
    perp_right = angle - math.pi / 2

    def offset_point(lat, lon, bearing, dist_m):
        """Move a coordinate by `dist_m` metres in direction `bearing`."""
        delta_lat = dist_m * math.cos(bearing) / 111320.0
        delta_lon = dist_m * math.sin(bearing) / (111320.0 * math.cos(math.radians(lat)))
        return (lat + delta_lat, lon + delta_lon)

    half_width = width_m / 2
    p1 = offset_point(start_lat, start_lon, perp_left,  half_width)
    p2 = offset_point(start_lat, start_lon, perp_right, half_width)
    p3 = offset_point(end_lat,   end_lon,   perp_right, half_width)
    p4 = offset_point(end_lat,   end_lon,   perp_left,  half_width)

    # Shapely uses (longitude, latitude) order — note the [1], [0] swap below
    rectangle = Polygon([
        (p1[1], p1[0]),
        (p2[1], p2[0]),
        (p3[1], p3[0]),
        (p4[1], p4[0]),
        (p1[1], p1[0]),  # close the ring
    ])
    centroid = rectangle.centroid
    return mapping(rectangle), (centroid.y, centroid.x)


# ---------------------------------------------------------------------------
# Main conversion function
# ---------------------------------------------------------------------------

def convert_dataset(excel_path, dataset_name):
    """
    Convert one dataset from the WAI Wanaka Excel file to GeoJSON.

    Parameters
    ----------
    excel_path   : str  — absolute path to the .xlsx file on disk
    dataset_name : str  — one of the keys in DATASETS, e.g. "secchi"

    Returns
    -------
    A list of result dicts. Each dict has:
        {
          "geojson"   : dict,  # the full GeoJSON FeatureCollection as a Python dict
          "repo_path" : str,   # where to store this file in the GitHub repository
          "label"     : str,   # human-readable label for display in the UI
        }

    Returns an empty list if conversion fails, with the error printed.
    """
    if dataset_name not in DATASETS:
        raise ValueError(f"Unknown dataset '{dataset_name}'. "
                         f"Valid options are: {list(DATASETS.keys())}")

    cfg = DATASETS[dataset_name]

    try:
        df = pd.read_excel(excel_path, sheet_name=cfg["sheet_name"])
    except Exception as e:
        raise RuntimeError(
            f"Could not read sheet '{cfg['sheet_name']}' from the Excel file. "
            f"Please check the file is a valid .xlsx with this sheet name. "
            f"Detail: {e}"
        )

    if dataset_name == "litter intelligence":
        return _convert_litter(df, cfg)
    else:
        return _convert_point_dataset(df, cfg, dataset_name)


def _safe_date(raw):
    """
    Convert a raw date value from pandas to an ISO 8601 string.
    Returns None if the value is missing or unparseable.
    ISO 8601 is the international standard for dates: "2024-03-15T00:00:00".
    """
    if raw is None or (isinstance(raw, float) and math.isnan(raw)):
        return None
    if pd.isna(raw):
        return None
    try:
        parsed = pd.to_datetime(raw, errors="coerce")
        if pd.isna(parsed):
            return str(raw).strip()
        return parsed.isoformat()
    except Exception:
        return str(raw).strip()


# ---------------------------------------------------------------------------
# Point dataset converter (Secchi, Stream Testing, Microplastics)
# ---------------------------------------------------------------------------

def _convert_point_dataset(df, cfg, dataset_name):
    """
    Convert a point-based dataset to a GeoJSON FeatureCollection.

    Survey sites that share the same coordinates are aggregated into a single
    feature with a `count` property and a `data_points` list — this prevents
    stacked duplicate markers on the map.
    """
    # Columns to skip when collecting data properties
    skip_cols = {
        cfg.get("lat_col_start"), cfg.get("lon_col_start"),
        cfg.get("lat_col_end"), cfg.get("lon_col_end"),
        cfg.get("url_col"), "Site Name", "Date Recorded", "ID", "type",
    }
    skip_cols.discard(None)

    # Use a dict keyed by "lon-lat" to aggregate repeat visits to the same site
    aggregated = {}

    for idx, row in df.iterrows():
        lat_raw = row.get(cfg["lat_col_start"])
        lon_raw = row.get(cfg["lon_col_start"])

        if pd.isna(lat_raw) or pd.isna(lon_raw):
            continue  # skip rows with no coordinates

        lat = round(float(lat_raw), 6)
        lon = round(float(lon_raw), 6)
        key = f"{lon}-{lat}"

        url = row.get(cfg.get("url_col", "url"), "")
        site_name = row.get("Site Name", f"Site-{idx + 1}")
        date_str = _safe_date(row.get("Date Recorded"))

        # Collect all measurement columns as a data point record
        data_point = {"url": url}
        if date_str:
            data_point["date_recorded"] = date_str
        for col in df.columns:
            if col not in skip_cols:
                val = row[col]
                data_point[col] = None if pd.isna(val) else val

        if key in aggregated:
            aggregated[key]["properties"]["count"] += 1
            if url and url not in aggregated[key]["properties"]["urls"]:
                aggregated[key]["properties"]["urls"].append(url)
            aggregated[key]["properties"]["data_points"].append(data_point)
        else:
            props = {
                "id":          f"{dataset_name.replace(' ', '-')}-point-{idx + 1}",
                "site_name":   site_name,
                "count":       1,
                "urls":        [url] if url else [],
                "data_points": [data_point],
            }
            if date_str:
                props["date_recorded"] = date_str

            aggregated[key] = {
                "type": "Feature",
                "geometry": {
                    "type":        "Point",
                    "coordinates": [lon, lat],  # GeoJSON uses [lon, lat] order
                },
                "properties": props,
            }

    features = list(aggregated.values())
    geojson = {"type": "FeatureCollection", "features": features}

    return [{
        "geojson":   geojson,
        "repo_path": cfg["geojson_file"],
        "label":     dataset_name.title(),
    }]


# ---------------------------------------------------------------------------
# Litter intelligence converter (polygons + points, split by habitat type)
# ---------------------------------------------------------------------------

def _convert_litter(df, cfg):
    """
    Convert litter intelligence surveys to GeoJSON.

    Litter surveys are split into four separate GeoJSON files by habitat type:
    beach, freshwater, stormwater, and unknown. This makes it easy to toggle
    each layer independently on the map.

    Surveys with both start AND end coordinates become rectangles (polygons).
    Surveys with only a start coordinate become point features.
    """
    types = cfg["types"]
    features_by_type   = {t: [] for t in types}
    aggregated_by_type = {t: {} for t in types}

    for idx, row in df.iterrows():
        lat_raw = row.get(cfg["lat_col_start"])
        lon_raw = row.get(cfg["lon_col_start"])

        if pd.isna(lat_raw) or pd.isna(lon_raw):
            continue

        lat_start = round(float(lat_raw), 6)
        lon_start = round(float(lon_raw), 6)

        url       = row.get(cfg.get("url_col", "url"), "")
        site_name = row.get("Site Name", f"Litter Site {idx + 1}")
        date_str  = _safe_date(row.get("Date Recorded"))

        # Determine habitat type from the "type" column
        raw_type = row.get("type")
        survey_type = "unknown"
        if pd.notna(raw_type) and isinstance(raw_type, str):
            cleaned = raw_type.strip().lower()
            if cleaned in types:
                survey_type = cleaned

        base_props = {
            "url":         url,
            "site_name":   site_name,
            "survey_type": survey_type,
        }
        if date_str:
            base_props["date_recorded"] = date_str

        # Check for end coordinates (transect surveys)
        lat_end_raw = row.get(cfg.get("lat_col_end"))
        lon_end_raw = row.get(cfg.get("lon_col_end"))

        if pd.notna(lat_end_raw) and pd.notna(lon_end_raw):
            # This is a transect survey — create a rectangle polygon
            lat_end = round(float(lat_end_raw), 6)
            lon_end = round(float(lon_end_raw), 6)

            polygon_geom, centroid = build_rectangle_from_line(
                lat_start, lon_start, lat_end, lon_end
            )

            polygon_props = {**base_props, "id": f"survey-polygon-{survey_type}-{idx + 1}",
                             "centroid_coordinates": centroid}
            features_by_type[survey_type].append({
                "type": "Feature", "properties": polygon_props, "geometry": polygon_geom
            })

            # Also add a centroid point (used for clustering on the map)
            centroid_props = {**base_props, "id": f"survey-centroid-{survey_type}-{idx + 1}",
                              "is_centroid": True}
            features_by_type[survey_type].append({
                "type": "Feature",
                "properties": centroid_props,
                "geometry": {"type": "Point", "coordinates": [centroid[1], centroid[0]]},
            })

        else:
            # Point survey — aggregate repeat visits to the same location
            key = f"{lon_start}-{lat_start}"
            agg = aggregated_by_type[survey_type]

            event = {}
            if date_str:
                event["date_recorded"] = date_str
            if url:
                event["url"] = url

            if key in agg:
                agg[key]["properties"]["count"] += 1
                if event:
                    agg[key]["properties"]["survey_events"].append(event)
            else:
                point_props = {
                    **base_props,
                    "id":            f"survey-point-{survey_type}-{idx + 1}",
                    "count":         1,
                    "survey_events": [event] if event else [],
                    "is_centroid":   False,
                }
                agg[key] = {
                    "type": "Feature",
                    "properties": point_props,
                    "geometry": {"type": "Point", "coordinates": [lon_start, lat_start]},
                }

    # Merge aggregated points into the features list for each type
    for t in types:
        features_by_type[t].extend(list(aggregated_by_type[t].values()))

    # Build one GeoJSON output per habitat type that has data
    results = []
    for t in types:
        if not features_by_type[t]:
            continue
        geojson = {"type": "FeatureCollection", "features": features_by_type[t]}
        results.append({
            "geojson":   geojson,
            "repo_path": f"{cfg['base_geojson_path']}{t}.geojson",
            "label":     f"Litter Intelligence — {t.title()}",
        })

    return results
