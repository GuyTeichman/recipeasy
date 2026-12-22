"""GET /api/units: the unit table, so a client's unit picker uses the backend's list, not a copy."""

from fastapi import APIRouter
from pydantic import BaseModel, Field

from recipeasy.api.auth import Reader
from recipeasy.domain.units import UNITS, Dimension, System, Unit

router = APIRouter(prefix='/api', tags=['units'])

# Hebrew and French recipes both use these spoons (#296), so their labels give the size, not a country.
_SPOON_LABELS = {'il_tbsp': 'tbsp (15 ml)', 'il_tsp': 'tsp (5 ml)'}


class UnitOut(BaseModel):
    """A known unit: its canonical name (what a line stores), a display label and its aliases."""

    name: str = Field(description='Canonical name, e.g. us_cup; what a line should send as its unit')
    label: str = Field(description='For a picker: "cup (US)", "cup (UK)", "cup (IL)", "tbsp (15 ml)", "g"')
    system: System | None = Field(
        description='metric (g, kg, mg, ml, l, dl, cl); us or uk for a unit whose size differs between the two '
        '(cup, pint, quart, gallon, fl oz, tsp, tbsp); il for the Israeli cup (240 ml) and spoons (15 and 5 ml), '
        'named by their Hebrew words, the spoons by their French ones too ("c. à soupe"); '
        'null for a unit US and UK share (lb, oz) and for counted items (egg, stick)'
    )
    dimension: Dimension
    aliases: list[str] = Field(description='Other names typed text may use; an unqualified "cup" is the US cup')

    @classmethod
    def from_domain(cls, unit: Unit) -> 'UnitOut':
        """Describe a unit of the table; its label names its system ("cup (UK)"), or a metric spoon's size."""
        label = _SPOON_LABELS.get(unit.name, unit.name)
        if label == unit.name and unit.system in ('us', 'uk', 'il'):
            label = f'{unit.name.removeprefix(f"{unit.system}_").replace("_", " ")} ({unit.system.upper()})'
        return cls(
            name=unit.name, label=label, system=unit.system, dimension=unit.dimension, aliases=list(unit.aliases)
        )


@router.get('/units', dependencies=[Reader])
def list_units() -> list[UnitOut]:
    """List every known unit in table order; US and UK cups, pints and fluid ounces are distinct units."""
    return [UnitOut.from_domain(unit) for unit in UNITS.values()]
