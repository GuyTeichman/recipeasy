"""REST endpoints for the ingredient catalogue: ingredients and ingredient categories."""

import uuid
from dataclasses import replace
from typing import Annotated

from fastapi import APIRouter, Query, Response
from fastapi.exceptions import RequestValidationError
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from recipeasy.api.auth import Owner, Reader
from recipeasy.api.deps import Connection
from recipeasy.api.errors import CONFLICT, NOT_FOUND
from recipeasy.curated_catalogue import implied_flags
from recipeasy.domain.catalogue import (
    Ingredient,
    IngredientCategory,
    ItemSize,
    ItemWeight,
    MeasuredAs,
    Region,
)
from recipeasy.domain.derived_tags import FLAG_KEYS
from recipeasy.domain.errors import InvalidFieldError, NotFoundError
from recipeasy.domain.limits import MAX_PLURAL
from recipeasy.domain.names import name_key
from recipeasy.repositories import catalogue as repo

router = APIRouter(prefix='/api')


def _not_blank(value: str) -> str:
    # The name key drops all Unicode whitespace and invisible characters, so this also refuses
    # names made only of tabs, no-break spaces or zero-width spaces.
    if not name_key(value):
        raise ValueError('must not be blank')
    return value


Name = Annotated[str, AfterValidator(_not_blank)]
Id = Annotated[str, Field(description='A lowercase uuid')]


ITEM_WEIGHTS = 'Grams per item by size, the same in every region; a size missing here and below has an unknown weight'
REGIONAL_ITEM_WEIGHTS = (
    "Grams per item by region ('us', 'eu'), then size: a US large egg is 50 g, an EU one 60 g. A recipe's counted "
    "items take its region's weight, else the one in `item_weights`; never another region's"
)

MEASURED_AS = (
    "How a baker measures it, which the default display (metric weight) follows: 'weigh' in grams (flour, honey), "
    "'pour' in millilitres (milk, oil), or 'count' (eggs: a line entered as a count shown count first, with its "
    "grams after the name, '3 large eggs (150 g)'). Under 1 tbsp, any of them shows the nearest spoon with its "
    "grams ('¾ tsp (3 g)') when its density is known"
)
DISPLAY_AS_COUNT = "Deprecated: measured_as 'count'. Refused when it disagrees with `measured_as`"

DEPENDS = (
    "Flags recorded no only with a suitable product (shown as 'Depends'): milk in dark chocolate. Each must also be "
    "in `flags` as false, which every tag reads it as; a recipe's yes tags name the ingredient for the cook to check "
    'the brand. Left out, they are plain no'
)

PLURAL_NAME = (
    "The plural a counted line shows ('loaves of bread'), exactly as stored; null reads it by the English rules "
    "('3 eggs', '2 bay leaves'). It must not be another ingredient's name or alias"
)


class ItemWeightModel(BaseModel):
    """The weight of one item of a size, and where the figure came from."""

    model_config = ConfigDict(extra='forbid')

    weight_g: float = Field(gt=0, allow_inf_nan=False)
    source: str | None = None


