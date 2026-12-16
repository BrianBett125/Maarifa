"""Phase 9a gate tests: the workflow models, from the pure guard gate to the admin.

A workflow is a state machine stored as rows, so an entity's lifecycle is data an
operator can redefine without a deploy. The properties that matter are pinned
here: a guard is validated at write time, a workflow's structure holds together
(exactly one initial state, edges stay inside one workflow, no duplicate edge),
the two V1.1 lifecycles seed intact, and every row is editable in the admin. The
layout mirrors the engine it tests -- pure logic first, then each model, then the
seed, then the admin.
"""

import pytest
from django.contrib import admin
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.urls import reverse

from core import audit
from core.admin import (
    WorkflowDefinitionAdmin,
    WorkflowStateAdmin,
    WorkflowTransitionAdmin,
)
from core.models import WorkflowDefinition, WorkflowState, WorkflowTransition
from core.workflows import validate_guard
from learning_logs.models import Entry, Topic

pytestmark = pytest.mark.django_db


@pytest.fixture
def events():
    """Capture every audit event for the duration of one test."""
    captured = []
    audit.set_audit_hook(lambda action, fields: captured.append((action, fields)))
    yield captured
    audit.set_audit_hook(None)


def make_definition(key='test.workflow', entity='topic', **overrides):
    """A valid ``WorkflowDefinition`` instance, not yet saved."""
    fields = {'key': key, 'entity': entity, 'version': 1}
    fields.update(overrides)
    return WorkflowDefinition(**fields)


def make_state(workflow, name='Draft', **overrides):
    """A ``WorkflowState`` on ``workflow``, not yet saved."""
    fields = {'workflow': workflow, 'name': name}
    fields.update(overrides)
    return WorkflowState(**fields)


def make_transition(workflow, from_state, to_state, label='Go', **overrides):
    """A ``WorkflowTransition`` on ``workflow``, not yet saved."""
    fields = {
        'workflow': workflow,
        'from_state': from_state,
        'to_state': to_state,
        'label': label,
    }
    fields.update(overrides)
    return WorkflowTransition(**fields)


def _workflow(key='test.workflow', entity='topic'):
    """A saved definition, returned for use as a foreign key."""
    definition = make_definition(key, entity)
    definition.save()
    return definition


# --- validate_guard (write time) --------------------------------------------


@pytest.mark.parametrize(
    'guard',
    [
        {},
        {'role': 'moderator'},
        {'permission': 'topic.publish'},
        {'condition': {'field': 'owner', 'equals': 'request.user'}},
        {'permission': 'topic.publish', 'condition': {'x': 1}},
        # An explicit null reads as "no such guard", the way a null rollout
        # percentage reads as absent.
        {'permission': None},
    ],
)
def test_valid_guards_pass(guard):
    validate_guard(guard)


@pytest.mark.parametrize(
    'guard',
    [
        None,
        [1, 2],
        'role',
        {'premission': 'typo'},
        {'role': ''},
        {'role': '   '},
        {'role': 5},
        {'condition': 'not-an-object'},
        {'condition': [1, 2]},
    ],
)
def test_invalid_guards_are_rejected(guard):
    with pytest.raises(ValueError):
        validate_guard(guard)


# --- WorkflowDefinition -----------------------------------------------------


@pytest.mark.parametrize('key', ['Topic', 'no spaces', 'trailing.', '.lead', ''])
def test_bad_definition_keys_are_rejected(key):
    with pytest.raises(ValidationError) as excinfo:
        make_definition(key=key).full_clean()
    assert 'key' in excinfo.value.message_dict


def test_definition_key_is_unique():
    _workflow('test.unique')
    with pytest.raises(ValidationError):
        make_definition('test.unique').full_clean()


@pytest.mark.parametrize('entity', ['topic', 'entry', 'lesson', 'roadmap', 'task'])
def test_every_declared_entity_is_accepted(entity):
    make_definition('test.entity', entity=entity).full_clean()


