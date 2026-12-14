# ADR-01: Stay a server-rendered Django monolith.

- Date: 2026-12-15
- Status: Accepted

## Decision

Stay a server-rendered Django monolith. Apps: `core`, `learning_logs`, `accounts`, `theme`, plus `search`, `analytics`, `productivity`, `assessment`, `paths`, `community`. Only `services/llm` and `services/notifications` are separate deployables.

## Why

Works, is tested, matches the no-SPA posture, and keeps the project operable by one developer.

## Rejected

React SPA (needs a second backend), microservices explosion
