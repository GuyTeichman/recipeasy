"""Building a draft from a page's schema.org Recipe (#41), and reading a line, a yield and a region as any draft does.

`schema_org` finds the Recipe on a page (`find_recipe`) and `recipe_draft` maps it to a draft. The other readers
here are shared by every import: `draft_line` reads one ingredient line, `read_yield` and `split_yields` a yield,
`infer_draft_region` the region. The page is untrusted data (AGENTS.md, rule 8), read only through the limits and
readers of `schema_org_values`.

The draft `recipe_draft` gives (draft version 1, see `domain/draft.py`):

- Title, description, yield or servings, times (ISO 8601 durations, refused when not one: left unset and
  marked low), tags from the recipe's category (type) and cuisine (except a name of a
  derived tag, such as "Vegan" or "Gluten-free", which is dropped: those are derived, never claimed), the
  image URL (http or https only).
- Each ingredient line parsed (`ingredient_parser`), its parts' confidences carried over (only those below
  high). A line with a low part, or an unparsed one, must be fixed by hand before saving; matching to the
  catalogue is left to #43. A line ending in a colon ("For the icing:") labels the group of the lines after it.
- Steps from text (one per line) or `HowToStep`s, through `HowToSection`s (whose name heads their first step)
  and nested lists; `HowToTip`s go to the notes, after the author's name.
- The source is the page's final URL; the region is inferred from the lines, steps and ingredient names as
  the page writes them (`regions.infer_region`) and marked inferred.
"""

import math
import re
from collections import Counter
from collections.abc import Iterator
from typing import Any

from recipeasy.domain import draft as draft_schema
from recipeasy.domain.derived_tags import tag_definitions
from recipeasy.domain.ingredient_parser import (
    MAX_LINE_LENGTH,
    Confidence,
    ParsedLine,
    ParseStatus,
    parse_ingredient_line,
)
from recipeasy.domain.limits import MAX_URL
from recipeasy.domain.names import name_key
from recipeasy.domain.ranges import QuantityTextError, leading_amount, quantity_from_text, range_low_end
from recipeasy.domain.recipe import MAX_EXTRA_YIELDS, IngredientLine, Step, is_multiple_unit, same_measure
from recipeasy.domain.regions import infer_region
from recipeasy.domain.schema_org_values import (
    MAX_DEPTH,
    MAX_LIST,
    MAX_NODES,
    MAX_TAGS_PER_KIND,
    FoundRecipe,
    alternate_name,
    clean,
    deref,
    is_array,
    is_object,
    list_entries,
    node_types,
    parse_duration,
    plain,
)

__all__ = [
    'draft_line',
    'infer_draft_region',
    'measured_apart',
    'read_extra_yield',
    'read_yield',
    'recipe_draft',
    'recipe_step_images',
    'split_yields',
]


# A yield read as servings: "8", "Serves 4-6", "Servings: 6", "6 to 8 servings", "4 portions".
_SERVINGS = re.compile(
    r'(?:serves\s+|servings?:?\s*)?(?P<low>\d{1,4})(?:\s*(?:-|–|—|to)\s*(?P<high>\d{1,4}))?'
    r'(?:\s+(?P<word>servings?|portions?|people|persons))?',
    re.IGNORECASE,
)
# A yield read as an amount: "24 cookies", "1.5 kg", "2 loaves".
_AMOUNT = re.compile(
    r'(?:makes\s+)?(?P<quantity>\d{1,6}(?:[.,]\d{1,2})?)\s*(?P<unit>[^\W\d_][^\d]{0,60})', re.IGNORECASE
)


def _tag_words(name: str) -> str:
    """A tag name as compared with the derived tags: its name key, hyphens and underscores read as spaces."""
    return ' '.join(re.sub(r'[-_‐‑–]', ' ', name_key(name)).split())


