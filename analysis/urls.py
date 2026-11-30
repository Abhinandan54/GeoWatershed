from django.urls import path

from . import views

app_name = 'analysis'

urlpatterns = [
    path('', views.watershed_analysis_view, name='watershed_analysis'),
    path('overlay/<str:category>/', views.overlay_geojson_view, name='overlay_geojson'),
    path('reports/', views.reports_dashboard_view, name='reports'),
    path('reports/pdf/', views.export_pdf_report_view, name='export_pdf'),
    path('reports/csv/', views.export_csv_view, name='export_csv'),
    path('reports/geojson/', views.export_geojson_view, name='export_geojson'),
    path('reports/<int:pk>/delete/', views.delete_report_view, name='delete_report'),
    path('reports/print-map/', views.print_map_report_view, name='print_map'),
]
