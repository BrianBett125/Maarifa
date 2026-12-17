# `theme` — the design system

`theme` is the Django app that owns Maarifa's design system: the shared static
assets (tokens, base, components, utilities, JS islands, icons, fonts) and the
one base layout every page extends. It owns no models, no URLconf, and no
business logic. It is the workspace "one concern, one directory" rule applied at
app scale — the screens stay in `learning_logs`, the design system lives here.

This README is the **conventions doc** Phase F1 requires. It is the one place
that fixes the rules for the shipped design system, so a new file has one
obvious home and a new class has one obvious shape. The current design direction
and phase plan are in [plan.md](../plan.md) §4; this file documents the shipped
implementation conventions an engineer follows when adding a component.

## Status

Phase F1 shipped the app skeleton; Phase F2 wired the shared asset pipeline;
Phase F3 shipped the design system itself (the token set, the base layer, the
`.mf-` components) and the styleguide that renders all of it; Phase F4 shipped
the app shell (`theme/base.html` with the skip link, `.mf-nav`, the messages
region, `main`, and the footer), the reusable component includes, and the JS
islands, and moved every existing screen onto the shell by shrinking
`learning_logs/base.html` to an `{% extends %}`.

| Present now (F1–F4) | Added by later phases |
| --- | --- |
| `apps.py` (`ThemeConfig`), `__init__.py` | — |
| `templates/theme/base.html` — the app shell (skip link, `.mf-nav`, messages, `main`, footer, island bootstrap) | — |
| `templates/theme/components/*` — `icon` plus the F4 set: `nav`, `footer`, `messages`, `status_badge`, `card`, `empty_state`, `page_header`, `confirm` | more components as screens need them |
| `templates/theme/styleguide.html` + `styleguide_section.html` — the living fixture | keeping it current as CSS components land |
| `static/theme/css/tokens.css` — the full token set, light + dark | — |
| `static/theme/css/base.css` — element defaults, focus ring, reduced-motion | — |
| `static/theme/css/components.css` — the `.mf-` components | more components as screens need them |
| `static/theme/css/{bootstrap,fonts,utilities}.css` | — |
| `static/theme/fonts/inter/*` — self-hosted Inter woff2 | — |
| `static/theme/icons/lucide-sprite.svg` — the first 16 icons | icons beyond that slice (later) |
| `static/theme/js/*` — the JS islands: `main`, `nav`, `toast`, `confirm`, `editor` | new islands as screens need them |
| `static/theme/vendor/bootstrap/*` — Bootstrap 5.3.8 served locally | — |
| `tests/` — app, asset, component, contrast, and browser (axe) gates | an eval lane, only if one is ever justified (F10) |

`base.html` preloads the self-hosted Inter, loads Bootstrap from our own origin
(not the CDN) through the layer wrapper `bootstrap.css`, and then links the five
design-system stylesheets in cascade order. It is the one layout every page
extends: F4 moved the existing screens onto it by shrinking
`learning_logs/base.html` to an `{% extends %}` shim, so every page renders
through the new shell while each screen's own chrome migrates one phase at a
time (F5–F8).

## The design system (F3)

The four CSS layers are the whole system: `tokens.css` holds every value,
`base.css` gives elements their defaults, `components.css` holds the `.mf-`
classes, and `utilities.css` is the last (still empty) layer reserved for
one-off helpers. `tokens.css` is the only file a value literal may live in
(frontend.md §5.2–§5.4); `base.css` and `components.css` read tokens and nothing
else.

### What each token group is for

| Group | Prefix | Job |
| --- | --- | --- |
| Colour | `--mf-color-*` | forest and sage brand colors, green-tinted neutral ramps, and four status pairs (solid + soft tint) |
| Lifecycle | `--mf-state-*` | maps the four workflow states (`draft`/`inprogress`/`reviewing`/`mastered`) onto status colours, so a badge reads state, not a raw colour |
| Typography | `--mf-font-*`, `--mf-text-*`, `--mf-leading-*`, `--mf-weight-*` | two families; an eight-step size scale, each step with its leading; four weights |
| Space | `--mf-space-1..8` | the one spacing ramp |
| Radius | `--mf-radius-*` | four steps; `full` for pills |
| Elevation | `--mf-shadow-*` | three shadows; "level 0" is a border, not a shadow |
| Z-index | `--mf-z-*` | nav < dropdown < modal < toast |
| Motion | `--mf-dur-*`, `--mf-ease` | two durations and one easing curve |

### Light and dark

Light is the `:root` block; dark is a single `[data-theme="dark"]` override, so
the dark theme is not a second copy of the component rules. Both themes keep the
forest-green identity. Dark mode uses pine backgrounds, green surfaces, moss
borders and sage accents; it does not switch to a navy palette. `data-theme` can
sit on any element, so a subtree (or one styleguide panel) re-themes on its own,
because custom properties inherit.

