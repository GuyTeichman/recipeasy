"""Reading a web page's embedded schema.org Recipe data into a draft (#41).

Recipe sites describe their recipe for search engines as schema.org data: JSON-LD in a
`<script type="application/ld+json">` (a Recipe object, an array of objects, or an `@graph`), or microdata
(`itemscope`/`itemtype`/`itemprop` attributes on the page's own elements). JSON-LD is read first; microdata
only when there is no Recipe in JSON-LD. The first Recipe with ingredients or instructions is used, else the
first one.

The page is untrusted data, never instructions (AGENTS.md, rule 8):

- Nothing it names is fetched or followed: `image` and `url` values are kept as text at most.
- Every string has its markup removed and its entities decoded (`html_text.strip_html`), is cleaned like any
  draft string (`draft.clean_text`), and is cut to its field's limit; a cut field is marked low.
- A text many `@id` references lead to is cleaned once, and tips are collected only until the notes are full.
- Every walk has a limit: the number and size of JSON-LD blocks, the depth and number of nodes visited in them,
  the microdata nesting and the number of items and values read, and the characters a value collects. A page
  that breaks a limit loses only the data past it, and a block that is not valid JSON is skipped: a hostile or
  broken page gives a partial draft or none, never an exception.

`page_draft` hands the Recipe it finds to `schema_org_draft.recipe_draft`, whose module says what the draft holds.
"""

import codecs
import json
import re
from collections.abc import Iterable, Iterator
from html.parser import HTMLParser
from typing import Any

from recipeasy.domain.schema_org_draft import draft_line, recipe_draft, recipe_step_images
from recipeasy.domain.schema_org_values import (
    MAX_COLLECTED_CHARS,
    MAX_COLLECTING,
    MAX_DEPTH,
    MAX_ELEMENTS_OPEN,
    MAX_FIELD_INPUT,
    MAX_ITEMS,
    MAX_LD_BLOCKS,
    MAX_LD_CHARS,
    MAX_LIST,
    MAX_NODES,
    MAX_VALUES,
    FoundRecipe,
    deref,
    is_array,
    is_object,
    list_entries,
    node_types,
)

__all__ = [
    'article_images',
    'decode_page',
    'document_draft',
    'find_recipe',
    'page_draft',
]


_LD_TYPES = frozenset({'application/ld+json'})
_VOID = frozenset({'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source',
                   'track', 'wbr'})  # fmt: skip
_BLOCKS = frozenset({'br', 'p', 'div', 'li', 'tr', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'ul', 'ol', 'section'})
# A start tag that ends an element the page left open, as HTML's implied end tags do: (the open tags it ends,
# with everything inside them; the open tags that stop the search).
_PARAGRAPH_END = (frozenset({'p'}), frozenset({'div', 'li', 'td', 'th', 'section', 'article', 'dd', 'blockquote'}))
_BLOCK_STARTS = ('p', 'div', 'ul', 'ol', 'dl', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'section', 'table')
_IMPLIED_END = {
    'li': (frozenset({'li'}), frozenset({'ul', 'ol', 'menu'})),
    'dt': (frozenset({'dt', 'dd'}), frozenset({'dl'})),
    'dd': (frozenset({'dt', 'dd'}), frozenset({'dl'})),
    **dict.fromkeys(_BLOCK_STARTS, _PARAGRAPH_END),
}
# A microdata property's value is this attribute on these elements, else the element's text.
_VALUE_ATTRIBUTE = {
    'meta': 'content',
    'a': 'href',
    'area': 'href',
    'link': 'href',
    'audio': 'src',
    'embed': 'src',
    'iframe': 'src',
    'img': 'src',
    'source': 'src',
    'track': 'src',
    'video': 'src',
    'object': 'data',
    'data': 'value',
    'meter': 'value',
    'time': 'datetime',
}
_META_CHARSET = re.compile(rb'<meta[^>]{0,200}?charset\s*=\s*["\']?\s*([A-Za-z0-9._:-]{1,40})', re.IGNORECASE)


# ---- the page ----


