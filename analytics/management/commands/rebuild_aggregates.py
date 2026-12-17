from django.core.management.base import BaseCommand, CommandError

from analytics.aggregation import rebuild_aggregates


class Command(BaseCommand):
    help = 'Rebuild daily learning aggregates from immutable learning events.'

    def add_arguments(self, parser):
        parser.add_argument('--user-id', type=int, action='append', dest='user_ids')

    def handle(self, *args, **options):
        try:
            count = rebuild_aggregates(user_ids=options['user_ids'])
        except (ValueError, TypeError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(f'Rebuilt {count} daily aggregate rows.'))
