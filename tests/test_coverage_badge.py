"""Gate tests for ``bin/update_coverage_badge.py``.

The badge is a committed artifact, so the script that produces it needs the same
coverage as any other code path: the colour thresholds, the rounding, and the
stale-check behaviour are all pinned here, and the committed file itself is
checked to be a valid shields.io endpoint document.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BADGE_PATH = PROJECT_ROOT / '.github' / 'badges' / 'coverage.json'


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        'update_coverage_badge', PROJECT_ROOT / 'bin' / 'update_coverage_badge.py'
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


script = _load_script()


@pytest.mark.parametrize(
    ('percent', 'color'),
    [
        (100.0, 'brightgreen'),
        (95.0, 'brightgreen'),
        (94.99, 'green'),
        (90.0, 'green'),
        (89.99, 'yellowgreen'),
        (80.0, 'yellowgreen'),
        (75.5, 'yellow'),
        (65.0, 'orange'),
        (59.9, 'red'),
        (0.0, 'red'),
    ],
)
def test_color_for_thresholds(percent, color):
    assert script.color_for(percent) == color


def test_badge_for_rounds_to_the_nearest_whole_percent():
    assert script.badge_for(95.66) == {
        'schemaVersion': 1,
        'label': 'coverage',
        'message': '96%',
        'color': 'brightgreen',
    }


def test_read_percent_reads_the_totals_block(tmp_path):
    report = tmp_path / 'cov.json'
    report.write_text(json.dumps({'totals': {'percent_covered': 88.25}}))

    assert script.read_percent(report) == 88.25


def test_display_path_never_raises_for_a_path_outside_the_repo(tmp_path):
    """A badge written outside the checkout must print, not crash.

    ``relative_to`` raises for a path that is not under ``REPO_ROOT``, which is
    exactly what ``--report`` and a monkeypatched ``BADGE_PATH`` produce.
    """
    assert script.display_path(script.BADGE_PATH) == '.github/badges/coverage.json'
    assert script.display_path(tmp_path / 'coverage.json') == str(
        tmp_path / 'coverage.json'
    )


def test_main_writes_the_badge_from_a_report(tmp_path, monkeypatch):
    report = tmp_path / 'cov.json'
    report.write_text(json.dumps({'totals': {'percent_covered': 91.4}}))
    badge = tmp_path / 'badges' / 'coverage.json'
    monkeypatch.setattr(script, 'BADGE_PATH', badge)

    assert script.main(['--report', str(report)]) == 0

    written = json.loads(badge.read_text(encoding='utf-8'))
    assert written['message'] == '91%'
    assert written['color'] == 'green'


def test_main_check_flags_a_stale_badge(tmp_path, monkeypatch, capsys):
    report = tmp_path / 'cov.json'
    report.write_text(json.dumps({'totals': {'percent_covered': 80.0}}))
    badge = tmp_path / 'coverage.json'
    badge.write_text('{"schemaVersion": 1, "message": "12%"}\n', encoding='utf-8')
    monkeypatch.setattr(script, 'BADGE_PATH', badge)

    assert script.main(['--report', str(report), '--check']) == 1
    assert 'stale' in capsys.readouterr().err


def test_main_check_passes_when_the_badge_is_current(tmp_path, monkeypatch):
    report = tmp_path / 'cov.json'
    report.write_text(json.dumps({'totals': {'percent_covered': 96.4}}))
    badge = tmp_path / 'coverage.json'
    badge.write_text(script.render(script.badge_for(96.4)), encoding='utf-8')
    monkeypatch.setattr(script, 'BADGE_PATH', badge)

    assert script.main(['--report', str(report), '--check']) == 0


def test_main_print_does_not_write(tmp_path, monkeypatch, capsys):
    report = tmp_path / 'cov.json'
    report.write_text(json.dumps({'totals': {'percent_covered': 99.0}}))
    badge = tmp_path / 'coverage.json'
    monkeypatch.setattr(script, 'BADGE_PATH', badge)

    assert script.main(['--report', str(report), '--print']) == 0

    assert not badge.exists()
    assert json.loads(capsys.readouterr().out)['message'] == '99%'


def test_committed_badge_is_a_valid_endpoint_document():
    document = json.loads(BADGE_PATH.read_text(encoding='utf-8'))

    assert document['schemaVersion'] == 1
    assert document['label'] == 'coverage'
    assert document['message'].endswith('%')
    assert document['color'] in {
        'brightgreen', 'green', 'yellowgreen', 'yellow', 'orange', 'red',
    }
