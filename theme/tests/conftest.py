"""Fixtures for the theme app's test lanes (frontend.md Phases F2-F3).

Nothing here touches the database or the app's runtime. These fixtures exist so
the tests can render the must-not-ship F2 fixture page
(``theme/tests/templates/theme/test_page.html``) and the shipping F3 styleguide
(``theme/templates/theme/styleguide.html``), and, in the browser lane, drive a
real Chromium through Playwright with axe-core.

The browser fixtures skip -- never fail -- when Playwright or its Chromium build
is absent, so the plain ``pytest`` lane stays green on a machine that has not
downloaded a browser. CI installs Chromium in the dedicated browser job so the
tests actually run there.
"""

from __future__ import annotations

import copy
import json
from datetime import datetime, timezone as dt_timezone
from pathlib import Path
from urllib.parse import urlparse

from unittest.mock import patch

import pytest
from django.conf import settings
from django.template.loader import render_to_string
from django.test import override_settings
from django.urls import resolve

TEST_TEMPLATES_DIR = Path(__file__).parent / 'templates'
THEME_STATIC_ROOT = Path(settings.BASE_DIR) / 'theme' / 'static'
LEARNING_LOGS_STATIC_ROOT = Path(settings.BASE_DIR) / 'learning_logs' / 'static'

# A reserved, never-resolvable TLD (.test, RFC 2606): the page is served to the
# browser entirely by route interception, so no name is ever looked up.
TEST_ORIGIN = 'http://maarifa.test'

_CONTENT_TYPES = {
    '.css': 'text/css',
    '.js': 'text/javascript',
    '.svg': 'image/svg+xml',
    '.woff2': 'font/woff2',
}


def _render_theme_template(*args, **kwargs):
    """Render synthetic browser fixtures without live feature-flag queries."""
    with (
        patch("core.config._load_flag_row", return_value=None),
        patch("accounts.context_processors.oauth_providers_enabled", return_value=[]),
    ):
        return render_to_string(*args, **kwargs)


@pytest.fixture
def test_page_templates():
    """Make ``theme/test_page.html`` resolvable from the test-only template dir.

    The fixture page must not ship in the app's own ``templates/`` tree, so the
    test adds ``theme/tests/templates`` to the front of the first engine's DIRS
    for the duration of the test. Django resets the template caches when the
    TEMPLATES setting changes, so the override takes effect immediately.
    """
    templates = copy.deepcopy(settings.TEMPLATES)
    first = templates[0]
    first['DIRS'] = [str(TEST_TEMPLATES_DIR), *first.get('DIRS', [])]
    with override_settings(TEMPLATES=templates):
        yield


@pytest.fixture(scope='session')
def _playwright():
    """A Playwright driver, or a skip when the package is not installed."""
    sync_playwright = pytest.importorskip(
        'playwright.sync_api',
        reason='Playwright is a dev-only dependency (requirements-dev.txt)',
    ).sync_playwright
    with sync_playwright() as playwright:
        yield playwright


@pytest.fixture(scope='session')
def _browser(_playwright):
    """One Chromium for the session; skip when the build is not downloaded."""
    try:
        browser = _playwright.chromium.launch()
    except Exception as error:  # playwright's Error, matched without importing it
        pytest.skip(
            'Chromium is not installed; run '
            f'`python -m playwright install chromium` ({error})'
        )
    yield browser
    browser.close()


@pytest.fixture
def page(_browser):
    """A fresh, isolated browser page per test."""
    context = _browser.new_context()
    yield context.new_page()
    context.close()


@pytest.fixture
def axe():
    """An axe-core runner; imported lazily so a missing dev dep skips, not errors."""
    axe_module = pytest.importorskip(
        'axe_playwright_python.sync_playwright',
        reason='axe-playwright-python is a dev-only dependency',
    )
    return axe_module.Axe()


