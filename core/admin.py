"""Admin registration for the core configuration engine.

Phase 7a registers ``Setting`` with a form that validates a value against its
``value_type`` before the row is saved, so a bad value is rejected at write time
with a clear error instead of landing in the database and failing later at read.
Phase 8 adds ``FeatureFlag``, Phase 9a the workflow models, and Phase 10 the RBAC
models (``Permission``/``Role``/``RoleAssignment``). Phase 11 adds
``NotificationTemplate`` and ``ScheduleConfig``; Phase 12 adds ``AuditRecord``,
registered read-only because the trail is append-only.

Secret rows are handled here so the plaintext never round-trips through the
browser: the field is rendered as a password input, the stored token is never
echoed, and leaving it blank on an edit keeps the existing secret.
"""

import json

from django import forms
from django.contrib import admin
from django.db.models import Count

from .crypto import encrypt
from .models import (
    AuditRecord,
    FeatureFlag,
    NotificationTemplate,
    Permission,
    Role,
    RoleAssignment,
    ScheduleConfig,
    Setting,
    WorkflowDefinition,
    WorkflowState,
    WorkflowTransition,
)
from . import schedules
from .values import ValueType, parse_text


def _render_value_text(setting):
    """The text an operator sees when editing a non-secret row."""
    if setting.value_type == ValueType.JSON:
        return json.dumps(setting.value, indent=2, sort_keys=True)
    value = setting.value
    if value is None:
        return ''
    if isinstance(value, bool):
        return 'true' if value else 'false'
    return str(value)


