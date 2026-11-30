import math

from django.urls import reverse
from django.utils import timezone

from imagery.models import UploadedImage

CATEGORY_STYLE_MAP = {
    'WATER_BODIES': {
        'label': 'Water Bodies',
        'color': '#0d6efd',
        'icon': 'bi-droplet-fill',
    },
    'AGRICULTURAL_LAND': {
        'label': 'Agricultural Land',
        'color': '#198754',
        'icon': 'bi-grid-3x3-gap-fill',
    },
    'VEGETATION': {
        'label': 'Vegetation',
        'color': '#14532d',
        'icon': 'bi-tree-fill',
    },
    'BARREN_LAND': {
        'label': 'Barren Land',
        'color': '#b45309',
        'icon': 'bi-layers-half',
    },
    'SOIL_EROSION': {
        'label': 'Soil Erosion',
        'color': '#dc3545',
        'icon': 'bi-exclamation-triangle-fill',
    },
    'OTHER': {
        'label': 'Other',
        'color': '#475569',
        'icon': 'bi-geo-alt-fill',
    },
}


def is_valid_coordinate_pair(latitude, longitude):
    """Return (True, lat_float, lon_float) if coordinates are finite and in WGS84 bounds."""
    if latitude is None or longitude is None:
        return False, None, None
    try:
        lat = float(latitude)
        lon = float(longitude)
    except (TypeError, ValueError):
        return False, None, None

    if math.isnan(lat) or math.isnan(lon) or math.isinf(lat) or math.isinf(lon):
        return False, None, None
    if lat < -90.0 or lat > 90.0 or lon < -180.0 or lon > 180.0:
        return False, None, None
    return True, lat, lon


def has_accessible_image_file(image_obj):
    """Verify the UploadedImage has a readable file path present in storage."""
    if not image_obj.image or not image_obj.image.name:
        return False
    try:
        return image_obj.image.storage.exists(image_obj.image.name)
    except (OSError, ValueError):
        return False


def serialize_image_marker(image_obj, lat, lon):
    """Serialize a validated UploadedImage record into safe map-marker metadata."""
    style = CATEGORY_STYLE_MAP.get(image_obj.category, CATEGORY_STYLE_MAP['OTHER'])
    local_uploaded = timezone.localtime(image_obj.uploaded_at)
    return {
        'id': image_obj.pk,
        'title': image_obj.title,
        'category': image_obj.category,
        'category_label': image_obj.get_category_display(),
        'color': style['color'],
        'latitude': lat,
        'longitude': lon,
        'latitude_display': f'{lat:.6f}',
        'longitude_display': f'{lon:.6f}',
        'location_source': image_obj.location_source,
        'location_source_label': image_obj.get_location_source_display(),
        'uploaded_at': local_uploaded.strftime('%b %d, %Y, %I:%M %p'),
        'image_url': image_obj.image.url,
        'detail_url': reverse('imagery:detail', args=[image_obj.pk]),
    }


def get_user_map_data(user, category=None):
    """
    Build validated marker list and real database statistics for a specific user.
    Only images with valid WGS84 coordinates and accessible files become markers.
    """
    all_images = list(UploadedImage.objects.filter(user=user).order_by('-uploaded_at'))
    total_uploaded = len(all_images)
    valid_coord_count = 0
    all_markers = []
    category_counts = {key: 0 for key in CATEGORY_STYLE_MAP}

    for img in all_images:
        is_valid, lat, lon = is_valid_coordinate_pair(img.latitude, img.longitude)
        if not is_valid:
            continue
        valid_coord_count += 1

        if not has_accessible_image_file(img):
            continue

        marker = serialize_image_marker(img, lat, lon)
        all_markers.append(marker)
        if img.category in category_counts:
            category_counts[img.category] += 1
        else:
            category_counts['OTHER'] += 1

    valid_categories = dict(UploadedImage.CATEGORY_CHOICES)
    if category and category in valid_categories:
        filtered_markers = [m for m in all_markers if m['category'] == category]
    else:
        filtered_markers = all_markers

    legend_items = [
        {
            'key': key,
            'label': label,
            'color': CATEGORY_STYLE_MAP[key]['color'],
            'icon': CATEGORY_STYLE_MAP[key]['icon'],
            'count': category_counts.get(key, 0),
        }
        for key, label in UploadedImage.CATEGORY_CHOICES
    ]

    return {
        'markers': filtered_markers,
        'total_uploaded': total_uploaded,
        'total_valid_coords': valid_coord_count,
        'total_mapped': len(all_markers),
        'visible_count': len(filtered_markers),
        'legend_items': legend_items,
    }