def decode_page(body: bytes, charset: str | None) -> str:
    """A fetched page's text: by its byte-order mark, else its declared charset, else a `<meta>` one, else UTF-8.

    A declaration can be wrong, and a page served as UTF-8 may hold windows-1252 bytes (an old post in a new
    template, or an archive serving a page as UTF-8): read strictly as declared, "2½" would become "2\ufffd". So a
    declared charset is used only if the bytes read cleanly in it; a page that reads cleanly as UTF-8 is UTF-8
    even when declared Latin-1 (where "½" would become "Â½"), since text that is not UTF-8 almost never happens to
    be valid UTF-8; and a page that reads cleanly in nothing declared is read as UTF-8 with each byte that is not
    UTF-8 read as windows-1252. Latin-1 and ASCII are read as windows-1252, as browsers do. Only a page declared in
    some other charset that its bytes break is read with U+FFFD for what that charset cannot read. A charset
    Python does not know as a text encoding is ignored.
    """
    for bom, name in ((codecs.BOM_UTF8, 'utf-8-sig'), (codecs.BOM_UTF16_LE, 'utf-16'), (codecs.BOM_UTF16_BE, 'utf-16')):
        if body.startswith(bom):
            return _decode(body, name, 'replace') or ''
    declared = [charset]
    meta = _META_CHARSET.search(body[:4096])
    if meta is not None:
        declared.append(meta.group(1).decode('ascii'))
    names = [name for name in map(_charset_name, declared) if name is not None]
    first = names[0] if names else 'utf-8'
    if first in _UTF8_OR_WESTERN and (text := _decode(body, 'utf-8', 'strict')) is not None:
        return text
    for name in names:
        if (text := _decode(body, name, 'strict')) is not None:
            return text
    if first in _UTF8_OR_WESTERN:
        return body.decode('utf-8', errors=_WINDOWS_1252_FALLBACK)
    return _decode(body, first, 'replace') or body.decode('utf-8', errors=_WINDOWS_1252_FALLBACK)


# Charsets where a page that reads as UTF-8 is taken to be UTF-8, and one that does not to be windows-1252 at heart.
_UTF8_OR_WESTERN = frozenset({'utf-8', 'cp1252'})
_WINDOWS_1252_FALLBACK = 'recipeasy-windows-1252'


def _read_as_windows_1252(error: UnicodeError) -> tuple[str, int]:
    """For a UTF-8 decode: the bytes that are not UTF-8, each read as windows-1252 (U+FFFD for its 5 unused bytes)."""
    if not isinstance(error, UnicodeDecodeError):
        raise error
    return error.object[error.start : error.end].decode('cp1252', errors='replace'), error.end


codecs.register_error(_WINDOWS_1252_FALLBACK, _read_as_windows_1252)


def _charset_name(name: str | None) -> str | None:
    """A declared charset's codec name, Latin-1 and ASCII as windows-1252; None for no charset or a non-text codec."""
    if not name:
        return None
    try:
        info = codecs.lookup(name)
    except (LookupError, ValueError):
        return None
    try:
        b' '.decode(info.name)
    except LookupError:  # base64, zlib, rot13: codecs, but not charsets, which `decode` refuses by this error alone
        return None
    except UnicodeError:
        pass  # a charset one byte is not a whole character of (UTF-16)
    return 'cp1252' if info.name in ('iso8859-1', 'latin-1', 'ascii') else info.name


def _decode(body: bytes, name: str, errors: str) -> str | None:
    try:
        return body.decode(name, errors=errors)
    except (LookupError, UnicodeError, ValueError):
        return None


def page_draft(body: bytes, charset: str | None, url: str) -> dict[str, Any] | None:
    """The draft a fetched page's schema.org Recipe data gives, or None when it has none.

    Where the page offers its amounts in a metric option as well (a recipe plugin's unit systems), the lines take
    those (`metric_option`).
    """
    return document_draft(decode_page(body, charset), url)


def document_draft(document: str, url: str) -> dict[str, Any] | None:
    """As `page_draft`, from the page already decoded (`decode_page`), so a caller reading it again need not."""
    found = find_recipe(document)
    if found is None:
        return None
    # Imported here: the metric option redrafts lines with this module's `draft_line`.
    from recipeasy.domain.metric_option import prefer_metric

    draft = recipe_draft(found, url=url)
    try:
        return prefer_metric(document, draft, draft_line)
    except Exception:  # noqa: BLE001 - an optional step on untrusted input may never cost the page's own draft
        return draft


def step_images(document: str, url: str) -> tuple[list[str | None], set[str]]:
    """For each step of the draft `page_draft` gives, the photo the recipe data names for it alone (#310), or None;
    and every photo it names for the dish.

    Many sites name the dish's photo for every step: one named twice, or for the recipe itself, shows no step.
    """
    found = find_recipe(document)
    if found is None:
        return [], set()
    return recipe_step_images(found, url)


def find_recipe(document: str) -> FoundRecipe | None:
    """The page's schema.org Recipe, from JSON-LD first, then microdata; None if it has none."""
    scanner = _scan(document)
    for recipes, index in (_walk(_ld_roots(scanner.ld_blocks)), _walk(scanner.items)):
        if recipes:
            chosen = next((r for r in recipes if r.get('recipeIngredient') or r.get('recipeInstructions')), recipes[0])
            return FoundRecipe(chosen, index)
    return None


