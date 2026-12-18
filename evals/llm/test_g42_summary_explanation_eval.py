"""Recorded quality eval for grounding, coverage, and bounded summary length."""

import json
from pathlib import Path

import pytest

CORPUS = Path(__file__).with_name('g42_summary_explanation.json')


@pytest.fixture(scope='module')
def examples():
    return json.loads(CORPUS.read_text(encoding='utf-8'))


@pytest.mark.eval
def test_recorded_summary_meets_faithfulness_coverage_and_length_targets(examples):
    case = examples['summary']
    output = case['output'].casefold()
    facts = case['required_facts']
    coverage = sum(any(option.casefold() in output for option in fact) for fact in facts) / len(facts)
    faithfulness = 1 - sum(term in output for term in case['unsupported_terms']) / len(case['unsupported_terms'])
    assert coverage >= 0.9
    assert faithfulness >= 0.9
    assert len(output.split()) <= case['max_words']


@pytest.mark.eval
def test_recorded_explanation_covers_context_and_uses_plain_language(examples):
    case = examples['explanation']
    output = case['output'].casefold()
    facts = case['source_facts']
    coverage = sum(any(option.casefold() in output for option in fact) for fact in facts) / len(facts)
    reading_level_proxy = sum(term in output for term in case['plain_language_tokens']) / len(case['plain_language_tokens'])
    assert coverage >= 0.85
    assert reading_level_proxy >= 0.85
