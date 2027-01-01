"""Browser acceptance for IndexedDB offline edits (no server database needed)."""
import pytest
from pathlib import Path

pytestmark = pytest.mark.browser


@pytest.mark.django_db(transaction=True)
def test_real_worker_serves_the_cached_shell_with_private_snapshots(
    live_server,
):
    pytest.importorskip('playwright.sync_api', reason='Playwright is a dev dependency')
    from playwright.sync_api import sync_playwright
    from django.contrib.auth import get_user_model
    from django.conf import settings
    from django.core.cache import cache
    from django.test import Client
    from django.urls import reverse
    from core.models import FeatureFlag
    from core.rbac import assign_owner_role
    from learning_logs.models import Entry, Topic

    user = get_user_model().objects.create_user(username='offline-browser-learner')
    assign_owner_role(user)
    for key in ('pwa', 'offline_mode'):
        FeatureFlag.objects.update_or_create(key=key, defaults={'enabled': True, 'rollout': {}})
    cache.clear()
    topic = Topic.objects.create(owner=user, text='Offline topic')
    entry = Entry.objects.create(topic=topic, title='Saved offline', body_markdown='A private cached note.')
    client = Client()
    client.force_login(user)
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Exception as error:
            pytest.skip(f'Chromium is not installed: {error}')
        context = browser.new_context()
        context.add_cookies([{
            'name': settings.SESSION_COOKIE_NAME,
            'value': client.cookies[settings.SESSION_COOKIE_NAME].value,
            'url': live_server.url,
        }])
        page = context.new_page()
        page.goto(f'{live_server.url}{reverse("learning_logs:topic", args=[topic.pk])}')
        page.locator(f'[data-entry-id="{entry.pk}"]').wait_for()
        scope = page.evaluate("""async () => {
          const registration = await navigator.serviceWorker.ready;
          return registration.scope;
        }""")
        assert scope == f'{live_server.url}/'
        page.wait_for_function(f"""async () => {{
          const request = indexedDB.open('maarifa-offline-v1-{user.pk}', 1);
          const db = await new Promise((resolve, reject) => {{ request.onsuccess = () => resolve(request.result); request.onerror = () => reject(request.error); }});
          const result = await new Promise((resolve, reject) => {{
            const get = db.transaction('records').objectStore('records').get({entry.pk});
            get.onsuccess = () => resolve(get.result); get.onerror = () => reject(get.error);
          }});
          db.close();
          return Boolean(result);
        }}""")
        context.set_offline(True)
        page.goto(f'{live_server.url}/offline/')
        page.get_by_role('heading', name='Offline workspace').wait_for()
        contents = page.locator('[data-offline-entries]').inner_text()
        assert 'Saved offline' in contents
        assert 'A private cached note.' in contents
        context.close()
        browser.close()


def test_offline_editor_queues_and_retains_private_entry(page):
    from theme.tests.conftest import _serve_theme_page

    html = '''<!doctype html><html data-offline-enabled="true" data-user-key="learner-1" data-data-light="true">
      <body><article data-offline-entry data-entry-id="7" data-entry-title="Saved note" data-entry-body="cached body" data-entry-version="2"></article>
      <form data-offline-form data-offline-kind="edit" data-entry-id="7" data-base-version="2">
      <input name="title" value="Offline title"><textarea name="body_markdown">Offline body</textarea>
          <input name="version" value="2"><button>Save</button><p data-offline-form-status></p></form>
          <form action="/" data-clear-drafts><button>Log out</button></form></body></html>'''
    _serve_theme_page(page, html)
    page.evaluate("Object.defineProperty(navigator, 'onLine', {configurable:true, value:false})")
    source = (Path(__file__).resolve().parents[1] / 'static' / 'theme' / 'js' / 'offline.js').read_text()
    page.add_script_tag(content=source, type='module')
    page.get_by_role('button', name='Save').click()
    page.wait_for_function("() => document.querySelector('[data-offline-form-status]').textContent.trim() !== ''", timeout=5000)
    assert page.locator('[data-offline-form-status]').text_content() == 'Saved on this device. Waiting to sync.'
    queued = page.evaluate("""async () => {
      const db = await new Promise((resolve, reject) => {
        const request = indexedDB.open('maarifa-offline-v1-learner-1', 1);
        request.onsuccess = () => resolve(request.result); request.onerror = () => reject(request.error);
      });
      return await new Promise((resolve, reject) => {
        const request = db.transaction('operations').objectStore('operations').getAll();
        request.onsuccess = () => { const result = request.result; db.close(); resolve(result); };
        request.onerror = () => { db.close(); reject(request.error); };
      });
    }""")
    assert len(queued) == 1
    assert queued[0]['payload']['kind'] == 'edit'
    assert queued[0]['payload']['body_markdown'] == 'Offline body'
    page.reload()
    page.add_script_tag(content=source, type='module')
    cached = page.evaluate("""async () => new Promise((resolve, reject) => {
      const request = indexedDB.open('maarifa-offline-v1-learner-1', 1);
      request.onsuccess = () => { const get = request.result.transaction('records').objectStore('records').get(7);
        get.onsuccess = () => resolve(get.result); get.onerror = () => reject(get.error); };
      request.onerror = () => reject(request.error);
    })""")
    assert cached['title'] == 'Saved note'
    assert cached['body_markdown'] == 'cached body'
    other_tab = page.context.new_page()
    _serve_theme_page(other_tab, html)
    other_tab.evaluate("""async () => {
      const request = indexedDB.open('maarifa-offline-v1-learner-1', 1);
      await new Promise((resolve, reject) => { request.onsuccess = resolve; request.onerror = () => reject(request.error); });
      window.offlineDatabase = request.result;
      window.offlineDatabase.onversionchange = () => { window.offlineDatabase.close(); window.databaseClosedForLogout = true; };
    }""")
    page.locator('[data-clear-drafts] button').click()
    page.wait_for_function("() => indexedDB.databases().then(dbs => !dbs.some(db => db.name === 'maarifa-offline-v1-learner-1'))")
    assert other_tab.evaluate('window.databaseClosedForLogout') is True
    other_tab.close()
