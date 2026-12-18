from datetime import date, datetime, timezone

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse
from django.utils import timezone as django_timezone

from analytics.goals import configured_milestones, streak_snapshot
from analytics.models import DailyAggregate, Goal, Milestone
from analytics.models import LearningEvent
from core.models import FeatureFlag
from core.models import WorkflowDefinition, WorkflowState

pytestmark = pytest.mark.django_db


def configure_flag(key):
    FeatureFlag.objects.update_or_create(key=key, defaults={'enabled': True, 'rollout': {}})


def test_streak_grace_rest_day_and_dst_are_local_calendar_dates(user):
    configure_flag('streaks')
    # Nairobi has no DST, so explicitly use New York across the spring-forward boundary.
    from core.models import Setting
    from core.values import ScopeType, ValueType
    Setting.objects.update_or_create(key='ui.timezone', scope_type=ScopeType.USER, scope_id=user.pk,
        defaults={'value': 'America/New_York', 'value_type': ValueType.STR, 'updated_by': user})
    DailyAggregate.objects.create(user=user, date=date(2026, 3, 7), events=1)
    DailyAggregate.objects.create(user=user, date=date(2026, 3, 9), events=1)
    # On March 9 local time, the DST-shortened interval remains two calendar days.
    result = streak_snapshot(user, now=datetime(2026, 3, 9, 15, tzinfo=timezone.utc))
    assert result['current'] == 2  # streak counts active dates, not the rest date


def test_streak_breaks_after_rest_allowance_is_exceeded(user):
    for day in (date(2026, 12, 14), date(2026, 12, 17), date(2026, 12, 18)):
        DailyAggregate.objects.create(user=user, date=day, events=1)
    result = streak_snapshot(user, now=datetime(2026, 12, 18, 8, tzinfo=timezone.utc))
    # Two consecutive gaps within one local week exceed the one rest day.
    assert result['current'] == 2


def test_streak_grace_protects_previous_local_day(user):
    from core.models import Setting
    Setting.objects.update_or_create(key='analytics.streak_rest_days_per_week', scope_type='global', scope_id=None,
        defaults={'value': 0, 'value_type': 'int'})
    DailyAggregate.objects.create(user=user, date=date(2026, 12, 16), events=1)
    early = streak_snapshot(user, now=datetime(2026, 12, 17, 0, 30, tzinfo=timezone.utc))
    late = streak_snapshot(user, now=datetime(2026, 12, 17, 8, tzinfo=timezone.utc))
    assert early['current'] == 1
    assert late['current'] == 0


def test_timezone_change_rebuilds_aggregate_dates_from_utc_events(user):
    from core.models import Setting
    from core.values import ScopeType, ValueType
    LearningEvent.objects.create(
        user=user, kind=LearningEvent.STUDY_TIME, duration_s=120,
        occurred_at=datetime(2026, 3, 9, 3, 30, tzinfo=timezone.utc),
    )
    Setting.objects.update_or_create(
        key='ui.timezone', scope_type=ScopeType.USER, scope_id=user.pk,
        defaults={'value': 'America/New_York', 'value_type': ValueType.STR, 'updated_by': user},
    )
    assert list(DailyAggregate.objects.filter(user=user).values_list('date', flat=True)) == [date(2026, 3, 8)]


def test_default_daily_goal_is_read_at_user_creation_time():
    from core.models import Setting
    Setting.objects.update_or_create(
        key='goals.default_daily_minutes', scope_type='global', scope_id=None,
        defaults={'value': 45, 'value_type': 'int'},
    )
    newcomer = User.objects.create_user('daily-goal-newcomer', password='pass-12345')
    assert Goal.objects.get(user=newcomer, metric='minutes', period='daily').target == 45


