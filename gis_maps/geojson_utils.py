import codecs
import json
import math
import os

from django.conf import settings
from django.core.exceptions import ValidationError
from pyproj import CRS, Transformer
from pyproj.exceptions import CRSError
from shapely.geometry import shape

from .models import GeospatialDataset

MAX_GEOJSON_SIZE_BYTES = 50 * 1024 * 1024  # 50 MB
ALLOWED_GEOJSON_EXTENSIONS = {'.geojson', '.json'}


def get_max_geojson_size_bytes():
    """Return configured maximum dataset upload size in bytes (defaults to 50 MB)."""
    return int(getattr(settings, 'MAX_DATASET_UPLOAD_BYTES', MAX_GEOJSON_SIZE_BYTES))

SUPPORTED_GEOMETRY_TYPES = {
    'Point',
    'MultiPoint',
    'LineString',
    'MultiLineString',
    'Polygon',
    'MultiPolygon',
    'GeometryCollection',
}

DATASET_STYLE_MAP = {
    'WATER_BODIES': {
        'label': 'Water Bodies',
        'color': '#0284c7',
        'fillColor': '#38bdf8',
        'weight': 2,
        'fillOpacity': 0.45,
        'dashArray': '',
        'icon': 'bi-droplet-fill',
    },
    'AGRICULTURAL_LAND': {
        'label': 'Agricultural Land',
        'color': '#15803d',
        'fillColor': '#4ade80',
        'weight': 2,
        'fillOpacity': 0.35,
        'dashArray': '',
        'icon': 'bi-grid-3x3-gap-fill',
    },
    'VEGETATION': {
        'label': 'Vegetation',
        'color': '#14532d',
        'fillColor': '#22c55e',
        'weight': 2,
        'fillOpacity': 0.40,
        'dashArray': '',
        'icon': 'bi-tree-fill',
    },
    'BARREN_LAND': {
        'label': 'Barren Land',
        'color': '#b45309',
        'fillColor': '#f59e0b',
        'weight': 2,
        'fillOpacity': 0.35,
        'dashArray': '',
        'icon': 'bi-layers-half',
    },
    'WATERSHED_BOUNDARIES': {
        'label': 'Watershed Boundaries',
        'color': '#4338ca',
        'fillColor': '#818cf8',
        'weight': 3,
        'fillOpacity': 0.08,
        'dashArray': '6, 4',
        'icon': 'bi-bounding-box',
    },
    'DRAINAGE_NETWORK': {
        'label': 'Drainage Network',
        'color': '#0369a1',
        'fillColor': '#0ea5e9',
        'weight': 3,
        'fillOpacity': 0.25,
        'dashArray': '',
        'icon': 'bi-diagram-3-fill',
    },
    'OTHER': {
        'label': 'Other',
        'color': '#475569',
        'fillColor': '#94a3b8',
        'weight': 2,
        'fillOpacity': 0.30,
        'dashArray': '',
        'icon': 'bi-geo-alt-fill',
    },
}

LAND_USE_CATEGORY_KEYS = (
    'WATER_BODIES',
    'AGRICULTURAL_LAND',
    'VEGETATION',
    'BARREN_LAND',
)


def _is_valid_number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _validate_numeric_pair(pos):
    """Ensure coordinate is a finite numeric [x, y, ...] tuple/list."""
    if not isinstance(pos, (list, tuple)) or len(pos) < 2:
        raise ValidationError('Each GeoJSON coordinate must be a coordinate pair.')
    x, y = pos[0], pos[1]
    if not _is_valid_number(x) or not _is_valid_number(y):
        raise ValidationError('GeoJSON coordinates must contain valid finite numbers.')
    return float(x), float(y)


