"""Offline contract quality checks; no paid model result is implied."""

import json
from pathlib import Path

CORPUS = Path(__file__).with_name('g43_suggestions_assessment.json')


def test_recorded_g43_quality_fixtures_meet_contract_thresholds():
    cases = json.loads(CORPUS.read_text(encoding='utf-8'))
    true_positive = false_positive = false_negative = 0
    for row in cases['tagging']:
        expected, predicted = set(row['expected']), set(row['predicted'])
        true_positive += len(expected & predicted)
        false_positive += len(predicted - expected)
        false_negative += len(expected - predicted)
    precision = true_positive / (true_positive + false_positive)
    recall = true_positive / (true_positive + false_negative)
    tag_f1 = 2 * precision * recall / (precision + recall)
    assert tag_f1 >= 0.8

    valid_keys = sum(
        sum(choice['correct'] for choice in row['choices']) == 1
        and len(row['choices']) >= 2
        for row in cases['quiz_keys']
    )
    assert valid_keys / len(cases['quiz_keys']) >= 0.95

    agreement = sum(
        row['expected'] == row['predicted'] for row in cases['open_grades']
    ) / len(cases['open_grades'])
    assert agreement >= 0.8
