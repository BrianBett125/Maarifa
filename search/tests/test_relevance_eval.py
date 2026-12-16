"""Search relevance and latency gate over a repeatable 10k-entry corpus."""
from time import perf_counter

import pytest
from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.contrib.postgres.search import SearchVector
from django.db import connection
from django.core.cache import cache
from django.test import Client
from django.urls import reverse

from core.models import FeatureFlag
from core.rbac import assign_owner_role
from django.db.models import F

from learning_logs.models import Entry, Topic
from search.models import SearchDocument
from search.services import search_documents

pytestmark = [pytest.mark.django_db, pytest.mark.eval]


def test_swahili_typo_relevance_and_search_budgets():
    user = User.objects.create_user(username='search-eval')
    assign_owner_role(user)
    topic = Topic.objects.create(owner=user, text='Kiswahili')
    entries = [Entry(topic=topic, title=f'Note {i}', body_markdown=(
        'Elimu ya mazingira ni muhimu kwa jamii ya Kiswahili.' if i == 0
        else f'general research note about subject {i} and useful facts'
    )) for i in range(10_000)]
    Entry.objects.bulk_create(entries, batch_size=500)
    Entry.objects.filter(topic=topic).update(body_html=F('body_markdown'))
    entries = Entry.objects.filter(topic=topic).order_by('pk').only('pk', 'title', 'body_html', 'updated_at')
    ct = ContentType.objects.get_for_model(Entry)
    SearchDocument.objects.bulk_create([
        SearchDocument(owner=user, content_type=ct, object_id=entry.pk,
                       title=entry.title or topic.text, body_text=entry.body_html,
                       updated_at=entry.updated_at)
        for entry in entries.iterator(chunk_size=500)
    ], batch_size=500)
    SearchDocument.objects.filter(owner=user).update(tsv=SearchVector('title', 'body_text', config='simple'))
    with connection.cursor() as cursor:
        cursor.execute('ANALYZE search_searchdocument')
        cursor.execute('ANALYZE learning_logs_entry')

    target_id = entries.first().pk
    for query in ('mazingira', 'mazingra'):
        ids = list(search_documents(user, query).values_list('object_id', flat=True)[:8])
        assert target_id in ids

    for key in ('search', 'command_palette'):
        FeatureFlag.objects.update_or_create(key=key, defaults={'enabled': True, 'rollout': {}})
    cache.clear()
    client = Client()
    client.force_login(user)
    samples = {'page': [], 'palette': []}
    for _ in range(30):
        started = perf_counter()
        response = client.get(reverse('search:results'), {'q': 'mazingira'})
        samples['page'].append((perf_counter() - started) * 1000)
        assert response.status_code == 200
        started = perf_counter()
        response = client.get(reverse('search:palette'), {'q': 'mazingra'})
        samples['palette'].append((perf_counter() - started) * 1000)
        assert response.status_code == 200
    page_p95 = sorted(samples['page'])[28]
    palette_p95 = sorted(samples['palette'])[28]
    assert page_p95 < 300, f'search page p95 {page_p95:.1f}ms exceeded 300ms'
    assert palette_p95 < 150, f'palette p95 {palette_p95:.1f}ms exceeded 150ms'