def article_images(document: str) -> Iterator[str]:
    """The addresses the page's JSON-LD Article and WebPage data give for its photo (#433), as written there: not yet
    checked, and perhaps relative. Thumbnails come last."""
    articles, index = _walk(_ld_roots(_scan(document).ld_blocks), _ARTICLE_TYPES)
    for name in ('image', 'primaryImageOfPage', 'thumbnailUrl'):
        for article in articles:
            for entry in list_entries(article.get(name)):
                entry = deref(entry, index)
                address = entry.get('url') or entry.get('contentUrl') if is_object(entry) else entry
                if isinstance(address, str):
                    yield address


def _scan(document: str) -> '_Scanner':
    scanner = _Scanner()
    try:
        scanner.feed(document)
        scanner.close()
    except (ValueError, AssertionError, IndexError):  # html.parser on hostile input; what was read is kept
        pass
    return scanner


class _Scanner(HTMLParser):
    """One pass over a page: the text of its JSON-LD scripts, and its microdata items (as dicts of lists)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ld_blocks: list[str] = []
        self.items: list[dict[str, Any]] = []  # top-level microdata items, in page order
        self._ld: list[str] | None = None  # the JSON-LD script being read
        self._ld_chars = 0
        self._raw: str | None = None  # a script or style being read, whose text is never a property's
        # Inside a top-level microdata item: the open elements, as [tag, item it opened, collected props,
        # where its text starts in _chunks, the item its props belong to].
        self._stack: list[list[Any]] = []
        self._open: dict[str, int] = {}  # how many of each tag are on the stack
        self._chunks: list[str] = []
        self._chunk_chars = 0
        self._collecting = 0
        self._item_count = 0

    # -- JSON-LD --

    def _start_script(self, attrs: dict[str, str | None]) -> None:
        kind = (attrs.get('type') or '').split(';')[0].strip().lower()
        if kind in _LD_TYPES and len(self.ld_blocks) < MAX_LD_BLOCKS and self._ld_chars < MAX_LD_CHARS:
            self._ld = []

    def _end_script(self) -> None:
        if self._ld is not None:
            self.ld_blocks.append(''.join(self._ld))
            self._ld = None

    # -- elements --

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        named = dict(attrs)
        if tag == 'script':
            self._start_script(named)
        if tag in ('script', 'style'):
            self._raw = tag
        if not self._stack and 'itemscope' not in named:
            return  # outside any item: only an item's start matters
        if self._collecting and tag in _BLOCKS:
            self._add_chunk('\n')
        props = list(dict.fromkeys((named.get('itemprop') or '').split()))[:8]  # a repeated name counts once
        self._close_implied(tag)
        parent = self._item()
        tracked = tag not in _VOID and len(self._stack) < MAX_ELEMENTS_OPEN  # past the depth: read as plain
        entry: list[Any] = [tag, None, None, 0, parent]
        if 'itemscope' in named:
            entry[1] = self._new_item(named, props, parent)
        elif props and parent is not None:
            attribute = _VALUE_ATTRIBUTE.get(tag)
            value = named.get(attribute) if attribute else None
            if value is not None:
                for prop in props:
                    _add_value(parent, prop, value[:MAX_FIELD_INPUT])
            elif tracked and self._collecting < MAX_COLLECTING:
                entry[2], entry[3] = props, len(self._chunks)
                self._collecting += 1
        if tracked:
            self._stack.append(entry)
            self._open[tag] = self._open.get(tag, 0) + 1

    def _close_implied(self, tag: str) -> None:
        """Close an element the page left open that this one ends, as HTML does: `<li>` an open `<li>` of its
        list, `<dt>`/`<dd>` one of its definition list, `<p>` or any block an open `<p>`. Only the few innermost
        elements are looked at, so a start tag costs the same however deep the page is."""
        if tag not in _IMPLIED_END:
            return
        ends, stops = _IMPLIED_END[tag]
        for position in range(len(self._stack) - 1, max(len(self._stack) - 9, -1), -1):
            open_tag = self._stack[position][0]
            if open_tag in ends:
                while len(self._stack) > position:
                    entry = self._stack.pop()
                    self._open[entry[0]] -= 1
                    self._close(entry)
                return
            if open_tag in stops:
                return

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag == 'script':
            self._end_script()
        if tag == self._raw:
            self._raw = None
        if not self._open.get(tag):
            return  # not open in an item: a stray end tag, or outside every item
        while self._stack:
            entry = self._stack.pop()
            self._open[entry[0]] -= 1
            self._close(entry)
            if entry[0] == tag:
                break
        if self._collecting and tag in _BLOCKS:
            self._add_chunk('\n')

    def handle_data(self, data: str) -> None:
        if self._ld is not None:
            if self._ld_chars + len(data) > MAX_LD_CHARS:
                self._ld = None  # past the page's limit: the block is dropped, not cut into invalid JSON
                self._ld_chars = MAX_LD_CHARS
            else:
                self._ld.append(data)
                self._ld_chars += len(data)
        elif self._collecting and self._raw is None:
            self._add_chunk(data)

    def close(self) -> None:
        super().close()
        while self._stack:  # elements the page never closed
            self._close(self._stack.pop())

    # -- microdata --

    def _item(self) -> dict[str, Any] | None:
        """The innermost open item: the one the innermost open element opened, else the one it is inside."""
        if not self._stack:
            return None
        _tag, opened, _props, _start, inside = self._stack[-1]
        return opened if opened is not None else inside

    def _new_item(
        self, attrs: dict[str, str | None], props: list[str], parent: dict[str, Any] | None
    ) -> dict[str, Any] | None:
        if self._item_count >= MAX_ITEMS:
            return None
        self._item_count += 1
        item: dict[str, Any] = {'@type': (attrs.get('itemtype') or '').split()[:8]}
        if props and parent is not None:
            for prop in props:
                _add_value(parent, prop, item)
        else:
            self.items.append(item)  # a top-level item, or one inside another but none of its properties
        return item

    def _add_chunk(self, text: str) -> None:
        if self._chunk_chars < MAX_COLLECTED_CHARS:
            self._chunks.append(text)
            self._chunk_chars += len(text)

    def _close(self, entry: list[Any]) -> None:
        _tag, _item, props, start, parent = entry
        if props is None:
            return
        text = ''.join(self._chunks[start:])[:MAX_FIELD_INPUT]
        for prop in props:
            _add_value(parent, prop, text)
        self._collecting -= 1
        if not self._collecting:
            self._chunks.clear()  # the page's allowance (_chunk_chars) is not reset: it is for the whole page


def _add_value(item: dict[str, Any], prop: str, value: Any) -> None:
    """Add a property's value to a microdata item, unless the item already holds its limit of either."""
    if prop not in item and len(item) > MAX_VALUES:
        return
    values = item.setdefault(prop, [])
    if is_array(values) and len(values) < MAX_VALUES:
        values.append(value)


