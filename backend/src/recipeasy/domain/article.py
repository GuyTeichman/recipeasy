"""A recipe page's article (#310, #311): its introduction, and its step photos paired with the recipe's steps.

Recipe sites put the description and the step photos in the article above the recipe card, not in the recipe
data. `read_article` reads both out of a page; `match_step_photos` says which photo shows which step.

The page is untrusted data (AGENTS.md, rule 8): nothing in it is fetched, followed or run, only http(s) image
addresses are kept, and what is read has a limit. Like `html_text`, this uses `html.parser` and builds no tree.
"""

import math
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from html.parser import HTMLParser
from itertools import groupby
from typing import Literal
from urllib.parse import urldefrag, urljoin, urlsplit

from recipeasy.domain.draft import clean_text
from recipeasy.domain.html_text import strip_html
from recipeasy.domain.limits import MAX_URL
from recipeasy.domain.names import fold

__all__ = [
    'MAX_PHOTOS',
    'MAX_PHOTOS_PER_STEP',
    'Article',
    'ArticlePhoto',
    'match_step_photos',
    'photo_address',
    'read_article',
]

MAX_PHOTOS_PER_STEP = 6
MAX_PHOTOS = 40  # offered for one recipe

_MAX_BLOCKS = 5_000  # paragraphs, headings and photos read from one page
_MAX_PHOTOS_READ = 300
_MAX_TEXT = 2_000  # characters read of one paragraph
_MAX_INTRODUCTION = 3_000
_MIN_INTRODUCTION = 60  # shorter than this is a stray line, not an introduction
_MIN_WIDTH, _MIN_HEIGHT = 200, 150  # pixels; anything smaller is an icon, an avatar or a thumbnail