def _validate_wgs84_coord(lon, lat, crs_declared=True):
    """Validate longitude and latitude lie inside WGS84 bounds."""
    if not (math.isfinite(lon) and math.isfinite(lat)):
        raise ValidationError('Transformed GeoJSON coordinates are not finite.')
    if lon < -180.0 or lon > 180.0 or lat < -90.0 or lat > 90.0:
        if not crs_declared:
            raise ValidationError(
                'Source CRS is missing or ambiguous: coordinates fall outside WGS84 '
                'longitude (-180 to 180) and latitude (-90 to 90) bounds. '
                'Declare a supported CRS (EPSG:4326 / CRS84 or EPSG:7755) or upload WGS84 data.'
            )
        raise ValidationError(
            'GeoJSON coordinates must use WGS84 longitude (-180 to 180) and latitude (-90 to 90).'
        )


def _transform_coord_sequence(seq, transformer, crs_declared):
    """Validate and optionally transform a sequence of coordinates [x, y (, z)] to WGS84 [lon, lat (, z)]."""
    pairs = [_validate_numeric_pair(pos) for pos in seq]
    if transformer is None:
        out = []
        for pos, (lon, lat) in zip(seq, pairs):
            _validate_wgs84_coord(lon, lat, crs_declared=crs_declared)
            out.append([lon, lat] if len(pos) == 2 else [lon, lat, pos[2]])
        return out

    xs = [p[0] for p in pairs]
    ys = [p[1] for p in pairs]
    lons, lats = transformer.transform(xs, ys)
    out = []
    for pos, lon, lat in zip(seq, lons, lats):
        _validate_wgs84_coord(float(lon), float(lat), crs_declared=True)
        rlon = round(float(lon), 7)
        rlat = round(float(lat), 7)
        out.append([rlon, rlat] if len(pos) == 2 else [rlon, rlat, pos[2]])
    return out


def _transform_and_validate_geometry(geometry, collected_types, transformer=None, crs_declared=True):
    """
    Recursively validate a GeoJSON geometry object, reproject coordinates to EPSG:4326
    if a source transformer is supplied, verify resulting WGS84 geometry, and return new geometry dict.
    """
    if not isinstance(geometry, dict):
        raise ValidationError('Each GeoJSON feature must contain a valid geometry object.')

    geom_type = geometry.get('type')
    if geom_type not in SUPPORTED_GEOMETRY_TYPES:
        raise ValidationError(f'Unsupported or missing GeoJSON geometry type: {geom_type!r}.')

    collected_types.add(geom_type)

    if geom_type == 'GeometryCollection':
        geoms = geometry.get('geometries')
        if not isinstance(geoms, list) or not geoms:
            raise ValidationError('GeometryCollection must contain a non-empty geometries list.')
        out_geoms = [
            _transform_and_validate_geometry(
                sub_geom, collected_types, transformer=transformer, crs_declared=crs_declared
            )
            for sub_geom in geoms
        ]
        return {'type': 'GeometryCollection', 'geometries': out_geoms}

    coords = geometry.get('coordinates')
    if geom_type == 'Point':
        transformed = _transform_coord_sequence([coords], transformer, crs_declared)[0]
    elif geom_type == 'MultiPoint':
        if not isinstance(coords, list) or not coords:
            raise ValidationError('MultiPoint must contain at least one coordinate.')
        transformed = _transform_coord_sequence(coords, transformer, crs_declared)
    elif geom_type == 'LineString':
        if not isinstance(coords, list) or len(coords) < 2:
            raise ValidationError(
                'GeoJSON LineString geometries must contain at least 2 coordinate positions.'
            )
        transformed = _transform_coord_sequence(coords, transformer, crs_declared)
    elif geom_type == 'MultiLineString':
        if not isinstance(coords, list) or not coords:
            raise ValidationError('MultiLineString must contain at least one line.')
        transformed = []
        for line in coords:
            if not isinstance(line, list) or len(line) < 2:
                raise ValidationError(
                    'GeoJSON LineString geometries must contain at least 2 coordinate positions.'
                )
            transformed.append(_transform_coord_sequence(line, transformer, crs_declared))
    elif geom_type == 'Polygon':
        if not isinstance(coords, list) or not coords:
            raise ValidationError('Polygon must contain at least one linear ring.')
        transformed = []
        for ring in coords:
            if not isinstance(ring, list) or len(ring) < 4:
                raise ValidationError(
                    'GeoJSON Polygon rings must contain at least 4 coordinate positions.'
                )
            transformed.append(_transform_coord_sequence(ring, transformer, crs_declared))
    elif geom_type == 'MultiPolygon':
        if not isinstance(coords, list) or not coords:
            raise ValidationError('MultiPolygon must contain at least one polygon.')
        transformed = []
        for polygon in coords:
            if not isinstance(polygon, list) or not polygon:
                raise ValidationError('Each polygon inside MultiPolygon must contain at least one ring.')
            out_poly = []
            for ring in polygon:
                if not isinstance(ring, list) or len(ring) < 4:
                    raise ValidationError(
                        'GeoJSON Polygon rings must contain at least 4 coordinate positions.'
                    )
                out_poly.append(_transform_coord_sequence(ring, transformer, crs_declared))
            transformed.append(out_poly)

    rebuilt = {'type': geom_type, 'coordinates': transformed}
    if transformer is not None:
        try:
            shp = shape(rebuilt)
            if shp.is_empty:
                raise ValidationError('Transformed geometry is empty.')
        except ValidationError:
            raise
        except (TypeError, ValueError, AttributeError) as exc:
            raise ValidationError(f'Transformed geometry is invalid: {exc}') from exc
    return rebuilt


