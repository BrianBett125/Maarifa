<p align="center">
  <img src="learning_logs/static/learning_logs/maarifa-mark.svg" width="96"
       alt="Maarifa open-book and checkmark logo">
</p>
<h1 align="center">Maarifa</h1>
<p align="center"><strong>Learn. Reflect. Understand. Grow.</strong></p>

<p align="center">
  <a href="https://github.com/BrianBett125/Maarifa/actions/workflows/ci.yml?query=branch%3Amain">
    <img src="https://github.com/BrianBett125/Maarifa/actions/workflows/ci.yml/badge.svg?branch=main"
         alt="CI status">
  </a>
  <a href=".github/badges/coverage.json">
    <img src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/BrianBett125/Maarifa/main/.github/badges/coverage.json"
         alt="Test coverage">
  </a>
  <img src="https://img.shields.io/badge/version-1.1-blue" alt="Version 1.1">
  <img src="https://img.shields.io/badge/python-3.14-blue" alt="Python 3.14">
  <img src="https://img.shields.io/badge/django-5.2%20LTS-092E20" alt="Django 5.2 LTS">
  <img src="https://img.shields.io/badge/license-MIT-green" alt="MIT License">
  <img src="https://img.shields.io/github/last-commit/BrianBett125/Maarifa" alt="Last commit">
  <img src="https://img.shields.io/github/commit-activity/m/BrianBett125/Maarifa" alt="Commit activity">
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> &middot;
  <a href="#usage">Usage</a> &middot;
  <a href="#configuration">Configuration</a> &middot;
  <a href="#architecture">Architecture</a> &middot;
  <a href="#testing">Testing</a> &middot;
  <a href="#deployment-on-vercel">Deploy</a> &middot;
  <a href="#contributing">Contributing</a>
</p>

---

## Table of Contents

