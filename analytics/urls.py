from django.urls import path

from . import views

app_name = 'analytics'

urlpatterns = [
    path('beacon/', views.beacon, name='beacon'),
    path('tracking/', views.set_tracking, name='set_tracking'),
    path('goals/', views.goals, name='goals'),
    path('goals/<int:goal_id>/toggle/', views.goal_toggle, name='goal_toggle'),
    path('goals/<int:goal_id>/delete/', views.goal_delete, name='goal_delete'),
    path('milestones/<int:milestone_id>/seen/', views.milestone_seen, name='milestone_seen'),
]
