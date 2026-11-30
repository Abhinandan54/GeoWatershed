import csv
import io
import json
from xml.sax.saxutils import escape

from django.shortcuts import get_object_or_404
from django.utils import timezone
from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.shapes import Drawing, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from accounts.forms import get_user_display_name
from gis_maps.models import GeospatialDataset
from imagery.models import UploadedImage

from .spatial_service import (
    build_watershed_analysis,
    geodesic_length_km,
    load_user_parsed_datasets,
)

PROJECT_TITLE = (
    'Application of Geospatial Techniques for Visualization and Analysis '
    'to Interpret Geocoded Images to Enhance Watershed Development Outcomes'
)
DEFAULT_STUDY_AREA = 'Phagwara, Kapurthala, Punjab, India'


def _pdf_table(data, col_widths=None, header_bg='#144d33'):
    """Build a consistently styled ReportLab table."""
    table = Table(data, colWidths=col_widths, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor(header_bg)),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                ('FONTSIZE', (0, 0), (-1, 0), 9),
                ('FONTSIZE', (0, 1), (-1, -1), 8.5),
                ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f4f8f6')]),
                ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#cddbd3')),
                ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                ('TOPPADDING', (0, 0), (-1, -1), 5),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
                ('LEFTPADDING', (0, 0), (-1, -1), 6),
                ('RIGHTPADDING', (0, 0), (-1, -1), 6),
            ]
        )
    )
    return table


def _build_category_bar_drawing(chart_payload):
    """Create a vector bar chart Drawing of dataset feature counts for the PDF."""
    labels = chart_payload.get('categoryLabels') or []
    counts = chart_payload.get('categoryCounts') or []
    if not labels or not counts or sum(counts) == 0:
        return None

    short_labels = [
        lbl.replace('Watershed Boundaries', 'Boundaries')
        .replace('Agricultural Land', 'Agriculture')
        .replace('Drainage Network', 'Drainage')
        .replace('General Land / Other', 'General/Other')
        for lbl in labels
    ]

    drawing = Drawing(470, 175)
    drawing.add(
        String(
            10,
            160,
            'Geographical Features by Category (Actual Stored Counts)',
            fontName='Helvetica-Bold',
            fontSize=9.5,
            fillColor=colors.HexColor('#144d33'),
        )
    )

    chart = VerticalBarChart()
    chart.x = 38
    chart.y = 32
    chart.height = 115
    chart.width = 415
    chart.data = [counts]
    chart.bars[0].fillColor = colors.HexColor('#146c94')
    chart.valueAxis.valueMin = 0
    max_val = max(counts)
    chart.valueAxis.valueMax = max(5, int(max_val * 1.15) + 1)
    chart.valueAxis.labels.fontSize = 7.5
    chart.categoryAxis.categoryNames = short_labels
    chart.categoryAxis.labels.fontSize = 7
    chart.categoryAxis.labels.angle = 12
    chart.categoryAxis.labels.boxAnchor = 'ne'

    drawing.add(chart)
    return drawing


