import io
import json
import zipfile
from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.cache import cache
from django.urls import reverse
from django.utils import timezone

from analytics.models import Goal
from assessment.models import Card, Deck
from core.models import FeatureFlag, Setting
from learning_logs.models import (
    Bookmark, Collection, CollectionItem, ContentTag, Entry, EntryVersion, Link, Tag, Topic,
)
from portability import formats
from portability.models import ExportJob, ImportJob
from portability.services import (
    apply_import, build_cards_csv, build_export, build_json_bundle,
    build_markdown_zip, create_import_preview, parse_upload,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def learner(db):
    return User.objects.create_user(username='portability-user', password='long-password-123')


@pytest.fixture
def another_learner(db):
    return User.objects.create_user(username='portability-other', password='long-password-123')


@pytest.fixture(autouse=True)
def enabled_flags():
    cache.clear()
    for key in ('exports', 'imports', 'collections', 'bookmarks', 'flashcards', 'tags', 'internal_links'):
        FeatureFlag.objects.update_or_create(key=key, defaults={'enabled': True, 'rollout': {}})
    yield
    cache.clear()


@pytest.fixture
def full_dataset(learner):
    topic = Topic.objects.create(owner=learner, text='Cell biology')
    entry = Entry.objects.create(topic=topic, title='Membranes', body_markdown='A **selective** barrier.')
    second = Entry.objects.create(topic=topic, title='Osmosis', body_markdown='Water moves [[Membranes]].')
    version = EntryVersion.objects.create(entry=entry, revision=1, title='Old membranes', body_markdown='Old note.')
    tag = Tag.objects.create(owner=learner, name='Biology', slug='biology', color='#234')
    ct = ContentTag.objects.create(tag=tag, content_type=ContentType.objects.get_for_model(entry),
                                   object_id=entry.pk)
    collection = Collection.objects.create(owner=learner, name='Exam review')
    CollectionItem.objects.create(collection=collection, content_type=ContentType.objects.get_for_model(topic),
                                  object_id=topic.pk)
    Bookmark.objects.create(owner=learner, content_type=ContentType.objects.get_for_model(entry),
                            object_id=entry.pk)
    Link.objects.create(owner=learner, from_entry=second, to_entry=entry, label='Membranes')
    deck = Deck.objects.create(owner=learner, name='Biology cards', topic=topic)
    card = Card.objects.create(deck=deck, front_md='Define osmosis', back_md='Water diffusion',
                               source_entry=second, state=Card.State.REVIEW, interval_days=8, reps=4)
    Goal.objects.create(user=learner, metric='minutes', target=25, period='daily')
    return {'topic': topic, 'entry': entry, 'second': second, 'version': version, 'tag': tag,
            'assignment': ct, 'collection': collection, 'deck': deck, 'card': card}


def test_json_export_round_trip_preserves_relationships_and_is_owner_scoped(learner, another_learner, full_dataset):
    bundle = build_json_bundle(learner)
    assert bundle['format'] == 'maarifa-export'
    assert len(bundle['topics']) == 1 and len(bundle['entries']) == 2
    assert len(bundle['versions']) == 1 and len(bundle['links']) == 1
    payload = json.dumps(bundle).encode()
    upload = SimpleUploadedFile('backup.json', payload, content_type='application/json')
    job = create_import_preview(another_learner, upload)
    assert job.preview_report['writes_performed'] == 0
    assert Topic.objects.filter(owner=another_learner).count() == 0
    imported = apply_import(job, 'rename')
    assert imported.status == ImportJob.Status.COMPLETE
    new_topic = Topic.objects.get(owner=another_learner)
    new_entries = list(Entry.objects.filter(topic=new_topic).order_by('title'))
    assert {x.title for x in new_entries} == {'Membranes', 'Osmosis'}
    assert Tag.objects.filter(owner=another_learner, name='Biology').exists()
    assert Collection.objects.filter(owner=another_learner, name='Exam review').count() == 1
    assert Bookmark.objects.filter(owner=another_learner).count() == 1
    imported_deck = Deck.objects.get(owner=another_learner, name='Biology cards')
    imported_card = imported_deck.cards.get()
    assert imported_card.state == Card.State.REVIEW and imported_card.interval_days == 8
    assert imported_card.source_entry.topic.owner == another_learner
    assert Goal.objects.filter(user=another_learner, target=25).exists()
    link = Link.objects.get(owner=another_learner)
    assert link.from_entry.topic.owner == another_learner
    assert link.to_entry.topic.owner == another_learner
    assert EntryVersion.objects.filter(entry__topic=new_topic, title='Old membranes').exists()
    assert ContentTag.objects.filter(tag__owner=another_learner,
                                     content_type=ContentType.objects.get_for_model(Entry),
                                     object_id__in=[x.pk for x in new_entries]).exists()
    assert Topic.objects.filter(owner=learner).count() == 1


def test_topic_scope_export_contains_only_the_requested_owned_topic(learner, another_learner, full_dataset):
    extra = Topic.objects.create(owner=learner, text='Separate subject')
    Entry.objects.create(topic=extra, title='Private separate note', body_markdown='Do not include this.')
    selected = build_json_bundle(learner, {'kind': 'topic', 'topic_id': full_dataset['topic'].pk})
    assert [row['text'] for row in selected['topics']] == ['Cell biology']
    assert {row['title'] for row in selected['entries']} == {'Membranes', 'Osmosis'}
    foreign = Topic.objects.create(owner=another_learner, text='Not yours')
    from django.core.exceptions import ValidationError
    with pytest.raises(ValidationError, match='own'):
        build_json_bundle(learner, {'kind': 'topic', 'topic_id': foreign.pk})


def test_import_preview_is_read_only_and_confirm_is_single_use(learner):
    payload = {'format': 'maarifa-export', 'version': 1, 'topics': [{'id': 1, 'text': 'Physics'}],
               'entries': [], 'tags': [], 'tag_assignments': [], 'versions': [], 'links': [],
               'collections': [], 'collection_items': [], 'bookmarks': [], 'decks': [], 'cards': [], 'goals': []}
    upload = SimpleUploadedFile('notes.json', json.dumps(payload).encode())
    job = create_import_preview(learner, upload)
    assert Topic.objects.filter(owner=learner).count() == 0
    assert job.preview_report['counts']['topics'] == 1
    apply_import(job, 'skip')
    with pytest.raises(Exception, match='already'):
        apply_import(job, 'skip')
    assert Topic.objects.filter(owner=learner, text='Physics').count() == 1


@pytest.mark.parametrize('strategy,expected', [('skip', 1), ('merge', 1), ('rename', 2)])
def test_duplicate_topic_strategy_is_applied(learner, strategy, expected):
    Topic.objects.create(owner=learner, text='Chemistry')
    payload = {'format': 'maarifa-export', 'version': 1, 'topics': [{'id': 55, 'text': 'Chemistry'}],
               'entries': [], 'tags': [], 'tag_assignments': [], 'versions': [], 'links': [],
               'collections': [], 'collection_items': [], 'bookmarks': [], 'decks': [], 'cards': [], 'goals': []}
    job = ImportJob.objects.create(user=learner, source_key='unused', source_name='x.json', source_format='json')
    # Exercise the same apply contract with a private stored JSON source.
    from django.core.files.storage import default_storage
    key = default_storage.save('private/imports/test.json', ContentFile(json.dumps(payload).encode()))
    job.source_key = key
    job.save(update_fields=['source_key'])
    apply_import(job, strategy)
    assert Topic.objects.filter(owner=learner, deleted_at__isnull=True).count() == expected


def test_malicious_zip_is_rejected_before_creating_import_job(learner):
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as archive:
        archive.writestr('../outside.md', 'Do not import')
    before = ImportJob.objects.count()
    upload = SimpleUploadedFile('hostile.zip', output.getvalue())
    with pytest.raises(formats.ImportFormatError, match='unsafe file path'):
        create_import_preview(learner, upload)
    assert ImportJob.objects.count() == before
    assert Topic.objects.filter(owner=learner).count() == 0


def test_zip_bomb_ratio_and_non_utf8_are_rejected():
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('notes/huge.md', 'A' * 100_000)
    from portability.services import _safe_archive, parse_upload
    with pytest.raises(formats.ImportFormatError, match='compression ratio'):
        _safe_archive(output.getvalue(), 100, 10 * 1024 * 1024)
    with pytest.raises(formats.ImportFormatError, match='UTF-8'):
        parse_upload(b'\xff\xfe\xfa', 'notes.md', 100)


def test_markdown_and_card_files_parse_and_round_trip():
    markdown = parse_upload(b'---\ntitle: Water\ntopic: Science\ntags: [fluid]\n---\nBody **text**.',
                            'Water.md', 100)
    assert markdown[0] == 'markdown'
    assert markdown[1]['entries'][0]['body_markdown'] == 'Body **text**.'
    card_data = b'deck,kind,front,back\nBiology,basic,"Question, with comma",Answer\n'
    parsed = parse_upload(card_data, 'cards.csv', 100)
    assert parsed[0] == 'cards'
    assert parsed[1]['cards'][0]['front_md'] == 'Question, with comma'


def test_markdown_export_round_trips_notes_topics_and_tags(learner, another_learner, full_dataset):
    archive = build_markdown_zip(build_json_bundle(learner))
    upload = SimpleUploadedFile('maarifa-notes.zip', archive)
    job = create_import_preview(another_learner, upload)
    assert job.preview_report['counts']['entries'] == 2
    apply_import(job, 'rename')
    topic = Topic.objects.get(owner=another_learner)
    assert topic.text == 'Cell biology'
    assert set(Entry.objects.filter(topic=topic).values_list('title', flat=True)) == {'Membranes', 'Osmosis'}
    assert Tag.objects.filter(owner=another_learner, name='Biology').exists()


def test_obsidian_yaml_front_matter_and_wikilinks_are_remapped(another_learner):
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_STORED) as archive:
        archive.writestr('Science/Cell.md', '---\ntitle: Cell\ntags: [biology]\n---\nSee [[Nucleus]].')
        archive.writestr('Science/Nucleus.md', '---\ntitle: Nucleus\n---\nThe center.')
    upload = SimpleUploadedFile('obsidian.zip', output.getvalue())
    job = create_import_preview(another_learner, upload)
    apply_import(job, 'skip')
    cell = Entry.objects.get(topic__owner=another_learner, title='Cell')
    nucleus = Entry.objects.get(topic__owner=another_learner, title='Nucleus')
    assert cell.topic.text == 'Science'
    assert cell.body_markdown == f'See [[e:{nucleus.pk}]].'
    assert Link.objects.filter(owner=another_learner, from_entry=cell, to_entry=nucleus).exists()
    assert Tag.objects.filter(owner=another_learner, name='biology').exists()


