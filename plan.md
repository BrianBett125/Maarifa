# Maarifa — Master Plan (`plan.md`)

**Status:** the single source of truth for building Maarifa from its current state to "god mode".
**Owner:** Brian Bett Kipkoech. **Executor:** a coding agent working phase by phase.
**Supersedes:** the old `plan.md` (the Chapter 18-20 replica plan), `new_plan.md` (78-phase evolution plan), `frontend.md` (frontend roadmap F0-F12) and `frontend_redesign.md` (forest-green redesign). Those files were deleted from the repo root; everything the agent needs from them is carried into this document.

> **North star.** A learner does not just record what they learned. They organize knowledge, measure understanding, find weak spots, and systematically build expertise.
> Every feature below serves that sentence. If a feature does not move a learner closer to "organized knowledge + measured understanding + systematic expertise", it does not ship.

## How this document is organized

| Section | What it is |
|---|---|
| 0 | Rules for the agent: the per-phase protocol, invariants, stop conditions |
| 1 | Vision and personas |
| 2 | The verified baseline: what already exists (carried from the deleted docs) |
| 3 | Architecture decisions (ADRs) |
| 4 | Frontend design system v2: forest-green, Vodafone-inspired layout, HTMX conventions |
| 5 | Phase conventions: the phase record and the contract block |
| 6-12 | **The phases**, in waves G0 to G6 (41 slices). Each slice is backend first, then frontend |
| 13 | Edge-case catalogue (referenced by ID from the phases) |
| 14 | Config catalogue: every `Setting`, `FeatureFlag` and workflow row |
| 15 | Test and eval strategy |
| 16 | Coverage matrix: nothing from the original 65-feature list is dropped |
| 17 | Open decisions |
| 18 | Status tracker (the agent updates this) |
| 19 | Kickoff prompt |

---

## 0. Rules for the agent

### 0.1 Operating protocol

1. **Read this whole document before changing anything.** Then inspect the repository and report its current state (G0.1 does this formally).
2. **Work one slice at a time, in order.** Slice IDs look like `G1.3`. Slices inside a wave are sequential unless the slice says "parallel-safe".
3. **Every slice is backend first, then frontend, then a joint acceptance check:**
   1. **B (backend):** models, migrations, services, tasks, views, permissions, tests. Ends with a **Contract block** (section 5.2) committed in the slice's notes. The frontend half builds against the contract and never guesses.
   2. **F (frontend):** templates, HTMX fragments, CSS/JS, accessibility, responsive checks. May not add a new backend endpoint or schema. If it needs one, stop and amend the contract (go back to B).
   3. **Joint acceptance:** the acceptance checklist, the browser lane, and the edge cases named in the slice.
4. **Tests and evals ship in the same commit as the feature.** No feature merges without both its gate tests and its eval (section 15). No bug fix merges without a regression test.
5. **Print a triage block before starting a slice:** size, which test lanes run, files likely touched, branch name, edge cases in scope.
6. **Branch per slice:** `feat/G1.3-search`. Merge to `main` only when CI is green.
7. **Self-review before merge:** read your own diff cold, list what could break, check every invariant in 0.2, and rate it 1-10 honestly. Loop until you would defend it.
8. **After merging:** update the status tracker (section 18), update `README.md` where user-visible behavior, env vars, setup, or deploy changed, and write a short restart note (what to restart: web, worker, beat).
9. **Report format per slice:** commands run, results, files changed, known limitations, and any deviation from this plan.

### 0.1.1 Always-on visual direction

This direction applies to every development task that creates or changes a user-facing screen, page, component, layout, prototype, or visual asset, in every phase. Treat it as a standing requirement, not an optional redesign brief:

