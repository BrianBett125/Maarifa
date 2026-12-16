"""Docs gate: the README is a tested artifact, not free prose.

The README is the project's single source of truth, so it rots the moment the
code moves under it. This gate turns that drift into a red suite instead of a
silent lie: every relative link must resolve on disk, the table of contents must
match the headings, every internal anchor must point at a real heading, the
sections and badges the README promises must be present, and the
environment-variable table must stay in step with ``.env.example``.

Deterministic and offline by design: it reads files on disk and never touches the
network, so it is a gate test, not an eval. External links are checked by hand
when the README changes; a network call here would make the suite flaky and slow.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
README = REPO_ROOT / 'README.md'
ENV_EXAMPLE = REPO_ROOT / '.env.example'

# Environment variables the host platform sets at runtime. They are documented in
# the README but are deliberately absent from .env.example, because a developer
# never writes them into a local file.
PLATFORM_INJECTED = {'VERCEL', 'STACK'}

# Sections a reader is promised. Extra sections are welcome; these are the ones a
# missing piece would leave a new user or contributor stuck.
REQUIRED_SECTIONS = {
    'Why Maarifa',
    'Features',
    'Quick Start',
    'Usage',
    'Configuration',
    'Architecture',
    'Project Structure',
    'Testing',
    'Troubleshooting',
    'FAQ',
    'Contributing',
}

# The badge categories the README claims to show. Asserting the sources, not the
# rendered images, keeps the check offline and pins where each signal comes from.
REQUIRED_BADGE_SOURCES = (
    'actions/workflows/ci.yml/badge.svg',  # build status
    'img.shields.io/endpoint',  # test coverage (self-hosted endpoint document)
    'img.shields.io/badge/version',  # version
    'github/last-commit',  # active maintenance
    'commit-activity',  # active maintenance
)

_FENCE = re.compile(r'```.*?```', re.DOTALL)
_MARKDOWN_LINK = re.compile(r'!?\[[^\]]*\]\(([^)]+)\)')
_HTML_LINK = re.compile(r'(?:href|src)="([^"]+)"')
_HEADING = re.compile(r'^#{1,6}\s+(.+?)\s*$', re.MULTILINE)
_H2 = re.compile(r'^##\s+(.+?)\s*$', re.MULTILINE)
_EXTERNAL_PREFIXES = ('http://', 'https://', 'mailto:', 'data:', 'tel:')


def _readme() -> str:
    return README.read_text(encoding='utf-8')


def _prose(text: str) -> str:
    """The README without fenced code blocks.

    A link or heading inside a code sample is an illustration, not a promise, so
    it must not be required to resolve.
    """
    return _FENCE.sub('', text)


def _targets(text: str) -> list[str]:
    """Every link and image target in the README, markdown and HTML alike."""
    prose = _prose(text)
    return [*_MARKDOWN_LINK.findall(prose), *_HTML_LINK.findall(prose)]


def _slug(title: str) -> str:
    """GitHub's heading slug: strip punctuation, lowercase, spaces to hyphens."""
    slug = re.sub(r'[^\w\s-]', '', title.strip().lower())
    return re.sub(r'\s+', '-', slug)


def test_readme_has_a_table_of_contents():
    assert '## Table of Contents' in _readme()


def test_every_relative_readme_link_resolves_on_disk():
    missing = sorted(
        target
        for target in _targets(_readme())
        if not target.startswith(_EXTERNAL_PREFIXES)
        and (path := target.split('#', 1)[0].split('?', 1)[0])
        and not (REPO_ROOT / path).exists()
    )

    assert missing == [], f'README links to files that do not exist: {missing}'


def test_every_internal_anchor_points_at_a_heading():
    readme = _readme()
    slugs = {_slug(heading) for heading in _HEADING.findall(_prose(readme))}
    anchors = {
        target[1:]
        for target in _targets(readme)
        if target.startswith('#') and len(target) > 1
    }

    dangling = sorted(anchor for anchor in anchors if anchor not in slugs)

    assert dangling == [], f'README anchors with no matching heading: {dangling}'


def test_table_of_contents_matches_the_h2_headings():
    readme = _readme()
    toc_block = readme.split('## Table of Contents', 1)[1].split('\n## ', 1)[0]
    toc = set(re.findall(r'\[[^\]]*\]\(#([^)]+)\)', toc_block))
    headings = {_slug(heading) for heading in _H2.findall(_prose(readme))}
    headings.discard('table-of-contents')

    assert toc == headings, (
        f'in TOC but not a heading: {sorted(toc - headings)}; '
        f'heading but not in TOC: {sorted(headings - toc)}'
    )


def test_readme_contains_the_required_sections():
    headings = {heading.strip() for heading in _H2.findall(_prose(_readme()))}
    missing = sorted(REQUIRED_SECTIONS - headings)

    assert missing == [], f'README is missing sections: {missing}'


def test_readme_shows_build_coverage_version_and_maintenance_badges():
    readme = _readme()
    missing = [source for source in REQUIRED_BADGE_SOURCES if source not in readme]

    assert missing == [], f'README is missing badges: {missing}'
    assert 'badge.svg?branch=main' in readme, (
        'the CI badge must report the default branch, not another branch run'
    )
    assert 'ci.yml?query=branch%3Amain' in readme, (
        'the CI badge link must open the main-branch workflow runs'
    )


def test_version_badge_matches_the_release_line():
    """The version badge is hand-typed, so it can rot against the release line.

    Both live in the README; this keeps them the same number, which is what a
    reader trusts when they read "Current release" and glance at the badge.
    """
    readme = _readme()
    badge = re.search(r'img\.shields\.io/badge/version-(\d+\.\d+)-', readme)
    release = re.search(r'Current release:\*\*\s*V(\d+\.\d+)', readme)

    assert badge is not None, 'no version badge found in the README'
    assert release is not None, 'no "Current release" line found in the README'
    assert badge.group(1) == release.group(1), (
        f'version badge {badge.group(1)} does not match release {release.group(1)}'
    )


def _env_example_keys() -> set[str]:
    keys: set[str] = set()
    for line in ENV_EXAMPLE.read_text(encoding='utf-8').splitlines():
        match = re.match(r'#?\s*([A-Z][A-Z0-9_]*)=', line.strip())
        if match:
            keys.add(match.group(1))
    return keys


def _readme_env_keys() -> set[str]:
    """Keys named in the first cell of the README's environment table.

    Only the first cell is read, so a backticked token in a Purpose cell (a
    setting name, ``True``, ``sslmode=require``) is never mistaken for a variable.
    """
    keys: set[str] = set()
    for line in _readme().splitlines():
        if line.startswith('| `'):
            keys.update(re.findall(r'`([A-Z][A-Z0-9_]+)`', line.split('|')[1]))
    return keys


def test_environment_table_documents_every_template_variable():
    missing = sorted(_env_example_keys() - _readme_env_keys())

    assert missing == [], f'.env.example keys absent from the README table: {missing}'


def test_environment_table_invents_no_variables():
    extra = sorted(_readme_env_keys() - _env_example_keys() - PLATFORM_INJECTED)

    assert extra == [], f'README table lists undocumented variables: {extra}'