# Every derived tag's key and label ("gluten_free", "Gluten free"), as compared. A page's category or cuisine
# naming one ("Vegan", "Gluten-Free") is dropped: diet and allergen tags are derived from the ingredients,
# never taken on a page's word (rule 7).
_DERIVED_TAG_WORDS = frozenset(
    _tag_words(text) for tag in tag_definitions(kitniyot=True) for text in (tag.key, tag.label)
)
_HTTP_URL = re.compile(r'https?://[^\s<>"]+', re.IGNORECASE)
_LOW, _MEDIUM = Confidence.LOW.value, Confidence.MEDIUM.value


# ---- the draft ----


class _Draft:
    """A draft being filled from one Recipe node."""

    def __init__(self, node: dict[str, Any], index: dict[str, Any], url: str) -> None:
        self.node, self.index = node, index
        self.draft = draft_schema.empty_draft()
        self.confidence: dict[str, str] = self.draft['confidence']
        self.notes: list[str] = []  # the page's tips, in order
        self._notes_length = 0
        self._cleaned: dict[tuple[int, bool], str | None] = {}
        self._first_texts: dict[tuple[int, bool], str | None] = {}
        self._first_images: dict[int, str | None] = {}
        self._durations: dict[int, int | None] = {}
        self.draft['source'] = self._fit('source', url, draft_schema.MAX_TEXT)

    def _fit(self, field: str, text: str | None, limit: int) -> str | None:
        """`text` cut to `limit` characters; a cut field is marked low, as something written was not kept."""
        if text is not None and len(text) > limit:
            self.confidence[field] = _LOW
            return text[:limit].rstrip()
        return text

    def get(self, key: str) -> Any:
        return self.node.get(key)

    # Any number of `@id` references may lead to one long text, and removing its markup is the costly part of reading
    # a page: so each value is cleaned once, known by its identity (the page's values live as long as this draft).

    def _text(self, value: Any, *, single_line: bool = True) -> str | None:
        """The clean text of a value, or of the node it refers to."""
        value = deref(value, self.index)
        key = (id(value), single_line)
        if key not in self._cleaned:
            self._cleaned[key] = clean(plain(value), single_line=single_line)
        return self._cleaned[key]

    def _first_text(self, value: Any, *, single_line: bool = True) -> str | None:
        """The first entry of a value that has text, as clean text."""
        key = (id(value), single_line)
        if key not in self._first_texts:
            texts = (self._text(entry, single_line=single_line) for entry in list_entries(value))
            self._first_texts[key] = next((text for text in texts if text is not None), None)
        return self._first_texts[key]

    def build(self) -> dict[str, Any]:
        d = self.draft
        title = self._first_text(self.get('name')) or self._first_text(self.get('headline'))
        d['title'] = self._fit('title', title, draft_schema.MAX_NAME)
        # Other names the page gives it (#270), each as plain text: only ever suggested to the cook. Only text, or an
        # object whose name is text, is a name ("alternateName": 4 is none), and only the first entries are read.
        entries = list_entries(self.get('alternateName'))[: draft_schema.ALIAS_ENTRIES_READ]
        named = {id(node): node for node in (deref(entry, self.index) for entry in entries)}  # each one cleaned once
        names = [clean(alternate_name(node)) for node in named.values()]
        d['alias_suggestions'] = draft_schema.suggested_aliases(names, d['title'])
        description = self._first_text(self.get('description'), single_line=False)
        d['description'] = self._fit('description', description, draft_schema.MAX_TEXT)
        self._yield()
        self._times()
        self._tags()
        self._image()
        self._lines()
        self._steps()
        self._author_and_notes()
        self._region()
        return d

    # -- yield and servings --

    def _yield(self) -> None:
        """Servings and a yield amount from `recipeYield`, one value or several ("4", "4 servings", "1 loaf")."""
        texts = [clean(plain(entry)) for entry in list_entries(self.get('recipeYield') or self.get('yield'))]
        fields, confidence = read_yield([text for text in texts if text])
        self.draft.update(fields)
        self.confidence.update(confidence)

    # -- times --

    def _times(self) -> None:
        durations: dict[str, tuple[str | None, int | None]] = {}
        for key in ('prepTime', 'cookTime', 'totalTime'):
            raw = self._first_text(self.get(key))
            durations[key] = (raw, parse_duration(raw) if raw is not None else None)
        prep, cook, total = (durations[key] for key in ('prepTime', 'cookTime', 'totalTime'))
        d = self.draft
        # Prep time is the nearest schema.org has to work time (the cook's hands-on time), but it is not the
        # same: cooking may need hands too. So it is kept, marked medium.
        if prep[1]:
            d['work_time_s'] = prep[1]
            self.confidence['work_time_s'] = _MEDIUM
        elif prep[0] is not None and prep[1] is None:
            self.confidence['work_time_s'] = _LOW
        if total[1]:
            d['total_time_s'] = total[1]
        elif total[0] is not None and total[1] is None:
            self.confidence['total_time_s'] = _LOW
        elif prep[1] and cook[1]:
            d['total_time_s'] = prep[1] + cook[1]  # no total given: prep then cook, which may overlap
            self.confidence['total_time_s'] = _MEDIUM

    # -- tags and image --

    def _tags(self) -> None:
        tags: list[dict[str, str]] = []
        for key, kind in (('recipeCategory', 'type'), ('recipeCuisine', 'cuisine')):
            names: dict[str, str] = {}  # by its casefold, so a repeat costs nothing
            for entry in list_entries(self.get(key)):
                if len(names) >= MAX_TAGS_PER_KIND:
                    break
                for name in (clean(plain(entry)) or '').split(','):
                    name = name.strip()
                    if (
                        name
                        and len(name) <= draft_schema.MAX_NAME
                        and len(names) < MAX_TAGS_PER_KIND
                        and _tag_words(name) not in _DERIVED_TAG_WORDS
                    ):
                        names.setdefault(name.casefold(), name)
            tags.extend({'name': name, 'kind': kind} for name in names.values())
        self.draft['tags'] = tags

    def _image(self) -> None:
        self.draft['image_url'] = next(self.image_urls(self.get('image')), None)

    def _first_image(self, value: Any) -> str | None:
        """The first address an `image` value names; its entries are looked through once, as texts are."""
        if id(value) not in self._first_images:
            self._first_images[id(value)] = next(self.image_urls(value), None)
        return self._first_images[id(value)]

    def image_urls(self, value: Any) -> Iterator[str]:
        """The addresses an `image` value names, in order."""
        for entry in list_entries(value):
            entry = deref(entry, self.index)
            raw = entry.get('url') or entry.get('contentUrl') if is_object(entry) else entry
            url = raw.strip() if isinstance(raw, str) and len(raw) <= 2 * MAX_URL else None
            # Kept as text only: never fetched here. Only an http(s) address, so it is never a script or data URL.
            if url and len(url) <= MAX_URL and _HTTP_URL.fullmatch(url):
                yield draft_schema.clean_text(url)

    # -- lines --

    def _lines(self) -> None:
        raw = self.get('recipeIngredient')
        if raw is None:
            raw = self.get('ingredients')  # the older name, still on some pages
        texts: list[str] = []
        for entry in list_entries(raw):
            text = clean(plain(entry), single_line=False)
            if text is not None:
                texts.extend(text.split('\n'))  # one string holding every line, as some pages give
        lines: list[dict[str, Any]] = []
        group: str | None = None
        for text in texts[:MAX_LIST]:
            if len(lines) >= draft_schema.MAX_LINES:
                break
            if text.endswith(':') and len(text) <= draft_schema.MAX_NAME and not any(ch.isdigit() for ch in text):
                group = text[:-1].strip() or None  # "For the icing:" heads the lines after it
                continue
            lines.append(draft_line(text, group))
        self.draft['lines'] = lines

    # -- steps and notes --

    def _steps(self) -> None:
        steps: list[dict[str, Any]] = []
        self.step_images: list[str | None] = []  # each step's own, beside `steps` (#310)
        self._visits = 0
        self._path: set[int] = set()
        self._read_instructions(self.get('recipeInstructions'), steps, None, 0)
        self.draft['steps'] = steps[: draft_schema.MAX_STEPS]

    def _read_instructions(self, value: Any, steps: list[dict[str, Any]], section: str | None, depth: int) -> None:
        """Steps from an instructions value: text, HowToSteps, HowToSections, HowToTips, lists of them."""
        # `@id` references (or a microdata item listed twice) can make the instructions a cycle or a fan-out
        # that repeats: a node already on the current path is skipped, and the whole walk has one budget.
        if depth > MAX_DEPTH:
            return
        for entry in list_entries(value):
            self._visits += 1
            if len(steps) >= draft_schema.MAX_STEPS or self._visits > MAX_NODES:
                return
            entry = deref(entry, self.index)
            if is_array(entry) or is_object(entry):
                if id(entry) in self._path:
                    continue
                self._path.add(id(entry))
                try:
                    section = self._read_entry(entry, steps, section, depth)
                finally:
                    self._path.discard(id(entry))
                continue
            text = self._text(entry, single_line=False)
            for part in (text or '').split('\n'):  # text with a line or block per step
                self._add_step(steps, part, None, section)
                section = None if part else section

    def _read_entry(
        self, entry: list[Any] | dict[str, Any], steps: list[dict[str, Any]], section: str | None, depth: int
    ) -> str | None:
        """Steps from one list or object of the instructions; returns the heading still waiting for a step."""
        if isinstance(entry, list):
            before = len(steps)
            self._read_instructions(entry, steps, section, depth + 1)
            return section if len(steps) == before else None
        types = node_types(entry)
        if 'HowToTip' in types:
            if self._notes_length > draft_schema.MAX_TEXT:
                return section  # the notes are full, and will be cut and marked low
            tip = self._first_text(entry.get('text')) or self._first_text(entry.get('name'))
            if tip:
                self.notes.append(tip)
                self._notes_length += len(tip) + 1
            return section
        text = self._first_text(entry.get('text'))
        children = entry.get('itemListElement')
        image = self._first_image(entry.get('image'))
        before = len(steps)
        if 'HowToSection' in types:
            heading = self._first_text(entry.get('name'))
            self._add_step(steps, text, None, heading)  # a section's own text, if it has any, comes first
            self._read_instructions(children, steps, heading if len(steps) == before else None, depth + 1)
            return section if len(steps) == before else None
        if text is None and children is not None:  # a step made of directions
            self._read_instructions(children, steps, section, depth + 1)
            if len(steps) == before:
                return section
            self.step_images[before] = self.step_images[before] or image  # the step's own, beside its first direction
            return None
        text = text or self._first_text(entry.get('name'))
        duration = entry.get('totalTime') or entry.get('performTime')
        self._add_step(steps, text, duration, section, image)
        return section if len(steps) == before else None

    def _add_step(
        self,
        steps: list[dict[str, Any]],
        text: str | None,
        duration: Any,
        section: str | None,
        image: str | None = None,
    ) -> None:
        if not text:
            return
        if section:
            text = f'{section}: {text}'
        step: dict[str, Any] = {'text': text, 'duration_s': None, 'temperature': None, 'temperature_unit': None}
        confidence: dict[str, str] = {}
        if len(text) > draft_schema.MAX_TEXT:
            step['text'] = text[: draft_schema.MAX_TEXT].rstrip()
            confidence['text'] = _LOW
        if duration is not None:
            if id(duration) not in self._durations:  # looked through once, as texts are
                self._durations[id(duration)] = parse_duration(plain(duration))
            seconds = self._durations[id(duration)]
            if seconds:
                step['duration_s'] = seconds
            elif seconds is None:
                confidence['duration_s'] = _LOW
        step['confidence'] = confidence
        step['suggested_inputs'] = []  # filled in once the lines are matched (#46)
        step |= {'checked': [], 'input_lines': [], 'input_steps': [], 'portions': []}  # the cook's (#220)
        step['photos'] = []  # named once they are stored (#310)
        steps.append(step)
        self.step_images.append(image)

    def _author_and_notes(self) -> None:
        names: list[str] = []
        for entry in list_entries(self.get('author')):
            name = self._text(entry)
            if name and name not in names:
                names.append(name)
        notes = ([f'By {", ".join(names[:5])}'] if names else []) + self.notes
        if notes:
            self.draft['notes'] = self._fit('notes', '\n'.join(notes), draft_schema.MAX_TEXT)

    # -- region --

    def _region(self) -> None:
        infer_draft_region(self.draft)