- **Always keep Maarifa's forest-green and sage visual identity across the entire application.** Use the shared tokens in `theme/static/theme/css/tokens.css` for every page, component, state, favicon, and browser theme color. Light mode uses forest green, sage, and green-tinted neutrals; dark mode uses pine and moss surfaces with readable green accents. Green success remains a separate semantic role. Use red only for danger/error states, never as the brand palette.
- **Always consult the [official Vodafone website](https://www.vodafone.com/) as a living reference for frontend structure and styling patterns.** Revisit it as the site evolves, and consistently adapt its clear hierarchy, bold typography, generous spacing, full-width content bands, prominent pill actions, rounded cards, navigation composition, and disciplined icon placement to Maarifa (section 4.2).
- **Borrow the Vodafone-style presentation, not Vodafone's colors or identity.** The reference informs layout and interaction only. Keep Maarifa's name, wordmark, Lucide icon set, and assets; do not use Vodafone red as a brand color, its logo, speech-mark icon, proprietary font, or other brand assets. Use Maarifa's existing icons with consistent size, stroke, labels, and accessible names.
- Fit each new feature into this shared visual system. Extend the design tokens or reusable components when needed instead of introducing a one-off visual style. Accessibility, responsive behavior, and the requirements of the feature still apply to every screen.

### 0.2 Invariants (never regress these)

| ID | Invariant |
|---|---|
| I-01 | **Owner-scoping on every query.** Every topic, entry and derived object is fetched through a queryset scoped to `request.user` (or to a space the user is a member of, once spaces exist). Hiding a button is UX, not security. Another user's object returns **404**, never 403, so existence is not leaked. |
| I-02 | **RBAC is additive.** `core.config.has(user, codename, space=...)` is checked in addition to ownership, never instead of it. No `is_staff`/`is_superuser` in domain code. |
| I-03 | **Config is data (P0).** Behavior an operator might change without a deploy lives in `Setting`, `FeatureFlag`, `WorkflowDefinition`, `Role/Permission` or `ScheduleConfig` rows, read through `core.config`. Section 14 applies the three-question test. |
| I-04 | **The server is the validator of record.** Client checks are friendliness only. Uploads go through `media.check_upload`; Markdown through the sanitizing pipeline. |
| I-05 | **User HTML is sanitized.** Entry Markdown is rendered server-side and sanitized with `nh3` before it reaches `body_html`. Never apply the `safe` template filter to user content unless it came out of that pipeline. |
| I-06 | **CSRF on every state-changing request**, including HTMX requests (header injected by a script, not inline). |
| I-07 | **State changes are POST.** Logout, delete, transition, toggle: never GET. |
| I-08 | **No fake data, no dead controls.** Do not render a metric, chart, button or menu that has no real data source or route behind it. |
| I-09 | **AI only through `services/llm`.** No view, model or template imports a model client. No AI call is ever on a save path (EC-22). |
| I-10 | **Every config write, auth event and workflow transition is audited** (`AuditRecord`, append-only, secrets redacted). |
| I-11 | **Secrets:** infrastructure secrets come from environment variables only. Tenant-level operational secrets are encrypted `is_secret` settings. Neither is ever logged or serialized to a client. |
| I-12 | **PostgreSQL and Redis in every environment.** No SQLite path. Migrations are generated locally, committed, and applied by the deploy hook; never run `makemigrations` on a server. |
| I-13 | **Accessibility floor: WCAG 2.2 AA.** 4.5:1 text contrast, visible focus, 44px touch targets, no meaning by color alone, reduced-motion respected, usable at 320px and 200% zoom. The existing contrast gate stays green. |
| I-14 | **Convention to preserve:** the topic and entry text fields carry an `aria-label` and no visible `<label>` (an existing accessibility test pins this). Change it only by updating that test deliberately in the same commit. |
| I-15 | **CSS cascade:** Bootstrap 5.3.x is vendored and imported into the lowest layer (`@layer bootstrap, tokens, base, components, utilities;`). Maarifa rules win without `!important`. |
| I-16 | **Progressive enhancement:** every action works as a normal form post/link without JavaScript. HTMX and islands only enhance. |
| I-17 | **No new datastore, no new framework** without an ADR. Prefer a maintained library over custom code (P4). Postgres is the workhorse. |
| I-18 | **User-facing strings use Django gettext** (`{% trans %}`, `gettext`) from G0 onward so the Swahili translation (G5.5) is a data task, not a refactor. |
| I-19 | **Feature flags hide, never delete.** Turning a flag off hides the UI and blocks the routes; stored data is untouched (EC-02). |
| I-20 | **Time:** store UTC, display in the user's time zone, compute "today" in the user's time zone (EC-12). |

### 0.3 Stop and ask (Confusion Protocol)

Stop and ask Brian before proceeding when:

- a slice would need a new dependency not named in this plan, a new datastore, or a stack change;
- the plan and the repository disagree and the right call is not obvious (report the disagreement; do not silently pick);
- a slice touches the AI hosting question (OD-1) before it is decided;
- an edge case in section 13 cannot be satisfied within the slice's scope;
- a migration would drop or rewrite user data without a tested round trip.

### 0.4 Definition of done

**A slice is done when:** acceptance checkboxes pass; gate tests and its eval are in the diff and green in CI; browser lane (axe, responsive) is green for new screens; the contract block matches the code; invariants hold; README and status tracker are updated; merged to `main`.

**A wave is done when:** every slice in it is done, the wave's measurable outcome is demonstrated, the full suite plus evals is green on a production-shaped stack, and every new page is verified at 320, 375, 768, 1280 and 1440 CSS px.

---

## 1. Vision and personas

Maarifa (Swahili: *knowledge*) is a private-by-default learning platform. It started as the Learning Log from *Python Crash Course* (3rd ed.) and is being grown into a knowledge platform: rich notes, search, tags and links, analytics, spaced repetition, structured paths, an AI layer, and eventually community.

**Personas**

| Persona | Needs | Shapes which features |
|---|---|---|
| **The self-taught learner** (bootcamp student, career switcher, university student in East Africa) | Capture notes fast, find them later, remember them, see progress. Often on a phone, sometimes on poor or metered connectivity. | Mobile-first UI, search, spaced repetition, offline PWA, data-light mode |
| **The power user** | Keyboard-first, bulk actions, import/export, links between notes, templates. | Command palette, shortcuts, backlinks, collections, API, Obsidian/Anki import |
| **The learner with goals** | Consistency and structure: roadmaps, deadlines, streaks, weekly reports. | Dashboard, heatmap, goals, roadmaps, reminders |
| **The operator** (Brian / an admin) | Change behavior without deploys, see health and cost, never lose data. | Config engine, flags, audit, observability, backups |

**Product principles**

1. **Private by default.** Sharing is explicit and revocable.
2. **Capture is instant; structure is optional.** Nothing blocks writing a note.
3. **Measured, not guessed.** Progress and retention come from recorded events, not vibes.
4. **Calm interface, dense where it helps.** Operational density on working surfaces, quiet everywhere else.
5. **Configuration is the spine.** Features arrive as flags and settings, dark-launchable and killable.

---

## 2. Verified baseline (carried forward)

> The superseded planning documents have been removed from the project baseline. **G0.1 verifies this section against the repository.** Where the code disagrees with the carried-forward description, the code wins and this section is amended. The dated evidence is in [`docs/reference-inventory.md`](docs/reference-inventory.md).

### 2.1 Stack

| Layer | Technology |
|---|---|
| Language / framework | Python 3.14, Django 5.2 LTS |
| Database | PostgreSQL via `DATABASE_URL`; local Compose uses PostgreSQL 17 with the `pgvector` extension. Deployment providers are selected outside the application. |
| Cache / broker | Redis via `REDIS_URL` (Django `RedisCache`); Celery uses `CELERY_BROKER_URL` or falls back to `REDIS_URL`. Local Compose uses Redis 7. |
| Background work | Celery worker + beat (schedule loaded from `ScheduleConfig` rows) |
| Media | `django-storages` + `boto3` (S3-compatible when `S3_*` env vars are set; local filesystem otherwise) |
| Secrets at rest | `cryptography` / Fernet via `SETTINGS_ENCRYPTION_KEY` |
| Markdown | `Markdown` + `nh3` (sanitize) + `Pygments` (server-side code highlighting) |
| Frontend | Django templates, custom design system in the `theme` app, vanilla ES-module islands, Bootstrap 5.3.8 vendored locally in the lowest cascade layer, self-hosted Inter, Lucide SVG sprite. No SPA, no bundler, no Node build. |
| Server | gunicorn + WhiteNoise (Scalingo); Vercel serverless branch exists |
| Tests / lint | `pytest` + `pytest-django` (PostgreSQL), `pytest-cov`, Playwright + axe (browser lane), `ruff`, `djlint` |
| CI | GitHub Actions: Ruff and template lint, localization, contrast and asset budgets, migration drift, offline AI contract regression, encrypted backup/restore verification, the full suite with a 95% coverage floor, and separate browser, responsive, and visual lanes. A protected manual-only workflow deploys the tested `main` commit to Scalingo. |

### 2.2 Apps

- `core/` : the configuration engine (see 2.4). Mounts an empty URLconf; admin-driven.
- `learning_logs/` : topics, entries, attachments, and every learner page.
- `accounts/` : registration and authentication (Django auth views).
- `theme/` : the design system. Owns tokens, CSS, JS islands, icons, fonts, component includes, `base.html`, a living `styleguide.html`, and the template tags that bridge templates to `core.config`. No models, no URLconf, no business logic.
- `ll_project/` : project settings, root URLconf, Celery app, health probes.

### 2.3 Domain model

```
User 1 ─── many Topic 1 ─── many Entry 1 ─── many Attachment
```

- `Topic`: `text`, `date_added`, `owner` FK, `workflow_state` FK (nullable; null means the workflow's initial state, Draft).
- `Entry`: `topic` FK, `body_markdown`, derived `body_html` (sanitized; refreshed when a save writes `body_markdown` through `core.config.render_markdown`), `date_added`, `updated_at`, `workflow_state` FK.
- `Attachment`: `entry` FK, `file` (UUID-named), `original_name`, `content_type`, `size`, SHA-256 `checksum`, `uploaded_at`. Owner-scoped storage; content-type allowlist; size limit from settings.

### 2.4 Configuration engine (`core`)

The project's headline principle: behavior is data. Public read path (`core.config`): `settings`, `feature_enabled`, `workflow_for`, `transition`, `has`, `has_role`, `policy_for`, `notification_template`, `render_notification`, `render_markdown`, `allowed_media_types`, `max_upload_bytes`.

| Model family | Purpose |
|---|---|
| `Setting` | Typed (`str,int,float,bool,json,duration,cron`), scoped (`user > space > global`), cached in Redis, `is_secret` rows Fernet-encrypted. Bad stored values fall back to the default and audit. |
| `FeatureFlag` | `enabled` + `rollout` JSON (`percentage`, `roles`, `users`, `spaces`, `not_before`, `not_after`). Deterministic per-user bucketing. |
| `WorkflowDefinition / State / Transition` | Declarative state machines with data guards naming permissions. Seeds: `topic` and `entry`, states **Draft (initial) → In progress → Reviewing → Mastered (terminal)**; transitions **Start**, **Submit for review**, **Send back**, **Master**. |
| `Permission / Role / RoleAssignment` | RBAC as data. Seeded roles `owner, editor, viewer, moderator`; permissions `topic.publish, topic.edit, topic.delete, entry.create, entry.edit, entry.delete, space.moderate`. |
| `NotificationTemplate`, `ScheduleConfig` | Message wording and beat cadence as rows (seeded inactive/disabled). |
| `AuditRecord` | Append-only (no update/delete path). `actor, action, target, before, after, request_id`. The request id is bound by middleware and echoed as `X-Request-ID`. |

Seeded feature flags (all off by default): `rich_editor`, `attachments`, `bookmarks`, `internal_links`, `collections`, `version_history`. G1.2 wires `version_history` to history, version, diff, restore, pin, and entry-list controls.

Seeded settings: `media.max_upload_mb`, `search.page_size`, `search.snippet_length`, `editor.markdown_flavor`, and `media.allowed_types`. They are introduced by separate migrations: `media.allowed_types` and `editor.markdown_flavor` were added after the initial settings seeds.

### 2.5 Routes that exist

| Name | Path | Auth | Notes |
|---|---|---|---|
| `index` | `/` | public | landing page |
| `topics` | `/topics/` | login | owner-scoped list, server-side sort and pagination, entry count + last activity annotated |
| `topic` | `/topics/<id>/` | login | owner-scoped detail, lifecycle badges and transition controls |
| `transition_workflow` | `/workflow/<entity>/<object_id>/` | login | `require_POST`, calls `core.config.transition`; denials return the engine's reason and audit |
| `new_topic`, `edit_topic`, `delete_topic` | `/new_topic/`, `/edit_topic/<id>/`, `/delete_topic/<id>/` | login | delete: GET confirms, POST deletes |
| `new_entry`, `edit_entry`, `delete_entry` | `/new_entry/<topic_id>/`, `/edit_entry/<id>/`, `/delete_entry/<id>/` | login | same pattern |
| `preview_markdown` | `/preview/` | login + `rich_editor` | `require_POST`, form-encoded in, JSON `{"html": ...}` out, 413 on oversize |
| `upload_attachment` | `/upload_attachment/<entry_id>/` | login + `attachments` | multipart POST |
| `serve_attachment` | `/serve_attachment/<id>/` | login | `FileResponse` with the original filename |
| `delete_attachment` | `/delete_attachment/<id>/` | login + `attachments` | POST |
| `accounts/...` | Django auth URLs + register | mixed | already-signed-in users are redirected from login/register |
| `admin/` | Django admin | staff | |

There is **no REST API, no JSON API beyond the preview, and no WebSocket layer** today.

### 2.6 Design system (shipped)

- Forest-green identity. Tokens in `theme/static/theme/css/tokens.css` (the single source of truth); `base.css`, `components.css`, `utilities.css`; `mf-` component classes (`.mf-btn`, `.mf-field`, `.mf-alert`, `.mf-badge`, `.mf-card`, `.mf-table`, `.mf-modal`, `.mf-toast`, `.mf-empty`, `.mf-page-header`).
- Token values (light / dark):

| Token | Light | Dark |
|---|---|---|
| Brand / hover | `#1B4332` / `#163B2C` | `#245236` / `#2E6643` |
| Link / accent | `#1B4332` / `#236B45` | `#9CD1A4` / `#87C792` |
| Accent soft | `#E8F2EA` | `#1B3523` |
| Text / secondary text | `#17221A` / `#526358` | `#E4EFE5` / `#C3D0C5` |
| Canvas | `#F5F8F4` | `#0B1710` |
| Surface | `#FFFFFF` | `#122219` |
| Sunken surface | `#EDF3ED` | `#0E1B13` |
| Border | `#DCE6DC` | `#263B2E` |
| Sage | `#C5D7AD` | `#BAD5AE` |

- Lifecycle colors: Draft = neutral, In progress = info (forest green), Reviewing = warning, Mastered = success. Always shown with the state name as text.
- Authenticated shell: fixed desktop navigation rail with only real destinations, compact context header, responsive drawer (backdrop, Escape, focus return, no-JS fallback). Public/auth pages use a slim top nav.
- JS islands (vanilla ES modules): `nav.js`, `toast.js`, `confirm.js`, `editor.js` (live Markdown preview: debounce, `AbortController`, scope-safe CSRF lookup, ARIA live region).
- Existing quality gates: contrast gate (22 foreground/background pairs evaluated in each theme, 44 evaluations total), asset budgets (authored CSS ≤ 61,440 bytes; authored JS ≤ 20,480 bytes), template lint, axe, responsive checks (320/375/768/1280 for the home and topics surfaces; other flows use their own viewport sets), and six F10 visual snapshots under `reference/screenshots/f10/`. Fresh measurements on 2026-12-15: 55,300 CSS bytes and 10,014 JS bytes.

### 2.7 Deployment (existing)

`Procfile` defines web, Celery worker, beat, and postdeploy processes; `bin/post_deploy.sh` runs migrations. `vercel.json` configures a WSGI function and a build command for migrations and static collection; it does not define worker or beat processes. The app accepts infrastructure through environment variables including `DJANGO_SECRET_KEY`, `SETTINGS_ENCRYPTION_KEY`, `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS`, `DATABASE_URL`, `REDIS_URL`, `CELERY_BROKER_URL`, `S3_*`, `VERCEL`, and `STACK`. Scalingo is the selected primary deployment target (ADR-05); the repository also contains a Vercel demo/preview path. The source does not establish which hosted database or Redis provider backs a given deployment.

### 2.8 Known gaps and inconsistencies to fix in G0

1. Status drift: the README project-status table, this baseline, and the code may disagree. G0.1 reconciles them.
2. Scalingo is the production target; Vercel is demo/preview only. Its checked-in configuration runs the Django WSGI function and does not start the Celery worker or beat, so it cannot provide the background processing expected by later waves (ADR-05).
3. No manual tags, no trash/soft delete, no search, no entry-level pagination, no optimistic locking, no preferences page, no import/export.
4. Entries have no conflict protection (two tabs can silently overwrite each other).
5. The older frontend roadmap deferred HTMX, while this plan's ADR-02 adopts it for later slices. ADR-02 is the current decision.
6. The prior planning documents overlapped and contradicted each other. This plan supersedes them; the code still contains historical implementation comments that cite the removed roadmaps.

---
## 3. Architecture decisions (ADRs)

Each ADR is final unless Brian overrides it in section 17. The agent records any deviation as a new ADR in `docs/adr/`.

| ID | Decision | Why | Rejected |
|---|---|---|---|
| ADR-01 | **Stay a server-rendered Django monolith.** Apps: `core`, `learning_logs`, `accounts`, `theme`, plus `search`, `analytics`, `productivity`, `assessment`, `paths`, `community`. Only `services/llm` and `services/notifications` are separate deployables. | Works, is tested, matches the no-SPA posture, and keeps the project operable by one developer. | React SPA (needs a second backend), microservices explosion |
| ADR-02 | **Adopt HTMX** (vendored, pinned) with `django-htmx` for `request.htmx`. Fragments are server-rendered partials. | God mode needs partial updates (search-as-you-type, review flow, tag editing, inline toggles) without a client framework. HTMX is HTML attributes, which suits a developer who is not a frontend specialist. | React/Vue, Alpine (a second mental model), Stimulus |
| ADR-03 | **No Node build, no bundler, no Tailwind.** Plain CSS tokens + `@layer`, vanilla ES-module islands, vendored third-party assets with pinned versions in `theme/assets.lock.json`. | Zero toolchain, deterministic, already working. | Vite/Webpack/esbuild, Tailwind, Sass |
| ADR-04 | **Search = PostgreSQL full-text (`tsvector`, GIN) with the `simple` config plus `pg_trgm`** for fuzzy and prefix matching. | Postgres has no Swahili stemmer; `simple` + trigram handles English and Swahili acceptably with no new service. Revisit only on measured latency. | Meilisearch/OpenSearch |
| ADR-05 | **Primary deploy target is a worker-capable host (Scalingo, which the repo already supports).** Vercel stays a demo/preview branch only. Uploads go **directly to object storage via presigned URLs** and are confirmed by a callback. | Celery worker/beat are required from G1 onward and cannot run on Vercel Functions; serverless body limits break uploads. | Running workers on Vercel, proxying big uploads through Django |
| ADR-06 | **Soft delete** (`deleted_at`) for topics and entries, with a trash view, undo, and a purge task. Hard delete only via purge or explicit "delete forever". | Prevents data loss, and makes deletion safe for links, collections, lessons and cards that reference content (EC-03). | Hard delete with cascades |
| ADR-07 | **Optimistic locking** (`Entry.version` integer) plus client-side draft autosave. | Two tabs or devices must not silently overwrite each other; sessions expire mid-write (EC-05, EC-06). | Last-write-wins, real-time collaborative editing (a non-goal) |
| ADR-08 | **Retention before AI.** Wave order: G0 stabilize, G1 knowledge core, G2 insights, **G3 retention**, **G4 AI**, G5 platform, G6 community. | Flashcards, spaced repetition and roadmaps are deterministic, free, high-value, and independent of the AI hosting decision. AI then generates onto an existing engine. | The original order (AI before retention) |
| ADR-09 | **AI goes through one gateway (`services/llm`)** with a versioned contract, caching, quotas, prompt versioning and audit. The provider adapter is swappable. The hosting decision (OD-1) gates G4.1 only. A hosted API is used only with Brian's explicit approval. | One choke point for cost, safety, and audit; keeps the rest of the app provider-agnostic. | Calling models from views |
| ADR-10 | **Server-rendered charts and visuals** (inline SVG templates for heatmap, ring, sparkline, bar). A small maintained JS chart library only if a required chart cannot be drawn in SVG (OD-4). | Zero dependency, accessible (titles/descs, table fallback), and fast. | Heavy chart frameworks |
| ADR-11 | **i18n from day one** with Django gettext (I-18); Swahili translation lands in G5.5. | Maarifa is a Swahili name with an East African audience; retrofitting strings is expensive. | English-only |
| ADR-12 | **Config-first (P0) with a guardrail.** A value becomes data if an operator might change it without a deploy, or it varies by scope, or it defines a workflow. Structural things (FK `on_delete`, schema, HTTP methods) stay code. Infrastructure values stay env vars. | The difference between a configurable platform and an unmaintainable one. | A general rules engine; hardcoding |
| ADR-13 | **Contracts at every boundary.** JSON Schema under `contracts/<service>/v1/` for service boundaries; a human contract block per slice for the web layer (section 5.2). | The agent builds the frontend against a spec, not by reading backend code. | Implicit coupling |
| ADR-14 | **REST API arrives in G5.1 (DRF + OpenAPI)** and reuses the same `has()` and ownership checks as the web UI. Before then there is no public API. | Avoids building two surfaces early. | An API-first rewrite |
| ADR-15 | **Monetization is out of scope.** If it is ever wanted (for example M-Pesa/Paystack), it is a separate plan. | Keeps the platform focused on learning outcomes. | Payments now |
| ADR-21 | **Use django-allauth for OAuth, MFA, and user sessions.** Keep OAuth credentials deployment-wide; require verified matching emails before linking; enforce MFA by configured account roles. | One maintained library covers the shared sign-in flow and security screens, while provider credentials remain available before authentication and tenant selection. | Custom OAuth/MFA/session stack; tenant credentials without a pre-login tenant boundary. |

---

## 4. Frontend design system v2

The visual direction is **a calm, high-trust learning workspace in forest green, using Vodafone-inspired structure and styling**. Both themes use Maarifa's forest-green and sage palette with green-tinted neutral surfaces. Dark mode uses deep pine backgrounds and moss-green surfaces. Vodafone is a continuing reference for hierarchy, typography, whitespace, page bands, pill actions, cards, navigation, and icon placement. Its red palette and brand assets are never used; semantic danger and error states keep their own red role.

### 4.1 Design laws

1. **One system, everywhere.** Every screen is assembled from tokens and components. A page that looks different is a bug.
2. **Dense where it helps, calm elsewhere.** Lists, tables and the review/editor surfaces are information-dense. Everything around them is quiet.
3. **The interface explains itself.** Empty, loading, error and permission-denied states are designed, never blank.
4. **Status is always visible.** Lifecycle state, due counts, streaks and progress are shown as text plus shape, never color alone.
5. **Keyboard first, thumb friendly.** Everything is reachable by keyboard; primary mobile actions sit within thumb reach.

### 4.2 Vodafone-inspired layout patterns (in forest green)

| Pattern | How it appears in Maarifa |
|---|---|
| **Full-bleed brand hero** | Public home: a forest-green panel, two columns on desktop (bold headline, one-sentence subcopy, two pill CTAs on the left; a CSS-built "entry card + progress ring" illustration on the right). Inverse/onbrand buttons only (`.mf-btn--inverse`, `.mf-btn--onbrand`). |
| **Top bar + clear primary CTA** | Public pages: logo, 3-4 real links (Features, How it works, Log in), one filled pill "Get started". Sticky, with a bottom border on scroll. |
| **Feature tile grid** | A 3x2 grid of cards: Lucide icon, bold title, one sentence. Only features that are live (I-08). |
| **Alternating deep-dive sections** | Text + product-style illustration, alternating sides, built from real components (not screenshots of fake data). |
| **How it works in 3 steps** | Numbered steps with large numerals. |
| **CTA band** | Full-width brand band before the footer. |
| **Column footer** | Product, Learn, Account, Legal columns; only real routes. |
| **Large, bold type; generous whitespace** | Page titles `3xl`-`4xl`, section titles `xl`-`2xl`, body `base`; at most four type steps per page. |
| **Rounded cards, soft elevation** | `.mf-card` radius `lg`; three elevation levels only. |
| **Left rail inside the app** | Fixed rail on desktop, drawer on tablet/mobile (already shipped), extended with new destinations as features go live. |
| **Command palette (the signature interaction)** | `Cmd/Ctrl+K` opens a search-and-actions dialog anywhere in the app (G1.3). |

### 4.3 App shell v2

- **Rail destinations (appear only when their feature flag is on and the route exists):** Dashboard, Topics, Search (opens palette), Review (badge with due-card count), Paths, Collections, Bookmarks, Trash, Settings. Logout is a POST button. Active route is marked with `aria-current="page"`.
- **Context header:** breadcrumbs, page title, page-level actions on the right, palette trigger (shows the shortcut).
- **Mobile:** drawer plus a sticky bottom action bar on key screens (for example "New entry" on a topic). No horizontal scroll at 320px.
- **Toasts** for Django messages and HTMX results; **inline alerts** for form errors; error summary with `role="alert"` and focus moved to it on failed submit.

### 4.4 Component inventory

**Existing (keep, extend only through tokens):** `.mf-btn` (+ `--primary --accent --secondary --ghost --danger --inverse --onbrand`, `--sm`), `.mf-field`, `.mf-alert`, `.mf-badge`, `.mf-card`, `.mf-table` (collapses to cards under `md`), `.mf-modal` (native `<dialog>`), `.mf-toast`, `.mf-empty`, `.mf-page-header`, `.mf-skeleton`, `.mf-spinner`.

**New components (added by the slice that first needs them; each gets a styleguide sample, a test, and an axe check):**

| Component | First needed in | Notes |
|---|---|---|
| `.mf-chip` / tag input | G0.4 | removable chips, keyboard add/remove, suggestions list |
| `.mf-toolbar` / filter bar | G0.2 | search box, sort, filters, active-filter chips, "clear all" |
| `.mf-pagination` | G0.2 | real links, `aria-current`, `hx-push-url` |
| `.mf-menu` (dropdown) | G0.3 | native `<details>`/popover with keyboard support |
| `.mf-tabs` | G1.2 | real links/`role=tablist`, no-JS fallback |
| `.mf-palette` (command palette) | G1.3 | `<dialog>`, listbox semantics, `aria-activedescendant` |
| `.mf-stat` tile | G2.2 | number + label + delta, text alternative |
| `.mf-heatmap` | G2.2 | SVG, tooltip text, table fallback |
| `.mf-ring` (progress ring) | G2.2 | SVG with text value |
| `.mf-sparkline` / bar | G2.2 | SVG, `<title>`, `<desc>` |
| `.mf-timeline` | G2.3 | milestones/streak history |
| `.mf-accordion` | G3.1 | `<details>`; modules and lessons |
| `.mf-card--flash` | G3.4 | flashcard flip (no motion under reduced-motion) |
| `.mf-quiz` | G3.6 | question, options, feedback |
| `.mf-split` | G1.6 | editor/preview split that stacks under `lg` |
| `.mf-avatar` | G6.1 | initials only; no external images |

### 4.5 HTMX conventions (binding for every slice)

1. **Vendor and pin.** HTMX lives in `theme/static/theme/vendor/htmx/` with its version and checksum in `theme/assets.lock.json`. Vendored libraries are excluded from the authored-JS budget (like Bootstrap), but listed.
2. **One URL, two renderings.** A view returns a full page normally and only the fragment when `request.htmx` is true. Fragment templates are named `_<name>.html` (leading underscore) in the owning app's `templates/<app>/fragments/`. Responses carry `Vary: HX-Request`.
3. **Progressive enhancement (I-16).** Every HTMX control is a real `<a>` or `<form>` that works without JS; `hx-*` attributes only upgrade it.
4. **CSRF (I-06).** A `<meta name="csrf-token">` in `<head>` and a tiny listener in `main.js` that adds `X-CSRFToken` on `htmx:configRequest`. No inline scripts (keeps a strict CSP possible).
5. **History.** List filters, sort and page use `hx-push-url="true"` so back/forward and shared links work. Query-string handling stays server-side.
6. **Errors.** Validation failures return the form fragment with status 422 and `HX-Retarget`/`HX-Reswap` set so the form re-renders in place with inline errors. 403/404/5xx during an HTMX request trigger an `HX-Trigger` event that `toast.js` shows; boosted full navigations get the themed error page.
7. **Loading.** Use `htmx-indicator`; `.htmx-request` styles show spinners or skeletons; never block the page.
8. **Accessibility after a swap.** Swapped regions that change meaning sit inside `aria-live="polite"` containers or move focus to a `[data-autofocus]` element via a small `htmx:afterSwap` handler. Focus is never lost to `<body>`.
9. **Idempotence and double-submit.** Buttons that mutate use `hx-disabled-elt="this"`. Server operations are idempotent where possible (EC-10).
10. **Tests.** Gate tests call views with `HTTP_HX_REQUEST="true"` and assert fragment-only output, `Vary`, status codes and headers. Browser tests cover the happy flow and the no-JS fallback.

### 4.6 CSS and JS budgets

- Authored CSS ≤ **90 KB** uncompressed, authored JS ≤ **58 KB** uncompressed (raised from 60 / 20 KB in G0.2; G2.1 records the 40 / 44 KB adjustment in ADR-16, G4.2 records 44 / 45 KB in ADR-19, and G5.3 records 45 / 58 KB in ADR-20 for offline persistence and conflict-safe sync). HTMX and Bootstrap are vendored and counted separately. One font family, `woff2`, preloaded. Zero third-party render-blocking requests. The budget script stays a blocking CI step.
- New CSS goes in `components.css` (or a sibling file per domain once it grows; keep `@layer components`). New component rules use tokens only, never raw values.
- Every new JS island is an ES module exporting `init(root)`, guards for a missing root, and is registered once from `main.js`.

### 4.7 Responsive, motion, theme

- Breakpoints align with Bootstrap: 576 / 768 / 992 / 1200 / 1400. Mobile-first.
- Verified widths for every new screen: 320, 375, 768, 1280, 1440.
- `prefers-reduced-motion` disables transitions, flip animations and counters.
- Dark theme is a first-class token set. A toggle (light / dark / system) is added in G0.6 and persisted per user (`Setting`, scope `user`) with a `localStorage` fallback for anonymous pages.
- Data-light mode (G5.3): a user preference that skips non-essential assets and prefetching.

### 4.8 Accessibility checklist for every new screen

Single `h1`; landmarks (`header`, `nav`, `main`, `footer`); labels or `aria-label` per I-14; error text linked with `aria-describedby` and `aria-invalid`; visible `:focus-visible`; status never by color alone; tables have `<caption>` and `<th scope>`; dialogs trap and restore focus; charts have text alternatives; live regions announce async results; axe reports zero critical and zero serious violations in light and dark.

---

## 5. Phase conventions

### 5.1 The phase record

Every slice in sections 6-12 uses this shape:

- **Objective:** the outcome in one sentence.
- **B (backend):** models, migrations, services, tasks, views, permissions.
- **Contract:** pointer to the contract block (full block written in the slice's notes using 5.2; key entries listed here).
- **F (frontend):** templates, fragments, components, behavior.
- **Config (P0):** `Setting` / flag / workflow rows introduced, or "none".
- **Edge cases:** IDs from section 13.
- **Acceptance:** measurable checkboxes.
- **Tests / evals:** which lane and what the eval scores.
- **Old ref:** the phase numbers from the previous plan, so nothing is dropped.

### 5.2 The contract block (template)

Backend finishes each slice by writing this, and the frontend half builds only against it:

```
### Contract: G<w>.<n> <name>
URLs:        name | method | path | auth | flag | permission codename
Context:     template -> variables (name: type, source)
Fragments:   fragment template -> URL that returns it -> swap target and mode
Forms:       form class -> fields -> validation errors shown where
Events:      HX-Trigger events emitted (name, payload) and who listens
Audit:       audit actions written
Config:      Setting keys / flags / workflows read
Errors:      status codes and what the UI shows for each
Perf:        query budget (max queries per request), p95 target
```

**Worked example (G0.3 Trash):**

```
### Contract: G0.3 Soft delete and trash
URLs:     trash            | GET  | /trash/                   | login | trash | -
          restore_topic    | POST | /trash/topic/<id>/restore/ | login | trash | topic.edit
          restore_entry    | POST | /trash/entry/<id>/restore/ | login | trash | entry.edit
          purge_item       | POST | /trash/<kind>/<id>/purge/  | login | trash | topic.delete / entry.delete
Context:  trash.html -> items: list[TrashItem(kind, id, title, deleted_at, days_left)], page_obj
Fragments:_trash_list.html <- GET /trash/ (HX) -> #trash-list innerHTML
Events:   item-restored {kind,id} -> toast "Restored"; item-purged {kind,id}
Audit:    soft_delete, restore, purge (target kind+id)
Config:   trash.retention_days (default 30), flag trash
Errors:   404 on another user's item; 409 if the parent topic is trashed (restore parent first)
Perf:     <= 6 queries per page
```

---
## 6. Wave G0: Stabilize and prepare (6 slices)

**Objective:** one trustworthy baseline, the HTMX foundation, and the data-safety features every later wave depends on (trash, tags, conflict protection, preferences).
**Measurable outcome:** the docs agree with the code; a topic list filters, sorts and pages without a full reload; a deleted topic can be undone; a note can be tagged; two tabs cannot silently overwrite each other; a user can set theme and time zone.

### G0.1 Baseline audit and consolidation

- **Objective:** make the repository, README and this plan tell the same truth.
- **B:**
  - Verify every claim in section 2 against the code. Write `docs/reference-inventory.md` (dated) listing what matched, what differed, and the corrections. Amend section 2 of this file.
  - Run the full suite and record the baseline: test count, coverage, CSS/JS bytes, contrast pairs, browser lanes.
  - **Fix every link to a deleted file.** The README docs gate (`tests/test_readme.py`) fails if the README links to a file that no longer exists (`new_plan.md`, `frontend.md`, `reference-inventory.md`, and possibly `theme/README.md` and `core/README.md` cross-links). Repoint them at `plan.md` / `docs/`. Check `.github/PULL_REQUEST_TEMPLATE.md` too.
  - Reconcile the README "Project Status" table with the status tracker in section 18; point the README roadmap at `plan.md`.
  - Create `docs/adr/` with one short file per ADR in section 3 (copy the table row, add date and status).
  - Confirm deployment story: Scalingo is primary (ADR-05); document Vercel as demo-only and note the worker/beat limitation in the README.
- **Contract:** none (no behavior change).
- **F:** confirm `styleguide.html` renders every shipped component in light and dark; capture fresh baseline screenshots if anything drifted.
- **Config:** none.
- **Edge cases:** none new.
- **Acceptance:**
  - [ ] Full suite, contrast gate, budget gate, browser lanes all green; numbers recorded.
  - [ ] `tests/test_readme.py` green; no link to a deleted file anywhere in the repo.
  - [ ] Section 2 of this file amended where the code disagreed.
  - [ ] ADR files exist.
- **Tests / evals:** gate only (docs gate, link check).
- **Old ref:** n/a (new).

### G0.2 HTMX foundation and the standard list

- **Objective:** one way to build filterable, sortable, paginated lists with partial updates, used by every later list.
- **B:**
  - Add `django-htmx` (middleware, `request.htmx`). Add `theme/htmx.py` with `render_page_or_fragment(request, page_template, fragment_template, context)` that sets `Vary: HX-Request`.
  - Add a `ListQuery` helper (in `theme/` or a small shared module) that parses `q`, `sort`, `dir`, `page`, `per_page`, `tag` from the query string and **whitelists** sort keys per view (EC-14). Out-of-range pages clamp to the last page; invalid values fall back to defaults silently.
  - Apply it to `topics` and to the entries list on `topic` (add entry pagination; stable ordering with an id tiebreak).
  - Settings: `ui.page_size` (default 20), `ui.page_size_max` (100).
- **Contract (key entries):** see the implementation contract below. `topics` accepts `q, sort, dir, page, per_page`; `topic` accepts `page, per_page` for entries. `tag` is parsed by the shared helper but not exposed until G0.4 supplies a real tag data source (I-08). Fragments return 200; 422 is reserved for form re-renders.
- **F:**
  - Vendor HTMX (pinned, checksum in `assets.lock.json`). `main.js` adds the CSRF header on `htmx:configRequest` and the `afterSwap` focus handler (4.5).
  - Components: `.mf-toolbar` (search, sort select, active-filter chips, "Clear"), `.mf-pagination`.
  - Convert the topics list to HTMX with `hx-push-url`; entries list likewise. No-JS fallback is plain links/forms.
  - Raise the CSS/JS budgets (4.6) and record it in `docs/adr/`.
  - Styleguide samples; axe on both.
- **Config:** `ui.page_size`, `ui.page_size_max`.
- **Edge cases:** EC-10, EC-14, EC-15, EC-16.
- **Acceptance:**
  - [ ] Sorting, filtering and paging update the list without a full reload and the URL reflects state; back/forward restores it.
  - [ ] Works fully with JavaScript disabled.
  - [ ] A forged `sort=` value never reaches the ORM.
  - [ ] Zero-results state is designed and offers "Clear filters".
  - [ ] Focus is never lost after a swap.
- **Tests / evals:** gate (fragment vs full page, `Vary`, whitelisting, clamping), browser (flow + no-JS), axe.
- **Old ref:** new (supersedes the "defer HTMX" decision).

### Contract: G0.2 HTMX foundation and the standard list

```text
URLs:     topics       | GET | /topics/       | login | - | -
          topic        | GET | /topics/<id>/  | login | - | -
Context:  topics.html -> page_obj: Page[Topic] (owner-scoped, annotated),
          page_range: list[int|ELLIPSIS], sort/direction: whitelisted state,
          query: ListQuery (normalized q/sort/dir/page/per_page/tag)
          topic.html -> topic: owner-scoped Topic, entries: current-page
          QuerySet with attachments prefetched, entries_page: Page[Entry],
          entries_page_range, query: ListQuery
Fragments:_topics_list.html <- GET /topics/ (HX-Request) -> #topics-list innerHTML
          _entries_list.html <- GET /topics/<id>/ (HX-Request) -> #entries-list innerHTML
Forms:    topics GET form -> q; sort/dir/page/per_page remain query parameters;
          no mutation forms introduced
Events:   none
Audit:    none
Config:   ui.page_size (global int, default 20),
          ui.page_size_max (global int, default 100)
Errors:   404 for a topic not owned by the requester; invalid sort, direction,
          page, or page size silently normalize; requested page above the end
          clamps to the last page; zero results render a clearable empty state
Perf:     topics <= 5 queries; topic detail <= 6 queries, attachments fetched
          only for the current page; page size never exceeds ui.page_size_max
```

### G0.3 Soft delete and trash

- **Objective:** deleting is reversible, and later features can safely reference content.
- **B:**
  - `SoftDeleteMixin` (`deleted_at`, `deleted_by`) on `Topic` and `Entry`. Managers: `objects` returns only live rows; `all_objects` returns everything. **Switch every existing owner-scoped queryset to the live manager** and add a test that fails if any view queries `all_objects` outside the trash module.
  - Soft-deleting a topic soft-deletes its entries with a shared `deleted_with` marker so restoring the topic restores exactly those entries (and not entries the user trashed separately earlier) (EC-03).
  - Attachments keep their files until purge. Restore, purge-one and empty-trash endpoints. `PurgeTrash` Celery task driven by a `ScheduleConfig` row and `trash.retention_days`.
  - Partial indexes `WHERE deleted_at IS NULL` on hot paths. Audit every soft delete, restore and purge.
  - Update the existing delete-view tests deliberately (they assert hard delete today).
- **Contract:** the worked example in 5.2.
- **F:**
  - Delete becomes a POST with an **Undo toast** (about 10 seconds) emitted via `HX-Trigger`; "Delete forever" keeps the `<dialog>` confirmation and the destructive style.
  - Trash page (`.mf-table` that collapses to cards): title, kind, deleted-at, days left, Restore / Delete forever; empty state; bulk "Empty trash" with confirm.
  - `.mf-menu` dropdown for row actions. Rail item "Trash" appears only when the flag is on.
- **Config:** `trash.retention_days` (30); flag `trash`; purge `ScheduleConfig` row (daily).
- **Edge cases:** EC-02, EC-03, EC-07, EC-10.
- **Acceptance:**
  - [x] Delete then Undo restores the topic with exactly its entries.
  - [x] A trashed item 404s on its normal URL and never appears in lists.
  - [x] Restoring an entry whose topic is trashed returns 409 with a clear message.
  - [x] Purge removes rows and attachment files; the retention `Setting` changes the cutoff with no deploy. Index/link cleanup applies when those features land.
  - [x] Cross-user trash access 404s.
- **Tests / evals:** gate (managers, cascade marker, restore matrix, purge task, isolation), browser (undo flow). Corpus eval: delete/restore round trip leaves data byte-identical.
- **Old ref:** new.

### Contract: G0.5 Entry edits and local drafts (implementation)

- Entry writes use the `version` submitted by the edit form. A matching version is updated atomically and increments once; a mismatch returns HTTP 409 with the current body/version and the submitted body/title. Topic renames use the same conditional update and version increment.
- New topics and entries start at version 1. Versions are server-owned and never accepted as editable model fields.
- `editor.max_chars` defaults to 200,000 and is capped by the Markdown renderer's hard limit. An over-limit save returns HTTP 422; the preview endpoint keeps its HTTP 413 response for unrenderable input.
- Draft storage uses `mf:draft:entry:<user-id>:<entry-id>` for existing entries and `mf:draft:entry:<user-id>:new:<topic-id>` for new entries. Draft writes are debounced; successful saves clear their key, logout clears all Maarifa draft keys, and login return retains the draft.
- Entry list headings use the explicit title, otherwise the first Markdown heading, otherwise the first non-empty line; the fallback is truncated to 80 characters and empty content reads “Learning note”.

### Contract: G0.3 Soft delete and trash (implementation)

```text
URLs:     trash            | GET  | /trash/                     | login | trash | -
          restore_topic    | POST | /trash/topic/<id>/restore/ | login | trash | topic.edit
          restore_entry    | POST | /trash/entry/<id>/restore/ | login | trash | entry.edit
          purge_item       | GET/POST | /trash/<kind>/<id>/purge/ | login | trash | topic.delete / entry.delete
          empty_trash      | GET/POST | /trash/empty/             | login | trash | topic.delete / entry.delete
Context:  trash.html -> items: list[TrashItem(kind,id,title,deleted_at,days_left)],
          total, page, last_page; both list streams are owner-scoped and bounded
Fragments:_trash_list.html <- GET /trash/ (HX-Request) -> #trash-list outerHTML
Forms:    restore and confirmed purge -> POST + CSRF; GET to permanent-delete
          routes renders a no-JS confirmation; delete confirmation -> POST
          (normal redirect or HTMX fragment with undo details)
Events:   item-deleted {undoUrl,label} -> 10-second Undo toast; item-restored,
          item-purged are represented by the normal success message/redirect
Audit:    soft_delete, restore, purge, target kind:id; topic cascades audit each
          entry moved or purged with it
Config:   trash.retention_days (global int, default 30), flag trash, daily
          ScheduleConfig row trash.purge -> learning_logs.tasks.purge_trash;
          task is a no-op while flag trash is disabled
Errors:   404 for another user's or non-trashed item; 404 when flag is off;
          409 restoring an entry whose parent topic is still trashed
Perf:     trash view <= 6 DB queries with warm settings/flag cache; each of the
          two merged result streams is bounded to page * per_page
```

### G0.4 Manual tags

- **Objective:** learners organize notes with their own tags; the same model later carries AI tags.
- **B:**
  - `Tag(owner, name, slug, color?, created_at)` unique on `(owner, slug)`. `ContentTag(tag, content_type, object_id, source=manual|ai, created_at)` unique on `(tag, content_type, object_id)`. Allowlist of taggable content types (topic, entry).
  - Normalize names: trim, collapse whitespace, Unicode NFKC, case-insensitive slug; reject empty and over `tags.max_length` (EC-17). Cap `tags.max_per_item`.
  - Service `set_tags(obj, names)` is the only write path; tags and content must share the same owner. Rename, merge (re-point `ContentTag` rows, drop duplicates), delete (removes assignments only).
  - Endpoints: suggestions (`GET q`), set tags on an object, tag list/manage page. Tag filter plugs into `ListQuery` (`?tag=a&tag=b`, AND semantics). Soft-deleted items excluded from counts.
- **Contract (key entries):** `tag_suggest` GET `/tags/suggest/?q=` -> `_tag_suggestions.html` into the chip input listbox; `set_tags` POST `/tags/set/<kind>/<id>/`; `tags` GET `/tags/`; `tag_merge` POST. Events: `tags-changed`.
- **F:** `.mf-chip` input component on topic and entry forms (Enter or comma adds, Backspace removes, suggestions via HTMX, announces additions via a live region); chips on cards and detail pages; tag filter in the toolbar; tags management page (counts, rename, merge, delete with confirm).
- **Config:** `tags.max_per_item` (10), `tags.max_length` (40); flag `tags`.
- **Edge cases:** EC-10, EC-17.
- **Acceptance:**
  - [x] "Python", "python " and "PYTHON" resolve to one tag; Unicode diacritics and emoji are handled.
  - [x] Merging two tags re-points content with no duplicates and no orphan rows.
  - [x] A user can never attach another user's tag; cross-user suggestions never leak.
  - [x] Chip input is fully keyboard operable and announced.
- **Tests / evals:** gate (normalization table, merge, ownership, limits), browser (chip input), axe.
- **Old ref:** new (the README "tagging system" idea; V1.3 AI tagging reuses it).

### Contract: G0.4 Manual tags (implementation)

```text
URLs:     tag_suggest | GET  | /tags/suggest/?q=                 | login | tags | -
          set_tags    | POST | /tags/set/<kind>/<id>/            | login | tags | topic.edit / entry.edit
          tags        | GET  | /tags/                             | login | tags | -
          tag_rename  | POST | /tags/<id>/rename/                | login | tags | -
          tag_merge   | POST | /tags/<id>/merge/<target_id>/     | login | tags | -
          tag_delete  | POST | /tags/<id>/delete/                | login | tags | -
Models:   Tag(owner,name,slug,color,created_at); ContentTag(tag,content_type,
          object_id,source,created_at); content type allowlist: topic, entry
          Sources: manual, ai; unique content assignment per tag/object
Service:  normalize Unicode NFKC, collapse whitespace, casefold for slug;
          set_tags is the only assignment write path; owner and content type
          checked before writes; rename/merge/delete are atomic and owner scoped
Limits:   tags.max_per_item=10; tags.max_length=40; FeatureFlag tags seeded off
Filter:   GET /topics/?tag=<slug>&tag=<slug> applies AND semantics; page links
          and search preserve all active tag values; counts exclude tombstones
Events:   tags-changed after successful assignment; suggestions never cross owners
Errors:   404 for another owner's content or tag; 400 for invalid/too many names
Perf:     per-item assignments are prefetched for lists; suggestions bounded
          to 10; list filter uses grouped assignment counts, not Python filtering
```

### G0.5 Entry titles, optimistic locking and draft safety

- **Objective:** nothing a learner writes is lost to a conflict, a closed tab, or an expired session; entries can have titles.
- **B:**
  - Add optional `Entry.title` (blank allowed, max 200) and a `display_title` property (title, else first heading, else first non-empty line truncated). Update admin and forms. Data migration is a no-op for existing rows.
  - Add `Entry.version` (positive integer, starts at 1). The edit service updates with `WHERE id = %s AND version = %s` and increments atomically; a mismatch raises `ConflictError`, returned as **409** with the current server body and version (EC-05). Apply the same pattern to topic rename.
  - Reject bodies over `editor.max_chars` (default 200,000) with a clear 422 (EC-08).
- **Contract:** `edit_entry` POST now requires hidden `version`; 409 response renders `_entry_conflict.html` (server body, server version, user's submitted body).
- **F (in `editor.js`):**
  - Autosave a draft to `localStorage` (debounced, `editor.autosave_seconds`), keyed `mf:draft:<kind>:<id|new:topicId>`, with a visible "Saved locally 10:42" indicator.
  - On open, if a draft is newer than the server's `updated_at`, show a restore banner (Restore / Discard).
  - On 409, show a conflict panel: your version and the latest side by side, with "Keep mine (overwrite)", "Use latest" and "Copy mine". Never overwrite silently.
  - Warn on leaving with unsaved changes. If a submit lands on the login page (session expired), keep the draft, show "Session expired: log in, your draft is safe", and restore after login via `next`.
  - **Clear all drafts on logout** (shared computers).
- **Config:** `editor.max_chars`, `editor.autosave_seconds` (5); flag none (always on).
- **Edge cases:** EC-05, EC-06, EC-08.
- **Acceptance:**
  - [ ] Two tabs editing one entry: the second save gets the conflict panel, not a silent overwrite.
  - [ ] Closing the tab mid-edit and reopening offers the draft.
  - [ ] An expired session does not lose the text.
  - [ ] Logout clears drafts.
  - [ ] Entries show titles in lists; untitled entries still look intentional.
- **Tests / evals:** gate (atomic version check under concurrency using two transactions, 409 payload, oversize), browser (two-context conflict, draft restore, logout clearing).
- **Old ref:** new.

### G0.6 Account and preferences

- **Objective:** the user controls theme, language, time zone and density; the app applies them everywhere.
- **B:**
  - Preferences are **user-scoped `Setting` rows**, not a new model: `ui.theme` (`light|dark|system`), `ui.language` (`en|sw`), `ui.timezone` (IANA name, validated with `zoneinfo`), `ui.density` (`comfortable|compact`). Writes audited.
  - Middleware activates the user's time zone and language per request, reading settings through the cached accessor (assert a query budget so it adds at most one cached lookup).
  - `/settings/` view with sectioned forms.
- **Contract (key entries):** `settings` GET/POST `/settings/`; `set_theme` POST `/settings/theme/` returns `204` + `HX-Trigger: theme-changed`.
- **F:** settings page (Appearance, Language and region, Account with a password-change link). Theme toggle in the header applies instantly via `data-theme` and persists via HTMX; anonymous visitors fall back to `prefers-color-scheme` plus `localStorage`. On first visit offer "Use your detected time zone?" using `Intl.DateTimeFormat().resolvedOptions().timeZone`. Do not render language options other than the ones that exist; the Swahili option appears in G5.5 (I-08). Rail item "Settings".
- **Config:** `ui.theme`, `ui.language`, `ui.timezone`, `ui.density` defaults (global rows).
- **Edge cases:** EC-12.
- **Acceptance:**
  - [x] Theme choice persists across sessions and devices.
  - [x] An invalid time zone is rejected with a field error.
  - [x] Timestamps render in the user's zone; "today" boundaries use it.
  - [x] No flash of the wrong theme on load.
- **Tests / evals:** gate (validation, middleware activation, query budget), browser (toggle, no-flash), axe in both themes.
- **Old ref:** A8.3 (theme persistence) pulled forward.

### Contract: G0.6 Preferences and request activation (implementation)

- The four `ui.*` preferences are stored as user-scoped `Setting` rows with global defaults: theme `system`, language `en`, time zone `UTC`, and density `comfortable`. The available language list contains English only until Swahili translations land in G5.5.
- `core.preferences.preferences_for(user)` reads all four values through one batch settings accessor. Cold misses are resolved with at most one settings-table query; subsequent requests use the existing setting-row cache. Invalid values fall back to safe defaults and are audited.
- Preference middleware runs after authentication, applies the selected language and IANA time zone during response rendering, and deactivates both after the response. It adds the resolved values to `request.ui_preferences` for templates.
- `GET|POST /settings/` validates and audits user preference writes. `POST /settings/theme/` is authenticated, accepts only `light|dark|system`, persists the user-scoped setting, and returns 204 with `HX-Trigger: {"theme-changed":{"theme":"…"}}`.
- Authenticated theme and density are rendered on the root element before styles load. Anonymous pages resolve `system` from `prefers-color-scheme`, honor `mf:theme` in localStorage, and persist toggles locally. Theme settings update without a page reload.
- Settings page includes Appearance, Language and region, and Account sections, a detected-time-zone offer, and a password-change link. Unsupported languages are not offered.

---

## 7. Wave G1: Knowledge core (8 slices)

**Objective:** turn notes into structured, searchable, linked, recoverable knowledge.
**Measurable outcome:** a learner attaches a PDF and an image, writes with templates and a focus editor, links entries to entries, finds any word across everything in under 300 ms (palette or full page), bookmarks and collects material, and restores any prior version; an operator toggles any of it with no deploy.
**In scope (old plan):** A2.1-A2.8, A9.1, A9.7.

### G1.1 Attachment post-processing and direct uploads

- **Objective:** uploads are safe, fast, large-file-capable, and processed off the request path.
- **B:**
  - Extend `Attachment` with `status` (`pending|ready|rejected|quarantined`), `scan_verdict`, `thumbnails` (JSON map of size to storage path), `alt_text`, `width`/`height` for images.
  - Presigned flow (production): `POST /attachments/presign/` validates declared name/type/size against `media.*` settings and returns a presigned URL plus the pending attachment id; the browser uploads straight to object storage; `POST /attachments/<id>/confirm/` verifies the object exists and its real size, then queues the scan. The existing multipart POST stays as the **local-filesystem and no-JS fallback**.
  - `AttachmentScanner` task: content-type sniff with a maintained library (record the choice in an ADR), size confirmation, checksum; mismatch means `quarantined`. `Thumbnailer` task (Pillow) writes `media.thumbnail_sizes`. **Strip EXIF/GPS metadata** from images (EC-19).
  - Per-owner checksum dedupe (EC-18). `media.max_per_entry`. An orphan sweep task deletes `pending` rows and objects older than 24 hours (EC-20).
- **Contract (key entries):** `presign` POST, `confirm` POST, `attachment_status` GET (HTMX poll, `_attachment_row.html`) until status settles; events `attachment-ready`, `attachment-rejected {reason}`.
- **F:** `upload.js` island: drag-and-drop zone, per-file progress, retry on failure, statuses (Uploading, Scanning, Ready, Rejected with reason); thumbnails grid; alt-text field per image; policy hint (allowed types, max size) read from settings; keyboard-operable "Choose files". No-JS: plain file input posting to the fallback route.
- **Config:** `media.allowed_types`, `media.max_upload_mb`, `media.thumbnail_sizes`, `media.max_per_entry`; flag `attachments`; orphan-sweep `ScheduleConfig`.
- **Edge cases:** EC-04, EC-18, EC-19, EC-20, EC-21.
- **Acceptance:**
  - [x] A 60 MB file is rejected; raising `media.max_upload_mb` allows it with no code change.
  - [x] A `.png` that is really an executable is quarantined.
  - [x] Thumbnails appear asynchronously; the entry saves without waiting.
  - [x] Uploading the same file twice reuses the stored object and says so.
  - [x] A failed upload can be retried; abandoned uploads are swept.
  - [x] Owner-scoped everywhere; cross-user access 404s.
- **Tests / evals:** gate (policy from settings, presign/confirm with a mocked storage, scanner verdicts, EXIF strip, dedupe, orphan sweep), browser (upload happy path, no-JS fallback). Corpus eval: attachment policy corpus (files that must pass and fail).
- **Old ref:** 17 (and completes 16).

### G1.2 Version history and restore

- **Objective:** every edit is recoverable and comparable.
- **B:**
  - `EntryVersion(entry, revision, title, body_markdown, author, created_at, pinned)`. Snapshot the **previous** state inside the edit service whenever the body or title changes; skip no-op saves.
  - Pruning by `versions.max_per_entry`: never prune a pinned version or the first version.
  - Restore writes a **new** revision (history is never rewritten) and goes through optimistic locking (G0.5).
  - Server-side word-level diff with `difflib` between any two revisions. Versions follow soft delete (kept while trashed, removed on purge).
- **Contract (key entries):** `entry_history` GET `/entries/<id>/history/`; `entry_version` GET `/entries/<id>/versions/<revision>/`; `entry_diff` GET `/entries/<id>/diff/?a=&b=`; `restore_entry_version` POST `/entries/<id>/versions/<revision>/restore/`; `pin_entry_version` POST `/entries/<id>/versions/<revision>/pin/` with the desired `pinned` state.
- **F:** `.mf-tabs` links Read back to the entry in its topic and History to the version list; history includes time, size delta, author, and pin state; diff shows escaped word changes with **symbols plus color** (+/-), side by side on wide screens and stacked on mobile; Restore has an explicit confirmation; Pin is a no-JS POST toggle with `aria-pressed`.
- **Config:** `versions.max_per_entry` (50); flag `version_history`.
- **Edge cases:** EC-05, EC-08.
- **Acceptance:**
  - [x] Editing creates a version; restoring reproduces exact Markdown and creates a new revision.
  - [x] No-op saves create nothing.
  - [x] Pruning keeps pinned and first versions.
  - [x] History and diffs are owner-scoped.
- **Tests / evals:** gate (snapshot, prune, restore fidelity, isolation), browser (diff view). Corpus eval: version-restore round trip.
- **Old ref:** 18.

### G1.3 Search and the command palette

- **Objective:** find anything instantly, from anywhere.
- **B:**
  - New `search` app. Migration enables `pg_trgm`. `SearchDocument(owner, content_type, object_id, title, body_text, tsv, updated_at)` with a GIN index on `tsv` and trigram GIN indexes on `title` and `body_text`. Config `simple` (ADR-04).
  - `SearchIndexer` Celery task enqueued with `transaction.on_commit` from the save, trash, restore and purge services. `reindex_search` management command is idempotent and chunked.
  - Query service: `websearch_to_tsquery('simple', q)`, ranking by `ts_rank_cd` plus a recency boost, `ts_headline` snippets sized by `search.snippet_length`, trigram fallback for typos and prefixes, filters `tag:`, `topic:`, `state:`. **Owner-scoped and live rows only.** Query length bounds (min `search.min_query_length`, max 200). Snippet markup is escaped except the `<mark>` highlight (EC-23).
  - Palette endpoint returns the top `search.palette_limit` mixed results (topics, entries) plus a short list of **real** actions (New topic, Go to Topics, and so on).
- **Contract (key entries):** `search` GET `/search/?q=&page=&tag=&topic=&state=`; `palette` GET `/search/palette/?q=` -> `_palette_results.html`; events none. Perf: palette p95 < 150 ms, page p95 < 300 ms on a seeded 10k-entry dataset.
- **F:**
  - `.mf-palette` as a `<dialog>`: opens with `Cmd/Ctrl+K` and `/`, closes with Esc, Up/Down move, Enter opens, `aria-activedescendant`, results via HTMX (debounced), recent searches in `localStorage` with a "Clear" control.
  - Search results page: result cards with highlighted snippets, filter chips, designed zero-result state with suggestions, pagination via the standard list.
  - Header palette trigger shows the shortcut. Rail item opens the palette.
- **Config:** `search.page_size`, `search.snippet_length`, `search.min_query_length` (2), `search.palette_limit` (8), `search.fuzzy_threshold` (0.3); flags `search`, `command_palette`.
- **Edge cases:** EC-13, EC-23, EC-24, EC-25.
- **Acceptance:**
  - [x] A term present only in another user's entry never matches.
  - [x] Trashed content disappears from results immediately and returns on restore.
  - [x] Swahili words and a one-letter typo still find the entry.
  - [x] Changing `search.page_size` changes pagination with no deploy.
  - [x] Palette keyboard navigation and axe accessibility checks pass.
  - [x] Page and palette p95 latency budgets pass on a seeded 10k-entry dataset.
- **Tests / evals:** gate (indexing hooks, idempotent reindex, owner exclusion, snippet escaping, query bounds), browser (palette flow), axe. **Corpus eval: search relevance** (query to ranked expected results, including Swahili and typo cases).
- **Old ref:** 19, 20.

### G1.4 Internal links and backlinks

- **Objective:** notes connect to notes; every note shows what links to it.
- **B:**
  - `Link(owner, from_entry, to_topic, to_entry, label, created_at)` with a database check that exactly one target is set. Link syntax in Markdown: `[[e:<id>|label]]` and `[[t:<id>|label]]`, inserted by the editor picker (users rarely type ids).
  - A Markdown extension in the render pipeline resolves links at render time: valid and owned becomes a real link; missing, trashed or non-owned becomes a visibly **broken-link** span with a text cue (EC-26). A cross-owner link is refused at save with a warning and stored as plain text.
  - Links are re-extracted when an entry is saved. Backlinks query is owner-scoped and live-only. Purge deletes dangling `Link` rows; trash hides them without deleting.
- **Contract (key entries):** `link_targets` GET `/links/targets/?q=` -> `_link_targets.html` (reuses search); `backlinks` GET `/entries/<id>/backlinks/`.
- **F:** `[[` autocomplete in the editor (`linker.js`, reusing the palette search endpoint filtered to entries/topics); "Linked from" panel on entry and topic pages; broken links styled with an icon and `title`/visually hidden text.
- **Config:** flag `internal_links`; `links.max_per_entry` (200).
- **Edge cases:** EC-03, EC-26.
- **Acceptance:**
  - [ ] Linking A to B shows A in B's backlinks.
  - [ ] Linking to a non-owned id is refused; the stored text stays plain.
  - [ ] Trashing the target shows a broken link; restoring heals it; purging removes the row.
  - [ ] Rendered HTML stays sanitized.
- **Tests / evals:** gate (extraction, resolution matrix, ownership, dangling cleanup, XSS in labels). Corpus eval: link round trip through the Markdown golden set.
- **Old ref:** 21.

### G1.5 Collections and bookmarks

- **Objective:** learners group material into folders and pin favorites.
- **B:**
  - `Collection(owner, name, parent, position, created_at)` and `CollectionItem(collection, content_type, object_id, position)` unique per `(collection, content_type, object_id)`. Depth limited by `collections.max_depth`; **moving a collection under its own descendant is rejected** (EC-27). Items must belong to the collection's owner; items whose target is trashed are hidden, not deleted.
  - `Bookmark(owner, content_type, object_id, created_at)` unique; toggle is idempotent (EC-10).
  - Reordering uses explicit move up/down endpoints (accessible without drag-and-drop).
- **Contract (key entries):** `collections` GET; `collection` GET; `collection_add` POST; `collection_move` POST; `bookmark_toggle` POST returns `_bookmark_button.html` (swap in place).
- **F:** Collections page with an expandable tree; "Add to collection" menu on topic/entry; bookmark star button (`aria-pressed`, label changes) swapped via HTMX; Bookmarks page; rail items appear per flag.
- **Config:** `collections.max_depth` (4), `collections.max_items` (500); flags `collections`, `bookmarks`.
- **Edge cases:** EC-03, EC-10, EC-27.
- **Acceptance:**
  - [x] Nesting works and stops at the configured depth; cycles are impossible.
  - [x] Bookmark toggle twice returns to the original state.
  - [x] Everything is owner-scoped; unflagged deployments hide the features.
- **Tests / evals:** gate (depth, cycle rejection, membership, idempotent toggle, isolation), browser (toggle, tree).
- **Old ref:** 22, 23.

### G1.6 Entry templates and the focus-mode editor

- **Objective:** starting a good note is one click, and writing is pleasant.
- **B:**
  - `EntryTemplate(owner nullable, name, description, body_markdown, is_system)`. **System templates are seeded rows (data, P0)**: Cornell notes, Feynman technique, Daily learning log, Code snippet and explanation, Book notes, Problem and solution. Users can save any entry as a template; `templates.max_per_user` caps them. Template bodies pass through the render pipeline check.
  - `new_entry` accepts `?template=<id>` and prefills; user templates are owner-scoped, system templates visible to all.
- **Contract (key entries):** `template_picker` GET (fragment); `save_as_template` POST.
- **F:**
  - Template picker (cards with preview) on new entry; `.mf-split` editor/preview (stacks under `lg`); formatting toolbar as **progressive enhancement** (buttons insert Markdown; the textarea works without them); keyboard shortcuts with a `?` help dialog; **focus mode** (hide chrome, centered ~72ch column, word count, reading time); autosave indicator from G0.5.
- **Config:** `templates.max_per_user` (50); flag `entry_templates`; the system template rows.
- **Edge cases:** EC-08.
- **Acceptance:**
  - [ ] Each system template creates a valid, sanitized entry.
  - [ ] Editing a system template is impossible for non-operators; users can only edit their own.
  - [ ] Focus mode and the split view pass axe and work at 320px.
- **Tests / evals:** gate (seeds valid, ownership, limits), browser (picker, split stacking, shortcuts).
- **Old ref:** new (extends A2.1/A2.2).

### G1.7 RBAC sweep and database optimization

- **Objective:** close the knowledge core with enforced authorization and a query budget.
- **B:**
  - Replace any remaining `is_staff`/`is_superuser` in domain code with `has()`. Enforce `has()` on every view in addition to ownership (I-01, I-02). Add an AST/grep test that fails on `is_staff` in domain modules.
  - `select_related`/`prefetch_related` on hot paths; indexes justified by `EXPLAIN` output committed in `docs/`; `assertNumQueries`-style budgets on topics, topic detail, search, trash.
  - **Workflow edit guard (EC-09):** in the admin, deleting a `WorkflowState` that any topic, entry (and later lesson, roadmap or task) currently occupies is blocked, or requires choosing a replacement state that the records are moved to in one transaction. A test proves no record can be left in an undefined state.
  - Dev-only `seed_demo` management command (refuses to run when `DEBUG` is false) creating users/topics/entries at scale for budget checks.
- **Contract:** none (no new endpoints). Perf budgets: topics list p95 < 150 ms, topic detail < 200 ms, search < 300 ms on 10k entries.
- **F:** walk every G0-G1 screen at all five widths; remove any dead control (I-08); refresh the styleguide with every new component; refresh and **manually review** visual baselines.
- **Config:** any new permission codenames as rows.
- **Edge cases:** EC-01, EC-09, EC-11.
- **Acceptance:**
  - [ ] No domain `is_staff` (asserted).
  - [ ] Deleting an in-use workflow state is blocked or remapped (EC-09).
  - [ ] Two-user RBAC matrix passes across every view.
  - [ ] Query and latency budgets met on the seeded dataset.
  - [ ] Wave G1 measurable outcome demonstrated.
- **Tests / evals:** gate (RBAC matrix, no-`is_staff`, budgets), browser/visual lanes.
- **Old ref:** 24.

### G1.8 Public site v2 and onboarding

- **Objective:** a first-time visitor understands Maarifa in ten seconds, and a new user gets to their first note in two minutes.
- **B:**
  - Onboarding progress is **derived from real data** by a service (`created a topic`, `wrote an entry`, `added a tag`, `ran a search`); dismissal is a user-scoped `Setting` (`onboarding.dismissed`). Never a stored fake counter (I-08).
  - Idempotent "Create a sample topic" action that creates one topic with two entries from a system template.
  - Public metadata: `robots.txt`, sitemap for public routes, OpenGraph/Twitter tags, favicon set.
  - `privacy` and `terms` pages are **not shipped with placeholder text**; they ship only when Brian provides the content (OD-7). Until then the footer omits them.
- **Contract (key entries):** `onboarding_dismiss` POST; `create_sample` POST.
- **F:** rebuild `index` per the section 4.2 patterns (brand hero with CSS-built illustration, feature tiles for live features only, 3-step "How it works", alternating deep-dives built from real components, CTA band, column footer); restyle login/register consistently; onboarding checklist card for new users on Topics; first-run empty states with the sample-topic CTA. Hero uses no external images; budgets hold.
- **Config:** `onboarding.dismissed` (user); flag `onboarding`.
- **Edge cases:** EC-15.
- **Acceptance:**
  - [ ] Home passes axe in both themes, has one `h1`, and every link points at a real route.
  - [ ] Checklist items tick from real activity and disappear when dismissed.
  - [ ] Creating the sample twice does not duplicate it.
  - [ ] Reviewed visual baselines updated.
- **Tests / evals:** gate (progress derivation, idempotent sample), browser/visual/axe.
- **Old ref:** new (supersedes the old F6 hero).

---
## 8. Wave G2: Insights and goals (5 slices)

**Objective:** make learning measurable and visible, so a learner sees consistency and progress, not just a log.
**Measurable outcome:** a dashboard shows study minutes (today, week, month), a streak, per-topic completion, and an activity heatmap; a missed daily goal triggers a reminder email; a weekly report is generated and delivered; every number rebuilds exactly from the event log.
**In scope (old plan):** A3.1-A3.7, A7.2, A7.3, A7.6, A9.8.

### G2.1 Learning events and daily aggregates

- **Objective:** every meaningful learning action is an append-only event, rolled up nightly into reproducible daily stats.
- **B:**
  - New `analytics` app. `LearningEvent(user, kind, content_type, object_id, duration_s, occurred_at, metadata)` with **no update path** (guarded in the model and asserted by a test). Capture points: entry opened, entry created/edited, search run, review graded (G3), study session (G5.7). Idle-tab inflation is capped by `analytics.max_event_seconds` and by client-side visibility/idle rules (EC-29); sessions shorter than `analytics.min_session_seconds` are not sessions.
  - Time-on-entry arrives via a small beacon endpoint (`POST /analytics/beacon/`, CSRF-safe, rate limited); durations are clamped server-side.
  - `DailyAggregate(user, date, minutes, events, entries_written, reviews)` unique on `(user, date)`. `RollUpDailyAggregates` task (scheduled by a `ScheduleConfig` row) is idempotent, and the current day recomputes on demand. **Day boundaries use the user's time zone** (EC-12). A `rebuild_aggregates` command reproduces stored values byte for byte.
  - Privacy: a user-scoped `analytics.enabled` setting (default on) stops recording when off. Deleting content nulls event object references but keeps anonymous counts; only the privacy service may delete events (EC-28).
  - Also create the `StudySession` model here (its writer arrives in G5.7).
- **Contract (key entries):** `analytics_beacon` POST (204); no learner-facing pages yet.
- **F:** `track.js` island (visibility plus idle detection, `sendBeacon`, no-op when tracking is off); a "Track my study time" toggle and a plain-language explanation in Settings.
- **Config:** `analytics.min_session_seconds` (30), `analytics.max_event_seconds` (1800), `analytics.enabled` (user); rollup `ScheduleConfig`.
- **Edge cases:** EC-12, EC-28, EC-29.
- **Acceptance:**
  - [x] A real action writes exactly one event with the right kind and object; no update or delete path exists.
  - [x] Rebuilding aggregates reproduces stored values exactly; re-running a day is idempotent.
  - [x] A tab left open overnight does not add hours.
  - [x] Turning tracking off stops new events.
- **Tests / evals:** gate (capture points, append-only, clamping, tz boundaries). **Corpus eval: rebuild-and-diff.**
- **Old ref:** 25, 26.

### G2.2 Dashboard, heatmap and progress

- **Objective:** a learner sees their hours, activity and progress at a glance.
- **B:**
  - Dashboard analytics totals read **aggregates only**; today's local aggregate is refreshed on demand. No event-log scan is used. The continue card uses a single indexed latest-open lookup plus an owner-scoped entry fetch (dashboard data-service budget: at most 8 queries): minutes today/week/month, entries written, recent activity, "continue studying" (last opened entry/topic).
  - Topic completion percentage derived from the topic's workflow: average of each entry's state position over the workflow's ordered states (so redefining the workflow changes the number with no code change). Owner-scoped.
  - Heatmap data for the last 53 weeks; weekly bars; period switch (7/30/90 days) as query parameter.
- **Contract (key entries):** `dashboard` GET `/dashboard/?period=` -> full page or `_dashboard_stats.html` into `#dashboard-stats`.
- **F:** Dashboard page: `.mf-stat` tiles, `.mf-heatmap` (SVG with `<title>`/`<desc>` and a `<details>` data-table fallback), `.mf-ring` progress rings for the top topics, weekly bars, recent activity, "Continue" card. HTMX period switch with `hx-push-url`. First-run empty state links to the onboarding card. Stacks cleanly at 320px.
- **Config:** flags `dashboard`, `progress_charts`.
- **Edge cases:** EC-12, EC-15.
- **Acceptance:**
  - [x] A second user sees only their own numbers.
  - [x] Page renders from aggregates (query-budget test).
  - [x] Moving an entry through its workflow changes the topic percentage.
  - [x] Charts have text alternatives; axe is clean in both themes.
- **Tests / evals:** gate (service math, ownership, query budget), browser (period switch), axe, reviewed visual baseline.
- **Old ref:** 27, 29, 30.

### G2.3 Streaks, milestones and goals

- **Objective:** consistency is rewarded kindly and visibly, and learners set their own targets.
- **B:**
  - Streaks computed from `DailyAggregate` in the user's time zone, with `analytics.streak_grace_hours` and `analytics.streak_rest_days_per_week` (default 1) so one missed day does not feel punishing; correct across DST and time-zone changes (EC-12, EC-30).
  - `Milestone(user, kind, value, achieved_at, seen)` fires once per threshold from the `analytics.milestones` JSON setting (for example `{"streak_days":[7,30,100],"total_minutes":[600,3000]}`), so new milestones need no deploy.
  - `Goal(user, metric: minutes|entries|reviews, target, period: daily|weekly, active)`; `goals.default_daily_minutes` seeds new users; progress computed from aggregates; cap `goals.max_per_user`.
- **Contract (key entries):** `goals` GET/POST; `goal_toggle` POST; `milestone_seen` POST (204).
- **Contract:** [`docs/contracts/g2-3-streaks-goals.md`](docs/contracts/g2-3-streaks-goals.md).
- **F:** streak tile with Lucide icon and text ("5-day streak"); milestone toast shown once; `.mf-timeline` of milestones; goals page (create, pause, delete) and a goal ring on the dashboard.
- **Config:** `analytics.streak_grace_hours`, `analytics.streak_rest_days_per_week`, `analytics.milestones`, `goals.default_daily_minutes`, `goals.max_per_user`; flags `streaks`, `goals`.
- **Edge cases:** EC-12, EC-30.
- **Acceptance:**
  - [x] Streaks survive a DST change and a rest day; a broken streak resets correctly.
  - [x] Each milestone fires exactly once; adding a milestone to the setting fires it for users who already qualify, once.
  - [x] Changing `goals.default_daily_minutes` changes new users' default with no deploy.
- **Tests / evals:** gate (grace window, rest days, DST, idempotent milestones). **Corpus eval: streak reference table.**
- **Old ref:** 28, 31.

### G2.4 Notifications service and study reminders

- **Objective:** templated, contracted, respectful reminders.
- **B:**
  - `services/notifications` with its own contract under `contracts/notifications/v1/`. The web app renders `NotificationTemplate` rows and passes an already-rendered payload (recipient, subject, text, html) across the contract; the service never touches the ORM. Email channel with retry and backoff; the provider is chosen by ADR and configured by environment variables.
  - **Verified emails only** (EC-32): email verification via a signed link; unverified addresses never receive reminders. Bounces/invalid addresses are recorded and the channel is disabled for that address.
  - `SweepReminders` beat task (a `ScheduleConfig` row): sends when the user has an active goal not yet met, their local time is in the reminder window, outside quiet hours, and no reminder was sent that local day (**idempotency key** `user + date + kind`, EC-31). Quiet hours are DST-aware. One-click unsubscribe (signed token, no login) and per-channel opt-out.
- **Contract (key entries):** `notification_prefs` POST; `unsubscribe` GET (confirm page) and POST; `verify_email` GET. Contract JSON schema round-trips against fixtures.
- **F:** notification preferences in Settings (reminders on/off, reminder time, quiet hours); responsive HTML plus plain-text email templates; unsubscribe confirmation page; "Verify your email" banner.
- **Config:** `notifications.quiet_hours` (user), `notifications.reminder_time` (user, 19:00), `NotificationTemplate` rows activated; reminder `ScheduleConfig` row.
- **Edge cases:** EC-31, EC-32.
- **Acceptance:**
  - [x] A due reminder fires once per local day; quiet hours suppress it; cadence changes apply with no deploy.
  - [x] An unverified address never receives mail.
  - [x] Unsubscribe works without login and is honored immediately.
  - [x] An unknown template key fails softly and is audited.
- **Tests / evals:** gate (contract round trip, template rendering, due/quiet/idempotency, mocked transport).
- **Old ref:** 32, 33.

### G2.5 Weekly reports and observability

- **Objective:** a weekly summary in the inbox and in the app; the platform is operable.
- **B:**
  - `Report(user, kind, period_start, period_end, payload, created_at)` unique on `(user, kind, period_start)`. `GenerateReports` sweeps hourly and generates for users whose local day and time match `reports.weekly_send_day`; the payload covers minutes, active days, entries, completion changes, streak, top tags, due reviews (once G3 exists). Consistency score is **active days / 7**, documented. Delivery via G2.4.
  - Observability: structured JSON logs carrying the request id; health endpoints for web, worker, Redis and DB; optional error tracking via `SENTRY_DSN` (env); a token-protected `/metrics` endpoint (`METRICS_TOKEN` env) exposing request counts/latency, task outcomes and queue depth; failed Celery tasks logged with context.
- **Contract (key entries):** `reports` GET; `report` GET `/reports/<id>/`; `metrics` GET (token); `health_ready` GET.
- **F:** Reports list and detail (same payload as the email, SVG charts); a staff-only **System status** page showing health checks and each scheduled job's last run (real data only).
- **Config:** `reports.weekly_send_day` (Sunday), flag `weekly_reports`; report `ScheduleConfig` row.
- **Edge cases:** EC-12, EC-31.
- **Acceptance:**
  - [ ] A report matches the aggregates it summarizes; the send day follows the `Setting`.
  - [ ] Re-running generation creates no duplicate report or email.
  - [ ] A request id threads from the response header through logs and audit.
  - [ ] Health endpoints report each dependency; `/metrics` rejects a missing token.
- **Tests / evals:** gate (generation, idempotency, schedule resolution, health, metrics auth). **Corpus eval: report golden file.**
- **Old ref:** 34, 35.

---

## 9. Wave G3: Learning paths and retention (6 slices)

**Objective:** move from a flat topic list to structured roadmaps, and from reading to remembering.
**Measurable outcome:** a learner builds a roadmap of modules and lessons with prerequisites, sees pending versus complete, gets a study schedule, reviews flashcards on a spaced-repetition schedule, takes a self-made quiz, sees retention over time, and receives revision reminders.
**In scope (old plan):** A4.1-A4.6, A5.1, A5.2/A5.3 (manual), A5.4, A5.5, A5.6.

### G3.1 Roadmaps, modules, lessons and prerequisites

- **Objective:** structured learning with ordered lessons and dependencies.
- **B:**
  - New `paths` app. `Roadmap(owner, title, description, workflow_state, deadline)`, `Module(roadmap, title, position)`, `Lesson(module, title, position, objective, estimate_minutes, due_date, entry FK null, workflow_state)`, `Prerequisite(from_lesson, to_lesson, hard)`.
  - **Cycle detection on write** (DFS over the whole prerequisite graph, including long cycles) rejects a cyclic set (EC-33). A lesson is **blocked** when any *hard* prerequisite is not in a terminal state; soft prerequisites only warn.
  - Seed `roadmap` and `lesson` `WorkflowDefinition` rows (for example Not started, In progress, Done); completion and percentages follow the workflow, never an `if` chain. Overdue = past `due_date` and not terminal.
  - Reordering uses atomic position rewrites in a transaction (EC-34). If a linked entry is trashed or deleted, the lesson keeps its row and shows "Entry unavailable" (EC-03).
- **Contract (key entries):** `roadmaps`, `roadmap`, `module_*`, `lesson_*` CRUD; `lesson_transition` POST (HTMX, returns `_lesson_row.html`); `prerequisite_set` POST (422 fragment on cycle); `lesson_move` POST.
- **F:** Roadmaps list (cards with `.mf-ring`); roadmap detail with modules as `.mf-accordion` and lesson rows (status badge, due date, **blocked indicator as lock icon plus text** "Blocked by: X"); inline "Mark done"; prerequisites editor with inline cycle error; entry picker (reuses search); overdue banner; usable at 320px.
- **Config:** `roadmap` and `lesson` workflows; flag `roadmaps`; `paths.max_lessons_per_module` (100), `paths.default_lesson_minutes` (30).
- **Edge cases:** EC-03, EC-33, EC-34.
- **Acceptance:**
  - [x] A cyclic prerequisite set is rejected with a clear message; blocked lessons are clearly marked.
  - [x] Lesson completion follows the workflow; redefining the workflow row changes behavior with no deploy.
  - [x] Reordering is safe under concurrent requests.
  - [x] Everything is owner-scoped.
- **Tests / evals:** gate (cycle detection including long cycles, blocking, ordering, workflow-driven completion, isolation), browser (accordion, transition).
- **Old ref:** 49, 50, 51, 52.

### G3.2 Study schedules

- **Objective:** a learner gets a realistic, regenerable plan for a roadmap.
- **B:**
  - `StudySchedule(user, roadmap, cadence, generated_at, active)` and `ScheduleItem(schedule, lesson, planned_date, status)`.
  - A **deterministic** generator: lessons in topological order (prerequisites first), packed into the learner's available days and minutes per day (`paths.default_schedule` supplies the default template), respecting rest days and the roadmap deadline. If required minutes exceed capacity before the deadline, return a clear **overload warning** with the shortfall (EC-35). Regeneration preserves completed items.
- **Contract (key entries):** `schedule_generate` POST (form: days, minutes/day, deadline) -> `_schedule.html`; `schedule_item_status` POST.
- **F:** schedule view: week grid on desktop, agenda list on mobile; generate form with live capacity hint; overload warning panel; mark items done.
- **Config:** `paths.default_schedule` (JSON), flag `study_schedules`.
- **Edge cases:** EC-35.
- **Acceptance:**
  - [x] Same inputs always produce the same schedule; prerequisites never land after their dependents.
  - [x] An impossible deadline shows the shortfall instead of failing.
  - [x] Changing `paths.default_schedule` changes new schedules with no deploy.
- **Tests / evals:** gate (determinism, topological order, overload, regeneration preserves done).
- **Old ref:** 53.

### G3.3 Decks and cards

- **Objective:** learners turn knowledge into flashcards, including straight from their notes.
- **B:**
  - New `assessment` app. `Deck(owner, name, topic null)`, `Card(deck, kind basic|cloze, front_md, back_md, front_html, back_html, source_entry null, state new|learning|review|suspended, ease, interval_days, due_at, reps, lapses)`. Card HTML is rendered through the sanitizing pipeline and cached.
  - Anki-style cloze (`{{c1::text}}`) generates one card per cloze index; malformed cloze is rejected with a clear error (EC-36). Source entry deletion keeps the card and nulls the link (EC-03). Suspend and bury supported. `srs.daily_new_cards` is enforced at review time, not creation.
- **Contract (key entries):** `decks`, `deck`, `card_create`, `card_edit`, `card_suspend`, `card_from_selection` POST (prefilled from entry text and source).
- **F:** decks list; deck detail with a cards table and filters (state, tag); card editor reusing `.mf-split`; **"Make card" from selected text** in the entry reader (`selection.js` island; the same action exists as a normal form so it works without JS); empty states.
- **Config:** flag `flashcards`; `srs.daily_new_cards` (20), `srs.daily_review_cap` (200), `decks.max_cards_per_deck` (5000).
- **Edge cases:** EC-03, EC-36.
- **Acceptance:**
  - [ ] Cloze text yields the right number of cards; rendered HTML is sanitized.
  - [ ] Deleting the source entry keeps cards.
  - [ ] Owner-scoped everywhere.
- **Tests / evals:** gate (cloze parser table, sanitization, ownership), browser (make-card from selection).
- **Old ref:** 54.

### G3.4 Spaced-repetition scheduler and the review session

- **Objective:** a learner reviews exactly the cards due, in a calm focused session, on a scheduler proven over a simulated year.
- **B:**
  - `SRScheduler`: a **pure function** `(grade, card_state, settings) -> next_state` in `assessment/srs.py` (SM-2 family; grades Again/Hard/Good/Easy). Settings it reads: `srs.intervals` (learning steps), `srs.starting_ease` (2.5), `srs.graduating_interval_days`, `srs.max_interval_days`, `srs.lapse_penalty`. No randomness, no I/O.
  - `ReviewLog(card, grade, reviewed_at, interval_before/after, ease_before/after, duration_ms)`. Emits a `LearningEvent`.
  - Review queue service: due cards (due before the end of the **user's local day**, EC-12), new cards up to `srs.daily_new_cards`, total capped by `srs.daily_review_cap`. **Backlog handling:** when overdue cards exceed `srs.catchup_threshold`, switch to catch-up mode that serves the oldest first and spreads the rest across following days (EC-37).
  - Grading is **idempotent** via a per-card submission token (double-click, retry; EC-10) and supports **undo last grade** by restoring state from the `ReviewLog`.
- **Contract (key entries):** `review` GET `/review/` (session start), `review_card` GET (HTMX card), `review_grade` POST (token) -> next card fragment, `review_undo` POST, `review_summary` GET; `due_count` GET (cached 60 s) for the rail badge.
- **F:** distraction-free review layout (rail hidden, minimal header with "12 / 40" progress and Exit); "Show answer" (Space), four grade buttons with keys 1-4 and **next-interval preview** ("Good · 6 d"); HTMX card swaps; undo; summary screen (accuracy, time, tomorrow's due); large touch targets; flip animation disabled under reduced motion; rail badge with due count.
- **Config:** all `srs.*` settings (section 14); flag `flashcards`.
- **Edge cases:** EC-10, EC-12, EC-37, EC-38.
- **Acceptance:**
  - [ ] The scheduler is pure and matches an exhaustive state-transition table.
  - [ ] The one-year simulation matches the frozen schedule; changing `srs.intervals` changes the outcome in the expected way with no deploy.
  - [ ] Double-submitting a grade never double-counts; undo restores the exact previous state.
  - [ ] After a two-week break the learner sees catch-up mode, not 400 cards.
  - [ ] Full session is operable by keyboard alone.
- **Tests / evals:** gate (state table, idempotent grading, undo, queue selection, tz boundaries), browser (session flow), axe. **Corpus eval: SRS one-year reference simulation (this wave's headline).**
- **Old ref:** 55, 56, 57.

### G3.5 Retention tracking and revision reminders

- **Objective:** retention is measured from real review history, and due reviews trigger a gentle nudge.
- **B:**
  - `RetentionMetric(user, scope deck|topic|all, scope_id, retention, window_days, computed_at)` derived **only** from `ReviewLog` (retention = share of review-state answers graded Good or Easy in the window); `rebuild_retention` command; nightly `ComputeRetention` task.
  - `SweepDueReviews` beat task (a `ScheduleConfig` row): at most one email per user per local day when due cards >= `reminders.min_due` and no review happened today; reuses G2.4 preferences, quiet hours, opt-out and idempotency (EC-31).
- **Contract (key entries):** `retention` GET (fragment with chart); weak-topics list endpoint. See [`docs/contracts/g3-5-retention.md`](docs/contracts/g3-5-retention.md).
- **F:** retention line chart (SVG) on the dashboard and per deck; "Weakest topics" list (lowest retention, with card counts and a "Review these" link); reminder controls in Settings.
- **Config:** `reminders.min_due` (10), `retention.window_days` (30); revision `ScheduleConfig` row.
- **Edge cases:** EC-31, EC-38.
- **Acceptance:**
  - [x] Retention is recomputable from `ReviewLog` byte for byte and is owner-scoped.
  - [x] A due review triggers exactly one reminder per local day, DST-safe.
- **Tests / evals:** gate (derivation, rebuild, reminder idempotency, DST). Corpus eval: retention rebuild-and-diff.
- **Old ref:** 58, 59.

### G3.6 Manual quizzes and self-assessment

- **Objective:** learners test themselves with their own quizzes and rate their confidence; weak spots surface even before AI exists.
- **B:**
  - `Quiz(owner, title, topic null, source manual|ai)`, `Question(quiz, kind mc|open, prompt_md, explanation_md, position)`, `Choice(question, text, is_correct)`, `QuizAttempt(quiz, user, started_at, finished_at, score, answers)`. Validation: a multiple-choice question needs at least 2 choices and exactly 1 correct. Choice order is shuffled per attempt with a stored seed. **Attempts are immutable.** Open-ended questions are **self-graded** (the learner compares to a model answer and marks Correct / Partial / Incorrect); AI grading is added in G4.3.
  - `SelfAssessment(user, content_type, object_id, confidence 1-5, created_at)`.
  - A deterministic **needs-review service** combines quiz misses, low confidence and low retention into a ranked list (the precursor to AI gap analysis; G4.4 consumes the same evidence).
- **Contract (key entries):** `quizzes`, `quiz_edit`, `quiz_take` (one question per HTMX swap), `quiz_submit` POST (idempotent), `quiz_result`; `assess` POST `/assess/<kind>/<id>/`.
- **F:** quiz builder (add question, choices, mark correct, reorder); taking flow with progress and keyboard answers; results page with per-question review; 1-5 confidence control on topics and entries (radio group); "Needs review" panel on the dashboard.
- **Config:** flags `quizzes`, `self_assessment`; `quizzes.max_questions` (100).
- **Edge cases:** EC-10.
- **Acceptance:**
  - [x] A quiz without a correct answer cannot be saved; scoring is deterministic and stored; resubmitting does not rescore.
  - [x] Confidence history persists, is owner-scoped, and the latest rating feeds the needs-review list.
- **Tests / evals:** gate (validation, scoring, immutability, ownership, needs-review ranking), browser (taking flow), and dashboard integration across quiz misses, confidence history, and retention evidence.
- **Old ref:** 43 (manual part), 44.

---

## 10. Wave G4: The AI layer (5 slices)

**Objective:** turn stored knowledge into help: summaries, explanations, tags, generated cards and quizzes, recommendations, and gap analysis. Quality is a product, not a checkbox.
**Gate:** **OD-1 (how the gateway reaches a model) must be decided before G4.1.** Nothing else in the plan waits on it.
**Measurable outcome:** a learner can summarize an entry, ask for an explanation, accept suggested tags, generate cards and a quiz from a note, and see likely gaps, each call cached, audited, quota-bounded and fail-soft; every capability passes its eval threshold.
**In scope (old plan):** A1.1-A1.7, A5.2/A5.3 (AI part).

### G4.1 Gateway, contract, embeddings and the isolation guard

- **Objective:** one choke point for every model call, with the rules enforced in code.
- **B:**
  - `services/llm` package (config, health, README, tests) and `contracts/llm/v1/`.
  - **Envelope** `{ok, result, model, prompt_version, usage{input_tokens, output_tokens, cost_estimate}, cached, request_id}`; **error envelope** `{ok:false, error{code: quota_exceeded|invalid_input|invalid_output|model_unavailable, message, retry_after_s}, request_id}`. Errors are typed, never raw tracebacks.
  - Capabilities (one JSON Schema each): `summarize {text, max_words, locale} -> {summary, key_points[]}`; `explain {concept, context, level} -> {explanation, examples[]}`; `categorize {text, taxonomy[]?} -> {category, tags[]}`; `recommend {profile, recent[], goal?} -> {recommendations[]}`; `quiz {source, count, types[], difficulty} -> {questions[]}`; `cards {source, count} -> {cards[]}`; `gaps {corpus[], goal?} -> {gaps[]}`; `objectives {topic_text} -> {objectives[]}`; `embed {texts[]} -> {vectors[][], dim}`.
  - A **swappable `ModelAdapter`** (the OD-1 decision picks the first implementation). Prompt registry `prompts/<capability>@<n>.md`; `prompt_version` recorded on every response. Redis cache keyed by `(capability, prompt_version, normalized input hash)`. Quotas from `ai.daily_call_budget` (user scope falling back to global) plus `ai.burst_per_min`; an audit record per call (tokens, latency, cached); fail-soft.
  - **Prompt-injection posture (EC-39):** user text is always passed as delimited data, never as instructions; outputs are validated against the capability schema and rejected if malformed; no tool use or network access from model output; only the requesting user's own text is ever sent.
  - `Embedding(content_type, object_id, vector, model, content_hash)` with a pgvector index; embedding runs in a Celery task after save and re-runs only when `content_hash` changes. Similarity helper is owner-scoped.
  - **AST test:** no module outside `services/llm` imports a model client.
- **Contract (key entries):** the schemas above; `ai_status` GET (user's remaining quota); consent POST.
- **F:** first-use **consent dialog** explaining that the note text is sent to the model provider (`AIConsent`, default off); `.mf-ai-note` disclosure style and an "AI" badge component; quota indicator ("12 of 50 AI actions today"); standard "AI is unavailable, try again" state.
- **Config:** `ai.daily_call_budget`, `ai.burst_per_min`, `ai.model`, `ai.enabled_capabilities`, `ai.context_max_chars` (12,000); user consent is recorded by `AIConsent` through the consent endpoint (default off); flag `ai` (global kill switch).
- **Edge cases:** EC-22, EC-39.
- **Acceptance:**
  - [x] Identical input twice makes one model call (cache hit proven); exceeding the budget returns a typed quota error, not an exception.
  - [x] Every call writes an audit row; no AI client is imported outside the service (AST test).
  - [x] Embeddings round-trip and support an owner-scoped nearest-neighbour query.
  - [x] Turning off `ai` or a capability removes the UI with no deploy; entry saving is unaffected.
- **Tests / evals:** gate (contract round trips with recorded fixtures, cache, quota, fail-soft, AST guard, embedding round trip, injection fixtures).
- **Old ref:** 36, 37, 38.

### G4.2 Summaries and explanations

- **Objective:** one click to summarize a note; ask for an explanation of a concept in context.
- **B:**
  - `Summary(entry, text, key_points, prompt_version, model, content_hash, created_at)`. A summary is **stale** when the entry's `content_hash` changed (EC-40). Generation runs as a Celery task; the UI polls until ready.
  - `explain` is a single-turn, cached, entry/topic-scoped call with context truncated to `ai.context_max_chars`. **No chat history is stored.**
- **Contract (key entries):** `summarize` POST -> `_summary_pending.html` (polls `summary_status` GET with `hx-trigger="every 2s"` until ready); `explain` POST -> `_explanation.html`.
- **F:** "Summarize" button on the entry; summary card (collapsible, "Out of date" marker with Regenerate); assistant drawer (textarea, loading skeleton, result with copy button, disclosure note); length follows `ai.summary_max_words`.
- **Config:** `ai.summary_max_words` (150), `ai.assistant_max_tokens`; flags `ai_summaries`, `ai_assistant`.
- **Edge cases:** EC-22, EC-40.
- **Acceptance:**
  - [x] Summaries are cached, audited, length-bounded and marked stale after edits.
  - [x] The save path never waits on the model.
- **Tests / evals:** gate (stale detection, caching, bounds, flag gating) and recorded quality eval are in CI and green. **Paid eval:** summarize faithfulness/coverage >= 0.9; explain correctness/reading level >= 0.85. Not run: the local Claude Code CLI is unavailable in this environment, and the project rules prohibit hosted model APIs.
- **Old ref:** 39, 40.

### G4.3 Suggested tags, generated cards and quizzes, AI grading

- **Objective:** AI proposes; the learner decides.
- **B:**
  - Extend `ContentTag` with `status` (`suggested|accepted`). A Celery task runs `categorize` shortly after the last edit (debounced), writing **suggested** tags only; nothing is applied silently (EC-41). Accepted AI tags join the same tag space (dedupe by slug).
  - `cards` capability returns **proposed** cards; accepting selected ones creates `Card` rows (source entry linked). `quiz` capability creates a `Quiz` with `source=ai` and a valid answer key (validated by the same rules as manual quizzes). Open-ended answers are graded against a generated rubric, with the feedback stored on the attempt.
- **Contract (key entries):** `tags_suggested` fragment; `tag_accept`/`tag_dismiss` POST; `cards_propose` POST -> `_card_proposals.html`; `cards_accept` POST; `quiz_generate` POST.
- **F:** suggested tags as dashed chips with accept/dismiss controls; "Generate cards" modal with a checkable list and an edit-before-accept option; "Generate quiz" form (count, types, difficulty) with a progress state; AI grading feedback shown inline in results.
- **Config:** `ai.quiz_default_count` (5); flags `ai_tagging`, `ai_quizzes`.
- **Edge cases:** EC-22, EC-41.
- **Acceptance:**
  - [x] AI tags and cards remain learner-reviewed suggestions; dismissed tags do not reappear.
  - [x] Generated quizzes have valid answer keys; MC and rubric-based open responses are graded and stored on immutable attempts.
  - [x] Generation, suggestions, acceptance, dismissal, and results are owner-scoped.
- **Tests / evals:** gate (suggested vs accepted state, slug dedupe, answer-key validity, ownership). **Paid evals:** tagging F1 >= 0.8; quiz answer-key correctness >= 0.95; open-ended grade agreement with a labeled set >= 0.8.
- **Old ref:** 41, 43 (AI part).

### G4.4 Recommendations, knowledge gaps and learning objectives

- **Objective:** the app tells the learner what to study next and where they are weak, with evidence.
- **B:**
  - `recommend` uses the learner's profile, recent events and embeddings; `Recommendation(user, kind, payload, dismissed)`; dismissals persist and never resurface the same item.
  - `gaps` consumes the evidence the deterministic needs-review service already gathers (quiz misses, low confidence, low retention) and returns `KnowledgeGap(user, topic, evidence, severity, dismissed)`; **every gap cites its evidence**; threshold `ai.gap_severity_threshold`.
  - `objectives` proposes `LearningObjective(topic, text, source manual|ai, status)`; a manual "add objective" path always exists.
- **Contract (key entries):** `recommendations` GET/POST dismiss; `gaps` GET; `objectives` CRUD + accept.
- **F:** "Study next" panel on the dashboard (dismissible cards); Gaps page listing evidence with links to the exact quiz/review items; objectives editor on the topic page (accept, edit, add) with the AI badge on suggested ones.
- **Config:** `ai.recommendation_count` (5), `ai.gap_severity_threshold`; flags `ai_recommendations`, `ai_gap_analysis`, `ai_objectives`.
- **Edge cases:** EC-22.
- **Acceptance:**
  - [x] Recommendations draw only on the user's own data; owner checks reject unknown or foreign IDs, and dismissal fingerprints persist.
  - [x] Gaps link to the latest owned quiz result, confidence control, or review session represented by their evidence; objectives support manual add/edit and separately marked AI suggestions.
- **Tests / evals:** gate (dismissal persistence, evidence linkage, ownership). The labeled live corpus at `evals/llm/g44_quality.json` scores recommendation relevance, topic-level gap agreement, and objective coverage/actionability. Thresholds are configurable at 0.8, 0.7, and 0.85 respectively. The model scores remain unmeasured when the configured local adapter is unavailable.
- **Old ref:** 42, 45, 46.

### G4.5 AI eval harness, cost dashboard and hardening

- **Objective:** AI quality and spend are measured, visible and enforced.
- **B:**
  - Eval harness with a golden set per capability, nightly runs and a release gate. Thresholds are `Setting` rows (`ai.eval.threshold.<capability>`) so they can be tuned without a deploy; a capability below threshold fails the gate; a deliberately regressed prompt turns the harness red (self-test).
  - Cost dashboard (staff) reading audit records: calls, cache-hit rate, tokens and estimated cost by capability, user and day; per-user usage page; budget alert when spend crosses a configured fraction.
  - Confirmation tests that no AI feature sits on a save path and that killing any flag never breaks saving.
- **Contract (key entries):** `ai_costs` GET (staff); `ai_usage` GET (user).
- **F:** cost dashboard (tiles, daily bars, table, latest quality scores); user-facing usage and consent links in Settings; all AI flags toggle their UI.
- **Config:** the full AI flag set; `ai.eval.threshold.*`, `ai.cost_alert_fraction`.
- **Edge cases:** EC-22.
- **Acceptance:**
  - [x] AI feature flags gate their routes and UI; cost and usage reports aggregate the privacy-minimized audit ledger. Cost estimates require operator-supplied model rates.
  - [x] The nightly golden-contract harness records per-capability scores, applies `ai.eval.threshold.<capability>`, and fails below threshold; CI runs its regression self-test. `ai.eval.live=True` enables local model probes for content quality; default offline runs do not claim model quality.
- **Tests / evals:** the harness is the eval lane; gate (flag toggling, save-path independence).
- **Old ref:** 47, 48.

---
## 11. Wave G5: Platform (8 slices)

**Objective:** make Maarifa installable, integrable, portable, secure and operable at scale.
**Measurable outcome:** a documented REST API with tokens and rate limits; export and import round-trip; the app installs as a PWA and edits made offline sync without loss; OAuth and MFA work; the UI is available in Swahili; backups restore into a scratch database; users can delete their account and export their data; the app runs stateless behind two web instances.
**In scope (old plan):** A8.1-A8.8, A9.2, A9.4, A7.1, A7.4, A7.5, A9.10.

### G5.1 REST API, tokens and rate limiting

- **Objective:** a documented, versioned API that enforces exactly the same rules as the web UI.
- **B:**
  - DRF + OpenAPI (`drf-spectacular`) at `/api/v1/` with the schema at `/api/schema/`. Resources: topics, entries, tags, collections, bookmarks, search, decks/cards, due reviews. **Serializers contain no business logic**: views call the same service layer as the web views, so ownership and `has()` checks are identical (I-01, I-02).
  - `ApiToken(user, name, key_hash, prefix, scopes read|write, last_used_at, expires_at, revoked_at)`; the key is shown once and stored hashed. Session auth also works for same-site calls.
  - Cursor pagination; `ETag` plus `If-Match` mapped to `Entry.version` (stale write returns 412); `Idempotency-Key` header on creates (EC-10).
  - **Rate limiting:** Redis counters; `api.rate_limit_per_min` (user scope) returns 429 with `Retry-After`. **Login throttling** (`auth.login_attempts_per_min`, lockout window) with audit events (EC-42).
- **Contract:** the OpenAPI schema is the contract; conformance tests compare responses against it.
- **F:** Settings -> API tokens (create with scopes and expiry, copy once, revoke, last-used); link to API docs served from vendored assets (no CDN); a themed 429 page.
- **Config:** `api.rate_limit_per_min` (120), `auth.login_attempts_per_min` (10), `auth.lockout_minutes` (15); flag `rest_api`.
- **Edge cases:** EC-01, EC-10, EC-42.
- **Acceptance:**
  - [x] An automated **route-walk test** exercises every content resource with two users and verifies foreign detail reads, writes, and nested collection access return 404.
  - [x] Exceeding the cap returns 429; raising the user `Setting` changes the cap without a deploy.
  - [x] Revoked and expired tokens are rejected immediately; issued keys are hashed, shown once, and absent from captured logs.
  - [x] Success responses across resource reads and creates validate against generated OpenAPI schemas.
- **Tests / evals:** gate (RBAC parity, token lifecycle, 429, idempotency, ETag), schema conformance corpus eval.
- **Old ref:** 66, 69.

### G5.2 Import and export

- **Objective:** a learner's data is portable and trustworthy in both directions.
- **B:**
  - `Export(user, scope, format json|markdown|pdf, status, file, expires_at)`. Async Celery job writes to object storage and returns an **expiring signed URL**; `exports.max_mb` caps size. JSON is full fidelity (topics, entries, versions optional, tags, links, collections, bookmarks, decks, cards, goals). Markdown export is a zip with one folder per topic and front matter (title, tags, dates, state). PDF per topic via a maintained HTML-to-PDF library (ADR; default WeasyPrint).
  - `ImportJob(user, source, status, preview_report, options)`. Sources: Maarifa JSON (round trip), Markdown/Obsidian zip (front matter, wikilinks mapped to `[[e:id]]` in a second pass), CSV/TSV for cards. **Always dry-run first:** the preview report lists counts, warnings and conflicts before anything is written. Duplicate strategy per import: skip, merge, or rename.
  - Safety (EC-43): reject zip bombs (limits on total size, entry count and compression ratio), path traversal and absolute paths, non-UTF-8 text, oversize files; imported Markdown passes through the sanitizing pipeline; attachments pass through the G1.1 scanner.
- **Contract (key entries):** `export_create` POST, `export_status` GET (HTMX poll), `export_download` GET (signed); `import_upload` POST, `import_preview` GET, `import_confirm` POST.
- **F:** Export page (scope, format, progress, download); Import wizard: upload, preview report (counts, warnings, conflicts), choose duplicate strategy, confirm, progress, summary.
- **Config:** `exports.formats`, `exports.max_mb`, `exports.link_ttl_minutes` (30), `imports.max_mb`, `imports.max_entries`; flags `exports`, `imports`.
- **Edge cases:** EC-43.
- **Acceptance:**
  - [x] JSON export re-imports to an equivalent state (round-trip eval).
  - [x] Only formats listed in `exports.formats` are offered.
  - [x] A malicious zip is rejected with a clear message and writes nothing.
  - [x] Expired export links stop working and cleanup removes expired private artifacts.
- **Tests / evals:** gate (limits, traversal, dry-run writes nothing, duplicate strategies, signed URL expiry). **Corpus eval: export/import round trip for JSON, Markdown and CSV.**
- **Old ref:** 73.

### G5.3 Progressive Web App, offline and sync

- **Objective:** Maarifa installs, loads offline, and edits made offline sync without loss. This matters for learners on unreliable or metered connections.
- **B:**
  - Web app manifest and a service worker served from the site root (correct scope header). Offline shell plus cached static assets versioned by `pwa.cache_version`; bumping it invalidates caches.
  - Offline reading of the last `pwa.offline_entries` opened entries. Offline writes (new or edited entries) queue in IndexedDB and sync to `OfflineChange(user, device_id, client_op_id, payload, base_version, status, applied_at)`.
  - Sync endpoint is **idempotent by `client_op_id`**. **Conflict rule: never overwrite.** If the server version differs from `base_version`, create a **conflict copy** entry (title plus " (conflict, <date>)") and report it; no edit is ever lost (EC-44).
  - Security (EC-45): the service worker caches only a generic offline shell and static assets, never authenticated HTML; IndexedDB is partitioned by user and **all app caches and the user's queue are cleared on logout**; no tokens in storage.
  - **Data-light mode** (user setting): skips thumbnails and prefetching.
- **Contract (key entries):** `sync` POST `/sync/` (batch of ops -> per-op result `applied|conflict_copy|rejected`); `manifest` GET; `sw.js` GET.
- **F:** install prompt UI; offline banner; "3 changes waiting to sync" chip; conflict list page ("Review conflict copies") with compare and merge by hand; data-light toggle in Settings; offline-capable editor reusing the G0.5 draft logic.
- **Config:** `pwa.cache_version`, `pwa.offline_entries` (20), `ui.data_light` (user); flags `pwa`, `offline_mode`.
- **Edge cases:** EC-44, EC-45.
- **Acceptance:**
  - [x] The app is installable; the shell loads offline.
  - [x] Offline edits apply on reconnect; a conflicting edit becomes a conflict copy; replaying the same op changes nothing.
  - [x] Logout leaves no cached private data or queued ops on the device.
- **Tests / evals:** gate (sync idempotency, conflict copy, manifest validity), browser offline scenarios (Playwright offline mode). **Corpus eval: offline conflict scenarios.**
- **Old ref:** 70, 71.

### G5.4 OAuth sign-in and multi-factor authentication

- **Objective:** convenient sign-in and strong account protection.
- **B:**
  - Use one maintained library for both (default `django-allauth`, recorded in an ADR): Google and GitHub sign-in with state and PKCE validation. **Link an external account to an existing one only when the provider email is verified and matches** (EC-46). Disconnecting is blocked if it would leave no login method.
  - MFA: TOTP enrollment (QR generated server-side as SVG), single-use recovery codes, disabling requires re-authentication; `mfa.required_roles` setting lets an operator require MFA for staff and moderators. Active-sessions list with "log out other devices".
  - Provider secrets come only from deployment-wide environment variables. Maarifa has one shared sign-in flow and no tenant boundary before OAuth authentication, so tenant-specific credential selection is not part of this rollout.
- **Contract (key entries):** allauth URLs under `/accounts/`; `sessions` GET, `session_revoke` POST.
- **F:** provider buttons on login/register; Settings -> Security: MFA setup wizard, recovery codes (download/print), connected accounts, active sessions. All screens restyled to the design system.
- **Config:** `mfa.required_roles`; flags `oauth`, `mfa`.
- **Edge cases:** EC-42, EC-46.
- **Acceptance:**
  - [x] An OAuth login with an unverified provider email never links to an existing account.
  - [x] A user with MFA must present a valid TOTP; a recovery code works once.
  - [x] Revoking a session logs that device out immediately.
- **Tests / evals:** gate (flow validation, linking rules, TOTP, recovery single-use, session revoke), axe on all auth screens.
- **Old ref:** 67, 68.

### G5.5 Swahili and English interface

- **Objective:** the whole product is available in Swahili.
- **B:**
  - Extract all strings (`makemessages`), add `locale/sw/LC_MESSAGES`, compile in CI and fail on missing/fuzzy entries for the marked set. Correct plural forms and locale-aware date and number formatting.
  - Data-driven text is translatable too: `NotificationTemplate` gains a `locale` field; system `EntryTemplate` rows get per-language variants (P0: content is data).
  - A pseudo-locale (long, accented strings) in tests to catch layout breaks. Search stays on the `simple` configuration.
- **Contract:** `set_language` handled through the existing `ui.language` setting.
- **F:** language selector in Settings and the public footer; `<html lang>` set per request; layouts verified with long strings at 320px; axe `lang` rule green.
- **Config:** `ui.language` (user); the `sw` option appears now (I-08).
- **Edge cases:** EC-13.
- **Acceptance:**
  - [ ] Switching language changes every screen, email and system template; no untranslated string in the marked set.
  - [ ] No layout overflow with the pseudo-locale.
- **Tests / evals:** gate (catalog compile, locale resolution, plural forms), browser (pseudo-locale overflow check). A fluent human reviews the Swahili (OD-8).
- **Old ref:** new.

### G5.6 Backups, privacy and account deletion

- **Objective:** data is safe, portable and deletable on request.
- **B:**
  - **Backups:** scheduled `pg_dump` plus media snapshot to object storage via a `ScheduleConfig` row; retention `backups.retain_days`; encrypted at rest; a `restore_backup` management command and a **restore test into a scratch database** (a backup nobody has restored is not a backup).
  - **Account deletion:** user-initiated, requires re-authentication, then a grace period (`privacy.deletion_grace_days`, default 14) during which login cancels it; afterward a purge task removes all user data (content, attachments, versions, embeddings, search documents, events, tokens, tags, shares) and keeps only a minimal non-personal audit stub. Content a user shared into a space is removed or reassigned per the space policy.
  - **Consent records** for AI opt-in; "Download my data" reuses G5.2.
  - Document the mapping to the Kenya Data Protection Act, 2019 data-subject rights (access, rectification, erasure, portability) to concrete features. Only essential cookies are used (session, CSRF, language), so no cookie banner is needed; document that.
- **Contract (key entries):** `delete_account_request` POST, `delete_account_cancel` POST, `privacy` GET.
- **F:** Settings -> Privacy and data: export, delete account (typed confirmation, clear explanation of what is removed), a grace-period banner with a cancel action; a "Data we store" page generated from real behavior. Privacy policy and terms pages ship only with Brian's text (OD-7).
- **Config:** `backups.retain_days` (30), `privacy.deletion_grace_days` (14); backup `ScheduleConfig` row.
- **Edge cases:** EC-28, EC-47.
- **Acceptance:**
  - [ ] A backup is produced on schedule and restores into a scratch DB with row counts matching.
  - [ ] After the grace period, no row referencing the user remains (verified by a table-walk test).
  - [ ] Cancelling during the grace period fully restores access.
- **Tests / evals:** gate (backup produced, restore, deletion table-walk, grace cancel).
- **Old ref:** 74, plus new.

### G5.7 Calendar, tasks and the Pomodoro timer

- **Objective:** learning fits into the learner's day.
- **B:**
  - **Calendar:** `CalendarLink(user, token_hash, last_fetched_at, revoked_at)`; an iCal feed at a secret per-user URL (revocable, regenerable) containing lesson deadlines, schedule items and goal windows. Google Calendar push is deferred (ADR).
  - **Tasks:** `Task(user, title, notes, due_at, source topic|lesson null, workflow_state)` with a seeded `task` workflow (Todo, Doing, Done); owner-scoped; the dashboard shows the five nearest open tasks when the flag is enabled.
  - **Pomodoro:** `StudySession` (created in G2.1) gains start, pause, resume and stop endpoints with **server-authoritative timestamps** (the client timer is display only and survives reloads); paused intervals do not count; abandoned sessions are auto-closed by a sweep after `pomodoro.max_minutes`; completion emits `LearningEvent`s.
- **Contract (key entries):** `calendar_feed` GET `/calendar/<token>.ics`; `tasks` CRUD + `task_transition`; `pomodoro_start`, `pomodoro_pause`, `pomodoro_resume`, `pomodoro_stop` POST; `pomodoro_state` GET.
- **F:** Tasks page (quick add, HTMX status transitions); Settings -> Calendar (copy feed URL, regenerate); Pomodoro panel (header popover and focus-mode corner; start/pause/stop; break prompts; optional sound off by default; browser notification only with permission); respects reduced motion.
- **Config:** `task` workflow; `pomodoro.default_minutes` (25), `pomodoro.break_minutes` (5), `pomodoro.long_break_minutes` (15), `pomodoro.max_minutes` (120); flags `tasks`, `pomodoro`, `calendar`.
- **Edge cases:** EC-12, EC-29.
- **Acceptance:**
  - [x] The iCal feed contains the user's deadlines; regenerating the token kills the old URL.
  - [x] A completed Pomodoro appears in analytics; an abandoned one is handled by the documented rule.
  - [x] Task state follows its workflow; tasks are owner-scoped and shown on the dashboard behind the task flag.
- **Tests / evals:** full suite passes (1,882 passed, 14 warnings, 95.14% coverage); browser accessibility/responsive and visual lanes pass; feed contents and token lifecycle, session recording and auto-close, workflow-driven tasks, dashboard ownership, and isolation are covered.
- **Old ref:** 75, 76, 77.

### G5.8 Final hardening and scalable deployment

- **Objective:** close the platform: stateless, observable, secure, load-tested.
- **B:**
  - Prove statelessness: two web instances plus one worker plus one beat against managed Postgres, Redis and object storage; no local-filesystem state beyond temp files.
  - Security: strict **CSP** (no inline scripts; the design already avoids them), `Permissions-Policy`, `Referrer-Policy`, HSTS; `manage.py check --deploy` clean; `pip-audit` in CI; an automated **route-walk IDOR test** across every web and API route with two users; documented key-rotation procedure for `SETTINGS_ENCRYPTION_KEY` using multi-key Fernet (EC-47).
  - Load smoke test (k6 or Locust script in the repo) with budgets; monitoring and alerts (error rate, p95 latency, queue depth, failed tasks, disk); `docs/runbook.md` (restarts, backup restore, incident steps, secret rotation).
  - Final DoD sweep across every wave; record results in `docs/reference-inventory.md`.
- **Contract:** none new.
- **F:** final accessibility and visual sweep across every screen in both themes and both languages; performance audit with budgets in CI; themed error pages verified.
- **Config:** the complete catalogue in section 14 documented and seeded; any alert thresholds as settings.
- **Edge cases:** EC-01, EC-47.
- **Acceptance:**
  - [ ] Horizontal scaling works (two web instances); alerts fire in a drill.
  - [ ] CSP produces no console violations; route-walk IDOR test passes.
  - [ ] Every wave's definition of done is re-checked and recorded.
- **Tests / evals:** full suite plus the nightly eval set green on a production-shaped stack.
- **Old ref:** 78.

---

## 12. Wave G6: Community (3 slices)

**Objective:** make knowledge shareable without ever weakening privacy.
**Gate:** **OD-5.** Private and group spaces ship first; public spaces ship only behind their flag and a moderation design.
**Measurable outcome:** learners create private or group spaces, share selected topics and entries, discuss in threaded comments, follow opted-in public profiles, and copy shared roadmaps; a private space's content is invisible to non-members in both directions.
**In scope (old plan):** A6.1-A6.7.

### G6.1 Spaces and sharing

- **Objective:** content can live in, and be shared into, isolated spaces.
- **B:**
  - New `community` app. `Space(owner, name, slug, description, visibility private|group|public)`, `SpaceMembership(space, user, role FK, status invited|active|removed, invited_by)`. `has()` gains space scope; invitations by link or email with expiry (`spaces.invite_ttl_days`).
  - `Share(content_type, object_id, space or user, can_comment, can_copy, expires_at, created_by)`. Sharing is a **live, read-only view of sanitized content** with exactly the declared rights; revoke removes access immediately. Attachments are never exposed unless explicitly included.
  - **Leak prevention (EC-48):** a shared entry never reveals private titles through links (links to unshared items render as broken for non-owners), backlinks, tags or search. Shared-by-others content is searchable only under an explicit `scope=shared`.
  - Public spaces require `spaces.allow_public` plus the `public_spaces` flag, are `noindex` by default, support abuse reports (`Report(reporter, target, reason, status)`), a moderator role (`space.moderate`) with a moderation queue and bans, and rate limits on creation.
  - "Copy" (fork) of a shared item honors `can_copy` and creates an independent copy with attribution.
- **Contract (key entries):** `spaces`, `space`, `space_invite`, `share_create` POST, `share_revoke` POST, `shared_with_me` GET, `report_create` POST, `mod_queue` GET.
- **F:** Spaces list and detail; member management and invites; **share dialog** (target, rights, expiry, and a "what the other person will see" preview); Shared with me; initials avatars (no external images); public space page; report button; moderator queue.
- **Config:** `spaces.allow_public` (false), `spaces.invite_ttl_days` (7), `spaces.max_per_user`; flags `community`, `public_spaces`; space roles as `RoleAssignment` rows.
- **Edge cases:** EC-01, EC-48.
- **Acceptance:**
  - [ ] **Two-direction isolation:** non-members see nothing of a private space; members see only what is shared.
  - [ ] Revoking a share removes access at once; a shared entry exposes no private titles via links, tags or search.
  - [ ] `can_copy=false` blocks copying; public spaces are unreachable while the setting is off.
- **Tests / evals:** gate (isolation matrix, share rights, revoke, leak tests across links/tags/search, moderation), route-walk IDOR test extended to spaces.
- **Old ref:** 60, 61.

### G6.2 Groups and comments

- **Objective:** groups of learners collaborate asynchronously.
- **B:**
  - Group spaces with roles (owner, editor, viewer, moderator) through space-scoped `RoleAssignment`; leaving removes access.
  - `Comment(content_type, object_id, space, author, body_markdown, body_html, parent, created_at, edited_at, deleted_at)`, threaded to `community.max_comment_depth` (3), sanitized Markdown, an edit window, soft delete with a tombstone ("deleted"), allowed only where the share grants `can_comment`. Flood control and per-user rate limits. Reply and mention notifications reuse G2.4 (opt-in).
- **Contract (key entries):** `comments` GET (fragment, "load more"), `comment_create` POST, `comment_edit` POST, `comment_delete` POST, `mention_suggest` GET (space members only).
- **F:** threaded comment component (inline reply form, collapse thread, load more), `@mention` autocomplete limited to space members, moderator actions; works without JS as plain forms.
- **Config:** `community.max_comment_depth` (3), `community.comment_edit_minutes` (15), `community.comments_per_minute`; flag `comments`.
- **Edge cases:** EC-48.
- **Acceptance:**
  - [ ] Replies nest to the configured depth and no further; only users with comment rights can post.
  - [ ] Comment HTML is sanitized; leaving a group removes all access immediately.
- **Tests / evals:** gate (depth, permissions, sanitization, flood limits, role matrix).
- **Old ref:** 62, 63.

### G6.3 Follows, feed and shared roadmaps

- **Objective:** learners discover each other's public work and reuse shared roadmaps.
- **B:**
  - Public profiles are **opt-in** (`profile.public`, user setting; a username slug; display name; short bio). `Follow(follower, followee)` is possible only for opted-in profiles. `Block(user, blocked)` is honored everywhere: follows, comments, mentions, feed, search (EC-49).
  - The feed lists followees' **public shares** chronologically; unfollow stops it.
  - Shared roadmaps use the G6.1 share mechanism. **Copy to my roadmaps** creates an independent copy of modules and lessons; linked entries are copied only if `can_copy` allows, otherwise lessons keep their text and drop the link (EC-50).
- **Contract (key entries):** `profile` GET, `follow` POST, `unfollow` POST, `feed` GET, `block` POST, `roadmap_copy` POST (with a pre-copy summary).
- **F:** profile page; follow/unfollow button (`aria-pressed`); feed page; block control; copy-roadmap flow with a clear summary of what will and will not be copied.
- **Config:** `profile.public` (user, default false); flag `follows`.
- **Edge cases:** EC-49, EC-50.
- **Acceptance:**
  - [ ] A follow surfaces only the followee's public shares; a block removes all interaction both ways.
  - [ ] A copied roadmap is independent of the original; copying is refused when `can_copy` is false.
- **Tests / evals:** gate (opt-in enforcement, feed scoping, block matrix, independent copy).
- **Old ref:** 64, 65.

---
## 13. Edge-case catalogue

Phases reference these by ID. The agent must handle every ID named in a slice and add a test for it. If an edge case cannot be satisfied in scope, stop and ask (0.3).

| ID | Edge case | Required behavior | Slice |
|---|---|---|---|
| EC-01 | **IDOR / guessed URLs and forged ids** | Every object route returns 404 for non-owners; hidden form fields and ids are never trusted; an automated route-walk test with two users covers every route | G1.7, G5.1, G5.8, G6.1 |
| EC-02 | **Flag turned off while data exists** | UI hidden and routes 404; stored data untouched; turning the flag back on restores everything | all flagged slices |
| EC-03 | **Deleting content that other things reference** (links, collection items, lessons, cards, shares) | Soft delete first; references show an "unavailable" state, never a crash; purge cleans dependent rows; restore heals them | G0.3, G1.4, G1.5, G3.1, G3.3 |
| EC-04 | **Storage backend outage or missing file** | Serve a clear error, never a traceback; log and audit; the row is flagged, not deleted | G1.1 |
| EC-05 | **Concurrent edits** (two tabs/devices) | Optimistic locking; 409 with a conflict panel; never silently overwrite | G0.5, G1.2 |
| EC-06 | **Session expiry mid-write** | Draft stays in the browser; the user is returned to the edit after login; nothing is lost | G0.5 |
| EC-07 | **Restoring into a trashed parent** | 409 with a clear message (restore the parent first) | G0.3 |
| EC-08 | **Huge entries** | `editor.max_chars` enforced server-side; clear 422; preview endpoint still returns 413 on oversize | G0.5, G1.2, G1.6 |
| EC-09 | **Workflow redefined while records sit in a removed state** | The admin blocks deleting a state that is in use, or requires a mapping to a replacement state; a test covers it; records never end up in an undefined state | G1.7 |
| EC-10 | **Double submit, retries, duplicate requests** | Mutations are idempotent (tokens, `Idempotency-Key`, unique constraints); buttons disable on submit | G0.2, G0.3, G0.4, G1.5, G3.4, G3.6, G5.1 |
| EC-11 | **Lists at scale** (very large counts) | Server pagination everywhere; no unbounded queries; query budgets asserted | G0.2, G1.7 |
| EC-12 | **Time zones, DST, travel** | Store UTC; user zone for display and "today"; aggregates, streaks, goals, reminders and SRS use the user's local day; changing zones never loses or duplicates a day | G0.6, G2.1-G2.5, G3.4, G3.5, G5.7 |
| EC-13 | **Swahili and Unicode text** | NFKC normalization where needed; search uses `simple` + trigram; diacritics and emoji survive round trips | G0.4, G1.3, G5.5 |
| EC-14 | **Sort/filter parameter injection** | Whitelisted sort keys; invalid values fall back silently | G0.2 |
| EC-15 | **Empty and zero-result states** | Every list, chart and panel has a designed empty state with a next action | G0.2, G1.8, G2.2 |
| EC-16 | **Back/forward and shared URLs** | List state lives in the URL; HTMX uses `hx-push-url`; reload reproduces the view | G0.2 |
| EC-17 | **Tag normalization** | Trim, collapse spaces, NFKC, case-insensitive slug dedupe, length and count limits | G0.4 |
| EC-18 | **Duplicate uploads** | Per-owner checksum dedupe; reuse the stored object and say so | G1.1 |
| EC-19 | **Image metadata leaks (EXIF/GPS)** | Strip metadata on processing | G1.1 |
| EC-20 | **Abandoned/orphan uploads** | Pending rows and objects older than 24 hours are swept | G1.1 |
| EC-21 | **Large files and flaky networks** | Direct-to-storage upload with progress and retry; limits from settings | G1.1 |
| EC-22 | **AI unavailable, slow or over quota** | Fail-soft with a clear message; never on a save path; typed errors; flags and the kill switch work | G4.1-G4.5 |
| EC-23 | **XSS in snippets, labels, imports** | Highlight markup is allowlisted (`<mark>` only); everything else escaped or sanitized | G1.3, G1.4, G5.2 |
| EC-24 | **Very short or very long search queries** | Min and max length enforced; friendly message | G1.3 |
| EC-25 | **Index lag after save** | Index on commit via a fast task; the UI never depends on the index to show just-saved content | G1.3 |
| EC-26 | **Links to missing, trashed or non-owned items** | Broken-link rendering with a text cue; cross-owner links refused at save | G1.4 |
| EC-27 | **Collection cycles and depth** | Moving under a descendant is rejected; depth limited by `collections.max_depth` | G1.5 |
| EC-28 | **Append-only events vs account deletion** | Events are never edited; the privacy service may delete or anonymize them on content purge or account deletion | G2.1, G5.6 |
| EC-29 | **Idle tabs inflating study time** | Visibility and idle detection plus server-side duration clamp | G2.1, G5.7 |
| EC-30 | **Backfilled or late events** | Aggregates and streaks recompute deterministically from events | G2.3 |
| EC-31 | **Duplicate notifications** | Idempotency key per user, date and kind; retries never double-send | G2.4, G2.5, G3.5 |
| EC-32 | **Unverified or bouncing email** | Only verified addresses receive mail; bounces disable the channel | G2.4 |
| EC-33 | **Prerequisite cycles** | Rejected at write time, including long cycles | G3.1 |
| EC-34 | **Reorder races** | Atomic position rewrites in a transaction | G3.1 |
| EC-35 | **Schedule overload** | Deterministic generation; warn with the shortfall instead of failing | G3.2 |
| EC-36 | **Malformed cloze deletions** | Rejected with a precise error | G3.3 |
| EC-37 | **Review backlog after a break** | Catch-up mode with oldest-first and spread; caps from settings | G3.4 |
| EC-38 | **Time-zone change affecting due cards and reminders** | "Due" evaluated against the user's current local day; no card disappears or duplicates | G3.4, G3.5 |
| EC-39 | **Prompt injection via note content** | Content passed as delimited data; output schema-validated; no tools or network from model output; only the user's own text is sent | G4.1 |
| EC-40 | **Stale AI artifacts** | Content hash detects drift; stale summaries are marked, regeneration is explicit | G4.2 |
| EC-41 | **AI auto-applying changes** | AI output is only ever a suggestion until the user accepts | G4.3 |
| EC-42 | **Credential stuffing / brute force** | Login throttling with lockout window and audit; MFA available | G5.1, G5.4 |
| EC-43 | **Hostile or messy imports** | Zip-bomb, path-traversal and size limits; dry-run preview; sanitize; scan attachments | G5.2 |
| EC-44 | **Offline edit conflicts** | Never overwrite: create a conflict copy; ops are idempotent by `client_op_id` | G5.3 |
| EC-45 | **Service-worker cache leaking across users** | Per-user caches; clear caches and queues on logout | G5.3 |
| EC-46 | **OAuth account takeover via unverified email** | Link only on verified, matching email; block disconnecting the last login method | G5.4 |
| EC-47 | **Secret key rotation** | Multi-key Fernet procedure documented and tested; no downtime | G5.6, G5.8 |
| EC-48 | **Shared content leaking private information** | No private titles via links, backlinks, tags or search; explicit `scope=shared` | G6.1, G6.2 |
| EC-49 | **Blocked users** | A block removes follows, comments, mentions and feed items both ways | G6.3 |
| EC-50 | **Copying shared roadmaps with private links** | Copy only what `can_copy` allows; drop links to uncopyable entries and say so | G6.3 |

---

## 14. Config catalogue (P0)

Apply the three-question test (I-03). Each row is seeded by the slice that introduces it. Scope `g` = global, `u` = user, `s` = space.

### 14.1 Settings

| Key | Type | Default | Scope | Slice |
|---|---|---|---|---|
| `media.max_upload_mb` | int | 25 | g | existing |
| `media.allowed_types` | json | PNG, JPEG, WebP, GIF, PDF, TXT, MD, DOCX | g | existing |
| `media.thumbnail_sizes` | json | `[{"w":160,"h":160},{"w":640,"h":640}]` | g | G1.1 |
| `media.max_per_entry` | int | 20 | g | G1.1 |
| `search.page_size` | int | 20 | g,u | existing |
| `search.snippet_length` | int | 30 | g | existing |
| `search.min_query_length` | int | 2 | g | G1.3 |
| `search.palette_limit` | int | 8 | g | G1.3 |
| `search.fuzzy_threshold` | float | 0.3 | g | G1.3 |
| `editor.markdown_flavor` | str | `gfm-lite` | g | existing |
| `editor.max_chars` | int | 200000 | g | G0.5 |
| `editor.autosave_seconds` | int | 5 | g,u | G0.5 |
| `ui.page_size` / `ui.page_size_max` | int | 20 / 100 | g | G0.2 |
| `ui.theme` | str | `system` | g,u | G0.6 |
| `ui.language` | str | `en` | g,u | G0.6 / G5.5 |
| `ui.timezone` | str | `UTC` | g,u | G0.6 |
| `ui.density` | str | `comfortable` | g,u | G0.6 |
| `ui.data_light` | bool | false | u | G5.3 |
| `trash.retention_days` | int | 30 | g | G0.3 |
| `tags.max_per_item` / `tags.max_length` | int | 10 / 40 | g | G0.4 |
| `versions.max_per_entry` | int | 50 | g | G1.2 |
| `links.max_per_entry` | int | 200 | g | G1.4 |
| `collections.max_depth` / `collections.max_items` | int | 4 / 500 | g | G1.5 |
| `templates.max_per_user` | int | 50 | g | G1.6 |
| `onboarding.dismissed` | bool | false | u | G1.8 |
| `analytics.enabled` | bool | true | u | G2.1 |
| `analytics.min_session_seconds` / `analytics.max_event_seconds` | int | 30 / 1800 | g | G2.1 |
| `analytics.streak_grace_hours` | int | 6 | g | G2.3 |
| `analytics.streak_rest_days_per_week` | int | 1 | g,u | G2.3 |
| `analytics.milestones` | json | streak 7/30/100; minutes 600/3000 | g | G2.3 |
| `goals.default_daily_minutes` / `goals.max_per_user` | int | 30 / 10 | g | G2.3 |
| `notifications.quiet_hours` | json | `{"start":"21:00","end":"07:00"}` | g,u | G2.4 |
| `notifications.reminder_time` | str | `19:00` | g,u | G2.4 |
| `reports.weekly_send_day` | str | `sunday` | g | G2.5 |
| `paths.max_lessons_per_module` / `paths.default_lesson_minutes` | int | 100 / 30 | g | G3.1 |
| `paths.default_schedule` | json | 5 days/week, 45 min/day | g | G3.2 |
| `decks.max_cards_per_deck` | int | 5000 | g | G3.3 |
| `srs.intervals` | json | `[1,10]` (learning steps, minutes) | g | G3.4 |
| `srs.starting_ease` | float | 2.5 | g | G3.4 |
| `srs.graduating_interval_days` / `srs.max_interval_days` | int | 1 / 365 | g | G3.4 |
| `srs.lapse_penalty` | float | 0.2 | g | G3.4 |
| `srs.daily_new_cards` / `srs.daily_review_cap` | int | 20 / 200 | g,u | G3.3 |
| `srs.catchup_threshold` | int | 150 | g | G3.4 |
| `reminders.min_due` / `retention.window_days` | int | 10 / 30 | g | G3.5 |
| `quizzes.max_questions` | int | 100 | g | G3.6 |
| `ai.daily_call_budget` / `ai.burst_per_min` | int | 50 / 6 | g,u | G4.1 |
| `ai.model`, `ai.enabled_capabilities` | str / json | decided by OD-1 | g | G4.1 |
| `AIConsent.granted` | bool | false | u | G4.1 |
| `ai.context_max_chars` | int | 12000 | g | G4.1 |
| `ai.summary_max_words` / `ai.assistant_max_tokens` | int | 150 / 800 | g | G4.2 |
| `ai.quiz_default_count` / `ai.recommendation_count` | int | 5 / 5 | g | G4.3-4 |
| `ai.gap_severity_threshold` | float | 0.6 | g | G4.4 |
| `ai.eval.threshold.<capability>` | float | section 15 | g | G4.5 |
| `ai.cost_alert_fraction` | float | 0.8 | g | G4.5 |
| `api.rate_limit_per_min` | int | 120 | g,u | G5.1 |
| `auth.login_attempts_per_min` / `auth.lockout_minutes` | int | 10 / 15 | g | G5.1 |
| `exports.formats`, `exports.max_mb`, `exports.link_ttl_minutes` | json/int | all / 200 / 30 | g | G5.2 |
| `imports.max_mb` / `imports.max_entries` | int | 100 / 20000 | g | G5.2 |
| `pwa.cache_version` / `pwa.offline_entries` | int | 1 / 20 | g | G5.3 |
| `mfa.required_roles` | json | `["moderator"]` | g | G5.4 |
| `backups.retain_days` / `privacy.deletion_grace_days` | int | 30 / 14 | g | G5.6 |
| `pomodoro.default_minutes` / `.break_minutes` / `.long_break_minutes` / `.max_minutes` | int | 25 / 5 / 15 / 120 | g,u | G5.7 |
| `spaces.allow_public` | bool | false | g | G6.1 |
| `spaces.invite_ttl_days` / `spaces.max_per_user` | int | 7 / 20 | g | G6.1 |
| `community.max_comment_depth` / `.comment_edit_minutes` / `.comments_per_minute` | int | 3 / 15 / 6 | g,s | G6.2 |
| `profile.public` | bool | false | u | G6.3 |

### 14.2 Feature flags (all seeded off, enabled per wave as each slice lands)

`rich_editor`, `attachments`, `bookmarks`, `internal_links`, `collections`, `version_history` (existing) · `trash` (G0.3) · `tags` (G0.4) · `search`, `command_palette` (G1.3) · `entry_templates` (G1.6) · `onboarding` (G1.8) · `dashboard`, `progress_charts` (G2.2) · `streaks`, `goals` (G2.3) · `weekly_reports` (G2.5) · `roadmaps` (G3.1) · `study_schedules` (G3.2) · `flashcards` (G3.3) · `quizzes`, `self_assessment` (G3.6) · `ai`, `ai_summaries`, `ai_assistant` (G4.1-2) · `ai_tagging`, `ai_quizzes` (G4.3) · `ai_recommendations`, `ai_gap_analysis`, `ai_objectives` (G4.4) · `rest_api` (G5.1) · `exports`, `imports` (G5.2) · `pwa`, `offline_mode` (G5.3) · `oauth`, `mfa` (G5.4) · `tasks`, `pomodoro`, `calendar` (G5.7) · `community`, `public_spaces`, `comments`, `follows` (G6).

### 14.3 Workflows (data)

Existing: `topic`, `entry` (Draft, In progress, Reviewing, Mastered). New: `roadmap`, `lesson` (G3.1), `task` (G5.7).

### 14.4 Roles and permissions

Existing roles `owner, editor, viewer, moderator`; existing permissions `topic.publish, topic.edit, topic.delete, entry.create, entry.edit, entry.delete, space.moderate`. G1.7 adds `topic.view`, `entry.view`, `collection.view`, `bookmark.manage`, and `tag.manage` as seeded data rows; the default viewer can read owned content and manage personal bookmarks but cannot edit content. Other planned permissions (added as rows by the slice that needs them): `collection.manage`, `deck.manage`, `roadmap.manage`, `quiz.view`, `quiz.manage`, `self_assessment.manage`, `share.create`, `comment.create`, `comment.moderate`, `export.create`, `import.create`, `api.token.create`.

### 14.5 Schedules (`ScheduleConfig` rows)

Trash purge (daily) · attachment orphan sweep (hourly) · daily aggregate rollup · reminder sweep · weekly report generation (hourly sweep) · retention compute (nightly) · due-review sweep · stale Pomodoro sweep · export expiry sweep · backups · account-deletion purge.

---

## 15. Test and eval strategy

### 15.1 Lanes

| Lane | Command | Scope |
|---|---|---|
| Gate (default) | `pytest` | Models, services, views, HTMX fragment behavior, RBAC and ownership matrices, config resolution, contracts, security, deployment settings. Deterministic, local, free, fast. |
| Eval (corpus) | `pytest -m eval` | Golden corpora run as scheduled jobs: Markdown, search relevance, attachment policy, version round trip, aggregate rebuild, streaks, reports, SRS one-year simulation, retention rebuild, export/import round trip, offline conflicts, API schema conformance. |
| Eval (AI, paid) | `pytest -m eval_ai` | Nightly and pre-release; thresholds below; blocks release on regression. |
| Browser | `pytest -m browser` | Playwright flows and axe on every screen in light and dark. |
| Responsive | `pytest -m responsive` | 320 / 375 / 768 / 1280 / 1440: no horizontal scroll, primary actions reachable. |
| Visual | `pytest -m visual` | Reviewed baselines; at most 0.5% changed pixels. Refresh only after a human reviews the diff. |

CI blocks on: ruff, djlint, `makemigrations --check`, gate with a **95% coverage floor**, contrast gate, asset budgets, browser, responsive and visual lanes, and the README docs gate. Nightly: eval lanes.

### 15.2 Per-slice testing rules

- Every new view has: success, validation failure, unauthenticated, wrong-owner (404), flag-off (404), and HTMX-fragment tests.
- Every new model has constraint and ownership tests. Every new task has an idempotency test.
- Every new migration has a round-trip test when it touches existing data.
- Every new screen has an axe pass (light and dark) and a responsive check.
- Bug fixes ship a regression test and, where a corpus applies, a corpus case.

### 15.3 AI eval thresholds

| Capability | Metric | Threshold |
|---|---|---|
| summarize | faithfulness, coverage, length bound | >= 0.90 |
| explain | correctness and reading level | >= 0.85 |
| categorize | F1 vs labeled set | >= 0.80 |
| quiz | answer-key correctness; open-ended grade agreement | >= 0.95; >= 0.80 |
| recommend | relevance vs labeled set | >= 0.80 |
| gaps | agreement with human-labeled gaps | >= 0.70 |
| objectives | coverage and actionability | >= 0.85 |

---

## 16. Coverage matrix

Every one of the original 65 requested features, mapped to a slice. Nothing is dropped.

| Area | Feature | Slice |
|---|---|---|
| **1 Intelligent learning** | A1.1 AI summaries | G4.2 |
| | A1.2 AI explainer | G4.2 |
| | A1.3 Auto categorization and tagging | G0.4 (manual), G4.3 (AI) |
| | A1.4 Personalized recommendations | G4.4 |
| | A1.5 AI quizzes from entries | G4.3 |
| | A1.6 Knowledge gap identification | G3.6 (deterministic), G4.4 (AI) |
| | A1.7 Automatic learning objectives | G4.4 |
| **2 Knowledge management** | A2.1 Rich text + Markdown | existing, G1.6 |
| | A2.2 Code highlighting | existing (Pygments) |
| | A2.3 Attachments | existing, G1.1 |
| | A2.4 Internal linking | G1.4 |
| | A2.5 Full-text search | G1.3 |
| | A2.6 Bookmarks | G1.5 |
| | A2.7 Collections and folders | G1.5 |
| | A2.8 Version history | G1.2 |
| **3 Analytics** | A3.1 Dashboard | G2.2 |
| | A3.2 Hours and activity tracking | G2.1 |
| | A3.3 Daily/weekly/monthly stats | G2.1, G2.2 |
| | A3.4 Streaks and milestones | G2.3 |
| | A3.5 Completion percentages | G2.2 |
| | A3.6 Progress visualization | G2.2 |
| | A3.7 Consistency reports | G2.5 |
| **4 Learning paths** | A4.1 Roadmaps | G3.1 |
| | A4.2 Modules and lessons | G3.1 |
| | A4.3 Objectives and deadlines | G3.1 |
| | A4.4 Completed and pending lessons | G3.1 |
| | A4.5 Prerequisites | G3.1 |
| | A4.6 Study schedules | G3.2 |
| **5 Assessment and retention** | A5.1 Flashcards + SRS | G3.3, G3.4 |
| | A5.2 Automated quizzes | G3.6, G4.3 |
| | A5.3 Multiple-choice and open-ended | G3.6, G4.3 |
| | A5.4 Self-assessment | G3.6 |
| | A5.5 Retention tracking | G3.5 |
| | A5.6 Revision reminders | G3.5 |
| **6 Community** | A6.1 Public/private spaces | G6.1 |
| | A6.2 Share topics and entries | G6.1 |
| | A6.3 Collaborative groups | G6.2 |
| | A6.4 Comments and discussions | G6.2 |
| | A6.5 Peer sharing | G6.3 |
| | A6.6 Follow learners | G6.3 |
| | A6.7 Shared roadmaps | G6.3 |
| **7 Productivity** | A7.1 Calendar integration | G5.7 |
| | A7.2 Study reminders | G2.4 |
| | A7.3 Daily goals | G2.3 |
| | A7.4 Tasks and assignments | G5.7 |
| | A7.5 Pomodoro | G5.7 |
| | A7.6 Weekly reports | G2.5 |
| **8 Platform** | A8.1 PWA | G5.3 |
| | A8.2 Responsive mobile-first | every slice (I-13, DoD) |
| | A8.3 Dark/light themes | existing, G0.6 |
| | A8.4 REST API | G5.1 |
| | A8.5 OAuth | G5.4 |
| | A8.6 Export PDF/Markdown/JSON | G5.2 |
| | A8.7 Backups and recovery | G5.6 |
| | A8.8 Offline sync | G5.3 |
| **9 Security and infra** | A9.1 RBAC | existing, G1.7 |
| | A9.2 MFA | G5.4 |
| | A9.3 Audit logs | existing |
| | A9.4 Rate limiting | G5.1 |
| | A9.5 Background tasks | existing |
| | A9.6 Redis caching | existing |
| | A9.7 DB optimization | G1.7 |
| | A9.8 Logging and monitoring | G2.5 |
| | A9.9 CI/CD | existing |
| | A9.10 Scalable deployment | G0.1, G5.8 |
| **New in this plan** | Trash/soft delete, manual tags, optimistic locking, preferences, templates, onboarding, import, Swahili UI, privacy and account deletion | G0.3-G0.6, G1.6, G1.8, G5.2, G5.5, G5.6 |

---

## 17. Open decisions

Each has a default the agent may proceed with unless Brian overrides it. Only OD-1 blocks work, and only G4.1.

| ID | Decision | Default / recommendation | Blocks |
|---|---|---|---|
| **OD-1** | **How the AI gateway reaches a model.** Decided: run the swappable `services/llm` adapter through local Claude Code CLI; do not use a hosted API without explicit authorization. Keep the global `ai` flag off until the CLI is installed and authenticated on the web worker host. Local FastEmbed handles embeddings. See [ADR-18](docs/adr/adr-18-llm-local-runtime.md). | `CLAUDE.md` requires local Claude Code, prohibits hosted model APIs without explicit authorization, and requires a local `services/llm` adapter. Local FastEmbed keeps embedding text on-device. | G4.1 |
| OD-2 | Primary deploy host | Scalingo (already supported); Vercel stays demo-only (ADR-05) | none (decided in G0.1) |
| OD-3 | Object storage provider | An S3-compatible store with no egress fees (Cloudflare R2 is a good fit); verify current pricing before choosing | G1.1 |
| OD-4 | Charting | Server-rendered SVG components; add a small JS chart library only if a required chart cannot be drawn in SVG | G2.2 |
| OD-5 | Community safety model | Private and group spaces first; public spaces behind `public_spaces` plus a moderation design | G6.1 |
| OD-6 | Transactional email provider | Agent proposes two options in an ADR (cost, deliverability to East Africa, SMTP vs API) | G2.4 |
| OD-7 | Privacy policy and terms text | Brian provides (ideally lawyer-reviewed for the Kenya Data Protection Act); pages are omitted until then | G1.8, G5.6 |
| OD-8 | Swahili translation review | A fluent human reviews machine-assisted translations before release | G5.5 |
| OD-9 | PDF library | WeasyPrint by default; revisit if rendering is inadequate | G5.2 |
| OD-10 | Monetization | Out of scope (ADR-15); separate plan if wanted | none |

---

### G5.7 implementation contract

- `GET /tasks/` is login required and returns 404 unless `tasks` is enabled. `POST /tasks/` creates an owner-scoped task; `POST /tasks/<id>/edit/` and `/delete/` mutate only an owned task; `POST /tasks/<id>/transition/` moves only through configured `task` workflow edges. HTMX mutations return the affected list item.
- `GET /settings/calendar/` is login required and gated by `calendar`. `POST /settings/calendar/regenerate/` revokes the previous active link, issues a high-entropy URL token, stores only SHA-256, and shows the URL once. `GET /calendar/<token>.ics` is an unauthenticated read-only feed; unknown, revoked, or disabled links return 404. Responses are private and no-store. Feed events cover owned lesson due dates, active schedule items, and the next 31 days of daily/weekly goal windows. Calendar token paths are redacted in request logs.
- `GET /pomodoro/` returns server state; `POST /pomodoro/start/`, `/pause/`, `/resume/`, and `/stop/` require login and the `pomodoro` flag. Server timestamps define elapsed seconds, bounded by `pomodoro.max_minutes`; paused intervals do not count and focus completion requires the configured default duration. A user-row lock serializes active-session creation. Each stop emits `study.session` through the analytics event service and writes the associated `StudySession`.
- Celery task `productivity.tasks.sweep_pomodoros` runs every five minutes and closes over-age sessions at the configured cap. Runtime defaults are 25/5/15/120 minutes. Task lifecycle seed is Todo → Doing → Done, with Pause and Reopen edges.
- iCalendar output is RFC 5545 text with escaped values, UTF-8-safe 75-octet line folding, stable event UIDs, UTC timestamps, and local all-day dates. No calendar dependency is added.

## 18. Status tracker

The agent updates this table when a slice merges (and mirrors it in the README). Statuses: `Todo`, `In progress`, `Done`, `Blocked`.

| Slice | Name | Status | Merged | Notes |
|---|---|---|---|---|
| G0.1 | Baseline audit and consolidation | Done | 2026-12-15 | Baseline audited and docs consolidated. |
| G0.2 | HTMX foundation and the standard list | Done | 2026-12-15 | Merged; CI, browser, responsive, visual, and Vercel deployment checks pass. |
| G0.3 | Soft delete and trash | Done | 2026-12-15 | Merged as PR #17; 1,142 tests, lint, migration check, focused suite pass. |
| G0.4 | Manual tags | Done | 2026-12-15 | Merged as PR #18; implementation, lint, migration checks, Chromium acceptance, and 1,176 tests pass. |
| G0.5 | Entry titles, optimistic locking, draft safety | Done | 2026-12-15 | Merged to `main` as `38f92c3`; 1,182 tests, lint, migration checks, browser acceptance, and visual checks pass. |
| G0.6 | Account and preferences | Done | 2026-12-15 | User-scoped preferences, request activation, settings page, live theme toggle; 1,191 tests, lint, migration checks, and Chromium checks pass. |
| G1.1 | Attachment post-processing and direct uploads | Done | 2026-12-16 | Merged as `71df291`; scanner, thumbnails, direct uploads and cleanup shipped; full suite and browser lanes pass. |
| G1.2 | Version history and restore | Done | 2026-12-16 | Immutable snapshots, optimistic restore, pin-aware pruning, owner-scoped word diffs, and flag-gated history UI; full suite 1,272 passed, browser lane 61 passed, focused eval and responsive checks pass. |
| G1.3 | Search and the command palette | Done | 2026-12-16 | Owner-scoped FTS/trigram search, on-commit Celery indexing, idempotent chunked rebuild, filters/snippets, keyboard palette, and 10k-entry p95 eval; full suite 1,290 passed, search/browser/axe and visual lanes pass. |
| G1.4 | Internal links and backlinks | Done | 2026-12-16 | Owner-scoped topic/entry links, broken-link recovery, backlinks, keyboard picker, sanitizer integration, contract and Markdown eval; 1,302 tests pass, browser/axe and responsive checks pass. |
| G1.5 | Collections and bookmarks | Done | 2026-12-16 | Owner-scoped collections/bookmarks, depth and item limits, cycle rejection, reorder controls, progressive bookmark buttons, feature gates, and collection.manage RBAC. Follow-up verification: 11 focused tests, browser tree/bookmark flow, RBAC denial, and Ruff pass. The 10k-entry palette p95 issue (247 ms vs 150 ms) belongs to G1.3. |
| G1.6 | Entry templates and focus-mode editor | Done | 2026-12-16 | Six sanitized system templates, owner-scoped personal templates with a transactional per-user cap, template picker/save/edit/delete flow, and keyboard-first focus/split editor controls. Added root-relative static URLs so editor modules load on nested entry routes. Focused gate/browser suite: 31 passed; template corpus eval passed. |
| G1.7 | RBAC sweep and database optimization | Done | 2026-12-16 | Explicit grants and two-user route coverage, workflow deletion guards, DEBUG-only demo seeding, and EXPLAIN-backed trash index shipped. On 10k entries, measured p95: topics 57.2 ms, topic detail 52.1 ms, search 136.0 ms; all G1.7 targets pass. Focused G1.7 suite: 331 passed; final CI passes the full suite and browser, responsive, and visual lanes. |
| G1.8 | Public site v2 and onboarding | Done | 2026-12-17 | Public marketing and metadata refresh, privacy-minimized onboarding search event, real-data checklist, idempotent sample topic and notes, responsive/axe first-note eval under 120 seconds. CI regressions fixed: database access markers, RBAC guards, template lint, and theme-transition timing. Search palette latency follow-up completed in G2.1; the 10k-entry eval now passes its 150 ms p95 budget with GiST word-similarity indexes. |
| G2.1 | Learning events and daily aggregates | Done | 2026-12-17 | Append-only owner-scoped events, retry-safe beacon, tracking opt-out, active-time and idle safeguards, privacy detachment, local-timezone daily rollups, rebuild command and corpus eval. Added GiST trigram indexes and index-oriented word similarity for the 10k-entry palette budget. Full suite: 1,433 passed, 1 skipped, 95.63% coverage; search eval, browser, responsive, visual, lint, migration, contrast and asset-budget checks pass. |
| G2.2 | Dashboard, heatmap and progress | Done | 2026-12-17 | Aggregate-backed owner-scoped dashboard; workflow progress; 53-week SVG heatmap and data table; period switching; accessibility, responsive and reviewed visual baselines. Full suite 1,447 passed, 1 skipped. |
| G2.3 | Streaks, milestones and goals | Done | 2026-12-17 | Aggregate-backed streaks, idempotent configurable milestones, owner-scoped daily/weekly goals, timezone rebuilds and responsive dashboard integration; targeted browser/eval and visual checks pass. |
| G2.4 | Notifications service and study reminders | Done | 2026-12-17 | Contracted Postmark sender, verified email preferences, opt-out-safe reminder claims, quiet hours and bounce suppression. Full suite before final form-error test: 1,498 passed, 1 skipped, 95.46% coverage; final focused gates: 137 passed. Live provider activation remains an operator setup step. |
| G2.5 | Weekly reports and observability | Done | 2026-12-17 | Local-week snapshots with active-day consistency, top tags and streak; verified opt-in email through G2.4 with durable retry-safe claims; owner-scoped report pages; dependency readiness, token-protected Prometheus metrics, structured JSON request/task logs, and staff status with latest task outcomes. Full suite: 1,502 passed, 1 skipped; the two stale seed-state assertions were updated and focused rerun passed (8 tests).
| G3.1 | Roadmaps, modules, lessons, prerequisites | Done | 2026-12-18 | Owner-scoped roadmap CRUD, ordered modules and lessons, workflow-driven progress, hard/soft prerequisites with full cycle rejection, entry-unavailable handling, atomic moves/reordering, responsive accessible UI. Full suite: 1,522 passed, 1 skipped. |
| G3.2 | Study schedules | Done | 2026-12-18 | Deterministic prerequisite-first scheduling within selected weekdays and daily minutes; overload warnings report unscheduled lessons and the capacity shortfall; regeneration preserves done items; configurable defaults, owner-scoped schedule/status routes, responsive week/agenda views, and live capacity hint. Full suite: 1,532 passed, 1 skipped. |
| G3.3 | Decks and cards | Done | 2026-12-18 | Owner-scoped decks and basic/cloze cards, sanitized content, source-note links, suspend/bury controls, accessible responsive card selection, cloze eval corpus, and feature/config seeds. Full suite: 1,580 passed, 1 skipped, 95.51% coverage; browser, responsive, lint, migration, contrast, and asset-budget checks passed. |
| G3.4 | Spaced-repetition scheduler and review session | Done | 2026-12-18 | Configurable deterministic scheduler, owner-scoped timezone-aware queues, daily caps and oldest-first catch-up, idempotent grading with exact-state undo, append-only review events, accessible keyboard review flow, and frozen one-year eval. Full suite: 1,635 passed, 1 skipped, 95.24% coverage; eval, browser, responsive, lint, migration, contrast, and asset-budget checks passed. |
| G3.5 | Retention tracking and revision reminders | Done | 2026-12-18 | Deterministic owner-scoped rolling retention snapshots from ReviewLog, rebuild command and nightly task, accessible dashboard/deck SVG chart and weak-topic links, topic-scoped review queues, and DST-safe opt-in due-review reminders using existing email preferences and idempotency. Full suite: 1,660 passed, 1 skipped; retention eval, browser, responsive, visual, lint, migration, and system checks pass. |
| G3.6 | Manual quizzes and self-assessment | Done | 2026-12-18 | Owner-scoped manual quiz authoring and immutable seeded attempts; deterministic MC scoring and open-answer self-grades; full confidence-rating history with latest-rating needs-review ranking alongside quiz misses and retention; responsive quiz, result and topic controls; role/flag defaults. Dashboard integration coverage added 2026-12-19 to verify quiz misses and confidence reach the learner's Needs review panel. Ranking comparison artifacts: `/tmp/g3-6/critique/` (third-round mean-aggregation verdict). Full suite: 1,688 passed, 1 skipped; browser, responsive, axe, lint, migrations, contrast and asset-budget checks pass. |
| G4.1 | Gateway, contract, embeddings, isolation guard | Done with concerns | 2026-12-19 | Local Claude Code and FastEmbed adapters, versioned prompt registry, typed gateway envelopes, owner-scoped vectors, and shared runtime gates across UI, workers, and calls. Burst default aligned to plan at six/minute. Gateway, adapter, embedding and AST checks passed in the 2026-12-19 full suite. Live CLI round-trip remains unverified because Claude Code is not installed in this environment. |
| G4.2 | Summaries and explanations | Done with concerns | 2026-12-18 | Async hash-checked summaries, owner-scoped explanation routes, polling and no-JS status pages, bounded/audited gateway outputs, and feature/config defaults shipped. Full suite: 1,731 passed, 95.15% coverage; browser, responsive, recorded eval, lint, migrations, contrast, and asset gates pass. Paid model-quality eval remains unrun because local Claude Code is unavailable here. |
| G4.3 | Suggested tags, generated cards and quizzes, AI grading | Done with concerns | 2026-12-19 | Owner-scoped delayed hash-checked tag suggestions with accept/dismiss, separate editable card proposals, validated AI quizzes, and batched rubric-based grading stored on immutable attempts; accepted-only tag filters/search and dashboard integration. Full suite: 1,759 passed, 95.15% coverage; accessibility, responsive and visual browser lanes, lint, migrations, contrast and asset budgets passed. Paid tagging/quiz quality thresholds remain unverified because the local Claude CLI is unavailable; checked-in fixture eval passed. |
| G4.4 | Recommendations, gaps, objectives | Done with concerns | 2026-12-19 | Owner-scoped Study next recommendations use recent owned activity and embeddings; stale/foreign content is filtered and dismissals persist. G3.6 evidence-backed gaps link to contributing quiz, confidence and review sources; topic objectives support manual editing and flagged AI suggestions. Labeled live quality corpus and configurable thresholds (0.8 relevance, 0.7 gap agreement, 0.85 objectives quality) are checked in; model scores remain unmeasured because the local Claude CLI is unavailable. |
| G4.5 | AI eval harness, cost dashboard, hardening | Done with concerns | 2026-12-19 | Per-capability offline golden-contract eval with configurable thresholds and regression self-test; optional live labeled probes for all capabilities; nightly ScheduleConfig task and CI release gate; Settings-linked owner usage and consent pages; permission-gated operator dashboard with latest quality scores and model provenance; configurable token-rate estimates and persisted rolling budget alerts. Offline contract self-test passed for all ten capabilities in CI-equivalent local validation. Live quality evals require `ai.eval.live=True` and local adapters; cost estimates require operator-supplied rates. |
| G5.1 | REST API, tokens, rate limiting | Done | 2026-12-19 | Versioned DRF resources, session and hashed bearer auth, sidecar OpenAPI docs, Redis user throttles, audited login lockout, ETags, idempotency, and token settings UI. Ten focused API acceptance tests pass. The full 2026-12-19 repository run passed all 1,865 collected tests; earlier local latency and visual baseline failures did not reproduce. |
| G5.2 | Import and export | Done | 2026-12-19 | Owner-scoped Celery JSON/Markdown/PDF exports to private storage with expiring signed downloads and daily artifact cleanup; dry-run JSON, Markdown/Obsidian, and CSV/TSV card imports with atomic skip/merge/rename confirmation. Safety checks cover archive paths, ratios, sizes, UTF-8, YAML, Markdown, object remapping, and no-write previews. The full 2026-12-19 repository run passed all 1,865 collected tests; adding the WSGI/ASGI import smoke test raises aggregated coverage to 95.06%, above CI's 95% gate. Scalingo's `Aptfile` installs Pango for PDF rendering. |
| G5.3 | PWA, offline and sync | Done with concerns | 2026-12-19 | Root manifest/worker, cached offline shell, user-partitioned snapshots/queue, idempotent sync/conflict copies, account cleanup, data-light setting, install prompt and conflict review. Full suite: 1,804 passed, 14 warnings; live worker offline-shell browser test and 10 DB sync/corpus tests pass. System, migration, template, JS syntax, Ruff, and 58 KiB authored-JS budget checks pass. Browser install prompt firing was not exercised in headless Chromium. |
| G5.4 | OAuth and MFA | Done | 2026-12-19 | Deployment-wide Google/GitHub credentials, PKCE and state, verified-email linking rules, one-time TOTP/recovery code validation, role-enforced MFA, and immediate single-session revocation. Account and G5.4 tests plus OAuth policy eval pass. |
| G5.5 | Swahili and English interface | Done with concerns | 2026-12-19 | Language preference/cookie selection, locale-specific notification and system entry templates, selected marked Swahili strings, catalog compile gate, and 320px pseudo-locale check. 58 focused tests pass. 29 of 896 extracted application messages are translated; most screens remain English, and the accepted implementation does not yet provide whole-product Swahili. |
| G5.6 | Backups, privacy, account deletion | Done with concerns | 2026-12-19 | Nightly encrypted PostgreSQL/private-media backup with 30-day retention, disposable database/media restore verification, live data inventory, re-authenticated 14-day account-deletion grace/cancel, deletion table walk, and Kenya DPA engineering map. Focused tests: 66 passed; CI-equivalent scratch restore verified 84 tables and media bytes. OD-7 owner-written policy/terms remain unpublished; production secret and private S3-compatible storage setup remains an operator step. |
| G5.7 | Calendar, tasks, Pomodoro | Done | 2026-12-19 | Owner-scoped workflow tasks with dashboard summary, hashed revocable iCalendar feed, server-timed pause/resume Pomodoro sessions, analytics events, and five-minute abandonment sweep. Full suite: 1,882 passed, 14 warnings, 95.14% coverage; browser accessibility/responsive and visual checks pass. CI lint, contrast, asset budgets, migration check, AI contract gate, and encrypted backup restore pass. |
| G5.8 | Final hardening and scalable deployment | Todo | | |
| G6.1 | Spaces and sharing | Todo | | |
| G6.2 | Groups and comments | Todo | | |
| G6.3 | Follows, feed, shared roadmaps | Todo | | |

**Previously completed (old plan):** Phases 1-16 (Postgres, Redis, Celery, object storage, CI/CD, `core`, `Setting`, accessor, flags, workflows, RBAC, notifications and schedules, audit, Markdown pipeline, entry migration, editor, attachments) and the frontend phases F1-F11 (design system, shell, components, auth surfaces, learner pages, authoring, lifecycle, QA gates, performance, workspace rail and redesign). Old F12 (production hardening) is folded into G5.8.

---

## 19. Kickoff prompt

Paste this to the coding agent to start:

> Read `plan.md` completely. Then start with **G0.1 (Baseline audit and consolidation)**. Before changing anything, print a triage block (size, test lanes, files likely touched, branch name, edge cases in scope). Inspect the repository and verify every claim in section 2 against the code. Fix every link to deleted planning files (the README docs gate will fail otherwise). Do not start G0.2 until G0.1 is merged and the status tracker is updated. For every slice that follows: build the backend half first and write its contract block, then build the frontend half against that contract, ship tests and evals in the same commit, check every invariant in section 0.2, and stop and ask if anything in section 0.3 applies. Report commands run, results, files changed, limitations and deviations after each slice.
