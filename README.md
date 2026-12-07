<p align="center">
  <img src="learning_logs/static/learning_logs/maarifa-mark.svg" width="96"
       alt="Maarifa open-book and checkmark logo">
</p>
<h1 align="center">Maarifa</h1>
<p align="center"><strong>Learn. Reflect. Understand. Grow.</strong></p>

<p align="center">
  <a href="https://github.com/BrianBett125/Maarifa/actions/workflows/ci.yml">
    <img src="https://github.com/BrianBett125/Maarifa/actions/workflows/ci.yml/badge.svg"
         alt="CI status">
  </a>
  <img src="https://img.shields.io/badge/python-3.14-blue" alt="Python 3.14">
  <img src="https://img.shields.io/badge/django-5.2%20LTS-092E20" alt="Django 5.2 LTS">
  <img src="https://img.shields.io/badge/tests-880%20passing-brightgreen" alt="880 tests passing">
  <img src="https://img.shields.io/badge/license-MIT-green" alt="MIT License">
</p>

<p align="center">
  <a href="#-getting-started">Getting started</a> &middot;
  <a href="#-deployment-vercel">Deploy</a> &middot;
  <a href="#-project-status">Status</a> &middot;
  <a href="#-architecture">Architecture</a> &middot;
  <a href="new_plan.md">Roadmap plan</a> &middot;
  <a href="reference-inventory.md">Design record</a>
</p>

---

## 💡 Why Maarifa

Maarifa (Swahili for *knowledge*) is a Django learning platform for organizing
topics and recording what you learn under each one, with the goal of measuring
understanding, finding gaps, and building real expertise.

The project is being built as a **configuration-first** platform: system
settings, feature flags, roles, and entity workflows are stored as database
rows, not hardcoded. An operator changes behavior in the admin, not in a
release. That foundation (the `Setting` store and its typed, scoped accessor)
is live. Everything after it is config, not a rewrite.

Data is private by construction: every topic belongs to one user, and ownership
is enforced server-side on every view, so one user can never read or modify
another's data.

---

## 📸 Interface

These captures are the visual baseline committed under
[`reference/screenshots/`](reference/screenshots/). The interface is verified
against them on every phase that touches the UI.

<table>
  <tr>
    <td width="50%" align="center">
      <img src="reference/screenshots/topics.png" alt="Topic list">
      <br><sub>Your topics</sub>
    </td>
    <td width="50%" align="center">
      <img src="reference/screenshots/topic_detail.png" alt="Topic detail with entries">
      <br><sub>Entries under a topic</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="reference/screenshots/new_entry.png" alt="Creating a new entry">
      <br><sub>Logging a new entry</sub>
    </td>
    <td width="50%" align="center">
      <img src="reference/screenshots/edit_entry.png" alt="Editing an entry">
      <br><sub>Editing an entry</sub>
    </td>
  </tr>
</table>

---

## 🧠 Core Features

* 🔐 User authentication (register, login, logout)
* 📂 Topic management: create, view, rename, and delete
* 📝 Entry management per topic: create, view, edit, and delete
* ✍️ Markdown entry editor with a live, server-rendered preview (identical to the
  stored render) and Pygments-highlighted code blocks, gated behind a feature flag
* ⚙️ Database-driven configuration: typed settings resolved with precedence
  `user > space > global`, cached in Redis, editable in the admin with no deploy
* 🔀 Database-driven workflows: each entity's lifecycle (states and transitions)
  stored as rows a customer redefines in the admin, with guards naming roles and
  permissions rather than code
* 🎨 Bootstrap 5 interface shared across every page
* 🩺 Health probes for the runtime dependencies (Postgres, Redis, cache)
* ⚡ Background processing on Celery (worker + beat), ready for scheduled work

---

## 🏗️ Tech Stack

