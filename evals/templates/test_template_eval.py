"""Corpus eval: each shipped system structure stays useful and renderable."""

import json
from pathlib import Path

import pytest

from core.config import render_markdown
from learning_logs.models import EntryTemplate

pytestmark = [pytest.mark.django_db, pytest.mark.eval]
CORPUS = Path(__file__).with_name('corpus') / 'system-templates.json'


def test_system_template_corpus_contains_its_learning_scaffold_and_sanitizes():
    examples = json.loads(CORPUS.read_text(encoding='utf-8'))
    rows = {
        row.name: row
        for row in EntryTemplate.objects.filter(is_system=True, locale='en')
    }
    assert set(rows) == {example['name'] for example in examples}
    for example in examples:
        body = rows[example['name']].body_markdown
        for phrase in example['contains']:
            assert phrase in body, f"{example['name']} lost {phrase!r}"
        html = render_markdown(body)
        assert html.strip()
        assert '<script' not in html.lower()
        assert 'onerror=' not in html.lower()
