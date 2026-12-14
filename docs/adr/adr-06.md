# ADR-06: Soft delete

- Date: 2026-12-15
- Status: Accepted

## Decision

Soft delete (`deleted_at`) for topics and entries, with a trash view, undo, and a purge task. Hard delete only via purge or explicit "delete forever".

## Why

Prevents data loss, and makes deletion safe for links, collections, lessons and cards that reference content (EC-03).

## Rejected

Hard delete with cascades
