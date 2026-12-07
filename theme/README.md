# `theme` — the design system

`theme` is the Django app that owns Maarifa's design system: the shared static
assets (tokens, base, components, utilities, JS islands, icons, fonts) and the
one base layout every page extends. It owns no models, no URLconf, and no
business logic. It is the workspace "one concern, one directory" rule applied at
app scale — the screens stay in `learning_logs`, the design system lives here.

This README is the **conventions doc** Phase F1 requires. It is the one place
that fixes the rules every later frontend phase follows, so a new file has one
obvious home and a new class has one obvious shape. The design and the phase-by-
phase plan are in [frontend.md](../frontend.md); this file is the part an
engineer reads before adding the first component.

## Status

Phase F1 shipped the app skeleton; Phase F2 wired the shared asset pipeline.

| Present now (F1–F2) | Added by later phases |
| --- | --- |
| `apps.py` (`ThemeConfig`), `__init__.py` | the full token set (F3) |
| `templates/theme/base.html` — the asset-wired layout | the real app shell: nav, footer, messages (F4) |
| `templates/theme/components/icon.html` | the rest of the components (F4) |
| `static/theme/css/*` — five layer files, `@layer`-declared, one seed token | the base and component rules (F3) |
| `static/theme/fonts/inter/*` — self-hosted Inter woff2 | JS islands (F4) |
| `static/theme/icons/lucide-sprite.svg` — the first 16 icons | icons beyond that slice (later) |
| `static/theme/vendor/bootstrap/*` — Bootstrap 5.3.8 served locally | — |
| `tests/` — app, asset, component, and browser (axe) gates | token-contrast, per-component tests (F3, F10) |

`base.html` preloads the self-hosted Inter, loads Bootstrap from our own origin
(not the CDN), and links the five design-system stylesheets in cascade order.
No existing page extends it yet; that migration is F4.

## The four conventions

### 1. Class prefix `mf-`

Every Maarifa CSS class and every design-token custom property is prefixed
`mf-`, so it can never collide with Bootstrap's class namespace. Maarifa owns
the look; Bootstrap keeps the grid (`container`, `row`, `col`) and utility
spacing. A rule that styles a Maarifa thing is written as `.mf-card`,
`.mf-btn--primary`, `.mf-badge`; a rule that styles a Bootstrap thing is written
in a page's own stylesheet, not here.

Custom properties follow the same prefix: `--mf-color-accent`, `--mf-space-4`,
`--mf-radius-md` (the full set is `tokens.css`, F3, per frontend.md §5.2–§5.4).

```
good:  .mf-card { padding: var(--mf-space-4); }
bad:   .card   { padding: 16px; }        /* collides with Bootstrap .card */
bad:   --color-accent: #0e7490;          /* unprefixed token */
```

The `mf-` prefix is the single test for "is this the design system or is this
Bootstrap": if it starts with `mf-`, it lives in `theme`; if it does not, it is
Bootstrap and `theme` must not redefine it.

### 2. Component-include pattern

A reusable piece of markup is an `{% include %}` file under
`theme/templates/theme/components/`. It is parameterised **through the include
tag, with `only`**, so a component can read exactly the variables it was given
and nothing from the page's context. That is what makes a component safe to
reuse: it cannot silently depend on a variable that happened to be in scope.

```django
{# theme/templates/theme/components/status_badge.html #}
<span class="mf-badge mf-badge--{{ state|lower }}">{{ label }}</span>
```

```django
{# caller: pass every value the component needs, and nothing else leaks in #}
{% include "theme/components/status_badge.html" with state=state label=state only %}
```

Rules:

- One component per file, named for the thing it renders (`status_badge.html`,
  `card.html`, `empty_state.html`).
- No component reaches into the DB, the config engine, or a view. It renders the
  values it is handed. Anything computed (a badge's colour, a transition's
  label) is computed in Python and passed in — the server stays the source of
  truth (frontend.md §4.8, Decision 5).
- A component that needs its own CSS gets an `mf-` class, defined in
  `components.css`, never an inline `style`.

### 3. JS-island pattern

The only JavaScript is small self-contained islands that enhance one region of
one page. There is no client framework and no build step (frontend.md §4.1). The
reference implementation is the existing Markdown preview island,
[`_markdown_editor.html`](../learning_logs/templates/learning_logs/_markdown_editor.html),
which becomes `theme/static/theme/js/editor.js` in F4.

Every island is an ES module that exports `init(root)` and is called once from
`base.html` after `DOMContentLoaded`:

