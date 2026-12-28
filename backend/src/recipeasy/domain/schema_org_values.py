"""Reading the values of a page's schema.org data: its limits, the Recipe found, and its values as text (#368).

Shared by `schema_org`, which finds the Recipe on a page, and `schema_org_draft`, which builds a draft from it. The
page is untrusted data (AGENTS.md, rule 8): every reader here stops at a limit, so a hostile page costs little.
"""

import math
import re
from dataclasses import dataclass, field
from typing import Any, TypeIs

from recipeasy.domain import draft as draft_schema
from recipeasy.domain.html_text import strip_html
from recipeasy.domain.limits import MAX_DURATION_S

__all__ = [
    'MAX_COLLECTED_CHARS',
    'MAX_COLLECTING',
    'MAX_DEPTH',
    'MAX_ELEMENTS_OPEN',
    'MAX_FIELD_INPUT',
    'MAX_ITEMS',
    'MAX_LD_BLOCKS',
    'MAX_LD_CHARS',
    'MAX_LIST',
    'MAX_NODES',
    'MAX_TAGS_PER_KIND',
    'MAX_VALUES',
    'FoundRecipe',
    'alternate_name',
    'clean',
    'deref',
    'is_array',
    'is_object',
    'list_entries',
    'node_types',
    'parse_duration',
    'plain',
]

# ---- limits: far past any real recipe page, small enough that a hostile one costs little ----

MAX_LD_BLOCKS = 50  # JSON-LD scripts read on one page
MAX_LD_CHARS = 2 * 1024 * 1024  # characters of all JSON-LD on one page
MAX_DEPTH = 32  # nesting followed in JSON-LD (a Recipe sits at depth 1-4) and in instructions
MAX_NODES = 20_000  # JSON values visited looking for a Recipe
MAX_ELEMENTS_OPEN = 256  # nested elements tracked inside a microdata item
MAX_COLLECTING = 32  # text-valued microdata properties open inside one another
MAX_ITEMS = 1_000  # microdata items read on one page
MAX_VALUES = 2_000  # values one microdata item keeps
MAX_COLLECTED_CHARS = 500_000  # characters of text microdata properties collect on one page
MAX_FIELD_INPUT = 100_000  # characters of one string read before its markup is removed
MAX_LIST = 1_000  # entries read from any one list (ingredients, instructions, names, ...)
MAX_TAGS_PER_KIND = 10

_DURATION = re.compile(
    r'P(?:(?P<w>\d{1,6}(?:[.,]\d{1,6})?)W)?(?:(?P<d>\d{1,6}(?:[.,]\d{1,6})?)D)?'
    r'(?:T(?:(?P<h>\d{1,6}(?:[.,]\d{1,6})?)H)?(?:(?P<m>\d{1,6}(?:[.,]\d{1,6})?)M)?(?:(?P<s>\d{1,6}(?:[.,]\d{1,6})?)S)?)?',
    re.IGNORECASE,
)
_DURATION_SECONDS = {'w': 7 * 24 * 3600, 'd': 24 * 3600, 'h': 3600, 'm': 60, 's': 1}


# ---- the Recipe found ----


@dataclass(frozen=True)
class FoundRecipe:
    """A page's schema.org Recipe, as JSON-LD-shaped data (microdata too), and the page's nodes by `@id`.

    The index lets a reference (`"author": {"@id": "#cook"}`) be read as the node it names.
    """

    node: dict[str, Any]
    index: dict[str, Any] = field(default_factory=dict[str, Any])


def is_object(value: Any) -> TypeIs[dict[str, Any]]:
    """Whether a value read from the page is an object: a JSON object's keys, and a microdata item's, are strings."""
    return isinstance(value, dict)


def is_array(value: Any) -> TypeIs[list[Any]]:
    """Whether a value read from the page is a list of values."""
    return isinstance(value, list)


def node_types(node: dict[str, Any]) -> list[str]:
    """The node's types without their vocabulary: 'Recipe' for 'Recipe', 'schema:Recipe', 'https://schema.org/Recipe'."""
    raw = node.get('@type')
    values: list[Any] = raw if is_array(raw) else [raw]
    return [value.strip().rsplit('/', 1)[-1].rsplit(':', 1)[-1] for value in values[:16] if isinstance(value, str)]


# ---- reading values ----


def deref(value: Any, index: dict[str, Any]) -> Any:
    """A `{"@id": ...}` reference replaced by the node it names, if the page has it."""
    if is_object(value) and len(value) == 1 and isinstance(value.get('@id'), str):
        return index.get(value['@id'], value)
    return value


def list_entries(value: Any) -> list[Any]:
    """A value as a list of its entries, a JSON-LD value being one or many."""
    if value is None:
        return []
    return value[:MAX_LIST] if is_array(value) else [value]


def plain(value: Any, depth: int = 0) -> str | None:
    """A value as one raw string (markup and all): a string, a number as written, the first of a list, or an
    object's value, text or name (a microdata item's are lists); None otherwise."""
    if isinstance(value, str):
        return value[:MAX_FIELD_INPUT]
    if isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value):
        return f'{value:g}' if isinstance(value, float) else str(value)
    if depth >= 3:
        return None
    if is_array(value):
        return next((text for entry in value[:MAX_LIST] if (text := plain(entry, depth + 1)) is not None), None)
    if is_object(value):
        for key in ('@value', 'text', 'name'):
            text = plain(value.get(key), depth + 1)
            if text is not None:
                return text
    return None


def clean(raw: str | None, *, single_line: bool = True) -> str | None:
    """Raw text as a draft holds it: markup and entities gone, cleaned, whitespace collapsed; None if empty."""
    if raw is None:
        return None
    text = draft_schema.clean_text(strip_html(raw))
    if single_line:
        text = ' '.join(text.split())
    else:
        text = '\n'.join(line for line in (' '.join(line.split()) for line in text.split('\n')) if line)
    return text or None


def alternate_name(value: Any) -> str | None:
    """An `alternateName` entry as raw text: a string, or an object's `name` or `@value` that is one; else None."""
    if is_object(value):
        value = next((value[key] for key in ('name', '@value') if isinstance(value.get(key), str)), None)
    return value[:MAX_FIELD_INPUT] if isinstance(value, str) else None


def parse_duration(value: Any) -> int | None:
    """An ISO 8601 duration ("PT1H30M", "P1DT2H", "PT0.5H") in whole seconds; None if it is not one.

    Years and months are refused (their length depends on the date), and so is anything past a year.
    """
    if not isinstance(value, str) or len(value) > 64:
        return None
    match = _DURATION.fullmatch(value.strip())
    if match is None or not any(match.groupdict().values()) or value.strip().upper().endswith('T'):
        return None
    seconds = sum(float(part.replace(',', '.')) * _DURATION_SECONDS[key] for key, part in match.groupdict().items()
                  if part is not None)  # fmt: skip
    seconds = round(seconds)
    return seconds if seconds <= MAX_DURATION_S else None
