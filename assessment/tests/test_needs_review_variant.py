from decimal import Decimal

import pytest

from assessment.needs_review import rank_needs_review


def row(object_id=1, **values):
    return {"kind": "topic", "object_id": object_id, "title": str(object_id), **values}


def test_no_evidence_and_undersampled_families_are_omitted():
    assert rank_needs_review([row(), row(2, quiz_answered=0, quiz_misses=0),
                              row(3, retention=.1, retention_samples=0)]) == []


def test_mixed_families_exact_reliability_adjusted_contributions():
    result = rank_needs_review([row(4, quiz_answered=2, quiz_misses=1,
                                   confidence=3, retention=.25, retention_samples=3)])[0]
    assert [r["family"] for r in result["reasons"]] == ["quiz_misses", "confidence", "retention"]
    assert [r["contribution"] for r in result["reasons"]] == pytest.approx([.2, .5, .45])
    assert result["severity"] == pytest.approx((.2 + .5 + .45) / 3)
    assert result["evidence_count"] == 3
    assert result["evidence_sample_count"] == 6


def test_zero_concern_is_valid_evidence():
    result = rank_needs_review([row(1, quiz_answered=5, quiz_misses=0,
                                   confidence=5, retention=1.0, retention_samples=5)])[0]
    assert result["severity"] == 0
    assert result["evidence_count"] == 3


@pytest.mark.parametrize("bad", [True, "3", 3.0, 2.5, -1])
def test_invalid_counts_and_coercible_values_are_ignored(bad):
    assert rank_needs_review([row(1, quiz_answered=bad, quiz_misses=0,
                                  retention=.5, retention_samples=bad)]) == []


def test_inconsistent_and_invalid_numeric_families_are_ignored():
    for retention in (float("nan"), float("inf"), -0.1, 1.1, "0.5"):
        result = rank_needs_review([row(1, quiz_answered=2, quiz_misses=3,
                                       confidence=6, retention=retention,
                                       retention_samples=3)])
        assert result == []


def test_invalid_identity_ignored_and_ties_sort_by_kind_then_integer_id():
    results = rank_needs_review([
        {"kind": "topic", "object_id": True, "confidence": 1},
        {"kind": "entry", "object_id": 9, "confidence": 3},
        {"kind": "topic", "object_id": 10, "confidence": 3},
        {"kind": "topic", "object_id": 2, "confidence": 3},
    ])
    assert [(r["kind"], r["object_id"]) for r in results] == [
        ("entry", 9), ("topic", 2), ("topic", 10)
    ]


def test_correlated_evidence_is_averaged_and_near_ties_keep_full_precision():
    results = rank_needs_review([
        row(1, confidence=3),
        row(2, confidence=3, retention=Decimal('0.5'), retention_samples=5),
        row(3, retention=Decimal('0.5000001'), retention_samples=5),
        row(4, retention=Decimal('0.5000002'), retention_samples=5),
    ])
    by_id = {item['object_id']: item['severity'] for item in results}
    assert by_id[1] == pytest.approx(0.5)
    assert by_id[2] == pytest.approx(0.5)  # a correlated family does not inflate risk
    assert by_id[3] > by_id[4]
    assert [item['object_id'] for item in results if item['object_id'] in {3, 4}] == [3, 4]


def test_non_string_kind_and_non_iterable_input_are_ignored():
    class StringLike:
        def __eq__(self, other):
            return other == 'topic'

        def __hash__(self):
            return hash('topic')

    assert rank_needs_review([{'kind': StringLike(), 'object_id': 1, 'confidence': 1}]) == []
    assert rank_needs_review(None) == []
