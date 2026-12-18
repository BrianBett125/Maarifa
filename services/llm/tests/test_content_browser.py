"""Browser accessibility and responsive checks for G4.2 note controls."""

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client
from django.urls import reverse

from core.models import FeatureFlag
from core.rbac import assign_owner_role
from learning_logs.models import Entry, Topic
from services.llm.models import AIConsent
from django.utils import timezone


@pytest.mark.browser
@pytest.mark.responsive
@pytest.mark.django_db
def test_note_ai_controls_are_accessible_and_responsive(live_server, monkeypatch):
    pytest.importorskip('playwright.sync_api', reason='Playwright is a dev dependency')
    axe_module = pytest.importorskip('axe_playwright_python.sync_playwright')
    from playwright.sync_api import sync_playwright

    user = User.objects.create_user(username='browser-ai-user', password='browser-ai-pass-123')
    assign_owner_role(user)
    topic = Topic.objects.create(owner=user, text='Gravity')
    Entry.objects.create(topic=topic, title='Gravity', body_markdown='Mass attracts mass.')
    AIConsent.objects.create(user=user, accepted_at=timezone.now())
    for flag in ('ai', 'ai_summaries', 'ai_assistant'):
        FeatureFlag.objects.update_or_create(key=flag, defaults={'enabled': True, 'rollout': {}})
        cache.delete(f'feature-flag:{flag}')
    cache.clear()
    monkeypatch.setattr('services.llm.tasks.generate_entry_summary.delay', lambda *args: None)
    monkeypatch.setattr('services.llm.content_views.gateway.call', lambda *_args, **_kwargs: {
        'ok': True,
        'result': {'explanation': 'Mass is the amount of matter in an object.', 'examples': ['A book has mass.']},
        'model': 'fixture', 'prompt_version': '1', 'cached': False,
    })
    client = Client()
    client.force_login(user)

    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Exception as exc:
            pytest.skip(f'Chromium is not installed: {exc}')
        context = browser.new_context(viewport={'width': 320, 'height': 812})
        context.add_cookies([{'name': 'sessionid', 'value': client.cookies['sessionid'].value, 'url': live_server.url}])
        page = context.new_page()
        page.goto(live_server.url + reverse('learning_logs:topic', args=[topic.pk]))
        axe = axe_module.Axe()
        result = axe.run(page)
        assert result.violations_count == 0, result.generate_report()
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        page.get_by_role('button', name='Summarize').click()
        page.get_by_text('Preparing your summary').wait_for()
        page.get_by_text('Ask about this note').click()
        page.get_by_label('What would you like explained?').fill('mass')
        page.get_by_role('button', name='Explain').click()
        page.get_by_text('Mass is the amount of matter in an object.').wait_for()
        result = axe.run(page)
        assert result.violations_count == 0, result.generate_report()
        for width in (375, 768, 1280, 1440):
            page.set_viewport_size({'width': width, 'height': 900})
            assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        context.close()
        browser.close()
