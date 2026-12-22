"""The draft of an import, version 1: the structured, unsaved recipe a cook reviews beside the original.

A draft mirrors a recipe as the API takes it (`RecipeIn`), field for field, so the review form maps onto it
directly, but it is deliberately looser: any field may be empty, a line may name no ingredient yet or be kept
only as its text (`unparsed`), and nothing is checked against the catalogue. Every rule for a recipe is applied
when the reviewed form is saved, not here.

Everything in a draft comes from untrusted content (a page, a PDF, a photo, a model's output), so validation
is strict about shape: unknown fields are refused, every string is cleaned (`clean_text`), and every list and
string has a limit. A problem is reported in plain words with its place (`lines.3.quantity: must be a number`).

Each part may carry a confidence: `high`, `medium` or `low`, the ingredient-line parser's levels. A part with no
entry is high. A part may also be `checked` (#220): the cook confirmed it in the review, by marking it checked or by
changing it, so it is no longer marked as unsure. Checking never raises the confidence, which keeps saying how sure
the import was: a checked mark is the cook's word, never the import's. A new optional field does not change the
version; a breaking change does, with an upgrade on read.
"""

import json
import math
import re
import unicodedata
from collections.abc import Callable, Mapping
from typing import Any, get_args

from recipeasy.domain.catalogue import ItemSize, RegionKey
from recipeasy.domain.ingredient_parser import MAX_LINE_LENGTH, Confidence, ParseStatus
from recipeasy.domain.recipe import MAX_ALIAS_LENGTH, MAX_ALIASES, MAX_EXTRA_YIELDS, recipe_name_key

DRAFT_VERSION = 1
MAX_LINES = 500
MAX_STEPS = 200
MAX_TAGS = 50
MAX_CLUES = 50
MAX_TEXT = 10_000
MAX_NAME = 200
MAX_URL = 2048
# A language's name, as a translated draft records it (#294): "Hebrew", "Brazilian Portuguese".
MAX_LANGUAGE = 40
# As the draft column's CHECK has it: characters of the stored JSON.
MAX_DRAFT_CHARS = 1_048_576

TAG_KINDS = ('type', 'cuisine', 'occasion', 'other')
CONFIDENCE_LEVELS = tuple(level.value for level in Confidence)
LINE_STATUSES = tuple(status.value for status in ParseStatus)
ITEM_SIZES = tuple(size.value for size in ItemSize)
TEMPERATURE_UNITS = ('C', 'F')
# The ingredient-line parser's parts, and `ingredient`: how sure the match to the catalogue is (#43).
LINE_PARTS = ('quantity', 'unit', 'item_size', 'name', 'prep_note', 'optional', 'ingredient')
MAX_CANDIDATES = 5
# Recipes a line's name may be (#45): an existing recipe, or another import drafted from the same original. Offered
# only, never linked: `sub_recipe_id` is set by the cook alone.
MAX_OFFERS = 5
# A variant's differences from its base, as the source writes them (#45).
MAX_CHANGES = 100
STEP_PARTS = ('text', 'duration_s', 'temperature', 'temperature_unit')
# The parts of an extra yield (#259): the same batch in other terms, as the import read it.
EXTRA_YIELD_PARTS = ('quantity', 'unit', 'note', 'tin')
# A step's suggested inputs (#46): at most this many a step, each naming at most this many lines to pick from.
MAX_SUGGESTIONS = 100
MAX_CHOICES = 5
# The fractions a suggestion's portion may be: only those a step's text can say in words ("half the butter").
SUGGESTED_PORTIONS = ('½', '⅓', '⅔', '¼', '¾')

# C0 and C1 controls (and DEL) except tab and newline; the explicit bidi embeddings and overrides (LRE, RLE,
# PDF, LRO, RLO), which let text visually reorder what follows it. LRM, RLM and the isolates are kept: Hebrew
# text uses them legitimately, and an isolate cannot leak past its own run. Lone surrogates, which JSON can
# carry but UTF-8 (and so the database) cannot.
_UNWANTED = re.compile('[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\ud800-\udfff]')
_HTTP_URL = re.compile(r'https?://[^\s<>"]+', re.IGNORECASE)
_UUID = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')

