"""HTML as plain text (#41): a page's readable text for the review, and a field's text with its markup removed.

Every input is untrusted: a fetched page or a string from its embedded recipe data. Nothing in it is followed,
loaded or run; this only reads characters. The standard library's `html.parser` is used because it never builds
a tree (so deep nesting cannot exhaust anything) and its time grows with the input's length. Entities are
decoded, tags dropped, the contents of scripts, styles, templates and the like skipped, and block elements and
`<br>` read as line breaks.
"""

import html
import re
from html.parser import HTMLParser

__all__ = ['page_text', 'strip_html']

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
_TAG = re.compile(r'<[A-Za-z/!]')
_ENTITY = re.compile(r'&(?:#[0-9]{1,7}|#[xX][0-9a-fA-F]{1,6}|[A-Za-z][A-Za-z0-9]{1,31});')


class _TextParser(HTMLParser):
    """Collects the text of a document or fragment, one string per line break."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skipping: list[str] = []  # the skipped elements open around the current position, outermost first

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
        if not self._skipping:
            self.parts.append(data)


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
