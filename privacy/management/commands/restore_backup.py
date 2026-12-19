from django.core.management.base import BaseCommand, CommandError

from privacy.backups import restore_backup
from privacy.models import BackupArchive


class Command(BaseCommand):
    help = "Restore an encrypted backup into an empty scratch database and media directory."

    def add_arguments(self, parser):
        parser.add_argument("backup_id", type=int)
        parser.add_argument("--target-database-name", required=True)
        parser.add_argument("--media-directory", required=True)

    def handle(self, *args, **options):
        try:
            archive = BackupArchive.objects.get(
                pk=options["backup_id"], status=BackupArchive.Status.READY
            )
            result = restore_backup(
                archive,
                database_name=options["target_database_name"],
                media_directory=options["media_directory"],
            )
        except BackupArchive.DoesNotExist as exc:
            raise CommandError("A ready backup with that ID was not found.") from exc
        except (OSError, ValueError, RuntimeError) as exc:
            raise CommandError(f"Backup restore failed: {exc}") from exc
        self.stdout.write(self.style.SUCCESS(
            f"Restored {result['tables_checked']} tables into {result['database']} "
            f"and copied media into {options['media_directory']}."
        ))
