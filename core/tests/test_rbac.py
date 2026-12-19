"""Phase 10 gate tests: RBAC models and ``has()``.

Authorization is grants in the database, never ``is_staff`` (plan §1.4). The
properties that matter are pinned here: a user's effective permission resolves
through their role assignments (direct or through a group), a grant is scoped to
one space or everywhere and reaches only where its scope says, an unempowered
user is denied, and Django's own admin permissions stay a separate mechanism.
The read path is never cached, so a revoked grant or a redefined role takes
effect on the very next check -- that is the plan's "no deploy" acceptance, and
it is proven by mutating a row and re-asking. The layout mirrors the engine it
tests: pure scope logic first, then each model, then the read path, then the
policy adapter wired through the workflow engine, then the seed, then the admin.
"""

from types import SimpleNamespace

import pytest
from django.contrib import admin
from django.contrib.auth.models import AnonymousUser, Group, User
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import override_settings
from django.urls import reverse
from django.utils.functional import SimpleLazyObject

from core import audit
from core.admin import PermissionAdmin, RoleAdmin, RoleAssignmentAdmin
from core.config import (
    TransitionNotAllowed,
    has,
    has_role,
    policy_for,
    transition,
)
from core.models import Permission, Role, RoleAssignment, WorkflowDefinition
from core.models import WorkflowTransition
from core.rbac import SUBJECT_FIELDS, GrantScope, scope_matches
from learning_logs.models import Topic

pytestmark = pytest.mark.django_db

_CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'core-rbac-tests',
    }
}


@pytest.fixture(autouse=True)
def isolated_cache():
    """Run each test on a private in-process cache (the project cache is Redis).

    The RBAC read path is deliberately uncached, but ``transition`` resolves and
    caches the assembled workflow, so a value another test left behind would make
    the guard-integration tests pass or fail for the wrong reason. Swap the cache
    for a per-test LocMemCache and clear it.
    """
    with override_settings(CACHES=_CACHES):
        yield


@pytest.fixture
def events():
    """Capture every audit event for the duration of one test."""
    captured = []
    audit.set_audit_hook(lambda action, fields: captured.append((action, fields)))
    yield captured
    audit.set_audit_hook(None)


# --- helpers ----------------------------------------------------------------


def make_permission(codename='doc.publish', **overrides):
    """A ``Permission`` instance, not yet saved."""
    fields = {'codename': codename}
    fields.update(overrides)
    return Permission(**fields)


def _permission(codename='doc.publish'):
    """A saved ``Permission``, returned for use as an M2M target."""
    permission = make_permission(codename)
    permission.save()
    return permission


def make_role(name='test-editor', **overrides):
    """A ``Role`` instance, not yet saved."""
    fields = {'name': name}
    fields.update(overrides)
    return Role(**fields)


def _role(name='test-editor', permissions=()):
    """A saved ``Role``, optionally granting ``permissions``."""
    role = make_role(name)
    role.save()
    if permissions:
        role.permissions.set(permissions)
    return role


def make_assignment(
    role, *, user=None, group=None, scope_type=GrantScope.GLOBAL, scope_id=None
):
    """A ``RoleAssignment`` instance, not yet saved (so ``clean`` can be run)."""
    return RoleAssignment(
        role=role,
        user=user,
        group=group,
        scope_type=scope_type,
        scope_id=scope_id,
    )


def _grant(
    role, *, user=None, group=None, scope_type=GrantScope.GLOBAL, scope_id=None
):
    """A saved ``RoleAssignment`` (``save`` only, so a bad grant can be stored)."""
    return RoleAssignment.objects.create(
        role=role,
        user=user,
        group=group,
        scope_type=scope_type,
        scope_id=scope_id,
    )


@pytest.fixture
def user(db):
    """A persisted user that can be granted role assignments."""
    return User.objects.create_user(username='brian', password='test-pass-123')


# --- scope_matches: the one scope rule (pure) -------------------------------