_HEADINGS = {f'h{level}': level for level in range(1, 7)}
# Elements that end one stretch of text and start another. `<br>` does not: it is a space here.
_BLOCKS = frozenset(
    {
        *('address', 'article', 'aside', 'blockquote', 'dd', 'div', 'dl', 'dt', 'figcaption', 'figure', 'header'),
        *('hr', 'li', 'main', 'ol', 'p', 'pre', 'section', 'table', 'td', 'th', 'tr', 'ul', *_HEADINGS),
    }
)
# Those that group a photo with its text, as a column or a table row does.
_GROUPS = frozenset({'article', 'div', 'section', 'table', 'tr'})
# Elements that never hold the article's own text or photos.
_SKIPPED = frozenset(
    {
        *('script', 'style', 'template', 'svg', 'math', 'select', 'iframe', 'object', 'title', 'nav', 'aside'),
        *('footer', 'button'),
    }
)
# Elements skipped for their class or id, when one of these words starts it (after a common prefix).
_CONTAINERS = frozenset({'div', 'section', 'ul', 'ol'})
_FURNITURE = re.compile(
    r'(?:(?:entry|post|site|page|article|block|widget|wp-block|social|genesis)-)?'
    r'(?:comment|respond|related|sidebar|author|shar(?:e|ing)|social|newsletter|subscribe|popup|modal'
    r'|(?:toc|table-of-contents|nav|footer|breadcrumbs?)(?:$|[-_]))',
    re.IGNORECASE,
)
# The recipe card, by the names the common recipe plugins and themes give it; not the links that jump to it.
_CARD = re.compile(
    r'(?!.*(?:jump|link|button))'
    r'(?:wprm-recipe-container|tasty-recipes|mv-create-card|recipe-?card|easyrecipe|zlrecipe)(?:$|[-_])',
    re.IGNORECASE,
)
# "Step 3", "3.", "3) Shape the buns": a heading for one step. "3 tips for soft buns" is not.
_STEP_HEADING = re.compile(r'(?:step|שלב)\s*\d{1,2}\b|\d{1,2}\s*(?:[.:)]|$)', re.IGNORECASE)
# In English and Hebrew, as are the other sections' names.
_METHOD_SECTION = re.compile(
    r'\b(?:how to make|steps?|instructions|method|directions|אופן ה?הכנה|הוראות|שלבי|ה?שלבים|איך מכינים)\b',
    re.IGNORECASE,
)
# Headings of sections whose photos show no step, unless the heading also says how the dish is made.
_OTHER_SECTION = re.compile(
    r'\b(?:ingredients|tips?|faqs?|questions|variations?|substitut\w+|stor(?:e|ing|age)|serve with|serving|why'
    r'|related|more|similar|equipment|options|leftovers|need|goes? in(?:to)?|players|shopping|before you|ahead'
    r'|ה?(?:מצרכים|מרכיבים|רכיבים|טיפים|טיפ|שאלות|וריאציות|אחסון|הגשה|קשורים|נוספים|דומים|ציוד|קניות)|עוד)\b',
    re.IGNORECASE,
)
# "Pro tip: ...", "Tip 2 - ...", but not "Tip in the flour".
_ASIDE = re.compile(r'(?:\w+\W{1,3}){0,2}(?:tips?|notes?)\s*\d*\s*[:–—-]', re.IGNORECASE)
_INGREDIENTS = re.compile(r'ingredients\W*$', re.IGNORECASE)
# Paragraphs around an introduction that are not part of it.
_NOT_INTRODUCTION = re.compile(
    r'\b(?:affiliate|disclosure|privacy policy|commissions?|newsletter|subscribe|inbox|sponsored|in partnership'
    r'|amazon associate|qualifying purchases|advertisements?|jump to|scroll (?:down|to)|leave a comment'
    r'|\d+ (?:votes|reviews|comments))\b'
    r'|^(?:share|pin|save|print|rate) (?:it|this)\b'
    r'|^(?:written|reviewed|posted|published|updated) by\b'
    r'|^(?:by|author)\b.{0,60}$'
    r'|^(?:last )?(?:updated|published|modified|posted)\b.{0,20}\d{4}',
    re.IGNORECASE,
)
_SENTENCE_END = re.compile(r'[.!?…][\W_]*$')
# An address that names an image file, in its path or, through a resizer, its query; a tracking pixel's seldom does.
_PHOTO_NAME = re.compile(r'\.(?:jpe?g|png|webp)\b', re.IGNORECASE)
_SIZE_IN_NAME = re.compile(r'-(\d{2,4})x(\d{2,4})\.\w{3,4}$')


@dataclass(frozen=True)
class ArticlePhoto:
    """A photo in the article, with the paragraph before it and the one after it, in the same section.

    Which of the two belongs to the photo depends on the page, and is settled by the recipe's steps
    (`match_step_photos`). A photo with a caption, or in a list item or a numbered section, has that text as both.
    `grouped` is the side it shares the smaller part of the page with, such as a column or a table row.
    """

    url: str
    alt: str
    before: str | None
    after: str | None
    grouped: Literal['before', 'after'] | None = None


@dataclass(frozen=True)
class Article:
    """What a page's article says: its introduction (paragraphs parted by a blank line), its photos that may show a
    step, in order, and the address of the first photo it shows at all, likely the dish's (#433)."""

    introduction: str | None
    photos: list[ArticlePhoto]
    first_photo: str | None = None


@dataclass
class _Block:
    """One heading, paragraph, photo or caption of the page, or the place of its recipe card."""

    kind: str  # 'heading', 'text', 'photo', 'caption' or 'card'
    text: str = ''  # a photo's is its alt text
    tag: str = ''
    url: str = ''
    item: int | None = None  # the list item it is in
    depth: int = 0  # how many groups it is in
    shared: int = 0  # how many of them the block before it is in too


# ---- reading the page ----


