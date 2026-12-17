from django.urls import path
from . import views

app_name = 'paths'
urlpatterns = [
    path('', views.roadmaps, name='roadmaps'),
    path('<int:roadmap_id>/', views.roadmap, name='roadmap'),
    path('<int:roadmap_id>/schedule/', views.schedule, name='schedule'),
    path('<int:roadmap_id>/schedule/generate/', views.schedule_generate, name='schedule_generate'),
    path('schedule-items/<int:item_id>/status/', views.schedule_item_status, name='schedule_item_status'),
    path('<int:roadmap_id>/edit/', views.roadmap_edit, name='roadmap_edit'),
    path('<int:roadmap_id>/delete/', views.roadmap_delete, name='roadmap_delete'),
    path('<int:roadmap_id>/modules/', views.module_create, name='module_create'),
    path('<int:roadmap_id>/modules/reorder/', views.module_reorder, name='module_reorder'),
    path('modules/<int:module_id>/delete/', views.module_delete, name='module_delete'),
    path('modules/<int:module_id>/edit/', views.module_edit, name='module_edit'),
    path('modules/<int:module_id>/shift/', views.module_shift, name='module_shift'),
    path('modules/<int:module_id>/lessons/', views.lesson_create, name='lesson_create'),
    path('modules/<int:module_id>/lessons/reorder/', views.lesson_reorder, name='lesson_reorder'),
    path('lessons/<int:lesson_id>/edit/', views.lesson_edit, name='lesson_edit'),
    path('lessons/<int:lesson_id>/delete/', views.lesson_delete, name='lesson_delete'),
    path('lessons/<int:lesson_id>/transition/', views.lesson_transition, name='lesson_transition'),
    path('lessons/<int:lesson_id>/prerequisites/', views.prerequisite_set, name='prerequisite_set'),
    path('prerequisites/<int:edge_id>/delete/', views.prerequisite_delete, name='prerequisite_delete'),
    path('lessons/<int:lesson_id>/move/', views.lesson_move, name='lesson_move'),
    path('lessons/<int:lesson_id>/shift/', views.lesson_shift, name='lesson_shift'),
]
