# Backups and restore

G5.6 schedules a nightly backup at 02:30 using `privacy.backup`. The task
exports PostgreSQL with `pg_dump`, copies the configured private media objects,
records table row counts from the same exported database snapshot, and encrypts
the bundle with AES-256-GCM before it reaches backup storage. In S3 mode the
backup storage alias uses the `backups/` prefix, private URLs, and S3
server-side encryption. Local development stores archives under
`private_backups/`.

Set `BACKUP_ENCRYPTION_KEYS` to one or more comma-separated Fernet-format keys.
Generate one with:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

The first key encrypts new backups. During rotation, put the new key first and
retain prior keys after it until every archive encrypted with them expires.
Keep this value in the deployment secret manager, separate from
`SETTINGS_ENCRYPTION_KEY`. Losing all keys makes the corresponding archives
unrecoverable.

The scheduled job requires `pg_dump` compatible with the configured PostgreSQL
server, a configured storage backend, list/read access to private media, and
write access to the backup prefix. In production, a local filesystem backup is
rejected; configure the S3-compatible storage credentials described in the
README. Backup failures are recorded without database or media contents and are
reported by the Celery task monitor.

## Verify a restore

Run the full disposable database and media round-trip check locally with:

```bash
python bin/verify_backup_restore.py
```

It requires `CREATE DATABASE` and `DROP DATABASE` permission on the PostgreSQL
server selected by `DATABASE_URL`, plus compatible `pg_dump` and `pg_restore`
binaries on `PATH`. It uses uniquely named scratch databases and removes them
when it exits.

Create a new, empty PostgreSQL scratch database and an empty directory for the
restored media. Do not use the production database name: the command refuses
that target. Replace the placeholder values with the backup ID, scratch URL,
and an empty directory path:

```bash
python manage.py restore_backup BACKUP_ID \
  --target-database-name SCRATCH_DB \
  --media-directory /tmp/maarifa-restore-media
```

The target database must be created on the same PostgreSQL server addressed by
`DATABASE_URL` and be accessible with those credentials. The command checks
the archive checksum and authentication tag, rejects unsafe
paths and non-empty destinations, restores into the empty database, copies the
media snapshot, and compares table row counts with the captured snapshot. Keep
the scratch database and directory outside production storage; remove them
after the restore verification is complete.

## Retention and deletion

`backups.retain_days` controls archive retention (30 days by default). Account
deletion removes live rows and queues owned files for cleanup, while encrypted
archives retain deleted data until their retention period ends. The privacy
sweep runs every 15 minutes and retries failed media deletions. Monitor Celery
task failures and storage permissions; a configured backup schedule alone does
not prove a recoverable backup, so run the restore check regularly.
