from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404, HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.forms import get_user_display_name
from gis_maps.geojson_utils import DATASET_STYLE_MAP
from gis_maps.models import GeospatialDataset

from .models import AnalysisReport
from .report_service import (
    DEFAULT_STUDY_AREA,
    PROJECT_TITLE,
    generate_csv_bytes,
    generate_geojson_bytes,
    generate_pdf_report_buffer,
)
from .spatial_service import build_watershed_analysis, get_analysis_overlay_geojson


def _build_overlay_meta(analysis):
    """Build overlay metadata list for Leaflet map views."""
    return [
        {
            'key': key,
            'label': 'General Land / Reference' if key == 'OTHER' else label,
            'color': DATASET_STYLE_MAP[key]['color'],
            'fillColor': DATASET_STYLE_MAP[key]['fillColor'],
            'count': analysis['summary_counts'].get(
                {
                    'WATER_BODIES': 'total_water_bodies',
                    'DRAINAGE_NETWORK': 'total_drainage',
                    'WATERSHED_BOUNDARIES': 'total_boundaries',
                }.get(key, ''),
                next(
                    (
                        item['feature_count']
                        for item in analysis['land_breakdown']
                        if item['key'] == key
                    ),
                    0,
                ),
            ),
            'url': reverse('analysis:overlay_geojson', args=[key]),
        }
        for key, label in GeospatialDataset.CATEGORY_CHOICES
    ]


@login_required
def watershed_analysis_view(request):
    """Render the Watershed Analysis dashboard using real uploaded datasets and imagery."""
    selected_boundary_id = request.GET.get('boundary', '').strip() or None
    water_class_filter = request.GET.get('water_class', '').strip()

    analysis = build_watershed_analysis(
        request.user,
        selected_boundary_id=selected_boundary_id,
        water_class_filter=water_class_filter,
    )

    context = {
        'display_name': get_user_display_name(request.user),
        'active_nav': 'watershed-analysis',
        'analysis': analysis,
        'overlay_meta': _build_overlay_meta(analysis),
    }
    return render(request, 'analysis/watershed_analysis.html', context)


@login_required
def overlay_geojson_view(request, category):
    """Serve a single category's GeoJSON overlay asynchronously for the logged-in user."""
    valid_keys = dict(GeospatialDataset.CATEGORY_CHOICES)
    if category not in valid_keys:
        raise Http404('Unknown dataset category.')

    water_class = request.GET.get('water_class', '').strip()
    payload = get_analysis_overlay_geojson(
        request.user,
        category=category,
        water_class_filter=water_class,
    )
    if payload is None:
        raise Http404('Overlay not found.')

    return JsonResponse(payload)


@login_required
def reports_dashboard_view(request):
    """Render the Phase 7 Reports & Results page with real metrics and export options."""
    selected_boundary_id = request.GET.get('boundary', '').strip() or None
    analysis = build_watershed_analysis(request.user, selected_boundary_id=selected_boundary_id)
    saved_reports = AnalysisReport.objects.filter(user=request.user)

    sr = analysis['spatial_results']
    has_area_or_length = bool(
        (sr and sr['area_sq_km'] is not None)
        or analysis['valid_drainage_length_count'] > 0
    )

    reports_chart_payload = {
        'categoryLabels': analysis['chart_payload']['categoryLabels'],
        'categoryCounts': analysis['chart_payload']['categoryCounts'],
        'categoryColors': analysis['chart_payload']['categoryColors'],
        'measurementLabels': [
            lbl
            for lbl, val in [
                ('Boundary Area (km²)', sr['area_sq_km'] if sr else None),
                (
                    'Total Drainage Length (km)',
                    analysis['total_drainage_length_km']
                    if analysis['valid_drainage_length_count'] > 0
                    else None,
                ),
                (
                    'In-Watershed Drainage (km)',
                    sr['drainage_inside_length_km']
                    if (sr and sr['drainage_inside_count'] > 0)
                    else None,
                ),
            ]
            if val is not None
        ],
        'measurementValues': [
            val
            for val in [
                sr['area_sq_km'] if sr else None,
                analysis['total_drainage_length_km']
                if analysis['valid_drainage_length_count'] > 0
                else None,
                sr['drainage_inside_length_km']
                if (sr and sr['drainage_inside_count'] > 0)
                else None,
            ]
            if val is not None
        ],
    }

    context = {
        'display_name': get_user_display_name(request.user),
        'active_nav': 'reports',
        'project_title': PROJECT_TITLE,
        'study_area': DEFAULT_STUDY_AREA,
        'analysis': analysis,
        'saved_reports': saved_reports,
        'has_area_or_length': has_area_or_length,
        'reports_chart_payload': reports_chart_payload,
    }
    return render(request, 'analysis/reports.html', context)


