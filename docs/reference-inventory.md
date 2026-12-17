# Repository baseline inventory

- **Audit date:** 2026-12-15
- **Slice:** G0.1, Baseline audit and consolidation
- **Branch:** `g01-baseline-audit`
- **Reference:** `plan.md` section 2, checked against the current application and its configuration.

This inventory records what matched, what differed, and where each baseline
claim is supported. The repository code and configuration are the evidence for
runtime behavior; environment-specific provider names are not inferred from
connection URLs.

## Baseline findings

| Plan section | Finding | Evidence and correction |
| --- | --- | --- |
| 2.1 Stack | Python 3.14, Django 5.2, PostgreSQL, Redis, Celery, Django templates, Bootstrap 5.3.8, Markdown, `nh3`, Pygments, pytest, ruff, djlint, and GitHub Actions match the repository. | `.python-version`, `requirements*.txt`, `docker-compose.yml`, `ll_project/settings.py`, `theme/assets.lock.json`, and `.github/workflows/ci.yml`. Compose specifies PostgreSQL 17 with pgvector and Redis 7. The app reads database/cache URLs from environment variables; it does not prove which hosted database or Redis provider is used. |
| 2.2 Apps | `core`, `learning_logs`, `accounts`, and `theme` are installed Django apps. `ll_project` owns project configuration and the root URLconf. `core/` is mounted at `/core/` with an empty URLconf; `theme` has no model or URLconf. | `ll_project/settings.py`, `ll_project/urls.py`, `core/urls.py`, `theme/apps.py`. |
| 2.3 Domain model | `User → Topic → Entry → Attachment` and the listed fields match. `Entry.body_html` is regenerated when a save writes `body_markdown`; a partial save that does not write Markdown leaves the stored render alone. | `learning_logs/models.py`; migrations `learning_logs/migrations/0001_initial.py` through `0007_attachment.py`. |
| 2.4 Config engine | Typed/scoped settings, feature flags, workflow rows, RBAC, notifications, schedules, audit records, and the documented accessors exist. All six seeded flags default off; `rich_editor` and `attachments` are wired into the current UI. | `core/models.py`, `core/config.py`, `core/flags.py`, `core/migrations/0003_seed_settings.py`, `0005_seed_feature_flags.py`, `0013_seed_editor_markdown_flavor.py`, and `0014_seed_media_allowed_types.py`. The Markdown flavor and allowed media types are later seeds, not part of the initial settings migration. |
| 2.5 Routes | The topic, entry, workflow, Markdown preview, attachment, auth, and admin routes match the URLconfs. Topic and entry deletion use GET for confirmation and POST for mutation. The API/WebSocket absence matches the registered URLconfs. | `learning_logs/urls.py`, `learning_logs/views.py`, `accounts/urls.py`, `accounts/views.py`, `ll_project/urls.py`. |
| 2.6 Design system | Forest-green and sage tokens, light/dark themes, `mf-` components, the shared shell, ES-module islands, and the styleguide match. The styleguide includes samples under both theme attributes. | `theme/static/theme/css/`, `theme/static/theme/js/`, `theme/templates/theme/styleguide.html`, `theme/templates/theme/styleguide_section.html`. |
| 2.6 Quality gates | The contrast script evaluates 22 pairs in each theme (44 evaluations total). Responsive tests cover 320, 375, 768, and 1280 px on the home and topics surfaces; other flows have their own viewport sets. Six F10 visual snapshots are in `reference/screenshots/f10/`. | `bin/check_theme_contrast.py`, `theme/tests/test_browser.py`, `theme/tests/test_visual_regression.py`, `reference/screenshots/f10/`. Do not interpret the responsive list as coverage of every screen or as including 1440 px. |
| 2.7 Deployment | Scalingo is the primary target. The Procfile defines web, worker, beat, and postdeploy processes. The Vercel configuration has a WSGI function and build command but no worker or beat. | `Procfile`, `bin/post_deploy.sh`, `vercel.json`, `ll_project/settings.py`. README now describes Vercel as demo/preview only and names the background-work limitation. |
| 2.8 G0 gaps | No manual tags, trash, entry conflict protection, preferences page, or import/export routes/models were found in the current implementation. Topic listing is paginated, but entry listing on a topic page is not. | `learning_logs/models.py`, `learning_logs/views.py`, `learning_logs/urls.py`, and the templates under `learning_logs/templates/learning_logs/`. |

