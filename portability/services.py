"""Owner-scoped export and dry-run import application services."""
import csv
import io
import json
import re
import zipfile
from datetime import datetime
from pathlib import PurePosixPath

from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import models, transaction
from django.utils import timezone
from django.utils.text import slugify
import yaml
from yaml.events import AliasEvent

from analytics.models import Goal
from assessment.models import Card, Deck
from core.config import render_markdown
from core.rendering import RenderInputTooLarge
from learning_logs.models import (
    Bookmark, Collection, CollectionItem, ContentTag, Entry, EntryVersion, Link,
    Tag, Topic,
)
from . import formats
from .limits import (
    MAX_ARCHIVE_RATIO, export_max_bytes, import_max_entries, import_max_bytes,
    link_ttl_seconds,
)
from .models import ExportJob, ImportJob


def _iso(value):
    return value.isoformat() if value else None


def _parse_datetime(value):
    if not value:
        return None
    try:
        result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except (TypeError, ValueError):
        return None
    return timezone.make_aware(result) if timezone.is_naive(result) else result


def _validated_markdown(value):
    try:
        render_markdown(value)
    except (ValidationError, ValueError, RenderInputTooLarge) as exc:
        raise formats.ImportFormatError('Imported Markdown exceeds the editor limit or is invalid.') from exc


class _FrontMatterLoader(yaml.SafeLoader):
    def compose_node(self, parent, index):
        if self.check_event(AliasEvent):
            raise formats.ImportFormatError('YAML aliases are not supported in Markdown front matter.')
        return super().compose_node(parent, index)


def build_json_bundle(user, scope=None):
    scope = scope or {'kind': 'all'}
    topic_query = Topic.objects.filter(owner=user, deleted_at__isnull=True)
    if scope.get('kind') == 'topic':
        try:
            selected_topic_id = int(scope.get('topic_id'))
        except (TypeError, ValueError) as exc:
            raise ValidationError('Choose a topic you own for this export.') from exc
        topic_query = topic_query.filter(pk=selected_topic_id)
        if not topic_query.exists():
            raise ValidationError('Choose a topic you own for this export.')
    topics = list(topic_query.order_by('pk'))
    tids, eids = {x.pk for x in topics}, set()
    entry_query = Entry.objects.filter(topic__owner=user, topic__deleted_at__isnull=True,
                                       deleted_at__isnull=True)
    if scope.get('kind') == 'topic':
        entry_query = entry_query.filter(topic_id__in=tids)
    entries = list(entry_query.select_related('topic').order_by('pk'))
    eids = {x.pk for x in entries}
    assignments = []
    for row in ContentTag.objects.filter(tag__owner=user, status=ContentTag.Status.ACCEPTED).select_related('tag', 'content_type'):
        if (row.content_type.model == 'topic' and row.object_id in tids) or (row.content_type.model == 'entry' and row.object_id in eids):
            assignments.append({'tag': row.tag.slug, 'kind': row.content_type.model, 'object_id': row.object_id,
                                'source': row.source, 'status': row.status})
    assigned_slugs = {row['tag'] for row in assignments}
    tags = list(Tag.objects.filter(owner=user, slug__in=assigned_slugs).order_by('pk'))
    versions = EntryVersion.objects.filter(entry_id__in=eids).order_by('entry_id', 'revision')
    links = Link.objects.filter(owner=user, from_entry_id__in=eids).filter(
        models.Q(to_topic_id__in=tids) | models.Q(to_entry_id__in=eids)
    )
    all_collections = list(Collection.objects.filter(owner=user).select_related('parent').order_by('pk'))
    if scope.get('kind') == 'topic':
        selected_collection_ids = set(CollectionItem.objects.filter(
            collection__owner=user, content_type__model='topic', object_id__in=tids,
        ).values_list('collection_id', flat=True))
        selected_collection_ids.update(CollectionItem.objects.filter(
            collection__owner=user, content_type__model='entry', object_id__in=eids,
        ).values_list('collection_id', flat=True))
        by_collection = {row.pk: row for row in all_collections}
        for collection_id in tuple(selected_collection_ids):
            parent = by_collection.get(collection_id)
            while parent and parent.parent_id:
                selected_collection_ids.add(parent.parent_id)
                parent = by_collection.get(parent.parent_id)
        collections = [row for row in all_collections if row.pk in selected_collection_ids]
    else:
        collections = all_collections
    deck_query = Deck.objects.filter(owner=user)
    if scope.get('kind') == 'topic':
        deck_query = deck_query.filter(models.Q(topic_id__in=tids) |
                                       models.Q(cards__source_entry_id__in=eids)).distinct()
    decks = list(deck_query.order_by('pk'))
    deck_ids = {x.pk for x in decks}
    scoped_deck_ids = {x.pk for x in decks if x.topic_id in tids}
    card_query = Card.objects.filter(deck_id__in=deck_ids).order_by('pk')
    if scope.get('kind') == 'topic':
        card_query = card_query.filter(models.Q(deck_id__in=scoped_deck_ids) |
                                       models.Q(source_entry_id__in=eids))
    safe_links = [x for x in links if (x.to_topic_id in tids if x.to_topic_id else x.to_entry_id in eids)]
    return {
        'format': 'maarifa-export', 'version': 1,
        'topics': [{'id': x.pk, 'text': x.text, 'date_added': _iso(x.date_added)} for x in topics],
        'entries': [{'id': x.pk, 'topic_id': x.topic_id, 'title': x.title, 'body_markdown': x.body_markdown,
                     'date_added': _iso(x.date_added), 'updated_at': _iso(x.updated_at)} for x in entries],
        'tags': [{'name': x.name, 'slug': x.slug, 'color': x.color} for x in tags],
        'tag_assignments': assignments,
        'versions': [{'entry_id': x.entry_id, 'revision': x.revision, 'title': x.title, 'body_markdown': x.body_markdown,
                      'created_at': _iso(x.created_at), 'pinned': x.pinned} for x in versions],
        'links': [{'from_entry_id': x.from_entry_id, 'to_topic_id': x.to_topic_id, 'to_entry_id': x.to_entry_id, 'label': x.label} for x in safe_links],
        'collections': [{'id': x.pk, 'name': x.name, 'parent_id': x.parent_id, 'position': x.position} for x in collections],
        'collection_items': [{'collection_id': x.collection_id, 'kind': x.content_type.model, 'object_id': x.object_id, 'position': x.position}
                             for x in CollectionItem.objects.filter(collection_id__in={c.pk for c in collections},
                                                                    content_type__model__in=('topic', 'entry')).select_related('content_type')
                             if (x.content_type.model == 'topic' and x.object_id in tids) or (x.content_type.model == 'entry' and x.object_id in eids)],
        'bookmarks': [{'kind': x.content_type.model, 'object_id': x.object_id}
                      for x in Bookmark.objects.filter(owner=user, content_type__model__in=('topic', 'entry')).select_related('content_type')
                      if (x.content_type.model == 'topic' and x.object_id in tids) or (x.content_type.model == 'entry' and x.object_id in eids)],
        'decks': [{'id': x.pk, 'name': x.name, 'topic_id': x.topic_id if x.topic_id in tids else None} for x in decks],
        'cards': [{'deck_id': x.deck_id, 'kind': x.kind, 'front_md': x.front_md, 'back_md': x.back_md,
                   'source_entry_id': x.source_entry_id if x.source_entry_id in eids else None, 'state': x.state, 'suspended_from_state': x.suspended_from_state,
                   'ease': str(x.ease), 'interval_days': x.interval_days, 'learning_step': x.learning_step,
                   'relearning': x.relearning, 'due_at': _iso(x.due_at), 'buried_until': _iso(x.buried_until),
                   'reps': x.reps, 'lapses': x.lapses, 'last_reviewed_at': _iso(x.last_reviewed_at)}
                  for x in card_query],
        'goals': [{'metric': x.metric, 'target': x.target, 'period': x.period, 'active': x.active}
                  for x in (Goal.objects.filter(user=user).order_by('pk') if scope.get('kind') != 'topic' else [])],
    }