@login_required
def export_pdf_report_view(request):
    """Generate, log, and stream a Watershed Analysis PDF report via FileResponse."""
    selected_boundary_id = request.GET.get('boundary', '').strip() or None
    analysis = build_watershed_analysis(request.user, selected_boundary_id=selected_boundary_id)

    pdf_buffer = generate_pdf_report_buffer(
        request.user,
        analysis,
        study_area=DEFAULT_STUDY_AREA,
    )

    counts = analysis['summary_counts']
    boundary_name = (
        analysis['selected_boundary']['name']
        if analysis['selected_boundary']
        else ''
    )
    AnalysisReport.objects.create(
        user=request.user,
        title=f'Watershed Report - {DEFAULT_STUDY_AREA}',
        study_area=DEFAULT_STUDY_AREA,
        selected_boundary_name=boundary_name,
        total_datasets=counts['total_datasets'],
        total_water_bodies=counts['total_water_bodies'],
        total_drainage=counts['total_drainage'],
        total_photos=counts['total_geotagged_photos'],
        total_boundaries=counts['total_boundaries'],
    )

    timestamp = timezone.localtime(timezone.now()).strftime('%Y%m%d_%H%M%S')
    return FileResponse(
        pdf_buffer,
        as_attachment=True,
        filename=f'GeoWatershed_Report_{timestamp}.pdf',
        content_type='application/pdf',
    )


@login_required
def export_csv_view(request):
    """Export requested watershed dataset/analysis table as a CSV download."""
    export_type = request.GET.get('type', 'datasets').strip()
    selected_boundary_id = request.GET.get('boundary', '').strip() or None

    csv_buffer, filename = generate_csv_bytes(
        request.user,
        export_type=export_type,
        selected_boundary_id=selected_boundary_id,
    )
    if csv_buffer is None:
        return HttpResponseBadRequest('Unsupported CSV export type requested.')

    return FileResponse(
        csv_buffer,
        as_attachment=True,
        filename=filename,
        content_type='text/csv; charset=utf-8',
    )


@login_required
def export_geojson_view(request):
    """Export requested user-owned geographical features as valid WGS84 GeoJSON."""
    export_type = request.GET.get('type', 'all_datasets').strip()
    dataset_id_raw = request.GET.get('dataset_id', '').strip()
    dataset_id = None

    if export_type == 'dataset':
        if not dataset_id_raw.isdigit():
            return HttpResponseBadRequest('A valid dataset_id is required.')
        dataset_id = int(dataset_id_raw)

    gj_buffer, filename = generate_geojson_bytes(
        request.user,
        export_type=export_type,
        dataset_id=dataset_id,
    )
    if gj_buffer is None:
        return HttpResponseBadRequest('Unsupported GeoJSON export type requested.')

    return FileResponse(
        gj_buffer,
        as_attachment=True,
        filename=filename,
        content_type='application/geo+json',
    )


@login_required
@require_POST
def delete_report_view(request, pk):
    """Delete a generated report record owned by the authenticated user."""
    report = get_object_or_404(AnalysisReport, pk=pk, user=request.user)
    report.delete()
    messages.success(request, 'Report log entry removed.')
    return redirect('analysis:reports')


@login_required
def print_map_report_view(request):
    """Render a print-ready Leaflet map report sheet with legend, scale bar, and North arrow."""
    selected_boundary_id = request.GET.get('boundary', '').strip() or None
    analysis = build_watershed_analysis(request.user, selected_boundary_id=selected_boundary_id)

    context = {
        'display_name': get_user_display_name(request.user),
        'active_nav': 'reports',
        'project_title': PROJECT_TITLE,
        'study_area': DEFAULT_STUDY_AREA,
        'generated_at': timezone.localtime(timezone.now()),
        'analysis': analysis,
        'overlay_meta': _build_overlay_meta(analysis),
    }
    return render(request, 'analysis/print_map.html', context)