def read_yield(texts: list[str], *, split: bool = True) -> tuple[dict[str, Any], dict[str, str]]:
    """The draft's servings and yield fields read from yield texts ("4", "Serves 4-6", "1 loaf"), and their confidence.

    A number with a servings word is servings; a number with any other word is the yield; a bare number is servings
    only when nothing else is given, at medium confidence; anything else is the yield label (cut to fit, then low).
    Extra yields (#259), at medium, are each "or" after a yield ("6 cups, or 30 cupcakes") and each further amount
    after the first ("1 loaf", "12 slices"): the same batch in other terms. They go with a yield, never alone.
    """
    servings = bare = amount = None
    extras: list[dict[str, Any]] = []
    original, parts = list(texts), list[str]()
    for text in texts:
        main, more = split_yields(text) if split else (text, [])
        parts.append(main)
        extras += more
    texts = parts
    further: list[str] = []
    for text in texts:
        if match := _SERVINGS.fullmatch(text):
            low, high = int(match['low']), int(match['high']) if match['high'] else None
            if low > 0 and (high is None or high >= low):
                said = match['word'] is not None or text.lower().startswith('serv')
                if said and servings is None:
                    servings = (low, high)
                elif not said and bare is None:
                    bare = (low, high)
                continue
        if amount is None and (fraction := _fraction_yield(text)) is not None:
            amount = fraction
            continue
        if amount is not None:
            further.append(text)
            continue
        # A unit starting with a fraction ("½ cups" of "2½ cups") is the number's, not read here.
        if amount is None and (match := _AMOUNT.fullmatch(text)) and not match['unit'][0].isnumeric():
            quantity = float(match['quantity'].replace(',', '.'))
            unit = ' '.join(match['unit'].split())
            if quantity > 0 and len(unit) <= draft_schema.MAX_NAME:
                amount = (int(quantity) if quantity.is_integer() else quantity, unit)
    fields: dict[str, Any] = {}
    confidence: dict[str, str] = {}
    if servings is None and amount is None and bare is not None:
        # A bare number alone is servings by convention, but the source does not say so. Beside an amount
        # ("1" and "1 loaf") it is that amount's count.
        servings = bare
        confidence['servings_low'] = _MEDIUM
    if servings is not None:
        fields['servings_low'], fields['servings_high'] = servings
    if amount is not None:
        fields['yield_quantity'], fields['yield_unit'] = amount
    if servings is None and amount is None and texts:
        label = texts[0]
        if len(label) > draft_schema.MAX_NAME:
            label = label[: draft_schema.MAX_NAME].rstrip()
            confidence['yield_label'] = _LOW
        fields['yield_label'] = label
    if amount is not None:
        extras += [read for text in further if (read := read_extra_yield(text)) is not None]
    if 'yield_quantity' in fields or 'yield_label' in fields:
        fields['extra_yields'] = _distinct(extras, amount)
        if not measured_apart(fields.get('yield_unit'), fields['extra_yields']):
            # Yields in one measure ("1.5 l, or 6 cups") could not be saved: read as one yield, as before.
            fields['extra_yields'] = []
            return read_yield(original, split=False) if split else (fields, confidence)
    elif extras and split:
        # Servings take no extra yield ("Serves 8 or 2 loaves"): read whole, as before, so no word is dropped.
        return read_yield(original, split=False)
    return fields, confidence


