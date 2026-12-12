"""Minimal pure recipe types: what scaling needs, no persistence.

Field names follow the planned database schema (#14) so it can adopt these types. Ids are strings
(UUIDs) and independent of position, so patches and step inputs survive reordering.
"""

from dataclasses import dataclass
from typing import Literal

__all__ = ['IngredientLine', 'ItemSize', 'Recipe', 'Step']

ItemSize = Literal['each', 's', 'm', 'l', 'xl']
"""Size of a counted item; the ingredient has a weight per size, and a missing one is unknown."""


@dataclass(frozen=True, kw_only=True)
class IngredientLine:
    """One line of a recipe: the quantity as entered, and the ingredient it measures."""

    id: str
    position: int
    # Exactly as typed ("1 1/2 cups", "2-3"); never rewritten. It describes `quantity` only while
    # `scaled_by` is 1, so a scaled line must be shown from `quantity`/`unit`, not from this.
    quantity_text: str | None = None
    # For a range ("2-3"), the high end: the most you'll need. None for unmeasured lines ("to taste").
    quantity: float | None = None
    unit: str | None = None  # a name or alias from the unit table, or free text ("cans"); None = bare count
    item_size: ItemSize | None = None  # for counted items; None means the ingredient's default size
    # How many times `quantity` has been scaled since it was typed. Not stored: a saved line is
    # always 1. Lets display (#20) tell typed text from a scaled amount and rescale a range's low end.
    scaled_by: float = 1.0
    ingredient_id: str | None = None
    ingredient_name: str | None = None
    optional: bool = False
    prep_note: str | None = None
    group_label: str | None = None
    # Set explicitly by whoever builds the line (later: from the ingredient's catalogue category),
    # never inferred from the name. Leavening does not scale linearly, so scaling flags it.
    leavening: bool = False


@dataclass(frozen=True, kw_only=True)
class Step:
    """One method step; its inputs are ingredient lines and/or earlier steps, by id."""

    id: str
    position: int
    text: str
    duration_s: int | None = None
    temperature: float | None = None
    temperature_unit: Literal['C', 'F'] | None = None
    input_line_ids: tuple[str, ...] = ()
    input_step_ids: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class Recipe:
    """A single recipe: yield, ingredient lines and steps."""

    id: str
    title: str
    yield_quantity: float | None = None
    yield_unit: str | None = None
    yield_label: str | None = None
    lines: tuple[IngredientLine, ...] = ()
    steps: tuple[Step, ...] = ()
    # The tin or pan the recipe is written for, as free text ("23 cm round"). Its size does not
    # scale with the batch, so scaling flags it rather than changing it.
    tin_size: str | None = None

    def __post_init__(self) -> None:
        # Same rule as the schema: a yield quantity means nothing without its unit, and vice versa.
        if (self.yield_quantity is None) != (self.yield_unit is None):
            raise ValueError('yield_quantity and yield_unit must be given together or not at all')

    def input_lines(self, step: Step) -> tuple[IngredientLine, ...]:
        """The step's input lines as this recipe has them (scaled, if it was scaled); KeyError if one is missing."""
        lines = {line.id: line for line in self.lines}
        return tuple(lines[line_id] for line_id in step.input_line_ids)