class _ArticleParser(HTMLParser):
    """Reads a page into blocks in order, without its navigation, comments, sharing buttons and recipe card."""

    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[_Block] = []
        self._base_url = base_url
        self._tag = ''  # the block element the current text is in
        self._chunks: list[str] = []
        self._length = 0
        self._item: int | None = None
        self._items = 0
        # The skipped element open here and how many of its tag are: enough to find its end without a tree.
        self._skipping: str | None = None
        self._depth = 0
        self._in_noscript = False
        self._groups = self._shared = 0  # groups open here, and the fewest since the last block
        self._started = False  # whether a main heading was read: what is opened before it wraps the page
        self._image_read = False  # whether the last image outside <noscript> gave an address
        self._urls: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._skipping:
            self._depth += tag == self._skipping
            return
        values = {name: value or '' for name, value in attrs}
        names = f'{values.get("class", "")} {values.get("id", "")}'.split()
        named = self._started and tag in _CONTAINERS
        card = named and any(map(_CARD.match, names))
        if card:
            self.end_text()
            self._add(_Block('card'))
        furniture = named and any(map(_FURNITURE.match, names)) or self._started and tag == 'form'
        if card or furniture or tag in _SKIPPED:
            self._skipping, self._depth = tag, 1
        elif tag == 'noscript':
            self._in_noscript = True
        elif tag == 'img':
            self._add_image(values)
        elif tag == 'br':
            self._chunks.append(' ')
        elif tag in _BLOCKS:
            self.end_text()
            self._tag = tag
            self._started |= tag == 'h1'
            self._groups += tag in _GROUPS
            if tag == 'li':
                self._items += 1
                self._item = self._items

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in _SKIPPED:  # a self-closed one skips nothing
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        if self._skipping:
            self._depth -= tag == self._skipping
            if not self._depth:
                self._skipping = None
        elif tag == 'noscript':
            self._in_noscript = False
        elif tag in _BLOCKS:
            self.end_text()
            self._tag = ''
            if tag in _GROUPS and self._groups:
                self._groups -= 1
                self._shared = min(self._shared, self._groups)
            if tag in ('li', 'ul', 'ol'):
                self._item = None

    def handle_data(self, data: str) -> None:
        if not self._skipping and not self._in_noscript and self._length < _MAX_TEXT:
            self._chunks.append(data[:_MAX_TEXT])
            self._length += len(data)

    def end_text(self) -> None:
        """Make a block of the text read since the last one, if there is any."""
        text = _plain(''.join(self._chunks))
        self._chunks, self._length = [], 0
        if text:
            kind = 'heading' if self._tag in _HEADINGS else 'caption' if self._tag == 'figcaption' else 'text'
            self._add(_Block(kind, text, self._tag))

    def _add(self, block: _Block) -> None:
        if len(self.blocks) < _MAX_BLOCKS:
            block.item, block.depth, block.shared = self._item, self._groups, self._shared
            self._shared = self._groups
            self.blocks.append(block)

    def _add_image(self, values: dict[str, str]) -> None:
        if self._in_noscript and self._image_read:
            return  # the fallback of a lazily loaded image that was read already
        url = _photo_url(values, self._base_url)
        if not self._in_noscript:
            self._image_read = url is not None
        if url is None or url in self._urls or len(self._urls) >= _MAX_PHOTOS_READ:
            return
        self._urls.add(url)
        self.end_text()
        self._add(_Block('photo', _plain(values.get('alt', '')), url=url))


def _plain(text: str) -> str:
    """A text as other imported ones are kept: on one line, cleaned, without markup the page escaped twice."""
    return ' '.join(clean_text(strip_html(text[:_MAX_TEXT])).split())


def _photo_url(values: dict[str, str], base_url: str) -> str | None:
    """The absolute address of an <img>'s photo; None for an icon, a placeholder or an address not http(s)."""
    if _pixels(values.get('width')) < _MIN_WIDTH or _pixels(values.get('height')) < _MIN_HEIGHT:
        return None
    # A lazily loaded image names its photo in a data attribute, its src holding a placeholder.
    sources = [values.get(name, '') for name in ('data-lazy-src', 'data-src', 'data-original', 'src')]
    sources += [_largest(values.get(name, '')) for name in ('data-lazy-srcset', 'data-srcset', 'srcset')]
    return next(filter(None, (photo_address(source, base_url) for source in sources)), None)