| Layer           | Technology                                                            |
| --------------- | --------------------------------------------------------------------- |
| Language        | Python 3.14                                                           |
| Backend         | Django 5.2 (LTS)                                                      |
| Frontend        | Bootstrap 5 via `django-bootstrap5`                                   |
| Database        | PostgreSQL 17 with `pgvector` (Docker locally, Neon on Vercel, Scalingo addon otherwise) |
| Cache / queue   | Redis 7 (Docker locally, Upstash on Vercel, Scalingo addon otherwise) |
| Background work | Celery worker + Celery beat                                           |
| Uploads         | Local filesystem, or any S3-compatible bucket (`django-storages`)     |
| Testing         | `pytest` + `pytest-django` on PostgreSQL                              |
| Linting         | `ruff`                                                                |
| CI              | GitHub Actions (lint, migration check, tests)                         |
| Deployment      | Vercel (serverless) or Scalingo (gunicorn, WhiteNoise, `dj-database-url`) |

Exact versions are pinned in [requirements.txt](requirements.txt).

---

## 📊 Project Status

Maarifa is built phase by phase from [new_plan.md](new_plan.md). This table is
the living record of where the build stands; it is updated with every phase
that lands.

**Current release:** V1.1 — Knowledge core (Phases 1–24)
**Completed:** Phase 16 (Attachments) &nbsp;·&nbsp; **Next:** Phase 17 (Attachment post-processing) &nbsp;·&nbsp; **Tests:** 880 passing

| Phase | Deliverable | Status |
| ----- | ----------- | ------ |
| 1 | PostgreSQL foundation and env split | ✅ Done |
| 2 | Redis wiring and cache health | ✅ Done |
| 3 | Celery app, worker, and beat | ✅ Done |
| 4 | Object storage and media settings | ✅ Done |
| 5 | CI/CD pipeline | ✅ Done |
| 6 | `core` app scaffold | ✅ Done |
| 7a | `Setting` model, migration, admin, seeds | ✅ Done |
| 7b | Typed, scoped, cached accessor + secret encryption | ✅ Done |
| 8 | `FeatureFlag` and `feature_enabled()` | ✅ Done |
| 9a | Workflow models, admin, and seeds | ✅ Done |
| 9b | Workflow engine (`workflow_for`), guards, entity FKs | ✅ Done |
| 10 | RBAC models and `has()` | ✅ Done |
| 11 | `NotificationTemplate` and `ScheduleConfig` | ✅ Done |
| 12 | `AuditRecord`, append-only + wiring | ✅ Done |
| 13 | Markdown render + sanitize pipeline (`render_markdown()`) | ✅ Done |
| 14 | Entry schema migration (`text` → `body_markdown`, derived `body_html`) | ✅ Done |
| 15 | Markdown entry editor UI + preview | ✅ Done |
| 16 | Attachments (upload, validation, owner-scoped storage) | ✅ Done |
| 17–24 | Thumbnails/scan, versions, search, links, collections, RBAC sweep | ⬜ Planned |

The full, dated audit of every phase (what changed, what was tested, what was
deferred) lives in [reference-inventory.md](reference-inventory.md).

---

## 🧩 Architecture

Maarifa follows a **services-first** layout: one concern per directory, typed
contracts at the boundaries, and an independent test suite per unit. Configuration
is the spine: every one of these apps reads the same configuration engine
instead of local literals.

* [`core/`](core/README.md) — the database-driven configuration engine
  (`Setting`, typed/scoped/cached accessor, secret encryption; feature flags and
  the workflow models and admin are live; RBAC lands here later).
* [`learning_logs/`](learning_logs) — topics and entries, owner-scoped. An entry
  body is authored as Markdown and stored with its sanitized render (`body_html`).
* [`accounts/`](accounts) — registration and authentication.
* [`ll_project/`](ll_project) — project settings, root URLconf, Celery app,
  and health probes.

The runtime read path is one function, so every caller sees the same
precedence, caching, and validation:

```python
from core.config import settings

page_size = settings.get('search.page_size', default=20)
theme = settings.get('ui.theme', scope=request.user)   # user > space > global
```

