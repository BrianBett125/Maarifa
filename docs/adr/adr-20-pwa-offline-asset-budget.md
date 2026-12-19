# ADR-20: Reserve asset budget for offline editing

- Date: 2026-12-19
- Status: Accepted

## Decision

Raise the authored JavaScript budget from 45 KiB to 58 KiB for G5.3. The
offline client adds user-partitioned IndexedDB snapshots, a durable operation
queue, idempotent sync, account cleanup, install prompting, and offline status
handling. The measured authored total is 58,241 bytes; the 58 KiB blocking
budget leaves about 1.1 KiB of headroom.

## Why

The offline queue and sync safeguards are necessary for preserving learner
edits on unreliable connections. Omitting the client would leave the planned
server idempotency and conflict-copy behavior unreachable. The adjusted ceiling
remains measured and enforced by `bin/check_theme_budgets.py`.

## Rejected

- Remove offline edit capture, account isolation, or conflict reporting to stay
  below 45 KiB.
- Exclude the offline client from the authored-asset budget.
