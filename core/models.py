"""Database models for the configuration engine.

Phase 7a introduces ``Setting``: a typed, scoped key/value row. Phase 8 adds
``FeatureFlag``: runtime feature availability. Phase 9a adds the declarative
workflow models -- ``WorkflowDefinition``/``WorkflowState``/
``WorkflowTransition`` -- so an entity's lifecycle is rows, not an
``if status == ...`` chain. This module owns the *storage* contract -- what a
valid row is -- so the admin and programmatic writers share one validation gate.
``core.config`` owns the *read* contract: precedence, caching, and secret
handling for settings, flag evaluation for feature flags, and (Phase 9b)
``workflow_for`` for workflows. Phase 10 adds the RBAC models --
``Permission``/``Role``/``RoleAssignment`` -- so authorization is grants in the
database, never ``is_staff``, and ``core.config.has`` resolves them. Phase 11
adds ``NotificationTemplate`` (message wording as rows, resolved by
``core.config.render_notification``) and ``ScheduleConfig`` (job cadence as
rows, read by the Celery-beat loader in ``core.beat``). Phase 12 adds
``AuditRecord``: the append-only trace every config, admin, and auth write
lands in, written through ``core.audit``.
"""

from django.contrib.auth.models import Group, User
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import models, transaction

from . import audit, flags, notifications, rbac, schedules, workflows
from .crypto import SecretDecryptionError, decrypt, encrypt
from .values import (
    ScopeType,
    ValueType,
    normalize,
    setting_cache_key,
    validate_key,
)


class Setting(models.Model):
    """A typed, scoped, optionally secret configuration value.

    Precedence at read time is user > space > global (see ``core.config``). A
    key is unique within a scope: one global row, one row per user, one row per
    space. ``scope_id`` is the primary key of the scoped object; it is a plain
    integer rather than a foreign key because the scoped object is polymorphic
    (a ``User`` today, a ``Space`` in a later phase) and because the referenced
    model cannot be imported here without a cycle.
    """

    key = models.CharField(
        max_length=200,
        db_index=True,
        validators=[validate_key],
        help_text="Namespaced slug, for example 'search.page_size'.",
    )
    value = models.JSONField(
        help_text=(
            'The stored value. For a secret row this holds the encrypted token, '
            'never the plaintext.'
        )
    )
    value_type = models.CharField(max_length=16, choices=ValueType.choices)
    scope_type = models.CharField(
        max_length=16, choices=ScopeType.choices, default=ScopeType.GLOBAL
    )
    scope_id = models.BigIntegerField(
        null=True,
        blank=True,
        db_index=True,
        help_text='Primary key of the scoped object; empty for a global row.',
    )
    is_secret = models.BooleanField(
        default=False,
        help_text=(
            'Encrypt at rest, never return to a client and never log. For '
            'tenant-level operational secrets only.'
        ),
    )
    description = models.TextField(blank=True)
    updated_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='updated_settings',
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['key', 'scope_type', 'scope_id']
        # A key is unique per scope. Two constraints rather than one because
        # Postgres treats NULLs as distinct in a unique index, so a global row
        # (scope_id NULL) would be exempt from a plain three-column constraint.
        constraints = [
            models.UniqueConstraint(
                fields=['key', 'scope_type', 'scope_id'],
                condition=models.Q(scope_id__isnull=False),
                name='setting_unique_per_scoped_object',
            ),
            models.UniqueConstraint(
                fields=['key', 'scope_type'],
                condition=models.Q(scope_id__isnull=True),
                name='setting_unique_per_global_scope',
            ),
        ]
        indexes = [models.Index(fields=['key', 'scope_type'], name='setting_key_scope_idx')]

    def __str__(self):
        return f'{self.key} [{self.scope_label()}]'

    def scope_label(self):
        """A short human label for the scope, used by ``__str__`` and the admin."""
        if self.scope_id is None:
            return self.scope_type
        return f'{self.scope_type}:{self.scope_id}'

    def get_plain_value(self):
        """The logical value: decrypted for a secret row, raw otherwise."""
        if self.is_secret and self.value is not None:
            return decrypt(self.value)
        return self.value

    def set_plain_value(self, plain):
        """Store ``plain`` as the logical value, encrypting when secret.

        This is the only supported way to write a secret: it keeps the encoding
        rule in one place and means a caller never has to know whether the
        stored form is a token or a plain value.
        """
        self.value = encrypt(plain) if self.is_secret else plain

    def resolved_value(self):
        """The logical value normalised against ``value_type``.

        Raises ``ValueError`` when the value does not match its declared type,
        ``SecretDecryptionError`` when a secret cannot be read, and
        ``ImproperlyConfigured`` when the encryption key is missing.
        """
        return normalize(self.get_plain_value(), self.value_type)

    def clean(self):
        super().clean()
        errors = {}

        if self.scope_type == ScopeType.GLOBAL and self.scope_id is not None:
            errors['scope_id'] = 'A global setting must not have a scope_id.'
        elif self.scope_type != ScopeType.GLOBAL and self.scope_id is None:
            errors['scope_id'] = (
                f'A {self.scope_type} setting requires a scope_id.'
            )

        try:
            self.resolved_value()
        except (ValueError, SecretDecryptionError) as exc:
            errors['value'] = str(exc)

        if errors:
            raise ValidationError(errors)

    def _audit_fields(self):
        """The fields every config-write audit event carries.

        A secret's stored value is the ciphertext token, which must not be
        logged either, so a secret row reports only that it is one.
        """
        return {
            'key': self.key,
            'scope': self.scope_label(),
            'is_secret': self.is_secret,
        }

    def _invalidate_cache(self):
        cache.delete(setting_cache_key(self.key, self.scope_type, self.scope_id))

    def save(self, *args, **kwargs):
        # A rename or re-scope would leave the old cache key live for the whole
        # TTL, so capture it before the write and clear it too. Skipped on insert,
        # where there is no previous row.
        previous_cache_key = None
        if self.pk is not None:
            previous = (
                Setting.objects.filter(pk=self.pk)
                .values_list('key', 'scope_type', 'scope_id')
                .first()
            )
            if previous is not None:
                previous_cache_key = setting_cache_key(*previous)
        result = super().save(*args, **kwargs)
        # Clear after the write so the row is committed before the key is dropped.
        # This narrows, but cannot close, the window where a reader that already
        # loaded the pre-write row re-caches it; the TTL bounds that.
        self._invalidate_cache()
        if previous_cache_key is not None and previous_cache_key != setting_cache_key(
            self.key, self.scope_type, self.scope_id
        ):
            cache.delete(previous_cache_key)
        audit.emit('setting.write', **self._audit_fields())
        return result

    def delete(self, *args, **kwargs):
        fields = self._audit_fields()
        result = super().delete(*args, **kwargs)
        self._invalidate_cache()
        audit.emit('setting.delete', **fields)
        return result


