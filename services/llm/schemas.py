"""Versioned JSON output schemas shipped with the gateway contract."""

import json
from copy import deepcopy
from functools import lru_cache
from pathlib import Path

from jsonschema import Draft202012Validator

CAPABILITIES = (
    'summarize', 'explain', 'categorize', 'recommend', 'quiz', 'cards',
    'gaps', 'objectives', 'embed', 'grade',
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


def output_schema_for_payload(capability, payload):
    """Return the response schema, applying the configured explain budget.

    The local CLI has no portable per-request token-limit option. For explain,
    bound the structured response to an approximate character budget derived
    from the requested tokens. The structured-output schema enforces the bound
    before the gateway accepts or caches the answer.
    """
    schema = deepcopy(output_schema(capability))
    tokens = payload.get('max_tokens') if isinstance(payload, dict) else None
    if capability == 'explain' and type(tokens) is int and tokens >= 64:
        budget = max(128, tokens * 3)
        explanation_budget = max(80, int(budget * 0.68))
        examples_budget = max(0, budget - explanation_budget)
        examples = schema['properties']['examples']
        example_count = min(examples['maxItems'], examples_budget // 120)
        examples['maxItems'] = max(0, example_count)
        schema['properties']['explanation']['maxLength'] = min(
            schema['properties']['explanation']['maxLength'], explanation_budget,
        )
        if example_count:
            examples['items']['maxLength'] = min(
                examples['items']['maxLength'], max(1, examples_budget // example_count),
            )
    return schema


@lru_cache(maxsize=None)
def input_schema(capability):
    if capability not in CAPABILITIES:
        raise KeyError(capability)
    with (SCHEMA_DIR / f'{capability}.input.json').open(encoding='utf-8') as schema_file:
        schema = json.load(schema_file)
    Draft202012Validator.check_schema(schema)
    return schema


def validate_output(capability, output, *, schema=None):
    """Raise ValueError when a provider response violates its contract."""
    Draft202012Validator(schema or output_schema(capability)).validate(output)
    if capability == 'quiz':
        for question in output['questions']:
            choices = question.get('choices', [])
            if question['kind'] == 'mc' and (
                len(choices) < 2 or sum(choice['is_correct'] for choice in choices) != 1
            ):
                raise ValueError('Multiple-choice questions need exactly one correct choice.')
            if question['kind'] == 'open' and (
                not question.get('model_answer', '').strip()
                or not question.get('grading_rubric', '').strip()
            ):
                raise ValueError('Open questions need a model answer and grading rubric.')
    return output
