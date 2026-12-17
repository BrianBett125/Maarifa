"""Scheduled analytics maintenance tasks."""

from celery import shared_task

from .aggregation import rebuild_aggregates


@shared_task(name='analytics.tasks.rollup_daily_aggregates')
def rollup_daily_aggregates():
    """Recompute stored local-day totals from the event source of truth."""
    return rebuild_aggregates()
