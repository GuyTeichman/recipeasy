"""The photo a web page names as its own, for a page whose recipe data names none (#433).

Tried in this order, the first address that can be used wins:

1. The page's link preview: `og:image`, `og:image:secure_url`, `twitter:image`, `twitter:image:src`. A tag without an
   address is passed over, and a space in one is encoded.
2. What its schema.org Article or WebPage data names (`schema_org.article_images`).
3. The first photo its article shows before the method (`article.py`), unless it shows a step.

The page is untrusted data (CLAUDE.md, rule 8): nothing is fetched here, only http(s) addresses are kept, and what is
read has a limit.
"""

from collections.abc import Collection, Iterator
from html.parser import HTMLParser
from itertools import islice

from recipeasy.domain.article import Article, photo_address
from recipeasy.domain.schema_org import article_images

__all__ = ['page_photo']

_PREVIEW_TAGS = ('og:image', 'og:image:secure_url', 'twitter:image', 'twitter:image:src')
_MAX_PER_TAG = 10  # addresses read from the tags of one name
_MAX_TAGS = 1_000  # preview tags looked at on one page, with an address or not
_MAX_NAMED = 100  # addresses tried from the page's data


class _PreviewScanner(HTMLParser):
    """Reads the addresses in a page's link preview tags, by the tag's name."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.found: dict[str, list[str]] = {name: [] for name in _PREVIEW_TAGS}
        self._tags = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != 'meta':
            return
        values = dict(attrs)
        content = (values.get('content') or '').strip()
        for attribute in ('property', 'name'):  # sites use either for both kinds
            addresses = self.found.get((values.get(attribute) or '').strip().lower())
            if addresses is None or self._tags >= _MAX_TAGS:
                continue
            self._tags += 1
            if content and len(addresses) < _MAX_PER_TAG:
                addresses.append(content)


def page_photo(document: str, base_url: str, article: Article, of_steps: Collection[str]) -> str | None:
    """The absolute address of the photo a page names or shows as its own, or None; `base_url` is the page's own.

    `article` is the page's, as `read_article` reads it, and `of_steps` holds the photos that show the recipe's steps:
    better no photo of the dish than a step's.
    """
    named = (photo_address(address.strip().replace(' ', '%20'), base_url) for address in _named(document))
    photo = next(filter(None, named), None)
    if photo is None and article.first_photo not in of_steps:
        photo = article.first_photo
    return photo


def _named(document: str) -> Iterator[str]:
    """The addresses the page's link preview, then its data, give for its photo."""
    scanner = _PreviewScanner()
    try:
        scanner.feed(document)
        scanner.close()
    except (ValueError, AssertionError, IndexError):  # html.parser on hostile input; what was read is kept
        pass
    for addresses in scanner.found.values():
        yield from addresses
    yield from islice(article_images(document), _MAX_NAMED)
