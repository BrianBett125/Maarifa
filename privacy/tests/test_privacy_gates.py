"""Failure-path tests for scheduled privacy and backup operations."""

import base64
import hashlib
import json
import zipfile
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from cryptography.fernet import Fernet
from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.core.files.base import ContentFile
from django.core.files.storage import InMemoryStorage
from django.test import override_settings
from django.utils import timezone

from privacy import backups, tasks
from privacy.models import AccountDeletionRequest, BackupArchive, PendingMediaDeletion

pytestmark = pytest.mark.django_db


def test_backup_keyring_rejects_missing_and_invalid_keys():
    with override_settings(BACKUP_ENCRYPTION_KEYS="", BACKUP_ENCRYPTION_KEY=""):
        with pytest.raises(RuntimeError, match="missing"):
            backups._encryption_keys()
    with override_settings(BACKUP_ENCRYPTION_KEYS="not-a-fernet-key"):
        with pytest.raises(RuntimeError, match="invalid"):
            backups._encryption_keys()


def test_backup_is_blocked_in_production_without_private_object_storage():
    key = Fernet.generate_key().decode()
    storage_config = {
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
        "backups": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    }
    with override_settings(
        BACKUP_ENCRYPTION_KEYS=key,
        DEBUG=False,
        STORAGES=storage_config,
    ), pytest.raises(RuntimeError, match="object_storage_required"):
        backups.create_backup()


def test_backup_retention_deletes_only_expired_archives(monkeypatch):
    storage = InMemoryStorage()
    monkeypatch.setitem(backups.storages._storages, "backups", storage)
    now = timezone.now()
    expired_key = storage.save("expired.mfb", ContentFile(b"old"))
    current_key = storage.save("current.mfb", ContentFile(b"new"))
    expired = BackupArchive.objects.create(storage_key=expired_key, status="ready")
    current = BackupArchive.objects.create(storage_key=current_key, status="ready")
    BackupArchive.objects.filter(pk=expired.pk).update(
        created_at=now - timedelta(days=31)
    )

    assert backups.purge_old_backups(now=now) == 1
    assert not BackupArchive.objects.filter(pk=expired.pk).exists()
    assert BackupArchive.objects.filter(pk=current.pk).exists()
    assert not storage.exists(expired_key)
    assert storage.exists(current_key)


def test_media_snapshot_skips_backup_prefix_and_walks_nested_files():
    storage = InMemoryStorage()
    storage.save("users/private.txt", ContentFile(b"private"))
    storage.save("users/nested/second.txt", ContentFile(b"second"))
    storage.save("backups/previous.mfb", ContentFile(b"do not nest backups"))

    assert set(backups._media_files(storage)) == {
        "users/private.txt", "users/nested/second.txt",
    }


def test_restore_rejects_bad_name_nonempty_media_and_wrong_checksum(monkeypatch, tmp_path):
    storage = InMemoryStorage()
    key = storage.save("archive.mfb", ContentFile(b"encrypted"))
    monkeypatch.setitem(backups.storages._storages, "backups", storage)
    archive = BackupArchive(storage_key=key, status="ready", sha256="0" * 64)

    with pytest.raises(ValueError, match="target_database_name_invalid"):
        backups.restore_backup(archive, database_name="bad-name", media_directory=str(tmp_path / "one"))

    nonempty = tmp_path / "nonempty"
    nonempty.mkdir()
    (nonempty / "keep.txt").write_text("keep")
    with pytest.raises(ValueError, match="directory_not_empty"):
        backups.restore_backup(archive, database_name="scratch", media_directory=str(nonempty))

    with pytest.raises(ValueError, match="checksum_mismatch"):
        backups.restore_backup(archive, database_name="scratch", media_directory=str(tmp_path / "empty"))