def generate_pdf_report_buffer(user, analysis, study_area=DEFAULT_STUDY_AREA):
    """Generate a structured Watershed Analysis PDF report into an in-memory BytesIO buffer."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=0.6 * inch,
        rightMargin=0.6 * inch,
        topMargin=0.6 * inch,
        bottomMargin=0.6 * inch,
        title='GeoWatershed Analysis Report',
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        'GWTitle',
        parent=styles['Title'],
        fontName='Helvetica-Bold',
        fontSize=14,
        leading=18,
        textColor=colors.HexColor('#144d33'),
        alignment=0,
        spaceAfter=6,
    )
    heading_style = ParagraphStyle(
        'GWHeading',
        parent=styles['Heading2'],
        fontName='Helvetica-Bold',
        fontSize=11,
        leading=14,
        textColor=colors.HexColor('#146c94'),
        spaceBefore=12,
        spaceAfter=5,
    )
    body_style = ParagraphStyle(
        'GWBody',
        parent=styles['Normal'],
        fontSize=9.2,
        leading=13,
        textColor=colors.HexColor('#1e293b'),
        spaceAfter=6,
    )
    notice_style = ParagraphStyle(
        'GWNotice',
        parent=body_style,
        backColor=colors.HexColor('#fff7ed'),
        borderColor=colors.HexColor('#f59e0b'),
        borderWidth=0.6,
        borderPadding=6,
    )

    generated_at = timezone.localtime(timezone.now())
    display_name = get_user_display_name(user)
    counts = analysis['summary_counts']
    all_user_images = list(UploadedImage.objects.filter(user=user).order_by('-uploaded_at'))

    story = []

    # 1. Title & Report Metadata
    story.append(Paragraph('GeoWatershed &mdash; Watershed Analysis Report', title_style))
    story.append(Paragraph(escape(PROJECT_TITLE), body_style))

    meta_table = _pdf_table(
        [
            ['Report Field', 'Details'],
            ['Study Area', escape(study_area)],
            ['Generated Date', generated_at.strftime('%B %d, %Y at %I:%M %p')],
            ['Generated By', escape(display_name)],
            ['Coordinate Reference System', 'WGS 84 (EPSG:4326) &mdash; Geodesic Ellipsoid'],
        ],
        col_widths=[2.0 * inch, 4.9 * inch],
    )
    story.append(meta_table)
    story.append(Spacer(1, 8))

    # 2. Project Overview
    story.append(Paragraph('1. Project Overview', heading_style))
    story.append(
        Paragraph(
            'This report summarizes uploaded geocoded field photographs, validated GeoJSON geospatial '
            'datasets, and WGS84 spatial calculations to support water and land resource planning. '
            'All metrics are derived strictly from verified database records without fabricated measurements.',
            body_style,
        )
    )

    # 3. Summary Counts
    story.append(Paragraph('2. Available Data &amp; Analysis Summary', heading_style))
    summary_rows = [
        ['Metric', 'Count / Value'],
        ['Total Uploaded Geospatial Datasets', str(counts['total_datasets'])],
        ['Total Water-Body Features', str(counts['total_water_bodies'])],
        ['Total Drainage Network Features', str(counts['total_drainage'])],
        ['Total Geotagged Photographs', str(counts['total_geotagged_photos'])],
        ['Available Watershed Boundary Features', str(counts['total_boundaries'])],
        ['Available Detailed Land-Use Features', str(counts['total_land_use'])],
    ]
    story.append(_pdf_table(summary_rows, col_widths=[4.4 * inch, 2.5 * inch]))

    # 4. Dataset Details & Sources
    story.append(Paragraph('3. Dataset Details &amp; Sources', heading_style))
    if analysis['dataset_records']:
        ds_rows = [['Dataset Name', 'Category', 'Features', 'Geometry', 'Upload Date']]
        for rec in analysis['dataset_records']:
            ds = rec['dataset']
            ds_rows.append(
                [
                    Paragraph(escape(ds.name), body_style),
                    escape(ds.get_category_display()),
                    str(rec['valid_feature_count']),
                    escape(ds.geometry_types or 'N/A'),
                    timezone.localtime(ds.uploaded_at).strftime('%Y-%m-%d'),
                ]
            )
        story.append(
            _pdf_table(
                ds_rows,
                col_widths=[2.1 * inch, 1.4 * inch, 0.7 * inch, 1.6 * inch, 1.1 * inch],
            )
        )
    else:
        story.append(Paragraph('No geospatial datasets have been uploaded yet.', body_style))

    # 5. Water-Body Analysis
    story.append(Paragraph('4. Water-Body Analysis', heading_style))
    if counts['total_water_bodies'] > 0:
        story.append(
            Paragraph(
                f"Total water-body features available: <b>{counts['total_water_bodies']}</b>. "
                'Lake area and water volume are not fabricated where unmeasured.',
                body_style,
            )
        )
        wb_rows = [['Feature Name', 'Class', 'Region / Admin', 'Dataset Source']]
        for row in analysis['water_table_rows'][:15]:
            wb_rows.append(
                [
                    Paragraph(escape(str(row['name'])), body_style),
                    escape(str(row['feature_class'])),
                    escape(str(row['admin'])),
                    Paragraph(escape(str(row['dataset_name'])), body_style),
                ]
            )
        story.append(
            _pdf_table(wb_rows, col_widths=[2.1 * inch, 1.3 * inch, 1.5 * inch, 2.0 * inch])
        )
        if analysis['water_total_filtered'] > 15:
            story.append(
                Paragraph(
                    f"Showing top 15 of {analysis['water_total_filtered']} water-body features. "
                    'Export CSV for the complete feature list.',
                    body_style,
                )
            )
    else:
        story.append(Paragraph('No water-body datasets have been uploaded.', body_style))

    # 6. Drainage Network Analysis
    story.append(Paragraph('5. Drainage Network Analysis', heading_style))
    if counts['total_drainage'] > 0:
        length_note = (
            f"{analysis['total_drainage_length_km']} km (WGS84 geodesic)"
            if analysis['valid_drainage_length_count'] > 0
            else 'Unavailable'
        )
        story.append(
            Paragraph(
                f"Total drainage features: <b>{counts['total_drainage']}</b> &bull; "
                f"Total calculated drainage length: <b>{length_note}</b>.",
                body_style,
            )
        )
    else:
        story.append(
            Paragraph(
                'Drainage network dataset is unavailable. Upload a GeoJSON rivers/streams dataset to compute drainage lengths.',
                body_style,
            )
        )

    # 7. Geotagged Photograph Summary
    story.append(Paragraph('6. Geotagged Photograph Summary', heading_style))
    if all_user_images:
        story.append(
            Paragraph(
                f"Total uploaded images: <b>{len(all_user_images)}</b> &bull; "
                f"Images with valid GPS coordinates: <b>{counts['total_geotagged_photos']}</b>.",
                body_style,
            )
        )
        photo_rows = [['Title', 'Category', 'Latitude', 'Longitude', 'GPS Source']]
        for img in all_user_images[:15]:
            photo_rows.append(
                [
                    Paragraph(escape(img.title), body_style),
                    escape(img.get_category_display()),
                    str(img.latitude) if img.latitude is not None else 'N/A',
                    str(img.longitude) if img.longitude is not None else 'N/A',
                    escape(img.get_location_source_display()),
                ]
            )
        story.append(
            _pdf_table(
                photo_rows,
                col_widths=[2.0 * inch, 1.4 * inch, 1.0 * inch, 1.0 * inch, 1.5 * inch],
            )
        )
    else:
        story.append(Paragraph('No field photographs have been uploaded yet.', body_style))

    # 8. Spatial Analysis & Watershed Boundary Results
    story.append(Paragraph('7. Spatial Analysis &amp; Watershed Boundary Results', heading_style))
    if analysis['selected_boundary'] and analysis['spatial_results']:
        sr = analysis['spatial_results']
        sp_rows = [
            ['Spatial Metric', 'Measured Value'],
            ['Selected Watershed Boundary', escape(sr['boundary_name'])],
            [
                'Boundary Geodesic Area',
                f"{sr['area_sq_km']} km² ({sr['area_ha']} hectares)"
                if sr['area_sq_km'] is not None
                else 'Unavailable',
            ],
            [
                'Boundary Perimeter',
                f"{sr['perimeter_km']} km" if sr['perimeter_km'] is not None else 'Unavailable',
            ],
            ['Geotagged Photos Inside Watershed', str(sr['photos_inside_count'])],
            ['Water Bodies Intersecting Watershed', str(sr['water_inside_count'])],
            [
                'Drainage Within Watershed',
                f"{sr['drainage_inside_count']} feature(s), {sr['drainage_inside_length_km']} km",
            ],
        ]
        story.append(_pdf_table(sp_rows, col_widths=[3.2 * inch, 3.7 * inch]))
    else:
        story.append(
            Paragraph(
                '<b>Watershed boundary dataset is unavailable.</b> Watershed area is not calculated, '
                'point-in-polygon containment is omitted, and watershed delineation has not been performed. '
                'Administrative state boundaries are not treated as watershed boundaries.',
                notice_style,
            )
        )

    # Land & Reference Polygons Extent Note
    land_rows_nonempty = [r for r in analysis.get('land_breakdown', []) if r['feature_count'] > 0]
    if land_rows_nonempty:
        story.append(Spacer(1, 6))
        lu_table_rows = [['Category', 'Source Dataset(s)', 'Features', 'WGS84 Extent & Scope', 'Area (km²)']]
        for row in land_rows_nonempty:
            extent_lbl = (
                f"Lon {row['bounds_wgs84'][0]}..{row['bounds_wgs84'][2]}, "
                f"Lat {row['bounds_wgs84'][1]}..{row['bounds_wgs84'][3]}"
                if row.get('bounds_wgs84')
                else 'N/A'
            )
            if row.get('is_large_region') or not row.get('overlaps_study_area'):
                extent_lbl += ' (External / Large Region)'
            lu_table_rows.append(
                [
                    escape(row['label']),
                    Paragraph(escape(', '.join(row.get('dataset_names') or [])), body_style),
                    str(row['feature_count']),
                    Paragraph(escape(extent_lbl), body_style),
                    str(row['area_sq_km']) if row['area_sq_km'] is not None else 'N/A',
                ]
            )
        story.append(
            _pdf_table(
                lu_table_rows,
                col_widths=[1.35 * inch, 1.45 * inch, 0.65 * inch, 2.35 * inch, 1.1 * inch],
            )
        )
    for notice in analysis.get('large_region_notices', []):
        story.append(Spacer(1, 4))
        story.append(Paragraph(escape(notice), notice_style))

    # 9. Chart
    chart_drawing = _build_category_bar_drawing(analysis['chart_payload'])
    if chart_drawing is not None:
        story.append(Paragraph('8. Visual Feature Distribution', heading_style))
        story.append(chart_drawing)

    # 10. Methodology & Limitations
    story.append(Paragraph('9. Methodology &amp; Limitations', heading_style))
    story.append(
        Paragraph(
            '&bull; Geotagged photographs extract decimal-degree WGS84 coordinates from EXIF GPS metadata or manual map selection.<br/>'
            '&bull; Vector datasets are validated in WGS84 (EPSG:4326); polygon areas and line lengths use ellipsoidal geodesic calculations (PyProj Geod + Shapely).<br/>'
            '&bull; Standard field photographs provide site evidence only and cannot independently identify groundwater, soil quality, or watershed boundaries.<br/>'
            '&bull; Genuine watershed delineation requires Digital Elevation Model (DEM) and hydrological flow-direction rasters.',
            body_style,
        )
    )

    # 11. Conclusion
    story.append(Paragraph('10. Conclusion', heading_style))
    story.append(
        Paragraph(
            f"For the study area ({escape(study_area)}), GeoWatershed consolidated "
            f"{counts['total_datasets']} geospatial dataset(s), {counts['total_geotagged_photos']} geotagged "
            f"field photograph(s), and {counts['total_water_bodies']} water-body feature(s). "
            'Uploading verified sub-watershed boundaries, classified land-use layers, and river networks '
            'further enables site-specific spatial containment and resource planning.',
            body_style,
        )
    )

    doc.build(story)
    buffer.seek(0)
    return buffer


def generate_csv_bytes(user, export_type, selected_boundary_id=None):
    """Build a UTF-8-SIG CSV export buffer and filename for the requested data type."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    timestamp = timezone.localtime(timezone.now()).strftime('%Y%m%d_%H%M')

    if export_type == 'datasets':
        writer.writerow(
            [
                'Dataset ID',
                'Dataset Name',
                'Category',
                'Description',
                'Feature Count',
                'Geometry Types',
                'File Size (Bytes)',
                'Uploaded At',
                'Uploaded By',
            ]
        )
        for ds in GeospatialDataset.objects.filter(user=user).order_by('-uploaded_at'):
            writer.writerow(
                [
                    ds.pk,
                    ds.name,
                    ds.get_category_display(),
                    ds.description,
                    ds.feature_count,
                    ds.geometry_types,
                    ds.file_size or '',
                    timezone.localtime(ds.uploaded_at).strftime('%Y-%m-%d %H:%M:%S'),
                    ds.user.username,
                ]
            )
        filename = f'geowatershed_datasets_{timestamp}.csv'

    elif export_type == 'water_bodies':
        loaded = load_user_parsed_datasets(user)
        writer.writerow(
            [
                'Feature Name',
                'Feature Class',
                'Region / Admin',
                'Dam Name',
                'Scale Rank',
                'Geometry Type',
                'Dataset Source',
            ]
        )
        for f in loaded['features_by_category']['WATER_BODIES']:
            writer.writerow(
                [
                    f.name,
                    f.properties.get('featurecla') or '',
                    f.properties.get('admin') or '',
                    f.properties.get('dam_name') or '',
                    f.properties.get('scalerank') if f.properties.get('scalerank') is not None else '',
                    f.geom_type,
                    f.dataset_name,
                ]
            )
        filename = f'geowatershed_water_bodies_{timestamp}.csv'

    elif export_type == 'drainage':
        loaded = load_user_parsed_datasets(user)
        writer.writerow(
            [
                'Feature Name',
                'Geometry Type',
                'Geodesic Length (km)',
                'Dataset Source',
            ]
        )
        for f in loaded['features_by_category']['DRAINAGE_NETWORK']:
            writer.writerow(
                [
                    f.name,
                    f.geom_type,
                    geodesic_length_km(f.shapely_geom) or '',
                    f.dataset_name,
                ]
            )
        filename = f'geowatershed_drainage_{timestamp}.csv'

    elif export_type == 'photos':
        writer.writerow(
            [
                'Photo ID',
                'Title',
                'Category',
                'Description',
                'Latitude',
                'Longitude',
                'GPS Source',
                'Capture Date',
                'Width (px)',
                'Height (px)',
                'Uploaded At',
            ]
        )
        for img in UploadedImage.objects.filter(user=user).order_by('-uploaded_at'):
            writer.writerow(
                [
                    img.pk,
                    img.title,
                    img.get_category_display(),
                    img.description,
                    str(img.latitude) if img.latitude is not None else '',
                    str(img.longitude) if img.longitude is not None else '',
                    img.get_location_source_display(),
                    timezone.localtime(img.captured_at).strftime('%Y-%m-%d %H:%M:%S')
                    if img.captured_at
                    else '',
                    img.image_width or '',
                    img.image_height or '',
                    timezone.localtime(img.uploaded_at).strftime('%Y-%m-%d %H:%M:%S'),
                ]
            )
        filename = f'geowatershed_photos_{timestamp}.csv'

    elif export_type == 'spatial_analysis':
        analysis = build_watershed_analysis(user, selected_boundary_id=selected_boundary_id)
        counts = analysis['summary_counts']
        writer.writerow(['Metric', 'Value', 'Unit', 'Notes'])
        writer.writerow(['Study Area', DEFAULT_STUDY_AREA, '', 'Configured project study area'])
        writer.writerow(['Total Uploaded Datasets', counts['total_datasets'], 'datasets', 'Real DB count'])
        writer.writerow(['Water-Body Features', counts['total_water_bodies'], 'features', 'Real GeoJSON count'])
        writer.writerow(['Drainage Features', counts['total_drainage'], 'features', 'Real GeoJSON count'])
        writer.writerow(
            [
                'Total Drainage Length',
                analysis['total_drainage_length_km']
                if analysis['valid_drainage_length_count'] > 0
                else 'Unavailable',
                'km' if analysis['valid_drainage_length_count'] > 0 else '',
                'WGS84 geodesic length',
            ]
        )
        writer.writerow(['Geotagged Photographs', counts['total_geotagged_photos'], 'images', 'Valid WGS84 GPS'])
        writer.writerow(['Watershed Boundary Features', counts['total_boundaries'], 'features', 'Admin boundaries excluded'])

        sr = analysis['spatial_results']
        if sr:
            writer.writerow(['Selected Watershed Boundary', sr['boundary_name'], '', 'Active analysis boundary'])
            writer.writerow(['Boundary Area', sr['area_sq_km'], 'km^2', 'WGS84 geodesic area'])
            writer.writerow(['Boundary Area (Hectares)', sr['area_ha'], 'ha', 'WGS84 geodesic area'])
            writer.writerow(['Boundary Perimeter', sr['perimeter_km'], 'km', 'WGS84 geodesic perimeter'])
            writer.writerow(['Photos Inside Watershed', sr['photos_inside_count'], 'images', 'Point-in-polygon'])
            writer.writerow(['Water Bodies Inside Watershed', sr['water_inside_count'], 'features', 'Spatial intersection'])
            writer.writerow(['Drainage Inside Watershed', sr['drainage_inside_count'], 'features', 'Spatial intersection'])
            writer.writerow(['Clipped Drainage Length Inside', sr['drainage_inside_length_km'], 'km', 'WGS84 geodesic'])
        else:
            writer.writerow(
                [
                    'Watershed Boundary Analysis',
                    'Unavailable',
                    '',
                    'Watershed boundary dataset is not available.',
                ]
            )

        for lrow in analysis.get('land_breakdown', []):
            if lrow['feature_count'] > 0:
                ext = (
                    f"Lon {lrow['bounds_wgs84'][0]}..{lrow['bounds_wgs84'][2]}, "
                    f"Lat {lrow['bounds_wgs84'][1]}..{lrow['bounds_wgs84'][3]}"
                    if lrow.get('bounds_wgs84')
                    else ''
                )
                scope = 'External / Large Region (Not Phagwara)' if (lrow.get('is_large_region') or not lrow.get('overlaps_study_area')) else 'Local / Regional'
                writer.writerow(
                    [
                        f"{lrow['label']} ({', '.join(lrow.get('dataset_names') or [])})",
                        lrow['area_sq_km'] if lrow['area_sq_km'] is not None else 'Unavailable',
                        'km^2' if lrow['area_sq_km'] is not None else '',
                        f"{lrow['feature_count']} features | {ext} | {scope}",
                    ]
                )

        filename = f'geowatershed_spatial_analysis_{timestamp}.csv'
    else:
        return None, None

    raw_bytes = buf.getvalue().encode('utf-8-sig')
    return io.BytesIO(raw_bytes), filename


