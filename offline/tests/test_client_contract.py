from pathlib import Path


def test_logout_clears_account_database_and_app_caches():
    script = Path(__file__).resolve().parents[2] / 'theme' / 'static' / 'theme' / 'js' / 'offline.js'
    source = script.read_text(encoding='utf-8')
    assert "const DB_PREFIX = 'maarifa-offline-v1-'" in source
    assert "indexedDB.deleteDatabase(name)" in source
    assert "postMessage('clear-all')" in source
    assert "await accountReady" in source


def test_offline_queue_never_persists_csrf_tokens():
    script = Path(__file__).resolve().parents[2] / 'theme' / 'static' / 'theme' / 'js' / 'offline.js'
    source = script.read_text(encoding='utf-8')
    assert "const payload = {" in source
    assert "body_markdown: String(data.get('body_markdown') || '')" in source
    assert "csrfmiddlewaretoken" not in source
    assert "X-CSRFToken" in source