Loc = tuple[str | int, ...]


class DraftError(ValueError):
    """A draft that does not fit the schema; `loc` is where, and str() reads `lines.3.quantity: must be a number`."""

    def __init__(self, loc: Loc, message: str) -> None:
        super().__init__(f'{".".join(map(str, loc))}: {message}' if loc else message)
        self.loc = loc
        self.message = message


def clean_text(text: str) -> str:
    """Imported text made safe to store and show as plain text: no controls, no bidi overrides, LF, NFC."""
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    return unicodedata.normalize('NFC', _UNWANTED.sub('', text))


# ---- field checkers: each takes a value and its place, and returns the value cleaned or raises DraftError ----

Check = Callable[[Any, Loc], Any]


def _text(limit: int) -> Check:
    def check(value: Any, loc: Loc) -> str:
        if not isinstance(value, str):
            raise DraftError(loc, 'must be text')
        value = clean_text(value)
        if len(value) > limit:
            raise DraftError(loc, f'must be at most {limit} characters')
        return value

    return check


def _number(*, negative: bool = False) -> Check:
    def check(value: Any, loc: Loc) -> float | int:
        if isinstance(value, bool) or not isinstance(value, int | float) or not _finite(value):
            raise DraftError(loc, 'must be a number')
        if value < 0 and not negative:
            raise DraftError(loc, 'must not be negative')
        return value

    return check


def _finite(value: int | float) -> bool:
    try:
        return math.isfinite(value)
    except OverflowError:  # an int past the largest float
        return False


# The largest whole number a JSON reader is sure to hold exactly (2^53 - 1); far past any time or count.
MAX_WHOLE = 2**53 - 1


def _whole(value: Any, loc: Loc) -> int:
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        value = int(value)  # a model may well write 3.0
    if isinstance(value, bool) or not isinstance(value, int):
        raise DraftError(loc, 'must be a whole number')
    if value < 0:
        raise DraftError(loc, 'must not be negative')
    if value > MAX_WHOLE:
        raise DraftError(loc, f'must be a whole number of at most {MAX_WHOLE}')
    return value


def _flag(value: Any, loc: Loc) -> bool:
    if not isinstance(value, bool):
        raise DraftError(loc, 'must be true or false')
    return value


def _choice(options: tuple[str, ...]) -> Check:
    def check(value: Any, loc: Loc) -> str:
        if not isinstance(value, str) or value not in options:
            raise DraftError(loc, f'must be one of {", ".join(options)}')
        return value

    return check


def _id(value: Any, loc: Loc) -> str:
    if not isinstance(value, str) or not _UUID.fullmatch(value):
        raise DraftError(loc, 'must be an id')
    return value


def _http_url(value: Any, loc: Loc) -> str:
    value = _text(MAX_URL)(value, loc)
    if not _HTTP_URL.fullmatch(value):
        raise DraftError(loc, 'must be an http or https address')
    return value


def _confidence(parts: tuple[str, ...]) -> Check:
    level = _choice(CONFIDENCE_LEVELS)

    def check(value: Any, loc: Loc) -> dict[str, str]:
        if not isinstance(value, Mapping):
            raise DraftError(loc, 'must be an object')
        for key in value:
            if key not in parts:
                raise DraftError((*loc, str(key)), 'is not a field')
        return {key: level(value[key], (*loc, key)) for key in value}

    return check


