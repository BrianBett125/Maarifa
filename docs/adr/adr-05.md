# ADR-05: Primary deploy target is a worker-capable host (Scalingo, which the repo already supports).

- Date: 2026-12-15
- Status: Accepted

## Decision

Primary deploy target is a worker-capable host (Scalingo, which the repo already supports). Vercel stays a demo/preview branch only. Uploads go directly to object storage via presigned URLs and are confirmed by a callback.

## Why

Celery worker/beat are required from G1 onward and cannot run on Vercel Functions; serverless body limits break uploads.

## Rejected

Running workers on Vercel, proxying big uploads through Django
