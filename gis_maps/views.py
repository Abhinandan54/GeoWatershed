import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.forms import get_user_display_name
from imagery.models import UploadedImage

from .forms import GeospatialDatasetUploadForm
from .geojson_utils import build_user_geospatial_summary, parse_geojson_dict
from .models import GeospatialDataset
from .services import get_user_map_data


@login_required
def interactive_map_view(request):
    """Render the interactive Leaflet/OpenStreetMap page for the user's geocoded images."""
    selected_category = request.GET.get('category', '').strip()
    valid_categories = dict(UploadedImage.CATEGORY_CHOICES)
    if selected_category not in valid_categories:
        selected_category = ''

    focus_raw = request.GET.get('focus', '').strip()
    focus_id = int(focus_raw) if focus_raw.isdigit() else None

    map_data = get_user_map_data(request.user)
    initial_visible = (
        sum(1 for m in map_data['markers'] if m['category'] == selected_category)
        if selected_category
        else map_data['total_mapped']
    )

    context = {
        'display_name': get_user_display_name(request.user),
        'active_nav': 'interactive-map',
        'markers_data': map_data['markers'],
        'total_uploaded': map_data['total_uploaded'],
        'total_valid_coords': map_data['total_valid_coords'],
        'total_mapped': map_data['total_mapped'],
        'visible_count': initial_visible,
        'legend_items': map_data['legend_items'],
        'selected_category': selected_category,
        'focus_id': focus_id,
    }
    return render(request, 'gis_maps/interactive_map.html', context)


@login_required
def markers_json_view(request):
    """Return validated marker Geo-metadata JSON for the authenticated user."""
    category = request.GET.get('category', '').strip() or None
    map_data = get_user_map_data(request.user, category=category)
    return JsonResponse(
        {
            'markers': map_data['markers'],
            'total_uploaded': map_data['total_uploaded'],
            'total_valid_coords': map_data['total_valid_coords'],
            'total_mapped': map_data['total_mapped'],
            'visible_count': map_data['visible_count'],
        }
    )


@login_required
def geospatial_visualization_view(request):
    """Manage GeoJSON datasets and visualize category overlays and real statistics."""
    if request.method == 'POST':
        form = GeospatialDatasetUploadForm(request.POST, request.FILES)
        if form.is_valid():
            dataset = form.save(user=request.user)
            reproj_note = (
                f' Reprojected from {dataset.source_crs} to WGS84 (EPSG:4326); original source file preserved.'
                if dataset.source_crs and dataset.source_crs != 'EPSG:4326'
                else ''
            )
            messages.success(
                request,
                f'Dataset "{dataset.name}" uploaded successfully '
                f'({dataset.feature_count} valid feature{"s" if dataset.feature_count != 1 else ""}).{reproj_note}',
            )
            return redirect('gis_maps:visualization')
        messages.error(request, 'Could not upload dataset. Please fix the highlighted errors.')
    else:
        form = GeospatialDatasetUploadForm()

    summary = build_user_geospatial_summary(request.user)
    image_map_data = get_user_map_data(request.user)

    chart_payload = {
        'categoryLabels': [item['label'] for item in summary['category_stats']],
        'categoryCounts': [item['count'] for item in summary['category_stats']],
        'categoryColors': [item['color'] for item in summary['category_stats']],
        'landUseLabels': [item['label'] for item in summary['land_use_stats']],
        'landUseCounts': [item['count'] for item in summary['land_use_stats']],
        'landUseColors': [item['color'] for item in summary['land_use_stats']],
    }

    context = {
        'display_name': get_user_display_name(request.user),
        'active_nav': 'geospatial-visualization',
        'form': form,
        'datasets': summary['datasets'],
        'total_datasets': summary['total_datasets'],
        'total_features': summary['total_features'],
        'counts_by_category': summary['counts_by_category'],
        'category_stats': summary['category_stats'],
        'land_use_stats': summary['land_use_stats'],
        'total_land_use_features': summary['total_land_use_features'],
        'overlay_collections': summary['overlay_collections'],
        'chart_payload': chart_payload,
        'reference_image_markers': image_map_data['markers'],
    }
    return render(request, 'gis_maps/visualization.html', context)


@login_required
@require_POST
def dataset_delete_view(request, pk):
    """Delete a GeoJSON dataset owned by the authenticated user."""
    dataset = get_object_or_404(GeospatialDataset, pk=pk, user=request.user)
    name = dataset.name
    if dataset.file:
        dataset.file.delete(save=False)
    if dataset.source_file:
        dataset.source_file.delete(save=False)
    dataset.delete()
    messages.success(request, f'Dataset "{name}" has been deleted.')
    return redirect('gis_maps:visualization')


@login_required
def dataset_geojson_view(request, pk):
    """Return validated GeoJSON content for a dataset owned by the logged-in user."""
    dataset = get_object_or_404(GeospatialDataset, pk=pk, user=request.user)
    if not dataset.file or not dataset.file.name:
        return JsonResponse({'error': 'Dataset file not found.'}, status=404)

    try:
        with dataset.file.open('rb') as fh:
            data = json.loads(fh.read().decode('utf-8-sig'))
        parsed = parse_geojson_dict(data)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValidationError):
        return JsonResponse({'error': 'Dataset file is missing or invalid GeoJSON.'}, status=400)

    return JsonResponse(parsed['feature_collection'])
