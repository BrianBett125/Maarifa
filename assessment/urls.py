from django.urls import path

from . import views

app_name = 'assessment'
urlpatterns = [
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