@pytest.mark.parametrize(
    'scope_type,scope_id,space_id,expected',
    [
        # A global grant reaches everywhere -- a space, another space, or none.
        (GrantScope.GLOBAL, None, None, True),
        (GrantScope.GLOBAL, None, 7, True),
        # A space grant reaches only its own space.
        (GrantScope.SPACE, 7, 7, True),
        (GrantScope.SPACE, 7, 8, False),
        # Outside any space a space grant is invisible.
        (GrantScope.SPACE, 7, None, False),
        # The stored value is the string, not the enum member; both must decide
        # by the same rule since the read path hands this function a DB row.
        ('global', None, 7, True),
        ('space', 7, 7, True),
    ],
)
def test_scope_matches(scope_type, scope_id, space_id, expected):
    assert scope_matches(scope_type, scope_id, space_id) is expected


def test_the_subject_fields_are_user_and_group():
    assert set(SUBJECT_FIELDS) == {'user', 'group'}


# --- Permission -------------------------------------------------------------


@pytest.mark.parametrize('codename', ['Topic', 'no spaces', 'trailing.', '.lead', ''])
def test_bad_permission_codenames_are_rejected(codename):
    with pytest.raises(ValidationError) as excinfo:
        make_permission(codename).full_clean()
    assert 'codename' in excinfo.value.message_dict


def test_permission_codename_is_unique():
    _permission('dup.permission')
    with pytest.raises(ValidationError):
        make_permission('dup.permission').full_clean()
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            make_permission('dup.permission').save()


def test_permission_str_is_the_codename():
    assert str(make_permission('topic.publish')) == 'topic.publish'


def test_permissions_are_ordered_by_codename():
    _permission('zz.probe.one')
    _permission('aa.probe.two')
    got = [
        p.codename
        for p in Permission.objects.filter(codename__contains='.probe.')
    ]
    assert got == ['aa.probe.two', 'zz.probe.one']


def test_saving_a_permission_audits_it(events):
    _permission('audited.permission')
    writes = [e for e in events if e[0] == 'permission.write']
    assert writes and writes[0][1]['codename'] == 'audited.permission'


def test_deleting_a_permission_audits_it(events):
    permission = _permission('deleted.permission')
    permission.delete()
    assert any(
        e[0] == 'permission.delete' and e[1]['codename'] == 'deleted.permission'
        for e in events
    )


# --- Role -------------------------------------------------------------------


@pytest.mark.parametrize('name', ['Editor', 'no spaces', '', 'trailing.'])
def test_bad_role_names_are_rejected(name):
    with pytest.raises(ValidationError) as excinfo:
        make_role(name).full_clean()
    assert 'name' in excinfo.value.message_dict


def test_role_name_is_unique():
    _role('dup-role')
    with pytest.raises(ValidationError):
        make_role('dup-role').full_clean()
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            make_role('dup-role').save()


def test_role_str_is_the_name():
    assert str(make_role('editor')) == 'editor'


def test_a_role_grants_the_permissions_it_names():
    publish = _permission('doc.publish')
    edit = _permission('doc.edit')
    role = _role('test-editor', [publish, edit])
    assert set(role.permissions.values_list('codename', flat=True)) == {
        'doc.publish',
        'doc.edit',
    }


def test_a_role_may_grant_no_permissions():
    assert not _role('test-viewer').permissions.exists()


def test_a_permission_knows_the_roles_that_grant_it():
    publish = _permission('doc.publish')
    role = _role('test-editor', [publish])
    assert list(publish.roles.all()) == [role]


def test_roles_are_ordered_by_name():
    _role('zz.probe.role')
    _role('aa.probe.role')
    got = [r.name for r in Role.objects.filter(name__contains='.probe.')]
    assert got == ['aa.probe.role', 'zz.probe.role']


def test_saving_a_role_audits_it(events):
    _role('audited-role')
    writes = [e for e in events if e[0] == 'role.write']
    assert writes and writes[0][1]['name'] == 'audited-role'


def test_deleting_a_role_audits_it(events):
    role = _role('deleted-role')
    role.delete()
    assert any(
        e[0] == 'role.delete' and e[1]['name'] == 'deleted-role' for e in events
    )


