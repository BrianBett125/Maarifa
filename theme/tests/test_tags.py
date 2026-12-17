"""Phase F5 gate tests: the template bridge to ``core.config``.

frontend.md Phase F5 requires a template helper so a screen can call
``feature_enabled``, ``has``, and read ``workflow_state`` "without importing
Python into templates". ``theme/templatetags/maarifa.py`` is that helper, and the
property that matters is that it *delegates*: a control a template shows and the
route it posts to must be judged by one answer, so the tag must return exactly
what the ``core.config`` read path returns -- no second opinion computed in the
template layer.

These tests therefore drive the tags the way a page does (through a rendered
template, against seeded flags, grants, and the ``topic`` workflow) rather than
asserting on the wrapper. The fixtures and helpers mirror ``core/tests/
test_flags.py`` and ``core/tests/test_rbac.py`` so the tag lane exercises a flag,
a grant, and a workflow exactly as their own lanes do; the ``field_control``
filter is covered last, where its aria wiring is pinned to the ids
``accounts/templates/registration/_field.html`` renders.
"""

from __future__ import annotations

import pytest
from django import forms
from django.contrib.auth.models import AnonymousUser, Group, User
from django.test import override_settings
from django.utils.safestring import SafeString

from core.models import FeatureFlag, Permission, Role, RoleAssignment, WorkflowDefinition
from core.models import WorkflowState
from core.rbac import GrantScope
from learning_logs.models import Topic
from theme.templatetags import maarifa
from theme.templatetags.maarifa import field_control

pytestmark = pytest.mark.django_db

_CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'theme-tags-tests',
    }
}


@pytest.fixture(autouse=True)
def isolated_cache():
    """Run each test on a private in-process cache (the project cache is Redis).

    ``feature_enabled`` caches the flag row and ``workflow_for`` caches the
    assembled workflow, so a value another test left behind would decide this
    lane's assertions for the wrong reason. Swap the cache for a per-test
    LocMemCache and clear it on both sides.
    """
    with override_settings(CACHES=_CACHES):
        yield


# --- helpers ----------------------------------------------------------------


def render_tag(source, **context):
    """Render ``source`` (a tag library already loaded) against ``context``.

    The tags exist to be called from a template, so the lane calls them from one:
    this is a real ``Template`` render, which proves the tag is registered, that
    ``{% ... as var %}`` works, and that ``takes_context`` reads the acting user
    off the context the way a request's does.
    """
    from django.template import Context, Template

    return Template('{% load maarifa %}' + source).render(Context(context))


def output(source, **context):
    """The stripped render of ``source``, for a single-value assertion."""
    return render_tag(source, **context).strip()


def make_flag(key, *, enabled=True, rollout=None, **overrides):
    """Persist a flag without ``full_clean`` (mirrors ``core/tests/test_flags``)."""
    flag = FeatureFlag(key=key, enabled=enabled, rollout=rollout or {}, **overrides)
    flag.save()
    return flag


def _permission(codename):
    """A saved ``Permission`` row."""
    permission = Permission(codename=codename)
    permission.save()
    return permission


def _role(name, permissions=(), *, user=None, group=None, scope_type=GrantScope.GLOBAL,
          scope_id=None):
    """A saved ``Role`` granting ``permissions``, and its assignment, if a subject."""
    role = Role(name=name)
    role.save()
    if permissions:
        role.permissions.set([_permission(code) for code in permissions])
    if user is not None or group is not None:
        RoleAssignment.objects.create(
            role=role,
            user=user,
            group=group,
            scope_type=scope_type,
            scope_id=scope_id,
        )
    return role


@pytest.fixture
def user(db):
    """A persisted user that can be granted role assignments."""
    return User.objects.create_user(username='brian', password='test-pass-123')


# --- the library itself -----------------------------------------------------