def photo_address(source: str, base_url: str) -> str | None:
    """The absolute address `source` gives on the page at `base_url`; None if it is not a plain http(s) one, or its
    name says it is no photo (a drawing, an animation, a thumbnail)."""
    if not source.strip() or len(source) > MAX_URL:
        return None
    try:
        url = urldefrag(urljoin(base_url, source.strip())).url
        parts = urlsplit(url)
        named = parts.scheme in ('http', 'https') and parts.hostname and parts.username is None
        usable = named and parts.port != 0
    except ValueError:  # not an address, or its port is no port
        return None
    path = url.partition('?')[0].lower()
    size = _SIZE_IN_NAME.search(path[-20:])
    if size and (int(size[1]) < _MIN_WIDTH or int(size[2]) < _MIN_HEIGHT):
        return None
    if usable and url.isprintable() and ' ' not in url and not path.endswith(('.svg', '.gif')):
        return url
    return None


def _pixels(size: str | None) -> float:
    """A width or height attribute's number; infinite when it does not say ("100%", "auto", none)."""
    digits = (size or '').strip().removesuffix('px')
    return int(digits) if digits.isdecimal() and len(digits) < 6 else math.inf


def _largest(srcset: str) -> str:
    """The address of the largest image a srcset offers ("a.jpg 300w, b.jpg 1200w"), or ''."""
    best, largest = '', -1.0
    for candidate in re.split(r',\s', srcset):
        url, _, size = candidate.strip().partition(' ')
        digits = size.strip()[:-1]
        width = float(digits) if re.fullmatch(r'\d{1,6}(?:\.\d{1,3})?', digits) else 0.0
        if width > largest:
            best, largest = url, width
    return best


def read_article(document: str, base_url: str) -> Article:
    """Read a page's article: its introduction and its photos, whose addresses are made absolute with `base_url`."""
    parser = _ArticleParser(base_url)
    try:
        parser.feed(document)
        parser.close()
    except (ValueError, AssertionError, IndexError):  # html.parser on hostile input; what was read is kept
        pass
    parser.end_text()
    return Article(_introduction(parser.blocks), _photos(parser.blocks), _first_photo(parser.blocks))


def _introduction(blocks: list[_Block]) -> str | None:
    """The paragraphs between the main heading and the first section, ingredients or recipe card.

    Another main heading starts anew while none were found: the first was the site's name. The first heading
    after it may be a subtitle.
    """
    paragraphs: list[str] = []
    started = reading = subtitle = False
    length = 0
    for block in blocks:
        section = block.kind == 'heading' and (_METHOD_SECTION.search(block.text) or _OTHER_SECTION.search(block.text))
        if block.tag == 'h1' and not (started and section) and (reading or length < _MIN_INTRODUCTION):
            paragraphs, length, started, reading, subtitle = [], 0, True, True, False
        elif not reading:
            continue
        elif block.kind == 'heading' and not (section or subtitle or paragraphs):
            subtitle = True
        elif block.kind in ('heading', 'card') or block.kind == 'text' and _INGREDIENTS.match(block.text):
            reading = False
        elif block.tag == 'p' and _SENTENCE_END.search(block.text[-20:]) and not _NOT_INTRODUCTION.search(block.text):
            length += len(block.text) + 2
            if length > _MAX_INTRODUCTION:
                break
            paragraphs.append(block.text)
    text = '\n\n'.join(paragraphs)
    return text if len(text) >= _MIN_INTRODUCTION else None


@dataclass
class _Section:
    """A heading and the blocks after it, up to the next heading."""

    heading: str = ''
    is_method: bool = False
    blocks: list[_Block] = field(default_factory=list[_Block])


