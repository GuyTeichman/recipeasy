"""Matching a parsed ingredient name to the catalogue (#43): a match only where the catalogue supports it.

A name is compared with every ingredient's name and aliases in tiers, and the first tier that finds anything
decides:

1. **Exact**, by name key (case, spacing, invisible characters): *high*.
2. **Spelling**, the same name once folded: accents and other marks dropped, apostrophes removed, any other
   punctuation read as a space, and the last word's plural or singular taken as the same word (eggs and egg,
   tomatoes, raspberries, bay leaves; by English rules, applied to both sides): *high*.
3. **Harmless modifiers** dropped from the name (never from the catalogue), first the preparation words
   ("chopped", "softened"), then the quality and size words ("fresh", "large"): *medium*, for the cook to check.
   A word that can name a different ingredient (unsalted, ground, dried, whole, toasted) is never dropped: the
   catalogue says, by an alias or a name of its own, whether it matters.

A tier that finds two or more ingredients matches none of them: they are offered as candidates instead. Below
the tiers, ingredients whose names are merely similar (trigram Dice score at least 0.4) are offered as
candidates with their score, best first: a suggestion, never a match. An unmatched name also proposes the name a
new ingredient would get, for the cook to accept or change; nothing is ever created here.

Pure: the catalogue comes in as entries, and nothing here touches the database.
"""

import unicodedata
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from recipeasy.domain.ingredient_parser import Confidence
from recipeasy.domain.names import name_key

# As long as a draft's name may be; anything longer is not a name and is not read at all.
MAX_NAME = 200
MAX_CANDIDATES = 5
MIN_SCORE = 0.4

# Words saying how an ingredient was prepared, not which one it is. Dropped first, so "chopped fresh thyme"
# still finds "Fresh thyme" before "Thyme".
PREPARATION_WORDS = frozenset(
    'chopped diced minced sliced grated melted softened sifted beaten cubed halved quartered peeled pitted '
    'cooled finely roughly coarsely thinly lightly firmly loosely packed freshly'.split()
)
# Words saying how good or how big it is. Dropped only after the preparation words.
QUALITY_WORDS = frozenset('fresh ripe large small medium jumbo'.split())
_MODIFIERS = PREPARATION_WORDS | QUALITY_WORDS

# Removed rather than read as a space, so "confectioners' sugar" is "confectioners sugar". Hebrew's geresh and
# gershayim are its apostrophe and quotation mark.
_APOSTROPHES = frozenset('\'’ʼ׳״"')
_LEVELS = (Confidence.HIGH, Confidence.MEDIUM, Confidence.LOW)


@dataclass(frozen=True)
class CatalogueEntry:
    """What matching reads of a catalogue ingredient: its id, name and aliases."""

    ingredient_id: str
    name: str
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class Candidate:
    """An ingredient offered for a name it did not match: its id, and how alike the names are (0 to 1)."""

    ingredient_id: str
    score: float


@dataclass(frozen=True)
class IngredientMatch:
    """The result of matching one name.

    `ingredient_id` is set only for a match (high or medium); otherwise the confidence is low, `candidates` holds
    the ingredients to offer and `new_ingredient_name` the name to propose for a new one (None for a blank
    name, or when existing ingredients tie for it).
    """

    ingredient_id: str | None
    confidence: Confidence
    candidates: tuple[Candidate, ...]
    new_ingredient_name: str | None


_NOTHING = IngredientMatch(None, Confidence.LOW, (), None)


def fold(name: str) -> str:
    """A name as spelling-insensitive matching compares it: name key, marks dropped, punctuation as spaces."""
    out = []
    for ch in unicodedata.normalize('NFKD', name_key(name)):
        kind = unicodedata.category(ch)[0]
        if kind in 'LN':
            out.append(ch)
        elif kind != 'M' and ch not in _APOSTROPHES:
            out.append(' ')
    return ' '.join(''.join(out).split())


def _singulars(word: str) -> list[str]:
    """The singular forms an English plural `word` may have (none if it does not look like one)."""
    if len(word) <= 3 or not word.endswith('s') or word.endswith(('ss', 'us', 'is')):
        return []
    forms = [word[:-1]]  # eggs, cherries -> cherrie (harmless)
    if word.endswith('es') and word[:-2].endswith(('s', 'x', 'z', 'ch', 'sh', 'o')):
        forms.append(word[:-2])  # tomatoes, peaches, boxes
    if word.endswith('ies') and len(word) > 4:
        forms.append(word[:-3] + 'y')  # raspberries
    if word.endswith('ves'):
        forms.append(word[:-3] + 'f')  # leaves, halves, loaves
    return forms


def _forms(folded: str) -> set[str]:
    """A folded name and the forms of it with its last word made singular."""
    head, _, last = folded.rpartition(' ')
    prefix = f'{head} ' if head else ''
    return {folded} | {prefix + form for form in _singulars(last)}


def _trigrams(folded: str) -> frozenset[str]:
    """Each word padded as `"  word "`, cut into three-letter windows (a word of n letters gives n + 1)."""
    grams = set()
    for word in folded.split():
        padded = f'  {word} '
        grams.update(padded[i : i + 3] for i in range(len(padded) - 2))
    return frozenset(grams)