def test_an_unknown_entity_is_rejected():
    with pytest.raises(ValidationError) as excinfo:
        make_definition('test.entity', entity='gadget').full_clean()
    assert 'entity' in excinfo.value.message_dict


def test_definition_str_names_key_entity_and_version():
    assert str(make_definition('topic', entity='topic', version=2)) == 'topic (topic) v2'


def test_saving_a_definition_audits_it(events):
    _workflow('audited.workflow')
    writes = [e for e in events if e[0] == 'workflowdefinition.write']
    assert writes and writes[0][1]['key'] == 'audited.workflow'
    assert writes[0][1]['entity'] == 'topic'


def test_deleting_a_definition_audits_it(events):
    definition = _workflow('deleted.workflow')
    definition.delete()
    assert any(
        e[0] == 'workflowdefinition.delete' and e[1]['key'] == 'deleted.workflow'
        for e in events
    )


# --- WorkflowState ----------------------------------------------------------


def test_a_state_needs_a_name():
    definition = _workflow()
    with pytest.raises(ValidationError) as excinfo:
        make_state(definition, name='   ').full_clean()
    assert 'name' in excinfo.value.message_dict


def test_state_names_are_unique_within_a_workflow():
    definition = _workflow()
    make_state(definition, 'Draft').save()
    with pytest.raises(ValidationError):
        make_state(definition, 'Draft').full_clean()
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            make_state(definition, 'Draft').save()


def test_the_same_state_name_is_allowed_in_another_workflow():
    a = _workflow('test.wf.a')
    b = _workflow('test.wf.b', entity='entry')
    make_state(a, 'Draft').save()
    make_state(b, 'Draft').save()
    # Scoped to the two workflows under test: the seed migration also defines a
    # 'Draft' state on the topic and entry workflows.
    assert WorkflowState.objects.filter(workflow__in=[a, b], name='Draft').count() == 2


def test_a_second_initial_state_is_rejected_by_clean():
    definition = _workflow()
    make_state(definition, 'Draft', is_initial=True).save()
    with pytest.raises(ValidationError) as excinfo:
        make_state(definition, 'Other', is_initial=True).full_clean()
    assert 'is_initial' in excinfo.value.message_dict


def test_a_second_initial_state_is_blocked_by_the_database():
    # ``clean`` cannot stop two writers that race, so a partial unique constraint
    # holds the invariant even when ``full_clean`` is bypassed.
    definition = _workflow()
    make_state(definition, 'Draft', is_initial=True).save()
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            make_state(definition, 'Other', is_initial=True).save()


def test_each_workflow_may_have_its_own_initial_state():
    a = _workflow('test.wf.a')
    b = _workflow('test.wf.b', entity='entry')
    make_state(a, 'Draft', is_initial=True).save()
    make_state(b, 'Draft', is_initial=True).save()
    # Scoped to the two workflows under test: the seed also marks one initial
    # state on each of the topic and entry workflows.
    assert WorkflowState.objects.filter(workflow__in=[a, b], is_initial=True).count() == 2


def test_states_are_ordered_by_order_then_name():
    definition = _workflow()
    make_state(definition, 'Third', order=2).save()
    make_state(definition, 'First', order=0).save()
    make_state(definition, 'Second', order=1).save()
    assert [s.name for s in definition.states.all()] == ['First', 'Second', 'Third']


def test_saving_a_state_audits_it(events):
    definition = _workflow()
    make_state(definition, 'Draft', is_initial=True).save()
    writes = [e for e in events if e[0] == 'workflowstate.write']
    assert writes and writes[0][1]['name'] == 'Draft'
    assert writes[0][1]['is_initial'] is True


def test_deleting_a_state_audits_it(events):
    definition = _workflow()
    state = make_state(definition, 'Draft')
    state.save()
    state.delete()
    assert any(
        e[0] == 'workflowstate.delete' and e[1]['name'] == 'Draft' for e in events
    )


