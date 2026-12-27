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

The models here are the only definition of a draft, used twice. The API takes and serves them as they are: it coerces
as Pydantic does ("2" is a quantity of 2) and reports every problem. `validate_draft`, which everything stored goes
through, validates the same models strictly, cleaning each string, and reports the first problem in plain words.
"""

import json
import re
import unicodedata
from collections.abc import Callable, Collection
from typing import Annotated, Any, Literal, cast, get_args

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    ValidationError,
    ValidationInfo,
    WrapValidator,
    model_validator,
)

from recipeasy.domain.catalogue import ItemSize, RegionKey
from recipeasy.domain.ingredient_parser import MAX_LINE_LENGTH
from recipeasy.domain.limits import MAX_URL
from recipeasy.domain.recipe import (
    MAX_ALIAS_LENGTH,
    MAX_ALIASES,
    MAX_EXTRA_YIELDS,
    MAX_STEP_PHOTOS,
    recipe_name_key,
)

DRAFT_VERSION = 1
MAX_LINES = 500
MAX_STEPS = 200
MAX_TAGS = 50
MAX_CLUES = 50
MAX_TEXT = 10_000
MAX_NAME = 200
# A language's name, as a translated draft records it (#294): "Hebrew", "Brazilian Portuguese".
MAX_LANGUAGE = 40
# As the draft column's CHECK has it: characters of the stored JSON.
MAX_DRAFT_CHARS = 1_048_576

MAX_CANDIDATES = 5
# Recipes a line's name may be (#45): an existing recipe, or another import drafted from the same original. Offered
# only, never linked: `sub_recipe_id` is set by the cook alone.
MAX_OFFERS = 5
# A variant's differences from its base, as the source writes them (#45).
MAX_CHANGES = 100
# A step's suggested inputs (#46): at most this many a step, each naming at most this many lines to pick from.
MAX_SUGGESTIONS = 100
MAX_CHOICES = 5
# Photos an import may be offered for its steps (#310); a step holds at most MAX_STEP_PHOTOS of them.
MAX_IMPORT_STEP_PHOTOS = 40
# The largest whole number a JSON reader is sure to hold exactly (2^53 - 1); far past any time or count.
MAX_WHOLE = 2**53 - 1

Level = Literal['high', 'medium', 'low']
# The ingredient-line parser's parts, and `ingredient`: how sure the match to the catalogue is (#43).
LinePart = Literal['quantity', 'unit', 'item_size', 'name', 'prep_note', 'optional', 'ingredient']
StepPart = Literal['text', 'duration_s', 'temperature', 'temperature_unit']
ExtraYieldPart = Literal['quantity', 'unit', 'note', 'tin']
RecipePart = Literal[
    'title', 'description', 'yield_quantity', 'yield_unit', 'yield_label', 'servings_low', 'servings_high',
    'work_time_s', 'total_time_s', 'complexity', 'tin_size', 'source', 'notes', 'region',
]  # fmt: skip

# The fractions a suggestion's portion may be: only those a step's text can say in words ("half the butter").
Portion = Literal['½', '⅓', '⅔', '¼', '¾']
SUGGESTED_PORTIONS = get_args(Portion)


# C0 and C1 controls (and DEL) except tab and newline; the explicit bidi embeddings and overrides (LRE, RLE,
# PDF, LRO, RLO), which let text visually reorder what follows it. LRM, RLM and the isolates are kept: Hebrew
# text uses them legitimately, and an isolate cannot leak past its own run. Lone surrogates, which JSON can
# carry but UTF-8 (and so the database) cannot.
_UNWANTED = re.compile('[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\ud800-\udfff]')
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


# ---- field types ----
#
# Types and limits hold for both uses. The checks below run only for `validate_draft`, which passes `_STORED`: on a
# request body they would change what the API counts and reports, and `validate_draft` runs on it next anyway.

_STORED = {'stored': True}


# A check refuses a value with `ValueError(place within the value, message)`, which `_draft_error` reads back.
def _when_stored(check: Callable[[Any], Any]) -> BeforeValidator:
    return BeforeValidator(lambda value, info: check(value) if info.context is _STORED else value)


def _as_id(value: Any) -> str:
    if not isinstance(value, str) or not _UUID.fullmatch(value):
        raise ValueError((), 'must be an id')
    return value


def _as_whole(value: Any) -> Any:
    if isinstance(value, float) and value.is_integer():
        value = int(value)  # a model may well write 3.0
    if isinstance(value, int) and value > MAX_WHOLE:
        raise ValueError((), f'must be a whole number of at most {MAX_WHOLE}')
    return value


def _as_item_size(value: Any) -> ItemSize:
    try:
        return ItemSize(value)
    except ValueError:
        raise ValueError((), f'must be one of {", ".join(ItemSize)}') from None


def _number_as_written(value: Any, check: Callable[[Any], float], info: ValidationInfo) -> float:
    checked = check(value)
    return value if info.context is _STORED else checked  # 180 is stored as 180, not 180.0


_CLEANED = _when_stored(lambda value: clean_text(value) if isinstance(value, str) else value)
_AS_WRITTEN = WrapValidator(_number_as_written)

# The limits come first in each: they then apply to what the check after them returns, so to the cleaned text.
_TextItem = Annotated[str, Field(max_length=MAX_TEXT), _CLEANED]
_NameItem = Annotated[str, Field(max_length=MAX_NAME), _CLEANED]
_LineText = Annotated[str, Field(max_length=MAX_LINE_LENGTH), _CLEANED]
_Alias = Annotated[str, Field(max_length=MAX_ALIAS_LENGTH), _CLEANED]
_Language = Annotated[str, Field(max_length=MAX_LANGUAGE), _CLEANED]
_HttpUrl = Annotated[str, Field(max_length=MAX_URL, pattern=r'^[Hh][Tt][Tt][Pp][Ss]?://[^\s<>"]+$'), _CLEANED]
_Id = Annotated[str, _when_stored(_as_id)]
_Index = Annotated[int, Field(ge=0), _when_stored(_as_whole)]
_ItemSize = Annotated[ItemSize, _when_stored(_as_item_size)]
_Score = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False), _AS_WRITTEN]
_Temperature = Annotated[float, Field(allow_inf_nan=False), _AS_WRITTEN]  # a freezer is below zero
_Text = _TextItem | None
_Name = _NameItem | None
_Number = Annotated[float, Field(ge=0, allow_inf_nan=False), _AS_WRITTEN] | None
_Whole = _Index | None

# Served with a draft, never stored: worked out when it is read, and refused in a stored one.
WORKED_OUT = frozenset({'amount_in_brackets', 'assumed', 'range_low'})
NOT_STORED = {'lines': {'__all__': set(WORKED_OUT)}}


# ---- the draft ----


class _Part(BaseModel):
    """An object of a draft: an unknown field is refused, in a stored draft before anything else in the object."""

    model_config = ConfigDict(extra='forbid')

    @model_validator(mode='before')
    @classmethod
    def _known_fields(cls, value: Any, info: ValidationInfo) -> Any:
        if info.context is _STORED:
            _refuse_unknown_fields(value, cls.model_fields)
        return value


def _refuse_unknown_fields(value: object, fields: Collection[str]) -> None:
    """ValueError for a key of a stored object (`value`, if it is one) that is no field, or a worked-out one."""
    if isinstance(value, dict):
        for key in cast(dict[Any, Any], value):
            if key not in fields or key in WORKED_OUT:
                raise ValueError((str(key),), 'is not a field')


def _checked_after_suggestions(schema: dict[str, Any]) -> None:
    """A step's fields as the API has always listed them; they are declared in the order they are stored."""
    for name in ('checked', 'input_lines', 'input_steps', 'portions'):
        schema['properties'][name] = schema['properties'].pop(name)