```js
// theme/static/theme/js/toast.js
export function init(root) {
  if (!root) return;              // a page without this region pays nothing
  // ... wire the one behavior, scoped to `root` ...
}
```

Rules:

- **Guard the root.** `init` returns early if its element is absent, so a page
  that does not use the island downloads and runs no work for it.
- **Scope to the root element**, never `document`, so two islands on one page do
  not fight.
- **Progressive enhancement.** The page works with the script absent; the island
  adds behavior, it does not provide the page.
- **Debounce, `AbortController`, and an ARIA live region** where an island does
  network work or updates text a screen reader must announce — the pattern the
  preview island already sets.
- **No inline scripts.** Scripts are external files so the production CSP can
  stay `script-src 'self'` (F12). CSRF comes from a scope-safe lookup of the
  form's `csrfmiddlewaretoken`, as the preview island does today.

### 4. Asset pipeline stance

- **No bundler.** There is no JS module graph to bundle: Django serves the
  static files, and the JavaScript is a handful of hand-written files. No Node,
  no Vite, no build step, no extra CI job (frontend.md §4.1–§4.2).
- **Assets live in app static directories.** `theme/static/theme/` is served by
  Django's app-directories finder; `STATICFILES_DIRS` stays unset. This is why
  it is a Django app rather than a project-level `static/`: an app's `static/`
  and `templates/` are auto-discovered and the app is independently testable
  (frontend.md §4.2).
- **Bootstrap moves off the CDN** to a locally served copy in F2 (decision D2)
  — one fewer render-blocking third-party request.
- **`ManifestStaticFilesStorage` (hashed filenames): recorded as yes, enabled at
  F11 (decision D3).** Fingerprinting improves caching but requires
  `collectstatic` discipline, and every template that hard-codes a static path
  must go through `{% static %}` first. F1 records the stance; it does not change
  the storage backend. Until F11 the project keeps Django's default
  `StaticFilesStorage`.

## Folder structure

The target layout (frontend.md §4.2); F1 ships the directories, later phases add
the files:

```
theme/
├── apps.py                       # ThemeConfig
├── __init__.py
├── static/
│   └── theme/
│       ├── css/                  # tokens.css, base.css, components.css, utilities.css (F2–F3)
│       ├── js/                   # toast.js, confirm.js, nav.js, editor.js (F4)
│       ├── icons/                # lucide-sprite.svg (F2)
│       └── fonts/inter/          # self-hosted Inter woff2 (F2)
└── templates/
    └── theme/
        ├── base.html             # the one layout every page extends
        └── components/           # {% include %} components (F4)
```

Where a new frontend file goes:

| You are adding | It goes in |
| --- | --- |
| A design token (colour, type, space) | `static/theme/css/tokens.css` |
| A reset, element default, or focus style | `static/theme/css/base.css` |
| An `mf-` component style | `static/theme/css/components.css` |
| A one-off layout utility | `static/theme/css/utilities.css` |
| A page-enhancing behavior | `static/theme/js/<island>.js` |
| An icon | `static/theme/icons/lucide-sprite.svg` |
| A reusable piece of markup | `templates/theme/components/<name>.html` |
| A screen (page template) | the owning app, e.g. `learning_logs/templates/` |

Page templates live with their app, not here. `theme` holds only what every page
shares.

## Template inheritance

Screens extend `theme/base.html`. The migration is staged and zero-risk
(frontend.md §5.14): in F4, `learning_logs/base.html` shrinks to an
`{% extends "theme/base.html" %}` that fills the inherited blocks, so every
existing page keeps rendering through a name it already uses while the new shell
is layered underneath. Pages migrate to extending `theme/base.html` directly one
at a time, after that.

## Layout

- `apps.py` — `ThemeConfig`, the app configuration; no `ready()` hook, because
  the app holds no models and connects no signals.
- `templates/theme/base.html` — the base layout seed; the page contract
  (`title`, `head`, `body` blocks) that F4 builds out.
- `static/theme/` — the served asset root; the app-directories finder only
  registers the app once this directory exists.
- `tests/` — the app's gate tests.

## Tests and evals

Gate tests live in `theme/tests/` and run on every commit. F1 ships
`test_app.py`: the app is installed, its `AppConfig` class loads, `base.html`
resolves **from this app**, and `static/theme/` is registered with the
app-directories finder. Later phases add component tests, the token-contrast
script, and the axe lane (F3, F10). The design system has no eval lane of its
own; its quality gate is the contrast and accessibility suite.
