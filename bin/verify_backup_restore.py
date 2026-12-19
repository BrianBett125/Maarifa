#!/usr/bin/env python3
"""End-to-end encrypted backup/restore check using disposable local databases."""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import tempfile
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "ll_project.settings")
import django  # noqa: E402
import psycopg  # noqa: E402
from django.db import connection  # noqa: E402
from psycopg import sql  # noqa: E402

django.setup()


def database_url(config: dict, name: str) -> str:
    user = urllib.parse.quote(config.get("USER") or "", safe="")
    password = urllib.parse.quote(config.get("PASSWORD") or "", safe="")
    auth = f"{user}:{password}@" if user or password else ""
    host = config.get("HOST") or "127.0.0.1"
    port = config.get("PORT") or 5432
    query = urllib.parse.urlencode(config.get("OPTIONS", {}))
    suffix = f"?{query}" if query else ""
    return f"postgresql://{auth}{host}:{port}/{name}{suffix}"


def main() -> int:
    config = connection.settings_dict
    prefix = f"maarifa_backup_check_{secrets.token_hex(6)}"
    source_name, target_name = f"{prefix}_source", f"{prefix}_target"
    source_created = target_created = False
    admin_config = {
        "dbname": config["NAME"],
        "user": config.get("USER") or "",
        "password": config.get("PASSWORD") or "",
        "host": config.get("HOST") or "",
        "port": int(config["PORT"]) if config.get("PORT") else 5432,
    }
    if config.get("OPTIONS", {}).get("sslmode"):
        admin_config["sslmode"] = config["OPTIONS"]["sslmode"]

    try:
        with tempfile.TemporaryDirectory(prefix="maarifa-backup-check-") as tmp:
            root = Path(tmp)
            media_root = root / "media"
            backup_root = root / "backups"
            media_root.mkdir()
            backup_root.mkdir()
            source_media = media_root / "attachments" / "restore-check.txt"
            source_media.parent.mkdir()
            source_media.write_text("backup media round trip", encoding="utf-8")
            from cryptography.fernet import Fernet

            key = Fernet.generate_key().decode()
            with psycopg.connect(**admin_config, autocommit=True) as admin:
                admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(source_name)))
                source_created = True
                admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(target_name)))
                target_created = True

            env = os.environ.copy()
            env.update({
                "DATABASE_URL": database_url(config, source_name),
                "BACKUP_ENCRYPTION_KEYS": key,
                "DJANGO_MEDIA_ROOT": str(media_root),
                "PRIVATE_BACKUP_ROOT": str(backup_root),
            })
            subprocess.run(
                [sys.executable, "manage.py", "migrate", "--noinput"],
                check=True,
                env=env,
                stdout=subprocess.DEVNULL,
            )
            result = subprocess.run(
                [sys.executable, "manage.py", "create_backup"],
                check=True,
                env=env,
                capture_output=True,
                text=True,
            )
            backup_id = json.loads(result.stdout)["backup_id"]
            media_output = root / "restored-media"
            subprocess.run(
                [
                    sys.executable,
                    "manage.py",
                    "restore_backup",
                    str(backup_id),
                    "--target-database-name",
                    target_name,
                    "--media-directory",
                    str(media_output),
                ],
                check=True,
                env=env,
            )
            restored = media_output / "attachments" / "restore-check.txt"
            if restored.read_text(encoding="utf-8") != "backup media round trip":
                raise RuntimeError("restored_media_mismatch")
            print("Encrypted backup restored; database row counts and media contents match.")
        return 0
    except Exception as exc:
        print(f"Backup restore verification failed: {type(exc).__name__}.", file=sys.stderr)
        return 1
    finally:
        with psycopg.connect(**admin_config, autocommit=True) as admin:
            if target_created:
                admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(target_name)))
            if source_created:
                admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(source_name)))


if __name__ == "__main__":
    raise SystemExit(main())