# --- RoleAssignment ---------------------------------------------------------


def test_clean_accepts_a_user_grant():
    make_assignment(_role(), user=User.objects.create_user('amy', password='x')).full_clean()


def test_clean_accepts_a_group_grant():
    make_assignment(_role(), group=Group.objects.create(name='g')).full_clean()


def test_clean_rejects_a_grant_with_no_subject():
    with pytest.raises(ValidationError) as excinfo:
        make_assignment(_role()).full_clean()
    assert 'user' in excinfo.value.message_dict


def test_clean_rejects_a_grant_with_two_subjects():
    role = _role()
    user = User.objects.create_user('amy', password='x')
    group = Group.objects.create(name='g')
    with pytest.raises(ValidationError) as excinfo:
        make_assignment(role, user=user, group=group).full_clean()
    assert 'user' in excinfo.value.message_dict


def test_clean_rejects_a_global_grant_that_names_a_space():
    role = _role()
    user = User.objects.create_user('amy', password='x')
    with pytest.raises(ValidationError) as excinfo:
        make_assignment(
            role, user=user, scope_type=GrantScope.GLOBAL, scope_id=7
        ).full_clean()
    assert 'scope_id' in excinfo.value.message_dict


def test_clean_rejects_a_space_grant_without_a_space():
    role = _role()
    user = User.objects.create_user('amy', password='x')
    with pytest.raises(ValidationError) as excinfo:
        make_assignment(
            role, user=user, scope_type=GrantScope.SPACE, scope_id=None
        ).full_clean()
    assert 'scope_id' in excinfo.value.message_dict


def test_clean_accepts_a_space_grant_naming_a_space():
    role = _role()
    user = User.objects.create_user('amy', password='x')
    make_assignment(
        role, user=user, scope_type=GrantScope.SPACE, scope_id=7
    ).full_clean()


def test_a_subject_less_grant_is_blocked_by_the_database():
    # ``clean`` cannot stop two writers that race, so a check constraint holds the
    # invariant even when ``full_clean`` is bypassed.
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            RoleAssignment.objects.create(role=_role())


def test_a_double_subject_grant_is_blocked_by_the_database():
    role = _role()
    user = User.objects.create_user('amy', password='x')
    group = Group.objects.create(name='g')
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            RoleAssignment.objects.create(role=role, user=user, group=group)


def test_a_global_grant_with_a_space_id_is_blocked_by_the_database():
    role = _role()
    user = User.objects.create_user('amy', password='x')
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            RoleAssignment.objects.create(role=role, user=user, scope_id=7)


def test_a_space_grant_without_a_space_id_is_blocked_by_the_database():
    role = _role()
    user = User.objects.create_user('amy', password='x')
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            RoleAssignment.objects.create(
                role=role, user=user, scope_type=GrantScope.SPACE
            )


def test_assignment_str_names_the_subject_and_scope():
    user = User.objects.create_user('amy', password='x')
    role = _role('test-editor')
    assert (
        str(make_assignment(role, user=user))
        == f'test-editor -> user:{user.pk} [global]'
    )
    assert (
        str(make_assignment(role, user=user, scope_type=GrantScope.SPACE, scope_id=7))
        == f'test-editor -> user:{user.pk} [space:7]'
    )


def test_saving_an_assignment_audits_it(events, user):
    _grant(_role(), user=user)
    writes = [e for e in events if e[0] == 'roleassignment.write']
    assert writes
    assert writes[0][1]['role'] == 'test-editor'
    assert writes[0][1]['user'] == user.pk
    assert writes[0][1]['scope_type'] == 'global'


def test_deleting_an_assignment_audits_it(events, user):
    assignment = _grant(_role(), user=user)
    assignment.delete()
    assert any(
        e[0] == 'roleassignment.delete' and e[1]['role'] == 'test-editor'
        for e in events
    )


# --- has() / has_role(): the grant/deny matrix ------------------------------


def test_a_direct_grant_grants_its_permission(user):
    _grant(_role('test-editor', [_permission('doc.publish')]), user=user)
    assert has(user, 'doc.publish') is True