class FeatureFlag(models.Model):
    """Runtime feature availability (plan §1.4, Phase 8).

    A flag is global -- one row per feature -- and per-audience targeting lives
    inside ``rollout`` rather than in scoped rows, because a flag answers "is
    this feature on for this subject", not "what value does this key hold". Every
    later feature turns on through a flag row, so it can be dark-launched or
    killed without a deploy. ``core.config.feature_enabled`` is the one read path;
    this model owns the storage contract and the write path.
    """

    key = models.CharField(
        max_length=200,
        unique=True,
        validators=[validate_key],
        help_text="Namespaced slug that names the feature, for example 'quizzes'.",
    )
    enabled = models.BooleanField(
        default=False,
        help_text='The master switch. A disabled flag is off for everyone.',
    )
    rollout = models.JSONField(
        default=dict,
        blank=True,
        help_text=(
            'Optional audience rules: percentage, roles, users, spaces, '
            'not_before, not_after. Empty means on for everyone once enabled.'
        ),
    )
    description = models.TextField(blank=True)
    updated_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='updated_feature_flags',
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['key']
        verbose_name = 'feature flag'
        verbose_name_plural = 'feature flags'

    def __str__(self):
        state = 'on' if self.enabled else 'off'
        return f'{self.key} [{state}]'

    def clean(self):
        super().clean()
        try:
            flags.validate_rollout(self.rollout)
        except ValueError as exc:
            raise ValidationError({'rollout': str(exc)})

    def _invalidate_cache(self):
        cache.delete(flags.flag_cache_key(self.key))

    def save(self, *args, **kwargs):
        # A rename would leave the old key's cached row live for the whole TTL, so
        # capture the stored key before the write and clear it too. Skipped on
        # insert, where there is no previous row.
        previous_key = None
        if self.pk is not None:
            previous_key = (
                FeatureFlag.objects.filter(pk=self.pk)
                .values_list('key', flat=True)
                .first()
            )
        result = super().save(*args, **kwargs)
        # Clear after the write so the row is committed before the key is dropped.
        # This narrows, but cannot close, the window where a reader that already
        # loaded the pre-write row re-caches it; the TTL bounds that.
        self._invalidate_cache()
        if previous_key is not None and previous_key != self.key:
            cache.delete(flags.flag_cache_key(previous_key))
        audit.emit('featureflag.write', key=self.key, enabled=self.enabled)
        return result

    def delete(self, *args, **kwargs):
        key = self.key
        result = super().delete(*args, **kwargs)
        cache.delete(flags.flag_cache_key(key))
        audit.emit('featureflag.delete', key=key)
        return result


def _workflow_states_in_use(state_ids):
    """Return the number of topic and entry rows that reference these states."""
    state_ids = tuple(state_ids)
    if not state_ids:
        return {'topics': 0, 'entries': 0}
    # Import at call time to keep core's model import independent of the domain
    # app while still counting soft-deleted rows, which retain their workflow
    # state and must also be remapped before an operator removes it.
    from learning_logs.models import Entry, Topic

    return {
        'topics': Topic.all_objects.filter(workflow_state_id__in=state_ids).count(),
        'entries': Entry.all_objects.filter(workflow_state_id__in=state_ids).count(),
    }


