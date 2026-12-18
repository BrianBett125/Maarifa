"""Versioned JSON output schemas shipped with the gateway contract."""

import json
from functools import lru_cache
from pathlib import Path

from jsonschema import Draft202012Validator

CAPABILITIES = (
    'summarize', 'explain', 'categorize', 'recommend', 'quiz', 'cards',
    'gaps', 'objectives', 'embed',
)
SCHEMA_DIR = Path(__file__).resolve().parents[2] / 'contracts' / 'llm' / 'v1'


@lru_cache(maxsize=None)
def output_schema(capability):
    if capability not in CAPABILITIES:
        raise KeyError(capability)
    with (SCHEMA_DIR / f'{capability}.json').open(encoding='utf-8') as schema_file:
        schema = json.load(schema_file)
    Draft202012Validator.check_schema(schema)
    return schema


@lru_cache(maxsize=None)
def input_schema(capability):
    if capability not in CAPABILITIES:
        raise KeyError(capability)
    with (SCHEMA_DIR / f'{capability}.input.json').open(encoding='utf-8') as schema_file:
        schema = json.load(schema_file)
    Draft202012Validator.check_schema(schema)
    return schema


def validate_output(capability, output):
    """Raise ValueError when a provider response violates its contract."""
    Draft202012Validator(output_schema(capability)).validate(output)
    if capability == 'quiz':
        for question in output['questions']:
            choices = question.get('choices', [])
            if question['kind'] == 'mc' and (
                len(choices) < 2 or sum(choice['is_correct'] for choice in choices) != 1
            ):
                raise ValueError('Multiple-choice questions need exactly one correct choice.')
            if question['kind'] == 'open' and not question.get('model_answer', '').strip():
                raise ValueError('Open questions need a model answer.')
    return output
