# `core` — the database-driven configuration engine

`core` is the app that makes the platform configurable without a deploy. It
owns the concerns that the plan calls P0: system settings, feature flags,
entity workflows, and authorization, all stored as rows rather than code
literals (see `new_plan.md` §P0).

This phase (Phase 6) is the scaffold only: the app is installed, its URLconf is
mounted at `/core/`, and an empty `0001_initial` migration anchors it in the
migration history. Models arrive in the phases that own them:

| Phase | Adds |
| --- | --- |
| 7a | `Setting` model, migration, admin |
| 7b | `core/config.py` typed, scoped, cached accessor |
| 8 | `FeatureFlag` model and `feature_enabled()` |
| 9a | `WorkflowDefinition` / `WorkflowState` / `WorkflowTransition` |
| 9b | Workflow engine (`workflow_for`), guard evaluator, entity FKs |
| 10 | `Permission` / `Role` / `RoleAssignment`, `has()` / `policy_for()` |
| 11 | `NotificationTemplate` / `ScheduleConfig`, `render_notification()`, beat loader |

Runtime access to configuration goes through one read path so every caller sees
the same precedence, caching, and validation:

```python
from core.config import settings, feature_enabled, workflow_for, has, policy_for
```

`settings.get(key, scope=...)` is live (Phase 7b): it resolves a value with
precedence user > space > global, coerces it against its `value_type`, caches it
per `(key, scope)`, and decrypts `is_secret` rows. `feature_enabled(key, user=,
space=)` is live (Phase 8): it caches the `FeatureFlag` row and evaluates its
rollout (percentage, users, spaces, roles, and a `not_before`/`not_after`
window), so a feature turns on without a deploy. A flag with no row, or one whose
master switch is off, is off. The workflow models are live (Phase 9a):
`WorkflowDefinition`, `WorkflowState`, and `WorkflowTransition` store each
entity's lifecycle as rows, seeded with the `topic` and `entry` lifecycles, and
the admin edits them with write-time validation. The engine is live too (Phase
9b): `workflow_for(entity, space=...)` resolves an entity's lifecycle to a pure
`Machine` (cached per entity, cleared by every workflow write, so redefining a
row takes effect with no deploy), `Machine.decide`/`allowed` refuse any move
that is not a defined transition or that leaves a terminal state, and
`core.config.transition(instance, to_state, policy=...)` is the one sanctioned
move -- it evaluates the transition's guard as data (never an `if status ==`
chain) and audits both the allowed and the denied move. `Topic.workflow_state`
and `Entry.workflow_state` are the FKs it moves. A guard names a role, a
permission codename, or a closed-grammar `condition`; a guard the engine cannot
read fails closed.