def measured_apart(main_unit: str | None, extras: list[dict[str, Any]]) -> bool:
    """Whether every read extra yield is in a measure of its own, as saving requires (#257)."""
    taken = [main_unit] if main_unit else []
    for extra in extras:
        unit = extra['unit']
        if unit is None:
            continue  # a range, its unit for the cook to set
        if any(same_measure(unit, other) for other in taken):
            return False
        taken.append(unit)
    return True


# An "or" between two statements of one batch: "6 cups, or 30 cupcakes", "2 layers or 18 cupcakes".
# Read on text whose whitespace is collapsed: no two runs of it to backtrack between.
_OR = re.compile(r'(?:[,;])? or ', re.IGNORECASE)
# Longer text than this is never split: a yield statement is short, and the reading stays linear.
_MAX_SPLIT_TEXT = draft_schema.MAX_NAME * (MAX_EXTRA_YIELDS + 1)
# Words before an extra yield's amount, kept as its note: "enough for", "enough to frost", "about".
_EXTRA_CUE = re.compile(
    r'(?:(?:enough\s+(?:for|to\s+[^\W\d_]+)|about|approx\.?|approximately|around|makes|yields?)\s+)+', re.IGNORECASE
)
# Where an extra yield's unit ends: a bracket, a comma or semicolon, or a spaced dash.
_EXTRA_UNIT_END = re.compile(r'\s*[(,;]|\s[-–—]\s')
_MAX_EXTRA_UNIT_WORDS = 3
# A bracket after an extra yield that names one of these is its tin: "(muffin tin)", "(9x13 pan)".
_TIN_WORD = re.compile(
    r'\b(?:tins?|pans?|rounds?|squares?|dish(?:es)?|moulds?|molds?|ramekins?|trays?|sheets?|cases?|liners?)\b',
    re.IGNORECASE,
)


