# ADR-13: Contracts at every boundary.

- Date: 2026-12-15
- Status: Accepted

## Decision

Contracts at every boundary. JSON Schema under `contracts/<service>/v1/` for service boundaries; a human contract block per slice for the web layer (section 5.2).

## Why

The agent builds the frontend against a spec, not by reading backend code.

## Rejected

Implicit coupling