def _checked(parts: tuple[str, ...]) -> Check:
    """The parts the cook has checked (#220): each one of `parts`, and named once."""
    part = _choice(parts)

    def check(value: Any, loc: Loc) -> list[str]:
        if not isinstance(value, list):
            raise DraftError(loc, 'must be a list')
        checked: list[str] = []
        # Each part once, so a list longer than `parts` fails at its first repeat, never after reading it all.
        for index, element in enumerate(value):
            name = part(element, (*loc, index))
            if name in checked:
                raise DraftError((*loc, index), 'names a part twice')
            checked.append(name)
        return checked

    return check


def _list(item: Check, limit: int, *, least: int = 0) -> Check:
    def check(value: Any, loc: Loc) -> list:
        if not isinstance(value, list):
            raise DraftError(loc, 'must be a list')
        if len(value) > limit:
            raise DraftError(loc, f'must hold at most {limit} items')
        if len(value) < least:
            raise DraftError(loc, f'must hold at least {least} item{"s" if least > 1 else ""}')
        return [item(element, (*loc, index)) for index, element in enumerate(value)]

    return check


_REQUIRED = object()


class _Field:
    """One field of an object: how to check it, and its value when left out (or `_REQUIRED`)."""

    def __init__(self, check: Check, default: Any = None, *, nullable: bool = True) -> None:
        self.check, self.default, self.nullable = check, default, nullable

    def read(self, value: Any, loc: Loc) -> Any:
        if value is None and self.nullable:
            return None
        return self.check(value, loc)


def _object(fields: dict[str, _Field]) -> Check:
    def check(value: Any, loc: Loc) -> dict[str, Any]:
        if not isinstance(value, Mapping):
            raise DraftError(loc, 'must be an object') if loc else DraftError((), 'the draft must be an object')
        for key in value:
            if key not in fields:
                raise DraftError((*loc, str(key)), 'is not a field')
        result = {}
        for name, field in fields.items():
            if name in value:
                result[name] = field.read(value[name], (*loc, name))
            elif field.default is _REQUIRED:
                raise DraftError((*loc, name), 'is required')
            else:
                # A fresh list or dict each time, so no two drafts share a default.
                result[name] = field.default() if callable(field.default) else field.default
        return result

    return check


_TEXT, _NAME = _text(MAX_TEXT), _text(MAX_NAME)


def _score(value: Any, loc: Loc) -> float | int:
    value = _number()(value, loc)
    if value > 1:
        raise DraftError(loc, 'must be at most 1')
    return value


# An ingredient offered for a line's name that matched none: how alike the names are, 0 to 1 (#43).
_CANDIDATE = _object(
    {
        'ingredient_id': _Field(_id, _REQUIRED, nullable=False),
        'score': _Field(_score, _REQUIRED, nullable=False),
    }
)


def _offer(value: Any, loc: Loc) -> dict[str, Any]:
    offer = _OFFER_FIELDS(value, loc)
    if (offer['recipe_id'] is None) == (offer['import_id'] is None):
        raise DraftError(loc, 'must name either a recipe or an import')
    return offer


_OFFER_FIELDS = _object({'recipe_id': _Field(_id), 'import_id': _Field(_id)})

_LINE = _object(
    {
        'text': _Field(_text(MAX_LINE_LENGTH), _REQUIRED, nullable=False),
        # How the import read the line, kept as it read it: a cook's fixes to an unparsed line are in the fields
        # below and in `checked` (#220).
        'status': _Field(_choice(LINE_STATUSES), ParseStatus.PARSED.value, nullable=False),
        'group_label': _Field(_NAME),
        'quantity_text': _Field(_NAME),
        'quantity': _Field(_number()),
        'unit': _Field(_NAME),
        'item_size': _Field(_choice(ITEM_SIZES)),
        'name': _Field(_NAME),
        'ingredient_id': _Field(_id),
        'candidates': _Field(_list(_CANDIDATE, MAX_CANDIDATES), list, nullable=False),
        'new_ingredient_name': _Field(_NAME),
        'sub_recipe_id': _Field(_id),
        # The variant of that recipe the cook linked, if any (#220): kept so saving progress never drops it.
        'sub_recipe_variant_id': _Field(_id),
        'recipe_offers': _Field(_list(_offer, MAX_OFFERS), list, nullable=False),
        'optional': _Field(_flag, False, nullable=False),
        'prep_note': _Field(_TEXT),
        'confidence': _Field(_confidence(LINE_PARTS), dict, nullable=False),
        'checked': _Field(_checked(LINE_PARTS), list, nullable=False),
    }
)

