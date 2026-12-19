import base64
from datetime import timedelta
from uuid import uuid4
import pytest
from cryptography.fernet import Fernet
from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.storage import InMemoryStorage
from django.test import Client, override_settings
from django.urls import reverse
from django.utils import timezone

from analytics.models import DailyAggregate, LearningEvent, StudySession
from core import audit
from core.models import AuditRecord, Setting
from core.values import ScopeType, ValueType
from learning_logs.models import Attachment, Entry, Topic
from portability.models import ExportJob, ImportJob

from privacy.backups import decrypt_file, encrypt_file
from privacy.models import AccountDeletionRequest, PendingMediaDeletion
from privacy.services import (
    inventory_for,
    purge_account,
    reauthentication_error,
    schedule_account_deletion,
)

pytestmark = pytest.mark.django_db


def test_deletion_requires_reauthentication_and_exact_confirmation(client):
    user = User.objects.create_user("privacy-user", password="Current-pass-123")
    client.force_login(user)
    url = reverse("privacy:delete_account_request")

    wrong = client.post(url, {
        "confirmation": "DELETE MY ACCOUNT", "password": "wrong",
    })
    assert wrong.status_code == 302
    assert not AccountDeletionRequest.objects.filter(user=user).exists()

    wrong_phrase = client.post(url, {
        "confirmation": "delete my account", "password": "Current-pass-123",
    })
    assert wrong_phrase.status_code == 302
    assert not AccountDeletionRequest.objects.filter(user=user).exists()

    accepted = client.post(url, {
        "confirmation": "DELETE MY ACCOUNT", "password": "Current-pass-123",
    })
    assert accepted.status_code == 302
    deletion = AccountDeletionRequest.objects.get(user=user)
    assert deletion.scheduled_for - deletion.requested_at == timedelta(days=14)


def test_login_cancels_a_pending_deletion_before_its_deadline(client):
    user = User.objects.create_user("cancel-login", password="Current-pass-123")
    schedule_account_deletion(user)
    client.force_login(user)
    assert not AccountDeletionRequest.objects.filter(user=user).exists()


def test_a_due_deletion_cannot_be_cancelled_after_the_deadline():
    user = User.objects.create_user("due-delete", password="Current-pass-123")
    schedule_account_deletion(user, now=timezone.now() - timedelta(days=15))
    client = Client()
    client.force_login(user)
    assert AccountDeletionRequest.objects.filter(user=user).exists()


def test_totp_is_required_again_for_accounts_with_an_authenticator():
    from allauth.mfa.models import Authenticator
    from allauth.mfa.totp.internal.auth import (
        TOTP,
        format_hotp_value,
        hotp_value,
        yield_hotp_counters_from_time,
    )

    user = User.objects.create_user("privacy-totp", password="Current-pass-123")
    secret = "JBSWY3DPEHPK3PXP"
    TOTP.activate(user, secret)
    assert reauthentication_error(user, password="Current-pass-123")
    code = format_hotp_value(hotp_value(secret, next(yield_hotp_counters_from_time())))
    assert reauthentication_error(user, password="Current-pass-123", code=code) is None
    assert Authenticator.objects.filter(user=user, type=Authenticator.Type.TOTP).exists()


def test_account_purge_removes_owned_rows_files_and_user_references():
    user = User.objects.create_user("erase-me", password="Current-pass-123")
    topic = Topic.objects.create(owner=user, text="Private topic")
    entry = Entry.objects.create(topic=topic, body_markdown="Private note")
    prefix = f"privacy/{uuid4().hex}"
    attachment_key = default_storage.save(
        f"{prefix}/attachment.txt", ContentFile(b"private attachment")
    )
    thumbnail_key = default_storage.save(
        f"{prefix}/thumbnail.jpg", ContentFile(b"private thumbnail")
    )
    Attachment.objects.create(
        entry=entry, file=attachment_key, original_name="private.txt",
        content_type="text/plain", size=18, status=Attachment.STATUS_READY,
        thumbnails={"small": thumbnail_key},
    )
    export_key = default_storage.save(
        f"{prefix}/export.json", ContentFile(b"{}")
    )
    import_key = default_storage.save(
        f"{prefix}/import.zip", ContentFile(b"zip")
    )
    ExportJob.objects.create(
        user=user, format="json", scope={}, status="ready", file_key=export_key,
    )
    ImportJob.objects.create(
        user=user, source_key=import_key, source_name="notes.zip", source_format="markdown",
    )
    LearningEvent.objects.create(user=user, kind=LearningEvent.ENTRY_OPENED)
    DailyAggregate.objects.create(user=user, date=timezone.localdate(), events=1)
    StudySession.objects.create(user=user)
    Setting.objects.create(
        key="ui.language", value="sw", value_type=ValueType.STR,
        scope_type=ScopeType.USER, scope_id=user.pk,
    )
    audit.record(
        actor=user,
        action="privacy.test_identifier",
        target=user.username,
        request_id="personal-request-link",
    )
    due = timezone.now() - timedelta(seconds=1)
    AccountDeletionRequest.objects.create(
        user=user, requested_at=due - timedelta(days=14), scheduled_for=due,
    )
    user_id = user.pk

    assert purge_account(user_id)
    assert not User.objects.filter(pk=user_id).exists()
    assert not Setting.objects.filter(scope_type=ScopeType.USER, scope_id=user_id).exists()
    assert not LearningEvent.objects.filter(user_id=user_id).exists()
    assert not DailyAggregate.objects.filter(user_id=user_id).exists()
    assert not StudySession.objects.filter(user_id=user_id).exists()
    assert not AuditRecord.objects.filter(actor_id=user_id).exists()
    anonymized = AuditRecord.objects.get(action="privacy.test_identifier")
    assert anonymized.target == "" and anonymized.before is None and anonymized.after is None
    assert anonymized.request_id == ""
    assert AuditRecord.objects.filter(action="privacy.account_purged", actor__isnull=True).exists()

    pending = set(PendingMediaDeletion.objects.values_list("storage_key", flat=True))
    assert pending == {attachment_key, thumbnail_key, export_key, import_key}
    from privacy.tasks import sweep_privacy

    result = sweep_privacy()
    assert result["files_removed"] == 4
    assert not default_storage.exists(attachment_key)
    assert not default_storage.exists(thumbnail_key)
    assert not default_storage.exists(export_key)
    assert not default_storage.exists(import_key)

    from django.contrib.auth import get_user_model

    UserModel = get_user_model()
    for relation in UserModel._meta.related_objects:
        if relation.one_to_one or relation.one_to_many:
            assert relation.related_model._base_manager.filter(
                **{f"{relation.field.name}_id": user_id}
            ).count() == 0, relation.related_model._meta.label
        elif relation.many_to_many:
            through = relation.through
            user_field = next(
                field for field in through._meta.fields
                if getattr(field, "remote_field", None)
                and field.remote_field.model is UserModel
            )
            assert through._base_manager.filter(
                **{f"{user_field.name}_id": user_id}
            ).count() == 0, through._meta.label