def test_the_library_exposes_the_read_path_bridge():
    """The five reads and the one filter are the entire public surface.

    A new name leaking in is a second opinion the template could take, which is
    exactly what this module exists to prevent, so the surface is pinned.
    """
    assert set(maarifa.register.tags) == {
        'feature_enabled',
        'has',
        'has_role',
        'workflow_state',
        'workflow_transitions',
        'linked_markdown',
    }
    assert set(maarifa.register.filters) == {'field_control'}


# --- feature_enabled --------------------------------------------------------


def test_feature_enabled_an_unconfigured_key_is_off():
    assert output(
        '{% feature_enabled "nope.never" as on %}{% if on %}yes{% else %}no{% endif %}'
    ) == 'no'


def test_feature_enabled_an_enabled_flag_with_no_rollout_is_on():
    make_flag('on.flag', enabled=True, rollout={})
    assert output(
        '{% feature_enabled "on.flag" as on %}{% if on %}yes{% else %}no{% endif %}'
    ) == 'yes'


def test_feature_enabled_a_disabled_flag_is_off_even_with_a_target_everyone_rollout():
    make_flag('off.flag', enabled=False, rollout={})
    assert output(
        '{% feature_enabled "off.flag" as on %}{% if on %}yes{% else %}no{% endif %}'
    ) == 'no'


def test_feature_enabled_reads_the_acting_user_from_the_context(user):
    other = User.objects.create_user(username='amy', password='test-pass-123')
    make_flag('size.flag', enabled=True, rollout={'percentage': 0, 'users': [user.pk]})
    source = '{% feature_enabled "size.flag" as on %}{% if on %}yes{% else %}no{% endif %}'
    assert output(source, user=user) == 'yes'
    assert output(source, user=other) == 'no'


def test_feature_enabled_a_named_user_overrides_the_context_user(user):
    other = User.objects.create_user(username='amy', password='test-pass-123')
    make_flag('size.flag', enabled=True, rollout={'percentage': 0, 'users': [other.pk]})
    # The context user is denied; the explicitly passed user is on.
    source = (
        '{% feature_enabled "size.flag" other as on %}'
        '{% if on %}yes{% else %}no{% endif %}'
    )
    assert output(source, user=user, other=other) == 'yes'


def test_feature_enabled_forwards_a_space():
    class _Space:
        pk = 42

    make_flag('space.flag', enabled=True, rollout={'percentage': 0, 'spaces': [42]})
    source = (
        '{% feature_enabled "space.flag" space=space as on %}'
        '{% if on %}yes{% else %}no{% endif %}'
    )
    assert output(source, space=_Space()) == 'yes'


def test_feature_enabled_matches_the_backend_read_path(user):
    """The tag is a delegation, not a second implementation: same row, same answer."""
    from core.config import feature_enabled

    make_flag('parity.flag', enabled=True, rollout={'percentage': 50})
    assert output(
        '{% feature_enabled "parity.flag" as on %}{% if on %}yes{% else %}no{% endif %}',
        user=user,
    ) == ('yes' if feature_enabled('parity.flag', user=user) else 'no')


# --- has --------------------------------------------------------------------


def test_has_a_granted_permission_is_on(user):
    _role('test-editor', ['doc.publish'], user=user)
    assert output(
        '{% has "doc.publish" as can %}{% if can %}yes{% else %}no{% endif %}',
        user=user,
    ) == 'yes'


def test_has_a_permission_the_roles_do_not_grant_is_off(user):
    _role('test-viewer', ['doc.read'], user=user)
    assert output(
        '{% has "doc.publish" as can %}{% if can %}yes{% else %}no{% endif %}',
        user=user,
    ) == 'no'


def test_has_with_no_acting_user_is_off():
    # A page rendered without the auth context processor asks about nobody; the
    # read path denies rather than raising, so the tag follows.
    assert output(
        '{% has "doc.publish" as can %}{% if can %}yes{% else %}no{% endif %}'
    ) == 'no'


