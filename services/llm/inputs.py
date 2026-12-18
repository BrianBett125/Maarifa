"""Input validation for the stable v1 capability contract."""

import json

from jsonschema import Draft202012Validator, ValidationError

from .errors import InvalidInput
from .schemas import CAPABILITIES, input_schema


def validate_input(capability, payload, *, max_chars=12000):
    schema = input_schema(capability) if capability in CAPABILITIES else None
    if schema is None:
        raise InvalidInput('Unsupported capability.')
    try:
        Draft202012Validator(schema).validate(payload)
    except ValidationError as exc:
        raise InvalidInput('The request does not match the capability contract.') from exc
    try:
        size = len(json.dumps(payload, ensure_ascii=False, separators=(',', ':')))
    except (TypeError, ValueError) as exc:
        raise InvalidInput('The request must contain JSON values only.') from exc
    if size > max_chars:
        raise InvalidInput('The request exceeds the configured context size.')
    return payload