def _safe_filename(value):
    value = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', '-', str(value)).strip(' .-')
    return (value or 'untitled')[:100]


def build_markdown_zip(bundle):
    output = io.BytesIO()
    topics = {x['id']: x for x in bundle['topics']}
    names = {x['slug']: x['name'] for x in bundle['tags']}
    tags_by_entry = {}
    for row in bundle['tag_assignments']:
        if row['kind'] == 'entry':
            tags_by_entry.setdefault(row['object_id'], []).append(names.get(row['tag'], row['tag']))
    with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('manifest.json', json.dumps({'format': 'maarifa-markdown', 'version': 1}))
        for entry in bundle['entries']:
            topic = topics.get(entry['topic_id'])
            if not topic:
                continue
            metadata = {'maarifa_id': entry['id'], 'title': entry['title'], 'topic': topic['text'],
                        'created_at': entry['date_added'], 'tags': tags_by_entry.get(entry['id'], [])}
            content = '---\n' + json.dumps(metadata, ensure_ascii=False) + '\n---\n\n' + entry['body_markdown']
            filename = _safe_filename(entry['title'] or f"entry-{entry['id']}") + '.md'
            archive.writestr(f"{_safe_filename(topic['text'])}/{filename}", content)
    return output.getvalue()


def build_cards_csv(bundle, delimiter=','):
    output = io.StringIO(newline='')
    writer = csv.DictWriter(output, ['deck', 'kind', 'front', 'back', 'source_entry_id'], delimiter=delimiter)
    writer.writeheader()
    decks = {x['id']: x['name'] for x in bundle['decks']}
    def safe_cell(value):
        value = str(value or '')
        return "'" + value if re.match(r'^\s*[=+\-@]', value) else value
    for card in bundle['cards']:
        writer.writerow({'deck': safe_cell(decks.get(card['deck_id'], '')), 'kind': card['kind'], 'front': safe_cell(card['front_md']),
                         'back': safe_cell(card['back_md']), 'source_entry_id': card['source_entry_id'] or ''})
    return output.getvalue().encode('utf-8')