def test_has_resolves_direct_and_group_grants_in_one_query(user, django_assert_num_queries):
    group = Group.objects.create(name='query-budget-writers')
    _grant(_role('query-budget-role', [_permission('doc.publish')]), group=group)
    user.groups.add(group)
    django_assert_num_queries(1, has, user, 'doc.publish')


def test_a_role_that_lacks_the_permission_is_denied(user):
    _grant(_role('test-viewer', [_permission('doc.read')]), user=user)
    assert has(user, 'doc.publish') is False


def test_a_user_with_no_grants_is_denied(user):
    assert has(user, 'doc.publish') is False


def test_an_unknown_codename_is_denied(user):
    _grant(_role('test-editor', [_permission('doc.publish')]), user=user)
    assert has(user, 'nothing.like.this') is False


def test_the_effective_permission_is_the_union_of_roles(user):
    publish = _permission('doc.publish')
    delete = _permission('doc.delete')
    _grant(_role('test-editor', [publish]), user=user)
    _grant(_role('test-owner', [delete]), user=user)
    assert has(user, 'doc.publish') is True
    assert has(user, 'doc.delete') is True


def test_a_group_grant_flows_to_its_members(user):
    group = Group.objects.create(name='writers')
    _grant(_role('test-editor', [_permission('doc.publish')]), group=group)
    user.groups.add(group)
    assert has(user, 'doc.publish') is True


def test_a_group_grant_does_not_flow_to_a_non_member(user):
    group = Group.objects.create(name='writers')
    _grant(_role('test-editor', [_permission('doc.publish')]), group=group)
    # The user exists but is not in the group.
    assert has(user, 'doc.publish') is False


def test_a_global_grant_applies_with_or_without_a_space(user):
    _grant(_role('test-editor', [_permission('doc.publish')]), user=user)
    assert has(user, 'doc.publish') is True
    assert has(user, 'doc.publish', space=7) is True
    assert has(user, 'doc.publish', space=8) is True


def test_a_space_grant_applies_only_in_its_space(user):
    _grant(
        _role('test-editor', [_permission('doc.publish')]),
        user=user,
        scope_type=GrantScope.SPACE,
        scope_id=7,
    )
    assert has(user, 'doc.publish', space=7) is True
    assert has(user, 'doc.publish', space=8) is False


def test_a_space_grant_is_invisible_when_no_space_is_named(user):
    _grant(
        _role('test-editor', [_permission('doc.publish')]),
        user=user,
        scope_type=GrantScope.SPACE,
        scope_id=7,
    )
    assert has(user, 'doc.publish') is False


def test_a_space_grant_accepts_a_space_instance(user):
    class _Space:
        pk = 7

    _grant(
        _role('test-editor', [_permission('doc.publish')]),
        user=user,
        scope_type=GrantScope.SPACE,
        scope_id=7,
    )
    # The read path accepts whatever carries the space's identity; only ``.pk`` is
    # read, so a model instance (or this stand-in) resolves the same way an int does.
    assert has(user, 'doc.publish', space=_Space()) is True


def test_none_is_denied_everything():
    assert has(None, 'doc.publish') is False
    assert has_role(None, 'test-editor') is False


def test_an_anonymous_user_is_denied_everything():
    assert has(AnonymousUser(), 'doc.publish') is False
    assert has_role(AnonymousUser(), 'test-editor') is False


def test_an_unsaved_user_is_denied_everything():
    # ``is_authenticated`` is True on any ``User`` instance, saved or not, so the
    # gate must also require a persisted row; otherwise the group lookup raises
    # out of an authorization call instead of denying.
    assert has(User(username='ghost'), 'doc.publish') is False
    assert has_role(User(username='ghost'), 'test-editor') is False


def test_a_subject_that_only_claims_to_be_authenticated_is_denied():
    # A boundary object with no grants and no ``groups`` must be denied, not
    # allowed to raise an AttributeError out of the read path -- with or without
    # a pk, so the gate cannot be fooled by one proxy attribute.
    assert has(SimpleNamespace(is_authenticated=True), 'doc.publish') is False
    assert has_role(SimpleNamespace(is_authenticated=True), 'test-editor') is False
    lookalike = SimpleNamespace(is_authenticated=True, pk=1)
    assert has(lookalike, 'doc.publish') is False
    assert has_role(lookalike, 'test-editor') is False


