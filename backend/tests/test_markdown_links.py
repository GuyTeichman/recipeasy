"""Every relative link in the repo's Markdown resolves (#373).

The design doc is one file per section, and the docs link to each other's headings; a moved section or a
reworded heading would otherwise break a link silently. A link to a file must name one that exists; a link
with an `#anchor` into a Markdown file must name a heading in it, slugged as GitHub does. A file name must match
in case, as on GitHub; a link starting with / is read from the repo root. Links with a scheme (`https:`,
`mailto:`) are not checked. Only the standard library: the slug rules are written out below.
"""

import os
import re
import subprocess
import unicodedata
from pathlib import Path
from urllib.parse import unquote

import pytest

from recipeasy.config import REPO_ROOT

FENCE = re.compile(r'^ {0,3}(`{3,}|~{3,})')
# A closing fence has no info string: ```bash inside a ``` block is a line of code.
CLOSING_FENCE = re.compile(r'^ {0,3}(`{3,}|~{3,})[ \t]*$')
# A code span may wrap onto the next line, but not across a blank one (that ends the paragraph).
CODE_SPAN = re.compile(r'(`+)(?:(?!\1)(?:[^\n]|\n(?![ \t]*\n)))+?\1')
HTML_COMMENT = re.compile(r'<!--.*?-->', re.DOTALL)
ESCAPED_BRACKET = re.compile(r'\\[\[\]]')
# An inline link or image: [text](target "title"). The text may hold one level of brackets ([*x*]).
# A link may wrap across lines, so the pattern runs over the whole file, not line by line.
INLINE_LINK = re.compile(r'!?\[(?:[^\[\]]|\[[^\[\]]*\])*\]\(\s*(<[^>]*>|[^\s()]*(?:\([^\s()]*\)[^\s()]*)*)')
REFERENCE_DEF = re.compile(r'^ {0,3}\[[^\]\n]+\]:[ \t]*\n?[ \t]*(<[^>\n]*>|\S+)', re.MULTILINE)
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


def _blank(match: re.Match) -> str:
    """The match as spaces, its line breaks kept, so what follows keeps its place and its lines."""
    return re.sub(r'[^\n]', ' ', match.group(0))


def _outside_fences(text: str) -> str:
    """The text with every fenced code block blanked; the fence lines too."""
    lines = []
    fence = None
    for line in text.split('\n'):
        if fence:
            closing = CLOSING_FENCE.match(line)
            if closing and closing.group(1)[0] == fence[0] and len(closing.group(1)) >= len(fence):
                fence = None
            lines.append('')
            continue
        opening = FENCE.match(line)
        if opening:
            fence = opening.group(1)
            lines.append('')
            continue
        lines.append(line)
    return '\n'.join(lines)


def _prose(text: str) -> str:
    """The text with code blocks, HTML comments, code spans and escaped brackets blanked: what can hold a link."""
    text = HTML_COMMENT.sub(_blank, _outside_fences(text))
    text = CODE_SPAN.sub(_blank, text)
    return ESCAPED_BRACKET.sub(_blank, text)


def anchors(text: str) -> set[str]:
    """Every anchor a Markdown file offers: its headings' slugs (a repeat gets -1, -2, …) and HTML ids."""
    found: set[str] = set()
    seen: dict[str, int] = {}
    for line in HTML_COMMENT.sub(_blank, _outside_fences(text)).split('\n'):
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
    """The target of every inline link, image and reference definition outside code and comments."""
    prose = _prose(text)
    found = [(m.start(), m.group(1)) for m in INLINE_LINK.finditer(prose)]
    found += [(m.start(), m.group(1)) for m in REFERENCE_DEF.finditer(prose)]
    targets = [target for _, target in sorted(found)]
    return [target[1:-1] if target.startswith('<') else target for target in targets]


def _exists_exactly(root: Path, path: Path) -> bool:
    """Whether the path exists with every name inside root in the same case (Windows and macOS would not care)."""
    if not path.exists():
        return False
    try:
        parts = path.relative_to(root).parts
    except ValueError:
        return True  # outside the repo: no listing of ours to compare with
    folder = root
    for part in parts:
        if part not in os.listdir(folder):
            return False
        folder = folder / part
    return True


def broken_links(root: Path, files: list[str]) -> list[str]:
    """Each relative link in the given Markdown files (paths from root) that names no file or no heading."""
    root = root.resolve()
    cache: dict[Path, set[str]] = {}
    problems = []
    for name in files:
        source = root / name
        for target in links(source.read_text(encoding='utf-8')):
            if not target or SCHEME.match(target) or target.startswith('//'):
                continue
            path_part, _, anchor = target.partition('#')
            path_part = path_part.partition('?')[0]
            # GitHub reads a link that starts with / from the repository's root.
            base = root if path_part.startswith('/') else source.parent
            # abspath, not resolve: on Windows resolve() puts the name in the file's own case, hiding a mismatch.
            resolved = Path(os.path.abspath(base / unquote(path_part.lstrip('/')))) if path_part else source
            if not _exists_exactly(root, resolved):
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


def test_finds_a_link_that_wraps_across_lines():
    text = 'Read [the text that\nwraps](wrapped.md) and [a](\nnext-line.md) and `a span\nof [code](no.md)`.\n'
    assert links(text) == ['wrapped.md', 'next-line.md']


def test_a_fence_closes_only_on_a_bare_fence():
    # ```bash inside a ``` block is a line of code (a closing fence has no info string), so the block goes on.
    text = '```\n```bash\n[in code](a.md)\n```\n[after](b.md)\n'
    assert links(text) == ['b.md']
    assert anchors('```\n```bash\n# Not a heading\n```\n# Heading\n') == {'heading'}


def test_skips_comments_and_escaped_brackets():
    text = '<!-- [hidden](a.md)\n[also hidden](b.md) -->\n\\[not a link](c.md) and [one](d.md)\n'
    assert links(text) == ['d.md']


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


def test_a_file_name_must_match_in_case_and_a_root_link_resolves_from_the_root(tmp_path):
    (tmp_path / 'docs').mkdir()
    (tmp_path / 'docs' / 'Guide.md').write_text('# Start\n', encoding='utf-8')
    (tmp_path / 'docs' / 'notes.md').write_text(
        '[case](guide.md) [dir case](../Docs/Guide.md) [ok](Guide.md?plain=1#start)\n'
        '[root](/docs/Guide.md#start) [root gone](/docs/missing.md) [root bad](/docs/Guide.md#end)\n',
        encoding='utf-8',
    )
    assert broken_links(tmp_path, ['docs/notes.md']) == [
        'docs/notes.md: guide.md (no such file)',
        'docs/notes.md: ../Docs/Guide.md (no such file)',
        'docs/notes.md: /docs/missing.md (no such file)',
        'docs/notes.md: /docs/Guide.md#end (no such heading)',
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
