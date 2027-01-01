"""Project presentation for Django's built-in password flows."""

import pytest
from django.contrib.auth.models import User
from django.urls import reverse


@pytest.mark.django_db
def test_password_reset_and_change_screens_use_the_shared_design_system(client):
    login = client.get(reverse('accounts:login'))
    assert b"accounts/password_reset/" in login.content
    assert b"accounts/password/reset/" not in login.content
    assert b"id_password-help" not in login.content

    reset = client.get(reverse('accounts:password_reset'))
    assert reset.status_code == 200
    assert b'mf-auth-card' in reset.content
    assert b'email' in reset.content.lower()

    reset_done = client.get(reverse('accounts:password_reset_done'))
    assert reset_done.status_code == 200
    assert b'Check your email' in reset_done.content

    invalid_link = client.get(
        reverse(
            'accounts:password_reset_confirm',
            kwargs={'uidb64': 'invalid', 'token': 'invalid-token'},
        )
    )
    assert invalid_link.status_code == 200
    assert b'password_reset_form.html' not in invalid_link.content
    assert b'password reset link is invalid or has expired' in invalid_link.content.lower()

    complete = client.get(reverse('accounts:password_reset_complete'))
    assert complete.status_code == 200
    assert b'Password reset complete' in complete.content

    user = User.objects.create_user(username='reader', password='safe-pass-12345')
    client.force_login(user)
    change = client.get(reverse('accounts:password_change'))
    assert change.status_code == 200
    assert b'Old password' in change.content

    changed = client.get(reverse('accounts:password_change_done'))
    assert changed.status_code == 200
    assert b'Password updated' in changed.content
