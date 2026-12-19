from celery import shared_task
from datetime import timedelta
from django.core.files.storage import default_storage
from django.db import transaction
from django.utils import timezone

from .models import ExportJob, ImportJob
from .services import build_export


@shared_task(name='portability.tasks.build_export')
def build_export_task(job_id):
    with transaction.atomic():
        try:
            job = ExportJob.objects.select_for_update().select_related('user').get(pk=job_id)
        except ExportJob.DoesNotExist:
            return
        if job.status in {ExportJob.Status.READY, ExportJob.Status.RUNNING}:
            return
        job.status = ExportJob.Status.RUNNING
        job.save(update_fields=['status'])
    try:
        build_export(job)
    except Exception as exc:  # noqa: BLE001 - task boundary records only safe error codes
        job.status = ExportJob.Status.FAILED
        job.error_code = 'export_too_large' if str(exc) == 'export_too_large' else 'export_failed'
        job.save(update_fields=['status', 'error_code'])


@shared_task(name='portability.tasks.purge_expired_files')
def purge_expired_files():
    now = timezone.now()
    removed_exports = removed_imports = 0
    expired_exports = ExportJob.objects.filter(
        status=ExportJob.Status.READY, expires_at__lte=now,
    ).exclude(file_key='')
    for job in expired_exports.iterator():
        default_storage.delete(job.file_key)
        job.file_key = ''
        job.status = ExportJob.Status.EXPIRED
        job.save(update_fields=['file_key', 'status'])
        removed_exports += 1
    stale_previews = ImportJob.objects.filter(
        status=ImportJob.Status.PREVIEW, created_at__lt=now - timedelta(days=1),
    ).exclude(source_key='')
    for job in stale_previews.iterator():
        default_storage.delete(job.source_key)
        job.source_key = ''
        job.status = ImportJob.Status.EXPIRED
        job.save(update_fields=['source_key', 'status'])
        removed_imports += 1
    return {'exports': removed_exports, 'imports': removed_imports}