def split_yields(text: str, *, low: bool = False) -> tuple[str, list[dict[str, Any]]]:
    """A stated yield's main part and the extra yields after its "or"s (#259): "Yield 6 cups, or enough for 30
    cupcakes" is "Yield 6 cups" and 30 cupcakes (note "enough for"). The text unsplit, and none, unless every part
    after the first reads as an extra yield and there are at most MAX_EXTRA_YIELDS: "12 muffins or so" is one yield.
    """
    flat = ' '.join(text.split())
    if len(flat) > _MAX_SPLIT_TEXT:
        return text, []
    parts = _outside_brackets(flat)
    if len(parts) < 2 or len(parts) - 1 > MAX_EXTRA_YIELDS or not _names_what_it_makes(parts[0]):
        return text, []
    if any(part.count('(') != part.count(')') for part in parts):
        return text, []  # a bracket left open: where it ends is a guess
    extras = [read_extra_yield(part, low=low) for part in parts[1:]]
    if any(extra is None for extra in extras):
        return text, []
    return parts[0], [extra for extra in extras if extra is not None]


def _outside_brackets(text: str) -> list[str]:
    """The text cut at each "or" outside brackets: "6 cups (about 1.5 l, or 30 cupcakes)" is one part."""
    parts: list[str] = []
    start = 0
    for match in _OR.finditer(text):
        if text.count('(', 0, match.start()) == text.count(')', 0, match.start()):
            parts.append(text[start : match.start()].strip())
            start = match.end()
    parts.append(text[start:].strip())
    return parts


