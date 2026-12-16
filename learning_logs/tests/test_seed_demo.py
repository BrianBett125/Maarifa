"""G1.7 management command is dev-only and idempotent."""

import pytest
from django.contrib.auth.models import User
from django.core.management import call_command, CommandError
from django.test import override_settings

from learning_logs.models import Entry, Topic
from search.models import SearchDocument

pytestmark = pytest.mark.django_db


def test_seed_demo_is_repeatable_and_indexes_its_entries(capsys):
    with override_settings(DEBUG=True):
        call_command('seed_demo', username='g17-demo', topics=2, entries_per_topic=2)
        call_command('seed_demo', username='g17-demo', topics=2, entries_per_topic=2)

    user = User.objects.get(username='g17-demo')
    assert Topic.objects.filter(owner=user).count() == 2
    assert Entry.objects.filter(topic__owner=user).count() == 4
    assert SearchDocument.objects.filter(owner=user).count() == 4
    assert '0 topics and 0 entries created' in capsys.readouterr().out


def test_seed_demo_refuses_to_run_when_debug_is_disabled():
    with override_settings(DEBUG=False), pytest.raises(CommandError, match='DEBUG=True'):
        call_command('seed_demo', username='g17-production-guard')

    assert not User.objects.filter(username='g17-production-guard').exists()
