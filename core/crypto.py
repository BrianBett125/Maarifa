"""Fernet encryption for ``is_secret`` settings (plan §1.4).

``is_secret`` covers tenant-level operational secrets only: a per-space
integration key, a customer-supplied SMTP password, an OAuth client secret for a
space. Those belong to a tenant and change at runtime through the admin, so they
are ``Setting`` rows, encrypted at rest.

The key is infrastructure, not data: it comes from the ``SETTINGS_ENCRYPTION_KEY``
environment variable, never from a ``Setting`` row. A missing or malformed key is
a hard failure the moment a secret is touched. We never fall back to storing
plaintext -- a silent downgrade to cleartext is worse than an outage on a config
write.
"""

import json

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings as django_settings
from django.core.exceptions import ImproperlyConfigured


class SecretDecryptionError(Exception):
    """A stored secret could not be read (wrong key or corrupt token)."""


def _encryption_keys():
    raw_list = getattr(django_settings, 'SETTINGS_ENCRYPTION_KEYS', None)
    if raw_list:
        keys = [k.strip() for k in str(raw_list).split(',') if k.strip()]
        if keys:
            return [k.encode('ascii') for k in keys]
    key = getattr(django_settings, 'SETTINGS_ENCRYPTION_KEY', None)
    if not key:
        raise ImproperlyConfigured(
            'SETTINGS_ENCRYPTION_KEY is not set, so a secret Setting cannot be '
            'read or written. Generate one with: python -c "from '
            'cryptography.fernet import Fernet; print(Fernet.generate_key()'
            '.decode())" and add it to the environment.'
        )
    return [key.encode('ascii') if isinstance(key, str) else key]


def _fernet():
    keys = _encryption_keys()
    try:
        instances = [Fernet(k) for k in keys]
    except (ValueError, TypeError) as exc:
        raise ImproperlyConfigured(
            'SETTINGS_ENCRYPTION_KEY is not a valid Fernet key.'
        ) from exc
    return instances[0] if len(instances) == 1 else MultiFernet(instances)


def rotate(token):
    """Re-encrypt a token under the primary (first) key in SETTINGS_ENCRYPTION_KEYS."""
    if not isinstance(token, str):
        raise SecretDecryptionError('secret value is not a string token')
    fernet = _fernet()
    try:
        if isinstance(fernet, MultiFernet):
            return fernet.rotate(token.encode('ascii', 'ignore')).decode('ascii')
        # Single key: validate it decrypts cleanly and re-encrypt.
        raw = fernet.decrypt(token.encode('ascii', 'ignore'))
        return fernet.encrypt(raw).decode('ascii')
    except (InvalidToken, ValueError, TypeError) as exc:
        raise SecretDecryptionError('secret value could not be rotated') from exc


def encrypt(plaintext):
    """Return a Fernet token (``str``) for any JSON-serialisable value.

    The value is JSON-encoded before encryption so that a secret can hold any
    JSON type (in practice a string) and round-trips without ambiguity.
    """
    payload = json.dumps(plaintext)
    return _fernet().encrypt(payload.encode('utf-8')).decode('ascii')


def decrypt(token):
    """Return the original value for a token produced by :func:`encrypt`.

    Raises ``SecretDecryptionError`` when the token is unreadable and
    ``ImproperlyConfigured`` when the key itself is missing or malformed --
    the two are different problems and must not be conflated.
    """
    if not isinstance(token, str):
        raise SecretDecryptionError('secret value is not a string token')
    try:
        raw = _fernet().decrypt(token.encode('ascii', 'ignore'))
    except (InvalidToken, ValueError, TypeError) as exc:
        raise SecretDecryptionError('secret value could not be decrypted') from exc
    try:
        return json.loads(raw.decode('utf-8'))
    except (ValueError, UnicodeDecodeError) as exc:
        raise SecretDecryptionError('secret value is not valid JSON') from exc
