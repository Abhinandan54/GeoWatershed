from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError

from .exif_utils import validate_and_extract_image_metadata
from .models import UploadedImage


def _validate_coordinate_bounds(form, lat, lon):
    """Validate optional manual coordinate pair and latitude/longitude bounds."""
    if (lat is None) != (lon is None):
        raise ValidationError(
            'Please provide both Latitude and Longitude, or leave both blank.'
        )
    if lat is not None and (lat < Decimal('-90') or lat > Decimal('90')):
        form.add_error('latitude', 'Latitude must be between -90 and 90 degrees.')
    if lon is not None and (lon < Decimal('-180') or lon > Decimal('180')):
        form.add_error('longitude', 'Longitude must be between -180 and 180 degrees.')


class ImageUploadForm(forms.Form):
    """Form for uploading geocoded watershed images with optional manual coordinates."""

    title = forms.CharField(
        label='Image Title',
        max_length=200,
        widget=forms.TextInput(
            attrs={
                'class': 'form-control',
                'placeholder': 'e.g. North Check Dam Reservoir',
            }
        ),
    )
    description = forms.CharField(
        label='Image Description',
        required=False,
        widget=forms.Textarea(
            attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'Describe land cover, water availability, or erosion signs observed at this site...',
            }
        ),
    )
    category = forms.ChoiceField(
        label='Image Category',
        choices=UploadedImage.CATEGORY_CHOICES,
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    image = forms.FileField(
        label='Select Image',
        widget=forms.ClearableFileInput(
            attrs={
                'class': 'form-control',
                'accept': '.jpg,.jpeg,.png,image/jpeg,image/png',
            }
        ),
    )
    latitude = forms.DecimalField(
        label='Latitude',
        required=False,
        max_digits=9,
        decimal_places=6,
        widget=forms.NumberInput(
            attrs={
                'class': 'form-control',
                'step': 'any',
                'min': '-90',
                'max': '90',
                'placeholder': 'Optional (e.g. 18.520430)',
            }
        ),
    )
    longitude = forms.DecimalField(
        label='Longitude',
        required=False,
        max_digits=9,
        decimal_places=6,
        widget=forms.NumberInput(
            attrs={
                'class': 'form-control',
                'step': 'any',
                'min': '-180',
                'max': '180',
                'placeholder': 'Optional (e.g. 73.856744)',
            }
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.extracted_metadata = None

    def clean_title(self):
        title = ' '.join(self.cleaned_data['title'].strip().split())
        if len(title) < 2:
            raise ValidationError('Please enter a descriptive title (at least 2 characters).')
        return title

    def clean_image(self):
        uploaded_file = self.cleaned_data.get('image')
        self.extracted_metadata = validate_and_extract_image_metadata(uploaded_file)
        return uploaded_file

    def clean(self):
        cleaned_data = super().clean()
        lat = cleaned_data.get('latitude')
        lon = cleaned_data.get('longitude')
        _validate_coordinate_bounds(self, lat, lon)
        return cleaned_data

    def save(self, user):
        meta = self.extracted_metadata or {}
        manual_lat = self.cleaned_data.get('latitude')
        manual_lon = self.cleaned_data.get('longitude')
        exif_lat = meta.get('latitude')
        exif_lon = meta.get('longitude')

        if exif_lat is not None and exif_lon is not None:
            if manual_lat is None and manual_lon is None:
                latitude, longitude, location_source = exif_lat, exif_lon, 'EXIF'
            elif (
                abs(manual_lat - exif_lat) <= Decimal('0.000002')
                and abs(manual_lon - exif_lon) <= Decimal('0.000002')
            ):
                latitude, longitude, location_source = exif_lat, exif_lon, 'EXIF'
            else:
                latitude, longitude, location_source = manual_lat, manual_lon, 'MANUAL'
        elif manual_lat is not None and manual_lon is not None:
            latitude, longitude, location_source = manual_lat, manual_lon, 'MANUAL'
        else:
            latitude, longitude, location_source = None, None, 'NONE'

        return UploadedImage.objects.create(
            user=user,
            title=self.cleaned_data['title'],
            description=self.cleaned_data.get('description', '').strip(),
            category=self.cleaned_data['category'],
            image=self.cleaned_data['image'],
            original_filename=meta.get('original_filename', ''),
            image_format=meta.get('image_format', ''),
            file_size=meta.get('file_size'),
            latitude=latitude,
            longitude=longitude,
            location_source=location_source,
            captured_at=meta.get('captured_at'),
            image_width=meta.get('width'),
            image_height=meta.get('height'),
        )


class ImageEditForm(forms.ModelForm):
    """Form for editing metadata and manual coordinates of an uploaded image."""

    class Meta:
        model = UploadedImage
        fields = ['title', 'description', 'category', 'latitude', 'longitude']
        widgets = {
            'title': forms.TextInput(attrs={'class': 'form-control'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'category': forms.Select(attrs={'class': 'form-select'}),
            'latitude': forms.NumberInput(
                attrs={
                    'class': 'form-control',
                    'step': 'any',
                    'min': '-90',
                    'max': '90',
                    'placeholder': 'Leave blank if unknown',
                }
            ),
            'longitude': forms.NumberInput(
                attrs={
                    'class': 'form-control',
                    'step': 'any',
                    'min': '-180',
                    'max': '180',
                    'placeholder': 'Leave blank if unknown',
                }
            ),
        }

    def clean_title(self):
        title = ' '.join(self.cleaned_data['title'].strip().split())
        if len(title) < 2:
            raise ValidationError('Please enter a descriptive title (at least 2 characters).')
        return title

    def clean(self):
        cleaned_data = super().clean()
        lat = cleaned_data.get('latitude')
        lon = cleaned_data.get('longitude')
        _validate_coordinate_bounds(self, lat, lon)
        return cleaned_data

    def save(self, commit=True):
        instance = super().save(commit=False)
        coords_changed = 'latitude' in self.changed_data or 'longitude' in self.changed_data

        if instance.latitude is None or instance.longitude is None:
            instance.location_source = 'NONE'
        elif coords_changed or instance.location_source == 'NONE':
            instance.location_source = 'MANUAL'

        if commit:
            instance.save()
        return instance
