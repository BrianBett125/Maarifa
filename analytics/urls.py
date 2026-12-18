from django.urls import path
from . import views

app_name = 'analytics'
urlpatterns = [
    path('retention/', views.retention, name='retention'),
    path('retention/weak-topics/', views.weak_topics, name='weak_topics'),
    path('beacon/', views.beacon, name='beacon'),
    path('tracking/', views.set_tracking, name='set_tracking'),
    path('goals/', views.goals, name='goals'),
    path('goals/<int:goal_id>/toggle/', views.goal_toggle, name='goal_toggle'),
    path('goals/<int:goal_id>/delete/', views.goal_delete, name='goal_delete'),
    path('milestones/<int:milestone_id>/seen/', views.milestone_seen, name='milestone_seen'),
    path('reports/', views.reports, name='reports'),
    path('reports/<int:report_id>/', views.report_detail, name='report'),
    path('health/ready/', views.health_ready, name='health_ready'),
    path('metrics/', views.metrics, name='metrics'),
    path('system-status/', views.system_status, name='system_status'),
]
