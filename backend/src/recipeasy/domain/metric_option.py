"""A recipe plugin's metric option, preferred over the amounts a page lists by default.

Some recipe sites show the recipe in more than one unit system, with a button to switch. Their schema.org data gives
only the site's default system, so a US site's draft would read in ounces and cups even where the site has grams.
Where the page carries the other system's amounts in a form that can be read for certain, the draft's lines take the
metric ones instead. No setting: metric is the default.

Read only from WP Recipe Maker (WPRM), the one plugin whose data is both common and plain: its unit-system buttons
(`class="wprm-unit-conversion" data-system="2" aria-label="Change unit system to Metric"`), and its recipe script,
`window.wprm_recipes = {"recipe-<id>": {"originalSystem": 1, "ingredients": [{"amount": "8", "unit": "oz",
"name": ..., "converted": {"2": {"amount": "250", "unit": "g"}}}, ...]}}`.

- Which system is metric comes from the buttons' labels (one system, and one the data has, called "metric"), else
  from the units each system's amounts use (metric units only in exactly one system). Never assumed to be system 2:
  a site may make metric its first, and then its JSON-LD is metric already and nothing changes.
- Each plugin ingredient is matched to the draft line in its place: the same number of each, and each line must
  start with the ingredient's amount and unit as the plugin writes them, then hold its name. A line is redrafted
  from the metric amount and unit followed by the rest of its text, parsed as any line; its text as written is kept
  for the review. A line whose ingredient has no metric amount keeps its own.
- Anything uncertain (data missing, malformed or past a limit, a count or a line that does not match, a metric
  system that cannot be told) leaves the whole recipe as the page lists it by default, never part converted
  (rule 7), and the draft's notes say so. Where lines were converted, the notes say the amounts are the site's.
- The script is untrusted data (rule 8): never run. The object after `wprm_recipes =` is sliced out within a size
  limit and read with Python's JSON reader alone; a call, an expression or anything but a JSON object is refused.
  Every list read has a limit, and every string taken is cleaned as any draft string and checked against a
  pattern (an amount, a unit) before it is used.

The region is inferred before this, from the lines as the page writes them: the site's conversion does not change
where the recipe comes from, nor what an unconverted "1 cup" means.
"""

import json
import re
from collections.abc import Callable
from html.parser import HTMLParser
from typing import Any, cast

from recipeasy.domain import draft as draft_schema
from recipeasy.domain.html_text import strip_html
from recipeasy.domain.ingredient_parser import MAX_LINE_LENGTH

__all__ = ['FALLBACK_NOTE', 'METRIC_NOTE', 'prefer_metric']

METRIC_NOTE = (
    "Metric amounts were taken from the site's metric option (its own conversion); each line as written shows "
    'the amount the page lists by default.'
)
FALLBACK_NOTE = (
    'The site offers a metric option, but its amounts could not be read with certainty, so every line has the '
    'amount the page lists by default.'
)

# ---- limits: far past any real recipe page, small enough that a hostile one costs little ----

MAX_DATA_CHARS = 1024 * 1024  # characters of the `wprm_recipes` object read
MAX_RECIPES = 20  # recipes in it (a round-up page has a few)
MAX_INGREDIENTS = 500  # entries in one recipe's ingredient list (a draft holds 500 lines)
MAX_BUTTONS = 20  # unit-system buttons read on one page
MAX_LABEL = 200  # characters of a button's label read
MAX_FIELD = 500  # characters of an ingredient's amount, unit or name read
MAX_AMOUNT = 20  # characters of a metric amount used
MAX_UNIT = 30  # characters of a metric unit used