def test_a_lazy_wrapped_user_is_resolved_not_denied(user):
    # ``request.user`` is a SimpleLazyObject wrapping the real user; the type gate
    # must see through the proxy so a legitimate actor is not wrongly denied.
    _grant(_role('test-editor', [_permission('doc.publish')]), user=user)
    lazy = SimpleLazyObject(lambda: User.objects.get(pk=user.pk))
    assert has(lazy, 'doc.publish') is True
    assert has_role(lazy, 'test-editor') is True


def test_a_lazy_wrapped_anonymous_user_is_denied(user):
    assert has(SimpleLazyObject(lambda: AnonymousUser()), 'doc.publish') is False


def test_has_role_matches_a_direct_grant(user):
    _grant(_role('test-moderator'), user=user)
    assert has_role(user, 'test-moderator') is True
    assert has_role(user, 'test-owner') is False


def test_has_role_matches_a_group_grant(user):
    group = Group.objects.create(name='mods')
    _grant(_role('test-moderator'), group=group)
    user.groups.add(group)
    assert has_role(user, 'test-moderator') is True


def test_has_role_respects_scope(user):
    _grant(
        _role('test-moderator'),
        user=user,
        scope_type=GrantScope.SPACE,
        scope_id=7,
    )
    assert has_role(user, 'test-moderator', space=7) is True
    assert has_role(user, 'test-moderator', space=8) is False
    assert has_role(user, 'test-moderator') is False


# --- authorization is not cached (the "no deploy" acceptance) ---------------


def test_revoking_a_grant_denies_the_next_check(user):
    assignment = _grant(_role('test-editor', [_permission('doc.publish')]), user=user)
    assert has(user, 'doc.publish') is True
    assignment.delete()
    assert has(user, 'doc.publish') is False


def test_removing_group_membership_denies_the_next_check(user):
    group = Group.objects.create(name='writers')
    _grant(_role('test-editor', [_permission('doc.publish')]), group=group)
    user.groups.add(group)
    assert has(user, 'doc.publish') is True
    user.groups.remove(group)
    assert has(user, 'doc.publish') is False


def test_redefining_a_role_changes_what_it_grants_immediately(user):
    # The plan's acceptance: redefining a role changes what it authorizes with no
    # deploy. A cache here would hide the change for the whole TTL.
    publish = _permission('doc.publish')
    delete = _permission('doc.delete')
    role = _role('test-editor', [publish])
    _grant(role, user=user)
    assert has(user, 'doc.publish') is True

    role.permissions.set([delete])
    assert has(user, 'doc.publish') is False
    assert has(user, 'doc.delete') is True


# --- Django admin permissions stay separate ---------------------------------


def test_a_domain_grant_is_not_a_django_admin_permission(user):
    _grant(_role('test-editor', [_permission('doc.publish')]), user=user)
    assert has(user, 'doc.publish') is True
    # The two mechanisms are separate: the domain grant writes nothing to
    # Django's own tables, so the user is not staff, holds no Django grants, and
    # Django's own permission check is unaffected.
    user.refresh_from_db()
    assert user.is_staff is False
    assert user.is_superuser is False
    assert user.user_permissions.count() == 0
    assert user.has_perm('core.change_permission') is False


def test_a_django_superuser_is_denied_without_a_domain_grant(user):
    root = User.objects.create_superuser('root', 'root@example.com', 'root-pass-123')
    assert root.is_staff is True
    # ``has`` reads the grant rows, never ``is_staff``: a Django superuser with no
    # role assignment holds no domain permission.
    assert has(root, 'doc.publish') is False


# --- policy_for: the workflow-engine adapter --------------------------------


def test_policy_for_answers_through_the_grants(user):
    role = _role('test-editor', [_permission('doc.publish')])
    _grant(role, user=user)
    policy = policy_for(user)
    assert policy.can('doc.publish') is True
    assert policy.can('doc.delete') is False
    assert policy.has_role('test-editor') is True
    assert policy.has_role('test-owner') is False


