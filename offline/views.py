import json
import uuid
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import JsonResponse, HttpResponse, Http404
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.db import transaction
from django.contrib.staticfiles.finders import get_finders
from django.conf import settings as django_settings
from django.contrib.auth import get_user_model
from core.config import feature_enabled, settings as config_settings, has
from learning_logs.models import Entry, Topic
from learning_logs.editing import save_entry
from learning_logs.editing import ConflictError
from .models import OfflineChange


def _enabled(user):
    if not feature_enabled('pwa', user=user) or not feature_enabled('offline_mode', user=user):
        raise Http404


@login_required
def manifest(request):
    _enabled(request.user)
    return JsonResponse({
        'id': '/', 'name': 'Maarifa', 'short_name': 'Maarifa',
        'start_url': '/', 'scope': '/', 'display': 'standalone',
        'background_color': '#f4f8f5', 'theme_color': '#1B4332',
        'icons': [
            {'src': '/static/theme/icons/pwa.svg', 'sizes': '192x192', 'type': 'image/svg+xml', 'purpose': 'any'},
            {'src': '/static/theme/icons/pwa.svg', 'sizes': '512x512', 'type': 'image/svg+xml', 'purpose': 'any'},
        ],
    })


@login_required
def service_worker(request):
    _enabled(request.user)
    try:
        version = max(1, int(config_settings.get('pwa.cache_version', default=1)))
    except (TypeError, ValueError):
        version = 1
    static_urls = []
    for finder in get_finders():
        for path, _storage in finder.list([]):
            if path.endswith(('.css', '.js', '.svg', '.woff2')):
                static_urls.append(f"{django_settings.STATIC_URL.rstrip('/')}/{path}")
    static_json = json.dumps(sorted(set(static_urls)))
    script = """const VERSION='__VERSION__';const CACHE='maarifa-static-'+VERSION;const STATIC_URLS=__STATIC_URLS__;
self.addEventListener('install',e=>e.waitUntil(caches.open(CACHE).then(c=>c.addAll(['/offline/',...STATIC_URLS])).then(()=>self.skipWaiting())));
self.addEventListener('activate',e=>e.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(k=>k.startsWith('maarifa-static-')&&k!==CACHE).map(k=>caches.delete(k)))).then(()=>self.clients.claim())));
self.addEventListener('fetch',e=>{const u=new URL(e.request.url);if(e.request.method!=='GET'||u.origin!==location.origin)return;if(u.pathname.startsWith('/static/'))e.respondWith(caches.match(e.request).then(r=>r||fetch(e.request).then(x=>{const copy=x.clone();caches.open(CACHE).then(c=>c.put(e.request,copy));return x})));else if(e.request.mode==='navigate')e.respondWith(fetch(e.request).catch(()=>caches.match('/offline/')))});
self.addEventListener('message',e=>{if(e.data==='clear-all')e.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(k=>k.startsWith('maarifa-')).map(k=>caches.delete(k)))))});
""".replace('__VERSION__', str(version)).replace('__STATIC_URLS__', static_json)
    response = HttpResponse(script, content_type='application/javascript')
    response['Service-Worker-Allowed'] = '/'
    response['Cache-Control'] = 'no-cache'
    return response


@login_required
def offline_shell(request):
    _enabled(request.user)
    return render(request, 'offline/shell.html', {
        'offline_limit': config_settings.get('pwa.offline_entries', default=20),
    })


@login_required
def conflicts(request):
    _enabled(request.user)
    changes = OfflineChange.objects.filter(
        user=request.user, status=OfflineChange.Status.CONFLICT_COPY
    ).order_by('-applied_at')[:50]
    entry_ids = {change.result.get('entry_id') for change in changes}
    entry_ids.update(change.result.get('original_entry_id') for change in changes)
    entries = Entry.objects.filter(pk__in=entry_ids, topic__owner=request.user)
    entry_map = {entry.pk: entry for entry in entries}
    conflicts = [
        {
            'copy': entry_map.get(change.result.get('entry_id')),
            'original': entry_map.get(change.result.get('original_entry_id')),
            'created_at': change.applied_at,
        }
        for change in changes
    ]
    return render(request, 'offline/conflicts.html', {'conflicts': conflicts})


