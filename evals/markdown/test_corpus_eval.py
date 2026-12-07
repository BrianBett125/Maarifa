"""Phase 13 corpus eval: a Markdown golden set (input -> expected sanitized HTML).

The plan asks for a golden set alongside the gate tests. The gate tests assert
the invariants -- an XSS payload stays inert, the same input renders the same
bytes twice. This eval freezes the exact output for a corpus of realistic
documents, so a change to the parser, the flavor's extension set, or the nh3
allowlist surfaces as a reviewable diff instead of passing silently. It is the
lane that answers "did the rendered HTML move?", where the gate tests answer "is
it still safe?".

Deterministic and free (no model call), so it runs in the normal suite. Each
``corpus/*.md`` is rendered with the GFM flavor and compared byte-for-byte to
``golden/*.html``. Regenerate deliberately with ``regenerate_golden.py`` and
read the diff.

Run just this lane:

    .venv/bin/python -m pytest evals/markdown -m eval
"""

from pathlib import Path

import pytest

from core.rendering import MarkdownFlavor, render

_HERE = Path(__file__).resolve().parent
CORPUS_DIR = _HERE / 'corpus'
GOLDEN_DIR = _HERE / 'golden'
FLAVOR = MarkdownFlavor.GFM

_CORPUS = sorted(p.stem for p in CORPUS_DIR.glob('*.md'))

pytestmark = pytest.mark.eval


def test_the_corpus_is_not_empty():
    # A green run over zero cases is the failure mode this guards against.
    assert _CORPUS, f'no Markdown corpus found in {CORPUS_DIR}'


def test_every_corpus_file_has_a_golden():
    missing = [name for name in _CORPUS if not (GOLDEN_DIR / f'{name}.html').exists()]
    assert not missing, f'corpus files with no golden HTML: {missing}'
    orphans = sorted(
        p.stem for p in GOLDEN_DIR.glob('*.html') if p.stem not in set(_CORPUS)
    )
    assert not orphans, f'golden files with no corpus input: {orphans}'


@pytest.mark.parametrize('name', _CORPUS)
def test_corpus_case_matches_its_golden(name):
    source = (CORPUS_DIR / f'{name}.md').read_text(encoding='utf-8')
    expected = (GOLDEN_DIR / f'{name}.html').read_text(encoding='utf-8')
    actual = render(source, FLAVOR)
    assert actual == expected, (
        f'{name}: rendered HTML does not match golden.\n'
        f'--- golden ---\n{expected}\n--- actual ---\n{actual}'
    )
