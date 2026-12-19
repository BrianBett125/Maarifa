from django.urls import path
from . import views

app_name = 'offline'
urlpatterns = [
    path('manifest.webmanifest', views.manifest, name='manifest'),
    path('sw.js', views.service_worker, name='service_worker'),
    path('sync/', views.sync, name='sync'),
    path('offline/', views.offline_shell, name='shell'),
    path('offline/conflicts/', views.conflicts, name='conflicts'),
]
