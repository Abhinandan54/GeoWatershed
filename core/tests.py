from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

User = get_user_model()


class HomePageTests(TestCase):
    """Verify the Phase 1 homepage loads and renders expected content."""

    def test_homepage_returns_200_and_uses_expected_template(self):
        response = self.client.get(reverse('core:home'))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'core/home.html')
        self.assertContains(response, 'Watershed GIS')
        self.assertContains(response, 'Geospatial Visualization')


class DashboardAndNavigationTests(TestCase):
    """Verify the Phase 2 protected dashboard and sidebar navigation."""

    def setUp(self):
        self.user = User.objects.create_user(
            username='watershed_lead',
            email='lead@example.com',
            password='Watershed!2026',
        )
        self.user.profile.full_name = 'Dr. Kavita Rao'
        self.user.profile.save()

    def test_authenticated_dashboard_renders_cards_sidebar_and_welcome(self):
        self.client.login(username='watershed_lead', password='Watershed!2026')
        response = self.client.get(reverse('core:dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'core/dashboard.html')
        self.assertContains(response, 'GeoWatershed')
        self.assertContains(response, 'Welcome, Dr. Kavita Rao')

        for label in [
            'Dashboard',
            'Upload Images',
            'Image Gallery',
            'Interactive Map',
            'Geospatial Visualization',
            'Watershed Analysis',
            'Reports',
            'Profile',
            'Logout',
            'Total Uploaded Images',
            'Total Mapped Locations',
            'Total Geospatial Datasets',
            'Total Analysis Reports',
            'dashboardMiniMap',
            'data-show-layers="true"',
            'Open Full Interactive Map',
        ]:
            self.assertContains(response, label)

    def test_module_placeholders_require_login_and_handle_invalid_slug(self):
        unknown_url = reverse('core:module_placeholder', args=['unknown-module'])
        login_url = reverse('accounts:login')
        self.assertRedirects(
            self.client.get(unknown_url),
            f'{login_url}?next={unknown_url}',
        )

        self.client.login(username='watershed_lead', password='Watershed!2026')
        not_found = self.client.get(unknown_url)
        self.assertEqual(not_found.status_code, 404)
