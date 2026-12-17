"""Phase 9b gate tests: the workflow engine.

``core.workflows`` holds the pure logic -- guard evaluation and the assembled
``Machine`` -- and ``core.config`` is the one read path (``workflow_for``) and
the one sanctioned write (``transition``). The properties that matter are pinned
here: an entity moves only along a defined transition, a guard is data that fails
closed, a terminal state has no way out, and redefining a workflow row changes
what is allowed with no cache flush and no deploy. The layout mirrors the engine:
pure logic first, then resolution, then the write path, then the cache, then the
entity FKs.
"""

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.test import override_settings

from core import audit
from core.config import (
    TransitionNotAllowed,
    WorkflowNotConfigured,
    transition,
    workflow_for,
)
from core.models import WorkflowDefinition, WorkflowState, WorkflowTransition
from core.workflows import (
    GuardDecision,
    WorkflowEntity,
    evaluate_condition,
    evaluate_guard,
)
from learning_logs.models import Entry, Topic

pytestmark = pytest.mark.django_db

_CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'core-workflow-engine-tests',
    }
}


@pytest.fixture(autouse=True)
def isolated_cache():
    """Run each test on a private in-process cache (the project cache is Redis).

    The engine caches the assembled workflow, so a value another test left
    behind would make a cache-invalidation test pass or fail for the wrong
    reason. The cache is swapped for a per-test LocMemCache and cleared.
    """
    with override_settings(CACHES=_CACHES):
        cache.clear()
        yield
        cache.clear()


@pytest.fixture
def events():
    """Capture every audit event for the duration of one test."""
    captured = []
    audit.set_audit_hook(lambda action, fields: captured.append((action, fields)))
    yield captured
    audit.set_audit_hook(None)


@pytest.fixture
def user(db):
    """A persisted user that can own topics."""
    return User.objects.create_user(username='brian', password='test-pass-123')


class StubPolicy:
    """A ``core.workflows.Policy`` that holds the permissions/roles it is given.

    Stands in for the Phase 10 RBAC policy so a guard can be shown to allow as
    well as deny.
    """

    def __init__(self, *, permissions=(), roles=()):
        self._permissions = set(permissions)
        self._roles = set(roles)

    def can(self, permission):
        return permission in self._permissions

    def has_role(self, role):
        return role in self._roles


def make_definition(key, entity='topic', **overrides):
    """A saved ``WorkflowDefinition``."""
    fields = {'key': key, 'entity': entity, 'version': 1}
    fields.update(overrides)
    definition = WorkflowDefinition(**fields)
    definition.save()
    return definition


def make_state(workflow, name, **overrides):
    """A saved ``WorkflowState`` on ``workflow``."""
    fields = {'workflow': workflow, 'name': name}
    fields.update(overrides)
    state = WorkflowState(**fields)
    state.save()
    return state


def make_transition(workflow, from_state, to_state, label='Go', **overrides):
    """A saved ``WorkflowTransition`` (``save`` only, so a bad guard can be stored)."""
    fields = {
        'workflow': workflow,
        'from_state': from_state,
        'to_state': to_state,
        'label': label,
    }
    fields.update(overrides)
    edge = WorkflowTransition(**fields)
    edge.save()
    return edge


def remove_seeded_workflows(*entities):
    WorkflowDefinition.objects.filter(key__in=entities).delete()


# --- workflow_for: resolution ----------------------------------------------


def test_workflow_for_returns_the_seeded_topic_machine():
    machine = workflow_for('topic')
    assert machine.entity == 'topic'
    assert machine.key == 'topic'
    assert machine.initial.name == 'Draft'
    assert machine.is_terminal('Mastered') is True


def test_workflow_for_accepts_an_enum_member_or_its_value():
    assert workflow_for(WorkflowEntity.TOPIC).key == 'topic'
    assert workflow_for('topic').key == 'topic'


def test_workflow_for_accepts_a_reserved_space_argument():
    # Workflows are global in V1.1; the argument is accepted so the signature is
    # stable when per-space lifecycles land.
    assert workflow_for('topic', space=7).key == 'topic'


def test_workflow_for_rejects_an_unknown_entity():
    with pytest.raises(ValueError):
        workflow_for('gadget')


def test_workflow_for_raises_when_no_definition_exists():
    remove_seeded_workflows('lesson')
    with pytest.raises(WorkflowNotConfigured):
        workflow_for('lesson')


