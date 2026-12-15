"""Scheduled maintenance jobs for learner content."""

from celery import shared_task

from .trash import purge_expired


@shared_task(ignore_result=True)
def purge_trash():
    """Purge tombstones past the configured retention period."""
    return purge_expired()
