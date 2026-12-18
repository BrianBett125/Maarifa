from decimal import Decimal

import pytest

from assessment.srs import SRS_DEFAULTS, schedule


def test_learning_steps_are_deterministic_and_configurable():
    state = {'state': 'new', 'ease': Decimal('2.50'), 'interval_days': 0, 'learning_step': 0, 'lapses': 0}
    assert schedule('good', state, SRS_DEFAULTS).delay_minutes == 10
    config = {**SRS_DEFAULTS, 'srs.intervals': [3, 30]}
    assert schedule('good', state, config).delay_minutes == 30
    assert schedule('easy', state, SRS_DEFAULTS).interval_days == 2


@pytest.mark.parametrize(('grade', 'expected_interval'), [('hard', 12), ('good', 25), ('easy', 33)])
def test_review_grades_apply_bounded_sm2_intervals(grade, expected_interval):
    state = {'state': 'review', 'ease': Decimal('2.50'), 'interval_days': 10, 'learning_step': 0, 'lapses': 0}
    assert schedule(grade, state, SRS_DEFAULTS).interval_days == expected_interval


def test_again_lapses_and_respects_minimum_ease():
    state = {'state': 'review', 'ease': Decimal('1.35'), 'interval_days': 10, 'learning_step': 0, 'lapses': 2}
    result = schedule('again', state, SRS_DEFAULTS)
    assert (result.state, result.delay_minutes, result.lapses, result.ease) == ('learning', 1, 3, Decimal('1.30'))


def test_unknown_grade_rejected():
    with pytest.raises(ValueError):
        schedule('skip', 'new', SRS_DEFAULTS)


def test_transition_table_covers_learning_grades_and_invalid_configuration():
    state = {'state': 'learning', 'ease': Decimal('2.50'), 'interval_days': 0, 'learning_step': 0, 'lapses': 0}
    assert schedule('again', state, SRS_DEFAULTS).learning_step == 0
    assert schedule('hard', state, SRS_DEFAULTS).delay_minutes == 6
    assert schedule('easy', state, SRS_DEFAULTS).state == 'review'
    second = {**state, 'learning_step': 1}
    assert schedule('good', second, SRS_DEFAULTS).state == 'review'
    with pytest.raises(ValueError, match='[Ee]ase'):
        schedule('good', {**state, 'ease': Decimal('1.0')}, SRS_DEFAULTS)
