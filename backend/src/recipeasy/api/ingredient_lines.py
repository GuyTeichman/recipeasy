"""POST /api/ingredient-lines/read (#426): lines pasted into the recipe form, read and matched as an import's."""

from fastapi import APIRouter
from pydantic import BaseModel, Field

from recipeasy.api.auth import Owner
from recipeasy.api.deps import Connection
from recipeasy.domain.draft import DraftLine
from recipeasy.domain.pasted_lines import MAX_PASTED_CHARS, MAX_PASTED_LINES, read_pasted_lines
from recipeasy.domain.ranges import amount_in_brackets
from recipeasy.repositories import catalogue as catalogue_repo

router = APIRouter(prefix='/api/ingredient-lines', tags=['recipes'])


class PastedLinesIn(BaseModel):
    """Plain text, one ingredient line to a line."""

    text: str = Field(max_length=MAX_PASTED_CHARS, description=f'At most {MAX_PASTED_LINES} non-blank lines')


class PastedLineOut(BaseModel):
    """One line as an import reads it, and the name of the ingredient it matched."""

    line: DraftLine
    ingredient_name: str | None = Field(description="The matched ingredient's name in the catalogue; null for none")
    heading: str | None = Field(
        description='For a heading, the group label it gives the lines after it (their `group_label`); null for an '
        'ingredient line. A heading is never matched'
    )


class PastedLinesOut(BaseModel):
    lines: list[PastedLineOut] = Field(description='The non-blank lines, in order')


@router.post('/read', dependencies=[Owner])
def read_ingredient_lines(conn: Connection, body: PastedLinesIn) -> PastedLinesOut:
    """Read pasted lines with the import's parser and matching, for the cook to check before they join a recipe.

    Nothing is stored or created, and no model is asked. 422 on `text` past the line limit.
    """
    catalogue = catalogue_repo.catalogue_entries(conn)
    names = {entry.ingredient_id: entry.name for entry in catalogue}
    out: list[PastedLineOut] = []
    for read in read_pasted_lines(body.text, catalogue):
        line = DraftLine.model_validate(read.line)
        # As an import's draft is served: a bracketed amount kept is said, for the form to show it in place.
        line.amount_in_brackets = amount_in_brackets(line.quantity_text, line.quantity, line.unit)
        name = names.get(line.ingredient_id or '')
        out.append(PastedLineOut(line=line, ingredient_name=name, heading=read.heading))
    return PastedLinesOut(lines=out)
