import os
import uuid

from django.conf import settings
from django.db import models


def geospatial_dataset_upload_path(instance, filename):
    """Store normalized WGS84 GeoJSON files under a safe UUID filename scoped by user."""
    ext = os.path.splitext(os.path.basename(filename))[1].lower()
    if ext not in ('.geojson', '.json'):
        ext = '.geojson'
    user_part = f'user_{instance.user_id}' if instance.user_id else 'anonymous'
    return os.path.join('geospatial_datasets', user_part, f'{uuid.uuid4().hex}{ext}')


def geospatial_source_upload_path(instance, filename):
    """Preserve original pre-reprojection GeoJSON files separately by user."""
    ext = os.path.splitext(os.path.basename(filename))[1].lower()
    if ext not in ('.geojson', '.json'):
        ext = '.geojson'
    user_part = f'user_{instance.user_id}' if instance.user_id else 'anonymous'
    return os.path.join('geospatial_datasets', 'sources', user_part, f'{uuid.uuid4().hex}{ext}')


class GeospatialDataset(models.Model):
    """Stores a user-uploaded GeoJSON dataset for watershed geospatial visualization."""

    CATEGORY_CHOICES = [
        ('WATER_BODIES', 'Water Bodies'),
        ('AGRICULTURAL_LAND', 'Agricultural Land'),
        ('VEGETATION', 'Vegetation'),
        ('BARREN_LAND', 'Barren Land'),
        ('WATERSHED_BOUNDARIES', 'Watershed Boundaries'),
        ('DRAINAGE_NETWORK', 'Drainage Network'),
        ('OTHER', 'Other'),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='geospatial_datasets',
    )
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    category = models.CharField(
        max_length=32,
        choices=CATEGORY_CHOICES,
        default='OTHER',
    )
    file = models.FileField(upload_to=geospatial_dataset_upload_path)
    source_file = models.FileField(
        upload_to=geospatial_source_upload_path,
        blank=True,
        null=True,
    )
    source_crs = models.CharField(max_length=120, blank=True, default='EPSG:4326')
    original_filename = models.CharField(max_length=255, blank=True)
    file_size = models.PositiveIntegerField(null=True, blank=True)
    feature_count = models.PositiveIntegerField(default=0)
    geometry_types = models.CharField(max_length=200, blank=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-uploaded_at']

    def __str__(self):
        return f'{self.name} ({self.get_category_display()})'
