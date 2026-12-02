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

Nothing imports that path yet; Phase 7b creates it.

## Layout

- `apps.py` — `CoreConfig`, the app configuration.
- `admin.py` — admin registrations (empty until Phase 7a).
- `urls.py` — the app's URLconf, mounted at `/core/`.
- `migrations/` — schema; `0001_initial.py` is empty by design.
- `tests/` — gate tests.
