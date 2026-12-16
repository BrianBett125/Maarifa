"""Create repeatable local data for G1 query and latency checks."""

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.contrib.postgres.search import SearchVector
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils.html import strip_tags

from core.config import render_markdown
from core.rbac import assign_owner_role
from learning_logs.models import Entry, Topic
from search.models import SearchDocument


class Command(BaseCommand):
    help = 'Create repeatable local users, topics, entries, and search rows for budget checks.'

    def add_arguments(self, parser):
        parser.add_argument('--username', default='maarifa-demo-seed')
        parser.add_argument('--topics', type=int, default=100)
        parser.add_argument('--entries-per-topic', type=int, default=100)

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError('seed_demo is available only when DEBUG=True.')
        topic_count = options['topics']
        entries_per_topic = options['entries_per_topic']
        if topic_count < 1 or entries_per_topic < 1:
            raise CommandError('topics and entries-per-topic must both be positive.')
        total_entries = topic_count * entries_per_topic
        if total_entries > 100_000:
            raise CommandError('The demo corpus is capped at 100,000 entries per run.')

        User = get_user_model()
        user, created_user = User.objects.get_or_create(username=options['username'])
        if created_user:
            user.set_unusable_password()
            user.save(update_fields=['password'])
        assign_owner_role(user)

        with transaction.atomic():
            topic_names = [f'Demo topic {index:05d}' for index in range(topic_count)]
            existing_names = set(Topic.all_objects.filter(
                owner=user, text__in=topic_names,
            ).values_list('text', flat=True))
            missing_topics = [
                Topic(owner=user, text=name)
                for name in topic_names if name not in existing_names
            ]
            Topic.objects.bulk_create(missing_topics, batch_size=500)
            topics = list(Topic.all_objects.filter(
                owner=user, text__in=topic_names,
            ).order_by('text').only('pk', 'text'))

            topic_ids = [topic.pk for topic in topics]
            existing_titles = set(Entry.all_objects.filter(
                topic_id__in=topic_ids,
                title__startswith='Demo entry ',
            ).values_list('topic_id', 'title'))
            new_entries = []
            for topic in topics:
                for number in range(entries_per_topic):
                    title = f'Demo entry {number:05d}'
                    if (topic.pk, title) in existing_titles:
                        continue
                    body = (
                        f'# {title}\n\n'
                        f'Sample learning note {number} for {topic.text}. '
                        'Use these records to measure query plans and search latency.'
                    )
                    new_entries.append(Entry(
                        topic=topic,
                        title=title,
                        body_markdown=body,
                        body_html=render_markdown(body),
                    ))
            Entry.objects.bulk_create(new_entries, batch_size=500)

            content_type = ContentType.objects.get_for_model(Entry)
            documents = [
                SearchDocument(
                    owner=user,
                    content_type=content_type,
                    object_id=entry.pk,
                    title=entry.title,
                    body_text=strip_tags(entry.body_html),
                    updated_at=entry.updated_at,
                )
                for entry in Entry.all_objects.filter(
                    topic__owner=user, title__startswith='Demo entry ',
                ).only('pk', 'title', 'body_html', 'updated_at').iterator(chunk_size=500)
            ]
            SearchDocument.objects.bulk_create(
                documents,
                batch_size=500,
                update_conflicts=True,
                unique_fields=['owner', 'content_type', 'object_id'],
                update_fields=['title', 'body_text', 'updated_at'],
            )
            SearchDocument.objects.filter(
                owner=user, content_type=content_type,
            ).update(tsv=SearchVector('title', 'body_text', config='simple'))

        self.stdout.write(self.style.SUCCESS(
            f'Demo data ready for {user.username}: '
            f'{len(missing_topics)} topics and {len(new_entries)} entries created; '
            f'{topic_count} topics and {total_entries} entries requested.'
        ))
