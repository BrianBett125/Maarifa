import json

from django.core.management.base import BaseCommand, CommandError

from privacy.backups import create_backup


class Command(BaseCommand):
    help = "Create one encrypted database and private media backup."

    def handle(self, *args, **options):
        try:
            archive = create_backup()
        except Exception as exc:
            raise CommandError(f"Backup creation failed: {type(exc).__name__}.") from exc
        self.stdout.write(json.dumps({
            "backup_id": archive.pk,
            "size_bytes": archive.size_bytes,
            "created_at": archive.created_at.isoformat(),
        }))
