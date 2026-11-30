import json
from dataclasses import dataclass

from django.core.exceptions import ValidationError
from pyproj import Geod
from shapely import make_valid
from shapely.geometry import Point, shape
from shapely.geometry.base import BaseGeometry

from gis_maps.geojson_utils import DATASET_STYLE_MAP, parse_geojson_dict
from gis_maps.models import GeospatialDataset
from gis_maps.services import get_user_map_data

WGS84_GEOD = Geod(ellps='WGS84')

POLYGON_GEOM_TYPES = {'Polygon', 'MultiPolygon'}
LINE_GEOM_TYPES = {'LineString', 'MultiLineString'}


@dataclass
class ParsedFeature:
    """Normalized geospatial feature with Shapely geometry and metadata."""

    feature_id: str
    name: str
    category: str
    category_label: str
    dataset_id: int
    dataset_name: str
    geom_type: str
    properties: dict
    geometry_dict: dict
    shapely_geom: BaseGeometry
    bounds: tuple


def _safe_shapely_geometry(geom_dict):
    """
    Convert a GeoJSON geometry dict to a valid Shapely geometry.
    Returns None if geometry is empty or cannot be repaired.
    """
    try:
        geom = shape(geom_dict)
    except (TypeError, ValueError, AttributeError):
        return None

    if geom.is_empty:
        return None

    if not geom.is_valid:
        try:
            geom = make_valid(geom)
        except (ValueError, RuntimeError):
            return None
        if geom.is_empty:
            return None

    return geom


def geodesic_area_and_perimeter(geom):
    """
    Return (area_sq_km, area_ha, perimeter_km) on WGS84 ellipsoid for Polygon/MultiPolygon
    (or Polygon components within a GeometryCollection), or (None, None, None) otherwise.
    """
    if geom is None or geom.is_empty:
        return None, None, None
    if geom.geom_type == 'GeometryCollection':
        total_sq_km = 0.0
        total_ha = 0.0
        total_perim_km = 0.0
        found_poly = False
        for sub in geom.geoms:
            sq_km, ha, perim_km = geodesic_area_and_perimeter(sub)
            if sq_km is not None:
                total_sq_km += sq_km
                total_ha += ha
                total_perim_km += perim_km
                found_poly = True
        if not found_poly:
            return None, None, None
        return round(total_sq_km, 4), round(total_ha, 2), round(total_perim_km, 3)
    if geom.geom_type not in POLYGON_GEOM_TYPES:
        return None, None, None
    try:
        area_m2, perim_m = WGS84_GEOD.geometry_area_perimeter(geom)
    except (ValueError, TypeError, RuntimeError):
        return None, None, None
    area_abs_m2 = abs(area_m2)
    area_sq_km = round(area_abs_m2 / 1_000_000.0, 4)
    area_ha = round(area_abs_m2 / 10_000.0, 2)
    perim_km = round(abs(perim_m) / 1_000.0, 3)
    return area_sq_km, area_ha, perim_km


def geodesic_length_km(geom):
    """
    Return geodesic line length in kilometers on WGS84 ellipsoid for LineString/MultiLineString,
    or None for non-line geometries.
    """
    if geom is None or geom.is_empty:
        return None
    if geom.geom_type in LINE_GEOM_TYPES:
        try:
            length_m = WGS84_GEOD.geometry_length(geom)
            return round(abs(length_m) / 1_000.0, 3)
        except (ValueError, TypeError, RuntimeError):
            return None
    if geom.geom_type == 'GeometryCollection':
        total_km = 0.0
        found_line = False
        for sub in geom.geoms:
            sub_len = geodesic_length_km(sub)
            if sub_len is not None:
                total_km += sub_len
                found_line = True
        return round(total_km, 3) if found_line else None
    return None


def _bounds_overlap(b1, b2):
    """Fast 2D bounding-box overlap check before exact Shapely intersection."""
    return not (b1[2] < b2[0] or b1[0] > b2[2] or b1[3] < b2[1] or b1[1] > b2[3])