def _photos(blocks: list[_Block]) -> list[ArticlePhoto]:
    """The article's photos with the text beside each, without those in sections that show no step.

    When a heading says where the method is, nothing before it counts. Sections named for something else never do,
    and after the recipe card, where other recipes follow, only the method does.
    """
    start = next((i for i, block in enumerate(blocks) if block.tag == 'h1'), len(blocks))
    sections = [_Section()]
    method: int | None = None  # the level of the heading that opened the method section being read
    left_out: int | None = None  # and of the one that opened a section left out
    after_card = False
    for block in blocks[start:]:
        if block.kind == 'card':
            after_card, method, left_out = True, None, len(_HEADINGS)
        elif block.kind == 'heading':
            level = _HEADINGS[block.tag]
            if left_out is not None and level > left_out:
                continue
            step = _STEP_HEADING.match(block.text)
            other = not step and _OTHER_SECTION.search(block.text)
            if method is None or level <= method:
                # The page's title may well say "how to make" the dish.
                shows_steps = level > 1 and (step or _METHOD_SECTION.search(block.text))
                method = level if shows_steps else None
                other = not shows_steps and (after_card or other)
            left_out = level if other else None
            sections.append(_Section(block.text, method is not None))
        elif left_out is None:
            sections[-1].blocks.append(block)
    with_photos = [section for section in sections if any(block.kind == 'photo' for block in section.blocks)]
    first = next((i for i, section in enumerate(with_photos) if section.is_method), 0)
    return [photo for section in with_photos[first:] for photo in _section_photos(section)]


def _first_photo(blocks: list[_Block]) -> str | None:
    """The first photo after the article's main heading and before its method or recipe card, not in a section named
    for something else.

    As in `_introduction`, another main heading starts anew while little was read: the first was the site's name.
    One that may as well name a section leaves it unclear which photo is the article's: none is taken.
    """
    photo: str | None = None
    left_out: int | None = None  # the level of the heading that opened a section left out
    started = False
    length = 0
    for block in blocks:
        method = block.kind == 'heading' and (_STEP_HEADING.match(block.text) or _METHOD_SECTION.search(block.text))
        other = block.kind == 'heading' and not method and _OTHER_SECTION.search(block.text)
        if block.tag == 'h1':
            if started and (method or other or length >= _MIN_INTRODUCTION):
                return None  # or it is another article's, and this one shows no photo
            photo, left_out, started, length = None, None, True, 0
        elif not started:
            continue
        elif method or block.kind == 'card':
            break
        elif block.kind == 'heading':
            level = _HEADINGS[block.tag]
            if left_out is None or level <= left_out:
                left_out = level if other else None
        elif block.kind == 'photo' and photo is None and left_out is None and _PHOTO_NAME.search(block.url):
            photo = block.url
        elif block.kind == 'text' and block.item is None:  # a list may be the site's menu
            length += len(block.text)
        if length >= _MIN_INTRODUCTION and photo is not None:
            break
    return photo


def _section_photos(section: _Section) -> Iterable[ArticlePhoto]:
    blocks = [b for b in section.blocks if b.kind != 'text' or not _ASIDE.match(b.text)]
    whole = None
    if _STEP_HEADING.match(section.heading):
        whole = _joined([section.heading, *(b.text for b in blocks if b.kind == 'text')])
    in_items: dict[int, list[str]] = {}
    for block in blocks:
        if block.item is not None and block.kind == 'text':
            in_items.setdefault(block.item, []).append(block.text)
    # Stretches of photos and of paragraphs, in turn.
    beside = [i for i, block in enumerate(blocks) if block.kind in ('photo', 'text')]
    runs = [list(run) for _, run in groupby(beside, key=lambda i: blocks[i].kind)]
    for n, run in enumerate(runs):
        if blocks[run[0]].kind != 'photo':
            continue
        # Which of several photos goes with which of several paragraphs, the page does not say.
        earlier = runs[n - 1][-1] if n and 1 in (len(run), len(runs[n - 1])) else None
        later = runs[n + 1][0] if n + 1 < len(runs) and 1 in (len(run), len(runs[n + 1])) else None
        for i in run:
            following = blocks[i + 1] if i + 1 < len(blocks) else None
            caption = following.text if following and following.kind == 'caption' else ''
            own = (
                (caption if len(caption.split()) > 3 else None)  # shorter is a label or a credit
                or whole
                or _joined(in_items.get(blocks[i].item or 0, []))
            )
            before = None if earlier is None else blocks[earlier].text
            after = None if later is None else blocks[later].text
            grouped = None
            if earlier is not None and later is not None:
                apart = _apart(blocks[earlier : i + 1]) - _apart(blocks[i : later + 1])
                grouped = 'before' if apart < 0 else 'after' if apart > 0 else None
            yield ArticlePhoto(blocks[i].url, blocks[i].text, own or before, own or after, None if own else grouped)


