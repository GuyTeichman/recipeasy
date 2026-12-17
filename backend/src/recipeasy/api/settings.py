"""The kitchen region setting (#67): the eggs the cook buys, which the views translate counted eggs into."""

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from recipeasy.api.deps import Connection
from recipeasy.domain.catalogue import RegionKey
from recipeasy.repositories import settings

router = APIRouter(prefix='/api', tags=['settings'])


class KitchenRegionSetting(BaseModel):
    """The region of the eggs the cook buys; null when unset, and then nothing is translated."""

    model_config = ConfigDict(extra='forbid')

    region: RegionKey | None = Field(
        description="'us' or 'eu' (EU/UK); null for unset. Display only: under metric weight, egg lines "
        "show as the kitchen's own eggs when a whole count is within 5 % ('≈ 3 medium')"
    )


@router.get('/settings/kitchen-region')
def get_kitchen_region_setting(conn: Connection) -> KitchenRegionSetting:
    """Read the kitchen region."""
    return KitchenRegionSetting(region=settings.kitchen_region(conn))


@router.put('/settings/kitchen-region')
def put_kitchen_region_setting(conn: Connection, body: KitchenRegionSetting) -> KitchenRegionSetting:
    """Set or clear the kitchen region; it changes only how recipes are shown, never what is stored."""
    settings.set_kitchen_region(conn, body.region)
    return KitchenRegionSetting(region=settings.kitchen_region(conn))