### The `var()` alias rule

A `var()` inside a custom-property declaration is substituted **where it is
declared, not where it is used**. So `--mf-state-draft: var(--mf-color-neutral)`
declared only in `:root` bakes in the light neutral and does *not* re-resolve
inside `[data-theme="dark"]`. Every alias must therefore be re-declared in the
dark block, which is why `--mf-state-*` appears twice in `tokens.css`. This was
found by axe in the browser lane (the dark badges showed light ink on dark
tints), not by reading the CSS.

### Why the values are what they are

Brand and link colors are forest green in light mode and sage green in dark
mode. Separate ink tokens keep text readable on filled accent and danger
buttons. Dark surfaces and borders carry a green tint, and the theme tests pin
that palette as well as the contrast floor. `--mf-color-border-strong` is
darkened in light mode to clear the 3:1 UI boundary floor (§8.2). The gate is
`bin/check_theme_contrast.py`, run by `theme/tests/test_contrast.py`.

### The Bootstrap layer

Bootstrap ships *unlayered*, and in CSS an unlayered rule is compared to a
layered one *before* specificity, so an unlayered `a { }` beats a layered
`a.mf-link { }`. Left unlayered, Bootstrap silences every element rule the design
system writes in `@layer base` for `body`, `a`, `h1`-`h6`, and `button`. So
`bootstrap.css` declares `@layer bootstrap, tokens, base, components, utilities;`
(Bootstrap lowest) and `@import`s the vendored file into that bottom layer. It
must be the first stylesheet on the page: layers are ordered by first
declaration. This was verified in a real browser; `theme/tests/test_assets.py`
pins the order so it cannot be silently inverted.

### The styleguide

`templates/theme/styleguide.html` renders every token group and every component
twice, once in a `[data-theme="light"]` panel and once in a
`[data-theme="dark"]` one. It adds only `sg-` layout chrome; every sample is the
real design-system class reading a real token, so the page can only look right
when the system actually resolves. That is what makes it the design system's own
fixture: the browser lane runs axe over the one page, and
`theme/tests/test_components.py` asserts every component is defined and rendered.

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
bad:   --color-accent: #236b45;          /* unprefixed token */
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
reference implementation is the Markdown preview island, which F4 moved out of
[`_markdown_editor.html`](../learning_logs/templates/learning_logs/_markdown_editor.html)
into [`editor.js`](static/theme/js/editor.js); the template now emits only the
markup the island binds to.

Every island is an ES module that exports `init(root)`, is imported and called
once by [`main.js`](static/theme/js/main.js), and `main.js` is loaded once from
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
        ├── styleguide.html       # the living design-system page (F3)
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
(frontend.md §5.14): F4 shrank `learning_logs/base.html` to an
`{% extends "theme/base.html" %}` that fills the inherited blocks (its
`head` block still links that app's `maarifa.css` and `pygments.css`), so every
existing page keeps rendering through a name it already uses while the new shell
is layered underneath. Pages migrate to extending `theme/base.html` directly one
at a time, after that.

## Layout

- `apps.py` — `ThemeConfig`, the app configuration; no `ready()` hook, because
  the app holds no models and connects no signals.
- `templates/theme/base.html` — the app shell: the skip link, the `.mf-nav`
  masthead, the messages region, `main`, the footer, and the island bootstrap.
  It is the page contract (`title`, `head`, `body`, `page_header`, `content`,
  `scripts` blocks) every screen composes.
- `static/theme/` — the served asset root; the app-directories finder only
  registers the app once this directory exists.
- `tests/` — the app's gate tests.

## Tests and evals

Gate tests live in `theme/tests/` and run on every commit. `test_app.py` proves
the app is wired; `test_assets.py` (F2) pins the asset pipeline, the vendored
lock, and the byte budgets; `test_components.py` covers the `icon.html` include,
asserts every F3 component is defined in `components.css` and rendered in the
styleguide, checks that the styleguide binds only tokens `tokens.css` declares,
and pins the F4 includes (`status_badge`, `card`, `empty_state`, `page_header`,
`confirm`, `messages`, `footer`, `nav`, `base` shell order); `test_contrast.py`
runs `bin/check_theme_contrast.py`, so a contrast regression fails the build. The
`browser` lane (`test_browser.py`) renders the fixture page, the styleguide, and
the F4 app shell in Chromium and runs axe over all three, plus the skip-link tab
order, toast dismissal, and confirm-dialog focus behavior; it skips, not fails,
where Chromium is absent. The design system has no eval lane of its own; its
quality gate is the contrast and accessibility suite.