def _names_what_it_makes(main: str) -> bool:
    """Whether a main part says what it makes: words after its number ("6 cups"), or words alone ("one cake").
    "Makes 12" of "Makes 12 or 24 muffins" does not: its noun is the other part's."""
    if not main:
        return False
    return re.search(r'\d', main) is None or re.search(r'\d[^\W_]*\D*?[^\W\d_]', main) is not None


def read_extra_yield(text: str, *, low: bool = False) -> dict[str, Any] | None:
    """One extra yield as the draft holds it ("enough to frost 30 cupcakes", "18 cupcakes (muffin tin)"), at medium,
    or low; None unless it is an amount, or a range of one, then a unit of at most three words. A range is never made
    a number: its whole text is the note, at low, for the cook to set (rule 7).
    """
    text = ' '.join(text.split())
    cue = _EXTRA_CUE.match(text)
    said = text[: cue.end()].strip() if cue is not None else ''
    rest = text[cue.end() :] if cue is not None else text
    number = leading_amount(rest)
    if number is None or len(text) > draft_schema.MAX_NAME:
        return None
    written = rest[: number.end]
    tail = rest[number.end :]
    if number.low_unit is not None or range_low_end(written) is not None:
        if not tail.strip()[:1].isalpha():
            return None
        # The yield is low: its amount and unit are the cook's to set. The note is the text as written.
        low_parts = {'quantity': _LOW, 'unit': _LOW}
        return {'quantity': None, 'unit': None, 'note': text, 'tin': None, 'confidence': low_parts, 'checked': []}
    try:
        quantity = quantity_from_text(written)
    except QuantityTextError:
        return None
    end = _EXTRA_UNIT_END.search(tail)
    unit_text, after = (tail[: end.start()], tail[end.start() :]) if end is not None else (tail, '')
    unit = ' '.join(unit_text.split())
    if quantity is None or quantity <= 0 or not unit[:1].isalpha() or is_multiple_unit(unit):
        return None
    if '(' in unit or ')' in unit:
        return None
    if len(unit.split()) > _MAX_EXTRA_UNIT_WORDS:
        return None
    after = after.strip().lstrip(',;-–—').strip()
    notes, tin = [said] if said else [], None
    if after.startswith('(') and after.endswith(')') and after.count('(') == 1:
        inside = after[1:-1].strip()
        if _TIN_WORD.search(inside):
            tin = inside
        elif inside:
            notes.append(inside)
    elif after:
        notes.append(after)
    note = '; '.join(notes) or None
    level = _LOW if low else _MEDIUM
    confidence = {'quantity': level, 'unit': level}
    confidence |= ({'note': level} if note else {}) | ({'tin': level} if tin else {})
    return {
        'quantity': int(quantity) if quantity.is_integer() else quantity,
        'unit': unit,
        'note': note,
        'tin': tin,
        'confidence': confidence,
        'checked': [],
    }