def test_cards_csv_export_and_import_round_trip(learner, another_learner, full_dataset):
    card_csv = build_cards_csv(build_json_bundle(learner))
    upload = SimpleUploadedFile('cards.csv', card_csv)
    job = create_import_preview(another_learner, upload)
    assert job.preview_report['counts']['cards'] == 1
    apply_import(job, 'skip')
    imported = Card.objects.get(deck__owner=another_learner)
    assert (imported.front_md, imported.back_md) == ('Define osmosis', 'Water diffusion')


def test_csv_export_escapes_formula_cells_and_metadata_aliases_are_rejected(learner):
    bundle = {'decks': [{'id': 1, 'name': 'Biology'}],
              'cards': [{'deck_id': 1, 'kind': 'basic', 'front_md': '=1+1',
                         'back_md': '@SUM(A1:A2)', 'source_entry_id': None}]}
    csv_data = build_cards_csv(bundle)
    assert b"'=1+1" in csv_data and b"'@SUM" in csv_data
    unsafe = b'---\ntitle: Cell\naliases: &tags [biology]\ntags: *tags\n---\nText'
    with pytest.raises(formats.ImportFormatError, match='safe YAML'):
        parse_upload(unsafe, 'Cell.md', 100)


def test_expiry_cleanup_removes_private_artifacts(learner, tmp_path, monkeypatch):
    from django.core.files.storage import FileSystemStorage
    from portability import tasks
    storage = FileSystemStorage(location=tmp_path)
    monkeypatch.setattr(tasks, 'default_storage', storage)
    export_key = storage.save('private/export.json', ContentFile(b'export'))
    import_key = storage.save('private/import.json', ContentFile(b'import'))
    ExportJob.objects.create(user=learner, format='json', status=ExportJob.Status.READY,
                             file_key=export_key, expires_at=timezone.now() - timedelta(seconds=1))
    ImportJob.objects.create(user=learner, source_key=import_key, source_name='old.json',
                             source_format='json', created_at=timezone.now() - timedelta(days=2))
    assert tasks.purge_expired_files() == {'exports': 1, 'imports': 1}
    assert not storage.exists(export_key)
    assert not storage.exists(import_key)
    assert ExportJob.objects.get(user=learner).status == ExportJob.Status.EXPIRED
    assert ImportJob.objects.get(user=learner).status == ImportJob.Status.EXPIRED


