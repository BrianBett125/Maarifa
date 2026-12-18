from django.urls import path

from . import views

app_name = 'llm'

urlpatterns = [
    path('ai/status/', views.ai_status, name='status'),
    path('ai/consent/', views.ai_consent, name='consent'),
]
