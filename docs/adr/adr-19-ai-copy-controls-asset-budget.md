# ADR-19: Reserve asset budget for accessible AI copy controls

- Date: 2026-12-18
- Status: Accepted

## Decision

Raise the authored JavaScript budget from 44 KiB to 45 KiB. G4.2 adds a small
delegated clipboard control so generated explanations can be copied after
either a normal page load or an HTMX swap. The authored total is 45,799 bytes
(44.73 KiB), leaving about 281 bytes below the new blocking CI ceiling.

## Why

Copying is an explicit G4.2 interaction and must work accessibly with content
that arrives after the initial render. Keeping the control in the existing
shared island avoids inline scripts and duplicate per-component listeners.
The one-KiB increase is bounded, measured, and remains enforced in CI.

## Rejected

- Drop the planned copy action or make it unavailable after HTMX updates.
- Raise the budget without an exact byte measurement or CI enforcement.
