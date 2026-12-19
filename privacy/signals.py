from django.contrib.auth.signals import user_logged_in
from django.dispatch import receiver
from django.utils import timezone


@receiver(user_logged_in, dispatch_uid="privacy.cancel_deletion_on_login")
def cancel_deletion_on_login(sender, request, user, **kwargs):
    if request is not None:
        request.session["privacy_recent_auth"] = timezone.now().timestamp()
    from .services import cancel_account_deletion

    cancel_account_deletion(user, reason="login")