def test_cannot_delete_a_workflows_last_initial_state():
    definition = _workflow('state.last.initial')
    initial = make_state(definition, 'Draft', is_initial=True)
    initial.save()

    with pytest.raises(ValidationError, match='last initial state'):
        initial.delete()

    assert WorkflowState.objects.filter(pk=initial.pk).exists()


def test_deleting_a_state_used_by_a_live_topic_is_blocked():
    definition = _workflow('state.used.topic')
    state = make_state(definition, 'Active')
    state.save()
    owner = User.objects.create_user(username='state-topic-owner')
    topic = Topic.objects.create(owner=owner, text='State use', workflow_state=state)

    with pytest.raises(ValidationError, match='Move those records'):
        state.delete()

    topic.refresh_from_db()
    assert topic.workflow_state_id == state.pk


def test_bulk_delete_of_a_state_used_by_an_entry_is_blocked():
    definition = _workflow('state.used.entry')
    state = make_state(definition, 'Active')
    state.save()
    owner = User.objects.create_user(username='state-entry-owner')
    topic = Topic.objects.create(owner=owner, text='Entry state use')
    Entry.objects.create(topic=topic, body_markdown='Saved note', workflow_state=state)

    with pytest.raises(ValidationError, match='Move those records'):
        WorkflowState.objects.filter(pk=state.pk).delete()

    assert WorkflowState.objects.filter(pk=state.pk).exists()


def test_a_soft_deleted_record_still_blocks_state_removal():
    definition = _workflow('state.used.trash')
    state = make_state(definition, 'Active')
    state.save()
    owner = User.objects.create_user(username='state-trash-owner')
    topic = Topic.objects.create(owner=owner, text='Trashed state use', workflow_state=state)
    topic.delete()

    with pytest.raises(ValidationError, match='Move those records'):
        state.delete()


def test_deleting_a_workflow_definition_cannot_cascade_through_used_states():
    definition = _workflow('state.used.definition')
    state = make_state(definition, 'Active')
    state.save()
    owner = User.objects.create_user(username='state-definition-owner')
    Topic.objects.create(owner=owner, text='Definition state use', workflow_state=state)

    with pytest.raises(ValidationError, match='Move those records'):
        definition.delete()

    assert WorkflowState.objects.filter(pk=state.pk).exists()


def test_bulk_deleting_a_workflow_definition_cannot_cascade_through_used_states():
    definition = _workflow('state.used.bulk-definition')
    state = make_state(definition, 'Active')
    state.save()
    owner = User.objects.create_user(username='state-bulk-definition-owner')
    Topic.objects.create(owner=owner, text='Bulk definition state use', workflow_state=state)

    with pytest.raises(ValidationError, match='Move those records'):
        WorkflowDefinition.objects.filter(pk=definition.pk).delete()

    assert WorkflowDefinition.objects.filter(pk=definition.pk).exists()
    assert WorkflowState.objects.filter(pk=state.pk).exists()


# --- WorkflowTransition -----------------------------------------------------


def test_clean_accepts_a_transition_within_one_workflow():
    definition = _workflow()
    a = make_state(definition, 'A', is_initial=True)
    a.save()
    b = make_state(definition, 'B')
    b.save()
    make_transition(
        definition, a, b, 'Go', guard={'permission': 'topic.publish'}
    ).full_clean()


def test_clean_rejects_a_transition_whose_from_state_is_foreign():
    a = _workflow('test.wf.a')
    b = _workflow('test.wf.b', entity='entry')
    own = make_state(a, 'A', is_initial=True)
    own.save()
    foreign = make_state(b, 'B', is_initial=True)
    foreign.save()
    with pytest.raises(ValidationError) as excinfo:
        make_transition(a, foreign, own, 'Go').full_clean()
    assert 'from_state' in excinfo.value.message_dict


