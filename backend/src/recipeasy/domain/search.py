"""Full-text search (#36): the text a resolved recipe indexes, and the query built from what the cook types.

Indexed text and queries are normalised the same way, here in Python, before SQLite's FTS5 sees them
(its `unicode61` tokenizer then splits words): casefold, decompose (NFKD), drop every mark (accents,
Hebrew niqqud and cantillation) and invisible format character, recompose (NFKC). So "creme" finds
"Crème brûlée", and a vowel-pointed Hebrew word finds the plain spelling. Marks must go before the
tokenizer sees them: it treats a mark as a word break, so a pointed word would be split in two.

What the cook types never reaches FTS5's query syntax as is: it is cut into words exactly where the
tokenizer cuts them, and each word is quoted and given a `*` (a prefix match: "choc" finds
"Chocolate"). Quotes, brackets, `-`, `NEAR(` and the like are not word characters, so they cannot
form an operator or a syntax error. Every word must match (FTS5's implicit AND).

Each row (built in `domain.resolved`) indexes five columns, weighted when ranking: its title, aliases (#268) and
variant name, its manual tags, its ingredients (through every sub-recipe: their titles, aliases and the
names of the variants used, and each ingredient's name and aliases, so "hazelnut" finds a layer cake whose
filling has hazelnuts), its description and notes, and its own steps. Steps, notes and tags of a sub-recipe stay with
the sub-recipe's own row.

Known limit: a Hebrew prefix joined to a word (ו, ה, ב, ל) is not split off, so "קמח" does not find
"והקמח" (decision 3 of the search plan).
"""

import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass

__all__ = ['COLUMN_WEIGHTS', 'SearchText', 'joined', 'match_expression', 'matched_alias', 'normalise', 'terms']

COLUMN_WEIGHTS = (10.0, 5.0, 3.0, 1.0, 1.0)
"""bm25 weights of the indexed columns, in `SearchText`'s order: they tilt ranking towards the title."""


@dataclass(frozen=True)
class SearchText:
    """What one resolved recipe indexes, normalised, one column per field (pieces joined by newlines)."""

    title: str
    tags: str
    ingredients: str
    notes: str
    steps: str


def normalise(text: str) -> str:
    """Casefold, then drop every mark and format character: the form both indexed text and queries take."""
    # Casefold first: folding İ gives i plus a combining dot, which must go with the other marks.
    decomposed = unicodedata.normalize('NFKD', text.casefold())
    kept = ''.join(ch for ch in decomposed if not unicodedata.category(ch).startswith('M'))
    kept = ''.join(ch for ch in kept if unicodedata.category(ch) != 'Cf')  # soft hyphen, zero-width space, …
    return unicodedata.normalize('NFKC', kept)


def _word_character(ch: str) -> bool:
    # unicode61's default token characters: letters, numbers and private-use (categories L*, N*, Co).
    category = unicodedata.category(ch)
    return category[0] in 'LN' or category == 'Co'


def terms(query: str) -> list[str]:
    """The words of `query`, normalised and cut where the index cuts words; empty when it has none."""
    text = normalise(query)
    return ''.join(ch if _word_character(ch) else ' ' for ch in text).split()


def match_expression(query: str) -> str | None:
    """The FTS5 query for what the cook typed: every word quoted, as a prefix; None when it holds no word."""
    words = terms(query)
    # A word holds only letters and digits, never a quote, so quoting it is enough to keep it a plain word.
    return ' '.join(f'"{word}"*' for word in words) or None


def joined(pieces: Iterable[str | None]) -> str:
    """The pieces given (blank ones left out), each normalised, one per line: one indexed column."""
    return '\n'.join(normalise(piece) for piece in pieces if piece)


def matched_alias(query: str, names: Iterable[str | None], aliases: Iterable[str]) -> str | None:
    """The first alias holding a word of `query` (as a prefix) that none of `names` (title, variant name) holds.

    What a search result shows to say why it was found (#268): "wacky" finds Vegan chocolate cake by its alias
    Wacky cake. None when the names hold every word, or no alias holds the others.
    """
    wanted = terms(query)
    named = [word for name in names if name for word in terms(name)]
    missing = [term for term in wanted if not any(word.startswith(term) for word in named)]
    for alias in aliases:
        held = terms(alias)
        if any(word.startswith(term) for term in missing for word in held):
            return alias
    return None