def _detect_and_validate_crs(geojson_data):
    """
    Detect declared GeoJSON CRS and determine whether reprojection to EPSG:4326 is needed.
    Supports WGS84 (EPSG:4326 / CRS84) and EPSG:7755; rejects missing/ambiguous CRS objects
    or unsupported CRSes.
    """
    if 'crs' not in geojson_data or geojson_data.get('crs') is None:
        return {
            'source_crs': 'EPSG:4326',
            'is_declared': False,
            'requires_reprojection': False,
        }

    crs_obj = geojson_data.get('crs')
    if not isinstance(crs_obj, dict):
        raise ValidationError('Declared GeoJSON CRS is missing or ambiguous.')

    props = crs_obj.get('properties')
    if not isinstance(props, dict) or not str(props.get('name', '')).strip():
        raise ValidationError(
            'Declared GeoJSON CRS is missing or ambiguous. '
            'Specify a valid CRS such as EPSG:4326 (CRS84) or EPSG:7755.'
        )

    crs_name = str(props.get('name', '')).strip()
    try:
        parsed_crs = CRS.from_user_input(crs_name)
        authority = parsed_crs.to_authority()
    except CRSError:
        parsed_crs = None
        authority = None

    upper_name = crs_name.upper()
    if authority in {('EPSG', '4326'), ('OGC', 'CRS84')} or (
        parsed_crs is None and ('4326' in upper_name or 'CRS84' in upper_name)
    ):
        return {
            'source_crs': 'EPSG:4326',
            'is_declared': True,
            'requires_reprojection': False,
        }

    if authority == ('EPSG', '7755') or (
        parsed_crs is None and '7755' in upper_name
    ):
        return {
            'source_crs': 'EPSG:7755',
            'is_declared': True,
            'requires_reprojection': True,
        }

    raise ValidationError(
        'Uploaded GeoJSON coordinates must be in WGS84 longitude/latitude (EPSG:4326) '
        f'or EPSG:7755. Unsupported CRS declared: {crs_name}.'
    )