def test_workflow_for_raises_when_the_definition_has_no_initial_state():
    remove_seeded_workflows('lesson')
    definition = make_definition('test.noinitial', entity='lesson')
    make_state(definition, 'Only')  # present, but not initial
    with pytest.raises(WorkflowNotConfigured):
        workflow_for('lesson')


def test_workflow_not_configured_is_a_lookup_error():
    assert issubclass(WorkflowNotConfigured, LookupError)


def test_the_definition_keyed_by_the_entity_is_preferred():
    # A second definition for the same entity must not shadow the canonical one.
    other = make_definition('test.topic.alt', entity='topic')
    make_state(other, 'Only', is_initial=True)
    assert workflow_for('topic').key == 'topic'


# --- Machine.decide / allowed ----------------------------------------------


def test_decide_allows_a_defined_edge():
    assert workflow_for('topic').decide('Draft', 'In progress').allowed is True


def test_decide_denies_an_undefined_edge():
    decision = workflow_for('topic').decide('Draft', 'Mastered')
    assert decision.allowed is False
    assert 'no transition' in decision.reason


def test_decide_treats_none_as_the_initial_state():
    machine = workflow_for('topic')
    assert machine.decide(None, 'In progress').allowed is True
    assert machine.decide(None, 'Mastered').allowed is False


def test_a_terminal_state_has_no_way_out():
    machine = workflow_for('topic')
    assert machine.out_edges('Mastered') == ()
    assert machine.allowed('Mastered') == ()


def test_the_engine_refuses_to_leave_a_terminal_state_even_with_an_edge():
    # The seed defines no out-edge from Mastered, so build one past ``clean`` and
    # prove the engine still refuses: ``is_terminal`` is enforced, not a label.
    definition = WorkflowDefinition.objects.get(key='topic')
    mastered = definition.states.get(name='Mastered')
    reviewing = definition.states.get(name='Reviewing')
    make_transition(definition, mastered, reviewing, 'Reopen')  # save, no full_clean
    machine = workflow_for('topic')
    assert machine.decide('Mastered', 'Reviewing').allowed is False
    assert machine.allowed('Mastered') == ()


def test_clean_rejects_an_edge_leaving_a_terminal_state():
    definition = make_definition('test.terminal', entity='lesson')
    done = make_state(definition, 'Done', is_initial=True, is_terminal=True)
    back = make_state(definition, 'Back')
    edge = make_transition(definition, done, back, 'Reopen')
    with pytest.raises(ValidationError) as excinfo:
        edge.full_clean()
    assert 'from_state' in excinfo.value.message_dict


def test_allowed_lists_only_the_open_edges_from_a_state():
    machine = workflow_for('topic')
    assert {edge.to_name for edge in machine.allowed('Reviewing')} == {
        'In progress',
        'Mastered',
    }


# --- guard evaluation: pure -------------------------------------------------


def test_an_empty_guard_is_open():
    assert evaluate_guard({}).allowed is True
    assert evaluate_guard(None).allowed is True


@pytest.mark.parametrize('guard', [[1, 2], [], 0, '', (), False])
def test_a_non_object_guard_denies(guard):
    # ``None`` and ``{}`` are the only open values; every other non-object,
    # truthy or falsy, is a restriction we cannot read, so it denies.
    assert evaluate_guard(guard).allowed is False


def test_an_unknown_guard_key_denies():
    # A typo such as ``premission`` written past ``validate_guard`` must not read
    # as "no guard".
    decision = evaluate_guard({'premission': 'topic.publish'})
    assert decision.allowed is False
    assert 'premission' in decision.reason


def test_a_permission_guard_fails_closed_without_a_policy():
    decision = evaluate_guard({'permission': 'topic.publish'})
    assert decision.allowed is False
    assert 'topic.publish' in decision.reason


def test_a_permission_guard_is_checked_against_the_policy():
    guard = {'permission': 'topic.publish'}
    assert evaluate_guard(guard, policy=StubPolicy(permissions=['topic.publish'])).allowed
    assert not evaluate_guard(guard, policy=StubPolicy()).allowed