def _distinct(extras: list[dict[str, Any]], main: tuple[float, str] | None) -> list[dict[str, Any]]:
    """The extra yields, each once, none the main yield again ("1 loaf" twice), at most MAX_EXTRA_YIELDS."""
    seen: set[tuple[Any, str]] = set() if main is None else {(main[0], main[1].casefold())}
    kept: list[dict[str, Any]] = []
    for extra in extras:
        key = (extra['quantity'], (extra['unit'] or extra['note'] or '').casefold())
        if key not in seen:
            seen.add(key)
            kept.append(extra)
    return kept[:MAX_EXTRA_YIELDS]


def _fraction_yield(text: str) -> tuple[float, str] | None:
    """A yield whose number has a fraction ("2½ cups", "1 1/2 loaves") as (quantity, unit); None for any other."""
    number = leading_amount(text)
    if number is None or number.low_unit is not None:
        return None
    written = text[: number.end]
    if '/' not in written and all(char.isdigit() or not char.isnumeric() for char in written):
        return None  # a plain number, read by _AMOUNT
    if range_low_end(written) is not None:
        return None
    unit = ' '.join(text[number.end :].split())
    if not unit or not unit[0].isalpha() or len(unit) > draft_schema.MAX_NAME:
        return None
    try:
        quantity = quantity_from_text(written)
    except QuantityTextError:
        return None
    return None if quantity is None or quantity <= 0 else (quantity, unit)


