from django.urls import path

from . import views

app_name = 'gis_maps'

urlpatterns = [
    path('', views.interactive_map_view, name='interactive_map'),
    path('markers/', views.markers_json_view, name='markers_json'),
    path('visualization/', views.geospatial_visualization_view, name='visualization'),
    path('datasets/<int:pk>/delete/', views.dataset_delete_view, name='dataset_delete'),
    path('datasets/<int:pk>/geojson/', views.dataset_geojson_view, name='dataset_geojson'),
]
