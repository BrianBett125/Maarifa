# ADR-16: Reserve asset budget for activity tracking

- Date: 2026-12-17
- Status: Accepted

## Decision

Raise the authored JavaScript budget from 40 KiB to 44 KiB. G2.1 adds a small
tracking island that needs visibility selection, idle detection, CSRF-safe
beacon delivery, and duration handling. The current authored total is about
42.2 KiB; the 44 KiB ceiling leaves about 1.8 KiB for later work while keeping
the CI budget gate blocking.

## Why

Compressing or removing the timing and privacy safeguards to stay under 40 KiB
would weaken G2.1. Removing unrelated existing application behavior would also
create unnecessary risk. The 44 KiB ceiling is a bounded adjustment for the
required feature, and CI will continue to reject further growth past it.

## Rejected

- Remove visibility and idle safeguards or retry-safe event delivery.
- Exempt authored tracking code from the asset budget.