class DraftCandidate(_Part):
    """A catalogue ingredient offered for a line's name that matched none, with how alike the names are."""

    ingredient_id: _Id
    score: _Score = Field(description='0 to 1; a suggestion, never a match')


class DraftRecipeOffer(_Part):
    """A recipe a line's name may be (#45): a saved one, or another import still in review. Exactly one."""

    recipe_id: _Id | None = None
    import_id: _Id | None = Field(default=None, description='An import still in review; saved, it becomes a recipe')


class DraftLine(_Part):
    """An ingredient line of a draft: the line as written, and what was read from it (any part may be unset)."""

    text: _LineText = Field(description='The line as written')
    status: Literal['parsed', 'unparsed'] = Field(
        default='parsed', description='`unparsed`: kept only as its text, to fix by hand'
    )
    group_label: _Name = None
    quantity_text: _Name = None
    quantity: _Number = None
    unit: _Name = None
    item_size: _ItemSize | None = None
    name: _Name = Field(default=None, description='The ingredient as named in the source')
    ingredient_id: _Id | None = Field(
        default=None,
        description='The catalogue ingredient it matched; null if none. How sure the match is: `confidence.ingredient`',
    )
    candidates: list[DraftCandidate] = Field(
        default_factory=list[DraftCandidate],
        max_length=MAX_CANDIDATES,
        description='Ingredients to offer when the name matched none (several alike, or only similar), best first',
    )
    new_ingredient_name: _Name = Field(
        default=None, description='The name proposed for a new ingredient when none matched; never created by itself'
    )
    sub_recipe_id: _Id | None = None
    sub_recipe_variant_id: _Id | None = Field(
        default=None, description='The variant of `sub_recipe_id` the cook linked, if any; never set by an import'
    )
    recipe_offers: list[DraftRecipeOffer] = Field(
        default_factory=list[DraftRecipeOffer],
        max_length=MAX_OFFERS,
        description="Recipes whose title is the line's name, to offer as its sub-recipe; never linked by themselves",
    )
    optional: bool = False
    prep_note: _Text = None
    confidence: dict[LinePart, Level] = Field(
        default_factory=dict[LinePart, Level], description='A part with no entry is high'
    )
    amount_in_brackets: bool = Field(
        default=False,
        description="Whether `quantity` is the text's lone bracketed amount in `unit`, not its leading number "
        "('1/2 tsp (3g)' kept as 3 g): a form can show the precise measure in its place. Worked out when the draft "
        'is served, never stored; ignored when sent',
    )
    assumed: list[LinePart] = Field(
        default_factory=list[LinePart],
        description='Parts reading the line had to assume (whose cup, a bare count, an amount written but not read): '
        'unlike `confidence`, which a model or loose text caps on every part, it marks only real guesses. Worked out '
        'from `text` when the draft is served, never stored; ignored when sent',
    )
    range_low: _Number = Field(
        default=None,
        description="The low end of an amount typed as a range ('2-3 tbsp' is a `quantity` of 3, `range_low` 2); null "
        'if it is none. Worked out when the draft is served, never stored; ignored when sent',
    )
    checked: list[LinePart] = Field(
        default_factory=list[LinePart],
        description='Parts the cook confirmed in the review (#220): no longer unsure; `confidence` is kept as read',
    )


