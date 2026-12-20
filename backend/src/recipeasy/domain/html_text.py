"""HTML as plain text (#41): a page's readable text for the review, and a field's text with its markup removed.

Every input is untrusted: a fetched page or a string from its embedded recipe data. Nothing in it is followed,
loaded or run; this only reads characters. The standard library's `html.parser` is used because it never builds
a tree (so deep nesting cannot exhaust anything) and its time grows with the input's length. Entities are
decoded, tags dropped, the contents of scripts, styles, templates and the like skipped, and block elements and
`<br>` read as line breaks. An archived copy's toolbar (web.archive.org's, between its BEGIN and END WAYBACK
TOOLBAR INSERT comments) is the archive's, not the page's, and is skipped too.
"""

import html
import re
from html.parser import HTMLParser

__all__ = ['page_heading', 'page_text', 'strip_html']

# Elements whose content is never text a cook reads: code, styling, embedded documents, vector drawings, form
# options. The head is not among them: it holds the title, and its other children are empty or skipped here.
_SKIPPED = frozenset({'script', 'style', 'template', 'noscript', 'svg', 'math', 'select', 'iframe', 'object'})
_MAX_SKIP_DEPTH = 64
# Elements that start a new line of text.
_BLOCKS = frozenset(
    {
        *('address', 'article', 'aside', 'blockquote', 'br', 'dd', 'div', 'dl', 'dt', 'fieldset', 'figcaption'),
        *('figure', 'footer', 'form', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'header', 'hr', 'li', 'main', 'nav'),
        *('ol', 'p', 'pre', 'section', 'table', 'tbody', 'td', 'th', 'thead', 'title', 'tr', 'ul'),
    }
)
# An entity left over after decoding: the source escaped its markup twice ("&amp;amp;", "&amp;#39;").
# Escaped markup ("&lt;p&gt;") decodes to tags, which a further pass removes, up to this many passes in all.
_MAX_PASSES = 3
# The comments web.archive.org puts around the toolbar it inserts into an archived page.
_TOOLBAR_BEGIN, _TOOLBAR_END = 'BEGIN WAYBACK TOOLBAR INSERT', 'END WAYBACK TOOLBAR INSERT'
_TAG = re.compile(r'<[A-Za-z/!]')
_ENTITY = re.compile(r'&(?:#[0-9]{1,7}|#[xX][0-9a-fA-F]{1,6}|[A-Za-z][A-Za-z0-9]{1,31});')


class _TextParser(HTMLParser):
    """Collects the text of a document or fragment, one string per line break."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skipping: list[str] = []  # the skipped elements open around the current position, outermost first
        self._in_toolbar = False

    def handle_comment(self, data: str) -> None:
        self._in_toolbar = _toolbar_after(data, self._in_toolbar)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _BLOCKS:
            self.parts.append('\n')
        # Deeper nesting than the limit stays skipped until an outer skipped element closes.
        if tag in _SKIPPED and len(self._skipping) < _MAX_SKIP_DEPTH:
            self._skipping.append(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _BLOCKS:
            self.parts.append('\n')  # <br/>, <hr/>; a self-closed skipped element skips nothing

    def handle_endtag(self, tag: str) -> None:
        if tag in self._skipping:
            # Close it, and anything left open inside it.
            del self._skipping[len(self._skipping) - 1 - self._skipping[::-1].index(tag) :]
        if tag in _BLOCKS:
            self.parts.append('\n')

    def handle_data(self, data: str) -> None:
        if not self._skipping and not self._in_toolbar:
            self.parts.append(data)


def _toolbar_after(comment: str, inside: bool) -> bool:
    """Whether an archive's toolbar is open after this comment: its BEGIN comment opens it, its END one closes it."""
    if _TOOLBAR_END in comment:
        return False
    return inside or _TOOLBAR_BEGIN in comment


def _lines(markup: str) -> list[str]:
    """The text of `markup`, one entry per line, each with its runs of whitespace made single spaces."""
    text = markup
    for _ in range(_MAX_PASSES):
        if '<' not in text and '&' not in text:
            break
        parser = _TextParser()
        parser.feed(text)
        parser.close()
        text = ''.join(parser.parts)
        if _ENTITY.search(text):
            text = html.unescape(text)
        if not _TAG.search(text):
            break
    return [line for line in (' '.join(raw.split()) for raw in text.splitlines()) if line]


def strip_html(fragment: str) -> str:
    """A field's text without its markup or entities, a line per block or `<br>`, whitespace collapsed."""
    return '\n'.join(_lines(fragment))


def page_text(document: str) -> str:
    """A page's readable text: its title and body as lines, without scripts, styles or any other markup."""
    return '\n'.join(_lines(document))


# A main heading longer than this is no title; the search for one stops after this many characters of page.
_MAX_HEADING = 300
_MAX_HEADING_SEARCH = 2_000_000


class _HeadingParser(HTMLParser):
    """Collects the text of a page's first <h1> and of its <title>, skipping what `_TextParser` skips."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title: list[str] = []
        self.h1: list[str] = []
        self.done_title = self.done_h1 = False
        self._inside: str | None = None
        self._skipping = 0
        self._in_toolbar = False

    def handle_comment(self, data: str) -> None:
        self._in_toolbar = _toolbar_after(data, self._in_toolbar)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIPPED:
            self._skipping += 1
        elif self._skipping or self._in_toolbar:
            return  # an <h1> in a template, a <title> in an svg or an archive's toolbar is not the page's
        elif tag == 'h1' and not self.done_h1 or tag == 'title' and not self.done_title:
            self._inside = tag

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIPPED and self._skipping:
            self._skipping -= 1
        elif tag == self._inside:
            setattr(self, f'done_{tag}', True)
            self._inside = None

    def handle_data(self, data: str) -> None:
        if self._inside is not None and not self._skipping and not self._in_toolbar:
            parts = self.h1 if self._inside == 'h1' else self.title
            if sum(map(len, parts)) < _MAX_HEADING:
                parts.append(data)


def page_heading(document: str) -> str | None:
    """A page's main heading: its first <h1>, else its <title>; None if it has neither, or only blank ones."""
    parser = _HeadingParser()
    try:
        parser.feed(document[:_MAX_HEADING_SEARCH])
        parser.close()
    except (ValueError, AssertionError, IndexError):  # html.parser on hostile input; what was read is kept
        pass
    for parts in (parser.h1, parser.title):
        text = ' '.join(''.join(parts).split())[:_MAX_HEADING]
        if text:
            return text
    return None
