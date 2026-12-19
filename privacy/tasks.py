import logging
from uuid import uuid4

from celery import shared_task
from django.core.files.storage import default_storage
from django.utils import timezone

from .backups import create_backup, purge_old_backups
from .models import AccountDeletionRequest, PendingMediaDeletion
from .services import purge_account

logger = logging.getLogger(__name__)


@shared_task(name="privacy.tasks.create_backup")
def create_backup_task():
    try:
        archive = create_backup()
    except Exception as exc:
        from .models import BackupArchive

        BackupArchive.objects.create(
            storage_key=f"failed/{uuid4().hex}",
            status=BackupArchive.Status.FAILED,
            error_code=type(exc).__name__.lower()[:40],
        )
        logger.exception("Encrypted backup task failed")
        raise
    removed = purge_old_backups()
    return {"backup_id": archive.pk, "removed_backups": removed}


@shared_task(name="privacy.tasks.sweep_privacy")
def sweep_privacy():
    now = timezone.now()
    purged = 0
    for user_id in list(AccountDeletionRequest.objects.filter(
        scheduled_for__lte=now
    ).values_list("user_id", flat=True)):
        try:
            purged += bool(purge_account(user_id, now=now))
        except Exception:
            logger.exception("Privacy account purge failed")

    files_removed = 0
    for item in PendingMediaDeletion.objects.all()[:500]:
        try:
            default_storage.delete(item.storage_key)
            item.delete()
            files_removed += 1
        except Exception:
            PendingMediaDeletion.objects.filter(pk=item.pk).update(
                attempts=item.attempts + 1
            )
            logger.exception("Privacy media deletion failed")
    return {"accounts_purged": purged, "files_removed": files_removed}
