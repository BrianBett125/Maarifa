# ADR-10: Server-rendered charts and visuals

- Date: 2026-12-15
- Status: Accepted

## Decision

Server-rendered charts and visuals (inline SVG templates for heatmap, ring, sparkline, bar). A small maintained JS chart library only if a required chart cannot be drawn in SVG (OD-4).

## Why

Zero dependency, accessible (titles/descs, table fallback), and fast.

## Rejected

Heavy chart frameworks
