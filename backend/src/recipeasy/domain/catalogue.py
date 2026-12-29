"""The shared catalogue (ingredients and their categories) and manual tags, as domain values."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import Literal, TypeIs, cast, get_args

from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.names import name_key


class ItemSize(StrEnum):
    """Size of a counted item; `EACH` is for unsized items such as a garlic clove."""

    EACH = 'each'
    S = 's'
    M = 'm'
    L = 'l'
    XL = 'xl'


# Where a recipe's text comes from ('us', 'eu'), which says what its sizes mean: a US large egg is
# 50 g, an EU large one 60 g. None is unknown for a recipe, and "the same everywhere" for a weight.
# The known regions are the rows of the `region` table (migration 0013), which tests/test_region_schema.py
# checks this against. Adding a region is a migration inserting its row, plus a key here. The API's
# fields use this type too, so a request or response can only carry a known region.
Region = Literal['us', 'eu']
FlagValue = Literal['yes', 'no', 'depends']
"""A flag as recorded: depends is no with a suitable product only (#234). Unknown has no value."""
REGIONS: frozenset[Region] = frozenset(get_args(Region))


def is_region(value: object) -> TypeIs[Region]:
    """Whether `value` is a known region key: the check a region read from storage passes before it is a `Region`."""
    return isinstance(value, str) and value in REGIONS


class UnknownWeight(StrEnum):
    """Why a weight per item is unknown."""

    # The recipe has no region and the size has only regional weights: which egg is meant is unknown.
    REGION_UNKNOWN = 'region_unknown'
    # No weight is recorded for the size, in the recipe's region or for every region.
    MISSING_WEIGHT_PER_ITEM = 'missing_weight_per_item'


class MeasuredAs(StrEnum):
    """How a baker with a scale and a marked jug measures an ingredient: what the default display shows it in (#169)."""

    WEIGH = 'weigh'  # on the scale, in grams: flour, butter, honey and other sticky liquids
    POUR = 'pour'  # in a jug, in millilitres: water, milk, oil and other pourable liquids
    COUNT = 'count'  # by the piece, count first with its grams: eggs


@dataclass(frozen=True)
class ItemWeight:
    """The weight of one item of a given size, and where that figure came from."""

    weight_g: float
    source: str | None = None

    def __post_init__(self) -> None:
        if not self.weight_g > 0:
            raise ValueError(f'weight per item must be positive, got {self.weight_g}')


@dataclass(frozen=True)
class IngredientCategory:
    """A node in the small ingredient-category hierarchy (nuts > walnut)."""

    id: str
    name: str
    parent_id: str | None = None

    @property
    def name_key(self) -> str:
        """The key this category's name is looked up and de-duplicated by."""
        return name_key(self.name)


def top_category(category_id: str | None, categories: Mapping[str, IngredientCategory]) -> IngredientCategory | None:
    """The top-level category `category_id` sits under (itself at the top); None for no category or an unknown one.

    Saving refuses a cycle, but a damaged table must not hang a read: the walk stops at the last category it reached
    before a missing parent or one it has already passed.
    """
    node = categories.get(category_id) if category_id is not None else None
    seen: set[str] = set()
    while node is not None and node.parent_id is not None and node.id not in seen:
        seen.add(node.id)
        parent = categories.get(node.parent_id)
        if parent is None or parent.id in seen:
            break
        node = parent
    return node


@dataclass(frozen=True)
class Ingredient:
    """A shared catalogue entry, the basis for unit conversion and derived diet/allergen tags."""

    id: str
    name: str
    category_id: str | None = None
    density_g_per_ml: float | None = None
    density_source: str | None = None
    # Used when a line names no item size; with no default either, a line means `EACH`.
    default_item_size: ItemSize | None = None
    # Keyed by (size, region); a None region is a weight that holds everywhere (a garlic clove). A bare
    # size key means (size, None). A size with no entry has an unknown weight: conversion must say so.
    item_weights: Mapping[tuple[ItemSize, Region | None], ItemWeight] = field(
        default_factory=dict[tuple[ItemSize, Region | None], ItemWeight]
    )
    aliases: tuple[str, ...] = ()
    # Flag key -> True ('yes') / False ('no'). A flag with no entry is unknown.
    flags: Mapping[str, bool] = field(default_factory=dict[str, bool])
    # Baking soda, baking powder, ...: scaling flags these because they don't scale linearly.
    # A plain boolean, unlike flags, because "not a leavening" is a safe default.
    leavening: bool = False
    # How a baker measures it, which the default display (metric weight) follows: grams, millilitres, or for an
    # ingredient bought by the piece (eggs) a line entered as a count shown count first, "3 large eggs (150 g)".
    # Small amounts of any of them show a spoon beside their grams. Display only: grams, scaling and totals do not
    # change.
    measured_as: MeasuredAs = MeasuredAs.WEIGH
    # The plural a counted line shows ("loaves of bread"), as stored; None reads it by rule (domain.inflection).
    plural_name: str | None = None
    # Flags recorded no only with a suitable product (#234, "Depends"): milk in dark chocolate. Each also reads no
    # (False) in `flags`, so every tag counts it as no; a recipe's yes tags name the ingredient for the cook to check.
    depends: frozenset[str] = frozenset()

    # Equal by value, but deliberately unhashable: the read-only mappings below are not hashable,
    # and an ingredient is identified by `id` wherever a key is needed.
    __hash__ = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.density_g_per_ml is not None and not self.density_g_per_ml > 0:
            raise ValueError(f'density must be positive, got {self.density_g_per_ml}')
        # ItemSize(...) raises ValueError on an unknown size, so 'medium' cannot slip through.
        if self.default_item_size is not None:
            object.__setattr__(self, 'default_item_size', ItemSize(self.default_item_size))
        object.__setattr__(self, 'measured_as', MeasuredAs(self.measured_as))
        # Read-only copies: the caller's dicts can change later without changing this frozen value.
        weights: dict[tuple[ItemSize, Region | None], ItemWeight] = {}
        for key, weight in self.item_weights.items():
            normalised = _weight_key(key)
            # L and (L, None) are one row: which weight held would be up to the dict's order.
            if normalised in weights:
                raise ValueError(f'item weight {normalised[0].value!r} for region {normalised[1]!r} is given twice')
            weights[normalised] = weight
        object.__setattr__(self, 'item_weights', MappingProxyType(weights))
        object.__setattr__(self, 'flags', MappingProxyType(dict(self.flags)))
        object.__setattr__(self, 'depends', frozenset(self.depends))
        for key in sorted(self.depends):
            if self.flags.get(key) is not False:
                raise InvalidFieldError(('depends', key), f'{key} must be recorded no to depend on the product')

    @property
    def name_key(self) -> str:
        """The key this ingredient's name is looked up and de-duplicated by."""
        return name_key(self.name)

    @property
    def display_as_count(self) -> bool:
        """Whether a line entered as a count is shown count first: measured by the piece (the flag before #169)."""
        return self.measured_as is MeasuredAs.COUNT

    def weight_per_item(self, size: ItemSize | str | None, region: Region | None = None) -> float | None:
        """Grams per item for a line's size in its recipe's `region`; None when unknown (see `unknown_weight_reason`).

        The size is the line's, else the default size, else EACH. The weight is the region's row, else the
        region-free row. Never another size's or another region's: a missing weight is reported, never
        guessed (rule 7).
        """
        chosen = self.size_of(size)
        weight = self.item_weights.get((chosen, region)) if region is not None else None
        weight = weight or self.item_weights.get((chosen, None))
        return weight.weight_g if weight is not None else None

    def unknown_weight_reason(self, size: ItemSize | str | None, region: Region | None = None) -> UnknownWeight | None:
        """Why `weight_per_item(size, region)` is unknown; None when it is known."""
        if self.weight_per_item(size, region) is not None:
            return None
        chosen = self.size_of(size)
        if region is None and any(key_size is chosen for key_size, _ in self.item_weights):
            return UnknownWeight.REGION_UNKNOWN
        return UnknownWeight.MISSING_WEIGHT_PER_ITEM

    def size_of(self, size: ItemSize | str | None) -> ItemSize:
        """The size a line of this ingredient means: its own, else the default size, else EACH."""
        return ItemSize(size) if size is not None else (self.default_item_size or ItemSize.EACH)

    def regional_weight(self, size: ItemSize | str | None, region: Region | None) -> float | None:
        """Grams per item from the row for `region` only, never the region-free row; None if there is none."""
        if region is None:
            return None
        weight = self.item_weights.get((self.size_of(size), region))
        return weight.weight_g if weight is not None else None

    def flag(self, key: str) -> bool | None:
        """Whether the ingredient has the flagged property: True, False, or None when unknown."""
        return self.flags.get(key)

    def flag_value(self, key: str) -> FlagValue | None:
        """The flag as recorded: 'yes', 'no', 'depends' (no with a suitable product, #234), or None when unknown."""
        value = self.flags.get(key)
        if value is None:
            return None
        return 'yes' if value else 'depends' if key in self.depends else 'no'


def _weight_key(key: object) -> tuple[ItemSize, Region | None]:
    """An item-weight key as (size, region): a bare size is region-free; ValueError for a bad size or region."""
    size, region = cast(tuple[object, object], key) if isinstance(key, tuple) else (key, None)
    if region is not None and not is_region(region):
        raise ValueError(f'unknown region {region!r} for an item weight: use one of {sorted(REGIONS)}, or None for all')
    # ItemSize(...) raises ValueError on an unknown size, so 'medium' cannot slip through.
    return ItemSize(size), region


@dataclass(frozen=True)
class Tag:
    """A manual tag of a kind such as type, cuisine or occasion. Diet tags are derived, never stored."""

    id: str
    name: str
    kind: str

    @property
    def name_key(self) -> str:
        """The key this tag's name is looked up and de-duplicated by."""
        return name_key(self.name)


# Flags that each make an ingredient animal-derived (design doc, "Derived tags"). Honey is animal-derived
# with none of them, so the rule only runs one way.
_IMPLY_ANIMAL_DERIVED = ('meat', 'fish', 'shellfish', 'slaughter_byproduct', 'dairy', 'egg')


def with_animal_derived(flags: Mapping[str, bool]) -> dict[str, bool]:
    """The flags as saved: `animal_derived` filled in as yes when an animal flag is yes and it is unknown.

    A recorded `animal_derived` = no beside an animal flag recorded yes contradicts it, so it is
    refused (InvalidFieldError on `flags.animal_derived`) rather than silently overwritten.
    """
    implying = [flag for flag in _IMPLY_ANIMAL_DERIVED if flags.get(flag) is True]
    if not implying:
        return dict(flags)
    if flags.get('animal_derived') is False:
        raise InvalidFieldError(
            ('flags', 'animal_derived'),
            f'animal_derived cannot be no while {", ".join(implying)} is yes',
        )
    return {**flags, 'animal_derived': True}