# A line the step's text seems to use (#46), for the cook to confirm: by its index in the draft's `lines`. Two or
# more are choices, one of which the text means ("sugar" in a recipe with brown and white sugar); `mention` is the
# text that named it, and `portion` a fraction the text says ("half the butter"). Or, read by a model (#230), an
# earlier step whose output it uses ("the egg mixture"), by its index in `steps`: a suggestion names lines or steps,
# never both. `steps` is a field added after drafts were first stored, so one stored without it has none.
_SUGGESTED_INPUT_FIELDS = _object(
    {
        'lines': _Field(_list(_whole, MAX_CHOICES), list, nullable=False),
        'steps': _Field(_list(_whole, MAX_CHOICES), list, nullable=False),
        'mention': _Field(_NAME, _REQUIRED, nullable=False),
        'portion': _Field(_choice(SUGGESTED_PORTIONS)),
        'confidence': _Field(_choice(CONFIDENCE_LEVELS), Confidence.HIGH.value, nullable=False),
    }
)


def _suggested_input(value: Any, loc: Loc) -> dict[str, Any]:
    suggestion = _SUGGESTED_INPUT_FIELDS(value, loc)
    if not suggestion['lines'] and not suggestion['steps']:
        raise DraftError(loc, 'must name lines or an earlier step')
    if suggestion['lines'] and suggestion['steps']:
        raise DraftError(loc, 'must name lines or an earlier step, not both')
    return suggestion


def _portion(value: Any, loc: Loc) -> dict[str, Any]:
    portion = _PORTION_FIELDS(value, loc)
    if (portion['line'] is None) == (portion['step'] is None):
        raise DraftError(loc, 'must name either a line or a step')
    return portion


_PORTION_FIELDS = _object(
    {'line': _Field(_whole), 'step': _Field(_whole), 'text': _Field(_NAME, _REQUIRED, nullable=False)}
)

_STEP = _object(
    {
        'text': _Field(_TEXT, _REQUIRED, nullable=False),
        'duration_s': _Field(_whole),
        'temperature': _Field(_number(negative=True)),  # a freezer is below zero
        'temperature_unit': _Field(_choice(TEMPERATURE_UNITS)),
        'confidence': _Field(_confidence(STEP_PARTS), dict, nullable=False),
        'checked': _Field(_checked(STEP_PARTS), list, nullable=False),
        'suggested_inputs': _Field(_list(_suggested_input, MAX_SUGGESTIONS), list, nullable=False),
        # What the cook made the step use in the review (#220), as a recipe's step has it: lines and other steps by
        # index, and how much of each as typed. Loose like the rest: a later step or an unreadable portion is
        # refused when the recipe is saved, not here.
        'input_lines': _Field(_list(_whole, MAX_LINES), list, nullable=False),
        'input_steps': _Field(_list(_whole, MAX_STEPS), list, nullable=False),
        'portions': _Field(_list(_portion, MAX_LINES + MAX_STEPS), list, nullable=False),
    }
)

_TAG = _object(
    {
        'name': _Field(_NAME, _REQUIRED, nullable=False),
        'kind': _Field(_choice(TAG_KINDS), _REQUIRED, nullable=False),
    }
)

# An extra yield the import read (#259): each part may be unset, as a range ("18 to 24 cupcakes") leaves its quantity
# for the cook, its text kept in the note. Checked as the recipe's own extra yields only when the recipe is saved.
_EXTRA_YIELD = _object(
    {
        'quantity': _Field(_number()),
        'unit': _Field(_NAME),
        'note': _Field(_NAME),
        'tin': _Field(_NAME),
        'confidence': _Field(_confidence(EXTRA_YIELD_PARTS), dict, nullable=False),
        'checked': _Field(_checked(EXTRA_YIELD_PARTS), list, nullable=False),
    }
)