def test_milestones_are_idempotent_and_new_thresholds_apply_retroactively(user):
    from core.models import Setting
    from core.values import ScopeType, ValueType
    DailyAggregate.objects.create(user=user, date=date(2026, 12, 17), minutes=650, events=1)
    Setting.objects.update_or_create(key='analytics.milestones', scope_type=ScopeType.GLOBAL, scope_id=None,
        defaults={'value': {'total_minutes': [600]}, 'value_type': ValueType.JSON})
    configured_milestones(user)
    configured_milestones(user)
    assert Milestone.objects.filter(user=user, kind='total_minutes', value=600).count() == 1
    milestone_setting = Setting.objects.get(key='analytics.milestones')
    milestone_setting.value = {'total_minutes': [600, 650]}
    milestone_setting.save()
    configured_milestones(user)
    assert set(Milestone.objects.filter(user=user).values_list('value', flat=True)) == {600, 650}


def test_goals_routes_are_owner_scoped_and_progress_uses_aggregates(client, user):
    configure_flag('goals')
    goal = Goal.objects.create(user=user, metric='minutes', target=60, period='daily')
    DailyAggregate.objects.create(
        user=user, date=django_timezone.localdate(), minutes=30, events=1
    )
    client.force_login(user)
    response = client.get(reverse('analytics:goals'))
    assert response.status_code == 200
    assert '30 / 60' in response.content.decode()
    other = User.objects.create_user('other-goal-user', password='pass')
    client.force_login(other)
    assert client.post(reverse('analytics:goal_toggle', args=[goal.pk])).status_code == 404
    goal.refresh_from_db()
    assert goal.active


@pytest.mark.browser
@pytest.mark.responsive
def test_goal_create_pause_and_milestone_acknowledgement_in_browser(live_server):
    pytest.importorskip('playwright.sync_api', reason='Playwright is a dev dependency')
    axe_module = pytest.importorskip('axe_playwright_python.sync_playwright')
    from playwright.sync_api import sync_playwright
    user = User.objects.create_user('goal-browser-user', password='pass-12345')
    workflow, _ = WorkflowDefinition.objects.get_or_create(key='entry', defaults={'entity': 'entry'})
    for order, name in enumerate(('Draft', 'In progress', 'Reviewing', 'Mastered')):
        WorkflowState.objects.get_or_create(workflow=workflow, name=name, defaults={
            'order': order, 'is_initial': order == 0, 'is_terminal': order == 3,
        })
    for key in ('goals', 'streaks', 'dashboard'):
        configure_flag(key)
    Milestone.objects.create(user=user, kind='total_minutes', value=600)
    session = Client()
    session.force_login(user)
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Exception as exc:
            pytest.skip(f'Chromium is not installed: {exc}')
        context = browser.new_context(viewport={'width': 320, 'height': 812})
        context.add_cookies([{'name': 'sessionid', 'value': session.cookies['sessionid'].value, 'url': live_server.url}])
        page = context.new_page()
        page.goto(live_server.url + reverse('analytics:goals'))
        page.get_by_role('heading', name='Learning goals').wait_for()
        axe = axe_module.Axe()
        result = axe.run(page)
        assert result.violations_count == 0, result.generate_report()
        page.get_by_label('Measure').select_option('entries')
        page.get_by_label('Target').fill('4')
        page.get_by_label('Period').select_option('weekly')
        page.get_by_role('button', name='Add goal').click()
        page.get_by_text('Entries · Weekly').wait_for()
        page.get_by_role('button', name='Pause').last.click()
        page.get_by_role('button', name='Resume').wait_for()
        page.get_by_role('button', name='Resume').last.click()
        page.get_by_role('button', name='Delete').last.click()
        page.get_by_text('Entries · Weekly').wait_for(state='detached')
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        page.goto(live_server.url + reverse('dashboard:dashboard'))
        page.get_by_role('status').get_by_text('Milestone reached').wait_for()
        page.get_by_role('button', name='Dismiss').click()
        page.wait_for_load_state('networkidle')
        assert not page.get_by_role('status').get_by_text('Milestone reached').count()
        for width in (320, 375, 768, 1280, 1440):
            page.set_viewport_size({'width': width, 'height': 900})
            assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        context.close()
        browser.close()
