"""The kitchen region setting (#67), the eggs the cook buys, the Recipes page's shelf layout (#285), and whether a
model translates imports into English (#294)."""

from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from recipeasy.api.auth import Owner, Reader
from recipeasy.api.deps import Connection
from recipeasy.api.recipe_fields import region_key
from recipeasy.domain.catalogue import RegionKey
from recipeasy.domain.shelves import MAX_SHELVES, SHELF_ID, ShelfLayout
from recipeasy.repositories import settings

router = APIRouter(prefix='/api', tags=['settings'])


class KitchenRegionSetting(BaseModel):
    """The region of the eggs the cook buys; null when unset, and then nothing is translated."""

    model_config = ConfigDict(extra='forbid')

    region: RegionKey | None = Field(
        description="'us' or 'eu' (EU/UK); null for unset. Stored grams never change. Under metric weight, egg "
        "lines show as the kitchen's own eggs when a whole count is within 5 % ('≈ 3 medium'), and shopping-list "
        "egg totals to the nearest half or tenth where no whole count fits ('≈ 1½ medium'). On a shopping list, "
        'eggs of a recipe with no region are also taken as its sizes and summed in, the total saying so'
    )


@router.get('/settings/kitchen-region', dependencies=[Reader])
def get_kitchen_region_setting(conn: Connection) -> KitchenRegionSetting:
    """Read the kitchen region."""
    return KitchenRegionSetting(region=region_key(settings.kitchen_region(conn)))


@router.put('/settings/kitchen-region', dependencies=[Owner])
def put_kitchen_region_setting(conn: Connection, body: KitchenRegionSetting) -> KitchenRegionSetting:
    """Set or clear the kitchen region; it changes only how recipes are shown, never what is stored."""
    settings.set_kitchen_region(conn, body.region)
    return KitchenRegionSetting(region=region_key(settings.kitchen_region(conn)))


ShelfId = Annotated[
    str, Field(pattern=SHELF_ID, description="A type tag's id (a lowercase uuid), or 'untagged' for the Untagged shelf")
]


class ShelfLayoutSetting(BaseModel):
    """How the Recipes page arranges its shelves (#285): the cook's order, and the shelves hidden from it."""

    model_config = ConfigDict(extra='forbid')

    order: Annotated[list[ShelfId], Field(max_length=MAX_SHELVES)] = Field(
        description='Shelves in the order the page shows them. A shelf left out comes after these, in the default '
        'order (Cakes, Pastries, Cookies, ... then the rest by name, Untagged last)'
    )
    hidden: Annotated[list[ShelfId], Field(max_length=MAX_SHELVES)] = Field(
        description='Shelves left off the page, and out of its lucky draw'
    )


def _layout_out(layout: ShelfLayout) -> ShelfLayoutSetting:
    return ShelfLayoutSetting(order=list(layout.order), hidden=list(layout.hidden))


@router.get('/settings/shelves', dependencies=[Reader])
def get_shelf_layout_setting(conn: Connection) -> ShelfLayoutSetting:
    """Read the shelf layout; both lists empty when unset. A shelf whose tag was deleted is left out."""
    return _layout_out(settings.shelf_layout(conn))


@router.put('/settings/shelves', dependencies=[Owner])
def put_shelf_layout_setting(conn: Connection, body: ShelfLayoutSetting) -> ShelfLayoutSetting:
    """Replace the shelf layout; both lists empty unsets it. An id naming no tag is left out; a repeat is a 422."""
    return _layout_out(settings.set_shelf_layout(conn, ShelfLayout(tuple(body.order), tuple(body.hidden))))


class TranslateImportsSetting(BaseModel):
    """Whether a model reading an import translates it into English (#294); on by default."""

    model_config = ConfigDict(extra='forbid')

    on: bool = Field(
        strict=True,
        description='True: a model writes an imported recipe in English, its amounts and units kept, and the draft '
        'says what language it was translated from. False: it copies the recipe in its own language. Only later '
        'readings change; a page read from its recipe data, pasted text and a library import are never translated',
    )


@router.get('/settings/translate-imports', dependencies=[Reader])
def get_translate_imports_setting(conn: Connection) -> TranslateImportsSetting:
    """Read whether imports are translated into English."""
    return TranslateImportsSetting(on=settings.translate_imports(conn))


@router.put('/settings/translate-imports', dependencies=[Owner])
def put_translate_imports_setting(conn: Connection, body: TranslateImportsSetting) -> TranslateImportsSetting:
    """Turn translating imports into English on or off; drafts already read stay as they are."""
    settings.set_translate_imports(conn, body.on)
    return TranslateImportsSetting(on=settings.translate_imports(conn))