Decision records live with the code: the phased plan is
[new_plan.md](new_plan.md), the phase-by-phase audit is
[reference-inventory.md](reference-inventory.md), and the engine's own guide is
[core/README.md](core/README.md).

---

## 📁 Project Structure

```
Maarifa/ (repository checkout directory)
├── manage.py
├── requirements.txt
├── pytest.ini                 # pytest configuration
├── conftest.py                # test bootstrap (documents the test environment)
├── docker-compose.yml         # local PostgreSQL 17 + pgvector, and Redis
├── Procfile                   # Scalingo process definitions (web, worker, beat, postdeploy)
├── vercel.json                # Vercel function config (WSGI entrypoint, maxDuration)
├── .python-version            # Python version the platforms build with
├── .env.example               # template for local configuration
├── new_plan.md                # the phased evolution plan (the roadmap of record)
├── reference-inventory.md     # dated audit of every phase executed
├── bin/
│   └── post_deploy.sh         # runs `migrate` after each deploy
├── docker/
│   └── postgres/
│       └── init.sql           # enables the pgvector extension on first start
├── .github/workflows/ci.yml   # lint, migration check, and tests on every push
├── ll_project/                # project settings, URLconf, Celery, health probes
│   ├── celery.py              # Celery app; beat schedule loaded from ScheduleConfig rows
│   ├── settings.py
│   ├── health.py              # liveness probes for runtime dependencies
│   ├── tasks.py
│   ├── urls.py
│   ├── wsgi.py
│   └── asgi.py
├── learning_logs/             # topics and entries (entry bodies: Markdown -> sanitized body_html)
│   ├── migrations/
│   ├── templates/learning_logs/
│   ├── tests/
│   ├── admin.py
│   ├── forms.py
│   ├── models.py
│   ├── urls.py
│   └── views.py
├── accounts/                  # registration and authentication
│   ├── migrations/
│   ├── templates/registration/
│   ├── tests/
│   ├── urls.py
│   └── views.py
├── core/                      # database-driven configuration engine
│   ├── README.md              # the engine's own guide
│   ├── apps.py
│   ├── models.py              # config, workflow, RBAC, notification, schedule, audit models
│   ├── values.py              # value typing, coercion, key and cache-key rules
│   ├── flags.py               # feature-flag validation, bucketing, evaluation
│   ├── workflows.py           # workflow entity choices and guard validation
│   ├── rbac.py                # authorization choices and pure scope logic
│   ├── notifications.py       # template grammar, validation, and rendering
│   ├── schedules.py           # crontab fields, validation, expression formatting
│   ├── rendering.py           # Markdown -> sanitized HTML pipeline (Phase 13)
│   ├── crypto.py              # Fernet encryption for `is_secret` rows
│   ├── config.py              # typed, scoped, cached accessor + every read path
│   ├── audit.py               # append-only audit sink (wired in Phase 12)
│   ├── middleware.py          # request-id correlation, bound to the audit context
│   ├── signals.py             # login/logout audit receivers
│   ├── admin.py               # the Setting, FeatureFlag, workflow, RBAC, and audit admins
│   ├── urls.py
│   ├── migrations/            # 0001 anchor through 0013 (models and seeds)
│   └── tests/                 # gate tests
├── reference/
│   └── screenshots/           # visual baseline + capture-manifest.json
├── evals/                     # eval lane (corpus golden sets); `pytest -m eval`
│   └── markdown/              # Markdown golden set: corpus/*.md -> golden/*.html
└── tests/                     # project-level configuration tests
    ├── test_production_settings.py
    ├── test_database_config.py
    ├── test_cache_config.py
    ├── test_cache_health.py
    ├── test_celery.py
    ├── test_storage_config.py
    └── test_ci_pipeline.py
```

Templates live inside the app that owns them, not in a top-level `templates/`
directory.

---

## ⚙️ Getting Started

### 1. Clone the repository

```
git clone https://github.com/BrianBett125/Maarifa.git
cd Maarifa
```

### 2. Create and activate a virtual environment