@login_required
@require_POST
def sync(request):
    _enabled(request.user)
    try:
        body = json.loads(request.body)
        device = uuid.UUID(str(body['device_id']))
        ops = body['operations']
        if not isinstance(ops, list) or len(ops) > 10:
            raise ValueError
    except (ValueError, TypeError, KeyError):
        return JsonResponse({'error': 'invalid_batch'}, status=400)
    results = []
    for operation in ops:
        if not isinstance(operation, dict):
            results.append({'client_op_id': None, 'status': 'rejected'})
            continue
        try:
            op_id = uuid.UUID(str(operation['client_op_id']))
            result = _apply_operation(request.user, device, op_id, operation)
        except (ValueError, KeyError, TypeError, ValidationError):
            results.append({'client_op_id': operation.get('client_op_id'), 'status': 'rejected'})
        else:
            results.append(result)
    return JsonResponse({'results': results})


def _apply_operation(user, device, op_id, operation):
    payload = operation.get('payload') or {}
    if not isinstance(payload, dict):
        raise ValueError('invalid_payload')
    kind = payload.get('kind')
    with transaction.atomic():
        get_user_model().objects.select_for_update().get(pk=user.pk)
        existing = OfflineChange.objects.select_for_update().filter(user=user, client_op_id=op_id).first()
        if existing:
            return {'client_op_id': str(op_id), **existing.result, 'status': existing.status}
        try:
            if kind == 'create':
                topic = Topic.objects.filter(
                    pk=int(payload['topic_id']), owner=user, deleted_at__isnull=True,
                ).first()
                if topic is None or not has(user, 'entry.create'):
                    raise ValueError('unavailable')
                title = str(payload.get('title', ''))[:200]
                body = payload.get('body_markdown', '')
                if not isinstance(body, str) or len(body) > 200_000:
                    raise ValueError('too_large')
                entry = Entry(topic=topic, title=title, body_markdown=body)
                entry.full_clean()
                entry.save()
                status, result = OfflineChange.Status.APPLIED, {'entry_id': entry.pk}
            elif kind == 'edit':
                entry = Entry.objects.filter(
                    pk=int(payload['entry_id']), topic__owner=user,
                    topic__deleted_at__isnull=True, deleted_at__isnull=True,
                ).first()
                if entry is None or not has(user, 'entry.edit'):
                    raise ValueError('unavailable')
                base = int(operation['base_version'])
                if base < 1:
                    raise ValueError('invalid_version')
                title = str(payload.get('title', entry.title))[:200]
                body = payload.get('body_markdown', '')
                if not isinstance(body, str) or len(body) > 200_000:
                    raise ValueError('too_large')
                try:
                    if entry.version != base:
                        raise ConflictError(entry)
                    entry = save_entry(entry_id=entry.pk, owner=user, expected_version=base, title=title, body_markdown=body)
                except ConflictError as conflict:
                    entry = conflict.current
                    if entry is None:
                        raise ValueError('entry_unavailable')
                    suffix = f' (conflict, {timezone.localdate().isoformat()})'
                    copy = Entry(topic=entry.topic, title=(title[:200-len(suffix)] + suffix), body_markdown=body)
                    copy.full_clean()
                    copy.save()
                    status, result = OfflineChange.Status.CONFLICT_COPY, {'entry_id': copy.pk, 'original_entry_id': entry.pk}
                else:
                    status, result = OfflineChange.Status.APPLIED, {'entry_id': entry.pk, 'version': entry.version}
            else:
                raise ValueError('unsupported')
        except (ValueError, KeyError, TypeError, ValidationError):
            status, result = OfflineChange.Status.REJECTED, {'reason': 'invalid_operation'}
        change = OfflineChange.objects.create(user=user, device_id=device, client_op_id=op_id, payload=payload,
            base_version=operation.get('base_version'), status=status, result=result, applied_at=timezone.now())
    return {'client_op_id': str(op_id), 'status': change.status, **change.result}
