from django.urls import path

from . import views

app_name = 'imagery'

urlpatterns = [
    path('', views.gallery_view, name='gallery'),
    path('upload/', views.upload_image_view, name='upload'),
    path('extract-exif/', views.extract_exif_preview_view, name='extract_exif'),
    path('<int:pk>/', views.image_detail_view, name='detail'),
    path('<int:pk>/edit/', views.image_edit_view, name='edit'),
    path('<int:pk>/delete/', views.image_delete_view, name='delete'),
]
