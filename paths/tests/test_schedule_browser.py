import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client
from django.urls import reverse

from core.models import FeatureFlag, WorkflowDefinition, WorkflowState, WorkflowTransition
from paths.models import Lesson, Module, Roadmap


@pytest.mark.browser
@pytest.mark.responsive
@pytest.mark.django_db
def test_schedule_generation_calendar_mobile_agenda_and_accessibility(live_server):
    pytest.importorskip('playwright.sync_api', reason='Playwright is a dev dependency')
    axe_module = pytest.importorskip('axe_playwright_python.sync_playwright')
    from playwright.sync_api import sync_playwright

    user = User.objects.create_user(username='schedule-browser', password='schedule-pass-123')
    for key in ('roadmaps', 'study_schedules'):
        FeatureFlag.objects.update_or_create(key=key, defaults={'enabled': True, 'rollout': {}})
    definition, _ = WorkflowDefinition.objects.update_or_create(
        key='lesson', defaults={'entity': 'lesson', 'version': 1},
    )
    states = {}
    for order, (name, initial, terminal) in enumerate((
        ('Not started', True, False), ('In progress', False, False), ('Done', False, True),
    )):
        states[name], _ = WorkflowState.objects.update_or_create(
            workflow=definition, name=name,
            defaults={'order': order, 'is_initial': initial, 'is_terminal': terminal},
        )
    for source, target, label in (
        ('Not started', 'In progress', 'Start'), ('In progress', 'Done', 'Mark done'),
    ):
        WorkflowTransition.objects.update_or_create(
            workflow=definition, from_state=states[source], to_state=states[target],
            defaults={'label': label, 'guard': {}},
        )
    cache.clear()
    roadmap = Roadmap.objects.create(owner=user, title='Schedule browser path')
    module = Module.objects.create(roadmap=roadmap, title='Basics', position=1)
    Lesson.objects.create(module=module, title='First scheduled lesson', position=1, estimate_minutes=30)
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
        page.goto(live_server.url + reverse('paths:schedule', args=[roadmap.pk]))
        page.get_by_role('heading', name='Study schedule').wait_for()
        page.get_by_role('button', name='Generate schedule').click()
        page.locator('.schedule-agenda').get_by_text('First scheduled lesson').wait_for()
        assert page.locator('.schedule-agenda').is_visible()
        assert not page.locator('.schedule-week-grid').is_visible()
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        axe = axe_module.Axe()
        result = axe.run(page)
        assert result.violations_count == 0, result.generate_report()
        page.evaluate("document.documentElement.dataset.theme = 'dark'")
        page.wait_for_function(
            "() => document.getAnimations({subtree: true}).every(animation => animation.playState !== 'running')"
        )
        dark_result = axe.run(page)
        assert dark_result.violations_count == 0, dark_result.generate_report()
        page.evaluate("document.documentElement.dataset.theme = 'light'")
        for width in (375, 768, 1280, 1440):
            page.set_viewport_size({'width': width, 'height': 900})
            assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        page.set_viewport_size({'width': 1280, 'height': 900})
        assert page.locator('.schedule-week-grid').is_visible()
        page.get_by_role('button', name='Mark done').first.click()
        page.get_by_text('Done', exact=True).first.wait_for()
        desktop_result = axe.run(page)
        assert desktop_result.violations_count == 0, desktop_result.generate_report()
        browser.close()
