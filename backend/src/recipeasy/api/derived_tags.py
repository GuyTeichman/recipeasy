"""Derived diet and allergen tags (#35): the tag guide, the kitniyot setting, and the shape the views use."""

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from recipeasy.api.auth import Owner, Reader
from recipeasy.api.deps import Connection
from recipeasy.domain.derived_tags import FLAG_KEYS, DerivedTags, KosherLabel, Value, tag_definitions
from recipeasy.repositories import settings

router = APIRouter(prefix='/api', tags=['derived tags'])

DISCLAIMER = (
    'Diet and allergen tags are worked out from how each ingredient is classified, and show what the recipe can be '
    'with suitable products: check that the brands you buy are, including traces and cross-contamination. A tag '
    'reads "unknown" until every ingredient it depends on is classified.'
)
SOURCING_NOTE = 'Assumes suitably sourced ingredients.'


class DerivedTagOut(BaseModel):
    """One derived tag of a recipe: yes, no or unknown."""

    key: str
    value: Value
    optional_only: bool = Field(description='No only because of optional ingredients ("contains optional tree nuts")')
    implied: bool = Field(
        description='A stricter tag that implies this one reads yes (vegan, for vegetarian), so a list of the '
        "recipe's tags leaves this one out. Its value holds all the same"
    )


class DerivedTagsOut(BaseModel):
    """Every derived tag of a recipe or variant, in the guide's order, and its kosher label."""

    tags: list[DerivedTagOut]
    kosher_label: KosherLabel = Field(description='Meat, dairy, parve, meat and dairy, or unknown')

    @classmethod
    def from_domain(cls, derived: DerivedTags | None) -> 'DerivedTagsOut | None':
        """Describe stored derived tags; None stays None (hidden)."""
        if derived is None:
            return None
        implied = derived.implied
        tags = [
            DerivedTagOut(key=key, value=found.value, optional_only=found.optional_only, implied=key in implied)
            for key, found in derived.tags.items()
        ]
        return cls(tags=tags, kosher_label=derived.kosher_label)


class DerivedTagDefinitionOut(BaseModel):
    """A derived tag: its label, the flags it reads, and whether it assumes suitably sourced ingredients."""

    key: str
    label: str
    reads: list[str] = Field(description='The flags it reads; with the kitniyot setting off, Passover omits kitniyot')
    assumes_sourcing: bool = Field(description='Show the sourcing note beside it (Kosher, Passover, Halal)')


class FlagOut(BaseModel):
    """A diet/allergen flag an ingredient can record as yes or no."""

    key: str
    label: str


class DerivedTagGuideOut(BaseModel):
    """What the derived tags are, the flags they read, and the text to show beside them."""

    tags: list[DerivedTagDefinitionOut]
    flags: list[FlagOut]
    disclaimer: str
    sourcing_note: str


class KitniyotSetting(BaseModel):
    """Whether Kosher for Passover also excludes kitniyot: on is the Ashkenazi custom, off the Sephardi."""

    model_config = ConfigDict(extra='forbid')

    on: bool = Field(strict=True)


@router.get('/derived-tags', dependencies=[Reader])
def get_derived_tag_guide(conn: Connection) -> DerivedTagGuideOut:
    """List the derived tags (with the kitniyot setting applied) and the flags, with the disclaimer to show."""
    definitions = tag_definitions(kitniyot=settings.kitniyot(conn))
    labels = {row['key']: row['label'] for row in conn.execute('SELECT key, label FROM flag')}
    return DerivedTagGuideOut(
        tags=[
            DerivedTagDefinitionOut(key=d.key, label=d.label, reads=list(d.reads), assumes_sourcing=d.assumes_sourcing)
            for d in definitions
        ],
        flags=[FlagOut(key=key, label=labels[key]) for key in FLAG_KEYS if key in labels],
        disclaimer=DISCLAIMER,
        sourcing_note=SOURCING_NOTE,
    )


@router.get('/settings/kitniyot', dependencies=[Reader], tags=['settings'])
def get_kitniyot_setting(conn: Connection) -> KitniyotSetting:
    """Read the kitniyot setting."""
    return KitniyotSetting(on=settings.kitniyot(conn))


@router.put('/settings/kitniyot', dependencies=[Owner], tags=['settings'])
def put_kitniyot_setting(conn: Connection, body: KitniyotSetting) -> KitniyotSetting:
    """Change the kitniyot setting; every recipe's derived tags are rebuilt with it in the same save."""
    settings.set_kitniyot(conn, body.on)
    return KitniyotSetting(on=settings.kitniyot(conn))