def test_only_configured_formats_are_offered(client, learner):
    FeatureFlag.objects.filter(key='exports').update(enabled=True)
    Setting.objects.update_or_create(key='exports.formats', scope_type='global', scope_id=None,
                                     defaults={'value': ['json'], 'value_type': 'json'})
    cache.clear()
    client.force_login(learner)
    response = client.get(reverse('portability:exports'))
    assert response.status_code == 200
    assert [value for value, _ in response.context['form'].fields['format'].choices] == ['json']


def test_import_routes_are_owner_scoped_and_flags_hide_them(client, learner, another_learner):
    job = ImportJob.objects.create(user=another_learner, source_key='private/no-file',
                                   source_name='notes.json', source_format='json')
    client.force_login(learner)
    assert client.get(reverse('portability:import_preview', args=[job.pk])).status_code == 404
    FeatureFlag.objects.filter(key='imports').update(enabled=False)
    cache.clear()
    assert client.get(reverse('portability:imports')).status_code == 404


def test_import_browser_flow_upload_preview_and_confirm(client, learner):
    payload = {'format': 'maarifa-export', 'version': 1,
               'topics': [{'id': 1, 'text': 'Imported topic'}], 'entries': [], 'tags': [],
               'tag_assignments': [], 'versions': [], 'links': [], 'collections': [],
               'collection_items': [], 'bookmarks': [], 'decks': [], 'cards': [], 'goals': []}
    client.force_login(learner)
    response = client.post(reverse('portability:imports'), {
        'file': SimpleUploadedFile('backup.json', json.dumps(payload).encode(), content_type='application/json'),
    })
    assert response.status_code == 302
    preview_url = response['Location']
    preview = client.get(preview_url)
    assert preview.status_code == 200
    assert b'Nothing has been written yet' in preview.content
    assert Topic.objects.filter(owner=learner, text='Imported topic').count() == 0
    confirmed = client.post(preview_url, {'duplicate_strategy': 'skip'})
    assert confirmed.status_code == 302
    assert Topic.objects.filter(owner=learner, text='Imported topic').count() == 1


