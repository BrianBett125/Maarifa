"""Browser acceptance for the activity tracking preference."""

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from core.rbac import assign_owner_role
from analytics.models import LearningEvent
from learning_logs.models import Entry, Topic


@pytest.mark.browser
@pytest.mark.responsive
@pytest.mark.django_db
def test_tracking_preference_is_accessible_and_saves_on_mobile(live_server):
    pytest.importorskip('playwright.sync_api', reason='Playwright is a dev dependency')
    axe_module = pytest.importorskip('axe_playwright_python.sync_playwright')
    from playwright.sync_api import sync_playwright

    user = User.objects.create_user(username='browser-analytics-user', password='analytics-pass-123')
    assign_owner_role(user)
    client = Client()
    client.force_login(user)

    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Exception as exc:
            pytest.skip(f'Chromium is not installed: {exc}')
        context = browser.new_context(viewport={'width': 320, 'height': 812})
        context.add_cookies([
            {'name': 'sessionid', 'value': client.cookies['sessionid'].value, 'url': live_server.url}
        ])
        page = context.new_page()
        page.goto(live_server.url + reverse('core:settings'))
        axe = axe_module.Axe()
        result = axe.run(page)
        assert result.violations_count == 0, result.generate_report()
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')

        toggle = page.get_by_role('checkbox', name='Track my learning activity')
        assert toggle.is_checked()
        toggle.uncheck()
        page.get_by_role('button', name='Save tracking preference').click()
        page.wait_for_load_state('networkidle')
        assert not page.get_by_role('checkbox', name='Track my learning activity').is_checked()
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        page.locator('html').evaluate("el => el.dataset.theme = 'dark'")
        page.evaluate(
            '() => Promise.all(document.getAnimations().map(animation => '
            'animation.finished.catch(() => {})))'
        )
        result = axe.run(page)
        assert result.violations_count == 0, result.generate_report()
        context.close()
        browser.close()


@pytest.mark.browser
@pytest.mark.django_db
def test_tracker_caps_a_suspended_timer_to_the_idle_grace(live_server):
    pytest.importorskip('playwright.sync_api', reason='Playwright is a dev dependency')
    from playwright.sync_api import sync_playwright

    user = User.objects.create_user(username='browser-tracker-user', password='tracker-pass-123')
    assign_owner_role(user)
    topic = Topic.objects.create(owner=user, text='Tracker timing')
    Entry.objects.create(topic=topic, body_markdown='Visible learning note.')
    client = Client()
    client.force_login(user)

    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Exception as exc:
            pytest.skip(f'Chromium is not installed: {exc}')
        context = browser.new_context(viewport={'width': 1280, 'height': 900})
        context.add_cookies([
            {'name': 'sessionid', 'value': client.cookies['sessionid'].value, 'url': live_server.url}
        ])
        page = context.new_page()
        observed = []
        page.on('request', lambda request: observed.append(request.post_data or '')
                if request.url.endswith('/analytics/beacon/') else None)
        page.goto(live_server.url + reverse('learning_logs:topic', args=[topic.pk]))
        page.wait_for_function("() => document.querySelector('[data-analytics-entry]')")
        page.wait_for_timeout(250)
        page.evaluate("document.body.dispatchEvent(new Event('htmx:afterSwap'))")
        page.wait_for_timeout(100)
        with page.expect_response(
            lambda response: response.url.endswith('/analytics/beacon/')
            and 'kind=study.time' in (response.request.post_data or '')
        ) as study_response:
            page.evaluate("""
              (() => {
                let now = performance.now();
                Object.defineProperty(performance, 'now', {value: () => now});
                now += 60 * 60 * 1000;
                document.dispatchEvent(new Event('pointerdown'));
              })();
            """)
        assert study_response.value.status == 204
        assert any('kind=entry.opened' in body for body in observed)
        assert any('kind=study.time' in body for body in observed), observed
        context.close()
        browser.close()
    event = LearningEvent.objects.get(user=user, kind=LearningEvent.STUDY_TIME)
    assert event.duration_s <= 60


@pytest.mark.browser
@pytest.mark.django_db
def test_tracker_keeps_a_long_session_with_recent_activity(live_server):
    pytest.importorskip('playwright.sync_api', reason='Playwright is a dev dependency')
    from playwright.sync_api import sync_playwright

    user = User.objects.create_user(username='browser-long-tracker-user', password='tracker-pass-123')
    assign_owner_role(user)
    topic = Topic.objects.create(owner=user, text='Long study session')
    Entry.objects.create(topic=topic, body_markdown='A long learning session.')
    client = Client()
    client.force_login(user)

    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Exception as exc:
            pytest.skip(f'Chromium is not installed: {exc}')
        context = browser.new_context(viewport={'width': 1280, 'height': 900})
        context.add_cookies([
            {'name': 'sessionid', 'value': client.cookies['sessionid'].value, 'url': live_server.url}
        ])
        page = context.new_page()
        observed = []
        page.on('request', lambda request: observed.append(request.post_data or '')
                if request.url.endswith('/analytics/beacon/') else None)
        page.goto(live_server.url + reverse('learning_logs:topic', args=[topic.pk]))
        page.wait_for_function("() => document.querySelector('[data-analytics-entry]')")
        page.wait_for_timeout(250)
        page.evaluate("""
          (() => {
            let now = performance.now();
            Object.defineProperty(performance, 'now', {value: () => now});
            for (let index = 0; index < 3; index += 1) {
              now += 45 * 1000;
              document.dispatchEvent(new Event('pointerdown'));
            }
            now += 100;
            window.dispatchEvent(new Event('pagehide'));
          })();
        """)
        page.wait_for_timeout(100)
        context.close()
        browser.close()

    assert sum('kind=entry.opened' in body for body in observed) == 1
    assert any('kind=study.time' in body and 'duration_s=135' in body for body in observed)
    assert LearningEvent.objects.filter(user=user, kind=LearningEvent.STUDY_TIME).get().duration_s == 135