# ---- finding the Recipe ----


_RECIPE_TYPES = frozenset({'Recipe'})
_ARTICLE_TYPES = frozenset({'Article', 'BlogPosting', 'NewsArticle', 'WebPage'})


def _ld_roots(blocks: Iterable[str]) -> list[Any]:
    """The value of each JSON-LD block that is valid JSON, in page order."""
    roots: list[Any] = []
    for block in blocks:
        text = block.strip()
        # Some pages wrap the JSON in an HTML comment or CDATA marker, a leftover from old browsers.
        for opening, closing in (('<!--', '-->'), ('//<![CDATA[', '//]]>'), ('<![CDATA[', ']]>')):
            if text.startswith(opening) and text.endswith(closing):
                text = text[len(opening) : -len(closing)].strip()
        try:
            roots.append(json.loads(text, strict=False))  # strict=False: raw newlines in strings, as pages have
        except (ValueError, RecursionError):  # not JSON, or nested past the parser's own limit
            continue
    return roots


def _walk(roots: list[Any], types: frozenset[str] = _RECIPE_TYPES) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Every node of one of `types` found under `roots`, in document order, and every node with an `@id` by it, within
    limits. A Recipe is not looked into for more."""
    found: list[dict[str, Any]] = []
    index: dict[str, Any] = {}
    stack: list[tuple[Any, int]] = [(root, 0) for root in reversed(roots)]
    visited = 0
    while stack and visited < MAX_NODES:
        node, depth = stack.pop()
        visited += 1
        if is_object(node):
            node_id = node.get('@id')
            if isinstance(node_id, str) and len(node) > 1:
                index.setdefault(node_id, node)
            named = node_types(node)
            if not types.isdisjoint(named):
                found.append(node)
            if 'Recipe' in named:
                continue
            children = list(node.values())
        elif is_array(node):
            children = node
        else:
            continue
        if depth < MAX_DEPTH:
            stack.extend((child, depth + 1) for child in reversed(children[:MAX_LIST]))
    return found, index