def _html_escape(value):
    from html import escape
    return escape(str(value), quote=True)


def build_pdf(bundle):
    from weasyprint import HTML
    from weasyprint.urls import URLFetchingError
    by_topic = {}
    for entry in bundle['entries']:
        by_topic.setdefault(entry['topic_id'], []).append(entry)
    sections = []
    for topic in bundle['topics']:
        items = [f"<h1>{_html_escape(topic['text'])}</h1>"]
        for entry in by_topic.get(topic['id'], []):
            items.extend([f"<h2>{_html_escape(entry['title'] or 'Learning note')}</h2>",
                          render_markdown(entry['body_markdown'])])
        sections.append('<section>' + ''.join(items) + '</section>')
    html = ('<!doctype html><html><head><meta charset="utf-8"><style>'
            '@page{size:A4;margin:20mm}body{font-family:sans-serif;color:#20372d}'
            'section{break-after:page}h1{color:#24543b}</style></head><body>'
            + ''.join(sections) + '</body></html>')
    def deny_external_resources(url):
        raise URLFetchingError(f'External resource blocked: {url}')

    return HTML(string=html, url_fetcher=deny_external_resources).write_pdf()


def build_export(job):
    bundle = build_json_bundle(job.user, job.scope)
    if job.format == 'json':
        data, suffix = json.dumps(bundle, ensure_ascii=False, indent=2).encode(), 'json'
    elif job.format == 'markdown':
        data, suffix = build_markdown_zip(bundle), 'zip'
    elif job.format == 'pdf':
        data, suffix = build_pdf(bundle), 'pdf'
    else:
        raise ValueError('Unsupported export format.')
    if len(data) > export_max_bytes(job.user):
        raise ValueError('export_too_large')
    key = default_storage.save(f'private/exports/{job.user_id}/{job.pk}.{suffix}', ContentFile(data))
    job.file_key, job.file_size = key, len(data)
    job.status = ExportJob.Status.READY
    job.expires_at = timezone.now() + timezone.timedelta(seconds=link_ttl_seconds(job.user))
    job.save(update_fields=['file_key', 'file_size', 'status', 'expires_at'])
    return job


def _safe_archive(data, max_entries, max_total_bytes):
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError) as exc:
        raise formats.ImportFormatError('The archive is invalid or incomplete.') from exc
    files = [x for x in archive.infolist() if not x.is_dir()]
    if len(files) > max_entries:
        raise formats.ImportFormatError(f'The archive contains more than {max_entries} files.')
    result, expanded = [], 0
    for item in files:
        path = PurePosixPath(item.filename)
        if (path.is_absolute() or '..' in path.parts or '\\' in item.filename or '\x00' in item.filename
                or re.match(r'^[A-Za-z]:', item.filename)):
            raise formats.ImportFormatError('The archive contains an unsafe file path.')
        if item.flag_bits & 1:
            raise formats.ImportFormatError('Encrypted archive members are not supported.')
        if item.file_size > formats.MAX_TEXT_BYTES:
            raise formats.ImportFormatError('An archive member exceeds the 2 MB per-file limit.')
        expanded += item.file_size
        if expanded > max_total_bytes:
            raise formats.ImportFormatError('The archive expands beyond the permitted total size.')
        if item.file_size and (not item.compress_size or item.file_size / item.compress_size > MAX_ARCHIVE_RATIO):
            raise formats.ImportFormatError('The archive has an unsafe compression ratio.')
        try:
            with archive.open(item, 'r') as source:
                content = source.read(formats.MAX_TEXT_BYTES + 1)
        except (zipfile.BadZipFile, RuntimeError, OSError, NotImplementedError) as exc:
            raise formats.ImportFormatError('An archive member could not be read safely.') from exc
        if len(content) > formats.MAX_TEXT_BYTES or len(content) != item.file_size:
            raise formats.ImportFormatError('An archive member size does not match its declared size.')
        result.append((item.filename, content))
    return result