class SettingForm(forms.ModelForm):
    """Model form for ``Setting`` with type-aware value validation."""

    value = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={'rows': 4}),
        help_text='The value, interpreted according to value_type.',
    )

    class Meta:
        model = Setting
        fields = [
            'key',
            'value_type',
            'scope_type',
            'scope_id',
            'is_secret',
            'value',
            'description',
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        if self.is_bound:
            is_secret = self.add_prefix('is_secret') in self.data
        else:
            is_secret = self.instance.is_secret

        if is_secret:
            self.fields['value'].widget = forms.PasswordInput(render_value=False)
            self.fields['value'].help_text = (
                'Leave blank to keep the current secret.'
            )
        elif self.instance.pk:
            self.fields['value'].initial = _render_value_text(self.instance)

    def clean_value(self):
        text = self.cleaned_data.get('value') or ''
        value_type = self.cleaned_data.get('value_type')
        is_secret = self.cleaned_data.get('is_secret')

        keeps_current_secret = (
            is_secret
            and self.instance.pk
            and self.instance.is_secret
            and not text.strip()
        )
        if keeps_current_secret:
            # Re-submit the stored token unchanged. The model still decrypts and
            # re-validates it in clean(), so a corrupt secret is caught here too.
            return self.instance.value

        if is_secret and not text.strip():
            raise forms.ValidationError('A secret value is required.')

        try:
            parsed = parse_text(text, value_type)
        except ValueError as exc:
            raise forms.ValidationError(str(exc))

        return encrypt(parsed) if is_secret else parsed


@admin.register(Setting)
class SettingAdmin(admin.ModelAdmin):
    form = SettingForm
    list_display = (
        'key',
        'value_type',
        'scope',
        'is_secret',
        'value_preview',
        'updated_at',
        'updated_by',
    )
    list_filter = ('scope_type', 'value_type', 'is_secret')
    search_fields = ('key', 'description')
    list_select_related = ('updated_by',)
    readonly_fields = ('updated_at', 'updated_by')

    @admin.display(description='scope', ordering='scope_type')
    def scope(self, obj):
        return obj.scope_label()

    @admin.display(description='value')
    def value_preview(self, obj):
        if obj.is_secret:
            return '\u2022\u2022\u2022\u2022\u2022\u2022 (secret)'
        try:
            text = str(obj.resolved_value())
        except Exception:
            return '(invalid)'
        return text if len(text) <= 60 else f'{text[:57]}...'

    def save_model(self, request, obj, form, change):
        if request.user.is_authenticated:
            obj.updated_by = request.user
        super().save_model(request, obj, form, change)


class FeatureFlagForm(forms.ModelForm):
    """Model form for ``FeatureFlag``.

    Rollout mistakes are caught by ``FeatureFlag.clean`` (shared with any
    programmatic writer). The one interaction the model cannot fix is the empty
    textarea: Django's JSON form field yields ``None`` for it, which would write
    SQL NULL into a non-null column. Coerce it to ``{}`` -- "on for everyone once
    enabled" -- so clearing the box is a valid, meaningful edit rather than an
    IntegrityError.
    """

    class Meta:
        model = FeatureFlag
        fields = ['key', 'enabled', 'rollout', 'description']
        widgets = {
            'rollout': forms.Textarea(
                attrs={'rows': 6, 'class': 'vLargeTextField'}
            ),
        }

    def clean_rollout(self):
        rollout = self.cleaned_data.get('rollout')
        return {} if rollout is None else rollout


@admin.register(FeatureFlag)
class FeatureFlagAdmin(admin.ModelAdmin):
    form = FeatureFlagForm
    list_display = ('key', 'enabled', 'rollout_preview', 'updated_at', 'updated_by')
    list_filter = ('enabled',)
    search_fields = ('key', 'description')
    list_select_related = ('updated_by',)
    readonly_fields = ('updated_at', 'updated_by')

    @admin.display(description='rollout')
    def rollout_preview(self, obj):
        if not obj.rollout:
            return 'everyone'
        if not isinstance(obj.rollout, dict):
            # A row written outside the validator (hand edit, raw SQL) must not
            # crash the changelist; mirror ``SettingAdmin.value_preview``.
            return '(invalid)'
        return ', '.join(
            f'{name}={value!r}' for name, value in sorted(obj.rollout.items())
        )

    def save_model(self, request, obj, form, change):
        if request.user.is_authenticated:
            obj.updated_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(Permission)
class PermissionAdmin(admin.ModelAdmin):
    list_display = (
        'codename',
        'role_count',
        'description',
        'updated_at',
        'updated_by',
    )
    search_fields = ('codename', 'description')
    list_select_related = ('updated_by',)
    readonly_fields = ('updated_at', 'updated_by')

    def get_queryset(self, request):
        # Count the roles that grant this permission in the list query rather
        # than one query per row.
        return (
            super().get_queryset(request).annotate(role_count=Count('roles', distinct=True))
        )

    @admin.display(description='roles', ordering='role_count')
    def role_count(self, obj):
        return obj.role_count

    def save_model(self, request, obj, form, change):
        if request.user.is_authenticated:
            obj.updated_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(Role)
class RoleAdmin(admin.ModelAdmin):
    list_display = (
        'name',
        'permission_count',
        'assignment_count',
        'updated_at',
        'updated_by',
    )
    search_fields = ('name', 'description')
    filter_horizontal = ('permissions',)
    list_select_related = ('updated_by',)
    readonly_fields = ('updated_at', 'updated_by')

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .annotate(
                permission_count=Count('permissions', distinct=True),
                assignment_count=Count('assignments', distinct=True),
            )
        )

    @admin.display(description='permissions', ordering='permission_count')
    def permission_count(self, obj):
        return obj.permission_count

    @admin.display(description='assignments', ordering='assignment_count')
    def assignment_count(self, obj):
        return obj.assignment_count

    def save_model(self, request, obj, form, change):
        if request.user.is_authenticated:
            obj.updated_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(RoleAssignment)
class RoleAssignmentAdmin(admin.ModelAdmin):
    list_display = ('role', 'subject', 'scope', 'updated_at', 'updated_by')
    list_filter = ('role', 'scope_type')
    search_fields = ('role__name', 'user__username', 'group__name')
    list_select_related = ('role', 'user', 'group', 'updated_by')
    readonly_fields = ('updated_at', 'updated_by')

    @admin.display(description='subject')
    def subject(self, obj):
        if obj.user_id:
            return f'user: {obj.user}'
        if obj.group_id:
            return f'group: {obj.group}'
        # A row written past ``clean``/the constraint; do not crash the list.
        return '(none)'

    @admin.display(description='scope')
    def scope(self, obj):
        if obj.scope_id is None:
            return obj.scope_type
        return f'{obj.scope_type}:{obj.scope_id}'

    def save_model(self, request, obj, form, change):
        if request.user.is_authenticated:
            obj.updated_by = request.user
        super().save_model(request, obj, form, change)


