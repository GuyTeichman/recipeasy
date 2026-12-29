"""Export format v1 (#49): the document an export's `recipeasy.json` holds, its version upgrades, and its checks.

Pure: no database and no files. `docs/export-format.md` documents every field; this module is the authority.

- **Fields are the database's.** Each object's field names are the column names, and its values the stored values
  (booleans as true/false). A flag with no entry is unknown, exactly as in the database, and an item weight's null
  region means every region.
- **Versioned on its own.** `format_version` is the format's number, independent of the database schema. A field
  added as optional does not bump it: a document without it reads as the field's default. A breaking change bumps
  it and adds an entry to `UPGRADES`, which `upgrade` applies one version at a time, as patches are upgraded
  (ADR-0003). A version newer than this Recipeasy knows is refused, never guessed.
- **Strict.** An unknown field is refused, not ignored, so data a newer version wrote is never silently dropped;
  a value of the wrong JSON type is refused, not coerced.
- **Self-contained.** `validate` checks that ids are unique lowercase uuids, that every reference resolves inside
  the document, that names a save would refuse as taken are distinct, and that no recipe contains itself. Each
  error names its place in the document as a dotted path (`recipes.3.lines.2.ingredient_id`).

What a save checks with the database's help (the rules a recipe obeys, a patch's line bodies) the import runs
after this, on the document's domain values.
"""

import copy
import re
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from typing import Annotated, Any, Literal, cast

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError, model_validator

from recipeasy.domain.catalogue import Region, Tag, with_animal_derived
from recipeasy.domain.derived_tags import FLAG_KEYS
from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.limits import (
    MAX_CAPTION,
    MAX_COMPLEXITY,
    MAX_PLURAL,
    MAX_QUANTITY_TEXT,
    MAX_REVISION,
    MIN_COMPLEXITY,
)
from recipeasy.domain.names import name_key
from recipeasy.domain.patch import Seconds, Servings
from recipeasy.domain.recipe import MAX_STEP_PHOTOS, recipe_name_key
from recipeasy.domain.shelves import MAX_SHELVES, SHELF_ID, UNTAGGED
from recipeasy.domain.tag_hierarchy import graph_problem

__all__ = [
    'FORMAT',
    'FORMAT_VERSION',
    'JSON_NAME',
    'MAX_JSON_BYTES',
    'MAX_PHOTO_BYTES',
    'MAX_STEP_PHOTOS',
    'PHOTO_NAME',
    'UPGRADES',
    'ExportDocument',
    'invalid',
    'upgrade',
    'validate',
]

FORMAT = 'recipeasy-export'
FORMAT_VERSION = 1
"""The export format this code writes, and the newest it reads."""

UPGRADES: Mapping[int, Callable[[dict[str, Any]], dict[str, Any]]] = {}
"""Version n -> a pure function taking a version n document to version n + 1's. Empty while v1 is the only one.

A migration that changes the meaning of stored data (as 0013's regions did) must add a step here in the same PR;
the frozen fixtures in `tests/fixtures/export/` are imported on every build, so forgetting fails CI.
"""

JSON_NAME = 'recipeasy.json'
MAX_JSON_BYTES = 64 * 1024 * 1024
# A stored photo is re-encoded at most 2048 px a side (`photos.MAX_EDGE`), so even an RGBA PNG of noise is under
# 17 MiB; an upload's own 10 MiB limit applies to what was sent, not to what was stored.
MAX_PHOTO_BYTES = 32 * 1024 * 1024
# A photo as `photos.save` names it, relative to the data dir; the export holds it under the same name.
PHOTO_NAME = re.compile(r'photos/[0-9a-f]{32}\.(jpg|png|webp)')

_UUID = r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
# As the database's default writes it: strftime('%Y-%m-%dT%H:%M:%fZ', 'now').
_TIMESTAMP = r'^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,9})?Z$'  # \d is any script's
_INT64 = 2**63 - 1  # an SQLite INTEGER


def _not_blank(text: str) -> str:
    # The name key drops all Unicode whitespace and invisible characters, so '​' is blank too.
    if not name_key(text):
        raise ValueError('must not be blank')
    return text


