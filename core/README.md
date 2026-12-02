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

## Layout

- `apps.py` — `CoreConfig`, the app configuration.
- `models.py` — `Setting`, `FeatureFlag`, the `WorkflowDefinition` /
  `WorkflowState` / `WorkflowTransition` workflow models, and the `Permission` /
  `Role` / `RoleAssignment` authorization models.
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
- `crypto.py` — Fernet encryption for `is_secret` rows.
- `config.py` — the typed, scoped, cached accessor (`settings.get`), the flag
  read path (`feature_enabled`), the workflow read path (`workflow_for`,
  `transition`), and the authorization read path (`has`, `has_role`,
  `policy_for`).
- `audit.py` — the config audit sink Phase 12 wires to `AuditRecord`.
- `admin.py` — the `Setting`, `FeatureFlag`, workflow, and RBAC admins with
  write-time validation.
- `urls.py` — the app's URLconf, mounted at `/core/`.
- `migrations/` — schema; `0001_initial.py` is an empty anchor, then the
  `Setting`, `FeatureFlag`, workflow, and RBAC tables and their seed data.
- `tests/` — gate tests.