class DraftSuggestedInput(_Part):
    """An input a step seems to use, for the cook to confirm: a line its text names (#46), one or two or more to
    choose between, by index in `lines`; or an earlier step a model read it as using (#230), by index in `steps`.
    Exactly one of the two lists is filled."""

    lines: list[_Index] = Field(
        default_factory=list[_Index],
        max_length=MAX_CHOICES,
        description="Indexes into the draft's `lines`; two or more when the text could mean any one of them",
    )
    steps: list[_Index] = Field(
        default_factory=list[_Index],
        max_length=MAX_CHOICES,
        description="Indexes of earlier steps in the draft's `steps` whose output it uses (#230)",
    )
    mention: _NameItem = Field(description='The words of the step that named it')
    portion: Portion | None = Field(
        default=None, description='A fraction of the input the text says it uses ("half the butter"); null: the whole'
    )
    confidence: Level = Field(default='high', description='`low` for a choice between lines')
    # Optional (#484): a draft stored before it reads with none.
    reason: _NameItem | None = Field(
        default=None,
        description='Why it was suggested, in the app\'s own words ("named", "follows on from step 3", "first unused '
        'sugar"); null if it does not say',
    )


class DraftPortion(_Part):
    """How much of one of a draft step's inputs it uses, as typed (#220): a line or another step, by index."""

    line: _Whole = None
    step: _Whole = None
    text: _NameItem


