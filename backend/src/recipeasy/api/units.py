"""GET /api/units: the unit table, so a client's unit picker uses the backend's list, not a copy."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from recipeasy.domain.units import UNITS, Dimension, Unit

router = APIRouter(prefix='/api', tags=['units'])

System = Literal['metric', 'us', 'uk']

_METRIC = frozenset({'g', 'kg', 'ml', 'l'})
# us_/uk_ prefixed names are the units that differ between the two systems; the rest are shared.
_SYSTEM_PREFIXES: dict[str, System] = {'us_': 'us', 'uk_': 'uk'}


class UnitOut(BaseModel):
    """A known unit: its canonical name (what a line stores), a display label and its aliases."""

    name: str = Field(description='Canonical name, e.g. us_cup; what a line should send as its unit')
    label: str = Field(description='For a picker: "cup (US)", "cup (UK)", "g"')
    system: System | None = Field(description='us or uk for a unit that differs between them; null when shared')
    dimension: Dimension
    aliases: list[str] = Field(description='Other names typed text may use; an unqualified "cup" is the US cup')

    @classmethod
    def from_domain(cls, unit: Unit) -> 'UnitOut':
        """Describe a unit of the table, labelling a US or UK unit with its system."""
        system: System | None = 'metric' if unit.name in _METRIC else None
        label = unit.name
        for prefix, prefixed_system in _SYSTEM_PREFIXES.items():
            if unit.name.startswith(prefix):
                system = prefixed_system
                label = f'{unit.name.removeprefix(prefix).replace("_", " ")} ({prefixed_system.upper()})'
        return cls(name=unit.name, label=label, system=system, dimension=unit.dimension, aliases=list(unit.aliases))


@router.get('/units')
def list_units() -> list[UnitOut]:
    """List every known unit in table order; US and UK cups, pints and fluid ounces are distinct units."""
    return [UnitOut.from_domain(unit) for unit in UNITS.values()]