def _apart(blocks: list[_Block]) -> int:
    """How many groups hold only one of the first and the last block: 0 when they are side by side."""
    shared = min(block.shared for block in blocks[1:])
    return blocks[0].depth + blocks[-1].depth - 2 * shared


def _joined(texts: Iterable[str]) -> str | None:
    return ' '.join(texts)[:_MAX_TEXT] or None


# ---- pairing photos with steps ----

_MIN_SHARED = 2  # words a photo's text and its step share, at least
_MIN_SCORE = 0.4  # of the shorter one's words, by weight
_CLEAR = 0.8  # of the best score any step has with the photo: order may choose between near equals, no more
_CHAT = 0.7  # a word of the article no step has, next to one only one step has: articles are chatty
_SURE = 0.75  # by how much one side must fit better, a text it matches counting 1 and an alt text that fits up to 1
_STOP_WORDS = frozenset(
    'a about after again all an and any are as at be been before but by can do dont for from get have here how i if in'
    ' into is it its just like make more my need no not now of off on one or our out over recipe so some step that'
    ' the their them then there these they this those to too until up use using we when while will with you'
    ' your'.split()
)


def _words(text: str) -> frozenset[str]:
    """The words of a text that say something, endings taken off, so "kneading" is "knead"; no numbers."""
    words = (word for word in fold(text[:_MAX_TEXT]).split() if len(word) > 1 and not word[0].isdigit())
    return frozenset(re.sub(r'(?<=...)(?:ing|ed|es|s|e)$', '', word) for word in words if word not in _STOP_WORDS)


def match_step_photos(article: Article, steps: list[str]) -> list[list[ArticlePhoto]]:
    """The photos to offer for each step, in the article's order: one list for each of `steps`, often empty.

    An article tells the recipe's steps again in its own words, in the same order. So each photo's text is scored
    against each step by the words they share, rare ones counting more, and the pairing with the highest total
    that never goes back a step is taken. A photo's alt text helps to choose between steps its text matches.

    A photo is offered only when its text clearly matches, and nothing is offered when fewer than two texts do:
    that is no run of step photos. Whether a photo's text is the one before or after it is decided once for the
    page (`_side`); when that is not clear, only photos both sides give the same step are offered.
    """
    photos = article.photos
    step_words = [_words(step) for step in steps]
    alts = [_words(photo.alt) for photo in photos]
    before = _pair([photo.before for photo in photos], alts, step_words)
    after = _pair([photo.after for photo in photos], alts, step_words)
    side = _side(photos, before, after)
    pairs = before[1] if side == 'before' else after[1]
    texts = {i: photos[i].before if side == 'before' else photos[i].after for i in pairs}
    if side is None:
        pairs = {i: step for i, step in pairs.items() if before[1].get(i) == step}
    else:
        pairs = _without_dish(pairs, texts, side, photos)
    offered: list[list[ArticlePhoto]] = [[] for _ in steps]
    if len({texts[i] for i in pairs}) < 2:
        return offered
    count = 0
    for i, step in pairs.items():
        if len(offered[step]) < MAX_PHOTOS_PER_STEP and count < MAX_PHOTOS:
            offered[step].append(photos[i])
            count += 1
    return offered