class IngredientIn(BaseModel):
    """An ingredient as written by a client. Anything left out is unknown, never assumed."""

    model_config = ConfigDict(extra='forbid')

    name: Name
    aliases: list[Name] = Field(default_factory=list, description='Other names; looked up like the name')
    category_id: Id | None = None
    density_g_per_ml: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    density_source: str | None = None
    default_item_size: ItemSize | None = Field(default=None, description='Size a line with no size means')
    item_weights: dict[ItemSize, ItemWeightModel] = Field(
        default_factory=dict[ItemSize, ItemWeightModel], description=ITEM_WEIGHTS
    )
    regional_item_weights: dict[Region, dict[ItemSize, ItemWeightModel]] = Field(
        default_factory=dict[Region, dict[ItemSize, ItemWeightModel]], description=REGIONAL_ITEM_WEIGHTS
    )
    flags: dict[str, bool] = Field(
        default_factory=dict, description='Diet/allergen flags recorded as yes (true) or no (false); absent = unknown'
    )
    depends: list[str] = Field(default_factory=list, description=DEPENDS)
    leavening: bool = False
    measured_as: MeasuredAs | None = Field(
        default=None, description=f"{MEASURED_AS}. Left out: 'count' if `display_as_count` is true, else 'weigh'"
    )
    # Kept so a client from before #169 still saves what it means; never both, disagreeing.
    display_as_count: bool | None = Field(
        default=None, description=DISPLAY_AS_COUNT, json_schema_extra={'deprecated': True}
    )
    plural_name: str | None = Field(default=None, max_length=MAX_PLURAL, description=PLURAL_NAME)

    @model_validator(mode='after')
    def _measured_as_agrees(self) -> 'IngredientIn':
        if self.display_as_count is not None and self.measured_as is not None:
            if self.display_as_count != (self.measured_as is MeasuredAs.COUNT):
                raise ValueError('display_as_count disagrees with measured_as; send measured_as alone')
        return self

    def measured(self) -> MeasuredAs:
        """How it is measured: `measured_as`, else what `display_as_count` says, else weighed."""
        if self.measured_as is not None:
            return self.measured_as
        return MeasuredAs.COUNT if self.display_as_count else MeasuredAs.WEIGH

    def to_domain(self, ingredient_id: str) -> Ingredient:
        """Build the domain ingredient this body describes."""
        # Typed, so the two kinds of key (no region, and a region) read as one: by size, and region or None.
        weights: dict[tuple[ItemSize, Region | None], ItemWeight] = {
            (size, None): ItemWeight(w.weight_g, w.source) for size, w in self.item_weights.items()
        }
        weights |= {
            (size, region): ItemWeight(w.weight_g, w.source)
            for region, sizes in self.regional_item_weights.items()
            for size, w in sizes.items()
        }
        self._check_depends()
        return Ingredient(
            id=ingredient_id,
            name=self.name,
            aliases=tuple(self.aliases),
            category_id=self.category_id,
            density_g_per_ml=self.density_g_per_ml,
            density_source=self.density_source,
            default_item_size=self.default_item_size,
            item_weights=weights,
            flags=self.flags,
            leavening=self.leavening,
            measured_as=self.measured(),
            plural_name=self.plural_name,
            depends=frozenset(self.depends),
        )

    def _check_depends(self) -> None:
        """Refuse a depends flag listed twice or not recorded no in `flags`, pointing at its place in the list."""
        for index, key in enumerate(self.depends):
            if key in self.depends[:index]:
                raise InvalidFieldError(('depends', index), f'{key} is listed twice')
            if self.flags.get(key) is not False:
                raise InvalidFieldError(('depends', index), f'{key} must be recorded no (false) in flags')


class IngredientReplace(IngredientIn):
    """The full replacement for a stored ingredient (PUT): every field is required.

    PUT replaces the whole ingredient, so a field left out would silently erase what is stored
    (its density, aliases, weights...). Requiring each field makes clearing one explicit: [], {} or null.
    """

    # A field that drops its parent's default is required here. Pydantic's fields are keyword-only, so that is sound;
    # pyright applies the dataclass rule for positional fields to it (reportGeneralTypeIssues), hence the ignores.
    aliases: list[Name]  # pyright: ignore[reportGeneralTypeIssues]
    category_id: Id | None  # pyright: ignore[reportGeneralTypeIssues]
    density_g_per_ml: float | None = Field(gt=0, allow_inf_nan=False)
    density_source: str | None  # pyright: ignore[reportGeneralTypeIssues]
    default_item_size: ItemSize | None  # pyright: ignore[reportGeneralTypeIssues]
    item_weights: dict[ItemSize, ItemWeightModel] = Field(description=ITEM_WEIGHTS)
    regional_item_weights: dict[Region, dict[ItemSize, ItemWeightModel]] = Field(description=REGIONAL_ITEM_WEIGHTS)
    flags: dict[str, bool]  # pyright: ignore[reportGeneralTypeIssues]
    leavening: bool  # pyright: ignore[reportGeneralTypeIssues]
    plural_name: str | None = Field(max_length=MAX_PLURAL, description=PLURAL_NAME)

    @model_validator(mode='after')
    def _measured_as_given(self) -> 'IngredientReplace':
        # measured_as, or an old client's display_as_count: left out, a PUT would silently reset it.
        if self.measured_as is None and self.display_as_count is None:
            raise ValueError('measured_as is required')
        return self