def _extract_feature_name(props, fallback_label):
    for key in ('name', 'Name', 'NAME', 'watershed_name', 'river_name', 'title', 'label'):
        val = props.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return fallback_label


def _is_administrative_dataset(dataset, parsed_features):
    """
    Guard against treating Natural Earth / Admin-1 state boundaries as watershed boundaries.
    """
    name_lower = (dataset.name or '').lower()
    if any(token in name_lower for token in ('state boundar', 'admin-1', 'admin_1', 'natural earth state')):
        return True
    for feat in parsed_features[:5]:
        props = feat.get('properties') or {}
        fcla = str(props.get('featurecla', '')).lower()
        if 'admin-1' in fcla or 'admin-0' in fcla:
            return True
    return False


def load_user_parsed_datasets(user):
    """
    Safely load and parse all GeoJSON datasets owned by `user`.
    Separates parsed features by category while guarding against invalid geometry.
    """
    datasets = list(GeospatialDataset.objects.filter(user=user).order_by('-uploaded_at'))
    features_by_category = {key: [] for key, _ in GeospatialDataset.CATEGORY_CHOICES}
    dataset_records = []
    skipped_invalid_geoms = 0

    for ds in datasets:
        parsed_list = []
        load_error = False
        is_admin_ref = False

        if ds.file and ds.file.name:
            try:
                with ds.file.open('rb') as fh:
                    raw_json = json.loads(fh.read().decode('utf-8-sig'))
                parsed = parse_geojson_dict(raw_json)
                raw_features = parsed['feature_collection']['features']
                is_admin_ref = _is_administrative_dataset(ds, raw_features)

                for idx, feat in enumerate(raw_features, start=1):
                    geom_dict = feat['geometry']
                    shp_geom = _safe_shapely_geometry(geom_dict)
                    if shp_geom is None:
                        skipped_invalid_geoms += 1
                        continue
                    props = dict(feat.get('properties') or {})
                    feat_name = _extract_feature_name(props, f'{ds.name} #{idx}')
                    cat_key = ds.category if ds.category in features_by_category else 'OTHER'
                    pf = ParsedFeature(
                        feature_id=f'{ds.pk}:{idx}',
                        name=feat_name,
                        category=cat_key,
                        category_label=ds.get_category_display(),
                        dataset_id=ds.pk,
                        dataset_name=ds.name,
                        geom_type=shp_geom.geom_type,
                        properties=props,
                        geometry_dict=geom_dict,
                        shapely_geom=shp_geom,
                        bounds=shp_geom.bounds,
                    )
                    parsed_list.append(pf)
                    features_by_category[cat_key].append(pf)
            except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValidationError):
                load_error = True
        else:
            load_error = True

        dataset_records.append(
            {
                'dataset': ds,
                'valid_feature_count': len(parsed_list),
                'load_error': load_error,
                'is_admin_reference': is_admin_ref,
            }
        )

    return {
        'dataset_records': dataset_records,
        'features_by_category': features_by_category,
        'skipped_invalid_geoms': skipped_invalid_geoms,
    }


