from django.urls import path

from . import views

app_name = "privacy"
urlpatterns = [
    path("privacy/", views.privacy_page, name="privacy"),
    path("privacy/delete/", views.delete_account_request, name="delete_account_request"),
    path("privacy/cancel-deletion/", views.delete_account_cancel, name="delete_account_cancel"),
]
