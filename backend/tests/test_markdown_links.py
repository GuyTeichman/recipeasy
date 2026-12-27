"""Every relative link in the repo's Markdown resolves (#373).

The design doc is one file per section, and the docs link to each other's headings; a moved section or a
reworded heading would otherwise break a link silently. A link to a file must name one that exists; a link
with an `#anchor` into a Markdown file must name a heading in it, slugged as GitHub does. Links with a scheme
(`https:`, `mailto:`) are not checked. Only the standard library: the slug rules are written out below.
"""

import re
import subprocess
import unicodedata
from pathlib import Path
from urllib.parse import unquote

import pytest

from recipeasy.config import REPO_ROOT

FENCE = re.compile(r'^ {0,3}(`{3,}|~{3,})')
CODE_SPAN = re.compile(r'(`+)(?:(?!\1).)+?\1')
# An inline link or image: [text](target "title"). The text may hold one level of brackets ([*x*]).
INLINE_LINK = re.compile(r'!?\[(?:[^\[\]]|\[[^\[\]]*\])*\]\(\s*(<[^>]*>|[^\s()]*(?:\([^\s()]*\)[^\s()]*)*)')
REFERENCE_DEF = re.compile(r'^ {0,3}\[[^\]]+\]:\s*(<[^>]*>|\S+)')
ATX_HEADING = re.compile(r'^ {0,3}(#{1,6})(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*$')
HTML_ID = re.compile(r'<[a-z][^>]*\s(?:id|name)=["\']([^"\']+)["\']', re.IGNORECASE)
SCHEME = re.compile(r'^[a-z][a-z0-9+.-]*:', re.IGNORECASE)


def github_slug(text: str) -> str:
    """The anchor GitHub gives a heading's rendered text: lower case, punctuation dropped, spaces to hyphens."""
    kept = []
    for char in text.lower():
        if char in ' -_' or char.isalnum() or unicodedata.category(char).startswith('M'):
            kept.append(char)
    return ''.join(kept).replace(' ', '-')


def heading_text(source: str) -> str:
    """A heading's text as GitHub renders it: link and image text kept, code ticks, emphasis and tags dropped."""
    text = re.sub(r'!?\[([^\]]*)\]\([^)]*\)', r'\1', source)
    text = re.sub(r'<[^>]+>', '', text)
    text = text.replace('`', '').replace('*', '')
    # Underscores are emphasis only at a word's edge; inside a word (snake_case) they stay.
    return re.sub(r'(?<!\w)_+|_+(?!\w)', '', text)


def _content_lines(text: str):
    """Each line outside fenced code blocks, with code spans blanked so their brackets are not links."""
    fence = None
    for line in text.splitlines():
        opening = FENCE.match(line)
        if fence:
            if opening and opening.group(1)[0] == fence[0] and len(opening.group(1)) >= len(fence):
                fence = None
            continue
        if opening:
            fence = opening.group(1)
            continue
        yield CODE_SPAN.sub(lambda m: ' ' * len(m.group(0)), line)


def anchors(text: str) -> set[str]:
    """Every anchor a Markdown file offers: its headings' slugs (a repeat gets -1, -2, …) and HTML ids."""
    found: set[str] = set()
    seen: dict[str, int] = {}
    fence = None
    for line in text.splitlines():
        opening = FENCE.match(line)
        if fence:
            if opening and opening.group(1)[0] == fence[0] and len(opening.group(1)) >= len(fence):
                fence = None
            continue
        if opening:
            fence = opening.group(1)
            continue
        found.update(match.lower() for match in HTML_ID.findall(line))
        heading = ATX_HEADING.match(line)
        if not heading:
            continue
        slug = github_slug(heading_text(heading.group(2) or ''))
        count = seen.get(slug, 0)
        seen[slug] = count + 1
        found.add(slug if count == 0 else f'{slug}-{count}')
    return found


def links(text: str) -> list[str]:
    """The target of every inline link, image and reference definition outside code."""
    targets = []
    for line in _content_lines(text):
        definition = REFERENCE_DEF.match(line)
        if definition:
            targets.append(definition.group(1))
            continue
        targets.extend(match.group(1) for match in INLINE_LINK.finditer(line))
    return [target[1:-1] if target.startswith('<') else target for target in targets]