_DATA_START = re.compile(r'\bwprm_recipes\s*=(?!=)\s*')  # an assignment, not a comparison
_CONVERTED = re.compile(r'"converted"\s*:\s*\{\s*"')
_METRIC_WORD = re.compile(r'(?<![\w-])metric\b', re.IGNORECASE)
_NOT_METRIC = re.compile(r'\bnon[\s-]?metric\b', re.IGNORECASE)
# An amount as a plugin writes it: "250", "1.5", "1,5", "1 1/2", "1½", "2-3".
_AMOUNT = re.compile(r'[0-9¼½¾⅐⅑⅒⅓⅔⅕⅖⅗⅘⅙⅚⅛⅜⅝⅞]+(?:[ .,/\-–][0-9¼½¾⅐⅑⅒⅓⅔⅕⅖⅗⅘⅙⅚⅛⅜⅝⅞]+)*')
# A unit: words only ("g", "fl oz", "Tbsp.", "kilograms").
_UNIT = re.compile(r'[^\W\d_]+(?:[ .][^\W\d_]+)*\.?')
_METRIC_UNITS = frozenset(
    {'g', 'gr', 'gram', 'grams', 'gramme', 'grammes', 'kg', 'kilo', 'kilos', 'kilogram', 'kilograms', 'mg', 'ml',
     'millilitre', 'millilitres', 'milliliter', 'milliliters', 'l', 'litre', 'litres', 'liter', 'liters', 'cl', 'dl',
     'cm', 'mm'}
)  # fmt: skip
_IMPERIAL_UNITS = frozenset(
    {'oz', 'ounce', 'ounces', 'lb', 'lbs', 'pound', 'pounds', 'cup', 'cups', 'c', 'fl oz', 'fluid ounce',
     'fluid ounces', 'pint', 'pints', 'pt', 'quart', 'quarts', 'qt', 'gallon', 'gallons', 'gal', 'stick', 'sticks',
     'inch', 'inches', 'in'}
)  # fmt: skip


class _Uncertain(Exception):
    """The plugin's data cannot be read for certain: the whole recipe keeps the page's default amounts."""


def prefer_metric(
    document: str, draft: dict[str, Any], redraft: Callable[[str, str | None], dict[str, Any]]
) -> dict[str, Any]:
    """The draft with its lines in the page's metric option, where the page has one that can be read for certain.

    `document` is the decoded page; `redraft(text, group)` drafts one line from its text, as the page's own lines
    were. A page with no unit options gives the draft back unchanged; one whose options cannot be read for certain
    gives it back with a note saying so.
    """
    labels = _button_labels(document)
    raw = _data_text(document)
    if not labels and (raw is None or not _CONVERTED.search(raw)):
        return draft  # no unit options on the page (a WPRM site without them, or no WPRM at all)
    try:
        converted = _metric_lines(raw, labels, draft)
        if not converted:
            return draft  # metric is the page's default, or none of its amounts differ
        lines = list(draft['lines'])
        for index, text in converted.items():
            lines[index] = _redrafted(redraft, lines[index], text)
    except _Uncertain:
        return _with_note(draft, FALLBACK_NOTE)
    return _with_note(draft | {'lines': lines}, METRIC_NOTE)


def _redrafted(
    redraft: Callable[[str, str | None], dict[str, Any]], written: dict[str, Any], text: str
) -> dict[str, Any]:
    """The line redrafted from its metric text; _Uncertain unless it reads as plainly as an amount and a known unit.

    Checked before any line is replaced, so a metric amount that reads badly ("250 large flour", "1,000 g") falls
    back for the whole recipe rather than turning a weight into a count, or a good line into one to fix by hand.
    """
    line = redraft(text, written['group_label'])
    if (
        line['status'] != 'parsed'
        or line['quantity'] is None
        or line['unit'] is None
        or 'low' in line['confidence'].values()
    ):
        raise _Uncertain
    line['text'] = written['text']  # the review shows the line as the page wrote it
    return line


def _with_note(draft: dict[str, Any], note: str) -> dict[str, Any]:
    notes = f'{draft["notes"]}\n{note}' if draft.get('notes') else note
    if len(notes) > draft_schema.MAX_TEXT:
        return draft  # notes already full: the lines still say it all, each beside its text as written
    return draft | {'notes': notes}


# ---- the page ----


