"""Data inventory, re-authentication, and delayed account erasure."""

from __future__ import annotations

from datetime import timedelta

from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from core import audit
from core.models import Setting
from core.values import ScopeType, setting_cache_key
from learning_logs.models import Attachment
from learning_logs.models import Entry, EntryVersion
from portability.models import ExportJob, ImportJob

from .models import AccountDeletionRequest, PendingMediaDeletion


def deletion_grace_days() -> int:
    from core.config import settings as app_settings

    try:
        return max(1, min(90, int(app_settings.get("privacy.deletion_grace_days", default=14))))
    except (TypeError, ValueError):
        return 14


def collect_user_storage_keys(user) -> set[str]:
    attachments = Attachment.objects.filter(entry__topic__owner=user).only(
        "file", "thumbnails"
    )
    keys = set()
    for attachment in attachments.iterator():
        if attachment.file:
            keys.add(attachment.file.name)
        if isinstance(attachment.thumbnails, dict):
            keys.update(
                value for value in attachment.thumbnails.values()
                if isinstance(value, str) and value
            )
    keys.update(
        ExportJob.objects.filter(user=user).exclude(file_key="").values_list("file_key", flat=True)
    )
    keys.update(
        ImportJob.objects.filter(user=user).exclude(source_key="").values_list("source_key", flat=True)
    )
    return {key for key in keys if key}


def inventory_for(user) -> list[dict]:
    """Describe the user's actual rows, derived from model relationships."""
    groups = {
        "Account and security": {"account", "socialaccount", "mfa", "usersessions", "api", "core", "auth"},
        "Learning content": {"learning_logs", "paths", "assessment", "search"},
        "Learning activity": {"analytics"},
        "AI preferences and usage": {"llm_gateway"},
        "Notifications and data portability": {"notifications", "portability", "offline"},
        "Account settings": set(),
    }
    counts = {name: 0 for name in groups}
    for relation in user._meta.related_objects:
        model = relation.related_model
        field = relation.field
        if relation.one_to_one or relation.one_to_many:
            app_label = model._meta.app_label
            for group, apps_in_group in groups.items():
                if app_label in apps_in_group:
                    counts[group] += model._base_manager.filter(
                        **{field.name: user}
                    ).count()
                    break
    counts["Account settings"] = Setting.objects.filter(
        scope_type=ScopeType.USER, scope_id=user.pk
    ).count()
    counts["Learning content"] += Entry.objects.filter(topic__owner=user).count()
    counts["Learning content"] += EntryVersion.objects.filter(
        entry__topic__owner=user
    ).count()
    counts["Learning content"] += Attachment.objects.filter(
        entry__topic__owner=user
    ).count()
    counts["Attachments and transfer files"] = len(collect_user_storage_keys(user))
    return [
        {"name": name, "count": count}
        for name, count in counts.items()
    ]


def reauthentication_error(user, *, password="", code="", session_auth_at=None, now=None):
    """Return an error unless a password, MFA code, or recent provider login proves control."""
    now = now or timezone.now()
    verified = False
    if user.has_usable_password():
        verified = bool(password and user.check_password(password))
    elif session_auth_at:
        try:
            verified = now.timestamp() - float(session_auth_at) <= 10 * 60
        except (TypeError, ValueError):
            verified = False

    try:
        from allauth.mfa.models import Authenticator

        totp = Authenticator.objects.filter(
            user=user, type=Authenticator.Type.TOTP
        ).first()
        if totp:
            verified = verified and bool(code and totp.validate_code(code))
    except (ImportError, AttributeError):
        pass
    return None if verified else "Enter your current password and authenticator code to continue."


@transaction.atomic
def schedule_account_deletion(user, *, now=None):
    now = now or timezone.now()
    request, created = AccountDeletionRequest.objects.get_or_create(
        user=user,
        defaults={"requested_at": now, "scheduled_for": now + timedelta(days=deletion_grace_days())},
    )
    if created:
        audit.record(
            actor=user,
            action="privacy.account_deletion_requested",
            target="account_deletion",
            after={"scheduled_for": request.scheduled_for.isoformat()},
        )
    return request, created


@transaction.atomic
def cancel_account_deletion(user, *, reason="user") -> bool:
    request = AccountDeletionRequest.objects.select_for_update().filter(
        user=user, scheduled_for__gt=timezone.now()
    ).first()
    if not request:
        return False
    request.delete()
    audit.record(
        actor=user,
        action="privacy.account_deletion_cancelled",
        target="account_deletion",
        after={"reason": reason},
    )
    return True


@transaction.atomic
def purge_account(user_id: int, *, now=None) -> bool:
    """Purge a due account, its protected analytics rows, and all user data."""
    now = now or timezone.now()
    try:
        request = AccountDeletionRequest.objects.select_for_update().select_related("user").get(
            user_id=user_id, scheduled_for__lte=now
        )
    except AccountDeletionRequest.DoesNotExist:
        return False
    user = request.user
    for key in collect_user_storage_keys(user):
        PendingMediaDeletion.objects.get_or_create(storage_key=key)

    # Scope IDs are polymorphic integers, not foreign keys, so remove them first.
    setting_rows = list(Setting.objects.filter(
        scope_type=ScopeType.USER, scope_id=user.pk
    ).values_list("key", "scope_type", "scope_id"))
    for key, scope_type, scope_id in setting_rows:
        cache.delete(setting_cache_key(key, scope_type, scope_id))
    Setting.objects.filter(scope_type=ScopeType.USER, scope_id=user.pk).delete()

    from analytics.privacy import delete_user_data

    delete_user_data(user)
    audit.anonymize_user_records(user)
    old_id = user.pk
    user.delete()
    # Preserve one non-identifying evidence row; do not attach the deleted actor.
    from core.models import AuditRecord

    AuditRecord.objects.create(
        actor=None,
        action="privacy.account_purged",
        target="",
        before=None,
        after={"account_deleted": True},
        request_id="",
    )
    cache.delete_many([
        f"user:{old_id}:permissions",
        f"user:{old_id}:preferences",
        f"analytics:user:{old_id}",
    ])
    return True
