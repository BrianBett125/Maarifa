"""Real-browser acceptance for the G2.2 dashboard layout and accessibility."""

import os
from datetime import timedelta
from uuid import uuid4

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.utils import timezone
from django.urls import reverse

from analytics.models import DailyAggregate
from analytics.retention import rebuild_retention
from assessment.models import Card, Deck, ReviewLog, ReviewSession
from core.models import FeatureFlag
from core.models import WorkflowDefinition, WorkflowState
from core.rbac import assign_owner_role
from learning_logs.models import Entry, Topic


def ensure_entry_workflow():
    workflow, _ = WorkflowDefinition.objects.get_or_create(
        key='entry', defaults={'entity': 'entry'}
    )
    for order, name in enumerate(('Draft', 'In progress', 'Reviewing', 'Mastered')):
        WorkflowState.objects.get_or_create(
            workflow=workflow,
            name=name,
            defaults={
                'order': order,
                'is_initial': order == 0,
                'is_terminal': order == 3,
            },
        )


@pytest.mark.browser
@pytest.mark.responsive
@pytest.mark.django_db
def test_dashboard_period_switch_is_accessible_and_responsive(live_server):
    pytest.importorskip('playwright.sync_api', reason='Playwright is a dev dependency')
    axe_module = pytest.importorskip('axe_playwright_python.sync_playwright')
    from playwright.sync_api import sync_playwright

    user = User.objects.create_user(username='dashboard-browser', password='dashboard-pass-123')
    assign_owner_role(user)
    ensure_entry_workflow()
    for key in ('dashboard', 'progress_charts', 'flashcards'):
        FeatureFlag.objects.update_or_create(
            key=key, defaults={'enabled': True, 'rollout': {}}
        )
    topic = Topic.objects.create(owner=user, text='Browser topic')
    Entry.objects.create(topic=topic, title='Browser note', body_markdown='Study note')
    deck = Deck.objects.create(owner=user, name='Browser cards', topic=topic)
    card = Card.objects.create(deck=deck, front_md='Recall', back_md='Answer', state=Card.State.REVIEW)
    now = timezone.now()
    session = ReviewSession.objects.create(owner=user, finished_at=now)
    ReviewLog.objects.create(
        session=session, card=card, token=uuid4(), grade=ReviewLog.Grade.GOOD,
        reviewed_at=now, ease_before='2.50', ease_after='2.50',
        scope_deck_id=deck.pk, scope_topic_id=topic.pk,
        state_before=Card.State.REVIEW, state_after=Card.State.REVIEW,
    )
    rebuild_retention(user, now=now)
    today = timezone.localdate()
    DailyAggregate.objects.create(user=user, date=today - timedelta(days=1), minutes=35, events=2)
    DailyAggregate.objects.create(user=user, date=today - timedelta(days=3), minutes=20, events=1)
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
        page.goto(live_server.url + reverse('dashboard:dashboard'))
        page.get_by_role('heading', name='Your learning dashboard').wait_for()
        page.get_by_role('heading', name='Observed review retention').wait_for()
        assert page.get_by_role('link', name='Review these').is_visible()
        axe = axe_module.Axe()
        result = axe.run(page)
        assert result.violations_count == 0, result.generate_report()
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        if os.environ.get('DASHBOARD_REVIEW_SCREENSHOTS') == '1':
            page.screenshot(path='/tmp/maarifa-g22-dashboard-light-320.png', full_page=True)

        page.locator('#dashboard-period').select_option('7')
        page.get_by_role('button', name='Update').click()
        page.wait_for_url('**/dashboard/?period=7')
        assert page.get_by_text('In the last 7 days').count() == 2
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')

        for width in (320, 375, 768, 1280, 1440):
            page.set_viewport_size({'width': width, 'height': 900})
            assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        page.locator('html').evaluate("el => el.dataset.theme = 'dark'")
        active_nav = page.locator('.mf-sidebar__link[aria-current="page"]')
        assert active_nav.is_visible()
        page.wait_for_function(
            "() => document.getAnimations({subtree: true}).every(animation => animation.playState !== 'running')"
        )
        result = axe.run(page)
        assert result.violations_count == 0, result.generate_report()
        if os.environ.get('DASHBOARD_REVIEW_SCREENSHOTS') == '1':
            page.screenshot(path='/tmp/maarifa-g22-dashboard-dark-1440.png', full_page=True)
        context.close()
        browser.close()
