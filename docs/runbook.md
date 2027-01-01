# Maarifa Operations Runbook

## Topology

Primary production runs on **Scalingo** (`OD-2`, `Procfile`):
- `web`: `gunicorn ll_project.wsgi --log-file -` (stateless; safe to scale horizontally to 2+ instances)
- `worker`: `celery -A ll_project worker --loglevel=INFO`
- `beat`: `celery -A ll_project beat --loglevel=INFO` (single instance only)
- `postdeploy`: `bash bin/post_deploy.sh` (runs migrations; never run `makemigrations` on a server)
- Managed PostgreSQL 17 with `pgvector` and Redis 7
- Private S3-compatible object storage for media and exports (`OD-3`)

**Vercel** (`https://maarifa-virid.vercel.app/`) is demo-only. Serverless functions do not run Celery `worker` or `beat`, so `/health/ready/` reports `worker: false` (`503`) there.

## Restarts

Scalingo:
```bash
scalingo --app <app> restart web worker beat
```

Local:
```bash
docker compose up -d
.venv/bin/python manage.py runserver
.venv/bin/celery -A ll_project worker --loglevel=INFO
.venv/bin/celery -A ll_project beat --loglevel=INFO
```

## Health, metrics, and alerts

- `GET /health/ready/` returns `200` when `web`, `database`, `redis`, and `worker` are healthy, otherwise `503`.
- `GET /metrics/` requires `Authorization: Bearer $METRICS_TOKEN` and exposes:
  - `http_requests_total`
  - `http_request_duration_seconds_sum`
  - `celery_task_outcomes_total{status=...}`
  - `celery_queue_depth`
- Recommended alert thresholds:
  - 5xx error rate > 1% for 5 minutes
  - p95 latency > 500 ms (web) or > 150 ms (search palette) for 5 minutes
  - `/health/ready/` != `200` for 2 consecutive checks
  - `celery_queue_depth` > 100 for 10 minutes
  - Failed Celery task count increasing > 5 in 15 minutes
  - Disk or object-storage usage > 80%

## Rotating `SETTINGS_ENCRYPTION_KEY` (EC-47, MultiFernet)

`core.crypto` supports `SETTINGS_ENCRYPTION_KEYS` (comma-separated, newest key first) and falls back to `SETTINGS_ENCRYPTION_KEY`.

1. Generate a new key:
   ```bash
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```
2. Set `SETTINGS_ENCRYPTION_KEYS="<NEW_KEY>,<OLD_KEY>"` on web, worker, and beat and restart. New writes use `<NEW_KEY>`; reads accept either key.
3. Re-encrypt every secret `Setting` row under `<NEW_KEY>`:
   ```bash
   python manage.py shell -c "
   from core.crypto import rotate
   from core.models import Setting
   for s in Setting.objects.filter(is_secret=True):
       if isinstance(s.value, str):
           s.value = rotate(s.value)
           s.save(update_fields=['value'])
   "
   ```
4. Verify all secret settings decrypt cleanly with `SETTINGS_ENCRYPTION_KEYS="<NEW_KEY>"`.
5. Remove `<OLD_KEY>` from `SETTINGS_ENCRYPTION_KEYS` and set `SETTINGS_ENCRYPTION_KEY="<NEW_KEY>"`. Restart web, worker, and beat.

## Backup and restore

See [docs/backups.md](backups.md). Verify restores regularly with:
```bash
python bin/verify_backup_restore.py
```

## Incident response

1. Check `/health/ready/` and staff `/analytics/system-status/` (latest `TaskExecution` outcomes).
2. Inspect structured JSON logs filtered by `x-request-id` response header.
3. If a bad deploy caused the issue, roll back on Scalingo and re-check `/health/ready/`.
4. If a secret leaked, rotate `DJANGO_SECRET_KEY`, `METRICS_TOKEN`, and/or `SETTINGS_ENCRYPTION_KEYS` immediately and revoke affected API tokens.
5. Record the root cause and add a regression test and eval before closing the incident.