def parse_geojson_dict(data):
    """
    Validate and normalize an already-parsed GeoJSON dict into a WGS84 (EPSG:4326)
    FeatureCollection, reprojecting EPSG:7755 coordinates cleanly with PyProj.
    """
    if not isinstance(data, dict):
        raise ValidationError('GeoJSON root must be a JSON object.')

    crs_info = _detect_and_validate_crs(data)
    transformer = None
    if crs_info['requires_reprojection']:
        transformer = Transformer.from_crs(
            crs_info['source_crs'],
            'EPSG:4326',
            always_xy=True,
        )

    root_type = data.get('type')
    if root_type == 'FeatureCollection':
        raw_features = data.get('features')
        if not isinstance(raw_features, list):
            raise ValidationError('GeoJSON FeatureCollection must contain a "features" array.')
    elif root_type == 'Feature':
        raw_features = [data]
    elif root_type in SUPPORTED_GEOMETRY_TYPES:
        raw_features = [{'type': 'Feature', 'properties': {}, 'geometry': data}]
    else:
        raise ValidationError(
            'Invalid GeoJSON file: root "type" must be FeatureCollection, Feature, or a valid Geometry.'
        )

    if not raw_features:
        raise ValidationError('The uploaded GeoJSON dataset contains 0 features.')

    normalized_features = []
    collected_types = set()

    for idx, feature in enumerate(raw_features, start=1):
        if not isinstance(feature, dict) or feature.get('type') != 'Feature':
            raise ValidationError(f'Item #{idx} in features is not a valid GeoJSON Feature.')
        geometry = _transform_and_validate_geometry(
            feature.get('geometry'),
            collected_types,
            transformer=transformer,
            crs_declared=crs_info['is_declared'],
        )
        props = feature.get('properties')
        if props is None:
            props = {}
        elif not isinstance(props, dict):
            raise ValidationError(f'Feature #{idx} has invalid properties (must be an object or null).')

        feat_entry = {
            'type': 'Feature',
            'geometry': geometry,
            'properties': props,
        }
        if 'id' in feature:
            feat_entry['id'] = feature['id']
        normalized_features.append(feat_entry)

    fc = {
        'type': 'FeatureCollection',
        'features': normalized_features,
    }
    if crs_info['requires_reprojection']:
        fc['crs'] = {
            'type': 'name',
            'properties': {'name': 'urn:ogc:def:crs:OGC:1.3:CRS84'},
        }

    return {
        'feature_collection': fc,
        'feature_count': len(normalized_features),
        'geometry_types': sorted(collected_types),
        'source_crs': crs_info['source_crs'],
        'was_reprojected': crs_info['requires_reprojection'],
    }


def validate_and_parse_geojson(uploaded_file):
    """Validate uploaded GeoJSON file size (up to 50 MB), extension, UTF-8 JSON syntax, and geometries."""
    if not uploaded_file:
        raise ValidationError('Please select a GeoJSON file to upload.')

    filename = os.path.basename(getattr(uploaded_file, 'name', '') or '')
    ext = os.path.splitext(filename)[1].lower()
    if ext not in ALLOWED_GEOJSON_EXTENSIONS:
        raise ValidationError('Only .geojson or .json files are supported.')

    max_bytes = get_max_geojson_size_bytes()
    max_mb = max_bytes / (1024 * 1024)
    limit_msg = (
        f'Maximum dataset upload size is {int(max_mb) if max_mb.is_integer() else round(max_mb, 1)} MB.'
    )

    file_size = getattr(uploaded_file, 'size', None)
    if file_size is not None:
        if file_size <= 0:
            raise ValidationError('The uploaded GeoJSON file is empty.')
        if file_size > max_bytes:
            raise ValidationError(
                f'Uploaded file ({file_size / (1024 * 1024):.1f} MB) is too large. {limit_msg}'
            )

    # Stream-check actual byte length chunk by chunk without buffering an oversized payload in RAM
    total_bytes = 0
    if hasattr(uploaded_file, 'seek'):
        uploaded_file.seek(0)
    if hasattr(uploaded_file, 'chunks'):
        for chunk in uploaded_file.chunks():
            total_bytes += len(chunk)
            if total_bytes > max_bytes:
                if hasattr(uploaded_file, 'seek'):
                    uploaded_file.seek(0)
                raise ValidationError(f'Uploaded file exceeds the limit. {limit_msg}')
    else:
        while True:
            chunk = uploaded_file.read(1024 * 1024)
            if not chunk:
                break
            total_bytes += len(chunk)
            if total_bytes > max_bytes:
                if hasattr(uploaded_file, 'seek'):
                    uploaded_file.seek(0)
                raise ValidationError(f'Uploaded file exceeds the limit. {limit_msg}')

    if total_bytes <= 0:
        raise ValidationError('The uploaded GeoJSON file is empty.')

    # Stream-decode directly with json.load instead of duplicating a full-file raw_bytes + text copy in RAM
    if hasattr(uploaded_file, 'seek'):
        uploaded_file.seek(0)
    try:
        reader = codecs.getreader('utf-8-sig')(uploaded_file)
        data = json.load(reader)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValidationError('The uploaded file is not valid UTF-8 JSON/GeoJSON.') from exc
    finally:
        if hasattr(uploaded_file, 'seek'):
            uploaded_file.seek(0)

    parsed = parse_geojson_dict(data)
    parsed['file_size'] = total_bytes
    parsed['original_filename'] = filename[:255]
    return parsed


