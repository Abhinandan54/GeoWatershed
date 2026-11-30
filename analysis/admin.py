from django.contrib import admin

from .models import AnalysisReport


@admin.register(AnalysisReport)
class AnalysisReportAdmin(admin.ModelAdmin):
    list_display = (
        'title',
        'user',
        'study_area',
        'total_datasets',
        'total_water_bodies',
        'total_drainage',
        'total_photos',
        'created_at',
    )
    list_filter = ('created_at',)
    search_fields = ('title', 'study_area', 'selected_boundary_name', 'user__username')
    readonly_fields = ('created_at',)
