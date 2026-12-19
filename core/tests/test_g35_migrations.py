from importlib import import_module

import pytest

from core.models import NotificationTemplate, ScheduleConfig

pytestmark = pytest.mark.django_db


class HistoricalApps:
    def get_model(self, app_label, model_name):
        return {
            ('core', 'NotificationTemplate'): NotificationTemplate,
            ('core', 'ScheduleConfig'): ScheduleConfig,
        }[(app_label, model_name)]


def test_revision_migration_preserves_custom_template_and_custom_schedule():
    migration = import_module('core.migrations.0032_g35_revision_reminders')
    NotificationTemplate.objects.filter(key='reminder.due_review', locale='sw').delete()
    NotificationTemplate.objects.filter(key='reminder.due_review', locale='en').update(
        subject='Custom subject', body='Custom body', variables=[],
        is_active=False, description='operator edit',
    )
    ScheduleConfig.objects.filter(name='notifications.reminder_sweep').update(
        task='operator.tasks.sweep', description='operator cadence',
    )

    migration.seed(HistoricalApps(), None)
    migration.unseed(HistoricalApps(), None)

    template = NotificationTemplate.objects.get(key='reminder.due_review', locale='en')
    schedule = ScheduleConfig.objects.get(name='notifications.reminder_sweep')
    assert (template.subject, template.body, template.is_active, template.description) == (
        'Custom subject', 'Custom body', False, 'operator edit'
    )
    assert schedule.task == 'operator.tasks.sweep'
    assert schedule.description == 'operator cadence'


def test_revision_migration_seeds_active_template_and_reverses_default_task():
    migration = import_module('core.migrations.0032_g35_revision_reminders')
    NotificationTemplate.objects.filter(key='reminder.due_review').delete()
    ScheduleConfig.objects.filter(name='notifications.reminder_sweep').update(
        task='notifications.tasks.sweep_reminders',
        description='Queue opt-in, verified-email goal reminders every 15 minutes.',
    )

    migration.seed(HistoricalApps(), None)
    template = NotificationTemplate.objects.get(key='reminder.due_review', locale='en')
    schedule = ScheduleConfig.objects.get(name='notifications.reminder_sweep')
    assert template.is_active is True
    assert schedule.task == 'notifications.tasks.sweep_due_reviews'
    migration.unseed(HistoricalApps(), None)
    schedule.refresh_from_db()
    assert schedule.task == 'notifications.tasks.sweep_reminders'