```
python3 -m venv .venv
source .venv/bin/activate
```

Windows:

```
.venv\Scripts\activate
```

### 3. Install dependencies

```
pip install --upgrade pip
pip install -r requirements.txt
```

### 4. Start PostgreSQL and Redis

The app runs on PostgreSQL and Redis in every environment (there is no SQLite
path, and the cache is Redis). Start both local services, a PostgreSQL 17 image
with `pgvector` and Redis 7, with Docker:

```
docker compose up -d
```

PostgreSQL is published on host port **5433** (chosen so a system PostgreSQL on
5432 does not collide) and Redis on **6379**. The connection strings default to
those services; set `DATABASE_URL` or `REDIS_URL` to point elsewhere. Check both
are up with:

```
docker compose ps
```

### 5. Create your `.env` file

The settings module reads `DJANGO_SECRET_KEY` from the environment and refuses
to start without it. Copy the template and generate fresh keys:

```
cp .env.example .env
python -c "from django.core.management.utils import get_random_secret_key as k; print(k())"
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Paste the first value into `.env` as `DJANGO_SECRET_KEY` and the second as
`SETTINGS_ENCRYPTION_KEY`. The Fernet key encrypts tenant-level operational
secrets stored as `is_secret` settings; it may be left blank until such a row
exists, and the first read or write of one then fails loudly instead of falling
back to plaintext. The template already sets `DATABASE_URL` and `REDIS_URL` to
the Docker services above. The real `.env` is git-ignored and must never be
committed.

### 6. Apply migrations

```
python manage.py migrate
```

### 7. Create a superuser (optional, for the admin site)

Configuration is edited in the admin, so this is worth doing:

```
python manage.py createsuperuser
```

### 8. Run the development server

```
python manage.py runserver
```

Then open:

* App: http://127.0.0.1:8000/
* Admin: http://127.0.0.1:8000/admin/

---

## 🔑 Environment Variables

Set these in `.env` for local development, or in the host's environment for
deployment. See [.env.example](.env.example).

| Variable               | Required        | Default | Purpose                                                                                                   |
| ---------------------- | --------------- | ------- | --------------------------------------------------------------------------------------------------------- |
| `DJANGO_SECRET_KEY`    | Yes             | —       | Django secret key. The app raises `ImproperlyConfigured` if it is missing.                                 |
| `SETTINGS_ENCRYPTION_KEY` | For secret settings | —   | Fernet key that encrypts `is_secret` setting rows. Infrastructure, so it is an env var, never a setting. Required only once a secret row exists; a read or write of one without it fails loudly. |
| `DJANGO_DEBUG`         | No              | `True`  | Set to `False` in production. Turns on HTTPS redirect, HSTS and secure cookies.                           |
| `DJANGO_ALLOWED_HOSTS` | When `DEBUG=False` | empty   | Comma-separated hostnames the app will serve.                                                              |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | For a custom domain | empty | Comma-separated https origins (scheme included) allowed to send POST requests. The Vercel and Scalingo hostnames are added automatically; set this only for a custom domain you point at the app. |
| `DATABASE_URL`         | No              | the Docker service (`postgres://maarifa:maarifa@127.0.0.1:5433/maarifa`) | PostgreSQL connection string, read in every environment. Vercel's Neon and Scalingo's PostgreSQL addon inject it automatically. |
| `REDIS_URL`            | No              | the Docker service (`redis://127.0.0.1:6379/0`) | Redis connection string for the cache, read in every environment. Vercel's Upstash and Scalingo's Redis addon inject it automatically. |
| `CELERY_BROKER_URL`    | No              | `REDIS_URL` | Optional dedicated Redis URL for Celery workers and beat. |
| `S3_BUCKET_NAME` | No | — | Enables S3-compatible upload storage; requires the access key and secret below. |
| `S3_ACCESS_KEY_ID` / `S3_SECRET_ACCESS_KEY` | With S3 bucket | — | Credentials for the media bucket. |
| `S3_ENDPOINT_URL` | No | provider default | Endpoint for an S3-compatible provider. |
| `S3_REGION_NAME` / `S3_CUSTOM_DOMAIN` | No | provider default | Optional bucket region and public media domain. |
| `VERCEL` | Vercel only | — | Set to `1` by the Vercel runtime. Its presence turns off debug, allows and trusts the deployment hostnames, and requires TLS (`sslmode=require`) to the Neon database. |
| `STACK`                | Scalingo only   | —       | Set by Scalingo's buildpack. Its presence activates the Scalingo static-file configuration and requires TLS (`sslmode=require`) to the database. |

