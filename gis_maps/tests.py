import io
import json
import os
import shutil
import tempfile
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from imagery.models import UploadedImage

from .models import GeospatialDataset

User = get_user_model()


def _make_png_file(name='sample.png'):
    img = Image.new('RGB', (100, 80), color=(20, 108, 148))
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    return SimpleUploadedFile(name, buf.getvalue(), content_type='image/png')


class InteractiveMapPhase4Tests(TestCase):
    """Comprehensive tests for Phase 4 interactive Leaflet/OpenStreetMap map integration."""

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
            username='map_user',
            email='map@example.com',
            password='Watershed!2026',
        )
        self.other_user = User.objects.create_user(
            username='other_map_user',
            email='othermap@example.com',
            password='Watershed!2026',
        )
        self.map_url = reverse('gis_maps:interactive_map')
        self.markers_url = reverse('gis_maps:markers_json')
        self.login_url = reverse('accounts:login')
        self.dashboard_url = reverse('core:dashboard')

    def test_unauthenticated_map_and_markers_redirect_to_login(self):
        self.assertRedirects(
            self.client.get(self.map_url),
            f'{self.login_url}?next={self.map_url}',
        )
        self.assertRedirects(
            self.client.get(self.markers_url),
            f'{self.login_url}?next={self.markers_url}',
        )

    def test_empty_map_state_for_user_without_geocoded_images(self):
        UploadedImage.objects.create(
            user=self.user,
            title='Unmapped Site',
            category='BARREN_LAND',
            image=_make_png_file('unmapped.png'),
            location_source='NONE',
        )

        self.client.login(username='map_user', password='Watershed!2026')
        resp = self.client.get(self.map_url)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'No Geocoded Images Available to Plot')
        self.assertEqual(resp.context['total_uploaded'], 1)
        self.assertEqual(resp.context['total_valid_coords'], 0)
        self.assertEqual(resp.context['total_mapped'], 0)
        self.assertEqual(resp.context['visible_count'], 0)

    def test_valid_markers_excluded_invalid_and_missing_coords_and_user_isolation(self):
        # 1. Valid Water Body image (EXIF)
        water_img = UploadedImage.objects.create(
            user=self.user,
            title='Upper Pond',
            category='WATER_BODIES',
            image=_make_png_file('water.png'),
            latitude=Decimal('18.520430'),
            longitude=Decimal('73.856744'),
            location_source='EXIF',
        )
        # 2. Valid Vegetation image (MANUAL)
        veg_img = UploadedImage.objects.create(
            user=self.user,
            title='Riparian Buffer',
            category='VEGETATION',
            image=_make_png_file('veg.png'),
            latitude=Decimal('18.600000'),
            longitude=Decimal('73.900000'),
            location_source='MANUAL',
        )
        # 3. Image without coordinates -> excluded from markers
        UploadedImage.objects.create(
            user=self.user,
            title='No GPS Field',
            category='OTHER',
            image=_make_png_file('nogps.png'),
            location_source='NONE',
        )
        # 4. Image with out-of-range coordinates (bypassing full_clean) -> excluded
        UploadedImage.objects.create(
            user=self.user,
            title='Invalid Lat Site',
            category='SOIL_EROSION',
            image=_make_png_file('badlat.png'),
            latitude=Decimal('95.123456'),
            longitude=Decimal('73.800000'),
            location_source='MANUAL',
        )
        # 5. Image whose file is missing from disk -> excluded from markers
        missing_file_img = UploadedImage.objects.create(
            user=self.user,
            title='Deleted Disk File',
            category='BARREN_LAND',
            image=_make_png_file('deleted.png'),
            latitude=Decimal('18.700000'),
            longitude=Decimal('73.950000'),
            location_source='MANUAL',
        )
        os.remove(missing_file_img.image.path)

        # 6. Private image owned by another user -> must never appear
        UploadedImage.objects.create(
            user=self.other_user,
            title='Other User Secret Reservoir',
            category='WATER_BODIES',
            image=_make_png_file('secret.png'),
            latitude=Decimal('19.076090'),
            longitude=Decimal('72.877426'),
            location_source='EXIF',
        )

        self.client.login(username='map_user', password='Watershed!2026')
        resp = self.client.get(self.map_url)
        self.assertEqual(resp.status_code, 200)
        self.assertTemplateUsed(resp, 'gis_maps/interactive_map.html')
        self.assertContains(resp, 'OpenStreetMap')
        self.assertContains(resp, 'interactive_map.js')
        self.assertContains(resp, 'leaflet.js')

        self.assertEqual(resp.context['total_uploaded'], 5)
        self.assertEqual(resp.context['total_valid_coords'], 3)
        self.assertEqual(resp.context['total_mapped'], 2)
        self.assertEqual(resp.context['visible_count'], 2)

        markers = resp.context['markers_data']
        marker_titles = {m['title'] for m in markers}
        self.assertEqual(marker_titles, {'Upper Pond', 'Riparian Buffer'})

        water_marker = next(m for m in markers if m['id'] == water_img.pk)
        self.assertAlmostEqual(water_marker['latitude'], 18.520430, places=6)
        self.assertAlmostEqual(water_marker['longitude'], 73.856744, places=6)
        self.assertEqual(water_marker['location_source'], 'EXIF')
        self.assertEqual(water_marker['detail_url'], reverse('imagery:detail', args=[water_img.pk]))
        self.assertEqual(water_marker['image_url'], water_img.image.url)

        veg_marker = next(m for m in markers if m['id'] == veg_img.pk)
        self.assertEqual(veg_marker['location_source'], 'MANUAL')

        self.assertNotContains(resp, 'Other User Secret Reservoir')
        self.assertNotContains(resp, 'Invalid Lat Site')
        self.assertNotContains(resp, 'Deleted Disk File')

    def test_category_filtering_on_markers_json_and_map_view(self):
        UploadedImage.objects.create(
            user=self.user,
            title='Pond One',
            category='WATER_BODIES',
            image=_make_png_file('p1.png'),
            latitude=Decimal('18.510000'),
            longitude=Decimal('73.850000'),
            location_source='EXIF',
        )
        UploadedImage.objects.create(
            user=self.user,
            title='Crop Plot',
            category='AGRICULTURAL_LAND',
            image=_make_png_file('c1.png'),
            latitude=Decimal('18.520000'),
            longitude=Decimal('73.860000'),
            location_source='MANUAL',
        )

        self.client.login(username='map_user', password='Watershed!2026')

        json_all = self.client.get(self.markers_url)
        self.assertEqual(json_all.status_code, 200)
        payload_all = json.loads(json_all.content)
        self.assertEqual(payload_all['visible_count'], 2)

        json_water = self.client.get(self.markers_url, {'category': 'WATER_BODIES'})
        payload_water = json.loads(json_water.content)
        self.assertEqual(payload_water['visible_count'], 1)
        self.assertEqual(payload_water['markers'][0]['title'], 'Pond One')

        map_filtered = self.client.get(self.map_url, {'category': 'AGRICULTURAL_LAND'})
        self.assertEqual(map_filtered.status_code, 200)
        self.assertEqual(map_filtered.context['visible_count'], 1)
        self.assertEqual(map_filtered.context['selected_category'], 'AGRICULTURAL_LAND')

    def test_dashboard_and_detail_navigation_links_to_interactive_map(self):
        img = UploadedImage.objects.create(
            user=self.user,
            title='Mapped Check Dam',
            category='WATER_BODIES',
            image=_make_png_file('dam.png'),
            latitude=Decimal('18.550000'),
            longitude=Decimal('73.880000'),
            location_source='EXIF',
        )

        self.client.login(username='map_user', password='Watershed!2026')

        dash_resp = self.client.get(self.dashboard_url)
        self.assertEqual(dash_resp.status_code, 200)
        self.assertContains(dash_resp, self.map_url)
        self.assertContains(dash_resp, 'dashboardMiniMap')

        detail_resp = self.client.get(reverse('imagery:detail', args=[img.pk]))
        self.assertEqual(detail_resp.status_code, 200)
        self.assertContains(detail_resp, f'{self.map_url}?focus={img.pk}')
        self.assertContains(detail_resp, 'detailMiniMap')