# The recipe's own fields, each of which may be null; the confidence of each is keyed by its name.
_RECIPE_FIELDS = {
    'title': _Field(_NAME),
    'description': _Field(_TEXT),
    'yield_quantity': _Field(_number()),
    'yield_unit': _Field(_NAME),
    'yield_label': _Field(_NAME),
    'servings_low': _Field(_whole),
    'servings_high': _Field(_whole),
    'work_time_s': _Field(_whole),
    'total_time_s': _Field(_whole),
    'complexity': _Field(_whole),
    'tin_size': _Field(_NAME),
    'source': _Field(_TEXT),
    'notes': _Field(_TEXT),
    'region': _Field(_choice(get_args(RegionKey))),
}
RECIPE_PARTS = tuple(_RECIPE_FIELDS)

_DRAFT = _object(
    _RECIPE_FIELDS
    | {
        # The source's picture, as an address only: never fetched by the import (#41).
        'image_url': _Field(_http_url),
        # A variant found beside its base in one original (#45): the import holding the base, and the differences.
        'variant_of_import': _Field(_id),
        'variant_changes': _Field(_list(_TEXT, MAX_CHANGES), list, nullable=False),
        'region_inferred': _Field(_flag, False, nullable=False),
        'region_clues': _Field(_list(_NAME, MAX_CLUES), list, nullable=False),
        'tags': _Field(_list(_TAG, MAX_TAGS), list, nullable=False),
        # Absent from a draft stored before #259: it reads as none.
        'extra_yields': _Field(_list(_EXTRA_YIELD, MAX_EXTRA_YIELDS), list, nullable=False),
        # Other names the cook gave it in the review (#268), kept with their progress; checked against the library
        # only when the recipe is saved. Absent from a draft stored before them: it reads as none.
        'aliases': _Field(_list(_text(MAX_ALIAS_LENGTH), MAX_ALIASES), list, nullable=False),
        # Other names the source says the recipe has (#270): only offered, added by the cook alone. Absent from a draft
        # stored before them: it reads as none.
        'alias_suggestions': _Field(_list(_text(MAX_ALIAS_LENGTH), MAX_ALIASES), list, nullable=False),
        'lines': _Field(_list(_LINE, MAX_LINES), list, nullable=False),
        'steps': _Field(_list(_STEP, MAX_STEPS), list, nullable=False),
        'confidence': _Field(_confidence(RECIPE_PARTS), dict, nullable=False),
        'checked': _Field(_checked(RECIPE_PARTS), list, nullable=False),
        # What the whole recipe weighs, in grams, if the cook weighed it in the review (#220); never imported.
        'measured_weight_g': _Field(_number()),
        # The language a model translated the draft from into English (#294), for the review's note only: never saved
        # with the recipe. Null when it was not translated, and in a draft stored before translation.
        'source_language': _Field(_text(MAX_LANGUAGE)),
    }
)


# Entries of a source's list of other names read at most: a long list is no longer read to its end.
ALIAS_ENTRIES_READ = 50


def suggested_aliases(values: Any, title: str | None) -> list[str]:
    """The other names a source gives a recipe (#270), as the draft suggests them: untrusted, so only what holds.

    Each entry must be text; it is cleaned and its spacing collapsed. One with no letter or digit, one longer than a
    recipe's other name may be (never cut: a cut name is another name), and one that is the title or an earlier
    entry, compared as recipe names fold, is dropped. At most MAX_ALIASES are kept. Nothing here fails an import.
    """
    if not isinstance(values, list):
        return []
    seen = {recipe_name_key(title)} if title else set()
    found: list[str] = []
    for value in values[:ALIAS_ENTRIES_READ]:
        if not isinstance(value, str):
            continue
        name = ' '.join(clean_text(value).split())
        key = recipe_name_key(name)
        if not key or len(name) > MAX_ALIAS_LENGTH or key in seen:
            continue
        seen.add(key)
        found.append(name)
        if len(found) == MAX_ALIASES:
            break
    return found


