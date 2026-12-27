"""Ingredient lines pasted or typed into the recipe form (#426), read as an import reads them.

Each non-blank line of the text is one line, read by the import's line parser (`schema_org.draft_line`) and matched
to the catalogue by the import's matching (`ingredient_matching.match_draft`): the same parts, the same confidence,
the same proposed name for an ingredient the catalogue lacks. Nothing is created and no model is asked.

Pasted lists come from pages and notes, so two things are read here that a single line is not:

- **A list marker** before a line is dropped: a bullet or dash (`- * • · – —`), a checkbox (`[ ]`, `[x]`, `☐`), or a
  number of one or two digits or a letter closing with `.` or `)` and then a space ("1. ", "a) "). A leading number
  that is an amount ("2 eggs", "1 1/2 cups", "1.5 kg") has no such closing and is kept.
- **A heading** names the group of the lines after it, up to the next: a line the import takes for a part's heading
  (ending in a colon, short, no digit; "לקרם:" is "קרם", as the import reads it), or a short line with no digit the
  parser cannot read ("(for the glaze)"). A heading naming the whole list ("Ingredients", "מצרכים") is passed over.
  A heading is never matched to an ingredient.

The text is untrusted data, never instructions (rule 8): it is cleaned as an import's text is, and only read.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from recipeasy.domain import draft as draft_schema
from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.ingredient_matching import CatalogueEntry, IngredientIndex, match_draft
from recipeasy.domain.schema_org import draft_line

# The import's own reading of headings, so a pasted list's groups are named as an imported one's.
from recipeasy.domain.text_recipe import _group_label, _is_colon_heading, _is_ingredient_heading

__all__ = ['MAX_PASTED_CHARS', 'MAX_PASTED_LINES', 'PastedLine', 'read_pasted_lines']

MAX_PASTED_CHARS = 20_000  # far past a recipe's ingredient list
MAX_PASTED_LINES = 100  # lines read at once; a recipe with more is pasted in parts
_MAX_HEADING_WORDS = 8  # as the import's colon headings

# One marker before the rest of the line: a bullet or dash (a space after it optional), a checkbox, or one or two
# digits or a letter closed by "." or ")" and then a space, which an amount never is ("1.5 kg", "2 eggs").
_MARKER = re.compile(r'^(?:[-*•·–—]\s*|\[[ xX✓✔]?\]\s*|[☐☑☒]\s*|(?:\d{1,2}|[^\W\d_])[.)]\s+)(?=\S)')


@dataclass(frozen=True)
class PastedLine:
    """One line read: a draft line as an import's, and for a heading the group label it gives the lines after it."""

    line: dict[str, Any]
    heading: str | None = None


def read_pasted_lines(text: str, catalogue: Iterable[CatalogueEntry]) -> list[PastedLine]:
    """The text's non-blank lines, in order, read and matched, headings among them; 422 past `MAX_PASTED_LINES`."""
    written = [_unmarked(' '.join(raw.split())) for raw in draft_schema.clean_text(text).split('\n')]
    kept = [line for line in written if line]
    if len(kept) > MAX_PASTED_LINES:
        raise InvalidFieldError(('text',), f'At most {MAX_PASTED_LINES} lines can be read at once.')
    read: list[PastedLine] = []
    group: str | None = None
    for line in kept:
        if _is_ingredient_heading(line):
            continue
        drafted = draft_line(line, group)
        heading = _heading(line, drafted)
        if heading is not None:
            group = heading
            drafted['group_label'] = None
        read.append(PastedLine(drafted, heading))
    match_draft({'lines': [entry.line for entry in read if entry.heading is None]}, IngredientIndex(list(catalogue)))
    return read


def _unmarked(line: str) -> str:
    """The line without a list marker before it; a dash and a checkbox both go ("- [ ] 2 eggs")."""
    for _ in range(2):
        line = _MARKER.sub('', line)
    return line


def _heading(line: str, drafted: dict[str, Any]) -> str | None:
    """The group label a line gives the lines after it, if it is a heading; None for any other line."""
    if _is_colon_heading(line):
        return _group_label(line)
    unread = drafted['status'] == 'unparsed'
    short = len(line) <= draft_schema.MAX_NAME and len(line.split()) <= _MAX_HEADING_WORDS
    return line if unread and short and not any(ch.isdigit() for ch in line) else None
