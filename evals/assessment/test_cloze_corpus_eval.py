import json
from pathlib import Path

import pytest

from assessment.cloze import parse_cloze

pytestmark = pytest.mark.eval


def test_cloze_parser_matches_frozen_corpus():
    corpus_path = Path(__file__).with_name('cloze_corpus.json')
    cases = json.loads(corpus_path.read_text(encoding='utf-8'))

    for case in cases:
        assert parse_cloze(case['source']) == [tuple(card) for card in case['cards']], case['name']
