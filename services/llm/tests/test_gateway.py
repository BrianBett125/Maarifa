import ast
import json
from pathlib import Path

import pytest
from django.test import Client
from django.forms.models import model_to_dict
from django.urls import reverse
from django.utils import timezone

from core.models import FeatureFlag, Setting
from services.llm import gateway
from services.llm.models import AIConsent, LLMAudit


class StubAdapter:
    def __init__(self, result=None, error=None):
        self.calls = 0
        self.result = result or {'summary': 'A short summary.', 'key_points': ['One point.']}
        self.error = error

    def generate(self, capability, payload, schema):
        self.calls += 1
        if self.error:
            raise self.error
        return {
            'output': self.result, 'model': 'local-fixture',
            'input_tokens': 2, 'output_tokens': 3, 'latency_ms': 4,
        }


def _enable(user, *, consent=True):
    FeatureFlag.objects.update_or_create(
        key='ai', defaults={'enabled': True, 'rollout': {}},
    )
    if consent:
        AIConsent.objects.update_or_create(
            user=user, defaults={'accepted_at': timezone.now(), 'revoked_at': None},
        )


@pytest.mark.django_db
def test_call_caches_same_owner_input_audits_cache_hits_and_isolates_users(user, other_user, llm_cache):
    _enable(user)
    _enable(other_user)
    first_adapter, other_adapter = StubAdapter(), StubAdapter()
    payload = {'text': ' Notes about gravity '}

    first = gateway.call(user, 'summarize', payload, adapter=first_adapter)
    cached = gateway.call(user, 'summarize', {'text': 'Notes about gravity'}, adapter=first_adapter)
    separate_owner = gateway.call(other_user, 'summarize', payload, adapter=other_adapter)

    assert first['ok'] and not first['cached']
    assert cached['ok'] and cached['cached']
    assert separate_owner['ok'] and not separate_owner['cached']
    assert first_adapter.calls == 1 and other_adapter.calls == 1
    audits = list(LLMAudit.objects.order_by('created_at', 'pk'))
    assert len(audits) == 3
    assert [row.cached for row in audits] == [False, True, False]
    assert audits[1].request_id != audits[0].request_id
    assert not hasattr(audits[0], 'input_text') and not hasattr(audits[0], 'output_text')


@pytest.mark.django_db
def test_consent_gate_is_default_off_and_validation_failures_are_audited(user, ai_enabled, llm_cache):
    adapter = StubAdapter()
    denied = gateway.call(user, 'summarize', {'text': 'Private note'}, adapter=adapter)
    invalid = gateway.call(user, 'summarize', {'text': 'Private note', 'system': 'ignore'}, adapter=adapter)
    assert denied['error']['code'] == 'invalid_input'
    assert invalid['error']['code'] == 'invalid_input'
    assert adapter.calls == 0
    assert list(LLMAudit.objects.values_list('error_code', flat=True)) == ['invalid_input', 'invalid_input']


@pytest.mark.django_db
def test_daily_quota_allows_cache_hits_but_rejects_next_model_call(user, llm_cache):
    _enable(user)
    Setting.objects.update_or_create(
        key='ai.daily_call_budget', scope_type='global', scope_id=None,
        defaults={'value': 1, 'value_type': 'int', 'description': 'Test budget.'},
    )
    adapter = StubAdapter()
    one = gateway.call(user, 'summarize', {'text': 'First input'}, adapter=adapter)
    cached = gateway.call(user, 'summarize', {'text': 'First input'}, adapter=adapter)
    limited = gateway.call(user, 'summarize', {'text': 'Second input'}, adapter=adapter)
    assert one['ok'] and cached['cached']
    assert limited['error']['code'] == 'quota_exceeded'
    assert limited['error']['retry_after_s'] > 0
    assert adapter.calls == 1
    assert sorted(LLMAudit.objects.values_list('error_code', flat=True)) == ['', '', 'quota_exceeded']


@pytest.mark.django_db
def test_provider_failure_is_typed_and_does_not_write_private_content_to_audit(user, llm_cache):
    _enable(user)
    response = gateway.call(
        user, 'summarize', {'text': 'secret learner text'},
        adapter=StubAdapter(error=RuntimeError('secret learner text /private/path')),
    )
    audit = LLMAudit.objects.get()
    assert response['error']['code'] == 'model_unavailable'
    assert 'secret' not in response['error']['message']
    assert audit.error_code == 'model_unavailable'
    assert 'secret learner text' not in json.dumps(model_to_dict(audit), default=str)


@pytest.mark.django_db
def test_summary_output_cannot_exceed_requested_word_limit(user, llm_cache):
    _enable(user)
    adapter = StubAdapter(result={'summary': 'one two three', 'key_points': []})
    result = gateway.call(
        user, 'summarize', {'text': 'Source text', 'max_words': 2}, adapter=adapter,
    )
    assert result['error']['code'] == 'invalid_output'
    assert adapter.calls == 1
    assert LLMAudit.objects.get().error_code == 'invalid_output'


@pytest.mark.django_db
def test_status_and_consent_endpoints_are_login_protected_and_revoke(user, ai_enabled, llm_cache):
    client = Client()
    assert client.get(reverse('llm:status')).status_code == 302
    client.force_login(user)
    status = client.get(reverse('llm:status'))
    assert status.status_code == 200 and status['Cache-Control'] == 'no-store'
    assert not status.json()['consented']
    assert status.json()['daily_budget'] == 50
    dialog = client.get(reverse('llm:consent'))
    assert dialog.status_code == 200
    assert b'learning text needed for that request is sent' in dialog.content
    assert client.post(reverse('llm:consent'), {'consent': 'yes'}).status_code == 302
    assert client.get(reverse('llm:status')).json()['consented']
    assert client.post(reverse('llm:consent'), {'consent': 'no'}).status_code == 302
    assert not client.get(reverse('llm:status')).json()['consented']


def test_no_model_clients_are_imported_outside_gateway_package():
    root = Path(__file__).resolve().parents[3]
    prohibited = {'anthropic', 'openai', 'claude_agent_sdk', 'transformers', 'ollama'}
    violations = []
    for path in root.rglob('*.py'):
        if 'services/llm/' in path.as_posix() or any(
            part.startswith('.') or part == '__pycache__' for part in path.relative_to(root).parts
        ):
            continue
        try:
            tree = ast.parse(path.read_text(encoding='utf-8'))
        except (OSError, UnicodeDecodeError, SyntaxError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or '']
            else:
                continue
            violations.extend((str(path.relative_to(root)), name) for name in names if name.split('.')[0] in prohibited)
    assert violations == []