def infer_draft_region(d: dict[str, Any]) -> None:
    """Set a draft's region, inferred from its lines, steps and ingredient names as the source writes them."""
    lines = [
        IngredientLine(
            id=f'line-{i}', position=i, quantity_text=line['quantity_text'], quantity=line['quantity'],
            unit=line['unit'],
        )
        for i, line in enumerate(d['lines'])
    ]  # fmt: skip
    steps = [Step(id=f'step-{i}', position=i, text=step['text']) for i, step in enumerate(d['steps'])]
    names = [line['name'] for line in d['lines'] if line['name']]
    inference = infer_region(lines, steps, names)
    d['region'] = inference.region
    d['region_inferred'] = inference.region is not None
    d['region_clues'] = [clue.text for clue in inference.clues][: draft_schema.MAX_CLUES]


def draft_line(text: str, group: str | None) -> dict[str, Any]:
    """One ingredient line of the draft: the text as written, and the parts the line parser read from it."""
    kept = text[:MAX_LINE_LENGTH]
    parsed = parse_ingredient_line(text)
    line: dict[str, Any] = {
        'text': kept,
        'status': parsed.status.value,
        'group_label': group,
        **dict.fromkeys(
            (
                'quantity_text',
                'quantity',
                'unit',
                'item_size',
                'name',
                'ingredient_id',
                'sub_recipe_id',
                'sub_recipe_variant_id',
            )
        ),
        'candidates': [],  # matched to the catalogue by the import, after extraction (#43)
        'new_ingredient_name': None,
        'recipe_offers': [],  # recipes the name may be, offered by model extraction (#45)
        'optional': False,
        'prep_note': None,
        'confidence': {},
        'checked': [],  # what the cook confirms in the review (#220)
    }
    if parsed.status is ParseStatus.UNPARSED or len(text) > MAX_LINE_LENGTH:
        line['status'] = ParseStatus.UNPARSED.value
        return line
    confidence = {part: level.value for part, level in parsed.confidence.items() if level is not Confidence.HIGH}
    line |= {
        'quantity_text': _part(parsed, 'quantity_text', 'quantity', confidence),
        'quantity': parsed.quantity if parsed.quantity is None or math.isfinite(parsed.quantity) else None,
        'unit': _part(parsed, 'unit', 'unit', confidence),
        'item_size': parsed.item_size.value if parsed.item_size is not None else None,
        'name': _part(parsed, 'name', 'name', confidence),
        'optional': parsed.optional,
        'prep_note': _part(parsed, 'prep_note', 'prep_note', confidence, limit=draft_schema.MAX_TEXT),
        'confidence': confidence,
    }
    if parsed.quantity is not None and not math.isfinite(parsed.quantity):
        confidence['quantity'] = _LOW
    return line


def _part(
    parsed: ParsedLine, field: str, part: str, confidence: dict[str, str], *, limit: int = draft_schema.MAX_NAME
) -> str | None:
    """A text part of a parsed line, or None and low when it is longer than the draft holds."""
    value = getattr(parsed, field)
    if value is not None and len(value) > limit:
        confidence[part] = _LOW
        return None
    return value


def recipe_draft(found: FoundRecipe, *, url: str) -> dict[str, Any]:
    """The draft a page's schema.org Recipe maps to, with `url` (the page's final address) as its source."""
    return _Draft(found.node, found.index, url).build()


def recipe_step_images(found: FoundRecipe, url: str) -> tuple[list[str | None], set[str]]:
    """`schema_org.step_images` of a page's Recipe: each step's own photo or None, and the photos named for the dish."""
    read = _Draft(found.node, found.index, url)
    read.build()
    dish = set(read.image_urls(read.get('image')))
    named = Counter(read.step_images)
    return [image if image not in dish and named[image] == 1 else None for image in read.step_images], dish
