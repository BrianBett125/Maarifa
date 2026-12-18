"""Deterministic source hashing and bounded summary request coordination."""

import hashlib
import json
from uuid import uuid4

from django.db import transaction
from learning_logs.models import Entry

from core.config import settings as app_settings

from .models import Summary

DEFAULT_SUMMARY_MAX_WORDS = 150


def entry_content_hash(entry):
    material = json.dumps([entry.title, entry.body_markdown], ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(material.encode('utf-8')).hexdigest()


def summary_max_words(user):
    try:
        value = int(app_settings.get('ai.summary_max_words', scope=user, default=DEFAULT_SUMMARY_MAX_WORDS))
    except (TypeError, ValueError, OverflowError):
        value = DEFAULT_SUMMARY_MAX_WORDS
    return max(1, min(value, 2000))


def context_max_chars(user):
    try:
        value = int(app_settings.get('ai.context_max_chars', scope=user, default=12_000))
    except (TypeError, ValueError, OverflowError):
        value = 12_000
    return max(1, min(value, 12_000))


def request_summary(entry, *, retry_failed=False):
    """Return the current request, queueing at most one generation per hash."""
    from .tasks import generate_entry_summary

    with transaction.atomic():
        # Lock the source row so simultaneous first requests serialize even
        # before the one-to-one Summary row exists.
        locked_entry = Entry.objects.select_for_update().get(pk=entry.pk)
        digest = entry_content_hash(locked_entry)
        summary = Summary.objects.select_for_update().filter(entry=locked_entry).first()
        if summary and summary.content_hash == digest:
            if summary.status in {'pending', 'ready'}:
                return summary
            if summary.status == 'failed' and not retry_failed:
                return summary
        request_id = uuid4()
        if summary is None:
            summary = Summary.objects.create(
                entry=locked_entry, content_hash=digest, request_id=request_id,
                status='pending', text='', key_points=[],
            )
        else:
            summary.content_hash = digest
            summary.request_id = request_id
            summary.status = 'pending'
            summary.text = ''
            summary.key_points = []
            summary.error_code = ''
            summary.save()
        transaction.on_commit(lambda: generate_entry_summary.delay(
            locked_entry.pk, locked_entry.topic.owner_id, digest, str(request_id),
        ))
        return summary
