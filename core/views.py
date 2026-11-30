from django.apps import apps
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import render

from accounts.forms import get_user_display_name
from analysis.models import AnalysisReport
from gis_maps.geojson_utils import build_user_geospatial_summary
from gis_maps.services import get_user_map_data
from imagery.models import UploadedImage

PLACEHOLDER_MODULES = {}


def home(request):
    """Render the Watershed GIS landing page."""
    focus_areas = [
        {
            'title': 'Water Bodies',
            'description': 'Document ponds, check dams, reservoirs, and surface water features with verified coordinates.',
            'icon': 'bi-droplet-fill',
            'tone': 'blue',
        },
        {
            'title': 'Agricultural Land',
            'description': 'Visualize cropland distribution and field-level observations across sub-watersheds.',
            'icon': 'bi-grid-3x3-gap-fill',
            'tone': 'green',
        },
        {
            'title': 'Vegetation Cover',
            'description': 'Track riparian buffers, forest patches, and vegetative restoration sites using GIS layers.',
            'icon': 'bi-tree-fill',
            'tone': 'green',
        },
        {
            'title': 'Barren & Degraded Land',
            'description': 'Identify uncultivated or degraded parcels from classified land-use datasets for treatment planning.',
            'icon': 'bi-layers-half',
            'tone': 'blue',
        },
        {
            'title': 'Erosion-Prone Zones',
            'description': 'Record field evidence of gully or sheet erosion alongside terrain and drainage context.',
            'icon': 'bi-exclamation-triangle-fill',
            'tone': 'blue',
        },
        {
            'title': 'Watershed Boundaries & Drainage',
            'description': 'Overlay GeoJSON watershed boundaries and stream networks to calculate real spatial statistics.',
            'icon': 'bi-diagram-3-fill',
            'tone': 'green',
        },
    ]

    phases = [
        {
            'number': 1,
            'title': 'Project Setup & Homepage',
            'summary': 'Django configuration, environment variables, SQLite database, static/media routing, and homepage.',
            'status': 'Complete',
        },
        {
            'number': 2,
            'title': 'Authentication & Dashboard',
            'summary': 'User registration, login/logout, profile management, and GIS sidebar dashboard.',
            'status': 'Complete',
        },
        {
            'number': 3,
            'title': 'Image Upload & EXIF GPS',
            'summary': 'Upload field images, extract EXIF GPS metadata, or enter coordinates manually.',
            'status': 'Complete',
        },
        {
            'number': 4,
            'title': 'Interactive Geographical Map',
            'summary': 'Leaflet map with OpenStreetMap base layer, category filters, and image popups.',
            'status': 'Complete',
        },
        {
            'number': 5,
            'title': 'Geospatial Visualization',
            'summary': 'GeoJSON & dataset overlays for land use, water bodies, vegetation, and drainage.',
            'status': 'Complete',
        },
        {
            'number': 6,
            'title': 'Watershed Analysis & Charts',
            'summary': 'Real area calculations from valid boundaries and interactive Chart.js summaries.',
            'status': 'Complete',
        },
        {
            'number': 7,
            'title': 'Reports & Final Polish',
            'summary': 'Downloadable PDF/CSV/GeoJSON reports, printable maps, and end-to-end validation.',
            'status': 'Complete',
        },
    ]

    context = {
        'focus_areas': focus_areas,
        'phases': phases,
    }
    return render(request, 'core/home.html', context)


@login_required
def dashboard(request):
    """Render the protected GeoWatershed dashboard with real database counts."""
    user_images = UploadedImage.objects.filter(user=request.user)
    map_data = get_user_map_data(request.user)
    geo_summary = build_user_geospatial_summary(request.user)

    summary_cards = [
        {
            'title': 'Total Uploaded Images',
            'count': map_data['total_uploaded'],
            'icon': 'bi-image-fill',
            'tone': 'green',
            'note': 'Your uploaded field images',
        },
        {
            'title': 'Total Mapped Locations',
            'count': map_data['total_mapped'],
            'icon': 'bi-geo-alt-fill',
            'tone': 'blue',
            'note': 'Images plotted on interactive map',
        },
        {
            'title': 'Total Geospatial Datasets',
            'count': geo_summary['total_datasets'],
            'icon': 'bi-layers-fill',
            'tone': 'green',
            'note': f"{geo_summary['total_features']} valid GeoJSON feature{'s' if geo_summary['total_features'] != 1 else ''}",
        },
        {
            'title': 'Total Analysis Reports',
            'count': AnalysisReport.objects.filter(user=request.user).count(),
            'icon': 'bi-file-earmark-bar-graph-fill',
            'tone': 'blue',
            'note': 'Generated watershed PDF reports',
        },
    ]

    context = {
        'display_name': get_user_display_name(request.user),
        'active_nav': 'dashboard',
        'summary_cards': summary_cards,
        'recent_images': user_images[:5],
        'mapped_markers': map_data['markers'],
        'geo_summary': geo_summary,
    }
    return render(request, 'core/dashboard.html', context)


@login_required
def module_placeholder(request, module_slug):
    """Render an informative placeholder page for upcoming Phase 3-7 modules."""
    module_info = PLACEHOLDER_MODULES.get(module_slug)
    if not module_info:
        raise Http404('Module not found.')

    context = {
        'display_name': get_user_display_name(request.user),
        'active_nav': module_info['active_nav'],
        'module': module_info,
    }
    return render(request, 'core/module_placeholder.html', context)
