from django.urls import path

from . import views, quiz_views

app_name = 'assessment'
urlpatterns = [
    path('quizzes/', quiz_views.quizzes, name='quizzes'),
    path('quizzes/new/', quiz_views.quiz_create, name='quiz_create'),
    path('quizzes/<int:quiz_id>/', quiz_views.quiz_detail, name='quiz_detail'),
    path('quizzes/<int:quiz_id>/edit/', quiz_views.quiz_edit, name='quiz_edit'),
    path('quizzes/<int:quiz_id>/delete/', quiz_views.quiz_delete, name='quiz_delete'),
    path('quizzes/<int:quiz_id>/questions/new/', quiz_views.question_create, name='question_create'),
    path('quizzes/<int:quiz_id>/questions/<int:question_id>/edit/', quiz_views.question_edit, name='question_edit'),
    path('quizzes/<int:quiz_id>/questions/<int:question_id>/delete/', quiz_views.question_delete, name='question_delete'),
    path('quizzes/<int:quiz_id>/questions/<int:question_id>/move/<str:direction>/', quiz_views.question_move, name='question_move'),
    path('quizzes/<int:quiz_id>/attempts/start/', quiz_views.quiz_attempt_start, name='quiz_attempt_start'),
    path('quizzes/<int:quiz_id>/attempts/<int:attempt_id>/', quiz_views.quiz_take, name='quiz_take'),
    path('quizzes/<int:quiz_id>/attempts/<int:attempt_id>/answer/<int:question_id>/', quiz_views.quiz_answer, name='quiz_answer'),
    path('quizzes/<int:quiz_id>/attempts/<int:attempt_id>/submit/', quiz_views.quiz_submit, name='quiz_submit'),
    path('quizzes/<int:quiz_id>/attempts/<int:attempt_id>/result/', quiz_views.quiz_result, name='quiz_result'),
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