def _serve_theme_page(page, html, *, preview_html=None):
    """Serve ``html`` and every ``/static/`` request at one synthetic origin.

    Shared by the fixture-page lane and the styleguide lane. Playwright fulfils
    the document and each asset from ``theme/static/`` on disk, so the page runs
    same-origin against the real stylesheets and fonts with no server and no
    database; the ``.test`` TLD is never resolved.
    """

    def handle(route):
        path = urlparse(route.request.url).path
        if path in ('', '/'):
            route.fulfill(
                status=200, content_type='text/html; charset=utf-8', body=html
            )
            return
        if path == '/preview/' and preview_html is not None:
            route.fulfill(
                status=200,
                content_type='application/json',
                body=json.dumps({'html': preview_html}),
            )
            return
        if path.startswith('/static/'):
            rel = path.removeprefix('/static/')
            for root_dir in (THEME_STATIC_ROOT, LEARNING_LOGS_STATIC_ROOT):
                asset = root_dir / rel
                if asset.is_file():
                    route.fulfill(
                        status=200,
                        path=str(asset),
                        content_type=_CONTENT_TYPES.get(
                            asset.suffix, 'application/octet-stream'
                        ),
                    )
                    return
        route.fulfill(status=404, content_type='text/plain', body='not found')

    page.route('**/*', handle)
    page.goto(f'{TEST_ORIGIN}/', wait_until='load')
    return page


@pytest.fixture
def theme_test_page(page, test_page_templates):
    """The F2 fixture page, in the browser, on a same-origin URL.

    Django renders the real template (real ``{% static %}`` URLs), and Playwright
    serves the document and every ``/static/`` request at one synthetic origin
    from ``theme/static/`` on disk. Same-origin means the font loads without a
    CORS dance, and because nothing here touches Django's database the browser
    lane needs no Postgres and never trips Django's sync/async guard -- which is
    exactly what a real ``live_server`` would do under Playwright's event loop.
    """
    return _serve_theme_page(page, _render_theme_template('theme/test_page.html'))


@pytest.fixture
def styleguide_page(page):
    """The F3 styleguide, in the browser, on the same synthetic origin.

    Unlike the fixture page, the styleguide ships from the app's own template
    tree, so no test-only template dir is overridden: this renders the real
    ``theme/styleguide.html`` (extending ``theme/base.html``) and loads the real
    design system. That is what lets the browser lane's axe pass judge the
    shipped system rather than a facsimile, and the page carries a light section
    and a dark section, so one pass covers both themes.
    """
    return _serve_theme_page(page, _render_theme_template('theme/styleguide.html'))


@pytest.fixture
def home_page(page):
    """The F6 public home page (``learning_logs/index.html``) in the browser.

    Rendered with an anonymous user and no database: the landing view reads
    nothing from Postgres, so serving the rendered HTML at the synthetic origin
    keeps the browser lane Postgres-free (see ``_serve_theme_page``). This is the
    lane that renders the real hero against the real stylesheets, so the hero's
    computed ink and its contrast can be judged -- ``bin/check_theme_contrast.py``
    only checks token pairs, and axe reports colour contrast over the hero's
    gradient background as "incomplete" rather than a violation, so neither catch
    a heading that picks the wrong token.
    """
    from types import SimpleNamespace

    from django.test import RequestFactory

    request = RequestFactory().get('/')
    request.resolver_match = resolve(request.path_info)
    user = SimpleNamespace(is_authenticated=False, username='')
    html = _render_theme_template(
        'learning_logs/index.html',
        {
            'user': user,
            'canonical_url': request.build_absolute_uri('/'),
            'features': [
                {
                    'icon': 'book-open', 'title': 'A home for every subject',
                    'description': 'Keep topics and the notes beneath them in one place.',
                },
                {
                    'icon': 'pencil', 'title': 'Notes that stay yours',
                    'description': 'Write in Markdown and return to your ideas whenever you need them.',
                },
            ],
        },
        request=request,
    )
    return _serve_theme_page(page, html)


