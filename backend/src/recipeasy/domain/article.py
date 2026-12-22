"""A recipe page's article (#310, #311): its introduction, and its step photos paired with the recipe's steps.

Recipe sites put the description and the step photos in the article above the recipe card, not in the recipe
data. `read_article` reads both out of a page; `match_step_photos` says which photo shows which step.

The page is untrusted data (CLAUDE.md, rule 8): nothing in it is fetched, followed or run, only http(s) image
addresses are kept, and what is read has a limit. Like `html_text`, this uses `html.parser` and builds no tree.
"""

import math
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import urldefrag, urljoin

from recipeasy.domain.names import fold

__all__ = ['MAX_PHOTOS', 'MAX_PHOTOS_PER_STEP', 'Article', 'ArticlePhoto', 'match_step_photos', 'read_article']

MAX_PHOTOS_PER_STEP = 6
MAX_PHOTOS = 40  # offered for one recipe

_MAX_BLOCKS = 5_000  # paragraphs, headings and photos read from one page
_MAX_PHOTOS_READ = 300
_MAX_TEXT = 2_000  # characters read of one paragraph
_MAX_ATTRIBUTE = 10_000  # characters read of a class or srcset
_MAX_URL = 2_048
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
# Elements that never hold the article's own text or photos.
_SKIPPED = frozenset(
    {
        *('script', 'style', 'template', 'svg', 'math', 'select', 'iframe', 'object', 'title', 'nav', 'aside'),
        *('footer', 'form', 'button'),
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
# The recipe card, by the names the common recipe plugins and themes give it.
_CARD = re.compile(
    r'(?:wprm-recipe-container|tasty-recipes|mv-create-card|recipe-?card|easyrecipe|zlrecipe)(?:$|[-_])', re.IGNORECASE
)
# "Step 3", "3.", "3) Shape the buns": a heading for one step. "3 tips for soft buns" is not.
_STEP_HEADING = re.compile(r'(?:step\s*)\d{1,2}\b|\d{1,2}\s*(?:[.:)]|$)', re.IGNORECASE)
# Headings of sections whose photos show no step, unless the heading also says how the dish is made.
_OTHER_SECTION = re.compile(
    r'\b(?:ingredients|tips?|faqs?|questions|variations?|substitut\w+|stor(?:e|ing|age)|serve with|serving|why'
    r'|related|more|similar|equipment|options|leftovers|(?:you.?ll|will) need)\b',
    re.IGNORECASE,
)
_METHOD_SECTION = re.compile(r'\b(?:how to make|steps?|step-by-step|instructions|method|directions)\b', re.IGNORECASE)
# "Pro tip: ...", "Tip 2 - ...", but not "Tip in the flour".
_ASIDE = re.compile(r'(?:\w+\W{1,3}){0,2}(?:tips?|notes?)\s*\d*\s*[:–—-]', re.IGNORECASE)
_INGREDIENTS = re.compile(r'ingredients\W*$', re.IGNORECASE)
# Paragraphs around an introduction that are not part of it.
_NOT_INTRODUCTION = re.compile(
    r'\b(?:affiliate|disclosure|privacy policy|commissions?|newsletter|subscribe|inbox|sponsored|in partnership'
    r'|jump to|pin (?:it|this)|share (?:it|this)|leave a comment|\d+ (?:votes|reviews|comments))\b'
    r'|^(?:by|author|(?:last )?(?:updated|published|modified)|posted)\b[^.!?]*$'
    r'|^(?:last )?(?:updated|published|modified|posted)(?: on)?\b.{0,20}\d{4}',
    re.IGNORECASE,
)
_SENTENCE_END = re.compile(r'[.!?…][\W_]*$')
_SIZE_IN_NAME = re.compile(r'-(\d{2,4})x(\d{2,4})\.\w{3,4}$')


@dataclass(frozen=True)
class ArticlePhoto:
    """A photo in the article, with the paragraph before it and the one after it, in the same section.

    Which of the two belongs to the photo depends on the page, and is settled by the recipe's steps
    (`match_step_photos`). A photo with a caption, or in a list item or a numbered section, has that text as both.
    """

    url: str
    alt: str
    before: str | None
    after: str | None


@dataclass(frozen=True)
class Article:
    """What a page's article says: its introduction (paragraphs parted by a blank line), and its photos in order."""

    introduction: str | None
    photos: list[ArticlePhoto]


@dataclass
class _Block:
    """One heading, paragraph, photo or caption of the page, or the place of its recipe card."""

    kind: str  # 'heading', 'text', 'photo', 'caption' or 'card'
    text: str = ''  # a photo's is its alt text
    tag: str = ''
    url: str = ''
    item: int | None = None  # the list item it is in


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
        self._image_read = False  # whether the last image outside <noscript> gave an address
        self._urls: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._skipping:
            self._depth += tag == self._skipping
            return
        values = {name: value or '' for name, value in attrs}
        names = f'{values.get("class", "")} {values.get("id", "")}'[:_MAX_ATTRIBUTE].split()
        card = tag in _CONTAINERS and any(map(_CARD.match, names))
        if card:
            self.end_text()
            self._add(_Block('card'))
        if card or tag in _SKIPPED or tag in _CONTAINERS and any(map(_FURNITURE.match, names)):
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
            if tag in ('li', 'ul', 'ol'):
                self._item = None

    def handle_data(self, data: str) -> None:
        if not self._skipping and not self._in_noscript and self._length < _MAX_TEXT:
            self._chunks.append(data[:_MAX_TEXT])
            self._length += len(data)

    def end_text(self) -> None:
        """Make a block of the text read since the last one, if there is any."""
        text = ' '.join(''.join(self._chunks).split())[:_MAX_TEXT]
        self._chunks, self._length = [], 0
        if text:
            kind = 'heading' if self._tag in _HEADINGS else 'caption' if self._tag == 'figcaption' else 'text'
            self._add(_Block(kind, text, self._tag))

    def _add(self, block: _Block) -> None:
        if len(self.blocks) < _MAX_BLOCKS:
            block.item = self._item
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
        self._add(_Block('photo', ' '.join(values.get('alt', '')[:_MAX_TEXT].split()), url=url))


def _photo_url(values: dict[str, str], base_url: str) -> str | None:
    """The absolute address of an <img>'s photo; None for an icon, a placeholder or an address not http(s)."""
    if _pixels(values.get('width')) < _MIN_WIDTH or _pixels(values.get('height')) < _MIN_HEIGHT:
        return None
    # A lazily loaded image names its photo in a data attribute, its src holding a placeholder.
    sources = [values.get(name, '') for name in ('data-lazy-src', 'data-src', 'data-original', 'src')]
    sources += [_largest(values.get(name, '')) for name in ('data-lazy-srcset', 'data-srcset', 'srcset')]
    for source in sources:
        if not source.strip() or len(source) > _MAX_URL:
            continue
        try:
            url = urldefrag(urljoin(base_url, source.strip())).url
        except ValueError:
            continue
        path = url.partition('?')[0].lower()
        size = _SIZE_IN_NAME.search(path[-20:])
        if size and (int(size[1]) < _MIN_WIDTH or int(size[2]) < _MIN_HEIGHT):
            continue
        if url.lower().startswith(('http://', 'https://')) and not path.endswith(('.svg', '.gif')):
            return url
    return None


def _pixels(size: str | None) -> float:
    """A width or height attribute's number; infinite when it does not say ("100%", "auto", none)."""
    digits = (size or '').strip().removesuffix('px')
    return int(digits) if digits.isdecimal() and len(digits) < 6 else math.inf


def _largest(srcset: str) -> str:
    """The address of the largest image a srcset offers ("a.jpg 300w, b.jpg 1200w"), or ''."""
    best, largest = '', -1.0
    for candidate in re.split(r',\s', srcset[:_MAX_ATTRIBUTE]):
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
    return Article(_introduction(parser.blocks), _photos(parser.blocks))


def _introduction(blocks: list[_Block]) -> str | None:
    """The paragraphs between the main heading and the first section, ingredients or recipe card."""
    paragraphs: list[str] | None = None
    for block in blocks:
        if block.tag == 'h1':
            paragraphs = []  # a second one is the recipe's title, after the site's name
        elif paragraphs is None:
            continue
        elif block.kind in ('heading', 'card') or block.kind == 'text' and _INGREDIENTS.match(block.text):
            break
        elif block.tag == 'p' and _SENTENCE_END.search(block.text) and not _NOT_INTRODUCTION.search(block.text):
            if sum(map(len, paragraphs)) + len(block.text) > _MAX_INTRODUCTION:
                break
            paragraphs.append(block.text)
    text = '\n\n'.join(paragraphs or [])
    return text if len(text) >= _MIN_INTRODUCTION else None


@dataclass
class _Section:
    """A heading and the blocks after it, up to the next heading."""

    heading: str = ''
    blocks: list[_Block] = field(default_factory=list)


def _photos(blocks: list[_Block]) -> list[ArticlePhoto]:
    """The article's photos with the text beside each, without those in sections that show no step.

    What comes after the recipe card is mostly other recipes, so there only a section that says it shows the
    method counts. A section holds its subsections: left out or read together, but for tips inside a method.
    """
    start = next((i for i, block in enumerate(blocks) if block.tag == 'h1'), 0)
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
            if method is None or level <= method:
                shows_steps = _STEP_HEADING.match(block.text) or _METHOD_SECTION.search(block.text)
                method = level if shows_steps else None
                other = not shows_steps and (after_card or _OTHER_SECTION.search(block.text))
            else:
                other = _OTHER_SECTION.search(block.text) and not _STEP_HEADING.match(block.text)
            left_out = level if other else None
            sections.append(_Section(block.text))
        elif left_out is None:
            sections[-1].blocks.append(block)
    return [photo for section in sections for photo in _section_photos(section)]


def _section_photos(section: _Section) -> Iterable[ArticlePhoto]:
    blocks = section.blocks
    texts = [b.text if b.kind == 'text' and not _ASIDE.match(b.text) else None for b in blocks]
    whole = None
    if _STEP_HEADING.match(section.heading):
        whole = _joined([section.heading, *texts])
    in_items: dict[int, list[str | None]] = {}
    for block, text in zip(blocks, texts, strict=True):
        if block.item is not None:
            in_items.setdefault(block.item, []).append(text)
    before = _nearest(texts)
    after = _nearest(texts[::-1])[::-1]
    for i, block in enumerate(blocks):
        if block.kind != 'photo':
            continue
        following = blocks[i + 1] if i + 1 < len(blocks) else None
        caption = following.text if following and following.kind == 'caption' else ''
        own = (
            (caption if len(caption.split()) > 3 else None)  # shorter is a label or a credit
            or whole
            or (_joined(in_items[block.item]) if block.item is not None else None)
        )
        yield ArticlePhoto(block.url, block.text, own or before[i], own or after[i])


def _joined(texts: Iterable[str | None]) -> str | None:
    return ' '.join(text for text in texts if text)[:_MAX_TEXT] or None


def _nearest(texts: list[str | None]) -> list[str | None]:
    """For each place, the last text up to it."""
    last, nearest = None, []
    for text in texts:
        last = text or last
        nearest.append(last)
    return nearest


# ---- pairing photos with steps ----

_MIN_SHARED = 2  # words a photo's text and its step share, at least
_MIN_SCORE = 0.4  # of the shorter one's words, by weight
_CLEAR = 0.8  # of the best score any step has with the photo: order may choose between near equals, no more
_CHAT = 0.7  # a word of the article no step has, next to one only one step has: articles are chatty
_ALT_SHARE = 1.0  # how much a photo's alt text counts next to the text beside it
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
    Whether a photo's text is the one before or after it is decided once for the page, by which gives the higher
    total. A photo is offered only when its text clearly matches, and nothing is offered when fewer than two
    texts do: that is no run of step photos.
    """
    photos = article.photos
    step_words = [_words(step) for step in steps]
    repeated = Counter(photo.alt for photo in photos)  # an alt text on many photos describes none of them
    alts = [_words(photo.alt) if repeated[photo.alt] == 1 else frozenset() for photo in photos]
    texts, pairs, best = [], {}, 0.0
    for beside in ([photo.before for photo in photos], [photo.after for photo in photos]):
        total, found = _pair([_words(text or '') for text in beside], alts, step_words)
        if total > best:
            texts, pairs, best = beside, found, total
    offered: list[list[ArticlePhoto]] = [[] for _ in steps]
    if len({texts[i] for i in pairs}) < 2:
        return offered
    count = 0
    for i, step in pairs.items():
        if len(offered[step]) < MAX_PHOTOS_PER_STEP and count < MAX_PHOTOS:
            offered[step].append(photos[i])
            count += 1
    return offered


def _pair(
    texts: list[frozenset[str]], alts: list[frozenset[str]], steps: list[frozenset[str]]
) -> tuple[float, dict[int, int]]:
    """The best in-order pairing of photos with steps: its total score, and each paired photo's step."""
    known = Counter(word for words in steps for word in words)
    weights = {word: math.log((len(steps) + 1) / count) for word, count in known.items()}
    unknown = _CHAT * math.log(len(steps) + 1)

    def weigh(words: frozenset[str]) -> float:
        return sum(weights.get(word, unknown) for word in words)

    step_weights = [weigh(step) for step in steps]
    # best[s]: the highest total whose last photo is at step s or earlier, and its pairs as a linked list.
    best: list[tuple[float, tuple | None]] = [(0.0, None)] * len(steps)
    for i, (text, alt) in enumerate(zip(texts, alts, strict=True)):
        text_weight, alt_weight = weigh(text), weigh(alt)
        scores = []
        for step, step_weight in zip(steps, step_weights, strict=True):
            shared = text & step
            score = weigh(shared) / min(text_weight, step_weight) if len(shared) >= _MIN_SHARED else 0.0
            if score < _MIN_SCORE:
                score = 0.0
            elif alt:
                score += _ALT_SHARE * weigh(alt & step) / alt_weight
            scores.append(score)
        clear = _CLEAR * max(scores, default=0.0)
        for step in reversed(range(len(steps))):  # last first, so that no photo is paired twice
            if not scores[step] or scores[step] < clear:
                continue
            total = (best[step][0] + scores[step], (i, step, best[step][1]))
            for later in range(step, len(steps)):
                if best[later][0] >= total[0]:
                    break
                best[later] = total
    total, link = best[-1] if best else (0.0, None)
    pairs = {}
    while link is not None:
        i, step, link = link
        pairs[i] = step
    return total, dict(sorted(pairs.items()))
