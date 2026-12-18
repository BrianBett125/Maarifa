"""Deterministic SM-2-family scheduling policy."""

from dataclasses import dataclass
from decimal import Decimal, ROUND_CEILING


@dataclass(frozen=True)
class Schedule:
    state: str
    interval_days: int
    ease: Decimal
    learning_step: int
    lapses: int
    delay_minutes: int | None
    graduated: bool


def _ceil(value):
    return int(Decimal(str(value)).quantize(Decimal('1'), rounding=ROUND_CEILING))


def schedule(grade, card_state, settings):
    """Return next scheduling values without reading time, storage, or randomness.

    Settings are plain values from the user's resolved SRS configuration.
    ``lapse_penalty`` is an absolute ease decrement when a review is missed.
    """
    if grade not in {'again', 'hard', 'good', 'easy'}:
        raise ValueError('Unknown review grade.')
    steps = tuple(int(step) for step in settings['srs.intervals'])
    if not steps or any(step < 1 for step in steps):
        raise ValueError('Learning steps must be positive minutes.')
    ease = Decimal(str(settings['srs.starting_ease']))
    interval = 0
    step = 0
    lapses = 0
    if isinstance(card_state, dict):
        ease = Decimal(str(card_state.get('ease', ease)))
        interval = int(card_state.get('interval_days', 0))
        step = int(card_state.get('learning_step', 0))
        lapses = int(card_state.get('lapses', 0))
        state = card_state.get('state', 'new')
        if state == 'new':
            ease = Decimal(str(settings['srs.starting_ease']))
    else:
        state = str(card_state)
    if state not in SUPPORTED_STATES:
        raise ValueError('Unknown card state.')
    learning = state in {'new', 'learning'}
    relearning = state == 'relearning' or bool(
        isinstance(card_state, dict) and card_state.get('relearning')
    )
    max_days = max(1, int(settings['srs.max_interval_days']))
    graduate = max(1, int(settings['srs.graduating_interval_days']))
    if not Decimal('1.30') <= ease <= Decimal('5.00'):
        raise ValueError('Ease must be between 1.30 and 5.00.')
    if not Decimal('0') <= Decimal(str(settings['srs.lapse_penalty'])) <= Decimal('1'):
        raise ValueError('Lapse penalty must be between 0 and 1.')
    if step < 0 or step >= len(steps):
        raise ValueError('Learning step is outside the configured steps.')

    if learning or relearning:
        if grade == 'again':
            return Schedule('learning', interval, ease, 0, lapses + int(relearning), steps[0], False)
        if grade == 'hard':
            delay = _ceil(Decimal(steps[0] + steps[1]) / 2) if step == 0 and len(steps) > 1 else steps[min(step, len(steps)-1)]
            return Schedule('learning', interval, ease, step, lapses, max(1, delay), False)
        if grade == 'easy':
            days = min(max_days, max(graduate, _ceil(graduate * Decimal('1.3'))))
            return Schedule('review', days, min(Decimal('5'), ease + Decimal('0.15')), 0, lapses, None, True)
        if step + 1 < len(steps):
            return Schedule('learning', interval, ease, step + 1, lapses, steps[step + 1], False)
        return Schedule('review', min(max_days, graduate), ease, 0, lapses, None, True)

    if grade == 'again':
        penalty = Decimal(str(settings['srs.lapse_penalty']))
        return Schedule('learning', interval, max(Decimal('1.30'), ease - penalty), 0, lapses + 1, steps[0], False)
    if grade == 'hard':
        return Schedule('review', min(max_days, max(interval + 1, _ceil(interval * Decimal('1.2')))), max(Decimal('1.30'), ease - Decimal('0.15')), 0, lapses, None, True)
    if grade == 'good':
        return Schedule('review', min(max_days, max(1, _ceil(max(1, interval) * ease))), ease, 0, lapses, None, True)
    return Schedule('review', min(max_days, max(1, _ceil(max(1, interval) * ease * Decimal('1.3')))), min(Decimal('5'), ease + Decimal('0.15')), 0, lapses, None, True)


SRS_DEFAULTS = {
    'srs.intervals': [1, 10],
    'srs.starting_ease': 2.5,
    'srs.graduating_interval_days': 1,
    'srs.max_interval_days': 365,
    'srs.lapse_penalty': 0.2,
    'srs.daily_new_cards': 20,
    'srs.daily_review_cap': 200,
    'srs.catchup_threshold': 150,
}

SUPPORTED_STATES = frozenset({'new', 'learning', 'review', 'relearning'})