def test_restore_accepts_old_key_after_rotation_and_copies_media(monkeypatch, tmp_path):
    old_key, new_key = Fernet.generate_key(), Fernet.generate_key()
    plain = tmp_path / "snapshot.zip"
    encrypted = tmp_path / "snapshot.mfb"
    with zipfile.ZipFile(plain, "w") as bundle:
        bundle.writestr("database.dump", b"dump")
        bundle.writestr("manifest.json", json.dumps({
            "format": "maarifa-backup", "version": 1,
            "row_counts": {"public.example": 1},
        }))
        bundle.writestr("media/nested/private.txt", b"private media")
    backups.encrypt_file(
        str(plain), str(encrypted), key=base64.urlsafe_b64decode(old_key)
    )
    storage = InMemoryStorage()
    key = storage.save("archive.mfb", ContentFile(encrypted.read_bytes()))
    monkeypatch.setitem(backups.storages._storages, "backups", storage)
    archive = BackupArchive.objects.create(
        storage_key=key, status="ready",
        sha256=hashlib.sha256(encrypted.read_bytes()).hexdigest(),
    )
    media_dir = tmp_path / "restored-media"
    with override_settings(BACKUP_ENCRYPTION_KEYS=f"{new_key.decode()},{old_key.decode()}"), patch(
        "privacy.backups._restore_dump",
        return_value={"tables_checked": 1, "row_counts": {"public.example": 1}},
    ) as restore_dump:
        result = backups.restore_backup(
            archive, database_name="scratch", media_directory=str(media_dir)
        )
    assert result == {"tables_checked": 1, "row_counts": {"public.example": 1}}
    assert (media_dir / "nested/private.txt").read_bytes() == b"private media"
    assert restore_dump.call_args.kwargs["expected_counts"] == {"public.example": 1}


def test_restore_rejects_unauthenticated_and_unsafe_archives(monkeypatch, tmp_path):
    key = Fernet.generate_key()
    storage = InMemoryStorage()
    monkeypatch.setitem(backups.storages._storages, "backups", storage)
    damaged_key = storage.save("damaged.mfb", ContentFile(b"not an authenticated archive"))
    damaged = BackupArchive.objects.create(
        storage_key=damaged_key, status="ready",
        sha256=hashlib.sha256(b"not an authenticated archive").hexdigest(),
    )
    with override_settings(BACKUP_ENCRYPTION_KEYS=key.decode()), pytest.raises(
        ValueError, match="authentication_failed"
    ):
        backups.restore_backup(
            damaged, database_name="scratch", media_directory=str(tmp_path / "damaged")
        )

    archive_file = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(archive_file, "w") as bundle:
        bundle.writestr("../escape.txt", "escape")
    encrypted_file = tmp_path / "unsafe.mfb"
    backups.encrypt_file(
        str(archive_file), str(encrypted_file),
        key=base64.urlsafe_b64decode(key),
    )
    unsafe_key = storage.save("unsafe.mfb", ContentFile(encrypted_file.read_bytes()))
    unsafe = BackupArchive.objects.create(
        storage_key=unsafe_key, status="ready",
        sha256=hashlib.sha256(encrypted_file.read_bytes()).hexdigest(),
    )
    with override_settings(BACKUP_ENCRYPTION_KEYS=key.decode()), pytest.raises(
        ValueError, match="unsafe_backup_path"
    ):
        backups.restore_backup(
            unsafe, database_name="scratch", media_directory=str(tmp_path / "unsafe")
        )


def test_restore_dump_checks_target_emptiness_and_exact_table_counts(monkeypatch, tmp_path):
    from unittest.mock import MagicMock

    config = {
        "NAME": "source_db", "USER": "reader", "PASSWORD": "secret",
        "HOST": "127.0.0.1", "PORT": 5432, "OPTIONS": {"sslmode": "require"},
    }
    empty_check, restored_counts = MagicMock(), MagicMock()
    empty_check.__enter__.return_value = empty_check
    restored_counts.__enter__.return_value = restored_counts
    empty_check.execute.return_value.fetchone.return_value = (0,)
    restored_counts.execute.return_value.fetchone.return_value = (3,)
    dump = tmp_path / "database.dump"
    dump.write_bytes(b"custom format")
    with patch.object(backups.connection, "settings_dict", config), patch(
        "privacy.backups.psycopg.connect", side_effect=[empty_check, restored_counts]
    ) as connect, patch("privacy.backups.subprocess.run") as run:
        result = backups._restore_dump(
            str(dump), target_name="scratch_db", expected_counts={"public.examples": 3}
        )
    assert result == {
        "database": "scratch_db", "tables_checked": 1,
        "row_counts": {"public.examples": 3},
    }
    assert connect.call_count == 2
    assert run.call_args.args[0][0] == "pg_restore"
    assert run.call_args.kwargs["env"]["PGPASSWORD"] == "secret"