def validate_draft(document: Any) -> dict[str, Any]:
    """The draft `document` checked against version 1 and cleaned, with every field present; DraftError if not."""
    draft = _DRAFT(document, ())
    _check_suggested_lines(draft)
    _check_step_inputs(draft)
    _check_sub_recipe_variants(draft)
    if len(dump_draft(draft)) > MAX_DRAFT_CHARS:
        raise DraftError((), 'the draft is larger than 1 MiB')
    return draft


def _check_suggested_lines(draft: dict[str, Any]) -> None:
    """Every line a step's suggestion names is one of the draft's, and every step one before it; each named once."""
    count = len(draft['lines'])
    for s, step in enumerate(draft['steps']):
        for i, suggestion in enumerate(step['suggested_inputs']):
            for field, what in (('lines', 'line'), ('steps', 'step')):
                seen = set()
                for j, index in enumerate(suggestion[field]):
                    loc = ('steps', s, 'suggested_inputs', i, field, j)
                    if what == 'line' and index >= count:
                        raise DraftError(loc, 'is not a line of this draft')
                    if what == 'step' and index >= s:  # an earlier step only: never itself or one after it
                        raise DraftError(loc, 'is not an earlier step of this draft')
                    if index in seen:
                        raise DraftError(loc, f'names a {what} twice')
                    seen.add(index)


def _check_sub_recipe_variants(draft: dict[str, Any]) -> None:
    """A line names a variant only beside the recipe it is a variant of."""
    for i, line in enumerate(draft['lines']):
        if line['sub_recipe_variant_id'] is not None and line['sub_recipe_id'] is None:
            raise DraftError(('lines', i, 'sub_recipe_variant_id'), 'names a variant without its recipe')


def _check_step_inputs(draft: dict[str, Any]) -> None:
    """Every input a step names is one of the draft's lines, or another of its steps, named once; each portion is
    of one of the step's own inputs, once."""
    lines, steps = len(draft['lines']), len(draft['steps'])
    for s, step in enumerate(draft['steps']):
        for field, count, what in (('input_lines', lines, 'line'), ('input_steps', steps, 'step')):
            seen = set()
            for i, index in enumerate(step[field]):
                loc = ('steps', s, field, i)
                if index >= count:
                    raise DraftError(loc, f'is not {"a line" if what == "line" else "another step"} of this draft')
                if what == 'step' and index == s:
                    raise DraftError(loc, 'is not another step of this draft')
                if index in seen:
                    raise DraftError(loc, f'names a {what} twice')
                seen.add(index)
        named = set()
        for p, portion in enumerate(step['portions']):
            loc = ('steps', s, 'portions', p)
            key = ('line', portion['line']) if portion['line'] is not None else ('step', portion['step'])
            if key[1] not in step[f'input_{key[0]}s']:
                raise DraftError(loc, "must be one of the step's inputs")
            if key in named:
                raise DraftError(loc, 'names an input twice')
            named.add(key)


def parse_draft_text(text: str) -> dict[str, Any]:
    """A draft given as JSON text (a model's output, say), parsed and validated; DraftError if either fails."""
    try:
        document = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise DraftError((), f'the draft is not valid JSON ({exc.__class__.__name__})') from exc
    return validate_draft(document)


def dump_draft(draft: dict[str, Any]) -> str:
    """A validated draft as the JSON text that is stored."""
    return json.dumps(draft, ensure_ascii=False, allow_nan=False)


def empty_draft() -> dict[str, Any]:
    """The draft with nothing in it: what manual entry starts from."""
    return _DRAFT({}, ())