def test_clean_rejects_a_transition_whose_to_state_is_foreign():
    a = _workflow('test.wf.a')
    b = _workflow('test.wf.b', entity='entry')
    own = make_state(a, 'A', is_initial=True)
    own.save()
    foreign = make_state(b, 'B', is_initial=True)
    foreign.save()
    with pytest.raises(ValidationError) as excinfo:
        make_transition(a, own, foreign, 'Go').full_clean()
    assert 'to_state' in excinfo.value.message_dict


def test_clean_rejects_a_bad_guard():
    definition = _workflow()
    a = make_state(definition, 'A', is_initial=True)
    a.save()
    b = make_state(definition, 'B')
    b.save()
    with pytest.raises(ValidationError) as excinfo:
        make_transition(definition, a, b, 'Go', guard={'premission': 'x'}).full_clean()
    assert 'guard' in excinfo.value.message_dict


def test_two_transitions_cannot_share_an_edge():
    definition = _workflow()
    a = make_state(definition, 'A', is_initial=True)
    a.save()
    b = make_state(definition, 'B')
    b.save()
    make_transition(definition, a, b, 'First').save()
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            make_transition(definition, a, b, 'Second').save()


def test_transition_str_names_both_states_and_the_label():
    definition = _workflow()
    a = make_state(definition, 'Draft', is_initial=True)
    a.save()
    b = make_state(definition, 'Reviewing')
    b.save()
    assert str(make_transition(definition, a, b, 'Submit')) == 'Draft -> Reviewing (Submit)'


def test_saving_a_transition_audits_it(events):
    definition = _workflow()
    a = make_state(definition, 'Draft', is_initial=True)
    a.save()
    b = make_state(definition, 'Reviewing')
    b.save()
    make_transition(definition, a, b, 'Submit').save()
    writes = [e for e in events if e[0] == 'workflowtransition.write']
    assert writes and writes[0][1]['edge'] == 'Draft->Reviewing'


def test_deleting_a_transition_audits_it(events):
    definition = _workflow()
    a = make_state(definition, 'Draft', is_initial=True)
    a.save()
    b = make_state(definition, 'Reviewing')
    b.save()
    transition = make_transition(definition, a, b, 'Submit')
    transition.save()
    transition.delete()
    assert any(
        e[0] == 'workflowtransition.delete' and e[1]['edge'] == 'Draft->Reviewing'
        for e in events
    )


def test_the_endpoint_check_is_write_path_only():
    # Django 5.2 has no composite foreign key to constrain it, so the
    # endpoint-belongs-to-the-transition's-workflow rule is a ``clean`` check, not
    # a database constraint. ``full_clean`` (which the admin calls) rejects a
    # foreign endpoint; a raw ``save`` skips the check. This pins that boundary so
    # Phase 9b's engine knows to validate the rows it resolves.
    a = _workflow('test.wf.a')
    b = _workflow('test.wf.b', entity='entry')
    own = make_state(a, 'A', is_initial=True)
    own.save()
    foreign = make_state(b, 'B', is_initial=True)
    foreign.save()
    with pytest.raises(ValidationError):
        make_transition(a, foreign, own, 'Go').full_clean()
    make_transition(a, foreign, own, 'Go').save()  # no full_clean: no error
    assert WorkflowTransition.objects.filter(workflow=a, from_state=foreign).exists()


# --- Seed integrity ---------------------------------------------------------


def test_the_two_v1_workflows_are_seeded():
    seeded = {d.key: d for d in WorkflowDefinition.objects.all()}
    assert set(seeded) >= {'topic', 'entry'}
    assert seeded['topic'].entity == 'topic'
    assert seeded['entry'].entity == 'entry'
    assert seeded['topic'].version == 1


@pytest.mark.parametrize('key', ['topic', 'entry'])
def test_each_seeded_workflow_has_its_four_states(key):
    definition = WorkflowDefinition.objects.get(key=key)
    states = list(definition.states.all())
    assert [s.name for s in states] == ['Draft', 'In progress', 'Reviewing', 'Mastered']
    assert [s.order for s in states] == [0, 1, 2, 3]