_Side = Literal['before', 'after']


def _side(
    photos: list[ArticlePhoto], before: tuple[float, dict[int, int]], after: tuple[float, dict[int, int]]
) -> _Side | None:
    """The side a page's photos have their text on; None when it does not show.

    What most photos are grouped with decides. Else the side that uses more of the texts, and fits the alt texts
    better: a run with a photo at one end only fits one side better, but one with a photo at both ends (one may be
    the finished dish) or at neither fits both.
    """
    paired = [photos[i] for i in before[1].keys() | after[1].keys()]
    grouped = Counter(photo.grouped for photo in paired if photo.before and photo.after)
    lean = grouped['after'] - grouped['before']
    if 2 * abs(lean) <= grouped.total():
        lean = after[0] - before[0]
        if abs(lean) < _SURE:
            return None
    return 'after' if lean > 0 else 'before'


def _without_dish(
    pairs: dict[int, int], texts: dict[int, str | None], side: _Side, photos: list[ArticlePhoto]
) -> dict[int, int]:
    """The pairs without a likely photo of the finished dish: at the open end of the run, past the last text or
    before the first, a text keeps no more photos than any other text has."""
    if not pairs:
        return pairs
    sizes = Counter(texts.values())
    end = texts[max(pairs) if side == 'before' else min(pairs)]
    most = max((size for text, size in sizes.items() if text != end), default=0)
    group = [i for i in pairs if texts[i] == end and photos[i].before != photos[i].after]
    dropped = group[most:] if side == 'before' else group[: max(0, len(group) - most)]
    return {i: step for i, step in pairs.items() if i not in dropped}


# A pairing as a linked list, last pair first: (photo index, step index, the pairs before it).
type _Pairs = tuple[int, int, _Pairs | None]


def _pair(
    texts: list[str | None], alts: list[frozenset[str]], steps: list[frozenset[str]]
) -> tuple[float, dict[int, int]]:
    """The best in-order pairing of photos with steps: how many texts it uses, plus how well the photos' alt texts
    fit (up to 1 each), and each paired photo's step."""
    known = Counter(word for words in steps for word in words)
    weights = {word: math.log((len(steps) + 1) / count) for word, count in known.items()}
    unknown = _CHAT * math.log(len(steps) + 1)

    def weigh(words: frozenset[str]) -> float:
        return sum(weights.get(word, unknown) for word in words)

    step_weights = [weigh(step) for step in steps]
    # best[s]: the highest total whose last photo is at step s or earlier, and its pairs as a linked list.
    best: list[tuple[float, _Pairs | None]] = [(0.0, None)] * len(steps)
    for i, alt in enumerate(alts):
        text = _words(texts[i] or '')
        text_weight, alt_weight = weigh(text), weigh(alt)
        scores: list[float] = []
        for step, step_weight in zip(steps, step_weights, strict=True):
            shared = text & step
            score = weigh(shared) / min(text_weight, step_weight) if len(shared) >= _MIN_SHARED else 0.0
            if score < _MIN_SCORE:
                score = 0.0
            elif alt:
                score += weigh(alt & step) / alt_weight
            scores.append(score)
        clear = _CLEAR * max(scores, default=0.0)
        for step in reversed(range(len(steps))):  # last first, so that no photo is paired twice
            if not scores[step] or scores[step] < clear:
                continue
            total: tuple[float, _Pairs | None] = (best[step][0] + scores[step], (i, step, best[step][1]))
            for later in range(step, len(steps)):
                if best[later][0] >= total[0]:
                    break
                best[later] = total
    link = best[-1][1] if best else None
    pairs: dict[int, int] = {}
    while link is not None:
        i, step, link = link
        pairs[i] = step
    fits = sum(weigh(alts[i] & steps[step]) / weigh(alts[i]) for i, step in pairs.items() if alts[i])
    return len({texts[i] for i in pairs}) + fits, dict(sorted(pairs.items()))
