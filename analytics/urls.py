from django.urls import path

from . import views

app_name = 'analytics'

urlpatterns = [
    path('beacon/', views.beacon, name='beacon'),
    path('tracking/', views.set_tracking, name='set_tracking'),
]
