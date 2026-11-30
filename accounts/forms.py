from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import ValidationError

from .models import UserProfile

User = get_user_model()


def sync_user_full_name(user, full_name):
    """Persist full_name on UserProfile and split across User first/last name."""
    cleaned = ' '.join(full_name.strip().split())
    parts = cleaned.split(' ', 1)
    user.first_name = parts[0]
    user.last_name = parts[1] if len(parts) > 1 else ''
    user.save(update_fields=['first_name', 'last_name'])

    profile, _ = UserProfile.objects.get_or_create(user=user)
    profile.full_name = cleaned
    profile.save(update_fields=['full_name', 'updated_at'])


def get_user_display_name(user):
    """Return the safest human-readable display name for a user."""
    profile = getattr(user, 'profile', None)
    if profile:
        return profile.get_display_name()
    return user.get_full_name().strip() or user.username


class RegistrationForm(forms.Form):
    """Validates and creates a new user account with hashed password and profile."""

    full_name = forms.CharField(
        label='Full Name',
        max_length=150,
        widget=forms.TextInput(
            attrs={
                'class': 'form-control',
                'placeholder': 'e.g. Dr. Ananya Sharma',
                'autocomplete': 'name',
            }
        ),
    )
    username = forms.CharField(
        label='Username',
        max_length=150,
        validators=[UnicodeUsernameValidator()],
        widget=forms.TextInput(
            attrs={
                'class': 'form-control',
                'placeholder': 'Choose a unique username',
                'autocomplete': 'username',
            }
        ),
    )
    email = forms.EmailField(
        label='Email Address',
        widget=forms.EmailInput(
            attrs={
                'class': 'form-control',
                'placeholder': 'name@example.com',
                'autocomplete': 'email',
            }
        ),
    )
    password = forms.CharField(
        label='Password',
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                'class': 'form-control',
                'placeholder': 'Minimum 8 characters',
                'autocomplete': 'new-password',
            }
        ),
    )
    confirm_password = forms.CharField(
        label='Confirm Password',
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                'class': 'form-control',
                'placeholder': 'Re-enter your password',
                'autocomplete': 'new-password',
            }
        ),
    )

    def clean_full_name(self):
        value = ' '.join(self.cleaned_data['full_name'].strip().split())
        if len(value) < 2:
            raise ValidationError('Please enter your full name (at least 2 characters).')
        return value

    def clean_username(self):
        username = self.cleaned_data['username'].strip()
        if User.objects.filter(username__iexact=username).exists():
            raise ValidationError('This username is already taken. Please choose another.')
        return username

    def clean_email(self):
        return self.cleaned_data['email'].strip().lower()

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get('password')
        confirm_password = cleaned_data.get('confirm_password')

        if password and confirm_password and password != confirm_password:
            self.add_error('confirm_password', 'Passwords do not match.')

        if password:
            probe_user = User(
                username=cleaned_data.get('username', ''),
                email=cleaned_data.get('email', ''),
            )
            try:
                validate_password(password, user=probe_user)
            except ValidationError as exc:
                self.add_error('password', exc)

        return cleaned_data

    def save(self):
        user = User.objects.create_user(
            username=self.cleaned_data['username'],
            email=self.cleaned_data['email'],
            password=self.cleaned_data['password'],
        )
        sync_user_full_name(user, self.cleaned_data['full_name'])
        return user


class LoginForm(forms.Form):
    """Validates login credentials and remember-me preference."""

    username = forms.CharField(
        label='Username',
        max_length=150,
        widget=forms.TextInput(
            attrs={
                'class': 'form-control',
                'placeholder': 'Enter your username',
                'autocomplete': 'username',
            }
        ),
    )
    password = forms.CharField(
        label='Password',
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                'class': 'form-control',
                'placeholder': 'Enter your password',
                'autocomplete': 'current-password',
                'id': 'id_login_password',
            }
        ),
    )
    remember_me = forms.BooleanField(
        label='Remember me on this device',
        required=False,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )


class ProfileUpdateForm(forms.Form):
    """Allows authenticated users to update their display name and email safely."""

    full_name = forms.CharField(
        label='Full Name',
        max_length=150,
        widget=forms.TextInput(
            attrs={
                'class': 'form-control',
                'placeholder': 'Enter your full name',
            }
        ),
    )
    email = forms.EmailField(
        label='Email Address',
        widget=forms.EmailInput(
            attrs={
                'class': 'form-control',
                'placeholder': 'name@example.com',
            }
        ),
    )

    def clean_full_name(self):
        value = ' '.join(self.cleaned_data['full_name'].strip().split())
        if len(value) < 2:
            raise ValidationError('Please enter your full name (at least 2 characters).')
        return value

    def clean_email(self):
        return self.cleaned_data['email'].strip().lower()