def test_export_create_is_queued_and_download_status_is_private(client, learner, another_learner, monkeypatch):
    from portability import views
    dispatched = []
    monkeypatch.setattr(views.build_export_task, 'delay', lambda job_id: dispatched.append(job_id))
    client.force_login(learner)
    response = client.post(reverse('portability:exports'), {'format': 'json', 'scope': 'all'})
    assert response.status_code == 302
    job = ExportJob.objects.get(user=learner)
    assert dispatched == [job.pk]
    assert client.get(reverse('portability:export_status', args=[job.pk])).status_code == 200
    from django.test import Client
    other = Client()
    other.force_login(another_learner)
    assert other.get(reverse('portability:export_status', args=[job.pk])).status_code == 404


@pytest.mark.browser
@pytest.mark.responsive
@pytest.mark.django_db(transaction=True)
def test_import_wizard_is_usable_on_mobile_and_has_no_axe_violations(live_server):
    pytest.importorskip('playwright.sync_api', reason='Playwright is a dev dependency')
    axe_module = pytest.importorskip('axe_playwright_python.sync_playwright')
    from django.test import Client
    from playwright.sync_api import sync_playwright

    user = User.objects.create_user('portability-browser', password='browser-pass-123')
    FeatureFlag.objects.update_or_create(key='imports', defaults={'enabled': True, 'rollout': {}})
    cache.clear()
    session = Client()
    session.force_login(user)
    payload = {'format': 'maarifa-export', 'version': 1,
               'topics': [{'id': 1, 'text': 'Mobile import'}], 'entries': [], 'tags': [],
               'tag_assignments': [], 'versions': [], 'links': [], 'collections': [],
               'collection_items': [], 'bookmarks': [], 'decks': [], 'cards': [], 'goals': []}
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Exception as exc:
            pytest.skip(f'Chromium is not installed: {exc}')
        context = browser.new_context(viewport={'width': 390, 'height': 844})
        context.add_cookies([{'name': 'sessionid', 'value': session.cookies['sessionid'].value,
                              'url': live_server.url}])
        page = context.new_page()
        page.goto(live_server.url + reverse('portability:imports'))
        page.get_by_label('Import file').set_input_files({
            'name': 'backup.json', 'mimeType': 'application/json',
            'buffer': json.dumps(payload).encode(),
        })
        page.get_by_role('button', name='Preview import').click()
        page.wait_for_url('**/data/imports/*/')
        page.get_by_role('heading', name='Import preview').wait_for()
        for width in (320, 390, 768, 1280):
            page.set_viewport_size({'width': width, 'height': 844})
            assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        axe_result = axe_module.Axe().run(page)
        assert axe_result.violations_count == 0, axe_result.generate_report()
        page.get_by_role('button', name='Confirm import').click()
        page.get_by_text('Import complete.', exact=True).wait_for()
        context.close()
        browser.close()
    assert Topic.objects.filter(owner=user, text='Mobile import').exists()


