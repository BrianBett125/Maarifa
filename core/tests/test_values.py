"""Exhaustive gates for the pure setting-value coercion layer."""

import pytest

from core.values import ValueType, normalize, parse_text, setting_cache_key


@pytest.mark.parametrize(
    ('value', 'value_type'),
    [
        (1, ValueType.STR),
        (True, ValueType.INT),
        (1.5, ValueType.INT),
        ('1.5', ValueType.INT),
        (True, ValueType.FLOAT),
        ('not-a-number', ValueType.FLOAT),
        (object(), ValueType.FLOAT),
        ('sometimes', ValueType.BOOL),
        (object(), ValueType.JSON),
        (True, ValueType.DURATION),
        ('1fortnight', ValueType.DURATION),
        (1, ValueType.CRON),
        ('* * * *', ValueType.CRON),
        ('* * * * ?', ValueType.CRON),
        ('anything', 'unknown'),
    ],
)
def test_normalize_rejects_invalid_values(value, value_type):
    with pytest.raises(ValueError):
        normalize(value, value_type)


@pytest.mark.parametrize(
    ('value', 'value_type', 'expected'),
    [
        ('yes', ValueType.BOOL, True),
        ('-12', ValueType.INT, -12),
        ('2.5', ValueType.FLOAT, 2.5),
        ('500ms', ValueType.DURATION, 0.5),
        ('  */5 * * * *  ', ValueType.CRON, '*/5 * * * *'),
        (' {"enabled": true} ', ValueType.JSON, {'enabled': True}),
    ],
)
def test_parse_text_normalizes_supported_values(value, value_type, expected):
    assert parse_text(value, value_type) == expected


def test_parse_text_rejects_non_text_and_invalid_json():
    with pytest.raises(ValueError, match='entered as text'):
        parse_text(None, ValueType.STR)
    with pytest.raises(ValueError, match='invalid JSON'):
        parse_text('{', ValueType.JSON)


def test_string_values_keep_the_original_whitespace():
    assert parse_text('  keep spaces  ', ValueType.STR) == '  keep spaces  '


def test_boolean_and_numeric_duration_shortcuts():
    assert normalize(0, ValueType.BOOL) is False
    assert normalize('no', ValueType.BOOL) is False
    assert normalize(12, ValueType.DURATION) == 12


def test_setting_cache_key_distinguishes_global_and_scoped_rows():
    assert setting_cache_key('site.title', 'global', None) == (
        'core.config.setting:global:site.title'
    )
    assert setting_cache_key('site.title', 'user', 7) == (
        'core.config.setting:user:7:site.title'
    )