@pytest.mark.parametrize('key', ['topic', 'entry'])
def test_each_seeded_workflow_has_one_initial_and_one_terminal_state(key):
    definition = WorkflowDefinition.objects.get(key=key)
    assert definition.states.filter(is_initial=True).count() == 1
    assert definition.states.get(is_initial=True).name == 'Draft'
    assert definition.states.filter(is_terminal=True).count() == 1
    assert definition.states.get(is_terminal=True).name == 'Mastered'


@pytest.mark.parametrize('key', ['topic', 'entry'])
def test_each_seeded_workflow_has_its_transitions(key):
    definition = WorkflowDefinition.objects.get(key=key)
    edges = {
        (t.from_state.name, t.to_state.name, t.label)
        for t in definition.transitions.all()
    }
    assert edges == {
        ('Draft', 'In progress', 'Start'),
        ('In progress', 'Reviewing', 'Submit for review'),
        ('Reviewing', 'In progress', 'Send back'),
        ('Reviewing', 'Mastered', 'Master'),
    }
    assert all(t.guard == {} for t in definition.transitions.all())


@pytest.mark.parametrize('key', ['topic', 'entry'])
def test_the_seeded_workflow_is_internally_consistent(key):
    definition = WorkflowDefinition.objects.get(key=key)
    initial = definition.states.get(is_initial=True)
    terminal = definition.states.get(is_terminal=True)
    # Nothing arrives at the initial state; nothing leaves the terminal state.
    assert not initial.incoming_transitions.exists()
    assert not terminal.outgoing_transitions.exists()


# --- Admin ------------------------------------------------------------------


@pytest.fixture
def admin_client(client):
    user = User.objects.create_superuser('root', 'root@example.com', 'root-pass-123')
    client.force_login(user)
    return client


def test_the_workflow_admins_are_registered():
    assert isinstance(admin.site._registry[WorkflowDefinition], WorkflowDefinitionAdmin)
    assert isinstance(admin.site._registry[WorkflowState], WorkflowStateAdmin)
    assert isinstance(admin.site._registry[WorkflowTransition], WorkflowTransitionAdmin)


def test_the_workflow_admin_pages_render(admin_client):
    for path in (
        'admin:core_workflowdefinition_changelist',
        'admin:core_workflowdefinition_add',
        'admin:core_workflowstate_changelist',
        'admin:core_workflowstate_add',
        'admin:core_workflowtransition_changelist',
        'admin:core_workflowtransition_add',
    ):
        assert admin_client.get(reverse(path)).status_code == 200


def test_admin_creates_a_workflow(admin_client):
    response = admin_client.post(
        reverse('admin:core_workflowdefinition_add'),
        {
            'key': 'test.admin.wf',
            'entity': 'topic',
            'version': '1',
            'description': 'from the admin',
        },
    )
    assert response.status_code == 302
    assert WorkflowDefinition.objects.get(key='test.admin.wf').entity == 'topic'


def test_admin_creates_a_state(admin_client):
    definition = _workflow('test.admin.state')
    response = admin_client.post(
        reverse('admin:core_workflowstate_add'),
        {
            'workflow': str(definition.pk),
            'name': 'Draft',
            'is_initial': 'on',
            'is_terminal': '',
            'order': '0',
        },
    )
    assert response.status_code == 302
    assert WorkflowState.objects.filter(
        workflow=definition, name='Draft', is_initial=True
    ).exists()


def test_admin_does_not_offer_delete_for_a_state_in_use(admin_client):
    definition = _workflow('test.admin.in_use')
    state = make_state(definition, 'Active')
    state.save()
    owner = User.objects.create_user(username='admin-state-owner')
    Topic.objects.create(owner=owner, text='Admin state use', workflow_state=state)

    response = admin_client.get(reverse('admin:core_workflowstate_delete', args=[state.pk]))
    assert response.status_code == 403
    assert WorkflowState.objects.filter(pk=state.pk).exists()