def test_restore_dump_rejects_existing_database_tables_and_count_mismatch(tmp_path):
    from unittest.mock import MagicMock

    config = {
        "NAME": "source_db", "USER": "reader", "PASSWORD": "", "HOST": "",
        "PORT": "", "OPTIONS": {},
    }
    existing = MagicMock()
    existing.__enter__.return_value = existing
    existing.execute.return_value.fetchone.return_value = (1,)
    dump = tmp_path / "database.dump"
    dump.write_bytes(b"custom format")
    with patch.object(backups.connection, "settings_dict", config), patch(
        "privacy.backups.psycopg.connect", return_value=existing
    ), pytest.raises(ValueError, match="target_database_not_empty"):
        backups._restore_dump(str(dump), target_name="scratch", expected_counts={})

    empty, mismatched = MagicMock(), MagicMock()
    empty.__enter__.return_value = empty
    mismatched.__enter__.return_value = mismatched
    empty.execute.return_value.fetchone.return_value = (0,)
    mismatched.execute.return_value.fetchone.return_value = (2,)
    with patch.object(backups.connection, "settings_dict", config), patch(
        "privacy.backups.psycopg.connect", side_effect=[empty, mismatched]
    ), patch("privacy.backups.subprocess.run"), pytest.raises(
        ValueError, match="restore_row_count_mismatch"
    ):
        backups._restore_dump(
            str(dump), target_name="scratch", expected_counts={"public.examples": 1}
        )


def test_backup_management_command_reports_success_and_sanitized_failure():
    archive = SimpleNamespace(pk=7, size_bytes=88, created_at=timezone.now())
    with patch("privacy.management.commands.create_backup.create_backup", return_value=archive):
        call_command("create_backup")
    with patch(
        "privacy.management.commands.create_backup.create_backup",
        side_effect=RuntimeError("sensitive storage detail"),
    ), pytest.raises(CommandError, match="RuntimeError") as error:
        call_command("create_backup")
    assert "sensitive storage detail" not in str(error.value)


def test_restore_command_handles_missing_and_unusable_archives(tmp_path):
    with pytest.raises(CommandError, match="ready backup"):
        call_command(
            "restore_backup", 999999,
            target_database_name="scratch",
            media_directory=str(tmp_path / "missing"),
        )
    archive = BackupArchive.objects.create(storage_key="invalid", status="ready")
    with patch(
        "privacy.management.commands.restore_backup.restore_backup",
        side_effect=ValueError("target_database_name_invalid"),
    ), pytest.raises(CommandError, match="target_database_name_invalid"):
        call_command(
            "restore_backup", archive.pk,
            target_database_name="scratch",
            media_directory=str(tmp_path / "invalid"),
        )


def test_backup_task_records_failed_status_without_private_error_text():
    with patch("privacy.tasks.create_backup", side_effect=RuntimeError("private path /secret")), pytest.raises(RuntimeError):
        tasks.create_backup_task()
    failed = BackupArchive.objects.get(status=BackupArchive.Status.FAILED)
    assert failed.error_code == "runtimeerror"
    assert "/secret" not in failed.error_code


def test_backup_task_purges_retention_after_success():
    archive = SimpleNamespace(pk=12)
    with patch("privacy.tasks.create_backup", return_value=archive), patch(
        "privacy.tasks.purge_old_backups", return_value=3
    ):
        assert tasks.create_backup_task() == {"backup_id": 12, "removed_backups": 3}


def test_privacy_sweep_retries_failed_media_deletions_and_continues_after_purge_error(monkeypatch):
    user = User.objects.create_user("retry-purge")
    AccountDeletionRequest.objects.create(
        user=user,
        scheduled_for=timezone.now() - timedelta(seconds=1),
    )
    pending = PendingMediaDeletion.objects.create(storage_key="private/locked.txt")
    with patch("privacy.tasks.purge_account", side_effect=RuntimeError("retry later")), patch(
        "privacy.tasks.default_storage.delete", side_effect=OSError("storage unavailable")
    ):
        result = tasks.sweep_privacy()
    pending.refresh_from_db()
    assert result == {"accounts_purged": 0, "files_removed": 0}
    assert pending.attempts == 1


def test_privacy_sweep_removes_ready_media_and_due_accounts(monkeypatch):
    user = User.objects.create_user("purge-worker")
    AccountDeletionRequest.objects.create(
        user=user,
        scheduled_for=timezone.now() - timedelta(seconds=1),
    )
    item = PendingMediaDeletion.objects.create(storage_key="private/ready.txt")
    with patch("privacy.tasks.purge_account", return_value=True), patch(
        "privacy.tasks.default_storage.delete"
    ) as delete:
        result = tasks.sweep_privacy()
    assert result == {"accounts_purged": 1, "files_removed": 1}
    delete.assert_called_once_with(item.storage_key)
    assert not PendingMediaDeletion.objects.filter(pk=item.pk).exists()