def test_policy_for_respects_the_space(user):
    _grant(
        _role('test-editor', [_permission('doc.publish')]),
        user=user,
        scope_type=GrantScope.SPACE,
        scope_id=7,
    )
    assert policy_for(user, space=7).can('doc.publish') is True
    assert policy_for(user, space=8).can('doc.publish') is False


def test_policy_for_none_denies_everything():
    policy = policy_for(None)
    assert policy.can('doc.publish') is False
    assert policy.has_role('test-editor') is False


def _guard_the_first_edge(guard):
    """Put ``guard`` on the seeded topic Draft -> In progress edge."""
    definition = WorkflowDefinition.objects.get(key='topic')
    edge = WorkflowTransition.objects.get(
        workflow=definition,
        from_state__name='Draft',
        to_state__name='In progress',
    )
    edge.guard = guard
    edge.save()


def test_a_workflow_guard_denies_a_user_without_the_named_permission(user):
    # The acceptance endpoint of Phase 10: a transition's guard names the
    # permission as data, and a user with no grant for it is refused.
    _guard_the_first_edge({'permission': 'topic.publish'})
    topic = Topic.objects.create(text='Python', owner=user)
    with pytest.raises(TransitionNotAllowed):
        transition(topic, 'In progress', policy=policy_for(user))
    topic.refresh_from_db()
    assert topic.workflow_state is None


def test_a_workflow_guard_allows_a_user_granted_the_permission(user):
    _guard_the_first_edge({'permission': 'topic.publish'})
    # The seeded owner role grants topic.publish; granting it to the user makes
    # the guard pass with no code change and no cache flush.
    _grant(Role.objects.get(name='owner'), user=user)
    topic = Topic.objects.create(text='Python', owner=user)
    transition(topic, 'In progress', policy=policy_for(user))
    topic.refresh_from_db()
    assert topic.workflow_state.name == 'In progress'


def test_a_role_guard_is_checked_against_the_grants(user):
    _guard_the_first_edge({'role': 'moderator'})
    topic = Topic.objects.create(text='Python', owner=user)
    with pytest.raises(TransitionNotAllowed):
        transition(topic, 'In progress', policy=policy_for(user))

    _grant(Role.objects.get(name='moderator'), user=user)
    transition(topic, 'In progress', policy=policy_for(user))
    topic.refresh_from_db()
    assert topic.workflow_state.name == 'In progress'


# --- Seed integrity ---------------------------------------------------------

SEEDED_PERMISSIONS = {
    'topic.view',
    'entry.view',
    'collection.view',
    'bookmark.manage',
    'tag.manage',
    'topic.publish',
    'topic.edit',
    'topic.delete',
    'entry.create',
    'entry.edit',
    'entry.delete',
    'space.moderate',
    'collection.manage',
    'quiz.view',
    'quiz.manage',
    'self_assessment.manage',
    'api.token.create',
    'deck.manage',
}

SEEDED_ROLES = {
    'owner': {
        'topic.view', 'entry.view', 'collection.view', 'bookmark.manage', 'tag.manage',
        'topic.publish',
        'topic.edit',
        'topic.delete',
        'entry.create',
        'entry.edit',
        'entry.delete',
        'collection.manage',
        'quiz.view', 'quiz.manage', 'self_assessment.manage',
        'api.token.create', 'deck.manage',
    },
    'editor': {
        'topic.view', 'entry.view', 'collection.view', 'bookmark.manage', 'tag.manage',
        'topic.publish', 'topic.edit', 'entry.create', 'entry.edit',
        'quiz.view', 'quiz.manage', 'self_assessment.manage',
        'deck.manage',
    },
    'viewer': {'topic.view', 'entry.view', 'collection.view', 'bookmark.manage', 'quiz.view', 'self_assessment.manage'},
    'moderator': {
        'topic.view', 'entry.view', 'collection.view', 'bookmark.manage', 'tag.manage',
        'space.moderate', 'topic.publish', 'entry.edit',
    },
}


