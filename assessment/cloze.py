"""Deterministic parser for Anki-style cloze deletions."""

import re
from django.utils.translation import gettext_lazy as _


class ClozeSyntaxError(ValueError):
    """A cloze source contains malformed or missing deletions."""


_MARKER = re.compile(r'\{\{c([1-9][0-9]*)::([^{}]+?)\}\}')


def parse_cloze(source):
    """Return one ``(front, back)`` Markdown pair per distinct cloze index.

    Repeated markers with the same index are hidden together. Other indexed
    answers remain visible on the front, and the back reveals every answer.
    """
    if not isinstance(source, str) or not source.strip():
        raise ClozeSyntaxError(_('Enter cloze text.'))

    matches = list(_MARKER.finditer(source))
    if not matches:
        raise ClozeSyntaxError(_('Add at least one cloze such as {{c1::answer}}.'))
    if any(
        not match.group(2).strip() or '::' in match.group(2)
        for match in matches
    ):
        raise ClozeSyntaxError(
            _('Cloze answers must contain text and cannot include hints.')
        )

    remainder = _MARKER.sub('', source)
    if '{{' in remainder or '}}' in remainder:
        raise ClozeSyntaxError(
            _('Check the cloze markers. Use {{c1::answer}} format.')
        )

    indices = sorted({int(match.group(1)) for match in matches})
    results = []
    for index in indices:
        front_parts = []
        cursor = 0
        for match in matches:
            front_parts.append(source[cursor:match.start()])
            answer = match.group(2).strip()
            front_parts.append('[…]' if int(match.group(1)) == index else answer)
            cursor = match.end()
        front_parts.append(source[cursor:])
        back = _MARKER.sub(lambda match: match.group(2).strip(), source)
        results.append((''.join(front_parts), back))
    return results

