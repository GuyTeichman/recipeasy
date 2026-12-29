"""Derived diet and allergen tags (#35): computed from the flags of a resolved recipe's ingredients.

The rules are the design doc's ("Derived tags"). Each tag reads some flags and has a fail rule over the
flags recorded *yes* anywhere in the recipe. Its value is:

- **no** when a recorded *yes* triggers the fail rule. It rests on recorded facts only, so it may
  show even beside unclassified ingredients. When the rule triggers only because of optional
  ingredients, it is *no* with ``optional_only`` ("contains optional tree nuts").
- **yes** only when every ingredient records every flag the tag reads, nothing fails, and the
  recipe's contents are fully known (``complete``: a sub-recipe with no lines has unknown contents).
- **unknown** otherwise, including a recipe with no ingredients. Never a guess (AGENTS.md rule 7).

A flag recorded *depends* (#234) is *no* with a suitable product only: it counts as *no* for every tag and the kosher
label, and a tag that reads *yes* lists, as its ``check``, each ingredient whose suitable product it rests on: one
whose *depends* flags it reads would fail it if they were *yes*. A *no* or *unknown* tag lists none.

Pure: no database, no web framework. The caller flattens the resolved tree into ingredients
(``domain.resolved``) and passes the kitniyot setting.
"""

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Literal

__all__ = [
    'FLAG_KEYS',
    'IMPLIES',
    'TAG_KEYS',
    'CheckedIngredient',
    'DerivedTags',
    'FlaggedIngredient',
    'KosherLabel',
    'TagDefinition',
    'TagValue',
    'Value',
    'derive',
    'tag_definitions',
]

FLAG_KEYS = (
    'meat',
    'fish',
    'shellfish',
    'slaughter_byproduct',
    'animal_derived',
    'dairy',
    'egg',
    'gluten',
    'peanut',
    'tree_nut',
    'soy',
    'sesame',
    'alcohol',
    'not_kosher',
    'not_halal',
    'chametz',
    'kitniyot',
)
"""Every diet/allergen flag an ingredient can record, in the design doc's order (seeded by migration 0011)."""

IMPLIES: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        'vegan': ('vegetarian', 'dairy_free', 'egg_free'),
        'vegetarian': ('pescatarian', 'fish_free', 'shellfish_free'),
        'kosher_for_passover': ('kosher',),
    }
)
"""The weaker tags each tag implies by definition (#409): it reads every flag they read and fails whenever they do, so
when it reads yes they do too, and a list of a recipe's tags need not say both. What a weaker one implies is implied
too, so a tag comes before those it implies.

Others would hold too (halal: alcohol free; kosher: shellfish free), but are left out on purpose: those stay listed.
"""

Value = Literal['yes', 'no', 'unknown']
KosherLabel = Literal['meat', 'dairy', 'parve', 'meat_and_dairy', 'unknown']

# The flags a vegan recipe must have recorded no: animal_derived and the six that imply it. Read
# together, so a stale animal_derived = no beside dairy = yes still fails.
_ANIMAL = ('meat', 'fish', 'shellfish', 'slaughter_byproduct', 'animal_derived', 'dairy', 'egg')
_KOSHER = ('meat', 'fish', 'shellfish', 'dairy', 'not_kosher')


@dataclass(frozen=True)
class FlaggedIngredient:
    """One ingredient of a resolved recipe: its recorded flags (a missing key is unknown), and whether optional.

    `depends` are the flags recorded no only with a suitable product (#234); each also reads False in `flags`.
    """

    flags: Mapping[str, bool]
    optional: bool = False
    ingredient_id: str = ''
    name: str = ''
    depends: frozenset[str] = frozenset()


@dataclass(frozen=True)
class CheckedIngredient:
    """An ingredient a yes tag (or the kosher label) holds only with a suitable product of, and the flags to check."""

    ingredient_id: str
    name: str
    flags: tuple[str, ...]  # its depends flags the tag reads, in ``FLAG_KEYS`` order
    optional: bool = False


@dataclass(frozen=True)
class TagValue:
    """A derived tag's value; ``optional_only`` when it is no only because of optional ingredients.

    ``check``: for a yes, the ingredients it holds for only with a suitable product, in order of first use (#234).
    """

    value: Value
    optional_only: bool = False
    check: tuple[CheckedIngredient, ...] = ()