def _assert_workflow_states_unused(state_ids):
    usage = _workflow_states_in_use(state_ids)
    if usage['topics'] or usage['entries']:
        raise ValidationError(
            'Cannot delete workflow states while topics or entries still use them. '
            'Move those records to another state first.'
        )


def _assert_initial_states_remain(states):
    selected = tuple(state.pk for state in states if state.is_initial)
    if not selected:
        return
    workflows = {
        state.workflow_id for state in states if state.is_initial
    }
    remaining = set(WorkflowState.objects.filter(
        workflow_id__in=workflows,
        is_initial=True,
    ).exclude(pk__in=selected).values_list('workflow_id', flat=True))
    missing = workflows - remaining
    if missing:
        raise ValidationError(
            'Cannot delete the last initial state in a workflow. '
            'Mark a replacement state as initial first.'
        )


class WorkflowStateQuerySet(models.QuerySet):
    """Protect bulk deletes, including Django admin's delete-selected action."""

    def delete(self):
        with transaction.atomic():
            states = list(self.select_related('workflow').select_for_update())
            state_ids = tuple(state.pk for state in states)
            _assert_workflow_states_unused(state_ids)
            _assert_initial_states_remain(states)
            deleted_count, details = 0, {}
            for state in states:
                count, labels = state.delete()
                deleted_count += count
                for label, amount in labels.items():
                    details[label] = details.get(label, 0) + amount
            return deleted_count, details


class WorkflowStateManager(models.Manager.from_queryset(WorkflowStateQuerySet)):
    pass


class WorkflowDefinitionQuerySet(models.QuerySet):
    """Do not cascade-delete workflow states that are assigned to records."""

    def delete(self):
        with transaction.atomic():
            definitions = list(self.select_for_update())
            definition_ids = tuple(definition.pk for definition in definitions)
            state_ids = WorkflowState.objects.select_for_update().filter(
                workflow_id__in=definition_ids
            ).values_list('pk', flat=True)
            _assert_workflow_states_unused(state_ids)
            deleted_count, details = 0, {}
            for definition in definitions:
                count, labels = definition.delete()
                deleted_count += count
                for label, amount in labels.items():
                    details[label] = details.get(label, 0) + amount
            return deleted_count, details


class WorkflowDefinitionManager(models.Manager.from_queryset(WorkflowDefinitionQuerySet)):
    pass


class WorkflowDefinition(models.Model):
    """A declarative state machine for one entity type (plan §1.4, Phase 9a).

    The lifecycle of a topic or an entry is rows here, not an ``if status``
    chain in a view, so an operator redefines it without a deploy. A definition
    owns its states and its transitions; ``core.config.workflow_for`` (Phase 9b)
    is the one read path that resolves the definition for an entity, and
    ``Topic``/``Entry`` carry a ``WorkflowState`` FK. This model owns the storage
    contract and the write path.
    """

    key = models.CharField(
        max_length=200,
        unique=True,
        validators=[validate_key],
        help_text="Namespaced slug naming the lifecycle, for example 'topic'.",
    )
    entity = models.CharField(
        max_length=16,
        choices=workflows.WorkflowEntity.choices,
        db_index=True,
        help_text='The entity type this workflow governs.',
    )
    version = models.PositiveIntegerField(
        default=1,
        help_text=(
            'The revision of the lifecycle. Bump it when the states or '
            'transitions are redefined so dependent code can notice.'
        ),
    )
    description = models.TextField(blank=True)
    updated_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='updated_workflow_definitions',
    )
    updated_at = models.DateTimeField(auto_now=True)

    objects = WorkflowDefinitionManager()

    class Meta:
        ordering = ['entity', 'key']
        verbose_name = 'workflow definition'
        verbose_name_plural = 'workflow definitions'

    def __str__(self):
        return f'{self.key} ({self.entity}) v{self.version}'

    @property
    def is_in_use(self):
        state_ids = self.states.values_list('pk', flat=True)
        return any(_workflow_states_in_use(state_ids).values())

    def save(self, *args, **kwargs):
        # A definition whose entity changed would leave the old entity's cached
        # workflow live for the whole TTL, so capture it before the write.
        previous_entity = None
        if self.pk is not None:
            previous_entity = (
                WorkflowDefinition.objects.filter(pk=self.pk)
                .values_list('entity', flat=True)
                .first()
            )
        result = super().save(*args, **kwargs)
        cache.delete(workflows.workflow_cache_key(self.entity))
        if previous_entity is not None and previous_entity != self.entity:
            cache.delete(workflows.workflow_cache_key(previous_entity))
        audit.emit(
            'workflowdefinition.write',
            key=self.key,
            entity=self.entity,
            version=self.version,
        )
        return result

    def delete(self, *args, **kwargs):
        key, entity = self.key, self.entity
        with transaction.atomic():
            tuple(
                type(self).objects.select_for_update()
                .filter(pk=self.pk).values_list('pk', flat=True)
            )
            state_ids = WorkflowState.objects.select_for_update().filter(
                workflow_id=self.pk
            ).values_list('pk', flat=True)
            _assert_workflow_states_unused(state_ids)
            result = super().delete(*args, **kwargs)
        cache.delete(workflows.workflow_cache_key(entity))
        audit.emit('workflowdefinition.delete', key=key)
        return result


