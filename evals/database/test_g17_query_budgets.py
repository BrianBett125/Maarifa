"""10k-entry G1.7 latency targets and PostgreSQL index evidence."""

from pathlib import Path
from time import perf_counter

import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.db import connection
from django.test import Client, override_settings
from django.urls import reverse

from core.models import FeatureFlag
from learning_logs import trash as trash_service
from learning_logs.models import Entry, Topic

pytestmark = [pytest.mark.django_db, pytest.mark.eval]


def _p95(samples):
    return sorted(samples)[int(len(samples) * 0.95) - 1]


def _measure(client, url, params=None, *, repeats=30):
    samples = []
    for _ in range(repeats):
        started = perf_counter()
        response = client.get(url, params or {})
        samples.append((perf_counter() - started) * 1000)
        assert response.status_code == 200
    return _p95(samples)


def test_g17_10k_dataset_latency_and_trash_index_plans():
    with override_settings(DEBUG=True):
        call_command(
            'seed_demo', username='g17-query-eval', topics=100,
            entries_per_topic=100, verbosity=0,
        )
    from django.contrib.auth.models import User

    user = User.objects.get(username='g17-query-eval')
    topic_ids = list(Topic.objects.filter(owner=user).order_by('pk').values_list('pk', flat=True))
    for topic_id in topic_ids[:10]:
        topic = Topic.all_objects.get(pk=topic_id)
        trash_service.soft_delete_topic(topic, user)
    for key in ('search', 'command_palette', 'trash'):
        FeatureFlag.objects.update_or_create(
            key=key, defaults={'enabled': True, 'rollout': {}},
        )
    cache.clear()
    client = Client()
    client.force_login(user)

    topic_url = reverse('learning_logs:topic', args=[topic_ids[-1]])
    search_url = reverse('search:results')
    for url, params in (
        (reverse('learning_logs:topics'), {}),
        (topic_url, {}),
        (search_url, {'q': 'demo entry'}),
        (reverse('learning_logs:trash'), {}),
    ):
        assert client.get(url, params).status_code == 200  # warm caches and connections

    topic_p95 = _measure(client, reverse('learning_logs:topics'))
    detail_p95 = _measure(client, topic_url)
    search_p95 = _measure(client, search_url, {'q': 'demo entry'})
    print(
        f'G1.7 p95 ms: topics={topic_p95:.1f}, '
        f'topic_detail={detail_p95:.1f}, search={search_p95:.1f}'
    )
    assert topic_p95 < 150, f'topics p95 {topic_p95:.1f} ms exceeds 150 ms'
    assert detail_p95 < 200, f'topic detail p95 {detail_p95:.1f} ms exceeds 200 ms'
    assert search_p95 < 300, f'search p95 {search_p95:.1f} ms exceeds 300 ms'

    with connection.cursor() as cursor:
        cursor.execute('ANALYZE learning_logs_topic')
        cursor.execute('ANALYZE learning_logs_entry')
    topic_plan = Topic.all_objects.filter(
        owner=user, deleted_at__isnull=False,
    ).order_by('-deleted_at', '-pk').explain(analyze=True, buffers=True)
    entry_plan = Entry.all_objects.filter(
        topic__owner=user, deleted_at__isnull=False,
    ).order_by('-deleted_at', '-pk').explain(analyze=True, buffers=True)
    Path('/tmp/maarifa-g17-query-plans.txt').write_text(
        'Topic trash\n' + topic_plan + '\n\nEntry trash\n' + entry_plan + '\n',
        encoding='utf-8',
    )
    assert 'entry_trash_topic_date_idx' in entry_plan, entry_plan