Id = Annotated[str, Field(pattern=_UUID)]
Timestamp = Annotated[str, Field(pattern=_TIMESTAMP)]
Name = Annotated[str, AfterValidator(_not_blank)]
Positive = Annotated[float, Field(gt=0, allow_inf_nan=False)]
Finite = Annotated[float, Field(allow_inf_nan=False)]
Whole = Annotated[int, Field(ge=0, le=_INT64)]
# The bounds a save enforces (Seconds and Servings are `domain.patch`'s, which the API's match), so an import
# stores nothing a save could not.
QuantityText = Annotated[str, Field(max_length=MAX_QUANTITY_TEXT)]
Caption = Annotated[str, Field(max_length=MAX_CAPTION)]
Position = Annotated[int, Field(ge=0, le=_INT64)]
Size = Literal['each', 's', 'm', 'l', 'xl']


class _Model(BaseModel):
    # strict: JSON true is not a quantity of 1, nor "2" a position. extra='forbid': no field is ignored.
    model_config = ConfigDict(extra='forbid', frozen=True, strict=True)


ShelfId = Annotated[str, Field(pattern=SHELF_ID)]


class ShelvesDoc(_Model):
    """The Recipes page's shelf layout (#285): shelves by tag id, or 'untagged'; each names a tag in the export."""

    order: Annotated[list[ShelfId], Field(max_length=MAX_SHELVES)]
    hidden: Annotated[list[ShelfId], Field(max_length=MAX_SHELVES)]


class SettingsDoc(_Model):
    """The app settings; a key left out is the setting's default."""

    kitniyot: Literal['on', 'off'] = 'on'
    kitchen_region: Region | None = None
    # Left out while unset, and by an export from before shelves: the page then shows its default layout.
    shelves: ShelvesDoc | None = None
    # Whether a model translates an import into English (#294). Left out while on, the default, and by an export
    # from before the setting, which then imports as on.
    translate_imports: Literal['on', 'off'] = 'on'


class CategoryDoc(_Model):
    id: Id
    name: Name
    parent_id: Id | None = None


class ItemWeightDoc(_Model):
    size: Size
    region: Region | None = None  # null: the same in every region
    weight_g: Positive
    source: str | None = None


class IngredientDoc(_Model):
    id: Id
    name: Name
    category_id: Id | None = None
    density_g_per_ml: Positive | None = None
    density_source: str | None = None
    default_item_size: Size | None = None
    leavening: bool = False
    # How a baker measures it (#169). Left out by an export from before it: read from `display_as_count`.
    measured_as: Literal['weigh', 'pour', 'count'] | None = None
    # What measured_as 'count' replaced: true is 'count', false 'weigh'. Read from an export from before #169,
    # never written; given beside a measured_as it disagrees with, the document is refused rather than one chosen.
    display_as_count: bool | None = None
    # The plural a counted line shows (#124); null, or left out by an export from before it: read by rule.
    plural_name: Annotated[Name, Field(max_length=MAX_PLURAL)] | None = None
    aliases: list[Name] = Field(default_factory=list)
    # No entry = unknown. 'depends' (#234): no with a suitable product only; an export from before it has none.
    flags: dict[str, Literal['yes', 'no', 'depends']] = Field(default_factory=dict)
    item_weights: list[ItemWeightDoc] = Field(default_factory=list[ItemWeightDoc])
    created_at: Timestamp
    updated_at: Timestamp

    @model_validator(mode='after')
    def _measured_as_agrees(self) -> 'IngredientDoc':
        if self.display_as_count is not None and self.measured_as is not None:
            if self.display_as_count != (self.measured_as == 'count'):
                raise ValueError('display_as_count disagrees with measured_as; give measured_as alone')
        return self

    @property
    def measured(self) -> Literal['weigh', 'pour', 'count']:
        """How it is measured: its `measured_as`, else 'count' for an older export's display_as_count, else 'weigh'."""
        if self.measured_as is not None:
            return self.measured_as
        return 'count' if self.display_as_count else 'weigh'


class TagDoc(_Model):
    id: Id
    name: Name
    kind: Literal['type', 'cuisine', 'occasion', 'other']
    # The type tags it sits under (#272); left out when none, and by an export from before the hierarchy.
    parents: list[Id] = Field(default_factory=list)