- [Why Maarifa](#why-maarifa)
- [Features](#features)
- [Screenshots](#screenshots)
- [Quick Start](#quick-start)
- [Usage](#usage)
- [Configuration](#configuration)
- [Architecture](#architecture)
- [Tech Stack](#tech-stack)
- [Project Status](#project-status)
- [Project Structure](#project-structure)
- [Testing](#testing)
- [Deployment on Scalingo](#deployment-on-scalingo)
- [Deployment on Vercel](#deployment-on-vercel)
- [Troubleshooting](#troubleshooting)
- [FAQ](#faq)
- [Roadmap](#roadmap)
- [Contributing](#contributing)
- [License](#license)
- [Author](#author)

---

## Why Maarifa

Maarifa (Swahili for *knowledge*) is a Django learning platform for organizing
topics and recording what you learn under each one, with the goal of measuring
understanding, finding gaps, and building real expertise.

The project is built as a **configuration-first** platform: system settings,
feature flags, roles, and entity workflows are stored as database rows, not
hardcoded. An operator changes behavior in the admin, not in a release. That
foundation (the `Setting` store and its typed, scoped accessor) is live, and
everything after it is config rather than a rewrite.

Data is private by construction: every topic belongs to one user, and ownership
is enforced server-side on every view, so one user can never read or modify
another user's data.

---

## Features

- **Accounts.** Register, log in, log out, with password change and reset from
  Django's auth views. Already-signed-in users are redirected away from the
  login and register forms.
- **Topics and entries.** Create, view, rename, and delete topics; create, view,
  edit, and delete the entries under each one. Deletes go to Trash for
  restoration before the configured retention period expires. Trash is gated by
  the `trash` feature flag, which is seeded off; the daily purge task requires
  a running Celery worker and beat process.
- **Manual tags.** When the `tags` feature flag is enabled, add reusable labels
  to topics and entries, filter lists by every selected tag, and merge or rename
  labels from the tag manager. Names are normalized per owner, and the flag is
  seeded off.
- **Safer entry editing.** Entries can have optional titles and versioned edits;
  stale saves return a conflict instead of overwriting newer work. The Markdown
  editor keeps recoverable local drafts and clears them on logout.
- **Account preferences.** G0.6 adds user-scoped theme, language,
  time-zone, and density settings, with request-time locale and time-zone
  activation. G5.5 adds a public language selector, signed-in language
  preference, translated settings/footer strings, and locale-specific system
  entry and notification templates. The checked Swahili set is still partial:
  29 of 896 extracted application messages are translated, so most screens
  continue to render in English.
- **OAuth and multi-factor authentication.** G5.4 supports deployment-wide
  Google and GitHub credentials, verified-email account linking, TOTP with
  single-use recovery codes, role-based MFA requirements, and per-session
  revocation. Provider credentials are optional environment secrets.
- **Learning dashboard.** G2.2 adds private, owner-scoped study totals from
  daily aggregates, a 53-week activity heatmap with table access, workflow-based
  topic progress, weekly bars, recent entries, and a continue-studying card.
  Enable the `dashboard` flag to show the page and `progress_charts` to show
  charts; both flags are seeded off.
- **Streaks and learning goals.** G2.3 adds local-calendar streaks with a
  post-midnight grace window and weekly rest allowance, unique milestones with
  a dismiss-once toast and timeline, and configurable daily/weekly goals based
  on aggregate minutes, entries, or reviews. Time-zone changes rebuild local
  aggregate dates from UTC events. The `streaks` and `goals` flags are seeded
  off; new accounts receive the configured daily minutes goal.
- **Study reminders.** G2.4 adds verified-email-only goal reminders, reminder
  time and quiet-hours preferences, signed unsubscribe without login, and a
  standalone contracted email sender. Delivery requires the separately
  deployed notification process and configured Postmark credentials.
- **Retention and revision reminders.** G3.5 derives daily Good/Easy review
  retention from review history, shows an owner-only trend and weakest topics,
  and sends an optional local-time reminder when enough cards are due and no
  review has happened that day. Configure the history window with
  `retention.window_days` and the reminder threshold with `reminders.min_due`;
  delivery uses the verified-email preferences and quiet hours above.
- **Quizzes and self-assessment.** G3.6 adds owner-scoped manual quiz authoring, immutable attempts, deterministic multiple-choice scoring, self-graded open answers, and confidence history for topics and entries. The dashboard Needs review list ranks quiz misses, low confidence, and retention evidence; quizzes and confidence controls are feature-flagged.
- **AI gateway.** G4.1 routes model calls through versioned capability contracts, numbered prompts, audited and quota-limited responses, local Claude Code generation, and owner-scoped local embeddings. A global kill switch and per-user capability list gate calls, interfaces, and queued work; user consent is stored separately.
- **AI study suggestions.** G4.3 proposes tags and cards for learner review, generates validated quizzes, and grades open answers against stored rubrics. Suggestions require explicit acceptance, generated cards can be edited before saving, and AI grading is recorded with the immutable attempt. AI features require consent and the relevant feature flags; model-quality thresholds require a separately enabled paid evaluation.
- **Personalized study support.** G4.4 adds owner-scoped Study next recommendations, evidence-linked knowledge gaps, editable topic objectives with a manual path, and labeled live quality metrics for recommendations, gaps, and objectives. G4.5 adds offline capability contract gates, a nightly evaluation task, learner usage and operator cost/quality reports, configurable model-rate estimates, and rolling budget alerts. Live model-quality scores require the configured local Claude runtime.
- **Markdown editor with a live preview.** An entry body is authored as
  Markdown and stored with its sanitized render (`body_html`). The preview is
  server-rendered by the same pipeline that produces the stored HTML, so what you
  see is what is saved. Fenced code blocks are highlighted server-side with
  Pygments. The entry editor also supports reusable system and personal
  templates, keyboard formatting shortcuts, a word count, reading-time estimate,
  split preview, and a focus mode. Template selection and management are gated
  by the `entry_templates` feature flag; the per-user limit is controlled by
  `templates.max_per_user` (default 50).
- **Attachments.** Upload a file to an entry, download it, and delete it, with
  owner-scoped storage and a content-type allowlist.
- **Privacy and backups.** G5.6 adds a live account data inventory, delayed and
  re-authenticated account deletion, login cancellation during the grace
  period, and scheduled AES-256-GCM encrypted PostgreSQL and private-media
  backups. Backups use the configured S3-compatible storage in production and
  expire according to `backups.retain_days`. Deletion does not immediately
  remove encrypted backups; those expire on that retention schedule.
- **Configuration engine.** Typed settings resolved with precedence
  `user > space > global`, cached in Redis, and editable in the admin with no
  deploy (`core.config`).
- **Feature flags.** `feature_enabled()` gates a feature without shipping code
  (the Markdown editor is the first flag).
- **Database-driven workflows.** Each entity's lifecycle (states and
  transitions) is stored as rows a customer redefines in the admin, with guards
  naming roles and permissions rather than code.
- **Audit trail.** An append-only `AuditRecord` sink, wired to login and logout
  signals and to the workflow engine.
- **Design system.** A shared look built on design tokens (`--mf-*`), cascade
  layers, and `mf-` components, with light and dark themes, a skip link, and
  WCAG 2.2 AA contrast checked in CI.
- **Health probes.** Liveness checks for the runtime dependencies (Postgres,
  Redis, cache).
- **Background processing.** Celery worker and beat, with the beat schedule
  loaded from database rows, ready for scheduled work.

---

## Screenshots

The learner dashboard in dark mode, shown at desktop and mobile sizes. The
forest-green palette is used throughout both views.

**Desktop · 1440 px · dark mode**

![Maarifa learner dashboard in dark mode on desktop](reference/screenshots/f10/dashboard-desktop-dark.png)

**Mobile · 320 px · dark mode**

![Maarifa learner dashboard in dark mode on mobile](reference/screenshots/f10/dashboard-mobile-dark.png)

---

## Quick Start

### Prerequisites

- **Python 3.14** (pinned in [.python-version](.python-version)).
- **Docker** with Compose, to run PostgreSQL and Redis locally (or any reachable
  PostgreSQL 17 with `pgvector` and Redis 7).
- **Git**.

There is no SQLite path. The app needs PostgreSQL and Redis in every
environment, including local development.

### 1. Clone the repository

```bash
git clone https://github.com/BrianBett125/Maarifa.git
cd Maarifa
```

### 2. Create and activate a virtual environment

```bash
python3 -m venv .venv
source .venv/bin/activate
```

On Windows:

```bash
.venv\Scripts\activate
```

### 3. Install dependencies

For running the app:

```bash
pip install --upgrade pip
pip install -r requirements.txt
```

To also run the test suite, the template linter, and the browser lane, install
the dev requirements instead. They include everything in `requirements.txt`:

```bash
pip install -r requirements-dev.txt
```

### 4. Start PostgreSQL and Redis

```bash
docker compose up -d
```

PostgreSQL is published on host port **5433** (so a system PostgreSQL on 5432
does not collide) and Redis on **6379**. Confirm both are up:

```bash
docker compose ps
```

Both services define health checks, so `ps` reports `healthy` when they are
ready to accept connections.

### 5. Create your `.env` file

The settings module reads `DJANGO_SECRET_KEY` from the environment and refuses
to start without it. Copy the template and generate the two keys:

```bash
cp .env.example .env
python -c "from django.core.management.utils import get_random_secret_key as k; print(k())"
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Paste the first value into `.env` as `DJANGO_SECRET_KEY` and the second as
`SETTINGS_ENCRYPTION_KEY`, replacing the template's `replace-me-...`
placeholders. The Fernet key encrypts tenant-level operational secrets stored as
`is_secret` settings; it may be left blank until such a row exists, and the first
read or write of one then fails loudly instead of falling back to plaintext. The
template already points `DATABASE_URL` and `REDIS_URL` at the Docker services
above. The real `.env` is git-ignored and must never be committed.

### 6. Apply migrations

```bash
python manage.py migrate
```

### 7. Create a superuser

Configuration is edited in the admin, so this is worth doing:

```bash
python manage.py createsuperuser
```

### 8. Run the development server

```bash
python manage.py runserver
```

Then open:

- App: <http://127.0.0.1:8000/>
- Admin: <http://127.0.0.1:8000/admin/>

Sanity check the configuration at any point with:

```bash
python manage.py check
```

---

## Usage

### Create and grow a topic

1. Log in, then open **Topics** and choose **New topic**.
2. Open the topic and add an entry. Write the body in Markdown; the preview pane
   renders it with the same pipeline that stores it.
3. Upload an attachment to an entry, and download it again from the entry page.

### Search topics and entries

With the `search` and `command_palette` feature flags enabled, search opens from
the workspace rail or with `Ctrl/Cmd+K`. Use `/` to open it from the page, then
arrow keys and Enter to choose a result or action. Search supports `tag:`,
`topic:`, and `state:` filters. Results use the signed-in user's live topics
and entries; trashed rows are hidden immediately and return when restored.

After deploying the search migration, rebuild documents for existing content
with `python manage.py reindex_search`. The command is safe to rerun and accepts
`--chunk-size` (1–5000). Restart the web and Celery worker services after
deploying code; enable the two flags when ready to expose search.

### Link notes together

Enable the `internal_links` feature flag to add note linking. In an entry, type
`[[` and search for a topic or entry, then choose a result with the arrow keys
and Enter. Links use `[[e:<id>|label]]` for entries and
`[[t:<id>|label]]` for topics; the picker inserts the ID form for you. Each
topic and entry page lists the live notes that link to it. Links stay broken
while their target is in Trash and become live again when it is restored;
purging the target removes the stored link row. Cross-owner references stay as
plain Markdown text and are not persisted. The limit is controlled by the
global `links.max_per_entry` setting (default 200).
Link labels may be up to 500 characters.

The `internal_links` flag is seeded off. Apply migrations, then enable it in the
admin when ready. Restart the web processes after deploying; no Celery worker
or beat restart and no backfill are required because links are extracted when
an entry is saved.

### Import and export data

Enable the `exports` and/or `imports` feature flags to reveal the matching
links under Settings. JSON exports carry topics, entries, version history,
tags, internal links, collections, bookmarks, flashcards, and goals. Markdown
ZIPs contain one folder per topic with note front matter; imports also accept
Obsidian-style YAML front matter and `[[Note title]]` links. Card imports accept
CSV and TSV. Every import starts with a read-only preview; choose whether to
skip, merge, or rename conflicts before confirming. Archive paths are never
extracted, and traversal, zip bombs, excessive files, invalid UTF-8, unsafe YAML
aliases, oversized Markdown, and content beyond the editor's sanitizing limits
are rejected before writes.

Exports use the configured private media backend and signed download links that
expire after `exports.link_ttl_minutes`. A daily Celery beat task removes
expired exports and abandoned import previews. Runtime limits are controlled by
`exports.formats`, `exports.max_mb`, `exports.link_ttl_minutes`,
`imports.max_mb`, and `imports.max_entries`. PDF generation uses WeasyPrint and
needs Pango 1.44 or newer on both web and Celery worker hosts; see the
[WeasyPrint installation guide](https://doc.courtbouillon.org/weasyprint/latest/first_steps.html#installation).

Before enabling either feature flag in a deployment, apply the database
migrations and install Pango 1.44 or newer on every web and Celery worker host.
On Scalingo, the repository's [Aptfile](Aptfile) installs the Pango runtime
libraries into the slug used by each process. Deploy that change, then restart
the web process, Celery worker, and Celery beat so they load the migrated schema
and the new export and cleanup tasks. For Scalingo, `scalingo --app maarifa
restart` restarts all configured processes. Verify PDF export and background
cleanup before enabling the `exports` or `imports` flags.

### Change behavior without a deploy

Configuration and workflows live in the database. In the admin
(`/admin/`) an operator can:

- Add or edit a `Setting` row. Values are typed and validated; a `user` or
  `space` scoped row overrides the global one.
- Toggle a `FeatureFlag` to turn a gated feature on or off.
- Redefine a workflow's states and transitions, naming roles and permissions in
  guards rather than editing code.

### Read configuration from code

Every caller reads the same accessor, so precedence, caching, and validation are
identical everywhere:

```python
from core.config import settings

page_size = settings.get('search.page_size', default=20)
theme = settings.get('ui.theme', scope=request.user)   # user > space > global
```

Gate a feature:

```python
from core.flags import feature_enabled

if feature_enabled('editor.markdown', user=request.user):
    ...
```

### Use the design system

Screens extend the one shell layout and compose `{% include %}` components. A
component is parameterised with `only`, so it can read exactly the values it was
handed and nothing from the page context:

```django
{% include "theme/components/status_badge.html" with state=state label=state only %}
```

Authoring conventions (where a token, a component, or a JS island belongs) are in
[theme/README.md](theme/README.md).

---

## Configuration

Settings have two homes: **environment variables** for infrastructure (secrets,
connection strings, deploy switches) and **`Setting` rows** for application
behavior an operator changes at runtime. Infrastructure stays in the
environment; behavior moves to the database.

### Environment variables

Set these in `.env` for local development, or in the host's environment for
deployment. See [.env.example](.env.example) for the template.

| Variable | Required | Default | Purpose |
| --- | --- | --- | --- |
| `DJANGO_SECRET_KEY` | Yes | none | Django secret key. The app raises `ImproperlyConfigured` if it is missing. |
| `SETTINGS_ENCRYPTION_KEY` | For secret settings | none | Fernet key that encrypts `is_secret` setting rows. Infrastructure, so it is an env var, never a setting. Required only once a secret row exists; a read or write of one without it fails loudly. |
| `BACKUP_ENCRYPTION_KEYS` | Backup worker | none | Comma-separated Fernet-format keys for AES-256-GCM encrypted database/media backups. The first key encrypts new archives; keep older keys after it until their backups expire. |
| `DJANGO_DEBUG` | No | `True` | Set to `False` in production. Turns on HTTPS redirect, HSTS, and secure cookies. |
| `DJANGO_ALLOWED_HOSTS` | When `DEBUG=False` | empty | Comma-separated hostnames the app will serve. |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | For a custom domain | empty | Comma-separated https origins (scheme included) allowed to send POST requests. The Vercel and Scalingo hostnames are added automatically; set this only for a custom domain. |
| `GOOGLE_OAUTH_CLIENT_ID` / `GOOGLE_OAUTH_CLIENT_SECRET` | Optional, as a pair | unset | Deployment-wide Google OAuth app credentials. Register `/accounts/google/login/callback/` as the callback URL. |
| `GITHUB_OAUTH_CLIENT_ID` / `GITHUB_OAUTH_CLIENT_SECRET` | Optional, as a pair | unset | Deployment-wide GitHub OAuth app credentials. Register `/accounts/github/login/callback/` as the callback URL. |
| `DATABASE_URL` | No | the Docker service (`postgres://maarifa:maarifa@127.0.0.1:5433/maarifa`) | PostgreSQL connection string, read in every environment. Neon on Vercel and the Scalingo addon inject it automatically. |
| `REDIS_URL` | No | the Docker service (`redis://127.0.0.1:6379/0`) | Redis connection string for the cache, read in every environment. Upstash on Vercel and the Scalingo addon inject it automatically. |
| `CELERY_BROKER_URL` | No | `REDIS_URL` | Optional dedicated Redis URL for Celery workers and beat. |
| `PUBLIC_BASE_URL` | When sending mail | none | Public HTTPS origin used to build email verification and unsubscribe links. |
| `NOTIFICATIONS_SERVICE_URL` | When sending mail | none | Base URL for the standalone notification sender. |
| `NOTIFICATIONS_SERVICE_TOKEN` | When sending mail | none | Shared bearer token between the web app and notification sender. |
| `POSTMARK_SERVER_TOKEN` | Notification sender | none | Postmark server API token. |
| `NOTIFICATIONS_FROM_EMAIL` | Notification sender | none | Verified sender address configured in Postmark. |
| `POSTMARK_MESSAGE_STREAM` | No | `outbound` | Postmark message stream used for transactional mail. |
| `POSTMARK_WEBHOOK_USERNAME` / `POSTMARK_WEBHOOK_PASSWORD` | Bounce webhook | none | Basic authentication credentials for Postmark bounce callbacks. |
| `LLM_CLAUDE_EXECUTABLE` | No | `claude` | Local Claude Code CLI executable used by the G4.1 LLM gateway. The CLI must be installed and authenticated on the worker host; no hosted model API is configured. |
| `LLM_CLAUDE_MODEL` | No | `opus` | Model alias passed to the local Claude Code CLI. |
| `LLM_CLAUDE_TIMEOUT_SECONDS` | No | `60` | Maximum runtime for one local text-generation request. |
| `LLM_EMBEDDING_MODEL` | No | `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` | FastEmbed model used for local 384-dimensional multilingual embeddings. |
| `LLM_EMBEDDING_CACHE_DIR` | No | FastEmbed default cache | Directory for downloaded ONNX model files; use persistent storage on workers. |
| `LLM_EMBEDDING_LOCAL_FILES_ONLY` | No | `False` | Set to `True` to prevent FastEmbed from downloading model files at runtime. |
| `S3_BUCKET_NAME` | No | none | Enables S3-compatible upload storage; requires the access key and secret below. |
| `S3_ACCESS_KEY_ID` / `S3_SECRET_ACCESS_KEY` | With S3 bucket | none | Credentials for the media bucket. |
| `S3_ENDPOINT_URL` | No | provider default | Endpoint for an S3-compatible provider. |
| `S3_REGION_NAME` / `S3_CUSTOM_DOMAIN` | No | provider default | Optional bucket region and public media domain. |
| `DJANGO_MEDIA_ROOT` | No | `<repo>/media` | Local media directory; optionally set for isolated backup/restore verification. |
| `PRIVATE_BACKUP_ROOT` | No | `<repo>/private_backups` | Local encrypted backup directory when S3 storage is not configured. Production backups require S3-compatible storage. |
| `VERCEL` | Vercel only | none | Set to `1` by the Vercel runtime. Its presence turns off debug, allows and trusts the deployment hostnames, and requires TLS (`sslmode=require`) to the Neon database. |
| `STACK` | Scalingo only | none | Set by Scalingo's buildpack. Its presence activates the Scalingo static-file configuration and requires TLS (`sslmode=require`) to the database. |

Partial S3 configuration stops startup instead of silently falling back to local
storage.

G5.6 scheduled backups also need PostgreSQL 17's `pg_dump` and `pg_restore`
binaries on the worker host. Scalingo installs them through the repository's
[Aptfile](Aptfile). Run `python bin/verify_backup_restore.py` against a
disposable local PostgreSQL server to create temporary databases, perform an
encrypted snapshot and restore, compare table counts and media bytes, then drop
the scratch databases. See the [backup runbook](docs/backups.md) for rotation
and restore instructions.

### Runtime settings

Database-backed settings are typed, scoped, and cached. The precedence is
`user > space > global`, and the accessor is `core.config.settings`. Secret rows
(`is_secret`) are encrypted with `SETTINGS_ENCRYPTION_KEY`. The engine, its value
rules, and its cache keys are documented in [core/README.md](core/README.md).

### Test and tooling configuration

| File | Purpose |
| --- | --- |
| [pytest.ini](pytest.ini) | `DJANGO_SETTINGS_MODULE`, the `eval` and `browser` markers, and `--create-db --strict-markers`. |
| [.coveragerc](.coveragerc) | Coverage scope (product code only) for the CI floor and the README badge. |
| [.djlintrc](.djlintrc) | Template-lint profile for `djlint`. |
| [docker-compose.yml](docker-compose.yml) | Local PostgreSQL 17 (pgvector) and Redis 7. |
| [.github/workflows/ci.yml](.github/workflows/ci.yml) | The CI pipeline (lint, migrations, tests, coverage, browser lane). |

---

## Architecture

G2.4 email delivery is a separate process (`Procfile.notifications`). The web
app renders database-backed notification templates and sends a fully rendered
payload over the versioned contract in `contracts/notifications/v1/`; the
sender has no ORM or database access. See
[`docs/contracts/g2-4-notifications.md`](docs/contracts/g2-4-notifications.md)
and [ADR 17](docs/adr/adr-17-transactional-email-provider.md). Configure the
sender URL/token, Postmark server token, verified sender address, public base
URL, and webhook credentials using the commented G2.4 entries in `.env.example`.
The sender can be deployed with `Procfile.notifications: web:` entry point.

Maarifa follows a **services-first** layout: one concern per directory, typed
contracts at the boundaries, and an independent test suite per unit.
Configuration is the spine: every app reads the same configuration engine
instead of local literals.

```mermaid
flowchart TD
    Browser["Browser"]
    subgraph App["Django (server-rendered, no SPA)"]
        URLs["URLconf<br/>ll_project/urls.py"]
        Views["Views<br/>learning_logs · accounts · core"]
        Config["Configuration engine<br/>core.config"]
        Templates["Templates<br/>theme shell + components"]
    end
    PG[("PostgreSQL 17<br/>+ pgvector")]
    Redis[("Redis 7<br/>cache + Celery broker")]
    Worker["Celery worker + beat"]
    Storage[("Media<br/>local or S3-compatible")]

    Browser --> URLs --> Views
    Views --> Config
    Views --> Templates
    Templates --> Browser
    Views --> PG
    Views --> Storage
    Config --> Redis
    Config --> PG
    Worker --> Redis
    Worker --> PG
```

The apps:

- [`core/`](core/README.md) is the configuration engine: the `Setting` store and
  its typed, scoped, cached accessor, feature flags, the workflow models and
  engine (guards, entity foreign keys), RBAC, notification templates, schedules,
  the audit sink, and the Markdown-to-sanitized-HTML pipeline.
- [`learning_logs/`](learning_logs) holds topics, entries, and attachments,
  owner-scoped. An entry body is authored as Markdown and stored with its
  sanitized render (`body_html`).
- [`accounts/`](accounts) is registration and authentication.
- [`theme/`](theme/README.md) is the design system: shared tokens, stylesheets,
  JS islands, icons, fonts, the component includes, and the one base layout every
  page extends. It owns no models, no URLconf, and no business logic.
- [`ll_project/`](ll_project) is project settings, the root URLconf, the Celery
  app, and the health probes.

The phased roadmap and current status live in [plan.md](plan.md), with its dated
baseline audit in [docs/reference-inventory.md](docs/reference-inventory.md) and
architecture decisions in [docs/adr/](docs/adr/). Shipped design-system
conventions are documented in [theme/README.md](theme/README.md).

---

## Tech Stack

| Layer | Technology |
| --- | --- |
| Language | Python 3.14 |
| Backend | Django 5.2 (LTS) |
| Frontend | Django templates and a custom design system (`theme`): design tokens, CSS cascade layers, and `mf-` components, with Bootstrap 5.3.8 vendored locally as the lowest layer. No SPA, no bundler. |
| Database | PostgreSQL through `DATABASE_URL` (PostgreSQL 17 with `pgvector` in local Docker Compose) |
| Cache / queue | Redis through `REDIS_URL` (`RedisCache`) and Celery; local Docker Compose uses Redis 7 |
| Background work | Celery worker and Celery beat |
| Uploads | Local filesystem, or any S3-compatible bucket (`django-storages`) |
| Markdown | `Markdown` for parsing, `nh3` for sanitizing, `Pygments` for code highlighting |
| Testing | `pytest` and `pytest-django` on PostgreSQL, `pytest-cov` for coverage |
| Linting | `ruff` (Python), `djlint` (templates) |
| CI | GitHub Actions (lint, template lint, localization, contrast and asset budgets, migration check, AI contract and encrypted backup restore gates, full tests with a 95% coverage floor, browser accessibility, responsive, and visual lanes; protected manual Scalingo deploy) |
| Deployment | Scalingo is primary (gunicorn, worker, beat, WhiteNoise); Vercel is demo/preview only |

Exact versions are pinned in [requirements.txt](requirements.txt) and
[requirements-dev.txt](requirements-dev.txt).

---

## Project Status

The dependency-ordered roadmap and the authoritative slice status are maintained in [plan.md](plan.md). The table below mirrors section 18.

**Current release:** V1.1, the shipped learning-log foundation (legacy phase numbering).

**Completed:** G0.1, Baseline audit and consolidation; G0.2, HTMX foundation and the standard list; G0.3, Soft delete and trash; G0.4, Manual tags; G0.5, Entry titles, optimistic locking, and draft safety; G0.6, Account and preferences; G1.1, Attachment post-processing and direct uploads; G1.2, Version history and restore; G1.3, Search and the command palette; G1.4, Internal links and backlinks; G1.5, Collections and bookmarks; G1.6, Entry templates and focus-mode editor; G1.7, RBAC sweep and database optimization; G1.8, Public site v2 and onboarding; G2.1, Learning events and daily aggregates; G2.2, Dashboard, heatmap and progress; G2.3, Streaks, milestones and goals; G2.4, Notifications service and study reminders; G2.5, Weekly reports and observability; G3.1, Roadmaps and prerequisites; G3.2, Study schedules; G3.3, Decks and cards; G3.4, Spaced-repetition scheduler and review sessions; G3.5, Retention and revision reminders; G3.6, Manual quizzes and self-assessment; G4.1, AI gateway and embeddings; G4.2, AI summaries and explanations; G4.3, Learner-reviewed AI tags, cards, quizzes and grading; G4.4, Recommendations, knowledge gaps and objectives; G4.5, AI contract evaluation, usage reporting and cost controls; G5.1, REST API, tokens and rate limiting; G5.2, Import and export; G5.4, OAuth sign-in and multi-factor authentication; G5.5, language selection and locale-specific data templates (partial translation; see concerns). G5.6, encrypted backups, privacy inventory and account deletion (complete with deployment and policy-text concerns); G5.7, Calendar, tasks, and Pomodoro (owner-scoped workflow tasks, private revocable iCalendar feeds, and server-timed focus sessions).

G2.1 adds privacy-scoped learning events, local-timezone daily aggregates, a nightly rebuild, and an opt-out tracking control in Settings. Entry text and search terms are not included in event data. Its search follow-up also brings the 10k-entry palette eval under the 150 ms p95 budget.

**G5.1 implementation:** the versioned REST API is available at `/api/v1/` when the `rest_api` feature flag is enabled. OpenAPI schema and the locally served interactive docs are at `/api/schema/` and `/api/docs/`. Settings provides personal API tokens with read/write scopes, optional expiry, one-time display, immediate revocation, and last-used tracking. The API currently exposes topics, entries, tags, collections, bookmarks, search, decks, cards, and due reviews. API writes use owner-scoped querysets and the existing RBAC checks; entry updates require `If-Match` and return 412 for stale versions. Create endpoints support `Idempotency-Key`; user-scoped request limits use the `api.rate_limit_per_min` setting. Login failures are rate limited using `auth.login_attempts_per_min` and `auth.lockout_minutes`.

**G5.2 implementation:** with `exports` and `imports` enabled, Settings links to private data export and import pages. Exports are built by Celery in JSON, Markdown ZIP, or PDF, stored in the configured private media backend, and downloaded through signed links that expire after `exports.link_ttl_minutes`. Imports accept Maarifa JSON, Markdown/Obsidian ZIP, and card CSV/TSV. They validate a dry-run preview before explicit confirmation, support skip/merge/rename duplicate strategies, sanitize Markdown, remap internal links, and reject unsafe archives. Daily beat cleanup deletes expired export files and abandoned import uploads. Settings rows control offered formats, size and archive-count limits; both flags ship off. The 2026-12-19 full suite passed 1,865 tests; after adding a WSGI/ASGI import smoke test, aggregate coverage is 95.06%, above CI's 95% gate. Scalingo installs Pango through [Aptfile](Aptfile); see the [WeasyPrint install guide](https://doc.courtbouillon.org/weasyprint/latest/first_steps.html#installation).

**Next:** G5.8, Final hardening and scalable deployment. G5.5’s language selection and locale data paths are implemented, but its Swahili catalog is partial: 29 of 896 extracted messages are translated. G5.1’s two-user ownership route-walk, token lifecycle, rate-limit, and OpenAPI response-conformance acceptance checks pass in the focused API suite.

| Slice | Name | Status | Merged | Notes |
|---|---|---|---|---|
| G0.1 | Baseline audit and consolidation | Done | 2026-12-15 | Baseline audited and docs consolidated. |
| G0.2 | HTMX foundation and the standard list | Done | 2026-12-15 | Merged; CI, browser, responsive, visual, and Vercel deployment checks pass. |
| G0.3 | Soft delete and trash | Done | 2026-12-15 | Merged as PR #17; 1,142 tests, lint, migration check, focused suite pass. |
| G0.4 | Manual tags | Done | 2026-12-15 | Merged as PR #18; implementation, lint, migration checks, Chromium acceptance, and 1,176 tests pass. |
| G0.5 | Entry titles, optimistic locking, draft safety | Done | 2026-12-15 | Merged to `main` as `38f92c3`; 1,182 tests, lint, migration checks, browser acceptance, and visual checks pass. |
| G0.6 | Account and preferences | Done | 2026-12-15 | User-scoped preferences, request activation, settings page, live theme toggle; full suite and Chromium checks pass. |
| G1.1 | Attachment post-processing and direct uploads | Done | 2026-12-16 | Async signature scanning, EXIF-free originals and thumbnails, owner-checked S3 presign/confirm/status and thumbnail routes, local multipart fallback, per-owner dedupe, and 24-hour orphan cleanup. Full suite: 1,196 passed; final attachment/eval lane: 53 passed. |
| G1.2 | Version history and restore | Done | 2026-12-16 | Immutable snapshots, optimistic restore, pin-aware pruning, owner-scoped word diffs, and flag-gated history UI shipped; 1,272 tests, 61 browser checks, focused restore eval, responsive viewports, lint, and migration checks pass. |
| G1.3 | Search and the command palette | Done | 2026-12-16 | Owner-scoped PostgreSQL search, async indexing and rebuild, keyboard palette, relevance evaluation, browser/accessibility checks; 1,290 tests pass. |
| G1.4 | Internal links and backlinks | Done | 2026-12-16 | Owner-scoped topic/entry links, broken-link recovery, backlinks and keyboard picker; full suite: 1,302 passed, browser/axe and 320/375px checks pass. |
| G1.5 | Collections and bookmarks | Done | 2026-12-16 | Owner-scoped collections/bookmarks, depth and item limits, cycle rejection, reorder controls, progressive bookmark buttons, feature gates, and collection.manage RBAC. Verification: 11 focused tests, browser tree/bookmark flow, RBAC denial, and Ruff pass. The 10k-entry palette p95 issue (247 ms vs 150 ms) belongs to G1.3. |
| G1.6 | Entry templates and focus-mode editor | Done | 2026-12-16 | Six sanitized system templates, owner-scoped personal templates with a transactional per-user cap, template picker/save/edit/delete flow, and keyboard-first focus/split editor controls. Added root-relative static URLs so editor modules load on nested entry routes. |
| G1.7 | RBAC sweep and database optimization | Done | 2026-12-16 | Explicit grants and two-user route coverage, workflow deletion guards, DEBUG-only demo seeding, and EXPLAIN-backed trash index shipped. On 10k entries, measured p95: topics 57.2 ms, topic detail 52.1 ms, search 136.0 ms; all G1.7 targets pass. Focused G1.7 suite: 331 passed; final CI also passes the full suite and browser, responsive, and visual lanes. |
| G1.8 | Public site v2 and onboarding | Done | 2026-12-17 | Public marketing and metadata refresh, privacy-minimized onboarding search event, real-data checklist, idempotent sample topic and notes, responsive/axe first-note eval under 120 seconds. CI regressions fixed: database access markers, RBAC guards, template lint, and theme-transition timing. Search palette latency follow-up completed in G2.1; the 10k-entry eval now passes its 150 ms p95 budget. |
| G2.1 | Learning events and daily aggregates | Done | 2026-12-17 | Append-only owner-scoped events, retry-safe beacon, tracking opt-out, active-time and idle safeguards, privacy detachment, local-timezone rollups, rebuild command and corpus eval. GiST trigram indexes bring the 10k-entry palette eval under 150 ms p95. Full suite: 1,433 passed, 1 skipped, 95.63% coverage. |
| G2.2 | Dashboard, heatmap and progress | Done | 2026-12-17 | Aggregate-backed owner-scoped dashboard, workflow completion, 53-week heatmap, period bars and continue card; full suite 1,447 passed, 1 skipped; focused dashboard/browser and visual baseline checks pass. |
| G2.3 | Streaks, milestones and goals | Done | 2026-12-17 | Local-calendar streaks with DST/time-zone rebuild, one-time milestones, aggregate-backed daily/weekly goals, owner-scoped management and dashboard rings. Targeted analytics/browser/eval: 11 passed; dashboard visuals: 4 passed. Full run: 1,459 passed, 1 skipped; fixed one browser fixture setup issue and verified it in the targeted run. |
| G2.4 | Notifications service and study reminders | Done | 2026-12-17 | Contracted Postmark sender, verified email preferences, opt-out-safe reminder claims, quiet hours and bounce suppression. Full suite before final form-error test: 1,498 passed, 1 skipped, 95.46% coverage; final focused gates: 137 passed. Live provider activation remains an operator setup step. |
| G2.5 | Weekly reports and observability | Done | 2026-12-17 | Local-week snapshots with active-day consistency, top tags and streak; verified opt-in email through G2.4 with durable retry-safe claims; owner-scoped report pages; dependency readiness, token-protected Prometheus metrics, structured JSON request/task logs, and staff status with latest task outcomes. Full suite: 1,502 passed, 1 skipped; the two stale seed-state assertions were updated and focused rerun passed (8 tests). |
| G3.1 | Roadmaps, modules, lessons, prerequisites | Done | 2026-12-18 | Owner-scoped roadmap CRUD, ordered modules and lessons, workflow-driven progress, hard/soft prerequisites with full cycle rejection, entry-unavailable handling, atomic moves/reordering, responsive accessible UI. Full suite: 1,522 passed, 1 skipped. |
| G3.2 | Study schedules | Done | 2026-12-18 | Deterministic prerequisite-first scheduling within selected weekdays and daily minutes; overload warnings report unscheduled lessons and the capacity shortfall; regeneration preserves done items; configurable defaults, owner-scoped schedule/status routes, responsive week/agenda views, and live capacity hint. Full suite: 1,532 passed, 1 skipped. |
| G3.3 | Decks and cards | Done | 2026-12-18 | Owner-scoped decks and basic/cloze cards, sanitized content, source-note links, suspend/bury controls, accessible responsive card selection, cloze eval corpus, and feature/config seeds. Full suite: 1,580 passed, 1 skipped, 95.51% coverage; browser, responsive, lint, migration, contrast, and asset-budget checks passed. |
| G3.4 | Spaced-repetition scheduler and review session | Done | 2026-12-18 | Configurable deterministic scheduler, owner-scoped timezone-aware queues, daily caps and oldest-first catch-up, idempotent grading with exact-state undo, append-only review events, accessible keyboard review flow, and frozen one-year eval. Full suite: 1,635 passed, 1 skipped, 95.24% coverage; eval, browser, responsive, lint, migration, contrast, and asset-budget checks passed. |
| G3.5 | Retention tracking and revision reminders | Done | 2026-12-18 | Deterministic owner-scoped rolling retention snapshots from ReviewLog, rebuild command and nightly task, accessible dashboard/deck SVG chart and weak-topic links, topic-scoped review queues, and DST-safe opt-in due-review reminders using existing email preferences and idempotency. Full suite: 1,660 passed, 1 skipped; retention eval, browser, responsive, visual, lint, migration, and system checks pass. |
| G3.6 | Manual quizzes and self-assessment | Done | 2026-12-19 | Owner-scoped quiz authoring and immutable attempts; deterministic MC scoring and self-graded open answers; confidence history and needs-review ranking across quiz misses, confidence and retention; responsive quiz, results and topic controls. Full suite: 1,688 passed, 1 skipped; browser, responsive, axe, lint, migration, contrast and asset checks pass. |
| G4.1 | Gateway, contract, embeddings, isolation guard | Done with concerns | 2026-12-19 | Local Claude Code and FastEmbed adapters, versioned prompt registry, shared capability gates, and owner-scoped vectors. Burst default matches plan at six/minute. Gateway, adapter, embedding, and AST acceptance checks passed in the full suite. Live CLI round-trip remains unverified because Claude Code is not installed in this environment. |
| G4.2 | Summaries and explanations | Done with concerns | 2026-12-18 | Async hash-checked summaries, bounded and audited gateway outputs, owner-scoped explain routes, polling/no-JS status pages, copy control, and flags/settings shipped. Full suite: 1,731 passed, 95.15% coverage; browser, responsive, eval, lint, migration, contrast, and asset gates pass. Paid model-quality eval remains unrun because the local Claude Code CLI is unavailable here. |
| G4.3 | Suggested tags, generated cards and quizzes, AI grading | Done with concerns | 2026-12-19 | Delayed hash-checked tag suggestions with accept/dismiss; editable card proposals; validated generated quizzes; batched rubric-based grading on immutable attempts; accepted-only tag search and filters. Full suite: 1,759 passed, 95.15% coverage; browser, responsive, visual, lint, migration, contrast and asset checks pass. Paid model-quality thresholds remain unverified because the local Claude CLI is unavailable; fixture evals pass. |
| G4.4 | Recommendations, gaps, objectives | Done with concerns | 2026-12-19 | Owner-scoped Study next recommendations use recent owned activity and embeddings; stale/foreign content is filtered and dismissals persist. G3.6 evidence-backed gaps link to contributing quiz, confidence and review sources; topic objectives support manual editing and flagged AI suggestions. A labeled live quality corpus and configurable thresholds (0.8 relevance, 0.7 gap agreement, 0.85 objectives quality) are checked in; scores remain unmeasured because the local Claude CLI is unavailable. |
| G4.5 | AI eval harness, cost dashboard, hardening | Done with concerns | 2026-12-19 | Per-capability offline golden contract gate with configurable thresholds and regression self-test; optional live labeled probes for all capabilities; nightly beat task and CI release gate; Settings-linked owner usage and consent pages; permission-gated operator cost dashboard with latest scores and model provenance, configurable token-rate estimates and persisted budget alerts. The offline self-test passed for all 10 capabilities. Live probes require `ai.eval.live=True` and local adapters; price rates require operator setup. |
| G5.1 | REST API, tokens, rate limiting | Done | 2026-12-19 | Versioned DRF endpoints, session and hashed bearer tokens, locally served OpenAPI docs, per-user Redis limits, audited login lockout, entry `If-Match`, idempotency and Settings token management. Ten API acceptance tests pass. The full 2026-12-19 repository run passed all 1,865 collected tests; prior local latency and visual baseline failures did not reproduce. |
| G5.2 | Import and export | Done | 2026-12-19 | Owner-scoped async JSON/Markdown/PDF exports with private storage, expiring signed download links, daily cleanup, safe CSV card export, and JSON/Markdown/Obsidian/CSV imports with read-only previews and atomic duplicate strategies. Archive paths, compression ratios, expanded/member sizes, UTF-8, Markdown and YAML are validated before writes; internal links remap to destination IDs. The full 2026-12-19 repository run passed 1,865 tests; aggregate coverage reached 95.06% after adding deployment entrypoint smoke coverage. Scalingo installs Pango for PDF rendering through `Aptfile`. |
| G5.3 | PWA, offline and sync | Done with concerns | 2026-12-19 | Root-scoped manifest/worker and offline shell; per-user IndexedDB snapshots/queue; idempotent POST sync with conflict copies; logout/account-switch cleanup; install prompt, conflict review, data-light setting, gate/browser tests, and conflict corpus. Full suite: 1,804 passed, 14 warnings; the additional live worker/offline-shell test and all 10 DB sync/corpus tests pass. Django, migration, template, JS syntax, Ruff, and 58 KiB asset-budget checks pass. The browser install prompt itself is not exercised in headless Chromium. |
| G5.4 | OAuth and MFA | Done | 2026-12-19 | Google and GitHub sign-in with deployment-wide environment credentials, state and PKCE; verified-email linking policy; role-based TOTP and one-time recovery codes; active-session list with immediate per-session revoke. 65 account/security tests and evals pass, including axe across 10 auth/security screens. The full suite passed: 1,816 tests before the final axe eval was added; the final focused run passed 69 tests. See [ADR-21](docs/adr/adr-21-oauth-mfa-library.md). |
| G5.5 | Swahili and English interface | Done with concerns | 2026-12-19 | Language preference/cookie selection, locale-specific notification and system entry templates, selected marked Swahili strings, catalog compile gate, and 320px pseudo-locale check. 58 focused tests pass. 29 of 896 extracted application messages are translated; most screens remain English. The accepted implementation does not yet provide whole-product Swahili. |
| G5.6 | Backups, privacy, account deletion | Done with concerns | 2026-12-19 | Encrypted PostgreSQL and media snapshots, nightly ScheduleConfig job, retention cleanup, strict scratch restore command, live data inventory, re-authenticated 14-day deletion grace/cancel, media retry queue, audit anonymization, and Kenya DPA engineering map. 66 focused tests pass; the CI-equivalent scratch restore verified 84 tables and media bytes. OD-7 owner-written privacy policy/terms remain intentionally unpublished; production secrets and S3-compatible storage must be configured. |
| G5.7 | Calendar, tasks, Pomodoro | Done | 2026-12-19 | Owner-scoped workflow tasks with a flag-gated dashboard summary, private hashed revocable iCalendar feeds, server-timed pause/resume Pomodoro sessions, analytics events, and a five-minute abandonment sweep. Full suite: 1,882 passed, 14 warnings, 95.14% coverage; CI lint, migration, accessibility, responsive and visual checks pass. |
| G5.8 | Final hardening and scalable deployment | Todo | | |
| G6.1 | Spaces and sharing | Todo | | |
| G6.2 | Groups and comments | Todo | | |
| G6.3 | Follows, feed, shared roadmaps | Todo | | |

The repository also contains the completed legacy foundation phases 1–16 and frontend phases F1–F11. The dated baseline audit is in [docs/reference-inventory.md](docs/reference-inventory.md).

---

## Project Structure

```text
Maarifa/ (repository checkout directory)
├── manage.py
├── requirements.txt              # runtime dependencies (pinned)
├── requirements-dev.txt          # + lint, browser lane, and coverage tooling
├── pytest.ini                    # pytest configuration and lane markers
├── .coveragerc                   # coverage scope for the CI floor and badge
├── .djlintrc                     # template-lint profile
├── conftest.py                   # test bootstrap (documents the test environment)
├── docker-compose.yml            # local PostgreSQL 17 + pgvector, and Redis
├── Procfile                      # Scalingo process definitions (web, worker, beat, postdeploy)
├── vercel.json                   # Vercel function config (WSGI entrypoint, maxDuration)
├── .python-version               # Python version the platforms build with
├── .env.example                  # template for local configuration
├── plan.md                       # roadmap, decisions, contracts, and status tracker
├── docs/
│   ├── reference-inventory.md    # dated baseline audit
│   └── adr/                      # architecture decision records
├── reference-inventory.md        # historical phase-by-phase implementation notes
├── bin/
│   ├── build_theme_assets.py     # fetch and pin the theme's third-party assets
│   ├── check_theme_budgets.py    # enforce the CSS and JS byte budgets
│   ├── check_theme_contrast.py   # enforce the WCAG contrast pairs
│   ├── update_coverage_badge.py  # regenerate the README coverage badge
│   └── post_deploy.sh            # runs `migrate` after each deploy
├── docker/
│   └── postgres/
│       └── init.sql              # enables the pgvector extension on first start
├── .github/
│   ├── workflows/ci.yml          # lint, migrations, tests + coverage, browser lane
│   ├── PULL_REQUEST_TEMPLATE.md  # the contribution checklist (includes README currency)
│   └── badges/coverage.json      # the shields.io endpoint document for the coverage badge
├── ll_project/                   # project settings, URLconf, Celery, health probes
│   ├── celery.py                 # Celery app; beat schedule loaded from ScheduleConfig rows
│   ├── settings.py
│   ├── health.py                 # liveness probes for runtime dependencies
│   ├── tasks.py
│   ├── urls.py
│   ├── wsgi.py
│   └── asgi.py
├── learning_logs/                # topics, entries, and attachments (owner-scoped)
│   ├── migrations/               # 0001 through 0007
│   ├── static/learning_logs/     # the logo mark, app stylesheet, Pygments stylesheet
│   ├── templates/learning_logs/  # the topic and entry screens
│   ├── tests/                    # gate tests
│   ├── admin.py
│   ├── apps.py
│   ├── forms.py
│   ├── models.py
│   ├── urls.py
│   └── views.py
├── analytics/                    # append-only learning events and local-day aggregates
│   ├── migrations/
│   ├── management/commands/      # aggregate rebuild command
│   ├── tests/
│   ├── aggregation.py
│   ├── events.py
│   ├── privacy.py
│   └── tasks.py
├── accounts/                     # registration and authentication
│   ├── migrations/
│   ├── templates/registration/
│   ├── tests/
│   ├── admin.py
│   ├── apps.py
│   ├── models.py
│   ├── urls.py
│   └── views.py
├── core/                         # database-driven configuration engine
│   ├── README.md                 # the engine's own guide
│   ├── apps.py
│   ├── models.py                 # config, workflow, RBAC, notification, schedule, audit models
│   ├── values.py                 # value typing, coercion, key and cache-key rules
│   ├── flags.py                  # feature-flag validation, bucketing, evaluation
│   ├── workflows.py              # workflow entity choices and guard validation
│   ├── rbac.py                   # authorization choices and pure scope logic
│   ├── notifications.py          # template grammar, validation, and rendering
│   ├── schedules.py              # crontab fields, validation, expression formatting
│   ├── rendering.py              # Markdown to sanitized HTML pipeline
│   ├── crypto.py                 # Fernet encryption for `is_secret` rows
│   ├── config.py                 # typed, scoped, cached accessor and every read path
│   ├── media.py                  # upload validation and storage policy
│   ├── audit.py                  # append-only audit sink
│   ├── beat.py                   # loads the beat schedule from ScheduleConfig rows
│   ├── middleware.py             # request-id correlation, bound to the audit context
│   ├── signals.py                # login and logout audit receivers
│   ├── admin.py                  # the Setting, FeatureFlag, workflow, RBAC, and audit admins
│   ├── urls.py
│   ├── migrations/               # 0001 through 0014 (models and seeds)
│   └── tests/                    # gate tests
├── theme/                        # the design system (see theme/README.md)
│   ├── apps.py
│   ├── assets.lock.json          # pinned third-party asset provenance
│   ├── static/theme/
│   │   ├── css/                  # bootstrap, fonts, tokens, base, components, utilities
│   │   ├── js/                   # main, nav, toast, confirm, editor, tracker
│   │   ├── icons/lucide-sprite.svg
│   │   ├── fonts/inter/          # self-hosted Inter woff2
│   │   └── vendor/bootstrap/     # Bootstrap 5.3.8 served locally
│   ├── templates/theme/
│   │   ├── base.html             # the one layout every page extends
│   │   ├── styleguide.html       # the living design-system fixture
│   │   ├── components/           # {% include %} components
│   │   └── ...
│   ├── templatetags/maarifa.py
│   └── tests/                    # app, asset, component, contrast, and browser gates
├── reference/
│   └── screenshots/              # visual baseline + capture-manifest.json
├── evals/                        # eval lane (corpus golden sets); `pytest -m eval`
│   ├── analytics/                # aggregate rebuild-and-diff corpus
│   ├── markdown/                 # Markdown golden set: corpus/*.md -> golden/*.html
│   ├── editor/                   # editor preview parity
│   └── attachments/              # attachment policy
└── tests/                        # project-level configuration tests
    ├── test_production_settings.py
    ├── test_database_config.py
    ├── test_cache_config.py
    ├── test_cache_health.py
    ├── test_celery.py
    ├── test_storage_config.py
    ├── test_vercel_deploy.py
    ├── test_coverage_badge.py
    ├── test_ci_pipeline.py
    └── test_readme.py
```

The tree above is a guide, not an exhaustive listing: `__init__.py` and other
boilerplate are omitted, and a few blocks end in `...` to keep it readable. Every
path it does name is real.

Templates live inside the app that owns them, not in a top-level `templates/`
directory. Shared frontend assets live in `theme/`, not in a project-level
`static/`.

---

## Testing

The suite runs against PostgreSQL (pytest-django builds and drops a throwaway
`test_maarifa` database) and exercises the Redis cache, so start the services and
make sure the `.env` from Quick Start step 5 exists. Without `DJANGO_SECRET_KEY`
(and `SETTINGS_ENCRYPTION_KEY` once a secret setting row exists) the run stops at
settings import.

```bash
docker compose up -d
```

With the virtual environment active, run the default lane:

```bash
pytest
```

Or without activating it:

```bash
.venv/bin/python -m pytest
```

The suite collects over 1,000 tests across the lanes below. The exact count is
printed at the top of every CI run, so this line never goes stale.

### Lanes

| Lane | Command | What it runs |
| --- | --- | --- |
| Gate (default) | `pytest` | Everything: models, views, ownership isolation, CSRF and XSS handling, accessibility attributes, the config engine, deployment settings, and the project-level CI checks. |
| Eval | `pytest -m eval` | The quality and corpus lane: the Markdown golden set, editor preview parity, and the attachment policy. |
| Browser | `pytest -m browser` | Playwright drives Chromium and runs axe over the fixture page, the styleguide, and the app shell, plus the skip-link tab order, toast dismissal, and confirm-dialog focus. Skips when Chromium is absent. |

Run one area while you work:

```bash
pytest learning_logs      # topics, entries, and attachments
pytest core/tests          # the configuration engine
pytest tests               # project-level settings, cache, storage, CI, docs
pytest theme/tests         # the design system gates
```

The browser lane needs Chromium installed once per machine:

```bash
python -m playwright install --with-deps chromium
```

### Coverage

Coverage is scoped to product code by [.coveragerc](.coveragerc); CI fails below
a 95 percent floor:

```bash
pytest --cov --cov-report=term-missing
```

The README badge is not hand-typed. It is a shields.io endpoint document
([.github/badges/coverage.json](.github/badges/coverage.json)) regenerated from a
real run:

```bash
python bin/update_coverage_badge.py          # run the lane and rewrite the badge
python bin/update_coverage_badge.py --check  # fail if the badge is stale
```

Run it whenever the tests change and commit the result with them.

### Frontend gates

The design system has its own deterministic gates, all run by the pytest lane:

```bash
python bin/check_theme_budgets.py    # authored CSS <= 90 KiB, authored JS <= 58 KiB
python bin/check_theme_contrast.py   # every WCAG contrast pair, light and dark
```

### Django checks

```bash
python manage.py check
# Production checks (requires a non-debug configuration):
DJANGO_DEBUG=False DJANGO_ALLOWED_HOSTS=example.com python manage.py check --deploy
```

CI runs lint, template lint, migration checks, and tests on every push and pull
request, plus browser accessibility, responsive, and visual lanes, in
[.github/workflows/ci.yml](.github/workflows/ci.yml). The workflow uses Node 24
releases of `actions/checkout` and `actions/setup-python`; the latest run passed
all blocking jobs.
The template lint covers all four production Django template trees: accounts,
core, learning logs, and theme. Coverage reports print two decimal places so a
94.87% result is visibly below the 95% gate.

---

## Deployment on Scalingo

The repository already contains the files Scalingo needs:

- [Procfile](Procfile) starts gunicorn and runs the post-deploy hook.
- [bin/post_deploy.sh](bin/post_deploy.sh) applies migrations after each deploy.
- [Aptfile](Aptfile) installs the Pango runtime required by WeasyPrint in the
  shared slug used by web, worker, and beat processes.
- [.python-version](.python-version) pins the Python build.
- [ll_project/settings.py](ll_project/settings.py) reads PostgreSQL and Redis from
  `DATABASE_URL` and `REDIS_URL` in every environment and switches to WhiteNoise
  when `STACK` contains `scalingo`.

Steps:

1. Create a Scalingo account and install the
   [Scalingo CLI](https://doc.scalingo.com/tools/cli/start), then
   [add your SSH key](https://doc.scalingo.com/platform/getting-started/first-steps#ssh-key-setup).

2. Create the application and add a PostgreSQL addon and a Redis addon:

   ```bash
   scalingo create maarifa
   ```

   Add both from the dashboard's **Addons** tab, or with
   `scalingo --app maarifa addons-add postgresql <plan>` and
   `scalingo --app maarifa addons-add redis <plan>`.

3. Set the production environment variables:

   ```bash
   scalingo --app maarifa env-set \
     DJANGO_SECRET_KEY=<a freshly generated key> \
     SETTINGS_ENCRYPTION_KEY=<a freshly generated Fernet key> \
     DJANGO_DEBUG=False \
     DJANGO_ALLOWED_HOSTS=maarifa.osc-fr1.scalingo.io
   ```

   Scalingo injects `DATABASE_URL` and `REDIS_URL` automatically once the addons
   exist. If you omit `DJANGO_ALLOWED_HOSTS`, the app falls back to accepting any
   host.

4. Configure the GitHub production environment for the gated release workflow.
   In repository **Settings → Environments**, create `production`, restrict it
   to `main`, and require a reviewer before deployment. Add these environment
   values:

   - Secret `SCALINGO_API_TOKEN`, generated in Scalingo's API token settings.
   - Variable `SCALINGO_APP_NAME`, set to `maarifa`.
   - Variable `SCALINGO_API_URL`, set to the API host for the app's region, such
     as `api.osc-fr1.scalingo.com`.

   Then open **Actions → CI → Run workflow** on `main`, select
   `deploy_production`, and start the run. Tests, browser checks, and the
   database/media backup restore check must pass before the protected deploy job
   becomes available for approval. It deploys the exact tested commit and waits
   for Scalingo to report success. The workflow does not deploy on ordinary
   pushes or pull requests. See [GitHub's environment protection guide](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments)
   and [Scalingo's API token instructions](https://doc.scalingo.com/tools/cli/introduction).

   The CLI can still be used to verify the app's git remote for recovery. Get
   the exact URL (it depends on your app's region) with:

   ```bash
   scalingo --app maarifa git-show
   ```

   Directly pushing to the Scalingo remote bypasses the CI gates and GitHub
   environment approval. Reserve that path for break-glass recovery after
   verifying the exact commit to deploy:

   ```bash
   git remote add scalingo <the URL printed above>
   git push scalingo main
   ```

5. The `postdeploy` hook runs [bin/post_deploy.sh](bin/post_deploy.sh), which
   applies migrations. Create an admin account on the deployed app:

   ```bash
   scalingo --app maarifa run python manage.py createsuperuser
   ```

   Before enabling `exports` or `imports`, confirm migrations are applied and
   deploy the Pango packages from [Aptfile](Aptfile). Then restart all processes
   so web, worker, and beat load the current schema and task code:

   ```bash
   scalingo --app maarifa run python manage.py migrate --noinput
   scalingo --app maarifa run python manage.py migrate --check
   scalingo --app maarifa restart
   ```

   The restart applies to the web process, Celery worker, and Celery beat. Pango
   must be available on both web and worker hosts for PDF generation.

6. Confirm the deployed app can register a user, log in, create a topic, add an
   entry, and edit it, and that a second account cannot see the first account's
   data.

---

## Deployment on Vercel

Vercel is retained for demos and previews only; Scalingo is the production target
(ADR-05). The Vercel configuration serves the Django request/response app but
does not start a Celery worker or beat process. Any deployment that needs
scheduled or queued background work must use a worker-capable host.

Vercel runs the whole Django app as one serverless function. No `build_files.sh`
is needed: Vercel finds `manage.py`, resolves the WSGI entrypoint from
`WSGI_APPLICATION`, installs [requirements.txt](requirements.txt), and runs
[bin/vercel_build.sh](bin/vercel_build.sh). That script runs migrations only for
Production deployments; Preview and Development only run `collectstatic`, so a
preview cannot migrate the production database. Vercel serves the collected
files from its CDN. `{% static %}` keeps working in production. A custom
`buildCommand` replaces Vercel's automatic build, so this command is declared
there on purpose.

The repository already contains what Vercel needs:

- [vercel.json](vercel.json) pins the function (`ll_project/wsgi.py`) and its
  `maxDuration`.
- [.python-version](.python-version) pins Python 3.14.
- [ll_project/settings.py](ll_project/settings.py), when `VERCEL` is set, turns
  off debug, adds the deployment hostnames to `ALLOWED_HOSTS` and
  `CSRF_TRUSTED_ORIGINS`, and requires TLS to the database. Static files are left
  to the Vercel CDN, so WhiteNoise is not added (unlike the Scalingo branch).

Prerequisites: a Vercel account, the [Vercel CLI](https://vercel.com/docs/cli)
(`npm i -g vercel`), and a Neon Postgres database plus an Upstash Redis database,
both added from the Vercel dashboard's **Storage** tab. Adding those integrations
sets `DATABASE_URL` and `REDIS_URL` on the project automatically.

1. Install the CLI and log in:

   ```bash
   npm i -g vercel
   vercel login
   ```

2. From the repository root, link the directory to a Vercel project:

   ```bash
   vercel link
   ```

3. In the Vercel dashboard, create a Neon Postgres database and an Upstash Redis
   database and connect both to the project (**Storage**, **Create Database**,
   **Connect Project**). Neon enables `pgvector` with
   `CREATE EXTENSION IF NOT EXISTS vector;`; run that once against the Neon
   database (see the note on `migrate` below for how to reach it).

4. Set the production environment variables (Project, **Settings**,
   **Environment Variables**), and set `DJANGO_SECRET_KEY` for Preview too so
   pull-request deployments can import Django settings. Use a separate generated
   key for Preview. With the CLI:

   ```bash
   vercel env add DJANGO_SECRET_KEY production
   vercel env add DJANGO_SECRET_KEY preview
   vercel env add SETTINGS_ENCRYPTION_KEY production
   vercel env add DJANGO_DEBUG production            # value: False
   ```

   `DATABASE_URL` and `REDIS_URL` come from the Neon and Upstash integrations, so
   do not set them by hand. Generate the two keys with:

   ```bash
   python -c "from django.core.management.utils import get_random_secret_key as k; print(k())"
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```

   The deployment hostnames are added to `ALLOWED_HOSTS` and
   `CSRF_TRUSTED_ORIGINS` automatically from `VERCEL_URL` and
   `VERCEL_PROJECT_PRODUCTION_URL`. Set `DJANGO_CSRF_TRUSTED_ORIGINS` only if you
   attach a custom domain.

5. Migrations run automatically during the Vercel build: `vercel.json`'s
   `buildCommand` runs `python manage.py migrate --noinput` (plus
   `collectstatic`), so the Neon schema cannot drift behind the deployed code. A
   build that cannot reach the database fails the deploy rather than shipping
   broken code.

   For a pre-deploy verification gate (or to apply a migration that must not run
   through Neon's pooled connection), pull the environment locally and use the
   direct, non-pooled URL (`DATABASE_URL_UNPOOLED`) for schema changes:

   ```bash
   vercel env pull .env.local
   set -a && . ./.env.local && set +a
   python manage.py makemigrations --check --dry-run   # nothing should be pending
   : "${DATABASE_URL_UNPOOLED:?DATABASE_URL_UNPOOLED is required for schema changes}"
   export DATABASE_URL="$DATABASE_URL_UNPOOLED"
   python manage.py migrate --noinput
   python manage.py migrate --check                   # fail if any migration remains unapplied
   python manage.py showmigrations learning_logs core  # confirm expected migrations are [X]
   ```

   Stop if any command fails; do not deploy until all migrations are applied.
   `.env.local` is git-ignored; never commit it.

6. Deploy to production:

   ```bash
   vercel --prod
   ```

7. Smoke-test the deployment: open the printed URL, register a user, log in,
   create a topic, add an entry, and edit it. Then create an admin account
   against Neon:

   ```bash
   set -a && . ./.env.local && set +a
   python manage.py createsuperuser
   ```

Background-work limitation: this demo does not run the Celery worker or beat.
Scheduled notifications, reports, and other queued tasks therefore do not run
on Vercel. Use the Scalingo deployment for those workflows.

---

## Troubleshooting

### `ImproperlyConfigured: DJANGO_SECRET_KEY is not set`

Create `.env` from the template and set the key (see Quick Start, step 5):

```bash
cp .env.example .env
```

### `SETTINGS_ENCRYPTION_KEY is not set` (on a secret setting)

A `Setting` row marked `is_secret` was read or written without a Fernet key.
Generate one and add it to `.env` (or the host's environment):

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

`SETTINGS_ENCRYPTION_KEY=<the printed value>`

### `connection to server at "127.0.0.1", port 5433 failed`

The database is not running. Start it and retry:

```bash
docker compose up -d db
docker compose ps
```

If port 5433 is taken by something else, publish on another host port and set
`DATABASE_URL` (and `POSTGRES_PORT` for the container) to match.

### `ConnectionError: Error ... connecting to 127.0.0.1:6379`

Redis is not running. Start it and retry:

```bash
docker compose up -d redis
docker compose ps
```

If port 6379 is taken by something else, publish on another host port and set
`REDIS_URL` (and `REDIS_PORT` for the container) to match.

### `djlint` or `playwright` or `pytest-cov` not found

Those live in the dev requirements:

```bash
pip install -r requirements-dev.txt
```

### `ModuleNotFoundError: No module named 'X'`

Install the pinned dependencies:

```bash
pip install -r requirements.txt
```

### Browser lane skips instead of running

Chromium is not installed. Add it once per machine:

```bash
python -m playwright install --with-deps chromium
```

The lane skips rather than fails where Chromium is absent, so the default lane
stays green without it.

### Port already in use

```bash
python manage.py runserver 8001
```

### `python` not found

Use `python3` instead of `python`.

---

## FAQ

**What does "Maarifa" mean?**
It is Swahili for *knowledge*, which is what the platform is for.

**Why PostgreSQL and Redis instead of SQLite?**
The configuration engine depends on real database semantics (typed rows, scoped
overrides, transactional writes), and the cache and Celery broker are Redis. The
project deliberately has no SQLite path so local, CI, and production behave the
same way.

**Can I run it without Docker?**
Yes. Point `DATABASE_URL` at any PostgreSQL 17 server with `pgvector` and
`REDIS_URL` at any Redis 7 server. Docker Compose is just the convenient local
default.

**How do I change behavior without a deploy?**
Add or edit a `Setting` row in the admin; it is resolved with precedence
`user > space > global` and cached. Toggle a `FeatureFlag` to turn a gated
feature on or off. See [Usage](#usage).

**Why is Bootstrap vendored instead of loaded from a CDN?**
One fewer render-blocking third-party request, and it lets Bootstrap sit in the
lowest CSS cascade layer so the design system's element rules win. The pinned
copy is recorded in [theme/assets.lock.json](theme/assets.lock.json).

**Why is there no JavaScript framework or bundler?**
The app is server-rendered. The only JavaScript is small islands that enhance one
region of one page, so there is no module graph to bundle and no Node build step.
See [theme/README.md](theme/README.md).

**Where does a new file go?**
Product code goes in the owning app; shared frontend assets, components, and JS
islands go in `theme/`. The routing table for that decision is in
[theme/README.md](theme/README.md).

**Is there a REST API?**
Yes. With the `rest_api` feature flag enabled, version 1 is served at `/api/v1/`,
the OpenAPI schema at `/api/schema/`, and interactive docs at `/api/docs/`.
Create tokens and manage expiry, scope, revocation, and last use under Settings →
API tokens. Tokens are shown only once and stored as hashes. The API supports
owner-scoped topics, entries, tags, collections, bookmarks, search, decks, cards,
and due reviews. Entry writes use `If-Match`; create retries can include an
`Idempotency-Key`. Per-user API limits and login lockouts are controlled by the
`api.rate_limit_per_min`, `auth.login_attempts_per_min`, and
`auth.lockout_minutes` settings. See [plan.md](plan.md) for the G5.1 acceptance
checks and the remaining platform roadmap.

**How is data privacy enforced?**
Every topic belongs to one user, and every view scopes its query to
`request.user`, so one account can never read or modify another's data. The
ownership-isolation tests cover this.

**How is this README kept current?**
The pull request checklist in
[.github/PULL_REQUEST_TEMPLATE.md](.github/PULL_REQUEST_TEMPLATE.md) requires a
README update for any significant change, the coverage badge is regenerated from
a real run, and the project-level tests fail if a README link points at a file
that no longer exists. See [Contributing](#contributing).

---

## Roadmap

The dependency-ordered roadmap is [plan.md](plan.md). It schedules stabilization
and preparation (G0), knowledge core (G1), insights and goals (G2), learning paths
and retention (G3), the AI layer (G4), platform work (G5), and community (G6).
Tags and the REST API are already included in that plan.

---

## Contributing

Contributions are welcome. The [pull request template](.github/PULL_REQUEST_TEMPLATE.md)
is the checklist a change has to satisfy.

1. Fork the repository.
2. Create a feature branch:

   ```bash
   git switch -c feature/your-change
   ```

3. Make your change and add tests. A bug fix ships the regression test that
   would have caught it.
4. Run the local gates:

   ```bash
   ruff check .
   djlint accounts/templates core/templates learning_logs/templates theme/templates --lint  # if a template changed
   python manage.py makemigrations --check --dry-run   # if a model changed
   pytest                                   # includes the docs gate in tests/test_readme.py
   ```

5. If the test suite changed, regenerate the coverage badge and commit it:

   ```bash
   python bin/update_coverage_badge.py
   ```

6. Commit and open a pull request.

Keep a pull request green: CI must pass the Python lint, the template lint, the
migration check, the test suite with its coverage floor, and the browser
accessibility lane before it can merge.

### Keeping this README current

This README is the single source of truth, so it is part of the change, not an
afterthought. Update it when a change touches a user-visible feature, the quick
start, a dependency, an environment variable, the architecture, deployment, or
the way the project is tested. The pull request template lists the triggers and
asks for an explicit "README not affected because ..." when none apply.

Two parts are automated so they cannot rot silently:

- The **badges** come from live sources: CI status and maintenance from GitHub,
  and coverage from [.github/badges/coverage.json](.github/badges/coverage.json),
  regenerated by `bin/update_coverage_badge.py`.
- The **docs gate** in `tests/test_readme.py` fails the suite when the README
  links to a file that no longer exists, when the table of contents drifts from
  the headings, when an internal anchor points at no heading, when a required
  section or badge disappears, when the environment-variable table stops matching
  [.env.example](.env.example), or when the version badge falls out of step with
  the release line in [Project Status](#project-status).

---

## License

This project is open-source and available under the MIT License. See
[LICENSE](LICENSE).

---

## Author

**Brian Bett**

Software Engineer | Python | Django | AI Enthusiast