class _Buttons(HTMLParser):
    """The page's unit-system buttons: each element with class `wprm-unit-conversion` and a `data-system`."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.labels: list[tuple[str, str]] = []  # (system, label), in page order
        self._open: tuple[str, str, list[str]] | None = None  # (tag, system, text) of the button being read

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._open is not None or len(self.labels) >= MAX_BUTTONS:
            return
        named = dict(attrs)
        if 'wprm-unit-conversion' not in (named.get('class') or '').split():
            return
        system = (named.get('data-system') or '').strip()
        if not system.isdigit() or len(system) > 2:
            return
        label = named.get('aria-label')
        if label:
            self.labels.append((system, label[:MAX_LABEL]))
        else:
            self._open = (tag, system, [])

    def handle_data(self, data: str) -> None:
        if self._open is not None and sum(map(len, self._open[2])) < MAX_LABEL:
            self._open[2].append(data[:MAX_LABEL])

    def handle_endtag(self, tag: str) -> None:
        if self._open is not None and tag == self._open[0]:
            self.labels.append((self._open[1], ''.join(self._open[2])[:MAX_LABEL]))
            self._open = None


def _button_labels(document: str) -> list[tuple[str, str]]:
    if 'wprm-unit-conversion' not in document:
        return []
    parser = _Buttons()
    try:
        parser.feed(document)
        parser.close()
    except (ValueError, AssertionError, IndexError):  # html.parser on hostile input; what was read is kept
        pass
    return parser.labels


def _data_text(document: str) -> str | None:
    """The text from the `wprm_recipes` object's opening brace, cut to the limit (one past it); None if none.

    The first of the first few assignments that is an object literal: a page may first write
    `window.wprm_recipes = window.wprm_recipes || {}`. Else the first assignment, to be refused when read.
    """
    first = None
    for count, match in enumerate(_DATA_START.finditer(document)):
        text = document[match.end() : match.end() + MAX_DATA_CHARS + 1]
        if text.startswith('{'):
            return text
        first = text if first is None else first
        if count >= 4:
            break
    return first


def _read_data(raw: str | None) -> dict[str, Any]:
    """The `wprm_recipes` object, read as JSON from its opening brace to its own end, never run as script."""
    if raw is None or not raw.startswith('{'):
        raise _Uncertain  # no data, or not an object literal (a call, a variable, an expression)
    try:
        data, end = json.JSONDecoder(strict=False).raw_decode(raw)
    except (ValueError, RecursionError) as exc:  # not JSON, cut off at the limit, or nested past the reader's limit
        raise _Uncertain from exc
    if end > MAX_DATA_CHARS or not isinstance(data, dict):
        raise _Uncertain
    found = cast(dict[str, Any], data)  # decoded JSON: an object's keys are strings
    if not found or len(found) > MAX_RECIPES:
        raise _Uncertain
    return found


# ---- the recipe's data ----


def _metric_lines(raw: str | None, labels: list[tuple[str, str]], draft: dict[str, Any]) -> dict[int, str]:
    """The text each converted line is redrafted from, by its index; empty when metric is the default."""
    recipe = _recipe(_read_data(raw), draft.get('title'))
    original = recipe.get('originalSystem')
    if isinstance(original, bool) or not isinstance(original, int) or not 1 <= original <= 9:
        raise _Uncertain
    found = recipe.get('ingredients')
    if not isinstance(found, list) or len(entries := cast(list[Any], found)) > MAX_INGREDIENTS:
        raise _Uncertain
    entries = [
        entry
        for entry in entries
        if not (isinstance(entry, dict) and cast(dict[str, Any], entry).get('type') == 'group')
    ]
    if not all(isinstance(entry, dict) for entry in entries):
        raise _Uncertain
    ingredients = cast(list[dict[str, Any]], entries)  # each checked an object just above
    metric = _metric_system(labels, ingredients, str(original))
    if metric == str(original):
        return {}
    lines = draft['lines']
    if len(ingredients) != len(lines):
        raise _Uncertain
    converted: dict[int, str] = {}
    for index, (entry, line) in enumerate(zip(ingredients, lines, strict=True)):
        text = _metric_text(entry, line['text'], metric)
        if text is not None:
            converted[index] = text
    return converted


def _recipe(data: dict[str, Any], title: str | None) -> dict[str, Any]:
    """The page's one recipe, or of several the one named as the draft is."""
    recipes: list[Any] = list(data.values())
    if len(recipes) > 1:
        wanted = _text(title).casefold() if isinstance(title, str) else None
        recipes = [
            r
            for r in recipes
            if isinstance(r, dict) and wanted and _text(cast(dict[str, Any], r).get('name')).casefold() == wanted
        ]
    if len(recipes) != 1 or not isinstance(recipes[0], dict):
        raise _Uncertain
    return cast(dict[str, Any], recipes[0])