class LineDoc(_Model):
    id: Id
    position: Position
    group_label: str | None = None
    quantity_text: QuantityText | None = None
    quantity: Positive | None = None
    unit: str | None = None
    item_size: Size | None = None
    # Informational: an import works them out again from the line and the catalogue, as a save does.
    normalised_quantity: Annotated[float, Field(ge=0, allow_inf_nan=False)] | None = None
    normalised_unit: Literal['g', 'ml'] | None = None
    ingredient_id: Id | None = None
    sub_recipe_id: Id | None = None
    sub_recipe_variant_id: Id | None = None
    optional: bool = False
    prep_note: str | None = None


class StepInputDoc(_Model):
    line_id: Id | None = None
    from_step_id: Id | None = None
    portion_kind: Literal['fraction', 'amount'] | None = None
    portion_value: Positive | None = None

    @model_validator(mode='after')
    def _one_source(self) -> 'StepInputDoc':
        if (self.line_id is None) == (self.from_step_id is None):
            raise ValueError('an input names exactly one of line_id and from_step_id')
        if (self.portion_kind is None) != (self.portion_value is None):
            raise ValueError('portion_kind and portion_value go together')
        return self


class StepPhotoDoc(_Model):
    id: Id
    position: Position
    path: str
    caption: Caption | None = None
    created_at: Timestamp | None = None  # left out: the time of the import


class StepDoc(_Model):
    id: Id
    position: Position
    text: str
    duration_s: Seconds | None = None
    temperature: Finite | None = None
    temperature_unit: Literal['C', 'F'] | None = None
    inputs: list[StepInputDoc] = Field(default_factory=list[StepInputDoc])
    photos: list[StepPhotoDoc] = Field(default_factory=list[StepPhotoDoc])


class ExtraYieldDoc(_Model):
    quantity: Positive
    unit: str
    note: str | None = None
    tin: str | None = None


class RecipeDoc(_Model):
    id: Id
    title: str
    description: str | None = None
    yield_quantity: Positive | None = None
    yield_unit: str | None = None
    yield_label: str | None = None
    # The same batch in other terms (#257), in order. Left out by an export from before them, and by one of a recipe
    # with none: none.
    extra_yields: list[ExtraYieldDoc] = Field(default_factory=list[ExtraYieldDoc])
    # Other names it is known by (#268), in order. Left out by an export from before them, and by one of a recipe with
    # none: none. Each is checked as a save checks it (`validate_recipe`), and across the library below.
    aliases: list[str] = Field(default_factory=list)
    servings_low: Servings | None = None
    servings_high: Servings | None = None
    measured_weight_g: Positive | None = None
    work_time_s: Seconds | None = None
    total_time_s: Seconds | None = None
    complexity: Annotated[int, Field(ge=MIN_COMPLEXITY, le=MAX_COMPLEXITY)] | None = None
    tin_size: str | None = None
    region: Region | None = None
    region_inferred: bool = False
    photo: str | None = None
    source: str | None = None
    notes: str | None = None
    created_at: Timestamp
    updated_at: Timestamp
    # Which state of the recipe this is (#106). Left out by an export from before it: 1, as migration 0018 starts one.
    # At most 2**53, so a client's number still counts it exactly; 2**53 saves are out of reach anyway.
    revision: Annotated[int, Field(ge=1, le=MAX_REVISION)] = 1
    tag_ids: list[Id] = Field(default_factory=list)
    lines: list[LineDoc] = Field(default_factory=list[LineDoc])
    steps: list[StepDoc] = Field(default_factory=list[StepDoc])


class VariantDoc(_Model):
    id: Id
    base_recipe_id: Id
    name: Name
    format_version: Annotated[int, Field(ge=1, le=_INT64)]  # the patch format's, not the export's
    operations: list[Any]  # the patch as stored; read and checked as a variant save reads it, by the import
    # Informational: an import works it out again from the patch and the base.
    status: Literal['ok', 'needs_review'] = 'ok'
    # Its own photo (#176), an entry of `files`. Left out by an export from before it: none, so it shows its base's.
    photo: str | None = None
    # Its own source (#286), beside its base's. Left out by an export from before it, and when it has none.
    source: str | None = None
    created_at: Timestamp
    updated_at: Timestamp


