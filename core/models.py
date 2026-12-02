"""Database models for the configuration engine.

Phase 7a introduces ``Setting``: a typed, scoped key/value row. This model owns
the *storage* contract -- what a valid row is -- so the admin and programmatic
writers share one validation gate. ``core.config`` (Phase 7b) owns the *read*
contract: precedence, caching, and secret handling.
"""

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import models

from . import audit
from .crypto import SecretDecryptionError, decrypt, encrypt
from .values import (
    ScopeType,
    ValueType,
    normalize,
    setting_cache_key,
    validate_key,
)


class Setting(models.Model):
    """A typed, scoped, optionally secret configuration value.

    Precedence at read time is user > space > global (see ``core.config``). A
    key is unique within a scope: one global row, one row per user, one row per
    space. ``scope_id`` is the primary key of the scoped object; it is a plain
    integer rather than a foreign key because the scoped object is polymorphic
    (a ``User`` today, a ``Space`` in a later phase) and because the referenced
    model cannot be imported here without a cycle.
    """

    key = models.CharField(
        max_length=200,
        db_index=True,
        validators=[validate_key],
        help_text="Namespaced slug, for example 'search.page_size'.",
    )
    value = models.JSONField(
        help_text=(
            'The stored value. For a secret row this holds the encrypted token, '
            'never the plaintext.'
        )
    )
    value_type = models.CharField(max_length=16, choices=ValueType.choices)
    scope_type = models.CharField(
        max_length=16, choices=ScopeType.choices, default=ScopeType.GLOBAL
    )
    scope_id = models.BigIntegerField(
        null=True,
        blank=True,
        db_index=True,
        help_text='Primary key of the scoped object; empty for a global row.',
    )
    is_secret = models.BooleanField(
        default=False,
        help_text=(
            'Encrypt at rest, never return to a client and never log. For '
            'tenant-level operational secrets only.'
        ),
    )
    description = models.TextField(blank=True)
    updated_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='updated_settings',
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['key', 'scope_type', 'scope_id']
        # A key is unique per scope. Two constraints rather than one because
        # Postgres treats NULLs as distinct in a unique index, so a global row
        # (scope_id NULL) would be exempt from a plain three-column constraint.
        constraints = [
            models.UniqueConstraint(
                fields=['key', 'scope_type', 'scope_id'],
                condition=models.Q(scope_id__isnull=False),
                name='setting_unique_per_scoped_object',
            ),
            models.UniqueConstraint(
                fields=['key', 'scope_type'],
                condition=models.Q(scope_id__isnull=True),
                name='setting_unique_per_global_scope',
            ),
        ]
        indexes = [models.Index(fields=['key', 'scope_type'], name='setting_key_scope_idx')]

    def __str__(self):
        return f'{self.key} [{self.scope_label()}]'

    def scope_label(self):
        """A short human label for the scope, used by ``__str__`` and the admin."""
        if self.scope_id is None:
            return self.scope_type
        return f'{self.scope_type}:{self.scope_id}'

    def get_plain_value(self):
        """The logical value: decrypted for a secret row, raw otherwise."""
        if self.is_secret and self.value is not None:
            return decrypt(self.value)
        return self.value

    def set_plain_value(self, plain):
        """Store ``plain`` as the logical value, encrypting when secret.

        This is the only supported way to write a secret: it keeps the encoding
        rule in one place and means a caller never has to know whether the
        stored form is a token or a plain value.
        """
        self.value = encrypt(plain) if self.is_secret else plain

    def resolved_value(self):
        """The logical value normalised against ``value_type``.

        Raises ``ValueError`` when the value does not match its declared type,
        ``SecretDecryptionError`` when a secret cannot be read, and
        ``ImproperlyConfigured`` when the encryption key is missing.
        """
        return normalize(self.get_plain_value(), self.value_type)

    def clean(self):
        super().clean()
        errors = {}

        if self.scope_type == ScopeType.GLOBAL and self.scope_id is not None:
            errors['scope_id'] = 'A global setting must not have a scope_id.'
        elif self.scope_type != ScopeType.GLOBAL and self.scope_id is None:
            errors['scope_id'] = (
                f'A {self.scope_type} setting requires a scope_id.'
            )

        try:
            self.resolved_value()
        except (ValueError, SecretDecryptionError) as exc:
            errors['value'] = str(exc)

        if errors:
            raise ValidationError(errors)

    def _audit_fields(self):
        """The fields every config-write audit event carries.

        A secret's stored value is the ciphertext token, which must not be
        logged either, so a secret row reports only that it is one.
        """
        return {
            'key': self.key,
            'scope': self.scope_label(),
            'is_secret': self.is_secret,
        }

    def _invalidate_cache(self):
        cache.delete(setting_cache_key(self.key, self.scope_type, self.scope_id))

    def save(self, *args, **kwargs):
        result = super().save(*args, **kwargs)
        # Invalidate after the write so a reader racing the write cannot refill
        # the cache with the pre-write value and leave it stale for a full TTL.
        self._invalidate_cache()
        audit.emit('setting.write', **self._audit_fields())
        return result

    def delete(self, *args, **kwargs):
        fields = self._audit_fields()
        result = super().delete(*args, **kwargs)
        self._invalidate_cache()
        audit.emit('setting.delete', **fields)
        return result