def _metric_system(labels: list[tuple[str, str]], ingredients: list[dict[str, Any]], original: str) -> str:
    """The system that is metric: by its button's label, else by its units; _Uncertain if it cannot be told."""
    systems = {original}
    units: dict[str, set[str]] = {original: set()}
    for entry in ingredients:
        units[original].add(_unit_key(entry.get('unit')))
        converted = entry.get('converted')
        if isinstance(converted, dict):
            for system, value in list(cast(dict[Any, Any], converted).items())[:9]:
                if isinstance(system, str) and system.isdigit() and len(system) <= 2 and isinstance(value, dict):
                    systems.add(system)
                    units.setdefault(system, set()).add(_unit_key(cast(dict[str, Any], value).get('unit')))
    by_label = {system for system, label in labels if _METRIC_WORD.search(label) and not _NOT_METRIC.search(label)}
    # A label is taken only for a system the data has, and whose own units are not imperial.
    if len(by_label) == 1 and (system := next(iter(by_label))) in systems and not units[system] & _IMPERIAL_UNITS:
        return system
    by_units = [s for s in systems if units[s] & _METRIC_UNITS and not units[s] & _IMPERIAL_UNITS]
    if len(by_units) != 1:
        raise _Uncertain
    return by_units[0]


def _unit_key(value: Any) -> str:
    return ' '.join(value[:MAX_FIELD].casefold().rstrip('.').split()) if isinstance(value, str) else ''


def _text(value: Any) -> str:
    """A plugin string as the draft compares it: markup and entities gone, cleaned, whitespace collapsed."""
    if not isinstance(value, str):
        return ''
    return ' '.join(draft_schema.clean_text(strip_html(value[:MAX_FIELD])).split())


def _metric_text(entry: dict[str, Any], written: str, metric: str) -> str | None:
    """The line's text with its metric amount and unit; None if it has none, or the same as written."""
    amount, unit, name = (entry.get(key, '') for key in ('amount', 'unit', 'name'))
    if not all(isinstance(value, str) for value in (amount, unit, name)):
        raise _Uncertain
    amount, unit, name = _text(amount), _text(unit), _text(name)
    if not name:
        raise _Uncertain
    # The line in this place must be this ingredient's: its amount and unit as the plugin writes them, then its name.
    prefix = ' '.join(part for part in (amount, unit) if part)
    if not written.casefold().startswith(prefix.casefold()):
        raise _Uncertain
    rest = written[len(prefix) :]
    if (prefix and rest and not rest[0].isspace()) or name.casefold() not in rest.casefold():
        raise _Uncertain
    converted = entry.get('converted')
    if converted is None:
        return None
    if not isinstance(converted, dict):
        raise _Uncertain
    value = cast(dict[str, Any], converted).get(metric)
    if value is None:
        return None
    if not isinstance(value, dict):
        raise _Uncertain
    m_amount, m_unit = cast(dict[str, Any], value).get('amount'), cast(dict[str, Any], value).get('unit', '')
    if not isinstance(m_amount, str) or not isinstance(m_unit, str):
        raise _Uncertain
    # Used only if it is plainly an amount and a unit: checked as given, never after markup is removed from it.
    m_amount, m_unit = ' '.join(m_amount[:MAX_FIELD].split()), ' '.join(m_unit[:MAX_FIELD].split())
    if not m_amount:
        return None  # the plugin has no metric amount for it ("salt to taste")
    if (
        not amount
        or len(m_amount) > MAX_AMOUNT
        or not _AMOUNT.fullmatch(m_amount)
        or len(m_unit) > MAX_UNIT
        or (m_unit and not _UNIT.fullmatch(m_unit))
    ):
        raise _Uncertain
    if (m_amount, m_unit.casefold()) == (amount, unit.casefold()):
        return None
    text = ' '.join(part for part in (m_amount, m_unit) if part) + rest
    if len(text) > MAX_LINE_LENGTH or len(written) >= MAX_LINE_LENGTH:  # a line cut to fit: its rest is not whole
        raise _Uncertain
    return text