@pytest.fixture
def dashboard_page(page):
    """The G2.2 dashboard template with deterministic aggregate-backed data."""
    from types import SimpleNamespace
    from unittest.mock import patch

    from django.test import RequestFactory
    from django.utils import timezone
    from django.urls import resolve, reverse

    user = SimpleNamespace(is_authenticated=True, pk=1, id=1, username='learner')
    request = RequestFactory().get('/dashboard/')
    request.resolver_match = resolve(request.path_info)
    request.user = user
    request.ui_preferences = SimpleNamespace(theme='system')

    today = timezone.datetime(2026, 12, 17).date()
    topic = SimpleNamespace(pk=37, id=37, text='Browser topic')
    entry = SimpleNamespace(
        pk=81, id=81, topic_id=topic.pk, topic=topic, title='Browser note',
        updated_at=timezone.datetime(2026, 12, 17, 12, tzinfo=dt_timezone.utc),
    )
    heatmap_start = today - timezone.timedelta(days=52 * 7 + today.weekday())
    activity_dates = {
        today - timezone.timedelta(days=1): 35,
        today - timezone.timedelta(days=3): 20,
        today - timezone.timedelta(days=9): 60,
    }
    weeks = []
    for week_index in range(53):
        week = []
        for weekday in range(7):
            day = heatmap_start + timezone.timedelta(days=week_index * 7 + weekday)
            minutes = activity_dates.get(day, 0)
            week.append({
                'date': day, 'minutes': minutes, 'level': min(4, minutes // 15),
                'x': week_index * 14, 'y': weekday * 14,
            })
        weeks.append(week)

    weekly_bars = [
        {'date': today - timezone.timedelta(days=7 * offset), 'minutes': minutes,
         'height': height}
        for offset, minutes, height in ((3, 20, 35), (2, 60, 100), (1, 35, 58), (0, 0, 0))
    ]
    daily_rows = [
        {'date': today - timezone.timedelta(days=offset),
         'minutes': activity_dates.get(today - timezone.timedelta(days=offset), 0),
         'events': int(offset in {1, 3, 9})}
        for offset in reversed(range(30))
    ]
    context = {
        'user': user, 'request': request, 'messages': [], 'csrf_token': '',
        'canonical_url': request.build_absolute_uri(reverse('dashboard:dashboard')),
        'period': '30', 'period_days': 30,
        'minutes_today': 0, 'minutes_week': 55, 'minutes_month': 115,
        'entries_written': 3, 'activity_days': 3, 'daily_rows': daily_rows,
        'weeks': weeks, 'weekly_bars': weekly_bars,
        'progress': [{'topic': topic, 'percent': 50, 'dasharray': 132, 'entry_count': 2}],
        'recent_entries': [entry], 'continue_entry': entry,
        'has_activity': True, 'progress_charts': True,
    }
    with patch('core.config.feature_enabled', side_effect=lambda key, **_kwargs: key == 'dashboard'):
        html = _render_theme_template('analytics/dashboard.html', context, request=request)
    return _serve_theme_page(page, html)


@pytest.fixture
def app_shell_page(page):
    """The F4 app shell (``theme/base.html``) in the browser with no DB."""
    from types import SimpleNamespace

    from django.contrib.messages.storage.base import Message
    from django.template import engines
    from django.test import RequestFactory

    request = RequestFactory().get('/')
    request.resolver_match = resolve(request.path_info)
    user = SimpleNamespace(is_authenticated=False, username='')
    messages = [Message(level=25, message='Saved.')]  # INFO=20, SUCCESS=25
    shell_template = (
        '{% extends "theme/base.html" %}'
        '{% block page_header %}'
        '{% include "theme/components/page_header.html" with title="App shell" only %}'
        '{% endblock page_header %}'
        '{% block content %}<p>Body</p>{% endblock content %}'
    )
    html = engines['django'].from_string(shell_template).render(
        {'user': user, 'request': request, 'messages': messages},
        request=request,
    )
    return _serve_theme_page(page, html)


@pytest.fixture
def palette_page(page):
    """The real workspace shell, palette partial, JS, and design-system CSS."""
    from types import SimpleNamespace
    from unittest.mock import patch

    from django.test import RequestFactory

    request = RequestFactory().get('/search/')
    request.resolver_match = resolve(request.path_info)
    user = SimpleNamespace(is_authenticated=True, pk=1, id=1, username='learner')
    with patch('core.config.feature_enabled', side_effect=lambda key, **kwargs: key in {'search', 'command_palette'}):
        html = _render_theme_template('theme/base.html', {
            'user': user, 'request': request, 'messages': [], 'csrf_token': '',
        }, request=request)
    return _serve_theme_page(page, html)


@pytest.fixture
def table_page(page):
    """The real topics index template in the browser, with synthetic rows.

    Enough rows to scroll past one viewport, so the sticky column header and a
    row's action button can be put in the same place on screen. That overlap is
    the only way to measure the paint order between them (`elementFromPoint`),
    which is what the sticky-header check (§6.4) turns on. Rendering the shipped
    ``learning_logs/topics.html`` lets axe inspect the actual caption, sortable
    headers, pagination, and row links rather than a hand-built approximation.
    """
    # Disable transitions before navigation so axe sees settled token colors
    # consistently on slower CI Chromium workers.
    page.emulate_media(reduced_motion='reduce')

    from types import SimpleNamespace

    from django.core.paginator import Paginator
    from django.test import RequestFactory
    from theme.htmx import ListQuery
    last_activity = datetime(2025, 1, 15, 12, tzinfo=dt_timezone.utc)
    topics = [
        SimpleNamespace(
            id=index,
            text=f'Topic {index}',
            workflow_state=SimpleNamespace(name='Draft'),
            entry_count=3,
            last_activity=last_activity,
        )
        for index in range(1, 41)
    ]
    paginator = Paginator(topics, 20)
    request = RequestFactory().get('/topics/')
    request.resolver_match = resolve(request.path_info)
    user = SimpleNamespace(is_authenticated=True, username='learner')
    html = _render_theme_template(
        'learning_logs/topics.html',
        {
            'page_obj': paginator.get_page(1),
            'page_range': list(paginator.get_elided_page_range(1)),
            'sort': '',
            'direction': 'asc',
            'query': ListQuery.parse({}, page_size=20, page_size_max=100),
            'user': user,
            'request': request,
            'messages': [],
        },
        request=request,
    )
    return _serve_theme_page(page, html)


@pytest.fixture
def trash_page(page):
    """The real trash screen with synthetic rows, rendered without a DB."""
    from types import SimpleNamespace

    from django.test import RequestFactory

    request = RequestFactory().get('/trash/')
    request.resolver_match = resolve(request.path_info)
    user = SimpleNamespace(is_authenticated=True, username='learner')
    now = datetime(2026, 12, 15, 9, tzinfo=dt_timezone.utc)
    items = [
        SimpleNamespace(
            kind='topic', id=12, title='Programming fundamentals',
            deleted_at=now, days_left=30,
        ),
        SimpleNamespace(
            kind='entry', id=34, title='A note with a long description',
            deleted_at=now, days_left=29,
        ),
    ]
    html = _render_theme_template(
        'learning_logs/trash.html',
        {
            'items': items,
            'total': len(items),
            'page': 1,
            'last_page': 1,
            'page_range': [1],
            'user': user,
            'request': request,
            'messages': [],
        },
        request=request,
    )
    return _serve_theme_page(page, html)


@pytest.fixture(params=('new', 'edit', 'invalid', 'invalid_edit', 'delete'))
def topic_capture_page(page, request):
    """Actual F7 topic forms and confirmation, rendered without a database."""
    from types import SimpleNamespace

    from django.test import RequestFactory

    from learning_logs.forms import TopicForm

    req = RequestFactory().get('/new_topic/')
    req.resolver_match = resolve(req.path_info)
    user = SimpleNamespace(is_authenticated=True, username='learner')
    topic = SimpleNamespace(
        id=1,
        text='Learning systems',
        entry_set=SimpleNamespace(count=lambda: 2),
    )

    surface = request.param
    if surface == 'delete':
        template_name = 'learning_logs/delete_topic.html'
        context = {'topic': topic}
    else:
        is_edit = surface in {'edit', 'invalid_edit'}
        template_name = (
            'learning_logs/edit_topic.html' if is_edit
            else 'learning_logs/new_topic.html'
        )
        if surface in {'invalid', 'invalid_edit'}:
            form = TopicForm(data={'text': ''})
            form.is_valid()
        elif is_edit:
            form = TopicForm(initial={'text': topic.text})
        else:
            form = TopicForm()
        context = {'topic': topic, 'form': form}

    html = _render_theme_template(
        template_name,
        {**context, 'user': user, 'request': req, 'messages': []},
        request=req,
    )
    return _serve_theme_page(page, html)


@pytest.fixture
def tag_input_page(page):
    """The actual topic form with its G0.4 chip control enabled."""
    from types import SimpleNamespace

    from django.test import RequestFactory

    from learning_logs.forms import TopicForm

    request = RequestFactory().get('/new_topic/')
    request.resolver_match = resolve(request.path_info)
    user = SimpleNamespace(is_authenticated=True, username='learner')
    html = _render_theme_template(
        'learning_logs/new_topic.html',
        {
            'form': TopicForm(),
            'tags_enabled': True,
            'current_tags': ['Python'],
            'user': user,
            'request': request,
            'messages': [],
        },
        request=request,
    )
    return _serve_theme_page(page, html)


@pytest.fixture
def tag_management_page(page):
    """The actual tags manager with representative rows and safe actions."""
    from types import SimpleNamespace

    from django.test import RequestFactory

    request = RequestFactory().get('/tags/')
    request.resolver_match = resolve(request.path_info)
    user = SimpleNamespace(is_authenticated=True, username='learner')
    html = _render_theme_template(
        'learning_logs/tags.html',
        {
            'tags': [
                SimpleNamespace(id=1, name='Python', live_count=4),
                SimpleNamespace(id=2, name='Swahili', live_count=2),
            ],
            'user': user,
            'request': request,
            'messages': [],
        },
        request=request,
    )
    return _serve_theme_page(page, html)


@pytest.fixture(params=('new', 'edit', 'invalid'))
def entry_editor_page(page, request):
    """The real Markdown authoring form in its clean and validation states."""
    from types import SimpleNamespace

    from django.test import RequestFactory

    from learning_logs.forms import EntryForm

    req = RequestFactory().get('/new_entry/1/')
    req.resolver_match = resolve(req.path_info)
    user = SimpleNamespace(is_authenticated=True, username='learner')
    topic = SimpleNamespace(id=1, text='Learning systems')
    entry = SimpleNamespace(id=2, topic=topic)
    form = (
        EntryForm(data={'body_markdown': ''})
        if request.param == 'invalid'
        else EntryForm(initial={'body_markdown': 'A note with **Markdown**.'})
    )
    if request.param == 'invalid':
        form.is_valid()
    template_name = (
        'learning_logs/edit_entry.html' if request.param == 'edit'
        else 'learning_logs/new_entry.html'
    )
    html = _render_theme_template(
        template_name,
        {
            'topic': topic,
            'entry': entry,
            'form': form,
            'rich_editor': True,
            'user': user,
            'request': req,
            'messages': [],
        },
        request=req,
    )
    return _serve_theme_page(page, html)


@pytest.fixture
def topic_lifecycle_page(page, monkeypatch):
    """The real topic and entry lifecycle controls, rendered without a DB."""
    from types import SimpleNamespace

    from django.core.paginator import Paginator
    from django.test import RequestFactory
    from theme.htmx import ListQuery
    from theme.templatetags import maarifa

    edge = SimpleNamespace(label='Start', to_name='In progress')
    machine = SimpleNamespace(
        initial=SimpleNamespace(name='Draft'),
        allowed=lambda current, *, policy=None: (edge,) if current in (None, 'Draft') else (),
    )
    monkeypatch.setattr(maarifa.config, 'workflow_for', lambda entity: machine)
    monkeypatch.setattr(maarifa.config, 'policy_for', lambda actor: object())

    user = SimpleNamespace(is_authenticated=True, username='learner')
    now = datetime(2025, 1, 15, 12, tzinfo=dt_timezone.utc)
    topic = SimpleNamespace(
        id=1, text='Learning systems', workflow_entity='topic', workflow_state=None,
    )
    entry = SimpleNamespace(
        id=2,
        date_added=now,
        updated_at=now,
        workflow_entity='entry',
        workflow_state=None,
        body_html='<p>A useful note.</p>',
        attachments=SimpleNamespace(all=lambda: ()),
    )
    entries_page = Paginator([entry], 20).get_page(1)
    request = RequestFactory().get('/topics/1/')
    request.resolver_match = resolve(request.path_info)
    html = _render_theme_template(
        'learning_logs/topic.html',
        {
            'topic': topic,
            'entries': [entry],
            'entries_page': entries_page,
            'entries_page_range': [1],
            'query': ListQuery.parse({}, page_size=20, page_size_max=100),
            'attachments_enabled': False,
            'user': user,
            'request': request,
            'messages': [],
        },
        request=request,
    )
    page.set_viewport_size({'width': 375, 'height': 812})
    return _serve_theme_page(page, html)


@pytest.fixture
def entry_editor_visual_page(page):
    """A stable new-entry authoring page for visual snapshots."""
    from types import SimpleNamespace

    from django.test import RequestFactory

    from learning_logs.forms import EntryForm

    request = RequestFactory().get('/new_entry/1/')
    request.resolver_match = resolve(request.path_info)
    topic = SimpleNamespace(id=1, text='Learning systems')
    user = SimpleNamespace(is_authenticated=True, username='learner')
    html = _render_theme_template(
        'learning_logs/new_entry.html',
        {
            'topic': topic,
            'form': EntryForm(initial={'body_markdown': 'A note worth keeping.'}),
            'rich_editor': True,
            'user': user,
            'request': request,
            'messages': [],
        },
        request=request,
    )
    rendered_page = _serve_theme_page(
        page, html, preview_html='<p>A note worth keeping.</p>'
    )
    rendered_page.wait_for_function(
        "() => document.querySelector('#entry-preview')?.textContent.includes('A note worth keeping.')"
    )
    return rendered_page