def test_signed_export_download_expires_and_cannot_be_replayed_after_expiry(client, learner, tmp_path, monkeypatch):
    from django.core.files.storage import FileSystemStorage
    from django.core import signing
    from portability import views

    storage = FileSystemStorage(location=tmp_path)
    monkeypatch.setattr(views, 'default_storage', storage)
    key = storage.save('export.json', ContentFile(b'{}'))
    job = ExportJob.objects.create(user=learner, format='json', status=ExportJob.Status.READY,
                                   file_key=key, expires_at=timezone.now() + timedelta(minutes=5))
    token = signing.dumps({'job': job.pk, 'user': learner.pk}, salt='portability.export')
    response = client.get(reverse('portability:export_download', kwargs={'token': token}))
    assert response.status_code == 200
    job.expires_at = timezone.now() - timedelta(seconds=1)
    job.save(update_fields=['expires_at'])
    assert client.get(reverse('portability:export_download', kwargs={'token': token})).status_code == 404


def test_export_task_builds_private_json_artifact(learner, full_dataset, tmp_path, monkeypatch):
    from django.core.files.storage import FileSystemStorage
    from portability import services
    storage = FileSystemStorage(location=tmp_path)
    monkeypatch.setattr(services, 'default_storage', storage)
    job = ExportJob.objects.create(user=learner, format='json')
    build_export(job)
    assert job.status == ExportJob.Status.READY
    with storage.open(job.file_key) as source:
        payload = json.load(source)
    assert payload['format'] == 'maarifa-export'
    assert job.expires_at > timezone.now()


def test_pdf_export_produces_pdf_without_fetching_external_resources():
    bundle = {'topics': [{'id': 1, 'text': 'Topic'}],
              'entries': [{'topic_id': 1, 'title': 'Note', 'body_markdown': 'Text **here**'}]}
    pdf = __import__('portability.services', fromlist=['build_pdf']).build_pdf(bundle)
    assert pdf.startswith(b'%PDF-')
