"""Versioned, audited, cached, quota-limited model call boundary."""

import hashlib
import json
from datetime import timedelta
from uuid import uuid4

from django.conf import settings as django_settings
from django.core.cache import cache
from django.utils import timezone

from core.config import settings as app_settings

from .adapter import ClaudeCodeAdapter
from .embeddings import FastEmbedAdapter
from .errors import InvalidInput, InvalidOutput, LLMError, ModelUnavailable, QuotaExceeded
from .features import capability_enabled
from .inputs import validate_input
from .models import AIConsent, LLMAudit
from .schemas import CAPABILITIES, output_schema_for_payload, validate_output

DEFAULT_DAILY_BUDGET = 50
DEFAULT_BURST_PER_MINUTE = 6
DEFAULT_CONTEXT_MAX_CHARS = 12_000
CACHE_SECONDS = 86_400


def _normalized_json(value):
    if isinstance(value, str):
        import unicodedata
        return unicodedata.normalize('NFC', value.strip())
    if isinstance(value, list):
        return [_normalized_json(item) for item in value]
    if isinstance(value, dict):
        return {key: _normalized_json(value[key]) for key in sorted(value)}
    return value


def _effective_setting(key, user, default):
    return app_settings.get(key, scope=user, default=default)


def _estimate_cost(model, input_tokens, output_tokens, user):
    """Return USD cost from operator-supplied per-million-token model rates."""
    rates = _effective_setting('ai.model_rates', user, {})
    if not isinstance(rates, dict):
        return None
    rate = rates.get(model)
    if not isinstance(rate, dict):
        return None
    try:
        if isinstance(input_tokens, bool) or isinstance(output_tokens, bool):
            return None
        input_tokens, output_tokens = int(input_tokens), int(output_tokens)
        if input_tokens < 0 or output_tokens < 0:
            return None
        input_rate = float(rate['input_usd_per_million'])
        output_rate = float(rate['output_usd_per_million'])
        import math
        if not math.isfinite(input_rate) or not math.isfinite(output_rate) or min(input_rate, output_rate) < 0:
            return None
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    from decimal import Decimal
    cost = (Decimal(str(input_rate)) * Decimal(int(input_tokens))
            + Decimal(str(output_rate)) * Decimal(int(output_tokens))) / Decimal(1_000_000)
    return cost.quantize(Decimal('0.00000001'))


def _check_enabled(user, capability):
    if not capability_enabled(user, capability):
        raise ModelUnavailable('This AI capability is currently unavailable.')
    if capability != 'embed':
        consent = AIConsent.objects.filter(user=user).first()
        if not consent or not consent.granted:
            raise InvalidInput('AI consent is required before sending learning content.')


def _claim_quota(user, *, daily_limit, burst_limit):
    now = timezone.localtime()
    day_key = f'llm:daily:{user.pk}:{now.date().isoformat()}'
    minute_key = f'llm:burst:{user.pk}:{int(now.timestamp()) // 60}'
    midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    try:
        cache.add(day_key, 0, timeout=max(1, int((midnight - now).total_seconds())))
        daily = cache.incr(day_key)
        cache.add(minute_key, 0, timeout=120)
        burst = cache.incr(minute_key)
    except Exception as exc:
        raise ModelUnavailable('AI quota storage is unavailable.') from exc
    if daily > daily_limit:
        raise QuotaExceeded('The daily AI action limit has been reached.', retry_after_s=max(1, int((midnight - now).total_seconds())))
    if burst > burst_limit:
        raise QuotaExceeded('The AI request rate limit has been reached.', retry_after_s=60 - int(now.timestamp()) % 60)


def _cache_key(capability, payload, user_id, prompt_version):
    canonical = json.dumps(
        _normalized_json(payload), ensure_ascii=False, sort_keys=True,
        separators=(',', ':'), allow_nan=False,
    )
    digest = hashlib.sha256(canonical.encode('utf-8')).hexdigest()
    return f'llm:v1:{user_id}:{capability}:{prompt_version}:{digest}'


def _validated_output(capability, result, payload, schema):
    output = validate_output(capability, result, schema=schema)
    if capability == 'grade' and len(output['grades']) != len(payload['items']):
        raise InvalidOutput('Every open answer needs one grade result.')
    if capability == 'summarize':
        limit = payload.get('max_words', 150)
        if type(limit) is int and len(output['summary'].split()) > limit:
            raise InvalidOutput('The generated summary exceeded its configured length limit.')
    return output


