"""Did you mean (#392): put a query's typos right from the library's own words, never from a dictionary.

A query word "finds nothing" when no indexed word starts with it (search matches each word as a prefix,
`domain.search.match_expression`). Such a word is replaced by the closest word the library's names hold
(titles, aliases, variant names, manual tags and ingredient names: the index's title, tags and ingredients
columns), by edit distance: single-letter insertions, deletions, substitutions and swaps of two neighbours
(optimal string alignment), in any script. A word is allowed a distance by its length, so a short word,
where one letter makes another word, is never corrected. The nearest wins, then the word more recipes hold,
then the alphabetically first, so the answer never depends on the order the words were read.

Words come normalised (`domain.search.terms`): casefolded, with accents and Hebrew niqqud dropped, so a
suggestion compares and reads in that form. Pure: no database.
"""

from bisect import bisect_left
from collections.abc import Mapping, Sequence

__all__ = ['MAX_CORRECTED', 'allowed_distance', 'edit_distance', 'suggested_terms']

MAX_CORRECTED = 5
"""Most words one query may have corrected; past it the query is not a typo, and the work stays bounded."""


def allowed_distance(word: str) -> int:
    """How many edits may put `word` right: none up to 3 letters or with a digit, 1 up to 5 letters, else 2."""
    if len(word) <= 3 or any(ch.isdigit() for ch in word):
        return 0
    return 1 if len(word) <= 5 else 2


def edit_distance(a: str, b: str, limit: int) -> int:
    """The optimal string alignment distance of `a` and `b`, or `limit + 1` once it is sure to be past `limit`."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    # Rows of the classic table, two back for the swap of neighbours; a row whose smallest entry is past the
    # limit means every later one is too, so stop there.
    before: list[int] | None = None
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            current[j] = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost)
            if before is not None and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                current[j] = min(current[j], before[j - 2] + 1)
        if min(current) > limit:
            return limit + 1
        before, previous = previous, current
    return min(previous[-1], limit + 1)


def _starts_a_word(word: str, known: Sequence[str]) -> bool:
    """Whether some word of `known` (sorted) starts with `word`: what a prefix search would match."""
    at = bisect_left(known, word)
    return at < len(known) and known[at].startswith(word)


def _closest(word: str, names: Mapping[str, int]) -> str | None:
    """The name nearest `word` within its allowed distance (then most held, then first); None when none is."""
    limit = allowed_distance(word)
    if limit == 0:
        return None
    best: tuple[int, int, str] | None = None
    for name, held in names.items():
        distance = edit_distance(word, name, limit)
        if distance > limit:
            continue
        rank = (distance, -held, name)
        if best is None or rank < best:
            best = rank
    return None if best is None else best[2]


def suggested_terms(words: Sequence[str], known: Sequence[str], names: Mapping[str, int]) -> list[str] | None:
    """`words` with each that starts no `known` word replaced by its closest name; None when none or not all can be.

    `known` is every indexed word, sorted; `names` the words of the names, each with how often they hold it (a row
    per column). None too when every word is already known, or more than MAX_CORRECTED would change.
    """
    unknown = [index for index, word in enumerate(words) if not _starts_a_word(word, known)]
    if not unknown or len(unknown) > MAX_CORRECTED:
        return None
    corrected = list(words)
    for index in unknown:
        closest = _closest(words[index], names)
        if closest is None:
            return None
        corrected[index] = closest
    return corrected