class WorkflowState(models.Model):
    """One state in a :class:`WorkflowDefinition` (plan §1.4, Phase 9a).

    A state is either the workflow's initial state -- where a new entity starts
    -- or a later one, and either terminal -- a finished state, from which no
    transition leaves -- or not. At most one state per workflow is initial: the
    admin and any programmatic writer are held to that by ``clean`` and by a
    partial unique constraint, so a second initial state cannot land even if two
    writers race. "At least one" is not expressible as a constraint and is not
    enforced here: a workflow could be left with no initial state. Phase 9b's
    ``workflow_for`` fails loudly in that case rather than silently starting
    nothing.
    """

    workflow = models.ForeignKey(
        WorkflowDefinition,
        on_delete=models.CASCADE,
        related_name='states',
    )
    name = models.CharField(
        max_length=100,
        help_text="The state's name, for example 'In progress'.",
    )
    is_initial = models.BooleanField(
        default=False,
        help_text='The state a new entity starts in. Exactly one per workflow.',
    )
    is_terminal = models.BooleanField(
        default=False,
        help_text='A finished state; no transition leaves it.',
    )
    order = models.PositiveIntegerField(
        default=0,
        help_text='Display order among the workflow states.',
    )
    updated_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='updated_workflow_states',
    )
    updated_at = models.DateTimeField(auto_now=True)

    objects = WorkflowStateManager()

    class Meta:
        ordering = ['workflow', 'order', 'name']
        verbose_name = 'workflow state'
        verbose_name_plural = 'workflow states'
        constraints = [
            models.UniqueConstraint(
                fields=['workflow', 'name'],
                name='workflowstate_unique_name_per_workflow',
            ),
            # At most one initial state per workflow. A partial constraint, not a
            # plain one, because only the rows with ``is_initial`` are counted;
            # it holds even when two writers save an initial state at once,
            # which a ``clean`` check alone cannot.
            models.UniqueConstraint(
                fields=['workflow'],
                condition=models.Q(is_initial=True),
                name='workflowstate_one_initial_per_workflow',
            ),
        ]

    def __str__(self):
        return f'{self.workflow.key}:{self.name}'

    @property
    def usage_counts(self):
        return _workflow_states_in_use((self.pk,))

    @property
    def is_in_use(self):
        return any(self.usage_counts.values())

    @property
    def is_last_initial(self):
        return self.is_initial and not WorkflowState.objects.filter(
            workflow_id=self.workflow_id, is_initial=True,
        ).exclude(pk=self.pk).exists()

    def clean(self):
        super().clean()
        errors = {}

        if self.name is not None and not self.name.strip():
            errors['name'] = 'A state name is required.'

        if self.is_initial and self.workflow_id:
            siblings = WorkflowState.objects.filter(
                workflow_id=self.workflow_id, is_initial=True
            )
            if self.pk is not None:
                siblings = siblings.exclude(pk=self.pk)
            if siblings.exists():
                errors['is_initial'] = 'Only one state per workflow may be initial.'

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        # Editing a state changes the assembled machine, so the entity's cached
        # workflow must go. A state re-pointed at another workflow would leave
        # the old entity's cache live, so capture that entity before the write.
        previous_entity = None
        if self.pk is not None:
            previous_entity = (
                WorkflowState.objects.filter(pk=self.pk)
                .values_list('workflow__entity', flat=True)
                .first()
            )
        result = super().save(*args, **kwargs)
        entity = self.workflow.entity
        cache.delete(workflows.workflow_cache_key(entity))
        if previous_entity is not None and previous_entity != entity:
            cache.delete(workflows.workflow_cache_key(previous_entity))
        audit.emit(
            'workflowstate.write',
            workflow=self.workflow.key,
            name=self.name,
            is_initial=self.is_initial,
            is_terminal=self.is_terminal,
        )
        return result

    def delete(self, *args, **kwargs):
        with transaction.atomic():
            # Lock the referenced state while checking so an assignment cannot
            # race between the guard and the database's ON DELETE behavior.
            tuple(
                type(self).objects.select_for_update()
                .select_related('workflow').filter(pk=self.pk)
            )
            _assert_workflow_states_unused((self.pk,))
            _assert_initial_states_remain((self,))
            # Capture the entity before the row is gone so its cache key remains
            # resolvable after the delete.
            workflow, name = self.workflow.key, self.name
            entity = self.workflow.entity
            result = super().delete(*args, **kwargs)
        cache.delete(workflows.workflow_cache_key(entity))
        audit.emit('workflowstate.delete', workflow=workflow, name=name)
        return result