class IngredientIndex:
    """The catalogue prepared for matching many names: built once per draft."""

    def __init__(self, entries: Iterable[CatalogueEntry]) -> None:
        self._sort_key: dict[str, str] = {}
        self._exact: dict[str, str] = {}
        self._folded: dict[str, set[str]] = {}
        # Every name and alias's trigrams, by position: which ingredient, how many trigrams; and for each
        # trigram the positions holding it, so scoring a name only visits the names sharing one with it.
        self._keys: list[tuple[str, int]] = []
        self._postings: dict[str, list[int]] = {}
        for entry in entries:
            self._sort_key[entry.ingredient_id] = name_key(entry.name)
            for name in (entry.name, *entry.aliases):
                key = name_key(name)
                if not key:
                    continue
                self._exact.setdefault(key, entry.ingredient_id)
                folded = fold(name)
                for form in _forms(folded):
                    self._folded.setdefault(form, set()).add(entry.ingredient_id)
                if grams := _trigrams(folded):
                    for gram in grams:
                        self._postings.setdefault(gram, []).append(len(self._keys))
                    self._keys.append((entry.ingredient_id, len(grams)))

    def match(self, name: str) -> IngredientMatch:
        """Match one parsed ingredient name to the catalogue (see the module's docstring for the rules)."""
        if len(name) > MAX_NAME:
            return _NOTHING
        key = name_key(name)
        folded = fold(name)
        if not folded:
            return _NOTHING
        if key in self._exact:
            return IngredientMatch(self._exact[key], Confidence.HIGH, (), None)
        words = folded.split()
        tries = [
            (folded, Confidence.HIGH),
            (' '.join(w for w in words if w not in PREPARATION_WORDS), Confidence.MEDIUM),
            (' '.join(w for w in words if w not in _MODIFIERS), Confidence.MEDIUM),
        ]
        tried = set()
        for attempt, confidence in tries:
            if not attempt or attempt in tried:
                continue
            tried.add(attempt)
            found = set().union(*(self._folded.get(form, ()) for form in _forms(attempt)))
            if len(found) == 1:
                return IngredientMatch(found.pop(), confidence, (), None)
            if found:
                tied = tuple(Candidate(i, 1.0) for i in sorted(found, key=self._order))
                return IngredientMatch(None, Confidence.LOW, tied[:MAX_CANDIDATES], None)
        plain = tries[2][0] or folded
        return IngredientMatch(None, Confidence.LOW, self._similar(plain), _proposed_name(name))

    def _order(self, ingredient_id: str) -> tuple[str, str]:
        return self._sort_key[ingredient_id], ingredient_id

    def _similar(self, folded: str) -> tuple[Candidate, ...]:
        """The ingredients whose name or an alias scores at least MIN_SCORE against `folded`, best first."""
        query = _trigrams(folded)
        shared = Counter()
        for gram in query:
            shared.update(self._postings.get(gram, ()))
        best: dict[str, float] = {}
        total = len(query)
        for position, count in shared.items():
            ingredient_id, size = self._keys[position]
            score = 2 * count / (total + size)
            if score >= MIN_SCORE and score > best.get(ingredient_id, 0):
                best[ingredient_id] = score
        ranked = sorted(best.items(), key=lambda item: (-item[1], self._order(item[0])))
        return tuple(Candidate(i, round(score, 2)) for i, score in ranked[:MAX_CANDIDATES])


def _proposed_name(name: str) -> str | None:
    """The name a new ingredient would get: the name as written, without harmless modifiers, capitalised."""
    words = name.split()
    kept = [word for word in words if fold(word) not in _MODIFIERS] or words
    proposal = ' '.join(kept).strip(' ,.;:-')
    return proposal[:1].upper() + proposal[1:] if proposal else None


def match_draft(draft: dict[str, Any], index: IngredientIndex) -> dict[str, Any]:
    """Match every parsed line of a draft that names an ingredient and has none chosen yet; return the draft.

    A match sets the line's `ingredient_id`, its confidence (`ingredient`, no surer than the line's `name`) and
    clears its candidates; no match leaves the id unset, low, with candidates and a proposed new name. Unparsed
    lines, sub-recipe lines and lines with an ingredient already chosen are left as they are.
    """
    for line in draft.get('lines', []):
        name = line.get('name')
        if line.get('status') == 'unparsed' or not name or line.get('ingredient_id') or line.get('sub_recipe_id'):
            continue
        result = index.match(name)
        confidence = line.setdefault('confidence', {})
        level = max(result.confidence, Confidence(confidence.get('name', 'high')), key=_LEVELS.index)
        line['ingredient_id'] = result.ingredient_id
        line['candidates'] = [{'ingredient_id': c.ingredient_id, 'score': c.score} for c in result.candidates]
        line['new_ingredient_name'] = result.new_ingredient_name
        if level is Confidence.HIGH:
            confidence.pop('ingredient', None)
        else:
            confidence['ingredient'] = level.value
    return draft
