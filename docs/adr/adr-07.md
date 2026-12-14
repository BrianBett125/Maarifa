# ADR-07: Optimistic locking

- Date: 2026-12-15
- Status: Accepted

## Decision

Optimistic locking (`Entry.version` integer) plus client-side draft autosave.

## Why

Two tabs or devices must not silently overwrite each other; sessions expire mid-write (EC-05, EC-06).

## Rejected

Last-write-wins, real-time collaborative editing (a non-goal)
