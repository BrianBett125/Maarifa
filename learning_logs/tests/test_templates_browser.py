"""Real-browser G1.6 acceptance for the writing controls."""

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client
from django.urls import reverse

from core.models import FeatureFlag
from core.rbac import assign_owner_role
from core.config import has
from learning_logs.models import Topic


@pytest.mark.browser
@pytest.mark.responsive
@pytest.mark.django_db
def test_template_editor_axe_keyboard_shortcuts_and_mobile_split(live_server):
    pytest.importorskip('playwright.sync_api', reason='Playwright is a dev dependency')
    axe_module = pytest.importorskip('axe_playwright_python.sync_playwright')
    from playwright.sync_api import sync_playwright

    user = User.objects.create_user(username='browser-template-user', password='template-pass-123')
    assign_owner_role(user)
    assert has(user, 'entry.create')
    topic = Topic.objects.create(owner=user, text='Accessible editor')
    for flag in ('entry_templates', 'rich_editor'):
        FeatureFlag.objects.update_or_create(key=flag, defaults={'enabled': True, 'rollout': {}})
    cache.clear()
    client = Client()
    client.force_login(user)
    session = client.cookies['sessionid'].value

    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Exception as exc:
            pytest.skip(f'Chromium is not installed: {exc}')
        context = browser.new_context(viewport={'width': 320, 'height': 812})
        context.add_cookies([{'name': 'sessionid', 'value': session, 'url': live_server.url}])
        page = context.new_page()
        page.goto(live_server.url + reverse('learning_logs:new_entry', args=[topic.pk]))
        axe = axe_module.Axe()
        result = axe.run(page)
        assert result.violations_count == 0, result.generate_report()
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')

        page.get_by_role('link', name='Choose a writing template').click()
        card = page.locator('.mf-template-card').filter(has_text='Daily learning log')
        card.wait_for()
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        result = axe.run(page)
        assert result.violations_count == 0, result.generate_report()
        card.get_by_role('link', name='Use template').click()
        page.wait_for_url('**?template=*')
        assert '# Today I learned' in page.locator('#id_body_markdown').input_value()

        textarea = page.locator('#id_body_markdown')
        textarea.fill('Hello world')
        textarea.evaluate('(el) => el.setSelectionRange(0, 5)')
        textarea.press('Control+b')
        assert textarea.input_value() == '**Hello** world'
        assert page.locator('[data-word-count]').inner_text() == '2'

        page.get_by_role('button', name='Focus mode').click()
        assert 'mf-focus-mode' in page.locator('body').get_attribute('class')
        assert page.locator('.mf-nav').is_hidden()
        page.locator('html').evaluate("el => el.dataset.theme = 'dark'")
        page.wait_for_function("""() => (
          getComputedStyle(document.querySelector('.mf-btn--primary')).color === 'rgb(255, 255, 255)' &&
          getComputedStyle(document.querySelector('.mf-btn--secondary')).color === 'rgb(156, 209, 164)'
        )""")
        result = axe.run(page)
        assert result.violations_count == 0, result.generate_report()
        page.keyboard.press('Escape')

        page.locator('html').evaluate("el => el.dataset.theme = 'light'")
        for width in (375, 768, 1280, 1440):
            page.set_viewport_size({'width': width, 'height': 900})
            assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        page.set_viewport_size({'width': 1280, 'height': 900})
        split = page.locator('[data-editor-split-root]')
        columns = split.evaluate('(el) => getComputedStyle(el).gridTemplateColumns')
        assert len(columns.split()) >= 2
        context.close()
        browser.close()
