# ADR-02: Adopt HTMX

- Date: 2026-12-15
- Status: Accepted

## Decision

Adopt HTMX (vendored, pinned) with `django-htmx` for `request.htmx`. Fragments are server-rendered partials.

## Why

God mode needs partial updates (search-as-you-type, review flow, tag editing, inline toggles) without a client framework. HTMX is HTML attributes, which suits a developer who is not a frontend specialist.

## Rejected

React/Vue, Alpine (a second mental model), Stimulus