class DraftStep(_Part):
    """A step of a draft."""

    model_config = ConfigDict(json_schema_extra=_checked_after_suggestions)

    text: _TextItem
    duration_s: _Whole = None
    temperature: _Temperature | None = None
    temperature_unit: Literal['C', 'F'] | None = None
    confidence: dict[StepPart, Level] = Field(
        default_factory=dict[StepPart, Level], description='A part with no entry is high'
    )
    checked: list[StepPart] = Field(
        default_factory=list[StepPart],
        description='Parts the cook confirmed in the review (#220): no longer unsure; `confidence` is kept as read',
    )
    suggested_inputs: list[DraftSuggestedInput] = Field(
        default_factory=list[DraftSuggestedInput],
        max_length=MAX_SUGGESTIONS,
        description='Lines or earlier steps it seems to use, for the cook to confirm; none is an input until confirmed',
    )
    input_lines: list[_Index] = Field(
        default_factory=list[_Index],
        max_length=MAX_LINES,
        description="What the cook made the step use (#220): indexes into the draft's `lines`",
    )
    input_steps: list[_Index] = Field(
        default_factory=list[_Index], max_length=MAX_STEPS, description='Indexes of other steps in `steps`'
    )
    portions: list[DraftPortion] = Field(
        default_factory=list[DraftPortion],
        max_length=MAX_LINES + MAX_STEPS,
        description='How much of an input it uses, as typed; checked when the recipe is saved',
    )
    photos: list[_Id] = Field(
        default_factory=list[_Id],
        max_length=MAX_STEP_PHOTOS,
        description="The import's step photos (#310) that are for this step, by id, in order; each on one step only. "
        "Whether one was accepted is in the import's `step_photos`. An id the import has no photo of is dropped",
    )


class DraftExtraYield(_Part):
    """An extra yield the import read (#259): the same batch in other terms. A range leaves the quantity unset."""

    quantity: _Number = Field(default=None, description='Unset for a range ("18 to 24 cupcakes"), kept in `note`')
    unit: _Name = None
    note: _Name = None
    tin: _Name = None
    confidence: dict[ExtraYieldPart, Level] = Field(
        default_factory=dict[ExtraYieldPart, Level], description='A part with no entry is high'
    )
    checked: list[ExtraYieldPart] = Field(
        default_factory=list[ExtraYieldPart], description='Parts the cook confirmed in the review'
    )


class DraftTag(_Part):
    """A manual tag a draft proposes."""

    name: _NameItem
    kind: Literal['type', 'cuisine', 'occasion', 'other']


