from django.conf import settings
from django.db import models


class AnalysisReport(models.Model):
    """Stores metadata for generated watershed analysis PDF reports."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='analysis_reports',
    )
    title = models.CharField(max_length=220)
    study_area = models.CharField(
        max_length=200,
        default='Phagwara, Kapurthala, Punjab, India',
    )
    selected_boundary_name = models.CharField(max_length=200, blank=True)
    total_datasets = models.PositiveIntegerField(default=0)
    total_water_bodies = models.PositiveIntegerField(default=0)
    total_drainage = models.PositiveIntegerField(default=0)
    total_photos = models.PositiveIntegerField(default=0)
    total_boundaries = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.title} ({self.created_at:%Y-%m-%d})'
