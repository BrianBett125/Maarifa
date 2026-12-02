# `core` — the database-driven configuration engine

`core` is the app that makes the platform configurable without a deploy. It
owns the concerns that the plan calls P0: system settings, feature flags, and
entity workflows, all stored as rows rather than code literals (see
`new_plan.md` §P0).

This phase (Phase 6) is the scaffold only: the app is installed, its URLconf is
mounted at `/core/`, and an empty `0001_initial` migration anchors it in the
migration history. Models arrive in the phases that own them:

| Phase | Adds |
| --- | --- |
| 7a | `Setting` model, migration, admin |
| 7b | `core/config.py` typed, scoped, cached accessor |
| 8 | `FeatureFlag` model and `feature_enabled()` |
| 9a | `WorkflowDefinition` / `WorkflowState` / `WorkflowTransition` |

Runtime access to configuration goes through one read path so every caller sees
the same precedence, caching, and validation:

```python
from core.config import settings, feature_enabled, workflow_for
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
the admin edits them with write-time validation. The runtime accessor,
`workflow_for` (Phase 9b), lands in a later phase.

## Layout

- `apps.py` — `CoreConfig`, the app configuration.
- `models.py` — `Setting`, `FeatureFlag`, and the `WorkflowDefinition` /
  `WorkflowState` / `WorkflowTransition` workflow models.
- `values.py` — value typing, coercion, and key/cache-key rules; no ORM, so the
  write path (`models`) and the read path (`config`) share one definition.
- `flags.py` — feature-flag rollout validation, deterministic per-user
  bucketing, and evaluation; no ORM, the counterpart of `values.py`.
- `workflows.py` — the workflow entity choices and the transition guard
  validator; no ORM, the counterpart of `flags.py` for workflows.
- `crypto.py` — Fernet encryption for `is_secret` rows.
- `config.py` — the typed, scoped, cached accessor (`settings.get`) and the
  flag read path (`feature_enabled`).
- `audit.py` — the config audit sink Phase 12 wires to `AuditRecord`.
- `admin.py` — the `Setting`, `FeatureFlag`, and workflow admins with write-time
  validation.
- `urls.py` — the app's URLconf, mounted at `/core/`.
- `migrations/` — schema; `0001_initial.py` is an empty anchor, then the
  `Setting`, `FeatureFlag`, and workflow tables and their seed data.
- `tests/` — gate tests.