class NotificationTemplateForm(forms.ModelForm):
    """Model form for ``NotificationTemplate``.

    Wording mistakes are caught by ``NotificationTemplate.clean`` (shared with any
    programmatic writer). The one interaction the model cannot fix is the empty
    textarea: Django's JSON form field yields ``None`` for it, which would write
    SQL NULL into a non-null column. Coerce it to ``[]`` -- "no placeholders" --
    so clearing the box is a valid edit rather than an IntegrityError.
    """

    class Meta:
        model = NotificationTemplate
        fields = [
            'key',
            'locale',
            'channel',
            'subject',
            'body',
            'variables',
            'is_active',
            'description',
        ]
        widgets = {
            'body': forms.Textarea(attrs={'rows': 8, 'class': 'vLargeTextField'}),
        }

    def clean_variables(self):
        variables = self.cleaned_data.get('variables')
        return [] if variables is None else variables


@admin.register(NotificationTemplate)
class NotificationTemplateAdmin(admin.ModelAdmin):
    form = NotificationTemplateForm
    list_display = (
        'key',
        'locale',
        'channel',
        'is_active',
        'variables_preview',
        'updated_at',
        'updated_by',
    )
    list_filter = ('locale', 'channel', 'is_active')
    search_fields = ('key', 'subject', 'description')
    list_select_related = ('updated_by',)
    readonly_fields = ('updated_at', 'updated_by')

    @admin.display(description='variables')
    def variables_preview(self, obj):
        if not obj.variables:
            return '(none)'
        if not isinstance(obj.variables, list):
            # A row written outside the validator (hand edit, raw SQL) must not
            # crash the changelist; mirror the other previews.
            return '(invalid)'
        return ', '.join(str(name) for name in obj.variables)

    def save_model(self, request, obj, form, change):
        if request.user.is_authenticated:
            obj.updated_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(ScheduleConfig)
class ScheduleConfigAdmin(admin.ModelAdmin):
    list_display = (
        'name',
        'task',
        'cron_preview',
        'enabled',
        'updated_at',
        'updated_by',
    )
    list_filter = ('enabled',)
    search_fields = ('name', 'task', 'description')
    list_select_related = ('updated_by',)
    readonly_fields = ('updated_at', 'updated_by')

    @admin.display(description='crontab')
    def cron_preview(self, obj):
        # ``cron_expression`` only string-joins the stored fields, so a row that
        # skipped validation still renders here rather than raising.
        return schedules.cron_expression(obj.crontab_fields())

    def save_model(self, request, obj, form, change):
        if request.user.is_authenticated:
            obj.updated_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(WorkflowDefinition)
class WorkflowDefinitionAdmin(admin.ModelAdmin):
    list_display = (
        'key',
        'entity',
        'version',
        'state_count',
        'transition_count',
        'updated_at',
        'updated_by',
    )
    list_filter = ('entity',)
    search_fields = ('key', 'description')
    list_select_related = ('updated_by',)
    readonly_fields = ('updated_at', 'updated_by')

    def get_queryset(self, request):
        # Count the children in the list query rather than one query per row.
        return (
            super()
            .get_queryset(request)
            .annotate(
                state_count=Count('states', distinct=True),
                transition_count=Count('transitions', distinct=True),
            )
        )

    @admin.display(description='states', ordering='state_count')
    def state_count(self, obj):
        return obj.state_count

    @admin.display(description='transitions', ordering='transition_count')
    def transition_count(self, obj):
        return obj.transition_count

    def save_model(self, request, obj, form, change):
        if request.user.is_authenticated:
            obj.updated_by = request.user
        super().save_model(request, obj, form, change)

    def has_delete_permission(self, request, obj=None):
        if obj is not None and obj.is_in_use:
            return False
        return super().has_delete_permission(request, obj)

    def get_actions(self, request):
        actions = super().get_actions(request)
        actions.pop('delete_selected', None)
        return actions