def _audit(user, request_id, capability, *, prompt_version, cached=False, model='', usage=None, error=''):
    usage = usage or {}
    LLMAudit.objects.create(
        user=user,
        request_id=request_id,
        capability=capability,
        model=model[:120],
        prompt_version=prompt_version,
        input_tokens=usage.get('input_tokens') or 0,
        output_tokens=usage.get('output_tokens') or 0,
        cost_estimate=usage.get('cost_estimate'),
        latency_ms=usage.get('latency_ms') or 0,
        cached=cached,
        error_code=error,
    )


def call(user, capability, payload, *, adapter=None):
    """Run one capability and return the v1 success or typed error envelope."""
    request_id = uuid4()
    request_prompt_version = '1'
    audit_capability = capability[:32] if isinstance(capability, str) else 'invalid'
    audit_args = {'cached': False, 'model': '', 'usage': {}, 'error': ''}
    try:
        if capability not in CAPABILITIES:
            from .errors import InvalidInput
            raise InvalidInput('Unsupported capability.')
        _check_enabled(user, capability)
        from .prompt_registry import prompt_for
        request_prompt_version, _ = prompt_for(capability)
        maximum = _effective_setting('ai.context_max_chars', user, DEFAULT_CONTEXT_MAX_CHARS)
        if isinstance(maximum, bool):
            maximum = DEFAULT_CONTEXT_MAX_CHARS
        try:
            maximum = min(DEFAULT_CONTEXT_MAX_CHARS, max(1, int(maximum)))
        except (TypeError, ValueError, OverflowError):
            maximum = DEFAULT_CONTEXT_MAX_CHARS
        validate_input(capability, payload, max_chars=maximum)
        response_schema = output_schema_for_payload(capability, payload)
        key = _cache_key(capability, payload, user.pk, request_prompt_version)
        try:
            cached_result = cache.get(key)
        except Exception as exc:
            raise ModelUnavailable('AI cache is unavailable.') from exc
        if cached_result is not None:
            output = _validated_output(capability, cached_result['result'], payload, response_schema)
            audit_args.update(cached=True, model=cached_result['model'], usage={'cost_estimate': 0})
            response = {
                'ok': True, 'result': output, 'model': cached_result['model'],
                'prompt_version': request_prompt_version, 'usage': cached_result['usage'],
                'cached': True, 'request_id': str(request_id),
            }
        else:
            daily_limit = _effective_setting('ai.daily_call_budget', user, DEFAULT_DAILY_BUDGET)
            burst_limit = _effective_setting('ai.burst_per_min', user, DEFAULT_BURST_PER_MINUTE)
            _claim_quota(user, daily_limit=daily_limit, burst_limit=burst_limit)
            provider_adapter = adapter or (
                FastEmbedAdapter() if capability == 'embed' else ClaudeCodeAdapter(
                    model=_effective_setting(
                        'ai.model', user, django_settings.LLM_CLAUDE_MODEL,
                    ),
                )
            )
            provider = provider_adapter.generate(capability, payload, response_schema)
            output = _validated_output(capability, provider['output'], payload, response_schema)
            model_name = provider['model']
            usage = {
                'input_tokens': provider.get('input_tokens', 0),
                'output_tokens': provider.get('output_tokens', 0),
                'cost_estimate': _estimate_cost(
                    model_name, provider.get('input_tokens', 0),
                    provider.get('output_tokens', 0), user,
                ),
            }
            audit_args.update(model=model_name, usage={**usage, 'latency_ms': provider.get('latency_ms', 0)})
            try:
                cache.set(key, {'result': output, 'model': model_name, 'usage': usage}, CACHE_SECONDS)
            except Exception as exc:
                raise ModelUnavailable('AI cache is unavailable.') from exc
            response = {
                'ok': True, 'result': output, 'model': model_name,
                'prompt_version': request_prompt_version, 'usage': usage,
                'cached': False, 'request_id': str(request_id),
            }
    except LLMError as exc:
        audit_args['error'] = exc.code
        envelope = {
            'ok': False,
            'error': {'code': exc.code, 'message': str(exc), 'retry_after_s': getattr(exc, 'retry_after_s', None)},
            'request_id': str(request_id),
        }
        response = envelope
    except Exception:
        # Provider/library exceptions can include prompts, output, or local paths.
        audit_args['error'] = 'model_unavailable'
        response = {
            'ok': False,
            'error': {'code': 'model_unavailable', 'message': 'AI is unavailable, try again.', 'retry_after_s': None},
            'request_id': str(request_id),
        }
    try:
        _audit(
            user, request_id, audit_capability, prompt_version=request_prompt_version,
            **audit_args,
        )
    except Exception:
        return {
            'ok': False,
            'error': {
                'code': 'model_unavailable',
                'message': 'AI audit storage is unavailable.',
                'retry_after_s': None,
            },
            'request_id': str(request_id),
        }
    return response
