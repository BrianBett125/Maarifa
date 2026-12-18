from django.core.management.base import BaseCommand

from analytics.retention import rebuild_retention


class Command(BaseCommand):
    help = 'Rebuild deterministic review retention snapshots from ReviewLog.'

    def handle(self, *args, **options):
        count = rebuild_retention()
        self.stdout.write(self.style.SUCCESS(f'Rebuilt {count} retention snapshots.'))