def test_a_role_guard_is_checked_against_the_policy():
    guard = {'role': 'moderator'}
    assert evaluate_guard(guard, policy=StubPolicy(roles=['moderator'])).allowed
    assert not evaluate_guard(guard, policy=StubPolicy()).allowed
    # No policy at all fails closed too, the same as a permission guard.
    assert not evaluate_guard(guard).allowed


def test_a_null_valued_guard_key_reads_as_absent():
    # ``validate_guard`` accepts ``{"permission": None}`` as "no such guard", so
    # the evaluator must not read it as an unmet permission.
    assert evaluate_guard({'permission': None}).allowed is True


def test_a_condition_guard_is_evaluated_against_the_context():
    guard = {'condition': {'field': 'owner', 'equals': 'brian'}}
    assert evaluate_guard(guard, context={'owner': 'brian'}).allowed
    assert not evaluate_guard(guard, context={'owner': 'amy'}).allowed
    assert not evaluate_guard(guard, context={}).allowed


@pytest.mark.parametrize(
    'condition,context,expected',
    [
        ({'field': 'x', 'equals': 1}, {'x': 1}, True),
        ({'field': 'x', 'equals': 1}, {'x': 2}, False),
        ({'field': 'x', 'not_equals': 1}, {'x': 2}, True),
        ({'field': 'x', 'not_equals': 1}, {'x': 1}, False),
        ({'field': 'x', 'in': [1, 2]}, {'x': 2}, True),
        ({'field': 'x', 'in': [1, 2]}, {'x': 3}, False),
        ({'field': 'x', 'not_in': [1, 2]}, {'x': 3}, True),
        ({'field': 'x', 'not_in': [1, 2]}, {'x': 1}, False),
        # Anything unevaluable denies rather than allows.
        ({'field': 'missing', 'equals': 1}, {'x': 1}, False),
        ({'field': 'x'}, {'x': 1}, False),  # no operator
        ({'field': 'x', 'equals': 1, 'not_equals': 2}, {'x': 1}, False),  # two ops
        ({'field': 'x', 'bogus': 1}, {'x': 1}, False),  # unknown key
        ({'field': 'x', 'in': 'not-a-list'}, {'x': 1}, False),
    ],
)
def test_condition_grammar(condition, context, expected):
    assert evaluate_condition(condition, context) is expected


def test_a_non_mapping_condition_or_context_denies():
    assert evaluate_condition('x', {}) is False
    assert evaluate_condition({'field': 'x', 'equals': 1}, None) is False


# --- transition: the write path --------------------------------------------


def test_transition_moves_a_new_topic_along_a_defined_edge(user):
    topic = Topic.objects.create(text='Python', owner=user)
    decision = transition(topic, 'In progress')
    assert isinstance(decision, GuardDecision)
    topic.refresh_from_db()
    assert topic.workflow_state.name == 'In progress'


def test_the_first_transition_is_recorded_from_the_initial_state(user, events):
    topic = Topic.objects.create(text='Python', owner=user)
    transition(topic, 'In progress')
    event = [e for e in events if e[0] == 'workflow.transition'][0][1]
    assert event['entity'] == 'topic'
    assert event['from_state'] == 'Draft'
    assert event['to_state'] == 'In progress'


def test_transition_refuses_an_undefined_move_and_keeps_the_state(user):
    topic = Topic.objects.create(text='Python', owner=user)
    with pytest.raises(TransitionNotAllowed):
        transition(topic, 'Mastered')
    topic.refresh_from_db()
    assert topic.workflow_state is None


def test_a_refused_transition_is_audited(user, events):
    topic = Topic.objects.create(text='Python', owner=user)
    with pytest.raises(TransitionNotAllowed):
        transition(topic, 'Mastered')
    denied = [e for e in events if e[0] == 'workflow.transition.denied']
    assert denied and denied[0][1]['to_state'] == 'Mastered'


def test_transition_refuses_a_move_out_of_a_terminal_state(user):
    topic = Topic.objects.create(text='Python', owner=user)
    transition(topic, 'In progress')
    transition(topic, 'Reviewing')
    transition(topic, 'Mastered')
    with pytest.raises(TransitionNotAllowed):
        transition(topic, 'In progress')
    topic.refresh_from_db()
    assert topic.workflow_state.name == 'Mastered'


def test_transition_accepts_a_state_row(user):
    topic = Topic.objects.create(text='Python', owner=user)
    state = WorkflowState.objects.get(workflow__key='topic', name='In progress')
    transition(topic, state)
    topic.refresh_from_db()
    assert topic.workflow_state == state


