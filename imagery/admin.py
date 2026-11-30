from django.contrib import admin

from .models import UploadedImage


@admin.register(UploadedImage)
class UploadedImageAdmin(admin.ModelAdmin):
    list_display = (
        'title',
        'user',
        'category',
        'latitude',
        'longitude',
        'location_source',
        'uploaded_at',
    )
    list_filter = ('category', 'location_source', 'uploaded_at')
    search_fields = ('title', 'description', 'user__username')
    readonly_fields = ('uploaded_at', 'updated_at', 'image_width', 'image_height', 'image_format', 'file_size')
