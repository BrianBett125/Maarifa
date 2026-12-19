"""Encrypted PostgreSQL and private-media snapshots."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
import tempfile
import uuid
import zipfile
from datetime import timedelta
from pathlib import PurePosixPath

import psycopg
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from django.conf import settings
from django.core.files import File
from django.core.files.storage import storages
from django.db import connection
from django.utils import timezone

from .models import BackupArchive

MAGIC = b"MFRBACK1"
NONCE_BYTES = 12
TAG_BYTES = 16
CHUNK_SIZE = 1024 * 1024


def _encryption_keys() -> list[bytes]:
    configured = getattr(settings, "BACKUP_ENCRYPTION_KEYS", "")
    raw_keys = [item.strip() for item in configured.split(",") if item.strip()]
    if not raw_keys and getattr(settings, "BACKUP_ENCRYPTION_KEY", None):
        raw_keys = [settings.BACKUP_ENCRYPTION_KEY]
    if not raw_keys:
        raise RuntimeError("backup_encryption_key_missing")
    keys = []
    for raw in raw_keys:
        try:
            key = base64.urlsafe_b64decode(raw.encode("ascii"))
        except (ValueError, UnicodeEncodeError) as exc:
            raise RuntimeError("backup_encryption_key_invalid") from exc
        if len(key) != 32:
            raise RuntimeError("backup_encryption_key_invalid")
        keys.append(key)
    return keys


def encrypt_file(source_path: str, destination_path: str, *, key: bytes) -> None:
    nonce = os.urandom(NONCE_BYTES)
    encryptor = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
    with open(source_path, "rb") as source, open(destination_path, "wb") as target:
        target.write(MAGIC + nonce)
        while chunk := source.read(CHUNK_SIZE):
            target.write(encryptor.update(chunk))
        target.write(encryptor.finalize())
        target.write(encryptor.tag)


def decrypt_file(source_path: str, destination_path: str, *, key: bytes) -> None:
    with open(source_path, "rb") as source:
        header = source.read(len(MAGIC) + NONCE_BYTES)
        if len(header) != len(MAGIC) + NONCE_BYTES or not header.startswith(MAGIC):
            raise ValueError("invalid_backup_format")
        nonce = header[len(MAGIC):]
        source.seek(0, os.SEEK_END)
        file_size = source.tell()
        payload_start = len(header)
        payload_end = file_size - TAG_BYTES
        if payload_end < payload_start:
            raise ValueError("invalid_backup_format")
        source.seek(payload_end)
        tag = source.read(TAG_BYTES)
        source.seek(payload_start)
        decryptor = Cipher(algorithms.AES(key), modes.GCM(nonce, tag)).decryptor()
        with open(destination_path, "wb") as target:
            remaining = payload_end - payload_start
            while remaining:
                chunk = source.read(min(CHUNK_SIZE, remaining))
                if not chunk:
                    raise ValueError("truncated_backup")
                remaining -= len(chunk)
                target.write(decryptor.update(chunk))
            target.write(decryptor.finalize())


def _media_files(storage):
    pending = [""]
    while pending:
        directory = pending.pop()
        directories, files = storage.listdir(directory)
        for name in directories:
            path = str(PurePosixPath(directory, name))
            if path == "backups" or path.startswith("backups/"):
                continue
            pending.append(path)
        for name in files:
            path = str(PurePosixPath(directory, name))
            if path == "backups" or path.startswith("backups/"):
                continue
            yield path


def _snapshot_connection_kwargs() -> dict:
    config = connection.settings_dict
    kwargs = {
        "dbname": config["NAME"],
        "user": config.get("USER") or "",
        "password": config.get("PASSWORD") or "",
        "host": config.get("HOST") or "",
        "port": int(config["PORT"]) if config.get("PORT") else 5432,
    }
    sslmode = config.get("OPTIONS", {}).get("sslmode")
    if sslmode:
        kwargs["sslmode"] = sslmode
    return kwargs


def _snapshot_table_counts(cursor) -> dict[str, int]:
    tables = cursor.execute(
        "SELECT schemaname, tablename FROM pg_catalog.pg_tables "
        "WHERE schemaname NOT IN ('pg_catalog', 'information_schema') "
        "ORDER BY schemaname, tablename"
    ).fetchall()
    counts = {}
    for schema, table in tables:
        quoted = '"' + schema.replace('"', '""') + '"."' + table.replace('"', '""') + '"'
        counts[f"{schema}.{table}"] = cursor.execute(
            f"SELECT COUNT(*) FROM {quoted}"
        ).fetchone()[0]
    return counts


def _pg_env() -> dict[str, str]:
    config = connection.settings_dict
    env = os.environ.copy()
    if config.get("PASSWORD"):
        env["PGPASSWORD"] = config["PASSWORD"]
    sslmode = config.get("OPTIONS", {}).get("sslmode")
    if sslmode:
        env["PGSSLMODE"] = sslmode
    return env


def _pg_args(program: str, *, database: str | None = None) -> list[str]:
    config = connection.settings_dict
    args = [program]
    if config.get("HOST"):
        args.extend(["--host", config["HOST"]])
    if config.get("PORT"):
        args.extend(["--port", str(config["PORT"])])
    if config.get("USER"):
        args.extend(["--username", config["USER"]])
    args.extend(["--dbname", database or config["NAME"]])
    return args


def create_backup(*, now=None) -> BackupArchive:
    """Create an encrypted archive; plaintext exists only in temporary files."""
    now = now or timezone.now()
    key = _encryption_keys()[0]
    storage = storages["backups"]
    if (
        not settings.DEBUG
        and settings.STORAGES["backups"]["BACKEND"]
        != "storages.backends.s3.S3Storage"
    ):
        raise RuntimeError("backup_object_storage_required")
    archive_name = f"maarifa-{now:%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:12]}.mfb"
    with tempfile.TemporaryDirectory(prefix="maarifa-backup-") as workdir:
        dump_path = os.path.join(workdir, "database.dump")
        zip_path = os.path.join(workdir, "snapshot.zip")
        encrypted_path = os.path.join(workdir, "snapshot.mfb")
        with psycopg.connect(**_snapshot_connection_kwargs()) as snapshot_connection:
            snapshot_connection.execute(
                "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
            )
            snapshot_id = snapshot_connection.execute(
                "SELECT pg_export_snapshot()"
            ).fetchone()[0]
            row_counts = _snapshot_table_counts(snapshot_connection)
            with open(dump_path, "wb") as dump:
                subprocess.run(
                    _pg_args("pg_dump") + [
                        "--format=custom", "--no-owner", "--no-acl",
                        f"--snapshot={snapshot_id}",
                    ],
                    stdout=dump,
                    stderr=subprocess.PIPE,
                    env=_pg_env(),
                    check=True,
                    timeout=60 * 60,
                )
        media = storages["default"]
        manifest = {
            "format": "maarifa-backup",
            "version": 1,
            "created_at": now.isoformat(),
            "row_counts": row_counts,
        }
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            bundle.write(dump_path, "database.dump")
            bundle.writestr("manifest.json", json.dumps(manifest, sort_keys=True))
            for path in _media_files(media):
                with media.open(path, "rb") as source, bundle.open(f"media/{path}", "w") as target:
                    while chunk := source.read(CHUNK_SIZE):
                        target.write(chunk)
        encrypt_file(zip_path, encrypted_path, key=key)
        digest = hashlib.sha256()
        size = 0
        with open(encrypted_path, "rb") as artifact:
            for chunk in iter(lambda: artifact.read(CHUNK_SIZE), b""):
                digest.update(chunk)
                size += len(chunk)
        with open(encrypted_path, "rb") as artifact:
            saved_name = storage.save(archive_name, File(artifact, name=archive_name))
    return BackupArchive.objects.create(
        storage_key=saved_name,
        status=BackupArchive.Status.READY,
        size_bytes=size,
        sha256=digest.hexdigest(),
        row_counts=row_counts,
        created_at=now,
    )


def purge_old_backups(*, now=None) -> int:
    now = now or timezone.now()
    from core.config import settings as app_settings

    retain_days = max(1, int(app_settings.get("backups.retain_days", default=30)))
    cutoff = now - timedelta(days=retain_days)
    storage = storages["backups"]
    expired = BackupArchive.objects.filter(created_at__lt=cutoff)
    count = 0
    for archive in expired.iterator():
        storage.delete(archive.storage_key)
        archive.delete()
        count += 1
    return count


def restore_backup(archive: BackupArchive, *, database_name: str, media_directory: str) -> dict:
    """Restore into an empty, separately named database and a new media folder."""
    target_name = database_name.strip()
    if not target_name or len(target_name) > 63 or not target_name.replace("_", "").isalnum():
        raise ValueError("target_database_name_invalid")
    current = connection.settings_dict
    if target_name == current["NAME"]:
        raise ValueError("restore_target_is_source_database")

    target = os.path.abspath(media_directory)
    os.makedirs(target, exist_ok=True)
    if os.listdir(target):
        raise ValueError("restore_media_directory_not_empty")

    storage = storages["backups"]
    with tempfile.TemporaryDirectory(prefix="maarifa-restore-") as workdir:
        encrypted_path = os.path.join(workdir, "snapshot.mfb")
        zip_path = os.path.join(workdir, "snapshot.zip")
        dump_path = os.path.join(workdir, "database.dump")
        with storage.open(archive.storage_key, "rb") as source, open(encrypted_path, "wb") as dest:
            digest = hashlib.sha256()
            for chunk in iter(lambda: source.read(CHUNK_SIZE), b""):
                digest.update(chunk)
                dest.write(chunk)
        if archive.sha256 and digest.hexdigest() != archive.sha256:
            raise ValueError("backup_checksum_mismatch")
        decrypt_error = None
        for key in _encryption_keys():
            try:
                decrypt_file(encrypted_path, zip_path, key=key)
                decrypt_error = None
                break
            except (ValueError, InvalidTag) as exc:
                decrypt_error = exc
        if decrypt_error is not None:
            raise ValueError("backup_authentication_failed") from decrypt_error
        with zipfile.ZipFile(zip_path) as bundle:
            names = bundle.namelist()
            for name in names:
                parts = PurePosixPath(name).parts
                if PurePosixPath(name).is_absolute() or ".." in parts or "\\" in name:
                    raise ValueError("unsafe_backup_path")
            manifest = json.loads(bundle.read("manifest.json"))
            if manifest.get("format") != "maarifa-backup" or manifest.get("version") != 1:
                raise ValueError("unsupported_backup_format")
            with bundle.open("database.dump") as source, open(dump_path, "wb") as dest:
                while chunk := source.read(CHUNK_SIZE):
                    dest.write(chunk)
            for name in names:
                if not name.startswith("media/") or name.endswith("/"):
                    continue
                relative = PurePosixPath(name).relative_to("media")
                destination = os.path.abspath(os.path.join(target, *relative.parts))
                if os.path.commonpath([target, destination]) != target:
                    raise ValueError("unsafe_backup_path")
                os.makedirs(os.path.dirname(destination), exist_ok=True)
                with bundle.open(name) as source, open(destination, "wb") as dest:
                    while chunk := source.read(CHUNK_SIZE):
                        dest.write(chunk)

        return _restore_dump(
            dump_path,
            target_name=target_name,
            expected_counts=manifest["row_counts"],
        )


def _restore_dump(dump_path: str, *, target_name: str, expected_counts: dict) -> dict:
    current = connection.settings_dict
    conninfo = {
        "dbname": target_name,
        "user": current.get("USER") or "",
        "password": current.get("PASSWORD") or "",
        "host": current.get("HOST") or "",
        "port": int(current["PORT"]) if current.get("PORT") else 5432,
    }
    sslmode = current.get("OPTIONS", {}).get("sslmode")
    if sslmode:
        conninfo["sslmode"] = sslmode
    target_connection_options = dict(conninfo)
    if not target_connection_options["password"]:
        target_connection_options.pop("password")
    with psycopg.connect(**target_connection_options) as target_connection:
        existing = target_connection.execute(
            "SELECT COUNT(*) FROM pg_catalog.pg_tables "
            "WHERE schemaname NOT IN ('pg_catalog', 'information_schema')"
        ).fetchone()[0]
        if existing:
            raise ValueError("restore_target_database_not_empty")

    restore_env = _pg_env()
    if conninfo["password"]:
        restore_env["PGPASSWORD"] = conninfo["password"]
    restore_args = ["pg_restore", "--exit-on-error", "--no-owner", "--no-acl"]
    if conninfo["host"]:
        restore_args.extend(["--host", conninfo["host"]])
    restore_args.extend(["--port", str(conninfo["port"])])
    if conninfo["user"]:
        restore_args.extend(["--username", conninfo["user"]])
    restore_args.extend(["--dbname", target_name, dump_path])
    subprocess.run(restore_args, check=True, env=restore_env, timeout=60 * 60)

    actual = {}
    with psycopg.connect(**target_connection_options) as target_connection:
        for table, expected_count in expected_counts.items():
            schema, name = table.split(".", 1)
            quoted = '"' + schema.replace('"', '""') + '"."' + name.replace('"', '""') + '"'
            count = target_connection.execute(f"SELECT COUNT(*) FROM {quoted}").fetchone()[0]
            actual[table] = count
            if count != expected_count:
                raise ValueError(f"restore_row_count_mismatch:{table}")
    return {
        "database": target_name,
        "tables_checked": len(expected_counts),
        "row_counts": actual,
    }
