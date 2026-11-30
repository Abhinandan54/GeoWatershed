import io
import os
import shutil
import tempfile
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image
from PIL.TiffImagePlugin import IFDRational

from .models import UploadedImage

User = get_user_model()


def _build_test_image_bytes(
    fmt='JPEG',
    size=(120, 80),
    gps_coords=None,
    capture_dt='2026:11:15 10:30:45',
    corrupt_exif=False,
):
    """Create real in-memory JPEG or PNG bytes with optional EXIF GPS metadata."""
    img = Image.new('RGB', size, color=(34, 139, 34))
    buffer = io.BytesIO()

    if fmt == 'JPEG' and (gps_coords is not None or capture_dt or corrupt_exif):
        if corrupt_exif:
            img.save(buffer, format='JPEG', exif=b'Exif\x00\x00CORRUPT_DATA_BYTES')
            return buffer.getvalue()

        exif = Image.Exif()
        if capture_dt:
            exif[306] = capture_dt
            exif[36867] = capture_dt
        if gps_coords is not None:
            lat_ref, lat_dms, lon_ref, lon_dms = gps_coords
            gps_ifd = {
                1: lat_ref,
                2: tuple(IFDRational(n, d) for n, d in lat_dms),
                3: lon_ref,
                4: tuple(IFDRational(n, d) for n, d in lon_dms),
            }
            exif[0x8825] = gps_ifd
        img.save(buffer, format='JPEG', exif=exif.tobytes())
    else:
        img.save(buffer, format=fmt)

    return buffer.getvalue()


