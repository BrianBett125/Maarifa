"""G1.8 browser evaluation: first note is reachable in under two minutes."""

import time

import pytest
from django.core.cache import cache
from django.urls import reverse

from core.models import FeatureFlag


@pytest.mark.eval
@pytest.mark.browser
@pytest.mark.responsive
@pytest.mark.django_db
def test_new_learner_reaches_first_note_under_two_minutes(live_server):
    pytest.importorskip('playwright.sync_api', reason='Playwright is a dev dependency')
    pytest.importorskip('axe_playwright_python.sync_playwright', reason='axe is a dev dependency')
    from axe_playwright_python.sync_playwright import Axe
    from playwright.sync_api import sync_playwright

    FeatureFlag.objects.update_or_create(
        key='onboarding', defaults={'enabled': True, 'rollout': {}}
    )
    cache.clear()
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Exception as exc:
            pytest.skip(f'Chromium is not installed: {exc}')
        context = browser.new_context(viewport={'width': 320, 'height': 812})
        page = context.new_page()
        started = time.monotonic()
        page.goto(live_server.url + reverse('learning_logs:index'))
        assert page.get_by_role('heading', name='Keep what you learn. Build on it.').count() == 1
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        axe = Axe()
        for theme in ('light', 'dark'):
            page.locator('html').evaluate('(el, value) => el.dataset.theme = value', theme)
            page.wait_for_function("""
              (theme) => {
                const button = document.querySelector('.mf-public-hero__actions .mf-btn--inverse');
                const style = getComputedStyle(button);
                const expected = theme === 'dark'
                  ? ['rgb(255, 255, 255)', 'rgb(46, 102, 67)']
                  : ['rgb(255, 255, 255)', 'rgb(22, 59, 44)'];
                return style.backgroundColor === expected[0] && style.color === expected[1];
              }
            """, arg=theme)
            result = axe.run(page)
            assert result.violations_count == 0, result.generate_report()

        page.get_by_role('link', name='Get started').click()
        page.get_by_label('Username').fill('first-note-learner')
        page.locator('#id_password1').fill('MaarifaStudy2026!')
        page.locator('#id_password2').fill('MaarifaStudy2026!')
        page.get_by_role('button', name='Create account').click()
        page.wait_for_url(live_server.url + '/')
        page.get_by_role('button', name='Dismiss notification').click()
        page.get_by_role('link', name='Topics', exact=True).click()
        page.get_by_role('button', name='Create a sample topic').click()
        page.get_by_text('A first idea').wait_for()
        elapsed = time.monotonic() - started
        assert elapsed < 120, f'first saved note took {elapsed:.1f}s'
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        for width in (375, 768, 1280, 1440):
            page.set_viewport_size({'width': width, 'height': 900})
            assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        context.close()
        browser.close()
