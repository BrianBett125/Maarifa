# ADR-12: Config-first (P0) with a guardrail.

- Date: 2026-12-15
- Status: Accepted

## Decision

Config-first (P0) with a guardrail. A value becomes data if an operator might change it without a deploy, or it varies by scope, or it defines a workflow. Structural things (FK `on_delete`, schema, HTTP methods) stay code. Infrastructure values stay env vars.

## Why

The difference between a configurable platform and an unmaintainable one.

## Rejected

A general rules engine; hardcoding