Authorization is live too (Phase 10): `Permission`, `Role`, and `RoleAssignment`
store grants as rows -- never an `is_staff` check -- seeded with the `owner`,
`editor`, `viewer`, and `moderator` roles. `has(user, codename, space=...)` and
`has_role(user, name, space=...)` resolve a user's effective permissions through
their own and their groups' assignments, global and space-scoped; `policy_for(
user, space=...)` adapts them to the `core.workflows.Policy` port, so a workflow
guard with a role or permission now decides against real grants instead of
failing closed. The read path is never cached -- a stale authorization answer is
a security hole -- and it fails closed on any subject that cannot hold a grant,
so a malformed caller is denied rather than erroring. Django admin permissions
stay separate: a domain grant never becomes a `user_permissions` row.

Message wording and job cadence are data too (Phase 11). `NotificationTemplate`
stores a channel, a subject, a body, and the placeholders the body uses;
`channel` is a fixed enumeration (`email`/`push`/`in_app`), because a new channel
is a code change while the wording is not. `render_notification(key, context=...)`
is the read path: it resolves the active row (cached, cleared by every template
write) and substitutes each `{{ name }}` placeholder, so editing the wording in
the admin changes the next message with no deploy. The grammar is closed -- no
filters, no expressions -- and a missing value raises `TemplateRenderError`
rather than shipping a literal placeholder. `notifications.validate_template`
is the write gate (`NotificationTemplate.clean`): a placeholder with no declared
variable, a declared variable the message never uses, or a duplicate is rejected
at write time. An inactive template is treated as unconfigured, so a template
seeded for a later release stays inert until its phase activates it.

`ScheduleConfig` stores a beat entry as a row: the task's dotted path, the five
crontab fields, and an `enabled` switch. `core.beat.load_beat_schedule` reads the
enabled rows and builds the `beat_schedule` mapping, and `ll_project.celery` runs
it from an `on_after_configure` hook -- so the cadence is read at beat startup
and picked up on the next reload, with no deploy. The loader is defensive: an
unreadable table yields an empty schedule (beat still starts) and one malformed
row is skipped and logged rather than taking the whole schedule down.
`schedules.validate_crontab` is the write gate (`ScheduleConfig.clean`): each
field is checked against its own range and step at write time, so a scheduler
that raises only when beat starts is prevented at the source. Both models seed
their later-release rows inactive (`0011_seed_notifications_schedules`), the same
shape Phase 8 uses for flags.

## Layout

- `apps.py` — `CoreConfig`, the app configuration.
- `models.py` — `Setting`, `FeatureFlag`, the `WorkflowDefinition` /
  `WorkflowState` / `WorkflowTransition` workflow models, the `Permission` /
  `Role` / `RoleAssignment` authorization models, and the `NotificationTemplate`
  / `ScheduleConfig` message-and-cadence models.
- `values.py` — value typing, coercion, and key/cache-key rules; no ORM, so the
  write path (`models`) and the read path (`config`) share one definition.
- `flags.py` — feature-flag rollout validation, deterministic per-user
  bucketing, and evaluation; no ORM, the counterpart of `values.py`.
- `workflows.py` — the workflow entity choices, the transition guard validator
  (`validate_guard`), the guard evaluator (`evaluate_guard` /
  `evaluate_condition`), and the pure `Machine` / `State` / `Edge` value objects;
  no ORM, the counterpart of `flags.py` for workflows.
- `rbac.py` — the authorization choices and pure scope logic (`GrantScope`,
  `SUBJECT_FIELDS`, `scope_matches`); no ORM, the counterpart of `flags.py` for
  permissions.
- `notifications.py` — the notification channels, the closed placeholder grammar
  (`PLACEHOLDER_RE`, `extract_variables`), the template validator
  (`validate_template`), and the renderer (`render` / `render_text`); no ORM, the
  counterpart of `flags.py` for message wording.
- `schedules.py` — the crontab field names and ranges, the cadence validator
  (`validate_crontab`), and the expression formatter (`cron_expression`); no ORM,
  the counterpart of `flags.py` for job cadence.
- `beat.py` — `load_beat_schedule`, the Celery-beat loader that reads enabled
  `ScheduleConfig` rows; called by `ll_project.celery`.
- `crypto.py` — Fernet encryption for `is_secret` rows.
- `config.py` — the typed, scoped, cached accessor (`settings.get`), the flag
  read path (`feature_enabled`), the workflow read path (`workflow_for`,
  `transition`), the authorization read path (`has`, `has_role`, `policy_for`),
  and the notification read path (`notification_template`,
  `render_notification`).
- `audit.py` — the config audit sink Phase 12 wires to `AuditRecord`.
- `admin.py` — the `Setting`, `FeatureFlag`, workflow, RBAC, notification-template,
  and schedule admins with write-time validation.
- `urls.py` — the app's URLconf, mounted at `/core/`.
- `migrations/` — schema; `0001_initial.py` is an empty anchor, then the
  `Setting`, `FeatureFlag`, workflow, RBAC, notification-template, and
  schedule-config tables and their seed data.
- `tests/` — gate tests.
