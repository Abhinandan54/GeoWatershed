import os
import uuid
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


def uploaded_image_upload_path(instance, filename):
    """Store uploaded images under a safe UUID filename scoped by user ID."""
    ext = os.path.splitext(os.path.basename(filename))[1].lower()
    if ext not in ('.jpg', '.jpeg', '.png'):
        ext = '.jpg'
    user_part = f'user_{instance.user_id}' if instance.user_id else 'anonymous'
    return os.path.join('watershed_images', user_part, f'{uuid.uuid4().hex}{ext}')


class UploadedImage(models.Model):
    """Stores a watershed field photograph along with verified GPS and image metadata."""

    CATEGORY_CHOICES = [
        ('WATER_BODIES', 'Water Bodies'),
        ('AGRICULTURAL_LAND', 'Agricultural Land'),
        ('VEGETATION', 'Vegetation'),
        ('BARREN_LAND', 'Barren Land'),
        ('SOIL_EROSION', 'Soil Erosion'),
        ('OTHER', 'Other'),
    ]

    LOCATION_SOURCE_CHOICES = [
        ('EXIF', 'Automatic (EXIF GPS)'),
        ('MANUAL', 'Manual Entry'),
        ('NONE', 'Not Available'),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='uploaded_images',
    )
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    category = models.CharField(
        max_length=32,
        choices=CATEGORY_CHOICES,
        default='OTHER',
    )
    image = models.ImageField(upload_to=uploaded_image_upload_path)
    original_filename = models.CharField(max_length=255, blank=True)
    image_format = models.CharField(max_length=20, blank=True)
    file_size = models.PositiveIntegerField(null=True, blank=True)

    latitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
        validators=[
            MinValueValidator(Decimal('-90.0')),
            MaxValueValidator(Decimal('90.0')),
        ],
    )
    longitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
        validators=[
            MinValueValidator(Decimal('-180.0')),
            MaxValueValidator(Decimal('180.0')),
        ],
    )
    location_source = models.CharField(
        max_length=10,
        choices=LOCATION_SOURCE_CHOICES,
        default='NONE',
    )

    captured_at = models.DateTimeField(null=True, blank=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    image_width = models.PositiveIntegerField(null=True, blank=True)
    image_height = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        ordering = ['-uploaded_at']

    def __str__(self):
        return f'{self.title} ({self.get_category_display()})'

    def clean(self):
        super().clean()
        has_lat = self.latitude is not None
        has_lon = self.longitude is not None
        if has_lat != has_lon:
            raise ValidationError(
                'Both latitude and longitude must be provided together.'
            )

    @property
    def has_coordinates(self):
        return self.latitude is not None and self.longitude is not None

    @property
    def dimensions_display(self):
        if self.image_width and self.image_height:
            return f'{self.image_width} x {self.image_height} px'
        return 'Unavailable'