def test_admin_does_not_offer_delete_for_a_workflows_last_initial_state(admin_client):
    definition = _workflow('test.admin.last_initial')
    state = make_state(definition, 'Draft', is_initial=True)
    state.save()

    response = admin_client.get(reverse('admin:core_workflowstate_delete', args=[state.pk]))
    assert response.status_code == 403
    assert WorkflowState.objects.filter(pk=state.pk).exists()


def test_admin_rejects_a_second_initial_state(admin_client):
    definition = _workflow('test.admin.twoini')
    make_state(definition, 'Draft', is_initial=True).save()
    response = admin_client.post(
        reverse('admin:core_workflowstate_add'),
        {
            'workflow': str(definition.pk),
            'name': 'Other',
            'is_initial': 'on',
            'is_terminal': '',
            'order': '1',
        },
    )
    assert response.status_code == 200
    assert not WorkflowState.objects.filter(workflow=definition, name='Other').exists()


def test_admin_creates_a_transition(admin_client):
    definition = _workflow('test.admin.trans')
    a = make_state(definition, 'A', is_initial=True)
    a.save()
    b = make_state(definition, 'B')
    b.save()
    response = admin_client.post(
        reverse('admin:core_workflowtransition_add'),
        {
            'workflow': str(definition.pk),
            'from_state': str(a.pk),
            'to_state': str(b.pk),
            'label': 'Go',
            'guard': '{"permission": "topic.publish"}',
        },
    )
    assert response.status_code == 302
    assert WorkflowTransition.objects.get(workflow=definition).guard == {
        'permission': 'topic.publish'
    }


def test_admin_rejects_a_bad_guard(admin_client):
    definition = _workflow('test.admin.badguard')
    a = make_state(definition, 'A', is_initial=True)
    a.save()
    b = make_state(definition, 'B')
    b.save()
    response = admin_client.post(
        reverse('admin:core_workflowtransition_add'),
        {
            'workflow': str(definition.pk),
            'from_state': str(a.pk),
            'to_state': str(b.pk),
            'label': 'Go',
            'guard': '{"premission": "typo"}',
        },
    )
    assert response.status_code == 200
    assert not WorkflowTransition.objects.filter(workflow=definition).exists()


def test_admin_treats_an_empty_guard_as_open(admin_client):
    definition = _workflow('test.admin.emptyguard')
    a = make_state(definition, 'A', is_initial=True)
    a.save()
    b = make_state(definition, 'B')
    b.save()
    response = admin_client.post(
        reverse('admin:core_workflowtransition_add'),
        {
            'workflow': str(definition.pk),
            'from_state': str(a.pk),
            'to_state': str(b.pk),
            'label': 'Go',
            'guard': '',
        },
    )
    assert response.status_code == 302
    assert WorkflowTransition.objects.get(workflow=definition).guard == {}


def test_admin_changelist_survives_a_non_dict_stored_guard(admin_client):
    # A row written outside the validator (hand edit, raw SQL) must not 500 the
    # changelist; the preview degrades to a label like the other previews do.
    definition = _workflow('test.admin.corrupt')
    a = make_state(definition, 'A', is_initial=True)
    a.save()
    b = make_state(definition, 'B')
    b.save()
    WorkflowTransition.objects.create(
        workflow=definition, from_state=a, to_state=b, label='Go', guard=[1, 2]
    )
    response = admin_client.get(reverse('admin:core_workflowtransition_changelist'))
    assert response.status_code == 200
    assert b'(invalid)' in response.content


def test_admin_definition_changelist_shows_child_counts(admin_client):
    response = admin_client.get(reverse('admin:core_workflowdefinition_changelist'))
    assert response.status_code == 200
    # The seeded topic workflow has four states and four transitions. Assert the
    # cells the admin's ``state_count``/``transition_count`` render, not a bare
    # digit: the changelist is full of SVG path digits that a loose match hits.
    html = response.content.decode()
    assert 'field-state_count">4<' in html
    assert 'field-transition_count">4<' in html