class WorkflowTransition(models.Model):
    """One allowed move between two states of a workflow (plan §1.4, Phase 9a).

    A transition says "an entity may go from ``from_state`` to ``to_state`` when
    ``guard`` allows it". ``guard`` is data -- a role, a permission codename, or a
    structured condition -- never code, so a customer redefines who may do what
    without a deploy. The Phase 9b engine evaluates it; this model owns the
    storage contract: both endpoints belong to the transition's own workflow, no
    two transitions share the same edge, no edge leaves a terminal state, and the
    guard is well-formed.

    The edge constraint and the guard belong to the database (a unique
    constraint) and to ``clean`` respectively; the endpoint check is a
    ``clean``-time write-path check only, since Django 5.2 has no composite
    foreign key to model it. A writer that calls ``full_clean`` -- the admin
    does -- cannot create a cross-workflow edge; a writer that calls ``save``
    directly and skips ``full_clean`` can, so Phase 9b's engine validates the
    endpoints it resolves rather than trusting the rows.
    """

    workflow = models.ForeignKey(
        WorkflowDefinition,
        on_delete=models.CASCADE,
        related_name='transitions',
    )
    from_state = models.ForeignKey(
        WorkflowState,
        on_delete=models.CASCADE,
        related_name='outgoing_transitions',
    )
    to_state = models.ForeignKey(
        WorkflowState,
        on_delete=models.CASCADE,
        related_name='incoming_transitions',
    )
    label = models.CharField(
        max_length=100,
        help_text="The action's name, for example 'Submit for review'.",
    )
    guard = models.JSONField(
        default=dict,
        blank=True,
        help_text=(
            'Optional guard: role, permission, or condition. Empty means the '
            'transition is always allowed.'
        ),
    )
    updated_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='updated_workflow_transitions',
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['workflow', 'label']
        verbose_name = 'workflow transition'
        verbose_name_plural = 'workflow transitions'
        constraints = [
            models.UniqueConstraint(
                fields=['workflow', 'from_state', 'to_state'],
                name='workflowtransition_unique_edge',
            ),
        ]

    def __str__(self):
        return f'{self.from_state.name} -> {self.to_state.name} ({self.label})'

    def clean(self):
        super().clean()
        errors = {}

        # Both endpoints must belong to the transition's own workflow, or the
        # edge would cross two state machines and the engine could never resolve
        # it. Guarded on the ids so a missing FK reports through ``clean_fields``
        # rather than raising ``DoesNotExist`` here.
        if self.workflow_id and self.from_state_id:
            if self.from_state.workflow_id != self.workflow_id:
                errors['from_state'] = (
                    'The from state belongs to a different workflow.'
                )
            elif self.from_state.is_terminal:
                # A terminal state is finished; nothing leaves it. The engine also
                # enforces this on the read path (see ``Machine.decide``), so a row
                # that skips this check still cannot be taken; rejecting it here
                # tells the operator at definition time.
                errors['from_state'] = 'A transition cannot leave a terminal state.'
        if self.workflow_id and self.to_state_id:
            if self.to_state.workflow_id != self.workflow_id:
                errors['to_state'] = 'The to state belongs to a different workflow.'

        try:
            workflows.validate_guard(self.guard)
        except ValueError as exc:
            errors['guard'] = str(exc)

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        # An edge is part of the assembled machine, so editing it must clear the
        # entity's cached workflow. A transition re-pointed at another workflow
        # would leave the old entity's cache live, so capture that entity first.
        previous_entity = None
        if self.pk is not None:
            previous_entity = (
                WorkflowTransition.objects.filter(pk=self.pk)
                .values_list('workflow__entity', flat=True)
                .first()
            )
        result = super().save(*args, **kwargs)
        entity = self.workflow.entity
        cache.delete(workflows.workflow_cache_key(entity))
        if previous_entity is not None and previous_entity != entity:
            cache.delete(workflows.workflow_cache_key(previous_entity))
        audit.emit(
            'workflowtransition.write',
            workflow=self.workflow.key,
            edge=f'{self.from_state.name}->{self.to_state.name}',
            label=self.label,
        )
        return result

    def delete(self, *args, **kwargs):
        # Capture the entity before the row is gone so the cache key is still
        # resolvable after the delete.
        workflow = self.workflow.key
        entity = self.workflow.entity
        edge = f'{self.from_state.name}->{self.to_state.name}'
        result = super().delete(*args, **kwargs)
        cache.delete(workflows.workflow_cache_key(entity))
        audit.emit('workflowtransition.delete', workflow=workflow, edge=edge)
        return result


class Permission(models.Model):
    """One named capability (plan §1.4, Phase 10).

    A permission is data -- a codename like ``topic.publish`` -- never an
    ``if user.is_staff`` scattered through a view. Roles group permissions,
    assignments grant roles to a subject, and ``core.config.has`` is the one read
    path that answers whether a user holds one. Django's own permissions
    (``auth.Permission``) stay for the admin; the domain layer reads these rows.

    There is no cache: a stale *authorization* answer is a security hole, not a
    cosmetic lag, so ``has`` reads the rows every time. V1.1 authorization is a
    couple of indexed lookups on small tables, so correctness is cheap here.
    """

    codename = models.CharField(
        max_length=200,
        unique=True,
        validators=[validate_key],
        help_text="Namespaced codename, for example 'topic.publish'.",
    )
    description = models.TextField(blank=True)
    updated_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='updated_permissions',
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['codename']

    def __str__(self):
        return self.codename

    def save(self, *args, **kwargs):
        result = super().save(*args, **kwargs)
        audit.emit('permission.write', codename=self.codename)
        return result

    def delete(self, *args, **kwargs):
        codename = self.codename
        result = super().delete(*args, **kwargs)
        audit.emit('permission.delete', codename=codename)
        return result


