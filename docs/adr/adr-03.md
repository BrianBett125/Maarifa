# ADR-03: No Node build, no bundler, no Tailwind.

- Date: 2026-12-15
- Status: Accepted

## Decision

No Node build, no bundler, no Tailwind. Plain CSS tokens + `@layer`, vanilla ES-module islands, vendored third-party assets with pinned versions in `theme/assets.lock.json`.

## Why

Zero toolchain, deterministic, already working.

## Rejected

Vite/Webpack/esbuild, Tailwind, Sass
