from django.urls import path

from . import views

app_name = "notifications"

urlpatterns = [
    path("preferences/", views.notification_prefs, name="notification_prefs"),
    path("verify/<str:token>/", views.verify_email, name="verify_email"),
    path("unsubscribe/<str:token>/", views.unsubscribe, name="unsubscribe"),
    path("webhooks/postmark/bounce/", views.postmark_bounce, name="postmark_bounce"),
]