class Draft(_Part):
    """An import's draft (version 1): a recipe as `RecipeIn` has it, but looser; every field may be empty.

    At most 500 lines, 200 steps and 50 tags; every string is stored cleaned of control characters and bidi
    overrides. Nothing is checked against the catalogue until the reviewed recipe is saved.
    """

    title: _Name = None
    description: _Text = None
    yield_quantity: _Number = None
    yield_unit: _Name = None
    yield_label: _Name = None
    servings_low: _Whole = None
    servings_high: _Whole = None
    work_time_s: _Whole = None
    total_time_s: _Whole = None
    complexity: _Whole = None
    tin_size: _Name = None
    source: _Text = None
    notes: _Text = None
    region: RegionKey | None = None
    image_url: _HttpUrl | None = Field(
        default=None, description="The source's picture, an http(s) address kept as text; never fetched"
    )
    variant_of_import: _Id | None = Field(
        default=None, description='For a variant found beside its base in one original: the import holding the base'
    )
    variant_changes: list[_TextItem] = Field(
        default_factory=list[_TextItem],
        max_length=MAX_CHANGES,
        description="A variant's differences from its base, as the source writes them",
    )
    region_inferred: bool = Field(default=False, description='Whether `region` was inferred rather than chosen')
    region_clues: list[_NameItem] = Field(
        default_factory=list[_NameItem], max_length=MAX_CLUES, description='What the region was inferred from'
    )
    tags: list[DraftTag] = Field(default_factory=list[DraftTag], max_length=MAX_TAGS)
    extra_yields: list[DraftExtraYield] = Field(
        default_factory=list[DraftExtraYield],
        max_length=MAX_EXTRA_YIELDS,
        description='The same batch in other terms, as read (#259); none in a draft stored before them',
    )
    aliases: list[_Alias] = Field(
        default_factory=list[_Alias],
        max_length=MAX_ALIASES,
        description='Other names the cook gave it in the review (#268); none in a draft stored before them',
    )
    alias_suggestions: list[_Alias] = Field(
        default_factory=list[_Alias],
        max_length=MAX_ALIASES,
        description=(
            'Other names the source gives the recipe (#270), only ever suggested: the cook adds each to `aliases` '
            'or none; none in a draft stored before them'
        ),
    )
    lines: list[DraftLine] = Field(default_factory=list[DraftLine], max_length=MAX_LINES)
    steps: list[DraftStep] = Field(default_factory=list[DraftStep], max_length=MAX_STEPS)
    confidence: dict[RecipePart, Level] = Field(
        default_factory=dict[RecipePart, Level], description='A field with no entry is high'
    )
    checked: list[RecipePart] = Field(
        default_factory=list[RecipePart],
        description='Parts the cook confirmed in the review (#220): no longer unsure; `confidence` is kept as read',
    )
    measured_weight_g: _Number = Field(default=None, description='What the whole recipe weighs, if the cook weighed it')
    source_language: _Language | None = Field(
        default=None,
        description='The language a model translated this draft from into English (#294), such as "Hebrew", for the '
        "review's note only: never saved with the recipe. Null when it was not translated",
    )
    variant_complete: bool = Field(
        default=False,
        description='For a variant found beside its base: whether the source writes it out in full (#320), so what it '
        'leaves out is not in it. False, as in a draft stored before it: it holds only its changes',
    )
    variant_cut_off: bool = Field(
        default=False,
        description='For a variant: whether the document begins or ends within it (#320), so part is missing',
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
    seen: set[str] = {recipe_name_key(title)} if title else set()
    found: list[str] = []
    for value in cast(list[Any], values)[:ALIAS_ENTRIES_READ]:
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


# Pydantic's errors in the draft's own words, which the review shows the cook.
_MESSAGES = {
    'string_type': 'must be text',
    'string_too_long': 'must be at most {max_length} characters',
    'string_pattern_mismatch': 'must be an http or https address',
    'float_type': 'must be a number',
    'finite_number': 'must be a number',
    'int_type': 'must be a whole number',
    'greater_than_equal': 'must not be negative',
    'less_than_equal': 'must be at most {le:g}',
    'bool_type': 'must be true or false',
    'literal_error': 'must be one of {expected}',
    'string_unicode': 'must be one of the known words',  # a word with a lone surrogate; text is cleaned of them first
    'list_type': 'must be a list',
    'too_long': 'must hold at most {max_length} items',
    'dict_type': 'must be an object',
    'model_type': 'must be an object',
    'missing': 'is required',
}


def _draft_error(exc: ValidationError) -> DraftError:
    """The first of Pydantic's errors, as the draft's own."""
    error = exc.errors(include_url=False)[0]
    kind, loc, context = error['type'], error['loc'], error.get('ctx', {})
    if kind == 'value_error':  # one of the checks above, which knows its place only within the value
        within, message = context['error'].args
        return DraftError((*loc, *within), message)
    if loc and loc[-1] == '[key]':  # a part `confidence` does not have
        return DraftError(loc[:-1], 'is not a field')
    if kind == 'model_type' and not loc:
        return DraftError((), 'the draft must be an object')
    if kind == 'literal_error':  # "'a', 'b' or 'c'"
        context = {'expected': context['expected'].replace("'", '').replace(' or ', ', ')}
    # Untrusted input must never crash this: an error not foreseen above keeps Pydantic's own words.
    return DraftError(loc, _MESSAGES[kind].format(**context) if kind in _MESSAGES else error['msg'])


def validate_draft(document: Any) -> dict[str, Any]:
    """The draft `document` checked against version 1 and cleaned, with every field present; DraftError if not."""
    try:
        checked = Draft.model_validate(document, strict=True, context=_STORED)
    except ValidationError as exc:
        raise _draft_error(exc) from None  # Pydantic's error quotes the recipe, and failures are logged
    draft = checked.model_dump(exclude=NOT_STORED)
    _check_parts(draft)
    _check_suggested_lines(draft)
    _check_step_inputs(draft)
    _check_sub_recipe_variants(draft)
    if len(dump_draft(draft)) > MAX_DRAFT_CHARS:
        raise DraftError((), 'the draft is larger than 1 MiB')
    return draft


def _check_parts(draft: dict[str, Any]) -> None:
    """Each checked mark is made once, an offer, a suggestion and a portion each name one kind of thing, and a photo
    is on one step."""
    objects = [((), draft)]
    objects += [
        ((field, i), item) for field in ('extra_yields', 'lines', 'steps') for i, item in enumerate(draft[field])
    ]
    for loc, item in objects:
        for i, part in enumerate(item['checked']):
            if part in item['checked'][:i]:
                raise DraftError((*loc, 'checked', i), 'names a part twice')
    for i, line in enumerate(draft['lines']):
        for j, offer in enumerate(line['recipe_offers']):
            if (offer['recipe_id'] is None) == (offer['import_id'] is None):
                raise DraftError(('lines', i, 'recipe_offers', j), 'must name either a recipe or an import')
    for i, step in enumerate(draft['steps']):
        for j, suggestion in enumerate(step['suggested_inputs']):
            loc = ('steps', i, 'suggested_inputs', j)
            if not suggestion['lines'] and not suggestion['steps']:
                raise DraftError(loc, 'must name lines or an earlier step')
            if suggestion['lines'] and suggestion['steps']:
                raise DraftError(loc, 'must name lines or an earlier step, not both')
        for j, portion in enumerate(step['portions']):
            if (portion['line'] is None) == (portion['step'] is None):
                raise DraftError(('steps', i, 'portions', j), 'must name either a line or a step')
    photos: set[str] = set()
    for i, step in enumerate(draft['steps']):
        for j, photo in enumerate(step['photos']):
            if photo in photos:
                raise DraftError(('steps', i, 'photos', j), 'names a photo twice')
            photos.add(photo)


def _check_suggested_lines(draft: dict[str, Any]) -> None:
    """Every line a step's suggestion names is one of the draft's, and every step one before it; each named once."""
    count = len(draft['lines'])
    for s, step in enumerate(draft['steps']):
        for i, suggestion in enumerate(step['suggested_inputs']):
            for field, what in (('lines', 'line'), ('steps', 'step')):
                seen: set[int] = set()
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
            seen: set[int] = set()
            for i, index in enumerate(step[field]):
                loc = ('steps', s, field, i)
                if index >= count:
                    raise DraftError(loc, f'is not {"a line" if what == "line" else "another step"} of this draft')
                if what == 'step' and index == s:
                    raise DraftError(loc, 'is not another step of this draft')
                if index in seen:
                    raise DraftError(loc, f'names a {what} twice')
                seen.add(index)
        named: set[tuple[str, int]] = set()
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
    return validate_draft({})