class Role(models.Model):
    """A named bundle of permissions (plan §1.4, Phase 10).

    ``owner``, ``editor``, ``viewer``, ``moderator`` are rows, not constants, so
    an operator redefines what a role grants without a deploy. A role is granted
    to a subject by a :class:`RoleAssignment`; ``core.config.has_role`` and
    ``core.config.has`` resolve the union of a subject's roles.
    """

    name = models.CharField(
        max_length=100,
        unique=True,
        validators=[validate_key],
        help_text="Role name, for example 'editor'.",
    )
    permissions = models.ManyToManyField(
        Permission,
        blank=True,
        related_name='roles',
        help_text='The capabilities this role grants.',
    )
    description = models.TextField(blank=True)
    updated_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='updated_roles',
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        result = super().save(*args, **kwargs)
        # The permission set is changed through the M2M after this save, so the
        # count reflects whatever is currently attached; the admin's
        # ``save_related`` attaches the submitted set. The trail records the
        # role write; the set itself lives on the row.
        audit.emit('role.write', name=self.name)
        return result

    def delete(self, *args, **kwargs):
        name = self.name
        result = super().delete(*args, **kwargs)
        audit.emit('role.delete', name=name)
        return result


class RoleAssignment(models.Model):
    """Grants one role to one subject, globally or within a space (plan §1.4).

    A subject is a user or a group, exactly one of them, and the scope is global
    or a single space. ``core.config.has`` resolves a user's effective
    permissions through their own assignments plus the assignments of every group
    they belong to, applying an assignment only where
    ``core.rbac.scope_matches`` says its scope reaches.
    """

    role = models.ForeignKey(
        Role,
        on_delete=models.CASCADE,
        related_name='assignments',
    )
    user = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name='role_assignments',
    )
    group = models.ForeignKey(
        Group,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name='role_assignments',
    )
    scope_type = models.CharField(
        max_length=16,
        choices=rbac.GrantScope.choices,
        default=rbac.GrantScope.GLOBAL,
        help_text='Global grants apply everywhere; space grants apply in one space.',
    )
    scope_id = models.BigIntegerField(
        null=True,
        blank=True,
        db_index=True,
        help_text='Primary key of the scoped space; empty for a global grant.',
    )
    updated_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='updated_role_assignments',
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['role', 'scope_type', 'scope_id']
        verbose_name = 'role assignment'
        verbose_name_plural = 'role assignments'
        constraints = [
            # Exactly one subject: a grant is to a user or to a group. A check
            # constraint so two racing writers cannot create a subject-less or
            # double-subject grant even though ``clean`` alone could be raced.
            models.CheckConstraint(
                condition=(
                    models.Q(user__isnull=False, group__isnull=True)
                    | models.Q(user__isnull=True, group__isnull=False)
                ),
                name='roleassignment_exactly_one_subject',
            ),
            # The scope type and its id agree: a global grant names no space and
            # a space grant names one.
            models.CheckConstraint(
                condition=(
                    models.Q(
                        scope_type=rbac.GrantScope.GLOBAL, scope_id__isnull=True
                    )
                    | models.Q(
                        scope_type=rbac.GrantScope.SPACE, scope_id__isnull=False
                    )
                ),
                name='roleassignment_scope_consistent',
            ),
        ]

    def __str__(self):
        subject = f'user:{self.user_id}' if self.user_id else f'group:{self.group_id}'
        scope = (
            self.scope_type
            if self.scope_id is None
            else f'{self.scope_type}:{self.scope_id}'
        )
        return f'{self.role.name} -> {subject} [{scope}]'

    def clean(self):
        super().clean()
        errors = {}
        if bool(self.user_id) == bool(self.group_id):
            errors['user'] = 'A grant names exactly one subject: a user or a group.'
        if self.scope_type == rbac.GrantScope.GLOBAL and self.scope_id is not None:
            errors['scope_id'] = 'A global grant must not name a space.'
        elif self.scope_type == rbac.GrantScope.SPACE and self.scope_id is None:
            errors['scope_id'] = 'A space grant must name a space.'
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        result = super().save(*args, **kwargs)
        audit.emit(
            'roleassignment.write',
            role=self.role.name,
            user=self.user_id,
            group=self.group_id,
            scope_type=self.scope_type,
            scope_id=self.scope_id,
        )
        return result

    def delete(self, *args, **kwargs):
        role = self.role.name
        user, group = self.user_id, self.group_id
        result = super().delete(*args, **kwargs)
        audit.emit('roleassignment.delete', role=role, user=user, group=group)
        return result