@dataclass(frozen=True)
class DerivedTags:
    """Every derived tag of one resolved recipe, in ``TAG_KEYS`` order, and its meat/dairy/parve label.

    ``kosher_label_check``: the ingredients the label holds for only with a suitable product (#234).
    """

    tags: Mapping[str, TagValue]
    kosher_label: KosherLabel
    kosher_label_check: tuple[CheckedIngredient, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, 'tags', MappingProxyType(dict(self.tags)))

    @property
    def implied(self) -> frozenset[str]:
        """The tags a list of these leaves out: a tag that implies them reads yes (unknown or no: nothing)."""
        implied: set[str] = set()
        for stricter, weaker in IMPLIES.items():
            if stricter in implied or (stricter in self.tags and self.tags[stricter].value == 'yes'):
                implied.update(weaker)
        return frozenset(implied & self.tags.keys())


@dataclass(frozen=True)
class TagDefinition:
    """A derived tag: its key and label, the flags it reads, and whether it assumes suitably sourced ingredients."""

    key: str
    label: str
    reads: tuple[str, ...]
    assumes_sourcing: bool = False


@dataclass(frozen=True)
class _Rule:
    definition: TagDefinition
    # Whether the tag fails, given every flag recorded yes somewhere among the ingredients considered.
    fails: Callable[[Collection[str]], bool] = field(repr=False)


def _any_of(*flags: str) -> Callable[[Collection[str]], bool]:
    return lambda yes: any(flag in yes for flag in flags)


def _kosher_fails(yes: Collection[str]) -> bool:
    return (
        'not_kosher' in yes
        or 'shellfish' in yes
        or ('meat' in yes and 'dairy' in yes)
        or ('meat' in yes and 'fish' in yes)
    )


def _free(key: str, label: str, flag: str) -> _Rule:
    return _Rule(TagDefinition(key, label, (flag,)), _any_of(flag))


def _rules(kitniyot: bool) -> tuple[_Rule, ...]:
    passover_reads = (*_KOSHER, 'chametz', *(('kitniyot',) if kitniyot else ()))
    return (
        _Rule(
            TagDefinition('vegetarian', 'Vegetarian', ('meat', 'fish', 'shellfish', 'slaughter_byproduct')),
            _any_of('meat', 'fish', 'shellfish', 'slaughter_byproduct'),
        ),
        _Rule(
            TagDefinition('pescatarian', 'Pescatarian', ('meat', 'slaughter_byproduct')),
            _any_of('meat', 'slaughter_byproduct'),
        ),
        _Rule(TagDefinition('vegan', 'Vegan', _ANIMAL), _any_of(*_ANIMAL)),
        _free('gluten_free', 'Gluten free', 'gluten'),
        _free('dairy_free', 'Dairy free', 'dairy'),
        _free('egg_free', 'Egg free', 'egg'),
        _free('peanut_free', 'Peanut free', 'peanut'),
        _free('tree_nut_free', 'Tree-nut free', 'tree_nut'),
        _free('soy_free', 'Soy free', 'soy'),
        _free('sesame_free', 'Sesame free', 'sesame'),
        _free('fish_free', 'Fish free', 'fish'),
        _free('shellfish_free', 'Shellfish free', 'shellfish'),
        _free('alcohol_free', 'Alcohol free', 'alcohol'),
        _Rule(TagDefinition('kosher', 'Kosher', _KOSHER, assumes_sourcing=True), _kosher_fails),
        _Rule(
            TagDefinition('kosher_for_passover', 'Kosher for Passover', passover_reads, assumes_sourcing=True),
            lambda yes: _kosher_fails(yes) or 'chametz' in yes or (kitniyot and 'kitniyot' in yes),
        ),
        _Rule(
            TagDefinition('halal', 'Halal', ('alcohol', 'not_halal'), assumes_sourcing=True),
            _any_of('alcohol', 'not_halal'),
        ),
    )


TAG_KEYS = tuple(rule.definition.key for rule in _rules(kitniyot=True))
"""Every derived tag, in the design doc's order."""


def tag_definitions(*, kitniyot: bool) -> tuple[TagDefinition, ...]:
    """Every derived tag's definition; Kosher for Passover reads `kitniyot` only while the setting is on."""
    return tuple(rule.definition for rule in _rules(kitniyot))