def _parse_json(data):
    try:
        payload = json.loads(data.decode('utf-8', errors='strict'))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise formats.ImportFormatError('The JSON file must be valid UTF-8 JSON.') from exc
    keys = ('topics', 'entries', 'tags', 'tag_assignments', 'versions', 'links', 'collections',
            'collection_items', 'bookmarks', 'decks', 'cards', 'goals')
    if not isinstance(payload, dict) or payload.get('format') != 'maarifa-export' or payload.get('version') != 1:
        raise formats.ImportFormatError('This is not a supported Maarifa export (format version 1 required).')
    if any(not isinstance(payload.get(key), list) for key in keys):
        raise formats.ImportFormatError('The export is missing one or more data lists.')
    if sum(len(payload[key]) for key in keys) > 100000:
        raise formats.ImportFormatError('The export contains too many records.')
    if any(not isinstance(row, dict) for key in keys for row in payload[key]):
        raise formats.ImportFormatError('The export contains a malformed data record.')
    id_sets = {}
    for key in ('topics', 'entries', 'decks', 'collections'):
        ids = [row.get('id') for row in payload[key]]
        if any(not isinstance(value, int) or isinstance(value, bool) or value <= 0 for value in ids):
            raise formats.ImportFormatError('The export contains an invalid record ID.')
        if len(ids) != len(set(ids)):
            raise formats.ImportFormatError('The export contains duplicate record IDs.')
        id_sets[key] = set(ids)
    for row in payload['topics']:
        if not isinstance(row.get('text'), str) or not row['text'].strip() or len(row['text']) > 200:
            raise formats.ImportFormatError('A topic name is empty or too long.')
    for row in payload['entries']:
        if not isinstance(row, dict) or not isinstance(row.get('body_markdown'), str):
            raise formats.ImportFormatError('An entry body is missing.')
        if row.get('topic_id') not in id_sets['topics'] or not isinstance(row.get('title', ''), str) or len(row.get('title', '')) > 200:
            raise formats.ImportFormatError('An entry has an invalid topic or title.')
        if len(row['body_markdown'].encode('utf-8')) > formats.MAX_TEXT_BYTES:
            raise formats.ImportFormatError('An entry body exceeds the 2 MB limit.')
        _validated_markdown(row['body_markdown'])
    for row in payload['tags']:
        if not isinstance(row.get('name'), str) or not row['name'].strip() or len(row['name']) > 255:
            raise formats.ImportFormatError('A tag name is empty or too long.')
        if row.get('slug') is not None and (not isinstance(row['slug'], str) or len(row['slug']) > 64):
            raise formats.ImportFormatError('A tag slug is invalid.')
    for row in payload['cards']:
        for field in ('front_md', 'back_md'):
            if not isinstance(row.get(field), str) or len(row[field].encode('utf-8')) > formats.MAX_TEXT_BYTES:
                raise formats.ImportFormatError('A card field is missing or exceeds the 2 MB limit.')
            _validated_markdown(row[field])
        if row.get('deck_id') not in id_sets['decks']:
            raise formats.ImportFormatError('A card references a missing deck.')
        if row.get('source_entry_id') is not None and row['source_entry_id'] not in id_sets['entries']:
            raise formats.ImportFormatError('A card references a missing source entry.')
        if row.get('kind', 'basic') not in Card.Kind.values or row.get('state', 'new') not in Card.State.values:
            raise formats.ImportFormatError('A card has an unsupported kind or review state.')
    for row in payload['decks']:
        if not isinstance(row.get('name'), str) or not row['name'].strip() or len(row['name']) > 120:
            raise formats.ImportFormatError('A deck name is empty or too long.')
        if row.get('topic_id') is not None and row['topic_id'] not in id_sets['topics']:
            raise formats.ImportFormatError('A deck references a missing topic.')
    for row in payload['versions']:
        if row.get('entry_id') not in id_sets['entries'] or not isinstance(row.get('body_markdown'), str):
            raise formats.ImportFormatError('A version references a missing entry.')
        if not isinstance(row.get('revision'), int) or row['revision'] < 1:
            raise formats.ImportFormatError('A version has an invalid revision number.')
        _validated_markdown(row['body_markdown'])
    for row in payload['links']:
        if row.get('from_entry_id') not in id_sets['entries']:
            raise formats.ImportFormatError('A link references a missing source entry.')
        target_entry = row.get('to_entry_id')
        target_topic = row.get('to_topic_id')
        if (target_entry is None) == (target_topic is None):
            raise formats.ImportFormatError('A link must have exactly one target.')
        if not (target_entry in id_sets['entries'] if target_entry is not None
                else target_topic in id_sets['topics'] if target_topic is not None else False):
            raise formats.ImportFormatError('A link references a missing target.')
        if not isinstance(row.get('label', ''), str) or len(row.get('label', '')) > 500:
            raise formats.ImportFormatError('A link label is too long.')
    for row in payload['collections']:
        if not isinstance(row.get('name'), str) or not row['name'].strip() or len(row['name']) > 120:
            raise formats.ImportFormatError('A collection name is empty or too long.')
        if row.get('parent_id') is not None and row['parent_id'] not in id_sets['collections']:
            raise formats.ImportFormatError('A collection references a missing parent.')
    parents = {row['id']: row.get('parent_id') for row in payload['collections']}
    for collection_id in parents:
        visited = set()
        cursor = collection_id
        while cursor is not None:
            if cursor in visited:
                raise formats.ImportFormatError('The collection tree contains a cycle.')
            visited.add(cursor)
            cursor = parents.get(cursor)
    for row in payload['collection_items']:
        object_ids = id_sets['topics'] if row.get('kind') == 'topic' else id_sets['entries'] if row.get('kind') == 'entry' else set()
        if row.get('collection_id') not in id_sets['collections'] or row.get('object_id') not in object_ids:
            raise formats.ImportFormatError('A collection item references unsupported or missing content.')
        if not isinstance(row.get('position', 0), int) or row.get('position', 0) < 0:
            raise formats.ImportFormatError('A collection item has an invalid position.')
    for row in payload['bookmarks']:
        object_ids = id_sets['topics'] if row.get('kind') == 'topic' else id_sets['entries'] if row.get('kind') == 'entry' else set()
        if row.get('object_id') not in object_ids:
            raise formats.ImportFormatError('A bookmark references unsupported or missing content.')
    for row in payload['tag_assignments']:
        object_ids = id_sets['topics'] if row.get('kind') == 'topic' else id_sets['entries'] if row.get('kind') == 'entry' else set()
        if row.get('object_id') not in object_ids:
            raise formats.ImportFormatError('A tag assignment references unsupported or missing content.')
        if row.get('tag') not in {tag.get('slug') or tag.get('name') for tag in payload['tags']}:
            raise formats.ImportFormatError('A tag assignment references a missing tag.')
    for row in payload['goals']:
        if (row.get('metric') not in dict(Goal.METRICS) or row.get('period') not in dict(Goal.PERIODS)
                or not isinstance(row.get('target'), int) or isinstance(row.get('target'), bool)
                or row['target'] <= 0 or row['target'] > 2147483647):
            raise formats.ImportFormatError('A goal has an unsupported metric, period, or target.')
    return payload