def build_watershed_analysis(user, selected_boundary_id=None, water_class_filter=''):
    """
    Perform real spatial analysis on the authenticated user's uploaded datasets and
    geotagged photographs. Never fabricates area, volume, or delineation results.
    """
    loaded = load_user_parsed_datasets(user)
    dataset_records = loaded['dataset_records']
    by_cat = loaded['features_by_category']

    image_map_data = get_user_map_data(user)
    geotagged_photos = image_map_data['markers']

    water_features = by_cat['WATER_BODIES']
    drainage_features = by_cat['DRAINAGE_NETWORK']
    agri_features = by_cat['AGRICULTURAL_LAND']
    veg_features = by_cat['VEGETATION']
    barren_features = by_cat['BARREN_LAND']
    other_features = by_cat['OTHER']

    # Only features uploaded explicitly as WATERSHED_BOUNDARIES (and not admin state bounds)
    admin_dataset_ids = {
        rec['dataset'].pk for rec in dataset_records if rec['is_admin_reference']
    }
    boundary_features = [
        f for f in by_cat['WATERSHED_BOUNDARIES'] if f.dataset_id not in admin_dataset_ids
    ]
    admin_flagged_boundaries = [
        f for f in by_cat['WATERSHED_BOUNDARIES'] if f.dataset_id in admin_dataset_ids
    ]

    # 1. Dashboard Summary Counts
    land_use_count = len(agri_features) + len(veg_features) + len(barren_features)
    summary_counts = {
        'total_datasets': len(dataset_records),
        'total_water_bodies': len(water_features),
        'total_drainage': len(drainage_features),
        'total_geotagged_photos': len(geotagged_photos),
        'total_boundaries': len(boundary_features),
        'total_land_use': land_use_count,
        'total_general_other': len(other_features),
    }

    # 2. Water Body Analysis (with dynamic featurecla/type filtering)
    available_water_classes = sorted(
        {
            str(f.properties.get('featurecla')).strip()
            for f in water_features
            if f.properties.get('featurecla') and str(f.properties.get('featurecla')).strip()
        }
    )
    water_class_filter = (water_class_filter or '').strip()
    if water_class_filter and water_class_filter in available_water_classes:
        filtered_water = [
            f
            for f in water_features
            if str(f.properties.get('featurecla', '')).strip() == water_class_filter
        ]
    else:
        water_class_filter = ''
        filtered_water = water_features

    water_class_counts = {}
    for f in water_features:
        label = str(f.properties.get('featurecla') or 'Unspecified').strip() or 'Unspecified'
        water_class_counts[label] = water_class_counts.get(label, 0) + 1

    water_table_rows = []
    for f in filtered_water[:50]:
        water_table_rows.append(
            {
                'name': f.name,
                'feature_class': f.properties.get('featurecla') or 'Not specified',
                'admin': f.properties.get('admin') or 'Not specified',
                'dam_name': f.properties.get('dam_name') or 'Not specified',
                'scalerank': f.properties.get('scalerank', 'N/A'),
                'dataset_name': f.dataset_name,
                'geom_type': f.geom_type,
            }
        )

    # 3. Drainage Network Analysis (real geodesic length where LineString/MultiLineString)
    total_drainage_length_km = 0.0
    valid_drainage_length_count = 0
    drainage_table_rows = []
    for f in drainage_features:
        length_km = geodesic_length_km(f.shapely_geom)
        if length_km is not None:
            total_drainage_length_km += length_km
            valid_drainage_length_count += 1
        if len(drainage_table_rows) < 50:
            drainage_table_rows.append(
                {
                    'name': f.name,
                    'geom_type': f.geom_type,
                    'length_km': length_km,
                    'dataset_name': f.dataset_name,
                    'properties': {
                        k: v
                        for k, v in f.properties.items()
                        if v is not None and str(v).strip() != ''
                    },
                }
            )
    total_drainage_length_km = round(total_drainage_length_km, 3)

    # 4. Land and Land-use Analysis (strictly distinguish General/Admin polygons from Land-Use)
    # Phagwara regional bounding box (lon_min, lat_min, lon_max, lat_max)
    phagwara_region_bounds = (74.5, 30.0, 77.0, 32.5)
    land_categories = [
        ('AGRICULTURAL_LAND', 'Agricultural Land', agri_features),
        ('VEGETATION', 'Vegetation', veg_features),
        ('BARREN_LAND', 'Barren Land', barren_features),
        ('OTHER', 'General Land / Reference Polygons', other_features),
    ]
    land_breakdown = []
    large_region_notices = []
    for cat_key, label, feat_list in land_categories:
        area_km2 = 0.0
        poly_count = 0
        min_lon = min_lat = max_lon = max_lat = None
        dataset_names = sorted({f.dataset_name for f in feat_list})
        admin_regions = sorted(
            {
                str(f.properties.get('admin') or f.properties.get('featurecla') or '').strip()
                for f in feat_list
                if str(f.properties.get('admin') or f.properties.get('featurecla') or '').strip()
            }
        )

        for f in feat_list:
            sq_km, _, _ = geodesic_area_and_perimeter(f.shapely_geom)
            if sq_km is not None:
                area_km2 += sq_km
                poly_count += 1
            fb = f.bounds
            if fb and len(fb) == 4:
                min_lon = fb[0] if min_lon is None else min(min_lon, fb[0])
                min_lat = fb[1] if min_lat is None else min(min_lat, fb[1])
                max_lon = fb[2] if max_lon is None else max(max_lon, fb[2])
                max_lat = fb[3] if max_lat is None else max(max_lat, fb[3])

        bounds_wgs84 = (
            [round(min_lon, 4), round(min_lat, 4), round(max_lon, 4), round(max_lat, 4)]
            if None not in (min_lon, min_lat, max_lon, max_lat)
            else None
        )
        area_val = round(area_km2, 4) if poly_count > 0 else None
        is_large_region = False
        overlaps_study_area = True
        if bounds_wgs84 is not None:
            lon_span = bounds_wgs84[2] - bounds_wgs84[0]
            lat_span = bounds_wgs84[3] - bounds_wgs84[1]
            is_large_region = bool(
                lon_span > 5.0
                or lat_span > 5.0
                or (area_val is not None and area_val > 50_000.0)
            )
            overlaps_study_area = _bounds_overlap(bounds_wgs84, phagwara_region_bounds)

        row_dict = {
            'key': cat_key,
            'label': label,
            'feature_count': len(feat_list),
            'polygon_count': poly_count,
            'area_sq_km': area_val,
            'is_detailed_land_use': cat_key != 'OTHER',
            'color': DATASET_STYLE_MAP[cat_key]['color'],
            'dataset_names': dataset_names,
            'admin_regions': admin_regions[:5],
            'bounds_wgs84': bounds_wgs84,
            'is_large_region': is_large_region,
            'overlaps_study_area': overlaps_study_area,
            'inside_watershed_count': None,
        }
        land_breakdown.append(row_dict)

    has_detailed_land_use = land_use_count > 0

    # 5. Watershed Boundary Selection & Spatial Containment Analysis
    selectable_boundaries = []
    selected_boundary = None
    for f in boundary_features:
        sq_km, ha, perim_km = geodesic_area_and_perimeter(f.shapely_geom)
        entry = {
            'feature_id': f.feature_id,
            'name': f.name,
            'dataset_name': f.dataset_name,
            'geom_type': f.geom_type,
            'area_sq_km': sq_km,
            'area_ha': ha,
            'perimeter_km': perim_km,
            'properties': {
                k: v for k, v in f.properties.items() if v is not None and str(v).strip() != ''
            },
            'feature_obj': f,
        }
        selectable_boundaries.append(entry)
        if selected_boundary_id and f.feature_id == selected_boundary_id:
            selected_boundary = entry

    if selectable_boundaries and selected_boundary is None:
        selected_boundary = selectable_boundaries[0]

    spatial_results = None
    if selected_boundary is not None:
        b_geom = selected_boundary['feature_obj'].shapely_geom
        b_bounds = selected_boundary['feature_obj'].bounds

        # Point-in-polygon for geotagged photos
        photos_inside = []
        photos_outside = []
        for photo in geotagged_photos:
            pt = Point(photo['longitude'], photo['latitude'])
            if _bounds_overlap(pt.bounds, b_bounds) and b_geom.covers(pt):
                photos_inside.append(photo)
            else:
                photos_outside.append(photo)

        # Water bodies intersecting/within watershed
        water_inside = []
        for wf in water_features:
            if _bounds_overlap(wf.bounds, b_bounds) and b_geom.intersects(wf.shapely_geom):
                water_inside.append(
                    {
                        'name': wf.name,
                        'feature_class': wf.properties.get('featurecla') or 'Not specified',
                        'dataset_name': wf.dataset_name,
                    }
                )

        # Drainage features intersecting/within watershed + clipped geodesic length
        drainage_inside = []
        drainage_inside_length_km = 0.0
        for df in drainage_features:
            if _bounds_overlap(df.bounds, b_bounds) and b_geom.intersects(df.shapely_geom):
                try:
                    clipped = b_geom.intersection(df.shapely_geom)
                    seg_len = geodesic_length_km(clipped)
                except (ValueError, RuntimeError):
                    seg_len = None
                if seg_len is not None:
                    drainage_inside_length_km += seg_len
                drainage_inside.append(
                    {
                        'name': df.name,
                        'length_km': seg_len,
                        'dataset_name': df.dataset_name,
                    }
                )

        # Land-use polygons intersecting watershed
        land_use_inside = []
        for cat_key, label, feat_list in [
            ('AGRICULTURAL_LAND', 'Agricultural Land', agri_features),
            ('VEGETATION', 'Vegetation', veg_features),
            ('BARREN_LAND', 'Barren Land', barren_features),
        ]:
            inside_area_km2 = 0.0
            inside_count = 0
            for lf in feat_list:
                if _bounds_overlap(lf.bounds, b_bounds) and b_geom.intersects(lf.shapely_geom):
                    inside_count += 1
                    try:
                        clipped = b_geom.intersection(lf.shapely_geom)
                        sq_km, _, _ = geodesic_area_and_perimeter(clipped)
                        if sq_km is not None:
                            inside_area_km2 += sq_km
                    except (ValueError, RuntimeError):
                        pass
            if inside_count > 0:
                land_use_inside.append(
                    {
                        'label': label,
                        'count': inside_count,
                        'area_sq_km': round(inside_area_km2, 4),
                    }
                )

        # General / Reference polygons intersecting selected watershed (kept strictly separate from land-use)
        other_inside_count = 0
        for of in other_features:
            if _bounds_overlap(of.bounds, b_bounds) and b_geom.intersects(of.shapely_geom):
                other_inside_count += 1
        for row in land_breakdown:
            if row['key'] == 'OTHER' and row['feature_count'] > 0:
                row['inside_watershed_count'] = other_inside_count
            elif row['is_detailed_land_use'] and row['feature_count'] > 0:
                match_item = next((lu for lu in land_use_inside if lu['label'] == row['label']), None)
                row['inside_watershed_count'] = match_item['count'] if match_item else 0

        spatial_results = {
            'boundary_name': selected_boundary['name'],
            'area_sq_km': selected_boundary['area_sq_km'],
            'area_ha': selected_boundary['area_ha'],
            'perimeter_km': selected_boundary['perimeter_km'],
            'photos_inside_count': len(photos_inside),
            'photos_outside_count': len(photos_outside),
            'photos_inside': photos_inside,
            'water_inside_count': len(water_inside),
            'water_inside': water_inside[:25],
            'drainage_inside_count': len(drainage_inside),
            'drainage_inside_length_km': round(drainage_inside_length_km, 3),
            'drainage_inside': drainage_inside[:25],
            'land_use_inside': land_use_inside,
            'other_inside_count': other_inside_count,
        }

    for row in land_breakdown:
        if row['feature_count'] > 0 and (row['is_large_region'] or not row['overlaps_study_area']):
            ds_label = ', '.join(row['dataset_names'])
            extent_str = (
                f"Lon {row['bounds_wgs84'][0]}°..{row['bounds_wgs84'][2]}°, "
                f"Lat {row['bounds_wgs84'][1]}°..{row['bounds_wgs84'][3]}°"
                if row['bounds_wgs84']
                else 'Unknown'
            )
            region_part = f" ({', '.join(row['admin_regions'])})" if row['admin_regions'] else ''
            inside_part = (
                f" {row['inside_watershed_count']} of {row['feature_count']} intersect selected boundary."
                if row['inside_watershed_count'] is not None
                else ''
            )
            large_region_notices.append(
                f"{row['label']} [{ds_label}{region_part}] spans WGS84 extent {extent_str} "
                f"with total geodesic area {row['area_sq_km']} km² — this reflects the dataset's actual "
                f"external/large-region extent rather than the Phagwara study area.{inside_part}"
            )

    # Chart payloads (strictly from real counts)
    category_chart_items = [
        ('Water Bodies', len(water_features), DATASET_STYLE_MAP['WATER_BODIES']['color']),
        ('Drainage Network', len(drainage_features), DATASET_STYLE_MAP['DRAINAGE_NETWORK']['color']),
        ('Watershed Boundaries', len(boundary_features), DATASET_STYLE_MAP['WATERSHED_BOUNDARIES']['color']),
        ('Agricultural Land', len(agri_features), DATASET_STYLE_MAP['AGRICULTURAL_LAND']['color']),
        ('Vegetation', len(veg_features), DATASET_STYLE_MAP['VEGETATION']['color']),
        ('Barren Land', len(barren_features), DATASET_STYLE_MAP['BARREN_LAND']['color']),
        ('General Land / Other', len(other_features), DATASET_STYLE_MAP['OTHER']['color']),
    ]

    chart_payload = {
        'categoryLabels': [x[0] for x in category_chart_items],
        'categoryCounts': [x[1] for x in category_chart_items],
        'categoryColors': [x[2] for x in category_chart_items],
        'waterClassLabels': list(water_class_counts.keys())[:8],
        'waterClassCounts': list(water_class_counts.values())[:8],
        'landUseLabels': [x['label'] for x in land_breakdown if x['is_detailed_land_use']],
        'landUseCounts': [x['feature_count'] for x in land_breakdown if x['is_detailed_land_use']],
        'landUseColors': [x['color'] for x in land_breakdown if x['is_detailed_land_use']],
    }

    return {
        'summary_counts': summary_counts,
        'dataset_records': dataset_records,
        'skipped_invalid_geoms': loaded['skipped_invalid_geoms'],
        'available_water_classes': available_water_classes,
        'water_class_filter': water_class_filter,
        'water_table_rows': water_table_rows,
        'water_total_filtered': len(filtered_water),
        'drainage_table_rows': drainage_table_rows,
        'total_drainage_length_km': total_drainage_length_km,
        'valid_drainage_length_count': valid_drainage_length_count,
        'land_breakdown': land_breakdown,
        'large_region_notices': large_region_notices,
        'has_detailed_land_use': has_detailed_land_use,
        'selectable_boundaries': [
            {k: v for k, v in b.items() if k != 'feature_obj'}
            for b in selectable_boundaries
        ],
        'selected_boundary': (
            {k: v for k, v in selected_boundary.items() if k != 'feature_obj'}
            if selected_boundary
            else None
        ),
        'has_admin_flagged_boundary': len(admin_flagged_boundaries) > 0,
        'spatial_results': spatial_results,
        'geotagged_photos': geotagged_photos,
        'chart_payload': chart_payload,
    }


