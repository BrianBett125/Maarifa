# ADR-14: REST API arrives in G5.1 (DRF + OpenAPI)

- Date: 2026-12-15
- Status: Accepted

## Decision

REST API arrives in G5.1 (DRF + OpenAPI) and reuses the same `has()` and ownership checks as the web UI. Before then there is no public API.

## Why

Avoids building two surfaces early.

## Rejected

An API-first rewrite
