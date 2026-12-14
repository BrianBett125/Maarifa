# Maarifa — Frontend Engineering Roadmap

**Status:** planning document. No frontend code is written from this file until it is reviewed and approved.
**Owner:** Brian (Julien). **Author role:** Principal Frontend Architect / Design Systems Architect.
**Applies to:** the existing Django 5.2 server-rendered application on branch `frontend-roadmap` (base `origin/main`).
**Companion documents (read-only, do not modify):** `new_plan.md` (the release plan of record), `README.md` (living status), `reference-inventory.md` (dated phase audit).

> How to read this document. Sections 1–3 are the ground truth and the direction. Sections 4–9 are the standards you build against. Section 10 is the phase-by-phase roadmap you execute. Section 11 is the honest list of what is assumed, what is missing, and what needs a decision. Section 12 is the verification log. Every technical claim about *your* codebase carries a `file:///` link; every claim about an external tool carries a doc link. Claims I could not verify against the repo or the tool's own docs are marked **UNVERIFIED**.

---

## Table of contents

- [1. Repository assessment (verified)](#1-repository-assessment-verified)
- [2. Brief reconciliation, assumptions, and the honest mismatch](#2-brief-reconciliation-assumptions-and-the-honest-mismatch)
- [3. Frontend design direction](#3-frontend-design-direction)
- [4. Technology and engineering architecture](#4-technology-and-engineering-architecture)
- [5. The Maarifa design system](#5-the-maarifa-design-system)
- [6. Screen-by-screen specifications](#6-screen-by-screen-specifications)
- [7. User journeys (the lifecycle made visible)](#7-user-journeys-the-lifecycle-made-visible)
- [8. Security, accessibility, and performance standards](#8-security-accessibility-and-performance-standards)
- [9. Testing strategy](#9-testing-strategy)
- [10. The implementation roadmap](#10-the-implementation-roadmap)
- [11. Assumptions, missing requirements, and open decisions](#11-assumptions-missing-requirements-and-open-decisions)
- [12. Verification log](#12-verification-log)

---

## 1. Repository assessment (verified)

Everything in this section was checked against the working tree, not against `new_plan.md` prose. Where the plan and the code disagree, the code wins and I say so.

### 1.1 What Maarifa is

Maarifa (Swahili: "knowledge") is a Django learning-knowledge platform. The real domain is `User → Topic → Entry`, owner-scoped, with a database-driven configuration engine underneath (`core`).

- Domain models live in [models.py](file:///home/codetitan/projects/Maarifa/learning_logs/models.py): `Topic` (text, `date_added`, `owner` FK, `workflow_state` FK), `Entry` (topic FK, `body_markdown` TextField, derived `body_html`, `date_added`, `updated_at`, `workflow_state` FK), `Attachment` (entry FK, `file` FileField with UUID naming, `original_name`, `content_type`, `size`, SHA-256 `checksum`, `uploaded_at`).
- `Entry.save()` re-renders `body_html` from `body_markdown` through `core.config.render_markdown`, so the display HTML is always the sanitized output of the current renderer.

### 1.2 Backend stack (verified against [requirements.txt](file:///home/codetitan/projects/Maarifa/requirements.txt) and [settings.py](file:///home/codetitan/projects/Maarifa/ll_project/settings.py))

| Concern | Technology | Evidence |
|---|---|---|
| Language / framework | Python 3.14, Django 5.2.19 (LTS) | `requirements.txt`; CI pins `python-version: "3.14"` |
| Database | PostgreSQL 17 + pgvector | [ci.yml](file:///home/codetitan/projects/Maarifa/.github/workflows/ci.yml) service `pgvector/pgvector:pg17` |
| Cache / broker | Redis 7 (Django `RedisCache`, Celery broker) | `settings.py` `CACHES`, `CELERY_BROKER_URL` |
| Background work | Celery worker + beat | `requirements.txt`; `settings.py` `CELERY_*` |
| Media | django-storages + boto3 (S3 when credentials exist) | `requirements.txt` |
| Secrets at rest | cryptography / Fernet | `requirements.txt`; `SETTINGS_ENCRYPTION_KEY` |
| Markdown | Markdown + nh3 (sanitizer) + Pygments | `requirements.txt` |
| Server | gunicorn + whitenoise | `requirements.txt` |
| Tests / lint | pytest + pytest-django, ruff | [pytest.ini](file:///home/codetitan/projects/Maarifa/pytest.ini) |

### 1.3 Apps

From `settings.py` `INSTALLED_APPS`: `core`, `learning_logs`, `accounts`, `django_bootstrap5`, and Django defaults (`admin`, `auth`, `contenttypes`, `sessions`, `messages`, `staticfiles`).

- `core` — the configuration engine. No templates (the `core/templates` directory does not exist). Its public read path is [config.py](file:///home/codetitan/projects/Maarifa/core/config.py): `settings`, `feature_enabled`, `workflow_for`, `transition`, `has`, `has_role`, `policy_for`, `notification_template`, `render_notification`, `render_markdown`, `allowed_media_types`, `max_upload_bytes`.
- `learning_logs` — the domain app and every page today.
- `accounts` — register/login/logout only.

### 1.4 Configuration engine (this is the part a "normal" Django app does not have)

The engine is the project's P0 principle: behavior is data, not code. It is already built and tested. The frontend must read it, never duplicate it.

- **Settings** — typed, scoped (user > space > global), cached. [config.py](file:///home/codetitan/projects/Maarifa/core/config.py#L195-L258).
- **Feature flags** — six seeded, all off, in [0005_seed_feature_flags.py](file:///home/codetitan/projects/Maarifa/core/migrations/0005_seed_feature_flags.py): `rich_editor`, `attachments`, `bookmarks`, `internal_links`, `collections`, `version_history`. Only the first two are wired into today's UI.
- **Workflows** — [0007_seed_workflows.py](file:///home/codetitan/projects/Maarifa/core/migrations/0007_seed_workflows.py) seeds two lifecycles (`topic`, `entry`) with states **Draft → In progress → Reviewing → Mastered** and transitions **Start** (Draft→In progress), **Submit for review** (In progress→Reviewing), **Send back** (Reviewing→In progress), **Master** (Reviewing→Mastered). `Mastered` is terminal. The pure machine is [workflows.py](file:///home/codetitan/projects/Maarifa/core/workflows.py); the guarded write is `core.config.transition`.
- **RBAC** — [0009_seed_rbac.py](file:///home/codetitan/projects/Maarifa/core/migrations/0009_seed_rbac.py) seeds roles `owner`, `editor`, `viewer`, `moderator` and permissions `topic.publish`, `topic.edit`, `topic.delete`, `entry.create`, `entry.edit`, `entry.delete`, `space.moderate`. Read path: `core.config.has` / `has_role` / `policy_for`.
- **Notifications** — [0011_seed_notifications_schedules.py](file:///home/codetitan/projects/Maarifa/core/migrations/0011_seed_notifications_schedules.py) seeds inactive templates (`reminder.due`, `reminder.revision`, `report.weekly`) and disabled beat schedules. Nothing fires yet.
- **Audit** — append-only `AuditRecord`; the request id is bound by [middleware.py](file:///home/codetitan/projects/Maarifa/core/middleware.py) and echoed as `X-Request-ID`.

**Critical fact for the frontend:** none of the workflow or RBAC capabilities are exposed in any page today. There is no UI to move a topic to "In progress", no status badge, no permission-aware button, no audit view. `Topic.workflow_state` and `Entry.workflow_state` exist in the database and stay `NULL` forever because no view ever calls `transition`. This is the single biggest surface the frontend roadmap adds.

### 1.5 Routes that exist (all server-rendered, from [urls.py](file:///home/codetitan/projects/Maarifa/learning_logs/urls.py))

| URL name | Path | Auth | Notes |
|---|---|---|---|
| `index` | `/` | public | hero page |
| `topics` | `/topics/` | login | owner-filtered list |
| `topic` | `/topics/<int:topic_id>/` | login | owner-scoped detail |
| `new_topic` | `/new_topic/` | login | |
| `edit_topic` | `/edit_topic/<int:topic_id>/` | login | |
| `delete_topic` | `/delete_topic/<int:topic_id>/` | login | GET renders a confirmation page, POST deletes |
| `new_entry` | `/new_entry/<int:topic_id>/` | login | |
| `edit_entry` | `/edit_entry/<int:entry_id>/` | login | |
| `delete_entry` | `/delete_entry/<int:entry_id>/` | login | GET renders a confirmation page, POST deletes |
| `preview_markdown` | `/preview/` | login + flag | `require_POST`; request body is form-encoded, response is JSON `{"html": ...}` (413 on oversize) |
| `upload_attachment` | `/upload_attachment/<int:entry_id>/` | login + flag | `require_POST`, multipart |
| `serve_attachment` | `/serve_attachment/<int:attachment_id>/` | login | `FileResponse`, original filename |
| `delete_attachment` | `/delete_attachment/<int:attachment_id>/` | login + flag | `require_POST` |

Plus `admin/` (Django admin) and `accounts/...` (Django auth views). `core/` mounts an **empty** URLconf (`core/urls.py`: `urlpatterns = []`) — no public routes; its engine is admin-driven today. There are **no REST endpoints, no JSON API, no DRF, no WebSocket route.** DRF + OpenAPI is planned for V2.0 Phase 66 and real-time collaboration is an explicit non-goal in `new_plan.md`.

### 1.6 What frontend exists today (and only this)

- **Templates** in [learning_logs/templates/learning_logs](file:///home/codetitan/projects/Maarifa/learning_logs/templates/learning_logs): `base.html` plus one template per view (`index`, `topics`, `topic`, `new_topic`, `edit_topic`, `delete_topic`, `new_entry`, `edit_entry`, `delete_entry`, `delete_attachment`, `_markdown_editor.html`).
- **Base layout** — [base.html](file:///home/codetitan/projects/Maarifa/learning_logs/templates/learning_logs/base.html): Bootstrap navbar (`navbar navbar-expand-md navbar-light bg-light mb-4 border`), brand link with an inline SVG mark, a `topics` link, an auth block, a POST logout form, and `<main class="container">`. It loads `django_bootstrap5` tags (`bootstrap_css`, `bootstrap_javascript`) and links `maarifa.css` + `pygments.css`.
- **The only custom CSS** — [maarifa.css](file:///home/codetitan/projects/Maarifa/learning_logs/static/learning_logs/maarifa.css), 56 lines: three CSS variables (`--maarifa-forest: #1b2e27`, `--maarifa-sage: #c5d7ad`, `--maarifa-muted-sage: #9cab8e`) and hero/nav-mark rules. This is the entire current "design system".
- **The only JavaScript** — [\_markdown_editor.html](file:///home/codetitan/projects/Maarifa/learning_logs/templates/learning_logs/_markdown_editor.html): a dependency-free vanilla-JS live Markdown preview. It is the reference pattern for every future JS island: an IIFE, debounce, `AbortController`, scope-safe CSRF lookup, and an ARIA live region.
- **Visual baseline** — [capture-manifest.json](file:///home/codetitan/projects/Maarifa/reference/screenshots/capture-manifest.json) records 10 committed screenshots whose CSS is **stock Bootstrap 5.3.8 from a CDN** with `primaryBg = rgb(13,110,253)` (Bootstrap default blue) and `navbarBg = rgb(248,249,250)`. So the app is, visually, unthemed Bootstrap plus a green hero.

### 1.7 Testing and security today

- 880 tests pass (per `README.md`). The suite is pytest + Django test client + pytest-django on PostgreSQL. There is no browser or visual test today.
- [test_accessibility.py](file:///home/codetitan/projects/Maarifa/learning_logs/tests/test_accessibility.py) pins a convention: text fields carry an `aria-label` and **no** visible `<label>` (the render is byte-parity with the reference). Any design work must keep that convention or update the test deliberately.
- Security posture already in place: CSRF on every POST, session auth, owner-scoped `get_object_or_404` on every object route, flag-gated attachment routes returning 404 when off, `X-Request-ID` correlation, security middleware and production hardening in `settings.py`.

### 1.8 The gap (what "frontend work" means here)

There is no design system, no component library, no theming layer, no status/lifecycle UI, no permission-aware UI, no dashboard, no empty/loading/error state system, no icon system, no accessibility automation, and no visual regression test. The backend already exposes the read paths those need (`feature_enabled`, `workflow_for`, `has`, `allowed_media_types`). The frontend roadmap is therefore a **UI build against an already-capable backend: no schema change and no new API, plus a small number of view/config touches (the transition view, list aggregates, and the `theme` app registration) that are each flagged in §11.2 for sign-off.** This is stated precisely because "no backend change" would be false: the lifecycle UI (the centerpiece) needs one new view that calls the existing `core.config.transition`.

---

## 2. Brief reconciliation, assumptions, and the honest mismatch

The original brief frames the product as a civic platform with a "citizen application" and "incident reporting, assignment, dispatch, investigation and resolution" workflows, and asks about "the relationship between REST APIs and WebSocket events." None of that exists in this repository, and the brief itself forbids inventing endpoints and modifying the backend.

I raised this as a Confusion Protocol stop before planning. The decision, recorded here so this document stays consistent with it:

- **Direction chosen: enhance the existing Django server-rendered UI.** Build a real design system and component library on the current templates, not a React SPA. This matches `new_plan.md` P4 ("vanilla, proven tech") and its non-goals, keeps all 880 tests meaningful, and needs no schema or API change (the few view/config touches are flagged in §11.2).
- **Domain chosen: Maarifa's real domain** (topics, entries, Markdown, attachments, the Draft→…→Mastered lifecycle), not incidents.

**Brief-to-reality mapping** — the brief's phase names are kept in this document's phase list but re-pointed at the real product:

| Brief language | This document means |
|---|---|
| Citizen application | The learner/author application shell: home and the topics index (the topics index **is** the working dashboard; there is no separate dashboard screen) |
| Incident reporting | Topic and entry capture: create/edit topic, author entry, upload attachment |
| Assignment / dispatch | Ownership and permission-scoped access: who may edit/delete; the `has` read path |
| Investigation | Reading and reviewing: entry view, sanitized Markdown, attachment download |
| Resolution | The workflow lifecycle: Draft → In progress → Reviewing → Mastered via `core.config.transition` |
| REST API + WebSocket events | **Does not exist.** See the "no REST, no real-time" note below |

**No REST, no real-time — stated plainly.** The current architecture is server-rendered HTML with full-page POST/redirect/GET. The one JSON endpoint is the internal Markdown preview. There is no API layer for a SPA to call and no Channels/WebSocket support in `INSTALLED_APPS`. This document therefore specifies **no** client-side data fetching, **no** WebSocket event handling, and **no** invented endpoints. Where the brief expects a "REST ↔ WebSocket" explanation, the honest answer is in §4.7: the app's real "real-time" mechanism is the request/response cycle plus optional server-sent partial updates if and when a screen needs them; sockets are out of scope until a future release adds Channels.

**Assumption register and open decisions** are centralized in §11.

---

## 3. Frontend design direction

### 3.1 What to take from the reference products (studied, not copied)

| Reference | What Maarifa takes | What it does **not** take |
|---|---|---|
| **Vodafone** (`vodafone.com`) | One system applied everywhere: a single type scale, a red thread of brand color, consistent spacing, a masthead and footer present on every page. Design consistency is the whole point. | Its red palette, its logo, its copy voice. |
| **Palantir Gotham / docs** (`palantir.com/platforms/gotham`, `palantir.com/docs/`) | Operational density: a left rail for navigation, tabular data, status chips, a dark "operations" surface, information an operator can scan fast. | Its command-and-control aesthetic and cold indigo/graphite identity. |
| **Linear** (`linear.app`) | Restraint and speed: few colors, crisp type, keyboard-first interaction, no decoration that does not carry meaning, obvious focus states. | Its exact monochrome-violet scheme and its SPA interaction model. |
| **Stripe** (`stripe.com`) | Interface quality: precise forms, honest empty and error states, documentation-grade clarity, calm spacing, accessible color contrast. | Its gradient/blur marketing surfaces and its multi-product nav. |

The synthesis the brief asks for — "Vodafone's consistency, Palantir's operational intelligence, Linear's simplicity, Stripe's interface quality" — becomes four design laws for Maarifa:

1. **One system, everywhere** (Vodafone). Every screen is assembled from the same tokens and components. A page that looks different is a bug.
2. **Dense where it helps, calm everywhere else** (Palantir + Linear). The topics/entries working surface is information-dense; everything around it is quiet.
3. **The interface explains itself** (Stripe). Empty, loading, error, and permission-denied states are designed, not left blank.
4. **The lifecycle is always visible** (Palantir). Status is never hidden in a tooltip; a topic or entry shows where it sits in Draft→Mastered at a glance.

### 3.2 Maarifa's distinct identity

Maarifa already ships a brand seed in [maarifa.css](file:///home/codetitan/projects/Maarifa/learning_logs/static/learning_logs/maarifa.css): a deep forest green (`#1b2e27`) with a sage accent (`#c5d7ad`). The brief proposes deep navy / slate / teal / off-white / Inter / Lucide. Both are legitimate; the plan is to **keep the shipped identity as the anchor and absorb the brief's structural discipline into it**, rather than throwing away a brand that already exists in the product.

The reconciliation (decisive; override in §11 if you disagree):

- **Primary / brand ink:** deep green-black `#1B2E27` (the existing `--maarifa-forest`). It already reads as a serious "deep" color and harmonizes with the brief's "deep navy" intent without discarding the shipped mark.
- **Secondary / structure:** a slate neutral ramp (`#F8FAFC` → `#0F172A`) for surfaces, borders, and text — exactly the brief's slate.
- **Accent:** a teal interaction accent (`#0E7490` / `#14B8A6`) for links, focus, and primary emphasis, paired with the retained sage for brand-mark and illustrative fills.
- **Background:** soft off-white `#F7F8F7`.
- **Typography:** Inter (self-hosted, see §4.4).
- **Icons:** Lucide, vendored as SVG (see §4.4).

Result: a green-rooted, teal-accented, slate-structured identity that is recognizably Maarifa and carries the brief's premium civic-tech discipline. Full tokens in §5.

---

## 4. Technology and engineering architecture

The brief lists a React stack (React, Vite, shadcn/ui, TanStack Query, Zustand, React Router, React Hook Form, Zod). **None of those apply to a server-rendered Django app**, and adopting them would mean building a second backend (the REST API that does not exist) — which the brief forbids. Each is evaluated and rejected below with the reason, because the brief says "recommendations, not mandatory dependencies" and "do not recommend technologies simply because they are popular."

### 4.1 Decision table

| Layer | Decision | Why (short) | Considered and rejected |
|---|---|---|---|
| Rendering | **Keep Django templates, server-rendered** | Already the architecture; works; SEO/public `index` is server-rendered. Matches `new_plan.md` P4. | React SPA — needs a REST API that does not exist (Phase 66). |
| Templating | Django Template Language + `{% include %}` components | No build step; components via includes and `{% with %}`. | Jinja2 — no benefit here. |
| CSS framework | **Bootstrap 5 via `django-bootstrap5`, themed through CSS custom properties** | Bootstrap 5.3 is fully CSS-variable driven; we override tokens and add a component layer without removing the framework. Keeps the 880 tests and the reference baseline meaningful. | Tailwind (needs a build step and a full template rewrite; diverges from P4), a from-scratch CSS framework (reinvents the grid). |
| CSS architecture | **3 layers: tokens → base → components** (plain CSS, no preprocessor) | Native CSS custom properties + `@layer` do what Sass did here, with zero tooling. | Sass/Less — an extra build step for nothing. |
| Icons | **Lucide SVGs vendored into a sprite + `<use>`** | Lucide is the brief's icon set; shipping the SVGs keeps "no JS dependency" and tree-shakes to only the icons used. | `lucide` npm JS runtime — a build step and a JS dependency for static icons. |
| JS | **Vanilla ES modules, "islands" only** | Matches the one existing island; P4. | Alpine (~15 KB, adds a dependency for little), React/Vue, Stimulus (Rails-shaped). |
| Interactivity for progressive enhancement | **Defer HTMX; adopt only if a screen needs a partial update and justify it then** | HTMX fits Django well, but it is a dependency. F8 reviewed the attachment re-render and kept full-page POST/response: this is a low-frequency, single-form action, and the normal server render already returns the inline validation state. | Adopting HTMX now "because it's the Django way". |
| Server state / data fetching | **None (full-page requests)** | The server renders; there is no client cache to manage. | TanStack Query — needs an API. |
| Client state | **None (Django session + request context)** | The only "state" is the logged-in user and the current page. | Zustand/Redux — no client store needed. |
| Routing | **Django URLconf** | Already routed. | React Router / TanStack Router — SPA concept. |
| Forms & validation | **Django Forms + template rendering** | Server is the validator of record; CSRF built in. | React Hook Form + Zod — client-side, needs a JSON API; would duplicate validation the server already owns. |
| Auth | **Django auth (`accounts` app + `django.contrib.auth.urls`)** | Already implemented and tested. | A JS auth flow — nothing to gain. |
| Real-time | **None; request/response only** | No Channels, and real-time collaboration is a `new_plan.md` non-goal. | WebSocket/Channels — out of scope. |

**Every item from the brief's stack list, addressed individually** (the brief says "recommendations, not mandatory dependencies", so each gets a verdict):

- **React** — rejected. It needs a REST API to feed it, and no API exists (Phase 66). Adopting it now means building a second backend the brief forbids. Docs: [react.dev/learn](https://react.dev/learn).
- **TypeScript** — N/A. TypeScript is a *typed dialect of JavaScript*. The server logic is Python (already typed by convention and covered by tests); the client side is a handful of ES-module islands (three files today at most) with no build step, so a type checker would need a toolchain (Node + tsc) for near-zero surface. Adopt only if the JS grows past a few hundred lines; if adopted, hand-write JSDoc types first (zero build step) before adding `tsc`. Docs: [typescriptlang.org/docs](https://www.typescriptlang.org/docs/).
- **Vite** — rejected. Vite is a dev server and bundler for JS module graphs. There is no module graph to bundle: Django serves static files, and the JS is three hand-written files. Adding Vite adds Node, a build step, and a CI job for no gain. The same reasoning rejects **esbuild/Rollup/Webpack**. Docs: [vite.dev/guide](https://vite.dev/guide/).
- **Tailwind CSS** — rejected. Tailwind's value is utility-first styling in JSX components; here styling is CSS custom properties plus a component layer, which needs no build step and is verified by the existing template tests. Adopting Tailwind means a content-scanning build step, a full template rewrite, and divergence from `new_plan.md` P4. The token layer in §5 delivers the same design discipline without the toolchain. Docs: [tailwindcss.com/docs](https://tailwindcss.com/docs). Revisit only if the component CSS becomes unmanageable.
- **shadcn/ui** — rejected. shadcn/ui copies React + Tailwind + Radix components into a project. It is inseparably a React component library; it cannot render Django templates. Maarifa's equivalent is its own `theme/components/*.html` includes (the same "own your components, don't depend on a runtime library" philosophy, in the right language). Docs: [ui.shadcn.com/docs](https://ui.shadcn.com/docs).
- **TanStack Query** — rejected. It manages *client-side server-state caching* over a JSON API. There is no API and no client cache; the server renders fresh HTML per request. Docs: [tanstack.com/query](https://tanstack.com/query/latest/docs/framework/react/overview).
- **Zustand** — rejected. A client-side global store for state shared across components. The only cross-page state is the Django session (already server-side) and a display preference in `localStorage`. No store needed. Docs: [zustand.docs.pmnd.rs](https://zustand.docs.pmnd.rs/getting-started/introduction).
- **React Router / TanStack Router** — rejected. Routing is Django's URLconf; the browser navigates by real page loads. A client router is an SPA concept. Docs: [reactrouter.com](https://reactrouter.com/) · [TanStack Router](https://tanstack.com/router).
- **React Hook Form** — rejected. It is a React form library. Forms are Django `Form` objects rendered server-side; the server is the validator of record. Docs: [react-hook-form.com](https://react-hook-form.com/).
- **Zod** — rejected. Zod is a TypeScript-first schema validator for client/Node data. Server validation is Django forms plus the config engine's own validators (`validate_guard`, `media.check_upload`, `check_renderable`). Introducing Zod would duplicate validation the server already owns and ship it where it cannot be trusted. Docs: [zod.dev](https://zod.dev/).
- **Lucide** — **adopted**, as vendored SVG (§4.4), not as the npm JS package. Docs: [lucide.dev](https://lucide.dev/).

The one place any of this could change: if a later release adds DRF (V2.0 Phase 66) and a genuinely interactive client surface, React + TypeScript + Vite + TanStack Query become viable — but that is a new product decision for that release, not this roadmap.

### 4.2 Asset pipeline and folder structure

No bundler. Static assets live in app static directories (Django's `app_directories` static finder already serves them; `STATICFILES_DIRS` is unset today, which is fine). To keep the design system one concern in one place, introduce a **`theme` Django app** whose only job is to hold shared static assets and the base template (see §5.9 for the template-inheritance migration). This keeps the workspace rule "one concern, one directory, top-level only holds glue" while needing **no** settings change — an app's `static/` and `templates/` are auto-discovered.

```
theme/                                  # new app: the design system, nothing else
├── apps.py
├── static/
│   └── theme/
│       ├── css/
│       │   ├── tokens.css              # layer 1: design tokens (custom properties)
│       │   ├── base.css                # layer 2: reset + element defaults + focus
│       │   ├── components.css          # layer 3: the component layer
│       │   └── utilities.css           # a small, curated utility set
│       ├── js/
│       │   ├── toast.js                # dismissible notifications
│       │   ├── confirm.js              # accessible confirm dialog for destructive POSTs
│       │   ├── nav.js                  # mobile nav toggle, current-section highlight
│       │   └── editor.js               # extracted from _markdown_editor.html
│       ├── icons/
│       │   └── lucide-sprite.svg       # only the icons in use
│       └── fonts/
│           └── inter/                  # self-hosted woff2 (see §4.4)
└── templates/
    └── theme/
        ├── base.html                   # the one layout every page extends
        └── components/                 # reusable template components
            ├── nav.html
            ├── footer.html
            ├── messages.html
            ├── status_badge.html
            ├── card.html
            ├── empty_state.html
            ├── icon.html
            └── ...

learning_logs/templates/learning_logs/  # existing page templates (extend theme/base.html)
```

Why a `theme` app rather than a project-level `static/`: it needs no `STATICFILES_DIRS` edit, it is independently testable and independently deployable (the workspace architecture rule), and it cleanly separates "the design system" from "the pages".

### 4.3 Component strategy (no build step)

- **Template components** are `{% include %}` files under `theme/components/`, taking parameters through `{% include "..." with ... only %}`. Example: `{% include "theme/components/status_badge.html" with state=topic.workflow_state.name %}`.
- **CSS components** are single-class-name blocks in `components.css` (`.mf-card`, `.mf-btn`, `.mf-badge`), scoped by a `mf-` prefix so they never collide with Bootstrap's classes. Bootstrap is used for the grid (`container`, `row`, `col`) and utility spacing; Maarifa classes own the look.
- **JS components** are ES modules exporting `init(root)` and called once from `base.html` after `DOMContentLoaded`. Each guards for the absence of its root element, so a page that does not use it pays nothing.

### 4.4 Inter and Lucide, self-hosted

- **Inter** — self-host woff2 under `theme/static/theme/fonts/inter/`, declared with `@font-face` and `font-display: swap`, and *subset* to Latin (the app is Swahili/English, both Latin). Self-hosting avoids a third-party origin (privacy, and a UK/EU GDPR point the brief raises under "sensitive information protection") and removes a network dependency at first paint. Docs: [MDN @font-face](https://developer.mozilla.org/en-US/docs/Web/CSS/@font-face). Note: `maarifa.css` currently inherits Bootstrap's system font stack; switching to Inter is a deliberate brand decision recorded in §11.
- **Lucide** — vendor the specific SVG paths into one `lucide-sprite.svg` and render with `<svg><use href="...#icon-name">`. This gives crisp, currentColor icons with zero runtime. Source: [lucide.dev](https://lucide.dev/). Only ship the icons actually used (start with ~15).

### 4.5 Environment configuration

No new secrets. The frontend reads only what already exists:

- `DJANGO_DEBUG` gates which CSS/JS is minified **UNVERIFIED** (no minification is planned; assets ship plain).
- New, optional, frontend-only settings to agree with Brian (§11): a `theme` toggle default and the Inter subset choice. Neither is a secret; neither touches the config engine.
- The theme (light/dark) prefers `prefers-color-scheme` with a user override stored in `localStorage` (client-only; not a `Setting` row, because it is a display preference, not platform configuration).

### 4.6 Error handling

- Server errors: Django's existing handler pages are restyled by the `theme` layer (`400.html`, `403.html`, `404.html`, `500.html` templates). **UNVERIFIED** whether custom handler templates exist today; the roadmap adds them in Phase F5.
- Form errors: rendered inline by Django forms; the `theme` layer styles `.mf-field-error` and wires `aria-describedby`/`aria-invalid`.
- Network/partial failures: the preview island already handles `AbortController` cancellation and a failure message; the pattern is reused.

### 4.7 The honest "REST ↔ WebSocket" answer

There is no REST tier and no socket tier. The relationship the brief asks about is therefore **not yet an architecture**; it is a future one. What exists and what to say about it:

- Today: the browser sends a full-page HTTP request; Django renders HTML; the browser paints. The single asynchronous call is `POST /preview/` returning JSON for the Markdown island.
- If and when V2.0 Phase 66 ships DRF, the correct layering is: **REST for request/response state changes** (create/edit/transition), **sockets only for server-pushed events** (a notification arriving while you are on the page). Until then, "real-time" is delivered by page loads and, optionally, by HTMX partial updates — never by a socket this project does not have.

### 4.8 Why these choices — the teaching

The brief asks to explain decisions, not just prescribe tools. For each major decision: what it is, why it is needed, what problem it solves, how it fits Maarifa, the alternatives, and what to understand before implementing.

**Decision 1 — Server-side rendering with Django templates (keep it).**
- *What it is:* the server builds the full HTML for a request and the browser paints it; there is no client app fetching data.
- *Why it is needed:* it is already how Maarifa works, and the public `index` needs to be crawlable and fast with no JS.
- *Problem it solves:* no API layer, no client cache, no hydration, no loading spinners for first paint; SEO and accessibility come nearly for free.
- *How it fits Maarifa:* every view already returns `render(request, ...)`; the 880 tests assert on rendered HTML, so the test suite keeps working as the UI is restyled.
- *Alternatives:* SPA (React) — needs the REST API that does not exist; island architecture (Astro/Next partial hydration) — a whole new runtime for no benefit here.
- *Understand before implementing:* Django's template inheritance (`{% extends %}`, `{% block %}`), context processors, and the POST/redirect/GET pattern. Docs: [Django templates](https://docs.djangoproject.com/en/5.2/topics/templates/).

**Decision 2 — A design-token layer in plain CSS with `@layer` (no preprocessor).**
- *What it is:* design values (color, type, space) stored once as CSS custom properties, consumed everywhere; `@layer` sets cascade order deterministically.
- *Why it is needed:* today the "system" is three variables in one file; a real product needs one source of truth for every visual value.
- *Problem it solves:* inconsistent spacing/color, and a dark theme that would otherwise mean duplicating every rule.
- *How it fits Maarifa:* tokens live in `theme/static/theme/css/tokens.css`; the dark theme is one re-declared block (§5.13); nothing else changes.
- *Alternatives:* Sass/Less (an extra build step for what native CSS now does), Tailwind (§4.1 — build step, rewrite), a CSS-in-JS library (React-shaped).
- *Understand before implementing:* CSS custom properties (including inheritance and fallbacks) and cascade layers. Docs: [MDN custom properties](https://developer.mozilla.org/en-US/docs/Web/CSS/Using_CSS_custom_properties) · [MDN @layer](https://developer.mozilla.org/en-US/docs/Web/CSS/@layer).

**Decision 3 — Keep Bootstrap, theme it, and add a component layer (don't rip it out).**
- *What it is:* Bootstrap 5.3's grid/utilities stay; Maarifa overrides its CSS variables and adds `mf-*` components on top.
- *Why it is needed:* the grid and responsive utilities are already in use and tested; a from-scratch framework would re-solve layout.
- *Problem it solves:* lets the app look bespoke without a two-week framework migration, and keeps the committed visual baseline meaningful.
- *How it fits Maarifa:* Bootstrap is already loaded via `django-bootstrap5`; the roadmap moves it off CDN (§4.4, §8.3) and layers tokens/components over it.
- *Alternatives:* drop Bootstrap and hand-roll (reinvents the grid), Tailwind (build step), a component framework (Bulma/UIKit — still generic, still a rewrite).
- *Understand before implementing (corrected in F3):* Bootstrap 5.3 ships its
  stylesheet **unlayered**, and an unlayered rule is compared to a layered one
  **before** specificity — so an unlayered `a { }` beats a layered
  `a.mf-link { }` (verified in Chromium). Bootstrap therefore must be imported
  into a layer of its own, declared **below** Maarifa's (`@layer bootstrap,
  tokens, base, components, utilities;` plus
  `@import url("...bootstrap.min.css") layer(bootstrap);` in
  `theme/static/theme/css/bootstrap.css`, linked first). With that one wrapper,
  Maarifa's `@layer` rules win where they overlap without `!important`. The
  original note here claimed the opposite; it was wrong, and this replaces it.

**Decision 4 — Vanilla JS islands instead of a client framework.**
- *What it is:* small self-contained scripts that enhance one region of one page, with no global app and no framework.
- *Why it is needed:* the one existing behavior (live Markdown preview) is exactly this shape and works.
- *Problem it solves:* avoids a client framework for interactions that are local to a page; keeps the JS budget near zero (§8.3).
- *How it fits Maarifa:* [\_markdown_editor.html](file:///home/codetitan/projects/Maarifa/learning_logs/templates/learning_logs/_markdown_editor.html) becomes the template for every island (IIFE/ESM, guard for its root, debounce, `AbortController`, ARIA live region).
- *Alternatives:* Alpine.js (a dependency for little), HTMX (great for partial updates — deferred to F8, §4.1), React/Vue (SPA).
- *Understand before implementing:* progressive enhancement, `AbortController`, event delegation, and ARIA live regions. Docs: [MDN AbortController](https://developer.mozilla.org/en-US/docs/Web/API/AbortController) · [WAI-ARIA live regions](https://www.w3.org/WAI/ARIA/apg/practices/live-regions/).

**Decision 5 — The server is the validator of record.**
- *What it is:* all validation runs server-side (Django forms + the config engine's validators); the client only mirrors it for friendliness.
- *Why it is needed:* security. Anything the client enforces can be bypassed.
- *Problem it solves:* prevents the classic bug of trusting a client-side `accept` attribute or a length check.
- *How it fits Maarifa:* uploads already go through `media.check_upload`; Markdown through `check_renderable`; the UI shows the same policy read from `allowed_media_types`/`max_upload_bytes`.
- *Alternatives:* client-only validation (insecure), duplicated Zod schemas (§4.1 — wrong language, wrong trust boundary).
- *Understand before implementing:* Django form `clean_*` methods, `full_clean`, and why a hidden field is not a security control. Docs: [Django forms validation](https://docs.djangoproject.com/en/5.2/ref/forms/validation/).

**Decision 6 — Self-host Inter and Lucide.**
- *What it is:* the font files and icon SVGs ship from Maarifa's own origin instead of a CDN or an npm runtime.
- *Why it is needed:* performance (no render-blocking third-party request) and privacy (no third-party beacon on every page).
- *Problem it solves:* a CDN in the critical path and a third party seeing your users' requests.
- *How it fits Maarifa:* files live under `theme/static/theme/`; the sprite is referenced with `<use>`; the font is preloaded.
- *Alternatives:* Google Fonts / CDN (third-party), `lucide` npm package (a JS runtime for static icons), Font Awesome (heavier, wrong license model for a brand system).
- *Understand before implementing:* `@font-face` + `font-display`, SVG `<symbol>`/`<use>`, and `rel="preload"`. Docs: [MDN @font-face](https://developer.mozilla.org/en-US/docs/Web/CSS/@font-face) · [MDN SVG use](https://developer.mozilla.org/en-US/docs/Web/SVG/Element/use).

---

## 5. The Maarifa design system

The design system is the highest-leverage deliverable: build it once, every page inherits the discipline. It is defined as three CSS layers plus a template component set.

### 5.1 Layer model

```
tokens.css   →  named values only (color, type, space, radius, shadow, z-index, motion)
base.css     →  element defaults (body, headings, links, controls, focus) built on tokens
components.css → the mf-* component classes, built only on tokens
```

Everything above references tokens, never raw values. This is what lets the dark theme work by re-declaring the token block under one selector.

### 5.2 Color tokens

Semantic tokens, not literal names, so a theme swap is one block. Brand seed values come from the shipped `maarifa.css` and the reconciliation in §3.2.

```css
@layer tokens {
  :root {
    /* Brand */
    --mf-color-brand:            #1b2e27;   /* Maarifa deep green (existing forest) */
    --mf-color-brand-hover:      #16261f;
    --mf-color-accent:           #0e7490;   /* teal: links, primary emphasis */
    --mf-color-accent-hover:     #0c617a;
    --mf-color-accent-soft:      #e6f2f4;
    --mf-color-sage:             #c5d7ad;   /* existing sage: brand-mark fills */
    --mf-color-sage-muted:       #9cab8e;

    /* Neutrals (slate ramp) */
    --mf-color-bg:               #f7f8f7;   /* soft off-white app background */
    --mf-color-surface:          #ffffff;   /* cards, panels */
    --mf-color-surface-sunken:   #f1f3f2;
    --mf-color-border:           #e2e6e5;
    --mf-color-border-strong:    #c9d1cf;
    --mf-color-text:             #0f172a;   /* slate-900 ink */
    --mf-color-text-muted:       #5b6664;
    --mf-color-text-inverse:     #f8fafc;

    /* Semantic status (lifecycle + alerts), each with a soft tint */
    --mf-color-info:             #0e7490;
    --mf-color-info-soft:        #e6f2f4;
    --mf-color-success:          #15803d;
    --mf-color-success-soft:     #e8f4ec;
    --mf-color-warning:          #b45309;
    --mf-color-warning-soft:     #fbf0e2;
    --mf-color-danger:           #b91c1c;
    --mf-color-danger-soft:      #fbeaea;
    --mf-color-neutral:          #5b6664;
    --mf-color-neutral-soft:     #eef0ef;

    /* Lifecycle state mapping (see §5.10) */
    --mf-state-draft:            var(--mf-color-neutral);
    --mf-state-inprogress:       var(--mf-color-info);
    --mf-state-reviewing:        var(--mf-color-warning);
    --mf-state-mastered:         var(--mf-color-success);
  }
}
```

**Contrast requirement (WCAG 2.2 AA):** every text/background pair above must reach 4.5:1 for body text and 3:1 for large text and UI boundaries. The pairs are chosen to pass; Phase F3 ships a script that asserts it (see §9). Verified pairs get a test; any pair that fails is darkened until it passes.

### 5.3 Typography tokens

```css
@layer tokens {
  :root {
    --mf-font-sans: "Inter", ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
    --mf-font-mono: ui-monospace, "SFMono-Regular", Menlo, Consolas, monospace;

    --mf-text-xs:   0.75rem;  --mf-leading-xs:   1rem;
    --mf-text-sm:   0.875rem; --mf-leading-sm:   1.25rem;
    --mf-text-base: 1rem;     --mf-leading-base: 1.5rem;
    --mf-text-lg:   1.125rem; --mf-leading-lg:   1.75rem;
    --mf-text-xl:   1.25rem;  --mf-leading-xl:   1.75rem;
    --mf-text-2xl:  1.5rem;   --mf-leading-2xl:  2rem;
    --mf-text-3xl:  1.875rem; --mf-leading-3xl:  2.25rem;
    --mf-text-4xl:  2.25rem;  --mf-leading-4xl:  2.5rem;

    --mf-weight-regular: 400;
    --mf-weight-medium:  500;
    --mf-weight-semibold:600;
    --mf-weight-bold:    700;
  }
}
```

Rule: a page uses at most four of these steps (e.g. `3xl` page title, `lg` section title, `base` body, `sm` metadata). More than four is a design bug.

### 5.4 Spacing, radius, shadow, z-index, motion

```css
@layer tokens {
  :root {
    --mf-space-1: 0.25rem; --mf-space-2: 0.5rem;  --mf-space-3: 0.75rem;
    --mf-space-4: 1rem;    --mf-space-5: 1.5rem;  --mf-space-6: 2rem;
    --mf-space-7: 3rem;    --mf-space-8: 4rem;

    --mf-radius-sm: 4px; --mf-radius-md: 8px; --mf-radius-lg: 12px; --mf-radius-full: 9999px;

    --mf-shadow-xs: 0 1px 2px rgba(15,23,42,.06);
    --mf-shadow-sm: 0 1px 3px rgba(15,23,42,.10), 0 1px 2px rgba(15,23,42,.06);
    --mf-shadow-md: 0 4px 12px rgba(15,23,42,.10);
    --mf-shadow-lg: 0 12px 32px rgba(15,23,42,.14);

    --mf-z-nav: 100; --mf-z-dropdown: 200; --mf-z-modal: 300; --mf-z-toast: 400;

    --mf-dur-fast: 120ms; --mf-dur-base: 200ms;
    --mf-ease: cubic-bezier(.2,.6,.2,1);
  }
}
```

### 5.5 Elevation

Three levels only: `0` (flat surfaces, borders do the work), `1` (`--mf-shadow-sm`, cards), `2` (`--mf-shadow-lg`, modals/popovers). Elevation is meaning, not decoration — a raised element is one that floats over content.

### 5.6 Breakpoints

Align to Bootstrap 5's grid so the two systems agree: `sm 576`, `md 768`, `lg 992`, `xl 1200`, `xxl 1400`. Mobile-first: base styles are the phone; `min-width` media queries add up.

### 5.7 Buttons

| Variant | Use | Tokens |
|---|---|---|
| `.mf-btn--primary` | the one primary action per screen | brand bg, inverse text |
| `.mf-btn--accent` | secondary emphasis (links-as-actions) | accent bg, inverse text |
| `.mf-btn--secondary` | most actions | surface bg, border, text ink |
| `.mf-btn--ghost` | low-priority, in dense rows | transparent, text ink |
| `.mf-btn--danger` | destructive | danger bg, inverse text |
| `.mf-btn--inverse` | the primary action **on a brand-filled panel** (§6.1 hero): `--primary` paints the brand colour, which is the panel's own background, so it would vanish | inverse bg, brand ink |
| `.mf-btn--onbrand` | the secondary action on a brand panel (§6.1 hero "Log in"): a transparent label that fills on hover | transparent bg, inverse ink |

Sizes: default and `.mf-btn--sm`. Every button has default / hover / active / focus-visible / disabled / loading states. Minimum target 44×44 CSS px on touch (`min-height: 44px` on the default size) — a WCAG 2.2 (2.5.8 Target Size) requirement.

### 5.8 Inputs and forms

- `.mf-field` wraps label + control + help + error. Label is visible **except** where the existing a11y tests require an invisible `aria-label` (topic/entry text fields — see §1.7). Preserve that convention; do not silently add visible labels to those two fields or you break [test_accessibility.py](file:///home/codetitan/projects/Maarifa/learning_logs/tests/test_accessibility.py).
- Error text is `.mf-field-error`, wired with `aria-describedby` and `aria-invalid="true"` on the control.
- Required fields marked with `required` plus a visible indicator; never rely on color alone.
- Focus ring: `outline: 2px solid var(--mf-color-accent); outline-offset: 2px;` on `:focus-visible`.

### 5.9 Tables, cards, modals, notifications, navigation

- **Tables** (`.mf-table`): for the topics list and future lists. Sticky header on scroll, right-aligned numerics, zebra optional, responsive at `md` by collapsing to stacked cards (each cell gets a `data-label`).
- **Cards** (`.mf-card`): surface + border + `--mf-shadow-sm` + `--mf-radius-lg` + `--mf-space-5` padding. The entry card in [topic.html](file:///home/codetitan/projects/Maarifa/learning_logs/templates/learning_logs/topic.html) becomes `.mf-card`.
- **Modals** (`.mf-modal`): a `<dialog>` element (native, focus-trapping, `Esc`-closable) — not a JS library. Docs: [MDN `<dialog>`](https://developer.mozilla.org/en-US/docs/Web/HTML/Element/dialog). Confirmations for destructive POSTs use this.
- **Notifications** (`.mf-toast` + inline `.mf-alert`): Django messages, styled. `base.html` gains the `messages` block it lacks today (the framework is installed — `settings.py` has `django.contrib.messages` and the message context processor — but no template renders it yet).
- **Navigation**: a top masthead (brand + primary nav + user menu). At `md` and below it collapses to a mobile pattern. For dense operator screens (Phase F11), a left rail variant is specified. The current navbar in [base.html](file:///home/codetitan/projects/Maarifa/learning_logs/templates/learning_logs/base.html) is `navbar-light bg-light`; it is rebuilt as `.mf-nav`.

### 5.10 Status indicators and the lifecycle

The workflow states from [0007_seed_workflows.py](file:///home/codetitan/projects/Maarifa/core/migrations/0007_seed_workflows.py) map to color tokens so status is readable at a glance and never color-only (each badge carries the state name as text):

| State | Token | Component |
|---|---|---|
| Draft | `--mf-state-draft` (neutral) | `.mf-badge` |
| In progress | `--mf-state-inprogress` (info) | `.mf-badge` |
| Reviewing | `--mf-state-reviewing` (warning) | `.mf-badge` |
| Mastered | `--mf-state-mastered` (success) | `.mf-badge` |

An entry with `workflow_state = NULL` displays as Draft (the workflow's initial state), matching `core.config.transition`'s rule that an unset FK sits at the initial state.

### 5.11 Loading, empty, and error states

Three states are designed for every list and panel, not left blank:

- **Loading**: a skeleton (`.mf-skeleton`) or a spinner (`.mf-spinner`) with `role="status"`. For server-rendered pages, the "loading" state is the browser's; skeletons are used only where HTMX/partial updates land later.
- **Empty** (`.mf-empty`): an icon, a one-sentence explanation, and a primary action ("Add your first topic"). The `topics` list today has no empty state; it gets one.
- **Error** (`.mf-alert--danger`): what happened, what to do, and a retry where applicable.

### 5.12 Accessibility requirements for the whole system

WCAG 2.2 AA is the target (§8.2). The design system enforces: 4.5:1 text contrast, 3:1 non-text contrast, visible focus, 44px touch targets, no meaning conveyed by color alone, and reduced-motion respect (`@media (prefers-reduced-motion: reduce)` disables non-essential transitions).

### 5.13 Dark theme

The operational/reading surfaces support a dark theme by re-declaring the token block. Because every component reads tokens, this is a single override:

```css
@layer tokens {
  [data-theme="dark"] {
    --mf-color-bg:           #0b1220;
    --mf-color-surface:      #121a2b;
    --mf-color-border:       #27324a;
    --mf-color-text:         #e6ebf3;
    --mf-color-text-muted:   #9aa7bd;
    /* brand/accent/status tokens keep their hue, adjusted for dark contrast */
  }
}
```

The light theme is the default and the accessibility priority. Dark is offered for long reading and the operator view; it is a first-class token set, not an inverted hack.

### 5.14 Template-inheritance migration

Today every page extends [learning_logs/base.html](file:///home/codetitan/projects/Maarifa/learning_logs/templates/learning_logs/base.html). The roadmap introduces `theme/templates/theme/base.html` as the new root, and makes the existing `learning_logs/base.html` a thin `{% extends "theme/base.html" %}` so no page template has to change its `extends` at once. This is a zero-risk, incremental migration: the old name keeps working while screens move to the new components.

---

## 6. Screen-by-screen specifications

Each screen lists: purpose, user, layout, components, information, interactions, backend endpoints, permissions, loading/empty/error, responsive, accessibility. Backend endpoints are the **existing** names from [urls.py](file:///home/codetitan/projects/Maarifa/learning_logs/urls.py) — no new endpoints are invented. Where a screen needs something the backend cannot give, it is flagged in §11.

### 6.1 Home / landing (`index`, `/`, public)

- **Purpose:** explain Maarifa and route a visitor to register or log in.
- **User:** anonymous; authenticated users are redirected (per `accounts.views`) or see a "continue" action.
- **Layout:** single centered column, max ~720px, hero → value points → CTA.
- **Components:** `.mf-hero` (extends the existing hero in [index.html](file:///home/codetitan/projects/Maarifa/learning_logs/templates/learning_logs/index.html)), `.mf-btn--inverse` for the primary CTA and `.mf-btn--onbrand` for the secondary one (both on-brand buttons from §5.7, because `.mf-btn--primary` would be invisible on the brand-filled panel), Lucide icons.
- **Information:** brand mark, tagline, three value points, register/login CTA.
- **Endpoints:** `index` (GET).
- **Permissions:** none.
- **States:** no data → no empty state.
- **Responsive:** fluid; hero type steps down at `sm`.
- **Accessibility:** single `h1`; the SVG mark has `role="img"` + `aria-label` or `aria-hidden` if decorative; CTA is a real link/button.

### 6.2 Register (`accounts:register`)

- **Purpose:** create an account.
- **User:** an anonymous visitor with no account.
- **Layout:** centered auth card (`.mf-card`, max ~420px).
- **Components:** Django-rendered form fields via `.mf-field`; submit `.mf-btn--primary`; a "already have an account" link.
- **Endpoints:** register POST/GET.
- **Permissions:** redirects authenticated users to `index` (existing behavior).
- **Errors:** inline field errors; CSRF handled by the template `{% csrf_token %}`.
- **Accessibility:** labels/`aria-label` per §5.8; error summary at the top with `role="alert"` and focus moved to it on submit failure.

### 6.3 Login (`accounts:login`) and Logout

- **Purpose:** authenticate; end session.
- **User:** a returning visitor with an account; logout applies to an authenticated user.
- **Layout:** same auth card pattern as register.
- **Components:** `LoginView` form; `redirect_authenticated_user=True` preserved.
- **Endpoints:** `django.contrib.auth.urls` (`login`, `logout`). Logout stays POST-only (the existing [base.html](file:///home/codetitan/projects/Maarifa/learning_logs/templates/learning_logs/base.html) logout form is a POST — keep it).
- **Accessibility:** same as register; announce auth errors with `role="alert"`.

### 6.4 Topics index (`topics`, `/topics/`, login)

- **Purpose:** the working surface — every topic the user owns, with its lifecycle status.
- **User:** authenticated owner.
- **Layout:** page header (title + "New topic" primary action) → filter/search bar → topic list (table on desktop, cards on mobile).
- **Components:** `.mf-page-header`, `.mf-toolbar`, `.mf-table` / `.mf-card` list, `.mf-badge` per row, `.mf-empty`.
- **Information per row:** topic text, status badge (`workflow_state` or Draft), entry count, last updated, quick action (edit — "open" is the row itself, so an Open button beside the title link would be redundant).
- **Interactions:** click row → `topic` (the title link's hit area stretches across the row, so the whole row is the target without a JS row handler); sort by updated/status; (search deferred — see §11, no search backend yet).
- **Endpoints:** `topics` (GET).
- **Permissions:** owner-scoped list already; the "New topic" action is always allowed for an authenticated user (creating owns it).
- **States:** **empty** = `.mf-empty` with "Create your first topic"; loading = server-rendered; **error** = alert if `feature_enabled` reads fail (defensive).
- **Responsive:** table collapses to card list under `md`.
- **Accessibility:** table with `<caption>` and `<th scope>`; status also in text; row action links have accessible names.

> Backend note: the list view currently returns `Topic` objects for the owner. **Entry count** and **last updated** may require a view-side annotation/aggregate. That is a *view* change, not an API change. Flagged in §11 as a small backend touch to confirm with Brian.

### 6.5 Topic detail (`topic`, `/topics/<id>/`, login)

- **Purpose:** read a topic, its entries, and its attachments; act on the lifecycle.
- **User:** the topic's owner (owner-scoped `get_object_or_404`; another user's topic 404s).
- **Layout:** header (title, status badge, lifecycle actions, edit/delete) → entry stream (cards) → per-entry attachment area.
- **Components:** `.mf-page-header`, `.mf-badge`, `.mf-card` per entry, lifecycle action menu built from `workflow_for('topic').allowed(current_state)`, attachment list, `.mf-empty` ("No entries yet"), `.mf-alert` for policy errors on bound forms.
- **Information:** entry `body_html|safe` (already sanitized server-side), `date_added`, `updated_at`, attachments (name, `filesizeformat` size, download, delete).
- **Interactions:** run a transition (`core.config.transition`), edit/delete entry, upload/delete attachment.
- **Endpoints:** `topic` (GET), `edit_topic`, `delete_topic` (GET confirms, POST deletes), `new_entry`, `edit_entry`, `delete_entry` (GET confirms, POST deletes), `upload_attachment` (POST), `serve_attachment` (GET), `delete_attachment` (POST).
- **Permissions:** owner-scoped; buttons that need a permission are shown only when `core.config.has(user, "topic.edit"/"topic.delete")` (or hidden and re-checked server-side — **never** rely on hiding alone).
- **States:** empty (no entries), error (attachment policy violation already renders inline), loading (server-rendered).
- **Responsive:** entry cards full-width; attachment row wraps to two lines on mobile.
- **Accessibility:** each entry is a `<article>` with a heading; "delete" is a POST button (never a GET link); destructive confirmations use the `<dialog>` (§5.9) with focus management.

> This screen is where the **missing lifecycle UI** lands. The current [topic.html](file:///home/codetitan/projects/Maarifa/learning_logs/templates/learning_logs/topic.html) has no status and no transition controls; the roadmap adds both, driven entirely by the existing `workflow_for`/`transition` read/write paths.

### 6.6 Create / edit topic (`new_topic`, `edit_topic`)

- **Purpose:** create or rename a topic.
- **User:** an authenticated user (creating a topic makes them its owner).
- **Layout:** centered form card; single field.
- **Components:** `TopicForm` (fields `['text']`, widget `aria-label: 'Topic text'` — preserve).
- **Endpoints:** `new_topic`, `edit_topic`.
- **Permissions:** owner.
- **Accessibility:** keep the invisible-label convention from [test_accessibility.py](file:///home/codetitan/projects/Maarifa/learning_logs/tests/test_accessibility.py).

### 6.7 Delete topic / entry / attachment (`delete_*`; GET confirms, POST deletes)

- **Purpose:** confirm and destroy.
- **User:** the object's owner (owner-scoped; another user's object 404s).
- **Layout:** a confirmation page (or the `<dialog>`) naming the object and the consequence.
- **Components:** `.mf-alert--danger`, danger button, cancel.
- **Endpoints:** the three delete views (GET confirms, POST deletes; unchanged).
- **Permissions:** owner.
- **Accessibility:** focus moves to the dialog/page heading; the destructive button is not autofocused in a way that invites accidental Enter.

### 6.8 New / edit entry (`new_entry`, `edit_entry`)

- **Purpose:** author Markdown content.
- **User:** the parent topic's owner.
- **Layout:** form → optional preview pane (flag `rich_editor`) → attachments (flag `attachments`).
- **Components:** `EntryForm` (`body_markdown` textarea with `aria-label: 'Entry text'`), the preview region and live region from [\_markdown_editor.html](file:///home/codetitan/projects/Maarifa/learning_logs/templates/learning_logs/_markdown_editor.html), `AttachmentForm`.
- **Information:** server-rendered sanitized preview (`POST /preview/`).
- **Interactions:** type (debounced 400 ms preview), submit, upload within policy (`allowed_media_types`/`max_upload_bytes`).
- **Endpoints:** `new_entry`, `edit_entry`, `preview_markdown` (POST, form-encoded body; JSON response), `upload_attachment`.
- **Permissions:** `entry.create` / `entry.edit` when RBAC is surfaced; owner today.
- **States:** preview empty ("Nothing to preview yet"), render error, 413 → inline message, upload rejected → inline message with the allowed types and size.
- **Responsive:** preview pane stacks below the editor under `lg`.
- **Accessibility:** preview region `role="region"` with a label; live region announcements unchanged; **the preview HTML is injected boundedly** as it already is.

### 6.9 Error pages (400/403/404/500)

- **Purpose:** keep failures on-brand and honest.
- **User:** any visitor, authenticated or not.
- **Components:** `.mf-empty`-style layout with a message and a route back.
- **Permissions:** n/a.
- **Accessibility:** single `h1`; retry link has an accessible name.

---

## 7. User journeys (the lifecycle made visible)

The brief asks for the reporting → assignment → investigation → resolution journey. In Maarifa that is the topic/entry capture → ownership → reading → mastery journey. Two end-to-end paths, written as the screens actually chain.

### 7.1 Journey A — capture to mastery (the primary journey)

1. **Land** (`index`) → **Register** → **Topics index**.
2. **Create a topic** (`new_topic`). It starts with no `workflow_state`, which displays as **Draft**.
3. **Open the topic** (`topic`). Status badge reads *Draft*. The lifecycle control offers only the transitions `workflow_for('topic').allowed('Draft')` returns — for the seeded `topic` workflow that is **Start → In progress**.
4. **Author an entry** (`new_entry`) with Markdown; optionally attach a file (`upload_attachment`). Entry also begins as Draft.
5. **Advance:** pressing *Start* calls `core.config.transition(topic, 'In progress', policy=policy_for(user))`. On success the badge flips and an `AuditRecord('workflow.transition')` is written; on a guard denial the UI shows the `GuardDecision.reason` and nothing moves.
6. **Review loop:** *Submit for review* → **Reviewing**; *Send back* → **In progress**; *Master* → **Mastered** (terminal — no exit).
7. **Resolve:** the mastered topic is your finished knowledge artifact; its entries carry sanitized HTML and attachments.

**REST/event note:** every step is a full-page POST and redirect. There are no events to subscribe to. If a future release adds Channels, the only thing worth pushing is a notification; the transitions themselves stay request/response.

### 7.2 Journey B — a visitor returns

1. **Land** (`index`) → **Login**.
2. **Topics index** shows their topics with statuses, so they see at a glance what is Draft vs Mastered.
3. **Open a topic** → read entries → optionally advance state or delete.

### 7.3 Where each journey touches the backend

| Step | Endpoint / read path | Persisted effect |
|---|---|---|
| Create topic/entry | `new_topic` / `new_entry` | `Topic`/`Entry` row; `body_html` rendered by `Entry.save()` |
| Advance state | `core.config.transition` (called from a view) | `workflow_state` FK; `AuditRecord` |
| Attach file | `upload_attachment` | `Attachment` row; policy from `allowed_media_types`/`max_upload_bytes` |
| Read | `topic` | none |
| Delete | `delete_*` (POST) | row(s) removed |

**A gap the roadmap must close:** no view currently calls `core.config.transition`. Adding the lifecycle UI requires a view (or a form POST handler) that calls it. That is a **backend change** — small, but real — and is called out in §11 as requiring Brian's sign-off, because the brief says "do not modify the backend". The UI cannot move a topic without it. Options are in §11.

---

## 8. Security, accessibility, and performance standards

### 8.1 Security

- **Authentication** stays Django's: session cookie, `LoginView`, POST logout. No token in `localStorage`; no client-side auth flow.
- **Authorization** is enforced **server-side**; the UI only *reflects* it. Buttons are rendered from `core.config.has(...)`/`has_role(...)`, but every mutating view re-checks ownership/permission and returns 403/404 otherwise. Hiding a button is UX, not security.
- **Protected routes**: keep `@login_required` and owner-scoped `get_object_or_404`. The flag-gated attachment views keep returning 404 when the flag is off (verified in [views.py](file:///home/codetitan/projects/Maarifa/learning_logs/views.py)).
- **CSRF**: every POST template carries `{% csrf_token %}`; the JS island looks up the token from its own form (the existing pattern) — never a global token read that could leak across forms.
- **Session management**: rely on Django's `SESSION_*` settings; do not add client-side session state.
- **File uploads**: validation is server-side (`media.check_upload`), the UI mirrors the policy for friendliness (`accept` attribute, size hint) but trusts nothing. Rendered filenames are escaped (Django autoescape); the download sets the original filename server-side.
- **Sensitive information**: self-hosted fonts and icons (no third-party beacon); no secrets or tokens in templates; user Markdown is sanitized by nh3 before it ever reaches `body_html`.
- **Secure communication**: production hardening already in `settings.py` (secure cookies/HSTS branch). CSP is recommended as a Phase F12 addition — specify a header allow-list (`self` only), no inline scripts (the islands are external files). CSP docs: [MDN CSP](https://developer.mozilla.org/en-US/docs/Web/HTTP/CSP). **UNVERIFIED** whether a CSP is set today.

### 8.2 Accessibility — WCAG 2.2 AA

Reference: [W3C WCAG 2.2](https://www.w3.org/TR/WCAG22/). Non-negotiables:

- **Keyboard**: everything reachable and operable by keyboard; a visible "Skip to content" link; logical tab order; focus trapped in `<dialog>`, restored on close.
- **Screen readers**: landmarks (`header`/`nav`/`main`/`footer`), one `h1` per page, ordered headings, ARIA only when native semantics cannot express it.
- **Forms**: programmatic labels (visible or `aria-label`), error text linked with `aria-describedby`, `aria-invalid`, an error summary announced with `role="alert"`.
- **Contrast**: 4.5:1 text, 3:1 UI/large text; never color alone for status.
- **Touch targets**: 44×44 minimum (WCAG 2.2 SC 2.5.8).
- **Focus**: `:focus-visible` ring on every interactive element; no `outline: none` without a replacement.
- **Motion**: honor `prefers-reduced-motion`.
- **Zoom/reflow**: usable at 320px width and 200% zoom (WCAG 2.2 SC 1.4.10).

### 8.3 Performance

Even though this is server-rendered, the standards are concrete and testable:

- **CSS/JS budget**: tokens+base+components+utilities ≤ **48 KB** uncompressed CSS; total JS ≤ **20 KB** uncompressed (the preview island is <3 KB today). Measure in CI. The CSS figure was raised from 30 KB at Phase F6: 30 KB sized tokens + base + the app shell (F1-F5), but the authored stylesheets now carry the whole learner surface (hero, toolbar, tables, cards, forms, editor, lifecycle controls). The budget is a regression guard re-derived from the shipped size with headroom, not a target to trim the design against. Authored CSS ships uncompressed at ~44 KB, gzipped far smaller; vendored Bootstrap is out of the count.
- **Fonts**: one family, `woff2`, subset, `font-display: swap`, preloaded with `rel="preload"`.
- **Icons**: sprite only, only-used icons; SVG `<use>` is cached with the CSS.
- **Caching**: `whitenoise` serves hashed static files with long `Cache-Control`; fingerprint assets with Django's `ManifestStaticFilesStorage` (already available via `staticfiles`). **UNVERIFIED** whether that storage backend is configured today; enabling it is a settings change to confirm.
- **Efficient requests**: one CSS bundle, one JS bundle, no render-blocking third-party; no CDN round-trip to `cdn.jsdelivr.net` for Bootstrap (currently loaded from CDN per the manifest — moving Bootstrap to a locally served copy is a Phase F2 task and removes a blocking third-party request).
- **Images/attachments**: `loading="lazy"` for any in-page image; attachment downloads are on-demand (`FileResponse`).
- **List performance**: the topics index is server-paginated when a user's topic count grows; specify Django pagination and render page controls. **UNVERIFIED** whether `topics` paginates today (it does not, per the view).
- **Network-failure recovery**: the preview island already aborts and reports; other islands degrade to a normal form submit when JS is absent (progressive enhancement).

---

## 9. Testing strategy

One toolchain, Python-first, so it slots into the existing `pytest` lane and CI.

### 9.1 Lanes

| Lane | Tool | Scope | Budget |
|---|---|---|---|
| Unit | `pytest` (exists) | template tag/context helpers, view context | <2 s each |
| Component (server) | Django test client (exists) | rendered HTML structure per component include | <2 s |
| Integration | Django test client (exists) | full journey: create → transition → attach → delete | <5 s |
| Authentication | Django test client (exists) | register/login/logout; anonymous users are redirected from protected routes; session is established and cleared | <2 s |
| Authorization | Django test client (exists) | a non-owner gets 404/403 on every object route; hidden buttons are re-checked server-side | <2 s |
| API integration | Django test client (exists) | the one JSON contract: `POST /preview/` returns `{"html": ...}` with sanitized HTML; 405 on a signed-in GET; 404 when `rich_editor` is off; 413 on oversize | <2 s |
| Real-time | **n/a** | there is no real-time layer; the preview island's contract is covered by the API-integration lane | — |
| Form validation | Django test client (exists) | policy-bounded upload rejection, Markdown render limits | <2 s |
| Accessibility | `axe` via headless browser | axe-core on every screen, light **and** dark | ~seconds |
| Responsive | Playwright viewports (320/768/1280) | layout does not break; touch targets present | ~seconds |
| Visual regression | Playwright screenshots | compare against `reference/screenshots/` baseline; new components get new baselines | ~seconds |
| End-to-end | Playwright | the two journeys in §7 | ~seconds |
| Performance | a deterministic budget script | CSS/JS byte budgets; no render-blocking third-party | <2 s |

Recommended a11y/e2e tooling, Python-first to avoid a second runtime: **Playwright (Python)** — [playwright.dev](https://playwright.dev/docs/intro) — with **`pytest-playwright`** and an axe integration (`axe-core` injected via Playwright). Vitest and Testing Library are the brief's suggestions; they apply to JS component unit tests, and Maarifa has almost no JS to unit-test — the one island is covered by an integration test at its JSON boundary. Add Vitest only if JS grows.

### 9.2 Measurable acceptance criteria

- axe-core: **0** critical and **0** serious violations on every screen, light and dark. Enforced in CI.
- Contrast: the token-contrast script asserts every text/background pair ≥ 4.5:1 and every UI pair ≥ 3:1; the script fails the build on regression.
- Responsive: no horizontal scroll at 320px; primary actions reachable within one screen at 320×568.
- Visual regression: ≤ a small, reviewed pixel-diff threshold on the `reference/screenshots/` set; any increase is explained in the PR.
- Keyboard: a scripted tab-order test reaches every interactive control on each screen; skip-link is first.
- Performance: CSS ≤ 48 KB, JS ≤ 20 KB, one font family, zero third-party render-blocking requests.
- Coverage: every new view path and template component has at least one test; the journey tests in §7 run end-to-end.

### 9.3 Where the tests live

Test modules stay beside the app that owns them (pytest picks up `test_*.py` per [pytest.ini](file:///home/codetitan/projects/Maarifa/pytest.ini)). The browser lane is marked (a new `browser` marker) so the fast gate lane stays <2 s, matching the repo's existing gate/eval split.

---

## 10. The implementation roadmap

Twelve phases, sequential. Each phase is independently shippable and leaves the test suite green. "Backend dependencies" lists only endpoints/read paths that **already exist**; any *new* backend need is flagged and routed to §11, never assumed.

> Naming: `F0–F12` are frontend phases. The brief's 12 steps map as: F0=assessment, F1=architecture, F2=initialization, F3=design system, F4=shared components, F5=auth/authz surfaces, F6=citizen app (learner shell), F7=reporting (topic capture), F8=authoring (entry + attachments), F9=tracking (lifecycle), F10=testing/QA, F11=performance + operator surfaces, F12=production.

### Phase F0 — Repository assessment and frontend requirements

- **Objective:** the ground truth in §1 and the direction in §3, agreed.
- **Prerequisites:** read access to the repo.
- **Tasks:** verify routes/models/read-paths against code (done, §1); record the brief mismatch and direction (done, §2); freeze the design direction (§3).
- **Files:** this document.
- **Backend dependencies:** none.
- **Technical note:** the two machine spaces rule applies — assessment is latent work and is frozen here into the deterministic deliverables (tokens list, phase plan) below.
- **Acceptance criteria:** §1 facts each trace to a file link; §11 decision list agreed.
- **Testing:** n/a (planning).
- **Definition of done:** this document approved.

### Phase F1 — Frontend architecture and conventions

- **Objective:** lock the architecture decisions and the folder structure so every later phase has one obvious home for its files.
- **Prerequsites:** F0 approved.
- **Tasks:** create the `theme` app skeleton; decide the asset-pipeline stance (no bundler; `ManifestStaticFilesStorage` yes/no — §11); write the conventions doc (class prefix `mf-`, component-include pattern, JS-island pattern); add `theme` to `INSTALLED_APPS`.
- **Files:** `theme/apps.py`, `theme/__init__.py`, `settings.py` (one-line `INSTALLED_APPS` addition — a config change, not backend logic; flag to Brian).
- **Backend dependencies:** none.
- **Technical explanation:** a Django app is the smallest unit that owns its own `static/`, `templates/`, tests, and deploy — the workspace "services-first" rule applied at app scale.
- **Acceptance criteria:** `python manage.py check` passes; `theme` static files are discoverable; no existing test changes behavior.
- **Testing:** `pytest` green; a smoke test that `theme/base.html` resolves.
- **DoD:** the app exists, is wired, and CI is green.

### Phase F2 — Project initialization (assets, fonts, icons, local Bootstrap, tooling)

- **Objective:** the shared asset pipeline every screen depends on.
- **Prerequisites:** F1.
- **Tasks:** add `tokens.css`/`base.css`/`components.css`/`utilities.css` (empty but `@layer`-declared); self-host Inter woff2 + `@font-face`; build `lucide-sprite.svg` with the first ~15 icons and an `icon.html` include; **vendor Bootstrap locally** (replace the CDN tag with a served copy — removes a render-blocking third-party request); add `djlint` as a template linter; add the Playwright + axe harness and a `browser` pytest marker; add the font preload.
- **Files:** `theme/static/theme/css/*`, `theme/static/theme/fonts/inter/*`, `theme/static/theme/icons/lucide-sprite.svg`, `theme/templates/theme/components/icon.html`, `theme/templates/theme/base.html`, `requirements*.txt` (dev tools), `pytest.ini` (marker), CI (a second job for the browser lane).
- **Backend dependencies:** `staticfiles` (exists).
- **Technical explanation:** Inter and Lucide self-hosted remove third-party origins and CDN blocking — both a privacy and a performance win, matching the brief's security and performance asks.
- **Acceptance criteria:** a test page renders an Inter heading, a Lucide icon, and a token-colored button; no request leaves the origin at first paint.
- **Testing:** CSS/JS byte-budget script; a render test for `icon.html`; axe smoke on the test page.
- **DoD:** assets served locally, CI green, budgets enforced.

### Phase F3 — Design system (tokens → base → components)

- **Objective:** the full token set (§5) and the base element layer.
- **Prerequisites:** F2.
- **Tasks:** implement every token block from §5.2–§5.4; implement `base.css` (reset, typography, links, form controls, focus ring, reduced-motion); implement `.mf-btn`, `.mf-field`, `.mf-alert`, `.mf-badge`, `.mf-card`, `.mf-table`, `.mf-modal`, `.mf-toast`, `.mf-skeleton`, `.mf-spinner`, `.mf-empty` in `components.css`; implement the dark token block (§5.13); add `theme/templates/theme/styleguide.html` — a living page rendering every token and component (the design system's own test fixture).
- **Files:** the four CSS files; the component CSS; `styleguide.html`.
- **Backend dependencies:** none.
- **Technical explanation:** `@layer` gives deterministic cascade order without `!important`; semantic tokens let the dark theme and future brand tweaks be one block. Doc: [MDN @layer](https://developer.mozilla.org/en-US/docs/Web/CSS/@layer).
- **Acceptance criteria:** the styleguide shows every token/component in both themes; all contrast pairs pass; axe reports 0 critical/serious on the styleguide.
- **Testing:** token-contrast script (fails build on regression); axe on the styleguide (light+dark); a component test per component include.
- **DoD:** styleguide complete, contrast + a11y tests green.

### Phase F4 — Shared components and the layout

- **Objective:** the app shell and reusable template components every page composes.
- **Prerequisites:** F3.
- **Tasks:** build `theme/base.html` (skip link, masthead `.mf-nav`, `main`, footer, messages block, current JS-island bootstrap); build components: `nav.html`, `footer.html`, `messages.html` (wires the installed-but-unrendered `django.contrib.messages`), `status_badge.html` (lifecycle states per §5.10), `card.html`, `empty_state.html`, `page_header.html`, `confirm.html` (a `<dialog>`-based destructive confirm); make the existing `learning_logs/base.html` extend `theme/base.html` (zero-risk migration per §5.14); extract the preview island JS into `theme/static/theme/js/editor.js`.
- **Files:** `theme/templates/theme/base.html`, `theme/templates/theme/components/*`, `theme/static/theme/js/{nav,toast,confirm,editor}.js`, `learning_logs/templates/learning_logs/base.html` (shrinks to an extend).
- **Backend dependencies:** `django.contrib.messages` (installed).
- **Technical explanation:** layering the new base over the old name means screens migrate one at a time; the messages block finally surfaces flash messages the framework already collects.
- **Acceptance criteria:** every existing page still renders through the new base with unchanged behavior; messages render as toasts/alerts; the skip link is first in tab order.
- **Testing:** existing 880 tests stay green; new component tests; axe on the app shell.
- **DoD:** shell + components shipped, no page regressions.

### Phase F5 — Authentication and authorization surfaces

- **Objective:** on-brand auth screens and permission-aware controls.
- **Prerequisites:** F4.
- **Tasks:** restyle login/register into the auth-card pattern; style inline errors and their `role="alert"` summary; style the logout button; add custom error templates `400/403/404/500` via `theme`; introduce a template helper/context so screens can call `feature_enabled`, `has`, and read `workflow_state` without importing Python into templates (a small custom template tag in `theme/templatetags/`, reading the existing `core.config` functions).
- **Files:** `accounts/templates/*`, `theme/templates/400..500.html`, `theme/templatetags/maarifa.py`.
- **Backend dependencies:** `core.config.feature_enabled`, `has`, `has_role` (exist).
- **Technical explanation:** a custom template tag is the idiomatic Django bridge from a template to a Python read path; it keeps the config engine as the single source of truth and avoids duplicating logic in templates. Docs: [Django custom template tags](https://docs.djangoproject.com/en/5.2/howto/custom-template-tags/).
- **Acceptance criteria:** auth screens pass axe; a permission-denied action returns 403/404 server-side and the button is absent client-side; error pages are on-brand.
- **Testing:** authorization tests (non-owner blocked); auth screen axe; tag unit tests.
- **DoD:** auth + authz surfaces shipped; authz enforced server-side.

### Phase F6 — Learner application shell (home + topics index)

- **Objective:** the home and topics screens from §6.1 and §6.4.
- **Prerequisites:** F5.
- **Tasks:** rebuild `index` on `.mf-hero`; rebuild `topics` with `.mf-page-header`, `.mf-toolbar`, the responsive table/card list, `.mf-badge`, and the `.mf-empty` state; add pagination (server-side) to the list; compute per-row entry count + last-updated in the list **view** (§11 confirms this view change).
- **Files:** `learning_logs/templates/learning_logs/{index,topics}.html`, `learning_logs/views.py` (context annotation only).
- **Backend dependencies:** `topics` view (exists); a view-side `annotate`/aggregate for counts (small backend touch — §11).
- **Acceptance criteria:** the list renders status, count, updated; empty state shown for a new user; responsive collapse works at `md`; pagination works.
- **Testing:** empty-state test; responsive screenshot; axe.
- **DoD:** both screens shipped with empty/loading/error designed.

### Phase F7 — Topic capture (create / edit / delete)

- **Objective:** the reporting-analog: create, rename, delete a topic (§6.6, §6.7).
- **Prerequisites:** F6.
- **Tasks:** apply `.mf-card` form layout to `new_topic`/`edit_topic`; style `delete_topic` as a `<dialog>`/confirm page; keep the invisible-label convention.
- **Files:** `new_topic.html`, `edit_topic.html`, `delete_topic.html`.
- **Backend dependencies:** `new_topic`, `edit_topic`, `delete_topic` (exist).
- **Acceptance criteria:** the a11y convention test still passes; the delete action is POST-only (GET shows a confirmation and changes nothing); forms validate inline.
- **Testing:** existing a11y tests + new component tests; journey test A begins here.
- **DoD:** capture screens shipped.

### Phase F8 — Entry authoring (Markdown, preview, attachments)

- **Objective:** the authoring surface from §6.8, including the flag-gated preview and attachments.
- **Prerequisites:** F7.
- **Tasks:** style `new_entry`/`edit_entry`; move the preview island to `theme/.../editor.js` and keep its abort/debounce/live-region behavior; style the attachment list and upload with the policy hint (`allowed_media_types` → `accept`, `max_upload_bytes` → hint text); style the inline policy-rejection alert; **decision:** keep the attachment re-render full-page (§4.1).
- **Files:** `new_entry.html`, `edit_entry.html`, `delete_entry.html`, `delete_attachment.html`, `topic.html` (attachment area), `theme/static/theme/js/editor.js`.
- **Backend dependencies:** `preview_markdown`, `upload_attachment`, `serve_attachment`, `delete_attachment`, `allowed_media_types`, `max_upload_bytes` (exist).
- **Acceptance criteria:** preview renders sanitized HTML; oversize → 413 message; disallowed type → inline message naming the policy; attachments download with original filename.
- **Testing:** preview contract test (JSON), policy-rejection tests, axe on the editor.
- **DoD:** authoring shipped, feature flags respected.

### Phase F9 — Lifecycle tracking (the resolution workflow)

- **Objective:** make Draft→In progress→Reviewing→Mastered visible and operable (§6.5, §7.1).
- **Prerequisites:** F8.
- **Tasks:** add the status badge to `topic` and to each entry; render the allowed transitions from `workflow_for(entity).allowed(current_state, policy=policy_for(user))`; add a POST handler that calls `core.config.transition(...)` and handles `TransitionNotAllowed` by showing the guard reason; show a minimal history from `AuditRecord` where available (**UNVERIFIED** that a read path/UI for audit exists — verify before promising it; §11).
- **Files:** `topic.html` (+ entry cards), a new transition view + URL (**backend change; §11 sign-off required**), `theme/templates/theme/components/status_badge.html`.
- **Backend dependencies:** `core.config.workflow_for`, `transition`, `policy_for` (exist as functions); **a view that calls `transition` does not exist and must be added** — this is the one place the roadmap needs a backend touch, and it is flagged.
- **Technical explanation:** the workflow engine is pure and already tested; the UI is a thin adapter over `allowed` (what may I do?) and `transition` (do it). Guards fail closed, so an unauthorised transition is denied server-side even if the button is somehow present.
- **Acceptance criteria:** a topic advances Draft→…→Mastered; Mastered has no outgoing action; a denied transition shows the reason and does not change state; an audit row is written on success.
- **Testing:** integration test walking every seeded transition; denial test; terminal-state test; axe on the controls.
- **DoD:** the lifecycle is operable end-to-end with server-side enforcement.

### Phase F10 — Testing and quality assurance

- **Objective:** the §9 strategy fully wired and enforced.
- **Prerequisites:** F3–F9.
- **Tasks:** finalize the axe lane, the responsive lane, the visual-regression baseline against `reference/screenshots/` (updating the baseline deliberately when the design changes), the byte-budget script, and the keyboard/skip-link test; wire all of it into CI as a second job alongside the existing lint+migrate+pytest job.
- **Files:** `tests/browser/*`, CI workflow, the budget script.
- **Backend dependencies:** none.
- **Acceptance criteria:** CI blocks on a11y/contrast/budget regressions; the visual baseline is current.
- **Testing:** the meta-test — deliberately break contrast on a branch and confirm CI fails.
- **DoD:** the quality gates are green and enforced.

### Phase F11 — Performance and operator surfaces

- **Objective:** the performance budget (§8.3) and the dark "operations" surface (Palantir influence).
- **Prerequisites:** F10.
- **Tasks:** enable fingerprinting (`ManifestStaticFilesStorage`) if agreed (§11); verify whitenoise caching headers; add `loading="lazy"` where images appear; add the dark theme toggle and persist it in `localStorage`; build any operator-oriented reading view (a denser topic/entry list) if Brian wants one.
- **Files:** `settings.py` (storage config, if agreed), `theme/static/theme/js/nav.js` (theme toggle), `theme/base.html`.
- **Backend dependencies:** none.
- **Acceptance criteria:** budgets met; dark theme passes contrast + axe; theme persists across navigation.
- **Testing:** budget script, dark-theme axe, a persistence test.
- **DoD:** performance and dark theme shipped and enforced.

### Phase F12 — Production deployment and hardening

- **Objective:** ship safely (§8.1).
- **Prerequisites:** F11.
- **Tasks:** add a CSP header (allow `self`; external JS islands so no inline scripts); confirm `SECURE_*`/HSTS in the production branch; verify static collection in the deploy (Scalingo `collectstatic`); restyle any remaining default Django pages; document the deploy checklist.
- **Files:** `settings.py` (CSP/middleware if added), deploy docs.
- **Backend dependencies:** none.
- **Acceptance criteria:** deployed build serves fingerprinted assets; CSP present; no console CSP violations; smoke journey passes on the deployed URL.
- **Testing:** a post-deploy smoke test of both journeys.
- **DoD:** shipped, hardened, documented.

---

## 11. Assumptions, missing requirements, and open decisions

### 11.1 Assumptions (verified where possible)

1. **Direction is UI-enhancement of the existing Django app.** Confirmed with Brian before planning (§2). Anything in this document that reads as React/SPA is explicitly rejected in §4.
2. **No REST API, no WebSockets.** Verified against `INSTALLED_APPS`, `urls.py`, and `settings.py`. All screens are full-page requests.
3. **The backend and database are unchanged**, except the two small, flagged touches below.
4. **The existing brand (forest green + sage) is kept**, with the brief's slate/teal/Inter/Lucide discipline absorbed (§3.2). Overridable.
5. **Node is not introduced.** A11y/e2e use Python Playwright. Verified feasible (Python-first toolchain in `requirements`).

### 11.2 Missing backend requirements (flagged, not invented)

These are the only places where the UI needs something the backend does not yet do. None are API endpoints; each is a candidate view/config change that needs Brian's decision because the brief says "do not modify the backend".

1. **A transition view/endpoint.** No view calls `core.config.transition`. The lifecycle UI (F9) cannot move a topic or entry without one. **Options:** (a) add a small POST-only view in `learning_logs` that calls `transition` (recommended — smallest change, keeps the engine as the write path); (b) defer the lifecycle UI entirely until a release that adds it; (c) do transitions only in Django admin for now (poor UX). **Decision needed.**
2. **List aggregates for the topics index.** Entry count and last-updated per topic need a view-side `annotate`. This is a read-only view change, not a schema change. **Decision needed (confirm no objection).**
3. **Search.** The brief lists a search/filter bar; there is no search backend in V1.1 (search is a later release in `new_plan.md`). The toolbar ships without a working search until then. **Assumption recorded; no endpoint invented.**
4. **Audit visibility.** A lifecycle history panel would read `AuditRecord`. **UNVERIFIED** whether a read path/UI for audit rows exists; verify in F9 before promising history.
5. **`INSTALLED_APPS` + `settings.py` additions** for the `theme` app and optional static-files storage. Config-only, but explicitly called out because the brief said "do not modify the backend".

### 11.3 Open decisions (need Brian)

| # | Decision | Recommendation |
|---|---|---|
| D1 | Palette reconciliation (keep forest/sage vs adopt navy/slate/teal) | Keep forest root, add slate structure + teal accent (§3.2) |
| D2 | Move Bootstrap off CDN to a locally served copy | Yes — removes a render-blocking third-party request |
| D3 | Adopt `ManifestStaticFilesStorage` (hashed assets) | Yes — better caching; needs `collectstatic` discipline |
| D4 | HTMX for partial updates | Defer; F8 kept the attachment re-render full-page because the upload is infrequent and server validation already returns its inline state |
| D5 | The transition view (11.2 #1) | Add the small POST view (F9) |
| D6 | Inter as the typeface (vs Bootstrap's system stack) | Yes — brand decision, self-hosted |
| D7 | Dark theme scope (everywhere vs reading/operator surfaces only) | Reading + operator surfaces first, expand later |

---

## 12. Verification log

Three passes were required: (a) every codebase claim checked against the file, (b) every shipped example/documentation link checked, (c) a cold critic read of this document against the brief and the repo.

### 12.1 Codebase claims (pass a)

| Claim | Evidence |
|---|---|
| Django 5.2.19, Python 3.14 | `requirements.txt`; `.github/workflows/ci.yml` |
| Apps: core, learning_logs, accounts, django_bootstrap5 + Django defaults | `ll_project/settings.py` `INSTALLED_APPS` |
| No REST, no Channels | `ll_project/urls.py`, `settings.py`, `learning_logs/urls.py` (no DRF, no `channels`) |
| Routes table (§1.5) | `learning_logs/urls.py` |
| Workflow states/transitions | `core/migrations/0007_seed_workflows.py` |
| Roles/permissions | `core/migrations/0009_seed_rbac.py` |
| Feature flags (6, off) | `core/migrations/0005_seed_feature_flags.py` |
| Notification templates (inactive) | `core/migrations/0011_seed_notifications_schedules.py` |
| Read-path functions (`settings`, `feature_enabled`, `workflow_for`, `transition`, `has`, `render_markdown`, `allowed_media_types`, `max_upload_bytes`) | `core/config.py` |
| Request id middleware | `core/middleware.py` |
| Design baseline (stock Bootstrap 5.3.8, blue primary) | `reference/screenshots/capture-manifest.json` |
| Only custom CSS = `maarifa.css` (3 vars + hero) | `learning_logs/static/learning_logs/maarifa.css` |
| Only JS = the preview island | `learning_logs/templates/learning_logs/_markdown_editor.html` |
| Invisible-label a11y convention | `learning_logs/tests/test_accessibility.py` |
| `messages` installed but unrendered | `settings.py` (`django.contrib.messages`); no `{% messages %}` in templates |
| Attachment policy read path | `core/config.py` (`allowed_media_types`, `max_upload_bytes`) |

### 12.2 Documentation links (pass b)

Every external link in this document was opened on **2026-12-08** and its title read (fetched directly where possible; via web search where the host blocks crawlers). Status:

| Link | Status |
|---|---|
| [react.dev/learn](https://react.dev/learn) | OK — "React documentation" intro |
| [typescriptlang.org/docs](https://www.typescriptlang.org/docs/) | OK — TypeScript handbook index |
| [vite.dev/guide](https://vite.dev/guide/) | OK — Vite "Overview" |
| [tailwindcss.com/docs](https://tailwindcss.com/docs) | OK — Tailwind docs |
| [ui.shadcn.com/docs](https://ui.shadcn.com/docs) | EXISTENCE CONFIRMED via search ("Introduction - shadcn/ui"); direct fetch blocked by the site's bot protection |
| [tanstack.com/query…](https://tanstack.com/query/latest/docs/framework/react/overview) | OK — TanStack Query overview |
| [zustand.docs.pmnd.rs…](https://zustand.docs.pmnd.rs/getting-started/introduction) | OK — Zustand introduction |
| [reactrouter.com](https://reactrouter.com/) | OK — React Router (v8) |
| [tanstack.com/router](https://tanstack.com/router) | OK — TanStack Router |
| [react-hook-form.com](https://react-hook-form.com/) | OK |
| [zod.dev](https://zod.dev/) | OK — Zod introduction |
| [lucide.dev](https://lucide.dev/) | OK — Lucide (v1.88.0) |
| [playwright.dev/docs/intro](https://playwright.dev/docs/intro) | OK |
| [vitest.dev/guide](https://vitest.dev/guide/) | OK |
| [testing-library.com…](https://testing-library.com/docs/react-testing-library/intro/) | OK |
| [Django templates](https://docs.djangoproject.com/en/5.2/topics/templates/) | OK |
| [Django custom template tags](https://docs.djangoproject.com/en/5.2/howto/custom-template-tags/) | OK |
| [Django forms validation](https://docs.djangoproject.com/en/5.2/ref/forms/validation/) | OK |
| [MDN custom properties](https://developer.mozilla.org/en-US/docs/Web/CSS/Using_CSS_custom_properties) | OK |
| [MDN @layer](https://developer.mozilla.org/en-US/docs/Web/CSS/@layer) | OK |
| [MDN AbortController](https://developer.mozilla.org/en-US/docs/Web/API/AbortController) | OK |
| [MDN @font-face](https://developer.mozilla.org/en-US/docs/Web/CSS/@font-face) | OK |
| [MDN SVG use](https://developer.mozilla.org/en-US/docs/Web/SVG/Element/use) | OK |
| [MDN dialog](https://developer.mozilla.org/en-US/docs/Web/HTML/Element/dialog) | OK |
| [MDN CSP](https://developer.mozilla.org/en-US/docs/Web/HTTP/CSP) | OK — MDN now serves this at `/Web/HTTP/Guides/CSP`; the cited path redirects |
| [W3C WCAG 2.2](https://www.w3.org/TR/WCAG22/) | EXISTENCE CONFIRMED via search ("Web Content Accessibility Guidelines (WCAG) 2.2"); direct fetch returns the W3C bot-check page |
| [WAI-ARIA APG live regions](https://www.w3.org/WAI/ARIA/apg/practices/live-regions/) | NOT DIRECTLY FETCHED — w3.org blocks the crawler (same bot wall); the URL is the standard ARIA Authoring Practices live-regions path |

One claim stays open: the WAI-ARIA APG live-regions URL was not opened end to end. Everything else was fetched and read, or confirmed to exist by search where the host blocks automated fetches. Re-check any link when the phase that cites it begins.

### 12.3 What is explicitly **not** verified

- Whether a CSP header is set today (assumed not).
- Whether `topics` paginates today (source says it does not).
- Whether `ManifestStaticFilesStorage` is configured (assumed not).
- Whether any read path for `AuditRecord` exists (unknown; verify in F9).
- The exact Inter subset size and the final icon count (decided in F2).

### 12.4 Cold-critic pass (pass c)

Per the workspace fan-out rule, a large deliverable gets a separate critic. A cold critic sub-agent (no part in writing this document) read this file plus the repo and returned a verdict. **Result: FAIL on first read; defects fixed; re-verified against code.** Findings and resolution:

| Critic finding | Evidence it was real | Resolution in this document |
|---|---|---|
| `preview_markdown` described as "POST JSON" | [views.py](file:///home/codetitan/projects/Maarifa/learning_logs/views.py#L259-L264) reads `request.POST.get(...)`; the island sends `URLSearchParams` | Corrected in §1.5 and §6.8 to "form-encoded body, JSON response" |
| delete routes labelled "POST-only" | [views.py](file:///home/codetitan/projects/Maarifa/learning_logs/views.py#L193-L209) handles GET (confirm) and POST (delete) | Corrected in §1.5, §6.5, §6.7 to "GET confirms, POST deletes" |
| `core/...` described as having an admin surface | [core/urls.py](file:///home/codetitan/projects/Maarifa/core/urls.py#L10) is `urlpatterns = []` | Corrected in §1.5: core mounts an empty URLconf |
| TypeScript, Vite, shadcn/ui name-dropped, not evaluated | brief requires each evaluated | Each now individually evaluated with reasoning and doc links (§4.1) |
| Educational "why" thin | brief explicitly requires the six-part explanation | Added §4.8 "Why these choices — the teaching" |
| No distinct Authentication or API-integration test lane | brief lists both | Split into distinct lanes (§9.1) |
| Some screens lacked a "user" field; "dashboard" referenced but unspecified | brief requires the field per screen | Added `User` lines (§6.2, §6.3, §6.5–§6.9); dashboard reconciled (§2 mapping) |
| "changes no backend" overstated | §11.2 lists real view/config touches | Softened in §1.8 and §2 to "no schema/API change; small view/config touches flagged in §11.2" |

**Status: PASS after fixes.** Remaining UNVERIFIED items are listed in §12.3 and are deliberately left open until the phase that needs them.

### 12.5 How to keep this document honest

Every claim in this file about the codebase traces to a `file:///` link. When the code changes, the claim is re-checked, not inherited. When a phase ships, its "Files and modules" list becomes the diff record. Anything a reader can copy (a command, a class name, a token value) is checked before it ships.