class FileDoc(_Model):
    sha256: Annotated[str, Field(pattern=r'^[0-9a-f]{64}$')]
    size: Annotated[int, Field(ge=0, le=MAX_PHOTO_BYTES)]


class ExportDocument(_Model):
    """A whole `recipeasy.json`, in the current format version."""

    format: Literal['recipeasy-export']
    format_version: Literal[1]
    # The database's migration number at export: informational, and what the import's seed catch-up reads.
    schema_version: Annotated[int, Field(ge=0, le=_INT64)]
    app_version: str
    exported_at: str
    settings: SettingsDoc = Field(default_factory=SettingsDoc)
    categories: list[CategoryDoc] = Field(default_factory=list[CategoryDoc])
    ingredients: list[IngredientDoc] = Field(default_factory=list[IngredientDoc])
    tags: list[TagDoc] = Field(default_factory=list[TagDoc])
    recipes: list[RecipeDoc] = Field(default_factory=list[RecipeDoc])
    variants: list[VariantDoc] = Field(default_factory=list[VariantDoc])
    # Every photo a recipe, variant or step refers to, by its name in the archive.
    files: dict[str, FileDoc] = Field(default_factory=dict)


Loc = tuple[str | int, ...]


def invalid(loc: Loc, message: str) -> InvalidFieldError:
    """An InvalidFieldError at `loc` in the document, its message starting with the dotted path."""
    where = '.'.join(str(part) for part in loc)
    return InvalidFieldError(loc, f'{where}: {message}' if where else message)


def upgrade(document: Any, *, steps: Mapping[int, Callable[[dict[str, Any]], dict[str, Any]]] = UPGRADES) -> Any:
    """Bring a decoded `recipeasy.json` up to FORMAT_VERSION, one version step at a time; the input is untouched.

    InvalidFieldError if it is no Recipeasy export, or its version does not exist or is newer than this code reads.
    """
    if not isinstance(document, dict):
        raise invalid((), 'is not a JSON object, so not a Recipeasy export')
    document = cast(dict[str, Any], document)  # decoded JSON: an object's keys are strings
    if document.get('format') != FORMAT:
        raise invalid(('format',), f'is not {FORMAT!r}, so this is not a Recipeasy export')
    version = document.get('format_version')
    if type(version) is not int or version < 1:
        raise invalid(('format_version',), f'{version!r} is no export format version')
    if version > FORMAT_VERSION:
        raise invalid(
            ('format_version',),
            f'export format version {version} is newer than this Recipeasy reads ({FORMAT_VERSION}); '
            'upgrade Recipeasy to import it',
        )
    if version == FORMAT_VERSION:
        return document  # nothing to do, and a copy of a large document is costly
    document = copy.deepcopy(document)  # step functions may build on their input; the caller's stays as it was
    for step in range(version, FORMAT_VERSION):
        document = steps[step](document)
        document['format_version'] = step + 1
    return document


def validate(document: Any) -> ExportDocument:
    """Upgrade a decoded `recipeasy.json` and check it whole; InvalidFieldError at the first problem, by its path."""
    try:
        _check_text(document)
        upgraded = upgrade(document)
        try:
            parsed = ExportDocument.model_validate(upgraded)
        except ValidationError as error:
            first = error.errors()[0]
            raise invalid(tuple(first['loc']), first['msg']) from None
        _Checks(parsed).run()
    except RecursionError:  # JSON nested deeper than any export, which the parser still read
        raise invalid((), 'nests deeper than any Recipeasy export') from None
    return parsed