def test_transition_rejects_a_target_state_from_another_workflow(user):
    topic = Topic.objects.create(text='Python', owner=user)
    foreign = WorkflowState.objects.get(workflow__key='entry', name='In progress')
    with pytest.raises(TransitionNotAllowed):
        transition(topic, foreign)


def test_transition_rejects_an_entity_whose_current_state_is_foreign(user):
    entry_state = WorkflowState.objects.get(workflow__key='entry', name='In progress')
    topic = Topic.objects.create(text='Python', owner=user, workflow_state=entry_state)
    with pytest.raises(TransitionNotAllowed):
        transition(topic, 'Reviewing')


def test_transition_requires_a_workflow_governed_entity(user):
    with pytest.raises(TypeError):
        transition(user, 'In progress')


def test_a_permission_guard_fails_closed_then_allows_with_a_policy(user):
    definition = WorkflowDefinition.objects.get(key='topic')
    edge = WorkflowTransition.objects.get(
        workflow=definition,
        from_state__name='In progress',
        to_state__name='Reviewing',
    )
    edge.guard = {'permission': 'topic.review'}
    edge.save()

    topic = Topic.objects.create(text='Python', owner=user)
    transition(topic, 'In progress')
    with pytest.raises(TransitionNotAllowed):
        transition(topic, 'Reviewing')
    topic.refresh_from_db()
    assert topic.workflow_state.name == 'In progress'

    policy = StubPolicy(permissions=['topic.review'])
    transition(topic, 'Reviewing', policy=policy)
    topic.refresh_from_db()
    assert topic.workflow_state.name == 'Reviewing'


def test_a_malformed_guard_written_past_clean_denies_the_move(user):
    definition = WorkflowDefinition.objects.get(key='topic')
    edge = WorkflowTransition.objects.get(
        workflow=definition,
        from_state__name='Draft',
        to_state__name='In progress',
    )
    # A writer that skips ``full_clean`` lands a typo'd guard. The engine must
    # read it as a restriction (deny), never as "no guard" (open).
    edge.guard = {'premission': 'topic.publish'}
    edge.save()
    topic = Topic.objects.create(text='Python', owner=user)
    with pytest.raises(TransitionNotAllowed):
        transition(topic, 'In progress')
    topic.refresh_from_db()
    assert topic.workflow_state is None


# --- caching ----------------------------------------------------------------


def test_the_machine_is_served_from_the_cache():
    workflow_for('topic')
    # ``.update`` bypasses ``save`` and therefore the invalidation hook, so the
    # cached row must come back unchanged. This is what proves the read path
    # caches instead of re-reading the rows on every call.
    WorkflowDefinition.objects.filter(key='topic').update(version=99)
    assert workflow_for('topic').version == 1


def test_a_new_definition_clears_a_cached_miss():
    remove_seeded_workflows('lesson')
    with pytest.raises(WorkflowNotConfigured):
        workflow_for('lesson')
    definition = make_definition('lesson', entity='lesson')
    make_state(definition, 'Draft', is_initial=True)
    assert workflow_for('lesson').initial.name == 'Draft'


def test_an_added_transition_is_reflected_without_a_flush():
    assert workflow_for('topic').decide('Draft', 'Mastered').allowed is False
    definition = WorkflowDefinition.objects.get(key='topic')
    draft = definition.states.get(name='Draft')
    mastered = definition.states.get(name='Mastered')
    make_transition(definition, draft, mastered, 'Jump')
    assert workflow_for('topic').decide('Draft', 'Mastered').allowed is True


def test_an_edited_state_is_reflected_without_a_flush():
    assert workflow_for('topic').is_terminal('Mastered') is True
    definition = WorkflowDefinition.objects.get(key='topic')
    mastered = definition.states.get(name='Mastered')
    mastered.is_terminal = False
    mastered.save()
    assert workflow_for('topic').is_terminal('Mastered') is False


def test_a_deleted_transition_is_reflected_without_a_flush():
    definition = WorkflowDefinition.objects.get(key='topic')
    edge = WorkflowTransition.objects.get(
        workflow=definition,
        from_state__name='Draft',
        to_state__name='In progress',
    )
    assert workflow_for('topic').decide('Draft', 'In progress').allowed is True
    edge.delete()
    assert workflow_for('topic').decide('Draft', 'In progress').allowed is False


