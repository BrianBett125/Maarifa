# Reference Inventory — Learning Log (Python Crash Course 3e, Ch. 18–20)

Phase 0 deliverable. Every claim below was read from the pinned source, not inferred.

## Provenance

- Official source: `github.com/ehmatthes/pcc_3e`, commit `3690082cad0aad58cedb4face741aa025d6e8d73` (2026-03-24), subject "Update references to Upsun.", shallow-cloned to `/tmp/pcc_3e`.
- Reference of record: `chapter_20/deploying_learning_log` (the complete, styled, deployment-prepared final state). `chapter_20/styling_learning_log` is the same app before deployment files were added; both were inspected.
- Author pages read: `ehmatthes.github.io/pcc_3e/new_in_3e/`, `ehmatthes.github.io/pcc_3e/updates/deploying_django/` (verified against its raw markdown source), `ehmatthes.github.io/pcc_3e/`.
- Reference was run locally (see "How to run the reference"): `chapter_20/styling_learning_log` migrated and served on Django 5.2.19 / Python 3.14.
- Reference screenshots captured at `reference/screenshots/` (10 PNGs): headless Chrome 158, Bootstrap 5.3.8 CSS confirmed applied on every page, page content asserted. See §8.

---

## 1. Verified inventory of the official final state

### 1.1 Models — `learning_logs/models.py`

**Topic**
- `text = models.CharField(max_length=200)`
- `date_added = models.DateTimeField(auto_now_add=True)`
- `owner = models.ForeignKey(User, on_delete=models.CASCADE)`
- `__str__` returns `self.text`

**Entry**
- `topic = models.ForeignKey(Topic, on_delete=models.CASCADE)`
- `text = models.TextField()`
- `date_added = models.DateTimeField(auto_now_add=True)`
- `Meta.verbose_name_plural = 'entries'`
- `__str__` returns `f"{self.text[:50]}..."`

