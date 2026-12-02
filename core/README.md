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
per `(key, scope)`, and decrypts `is_secret` rows. `feature_enabled` (Phase 8)
and `workflow_for` (Phase 9b) land in later phases.

## Layout

- `apps.py` — `CoreConfig`, the app configuration.
- `models.py` — `Setting` and, in later phases, the flag/workflow/RBAC models.
- `values.py` — value typing, coercion, and key/cache-key rules; no ORM, so the
  write path (`models`) and the read path (`config`) share one definition.
- `crypto.py` — Fernet encryption for `is_secret` rows.
- `config.py` — the typed, scoped, cached accessor (`settings.get`).
- `audit.py` — the config audit sink Phase 12 wires to `AuditRecord`.
- `admin.py` — the `Setting` admin with write-time validation.
- `urls.py` — the app's URLconf, mounted at `/core/`.
- `migrations/` — schema; `0001_initial.py` is an empty anchor, then `Setting`
  and its seed data.
- `tests/` — gate tests.