def parse_upload(data, filename, max_entries, max_bytes=None):
    max_bytes = max_bytes or import_max_bytes()
    if len(data) > max_bytes:
        raise formats.ImportFormatError('The uploaded file is larger than the configured import limit.')
    suffix = filename.lower().rsplit('.', 1)[-1] if '.' in filename else ''
    if suffix == 'json':
        return 'json', _parse_json(data)
    if suffix in {'zip', 'md'}:
        members = [(filename, data)] if suffix == 'md' else _safe_archive(data, max_entries, max_bytes)
        bundled = next((body for name, body in members if name == 'maarifa-export.json'), None)
        if bundled is not None:
            return 'json', _parse_json(bundled)
        topics, entries, tag_names, assignments = {}, [], set(), []
        for name, body in members:
            if not name.lower().endswith(('.md', '.markdown')):
                continue
            try:
                text = body.decode('utf-8', errors='strict')
            except UnicodeDecodeError as exc:
                raise formats.ImportFormatError('Import files must use UTF-8 text.') from exc
            metadata, content, title = {}, text, PurePosixPath(name).stem
            if text.startswith('---\n'):
                end = text.find('\n---\n', 4)
                if end < 0:
                    raise formats.ImportFormatError(f'{name} has unterminated front matter.')
                frontmatter = text[4:end]
                try:
                    metadata = json.loads(frontmatter)
                except json.JSONDecodeError:
                    try:
                        metadata = yaml.load(frontmatter, Loader=_FrontMatterLoader)
                    except (yaml.YAMLError, formats.ImportFormatError) as exc:
                        raise formats.ImportFormatError(f'{name} front matter must be safe YAML.') from exc
                if not isinstance(metadata, dict):
                    raise formats.ImportFormatError(f'{name} front matter must be a mapping.')
                content, title = text[end + 5:], metadata.get('title') or title
            topic_name = metadata.get('topic') or PurePosixPath(name).parent.name or 'Imported notes'
            if not isinstance(topic_name, str) or not isinstance(title, str):
                raise formats.ImportFormatError(f'{name} front matter title and topic must be text.')
            if len(content.encode('utf-8')) > formats.MAX_TEXT_BYTES:
                raise formats.ImportFormatError('An entry body exceeds the 2 MB limit.')
            entry_tags = metadata.get('tags', [])
            if not isinstance(entry_tags, list) or any(not isinstance(tag, str) for tag in entry_tags):
                raise formats.ImportFormatError(f'{name} front matter tags must be a list of text values.')
            topic = topics.setdefault(topic_name, {'id': len(topics) + 1, 'text': topic_name})
            entry = {'id': len(entries) + 1, 'topic_id': topic['id'], 'title': str(title)[:200],
                     'body_markdown': content}
            _validated_markdown(content)
            entries.append(entry)
            for tag in entry_tags:
                if isinstance(tag, str) and tag.strip():
                    tag_names.add(tag.strip())
                    assignments.append({'tag': tag.strip(), 'kind': 'entry', 'object_id': entry['id'], 'source': 'manual'})
        if not entries:
            raise formats.ImportFormatError('The archive contains no Markdown entry files.')
        tags = [{'name': x, 'slug': slugify(x)[:64] or 'imported'} for x in sorted(tag_names)]
        return 'markdown', {'format': 'maarifa-export', 'version': 1, 'topics': list(topics.values()),
                            'entries': entries, 'tags': tags, 'tag_assignments': assignments, 'versions': [],
                            'links': [], 'collections': [], 'collection_items': [], 'bookmarks': [],
                            'decks': [], 'cards': [], 'goals': []}
    if suffix in {'csv', 'tsv'}:
        try:
            reader = csv.DictReader(io.StringIO(data.decode('utf-8-sig'), newline=''),
                                    delimiter='\t' if suffix == 'tsv' else ',', strict=True)
            if not {'deck', 'front', 'back'} <= set(reader.fieldnames or []):
                raise formats.ImportFormatError('Card CSV/TSV requires deck, front, and back columns.')
            cards = []
            for row in reader:
                if not row.get('deck') or not row.get('front') or not row.get('back'):
                    raise formats.ImportFormatError('Every card row needs deck, front, and back values.')
                _validated_markdown(row['front'])
                _validated_markdown(row['back'])
                cards.append({'deck': row['deck'][:120], 'kind': row.get('kind') or 'basic',
                              'front_md': row['front'], 'back_md': row['back'], 'source_entry_id': None})
                if len(cards) > 10000:
                    raise formats.ImportFormatError('A card import may contain at most 10,000 rows.')
        except (UnicodeDecodeError, csv.Error) as exc:
            raise formats.ImportFormatError('Card CSV/TSV must be valid UTF-8 with correctly escaped rows.') from exc
        if not cards:
            raise formats.ImportFormatError('The card file has no rows.')
        return 'cards', {'cards': cards}
    raise formats.ImportFormatError('Upload a Maarifa JSON export, Markdown ZIP, or card CSV/TSV file.')


