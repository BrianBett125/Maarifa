"""Resolve immutable, numbered capability prompts."""

import re
from functools import lru_cache
from pathlib import Path

from .errors import ModelUnavailable
from .schemas import CAPABILITIES

PROMPT_DIR = Path(__file__).resolve().parent / 'prompts'
_PROMPT_NAME = re.compile(r'^(?P<capability>[a-z_]+)@(?P<version>[1-9][0-9]*)\.md$')


@lru_cache(maxsize=64)
def prompt_for(capability):
    """Return the newest numbered prompt text and its version for a capability."""
    if capability not in CAPABILITIES:
        raise ModelUnavailable('The requested model capability is not configured.')
    candidates = []
    for path in PROMPT_DIR.glob(f'{capability}@*.md'):
        match = _PROMPT_NAME.fullmatch(path.name)
        if match and match.group('capability') == capability:
            candidates.append((int(match.group('version')), path))
    if not candidates:
        raise ModelUnavailable('The requested model capability is not configured.')
    version, path = max(candidates, key=lambda item: item[0])
    try:
        return str(version), path.read_text(encoding='utf-8')
    except OSError as exc:
        raise ModelUnavailable('The requested model capability is not configured.') from exc
