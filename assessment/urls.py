from django.urls import path

from . import views

app_name = 'assessment'
urlpatterns = [
    path('review/', views.review, name='review'),
    path('review/start/', views.review_start, name='review_start'),
    path('review/<int:session_id>/exit/', views.review_finish, name='review_finish'),
    path('review/due-count/', views.due_count, name='due_count'),
    path('review/<int:session_id>/', views.review_card, name='review_card'),
    path('review/<int:session_id>/grade/<int:card_id>/', views.review_grade, name='review_grade'),
    path('review/<int:session_id>/undo/<uuid:token>/', views.review_undo, name='review_undo'),
    path('review/<int:session_id>/summary/', views.review_summary, name='review_summary'),
    path('', views.decks, name='decks'),
    path('<int:deck_id>/', views.deck, name='deck'),
    path('<int:deck_id>/edit/', views.deck_edit, name='deck_edit'),
    path('<int:deck_id>/delete/', views.deck_delete, name='deck_delete'),
    path('<int:deck_id>/cards/new/', views.card_create, name='card_create'),
    path('cards/<int:card_id>/edit/', views.card_edit, name='card_edit'),
    path('cards/<int:card_id>/suspend/', views.card_suspend, name='card_suspend'),
    path('cards/<int:card_id>/bury/', views.card_bury, name='card_bury'),
    path('cards/<int:card_id>/delete/', views.card_delete, name='card_delete'),
    path('cards/from-entry/<int:entry_id>/', views.card_from_selection, name='card_from_selection'),
]
