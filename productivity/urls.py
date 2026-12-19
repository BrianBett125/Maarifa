from django.urls import path
from . import views

app_name = 'productivity'
urlpatterns = [
    path('tasks/', views.tasks, name='tasks'),
    path('tasks/<int:task_id>/edit/', views.task_edit, name='task_edit'),
    path('tasks/<int:task_id>/delete/', views.task_delete, name='task_delete'),
    path('tasks/<int:task_id>/transition/', views.task_transition, name='task_transition'),
    path('settings/calendar/', views.calendar_settings, name='calendar_settings'),
    path('settings/calendar/regenerate/', views.calendar_regenerate, name='calendar_regenerate'),
    path('pomodoro/focus/', views.pomodoro_page, name='focus'),
    path('pomodoro/', views.pomodoro_state, name='pomodoro_state'),
    path('pomodoro/start/', views.pomodoro_start, name='pomodoro_start'),
    path('pomodoro/pause/', views.pomodoro_pause, name='pomodoro_pause'),
    path('pomodoro/resume/', views.pomodoro_resume, name='pomodoro_resume'),
    path('pomodoro/stop/', views.pomodoro_stop, name='pomodoro_stop'),
    path('calendar/<str:token>.ics', views.calendar_feed, name='calendar_feed'),
]