## Documentation reconciliation

- Replaced README legacy Phase 1–24 and F1–F12 status presentation with a table
  copied from `plan.md` section 18. G0.1 is marked `Done`, dated 2026-12-15, for
  the local fast-forward merge into `main`.
- Pointed the README roadmap, project structure, and current phase references at
  `plan.md`, `docs/reference-inventory.md`, and `docs/adr/`.
- Made `plan.md` trackable in Git so the public README roadmap link resolves in a
  fresh checkout; `CLAUDE.md` remains a local agent instruction file.
- Removed the three superseded root planning documents (`new_plan.md`,
  `frontend.md`, and `frontend_redesign.md`) from this task branch.
- Updated active Markdown links in `core/README.md` and `theme/README.md` that
  targeted the superseded `new_plan.md` and `frontend.md` files.
- Checked `.github/PULL_REQUEST_TEMPLATE.md`; it contains no links to the
  superseded planning files.
- Updated the README deployment matrix and Vercel section: Scalingo is primary;
  Vercel does not run the Celery worker or beat.
- Created one dated decision record for each ADR-01 through ADR-15 in
  `docs/adr/`, copying the decision, rationale, and rejected option from
  `plan.md` section 3.

## Verification baseline

| Measurement | Result | How measured |
| --- | --- | --- |
| Full pytest suite | 1,093 passed in 301.66s, freshly run 2026-12-15. | `.venv/bin/pytest -q` was launched through a Python bootstrap that overrode only `DATABASE_URL`'s port to 5434. It used local PostgreSQL and Redis; `.env` was not changed. |
| Coverage | 95.46%, freshly measured; CI's 95% floor passes. The committed badge reads 96%; its separate non-browser lane was not rerun in this audit. | `.venv/bin/pytest -q --cov --cov-report=term-missing --cov-fail-under=95`, launched through the same process-local DB port override. `bin/update_coverage_badge.py` scopes its badge lane to `not browser`. |
| Authored CSS | 55,300 / 61,440 bytes — pass, freshly measured 2026-12-15. | `.venv/bin/python bin/check_theme_budgets.py`. |
| Authored JavaScript | 10,014 / 20,480 bytes — pass, freshly measured 2026-12-15. | `.venv/bin/python bin/check_theme_budgets.py`. |
| Contrast | 44 evaluations across light and dark themes — all pass, freshly checked 2026-12-15. | `.venv/bin/python bin/check_theme_contrast.py`. |
| Migration state | No model changes detected. | `.venv/bin/python manage.py makemigrations --check --dry-run`. |
| Browser / responsive / visual lanes | 42 browser tests passed; 12 responsive tests passed; 6 visual tests passed (2026-12-15). | CI marker groups: `browser and not responsive and not visual`; `browser and responsive`; `browser and visual`. Source: `.github/workflows/ci.yml`. |
| README docs gate | 9 passed after the final README link/status edits. | `.venv/bin/pytest tests/test_readme.py -q`. |
| Ruff | Pass, freshly checked 2026-12-15. | `.venv/bin/ruff check .`. |

The last previously recorded full-suite result in the legacy phase log was 880
passed (Phase 16, 2026-12-08). It is historical and is not substituted for the
fresh run above.

## Environment notes and limits

- The active `.env` points `DATABASE_URL` to port 5433, while the already-running
  local Compose PostgreSQL container is published on 5434. The baseline command
  supplied the running port only to its process; no environment file or
  persistent service configuration was edited.
- The fresh full-suite coverage is 95.46%. The committed badge remains 96% from
  its non-browser lane, which was not rerun here. The separate browser marker
  groups completed after the full-suite run and are listed above.
- This inventory verifies application code and checked-in configuration. It
  does not validate live Scalingo, Vercel, Neon, or Redis-provider accounts.
