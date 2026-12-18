from decimal import Decimal

import pytest

from assessment.srs import SRS_DEFAULTS, schedule


def test_learning_steps_are_deterministic_and_configurable():
    state = {'state': 'new', 'ease': Decimal('2.50'), 'interval_days': 0, 'learning_step': 0, 'lapses': 0}
    assert schedule('good', state, SRS_DEFAULTS).delay_minutes == 10
    config = {**SRS_DEFAULTS, 'srs.intervals': [3, 30]}
    assert schedule('good', state, config).delay_minutes == 30
    assert schedule('easy', state, SRS_DEFAULTS).interval_days == 2


def test_hard_grade_supports_a_single_configured_learning_step():
    state = {'state': 'new', 'ease': Decimal('2.50'), 'interval_days': 0,
             'learning_step': 0, 'lapses': 0}
    config = {**SRS_DEFAULTS, 'srs.intervals': [15]}
    assert schedule('hard', state, config).delay_minutes == 15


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


@pytest.mark.parametrize('state', ['suspended', 'unknown', ''])
def test_unknown_card_state_rejected(state):
    with pytest.raises(ValueError, match='Unknown card state'):
        schedule('good', state, SRS_DEFAULTS)


@pytest.mark.parametrize(
    ('state', 'step', 'grade', 'next_state', 'interval', 'next_step', 'delay', 'lapses'),
    [
        ('new', 0, 'again', 'learning', 0, 0, 1, 0),
        ('new', 0, 'hard', 'learning', 0, 0, 6, 0),
        ('new', 0, 'good', 'learning', 0, 1, 10, 0),
        ('new', 0, 'easy', 'review', 2, 0, None, 0),
        ('learning', 0, 'again', 'learning', 0, 0, 1, 0),
        ('learning', 0, 'hard', 'learning', 0, 0, 6, 0),
        ('learning', 0, 'good', 'learning', 0, 1, 10, 0),
        ('learning', 0, 'easy', 'review', 2, 0, None, 0),
        ('learning', 1, 'again', 'learning', 0, 0, 1, 0),
        ('learning', 1, 'hard', 'learning', 0, 1, 10, 0),
        ('learning', 1, 'good', 'review', 1, 0, None, 0),
        ('learning', 1, 'easy', 'review', 2, 0, None, 0),
        ('review', 0, 'again', 'learning', 10, 0, 1, 1),
        ('review', 0, 'hard', 'review', 12, 0, None, 0),
        ('review', 0, 'good', 'review', 25, 0, None, 0),
        ('review', 0, 'easy', 'review', 33, 0, None, 0),
        ('relearning', 0, 'again', 'learning', 10, 0, 1, 2),
        ('relearning', 0, 'hard', 'learning', 10, 0, 6, 1),
        ('relearning', 0, 'good', 'learning', 10, 1, 10, 1),
        ('relearning', 0, 'easy', 'review', 2, 0, None, 1),
    ],
)
def test_every_grade_has_a_frozen_transition_for_each_scheduler_state(
    state, step, grade, next_state, interval, next_step, delay, lapses,
):
    result = schedule(grade, {
        'state': state,
        'interval_days': 10 if state in {'review', 'relearning'} else 0,
        'ease': Decimal('2.50'),
        'learning_step': step,
        'lapses': 1 if state == 'relearning' else 0,
        'relearning': state == 'relearning',
    }, SRS_DEFAULTS)
    assert (result.state, result.interval_days, result.learning_step,
            result.delay_minutes, result.lapses) == (
                next_state, interval, next_step, delay, lapses
            )


def test_transition_table_covers_learning_grades_and_invalid_configuration():
    state = {'state': 'learning', 'ease': Decimal('2.50'), 'interval_days': 0, 'learning_step': 0, 'lapses': 0}
    assert schedule('again', state, SRS_DEFAULTS).learning_step == 0
    assert schedule('hard', state, SRS_DEFAULTS).delay_minutes == 6
    assert schedule('easy', state, SRS_DEFAULTS).state == 'review'
    second = {**state, 'learning_step': 1}
    assert schedule('good', second, SRS_DEFAULTS).state == 'review'
    with pytest.raises(ValueError, match='[Ee]ase'):
        schedule('good', {**state, 'ease': Decimal('1.0')}, SRS_DEFAULTS)
