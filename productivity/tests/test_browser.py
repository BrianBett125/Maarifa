import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client
from django.urls import reverse

from core.models import FeatureFlag


@pytest.mark.browser
@pytest.mark.responsive
@pytest.mark.django_db

def test_task_workflow_and_focus_popover_accessible_at_phone_width(live_server):
    pytest.importorskip('playwright.sync_api', reason='Playwright is a dev dependency')
    axe_module = pytest.importorskip('axe_playwright_python.sync_playwright')
    from playwright.sync_api import sync_playwright

    user = User.objects.create_user(username='productivity-browser', password='focus-pass-123')
    for key in ('tasks', 'pomodoro'):
        FeatureFlag.objects.update_or_create(key=key, defaults={'enabled': True, 'rollout': {}})
    cache.clear()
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
        page.set_default_timeout(5000)
        page.goto(live_server.url + reverse('productivity:tasks'))
        page.get_by_role('heading', name='Tasks and focus').wait_for()
        page.get_by_label('Title').fill('Read about flow')
        page.get_by_role('button', name='Add task').click()
        page.get_by_role('heading', name='Read about flow').wait_for()
        page.get_by_label('Move task to').select_option(label='Start')
        page.get_by_role('button', name='Update status').click()
        page.get_by_text('Doing', exact=False).wait_for()
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        axe = axe_module.Axe()
        result = axe.run(page)
        assert result.violations_count == 0, result.generate_report()

        page.locator('summary').click()
        popover = page.locator('#pomodoro-popover')
        popover.get_by_role('button', name='Start focus').wait_for()
        popover.get_by_role('button', name='Start focus').click()
        page.get_by_text('Focus session in progress').wait_for()
        popover.get_by_role('button', name='Pause').click()
        popover.get_by_text('Focus session paused').wait_for()
        page.locator('#pomodoro').get_by_text('Focus session paused').wait_for()
        page.reload()
        page.locator('summary').click()
        popover = page.locator('#pomodoro-popover')
        popover.get_by_role('button', name='Resume focus').wait_for()
        popover.get_by_role('button', name='Resume focus').click()
        popover.get_by_text('Focus session in progress').wait_for()
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        browser.close()
