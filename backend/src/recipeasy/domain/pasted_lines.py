"""Ingredient lines pasted or typed into the recipe form (#426), read as an import reads them.

Each non-blank line of the text is one line, read by the import's line parser (`schema_org.draft_line`) and matched
to the catalogue by the import's matching (`ingredient_matching.match_draft`): the same parts, the same confidence,
the same proposed name for an ingredient the catalogue lacks. Nothing is created and no model is asked. The text is
untrusted data, never instructions (rule 8): it is cleaned as an import's text is, and only read.
"""

from collections.abc import Iterable
from typing import Any

from recipeasy.domain import draft as draft_schema
from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.ingredient_matching import CatalogueEntry, IngredientIndex, match_draft
from recipeasy.domain.schema_org import draft_line

__all__ = ['MAX_PASTED_CHARS', 'MAX_PASTED_LINES', 'read_pasted_lines']

MAX_PASTED_CHARS = 20_000  # far past a recipe's ingredient list
MAX_PASTED_LINES = 100  # lines read at once; a recipe with more is pasted in parts


def read_pasted_lines(text: str, catalogue: Iterable[CatalogueEntry]) -> list[dict[str, Any]]:
    """The text's non-blank lines as draft lines, in order, matched to the catalogue; 422 past `MAX_PASTED_LINES`."""
    written = [' '.join(raw.split()) for raw in draft_schema.clean_text(text).split('\n')]
    kept = [line for line in written if line]
    if len(kept) > MAX_PASTED_LINES:
        raise InvalidFieldError(('text',), f'At most {MAX_PASTED_LINES} lines can be read at once.')
    draft = {'lines': [draft_line(line, None) for line in kept]}
    return match_draft(draft, IngredientIndex(list(catalogue)))['lines']
