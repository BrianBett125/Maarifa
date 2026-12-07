"""Regenerate the Markdown golden set (Phase 13 corpus eval).

The golden HTML files are produced by the very renderer under test, then frozen.
Having the renderer generate them is not circular: the point of the corpus is to
freeze the *output* so a later change to the parser, the extension set, or the
sanitizer allowlist has to show up as a diff a human reads, rather than sliding
through unnoticed. The gate tests assert the invariants (XSS inert, deterministic);
the golden set asserts the exact bytes, so any behavior change is visible.

Run it after a deliberate change and commit the resulting diff:

    .venv/bin/python evals/markdown/regenerate_golden.py

The module under test is pure -- no Django settings, no database -- so this runs
standalone.
"""

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE.parents[1]))

from core.rendering import MarkdownFlavor, render  # noqa: E402

CORPUS_DIR = _HERE / 'corpus'
GOLDEN_DIR = _HERE / 'golden'
FLAVOR = MarkdownFlavor.GFM


def main():
    GOLDEN_DIR.mkdir(exist_ok=True)
    written = 0
    for source in sorted(CORPUS_DIR.glob('*.md')):
        markdown = source.read_text(encoding='utf-8')
        html = render(markdown, FLAVOR)
        target = GOLDEN_DIR / (source.stem + '.html')
        target.write_text(html, encoding='utf-8')
        written += 1
        print(f'wrote {target.relative_to(_HERE.parents[1])}')
    print(f'{written} golden file(s) regenerated from {CORPUS_DIR.name}/')


if __name__ == '__main__':
    main()
