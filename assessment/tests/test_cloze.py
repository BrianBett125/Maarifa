import pytest

from assessment.cloze import ClozeSyntaxError, parse_cloze


@pytest.mark.parametrize(
    ('source', 'expected'),
    [
        ('{{c1::mitochondria}} produce ATP.', [('[…] produce ATP.', 'mitochondria produce ATP.')]),
        (
            'Water is {{c1::H2O}} and {{c2::polar}}.',
            [
                ('Water is […] and polar.', 'Water is H2O and polar.'),
                ('Water is H2O and […].', 'Water is H2O and polar.'),
            ],
        ),
        (
            '{{c2::second}} then {{c1::first}} and {{c1::again}}.',
            [
                ('second then […] and […].', 'second then first and again.'),
                ('[…] then first and again.', 'second then first and again.'),
            ],
        ),
    ],
)
def test_cloze_parser_generates_deterministic_cards(source, expected):
    assert parse_cloze(source) == expected


@pytest.mark.parametrize(
    'source',
    [
        '',
        'No deletion here.',
        '{{c0::zero is invalid}}',
        '{{c1::}}',
        '{{c1::unclosed',
        '{{c1::outer {{c2::nested}}}}',
        '{{ c1::wrong syntax}}',
        '{{c1::answer::hint}}',
    ],
)
def test_cloze_parser_rejects_malformed_or_missing_markers(source):
    with pytest.raises(ClozeSyntaxError):
        parse_cloze(source)