class IngredientOut(IngredientReplace):
    """A stored ingredient."""

    id: Id
    # Pydantic validates each model class on its own, so a subclass may narrow a field it inherits; pyright reads the
    # mutable field as invariant (reportIncompatibleVariableOverride), hence the ignore.
    measured_as: MeasuredAs = Field(description=MEASURED_AS)  # pyright: ignore[reportIncompatibleVariableOverride]
    display_as_count: bool = Field(  # pyright: ignore[reportIncompatibleVariableOverride]
        description=DISPLAY_AS_COUNT, json_schema_extra={'deprecated': True}
    )

    @classmethod
    def from_domain(cls, ingredient: Ingredient) -> 'IngredientOut':
        """Describe a domain ingredient."""
        return cls(
            id=ingredient.id,
            name=ingredient.name,
            aliases=list(ingredient.aliases),
            category_id=ingredient.category_id,
            density_g_per_ml=ingredient.density_g_per_ml,
            density_source=ingredient.density_source,
            default_item_size=ingredient.default_item_size,
            item_weights=_weights_of(ingredient, None),
            regional_item_weights={
                region: weights
                for region in sorted(_regions_of(ingredient))
                if (weights := _weights_of(ingredient, region))
            },
            flags=dict(ingredient.flags),
            depends=sorted(ingredient.depends, key=_flag_order),
            leavening=ingredient.leavening,
            measured_as=ingredient.measured_as,
            display_as_count=ingredient.display_as_count,
            plural_name=ingredient.plural_name,
        )


def _flag_order(key: str) -> tuple[int, str]:
    """The design doc's order of flags, then any other (a test's own) by key."""
    return (FLAG_KEYS.index(key), '') if key in FLAG_KEYS else (len(FLAG_KEYS), key)


def _regions_of(ingredient: Ingredient) -> set[Region]:
    """The regions the ingredient has a weight for; typed, so a set comprehension does not widen them to text."""
    return {region for _, region in ingredient.item_weights if region is not None}


def _weights_of(ingredient: Ingredient, region: Region | None) -> dict[ItemSize, ItemWeightModel]:
    """The ingredient's weights recorded for `region` (None: for every region), by size."""
    return {
        size: ItemWeightModel(weight_g=w.weight_g, source=w.source)
        for (size, weight_region), w in ingredient.item_weights.items()
        if weight_region == region
    }


class CategoryIn(BaseModel):
    """An ingredient category as written by a client."""

    model_config = ConfigDict(extra='forbid')

    name: Name
    parent_id: Id | None = None

    def to_domain(self, category_id: str) -> IngredientCategory:
        """Build the domain category this body describes."""
        return IngredientCategory(id=category_id, name=self.name, parent_id=self.parent_id)


class CategoryReplace(CategoryIn):
    """The full replacement for a stored category (PUT): `parent_id` is required, null for a top-level category."""

    # A field that drops its parent's default is required here. Pydantic's fields are keyword-only, so that is sound;
    # pyright applies the dataclass rule for positional fields to it (reportGeneralTypeIssues), hence the ignores.
    parent_id: Id | None  # pyright: ignore[reportGeneralTypeIssues]


class CategoryOut(CategoryReplace):
    """A stored ingredient category."""

    id: Id
    implied_flags: dict[str, bool] = Field(
        description='The flags the curated catalogue says every ingredient in this category has (best case), which '
        'the ingredient form fills in where still unknown, for the cook to check. Empty for a category it does not '
        'know. Never applied on save.'
    )

    @classmethod
    def from_domain(cls, category: IngredientCategory) -> 'CategoryOut':
        """Describe a domain category."""
        return cls(
            id=category.id,
            name=category.name,
            parent_id=category.parent_id,
            implied_flags=dict(implied_flags(category.id, category.name)),
        )


def _new_id() -> str:
    return str(uuid.uuid4())


# ---- ingredients ----


@router.get('/ingredients', dependencies=[Reader], tags=['ingredients'])
def list_ingredients(conn: Connection) -> list[IngredientOut]:
    """List every ingredient in the catalogue, ordered by name."""
    return [IngredientOut.from_domain(i) for i in repo.list_ingredients(conn)]


@router.get('/ingredients/lookup', dependencies=[Reader], tags=['ingredients'], responses=NOT_FOUND)
def lookup_ingredient(conn: Connection, name: Annotated[str, Query(description='A name or alias')]) -> IngredientOut:
    """Find the ingredient with this name or alias, compared by name key (case, accents, spacing)."""
    found = repo.find_ingredient(conn, name)
    if found is None:
        raise NotFoundError(f'no ingredient named {name!r}')
    return IngredientOut.from_domain(found)


@router.get(
    '/recipes/{recipe_id}/ingredients-needing-details', dependencies=[Reader], tags=['ingredients'], responses=NOT_FOUND
)
def list_ingredients_needing_details(conn: Connection, recipe_id: str) -> list[IngredientOut]:
    """The recipe's ingredients, its variants' included, with no category and no recorded flag, in order of use."""
    return [IngredientOut.from_domain(i) for i in repo.ingredients_needing_details(conn, recipe_id)]