---

## 🗄️ Database, Background Jobs & Storage

The database is PostgreSQL everywhere (Docker locally; Neon on Vercel and the
Scalingo addon in production); the connection string comes from `DATABASE_URL`.
Start the local services before running any management command:

```
docker compose up -d
```

Migrations are committed to the repository. Apply them with:

```
python manage.py migrate
```

Only generate new migrations when you change a model:

```
python manage.py makemigrations
python manage.py migrate
```

Never run `makemigrations` on a server; commit the generated files instead. On
Scalingo, `bin/post_deploy.sh` runs `migrate` automatically after each deploy.
On Vercel, `vercel.json`'s `buildCommand` runs `migrate` (and `collectstatic`) on
every deploy, so the Neon schema stays in step with the code (see
[Deployment (Vercel)](#-deployment-vercel)).

### Background worker and scheduler

In separate terminals, start the processes that consume queued work and manage
schedules:

```
celery -A ll_project worker --loglevel=INFO
celery -A ll_project beat --loglevel=INFO
```

Beat's schedule is not hardcoded: on startup (`on_after_configure`) it loads its
entries from the enabled database-backed `ScheduleConfig` rows, so changing the
cadence or disabling a job in the admin is picked up on the next beat reload with
no deploy. The static `CELERY_BEAT_SCHEDULE` in settings stays empty and is only
the base the loader overrides.

### Upload storage

Without S3 environment variables, uploaded media is stored locally in `media/`
and served from `/media/`. Set `S3_BUCKET_NAME`, `S3_ACCESS_KEY_ID`, and
`S3_SECRET_ACCESS_KEY` together to use an S3-compatible bucket; optionally set
its endpoint, region, and custom domain. Partial S3 configuration stops startup
instead of silently falling back to local storage.

---

## ✅ Running the Tests

The suite runs against PostgreSQL (pytest-django builds and drops a throwaway
`test_maarifa` database) and exercises the Redis cache, so start the services
first:

```
docker compose up -d
```

With the virtual environment active:

```
pytest
```

Or without activating it:

```
.venv/bin/python -m pytest
```

Run only one area while you work:

```
pytest learning_logs       # topics and entries: CRUD, ownership, CSRF, accessibility
pytest core/tests           # the configuration engine
pytest tests                # project-level settings, cache, storage, CI
```

The suite covers models, views, ownership isolation, CSRF and XSS handling,
accessibility attributes, the typed/scoped/cached settings accessor and secret
encryption, the production/deployment configuration, the PostgreSQL database
configuration, and the Redis cache configuration and health probe. CI runs the
same lint, migration check, and test steps on every push and pull request (see
[.github/workflows/ci.yml](.github/workflows/ci.yml)).

Django's own checks:

```
python manage.py check
# Production checks (requires a non-debug configuration):
DJANGO_DEBUG=False DJANGO_ALLOWED_HOSTS=example.com python manage.py check --deploy
```

---

## 🚀 Deployment (Scalingo)

The repository already contains the files Scalingo needs:

* `Procfile` — starts gunicorn and runs the post-deploy hook.
* `bin/post_deploy.sh` — applies migrations after each deploy.
* `.python-version` — pins the Python build.
* `ll_project/settings.py` — reads PostgreSQL and Redis from `DATABASE_URL` and
  `REDIS_URL` in every environment and switches to WhiteNoise when `STACK`
  contains `scalingo`.

Steps:

1. Create a Scalingo account and install the
   [Scalingo CLI](https://doc.scalingo.com/tools/cli/start), then
   [add your SSH key](https://doc.scalingo.com/platform/getting-started/first-steps#ssh-key-setup).

2. Create the application and add a PostgreSQL addon and a Redis (caching)
   addon:

   ```
   scalingo create maarifa
   ```

   Add both from the dashboard's **Addons** tab, or with
   `scalingo --app maarifa addons-add postgresql <plan>` and
   `scalingo --app maarifa addons-add redis <plan>`.

3. Set the production environment variables:

   ```
   scalingo --app maarifa env-set \
     DJANGO_SECRET_KEY=<a freshly generated key> \
     SETTINGS_ENCRYPTION_KEY=<a freshly generated Fernet key> \
     DJANGO_DEBUG=False \
     DJANGO_ALLOWED_HOSTS=maarifa.osc-fr1.scalingo.io
   ```

   Scalingo injects `DATABASE_URL` and `REDIS_URL` automatically once the addons
   exist. If you omit `DJANGO_ALLOWED_HOSTS`, the app falls back to accepting any
   host.

4. Add the Scalingo git remote and deploy. Get the exact remote URL (it depends
   on your app's region) with:

   ```
   scalingo --app maarifa git-show
   ```

   Then:

   ```
   git remote add scalingo <the URL printed above>
   git push scalingo main
   ```

5. The `postdeploy` hook runs `bin/post_deploy.sh`, which applies migrations.
   Create an admin account on the deployed app:

   ```
   scalingo --app maarifa run python manage.py createsuperuser
   ```

6. Confirm the deployed app can register a user, log in, create a topic, add an
   entry, and edit it, and that a second account cannot see the first account's
   data.

---

## ⚡ Deployment (Vercel)

Vercel runs the whole Django app as one serverless function. No `build_files.sh`
is needed: Vercel finds `manage.py`, resolves the WSGI entrypoint from
`WSGI_APPLICATION`, installs [requirements.txt](requirements.txt), runs
`collectstatic` automatically (because `STATIC_ROOT` is set), and serves the
collected files from its CDN. `{% static %}` keeps working in production.

The repository already contains what Vercel needs:

* `vercel.json` — pins the function (`ll_project/wsgi.py`) and its `maxDuration`.
* `.python-version` — pins Python 3.14.
* `ll_project/settings.py` — when `VERCEL` is set, turns off debug, adds the
  deployment hostnames to `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS`, and
  requires TLS to the database. Static files are left to the Vercel CDN, so
  WhiteNoise is not added (unlike the Scalingo branch).

Prerequisites: a Vercel account, the [Vercel CLI](https://vercel.com/docs/cli)
(`npm i -g vercel`), and a Neon Postgres database plus an Upstash Redis
database, both added from the Vercel dashboard's **Storage** tab. Adding those
integrations sets `DATABASE_URL` and `REDIS_URL` on the project automatically.

1. Install the CLI and log in:

   ```
   npm i -g vercel
   vercel login
   ```

2. From the repository root, link the directory to a Vercel project:

   ```
   vercel link
   ```

3. In the Vercel dashboard, create a Neon Postgres database and an Upstash Redis
   database and connect both to the project (**Storage → Create Database →
   Connect Project**). Neon enables `pgvector` with
   `CREATE EXTENSION IF NOT EXISTS vector;` — run that once against the Neon
   database (see the note on `migrate` below for how to reach it).

4. Set the production environment variables (Project → **Settings →
   Environment Variables**), or with the CLI:

   ```
   vercel env add DJANGO_SECRET_KEY production
   vercel env add SETTINGS_ENCRYPTION_KEY production
   vercel env add DJANGO_DEBUG production            # value: False
   ```

   `DATABASE_URL` and `REDIS_URL` come from the Neon and Upstash integrations,
   so do not set them by hand. Generate the two keys with:

   ```
   python -c "from django.core.management.utils import get_random_secret_key as k; print(k())"
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```

   The deployment hostnames are added to `ALLOWED_HOSTS` and
   `CSRF_TRUSTED_ORIGINS` automatically from `VERCEL_URL` and
   `VERCEL_PROJECT_PRODUCTION_URL`. Set `DJANGO_CSRF_TRUSTED_ORIGINS` only if you
   attach a custom domain.

5. Migrations run automatically during the Vercel build: `vercel.json`'s
   `buildCommand` runs `python manage.py migrate --noinput` (plus `collectstatic`),
   so the Neon schema can never drift behind the deployed code. A build that
   cannot reach the database fails the deploy rather than shipping broken code.

   For a pre-deploy verification gate (or to apply a migration that must not run
   through Neon's pooled connection), pull the environment locally and use the
   direct, non-pooled URL (`DATABASE_URL_UNPOOLED`) for schema changes:

   ```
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

   ```
   vercel --prod
   ```

7. Smoke-test the deployment: open the printed URL, register a user, log in,
   create a topic, add an entry, and edit it. Then create an admin account
   against Neon:

   ```
   set -a && . ./.env.local && set +a
   python manage.py createsuperuser
   ```

Note on background work: Vercel Functions are request-driven, so the Celery
worker and beat from the Scalingo setup are not started here. Beat's schedule is
DB-driven (Phase 11 loads it from `ScheduleConfig` rows) but it still needs a
long-lived beat process, which Vercel Functions are not; when a worker is needed
it runs as a Vercel queue-triggered function or a Daemon container.

---

## ⚠️ Troubleshooting

### `ImproperlyConfigured: DJANGO_SECRET_KEY is not set`

Create `.env` from the template and set the key (see step 5 above).

```
cp .env.example .env
```

### `SETTINGS_ENCRYPTION_KEY is not set` (on a secret setting)

A `Setting` row marked `is_secret` was read or written without a Fernet key.
Generate one and add it to `.env` (or the host's environment):

```
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

`SETTINGS_ENCRYPTION_KEY=<the printed value>`

### `connection to server at "127.0.0.1", port 5433 failed`

The database is not running. Start it and retry:

```
docker compose up -d db
docker compose ps
```

If port 5433 is taken by something else, publish on another host port and set
`DATABASE_URL` (and `POSTGRES_PORT` for the container) to match.

### `ConnectionError: Error ... connecting to 127.0.0.1:6379`

Redis is not running. Start it and retry:

```
docker compose up -d redis
docker compose ps
```

If port 6379 is taken by something else, publish on another host port and set
`REDIS_URL` (and `REDIS_PORT` for the container) to match.

### `ModuleNotFoundError: No module named 'X'`

Install the pinned dependencies:

```
pip install -r requirements.txt
```

### Port already in use

```
python manage.py runserver 8001
```

### `python` not found

Use `python3` instead of `python`.

---

## 🔮 Roadmap

Near-term work is the rest of the V1.1 "Knowledge core" release: attachments,
version history, full-text search, internal links, and collections. Later
releases add analytics and goals (V1.2), an AI layer (V1.3), and learning paths,
retention, community, and platform features (V1.4 / V2.0).

Ideas beyond what the plan already schedules (for example):

* 🏷️ Tagging system
* 🔌 REST API (Django REST Framework)

The authoritative, dependency-ordered list is [new_plan.md](new_plan.md).

---

## 🤝 Contributing

Contributions are welcome.

1. Fork the repository
2. Create a feature branch (`git switch -c feature/your-change`)
3. Make your change and add tests
4. Run `ruff check .`, `python manage.py makemigrations --check --dry-run`, and `pytest`
5. Commit and open a pull request

Keep a pull request green: CI must pass lint, the migration check, and the test
suite before it can merge.

---

## 📄 License

This project is open-source and available under the MIT License. See
[LICENSE](LICENSE).

---

## 👨‍💻 Author

**Brian Bett**

Software Engineer | Python | Django | AI Enthusiast
