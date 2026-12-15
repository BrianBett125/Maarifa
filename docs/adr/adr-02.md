# ADR-02: Adopt HTMX

- Date: 2026-12-15
- Status: Accepted

## Decision

Adopt HTMX (vendored, pinned) with `django-htmx` for `request.htmx`. Fragments are server-rendered partials.

G0.2 pins HTMX 2.0.11 in `theme/assets.lock.json` and `django-htmx` 1.29.0 in
`requirements.txt`. The shared list pattern returns full pages or fragments
from the same GET route, varies caches on `HX-Request`, and keeps normal links
and forms as the no-JavaScript path. The authored asset budgets are raised to
90 KiB CSS and 40 KiB JavaScript; vendored assets remain separately pinned and
excluded from those authored-code totals.

## Why

God mode needs partial updates (search-as-you-type, review flow, tag editing, inline toggles) without a client framework. HTMX is HTML attributes, which suits a developer who is not a frontend specialist.

## Rejected

React/Vue, Alpine (a second mental model), Stimulus