class ImageryPhase3Tests(TestCase):
    """Comprehensive tests for Phase 3 image upload, EXIF GPS extraction, gallery, and ownership."""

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
            username='field_user',
            email='field@example.com',
            password='Watershed!2026',
        )
        self.other_user = User.objects.create_user(
            username='other_user',
            email='other@example.com',
            password='Watershed!2026',
        )
        self.upload_url = reverse('imagery:upload')
        self.gallery_url = reverse('imagery:gallery')
        self.dashboard_url = reverse('core:dashboard')

    def test_successful_png_upload_stores_dimensions_and_redirects_to_detail(self):
        self.client.login(username='field_user', password='Watershed!2026')
        png_bytes = _build_test_image_bytes(fmt='PNG', size=(200, 150))
        upload = SimpleUploadedFile('pond.png', png_bytes, content_type='image/png')

        resp = self.client.post(
            self.upload_url,
            {
                'title': 'Village Check Dam',
                'description': 'Surface water storage after monsoon.',
                'category': 'WATER_BODIES',
                'image': upload,
            },
        )
        obj = UploadedImage.objects.get(user=self.user, title='Village Check Dam')
        self.assertRedirects(resp, reverse('imagery:detail', args=[obj.pk]))
        self.assertEqual(obj.image_format, 'PNG')
        self.assertEqual(obj.image_width, 200)
        self.assertEqual(obj.image_height, 150)
        self.assertEqual(obj.location_source, 'NONE')
        self.assertTrue(os.path.exists(obj.image.path))

    def test_invalid_file_format_and_spoofed_extension_rejected(self):
        self.client.login(username='field_user', password='Watershed!2026')

        bad_ext = SimpleUploadedFile('notes.txt', b'plain text', content_type='text/plain')
        resp1 = self.client.post(
            self.upload_url,
            {'title': 'Bad Ext', 'category': 'OTHER', 'image': bad_ext},
        )
        self.assertEqual(resp1.status_code, 200)
        self.assertContains(resp1, 'Only JPG, JPEG, and PNG image files are allowed.')

        fake_jpg = SimpleUploadedFile('spoofed.jpg', b'not really a jpeg', content_type='image/jpeg')
        resp2 = self.client.post(
            self.upload_url,
            {'title': 'Spoofed JPG', 'category': 'OTHER', 'image': fake_jpg},
        )
        self.assertEqual(resp2.status_code, 200)
        self.assertContains(resp2, 'not a valid or readable JPG/PNG image')
        self.assertEqual(UploadedImage.objects.count(), 0)

    def test_file_exceeding_10mb_limit_rejected(self):
        self.client.login(username='field_user', password='Watershed!2026')
        oversized_bytes = b'0' * (10 * 1024 * 1024 + 1)
        big_file = SimpleUploadedFile('huge.jpg', oversized_bytes, content_type='image/jpeg')

        resp = self.client.post(
            self.upload_url,
            {'title': 'Too Large', 'category': 'VEGETATION', 'image': big_file},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'must not exceed 10 MB')
        self.assertEqual(UploadedImage.objects.count(), 0)

    def test_exif_gps_extraction_north_east_and_south_west(self):
        self.client.login(username='field_user', password='Watershed!2026')

        # 18 deg 31 min 13.548 sec N = 18.520430, 73 deg 51 min 24.2784 sec E = 73.856744
        ne_bytes = _build_test_image_bytes(
            fmt='JPEG',
            gps_coords=(
                'N',
                ((18, 1), (31, 1), (13548, 1000)),
                'E',
                ((73, 1), (51, 1), (242784, 10000)),
            ),
        )
        ne_file = SimpleUploadedFile('pune_ne.jpg', ne_bytes, content_type='image/jpeg')
        self.client.post(
            self.upload_url,
            {'title': 'NE Watershed Site', 'category': 'WATER_BODIES', 'image': ne_file},
        )
        ne_obj = UploadedImage.objects.get(title='NE Watershed Site')
        self.assertEqual(ne_obj.location_source, 'EXIF')
        self.assertEqual(ne_obj.latitude, Decimal('18.520430'))
        self.assertEqual(ne_obj.longitude, Decimal('73.856744'))
        self.assertIsNotNone(ne_obj.captured_at)

        # 33 deg 51 min 54.0 sec S = -33.865000, 151 deg 12 min 35.64 sec W = -151.209900
        sw_bytes = _build_test_image_bytes(
            fmt='JPEG',
            gps_coords=(
                'S',
                ((33, 1), (51, 1), (54, 1)),
                'W',
                ((151, 1), (12, 1), (3564, 100)),
            ),
        )
        sw_file = SimpleUploadedFile('south_west.jpg', sw_bytes, content_type='image/jpeg')
        self.client.post(
            self.upload_url,
            {'title': 'SW Watershed Site', 'category': 'VEGETATION', 'image': sw_file},
        )
        sw_obj = UploadedImage.objects.get(title='SW Watershed Site')
        self.assertEqual(sw_obj.location_source, 'EXIF')
        self.assertEqual(sw_obj.latitude, Decimal('-33.865000'))
        self.assertEqual(sw_obj.longitude, Decimal('-151.209900'))

    def test_image_without_gps_or_with_corrupted_exif_handled_gracefully(self):
        self.client.login(username='field_user', password='Watershed!2026')
        corrupt_bytes = _build_test_image_bytes(fmt='JPEG', corrupt_exif=True)
        corrupt_file = SimpleUploadedFile('corrupt_exif.jpg', corrupt_bytes, content_type='image/jpeg')

        resp = self.client.post(
            self.upload_url,
            {'title': 'No GPS Photo', 'category': 'BARREN_LAND', 'image': corrupt_file},
        )
        obj = UploadedImage.objects.get(title='No GPS Photo')
        self.assertRedirects(resp, reverse('imagery:detail', args=[obj.pk]))
        self.assertIsNone(obj.latitude)
        self.assertIsNone(obj.longitude)
        self.assertEqual(obj.location_source, 'NONE')

    def test_manual_coordinate_entry_and_invalid_coordinate_bounds(self):
        self.client.login(username='field_user', password='Watershed!2026')
        png_bytes = _build_test_image_bytes(fmt='PNG')

        # Invalid latitude > 90 and longitude < -180
        bad_file = SimpleUploadedFile('bad_coords.png', png_bytes, content_type='image/png')
        bad_resp = self.client.post(
            self.upload_url,
            {
                'title': 'Invalid Coords',
                'category': 'SOIL_EROSION',
                'image': bad_file,
                'latitude': '95.123456',
                'longitude': '-185.000000',
            },
        )
        self.assertEqual(bad_resp.status_code, 200)
        self.assertContains(bad_resp, 'Latitude must be between -90 and 90')
        self.assertContains(bad_resp, 'Longitude must be between -180 and 180')
        self.assertEqual(UploadedImage.objects.count(), 0)

        # Valid manual entry
        good_file = SimpleUploadedFile('manual.png', png_bytes, content_type='image/png')
        good_resp = self.client.post(
            self.upload_url,
            {
                'title': 'Gully Erosion Site',
                'category': 'SOIL_EROSION',
                'image': good_file,
                'latitude': '19.076090',
                'longitude': '72.877426',
            },
        )
        obj = UploadedImage.objects.get(title='Gully Erosion Site')
        self.assertRedirects(good_resp, reverse('imagery:detail', args=[obj.pk]))
        self.assertEqual(obj.location_source, 'MANUAL')
        self.assertEqual(obj.latitude, Decimal('19.076090'))
        self.assertEqual(obj.longitude, Decimal('72.877426'))

    def test_gallery_detail_edit_delete_and_ownership_isolation(self):
        self.client.login(username='field_user', password='Watershed!2026')

        png_bytes = _build_test_image_bytes(fmt='PNG', size=(160, 120))
        my_img = UploadedImage.objects.create(
            user=self.user,
            title='Owner Terraced Farm',
            description='Contour bunding observation.',
            category='AGRICULTURAL_LAND',
            image=SimpleUploadedFile('mine.png', png_bytes, content_type='image/png'),
            image_format='PNG',
            image_width=160,
            image_height=120,
            latitude=Decimal('17.385044'),
            longitude=Decimal('78.486671'),
            location_source='EXIF',
        )
        private_img = UploadedImage.objects.create(
            user=self.other_user,
            title='Private Other User Image',
            category='WATER_BODIES',
            image=SimpleUploadedFile('other.png', png_bytes, content_type='image/png'),
        )

        # Gallery shows only own image
        gallery_resp = self.client.get(self.gallery_url)
        self.assertEqual(gallery_resp.status_code, 200)
        self.assertContains(gallery_resp, 'Owner Terraced Farm')
        self.assertNotContains(gallery_resp, 'Private Other User Image')

        # Detail page displays full metadata
        detail_resp = self.client.get(reverse('imagery:detail', args=[my_img.pk]))
        self.assertEqual(detail_resp.status_code, 200)
        self.assertContains(detail_resp, '17.385044')
        self.assertContains(detail_resp, '78.486671')
        self.assertContains(detail_resp, 'Automatic (EXIF GPS)')
        self.assertContains(detail_resp, '160 x 120 px')

        # Edit title without changing coordinates preserves EXIF source
        edit_url = reverse('imagery:edit', args=[my_img.pk])
        edit_resp = self.client.post(
            edit_url,
            {
                'title': 'Updated Terraced Farm',
                'description': 'Updated description',
                'category': 'AGRICULTURAL_LAND',
                'latitude': '17.385044',
                'longitude': '78.486671',
            },
        )
        self.assertRedirects(edit_resp, reverse('imagery:detail', args=[my_img.pk]))
        my_img.refresh_from_db()
        self.assertEqual(my_img.title, 'Updated Terraced Farm')
        self.assertEqual(my_img.location_source, 'EXIF')

        # Ownership isolation: cannot view, edit, or delete other user's image
        self.assertEqual(
            self.client.get(reverse('imagery:detail', args=[private_img.pk])).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(reverse('imagery:edit', args=[private_img.pk])).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(reverse('imagery:delete', args=[private_img.pk])).status_code,
            404,
        )
        self.assertTrue(UploadedImage.objects.filter(pk=private_img.pk).exists())

        # Delete own image
        stored_path = my_img.image.path
        del_resp = self.client.post(reverse('imagery:delete', args=[my_img.pk]))
        self.assertRedirects(del_resp, self.gallery_url)
        self.assertFalse(UploadedImage.objects.filter(pk=my_img.pk).exists())
        self.assertFalse(os.path.exists(stored_path))

    def test_dashboard_real_counts_and_recent_images(self):
        png_bytes = _build_test_image_bytes(fmt='PNG')
        UploadedImage.objects.create(
            user=self.user,
            title='Mapped Pond',
            category='WATER_BODIES',
            image=SimpleUploadedFile('m1.png', png_bytes, content_type='image/png'),
            latitude=Decimal('18.500000'),
            longitude=Decimal('73.800000'),
            location_source='MANUAL',
        )
        UploadedImage.objects.create(
            user=self.user,
            title='Unmapped Field',
            category='BARREN_LAND',
            image=SimpleUploadedFile('m2.png', png_bytes, content_type='image/png'),
            location_source='NONE',
        )
        UploadedImage.objects.create(
            user=self.other_user,
            title='Other User Mapped',
            category='VEGETATION',
            image=SimpleUploadedFile('m3.png', png_bytes, content_type='image/png'),
            latitude=Decimal('19.100000'),
            longitude=Decimal('72.900000'),
            location_source='EXIF',
        )

        self.client.login(username='field_user', password='Watershed!2026')
        resp = self.client.get(self.dashboard_url)
        self.assertEqual(resp.status_code, 200)

        cards = {c['title']: c['count'] for c in resp.context['summary_cards']}
        self.assertEqual(cards['Total Uploaded Images'], 2)
        self.assertEqual(cards['Total Mapped Locations'], 1)
        self.assertEqual(cards['Total Geospatial Datasets'], 0)
        self.assertEqual(cards['Total Analysis Reports'], 0)
        self.assertContains(resp, 'Mapped Pond')
        self.assertContains(resp, 'Unmapped Field')
        self.assertNotContains(resp, 'Other User Mapped')

    def test_extract_exif_preview_endpoint_and_location_picker_rendering(self):
        extract_url = reverse('imagery:extract_exif')
        login_url = reverse('accounts:login')

        # Unauthenticated requests must redirect
        self.assertRedirects(
            self.client.post(extract_url),
            f'{login_url}?next={extract_url}',
        )

        self.client.login(username='field_user', password='Watershed!2026')

        # Upload page renders Leaflet location picker and extract URL
        upload_get = self.client.get(self.upload_url)
        self.assertEqual(upload_get.status_code, 200)
        self.assertContains(upload_get, 'locationPickerMap')
        self.assertContains(upload_get, 'location_picker.js')
        self.assertContains(upload_get, extract_url)

        # JPEG with EXIF GPS returns extracted coordinates
        ne_bytes = _build_test_image_bytes(
            fmt='JPEG',
            gps_coords=(
                'N',
                ((18, 1), (31, 1), (13548, 1000)),
                'E',
                ((73, 1), (51, 1), (242784, 10000)),
            ),
        )
        exif_resp = self.client.post(
            extract_url,
            {'image': SimpleUploadedFile('gps.jpg', ne_bytes, content_type='image/jpeg')},
        )
        self.assertEqual(exif_resp.status_code, 200)
        exif_json = exif_resp.json()
        self.assertTrue(exif_json['valid'])
        self.assertTrue(exif_json['has_gps'])
        self.assertEqual(exif_json['latitude'], '18.520430')
        self.assertEqual(exif_json['longitude'], '73.856744')

        # PNG without EXIF returns has_gps=False
        png_bytes = _build_test_image_bytes(fmt='PNG')
        png_resp = self.client.post(
            extract_url,
            {'image': SimpleUploadedFile('nogps.png', png_bytes, content_type='image/png')},
        )
        self.assertEqual(png_resp.status_code, 200)
        png_json = png_resp.json()
        self.assertTrue(png_json['valid'])
        self.assertFalse(png_json['has_gps'])
        self.assertIsNone(png_json['latitude'])

        # Spoofed non-image returns 400
        bad_resp = self.client.post(
            extract_url,
            {'image': SimpleUploadedFile('fake.jpg', b'not an image', content_type='image/jpeg')},
        )
        self.assertEqual(bad_resp.status_code, 400)
        self.assertFalse(bad_resp.json()['valid'])

    def test_upload_preserves_exif_when_auto_populated_and_marks_manual_when_moved(self):
        self.client.login(username='field_user', password='Watershed!2026')
        ne_bytes = _build_test_image_bytes(
            fmt='JPEG',
            gps_coords=(
                'N',
                ((18, 1), (31, 1), (13548, 1000)),
                'E',
                ((73, 1), (51, 1), (242784, 10000)),
            ),
        )

        # 1. Auto-populated matching EXIF coordinates keep location_source='EXIF'
        self.client.post(
            self.upload_url,
            {
                'title': 'Auto EXIF Preserved',
                'category': 'WATER_BODIES',
                'image': SimpleUploadedFile('auto.jpg', ne_bytes, content_type='image/jpeg'),
                'latitude': '18.520430',
                'longitude': '73.856744',
            },
        )
        auto_obj = UploadedImage.objects.get(title='Auto EXIF Preserved')
        self.assertEqual(auto_obj.location_source, 'EXIF')

        # 2. Dragging marker to different coordinates switches location_source='MANUAL'
        self.client.post(
            self.upload_url,
            {
                'title': 'Dragged Override',
                'category': 'WATER_BODIES',
                'image': SimpleUploadedFile('moved.jpg', ne_bytes, content_type='image/jpeg'),
                'latitude': '19.000000',
                'longitude': '74.000000',
            },
        )
        moved_obj = UploadedImage.objects.get(title='Dragged Override')
        self.assertEqual(moved_obj.location_source, 'MANUAL')
        self.assertEqual(moved_obj.latitude, Decimal('19.000000'))
        self.assertEqual(moved_obj.longitude, Decimal('74.000000'))

        # 3. Edit page renders picker with pre-populated coordinates
        edit_resp = self.client.get(reverse('imagery:edit', args=[moved_obj.pk]))
        self.assertEqual(edit_resp.status_code, 200)
        self.assertContains(edit_resp, 'locationPickerMap')
        self.assertContains(edit_resp, '19.000000')
        self.assertContains(edit_resp, '74.000000')

    def test_detail_page_three_map_layers_and_missing_coordinates_message(self):
        self.client.login(username='field_user', password='Watershed!2026')
        png_bytes = _build_test_image_bytes(fmt='PNG')

        mapped = UploadedImage.objects.create(
            user=self.user,
            title='Detail Map Reservoir',
            category='WATER_BODIES',
            image=SimpleUploadedFile('mapped_detail.png', png_bytes, content_type='image/png'),
            latitude=Decimal('27.138270'),
            longitude=Decimal('94.337260'),
            location_source='EXIF',
        )
        unmapped = UploadedImage.objects.create(
            user=self.user,
            title='Detail Map No GPS',
            category='OTHER',
            image=SimpleUploadedFile('unmapped_detail.png', png_bytes, content_type='image/png'),
            location_source='NONE',
        )
        invalid = UploadedImage.objects.create(
            user=self.user,
            title='Detail Map Invalid Coords',
            category='BARREN_LAND',
            image=SimpleUploadedFile('invalid_detail.png', png_bytes, content_type='image/png'),
            latitude=Decimal('95.000000'),
            longitude=Decimal('74.000000'),
            location_source='MANUAL',
        )

        # Mapped image shows 3-layer map, marker JSON, and exact coordinates
        mapped_resp = self.client.get(reverse('imagery:detail', args=[mapped.pk]))
        self.assertEqual(mapped_resp.status_code, 200)
        self.assertContains(mapped_resp, 'detailMiniMap')
        self.assertContains(mapped_resp, 'data-show-layers="true"')
        self.assertContains(mapped_resp, 'Standard Map')
        self.assertContains(mapped_resp, 'Satellite Map')
        self.assertContains(mapped_resp, 'Topographic Map')
        self.assertContains(mapped_resp, 'map_layers.js')
        self.assertContains(mapped_resp, 'mini_map.js')
        self.assertContains(mapped_resp, '27.138270')
        self.assertContains(mapped_resp, '94.337260')
        self.assertEqual(len(mapped_resp.context['single_marker']), 1)

        # Unmapped image displays exact message and omits map
        unmapped_resp = self.client.get(reverse('imagery:detail', args=[unmapped.pk]))
        self.assertEqual(unmapped_resp.status_code, 200)
        self.assertContains(unmapped_resp, 'Location information is not available for this image.')
        self.assertNotContains(unmapped_resp, 'detailMiniMap')
        self.assertIsNone(unmapped_resp.context['single_marker'])

        # Invalid coordinates also display exact message and omit map
        invalid_resp = self.client.get(reverse('imagery:detail', args=[invalid.pk]))
        self.assertEqual(invalid_resp.status_code, 200)
        self.assertContains(invalid_resp, 'Location information is not available for this image.')
        self.assertNotContains(invalid_resp, 'detailMiniMap')
