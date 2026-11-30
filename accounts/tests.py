from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import UserProfile

User = get_user_model()


class AuthenticationAndProfileTests(TestCase):
    """Test registration, login, logout, access control, and profile updates."""

    def setUp(self):
        self.register_url = reverse('accounts:register')
        self.login_url = reverse('accounts:login')
        self.logout_url = reverse('accounts:logout')
        self.profile_url = reverse('accounts:profile')
        self.dashboard_url = reverse('core:dashboard')

    def test_new_user_registration_hashes_password_and_redirects_to_login(self):
        response = self.client.post(
            self.register_url,
            {
                'full_name': 'Aarav Patel',
                'username': 'aarav_gis',
                'email': 'Aarav@Example.com',
                'password': 'Watershed!2026',
                'confirm_password': 'Watershed!2026',
            },
        )
        self.assertRedirects(response, self.login_url)

        user = User.objects.get(username='aarav_gis')
        self.assertEqual(user.email, 'aarav@example.com')
        self.assertEqual(user.first_name, 'Aarav')
        self.assertEqual(user.last_name, 'Patel')
        self.assertNotEqual(user.password, 'Watershed!2026')
        self.assertTrue(user.check_password('Watershed!2026'))

        profile = UserProfile.objects.get(user=user)
        self.assertEqual(profile.full_name, 'Aarav Patel')

    def test_duplicate_username_validation(self):
        User.objects.create_user(
            username='watershed_user',
            email='first@example.com',
            password='Watershed!2026',
        )
        response = self.client.post(
            self.register_url,
            {
                'full_name': 'Second User',
                'username': 'Watershed_User',
                'email': 'second@example.com',
                'password': 'Watershed!2026',
                'confirm_password': 'Watershed!2026',
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'This username is already taken')
        self.assertEqual(User.objects.count(), 1)

    def test_password_mismatch_and_invalid_email_validation(self):
        response = self.client.post(
            self.register_url,
            {
                'full_name': 'Meera Nair',
                'username': 'meera_gis',
                'email': 'not-an-email',
                'password': 'Watershed!2026',
                'confirm_password': 'DifferentPassword!2026',
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Passwords do not match.')
        self.assertContains(response, 'Enter a valid email address.')
        self.assertFalse(User.objects.filter(username='meera_gis').exists())

    def test_successful_login_and_remember_me_session(self):
        user = User.objects.create_user(
            username='hydro_analyst',
            email='hydro@example.com',
            password='Watershed!2026',
        )
        user.profile.full_name = 'Dr. Hydro Analyst'
        user.profile.save()

        # Without remember_me -> browser-length session (expires on browser close)
        response = self.client.post(
            self.login_url,
            {'username': 'hydro_analyst', 'password': 'Watershed!2026'},
        )
        self.assertRedirects(response, self.dashboard_url)
        self.assertTrue(self.client.session.get_expire_at_browser_close())

        # Logout and login again with remember_me checked
        self.client.post(self.logout_url)
        response = self.client.post(
            self.login_url,
            {
                'username': 'hydro_analyst',
                'password': 'Watershed!2026',
                'remember_me': 'on',
            },
        )
        self.assertRedirects(response, self.dashboard_url)
        self.assertFalse(self.client.session.get_expire_at_browser_close())
        self.assertEqual(self.client.session.get_expiry_age(), 60 * 60 * 24 * 14)

    def test_incorrect_login_credentials_rejected(self):
        User.objects.create_user(
            username='hydro_analyst',
            email='hydro@example.com',
            password='Watershed!2026',
        )
        response = self.client.post(
            self.login_url,
            {'username': 'hydro_analyst', 'password': 'WrongPassword!'},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Invalid username or password')
        self.assertFalse(response.wsgi_request.user.is_authenticated)

    def test_dashboard_requires_login(self):
        response = self.client.get(self.dashboard_url)
        self.assertRedirects(response, f'{self.login_url}?next={self.dashboard_url}')

    def test_logout_redirects_to_login_and_blocks_dashboard_afterward(self):
        User.objects.create_user(
            username='field_surveyor',
            email='survey@example.com',
            password='Watershed!2026',
        )
        self.client.login(username='field_surveyor', password='Watershed!2026')
        self.assertEqual(self.client.get(self.dashboard_url).status_code, 200)

        logout_response = self.client.post(self.logout_url)
        self.assertRedirects(logout_response, self.login_url)

        after_logout = self.client.get(self.dashboard_url)
        self.assertRedirects(after_logout, f'{self.login_url}?next={self.dashboard_url}')

    def test_profile_display_and_safe_update(self):
        unauth_resp = self.client.get(self.profile_url)
        self.assertRedirects(unauth_resp, f'{self.login_url}?next={self.profile_url}')

        user = User.objects.create_user(
            username='gis_student',
            email='old@example.com',
            password='Watershed!2026',
        )
        user.profile.full_name = 'Old Name'
        user.profile.save()

        self.client.login(username='gis_student', password='Watershed!2026')
        get_resp = self.client.get(self.profile_url)
        self.assertEqual(get_resp.status_code, 200)
        self.assertContains(get_resp, 'Old Name')
        self.assertContains(get_resp, 'gis_student')
        self.assertContains(get_resp, 'old@example.com')

        post_resp = self.client.post(
            self.profile_url,
            {
                'full_name': 'Priya Kulkarni',
                'email': 'Priya.K@Example.com',
                'username': 'attempted_override',
            },
        )
        self.assertRedirects(post_resp, self.profile_url)

        user.refresh_from_db()
        user.profile.refresh_from_db()
        self.assertEqual(user.username, 'gis_student')
        self.assertEqual(user.email, 'priya.k@example.com')
        self.assertEqual(user.profile.full_name, 'Priya Kulkarni')