def _check_text(document: Any) -> None:
    """Refuse a string (a key or a value) holding a lone surrogate: JSON may escape one, but it is no text to store."""
    # An explicit stack, not recursion: the JSON parser accepts nesting deeper than the recursion limit. A first
    # pass holds values only; paths, which cost a tuple per value, are built only to name a bad string.
    values: list[Any] = [document]
    while values:
        value = values.pop()
        if isinstance(value, str):
            if not _is_text(value):
                break
        elif isinstance(value, dict):
            mapping = cast(dict[str, Any], value)  # decoded JSON: an object's keys are strings
            if not all(_is_text(key) for key in mapping):
                break
            values.extend(mapping.values())
        elif isinstance(value, list):
            values.extend(cast(list[Any], value))
    else:
        return
    stack: list[tuple[Any, Loc]] = [(document, ())]
    while stack:
        value, loc = stack.pop()
        if isinstance(value, str):
            _encodable(value, loc)
        elif isinstance(value, dict):
            for key, item in cast(dict[str, Any], value).items():
                _encodable(key, (*loc, key) if _is_text(key) else loc)
                stack.append((item, (*loc, key)))
        elif isinstance(value, list):
            stack.extend((item, (*loc, index)) for index, item in enumerate(cast(list[Any], value)))


def _is_text(text: str) -> bool:
    try:
        text.encode('utf-8')
    except UnicodeEncodeError:
        return False
    return True


def _encodable(text: str, loc: Loc) -> None:
    if not _is_text(text):
        where = tuple(part if not isinstance(part, str) or _is_text(part) else '?' for part in loc)
        raise invalid(where, 'holds a lone surrogate, which is not text')


