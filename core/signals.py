"""Auth audit wiring (plan §1.4, Phase 12).

Login and logout are audited from Django's own signals rather than from the auth
views, so every path that signs a user in or out -- the login view, the admin,
``client.force_login`` in a test, a programmatic ``login()`` -- leaves the same
trace with no per-view wiring.

The receivers are registered by importing this module from ``CoreConfig.ready``.
"""

from django.contrib.auth.signals import user_logged_in, user_logged_out
from django.dispatch import receiver

from . import audit


@receiver(user_logged_in, dispatch_uid='core.audit.user_logged_in')
def audit_login(sender, request, user, **kwargs):
    audit.record(actor=user, action='auth.login', target=user.get_username())


@receiver(user_logged_out, dispatch_uid='core.audit.user_logged_out')
def audit_logout(sender, request, user, **kwargs):
    # A logout can fire with no user (an expired session, a stale cookie); there
    # is nobody to name, so there is nothing to record.
    if user is None:
        return
    audit.record(actor=user, action='auth.logout', target=user.get_username())
