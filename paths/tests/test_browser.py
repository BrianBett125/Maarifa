import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse
from django.core.cache import cache

from core.models import FeatureFlag, WorkflowDefinition, WorkflowState, WorkflowTransition
from paths.models import Lesson, Module, Roadmap


@pytest.mark.browser
@pytest.mark.responsive
@pytest.mark.django_db
def test_roadmap_accordion_transition_and_accessibility(live_server):
    pytest.importorskip('playwright.sync_api', reason='Playwright is a dev dependency')
    axe_module = pytest.importorskip('axe_playwright_python.sync_playwright')
    from playwright.sync_api import sync_playwright

    user = User.objects.create_user(username='roadmap-browser', password='roadmap-pass-123')
    FeatureFlag.objects.update_or_create(
        key='roadmaps', defaults={'enabled': True, 'rollout': {}}
    )
    definition, _ = WorkflowDefinition.objects.update_or_create(
        key='lesson', defaults={'entity': 'lesson', 'version': 1}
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
    roadmap = Roadmap.objects.create(owner=user, title='Browser roadmap', description='A short guided path.')
    module = Module.objects.create(roadmap=roadmap, title='Getting started', position=1)
    Lesson.objects.create(module=module, title='First lesson', position=1, objective='Make progress.')
    client = Client()
    client.force_login(user)

    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Exception as exc:
            pytest.skip(f'Chromium is not installed: {exc}')
        context = browser.new_context(
            viewport={'width': 320, 'height': 812}, reduced_motion='reduce',
        )
        context.add_cookies([
            {'name': 'sessionid', 'value': client.cookies['sessionid'].value, 'url': live_server.url}
        ])
        page = context.new_page()
        page.goto(live_server.url + reverse('paths:roadmap', args=[roadmap.pk]))
        page.get_by_role('heading', name='Browser roadmap').wait_for()
        assert page.get_by_text('Blocked by:').count() == 0
        assert page.get_by_text('First lesson').count() >= 1
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        accordion = page.locator('.mf-accordion > summary')
        accordion.click()
        assert not page.get_by_text('First lesson').is_visible()
        accordion.click()
        assert page.get_by_text('First lesson').is_visible()
        axe = axe_module.Axe()
        result = axe.run(page)
        assert result.violations_count == 0, result.generate_report()
        page.evaluate("document.documentElement.dataset.theme = 'dark'")
        page.wait_for_timeout(50)
        dark_result = axe.run(page)
        assert dark_result.violations_count == 0, (
            dark_result.generate_report()
            + '\nComputed: '
            + str(page.locator('.btn-outline-primary').first.evaluate(
                "element => ({color:getComputedStyle(element).color, sheet:[...document.styleSheets].map(sheet=>sheet.href)})"
            ))
        )
        page.evaluate("document.documentElement.dataset.theme = 'light'")
        page.get_by_role('button', name='Start').click()
        page.get_by_text('In progress').wait_for()
        page.get_by_role('button', name='Mark done').click()
        page.get_by_text('Done', exact=True).wait_for()
        page.reload()
        assert '100%' in page.locator('main').inner_text()
        for width in (375, 768, 1280, 1440):
            page.set_viewport_size({'width': width, 'height': 900})
            assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        desktop_result = axe.run(page)
        assert desktop_result.violations_count == 0, desktop_result.generate_report()
        browser.close()