def get_analysis_overlay_geojson(user, category, water_class_filter=''):
    """
    Return a FeatureCollection for a single category (owned by `user`)
    for asynchronous Leaflet loading without bloating initial HTML.
    """
    loaded = load_user_parsed_datasets(user)
    by_cat = loaded['features_by_category']
    if category not in by_cat:
        return None

    admin_dataset_ids = {
        rec['dataset'].pk for rec in loaded['dataset_records'] if rec['is_admin_reference']
    }

    features = by_cat[category]
    if category == 'WATERSHED_BOUNDARIES':
        features = [f for f in features if f.dataset_id not in admin_dataset_ids]
    elif category == 'WATER_BODIES' and water_class_filter:
        features = [
            f
            for f in features
            if str(f.properties.get('featurecla', '')).strip() == water_class_filter
        ]

    # Guard against sending overly massive payloads in one shot if unmanageable;
    # 1,355 lakes (~7MB) is still fine asynchronously, and we annotate metadata cleanly.
    fc_features = []
    for f in features:
        fc_features.append(
            {
                'type': 'Feature',
                'geometry': f.geometry_dict,
                'properties': f.properties,
                'meta': {
                    'feature_id': f.feature_id,
                    'feature_name': f.name,
                    'category': f.category,
                    'category_label': f.category_label,
                    'dataset_name': f.dataset_name,
                },
            }
        )

    return {
        'type': 'FeatureCollection',
        'style': DATASET_STYLE_MAP.get(category, DATASET_STYLE_MAP['OTHER']),
        'features': fc_features,
    }