def _resolve_feature_name(properties, fallback_index):
    """Extract a readable feature name from GeoJSON properties when present."""
    for key in ('name', 'Name', 'NAME', 'title', 'label', 'id', 'ID'):
        val = properties.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return f'Feature #{fallback_index}'


def build_user_geospatial_summary(user):
    """
    Load all valid GeoJSON datasets owned by `user` and return overlay collections
    plus real feature-count statistics without fabricating measurements or areas.
    """
    datasets = list(GeospatialDataset.objects.filter(user=user).order_by('-uploaded_at'))

    overlay_collections = {
        key: {
            'key': key,
            'label': DATASET_STYLE_MAP[key]['label'],
            'style': DATASET_STYLE_MAP[key],
            'features': [],
        }
        for key, _ in GeospatialDataset.CATEGORY_CHOICES
    }

    total_features = 0
    dataset_rows = []

    for ds in datasets:
        loaded_count = 0
        file_accessible = bool(ds.file and ds.file.name)
        load_error = False

        if file_accessible:
            try:
                with ds.file.open('rb') as fh:
                    data = json.loads(fh.read().decode('utf-8-sig'))
                parsed = parse_geojson_dict(data)
                features = parsed['feature_collection']['features']
                loaded_count = len(features)
                total_features += loaded_count

                cat_key = ds.category if ds.category in overlay_collections else 'OTHER'
                cat_label = ds.get_category_display()

                for idx, feat in enumerate(features, start=1):
                    props = dict(feat.get('properties') or {})
                    overlay_collections[cat_key]['features'].append(
                        {
                            'type': 'Feature',
                            'geometry': feat['geometry'],
                            'properties': props,
                            'meta': {
                                'feature_name': _resolve_feature_name(props, idx),
                                'category': cat_key,
                                'category_label': cat_label,
                                'dataset_id': ds.pk,
                                'dataset_name': ds.name,
                            },
                        }
                    )
            except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValidationError):
                load_error = True
        else:
            load_error = True

        dataset_rows.append(
            {
                'obj': ds,
                'loaded_count': loaded_count,
                'load_error': load_error,
            }
        )

    counts_by_category = {
        key: len(overlay_collections[key]['features'])
        for key, _ in GeospatialDataset.CATEGORY_CHOICES
    }

    category_stats = [
        {
            'key': key,
            'label': DATASET_STYLE_MAP[key]['label'],
            'color': DATASET_STYLE_MAP[key]['color'],
            'fillColor': DATASET_STYLE_MAP[key]['fillColor'],
            'icon': DATASET_STYLE_MAP[key]['icon'],
            'count': counts_by_category[key],
        }
        for key, _ in GeospatialDataset.CATEGORY_CHOICES
    ]

    land_use_stats = [
        item for item in category_stats if item['key'] in LAND_USE_CATEGORY_KEYS
    ]
    total_land_use_features = sum(item['count'] for item in land_use_stats)

    return {
        'datasets': dataset_rows,
        'total_datasets': len(datasets),
        'total_features': total_features,
        'counts_by_category': counts_by_category,
        'category_stats': category_stats,
        'land_use_stats': land_use_stats,
        'total_land_use_features': total_land_use_features,
        'overlay_collections': overlay_collections,
    }