`accounts/models.py` is empty (Django's built-in `auth.User` is used, no custom user model).

Note: there is **no** `updated`/`date_modified` field on `Entry`. The plan makes edit-tracking optional; the reference does not track it.

### 1.2 Forms — `learning_logs/forms.py`

- `TopicForm(ModelForm)`: `model = Topic`, `fields = ['text']`, `labels = {'text': ''}`
- `EntryForm(ModelForm)`: `model = Entry`, `fields = ['text']`, `labels = {'text': ''}`, `widgets = {'text': forms.Textarea(attrs={'cols': 80})}`
- `accounts` has **no** `forms.py`; registration uses `django.contrib.auth.forms.UserCreationForm` directly.

### 1.3 Views — `learning_logs/views.py`

| View | Decorator | Behaviour |
|---|---|---|
| `index(request)` | none | renders `learning_logs/index.html` |
| `topics(request)` | `@login_required` | `Topic.objects.filter(owner=request.user).order_by('date_added')` |
| `topic(request, topic_id)` | `@login_required` | `Topic.objects.get(id=topic_id)`; `if topic.owner != request.user: raise Http404`; `entries = topic.entry_set.order_by('-date_added')` |
| `new_topic(request)` | `@login_required` | on valid POST: `form.save(commit=False)`, `owner=request.user`, `save()`, redirect `learning_logs:topics` |
| `new_entry(request, topic_id)` | `@login_required` | `topic = Topic.objects.get(id=topic_id)`; on valid POST sets `entry.topic = topic`, redirect `learning_logs:topic` |
| `edit_entry(request, entry_id)` | `@login_required` | `entry = Entry.objects.get(id=entry_id)`; `topic = entry.topic`; `if topic.owner != request.user: raise Http404` |

Authorization pattern: **`raise Http404`** on ownership mismatch (not 403). Lookups use `.get(id=...)`, **not** `get_object_or_404`.

### 1.4 Accounts — `accounts/views.py`, `accounts/urls.py`

- `register(request)`: `UserCreationForm`; on valid → `form.save()`, `login(request, new_user)`, redirect `learning_logs:index`.
- `accounts/urls.py`: `app_name='accounts'`;
  - `path('', include('django.contrib.auth.urls'))` → supplies `login/`, `logout/`, `password_change/`, `password_change/done/`, `password_reset/` (and its sub-paths).
  - `path('register/', views.register, name='register')`.

### 1.5 URL patterns

`ll_project/urls.py`: `admin/` → admin; `accounts/` → `accounts.urls`; `''` → `learning_logs.urls`.

`learning_logs/urls.py` (`app_name = 'learning_logs'`):

| Path | Name | View |
|---|---|---|
| `''` | `index` | `views.index` |
| `topics/` | `topics` | `views.topics` |
| `topics/<int:topic_id>/` | `topic` | `views.topic` |
| `new_topic/` | `new_topic` | `views.new_topic` |
| `new_entry/<int:topic_id>/` | `new_entry` | `views.new_entry` |
| `edit_entry/<int:entry_id>/` | `edit_entry` | `views.edit_entry` |

**This differs from the plan's §5 route table**, which guessed `/topics/new/` for topic creation. The reference uses `/new_topic/` at the project root (not nested under `/topics/`).

### 1.6 Templates

Templates resolve from two places: per-app `templates/` dirs (via `APP_DIRS`) and a project-level `templates/` dir (via `TEMPLATES.DIRS = [BASE_DIR / 'templates']`, used only for `404.html`/`500.html`).

| Template | Key content (verified) |
|---|---|
| `learning_logs/base.html` | `<title>Learning Log</title>`; `{% load django_bootstrap5 %}` + `bootstrap_css` + `bootstrap_javascript`; navbar `navbar navbar-expand-md navbar-light bg-light mb-4 border` with brand link, **Topics** link (`me-auto`), account block (`ms-auto`): if authenticated `Hello, {{ user.username }}.` else **Register** + **Log in** links; if authenticated a POST form `Log out` (`btn btn-outline-secondary btn-sm`); blocks `page_header` and `content` |
| `learning_logs/index.html` | hero: `p-3 mb-4 bg-light border rounded-3` wrapper, `h1.display-3` "Track your learning.", `p.lead` description, `btn btn-primary btn-lg` **Register »** linking to `accounts:register` |
| `learning_logs/topics.html` | `h1` Topics; `ul.list-group` of topic links; empty state "No topics have been added yet."; "Add a new topic" link |
| `learning_logs/topic.html` | `h1` = topic text; "Add new entry" link; per entry a `div.card` with `h4.card-header` = `{{ entry.date_added\|date:'M d, Y H:i' }}` + "edit entry" link, and `div.card-body` = `{{ entry.text\|linebreaks }}`; empty state "There are no entries for this topic yet." |
| `learning_logs/new_topic.html` | "Add a new topic:"; POST form; `{{ form.as_div }}`; button "Add topic" |
| `learning_logs/new_entry.html` | link back to topic; "Add a new entry:"; POST form; `{{ form.as_div }}`; button "Add entry" |
| `learning_logs/edit_entry.html` | link back to topic; "Edit entry:"; POST form; `{{ form.as_div }}`; button "Save changes" |
| `accounts/.../login.html` | `page_header` "Log in to your account."; `{% load django_bootstrap5 %}`; `{% bootstrap_form form %}`; `{% bootstrap_button button_type="submit" content="Log in" %}` |
| `accounts/.../register.html` | POST form; `{{ form.as_div }}`; button "Register" |
| `templates/404.html` | `page_header` "The item you requested is not available. (404)" |
| `templates/500.html` | `page_header` "There has been an internal error. (500)" |

All state-changing forms use `{% csrf_token %}`; logout is a **POST** form.

### 1.7 Settings — `ll_project/settings.py`

> Describes the *reference* app as captured in Phase 0. Maarifa's own settings
> diverged in Phase 1 (PostgreSQL from `DATABASE_URL`, no SQLite); §12 is the
> current truth for this repository.

- `INSTALLED_APPS`: `learning_logs`, `accounts`, `django_bootstrap5`, then the Django defaults.
- `MIDDLEWARE`: Django defaults only (`Security`, `Session`, `Common`, `Csrf`, `Auth`, `Messages`, `XFrameOptions`).
- `TEMPLATES`: `DIRS = [BASE_DIR / 'templates']`, `APP_DIRS = True`.
- `DATABASES`: SQLite at `BASE_DIR / 'db.sqlite3'`.
- `STATIC_URL = 'static/'`; no `STATICFILES_DIRS`, no custom static files (Bootstrap comes from `django-bootstrap5`).
- `LOGIN_REDIRECT_URL = 'learning_logs:index'`, `LOGOUT_REDIRECT_URL = 'learning_logs:index'`, `LOGIN_URL = 'accounts:login'`.
- `SECRET_KEY` is hardcoded (the book's value); `DEBUG = True`; `ALLOWED_HOSTS = []`.
- A `platformshconfig` block runs only on Platform.sh: sets `DEBUG = False`, appends `.platformsh.site`, `SECRET_KEY = config.projectEntropy`, and rebuilds `DATABASES` on the Platform.sh PostgreSQL credentials.

### 1.8 Migrations

- `learning_logs`: `0001_initial` (Topic), `0002_entry` (Entry), `0003_topic_owner` (adds `owner` FK).
- `accounts`: `migrations/__init__.py` only.

### 1.9 Deployment files — `chapter_20/deploying_learning_log`

- `.platform.app.yaml`: `name: ll_project`, `type: "python:3.10"`, `relationships: database: "db:postgresql"`, `start: "gunicorn -w 4 -b unix:$SOCKET ll_project.wsgi:application"`, `/static` location, build hook (`pip install -r requirements.txt`, `-r requirements_remote.txt`, `collectstatic`), deploy hook (`manage.py migrate`).
- `.platform/routes.yaml`, `.platform/services.yaml`, `.platform/local/*`.
- `requirements.txt`: `asgiref==3.5.2`, `beautifulsoup4==4.11.1`, `Django==4.1b1`, `django-bootstrap5==21.3`, `platformshconfig==2.4.0`, `soupsieve==2.3.2.post1`, `sqlparse==0.4.2`.
- `requirements_remote.txt`: `gunicorn`, `psycopg2`.
- `.gitignore`: `ll_env/`, `__pycache__/`, `*.sqlite3`, `.DS_Store`.

### 1.10 Static assets

No project `static/` directory in the official Ch. 20 code. Bootstrap 5 is provided by `django-bootstrap5` template tags (`bootstrap_css`/`bootstrap_javascript` in `base.html`). The plan's suggested `static/css` and `static/images` do not exist in the reference.

---

## 2. Chapter progression (verified)

| Stage | Directory | Adds |
|---|---|---|
| Ch. 18 | `making_pages` | `Topic` model only; `index.html`; minimal `urls.py`/`views.py` |
| Ch. 18 | `building_additional_pages` | `base.html`; `topics.html`; `topic.html`; nav; `0002_entry` adds `Entry` |
| Ch. 19 | `setting_up_user_accounts` | `accounts` app (`login.html`, `register.html`, `register` view, auth URLs); **no** `owner` yet |
| Ch. 19 | `allowing_users_to_own_their_data` | `owner` FK on `Topic`; `0003_topic_owner`; `@login_required`; `Http404` ownership checks |
| Ch. 20 | `styling_learning_log` | `django-bootstrap5` styling across all templates (hero, cards, list-group, bootstrap forms) |
| Ch. 20 | `deploying_learning_log` | `templates/404.html`, `templates/500.html`; `.platform/` + `.platform.app.yaml`; `requirements.txt`, `requirements_remote.txt` |

`owner` is introduced only in `allowing_users_to_own_their_data` (Ch. 19), confirmed by the presence of `0003_topic_owner` there and its absence in `setting_up_user_accounts`.

---

## 3. Page-by-page interface and user journeys

| Page | Route | Access | What the user sees / does |
|---|---|---|---|
| Home | `/` | Public | Hero "Track your learning." + **Register »** button; navbar shows Register + Log in |
| Register | `/accounts/register/` | Public | `UserCreationForm` (username, password1, password2); submit "Register"; on success auto-login → home |
| Login | `/accounts/login/` | Public | Username/password; bootstrap-styled submit "Log in"; success → `LOGIN_REDIRECT_URL` (home). Bad creds → form errors |
| Log out | `/accounts/logout/` | Authenticated | POST from navbar button → `LOGOUT_REDIRECT_URL` (home) |
| Topics | `/topics/` | Authenticated | Ordered list (oldest first) of the user's topics; empty state; "Add a new topic" |
| New topic | `/new_topic/` | Authenticated | Single `text` field; submit "Add topic" → back to `/topics/` |
| Topic detail | `/topics/<id>/` | Owner only | `h1` topic; "Add new entry"; newest-first entry cards with timestamp + "edit entry"; empty state |
| New entry | `/new_entry/<topic_id>/` | Authenticated | Single `text` textarea (80 cols); submit "Add entry" → back to topic |
| Edit entry | `/edit_entry/<entry_id>/` | Owner only | Pre-filled textarea; submit "Save changes" → back to topic |
| Admin | `/admin/` | Staff | Django admin |

Journey: register → auto-login → create topic → open topic → add entry → edit entry; log out; log back in. Non-owner or anonymous hitting a protected path is redirected to login (`@login_required`) or gets 404 (ownership mismatch).

---

## 4. Deployment guidance: book vs. author's current advice

| | Book (Ch. 20 source) | Author's current guidance |
|---|---|---|
| Host | Platform.sh | **Scalingo** (Platform.sh rebranded to **Upsun** and is **no longer recommended**) |
| Mechanism | manual `.platform.app.yaml`, `platformshconfig` | `django-simple-deploy` via plugin `dsd-scalingo` (`pip install dsd-scalingo`, add `django_simple_deploy` to `INSTALLED_APPS`, `python manage.py deploy --automate-all`) |
| Python | `python:3.10` (buildpack) | `.python-version` file |
| Django pinned | `Django==4.1b1` | `django==5.2.8` (`django-bootstrap5==25.2`, `asgiref==3.10.0`, `sqlparse==0.5.3`) |
| Created files | `.platform/*` | `.gitignore`, `.python-version`, `Procfile`, `bin/post_deploy.sh` |
| Prod DB | Platform.sh `db:postgresql` via `config.credentials('database')` | `dj_database_url.config(env="DATABASE_URL", ...)` |
| Prod settings block | `if config.is_valid_platform():` → `DEBUG=False` | `if "scalingo" in os.environ.get("STACK", ""):` → `DEBUG=False`, `ALLOWED_HOSTS=["*"]`, WhiteNoise `CompressedManifestStaticFilesStorage`, `STATIC_ROOT='staticfiles'` |
| `SECRET_KEY` in prod | `config.projectEntropy` | **not mentioned** on the page |
| Later pushes | `platform push` | `git push scalingo main` |

Exact wording (author's page): the book "walks you through the process of deploying Learning Log to the hosting company Platform.sh. That company has rebranded as Upsun, but they've changed their approach to deployment so much that I can no longer recommend them ... However, [Scalingo](https://scalingo.com/) is a modern web hosting platform that supports Django."

Exact wording (`new_in_3e`): "The third edition uses Python 3.11." / "The Learning Log project is built using Django 4.1, and the project is styled using Bootstrap 5."

---

## 5. Current repository vs. the official reference (verified diffs)

The current repo is **not** a copy of the reference; it is a hand-typed variant and contains defects. `diff -rq` of `chapter_20/deploying_learning_log` against the repo shows differing files across the app plus the following.

**Defects in the current repo:**

1. `learning_logs/models.py:21-26` — `Entry.__str__` is indented **inside** `class Meta`, so `Entry` has no `__str__`. The reference defines it on the class.
2. `accounts/templates/registration/login.html` — malformed: 13 lines, ends mid-tag at `</`, missing `</form>` and `{% endblock %}`. Django raises `TemplateSyntaxError: Unclosed tag on line 3: 'block'`, so `/accounts/login/` 500s.
3. `learning_logs/urls.py:12` — `path('topics/<int:topic_id>', ...)` is missing its trailing slash (reference: `topics/<int:topic_id>/`).
4. `learning_logs/urls.py:16` — the new-entry route is `new_topic/<int:topic_id>/` with `name='new_entry'`; the reference (and the plan §5) use `new_entry/<int:topic_id>/`. The route is wrong.
5. `learning_logs/templates/learning_logs/index.html` — placeholder text ("Learning Log helps you keep track of your learning, for any topic you are interested in"); missing the reference's `display-3` hero and **Register** button.

**Structural gaps vs. the reference:**

- No `templates/404.html` or `templates/500.html`; no project-level `templates/` dir.
- No `.platform/` deploy config, no `requirements_remote.txt`.
- `admin.py` files are Django's stubs (reference registers `Topic` and `Entry`).

**Files that already match the reference** (safe to keep): `learning_logs/views.py`, `learning_logs/forms.py`, `accounts/views.py`, `accounts/urls.py`, `learning_logs/templates/learning_logs/base.html`.

Migrations differ only in the "Generated by Django X.Y" header and import ordering — the repo's were regenerated with Django 5.2.1 (repo's committed venv held `Django 5.2.1`), the reference's with `4.1b1`.

---

## 6. Uncertainties and decisions needed

_Decisions confirmed by Brian on 2026-11-24 are marked **DECIDED**; the rest stay open._

1. **Screenshots — RESOLVED.** Headless Chrome is available on this machine (see §8). Ten reference PNGs are captured and verified under `reference/screenshots/`. **DECIDED (2026-11-24):** commit them as repo docs (§6.7).
2. **Bootstrap version** — the book states "Bootstrap 5"; the book's own lockfile pins `django-bootstrap5==21.3`, the author's current guide uses `25.2`. **DECIDED (2026-11-24):** current latest, `django-bootstrap5==26.4` (installed and pinned in `requirements.txt`).
3. **Django version** — plan §2 says use a currently supported release, not the book's 4.1. **DECIDED (2026-11-24):** Django `5.2.19`, the latest 5.2 LTS patch (installed and pinned).
4. **`new_entry` ownership hole** — the official book view does **not** check that the topic belongs to the current user, so a logged-in user can add an entry to any topic by URL. Plan §5 and §9 explicitly require this check ("User A cannot create an entry under User B's topic"). **DECIDED (2026-11-24):** add the ownership check (diverge from the book) and document it as a deliberate difference.
5. **Deployment provider** — plan §2 says provider choice is a separate decision. The repo currently ships Platform.sh config; the author recommends Scalingo. Decide before Phase 9.
6. **Route nestling** — plan §5 guessed `/topics/new/`; the reference uses `/new_topic/`. **DECIDED (2026-11-24):** follow the reference, `/new_topic/` (URL-name `learning_logs:new_entry`).
7. **Commit the reference screenshots?** — `reference/screenshots/` holds 10 PNGs (~400 KB total). They are the Phase 7 visual baseline. **DECIDED (2026-11-24):** commit them as repo docs.

---

## 7. Proposed implementation checklist (mapped to plan phases)

- **Phase 1 — foundation:** decide Django/SQLite versions (§6.2/6.3); keep `ll_project/` package name (the plan's `config/` is a suggestion); confirm `base.html`, `LOGIN_*` settings, `db.sqlite3`, and that `manage.py check` is clean. *(Done; the `db.sqlite3` item is superseded by §12 — the app now runs on PostgreSQL and has no SQLite path.)*
- **Phase 2 — models/admin:** fix `Entry.__str__` nesting; register `Topic`/`Entry` in admin; keep `0001-0003` migrations; add model tests (relationships, `__str__`).
- **Phase 3 — public pages/layout:** rebuild `index.html` to the `display-3` hero; confirm `base.html` nav + auth-aware links; add `pytest`/`pytest-django` scaffold with model tests.
- **Phase 4 — topics:** fix the `topics/<id>/` trailing slash; scope queries to `request.user`; add form validation + empty state; authorization tests (anonymous redirect, cross-user 404).
- **Phase 5 — entries:** fix the `new_entry/<topic_id>/` route; **add the missing parent-topic ownership check** (§6.4); entry view/form tests incl. cross-user creation.
- **Phase 6 — auth:** fix the broken `login.html`; add registration/login/logout tests and redirect assertions.
- **Phase 7 — visual matching:** run the reference, compare each page, align typography/spacing/cards/buttons; record unavoidable differences.
- **Phase 8 — QA:** full test suite, `manage.py check`, two-user isolation walkthrough, accessibility pass.
- **Phase 9 — docs/deploy:** README setup, env var + migration docs, deployment config (provider per §6.5).

---

## 8. Captured reference screenshots (Phase 0 artifact)

Location: `reference/screenshots/` (in the repo workspace; commit decision in §6.7).

| File | Page | Route | Context | Viewport |
|---|---|---|---|---|
| `home.png` | Public home / hero | `/` | anonymous | 1280×900 |
| `login.png` | Login form | `/accounts/login/` | anonymous | 1280×900 |
| `register.png` | Registration form | `/accounts/register/` | anonymous | 1280×900 |
| `topics.png` | Topic list | `/topics/` | `demo` | 1280×900 |
| `topic_detail.png` | Topic detail + entry cards | `/topics/1/` | `demo` | 1280×900 |
| `new_topic.png` | New-topic form | `/new_topic/` | `demo` | 1280×900 |
| `new_entry.png` | New-entry form | `/new_entry/1/` | `demo` | 1280×900 |
| `edit_entry.png` | Edit-entry form | `/edit_entry/1/` | `demo` | 1280×900 |
| `mobile_home.png` | Home (responsive) | `/` | anonymous | 390×844 @2x |
| `mobile_topic_detail.png` | Topic detail (responsive) | `/topics/1/` | `demo` | 390×844 @2x |

How they were produced and verified (so the baseline is reproducible, not trusted):

- Driver: headless Google Chrome 158 via `puppeteer-core` (a throwaway driver kept outside the repo, not committed). Public pages captured in an anonymous browser context, private pages in a logged-in `demo` context — so the visitor navbar (Register/Log in) is what `home/login/register` show.
- Verification (three passes): (1) every page reported the Bootstrap 5.3.8 stylesheet applied, checked by computed style, navbar `bg-light` = `rgb(248,249,250)` and `.btn-primary` = `rgb(13,110,253)`; (2) every PNG is non-trivial (sampled distinct bytes ≥ 100, correct 1280×900 / 390×844 dimensions); (3) a content assertion confirmed expected strings per page (`Track your learning.`, `Log in to your account.`, topic names, form buttons) and no traceback/error page. All passed. Raw results in `reference/screenshots/capture-manifest.json`.
- The screenshots reflect the reference's **live CDN Bootstrap** (`bootstrap@5.3.8` from jsDelivr at capture time) even though the book's lockfile pins `django-bootstrap5==21.3` (see §6.2) — i.e. current Bootstrap-5 styling, which is what the plan asks for.

---

## 9. Phase 7 — visual matching results (2026-11-24)

Goal: every page must visually match the reference; markup/CSS only, no new features. Two independent, reproducible layers.

**Layer A — source byte diff.** Every `.py` and `.html` under `learning_logs/` and `accounts/` was diffed against `/tmp/pcc_3e/chapter_20/styling_learning_log`. No template diverges from the reference in any way that can render differently. The only template differences are a trailing newline at EOF (ours has one, the reference's does not) and one blank line in `index.html` that in the reference carries 6 trailing spaces and in ours is empty (both collapse to the same whitespace node). The one genuine markup divergence found, a mixed space+tab indent in `new_topic.html`, was corrected in this phase; it now differs only by the trailing newline. Python differences are comments, docstrings, import order, whitespace, and the deliberate Phase 4/5 ownership edits (`get_object_or_404(..., owner=request.user)`), none of which affect rendering.

**Layer B — pixel diff.** All 10 pages were captured with the Phase 0 harness (headless Chrome 158, same viewports, same seeded `demo` data) and diffed against `reference/screenshots/`: **all 10 pages byte-identical to the baseline (sha256)**. In addition, 66 viewport widths straddling the Bootstrap breakpoints (`navbar-expand-md` at 768, plus 576/992/1200), 9 hover/focus/active states, and 4 states the fixed snapshots never render (wrong-password re-render, register password mismatch, empty new-topic/new-entry, empty topic list, long content on an empty and a populated topic) were compared side by side: zero differences.

**Recorded differences (all non-visual; none is a Phase 7 markup issue):**

1. **Trailing newline at EOF.** Every source file of ours ends with a newline; the reference's do not. Invisible; kept deliberately (POSIX convention, clean diffs).
2. **`index.html` blank line.** Reference line 6 is `"      \n"`, ours is `"\n"`. HTML whitespace collapsing makes this invisible; the rendered home screenshot is byte-identical.
3. **Login/register text caret.** A 1x22 px delta can appear on `login`/`register` between runs: the blinking caret in the autofocused username input. Non-deterministic in the harness; re-capturing the reference server against its own baseline reproduces the identical 1x22 sliver at the same coordinates, so it is harness-side, not markup.
4. **Missing-ID responses (pre-existing, non-visual).** `/topics/99999/`, `/new_entry/99999/`, `/edit_entry/99999/` return 404 in ours and 500 in the reference (the reference lets `Topic.DoesNotExist` escape; we use `get_object_or_404` with an owner filter, per section 6.4 and Phases 4/5). Ours is the strictly better behaviour and it is not reachable from normal navigation.
5. **`settings.py` `context_processors.debug`.** Ours omits it; no template references `debug` or `sql_queries`, so rendering is unaffected.

---

## 10. Phase 8 — quality assurance results (2026-11-24)

Goal (plan §8): run the full suite and the system checks, walk every main flow as two separate users, check keyboard/labels/focus/mobile, and review security settings and dependency versions.

**Deterministic checks**

- `pytest -q` → **137 passed** (104 at the end of Phase 7; +33 this phase).
- `manage.py check` → no issues (0 silenced).
- `manage.py check --deploy` → 5 warnings, all production-hardening defaults deferred to Phase 9: `security.W004` (HSTS), `W008` (SSL redirect), `W012` (`SESSION_COOKIE_SECURE`), `W016` (`CSRF_COOKIE_SECURE`), `W018` (`DEBUG` may be True).

**Three independent verifier passes** (separate throwaway copies, seeded `alice`/`bob`, run in parallel; reports under `/tmp/ll-phase8/{security,isolation,a11y}/REPORT.md`)

1. **Security and dependencies — PASS, with one history finding.** CSRF is enforced on all six state-changing endpoints (a token-less POST is 403, a token-carrying POST succeeds) verified both with `Client(enforce_csrf_checks=True)` and against a live server with `curl`; user content is escaped and inert across the five XSS payloads the unit tests define; `MIDDLEWARE` carries `SecurityMiddleware`, `CsrfViewMiddleware` and `XFrameOptionsMiddleware`; `requirements.txt` matches `pip freeze`, `pip check` is clean, Django is 5.2.19 LTS with no known advisories.
2. **Two-user isolation — PASS on all 8 acceptance items.** Anonymous visitors are redirected; `alice` sees only her topics; a cross-user topic or entry id returns 404 (get and post); a crafted POST into `bob`'s topic returns 404 and creates nothing (entry count stays 1, zero injected rows); each user's own flows work; logout is POST-only (GET 405).
3. **Accessibility (axe-core 4.14.1, 8 pages x 2 viewports) — 24 violation instances on the untouched reference markup**: 6 CRITICAL (unlabelled `#id_text` on the three form pages), 6 SERIOUS (colour contrast on `Log out` 4.44:1 and `edit entry` 4.24:1), 12 MODERATE (missing `<h1>` on 5 pages, heading-order on the topic page). Keyboard journey passes: no focus trap, every focusable element shows a visible focus indicator.

**Decision 1 — accessibility.** These defects are inherited byte-for-byte from the reference, and Phase 7 pinned byte-identical visual parity, so most fixes would move pixels. Only the CRITICAL defect was fixed, and only invisibly: `TopicForm`/`EntryForm` now carry an `aria-label` ("Topic text" / "Entry text") on the text widget while the visible label stays empty, so the control has an accessible name and nothing moves on screen. The 18 remaining (SERIOUS contrast + MODERATE headings) are recorded here as **accepted debt inherited from the reference**, not fixed, to hold the parity requirement. A regression test (`learning_logs/tests/test_accessibility.py`) pins that the name is present and that no visible label reappears.

**Decision 2 — committed secret.** A development `SECRET_KEY` (`django-insecure-…`, hardcoded at `ll_project/settings.py:23` in commit `b3c3fd7`) is present in git **history**; it was removed from the working tree in `c43b8aa` and settings now require `DJANGO_SECRET_KEY` from the environment. It was a local development key that never signed production sessions, so it is documented here and **accepted** rather than purged from history (a rewrite would change every commit hash and destroy the existing audit trail).

**Coverage added this phase** (`accounts/tests/test_security.py`, `learning_logs/tests/test_security.py`, `learning_logs/tests/test_accessibility.py`; +33 tests). Before this phase the only CSRF assertions were of the form `assert 'csrfmiddlewaretoken' in html`, which is proof a token is emitted, not that a request without one is refused (Django's test client disables CSRF checks by default), and no test exercised output escaping. The new tests cover: token-less POST rejected with 403 and no side effect on all six endpoints; the issued token accepted; a wrong token rejected while the CSRF cookie is present; topic title escaped on the topics list and the topic page, and entry body escaped on the topic page; stored `{{ 7*7 }}` not re-evaluated as template code; and a stored payload in one user's topic invisible to another (404).

---

## 11. Phase 9 — documentation and deployment readiness (2026-11-24)

Goal (plan §8): write setup instructions, document the environment variables and
migrations, document how to run the tests, add production configuration for the
chosen host, and confirm the local acceptance criteria pass. The five
`check --deploy` warnings Phase 8 deferred (W004 HSTS, W008 SSL redirect, W012
session cookie, W016 CSRF cookie, W018 DEBUG) are resolved here.

**Host decision.** §6.5 left the provider open. The book's `chapter_20` ships an
obsolete Platform.sh config (`.platform.app.yaml`, `python:3.10`), so it is not
used. The author's current guidance adopts **Scalingo**, and the repo is prepared
for it while the actual deploy stays with the operator (local verification only).

**Authoritative source for the platform files.** The author's guide drives
`django-simple-deploy` with the `dsd-scalingo` plugin (`ehmatthes/dsd-scalingo`),
whose generator (`dsd_scalingo/platform_deployer.py`, `.../templates/settings.py`)
emits exactly the files below. They were reproduced from that generator rather
than guessed:

| File | Content |
| --- | --- |
| `Procfile` | `web: gunicorn ll_project.wsgi --log-file -` and `postdeploy: bash bin/post_deploy.sh` |
| `bin/post_deploy.sh` | `#!/bin/sh` then `python manage.py migrate` (executable, mode `775`) |
| `.python-version` | `3.14` (buildpack pins the interpreter) |

**Deviations from the generator** (documented rather than copied blindly):
`psycopg[binary]` (psycopg 3) replaces `psycopg2`; `dj-static` is omitted because
WhiteNoise already serves the static files; and the static block sets both
`STORAGES` keys explicitly (`default` and `staticfiles`) rather than only
`staticfiles`. `STATICFILES_DIRS` is absent because the project ships no local
static directory at all (no top-level `static/`, no app `static/`); the Bootstrap
assets come from the CDN through `django-bootstrap5`.

**`ll_project/settings.py`.** Two additive blocks, both inert locally:

1. A `STACK`-gated Scalingo block (`if 'scalingo' in os.environ.get('STACK', '')`):
   switches `DATABASES` to the platform PostgreSQL via `dj_database_url`, forces
   `DEBUG = False`, inserts `WhiteNoiseMiddleware`, sets the WhiteNoise
   `CompressedManifestStaticFilesStorage` for static files, and uses
   `ALLOWED_HOSTS = ALLOWED_HOSTS or ['*']` so an explicit
   `DJANGO_ALLOWED_HOSTS` is honoured and only an unset one falls back to the
   platform default.
2. A `DEBUG`-gated production-hardening block (`if not DEBUG`): sets
   `SECURE_PROXY_SSL_HEADER`, `SECURE_SSL_REDIRECT`, `SESSION_COOKIE_SECURE`,
   `CSRF_COOKIE_SECURE`, and one-year HSTS with subdomains and preload.

`STATIC_ROOT = BASE_DIR / 'staticfiles'` was added unconditionally (git-ignored).

**Documentation.** `README.md` was rewritten: corrected project structure (adds
`Procfile`, `.python-version`, `bin/post_deploy.sh`, `tests/`, `conftest.py`),
the required `.env`/`DJANGO_SECRET_KEY` step, an Environment Variables table, a
Database Migrations section, a Running the Tests section, and a Scalingo
deployment section. `.env.example` already documents the three local variables.

**Deterministic results**

- `manage.py check --deploy --fail-level WARNING` with `DJANGO_DEBUG=False
  DJANGO_ALLOWED_HOSTS=example.com` → **no issues (0 silenced)**; the five Phase 8
  warnings are resolved.
- `manage.py check` → no issues. `manage.py collectstatic` → 127 files copied.
- Scalingo branch confirmed through a fresh interpreter with
  `STACK=scalingo-26` and a `DATABASE_URL`: `DEBUG=False`, DB engine
  `django.db.backends.postgresql`, WhiteNoise in `MIDDLEWARE`, the manifest
  storage for `staticfiles`, and every hardening flag on.
- `tests/test_production_settings.py` (+7 tests) starts a fresh interpreter per
  scenario, which is the only honest way to test settings evaluated once at import.

**README verified from a clean checkout** (acceptance: "README setup instructions
work from a clean checkout"). The tree was copied to `/tmp/ll-clean` without
`.git`/`.venv`/`.env`/`db.sqlite3`, then the documented steps were run: venv,
`pip install -r requirements.txt` (`pip check` clean), `.env` from `.env.example`
with a generated key, `manage.py migrate` on a fresh database (all migrations OK),
`pytest` → **144 passed**. A gunicorn smoke test of the exact `Procfile` web
command returned HTTP 200 for `/` and `/accounts/login/`.

Note: this container's `/usr/bin/python3` ships without `ensurepip`, so
`python3 -m venv .venv` produces a venv without pip here; pip was bootstrapped
with `get-pip.py` to mirror how the project's own venv was built. On a normal
machine `python3 -m venv` includes pip and the README step works verbatim.

**Bug found and fixed by that clean-checkout run.** `tests/test_production_settings.py`
was not hermetic: `_env()` pinned `DJANGO_SECRET_KEY` and cleared `STACK`/
`DATABASE_URL`, but not `DJANGO_ALLOWED_HOSTS`. Because `settings.py` calls
`load_dotenv(BASE_DIR / '.env')` and `load_dotenv` does not override a variable
already set, a developer `.env` containing `DJANGO_ALLOWED_HOSTS` leaked into the
child interpreter and broke the assertion that an unset value falls back to
`['*']`. It had passed earlier only while `.env` was empty. `_env()` now pins
`DJANGO_DEBUG` and `DJANGO_ALLOWED_HOSTS` too, so the tests no longer depend on a
machine's local configuration.

**Three-pass README verification.** (1) Every command in Setup, Environment
Variables, Migrations, Tests and Deployment was run in `/tmp/ll-clean` and its
output matched what the text claims. (2) The internal links (`requirements.txt`,
`.env.example`) resolve to real files. (3) The deployment section was checked
against the Scalingo CLI surface and the `dsd-scalingo` generator; the env-set,
addon, `git-show` and postdeploy steps match the platform's documented flow.

---

## 12. Phase 1 — PostgreSQL foundation and env split (2026-11-24)

Goal (plan §4, Phase 1): the app runs on PostgreSQL locally, in tests, and in
production, with no SQLite in the code path; `DATABASE_URL` drives the connection
in every environment; a local PostgreSQL is one command away; the `pgvector`
extension is present where available.

**`ll_project/settings.py`.** `DATABASES` now reads `DATABASE_URL` everywhere via
`dj_database_url.config(...)`, with the SQLite default deleted. When the variable
is unset the default targets the docker-compose service
(`postgres://maarifa:maarifa@127.0.0.1:5433/maarifa`). `conn_max_age=600` and
`conn_health_checks=True` are on; `dj_database_url` is imported at module level.
The `STACK=scalingo` block no longer overrides `DATABASES` (the DB is
env-driven now); it still forces `DEBUG=False`, inserts WhiteNoise, sets the
manifest static storage, and applies the `ALLOWED_HOSTS` fallback. The Scalingo
branch keeps the one database setting it used to own:
`DATABASES['default']['OPTIONS']['sslmode'] = 'require'`, so the platform
deployment reaches PostgreSQL over TLS. It deliberately keys off `STACK`
(platform), not `DEBUG`: the docker-compose database speaks no TLS, so a local
`DJANGO_DEBUG=False` run (to exercise `check --deploy`) must still connect.

**Env split.** Every environment difference is now an environment variable
(`DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS`, `DATABASE_URL`,
`STACK`), matching P0's rule that infrastructure values live in env vars, not
`Setting` rows and not code branches. `.env.example` documents `DATABASE_URL`
with the same default the settings fall back to.

**`docker-compose.yml` + `docker/postgres/init.sql`.** One service, `db`, on
`pgvector/pgvector:pg17` — PostgreSQL 17 with the `vector` extension available.
The host port is **5433**, published as `${POSTGRES_PORT:-5433}:5432`, chosen so
a system PostgreSQL already bound to 5432 does not collide (this machine runs
one). An `init.sql` runs `CREATE EXTENSION IF NOT EXISTS vector;` on first
volume creation; a `pg_isready` healthcheck gates readiness. The compose service
and the settings fallback are kept in lockstep by a gate test, so a fresh clone
cannot start a container it then fails to reach.

**`pytest.ini` change (recorded).** Added `addopts = --create-db
--strict-markers`, with a comment stating that the suite runs on PostgreSQL and
that the connection comes from `DATABASE_URL`. `--create-db` is pinned so the
test database is rebuilt every run regardless of a developer's `PYTEST_ADDOPTS`
(a reused database could hide a missing migration); `--strict-markers` fails on a
mistyped marker instead of ignoring it. No DB options belong in `pytest.ini` —
the URL is owned by the settings module.

**`.gitignore`.** The `db.sqlite3` / `db.sqlite3-journal` rules are kept, as
defence in depth: nothing in the code path writes those files any more, but an
old command or a stray tool still could, and a binary must never reach a commit.
The rules ignore a file, they do not reference a backend.

**Tests.** New `tests/test_database_config.py` (9 tests): the loaded engine is
PostgreSQL; no project `.py` references SQLite (AST scan for a `.sqlite3` string,
a `sqlite://` URL, or a `sqlite3` import, prose excluded); a meta-test proves that
scanner catches every shape (backend literal, URL string, bare and dotted
import);
`DATABASE_URL` is honoured; the unset fallback matches the compose service's
port, database, and user; the compose image is the pgvector one; `init.sql`
enables the extension; and the extension is installable on the server running the
suite (skipped, not failed, when the server lacks it).
`tests/test_production_settings.py` was updated for the new truth (local
development is PostgreSQL, not SQLite), asserts the Scalingo branch requires
`sslmode=require`, and asserts a plain `DEBUG=False` deployment does not (so the
local Docker database stays reachable).

**Deterministic results**

- `docker compose up -d db` → healthy; `pg_extension` lists `vector`.
- Full suite on the Docker PostgreSQL: **153 passed** (144 existing + 9 new),
  0 failed, 0 skipped — the pgvector test ran and passed on this server.
- `manage.py check` → no issues. `manage.py check --deploy --fail-level WARNING`
  with `DJANGO_DEBUG=False` and a strong key → **no issues (0 silenced)**.
- No SQLite engine string remains in any project Python module (asserted).

---

## 13. Phase 2 — Redis wiring (2026-11-24)

Goal (plan §4, Phase 2): one Redis instance serves the cache now and is ready to
carry sessions, the Celery broker, and rate-limit counters in later phases; the
cache is reachable through Django's cache framework; a probe reports whether
Redis is up.

**`ll_project/settings.py`.** A `CACHES` block was added directly after
`DATABASES`. The default backend is Django's built-in
`django.core.cache.backends.redis.RedisCache` (no `django-redis` dependency —
the built-in backend covers everything Phase 2 needs). `LOCATION` reads
`REDIS_URL` (falling back via `or`, so an empty string also yields the default)
to `redis://127.0.0.1:6379/0`, the docker-compose service, so a fresh checkout
caches after `docker compose up -d`. `KEY_PREFIX='maarifa'` namespaces every key
so a shared Redis cannot collide. `OPTIONS` sets `socket_connect_timeout` and
`socket_timeout` (2s each): without them a blackholed Redis (packets dropped, no
RST) would block on the OS TCP timeout for minutes, so the probe's "reports
down" would only hold for an instant refusal. Per P0 the URL is infrastructure,
so it is an env var, never a `Setting` row nor a code branch.

**`ll_project/health.py` (new).** `DependencyHealth` (frozen dataclass: `name`,
`ok`, `detail`) and `check_cache(alias='default')`, which round-trips a value
through the configured cache and returns `ok=False` with a short detail on any
exception rather than raising. The probe never raises — a down dependency is a
reported state, not an exception — which is what makes it safe to call from a
health endpoint, an operator command, or a test. The sentinel key carries a
per-call UUID and a short TTL and is left to expire rather than deleted, so two
probes running at once (several workers polled by a load balancer) cannot read
or delete each other's value and report a false down. Phase 24 (monitoring)
turns these probes into HTTP endpoints; the reusable probe is the Phase 2
deliverable.

**`docker-compose.yml`.** Added a `redis` service on `redis:7-alpine` with
persistence disabled (`--save '' --appendonly no`) because it backs a disposable
cache. Published on `${REDIS_PORT:-6379}:6379` so a local Redis already on 6379
can be moved. A `redis-cli ping` healthcheck gates readiness, and the compose
default URL and the settings fallback are kept in lockstep by a gate test.

**`.env.example` / `requirements.txt`.** `REDIS_URL` documented with the same
default the settings fall back to; `redis==8.2.0` added (the Python client
Django's `RedisCache` needs).

**Tests.** New `tests/test_cache_config.py` (7 tests): the loaded backend is
`RedisCache`; `REDIS_URL` is honoured; the unset fallback matches the compose
service; the key prefix is `maarifa`; the socket timeouts that make the probe
fail fast are set; the compose service exists and its port matches the fallback;
the image and healthcheck are pinned. New `tests/test_cache_health.py` (5 tests)
against real Redis: round-trip and invalidation; a value written by a *separate
process* is read back (a LocMem cache would lose it, so this proves the cache is
out-of-process); `check_cache` reports up; `check_cache` reports down without
raising (the backend's `set` is monkeypatched to raise `ConnectionError`); and
200 probes across 8 threads all report up (the shared-key race the unique key
removes — running the old shared-key logic under the same load produced ~95/200
false downs).

Both config-test helpers (`test_cache_config.py` and `test_database_config.py`)
run their probe in a fresh interpreter with `dotenv.load_dotenv` neutralised.
Without that, `load_dotenv(override=False)` re-injected `.env`'s values for the
keys the test had just cleared, so the "unset → fallback" cases were reading
`.env` (whose value happens to equal the default on this machine) instead of the
code default; on a developer's `.env` that pointed elsewhere they would have
failed falsely. This is the same class of leak §11 fixed for
`DJANGO_ALLOWED_HOSTS`; diagnosing it here repairs the Phase 1 tests too.

**Decision recorded — no management command.** An interactive `health_check`
management command was built and removed: Django does not discover management
commands inside the project package (`ll_project/`) because it is not an
installed app, so `manage.py health_check` failed with `Unknown command`. Per
plan §2.2 the operator-facing health *endpoint* belongs to Phase 24 (monitoring),
so the reusable probe function is the correct Phase 2 shape; the two command
tests were dropped with it.

**Deterministic results**

- `docker compose up -d` → `db` and `redis` both healthy; the Redis container
  answers `PING`.
- Full suite: **165 passed** (153 existing + 12 new), 0 failed, 0 skipped.
- `manage.py check` → no issues. `manage.py check --deploy --fail-level WARNING`
  with `DJANGO_DEBUG=False` and a strong key → no issues (0 silenced).
- Old shared-key probe logic under 8 threads × 25 calls → ~95/200 false downs
  (a race, so not run-stable); the shipped unique-key probe → 0. The regression
  test above pins this.

---

## 14. CRUD completion — topic rename, topic and entry delete (2026-12-02)

Goal: make the user-facing CRUD surface complete. The reference app (and this
replica, which matched it byte-for-byte through Phase 7) lets a user create and
read topics and entries and edit an entry, but never **rename a topic** and
never **delete a topic or an entry**. Those three operations are the missing
half of the lifecycle, so they are added here as a deliberate, documented
divergence rather than a parity break.

**Scope.** Only `learning_logs/`, the one user-facing CRUD surface. The other
model surface, `core.Setting`, is admin-driven with no public routes
(`core/urls.py` is empty), so its CRUD is supplied by Django admin and needs no
new code. Accounts already have create (register) and update (Django's
`password_change`/`password_reset`) routes; account deletion is destructive and
not required, so it is not added.

**Added.** Routes `edit_topic/<id>/`, `delete_topic/<id>/`, `delete_entry/<id>/`
(`learning_logs/urls.py`); views `edit_topic`, `delete_topic`, `delete_entry`
(`learning_logs/views.py`); templates `edit_topic.html`, `delete_topic.html`,
`delete_entry.html`; and links on `topic.html` (per-topic "Edit topic"/"Delete
topic", per-entry "delete entry"). `edit_topic` reuses `TopicForm` (so the
`aria-label` accessibility fix carries over). Both deletes are **POST-only**: the
GET renders a confirmation page and performs no write, so a prefetch, a crawler,
or a mistyped navigation cannot destroy data, and the request still passes
through `CsrfViewMiddleware`. Deleting a topic cascades to its entries
(`Entry.topic` is `on_delete=CASCADE`).

**Ownership.** Every new lookup is owner-scoped exactly like the existing ones
(`get_object_or_404(..., owner=request.user)` / `topic__owner=request.user`), so
another user's id and a nonexistent id both return 404, and neither view confirms
that a private resource exists. `owner` and `topic` are not form fields, so a
crafted POST cannot reassign them.

**Tests.** Added to `learning_logs/tests/`: `test_topic_views.py` (route
resolution, login requirement, edit prefill/update/validation/reassignment,
delete confirmation/cascade/count, and cross-user + unknown-id 404 on GET and
POST); `test_entry_views.py` (delete link, confirmation no-write, delete-only-one,
cross-user + unknown-id 404); `test_security.py` (token-less POST → 403 and
issued-token POST → success for all three new endpoints); `test_accessibility.py`
(the edit-topic field keeps its accessible name with no visible label).

**Verification.** `ruff check .` clean; `pytest learning_logs` → **120 passed**;
full suite `pytest` → **289 passed**. A cold adversarial pass reproduced the
attack vectors directly (cross-user GET/POST → 404 with the row unchanged on all
three; nonexistent id → 404 not 500; token-less POST → 403; cascade and
sibling-survival checked; `pluralize` rendering checked for 0/1/2/5) and returned
PASS. One non-blocking nit was recorded: a PUT/HEAD to a delete URL renders the
confirmation with 200 rather than 405, which matches the existing
`edit_entry`/`new_topic` shape and performs no write.

---

## 15. Phase 8 — `FeatureFlag` and `feature_enabled()` (2026-12-02)

Goal (plan Phase 8): runtime feature availability, so every later feature can be
dark-launched or killed without a deploy. A flag is a `FeatureFlag` row read
through `core.config.feature_enabled`.

**Added.** `core/migrations/0004_featureflag.py` (the table);
`core/migrations/0005_seed_feature_flags.py` (seeds the six V1.1 flags --
`rich_editor`, `attachments`, `bookmarks`, `internal_links`, `collections`,
`version_history` -- all `enabled=False`, idempotent and reversible);
`core/flags.py`, the pure, ORM-free rollout logic (the counterpart of
`core/values.py`); the `FeatureFlag` model in `core/models.py`; `feature_enabled`
plus `_load_flag_row` in `core/config.py`; and `FeatureFlagForm` /
`FeatureFlagAdmin` in `core/admin.py`.

**The read path.** `feature_enabled(key, user=, space=, *, default=False)` caches
the flag *row* (not the resolved boolean, so invalidation is exact and a
`not_before` window is re-decided on the next read), then delegates to
`flags.evaluate`. A flag with no row returns `default` (`False`), so an unseeded
or not-yet-active flag is off; a row whose `enabled` master switch is off is off
for everyone. With `enabled` on, `rollout` decides per subject: `percentage`
(deterministic per `(key, user)` via a SHA-256 bucket, so it survives worker
restarts and differs between processes -- Python's salted `hash()` would not),
`users`/`spaces`/`roles` allow-lists that win over the percentage, and a
`not_before`/`not_after` window checked first. Role targeting is inert until the
Phase 10 RBAC engine supplies roles, so a roles-only rollout fails closed.

**Write-time gate.** `flags.validate_rollout` is the single definition of a valid
rollout; `FeatureFlag.clean` calls it, so the admin and any programmatic writer
reject an unknown field, a bad percentage or id list, a naive or malformed
datetime, and `not_before > not_after`. The model invalidates the cache and emits
an audit event on save and delete; a **rename** clears both the new and the
previous key's cache entry (the stored key is read before the write), so a
renamed flag cannot keep serving the pre-rename row for the TTL. `Setting.save`
carries the identical guard -- the same latent bug, fixed alongside it.

**Read-time totality.** `evaluate` never raises on a stored row: a non-dict
rollout, a non-numeric percentage, a non-list targeting field, an unhashable role
entry, or a naive/malformed window each read as "no rule", "no list", or "no
window" rather than turning every read into a 500. It is also **fail-closed on
unreadable targeting**: a known field that is present but cannot be read (a bad
percentage, a non-list allow-list) turns the flag off rather than open, so a
corrupt "50% of users" cannot silently become "everyone". Three-state helpers
(`_list_or_none` / `_percentage_or_none` return absent, the value, or an
`_UNREADABLE` sentinel) keep a *valid but empty* list reading as "no targets", so
the write gate and the read path agree on `{'users': []}` and friends. A stored
value that is not an object at all (`None`, a list, a string) asserts nothing and
reads as an empty rollout. The admin changelist preview guards a corrupt row the
same way and renders `(invalid)`. Unknown keys are ignored -- reachable only by
hand-edit, since `validate_rollout` rejects them -- which keeps a row written by
a newer process readable during a rolling deploy.

**Tests.** `core/tests/test_flags.py`: a `validate_rollout` accept/reject table;
a rollout **evaluation table** (percentage, allow-lists, roles, windows, anonymous
subjects, window-beats-allow); **deterministic bucketing** with hard-coded
literals that fail if bucketing ever switches to `hash()`, plus a
distribution check; time-window tests; fail-closed and empty-list-agreement
tests; the accessor's default/fail-closed/cache/rename behavior; the model
contract and audit; the admin write path and a non-dict changelist guard; and the
six seeded flags. The small pure-logic claims (buckets `90/25/54/53`) are
deterministic and re-derived in-process.

**Verification.** `ruff check core/` clean; `makemigrations --check` clean;
`pytest core` → **150 passed**; full suite `pytest` → **369 passed**. Five
adversarial cold-critic rounds: round 1 found `evaluate` was not total on a naive
window and a non-dict rollout; round 2 found the admin changelist 500'd on a
non-dict stored rollout; round 3 returned PASS. Two further rounds re-judged a
hardening of the read path: round 4 found a stale-cache-on-rename bug and two
read-path semantics gaps (empty-list fail-closed, and a valid percentage beside
an unreadable allow-list), all fixed and pinned by tests; round 5 returned
**PASS**. Design notes left as-is and documented: roles are inert until Phase 10,
and unknown rollout keys are ignored.

---

## 16. Phase 9a — Workflow models and admin (2026-12-02)

Goal (plan Phase 9a, §1.4): make an entity's lifecycle a state machine stored as
rows -- states and the transitions between them -- so an operator redefines it in
the admin without a deploy. Guards name a role, a permission, or a structured
condition; the runtime engine that reads them (`workflow_for`) is Phase 9b, and
attaching a workflow to an entity (`Topic.workflow_state`) is 9b too, so this
phase ships storage, admin, and seed only.

**Added.** `core/workflows.py`, the pure, ORM-free workflow logic -- the
`WorkflowEntity` choices and `validate_guard`, the counterpart of `core/flags.py`
for workflows, so the write path here and Phase 9b's read path share one
definition of a valid guard without an import cycle. The `WorkflowDefinition`,
`WorkflowState`, and `WorkflowTransition` models in `core/models.py`;
`WorkflowDefinitionAdmin`, `WorkflowStateAdmin`, and `WorkflowTransitionForm` /
`WorkflowTransitionAdmin` in `core/admin.py`; the schema migration
`core/migrations/0006_workflows.py`; the seed `core/migrations/0007_seed_workflows.py`;
and `core/tests/test_workflows.py`.

**Schema (§1.4).** `WorkflowDefinition` (key, entity in
{topic, entry, lesson, roadmap, task}, version). `WorkflowState` (workflow FK,
name, is_initial, is_terminal, order). `WorkflowTransition` (workflow FK,
from_state, to_state, guard -- a JSON object, `{role | permission | condition}` --
label). Extra `description` / `updated_by` / `updated_at` mirror the existing
`Setting` / `FeatureFlag` convention. Guard validation is data-only: unknown keys,
a non-string role/permission, and a non-dict `condition` are rejected at write
time; an explicit `None` value reads as "no such guard", matching how a null
rollout percentage reads as absent in `flags.validate_rollout`.

**Write-path invariants.** At most one initial state per workflow is held twice --
in `clean` for a clear error, and by a partial `UniqueConstraint`
(`condition=models.Q(is_initial=True)`) so two racing writers cannot both land
one. State names are unique per workflow (constraint); a transition's edge is
unique per workflow (constraint); a transition's endpoints are checked in `clean`
to belong to the transition's own workflow. The endpoint rule is a write-path
check only -- Django 5.2 has no composite foreign key to model it -- so a writer
that calls `full_clean` (the admin does) cannot create a cross-workflow edge,
while a raw `save` can; the model docstring says so, a test pins that boundary,
and Phase 9b's engine validates the rows it resolves. "At least one initial state"
is likewise not expressible as a constraint and is deliberately not enforced here
(the seed and the admin always produce one).

**Seed.** `0007_seed_workflows` defines the `topic` and `entry` lifecycles --
Draft (initial) -> In progress -> Reviewing -> Mastered (terminal) -- and their
four transitions (Start, Submit for review, Send back, Master), each with an empty
guard, since the RBAC roles Phase 10 provides do not exist yet. It is idempotent
(`update_or_create` keyed on the definition, `workflow` + `name`, and the edge)
and reversible (the reverse deletes the two definitions, cascading to their states
and transitions).

**Admin.** All three models are registered. `WorkflowDefinitionAdmin` annotates
state and transition counts; `WorkflowTransitionForm` coerces an empty guard
textarea to `{}` rather than SQL `NULL`, so "always allowed" has one encoding; the
changelist preview renders `open` for `{}`, sorted `name=value` items for a real
guard, and `(invalid)` for a non-dict stored row instead of a 500.

**Tests.** `core/tests/test_workflows.py` (67): a `validate_guard` accept/reject
table; the definition's key/entity/uniqueness/str/audit contract; the state's name,
per-workflow-name uniqueness, second-initial rejection by `clean` **and** by the
DB constraint, per-workflow initial, ordering, and audit; the transition's
within-workflow acceptance, foreign-endpoint rejection, bad-guard rejection,
duplicate-edge constraint, str, and write/delete audit; the write-path-only
endpoint boundary; the two-workflow seed's states, transitions, one-initial /
one-terminal, and internal consistency (nothing arrives at the initial, nothing
leaves the terminal); and the admin (registration, page render, create each model,
reject a second initial, reject a bad guard, empty guard -> open, changelist
survives a non-dict guard, child counts render).

**Verification.** `ruff check core/` clean; `makemigrations --check` clean;
`pytest core/tests/test_workflows.py` -> **67 passed**; full suite `pytest` ->
**436 passed**. Migration applied locally against Postgres (both `0006` and
`0007`); a shell dump confirmed the two seeded workflows each carry four states
and four transitions. One cold-critic pass returned **PASS (8/10)** with no
blockers; its findings were folded back in -- the "exactly one initial state"
class docstring corrected to "at most one" (the DB holds at-most, not at-least;
the admin help text keeps "exactly one" as the operator's instruction), the
overstated endpoint-invariant claim narrowed to a `clean`-time write-path check
with a regression test, the vacuous `b'4' in response.content` assertion replaced
with a cell-specific one, the missing transition-delete audit test added, and the
null-guard-key contract for Phase 9b written into `validate_guard`'s docstring.

---

## 17. Phase 9b — Workflow engine, guards, and entity FKs (2026-12-02)

Goal (plan Phase 9b, §1.4): let an entity move along its lifecycle, with guards
that are data rather than `if status ==` chains. Phase 9a shipped the storage,
admin, and seed; this phase ships the one engine that reads them -- `workflow_for`
-- the guard evaluator, the sanctioned write (`transition`), and the
`workflow_state` FKs on `Topic` and `Entry`.

**Added.** `core/workflows.py` gains the read-time half of the workflow contract:
`evaluate_guard` / `evaluate_condition` (the guard evaluator), the pure
`Machine` / `State` / `Edge` value objects with `decide` / `allowed` / `is_terminal`,
the `Policy` protocol (the authorization port Phase 10 wires), `GuardDecision`, and
`workflow_cache_key`. `core/config.py` gains the workflow read path:
`WorkflowError` / `WorkflowNotConfigured` / `TransitionNotAllowed`,
`workflow_for(entity, *, space=None)`, and `transition(instance, to_state, *,
policy=None, context=None)` plus its private resolution helpers
(`_normalize_entity`, `_select_definition`, `_assemble_workflow_row`,
`_load_workflow_row`, `_machine_from_row`, `_require_workflow`). `core/models.py`
gains cache invalidation on every workflow write (`WorkflowDefinition`,
`WorkflowState`, `WorkflowTransition` `save`/`delete`), a terminal-source check in
`WorkflowTransition.clean`, and the `WorkflowState` FK columns are added to
`learning_logs` (`learning_logs/models.py`,
`learning_logs/migrations/0004_entry_workflow_state_topic_workflow_state.py`).
Tests: `core/tests/test_workflow_engine.py`.

**Entity FKs.** `Topic.workflow_state` and `Entry.workflow_state` are nullable
`ForeignKey('core.WorkflowState', on_delete=SET_NULL)` (`related_name` `topics` /
`entries`). `None` means the entity sits at its workflow's initial state; a state
row that is deleted nulls the FK rather than cascading the entity away. Each model
also carries a `workflow_entity` class attribute (`WorkflowEntity.TOPIC.value` /
`.ENTRY.value`) so `core.config.transition` can read the entity off any
workflow-governed instance without a per-model branch.

**Resolution.** `workflow_for(entity, space=None)` normalizes the entity through
`WorkflowEntity` (an unknown name raises `ValueError` -- a programming error, not a
missing row), prefers the definition whose `key` equals the entity (the seed names
the topic lifecycle `topic`), and assembles a plain dict snapshot of the
definition with its states and edges. `space` is accepted and ignored: lifecycles
are global in V1.1, and the argument keeps the signature stable when per-space
workflows land. A missing definition, or one with no initial state, raises
`WorkflowNotConfigured` (a `LookupError`, so an existing `except LookupError`
still catches it).

**The machine.** `Machine.decide(from_name, to_name)` denies a move with no
defined edge before any guard runs, so an entity only moves along its transitions;
`from_name=None` resolves to the initial state, where an entity with no state yet
starts. A terminal state has no way out: whether or not a stray out-edge exists,
`decide` and `allowed` refuse to leave a state flagged `is_terminal`, so the flag
is an enforced invariant rather than a label, and `WorkflowTransition.clean` also
rejects such an edge at definition time. `allowed(from_name)` lists the open edges
leaving a state.

**Guards are data.** A guard is a JSON object naming a `role`, a `permission`
codename, and/or a `condition`, and `evaluate_guard` reads it -- there is no branch
of Python behind it, which is the plan's guardrail against reimplementing the
application in data. `condition` is a small closed grammar (`equals`,
`not_equals`, `in`, `not_in` over one context field), not a rules engine. The
evaluator fails closed everywhere it cannot decide: `None` and `{}` are the only
open values; a non-object (`[]`, `0`, `''`, `False`) denies; an object with a key
outside `GUARD_KEYS` (a typo such as `premission` written past `validate_guard`)
denies rather than falling open; a `condition` with a missing field, an unknown
operator, more than one operator, or a non-list `in` value denies; and a
role/permission guard with no `policy` denies -- the same stance `core.flags` takes
for a roles rollout before RBAC exists. A null-valued key reads as absent, matching
`validate_guard`.

**The sanctioned write.** `transition(instance, to_state, *, policy=None,
context=None)` reads the entity off `instance.workflow_entity` (a non-governed
object raises `TypeError`), refuses a current or target state that belongs to
another workflow, decides with the machine, and -- on allow -- sets
`instance.workflow_state` to the named `WorkflowState` row and saves. It audits
both outcomes: `workflow.transition` on an allowed move, `workflow.transition.denied`
on a refused one, each carrying the entity, the state the entity actually leaves
(the initial state when the FK is unset), the target, and the reason. Because it is
the one function that moves an entity, a caller cannot bypass the transition graph
or its guards.

**Caching.** The assembled row -- not the resolved machine -- is cached under
`workflows.workflow_cache_key(entity)` (`core.config.workflow:<entity>`), 300s TTL,
with a `__core_config_missing__` negative entry so a missing workflow is not
re-queried. Every workflow write clears precisely the affected entity's key, so
redefining a row changes the allowed transitions with no flush and no deploy --
the phase's measurable outcome. Each model's `save`/`delete` clears the new
entity's key and, when a row is re-pointed to a different entity, the old one's
too, so a definition/state/transition that moves cannot leave the old entity
answering from a stale machine for the whole TTL. `_assemble_workflow_row` drops
any transition whose endpoints are not both states of *this* definition (matched by
`workflow_id`, not by name -- the two seeds share state names) so a cross-workflow
edge a raw `save` created cannot resolve.

**Tests.** `core/tests/test_workflow_engine.py` (65): `workflow_for` resolution
(enum-or-value, `ValueError` on an unknown entity, `WorkflowNotConfigured` on no
definition and on no initial state, `LookupError` subclass, canonical-key
preference); `Machine.decide`/`allowed` (defined / undefined edge, `None` = initial,
terminal has no way out, the engine refuses to leave a terminal even with a raw
out-edge, `clean` rejects a terminal-source edge, `allowed` lists open edges); the
guard evaluator pure (empty open, non-object denial matrix, unknown-key denial,
permission/role fail-closed and against a stub policy, null key as absent, the
condition grammar, non-mapping denial); the write path (moves a new topic, records
the first move from the initial state and audits it, refuses an undefined move and
keeps the state, refuses to leave a terminal, accepts a state row, rejects a
foreign target, rejects a foreign current state, requires a governed entity,
permission guard fails closed then allows with a policy, a guard written past
`clean` denies); caching (machine served from cache via a `.update()` bypass,
negative cache cleared on a later creation, added/edited/deleted transition and
edited state reflected with no flush, cross-workflow edge dropped, and the old
entity's cache cleared when a definition/state/transition is re-pointed); and the
entity FKs (`workflow_entity` values, a new entity starts null, deleting a state
nulls the FK).

**Verification.** `ruff check .` clean; `makemigrations --check --dry-run` clean;
`pytest core/tests learning_logs/tests` -> **402 passed**; full suite `pytest` ->
**501 passed** (436 at Phase 9a + 65 this phase). Two cold-critic passes: the
first returned **FAIL** with two blockers and a major -- the evaluator ignored
unknown keys (a typo'd guard read as open), `if not guard` short-circuited every
falsy non-dict to open, and `is_terminal` was descriptive only (a raw out-edge
allowed escape) -- all three fixed (a denial on unknown keys, an open condition
narrowed to `None`/`{}`, and terminal enforced in `decide`/`allowed` plus rejected
in `clean`) with tests; a fresh cold critic then returned **PASS**, and its two
remaining coverage gaps (a shipped test that a re-point clears the OLD entity's
cache, for each of the three models; a role guard with `policy=None`) were closed
here. A latent name-collision hole in cross-workflow edge filtering (a foreign edge
named like a local one would survive) was found and fixed by matching the endpoint
by `workflow_id`.

---

## 18. Phase 10 — RBAC models and `has()` (2026-12-02)

Goal (plan Phase 10, §1.4 RBAC contract): authorization is grants in the
database, never `is_staff`. Phase 9b left role and permission guards failing
closed because no roles existed; this phase ships the `Permission` / `Role` /
`RoleAssignment` models, the `has()` / `has_role()` read path that resolves a
user's effective permissions through their assignments, the `policy_for`
adapter that wires the read path to the workflow engine's `Policy` port, and the
seed of the `owner` / `editor` / `viewer` / `moderator` roles.

**Added.** `core/rbac.py` (new): `GrantScope(TextChoices)` (`global` / `space`),
`SUBJECT_FIELDS = ('user', 'group')`, and the pure `scope_matches(scope_type,
scope_id, space_id)`; no ORM, the counterpart of `flags.py` for permissions.
`core/models.py` gains `Permission` (unique `codename`, `description`), `Role`
(unique `name`, `description`, M2M `permissions`), and `RoleAssignment` (a
`role`, exactly one of `user` / `group`, and a `scope_type` / `scope_id` pair),
each with per-model `save`/`delete` audit events. `core/admin.py` gains
`PermissionAdmin`, `RoleAdmin`, and `RoleAssignmentAdmin` with annotated subject
and scope columns. `core/config.py` gains the RBAC read path:
`has(user, codename, *, space=None)`, `has_role(user, name, *, space=None)`,
`policy_for(user, *, space=None)` and its private helpers `_UserPolicy`,
`_is_authenticated_user`, `_space_id`, `_applicable_assignments`. Migrations:
`core/migrations/0008_permission_role_roleassignment.py` (schema) and
`0009_seed_rbac.py` (seed, `RunPython(seed_rbac, unseed_rbac)`). Tests:
`core/tests/test_rbac.py`.

**The models.** `Permission.codename` is unique (e.g. `topic.publish`), so a
guard naming a codename and the row it resolves are the same string. A
`RoleAssignment` names its subject and its scope, and two `CheckConstraint`s keep
a row honest: `roleassignment_exactly_one_subject` requires exactly one of the
`user` / `group` FKs (both null or both set is rejected), and
`roleassignment_scope_consistent` forbids a `space`-scoped row with no
`scope_id`. `RoleAssignment.clean()` mirrors both checks so the admin form
reports the same rule the database enforces, and every RBAC write audits itself
like the other config models.

**The scope rule (pure).** `rbac.scope_matches(scope_type, scope_id, space_id)`
is the one place scoping is decided: a `global` grant matches every space
(always `True`); a `space` grant matches only when the asking `space_id` is not
`None` and equals the grant's `scope_id`. It lives in `rbac.py`, not `config.py`,
so the rule is unit-testable without the database and the read path only calls
it.

**The read path (never cached).** `has()` and `has_role()` read the rows on
every call on purpose: an authorization answer served from a cache is a
security hole, because a revoked grant stays live until the TTL. (The gate
tests still override the cache to `LocMemCache` because `transition` caches the
assembly of the workflow, not the grant.) `has()` resolves the user's
assignments -- their own and their groups' -- through `_applicable_assignments`,
filters them by `scope_matches`, and returns whether any assignment's role holds
the named permission. `has_role()` asks the same question about the role name.

**Fails closed on a subject that cannot hold a grant.** `_is_authenticated_user`
admits a subject only when it is an `AbstractBaseUser` instance *and*
`is_authenticated` *and* has a non-null `pk`. Anything else is denied, not an
error: a `SimpleNamespace(is_authenticated=True)` (a duck-typed object a
framework adapter might hand in) is denied rather than raising `AttributeError`
on `user.groups.all()`; an unsaved `User` (pk `None`) is denied rather than
raising; and an `AnonymousUser` is denied. The `isinstance(..., AbstractBaseUser)`
gate is what makes the check see through `SimpleLazyObject` -- the real type of
`request.user` -- without wrongly denying a lazy-wrapped real user: the
`AbstractBaseUser` check follows the lazy proxy to its resolved object, so a
lazy-wrapped `User` resolves and is allowed or denied on its real grants, while
a lazy-wrapped `AnonymousUser` is denied.

**The workflow adapter.** `policy_for(user, *, space=None)` returns a
`_UserPolicy` that implements `core.workflows.Policy`: `can(permission)` calls
`has()` and `has_role(role)` calls `has_role()`, both bound to the same user and
space. With Phase 9b's `transition(instance, to_state, policy=policy_for(
request.user, space=...))`, a role or permission guard now decides against real
grants instead of failing closed -- the phase's measurable outcome.

**The seed.** `0009_seed_rbac.py` seeds seven permissions (`topic.publish`,
`topic.edit`, `topic.delete`, `entry.create`, `entry.edit`, `entry.delete`,
`space.moderate`) and four roles: `owner` (6: every topic and entry codename),
`editor` (4: publish, topic edit, create, entry edit -- no delete), `viewer`
(0, deliberately: reading is scoped by ownership in V1.1, so a viewer is the
"authenticated but not a writer" baseline), and `moderator` (3: `space.moderate`,
`topic.publish`, `entry.edit`). No assignments are seeded -- a grant is to a
specific user or group and is created by the system or an operator, never by the
migration. The seed is idempotent (`update_or_create` + `permissions.set`), and
`unseed_rbac` reverses it.

**Tests.** `core/tests/test_rbac.py` (89): the pure scope rule (global matches
any space, space matches only its own, space never matches `None`); the models
(unique codename, the exactly-one-subject and scope-consistent constraints
enforced with `IntegrityError`, `clean()` rejecting the same, per-write audit
events); the `has()` / `has_role()` matrix (grant allows, its absence denies, a
group grant is effective, a global grant reaches every space, a space grant
scoped to another space denies, a space grant with no asking space denies);
fail-closed admission (a non-`User` subject is denied, an unsaved `User` is
denied, a `SimpleNamespace` claiming `is_authenticated` is denied, a
lazy-wrapped `User` resolves to its real grants, a lazy-wrapped `AnonymousUser`
is denied); not cached (a revoked assignment denies on the next call, a new
assignment allows on the next call); Django-admin separation (a domain grant
leaves `is_staff`, `is_superuser`, and `user_permissions` untouched); the
workflow adapter (`policy_for` allows a permission/role guard the user holds and
denies one they do not, driving `transition`); seed integrity (the seven
permissions and four roles exist, each role holds exactly its codenames, viewer
is empty); and the three admins.

**Verification.** `ruff check .` clean; `makemigrations --check --dry-run`
clean; `pytest core/tests/test_rbac.py` -> **89 passed**; full suite `pytest` ->
**590 passed** (501 at Phase 9b + 89 this phase). Three cold-critic passes
(escalated beyond the medium protocol's single pass because the first two
returned FAIL): round 1 **FAIL** -- `has()` raised `AttributeError` for a
duck-typed subject with a truthy `is_authenticated` (F1) and `ValueError` for an
unsaved `User` (F2), both fail-closed violations by exception rather than denial;
fixed by requiring a persisted pk and adding `test_an_unsaved_user_is_denied_
everything` and `test_a_subject_that_only_claims_to_be_authenticated_is_denied`.
Round 2 **FAIL** -- the pk-only gate still admitted a look-alike with
`is_authenticated=True, pk=1`, which raised at `core/config.py`. Final fix:
replace the gate with `isinstance(user, AbstractBaseUser) and user.is_authenticated
and user.pk is not None`, add `test_a_lazy_wrapped_user_is_resolved_not_denied`
and `test_a_lazy_wrapped_anonymous_user_is_denied` (a lazy-wrapped subject must
not be wrongly denied), and tighten the Django-admin-separation test
(`refresh_from_db()`, `is_superuser is False`, `user_permissions.count() == 0`)
while deleting a near-tautological seed test. Round 3 **PASS**: "N1 is closed.
I could not turn the fail-closed read path into a fail-open, and I could not
find a legitimate real-world subject the `isinstance(user, AbstractBaseUser)`
gate wrongly denies." No fail-open was found in any round; the fix only narrows
admission (a pure AND). Two accepted non-fixes, both fail-closed and unreachable
from framework callers: a string space id `'7'` denies an int `scope_id` 7, and
reversing the seed cascade-deletes operator assignments (inherent to reversing
a seed).

---

## 19. Phase 11 — `NotificationTemplate` and `ScheduleConfig` (2026-12-07)

Goal (plan Phase 11, §1.4): message wording and job cadence are data.
`NotificationTemplate` holds a message (channel, subject, body, placeholders) as
a row and `render_notification()` renders it; `ScheduleConfig` holds a beat entry
(task path, five crontab fields, an enable switch) as a row and
`core.beat.load_beat_schedule` builds beat's schedule from it. An operator edits
wording or cadence in the admin and it takes effect with no deploy; an inactive
template or a disabled schedule is inert.

**Added.** `core/notifications.py` (new): `NotificationChannel(TextChoices)`
(`email` / `push` / `in_app`), the closed placeholder grammar (`PLACEHOLDER_RE`,
`extract_variables`), the write gate `validate_template`, the renderer
(`render`, `render_text`), `RenderedNotification`, `TemplateRenderError`, and
`template_cache_key`; no ORM. `core/schedules.py` (new): `CRON_FIELDS`,
`CRON_RANGES`, the write gate `validate_crontab`, and `cron_expression`; no ORM.
`core/beat.py` (new): `load_beat_schedule`, the defensive Celery-beat loader.
`core/models.py` gains `NotificationTemplate` and `ScheduleConfig`, each with
per-model `save` / `delete` audit events. `core/admin.py` gains
`NotificationTemplateAdmin` (with `NotificationTemplateForm`) and
`ScheduleConfigAdmin` with a crontab preview. `core/config.py` gains
`notification_template(key)`, `render_notification(key, context=None)`, and
`NotificationNotConfigured`. `ll_project/celery.py` connects
`_load_beat_schedule` to `on_after_configure`. Migrations:
`core/migrations/0010_notification_schedule.py` (schema) and
`0011_seed_notifications_schedules.py` (seed). Tests:
`core/tests/test_notifications.py`, `core/tests/test_schedules.py`, and the two
beat-wiring tests in `tests/test_celery.py`.

**The models.** `NotificationTemplate.channel` is choices (`NotificationChannel`)
rather than a table: unlike wording, a new delivery channel is a code change.
`variables` is a `JSONField(list)` and `is_active` mirrors `FeatureFlag.enabled`
-- a row seeded for a later release stays inactive until its phase activates it.
`ScheduleConfig` keeps the five crontab fields as separate columns (each validated
against its own range) with `crontab_fields()` gathering them, `name` as the beat
entry key, and `task` as the dotted path to run. Both reuse the shared
`validate_key` and audit every write, like the other config models.

**The closed placeholder grammar (pure).** `PLACEHOLDER_RE` matches `{{ name }}`
with optional inner whitespace and a plain-identifier name; `\Z`, not `$`, so a
trailing newline cannot slip a malformed placeholder past a match. Anything the
regex does not recognise (`{% if %}`, `{{ a + b }}`, `{{{ x }}}`) is left
verbatim and, if a body uses it, is caught as an undeclared variable. There is no
expression evaluation, no filters, and no tag language: a general templating
engine is the "reimplement the application in data" the plan forbids.

**The write gate.** `notifications.validate_template(subject, body, variables)`
is the single definition of a valid template, called by
`NotificationTemplate.clean` (so the admin and any programmatic writer share it):
`body` is non-empty, `subject` is a string, `variables` is a list of unique
plain-identifier names, every placeholder is declared, and every declared name is
used. A typo (`{{ tpoic }}`) or a leftover declaration is a write error rather
than a silently dead string. `schedules.validate_crontab(fields)` is the parallel
gate for cadence: every field is present and named, and each accepts `*`, a
number, a range `a-b`, a step `*/n` or `a-b/n`, and comma lists, each checked
against its own range (`minute` 0-59, `day_of_week` 0-7 so both `0` and `7` mean
Sunday) -- so an out-of-range field is rejected at write time instead of raising
only when beat starts.

**The read path.** `render_notification(key, context)` resolves the *row* (not a
rendered message) from the cache -- so invalidation is exact and
`NotificationTemplate.save` clears precisely that key on every write, including a
rename's old key -- and substitutes each placeholder, raising
`TemplateRenderError` on a missing value rather than shipping a literal
placeholder. An inactive template reads as `None` / raises
`NotificationNotConfigured`, the way `feature_enabled` treats a master-switched-off
flag as off. `NotificationTemplateForm` coerces the empty JSON textarea to `[]`
so clearing it is a valid "no placeholders" edit rather than an `IntegrityError`.

**The beat loader.** `core.beat.load_beat_schedule` reads the enabled rows and
builds `{name: {'task': ..., 'schedule': crontab(...)}}`. It is defensive by
design: an unreadable table (a migration in progress, an unreachable database)
logs and returns `{}` so beat still starts, and one malformed row is skipped and
logged rather than taking the whole schedule down -- the write gate is what keeps
such a row out, and this is the read-side backstop.

**The bug found and fixed (the schedule the loader computed was never read).**
The hook first wrote `sender.conf.beat_schedule = load_beat_schedule()`. Celery's
configuration view is a `ChainMap` whose read of `beat_schedule` resolves the
prefixed key `CELERY_BEAT_SCHEDULE` first (the `prefix='CELERY_'` from
`namespace='CELERY'`), and that key is present in the Django-settings source
because `ll_project/settings.py` defines `CELERY_BEAT_SCHEDULE = {}`. Assigning
the bare attribute writes `changes['beat_schedule']`, which the settings source
shadows on read, so `conf.beat_schedule` came back as the empty static base and
beat would have scheduled nothing -- the phase's whole objective defeated without
an error. `tests/test_celery.py::test_beat_schedule_loader_replaces_the_schedule_from_rows`
caught it (a `KeyError` on the row the loader had just built). Fixed by writing
the same prefixed key the read resolves: `sender.conf[f'{NAMESPACE}_BEAT_SCHEDULE']
= load_beat_schedule()`, with the namespace hoisted to a `NAMESPACE` constant that
also feeds `config_from_object`, so the key and the namespace cannot drift.
Confirmed with a probe against the finalized view (`prefix='CELERY_'`,
`CELERY_BEAT_SCHEDULE` present in the settings map): the bare assignment did not
round-trip, the prefixed one did.

**The seed.** `0011_seed_notifications_schedules` creates the rows a later
release turns on -- `reminder.due` / `reminder.revision` (Phases 33 / 59),
`report.weekly` (Phase 26 area), `analytics.rollup` and `analytics.weekly_report`
(Phase 26), `notifications.reminder_sweep` (Phase 33), and `platform.backup`
(Phase 74) -- every template `is_active=False` and every schedule `enabled=False`,
the same shape Phase 8 uses for flags. The template bodies' declared `variables`
match the placeholders they use and the seeded cadences pass `validate_crontab`,
so the phase that flips a row on does not first have to fix it.

**Verification.** `ruff check .` clean; `makemigrations --check --dry-run` clean;
`pytest core/tests/test_notifications.py` -> **49 passed**;
`pytest core/tests/test_schedules.py` -> **42 passed**; the beat-wiring test in
`tests/test_celery.py` (its old `test_beat_schedule_is_empty_until_schedule_config_exists`
renamed to `test_beat_schedule_base_is_empty_so_cadence_is_data`) -> **passed**;
full suite `pytest` -> **686 passed** (92 gate tests this phase: 49 + 42 + 1).

---

## 20. Phase 12 — `AuditRecord` (append-only) and audit wiring (2026-12-07)

Goal (plan Phase 12, §1.4): every configuration write is recorded. `core.audit`
gains a real sink -- an append-only `AuditRecord` row per event -- and every
existing `save` / `delete` / rejected-read path plus login and logout now lands
in that table, each row carrying the actor and the request id that caused it.
The table is immutable by contract: no application code path can update or
delete a row.

**Added.** `core/middleware.py` (new): `RequestIDMiddleware`, which reads an
inbound `X-Request-ID` (else mints one), stashes it on the request, binds the
request id and the request into `core.audit`'s context vars for the duration of
the call, and echoes the id on the response. `core/signals.py` (new):
`user_logged_in` / `user_logged_out` receivers that call `audit.record`. Both are
connected from `core.apps.CoreConfig.ready()` (`from . import signals`).
`core/models.py` gains `AuditRecord`, `AuditRecordQuerySet`, and
`AuditRecordImmutable`. `core/audit.py` is rewritten from a log-only hook to a
persisting sink. `ll_project/settings.py` inserts
`core.middleware.RequestIDMiddleware` just after `AuthenticationMiddleware`.
`core/admin.py` gains a read-only `AuditRecordAdmin`. Migration
`core/migrations/0012_auditrecord.py` (schema). Tests:
`core/tests/test_audit.py` (new, 14 tests).

**The model.** `AuditRecord` is `actor` (FK `User`, `SET_NULL` -- deleting a user
must not erase the record of what that user did, unlike the `CASCADE` the other
FKs use), `action` (indexed), `target`, `before` / `after` (`JSONField`, one
populated per event: a write records `after`, a delete records `before`),
`request_id` (indexed), and `created_at` (indexed, `auto_now_add`). `Meta`
orders newest-first and indexes `(action, created_at)`.

**Append-only, enforced three ways.** `AuditRecord.save` raises
`AuditRecordImmutable` when `self._state.adding` is False, so an existing row
cannot be re-saved; `AuditRecord.delete` raises unconditionally; and
`AuditRecordQuerySet` overrides `update` and `delete` so the bulk paths
(`AuditRecord.objects.filter(...).update(...)` / `.delete()`) raise too. The
three cover the only ways Django offers to mutate a row, so a test that asserts
each raises is the proof the table is write-once. The production backstop is a
DB-level `INSERT`-only grant on the table (documented in `core/README.md`), the
plan's "insert-only DB grant".

**The sink.** `audit.emit(action, **fields)` routes to a hook if one is set --
the existing test suites set a list-collecting hook and so never touch the table
-- otherwise to `record_event`, which builds the row. `record_event` splits the
fields: a `.delete` action files the payload as `before` (the row being removed),
everything else as `after` (the row as written). `_json_safe` coerces the factual
payload so a value that is not JSON-native cannot make the audit write itself
fail. `audit.record(actor=, action=, target=, before=, after=, request_id=)`
fills the actor and request id from the context vars when the caller does not
pass them, so a model `save()` -- which receives no request -- still records who
and which request caused it.

**Redaction.** `is_secret` Setting rows never expose their plaintext to the audit
table: the payload records `value` as the redaction marker and `is_secret: True`,
so a secret change is still visible as an event without the secret itself in the
log. The gate test asserts the plaintext does not appear anywhere in `before` or
`after`.

**The context vars.** `bind_request(request_id, request)` returns the set tokens
and `unbind_request(tokens)` resets them, and the middleware does the bind/unbind
in a `try/finally` so the context is unbound even when the view raises -- a
leaked binding would mis-attribute the next request's writes. `current_actor()`
resolves `request.user` lazily and treats an anonymous user as no actor, so an
unauthenticated request records `actor=None` rather than erroring.

**The request id.** Inbound `X-Request-ID` is sanitised (`_clean`: strip
XML-invalid control characters, truncate to 64) before it is stored and echoed,
so a hostile header cannot inject a newline into the response or overrun the
column; a request without the header gets a fresh 32-char `uuid4().hex`.

**Auth wiring.** Login and logout are configuration-adjacent events the plan
names explicitly, so the two auth signals write `auth.login` / `auth.logout`
rows with the user as actor and the username as target.

**The admin.** `AuditRecordAdmin` is read-only: `has_add_permission`,
`has_change_permission`, and `has_delete_permission` all return `False`, so the
operator can inspect history but not edit or erase it through the UI.

**Verification.** `ruff check .` clean; `makemigrations --check --dry-run` clean;
`manage.py check` no issues; `pytest core/tests/test_audit.py` -> **14 passed**
(write records exactly one row; delete records `before`; a rejected config read
is recorded; an existing row cannot be saved; a row cannot be deleted; bulk
update refused; bulk delete refused; secret plaintext never in `before`/`after`;
middleware echoes the inbound header and stores `request_id` + actor; a fresh
32-char id when none sent; context unbound after the response; header sanitised;
login and logout each leave a row; the admin is read-only); full suite `pytest`
-> **700 passed** (14 gate tests this phase).

---

## 21. Phase 13 — Markdown pipeline (render + sanitize) (2026-12-07)

Goal (plan Phase 13, §1.4, decision 2): entry bodies render as sanitized HTML from
Markdown, server-side, with the library choice recorded. Decision 2 recommends
server-rendered Markdown (`markdown` + `nh3`/`bleach`) over a JS editor (P4:
simplest, testable, matches the no-JS-framework posture). This phase builds the
pipeline and its `Setting`; Phase 14 stores entries as Markdown, Phase 15 builds
the editor UI.

**Added.** `core/rendering.py` (new): the pure pipeline -- `MarkdownFlavor`
(`commonmark` / `gfm`), `DEFAULT_FLAVOR`, `validate_flavor`, `sanitize_html`, and
`render`. `core/config.py` adds `MARKDOWN_FLAVOR_KEY`, `markdown_flavor()`, and
`render_markdown()` (the read path). `core/migrations/0013_seed_editor_markdown_flavor.py`
(seed `editor.markdown_flavor` = `gfm`). `requirements.txt` adds `Markdown==3.11.4`,
`nh3==0.3.8`, `Pygments==2.21.0`. Tests: `core/tests/test_markdown.py` (new, 28
gate tests) and `evals/markdown/` (new): the corpus golden set (13 input/golden
pairs + 2 structural checks) with `regenerate_golden.py`.

**The library.** `markdown` (Python-Markdown) parses; `nh3` (Rust `ammonia`)
sanitizes. Pygments is Markdown's `codehilite` backend, so fenced code is
highlighted server-side with no client JS. Verified first-hand by a throwaway
probe before writing the module, not assumed from docs: Python-Markdown passes
raw HTML through verbatim (`<script>` in the source reaches the output unchanged),
so **the sanitizer is not optional** -- rendering user Markdown without it is a
stored-XSS hole. `nh3.clean` with a fixed `tags` allowlist drops the tag and, with
`clean_content_tags={'script', 'style'}`, the subtree too (so `alert(1)` does not
leak out as text), strips `javascript:`/`data:` URLs, and adds
`rel="noopener noreferrer"` to a surviving link.

**`core/rendering.py` (pure).** `MarkdownFlavor` is a `TextChoices`: `commonmark`
(no extensions) and `gfm` (`extra`, `sane_lists`, `nl2br`, `codehilite`). A flavor
is a fixed enum, not a free-form extension list -- a caller that could name
arbitrary extensions could reach Python-Markdown's config, and adding a flavor is
a code change while selecting one is a `Setting` edit. `render(text, flavor)` parses
then calls `sanitize_html`; `None` and `''` render to `''`; a non-string is coerced
with `str`; an unknown flavor raises `ValueError` so a bad explicit write fails
loudly. The module is deterministic and ORM-free -- the same `(text, flavor)`
always yields the same bytes -- so the storage write path (Phase 14), the data
migration that backfills `body_html`, and the tests share one renderer, and the
data migration can call it without importing a model.

**The allowlist.** `_ALLOWED_TAGS` covers every tag the renderer emits plus common
text formatting. Images are deliberately absent: a Markdown `![]()` is attachment
territory (Phase 16) and an arbitrary `<img>` is a tracking-pixel and
mixed-content vector. `id` and `name` are never allowed (DOM-clobbering vectors),
so an `attr_list` that sets one has it stripped. `class` is allowed only on the
tags the renderer and Pygments emit, so a highlighted block keeps
`class="highlight"` and its token spans while arbitrary classes are dropped.
`url_relative='pass_through'` (nh3's spelling -- `pass-through` raises) keeps a
relative link without anchoring it.

**The read path.** `config.markdown_flavor()` reads the `editor.markdown_flavor`
`Setting`; a value that is not a known flavor is a misconfiguration, so it is
audited (`setting.read.invalid`) and the default is returned -- a render path must
not 500 the page a user is reading over a bad flavor name. `config.render_markdown(
text, flavor=None)` resolves the flavor (the `Setting` unless the caller passes
one, which the Phase 14 data migration does explicitly) and delegates to the pure
`render`. Flipping the `Setting` row changes the rendered output with no deploy,
which is the P0 proof.

**The corpus eval.** `evals/markdown/` freezes a golden set: each `corpus/*.md` is
rendered with GFM and compared byte-for-byte to `golden/*.html`, so any change to
the parser, the flavor's extensions, or the allowlist shows up as a reviewable
diff rather than passing silently. The gate tests assert the invariants (XSS inert,
deterministic); the eval asserts the exact bytes (the lane that answers "did the
output move?"). `regenerate_golden.py` rebuilds the set after a deliberate change.
A new `eval` marker (registered in `pytest.ini` for `--strict-markers`) separates
the lane: `pytest -m eval`.

**The seed.** Migration `0013` seeds `editor.markdown_flavor` = `'gfm'` at global
scope with `update_or_create` and a `RunPython` reverse, the same shape as the
Phase 7b/8/11 seeds, so a fresh database and an empty row behave identically.

**Verification.** `ruff check .` clean; `makemigrations --check --dry-run` clean;
`pytest core/tests/test_markdown.py` -> **28 passed** (10 parametrized XSS
payloads inert; script content dropped not unwrapped; `javascript:` URL stripped
with the link text kept; a safe link keeps its href and gains `rel`; the raw-HTML
passthrough premise; determinism twice and across calls; emphasis/code conversion;
empty/`None` -> `''`; non-string coerced; GFM renders a table while commonmark
leaves it as text; GFM highlights a fence while commonmark leaves a plain code
block; an unknown flavor raises from the pure renderer; the default when no row;
changing the `Setting` changes the output; an unknown flavor falls back and is
audited; an explicit flavor overrides the `Setting`); `pytest evals/markdown -m
eval` -> **15 passed** (13 golden cases + a non-empty-corpus guard + a
no-orphan-golden guard); full suite `pytest` -> **743 passed** (28 gate + 15 eval
this phase).

---

## 22. Phase 14 — Entry schema: `text` → `body_markdown` + derived `body_html` (2026-12-08)

Goal (plan Phase 14, §1.4): make an entry body Markdown at rest. Phase 13 built the
render pipeline; this phase stores entries through it. The reference's `Entry.text`
was a plain `TextField` rendered with `|linebreaks`; it becomes `body_markdown`
(the author's source) plus `body_html` (the sanitized render, written on every
save) and `updated_at`. Phase 15 builds the editor UI on top.

**Renamed, not dropped.** `Entry.text` is renamed to `body_markdown`
(`RenameField`), so every existing entry keeps its body with no copy step. That is
a deliberate choice over drop-and-add: the field is a rename, not a new field, and
the reference data survives.

**Added.** `learning_logs/models.py`: `Entry.body_markdown` (renamed `text`),
`Entry.body_html = TextField(blank=True, editable=False)`, `Entry.updated_at =
DateTimeField(auto_now=True)`, and an `Entry.save` override that sets
`self.body_html = render_markdown(self.body_markdown)` before `super().save` and
widens `update_fields` to include `body_html` so a partial save cannot leave a
stale render. `learning_logs/forms.py`: `EntryForm` now edits `body_markdown`
(the label stays empty and the widget keeps its `aria-label`, so nothing moves on
screen). `learning_logs/templates/learning_logs/topic.html` and
`delete_entry.html`: render `{{ entry.body_html|safe }}` in place of
`{{ entry.text|linebreaks }}`. Migrations:
`0005_entry_body_markdown.py` (RenameField + AddField `body_html` + AddField
`updated_at`) and `0006_backfill_entry_body_html.py` (RunPython backfill and its
reverse). Tests: `learning_logs/tests/test_entry_markdown.py` (new, 11 gate
tests).

**Why the render is stored, not computed per request.** The render is
deterministic (Phase 13), so storing it means a topic page does not parse
Markdown on every view, and the exact bytes a reader saw can be diffed later. The
cost is the classic derived-column hazard -- the stored render drifting from its
source -- which the `save` override closes for every `save()`-routed write: a
full save, or a partial save whose `update_fields` names `body_markdown`,
recomputes `body_html` and (on the partial path) adds it to the same
`update_fields`, so the two columns land together. A partial save that does *not*
name `body_markdown` deliberately leaves the stored render alone rather than
deriving HTML from an in-memory body the same save is not writing. A cold critic
probe (`/tmp/phase14-critique/attack.py`, run under `manage.py shell`, results
below) tried the six write shapes; the three `save()`-routed ones are consistent
and two inherent Django bypasses remain.

**The one boundary, stated plainly.** A write that never calls `save()` --
`QuerySet.update(**)` or `bulk_create` -- leaves `body_html` untouched, because
Django fires no hook there. Neither appears anywhere in the application code, so
no supported path can drift; the Phase 15 editor saves through the model, and the
Phase 14 backfill sets `body_html` itself. Closing it fully would need a database
trigger or a generated column, which is more machinery than this app's write
volume justifies. This is the documented limit of the derived column, not a
silent one.

**`editable=False`, and the only `|safe` on the model.** `body_html` is not a form
field, so a POST cannot set it and an author cannot paste HTML behind the
sanitizer. Because it only ever holds the Phase 13 render of the author's Markdown,
it is the one entry field a template marks `|safe`; the source (`body_markdown`)
is never rendered raw. The security suite proves the integration: a markup payload
stored as a body lands inert (`<script`, `onerror=`, `onload=`, `javascript:` all
absent from the stored render), which is strictly stronger than the escaping the
old `|linebreaks` path provided -- the payload is stripped, not shown as entities.

**The backfill.** `0006` renders each row's existing `body_markdown` and writes
`body_html`. It calls the pure `core.rendering.render` with the flavor pinned to
GFM rather than `core.config.render_markdown`: the migration must not depend on the
`editor.markdown_flavor` `Setting` row or the cache, must not go through
`Entry.save` (whose override imports the configuration engine mid-migration), and
must be deterministic regardless of any operator override in force at migration
time. The reverse clears `body_html`. The migration is applied on every test run
(pytest builds the database from scratch), and a gate test calls the backfill
function directly against a row whose `body_html` was blanked, which is the exact
state `0005` leaves a pre-Phase-14 row in.

**Consumers updated.** Every reader of the old field moved with it: the two
templates, `EntryForm`, and four test modules (`test_entry_views`,
`test_models`, `test_security`, `test_accessibility`, plus `test_topic_views`
which creates entries). `test_accessibility` follows the field's new id
(`id_body_markdown`); the accessible name is unchanged ("Entry text"), so the
Phase 8 fix still holds. `Topic` is untouched -- only the entry body is Markdown.

**Verification.** `ruff check learning_logs core` clean; `makemigrations --check
--dry-run` -> "No changes detected"; `pytest learning_logs` -> **135 passed**
(124 before, +11 new); full suite `pytest` -> **754 passed** (743 before, +11).
The cold critic probe (`/tmp/phase14-critique/attack.py`) drove six write shapes
under `manage.py shell` (rolled back): `create()`, `save(update_fields=
['body_markdown'])`, `save(update_fields=['date_added'])`, and
`save(update_fields=[])` all leave `body_markdown` and `body_html` in step; the
`QuerySet.update` and `bulk_create` bypasses do not, which is the documented
boundary above. The first run of the probe caught a real drift bug -- the original
override widened `update_fields` on *every* partial save, so
`save(update_fields=['date_added'])` wrote HTML derived from an unsaved body while
the row kept the old markdown -- which the override now avoids by recomputing only
when `body_markdown` is being written.

---

## 23. Phase 15 — Markdown entry editor: preview pane + highlighting (2026-12-08)

Goal (plan Phase 15, §1.4): the entry editor. Phase 14 made a body Markdown at
rest; this phase gives the author a way to write it -- a live preview beside the
textarea, syntax-highlighted code blocks, and a `rich_editor` feature flag so the
richer UI ships dark. Plan Markdown Decision 2 fixes the approach: **server-rendered
Markdown, no JS editor framework.** The preview is not a second client-side
renderer that could drift from what is stored; it is the same server pipeline the
save path runs, called over a small endpoint.

**The parity contract.** `learning_logs/views.py` adds `preview_markdown`, a
`@login_required` `@require_POST` view that renders the submitted `body_markdown`
through `core.config.render_markdown` and returns `{"html": ...}`. `Entry.save`
(Phase 14) calls that same function, so the preview and the stored `body_html` are
the same bytes. Two tests pin it: a gate test (`test_preview_matches_what_saving_stores`)
and the corpus eval below. The preview is gated by the `rich_editor` flag -- off,
the endpoint 404s, so the flag controls the capability, not only whether the pane
is drawn. `_rich_editor_enabled(request)` is shared by the view that renders the
form and the endpoint. Accepted order of decorators: an anonymous request of any
method redirects to login (`login_required` first), a signed-in `GET` is 405
(`require_POST`), and only a signed-in `POST` with the flag on renders.

**The UI.** `learning_logs/templates/learning_logs/_markdown_editor.html` is
included by `new_entry.html` and `edit_entry.html` (before the submit button, so
the pane sits with the field). With the flag off it renders nothing and the plain
textarea the app has always shown is the whole editor. With it on, a debounced
(400 ms) script posts the textarea to the endpoint and assigns the sanitized HTML
to the pane. The HTML is sanitized server-side before it leaves, which is what
makes the `innerHTML` assignment safe. `learning_logs/urls.py` adds the `preview/`
route; `base.html` links a committed Pygments stylesheet
(`learning_logs/static/learning_logs/pygments.css`, generated from Pygments'
`default` style for the `highlight` css class the renderer emits), and a gate test
asserts the shipped file equals what Pygments generates so a version bump surfaces
as a diff.

**Accessibility.** The pane is a labelled `role="region"`
(`aria-labelledby` the visible "Preview" heading) and is deliberately **not** a
live region: the whole `innerHTML` is replaced on every debounced render, so
`aria-live` there would re-announce the entire preview on each keystroke pause. A
separate visually-hidden `role="status"` node carries short, infrequent messages
(a render error, or that a render succeeded after one), announced only on a state
transition so a burst of successful renders stays silent.

**The critic pass and the blocker it found.** This phase ran the medium-task
protocol: one cold, adversarial critic with no part in building it
(`/tmp/phase15-critique/`). Verdict **PASS_WITH_FINDINGS**: the four frozen
acceptance criteria were independently reproduced (parity byte-for-byte over the
corpus, an XSS payload battery fully inert, correct gating, GET/POST/CSRF/auth
status codes), but the critic found a blocker -- **rendering is unbounded and
quadratic**. Python-Markdown's inline-emphasis pass is quadratic in the emphasis
marker count, so `preview_markdown` and `Entry.save` would render attacker- or
user-shaped Markdown with no cap; the critic measured 150 KB of `*a*` at ~90 s of
CPU. That is a cheap denial-of-service through one authenticated POST, and a UX
trap for a user pasting emphasis-heavy prose.

**The fix, in one place.** `core/rendering.py` gains a "Rendering bounds" gate:
`MAX_RENDER_CHARS = 64 * 1024`, `MAX_EMPHASIS_MARKERS = 8000`,
`class RenderInputTooLarge(ValueError)`, and `check_renderable(text)`. `render`
calls `check_renderable` before parsing, so **every** caller -- the entry save
path, the Phase 14 backfill migration, and the Phase 15 endpoint -- is bounded by
the same rule and none of them has to remember it. The endpoint answers an
over-bound body with **413** and a JSON `error`; `EntryForm.clean_body_markdown`
calls the same `check_renderable` and surfaces it as an inline field error, so the
save path re-renders the form (200) instead of raising inside `save()` (500). The
other five findings -- the `aria-live` flood, a CSRF token read from the wrong
form's `querySelector`, a stale preview with no request sequencing, a missing
empty/error state, and a docstring that misstated the GET status -- are fixed; the
script now scopes the token to its own form, aborts a superseded fetch, and shows
an empty-state hint.

**Verification.** `ruff check learning_logs core evals` clean; `makemigrations
--check --dry-run` -> "No changes detected"; `pytest learning_logs core evals` ->
**698 passed**; the full suite `pytest` -> **798 passed** (754 before, +44). The
bound was re-measured directly: the critic's 150 KB `*a*` payload, ~90 s before,
now raises `RenderInputTooLarge` in 0.0000 s, while a realistic 22 KB entry renders
in 0.26 s.

---

## 24. Phase 16 — Attachments: upload, validation, owner-scoped storage (2026-12-08)

Goal (plan Phase 16, §1.4): images, PDFs, and documents attach to entries under
operator-set limits. The limits are `Setting` rows, not constants, so an operator
raises the ceiling or narrows the allowed types from the admin with no deploy --
which is the phase's acceptance criterion, not a nicety.

**The policy is pure, the read path is one place.** `core/media.py` holds the
deterministic upload policy: `normalize_content_type`, `normalized_allowed`,
`is_allowed_type`, `max_bytes`, `check_upload`, and `checksum`, with
`DisallowedType`/`UploadTooLarge` and the `DEFAULT_ALLOWED_TYPES` /
`DEFAULT_MAX_UPLOAD_MB` constants. It reads no configuration and touches no ORM,
so every branch is exhaustively testable. `core/config.py` gains the read path --
`allowed_media_types()` and `max_upload_bytes()` -- which resolves the two
`media.*` rows through the same typed, cached accessor as every other value and
hands the resolved values to the policy. A malformed row is audited
(`setting.read.invalid`) and degrades to the curated default, never to "allow
everything". This mirrors the Phase 13 split (`core.rendering` pure,
`render_markdown` the read path).

**The model and storage.** `learning_logs.models.Attachment` (migration
`0007_attachment`) is the plan's §1.4 row: `entry` FK, `file`, `original_name`,
`content_type`, `size`, `checksum`, `uploaded_at`. Bytes go to the Phase 4
storage backend; `attachment_upload_to` stores each file under
`attachments/<entry_id>/<uuid><ext>`, never the user's filename, so a crafted
name can never reach the backend as a path. The human name lives only in
`original_name` and only in the download's `Content-Disposition`.

**The views, owner-scoped and flag-gated.** `learning_logs/views.py` adds
`upload_attachment` (`@login_required @_attachments_required @require_POST`),
`serve_attachment`, and `delete_attachment`. Every lookup is scoped through
`entry__topic__owner`, so a cross-user id and a nonexistent id both 404 and write
nothing. `serve_attachment` streams the bytes through the view (not the media
URL), so ownership is checked on every read, and answers 404 -- not 500 -- when a
row's bytes are gone. The `attachments` flag (seeded off in
`core/migrations/0005_seed_feature_flags.py`) gates the whole capability; the
`_attachments_required` decorator runs before `require_POST`, so with the flag off
every method of every route 404s and the route's existence is not observable.
`AttachmentForm.clean_file` surfaces a policy rejection as an inline field error,
so the topic page re-renders the error on the entry that produced it, and the
per-entry list plus upload form live in `topic.html` behind the flag.

**Config seeded.** `media.max_upload_mb` was seeded by Phase 7a and the
`attachments` flag by Phase 8; this phase seeds the missing half,
`media.allowed_types`, in `core/migrations/0014_seed_media_allowed_types.py`. A
gate test pins the seeded row against `core.media.DEFAULT_ALLOWED_TYPES` so the
migration and the constant cannot drift.

**The critic pass and what it found.** Medium-task protocol: one cold,
adversarial critic with no part in building it (`/tmp/phase16-critique/`). Verdict
**PASS_WITH_FINDINGS** -- all five frozen acceptance criteria independently
reproduced (a disallowed type stores zero bytes, checked at the storage backend;
the exact-ceiling boundary; 60 MB rejected at the default and accepted after
raising `media.max_upload_mb` to 70, end to end through the view; owner scoping on
all three routes; the checksum rewind proven against the on-disk bytes with 120 KB
random round-trips). Two MINOR findings were fixed: **B-1**, with the flag off a
`GET` to the upload route returned 405 (require_POST ran before the flag check),
now 404 via the decorator; **J-2**, a row whose bytes had drifted out of storage
raised 500, now 404. Two were noted and not changed: **J-1**, the type gate judges
the client-declared content type (the plan defers real content validation to Phase
17's scanner), and a NIT about the `file` field's default `max_length=100` versus
`original_name`'s 255, which cannot bite because the stored name is a ~69-char
UUID path, never the original name.

**Verification.** `ruff check learning_logs core evals` clean; `makemigrations
--check --dry-run` -> "No changes detected"; `pytest core/tests/test_media.py
learning_logs/tests/test_attachments.py` -> **58 passed**; `pytest
evals/attachments -m eval` -> **22 passed**; the full suite `pytest` -> **880
passed** (Phase 16 adds 80 tests: 58 gate + 22 eval).

---

## How to run the reference

```bash
# official app, styled, on the local interpreter
cp -r /tmp/pcc_3e/chapter_20/styling_learning_log /tmp/ll_ref
cd /tmp/ll_ref
/home/codetitan/projects/Learning_Log/.venv/bin/python manage.py migrate
/home/codetitan/projects/Learning_Log/.venv/bin/python manage.py runserver 127.0.0.1:8765
# then open http://127.0.0.1:8765/
```

Login with the seeded demo account: username `demo`, password `demopass123` (local throwaway only).

Screenshot re-capture: reproduce the §8 baseline with headless Chrome plus `puppeteer-core` against the server above and the `demo` account. Log in for the private pages, use a fresh context for the public pages, assert each page's content and that Bootstrap applied, then write `reference/screenshots/`.
