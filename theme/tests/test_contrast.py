"""Phase F3 gate: the token-contrast script, invoked exactly as CI invokes it.

frontend.md §5.2 and §9.2 make contrast a build gate: every text/background pair
at least 4.5:1, every UI boundary at least 3:1, checked in **both** themes, and
any regression fails the build. WCAG contrast is a fixed formula over the
literal token values in ``tokens.css``, so the check lives in a script
(``bin/check_theme_contrast.py``) and this test runs its real entry point -- the
same command CI runs -- rather than re-deriving the numbers. If the gate and the
test could disagree about what "passes" means, the gate would be theatre.

The script imports nothing from Django and touches no database; it reads
``tokens.css`` and prints one line per checked pair for each theme.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from django.conf import settings

BASE_DIR = Path(settings.BASE_DIR)
CONTRAST_SCRIPT = BASE_DIR / 'bin' / 'check_theme_contrast.py'


def test_contrast_gate_passes_and_covers_both_themes():
    """Exit 0 with a light and a dark report, and no pair below the bar.

    The exit code is the contract CI reads. The two extra assertions pin that
    the report actually measured both themes (a script that quietly checked only
    the light block would still exit 0) and that nothing printed ``FAIL``.
    """
    result = subprocess.run(
        [sys.executable, str(CONTRAST_SCRIPT)],
        capture_output=True,
        text=True,
        cwd=BASE_DIR,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'LIGHT' in result.stdout
    assert 'DARK' in result.stdout
    assert 'FAIL' not in result.stdout
    assert 'pass in both themes' in result.stdout
