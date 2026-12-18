from django.urls import path

from . import content_views, views

app_name = 'llm'

urlpatterns = [
    path('ai/status/', views.ai_status, name='status'),
    path('ai/consent/', views.ai_consent, name='consent'),
    path('ai/entries/<int:entry_id>/explain/', content_views.explain_entry, name='explain_entry'),
    path('ai/topics/<int:topic_id>/explain/', content_views.explain_topic, name='explain_topic'),
    path('ai/entries/<int:entry_id>/summarize/', content_views.summarize_entry, name='summarize_entry'),
    path('ai/entries/<int:entry_id>/summary/', content_views.summary_status, name='summary_status'),
]