def preview_payload(user, source_format, payload):
    if source_format in {'json', 'markdown'}:
        existing = {row.text.casefold(): row for row in Topic.objects.filter(
            owner=user, deleted_at__isnull=True)}
        conflicts = []
        imported_topic_map = {}
        for row in payload['topics']:
            topic = existing.get(row['text'].casefold())
            imported_topic_map[row['id']] = topic
            if topic:
                conflicts.append({'type': 'topic', 'name': row['text'], 'existing_id': topic.pk})
        existing_topic_ids = [topic.pk for topic in imported_topic_map.values() if topic]
        existing_entries = set(Entry.objects.filter(topic_id__in=existing_topic_ids, deleted_at__isnull=True)
                              .values_list('topic_id', 'title', 'body_markdown'))
        for row in payload['entries']:
            topic = imported_topic_map.get(row['topic_id'])
            if topic and (topic.pk, row.get('title', ''), row['body_markdown']) in existing_entries:
                conflicts.append({'type': 'entry', 'name': row.get('title') or 'Learning note',
                                  'topic': topic.text})
        deck_names = set(Deck.objects.filter(owner=user).values_list('name', flat=True))
        for row in payload.get('decks', []):
            if row['name'] in deck_names:
                conflicts.append({'type': 'deck', 'name': row['name']})
        keys = ('topics', 'entries', 'tags', 'links', 'collections', 'bookmarks', 'decks', 'cards', 'goals')
        counts = {key: len(payload.get(key, [])) for key in keys}
    else:
        existing_decks = {deck.name: deck for deck in Deck.objects.filter(owner=user)}
        conflicts = []
        for row in payload['cards']:
            deck = existing_decks.get(row['deck'])
            if deck:
                if deck.cards.filter(front_md=row['front_md'], back_md=row['back_md']).exists():
                    conflicts.append({'type': 'card', 'name': row['front_md'][:120], 'deck': deck.name})
            else:
                conflicts.append({'type': 'deck', 'name': row['deck']})
        counts = {'cards': len(payload['cards']), 'decks': len({x['deck'] for x in payload['cards']})}
    return {'counts': counts, 'conflicts': conflicts[:200], 'warnings': [], 'writes_performed': 0}


def create_import_preview(user, uploaded_file):
    if uploaded_file.size > import_max_bytes(user):
        raise formats.ImportFormatError('The uploaded file is larger than the configured import limit.')
    data = uploaded_file.read()
    if len(data) > import_max_bytes(user):
        raise formats.ImportFormatError('The uploaded file is larger than the configured import limit.')
    source_format, payload = parse_upload(data, uploaded_file.name, import_max_entries(user),
                                          max_bytes=import_max_bytes(user))
    key = default_storage.save(f'private/imports/{user.pk}/{uuid_name(uploaded_file.name)}', ContentFile(data))
    try:
        return ImportJob.objects.create(user=user, source_key=key, source_name=uploaded_file.name[:255],
                                        source_format=source_format, preview_report=preview_payload(user, source_format, payload))
    except Exception:
        default_storage.delete(key)
        raise


def uuid_name(filename):
    import uuid
    from pathlib import Path
    return f'{uuid.uuid4().hex}-{Path(filename).name[:150]}'


def _load_payload(job):
    with default_storage.open(job.source_key, 'rb') as source:
        data = source.read(import_max_bytes(job.user) + 1)
    if len(data) > import_max_bytes(job.user):
        raise formats.ImportFormatError('The import source exceeds the current configured limit.')
    return parse_upload(data, job.source_name, import_max_entries(job.user),
                        max_bytes=import_max_bytes(job.user))[1]


def _unique_topic(owner, name):
    base = name[:180]
    candidate, number = f'{base} (imported)'[:200], 2
    while Topic.objects.filter(owner=owner, text__iexact=candidate, deleted_at__isnull=True).exists():
        suffix = f' (imported {number})'
        candidate = base[:200-len(suffix)] + suffix
        number += 1
    return candidate