class NotificationTemplate(models.Model):
    """A message wording stored as a row (plan §1.4, Phase 11).

    Notification wording is data: a task resolves a template by ``key`` and
    renders it against a context instead of holding a string literal, so an
    operator edits the wording in the admin and the next message changes with no
    deploy. ``core.config.render_notification`` is the one read path; this model
    owns the storage contract (``core.notifications.validate_template``) and the
    write path.

    ``is_active`` mirrors ``FeatureFlag.enabled``: a template seeded for a later
    release stays inactive until its phase turns it on, and an inactive template
    is not resolvable through the read path. Deleting the row is the hard
    removal; deactivating it is the reversible one.
    """

    key = models.CharField(
        max_length=200,
        validators=[validate_key],
        help_text="Namespaced slug identifying the message, for example 'reminder.due'.",
    )
    locale = models.CharField(
        max_length=5,
        choices=[("en", "English"), ("sw", "Kiswahili")],
        default="en",
    )
    channel = models.CharField(
        max_length=16,
        choices=notifications.NotificationChannel.choices,
        help_text='Where the rendered message is delivered.',
    )
    subject = models.CharField(
        max_length=255,
        blank=True,
        help_text='The subject line; empty for a channel with none (for example in-app).',
    )
    body = models.TextField(
        help_text=(
            'The message text. Use {{ name }} placeholders for the values '
            'listed in variables.'
        )
    )
    variables = models.JSONField(
        default=list,
        blank=True,
        help_text=(
            'The placeholder names the message uses. Every placeholder must be '
            'listed here and every listed name must be used.'
        ),
    )
    is_active = models.BooleanField(
        default=False,
        help_text='An inactive template is not resolvable by the read path.',
    )
    description = models.TextField(blank=True)
    updated_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='updated_notification_templates',
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['key']
        verbose_name = 'notification template'
        verbose_name_plural = 'notification templates'
        constraints = [
            models.UniqueConstraint(
                fields=["key", "locale"], name="notification_template_key_locale_uniq"
            )
        ]

    def __str__(self):
        state = 'active' if self.is_active else 'inactive'
        return f'{self.key} [{self.channel}, {state}]'

    def clean(self):
        super().clean()
        if self.locale not in {"en", "sw"}:
            raise ValidationError({"locale": "Choose English or Kiswahili."})
        try:
            notifications.validate_template(self.subject, self.body, self.variables)
        except ValueError as exc:
            # ``validate_template`` reports a single message covering the whole
            # template (subject, body, and variables are read together), so the
            # error is attached to ``body`` -- the field every rule involves.
            raise ValidationError({'body': str(exc)})

    def _invalidate_cache(self):
        for locale in ("en", "sw"):
            cache.delete(notifications.template_cache_key(self.key, locale))

    def save(self, *args, **kwargs):
        # A rename would leave the old key's cached row live for the whole TTL,
        # so capture the stored key before the write and clear it too. Skipped on
        # insert, where there is no previous row.
        previous_key = None
        if self.pk is not None:
            previous_key = (
                NotificationTemplate.objects.filter(pk=self.pk)
                .values_list('key', flat=True)
                .first()
            )
        result = super().save(*args, **kwargs)
        self._invalidate_cache()
        if previous_key is not None and previous_key != self.key:
            for locale in ("en", "sw"):
                cache.delete(notifications.template_cache_key(previous_key, locale))
        audit.emit(
            'notificationtemplate.write',
            key=self.key,
            channel=self.channel,
            is_active=self.is_active,
        )
        return result

    def delete(self, *args, **kwargs):
        key = self.key
        result = super().delete(*args, **kwargs)
        for locale in ("en", "sw"):
            cache.delete(notifications.template_cache_key(key, locale))
        audit.emit('notificationtemplate.delete', key=key)
        return result


