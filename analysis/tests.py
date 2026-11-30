import io
import json
import shutil
import tempfile
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image
from shapely.geometry import LineString, Polygon

from gis_maps.models import GeospatialDataset
from imagery.models import UploadedImage

from .models import AnalysisReport
from .spatial_service import geodesic_area_and_perimeter, geodesic_length_km

User = get_user_model()


def _make_png(name='photo.png'):
    img = Image.new('RGB', (80, 60), color=(20, 108, 148))
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    return SimpleUploadedFile(name, buf.getvalue(), content_type='image/png')


def _make_geojson(name, payload):
    return SimpleUploadedFile(
        name,
        json.dumps(payload).encode('utf-8'),
        content_type='application/geo+json',
    )


class WatershedAnalysisPhase6Tests(TestCase):
    """Comprehensive tests for Phase 6 watershed spatial analysis, UI, and security."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.temp_media_dir = tempfile.mkdtemp()
        cls.override = override_settings(MEDIA_ROOT=cls.temp_media_dir)
        cls.override.enable()

    @classmethod
    def tearDownClass(cls):
        cls.override.disable()
        shutil.rmtree(cls.temp_media_dir, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        self.user = User.objects.create_user(
            username='analyst',
            email='analyst@example.com',
            password='Watershed!2026',
        )
        self.other_user = User.objects.create_user(
            username='other_analyst',
            email='other@example.com',
            password='Watershed!2026',
        )
        self.analysis_url = reverse('analysis:watershed_analysis')
        self.login_url = reverse('accounts:login')

    def test_authentication_required_for_analysis_and_overlay_endpoints(self):
        self.assertRedirects(
            self.client.get(self.analysis_url),
            f'{self.login_url}?next={self.analysis_url}',
        )
        overlay_url = reverse('analysis:overlay_geojson', args=['WATER_BODIES'])
        self.assertRedirects(
            self.client.get(overlay_url),
            f'{self.login_url}?next={overlay_url}',
        )

    def test_geodesic_area_and_length_calculations(self):
        # Approx 0.1 deg x 0.1 deg polygon near Pune (~11.07 km x 10.52 km ≈ 116 km^2)
        poly = Polygon([(73.8, 18.5), (73.9, 18.5), (73.9, 18.6), (73.8, 18.6), (73.8, 18.5)])
        sq_km, ha, perim_km = geodesic_area_and_perimeter(poly)
        self.assertIsNotNone(sq_km)
        self.assertGreater(sq_km, 100.0)
        self.assertLess(sq_km, 130.0)
        self.assertAlmostEqual(ha, sq_km * 100.0, delta=5.0)
        self.assertGreater(perim_km, 40.0)

        line = LineString([(73.8, 18.5), (73.9, 18.5)])
        length_km = geodesic_length_km(line)
        self.assertIsNotNone(length_km)
        self.assertGreater(length_km, 10.0)
        self.assertLess(length_km, 12.0)

        from shapely.geometry import GeometryCollection

        gc = GeometryCollection([poly, line])
        gc_sq_km, gc_ha, gc_perim = geodesic_area_and_perimeter(gc)
        self.assertEqual(gc_sq_km, sq_km)
        self.assertEqual(gc_ha, ha)
        self.assertEqual(gc_perim, perim_km)

    def test_large_external_reference_polygons_report_actual_extent(self):
        # Multi-degree US Admin-1 polygon under OTHER alongside local Phagwara boundary
        phagwara_fc = {
            'type': 'FeatureCollection',
            'features': [
                {
                    'type': 'Feature',
                    'properties': {'name': 'Phagwara Sub-Watershed'},
                    'geometry': {
                        'type': 'Polygon',
                        'coordinates': [
                            [[75.70, 31.18], [75.82, 31.18], [75.82, 31.26], [75.70, 31.26], [75.70, 31.18]]
                        ],
                    },
                }
            ],
        }
        us_fc = {
            'type': 'FeatureCollection',
            'features': [
                {
                    'type': 'Feature',
                    'properties': {
                        'featurecla': 'Admin-1 scale rank',
                        'admin': 'United States of America',
                        'name': 'Montana',
                    },
                    'geometry': {
                        'type': 'Polygon',
                        'coordinates': [
                            [[-116.0, 44.0], [-104.0, 44.0], [-104.0, 49.0], [-116.0, 49.0], [-116.0, 44.0]]
                        ],
                    },
                }
            ],
        }
        GeospatialDataset.objects.create(
            user=self.user,
            name='Phagwara Boundary',
            category='WATERSHED_BOUNDARIES',
            file=_make_geojson('phagwara.geojson', phagwara_fc),
            feature_count=1,
            geometry_types='Polygon',
        )
        GeospatialDataset.objects.create(
            user=self.user,
            name='Natural Earth State Boundaries',
            category='OTHER',
            file=_make_geojson('us_states.geojson', us_fc),
            feature_count=1,
            geometry_types='Polygon',
        )

        self.client.login(username='analyst', password='Watershed!2026')
        resp = self.client.get(self.analysis_url)
        self.assertEqual(resp.status_code, 200)

        analysis = resp.context['analysis']
        self.assertEqual(analysis['summary_counts']['total_land_use'], 0)
        self.assertEqual(analysis['summary_counts']['total_general_other'], 1)
        other_row = next(r for r in analysis['land_breakdown'] if r['key'] == 'OTHER')
        self.assertTrue(other_row['is_large_region'])
        self.assertFalse(other_row['overlaps_study_area'])
        self.assertEqual(other_row['inside_watershed_count'], 0)
        self.assertEqual(other_row['bounds_wgs84'], [-116.0, 44.0, -104.0, 49.0])
        self.assertGreater(other_row['area_sq_km'], 400000.0)
        self.assertTrue(analysis['large_region_notices'])

        self.assertContains(resp, 'Large / External Region (Not Phagwara)')
        self.assertContains(resp, 'Geographic Extent Notice')
        self.assertContains(resp, '0 in basin')

        # CSV export also reflects external large-region scope accurately
        csv_resp = self.client.get(
            reverse('analysis:export_csv'), {'type': 'spatial_analysis'}
        )
        self.assertEqual(csv_resp.status_code, 200)
        csv_text = b''.join(csv_resp.streaming_content).decode('utf-8-sig')
        self.assertIn('External / Large Region (Not Phagwara)', csv_text)
        self.assertIn('Natural Earth State Boundaries', csv_text)

    def test_missing_boundary_message_and_admin_state_boundary_rejection(self):
        # Upload Natural Earth Admin-1 state boundaries even under OTHER and WATERSHED_BOUNDARIES
        admin_fc = {
            'type': 'FeatureCollection',
            'features': [
                {
                    'type': 'Feature',
                    'properties': {'featurecla': 'Admin-1 scale rank', 'name': 'Minnesota'},
                    'geometry': {
                        'type': 'Polygon',
                        'coordinates': [
                            [[-95.0, 45.0], [-94.0, 45.0], [-94.0, 46.0], [-95.0, 46.0], [-95.0, 45.0]]
                        ],
                    },
                }
            ],
        }
        GeospatialDataset.objects.create(
            user=self.user,
            name='Natural Earth State Boundaries',
            category='OTHER',
            file=_make_geojson('states.geojson', admin_fc),
            feature_count=1,
            geometry_types='Polygon',
        )
        GeospatialDataset.objects.create(
            user=self.user,
            name='Admin States Mistakenly Tagged',
            category='WATERSHED_BOUNDARIES',
            file=_make_geojson('admin_states.geojson', admin_fc),
            feature_count=1,
            geometry_types='Polygon',
        )

        self.client.login(username='analyst', password='Watershed!2026')
        resp = self.client.get(self.analysis_url)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(
            resp,
            'Watershed boundary dataset is not available. Upload a valid watershed boundary dataset to perform this analysis.',
        )
        self.assertContains(
            resp,
            'Detailed land-use datasets (Agricultural Land, Vegetation, Barren Land) are unavailable',
        )
        self.assertEqual(resp.context['analysis']['summary_counts']['total_boundaries'], 0)
        self.assertEqual(resp.context['analysis']['summary_counts']['total_land_use'], 0)
        self.assertEqual(resp.context['analysis']['summary_counts']['total_general_other'], 1)

    def test_full_spatial_analysis_water_drainage_land_use_and_point_in_polygon(self):
        # 1. Valid Watershed Boundary polygon: [73.80..73.90, 18.50..18.60]
        boundary_fc = {
            'type': 'FeatureCollection',
            'features': [
                {
                    'type': 'Feature',
                    'properties': {'name': 'Upper Mula Basin', 'basin_code': 'UMB-01'},
                    'geometry': {
                        'type': 'Polygon',
                        'coordinates': [
                            [[73.80, 18.50], [73.90, 18.50], [73.90, 18.60], [73.80, 18.60], [73.80, 18.50]]
                        ],
                    },
                }
            ],
        }
        GeospatialDataset.objects.create(
            user=self.user,
            name='Mula Sub-Watershed',
            category='WATERSHED_BOUNDARIES',
            file=_make_geojson('watershed.geojson', boundary_fc),
            feature_count=1,
            geometry_types='Polygon',
        )

        # 2. Lakes dataset (1 inside, 1 outside, different featurecla)
        lakes_fc = {
            'type': 'FeatureCollection',
            'features': [
                {
                    'type': 'Feature',
                    'properties': {'name': 'Inside Reservoir', 'featurecla': 'Reservoir', 'admin': 'IN'},
                    'geometry': {
                        'type': 'Polygon',
                        'coordinates': [
                            [[73.82, 18.52], [73.84, 18.52], [73.84, 18.54], [73.82, 18.54], [73.82, 18.52]]
                        ],
                    },
                },
                {
                    'type': 'Feature',
                    'properties': {'name': 'Distant Lake', 'featurecla': 'Lake', 'admin': 'US'},
                    'geometry': {
                        'type': 'Polygon',
                        'coordinates': [
                            [[-95.0, 45.0], [-94.9, 45.0], [-94.9, 45.1], [-95.0, 45.1], [-95.0, 45.0]]
                        ],
                    },
                },
            ],
        }
        GeospatialDataset.objects.create(
            user=self.user,
            name='Lakes',
            category='WATER_BODIES',
            file=_make_geojson('lakes.geojson', lakes_fc),
            feature_count=2,
            geometry_types='Polygon',
        )

        # 3. Drainage network crossing inside & extending outside
        rivers_fc = {
            'type': 'FeatureCollection',
            'features': [
                {
                    'type': 'Feature',
                    'properties': {'name': 'Mula Tributary'},
                    'geometry': {
                        'type': 'LineString',
                        'coordinates': [[73.75, 18.55], [73.85, 18.55], [73.95, 18.55]],
                    },
                }
            ],
        }
        GeospatialDataset.objects.create(
            user=self.user,
            name='Rivers',
            category='DRAINAGE_NETWORK',
            file=_make_geojson('rivers.geojson', rivers_fc),
            feature_count=1,
            geometry_types='LineString',
        )

        # 4. Vegetation polygon inside watershed
        veg_fc = {
            'type': 'FeatureCollection',
            'features': [
                {
                    'type': 'Feature',
                    'properties': {'name': 'Riparian Forest'},
                    'geometry': {
                        'type': 'Polygon',
                        'coordinates': [
                            [[73.85, 18.52], [73.87, 18.52], [73.87, 18.54], [73.85, 18.54], [73.85, 18.52]]
                        ],
                    },
                }
            ],
        }
        GeospatialDataset.objects.create(
            user=self.user,
            name='Vegetation Cover',
            category='VEGETATION',
            file=_make_geojson('veg.geojson', veg_fc),
            feature_count=1,
            geometry_types='Polygon',
        )

        # 5. Geotagged photos: 1 inside, 1 outside
        UploadedImage.objects.create(
            user=self.user,
            title='Photo Inside Basin',
            category='WATER_BODIES',
            image=_make_png('in.png'),
            latitude=Decimal('18.550000'),
            longitude=Decimal('73.850000'),
            location_source='EXIF',
        )
        UploadedImage.objects.create(
            user=self.user,
            title='Photo Outside Basin',
            category='OTHER',
            image=_make_png('out.png'),
            latitude=Decimal('27.160793'),
            longitude=Decimal('94.425113'),
            location_source='MANUAL',
        )

        # 6. Private dataset belonging to another user (must never be included)
        GeospatialDataset.objects.create(
            user=self.other_user,
            name='Private Other Lake',
            category='WATER_BODIES',
            file=_make_geojson('other_lake.geojson', lakes_fc),
            feature_count=2,
            geometry_types='Polygon',
        )

        self.client.login(username='analyst', password='Watershed!2026')
        resp = self.client.get(self.analysis_url)
        self.assertEqual(resp.status_code, 200)
        self.assertTemplateUsed(resp, 'analysis/watershed_analysis.html')

        analysis = resp.context['analysis']
        counts = analysis['summary_counts']
        self.assertEqual(counts['total_datasets'], 4)
        self.assertEqual(counts['total_water_bodies'], 2)
        self.assertEqual(counts['total_drainage'], 1)
        self.assertEqual(counts['total_geotagged_photos'], 2)
        self.assertEqual(counts['total_boundaries'], 1)
        self.assertEqual(counts['total_land_use'], 1)

        spatial = analysis['spatial_results']
        self.assertIsNotNone(spatial)
        self.assertEqual(spatial['boundary_name'], 'Upper Mula Basin')
        self.assertGreater(spatial['area_sq_km'], 100.0)
        self.assertEqual(spatial['photos_inside_count'], 1)
        self.assertEqual(spatial['photos_outside_count'], 1)
        self.assertEqual(spatial['photos_inside'][0]['title'], 'Photo Inside Basin')
        self.assertEqual(spatial['water_inside_count'], 1)
        self.assertEqual(spatial['water_inside'][0]['name'], 'Inside Reservoir')
        self.assertEqual(spatial['drainage_inside_count'], 1)
        # Clipped river crosses 0.10 deg longitude inside basin (~10.5 km), vs ~21 km total
        self.assertGreater(spatial['drainage_inside_length_km'], 9.0)
        self.assertLess(spatial['drainage_inside_length_km'], 12.0)
        self.assertGreater(analysis['total_drainage_length_km'], 19.0)

        # Verify base map buttons & map assets
        for marker in [
            'data-analysis-base="standard"',
            'data-analysis-base="satellite"',
            'data-analysis-base="topographic"',
            'watershed_analysis.js',
            'UMB-01',
        ]:
            self.assertContains(resp, marker)
        self.assertNotContains(resp, 'Private Other Lake')

        # Verify water_class filter works on both view and overlay endpoint
        filtered_resp = self.client.get(self.analysis_url, {'water_class': 'Reservoir'})
        self.assertEqual(filtered_resp.context['analysis']['water_total_filtered'], 1)

        overlay_resp = self.client.get(
            reverse('analysis:overlay_geojson', args=['WATER_BODIES']),
            {'water_class': 'Reservoir'},
        )
        self.assertEqual(overlay_resp.status_code, 200)
        self.assertEqual(len(overlay_resp.json()['features']), 1)

    def test_corrupted_dataset_file_handled_gracefully(self):
        bad_file = SimpleUploadedFile('broken.geojson', b'{corrupt', content_type='application/json')
        GeospatialDataset.objects.create(
            user=self.user,
            name='Corrupted File',
            category='DRAINAGE_NETWORK',
            file=bad_file,
            feature_count=0,
        )

        self.client.login(username='analyst', password='Watershed!2026')
        resp = self.client.get(self.analysis_url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context['analysis']['summary_counts']['total_drainage'], 0)
        self.assertTrue(resp.context['analysis']['dataset_records'][0]['load_error'])


class ReportsAndExportPhase7Tests(TestCase):
    """Comprehensive tests for Phase 7 PDF, CSV, GeoJSON exports, printable map, and security."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.temp_media_dir = tempfile.mkdtemp()
        cls.override = override_settings(MEDIA_ROOT=cls.temp_media_dir)
        cls.override.enable()

    @classmethod
    def tearDownClass(cls):
        cls.override.disable()
        shutil.rmtree(cls.temp_media_dir, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        self.user = User.objects.create_user(
            username='report_user',
            email='report@example.com',
            password='Watershed!2026',
        )
        self.other_user = User.objects.create_user(
            username='other_report_user',
            email='otherrep@example.com',
            password='Watershed!2026',
        )
        self.reports_url = reverse('analysis:reports')
        self.pdf_url = reverse('analysis:export_pdf')
        self.csv_url = reverse('analysis:export_csv')
        self.geojson_url = reverse('analysis:export_geojson')
        self.print_map_url = reverse('analysis:print_map')
        self.login_url = reverse('accounts:login')

    def test_authentication_required_for_all_report_and_export_endpoints(self):
        for url in [
            self.reports_url,
            self.pdf_url,
            self.csv_url,
            self.geojson_url,
            self.print_map_url,
        ]:
            self.assertRedirects(
                self.client.get(url),
                f'{self.login_url}?next={url}',
            )

    def test_empty_dataset_and_missing_boundary_reports_and_exports(self):
        self.client.login(username='report_user', password='Watershed!2026')

        reports_resp = self.client.get(self.reports_url)
        self.assertEqual(reports_resp.status_code, 200)
        self.assertContains(reports_resp, 'Phagwara, Kapurthala, Punjab, India')
        self.assertContains(reports_resp, 'Watershed boundary dataset is unavailable.')

        # PDF generation succeeds even with 0 datasets & missing boundary
        pdf_resp = self.client.get(self.pdf_url)
        self.assertEqual(pdf_resp.status_code, 200)
        self.assertEqual(pdf_resp['Content-Type'], 'application/pdf')
        pdf_bytes = b''.join(pdf_resp.streaming_content)
        self.assertTrue(pdf_bytes.startswith(b'%PDF-'))
        self.assertEqual(AnalysisReport.objects.filter(user=self.user).count(), 1)

        # Dashboard reflects newly created AnalysisReport count
        dash_resp = self.client.get(reverse('core:dashboard'))
        cards = {c['title']: c['count'] for c in dash_resp.context['summary_cards']}
        self.assertEqual(cards['Total Analysis Reports'], 1)

        # GeoJSON export with empty datasets returns valid empty FeatureCollection
        gj_resp = self.client.get(self.geojson_url, {'type': 'watershed_boundaries'})
        self.assertEqual(gj_resp.status_code, 200)
        gj_data = json.loads(b''.join(gj_resp.streaming_content).decode('utf-8'))
        self.assertEqual(gj_data['type'], 'FeatureCollection')
        self.assertEqual(gj_data['features'], [])
        self.assertIn('unavailable', gj_data['metadata']['note'].lower())

        # Printable map renders cleanly with empty datasets
        print_resp = self.client.get(self.print_map_url)
        self.assertEqual(print_resp.status_code, 200)
        self.assertContains(print_resp, 'Watershed Geospatial Analysis Map Report')
        self.assertContains(print_resp, 'Phagwara, Kapurthala, Punjab, India')
        self.assertContains(print_resp, 'WGS 84 (EPSG:4326)')
        self.assertContains(print_resp, 'ws-north-arrow')
        self.assertContains(print_resp, 'data-print-base="standard"')
        self.assertContains(print_resp, 'data-print-base="satellite"')
        self.assertContains(print_resp, 'data-print-base="topographic"')

    def test_full_pdf_csv_geojson_exports_and_ownership_isolation(self):
        boundary_fc = {
            'type': 'FeatureCollection',
            'features': [
                {
                    'type': 'Feature',
                    'properties': {'name': 'Phagwara Sub-Basin'},
                    'geometry': {
                        'type': 'Polygon',
                        'coordinates': [
                            [[75.70, 31.18], [75.82, 31.18], [75.82, 31.26], [75.70, 31.26], [75.70, 31.18]]
                        ],
                    },
                }
            ],
        }
        lakes_fc = {
            'type': 'FeatureCollection',
            'features': [
                {
                    'type': 'Feature',
                    'properties': {'name': 'Kanjli Wetland', 'featurecla': 'Lake', 'admin': 'Punjab'},
                    'geometry': {
                        'type': 'Polygon',
                        'coordinates': [
                            [[75.74, 31.20], [75.76, 31.20], [75.76, 31.22], [75.74, 31.22], [75.74, 31.20]]
                        ],
                    },
                }
            ],
        }
        rivers_fc = {
            'type': 'FeatureCollection',
            'features': [
                {
                    'type': 'Feature',
                    'properties': {'name': 'Kali Bein Tributary'},
                    'geometry': {
                        'type': 'LineString',
                        'coordinates': [[75.71, 31.21], [75.80, 31.21]],
                    },
                }
            ],
        }
        my_boundary = GeospatialDataset.objects.create(
            user=self.user,
            name='Phagwara Boundary',
            category='WATERSHED_BOUNDARIES',
            file=_make_geojson('b.geojson', boundary_fc),
            feature_count=1,
            geometry_types='Polygon',
        )
        GeospatialDataset.objects.create(
            user=self.user,
            name='Punjab Lakes',
            category='WATER_BODIES',
            file=_make_geojson('w.geojson', lakes_fc),
            feature_count=1,
            geometry_types='Polygon',
        )
        GeospatialDataset.objects.create(
            user=self.user,
            name='Bein Drainage',
            category='DRAINAGE_NETWORK',
            file=_make_geojson('r.geojson', rivers_fc),
            feature_count=1,
            geometry_types='LineString',
        )
        UploadedImage.objects.create(
            user=self.user,
            title='Phagwara Check Dam',
            category='WATER_BODIES',
            image=_make_png('p.png'),
            latitude=Decimal('31.224000'),
            longitude=Decimal('75.770800'),
            location_source='EXIF',
        )

        other_ds = GeospatialDataset.objects.create(
            user=self.other_user,
            name='Secret Other User Dataset',
            category='WATER_BODIES',
            file=_make_geojson('secret.geojson', lakes_fc),
            feature_count=1,
            geometry_types='Polygon',
        )
        other_report = AnalysisReport.objects.create(
            user=self.other_user,
            title='Other User Report',
        )

        self.client.login(username='report_user', password='Watershed!2026')

        # 1. CSV Exports
        for csv_type, expected_text in [
            ('datasets', 'Phagwara Boundary'),
            ('water_bodies', 'Kanjli Wetland'),
            ('drainage', 'Kali Bein Tributary'),
            ('photos', 'Phagwara Check Dam'),
            ('spatial_analysis', 'Phagwara Sub-Basin'),
        ]:
            resp = self.client.get(self.csv_url, {'type': csv_type})
            self.assertEqual(resp.status_code, 200)
            self.assertIn('text/csv', resp['Content-Type'])
            body = b''.join(resp.streaming_content).decode('utf-8-sig')
            self.assertIn(expected_text, body)
            self.assertNotIn('Secret Other User Dataset', body)

        self.assertEqual(self.client.get(self.csv_url, {'type': 'invalid_type'}).status_code, 400)

        # 2. GeoJSON Exports
        for gj_type, expected_count in [
            ('all_datasets', 3),
            ('watershed_boundaries', 1),
            ('water_bodies', 1),
            ('drainage', 1),
            ('photos', 1),
        ]:
            resp = self.client.get(self.geojson_url, {'type': gj_type})
            self.assertEqual(resp.status_code, 200)
            payload = json.loads(b''.join(resp.streaming_content).decode('utf-8'))
            self.assertEqual(payload['type'], 'FeatureCollection')
            self.assertEqual(len(payload['features']), expected_count)

        # Single dataset export allowed for owner, 404 for another user
        own_ds_resp = self.client.get(
            self.geojson_url, {'type': 'dataset', 'dataset_id': my_boundary.pk}
        )
        self.assertEqual(own_ds_resp.status_code, 200)
        self.assertEqual(
            self.client.get(
                self.geojson_url, {'type': 'dataset', 'dataset_id': other_ds.pk}
            ).status_code,
            404,
        )

        # 3. PDF Generation & Report deletion ownership check
        pdf_resp = self.client.get(self.pdf_url)
        self.assertEqual(pdf_resp.status_code, 200)
        self.assertTrue(b''.join(pdf_resp.streaming_content).startswith(b'%PDF-'))

        my_report = AnalysisReport.objects.filter(user=self.user).first()
        self.assertEqual(my_report.selected_boundary_name, 'Phagwara Sub-Basin')

        self.assertEqual(
            self.client.post(reverse('analysis:delete_report', args=[other_report.pk])).status_code,
            404,
        )
        self.assertRedirects(
            self.client.post(reverse('analysis:delete_report', args=[my_report.pk])),
            self.reports_url,
        )
        self.assertFalse(AnalysisReport.objects.filter(pk=my_report.pk).exists())
