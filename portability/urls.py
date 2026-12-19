from django.urls import path

from . import views

app_name = 'portability'
urlpatterns = [
    path('exports/', views.exports_home, name='exports'),
    path('exports/status/<int:job_id>/', views.export_status, name='export_status'),
    path('exports/download/<str:token>/', views.export_download, name='export_download'),
    path('imports/', views.imports_home, name='imports'),
    path('imports/<int:job_id>/', views.import_preview, name='import_preview'),
]