class _Checks:
    """The checks across the document: ids, references, names, photos and cycles."""

    def __init__(self, document: ExportDocument) -> None:
        self.doc = document
        self.categories = {c.id: c for c in document.categories}
        self.ingredients = {i.id: i for i in document.ingredients}
        self.tags = {t.id: t for t in document.tags}
        self.recipes = {r.id: r for r in document.recipes}
        self.variants = {v.id: v for v in document.variants}

    def run(self) -> None:
        self._unique_ids()
        self._categories()
        self._ingredients()
        self._names(((('tags', i, 'name'), t.name) for i, t in enumerate(self.doc.tags)), 'tag')
        self._tag_hierarchy()
        self._shelves()
        self._recipes()
        self._recipe_names()
        self._variants()
        self._photos()
        self._no_recipe_contains_itself()

    def _unique_ids(self) -> None:
        """Each id appears once in the document, as the app mints them: no recipe and variant share one."""
        seen: dict[str, Loc] = {}

        def check(loc: Loc, value: str) -> None:
            if value in seen:
                raise invalid(loc, f'id {value} is used twice (also at {".".join(map(str, seen[value]))})')
            seen[value] = loc

        for kind in ('categories', 'ingredients', 'tags', 'recipes', 'variants'):
            for index, item in enumerate(getattr(self.doc, kind)):
                check((kind, index, 'id'), item.id)
        for r, recipe in enumerate(self.doc.recipes):
            for index, line in enumerate(recipe.lines):
                check(('recipes', r, 'lines', index, 'id'), line.id)
            for index, step in enumerate(recipe.steps):
                check(('recipes', r, 'steps', index, 'id'), step.id)
                for p, photo in enumerate(step.photos):
                    check(('recipes', r, 'steps', index, 'photos', p, 'id'), photo.id)

    def _tag_hierarchy(self) -> None:
        """The tags' parents keep the hierarchy's rules, as a save checks them (`domain.tag_hierarchy`)."""
        tags = {t.id: Tag(t.id, t.name, t.kind) for t in self.doc.tags}
        found = graph_problem({t.id: t.parents for t in self.doc.tags if t.parents}, tags)
        if found is not None:
            child, index, message = found
            position = next(i for i, t in enumerate(self.doc.tags) if t.id == child)
            loc: Loc = ('tags', position, 'parents') if index is None else ('tags', position, 'parents', index)
            raise invalid(loc, message)

    def _shelves(self) -> None:
        """The shelf layout names tags in the export, each once per list."""
        layout = self.doc.settings.shelves
        if layout is None:
            return
        for field in ('order', 'hidden'):
            seen: set[str] = set()
            for index, shelf in enumerate(getattr(layout, field)):
                loc = ('settings', 'shelves', field, index)
                if shelf != UNTAGGED and shelf not in self.tags:
                    raise invalid(loc, 'names no tag in the export')
                if shelf in seen:
                    raise invalid(loc, 'names a shelf listed already')
                seen.add(shelf)

    def _categories(self) -> None:
        self._names(((('categories', i, 'name'), c.name) for i, c in enumerate(self.doc.categories)), 'category')
        for index, category in enumerate(self.doc.categories):
            if category.parent_id is not None and category.parent_id not in self.categories:
                raise invalid(('categories', index, 'parent_id'), 'names no category in the export')
        for index, category in enumerate(self.doc.categories):
            seen = {category.id}
            parent = category.parent_id
            while parent is not None:
                if parent in seen:
                    raise invalid(('categories', index, 'parent_id'), 'the category ends up under itself')
                seen.add(parent)
                parent = self.categories[parent].parent_id

    def _ingredients(self) -> None:
        # Names and aliases share one namespace, as in the catalogue: a lookup must find one ingredient.
        names: list[tuple[Loc, str]] = []
        for index, ingredient in enumerate(self.doc.ingredients):
            names.append((('ingredients', index, 'name'), ingredient.name))
            names += [(('ingredients', index, 'aliases', a), alias) for a, alias in enumerate(ingredient.aliases)]
        self._names(names, 'ingredient name or alias')
        # A plural is not a name of its own, but it may not be another ingredient's name or alias (as on a save).
        owner = {name_key(name): loc[1] for loc, name in names}
        for index, ingredient in enumerate(self.doc.ingredients):
            loc = ('ingredients', index)
            if ingredient.plural_name is not None and owner.get(name_key(ingredient.plural_name), index) != index:
                raise invalid(
                    (*loc, 'plural_name'),
                    f'plural {ingredient.plural_name!r} is the name or an alias of the ingredient at '
                    f'ingredients.{owner[name_key(ingredient.plural_name)]}',
                )
            if ingredient.category_id is not None and ingredient.category_id not in self.categories:
                raise invalid((*loc, 'category_id'), 'names no category in the export')
            for flag in ingredient.flags:
                if flag not in FLAG_KEYS:
                    raise invalid((*loc, 'flags', flag), f'is no flag this Recipeasy knows ({", ".join(FLAG_KEYS)})')
            try:
                with_animal_derived({key: value == 'yes' for key, value in ingredient.flags.items()})
            except InvalidFieldError as error:
                raise invalid((*loc, *error.loc), error.message) from None
            weights = Counter((w.size, w.region) for w in ingredient.item_weights)
            for w, weight in enumerate(ingredient.item_weights):
                if weights[(weight.size, weight.region)] > 1:
                    raise invalid((*loc, 'item_weights', w), f'size {weight.size!r} is given twice for its region')

    def _recipes(self) -> None:
        for r, recipe in enumerate(self.doc.recipes):
            loc: Loc = ('recipes', r)
            for index, tag_id in enumerate(recipe.tag_ids):
                if tag_id not in self.tags:
                    raise invalid((*loc, 'tag_ids', index), 'names no tag in the export')
            if len(set(recipe.tag_ids)) != len(recipe.tag_ids):
                raise invalid((*loc, 'tag_ids'), 'lists a tag twice')
            _in_order(recipe.lines, (*loc, 'lines'))
            _in_order(recipe.steps, (*loc, 'steps'))
            for index, line in enumerate(recipe.lines):
                self._line(line, (*loc, 'lines', index), recipe.id)
            lines = {line.id for line in recipe.lines}
            earlier: set[str] = set()
            for s, step in enumerate(recipe.steps):
                for i, step_input in enumerate(step.inputs):
                    at = (*loc, 'steps', s, 'inputs', i)
                    if step_input.line_id is not None and step_input.line_id not in lines:
                        raise invalid((*at, 'line_id'), 'names no line of this recipe')
                    if step_input.from_step_id is not None and step_input.from_step_id not in earlier:
                        raise invalid((*at, 'from_step_id'), 'names no earlier step of this recipe')
                _in_order(step.photos, (*loc, 'steps', s, 'photos'))
                if len(step.photos) > MAX_STEP_PHOTOS:
                    raise invalid((*loc, 'steps', s, 'photos'), f'a step has at most {MAX_STEP_PHOTOS} photos')
                earlier.add(step.id)

    def _recipe_names(self) -> None:
        """Refuse an alias another recipe has as an alias or a title, as a save does (#268).

        Compared by `recipe_name_key`, as a save compares them. Titles may repeat, as they always could. An export
        with aliases was made under this rule, so one that breaks it was edited by hand: refused, naming the place,
        rather than an alias silently dropped.
        """
        titles: dict[str, list[int]] = {}
        for r, recipe in enumerate(self.doc.recipes):
            titles.setdefault(recipe_name_key(recipe.title), []).append(r)
        seen: dict[str, Loc] = {}
        for r, recipe in enumerate(self.doc.recipes):
            for a, alias in enumerate(recipe.aliases):
                loc: Loc = ('recipes', r, 'aliases', a)
                key = recipe_name_key(alias)
                if not key:
                    continue  # the recipe's own check refuses it
                owners = [other for other in titles.get(key, []) if other != r]
                if owners:
                    raise invalid(loc, f'alias {alias!r} is the title of the recipe at recipes.{owners[0]}')
                if key in seen and seen[key][1] != r:
                    other = '.'.join(map(str, seen[key]))
                    raise invalid(loc, f'alias {alias!r} is the same name as the alias at {other}')
                seen.setdefault(key, loc)

    def _line(self, line: LineDoc, loc: Loc, recipe_id: str) -> None:
        if (line.ingredient_id is None) == (line.sub_recipe_id is None):
            raise invalid((*loc, 'ingredient_id'), 'a line names exactly one of ingredient_id and sub_recipe_id')
        if line.ingredient_id is not None and line.ingredient_id not in self.ingredients:
            raise invalid((*loc, 'ingredient_id'), 'names no ingredient in the export')
        if line.sub_recipe_id is not None and line.sub_recipe_id not in self.recipes:
            raise invalid((*loc, 'sub_recipe_id'), 'names no recipe in the export')
        if line.sub_recipe_id == recipe_id:
            raise invalid((*loc, 'sub_recipe_id'), 'a recipe cannot be a sub-recipe of itself')
        if line.sub_recipe_variant_id is not None:
            variant = self.variants.get(line.sub_recipe_variant_id)
            if variant is None:
                raise invalid((*loc, 'sub_recipe_variant_id'), 'names no variant in the export')
            if variant.base_recipe_id != line.sub_recipe_id:
                raise invalid((*loc, 'sub_recipe_variant_id'), "is not a variant of the line's sub-recipe")

    def _variants(self) -> None:
        names: Counter[tuple[str, str]] = Counter()
        for index, variant in enumerate(self.doc.variants):
            loc = ('variants', index)
            if variant.base_recipe_id not in self.recipes:
                raise invalid((*loc, 'base_recipe_id'), 'names no recipe in the export')
            key = (variant.base_recipe_id, name_key(variant.name))
            names[key] += 1
            if names[key] > 1:
                raise invalid((*loc, 'name'), f'its original recipe already has a variant named {variant.name!r}')
            # Line bodies name ingredients and sub-recipes by id, as recipe lines do; a patch cannot keep one that
            # is gone (deleting it is refused while a patch uses it), so the export must hold it.
            for o, op in enumerate(variant.operations):
                body = cast(dict[str, Any], op).get('line') if isinstance(op, dict) else None
                if not isinstance(body, dict):
                    continue
                body = cast(dict[str, Any], body)
                for field, known, what in (
                    ('ingredient_id', self.ingredients, 'ingredient'),
                    ('sub_recipe_id', self.recipes, 'recipe'),
                ):
                    value = body.get(field)
                    if value is not None and (not isinstance(value, str) or value not in known):
                        raise invalid((*loc, 'operations', o, 'line', field), f'names no {what} in the export')

    def _photos(self) -> None:
        """Every photo a recipe, step or variant refers to is listed in `files` once, and every file listed is used."""
        for name in self.doc.files:  # first: a name is never used as a path, but one that is not ours is refused
            if not PHOTO_NAME.fullmatch(name):
                raise invalid(
                    ('files', name), 'is not a photo name Recipeasy writes (photos/<32 hex>.jpg, .png or .webp)'
                )
        used: dict[str, Loc] = {}

        def use(loc: Loc, path: str) -> None:
            if not PHOTO_NAME.fullmatch(path):
                raise invalid(loc, 'is not a photo name Recipeasy writes (photos/<32 hex>.jpg, .png or .webp)')
            if path not in self.doc.files:
                raise invalid(loc, f'{path} is not listed in files')
            if path in used:
                raise invalid(loc, f'{path} is also used at {".".join(map(str, used[path]))}; each photo has one owner')
            used[path] = loc

        for r, recipe in enumerate(self.doc.recipes):
            if recipe.photo is not None:
                use(('recipes', r, 'photo'), recipe.photo)
            for s, step in enumerate(recipe.steps):
                for p, photo in enumerate(step.photos):
                    use(('recipes', r, 'steps', s, 'photos', p, 'path'), photo.path)
        for v, variant in enumerate(self.doc.variants):
            if variant.photo is not None:
                use(('variants', v, 'photo'), variant.photo)
        for name in self.doc.files:
            if name not in used:
                raise invalid(('files', name), 'no recipe, variant or step uses this file')

    def _no_recipe_contains_itself(self) -> None:
        """No recipe or variant contains itself, by the edges a save's cycle check follows (`recipe_checks.reaches`).

        A recipe contains its lines' sub-recipes and the variants they choose; a variant its base, the sub-recipes
        its patch's line bodies name, and the variants it switches to. Read from the patch as stored, readable or not.
        """
        edges: dict[str, list[str]] = {node: [] for node in (*self.recipes, *self.variants)}
        for recipe in self.doc.recipes:
            for line in recipe.lines:
                edges[recipe.id] += [x for x in (line.sub_recipe_id, line.sub_recipe_variant_id) if x is not None]
        for variant in self.doc.variants:
            edges[variant.id].append(variant.base_recipe_id)
            for op in variant.operations:
                if not isinstance(op, dict):
                    continue
                op = cast(dict[str, Any], op)
                body = op.get('line')
                # Only ids can be edges; anything else in a patch is for parsing it to refuse.
                if op.get('op') in ('add_line', 'replace_line') and isinstance(body, dict):
                    sub_recipe_id = cast(dict[str, Any], body).get('sub_recipe_id')
                    edges[variant.id] += [x for x in (sub_recipe_id,) if isinstance(x, str)]
                if op.get('op') == 'switch_sub_variant' and isinstance(op.get('variant_id'), str):
                    edges[variant.id].append(op['variant_id'])
        # Depth-first, iteratively; grey nodes are on the current path, so meeting one again closes a cycle.
        state: dict[str, int] = {}  # 1 on the path, 2 done
        for start in edges:
            if start in state:
                continue
            stack: list[tuple[str, Iterable[str]]] = [(start, iter(edges[start]))]
            state[start] = 1
            while stack:
                node, children = stack[-1]
                child = next((c for c in children if c in edges and state.get(c) != 2), None)
                if child is None:
                    state[node] = 2
                    stack.pop()
                elif state.get(child) == 1:
                    raise invalid(self._loc_of(child), 'contains itself through its sub-recipes or variants')
                else:
                    state[child] = 1
                    stack.append((child, iter(edges[child])))

    def _loc_of(self, node: str) -> Loc:
        if node in self.recipes:
            return ('recipes', list(self.recipes).index(node))
        return ('variants', list(self.variants).index(node))

    def _names(self, names: Iterable[tuple[Loc, str]], what: str) -> None:
        """Refuse two names with one name key, as the database's UNIQUE name keys would."""
        seen: dict[str, Loc] = {}
        for loc, name in names:
            key = name_key(name)
            if key in seen:
                other = '.'.join(map(str, seen[key]))
                raise invalid(loc, f'{what} {name!r} has the same name key as the one at {other}')
            seen[key] = loc


def _in_order(items: list[LineDoc] | list[StepDoc] | list[StepPhotoDoc], loc: Loc) -> None:
    """Lines, steps and step photos are listed in their order: positions 0, 1, 2, …"""
    for index, item in enumerate(items):
        if item.position != index:
            raise invalid((*loc, index, 'position'), f'is {item.position}; items are listed in order, from 0')
