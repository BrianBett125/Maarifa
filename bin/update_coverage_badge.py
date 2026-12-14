#!/usr/bin/env python
"""Regenerate the README coverage badge from a real coverage run.

The badge is a shields.io *endpoint* document, ``.github/badges/coverage.json``,
that GitHub renders from this repository's raw URL. The number therefore has to
come from a real run, never a hand-typed value. This script runs the gate lane
under ``coverage`` and rewrites that file; run it whenever the tests change and
commit the result with them.

Run::

    python bin/update_coverage_badge.py            # run the suite, rewrite the badge
    python bin/update_coverage_badge.py --check    # fail if the badge is stale
    python bin/update_coverage_badge.py --report .coverage.json   # reuse a report

Extra arguments after ``--`` are forwarded to pytest, for example::

    python bin/update_coverage_badge.py -- -k attachments

The percentage is scoped by ``.coveragerc`` (product code only), so the badge
tracks the app, not the test modules. CI runs the same lane and fails below the
floor, so the number can only drift down in a way a reviewer sees.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BADGE_PATH = REPO_ROOT / '.github' / 'badges' / 'coverage.json'
REPORT_PATH = REPO_ROOT / '.coverage.json'

# The lane the badge reports on: the gate tests, without the browser lane (which
# is environment-dependent and skips where Chromium is absent). CI's `test` job
# runs the same lane with `--cov-fail-under`.
COVERAGE_MARKER = 'not browser'

# Shields.io colour buckets, high to low, so the badge reads at a glance.
_COLOUR_BUCKETS = (
    (95, 'brightgreen'),
    (90, 'green'),
    (80, 'yellowgreen'),
    (70, 'yellow'),
    (60, 'orange'),
    (0, 'red'),
)


def color_for(percent: float) -> str:
    """Map a coverage percentage onto a shields.io colour."""
    for floor, color in _COLOUR_BUCKETS:
        if percent >= floor:
            return color
    return 'red'


def badge_for(percent: float) -> dict:
    """Build the shields.io endpoint document for a coverage percentage."""
    return {
        'schemaVersion': 1,
        'label': 'coverage',
        'message': f'{percent:.0f}%',
        'color': color_for(percent),
    }


def render(badge: dict) -> str:
    """Serialise a badge the exact way it is committed, so the diff stays clean."""
    return json.dumps(badge, indent=2) + '\n'


def read_percent(report_path: Path) -> float:
    """Read the total percentage out of a coverage JSON report."""
    data = json.loads(report_path.read_text(encoding='utf-8'))
    return float(data['totals']['percent_covered'])


def display_path(path: Path) -> str:
    """A path as a repo-relative string when inside the repo, else absolute.

    ``--report``, a monkeypatched ``BADGE_PATH`` in tests, and any future use
    outside the checkout all point at paths that are not under ``REPO_ROOT``;
    ``relative_to`` would raise and crash the run before it printed anything.
    """
    try:
        return str(path.relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def run_coverage(extra_args: list[str]) -> int:
    """Run the gate lane under coverage, writing the JSON report.

    Returns pytest's exit code so a failing suite never silently rewrites the
    badge to a lower number.
    """
    command = [
        sys.executable, '-m', 'pytest', '-q',
        '-m', COVERAGE_MARKER,
        '--cov',
        f'--cov-report=json:{REPORT_PATH}',
        *extra_args,
    ]
    return subprocess.run(command, cwd=REPO_ROOT, check=False).returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        '--report', type=Path, default=None,
        help='Read an existing coverage JSON report instead of running the suite.',
    )
    parser.add_argument(
        '--check', action='store_true',
        help='Exit non-zero if the committed badge differs from the measured value.',
    )
    parser.add_argument(
        '--print', dest='print_only', action='store_true',
        help='Print the badge JSON without writing it.',
    )
    parser.add_argument(
        'pytest_args', nargs='*',
        help='Extra arguments forwarded to pytest (pass them after `--`).',
    )
    args = parser.parse_args(argv)

    report = args.report or REPORT_PATH
    if args.report is None:
        result = run_coverage(args.pytest_args)
        if result != 0:
            print('pytest failed; the coverage badge was not updated', file=sys.stderr)
            return result

    badge = badge_for(read_percent(report))
    text = render(badge)

    if args.print_only:
        print(text, end='')
        return 0

    if args.check:
        committed = (
            BADGE_PATH.read_text(encoding='utf-8') if BADGE_PATH.exists() else ''
        )
        if committed != text:
            print(
                f'{display_path(BADGE_PATH)} is stale: measured '
                f'{badge["message"]}. Run bin/update_coverage_badge.py and commit it.',
                file=sys.stderr,
            )
            return 1
        print(f'coverage badge is current ({badge["message"]})')
        return 0

    BADGE_PATH.parent.mkdir(parents=True, exist_ok=True)
    BADGE_PATH.write_text(text, encoding='utf-8')
    print(f'wrote {display_path(BADGE_PATH)}: {badge["message"]}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