def broken_links(root: Path, files: list[str]) -> list[str]:
    """Each relative link in the given Markdown files (paths from root) that names no file or no heading."""
    cache: dict[Path, set[str]] = {}
    problems = []
    for name in files:
        source = root / name
        for target in links(source.read_text(encoding='utf-8')):
            if not target or SCHEME.match(target) or target.startswith('/'):
                continue
            path_part, _, anchor = target.partition('#')
            resolved = (source.parent / unquote(path_part)).resolve() if path_part else source
            if not resolved.exists():
                problems.append(f'{name}: {target} (no such file)')
                continue
            if not anchor or resolved.suffix.lower() != '.md':
                continue
            if resolved not in cache:
                cache[resolved] = anchors(resolved.read_text(encoding='utf-8'))
            if unquote(anchor).lower() not in cache[resolved]:
                problems.append(f'{name}: {target} (no such heading)')
    return problems


@pytest.mark.parametrize(
    ('heading', 'slug'),
    [
        ('Security, backup, and safety', 'security-backup-and-safety'),
        ('Decided, not built yet', 'decided-not-built-yet'),
        # Code ticks go; the underscore inside a word stays.
        ('`set_meta` and v2', 'set_meta-and-v2'),
        ('*Decided*, **not** _built_', 'decided-not-built'),
        # A dash between spaces leaves two hyphens; accents (and Hebrew letters) are kept.
        ('Offline copy — local drafts', 'offline-copy--local-drafts'),
        ('Crème brûlée ×2', 'crème-brûlée-2'),
        ('עוגת שוקולד (2)', 'עוגת-שוקולד-2'),
        ('[ADR-0003](../adr/0003.md): patches', 'adr-0003-patches'),
    ],
)
def test_github_slug(heading, slug):
    assert github_slug(heading_text(heading)) == slug


def test_a_repeated_heading_gets_a_numbered_anchor():
    text = '# Notes\n\n## Notes\n\n### Notes\n\n```\n# Notes\n```\n'
    assert anchors(text) == {'notes', 'notes-1', 'notes-2'}


def test_finds_links_outside_code_only():
    text = (
        'See [a](a.md#one), ![b](img/b.png "B") and [*c*](c.md).\n'
        '`[not](a link)` and\n'
        '```\n[nor](this.md)\n```\n'
        '[ref]: <d e.md#two>\n'
    )
    assert links(text) == ['a.md#one', 'img/b.png', 'c.md', 'd e.md#two']


def test_reports_a_missing_file_and_a_missing_heading(tmp_path):
    (tmp_path / 'docs').mkdir()
    (tmp_path / 'docs' / 'a.md').write_text('# Alpha\n\n## Beta, gamma\n', encoding='utf-8')
    (tmp_path / 'index.md').write_text(
        '[ok](docs/a.md#beta-gamma) [self](#index) [web](https://example.com/x.md#nope)\n'
        '[gone](docs/b.md) [bad](docs/a.md#delta) [bad self](#nope)\n\n# Index\n',
        encoding='utf-8',
    )
    assert broken_links(tmp_path, ['index.md', 'docs/a.md']) == [
        'index.md: docs/b.md (no such file)',
        'index.md: docs/a.md#delta (no such heading)',
        'index.md: #nope (no such heading)',
    ]


def test_every_relative_link_in_the_repo_resolves():
    tracked = subprocess.run(
        ['git', 'ls-files', '--', '*.md'], cwd=REPO_ROOT, capture_output=True, text=True, check=True
    ).stdout.splitlines()
    # A file deleted in the working tree but not yet from the index is not there to check. The Markdown
    # fixtures are templates of an export, with {placeholders} where the file names go, not docs.
    files = [name for name in tracked if (REPO_ROOT / name).exists() and not name.startswith('backend/tests/fixtures/')]
    assert len(files) > 10  # the docs were found at all
    assert broken_links(REPO_ROOT, files) == []