def test_domain_permissions_are_seeded():
    seeded = set(Permission.objects.values_list('codename', flat=True))
    assert SEEDED_PERMISSIONS <= seeded


@pytest.mark.parametrize('name', sorted(SEEDED_ROLES))
def test_each_seeded_role_grants_exactly_its_permissions(name):
    role = Role.objects.get(name=name)
    granted = set(role.permissions.values_list('codename', flat=True))
    assert granted == SEEDED_ROLES[name]


def test_viewer_gets_read_and_personal_actions_but_not_content_writes():
    granted = set(Role.objects.get(name='viewer').permissions.values_list('codename', flat=True))
    assert granted == {'topic.view', 'entry.view', 'collection.view', 'bookmark.manage', 'quiz.view', 'self_assessment.manage'}


def test_no_role_assignments_are_seeded():
    # A grant is to a specific subject and is created by the system or an
    # operator, never by the migration.
    assert not RoleAssignment.objects.exists()


# --- Admin ------------------------------------------------------------------


@pytest.fixture
def admin_client(client):
    root = User.objects.create_superuser('root', 'root@example.com', 'root-pass-123')
    client.force_login(root)
    return client


def test_the_rbac_admins_are_registered():
    assert isinstance(admin.site._registry[Permission], PermissionAdmin)
    assert isinstance(admin.site._registry[Role], RoleAdmin)
    assert isinstance(admin.site._registry[RoleAssignment], RoleAssignmentAdmin)


def test_the_rbac_admin_pages_render(admin_client):
    for path in (
        'admin:core_permission_changelist',
        'admin:core_permission_add',
        'admin:core_role_changelist',
        'admin:core_role_add',
        'admin:core_roleassignment_changelist',
        'admin:core_roleassignment_add',
    ):
        assert admin_client.get(reverse(path)).status_code == 200


def test_admin_creates_a_permission(admin_client):
    response = admin_client.post(
        reverse('admin:core_permission_add'),
        {'codename': 'test.admin.perm', 'description': 'from the admin'},
    )
    assert response.status_code == 302
    assert Permission.objects.filter(codename='test.admin.perm').exists()


def test_admin_creates_a_role_with_permissions(admin_client):
    permission = _permission('test.admin.granted')
    response = admin_client.post(
        reverse('admin:core_role_add'),
        {
            'name': 'test.admin.role',
            'description': '',
            'permissions': [str(permission.pk)],
        },
    )
    assert response.status_code == 302
    role = Role.objects.get(name='test.admin.role')
    assert set(role.permissions.values_list('codename', flat=True)) == {
        'test.admin.granted'
    }


def test_admin_creates_a_user_grant(admin_client):
    role = Role.objects.get(name='owner')
    user = User.objects.create_user('amy', password='x')
    response = admin_client.post(
        reverse('admin:core_roleassignment_add'),
        {
            'role': str(role.pk),
            'user': str(user.pk),
            'group': '',
            'scope_type': 'global',
            'scope_id': '',
        },
    )
    assert response.status_code == 302
    assert RoleAssignment.objects.filter(role=role, user=user).exists()


def test_admin_rejects_a_grant_with_no_subject(admin_client):
    role = Role.objects.get(name='owner')
    response = admin_client.post(
        reverse('admin:core_roleassignment_add'),
        {
            'role': str(role.pk),
            'user': '',
            'group': '',
            'scope_type': 'global',
            'scope_id': '',
        },
    )
    assert response.status_code == 200
    assert not RoleAssignment.objects.filter(role=role).exists()


def test_admin_role_changelist_shows_grant_counts(admin_client):
    response = admin_client.get(reverse('admin:core_role_changelist'))
    assert response.status_code == 200
    # The seeded owner role has explicit read, write, tag, collection, and
    # bookmark grants and has no assignments.
    html = response.content.decode()
    owner_permission_count = Role.objects.get(name='owner').permissions.count()
    assert owner_permission_count == 17
    assert f'field-permission_count">{owner_permission_count}<' in html
