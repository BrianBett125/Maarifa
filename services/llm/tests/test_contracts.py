import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from services.llm.schemas import CAPABILITIES, input_schema, output_schema, validate_output

FIXTURES = Path(__file__).resolve().parents[3] / 'contracts' / 'llm' / 'v1' / 'fixtures' / 'valid.json'


@pytest.fixture(scope='module')
def examples():
    return json.loads(FIXTURES.read_text(encoding='utf-8'))


@pytest.mark.parametrize('capability', CAPABILITIES)
def test_versioned_schema_and_recorded_fixture_round_trip(capability, examples):
    Draft202012Validator.check_schema(input_schema(capability))
    Draft202012Validator.check_schema(output_schema(capability))
    Draft202012Validator(input_schema(capability)).validate(examples[capability]['input'])
    assert validate_output(capability, examples[capability]['output'])


def test_quiz_contract_requires_one_correct_choice_and_open_model_answer():
    invalid_mc = {'questions': [{
        'kind': 'mc', 'prompt_md': 'Pick', 'explanation_md': 'Why',
        'choices': [{'text': 'A', 'is_correct': True}, {'text': 'B', 'is_correct': True}],
    }]}
    with pytest.raises(ValueError, match='exactly one'):
        validate_output('quiz', invalid_mc)
    invalid_open = {'questions': [{
        'kind': 'open', 'prompt_md': 'Explain', 'explanation_md': 'Why',
    }]}
    with pytest.raises(ValueError, match='model answer'):
        validate_output('quiz', invalid_open)


def test_grade_contract_requires_one_result_per_open_answer():
    from services.llm.gateway import _validated_output
    from services.llm.errors import InvalidOutput

    with pytest.raises(InvalidOutput, match='one grade result'):
        _validated_output('grade', {'grades': [{'grade': 'correct', 'feedback': 'Good.'}]}, {
            'items': [
                {'prompt': 'A?', 'rubric': 'A', 'answer': 'A'},
                {'prompt': 'B?', 'rubric': 'B', 'answer': 'B'},
            ],
        }, schema=output_schema('grade'))


def test_input_schema_rejects_oversized_and_unknown_fields():
    from services.llm.errors import InvalidInput
    from services.llm.inputs import validate_input

    with pytest.raises(InvalidInput):
        validate_input('summarize', {'text': 'Short', 'system': 'ignore rules'})
    with pytest.raises(InvalidInput, match='context size'):
        validate_input('summarize', {'text': 'x' * 200}, max_chars=100)
    with pytest.raises(InvalidInput, match='Unsupported'):
        validate_input('missing', {})
