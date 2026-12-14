# ADR-04: Search = PostgreSQL full-text (`tsvector`, GIN) with the `simple` config plus `pg_trgm`

- Date: 2026-12-15
- Status: Accepted

## Decision

Search = PostgreSQL full-text (`tsvector`, GIN) with the `simple` config plus `pg_trgm` for fuzzy and prefix matching.

## Why

Postgres has no Swahili stemmer; `simple` + trigram handles English and Swahili acceptably with no new service. Revisit only on measured latency.

## Rejected

Meilisearch/OpenSearch
