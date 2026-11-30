from django.urls import path

from . import views

app_name = 'core'

urlpatterns = [
    path('', views.home, name='home'),
    path('dashboard/', views.dashboard, name='dashboard'),
    path('modules/<slug:module_slug>/', views.module_placeholder, name='module_placeholder'),
]