def test_inventory_counts_live_rows_and_storage_objects():
    user = User.objects.create_user("inventory", password="Current-pass-123")
    topic = Topic.objects.create(owner=user, text="One topic")
    Entry.objects.create(topic=topic, body_markdown="One entry")
    Setting.objects.create(
        key="ui.language", value="sw", value_type=ValueType.STR,
        scope_type=ScopeType.USER, scope_id=user.pk,
    )
    inventory = {row["name"]: row["count"] for row in inventory_for(user)}
    assert inventory["Learning content"] >= 2
    assert inventory["Account settings"] == 1


def test_encrypted_backup_stream_round_trip_and_authentication(tmp_path):
    old_key, new_key = Fernet.generate_key(), Fernet.generate_key()
    source = tmp_path / "plain.zip"
    encrypted = tmp_path / "snapshot.mfb"
    restored = tmp_path / "restored.zip"
    source.write_bytes(b"private database and media" * 90000)
    encrypt_file(
        str(source), str(encrypted), key=base64.urlsafe_b64decode(new_key)
    )
    with override_settings(BACKUP_ENCRYPTION_KEYS=f"{new_key.decode()},{old_key.decode()}"):
        from privacy.backups import _encryption_keys

        assert len(_encryption_keys()) == 2
    decrypt_file(
        str(encrypted), str(restored), key=base64.urlsafe_b64decode(new_key)
    )
    assert restored.read_bytes() == source.read_bytes()
    damaged = tmp_path / "damaged.mfb"
    damaged.write_bytes(encrypted.read_bytes()[:-1] + b"x")
    with pytest.raises(Exception):
        decrypt_file(
            str(damaged), str(restored), key=base64.urlsafe_b64decode(new_key)
        )


def test_backup_job_produces_encrypted_database_and_media_archive(tmp_path, monkeypatch):
    from unittest.mock import patch

    from privacy import backups
    from privacy.models import BackupArchive

    key = Fernet.generate_key().decode()
    media_store = InMemoryStorage()
    backup_store = InMemoryStorage()
    media_store.save("users/private.txt", ContentFile(b"private media"))
    monkeypatch.setitem(backups.storages._storages, "default", media_store)
    monkeypatch.setitem(backups.storages._storages, "backups", backup_store)

    def fake_dump(command, *, stdout, **kwargs):
        assert command[0] == "pg_dump"
        assert any(value.startswith("--snapshot=") for value in command)
        stdout.write(b"mock PostgreSQL custom-format dump")

    with override_settings(BACKUP_ENCRYPTION_KEYS=key, DEBUG=True):
        with patch("privacy.backups.subprocess.run", side_effect=fake_dump):
            archive = backups.create_backup()

    assert archive.status == BackupArchive.Status.READY
    assert archive.row_counts
    assert backup_store.exists(archive.storage_key)
    encrypted = tmp_path / "snapshot.mfb"
    plaintext = tmp_path / "snapshot.zip"
    with backup_store.open(archive.storage_key, "rb") as stored, encrypted.open("wb") as out:
        out.write(stored.read())
    decrypt_file(
        str(encrypted), str(plaintext),
        key=base64.urlsafe_b64decode(key),
    )
    import zipfile

    with zipfile.ZipFile(plaintext) as bundle:
        assert bundle.read("database.dump") == b"mock PostgreSQL custom-format dump"
        assert bundle.read("media/users/private.txt") == b"private media"
        assert bundle.read("manifest.json")


def test_restore_refuses_the_live_database_name():
    from django.db import connection
    from privacy.backups import restore_backup

    config = connection.settings_dict
    with pytest.raises(ValueError, match="source_database"):
        restore_backup(
            None,
            database_name=config["NAME"],
            media_directory="/tmp/maarifa-restore-test",
        )