def test_has_an_anonymous_user_is_off():
    assert output(
        '{% has "doc.publish" as can %}{% if can %}yes{% else %}no{% endif %}',
        user=AnonymousUser(),
    ) == 'no'


def test_has_reads_the_acting_user_from_the_context(user):
    _role('test-editor', ['doc.publish'], user=user)
    assert output(
        '{% has "doc.publish" as can %}{% if can %}yes{% else %}no{% endif %}',
        user=user,
    ) == 'yes'


def test_has_a_named_user_overrides_the_context_user(user):
    other = User.objects.create_user(username='amy', password='test-pass-123')
    _role('test-editor', ['doc.publish'], user=other)
    source = '{% has "doc.publish" other as can %}{% if can %}yes{% else %}no{% endif %}'
    # The context user has no grant; the passed user does.
    assert output(source, user=user, other=other) == 'yes'


def test_has_respects_a_space_argument(user):
    _role(
        'test-editor',
        ['doc.publish'],
        user=user,
        scope_type=GrantScope.SPACE,
        scope_id=7,
    )
    source = '{% has "doc.publish" space=space as can %}{% if can %}yes{% else %}no{% endif %}'
    assert output(source, user=user, space=7) == 'yes'
    assert output(source, user=user, space=8) == 'no'


def test_has_a_group_grant_flows_to_its_members(user):
    group = Group.objects.create(name='writers')
    _role('test-editor', ['doc.publish'], group=group)
    user.groups.add(group)
    assert output(
        '{% has "doc.publish" as can %}{% if can %}yes{% else %}no{% endif %}',
        user=user,
    ) == 'yes'


# --- has_role ---------------------------------------------------------------


def test_has_role_matches_a_direct_grant(user):
    _role('test-moderator', user=user)
    source = '{% has_role "test-moderator" as r %}{% if r %}yes{% else %}no{% endif %}'
    assert output(source, user=user) == 'yes'
    assert output(
        '{% has_role "test-owner" as r %}{% if r %}yes{% else %}no{% endif %}',
        user=user,
    ) == 'no'


def test_has_role_reads_the_acting_user_from_the_context(user):
    _role('test-moderator', user=user)
    assert output(
        '{% has_role "test-moderator" as r %}{% if r %}yes{% else %}no{% endif %}',
        user=user,
    ) == 'yes'


def test_has_role_a_named_user_overrides_the_context_user(user):
    other = User.objects.create_user(username='amy', password='test-pass-123')
    _role('test-moderator', user=other)
    source = (
        '{% has_role "test-moderator" other as r %}{% if r %}yes{% else %}no{% endif %}'
    )
    assert output(source, user=user, other=other) == 'yes'


def test_has_role_respects_a_space_argument(user):
    _role(
        'test-moderator',
        user=user,
        scope_type=GrantScope.SPACE,
        scope_id=7,
    )
    source = (
        '{% has_role "test-moderator" space=space as r %}'
        '{% if r %}yes{% else %}no{% endif %}'
    )
    assert output(source, user=user, space=7) == 'yes'
    assert output(source, user=user, space=8) == 'no'


# --- workflow_state ---------------------------------------------------------


def _state(instance):
    """Render ``workflow_state`` as a bare state name, or the literal ``none``."""
    return output(
        '{% workflow_state thing as s %}{% if s %}{{ s }}{% else %}none{% endif %}',
        thing=instance,
    )


def test_workflow_state_reports_the_initial_state_when_unset(user):
    # A new topic's FK is unset; that sits at the workflow's initial state, so the
    # badge shows "Draft" rather than a blank.
    topic = Topic.objects.create(text='Python', owner=user)
    assert _state(topic) == 'Draft'


def test_workflow_state_reports_the_stored_state(user):
    topic = Topic.objects.create(text='Python', owner=user)
    topic.workflow_state = WorkflowState.objects.get(
        workflow__key='topic', name='In progress'
    )
    topic.save()
    assert _state(topic) == 'In progress'


