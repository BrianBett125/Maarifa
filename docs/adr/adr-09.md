# ADR-09: AI goes through one gateway (`services/llm`)

- Date: 2026-12-15
- Status: Accepted

## Decision

AI goes through one gateway (`services/llm`) with a versioned contract, caching, quotas, prompt versioning and audit. The provider adapter is swappable. The hosting decision (OD-1) gates G4.1 only. A hosted API is used only with Brian's explicit approval.

## Why

One choke point for cost, safety, and audit; keeps the rest of the app provider-agnostic.

## Rejected

Calling models from views
