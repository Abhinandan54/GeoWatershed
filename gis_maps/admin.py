from django.contrib import admin

from .models import GeospatialDataset


@admin.register(GeospatialDataset)
class GeospatialDatasetAdmin(admin.ModelAdmin):
    list_display = (
        'name',
        'user',
        'category',
        'source_crs',
        'feature_count',
        'geometry_types',
        'uploaded_at',
    )
    list_filter = ('category', 'uploaded_at')
    search_fields = ('name', 'description', 'user__username')
    readonly_fields = ('uploaded_at', 'updated_at', 'file_size', 'feature_count', 'geometry_types')