@admin.register(WorkflowState)
class WorkflowStateAdmin(admin.ModelAdmin):
    list_display = (
        'workflow',
        'name',
        'is_initial',
        'is_terminal',
        'order',
        'topic_use_count',
        'entry_use_count',
        'updated_at',
    )
    list_filter = ('is_initial', 'is_terminal', 'workflow')
    search_fields = ('name', 'workflow__key')
    list_select_related = ('workflow', 'updated_by')
    readonly_fields = ('updated_at', 'updated_by')

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(
            topic_use_count=Count('topics', distinct=True),
            entry_use_count=Count('entries', distinct=True),
        )

    @admin.display(description='topics using state', ordering='topic_use_count')
    def topic_use_count(self, obj):
        return obj.topic_use_count

    @admin.display(description='entries using state', ordering='entry_use_count')
    def entry_use_count(self, obj):
        return obj.entry_use_count

    def has_delete_permission(self, request, obj=None):
        if obj is not None and (obj.is_in_use or obj.is_last_initial):
            return False
        return super().has_delete_permission(request, obj)

    def get_actions(self, request):
        actions = super().get_actions(request)
        actions.pop('delete_selected', None)
        return actions

    def save_model(self, request, obj, form, change):
        if request.user.is_authenticated:
            obj.updated_by = request.user
        super().save_model(request, obj, form, change)


class WorkflowTransitionForm(forms.ModelForm):
    """Model form for ``WorkflowTransition``.

    Guard mistakes are caught by ``WorkflowTransition.clean`` (shared with any
    programmatic writer). The one interaction the model cannot fix is the empty
    textarea: Django's JSON form field yields ``None`` for it, which would write
    SQL NULL into a non-null column. Coerce it to ``{}`` -- "always allowed" --
    so clearing the box is a valid edit rather than an IntegrityError.
    """

    class Meta:
        model = WorkflowTransition
        fields = ['workflow', 'from_state', 'to_state', 'label', 'guard']
        widgets = {
            'guard': forms.Textarea(attrs={'rows': 4, 'class': 'vLargeTextField'}),
        }

    def clean_guard(self):
        guard = self.cleaned_data.get('guard')
        return {} if guard is None else guard


@admin.register(WorkflowTransition)
class WorkflowTransitionAdmin(admin.ModelAdmin):
    form = WorkflowTransitionForm
    list_display = (
        'workflow',
        'from_state',
        'to_state',
        'label',
        'guard_preview',
        'updated_at',
    )
    list_filter = ('workflow',)
    search_fields = ('label',)
    list_select_related = ('workflow', 'from_state', 'to_state', 'updated_by')
    readonly_fields = ('updated_at', 'updated_by')

    @admin.display(description='guard')
    def guard_preview(self, obj):
        if not obj.guard:
            return 'open'
        if not isinstance(obj.guard, dict):
            # A row written outside the validator (hand edit, raw SQL) must not
            # crash the changelist; mirror the other previews.
            return '(invalid)'
        return ', '.join(
            f'{name}={value!r}' for name, value in sorted(obj.guard.items())
        )

    def save_model(self, request, obj, form, change):
        if request.user.is_authenticated:
            obj.updated_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(AuditRecord)
class AuditRecordAdmin(admin.ModelAdmin):
    """A read-only window onto the audit trail (Phase 12).

    The table is append-only, so the admin offers no add, change, or delete:
    ``has_*_permission`` returns ``False`` for all three, so the buttons and the
    bulk ``delete_selected`` action never render and a hand-crafted request is
    rejected too.
    """

    list_display = ('created_at', 'action', 'target', 'actor', 'request_id')
    list_filter = ('action',)
    search_fields = ('action', 'target', 'request_id')
    list_select_related = ('actor',)
    date_hierarchy = 'created_at'
    readonly_fields = (
        'created_at',
        'actor',
        'action',
        'target',
        'before',
        'after',
        'request_id',
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