class ScheduleConfig(models.Model):
    """A Celery-beat entry stored as a row (plan §1.4, Phase 11).

    Job cadence is data: a scheduled task's timing lives here, not in a cron in a
    file. ``core.beat.load_beat_schedule`` reads the enabled rows at beat startup
    and builds the ``beat_schedule`` mapping, so an operator changes cadence or
    turns a job off in the admin and beat picks it up on its next reload -- no
    deploy.

    ``task`` holds the dotted path of the task to run (``analytics.tasks.roll_up``)
    and ``name`` is the beat entry's key. The five crontab fields are separate
    columns rather than one string so each is validated against its own range at
    write time (``core.schedules.validate_crontab``); ``crontab_fields()`` gathers
    them for the loader.
    """

    name = models.CharField(
        max_length=200,
        unique=True,
        validators=[validate_key],
        help_text="Namespaced slug naming the beat entry, for example 'analytics.rollup'.",
    )
    task = models.CharField(
        max_length=255,
        help_text='The dotted path of the task to run, for example "analytics.tasks.rollup".',
    )
    minute = models.CharField(max_length=64, default='*')
    hour = models.CharField(max_length=64, default='*')
    day_of_month = models.CharField(max_length=64, default='*')
    month_of_year = models.CharField(max_length=64, default='*')
    day_of_week = models.CharField(max_length=64, default='*')
    enabled = models.BooleanField(
        default=False,
        help_text='Only an enabled row becomes a beat entry.',
    )
    description = models.TextField(blank=True)
    updated_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='updated_schedule_configs',
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'schedule config'
        verbose_name_plural = 'schedule configs'

    def __str__(self):
        state = 'on' if self.enabled else 'off'
        return f'{self.name} [{state}] {schedules.cron_expression(self.crontab_fields())}'

    def crontab_fields(self):
        """The five crontab fields as a mapping, in Celery's ``crontab`` terms."""
        return {
            'minute': self.minute,
            'hour': self.hour,
            'day_of_month': self.day_of_month,
            'month_of_year': self.month_of_year,
            'day_of_week': self.day_of_week,
        }

    def clean(self):
        super().clean()
        errors = {}

        if not isinstance(self.task, str) or not self.task.strip():
            errors['task'] = 'A task path is required.'
        elif any(char.isspace() for char in self.task):
            errors['task'] = 'A task path must not contain whitespace.'

        try:
            schedules.validate_crontab(self.crontab_fields())
        except ValueError as exc:
            errors['minute'] = str(exc)

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        result = super().save(*args, **kwargs)
        audit.emit(
            'scheduleconfig.write',
            name=self.name,
            task=self.task,
            enabled=self.enabled,
            cron=schedules.cron_expression(self.crontab_fields()),
        )
        return result

    def delete(self, *args, **kwargs):
        name = self.name
        result = super().delete(*args, **kwargs)
        audit.emit('scheduleconfig.delete', name=name)
        return result


class AuditRecordImmutable(Exception):
    """Raised when any code path tries to change or remove an audit row.

    The audit trail is append-only: a record that can be edited or deleted is
    not evidence. ``AuditRecord`` blocks every write path -- the instance's
    ``save``/``delete`` and the queryset's ``update``/``delete`` -- so a future
    edit that forgets the rule fails loudly rather than silently rewriting
    history.
    """


class AuditRecordQuerySet(models.QuerySet):
    """A queryset that refuses the two bulk write paths.

    ``QuerySet.update`` and ``QuerySet.delete`` go around ``Model.save`` and
    ``Model.delete``, so blocking only the instance methods would leave a
    one-line bulk edit as an escape hatch. Both raise instead.
    """

    def update(self, **kwargs):
        if (
            audit.privacy_anonymization_allowed()
            and set(kwargs) == {
                'actor', 'target', 'before', 'after', 'request_id'
            }
            and kwargs == {
                'actor': None, 'target': '', 'before': None, 'after': None,
                'request_id': '',
            }
        ):
            return super().update(**kwargs)
        raise AuditRecordImmutable(
            'AuditRecord rows are append-only; bulk update is forbidden.'
        )

    def delete(self):
        raise AuditRecordImmutable(
            'AuditRecord rows are append-only; bulk delete is forbidden.'
        )


class AuditRecord(models.Model):
    """One immutable audit event (plan §1.4, Phase 12).

    Every configuration write, every rejected config read, and every login or
    logout leaves exactly one row here. The row is written through
    ``core.audit`` -- never constructed directly by feature code -- so the
    actor and request id come from the request context automatically.

    ``before``/``after`` hold the event's JSON fields: a write lands in
    ``after`` and a delete in ``before``. A secret's plaintext is never in
    either; the models redact a secret row to ``is_secret`` before emitting.
    ``actor`` is ``SET_NULL`` on user deletion rather than ``CASCADE`` so
    removing a user does not erase the record of what they did.
    """

    actor = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='audit_records',
        help_text='The authenticated user who acted, when there was one.',
    )
    action = models.CharField(
        max_length=100,
        db_index=True,
        help_text="The operation, for example 'setting.write' or 'auth.login'.",
    )
    target = models.CharField(
        max_length=300,
        blank=True,
        help_text='The object acted on, named by its key, name, or codename.',
    )
    before = models.JSONField(
        null=True,
        blank=True,
        help_text='The event fields before a delete; null for a write.',
    )
    after = models.JSONField(
        null=True,
        blank=True,
        help_text='The event fields after a write; null for a delete.',
    )
    request_id = models.CharField(
        max_length=64,
        blank=True,
        db_index=True,
        help_text='Correlates every row written by one request.',
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    objects = AuditRecordQuerySet.as_manager()

    class Meta:
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(
                fields=['action', 'created_at'], name='auditrecord_action_time_idx'
            )
        ]

    def __str__(self):
        who = self.actor.get_username() if self.actor_id else 'system'
        return f'{self.action} {self.target} by {who}'.strip()

    def save(self, *args, **kwargs):
        # A row that already exists must never be rewritten. ``_state.adding``
        # is True only for a row that has not been stored, so an update -- from
        # the admin, a fixture, or a stray ``obj.save()`` -- is rejected.
        if not self._state.adding:
            raise AuditRecordImmutable(
                'AuditRecord rows are append-only; an existing row cannot be saved.'
            )
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AuditRecordImmutable(
            'AuditRecord rows are append-only; a row cannot be deleted.'
        )