def generate_geojson_bytes(user, export_type, dataset_id=None):
    """Build a valid WGS84 GeoJSON FeatureCollection export scoped strictly to `user`."""
    timestamp = timezone.localtime(timezone.now()).strftime('%Y%m%d_%H%M')
    crs_block = {
        'type': 'name',
        'properties': {'name': 'urn:ogc:def:crs:OGC:1.3:CRS84'},
    }

    if export_type == 'dataset' and dataset_id is not None:
        ds = get_object_or_404(GeospatialDataset, pk=dataset_id, user=user)
        loaded = load_user_parsed_datasets(user)
        features = []
        for cat_feats in loaded['features_by_category'].values():
            for f in cat_feats:
                if f.dataset_id == ds.pk:
                    props = dict(f.properties)
                    props['_dataset_name'] = f.dataset_name
                    props['_category'] = f.category_label
                    features.append(
                        {'type': 'Feature', 'geometry': f.geometry_dict, 'properties': props}
                    )
        fc = {
            'type': 'FeatureCollection',
            'crs': crs_block,
            'metadata': {
                'study_area': DEFAULT_STUDY_AREA,
                'dataset_name': ds.name,
                'category': ds.get_category_display(),
                'feature_count': len(features),
            },
            'features': features,
        }
        return io.BytesIO(json.dumps(fc, indent=2).encode('utf-8')), f'dataset_{ds.pk}_{timestamp}.geojson'

    if export_type == 'photos':
        features = []
        for img in UploadedImage.objects.filter(
            user=user, latitude__isnull=False, longitude__isnull=False
        ).order_by('-uploaded_at'):
            lat = float(img.latitude)
            lon = float(img.longitude)
            if -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
                features.append(
                    {
                        'type': 'Feature',
                        'geometry': {'type': 'Point', 'coordinates': [lon, lat]},
                        'properties': {
                            'id': img.pk,
                            'title': img.title,
                            'category': img.get_category_display(),
                            'location_source': img.location_source,
                            'uploaded_at': timezone.localtime(img.uploaded_at).isoformat(),
                        },
                    }
                )
        fc = {
            'type': 'FeatureCollection',
            'crs': crs_block,
            'metadata': {'study_area': DEFAULT_STUDY_AREA, 'feature_count': len(features)},
            'features': features,
        }
        return io.BytesIO(json.dumps(fc, indent=2).encode('utf-8')), f'geowatershed_photos_{timestamp}.geojson'

    loaded = load_user_parsed_datasets(user)
    by_cat = loaded['features_by_category']
    admin_ids = {
        rec['dataset'].pk for rec in loaded['dataset_records'] if rec['is_admin_reference']
    }

    category_map = {
        'all_datasets': list(by_cat.keys()),
        'watershed_boundaries': ['WATERSHED_BOUNDARIES'],
        'drainage': ['DRAINAGE_NETWORK'],
        'water_bodies': ['WATER_BODIES'],
    }
    if export_type not in category_map:
        return None, None

    features = []
    for cat_key in category_map[export_type]:
        for f in by_cat[cat_key]:
            if cat_key == 'WATERSHED_BOUNDARIES' and f.dataset_id in admin_ids:
                continue
            props = dict(f.properties)
            props['_dataset_name'] = f.dataset_name
            props['_category'] = f.category_label
            features.append(
                {'type': 'Feature', 'geometry': f.geometry_dict, 'properties': props}
            )

    metadata = {
        'study_area': DEFAULT_STUDY_AREA,
        'export_type': export_type,
        'feature_count': len(features),
    }
    if export_type == 'watershed_boundaries' and not features:
        metadata['note'] = 'Watershed boundary dataset is unavailable.'

    fc = {
        'type': 'FeatureCollection',
        'crs': crs_block,
        'metadata': metadata,
        'features': features,
    }
    return io.BytesIO(json.dumps(fc, indent=2).encode('utf-8')), f'geowatershed_{export_type}_{timestamp}.geojson'