def _get_tag(owner, row):
    name = str(row['name'])[:255]
    base = (row.get('slug') or slugify(name) or 'imported')[:64]
    slug, number = base, 2
    while Tag.objects.filter(owner=owner, slug=slug).exclude(name=name).exists():
        suffix = f'-{number}'
        slug = base[:64-len(suffix)] + suffix
        number += 1
    tag, _ = Tag.objects.get_or_create(owner=owner, slug=slug,
                                       defaults={'name': name, 'color': str(row.get('color', ''))[:24]})
    return tag


@transaction.atomic
def apply_import(job, strategy):
    caller_job = job
    job = ImportJob.objects.select_for_update().get(pk=job.pk, user=job.user)
    if strategy not in {'skip', 'merge', 'rename'}:
        raise ValidationError('Choose skip, merge, or rename for duplicates.')
    if job.status != ImportJob.Status.PREVIEW:
        raise ValidationError('This import has already been confirmed.')
    payload = _load_payload(job)
    counts = _apply_cards(job.user, payload, strategy) if job.source_format == 'cards' else _apply_bundle(job.user, payload, strategy)
    job.options = {'duplicate_strategy': strategy}
    job.result_report = {'counts': counts}
    job.status, job.completed_at = ImportJob.Status.COMPLETE, timezone.now()
    job.save(update_fields=['options', 'result_report', 'status', 'completed_at'])
    default_storage.delete(job.source_key)
    for field in ('options', 'result_report', 'status', 'completed_at', 'source_key'):
        setattr(caller_job, field, getattr(job, field))
    return caller_job


def _apply_cards(owner, payload, strategy):
    created, decks = 0, {}
    for row in payload['cards']:
        deck = decks.get(row['deck'])
        if deck is None:
            existing = Deck.objects.filter(owner=owner, name=row['deck']).first()
            deck = existing if existing and strategy in {'skip', 'merge'} else Deck.objects.create(
                owner=owner, name=(row['deck'][:100] + ' (imported)')[:120] if existing else row['deck'])
            decks[row['deck']] = deck
        duplicate = deck.cards.filter(front_md=row['front_md'], back_md=row['back_md']).exists()
        if duplicate and strategy in {'skip', 'merge'}:
            continue
        Card.objects.create(deck=deck, kind=row['kind'] if row['kind'] in Card.Kind.values else Card.Kind.BASIC,
                            front_md=row['front_md'], back_md=row['back_md'])
        created += 1
    return {'cards': created, 'decks': len(decks)}


