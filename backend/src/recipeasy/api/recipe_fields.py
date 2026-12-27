"""Field types, bounds and descriptions the recipe request and response bodies share."""

from typing import Annotated, cast, overload

from fastapi import Query
from pydantic import AfterValidator, Field, StringConstraints

from recipeasy.domain.catalogue import Region, RegionKey
from recipeasy.domain.limits import (
    MAX_COMPLEXITY,
    MAX_DURATION_S,
    MAX_QUANTITY_TEXT,
    MAX_REVISION,
    MAX_SERVINGS,
    MAX_TITLE,
    MIN_COMPLEXITY,
)
from recipeasy.domain.names import name_key
from recipeasy.domain.recipe import MAX_ALIAS_LENGTH, MAX_EXTRA_YIELD_TEXT


def _not_blank(value: str) -> str:
    # The name key drops all Unicode whitespace and invisible characters, so this also refuses
    # text made only of tabs, no-break spaces or zero-width spaces.
    if not name_key(value):
        raise ValueError('must not be blank')
    return value


Name = Annotated[str, AfterValidator(_not_blank)]
_LENGTH = (
    f'At most {MAX_TITLE} characters, the spaces around it aside; a longer one stored before may be sent back unchanged'
)
# Checked by the domain, which knows the stored one, so not a `max_length` here.
Title = Annotated[Name, Field(description=_LENGTH)]
VariantName = Annotated[Name, Field(description=f"Unique among the recipe's variants, compared by name key. {_LENGTH}")]
Id = Annotated[str, Field(description='A lowercase uuid')]
Index = Annotated[int, Field(ge=0)]
Amount = Annotated[float, Field(gt=0, allow_inf_nan=False)]
Seconds = Annotated[int, Field(ge=0, le=MAX_DURATION_S)]
Complexity = Annotated[int, Field(ge=MIN_COMPLEXITY, le=MAX_COMPLEXITY)]
Servings = Annotated[int, Field(ge=1, le=MAX_SERVINGS)]
REGION = (
    "Where the recipe's text comes from, which says what its item sizes mean (a US large egg is 50 g, an EU one "
    "60 g): 'us', or 'eu' (EU and UK). Null when unknown: counted items whose weight depends on it then have no grams"
)


@overload
def region_key(region: Region) -> RegionKey: ...
@overload
def region_key(region: Region | None) -> RegionKey | None: ...
def region_key(region: Region | None) -> RegionKey | None:
    """A domain region as a response types it. The domain keeps a region as text, but only ever a known one: a stored
    region references the `region` table, and the kitchen region and a recipe's clues are checked against `REGIONS`."""
    return cast(RegionKey | None, region)


REGION_INFERRED = (
    'True when the app inferred `region` from the recipe; false when the cook set it. Sent true with a null '
    "`region`, it asks the app to infer it on save from the lines' units and the steps' oven temperatures "
    '(cups, °F: US; grams, millilitres, °C: EU/UK); it stays null, still marked inferred, when they '
    'disagree or say nothing. A region sent with it is stored as sent'
)
# A recipe's revision (#106): 1 when created, one more with each write to its own data. Bounded like any INTEGER.
REVISION_DESCRIPTION = (
    "Which state of the recipe this is: 1 when created, one more with each write to the recipe's own data (a save, "
    'its region, its photo, a step photo added, changed or removed). Not changed by edits elsewhere, such as an '
    'ingredient or a sub-recipe. Send it back as `expected_revision` to save only if nothing changed meanwhile'
)
EXPECTED_REVISION = (
    'Write only if the recipe is still at this revision; otherwise 409 `revision_changed`, with the recipe as it is '
    'now, and nothing is written. Omitted, the write is unconditional'
)
Revision = Annotated[int, Field(ge=1, le=MAX_REVISION)]
ExpectedRevision = Annotated[Revision | None, Query(description=EXPECTED_REVISION)]
# A lowercase uuid4, as `uuid.uuid4()` writes one: version 4, and the RFC 4122 variant.
UUID4 = r'^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$'
SERVINGS_LOW = 'How many it serves; alone it is one number ("Serves 8"), with `servings_high` a range'
SERVINGS_HIGH = 'The high end of a range ("Serves 8-10"); needs `servings_low`, and is at least it'
MEASURED_WEIGHT = (
    "What the whole recipe weighs, in grams. A weight of this recipe asked for by another recipe's line is taken "
    'against it when the yield is not a weight ("400 g" of a sponge yielding "2 layers")'
)
Temperature = Annotated[float, Field(allow_inf_nan=False)]
QuantityText = Annotated[str, Field(max_length=MAX_QUANTITY_TEXT)]

EXTRA_YIELDS = (
    'The same batch as the main yield, stated in other terms, in order: "6 cups", "30 cupcakes" (to frost), "18 '
    'cupcakes" (muffin tin). At most 5, and only beside a main yield. A line of another recipe may ask for an amount '
    'in any of them: one the main yield cannot be converted to is taken against the first extra yield that can'
)
ExtraYieldText = Annotated[str, Field(max_length=MAX_EXTRA_YIELD_TEXT)]

ALIASES = (
    'Other names the recipe is known by, in order: "Depression cake", "Wacky cake". At most 10, each at most 200 '
    'characters. Searched like the title, and offered on import like it. Compared with case, spacing, punctuation '
    "and accents folded, no two recipes share one, and none is another recipe's title: a collision is a 422 on the "
    "alias (or, on a title that is another recipe's alias, on the title)"
)
# Stored without the spaces around it, which the cap does not count (the form trims them too).
Alias = Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_ALIAS_LENGTH)]

SUB_RECIPE_VARIANT_DESCRIPTION = (
    "Sub-recipe lines only: one of the sub-recipe's variants to use ('2x pound cake (chocolate)'); null for the "
    'sub-recipe itself'
)
