"""G5.8 hardening checks: strict CSP, Permissions-Policy, MultiFernet rotation, IDOR walk."""

from pathlib import Path
import re

import pytest
from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.test import override_settings
from django.urls import reverse

from core import crypto
from core.models import FeatureFlag
from core.rbac import assign_owner_role
from core.security_middleware import DOCS_CSP, PERMISSIONS_POLICY, STRICT_CSP
from learning_logs.models import Entry, Topic
from analytics.models import Goal, Report
from assessment.models import Card, Deck
from paths.models import Roadmap
from productivity.services import create_task

pytestmark = pytest.mark.django_db

User = get_user_model()


def _enable_flags(*keys):
    for key in keys:
        FeatureFlag.objects.update_or_create(
            key=key, defaults={'enabled': True, 'rollout': {}}
        )


def test_strict_csp_and_permissions_policy_headers(client):
    response = client.get(reverse('learning_logs:index'))
    assert response.status_code == 200
    assert response['Content-Security-Policy'] == STRICT_CSP
    assert "'unsafe-inline'" not in response['Content-Security-Policy']
    assert response['Permissions-Policy'] == PERMISSIONS_POLICY


def test_api_docs_csp_allows_swagger_inline_only_on_docs_path(client):
    _enable_flags('rest_api')
    docs_user = User.objects.create_user(username='csp-docs-user', password='strong-password-1')
    client.force_login(docs_user)
    response = client.get('/api/docs/')
    assert response.status_code == 200
    assert response['Content-Security-Policy'] == DOCS_CSP


def test_base_template_has_no_inline_script_tag():
    base = Path('theme/templates/theme/base.html').read_text(encoding='utf-8')
    inline_scripts = [
        match.group(0)
        for match in re.finditer(r'<script\b([^>]*)>', base, re.I)
        if 'src=' not in match.group(1)
    ]
    assert inline_scripts == [], f'unexpected inline script tags: {inline_scripts}'


def test_multifernet_encryption_and_key_rotation():
    old_key = Fernet.generate_key().decode()
    new_key = Fernet.generate_key().decode()

    with override_settings(SETTINGS_ENCRYPTION_KEYS=old_key, SETTINGS_ENCRYPTION_KEY=old_key):
        old_token = crypto.encrypt({'secret': 'value-1'})
        assert crypto.decrypt(old_token) == {'secret': 'value-1'}

    with override_settings(
        SETTINGS_ENCRYPTION_KEYS=f'{new_key},{old_key}',
        SETTINGS_ENCRYPTION_KEY=new_key,
    ):
        assert crypto.decrypt(old_token) == {'secret': 'value-1'}
        rotated = crypto.rotate(old_token)
        assert rotated != old_token
        assert crypto.decrypt(rotated) == {'secret': 'value-1'}

    with override_settings(SETTINGS_ENCRYPTION_KEYS=new_key, SETTINGS_ENCRYPTION_KEY=new_key):
        assert crypto.decrypt(rotated) == {'secret': 'value-1'}
        with pytest.raises(crypto.SecretDecryptionError):
            crypto.decrypt(old_token)

    with override_settings(SETTINGS_ENCRYPTION_KEYS=new_key, SETTINGS_ENCRYPTION_KEY=new_key):
        re_rotated = crypto.rotate(rotated)
        assert crypto.decrypt(re_rotated) == {'secret': 'value-1'}

    with pytest.raises(crypto.SecretDecryptionError):
        crypto.rotate(123)


def test_two_user_idor_route_walk(client):
    _enable_flags(
        'dashboard', 'flashcards', 'goals', 'roadmaps', 'tasks',
        'weekly_reports', 'rest_api',
    )
    alice = User.objects.create_user(username='idor-alice', password='strong-password-1')
    bob = User.objects.create_user(username='idor-bob', password='strong-password-1')
    assign_owner_role(alice)
    assign_owner_role(bob)

    topic = Topic.objects.create(owner=alice, text='Alice private topic')
    entry = Entry.objects.create(topic=topic, title='Alice secret', body_markdown='Private')
    deck = Deck.objects.create(owner=alice, name='Alice deck', topic=topic)
    card = Card.objects.create(deck=deck, front_md='Q', back_md='A')
    roadmap = Roadmap.objects.create(owner=alice, title='Alice roadmap')
    task = create_task(user=alice, title='Alice task')
    goal = Goal.objects.create(user=alice, metric='minutes', target=30, period='daily')
    report = Report.objects.create(
        user=alice, kind='weekly', period_start='2026-12-07', period_end='2026-12-13',
        payload={'minutes': 0},
    )

    client.force_login(bob)

    web_paths = [
        reverse('learning_logs:topic', args=[topic.pk]),
        reverse('learning_logs:edit_topic', args=[topic.pk]),
        reverse('learning_logs:edit_entry', args=[entry.pk]),
        reverse('assessment:deck', args=[deck.pk]),
        reverse('paths:roadmap', args=[roadmap.pk]),
        reverse('productivity:task_edit', args=[task.pk]),
        reverse('report', args=[report.pk]),
    ]
    for path in web_paths:
        assert client.get(path).status_code == 404, f'IDOR leak on GET {path}'

    assert client.post(reverse('analytics:goal_toggle', args=[goal.pk])).status_code == 404
    assert client.post(reverse('analytics:goal_delete', args=[goal.pk])).status_code == 404

    api_paths = [
        f'/api/v1/topics/{topic.pk}/',
        f'/api/v1/entries/{entry.pk}/',
        f'/api/v1/decks/{deck.pk}/',
        f'/api/v1/cards/{card.pk}/',
    ]
    for path in api_paths:
        assert client.get(path).status_code == 404, f'API IDOR leak on GET {path}'
