"""Scheduled maintenance jobs for learner content."""

import hashlib
import io
import logging
import os
import string
import zipfile
import warnings
from datetime import timedelta

import puremagic
from PIL import Image, ImageOps, UnidentifiedImageError
from celery import shared_task
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import connection, transaction
from django.utils import timezone
from core.config import allowed_media_types, max_upload_bytes
from core.models import Setting
from .models import Attachment

from .trash import purge_expired


@shared_task(ignore_result=True)
def purge_trash():
    """Purge tombstones past the configured retention period."""
    return purge_expired()


logger = logging.getLogger(__name__)


def sniff_content_type(data, attachment):
    """Return a conservative media type, including plain text without magic."""
    try:
        detected = puremagic.from_string(data, mime=True)
    except puremagic.PureError:
        try:
            decoded = data.decode('utf-8')
        except UnicodeDecodeError:
            return 'application/octet-stream'
        if any(char not in string.printable and char not in '\r\n\t' for char in decoded):
            return 'application/octet-stream'
        detected = 'text/plain'
    if detected == 'application/vnd.openxmlformats-officedocument.wordprocessingml.document':
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                info = archive.getinfo('mimetype')
                if info.file_size <= 128 and archive.read(info) == b'application/vnd.oasis.opendocument.text':
                    detected = 'application/vnd.oasis.opendocument.text'
        except (OSError, zipfile.BadZipFile, KeyError):
            pass
    # Markdown is plain UTF-8 text; the extension is only used to distinguish
    # the two allowed text formats after signature inspection finds no magic.
    if detected == 'text/plain' and attachment.content_type == 'text/markdown' and os.path.splitext(attachment.original_name)[1].lower() in {'.md', '.markdown'}:
        detected = 'text/markdown'
    # Legacy Word documents share the OLE container signature with other Office
    # files. The declared type and the configured allow-list narrow this case.
    if detected == 'application/x-ole-storage' and attachment.content_type == 'application/msword':
        detected = 'application/msword'
    return detected


@shared_task(bind=True, max_retries=3, default_retry_delay=30, ignore_result=True)
def scan_attachment(self, attachment_id):
    """Inspect bytes, quarantine mismatches, and make safe files available."""
    try:
        attachment = Attachment.objects.select_related('entry__topic').get(pk=attachment_id)
        if attachment.status != Attachment.STATUS_PENDING:
            return
        with attachment.file.open('rb') as source:
            data = source.read(max_upload_bytes() + 1)
        if len(data) > max_upload_bytes() or len(data) != attachment.size:
            attachment.status = Attachment.STATUS_QUARANTINED
            attachment.scan_verdict = 'size_mismatch'
            attachment.save(update_fields=['status', 'scan_verdict'])
            return
        actual = sniff_content_type(data, attachment)
        if actual not in allowed_media_types() or actual != attachment.content_type:
            attachment.status = Attachment.STATUS_QUARANTINED
            attachment.scan_verdict = f'mime_mismatch:{actual}'
            attachment.save(update_fields=['status', 'scan_verdict'])
            return
        attachment.checksum = hashlib.sha256(data).hexdigest()
        delete_after_save = []
        if actual.startswith('image/'):
            try:
                image = Image.open(io.BytesIO(data))
                if image.width * image.height > 40_000_000:
                    raise Image.DecompressionBombError('image exceeds the 40 megapixel processing limit')
                with warnings.catch_warnings():
                    warnings.simplefilter('error', Image.DecompressionBombWarning)
                    image.load()
            except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
                attachment.status = Attachment.STATUS_REJECTED
                attachment.scan_verdict = 'invalid_image'
                attachment.save(update_fields=['status', 'scan_verdict', 'checksum'])
                return
            fmt = image.format or 'PNG'
            image = ImageOps.exif_transpose(image)
            attachment.width, attachment.height = image.size
            sanitized = io.BytesIO()
            image.save(sanitized, format=fmt, exif=b'')
            old_name = attachment.file.name
            clean_name = default_storage.save(old_name + '.clean', ContentFile(sanitized.getvalue()))
            delete_after_save.append(old_name)
            attachment.file.name = clean_name
            data = sanitized.getvalue()
            attachment.size = len(data)
            attachment.checksum = hashlib.sha256(data).hexdigest()
            image = image.convert('RGB')
            sizes = Setting.objects.filter(key='media.thumbnail_sizes').values_list('value', flat=True).first() or {'small': 256, 'medium': 1024}
            thumbs = {}
            for name, bound in sizes.items():
                thumb = image.copy()
                thumb.thumbnail((int(bound), int(bound)))
                stream = io.BytesIO()
                thumb.save(stream, format='JPEG', quality=85, optimize=True, exif=b'')
                path = f'attachments/thumbnails/{attachment.pk}/{name}.jpg'
                stored = default_storage.save(path, ContentFile(stream.getvalue()))
                thumbs[name] = stored
        else:
            thumbs = {}
        attachment.thumbnails = thumbs
        attachment.status = Attachment.STATUS_READY
        attachment.scan_verdict = 'clean'
        with transaction.atomic():
            if connection.vendor == 'postgresql':
                owner_id = attachment.entry.topic.owner_id
                with connection.cursor() as cursor:
                    cursor.execute('SELECT pg_advisory_xact_lock(%s, %s)', [72519, owner_id])
            duplicate = Attachment.objects.filter(
                entry__topic__owner_id=attachment.entry.topic.owner_id,
                checksum=attachment.checksum,
                status=Attachment.STATUS_READY,
            ).exclude(pk=attachment.pk).first()
            if duplicate:
                old_name = attachment.file.name
                attachment.file.name = duplicate.file.name
                if old_name != duplicate.file.name:
                    delete_after_save.append(old_name)
                attachment.scan_verdict = 'clean; duplicate object reused'
            attachment.save(update_fields=['file', 'size', 'checksum', 'width', 'height', 'thumbnails', 'status', 'scan_verdict'])
            for name in delete_after_save:
                transaction.on_commit(lambda stored_name=name: default_storage.delete(stored_name))
    except Attachment.DoesNotExist:
        return
    except Exception as exc:
        logger.exception('Attachment scan failed for %s', attachment_id)
        raise self.retry(exc=exc)


@shared_task(ignore_result=True)
def sweep_pending_attachments():
    """Delete pending uploads abandoned for at least 24 hours."""
    expired = Attachment.objects.filter(status=Attachment.STATUS_PENDING, uploaded_at__lt=timezone.now() - timedelta(hours=24))
    count = 0
    for attachment in expired.iterator():
        attachment.file.delete(save=False)
        attachment.delete()
        count += 1
    return count