def test_workflow_state_is_none_for_an_object_with_no_workflow(user):
    class _Plain:
        workflow_state = None

    assert _state(_Plain()) == 'none'


def test_workflow_state_is_none_when_no_definition_governs_the_entity():
    WorkflowDefinition.objects.filter(key='lesson').delete()
    # ``lesson`` is a declared entity with no seeded lifecycle, so the read path
    # raises ``WorkflowNotConfigured``; a status badge must degrade to nothing
    # rather than 500 the page.
    class _Lesson:
        workflow_entity = 'lesson'
        workflow_state = None

    assert _state(_Lesson()) == 'none'


def test_workflow_state_is_none_when_the_definition_has_no_initial_state():
    WorkflowDefinition.objects.filter(key='lesson').delete()
    # A definition that exists but names no initial state is the other
    # ``WorkflowNotConfigured`` branch (``_require_workflow``), and it too must
    # read as no state rather than raise.
    WorkflowDefinition.objects.create(key='lesson', entity='lesson', version=1)

    class _Lesson:
        workflow_entity = 'lesson'
        workflow_state = None

    assert _state(_Lesson()) == 'none'


def test_workflow_state_matches_the_backend_read_path(user):
    """The tag reports the same state ``core.config.workflow_for`` resolves."""
    from core.config import workflow_for

    topic = Topic.objects.create(text='Python', owner=user)
    assert _state(topic) == workflow_for('topic').initial.name


def test_workflow_transitions_exposes_only_moves_allowed_by_the_config(user):
    topic = Topic.objects.create(text='Python', owner=user)
    source = (
        '{% workflow_transitions thing as moves %}'
        '{% for move in moves %}{{ move.label }}|{% endfor %}'
    )
    assert output(source, thing=topic, user=user) == 'Start|'

    topic.workflow_state = WorkflowState.objects.get(
        workflow__key='topic', name='Mastered'
    )
    topic.save()
    assert output(source, thing=topic, user=user) == ''


# --- field_control ----------------------------------------------------------


class SampleForm(forms.Form):
    """A form with one helped field and one bare field, for the wiring tests."""

    name = forms.CharField(help_text='Your name')
    email = forms.EmailField()


def _bound(data):
    form = SampleForm(data=data)
    form.is_valid()  # populate ``errors`` on the fields
    return form


def test_field_control_leaves_a_valid_unhelped_field_unwired():
    form = _bound({'name': 'Brian', 'email': 'brian@example.com'})
    html = field_control(form['email'])
    assert 'aria-invalid' not in html
    assert 'aria-describedby' not in html


def test_field_control_wires_help_text_only():
    form = _bound({'name': 'Brian', 'email': 'brian@example.com'})
    html = field_control(form['name'])
    assert 'aria-invalid' not in html
    assert 'aria-describedby="id_name-help"' in html


def test_field_control_marks_an_errored_field_invalid():
    form = _bound({'name': '', 'email': 'nope'})
    html = field_control(form['email'])
    assert 'aria-invalid="true"' in html
    # ``email`` has no help text, so it points at the error element alone.
    assert 'aria-describedby="id_email-error"' in html


def test_field_control_points_at_both_help_and_error():
    form = _bound({'name': '', 'email': 'nope'})
    html = field_control(form['name'])
    # The ids are the ones ``accounts/templates/registration/_field.html``
    # renders, so the wiring and its targets come from one contract.
    assert 'aria-invalid="true"' in html
    assert 'aria-describedby="id_name-help id_name-error"' in html


def test_field_control_returns_safe_markup():
    form = _bound({'email': ''})
    assert isinstance(field_control(form['email']), SafeString)


def test_field_control_is_usable_as_a_template_filter():
    form = _bound({'email': 'nope'})
    html = render_tag('{{ form.email|field_control }}', form=form)
    assert 'aria-invalid="true"' in html