def derive(ingredients: Sequence[FlaggedIngredient], *, kitniyot: bool, complete: bool = True) -> DerivedTags:
    """Every derived tag of a recipe with these (flattened) ingredients, and its kosher label.

    `complete` is False when part of the recipe's contents is unknown (a sub-recipe with no lines):
    no tag can then read yes, though a recorded fail still reads no.
    """
    yes_anywhere = _recorded_yes(ingredients)
    yes_required = _recorded_yes([found for found in ingredients if not found.optional])
    known = complete and bool(ingredients)
    tags: dict[str, TagValue] = {}
    for rule in _rules(kitniyot):
        if rule.fails(yes_anywhere):
            tags[rule.definition.key] = TagValue('no', optional_only=not rule.fails(yes_required))
        elif known and all(flag in found.flags for found in ingredients for flag in rule.definition.reads):
            tags[rule.definition.key] = TagValue('yes', check=_check(ingredients, rule, yes_anywhere))
        else:
            tags[rule.definition.key] = TagValue('unknown')
    label = _kosher_label(ingredients, yes_anywhere, known)
    return DerivedTags(tags, label, _checked(ingredients, _LABEL_READS[label]))


# The flags each kosher label needs recorded no everywhere, so a depends one would change it (#234).
_LABEL_READS: Mapping[KosherLabel, tuple[str, ...]] = MappingProxyType(
    {'parve': ('meat', 'dairy'), 'meat': ('dairy',), 'dairy': ('meat',), 'meat_and_dairy': (), 'unknown': ()}
)


def _check(
    ingredients: Sequence[FlaggedIngredient], rule: _Rule, yes: Collection[str]
) -> tuple[CheckedIngredient, ...]:
    """The ingredients whose depends flags would fail the rule, were they yes, with those flags: what a yes rests on.

    A flag is named when it fails the rule alone, or together with another depends flag (its own ingredient's or
    another's) that does not fail it alone: kosher fails on meat with dairy or fish, so a stock whose meat depends on
    the brand and chocolate whose milk does are both named. Kosher reads dairy, but milk fails it only beside meat, so
    milk in the chocolate of a parve cake needs no check. Every fail rule fails on one flag or a pair, so pairs suffice.
    """
    candidates = _checked(ingredients, rule.definition.reads)
    pool = {key for found in candidates for key in found.flags} - set(yes)

    def matters(key: str) -> bool:
        if rule.fails({*yes, key}):
            return True
        return any(rule.fails({*yes, key, other}) and not rule.fails({*yes, other}) for other in pool - {key})

    checked: list[CheckedIngredient] = []
    for found in candidates:
        failing = tuple(key for key in found.flags if matters(key))
        if failing:
            checked.append(replace(found, flags=failing))
    return tuple(checked)


def _checked(ingredients: Sequence[FlaggedIngredient], reads: Collection[str]) -> tuple[CheckedIngredient, ...]:
    """Each ingredient with a depends flag among `reads`, with those flags; in the order given (first use)."""
    checked: list[CheckedIngredient] = []
    for found in ingredients:
        flags = tuple(key for key in FLAG_KEYS if key in found.depends and key in reads)
        if flags:
            checked.append(CheckedIngredient(found.ingredient_id, found.name, flags, found.optional))
    return tuple(checked)


def _recorded_yes(ingredients: Sequence[FlaggedIngredient]) -> frozenset[str]:
    return frozenset(flag for found in ingredients for flag, value in found.flags.items() if value)


def _kosher_label(ingredients: Sequence[FlaggedIngredient], yes: Collection[str], known: bool) -> KosherLabel:
    """Meat and dairy from recorded facts; meat, dairy or parve only when the other flag is recorded no everywhere."""

    def none_has(flag: str) -> bool:
        return known and all(found.flags.get(flag) is False for found in ingredients)

    if 'meat' in yes and 'dairy' in yes:
        return 'meat_and_dairy'
    if 'meat' in yes:
        return 'meat' if none_has('dairy') else 'unknown'
    if 'dairy' in yes:
        return 'dairy' if none_has('meat') else 'unknown'
    return 'parve' if none_has('meat') and none_has('dairy') else 'unknown'
