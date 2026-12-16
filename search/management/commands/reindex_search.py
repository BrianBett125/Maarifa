from django.core.management.base import BaseCommand

from search.indexing import reindex_all


class Command(BaseCommand):
    help = 'Idempotently rebuild search documents in bounded batches.'

    def add_arguments(self, parser):
        parser.add_argument('--chunk-size', type=int, default=500)

    def handle(self, *args, **options):
        size = options['chunk_size']
        if size < 1 or size > 5000:
            self.stderr.write('chunk-size must be between 1 and 5000')
            return
        count = reindex_all(chunk_size=size)
        self.stdout.write(self.style.SUCCESS(f'Indexed {count} topics and entries, including trashed rows.'))