@router.post('/ingredients', dependencies=[Owner], status_code=201, tags=['ingredients'], responses=CONFLICT)
def create_ingredient(conn: Connection, body: IngredientIn) -> IngredientOut:
    """Add an ingredient; 409 if its name or an alias is already taken."""
    return IngredientOut.from_domain(repo.create_ingredient(conn, body.to_domain(_new_id())))


@router.get('/ingredients/{ingredient_id}', dependencies=[Reader], tags=['ingredients'], responses=NOT_FOUND)
def get_ingredient(conn: Connection, ingredient_id: str) -> IngredientOut:
    """Read one ingredient."""
    return IngredientOut.from_domain(repo.get_ingredient(conn, ingredient_id))


@router.put('/ingredients/{ingredient_id}', dependencies=[Owner], tags=['ingredients'], responses=NOT_FOUND | CONFLICT)
def update_ingredient(conn: Connection, ingredient_id: str, body: IngredientReplace) -> IngredientOut:
    """Replace an ingredient with the full body; every field is required, and an omitted flag key is unknown."""
    ingredient = body.to_domain(ingredient_id)
    if body.measured_as is None and body.display_as_count is False:
        # A client from before #169 says only "not counted": a poured ingredient it saves stays poured.
        if repo.get_ingredient(conn, ingredient_id).measured_as is MeasuredAs.POUR:
            ingredient = replace(ingredient, measured_as=MeasuredAs.POUR)
    return IngredientOut.from_domain(repo.update_ingredient(conn, ingredient))


@router.delete(
    '/ingredients/{ingredient_id}',
    dependencies=[Owner],
    status_code=204,
    tags=['ingredients'],
    responses=NOT_FOUND | CONFLICT,
)
def delete_ingredient(conn: Connection, ingredient_id: str) -> Response:
    """Delete an ingredient; 409 while a recipe uses it."""
    repo.delete_ingredient(conn, ingredient_id)
    return Response(status_code=204)


# ---- categories ----


@router.get('/ingredient-categories', dependencies=[Reader], tags=['ingredient categories'])
def list_categories(conn: Connection) -> list[CategoryOut]:
    """List every ingredient category, ordered by name."""
    return [CategoryOut.from_domain(c) for c in repo.list_categories(conn)]


@router.post(
    '/ingredient-categories', dependencies=[Owner], status_code=201, tags=['ingredient categories'], responses=CONFLICT
)
def create_category(conn: Connection, body: CategoryIn) -> CategoryOut:
    """Add a category, optionally under a parent; 409 if the name is taken."""
    return CategoryOut.from_domain(repo.create_category(conn, body.to_domain(_new_id())))


@router.get(
    '/ingredient-categories/{category_id}', dependencies=[Reader], tags=['ingredient categories'], responses=NOT_FOUND
)
def get_category(conn: Connection, category_id: str) -> CategoryOut:
    """Read one category."""
    return CategoryOut.from_domain(repo.get_category(conn, category_id))


@router.put(
    '/ingredient-categories/{category_id}',
    dependencies=[Owner],
    tags=['ingredient categories'],
    responses=NOT_FOUND | CONFLICT,
)
def update_category(conn: Connection, category_id: str, body: CategoryReplace) -> CategoryOut:
    """Rename or move a category; 409 if the name is taken or the new parent is inside it."""
    return CategoryOut.from_domain(repo.update_category(conn, body.to_domain(category_id)))


@router.delete(
    '/ingredient-categories/{category_id}',
    dependencies=[Owner],
    status_code=204,
    tags=['ingredient categories'],
    responses=NOT_FOUND | CONFLICT,
)
def delete_category(
    conn: Connection,
    category_id: str,
    move_contents: Annotated[
        bool,
        Query(
            description='Move its ingredients and subcategories to `move_to` first, in the same transaction, '
            'instead of refusing while it has any'
        ),
    ] = False,
    move_to: Annotated[
        Id | None,
        Query(
            description='With `move_contents`: the category they move to; leave it out to leave the ingredients '
            'uncategorised and make the subcategories top level. Not this category, nor one inside it (409)'
        ),
    ] = None,
) -> Response:
    """Delete a category; 409 while ingredients or subcategories are in it, unless `move_contents` moves them."""
    if move_to is not None and not move_contents:
        raise _query_error('move_to', 'move_to needs move_contents')
    try:
        repo.delete_category(conn, category_id, move_contents=move_contents, move_to=move_to)
    except InvalidFieldError as error:
        raise _query_error('move_to', error.message) from None
    return Response(status_code=204)


def _query_error(name: str, message: str) -> RequestValidationError:
    """A 422 at a query parameter, shaped like FastAPI's own."""
    return RequestValidationError([{'type': 'value_error', 'loc': ('query', name), 'msg': message}])