class GeospatialVisualizationPhase5Tests(TestCase):
    """Comprehensive tests for Phase 5 GeoJSON management, overlays, charts, and security."""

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
            username='viz_user',
            email='viz@example.com',
            password='Watershed!2026',
        )
        self.other_user = User.objects.create_user(
            username='other_viz_user',
            email='otherviz@example.com',
            password='Watershed!2026',
        )
        self.viz_url = reverse('gis_maps:visualization')
        self.login_url = reverse('accounts:login')
        self.dashboard_url = reverse('core:dashboard')

    def _make_geojson_file(self, filename, payload):
        raw = json.dumps(payload).encode('utf-8')
        return SimpleUploadedFile(filename, raw, content_type='application/geo+json')

    def test_authentication_required_for_visualization_and_dataset_endpoints(self):
        self.assertRedirects(
            self.client.get(self.viz_url),
            f'{self.login_url}?next={self.viz_url}',
        )
        geojson_url = reverse('gis_maps:dataset_geojson', args=[1])
        self.assertRedirects(
            self.client.get(geojson_url),
            f'{self.login_url}?next={geojson_url}',
        )
        delete_url = reverse('gis_maps:dataset_delete', args=[1])
        self.assertRedirects(
            self.client.post(delete_url),
            f'{self.login_url}?next={delete_url}',
        )

    def test_empty_datasets_state_and_no_fabricated_stats(self):
        self.client.login(username='viz_user', password='Watershed!2026')
        resp = self.client.get(self.viz_url)
        self.assertEqual(resp.status_code, 200)
        self.assertTemplateUsed(resp, 'gis_maps/visualization.html')
        self.assertContains(resp, 'No Geospatial Datasets Uploaded Yet')
        self.assertContains(resp, 'Area statistics are unavailable')
        self.assertEqual(resp.context['total_datasets'], 0)
        self.assertEqual(resp.context['total_features'], 0)

    def test_valid_geojson_upload_overlay_rendering_and_real_statistics(self):
        self.client.login(username='viz_user', password='Watershed!2026')

        water_fc = {
            'type': 'FeatureCollection',
            'features': [
                {
                    'type': 'Feature',
                    'properties': {'name': 'North Pond', 'type': 'Check Dam'},
                    'geometry': {
                        'type': 'Polygon',
                        'coordinates': [
                            [
                                [73.850, 18.520],
                                [73.855, 18.520],
                                [73.855, 18.525],
                                [73.850, 18.525],
                                [73.850, 18.520],
                            ]
                        ],
                    },
                },
                {
                    'type': 'Feature',
                    'properties': None,  # missing properties must be handled gracefully
                    'geometry': {
                        'type': 'Point',
                        'coordinates': [73.860, 18.530],
                    },
                },
            ],
        }
        upload_resp = self.client.post(
            self.viz_url,
            {
                'name': 'Watershed Water Bodies',
                'category': 'WATER_BODIES',
                'description': 'Monsoon surface water inventory.',
                'file': self._make_geojson_file('water_bodies.geojson', water_fc),
            },
        )
        self.assertRedirects(upload_resp, self.viz_url)

        ds = GeospatialDataset.objects.get(user=self.user, name='Watershed Water Bodies')
        self.assertEqual(ds.feature_count, 2)
        self.assertEqual(ds.geometry_types, 'Point, Polygon')

        # Upload a drainage LineString dataset
        drainage_fc = {
            'type': 'FeatureCollection',
            'features': [
                {
                    'type': 'Feature',
                    'properties': {'stream_order': 2},
                    'geometry': {
                        'type': 'LineString',
                        'coordinates': [[73.845, 18.515], [73.852, 18.522], [73.860, 18.530]],
                    },
                }
            ],
        }
        self.client.post(
            self.viz_url,
            {
                'name': 'Main Stream Network',
                'category': 'DRAINAGE_NETWORK',
                'file': self._make_geojson_file('streams.json', drainage_fc),
            },
        )

        # Also create an UploadedImage to ensure image markers stay separate
        UploadedImage.objects.create(
            user=self.user,
            title='Field Photo Separate',
            category='WATER_BODIES',
            image=_make_png_file('separate.png'),
            latitude=Decimal('18.521000'),
            longitude=Decimal('73.851000'),
            location_source='EXIF',
        )

        viz_resp = self.client.get(self.viz_url)
        self.assertEqual(viz_resp.status_code, 200)
        self.assertEqual(viz_resp.context['total_datasets'], 2)
        self.assertEqual(viz_resp.context['total_features'], 3)
        self.assertEqual(viz_resp.context['counts_by_category']['WATER_BODIES'], 2)
        self.assertEqual(viz_resp.context['counts_by_category']['DRAINAGE_NETWORK'], 1)
        self.assertEqual(viz_resp.context['counts_by_category']['AGRICULTURAL_LAND'], 0)
        self.assertEqual(viz_resp.context['total_land_use_features'], 2)

        # Verify base maps & overlay toggle controls exist in UI
        for expected in [
            'data-viz-base="standard"',
            'data-viz-base="satellite"',
            'data-viz-base="topographic"',
            'data-overlay-toggle="WATER_BODIES"',
            'data-overlay-toggle="AGRICULTURAL_LAND"',
            'data-overlay-toggle="VEGETATION"',
            'data-overlay-toggle="BARREN_LAND"',
            'data-overlay-toggle="WATERSHED_BOUNDARIES"',
            'data-overlay-toggle="DRAINAGE_NETWORK"',
            'toggleReferenceImages',
            'North Pond',
            'Watershed Water Bodies',
            'geospatial_viz.js',
        ]:
            self.assertContains(viz_resp, expected)

        # Verify image markers remain separate from GeoJSON overlay collections
        water_overlay_features = viz_resp.context['overlay_collections']['WATER_BODIES']['features']
        self.assertEqual(len(water_overlay_features), 2)
        self.assertEqual(len(viz_resp.context['reference_image_markers']), 1)

        # Verify Dashboard integration shows real dataset & feature counts
        dash_resp = self.client.get(self.dashboard_url)
        self.assertEqual(dash_resp.status_code, 200)
        cards = {c['title']: c['count'] for c in dash_resp.context['summary_cards']}
        self.assertEqual(cards['Total Geospatial Datasets'], 2)
        self.assertContains(dash_resp, 'Geospatial Visualization Summary')
        self.assertContains(dash_resp, self.viz_url)

    def test_reject_invalid_geojson_files(self):
        self.client.login(username='viz_user', password='Watershed!2026')

        invalid_cases = [
            ('bad.txt', b'not geojson', 'Only .geojson or .json files are supported.'),
            ('broken.geojson', b'{invalid json', 'not valid UTF-8 JSON/GeoJSON'),
            (
                'empty.geojson',
                json.dumps({'type': 'FeatureCollection', 'features': []}).encode('utf-8'),
                'contains 0 features',
            ),
            (
                'bad_coords.geojson',
                json.dumps(
                    {
                        'type': 'FeatureCollection',
                        'features': [
                            {
                                'type': 'Feature',
                                'properties': {},
                                'geometry': {'type': 'Point', 'coordinates': [250.0, 18.5]},
                            }
                        ],
                    }
                ).encode('utf-8'),
                'WGS84 longitude (-180 to 180) and latitude (-90 to 90)',
            ),
            (
                'projected_crs.geojson',
                json.dumps(
                    {
                        'type': 'FeatureCollection',
                        'crs': {'type': 'name', 'properties': {'name': 'EPSG:32643'}},
                        'features': [
                            {
                                'type': 'Feature',
                                'properties': {},
                                'geometry': {'type': 'Point', 'coordinates': [73.8, 18.5]},
                            }
                        ],
                    }
                ).encode('utf-8'),
                'Unsupported CRS declared',
            ),
            (
                'bad_geom.geojson',
                json.dumps(
                    {
                        'type': 'FeatureCollection',
                        'features': [
                            {
                                'type': 'Feature',
                                'properties': {},
                                'geometry': {'type': 'Triangle', 'coordinates': []},
                            }
                        ],
                    }
                ).encode('utf-8'),
                'Unsupported or missing GeoJSON geometry type',
            ),
        ]

        for fname, raw_bytes, expected_err in invalid_cases:
            resp = self.client.post(
                self.viz_url,
                {
                    'name': f'Invalid {fname}',
                    'category': 'OTHER',
                    'file': SimpleUploadedFile(fname, raw_bytes, content_type='application/json'),
                },
            )
            self.assertEqual(resp.status_code, 200)
            self.assertContains(resp, expected_err)

        self.assertEqual(GeospatialDataset.objects.count(), 0)

    def test_ownership_isolation_geojson_endpoint_and_dataset_deletion(self):
        private_fc = {
            'type': 'FeatureCollection',
            'features': [
                {
                    'type': 'Feature',
                    'properties': {'name': 'Private Boundary'},
                    'geometry': {'type': 'Point', 'coordinates': [73.85, 18.52]},
                }
            ],
        }
        other_ds = GeospatialDataset.objects.create(
            user=self.other_user,
            name='Other User Boundary',
            category='WATERSHED_BOUNDARIES',
            file=self._make_geojson_file('other.geojson', private_fc),
            feature_count=1,
            geometry_types='Point',
        )
        my_ds = GeospatialDataset.objects.create(
            user=self.user,
            name='My Vegetation Layer',
            category='VEGETATION',
            file=self._make_geojson_file('mine.geojson', private_fc),
            feature_count=1,
            geometry_types='Point',
        )

        self.client.login(username='viz_user', password='Watershed!2026')

        viz_resp = self.client.get(self.viz_url)
        self.assertContains(viz_resp, 'My Vegetation Layer')
        self.assertNotContains(viz_resp, 'Other User Boundary')

        # Cannot fetch or delete another user's dataset
        self.assertEqual(
            self.client.get(reverse('gis_maps:dataset_geojson', args=[other_ds.pk])).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(reverse('gis_maps:dataset_delete', args=[other_ds.pk])).status_code,
            404,
        )
        self.assertTrue(GeospatialDataset.objects.filter(pk=other_ds.pk).exists())

        # Owner can fetch raw GeoJSON and delete own dataset
        own_json_resp = self.client.get(reverse('gis_maps:dataset_geojson', args=[my_ds.pk]))
        self.assertEqual(own_json_resp.status_code, 200)
        self.assertEqual(len(own_json_resp.json()['features']), 1)

        stored_path = my_ds.file.path
        del_resp = self.client.post(reverse('gis_maps:dataset_delete', args=[my_ds.pk]))
        self.assertRedirects(del_resp, self.viz_url)
        self.assertFalse(GeospatialDataset.objects.filter(pk=my_ds.pk).exists())
        self.assertFalse(os.path.exists(stored_path))

    def test_upload_limit_50mb_ui_and_independent_backend_validation(self):
        from django.conf import settings
        from django.core.exceptions import ValidationError
        from django.test import override_settings

        from .forms import GeospatialDatasetUploadForm
        from .geojson_utils import (
            MAX_GEOJSON_SIZE_BYTES,
            get_max_geojson_size_bytes,
            validate_and_parse_geojson,
        )

        expected_50mb = 50 * 1024 * 1024
        self.assertEqual(MAX_GEOJSON_SIZE_BYTES, expected_50mb)
        self.assertEqual(settings.MAX_DATASET_UPLOAD_BYTES, expected_50mb)
        self.assertEqual(settings.DATA_UPLOAD_MAX_MEMORY_SIZE, expected_50mb)
        self.assertEqual(settings.FILE_UPLOAD_MAX_MEMORY_SIZE, 5 * 1024 * 1024)
        self.assertEqual(get_max_geojson_size_bytes(), expected_50mb)

        self.client.login(username='viz_user', password='Watershed!2026')
        viz_resp = self.client.get(self.viz_url)
        self.assertEqual(viz_resp.status_code, 200)
        self.assertContains(viz_resp, 'Maximum dataset upload size is 50 MB.')
        self.assertContains(viz_resp, f'data-max-bytes="{expected_50mb}"')
        self.assertContains(viz_resp, 'id="datasetUploadForm"')
        self.assertContains(viz_resp, 'id="datasetUploadClientError"')

        # 1. File > 15 MB (16 MB valid GeoJSON) is accepted cleanly
        padding_props = 'A' * 1600
        feat_item = {
            'type': 'Feature',
            'properties': {'name': 'ChunkPt', 'pad': padding_props},
            'geometry': {'type': 'Point', 'coordinates': [75.77, 31.22]},
        }
        large_fc = {'type': 'FeatureCollection', 'features': [feat_item] * 9800}
        large_bytes = json.dumps(large_fc).encode('utf-8')
        self.assertGreater(len(large_bytes), 15 * 1024 * 1024)
        self.assertLess(len(large_bytes), expected_50mb)

        upload_16mb_resp = self.client.post(
            self.viz_url,
            {
                'name': 'Large 16MB Valid Layer',
                'category': 'WATER_BODIES',
                'file': SimpleUploadedFile(
                    'large_16mb.geojson',
                    large_bytes,
                    content_type='application/geo+json',
                ),
            },
        )
        self.assertRedirects(upload_16mb_resp, self.viz_url)
        self.assertTrue(
            GeospatialDataset.objects.filter(
                user=self.user, name='Large 16MB Valid Layer'
            ).exists()
        )

        # 2. Form & backend validator reject > 50 MB independently
        oversized_declared = SimpleUploadedFile(
            'too_big.geojson', b'{}', content_type='application/geo+json'
        )
        oversized_declared.size = expected_50mb + 1
        form = GeospatialDatasetUploadForm(
            data={'name': 'Over 50MB Dataset', 'category': 'OTHER'},
            files={'file': oversized_declared},
        )
        self.assertFalse(form.is_valid())
        self.assertIn('Maximum dataset upload size is 50 MB.', ' '.join(form.errors['file']))

        # 3. Full HTTP POST view rejects uploads exceeding configured backend ceiling
        over_2kb = {
            'type': 'FeatureCollection',
            'features': [
                {
                    'type': 'Feature',
                    'properties': {'pad': 'B' * 2500},
                    'geometry': {'type': 'Point', 'coordinates': [75.77, 31.22]},
                }
            ],
        }
        with override_settings(MAX_DATASET_UPLOAD_BYTES=1024):
            reject_resp = self.client.post(
                self.viz_url,
                {
                    'name': 'Over Limit HTTP Post',
                    'category': 'OTHER',
                    'file': self._make_geojson_file('over_limit.geojson', over_2kb),
                },
            )
        self.assertEqual(reject_resp.status_code, 200)
        self.assertContains(reject_resp, 'Maximum dataset upload size is')
        self.assertFalse(
            GeospatialDataset.objects.filter(
                user=self.user, name='Over Limit HTTP Post'
            ).exists()
        )

        # 4. Spoofed small .size header with chunk stream exceeding 50 MB also rejected incrementally
        class _SpoofedOversizedUpload:
            name = 'spoofed.geojson'
            size = 1024  # lies below limit; chunk stream actually yields > 50 MB

            def seek(self, _pos):
                return 0

            def chunks(self):
                chunk = b' ' * (1024 * 1024)
                for _ in range(51):
                    yield chunk

        with self.assertRaises(ValidationError) as ctx:
            validate_and_parse_geojson(_SpoofedOversizedUpload())
        self.assertIn('Maximum dataset upload size is 50 MB.', str(ctx.exception))

    def test_epsg_7755_reprojection_preserves_source_and_wgs84_compatibility(self):
        from pyproj import Transformer

        fwd = Transformer.from_crs('EPSG:4326', 'EPSG:7755', always_xy=True)

        # Known WGS84 polygon & stream near Phagwara, Punjab (lon ~75.70..75.80, lat ~31.20..31.25)
        wgs_poly = [
            [75.70, 31.20],
            [75.80, 31.20],
            [75.80, 31.25],
            [75.70, 31.25],
            [75.70, 31.20],
        ]
        proj_poly = [list(fwd.transform(lon, lat)) for lon, lat in wgs_poly]
        proj_pt = list(fwd.transform(75.7708, 31.2240))

        epsg_7755_payload = {
            'type': 'FeatureCollection',
            'crs': {
                'type': 'name',
                'properties': {'name': 'urn:ogc:def:crs:EPSG::7755'},
            },
            'features': [
                {
                    'type': 'Feature',
                    'id': 'basin-1',
                    'properties': {'name': 'Phagwara India NSF LCC Basin', 'basin_code': 'PHG-7755'},
                    'geometry': {
                        'type': 'Polygon',
                        'coordinates': [proj_poly],
                    },
                },
                {
                    'type': 'Feature',
                    'properties': {'name': 'Outlet Gauge'},
                    'geometry': {
                        'type': 'Point',
                        'coordinates': proj_pt,
                    },
                },
            ],
        }
        original_bytes = json.dumps(epsg_7755_payload).encode('utf-8')

        self.client.login(username='viz_user', password='Watershed!2026')
        resp = self.client.post(
            self.viz_url,
            {
                'name': 'Phagwara 7755 Basin',
                'category': 'WATERSHED_BOUNDARIES',
                'description': 'Survey of India / India NSF LCC dataset',
                'file': SimpleUploadedFile(
                    'phagwara_7755.geojson',
                    original_bytes,
                    content_type='application/geo+json',
                ),
            },
            follow=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'EPSG:7755')

        ds = GeospatialDataset.objects.get(user=self.user, name='Phagwara 7755 Basin')
        self.assertEqual(ds.source_crs, 'EPSG:7755')
        self.assertEqual(ds.feature_count, 2)
        self.assertEqual(ds.geometry_types, 'Point, Polygon')

        # Original uploaded EPSG:7755 file preserved intact separately
        self.assertTrue(bool(ds.source_file and ds.source_file.name))
        with ds.source_file.open('rb') as fh:
            self.assertEqual(fh.read(), original_bytes)

        # Stored normalized file is explicitly WGS84 with accurately transformed [lon, lat] coords
        with ds.file.open('rb') as fh:
            norm_gj = json.loads(fh.read().decode('utf-8'))
        self.assertEqual(norm_gj['crs']['properties']['name'], 'urn:ogc:def:crs:OGC:1.3:CRS84')
        self.assertEqual(len(norm_gj['features']), 2)
        self.assertEqual(norm_gj['features'][0]['properties']['basin_code'], 'PHG-7755')
        self.assertEqual(norm_gj['features'][0]['id'], 'basin-1')

        first_lon, first_lat = norm_gj['features'][0]['geometry']['coordinates'][0][0]
        self.assertAlmostEqual(first_lon, 75.70, places=4)
        self.assertAlmostEqual(first_lat, 31.20, places=4)

        pt_lon, pt_lat = norm_gj['features'][1]['geometry']['coordinates']
        self.assertAlmostEqual(pt_lon, 75.7708, places=4)
        self.assertAlmostEqual(pt_lat, 31.2240, places=4)

        # Endpoint + Phase 6 geodesic spatial analysis work seamlessly on normalized dataset
        gj_resp = self.client.get(reverse('gis_maps:dataset_geojson', args=[ds.pk]))
        self.assertEqual(gj_resp.status_code, 200)

        analysis_resp = self.client.get(reverse('analysis:watershed_analysis'))
        self.assertEqual(analysis_resp.status_code, 200)
        sr = analysis_resp.context['analysis']['spatial_results']
        self.assertIsNotNone(sr)
        # ~0.10 deg x 0.05 deg at 31.2 N (~9.5 km x 5.5 km ≈ 52.8 km^2)
        self.assertGreater(sr['area_sq_km'], 45.0)
        self.assertLess(sr['area_sq_km'], 60.0)

        # Deletion removes both normalized file and preserved source_file
        norm_path = ds.file.path
        src_path = ds.source_file.path
        self.client.post(reverse('gis_maps:dataset_delete', args=[ds.pk]))
        self.assertFalse(os.path.exists(norm_path))
        self.assertFalse(os.path.exists(src_path))

    def test_explicit_wgs84_and_missing_or_ambiguous_crs_handling(self):
        self.client.login(username='viz_user', password='Watershed!2026')

        # 1. Explicit EPSG:4326 upload succeeds with source_crs='EPSG:4326' and no duplicate source_file
        wgs_fc = {
            'type': 'FeatureCollection',
            'crs': {'type': 'name', 'properties': {'name': 'urn:ogc:def:crs:EPSG::4326'}},
            'features': [
                {
                    'type': 'Feature',
                    'properties': {'name': 'Explicit WGS84 Point'},
                    'geometry': {'type': 'Point', 'coordinates': [75.7708, 31.2240]},
                }
            ],
        }
        resp_ok = self.client.post(
            self.viz_url,
            {
                'name': 'Explicit 4326 Layer',
                'category': 'WATER_BODIES',
                'file': self._make_geojson_file('wgs84.geojson', wgs_fc),
            },
        )
        self.assertRedirects(resp_ok, self.viz_url)
        ds_4326 = GeospatialDataset.objects.get(user=self.user, name='Explicit 4326 Layer')
        self.assertEqual(ds_4326.source_crs, 'EPSG:4326')
        self.assertFalse(bool(ds_4326.source_file and ds_4326.source_file.name))

        # 2. Missing CRS with projected coordinates must be rejected rather than guessed
        undeclared_projected = {
            'type': 'FeatureCollection',
            'features': [
                {
                    'type': 'Feature',
                    'properties': {'name': 'No CRS Projected'},
                    'geometry': {'type': 'Point', 'coordinates': [3601732.75, 4793027.87]},
                }
            ],
        }
        resp_missing = self.client.post(
            self.viz_url,
            {
                'name': 'Missing CRS Projected',
                'category': 'OTHER',
                'file': self._make_geojson_file('no_crs_meters.geojson', undeclared_projected),
            },
        )
        self.assertEqual(resp_missing.status_code, 200)
        self.assertContains(resp_missing, 'Source CRS is missing or ambiguous')

        # 3. Ambiguous/empty declared CRS object rejected cleanly
        ambiguous_crs = {
            'type': 'FeatureCollection',
            'crs': {'type': 'name', 'properties': {}},
            'features': [
                {
                    'type': 'Feature',
                    'properties': {},
                    'geometry': {'type': 'Point', 'coordinates': [75.77, 31.22]},
                }
            ],
        }
        resp_ambig = self.client.post(
            self.viz_url,
            {
                'name': 'Ambiguous CRS',
                'category': 'OTHER',
                'file': self._make_geojson_file('ambiguous.geojson', ambiguous_crs),
            },
        )
        self.assertEqual(resp_ambig.status_code, 200)
        self.assertContains(resp_ambig, 'Declared GeoJSON CRS is missing or ambiguous')
