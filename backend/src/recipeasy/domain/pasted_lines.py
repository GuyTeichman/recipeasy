"""Ingredient lines pasted or typed into the recipe form (#426), read as an import reads them.

Each non-blank line of the text is one line, read by the import's line parser (`schema_org_draft.draft_line`) and
matched to the catalogue by the import's matching (`ingredient_matching.match_draft`): the same parts, the same
confidence, the same proposed name for an ingredient the catalogue lacks. Nothing is created and no model is asked.

Pasted lists come from pages and notes, so a few things are read here that a single line is not:

- **A list marker** before a line is dropped: a bullet or dash (`- * • · – —`), a checkbox (`[ ]`, `[x]`, `☐`), a
  letter closing with `.` or `)` and a space ("a) "), or a number of one or two digits closing so ("1. ", "2) "). A
  line that is only a marker is passed over. A leading number that is an amount ("2 eggs", "1 1/2 cups", "1.5 kg") has
  no such closing and is kept; so is one closed by a full stop with no amount after it ("3. eggs" is three eggs),
  while "1. 5 g salt" is a numbered line.
- **A heading** names the group of the lines after it, up to the next: a line the import takes for a part's heading
  (`text_recipe.is_colon_heading`: ending in a colon, short, no digit; "לקרם:" is "קרם", as the import reads it), or
  a short line the parser cannot read ("(for the glaze)"). Neither holds a number, a fraction such as ½ included: "½
  cup plus ¼ cup sugar" is an unread line, never a heading. A heading followed on its line by an amount ("For the
  icing: 200 g sugar") is the heading and then that line, unless it says how the line is used ("Optional:"). A
  heading is never matched to an ingredient.
- **Other headings** are passed over: one naming the whole list ("Ingredients", "מצרכים"), and a notes or method
  heading ("Notes:", "הערות:", "Method"), which also ends the groups: the lines after it are in none.

The text is untrusted data, never instructions (rule 8): it is cleaned as an import's text is, and only read.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from recipeasy.domain import draft as draft_schema
from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.ingredient_matching import CatalogueEntry, IngredientIndex, match_draft
from recipeasy.domain.ingredient_parser import parse_ingredient_line
from recipeasy.domain.schema_org_draft import draft_line
from recipeasy.domain.text_recipe import (
    group_label_of,
    is_colon_heading,
    is_ingredient_heading,
    is_method_heading,
    is_notes_line,
)

__all__ = ['MAX_PASTED_CHARS', 'MAX_PASTED_LINES', 'PastedLine', 'read_pasted_lines']

MAX_PASTED_CHARS = 20_000  # far past a recipe's ingredient list
MAX_PASTED_LINES = 100  # lines read at once; a recipe with more is pasted in parts
_MAX_HEADING_WORDS = 8  # as the import's colon headings
# Words before a colon that say how the line is used, not which part of the dish it is in.
_NOT_PARTS = frozenset({'optional', 'אופציונלי', 'רשות'})

_BULLET = re.compile(r'^(?:[-*•·–—]|\[[ xX✓✔]?\]|[☐☑☒])\s*')
_NUMBERED = re.compile(r'^(\d{1,2})([.)])\s+(?=\S)')
_LETTERED = re.compile(r'^[^\W\d_][.)]\s+(?=\S)')


@dataclass(frozen=True)
class PastedLine:
    """One line read: a draft line as an import's, and for a heading the group label it gives the lines after it."""

    line: dict[str, Any]
    heading: str | None = None


def read_pasted_lines(text: str, catalogue: Iterable[CatalogueEntry]) -> list[PastedLine]:
    """The text's non-blank lines, in order, read and matched, headings among them; 422 past `MAX_PASTED_LINES`."""
    written = [' '.join(raw.split()) for raw in draft_schema.clean_text(text).split('\n')]
    kept = [line for line in written if line]
    if len(kept) > MAX_PASTED_LINES:
        raise InvalidFieldError(('text',), f'At most {MAX_PASTED_LINES} lines can be read at once.')
    read: list[PastedLine] = []
    group: str | None = None
    for line in (_unmarked(line) for line in kept):
        if not line or is_ingredient_heading(line):
            continue
        if is_notes_line(line) or is_method_heading(line):
            group = None
            continue
        written_heading, line = _split_heading(line)
        if written_heading is not None:
            group = group_label_of(written_heading)
            read.append(PastedLine(draft_line(written_heading, None), group))
        drafted = draft_line(line, group)
        heading = _heading(line, drafted)
        if heading is not None:
            group = heading
            drafted['group_label'] = None
        read.append(PastedLine(drafted, heading))
    match_draft({'lines': [entry.line for entry in read if entry.heading is None]}, IngredientIndex(list(catalogue)))
    return read


def _measured(text: str) -> bool:
    """Whether the parser reads an amount at the start of the text."""
    return parse_ingredient_line(text).quantity_text is not None


def _unmarked(line: str) -> str:
    """The line without a list marker before it (a dash and a checkbox both: "- [ ] 2 eggs"); '' for a marker alone."""
    for _ in range(2):
        line = _BULLET.sub('', line, count=1)
    if numbered := _NUMBERED.match(line):
        rest = line[numbered.end() :]
        # "3. eggs" is three eggs: a full stop is a marker only before an amount of its own ("1. 5 g salt").
        return rest if numbered[2] == ')' or _measured(rest) else f'{numbered[1]} {rest}'
    if lettered := _LETTERED.match(line):
        return line[lettered.end() :]
    return line


def _split_heading(line: str) -> tuple[str | None, str]:
    """A part's heading written before a line on it ("For the icing: 200 g sugar"), with a colon, and the line."""
    head, colon, rest = line.partition(': ')
    heading = f'{head}:'
    if not colon or not is_colon_heading(heading) or not _measured(rest):
        return None, line
    if is_ingredient_heading(heading):
        return None, rest
    if head.casefold() in _NOT_PARTS or is_notes_line(heading) or is_method_heading(heading):
        return None, line
    return heading, rest


def _heading(line: str, drafted: dict[str, Any]) -> str | None:
    """The group label a line gives the lines after it, if it is a heading; None for any other line."""
    if any(ch.isnumeric() for ch in line):  # digits, and ½ or ¼ too
        return None
    if is_colon_heading(line):
        return group_label_of(line)
    short = len(line) <= draft_schema.MAX_NAME and len(line.split()) <= _MAX_HEADING_WORDS
    return line if drafted['status'] == 'unparsed' and short else None
