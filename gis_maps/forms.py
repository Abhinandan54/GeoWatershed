import json

from django import forms
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile

from .geojson_utils import get_max_geojson_size_bytes, validate_and_parse_geojson
from .models import GeospatialDataset


class GeospatialDatasetUploadForm(forms.Form):
    """Validates and stores user-uploaded GeoJSON datasets."""

    name = forms.CharField(
        label='Dataset Name',
        max_length=200,
        widget=forms.TextInput(
            attrs={
                'class': 'form-control',
                'placeholder': 'e.g. Sub-Watershed Boundary Layer',
            }
        ),
    )
    category = forms.ChoiceField(
        label='Dataset Category',
        choices=GeospatialDataset.CATEGORY_CHOICES,
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    description = forms.CharField(
        label='Description',
        required=False,
        widget=forms.Textarea(
            attrs={
                'class': 'form-control',
                'rows': 2,
                'placeholder': 'Describe dataset source, survey year, or feature attributes...',
            }
        ),
    )
    file = forms.FileField(
        label='GeoJSON File',
        help_text='Maximum dataset upload size is 50 MB.',
        widget=forms.ClearableFileInput(
            attrs={
                'class': 'form-control',
                'accept': '.geojson,.json,application/geo+json,application/json',
            }
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.parsed_geojson = None
        max_bytes = get_max_geojson_size_bytes()
        max_mb = max_bytes / (1024 * 1024)
        mb_label = int(max_mb) if max_mb.is_integer() else round(max_mb, 1)
        self.fields['file'].help_text = f'Maximum dataset upload size is {mb_label} MB.'
        self.fields['file'].widget.attrs['data-max-bytes'] = str(max_bytes)

    def clean_name(self):
        name = ' '.join(self.cleaned_data['name'].strip().split())
        if len(name) < 2:
            raise ValidationError('Please enter a dataset name (at least 2 characters).')
        return name

    def clean_file(self):
        uploaded_file = self.cleaned_data.get('file')
        self.parsed_geojson = validate_and_parse_geojson(uploaded_file)
        return uploaded_file

    def save(self, user):
        parsed = self.parsed_geojson or {}
        uploaded_file = self.cleaned_data['file']
        was_reprojected = bool(parsed.get('was_reprojected'))
        source_crs = parsed.get('source_crs', 'EPSG:4326')

        if was_reprojected:
            normalized_bytes = json.dumps(
                parsed['feature_collection'], separators=(',', ':')
            ).encode('utf-8')
            normalized_file = ContentFile(
                normalized_bytes,
                name=parsed.get('original_filename') or 'normalized.geojson',
            )
            return GeospatialDataset.objects.create(
                user=user,
                name=self.cleaned_data['name'],
                description=self.cleaned_data.get('description', '').strip(),
                category=self.cleaned_data['category'],
                file=normalized_file,
                source_file=uploaded_file,
                source_crs=source_crs,
                original_filename=parsed.get('original_filename', ''),
                file_size=len(normalized_bytes),
                feature_count=parsed.get('feature_count', 0),
                geometry_types=', '.join(parsed.get('geometry_types', []))[:200],
            )

        return GeospatialDataset.objects.create(
            user=user,
            name=self.cleaned_data['name'],
            description=self.cleaned_data.get('description', '').strip(),
            category=self.cleaned_data['category'],
            file=uploaded_file,
            source_crs=source_crs,
            original_filename=parsed.get('original_filename', ''),
            file_size=parsed.get('file_size'),
            feature_count=parsed.get('feature_count', 0),
            geometry_types=', '.join(parsed.get('geometry_types', []))[:200],
        )
