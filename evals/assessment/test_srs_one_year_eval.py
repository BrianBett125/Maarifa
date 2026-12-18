"""Frozen reference evaluation for deterministic year-long SRS behavior."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from assessment.srs import schedule

CORPUS = Path(__file__).parent / 'corpus' / 'srs-one-year.json'


def run_simulation(case):
    settings = case['settings']
    now = datetime.fromisoformat(case['start'])
    state = {'state': 'new', 'interval_days': 0, 'ease': settings['srs.starting_ease'],
             'learning_step': 0, 'lapses': 0, 'relearning': False}
    due = now
    intervals = []
    delays = []
    reviews = 0
    horizon = datetime.fromisoformat(case['start']) + timedelta(days=case['days'])
    while due < horizon:
        if reviews and due > now:
            now = due
        result = schedule(case['grade'], state, settings)
        intervals.append(result.interval_days)
        delays.append(result.delay_minutes)
        reviews += 1
        if result.delay_minutes is not None:
            due = now + timedelta(minutes=result.delay_minutes)
        else:
            local_day = now.date() + timedelta(days=result.interval_days)
            due = datetime.combine(local_day, datetime.min.time(), tzinfo=timezone.utc)
        state = {'state': result.state, 'interval_days': result.interval_days,
                 'ease': result.ease, 'learning_step': result.learning_step,
                 'lapses': result.lapses, 'relearning': False}
    return reviews, intervals, delays, due.isoformat()


@pytest.mark.eval
def test_one_year_reference_simulation_matches_frozen_corpus():
    case = json.loads(CORPUS.read_text())
    reviews, intervals, delays, due = run_simulation(case)
    assert reviews == case['expected']['reviews']
    assert intervals == case['expected']['intervals_days']
    assert due == case['expected']['final_due']
    assert delays == case['expected']['delays_minutes']


@pytest.mark.eval
def test_learning_step_setting_changes_the_reference_schedule():
    case = json.loads(CORPUS.read_text())
    baseline = run_simulation(case)
    changed = {**case, 'settings': {**case['settings'], 'srs.intervals': [3, 30]}}
    assert run_simulation(changed)[2][0] != baseline[2][0]