def test_a_cross_workflow_edge_is_dropped_by_the_engine():
    topic_def = WorkflowDefinition.objects.get(key='topic')
    entry_def = WorkflowDefinition.objects.get(key='entry')
    draft = topic_def.states.get(name='Draft')
    foreign = entry_def.states.get(name='Mastered')  # a state of the *entry* workflow
    # A raw save with no ``full_clean`` creates a cross-workflow edge the write
    # check would have blocked, and its endpoint name collides with a topic state.
    # The engine must validate the row it resolves, not trust it.
    WorkflowTransition.objects.create(
        workflow=topic_def, from_state=draft, to_state=foreign, label='Bad', guard={}
    )
    machine = workflow_for('topic')
    assert machine.edge('Draft', 'Mastered') is None
    assert [edge.to_name for edge in machine.out_edges('Draft')] == ['In progress']


def test_repointing_a_definition_clears_the_old_entity_cache():
    # A save that moves a definition from one entity to another must drop the
    # OLD entity's cached assembly, or the entity that no longer has a workflow
    # keeps answering from it for the whole TTL.
    remove_seeded_workflows('lesson', 'roadmap')
    definition = make_definition('lesson.v1', entity='lesson')
    make_state(definition, 'Draft', is_initial=True)
    assert workflow_for('lesson').key == 'lesson.v1'  # caches under 'lesson'

    definition.entity = 'roadmap'
    definition.save()

    # 'lesson' has no definition now, so it must re-resolve and raise rather than
    # serve the definition that has left it.
    with pytest.raises(WorkflowNotConfigured):
        workflow_for('lesson')
    assert workflow_for('roadmap').key == 'lesson.v1'


def test_repointing_a_state_clears_the_old_entity_cache():
    remove_seeded_workflows('lesson', 'roadmap')
    lesson = make_definition('lesson', entity='lesson')
    state = make_state(lesson, 'Draft', is_initial=True)
    assert workflow_for('lesson').initial.name == 'Draft'  # caches under 'lesson'

    # Move the state onto a definition that governs a different entity.
    roadmap = make_definition('roadmap', entity='roadmap')
    make_state(roadmap, 'Parked')  # not initial, so the move keeps one initial
    state.workflow = roadmap
    state.save()

    # 'lesson' is left with no states, so it must re-resolve to "no initial
    # state" rather than answer from the assembly that still held Draft.
    with pytest.raises(WorkflowNotConfigured):
        workflow_for('lesson')


def test_repointing_a_transition_clears_the_old_entity_cache():
    remove_seeded_workflows('lesson', 'roadmap')
    lesson = make_definition('lesson', entity='lesson')
    draft = make_state(lesson, 'Draft', is_initial=True)
    done = make_state(lesson, 'Done')
    edge = make_transition(lesson, draft, done, 'Finish')
    assert workflow_for('lesson').decide('Draft', 'Done').allowed is True

    # Move the edge onto another entity's workflow, endpoints and all.
    roadmap = make_definition('roadmap', entity='roadmap')
    r_draft = make_state(roadmap, 'Draft', is_initial=True)
    r_done = make_state(roadmap, 'Done')
    edge.workflow = roadmap
    edge.from_state = r_draft
    edge.to_state = r_done
    edge.save()

    # 'lesson' loses the edge; a stale cached assembly would still allow the move.
    assert workflow_for('lesson').decide('Draft', 'Done').allowed is False
    assert workflow_for('roadmap').decide('Draft', 'Done').allowed is True


# --- entity FKs -------------------------------------------------------------


def test_topic_and_entry_declare_their_workflow_entity():
    assert Topic.workflow_entity == 'topic'
    assert Entry.workflow_entity == 'entry'


def test_a_new_entity_starts_with_no_workflow_state(user):
    topic = Topic.objects.create(text='Python', owner=user)
    assert topic.workflow_state is None


def test_deleting_an_in_use_state_is_blocked_without_changing_entity_fk(user):
    definition = make_definition('test.setnull', entity='topic')
    state = make_state(definition, 'Solo')
    topic = Topic.objects.create(text='Python', owner=user, workflow_state=state)
    with pytest.raises(ValidationError, match='Move those records'):
        state.delete()
    topic.refresh_from_db()
    assert topic.workflow_state == state