@transaction.atomic
def _apply_bundle(owner, payload, strategy):
    topics, entries, tags, collections, decks = {}, {}, {}, {}, {}
    counts = {}
    for row in payload['topics']:
        existing = Topic.objects.filter(owner=owner, text__iexact=row['text'], deleted_at__isnull=True).first()
        if existing and strategy in {'skip', 'merge'}:
            topics[row['id']] = existing
        else:
            topics[row['id']] = Topic.objects.create(owner=owner, text=_unique_topic(owner, row['text']) if existing else row['text'][:200])
    counts['topics'] = len(topics)
    source_titles = {row['id']: row.get('title', '') for row in payload['entries']}
    created_entry_sources = set()
    for row in payload['entries']:
        topic = topics.get(row['topic_id'])
        if topic is None:
            continue
        body = row['body_markdown']
        _validated_markdown(body)
        existing = Entry.objects.filter(topic=topic, title=row.get('title', ''), body_markdown=body, deleted_at__isnull=True).first()
        if existing and strategy in {'skip', 'merge'}:
            entries[row['id']] = existing
        else:
            title = row.get('title', '')[:200]
            if existing:
                title = f'{title[:175]} (imported)'
            # Keep source database IDs from resolving against unrelated local
            # notes during Entry.save's owner-scoped link synchronization.
            neutralized = re.sub(r'\[\[[et]:\d+(?:\|[^\]\n]*)?\]\]', '[[e:0]]', body)
            entries[row['id']] = Entry.objects.create(topic=topic, title=title, body_markdown=neutralized)
            created_entry_sources.add(row['id'])
    # Rewrite Obsidian links only after every imported entry has a local ID.
    by_title = {}
    for source_id, entry in entries.items():
        by_title.setdefault(source_titles[source_id].casefold(), entry.pk)
    for row in payload['entries']:
        entry = entries.get(row['id'])
        if not entry or row['id'] not in created_entry_sources:
            continue

        def remap(match):
            reference = match.group(1).strip()
            if reference.startswith(('e:', 't:')):
                parsed_reference = re.match(r'^([et]):(\d+)(?:\|(.*))?$', reference)
                if not parsed_reference:
                    return match.group(0)
                kind, source_id, label = parsed_reference.groups()
                source_id = int(source_id)
                target = entries.get(source_id) if kind == 'e' else topics.get(source_id)
                local_id = target.pk if target else 0
                suffix = f'|{label}' if label is not None else ''
                return f'[[{kind}:{local_id}{suffix}]]'
            local_id = by_title.get(reference.split('|', 1)[0].casefold())
            if not local_id:
                return match.group(0)
            suffix = '|' + reference.split('|', 1)[1] if '|' in reference else ''
            return f'[[e:{local_id}{suffix}]]'

        body = re.sub(r'\[\[([^\]\n]+)\]\]', remap, row['body_markdown'])
        if body != entry.body_markdown:
            entry.body_markdown = body
            entry.save(update_fields=['body_markdown'])
    counts['entries'] = len(entries)
    for row in payload['tags']:
        tags[row.get('slug') or row['name']] = _get_tag(owner, row)
    for row in payload['tag_assignments']:
        target = topics.get(row['object_id']) if row['kind'] == 'topic' else entries.get(row['object_id'])
        tag = tags.get(row['tag'])
        if target and tag:
            ContentTag.objects.get_or_create(tag=tag, content_type=ContentType.objects.get_for_model(target),
                                             object_id=target.pk, defaults={'source': row.get('source', 'manual'), 'status': 'accepted'})
    counts['tags'] = len(tags)
    for row in payload['versions']:
        entry = entries.get(row['entry_id'])
        if entry and not EntryVersion.objects.filter(entry=entry, revision=row['revision']).exists():
            EntryVersion.objects.create(entry=entry, revision=row['revision'], title=row['title'],
                                        body_markdown=row['body_markdown'], pinned=row.get('pinned', False))
    for row in payload['links']:
        source = entries.get(row['from_entry_id'])
        target_topic = topics.get(row.get('to_topic_id')) if row.get('to_topic_id') else None
        target_entry = entries.get(row.get('to_entry_id')) if row.get('to_entry_id') else None
        if source and (target_topic or target_entry):
            Link.objects.get_or_create(owner=owner, from_entry=source, to_topic=target_topic, to_entry=target_entry,
                                       defaults={'label': row.get('label', '')})
    for row in payload['collections']:
        parent = collections.get(row.get('parent_id'))
        existing = Collection.objects.filter(owner=owner, name=row['name'], parent=parent).first()
        if existing and strategy in {'skip', 'merge'}:
            collections[row['id']] = existing
        else:
            name = _unique_topic(owner, row['name'])[:120] if existing else row['name'][:120]
            collections[row['id']] = Collection.objects.create(owner=owner, name=name, parent=parent, position=row.get('position', 0))
    for row in payload['collection_items']:
        collection = collections.get(row['collection_id'])
        target = topics.get(row['object_id']) if row['kind'] == 'topic' else entries.get(row['object_id'])
        if collection and target:
            CollectionItem.objects.get_or_create(collection=collection, content_type=ContentType.objects.get_for_model(target),
                                                 object_id=target.pk, defaults={'position': row.get('position', 0)})
    for row in payload['bookmarks']:
        target = topics.get(row['object_id']) if row['kind'] == 'topic' else entries.get(row['object_id'])
        if target:
            Bookmark.objects.get_or_create(owner=owner, content_type=ContentType.objects.get_for_model(target), object_id=target.pk)
    for row in payload['decks']:
        existing = Deck.objects.filter(owner=owner, name=row['name']).first()
        if existing and strategy in {'skip', 'merge'}:
            decks[row['id']] = existing
        else:
            name = (row['name'][:100] + ' (imported)')[:120] if existing else row['name'][:120]
            decks[row['id']] = Deck.objects.create(owner=owner, name=name, topic=topics.get(row.get('topic_id')))
    for row in payload['cards']:
        deck = decks.get(row['deck_id'])
        duplicate = deck.cards.filter(front_md=row['front_md'], back_md=row['back_md']).exists() if deck else False
        if deck and not (duplicate and strategy in {'skip', 'merge'}):
            Card.objects.create(deck=deck, kind=row.get('kind') if row.get('kind') in Card.Kind.values else Card.Kind.BASIC,
                                front_md=row['front_md'], back_md=row['back_md'], source_entry=entries.get(row.get('source_entry_id')),
                                state=row.get('state') if row.get('state') in Card.State.values else Card.State.NEW,
                                suspended_from_state=row.get('suspended_from_state', ''), ease=row.get('ease', '2.50'),
                                interval_days=row.get('interval_days', 0), learning_step=row.get('learning_step', 0),
                                relearning=row.get('relearning', False), due_at=_parse_datetime(row.get('due_at')),
                                buried_until=_parse_datetime(row.get('buried_until')).date() if _parse_datetime(row.get('buried_until')) else None,
                                reps=row.get('reps', 0), lapses=row.get('lapses', 0),
                                last_reviewed_at=_parse_datetime(row.get('last_reviewed_at')))
    counts['decks'], counts['cards'] = len(decks), len(payload['cards'])
    for row in payload['goals']:
        if row.get('metric') in dict(Goal.METRICS) and row.get('period') in dict(Goal.PERIODS) and int(row.get('target', 0)) > 0:
            Goal.objects.create(user=owner, metric=row['metric'], target=row['target'], period=row['period'], active=row.get('active', True))
    counts['goals'] = len(payload['goals'])
    return counts
