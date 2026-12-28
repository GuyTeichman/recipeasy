"""Ingredient lines that a page broke over several rows, put back together (#442).

A model that copies the rows of a narrow column gives "2 cups rye flour" and "(9 oz / 250g)" as two ingredients. A
wrong join would hide an ingredient, so two lines are joined only where the second cannot stand alone, or the first
cannot end there. Lower case alone is no sign: many lists are written in it.
"""

import re
from collections.abc import Sequence

from recipeasy.domain.ranges import leading_amount
from recipeasy.domain.schema_org_draft import draft_line

__all__ = ['joined']

# No ingredient ends with one of these, in the languages recipes here come in. Lower case, so "vitamin E" may.
_GOES_ON = re.compile(
    r'(?<![^\W_])(?:or|and|plus|into|of|with|for|from|to|the|או|עם|של|oder|und|mit|für|ou|et|de|avec|pour|o|y|con|para'
    r'|e|di|per)$'
)
_HYPHEN = re.compile(r'[^\W\d_]-$')
_BRACKET_ALONE = re.compile(r'\([^()]+\)\s*(?:[,;]|$)')  # "(9 oz / 250g), sifted", but not "(50 g) sugar"
_JOINS_ON = re.compile(r'(?:or|and|plus|או|oder|und|ou|et)\s+(?=\S)')
# After a comma: only what is said of an ingredient. "2 eggs," may be a list's, and "dried figs" the next of it.
_SAID_OF = re.compile(
    r'(?:(?:cut|sliced|chopped) (?:in|into)\b.*|at room temperature\b.*|to taste|for \w+ing\b.*|such as .*'
    r'|preferably .*|(?:\w+ly )?(?!\w*seed\b)\w{3,}ed(?:(?:,| and|, and| then) (?:\w+ly )?(?!\w*seed\b)\w{3,}ed)*)'
)


def joined(lines: Sequence[str]) -> list[tuple[str, bool]]:
    """The lines of one group, each that goes on in the next made whole, and whether it was and should be checked."""
    found: list[tuple[str, bool]] = []
    for line in lines:
        text = line.strip()
        if not found or not text or not _belongs(found[-1][0].strip(), text):
            found.append((line, False))
            continue
        before = found[-1][0].strip()
        whole = before + ('' if _HYPHEN.search(before) else ' ') + text
        found[-1] = (whole, found[-1][1] or _is_doubtful(whole, text))
    return found


def _belongs(before: str, text: str) -> bool:
    if not before:
        return False
    if before.count('(') > before.count(')'):  # and it closes here
        return ')' in text.split('(')[0]
    if _GOES_ON.search(before) or _HYPHEN.search(before) or _BRACKET_ALONE.match(text) or _JOINS_ON.match(text):
        return True
    return before.endswith(',') and _SAID_OF.fullmatch(text.rstrip('.,')) is not None


def _is_doubtful(whole: str, text: str) -> bool:
    """Whether a joined line has a second amount, or our parser reads none in it."""
    line = draft_line(whole, None)
    second = leading_amount(_JOINS_ON.sub('', text, count=1)) is not None
    return second or line['status'] != 'parsed' or line['quantity'] is None
