"""Matching a parsed ingredient name to the catalogue (#43): a match only where the catalogue supports it.

A name is compared with every ingredient's name and aliases in tiers, and the first tier that finds anything
decides:

1. **Exact**, by name key (case, spacing, invisible characters), against each name, alias and stored plural
   (#124): *high*.
2. **Spelling**, the same name once folded: apostrophes removed, any other punctuation read as a space, and the
   last word's plural or singular taken as the same word (eggs and egg, tomatoes, raspberries, bay leaves; by
   English rules of `inflection.singulars`, applied to both sides): *high*. A Hebrew last word's regular ים and
   ות endings (`inflection.hebrew_singulars`, #179), on either side, match only *medium*: a rule that blunt can
   make an irregular plural another word, so the cook checks. A Hebrew name a fold joins to an ingredient other
   than the one its spelling finds is matched to neither, even when it is that one's name exactly (rule 7).
3. **Accents**, the same once accents and other marks are dropped too: *medium* ("rose" may not be "Rosé").
4. **Harmless modifiers** dropped from the name (never from the catalogue), first the preparation words
   ("chopped", "softened"), then the ripeness and size words ("ripe", "large"): *medium*, for the cook to check.
   A word that can name a different ingredient (unsalted, ground, minced, dried, whole, toasted, fresh) is never
   dropped: the catalogue says, by an alias or a name of its own, whether it matters.

A tier that finds two or more ingredients matches none of them: they are offered as candidates instead. Below
the tiers, ingredients whose names are merely similar (trigram Dice score at least 0.4) are offered as
candidates with their score, best first: a suggestion, never a match. An unmatched name also proposes the name a
new ingredient would get, for the cook to accept or change; nothing is ever created here. The proposal leaves out how
much the name says (#384): a bracketed amount anywhere, and a leading amount, unit, container or measure word ("heaped
tbsp", "2 x 400 g tins of"). A unit's word with no amount before it is kept, as it may be the food's own ("gram flour",
"pound cake"), but for a spoon's and one in the plural ("Cups butter").

Pure: the catalogue comes in as entries, and nothing here touches the database.
"""

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from recipeasy.domain.draft import MAX_CANDIDATES, MAX_NAME
from recipeasy.domain.inflection import hebrew_singulars, singulars
from recipeasy.domain.ingredient_parser import CONTAINER_WORDS, HEBREW_MEASURE_WORDS, NOT_UNITS, Confidence
from recipeasy.domain.names import fold, name_key
from recipeasy.domain.ranges import UNLISTED_ALIASES
from recipeasy.domain.units import Dimension, Unit, UnitError, get_unit

MIN_SCORE = 0.4

# Words saying how an ingredient was prepared, not which one it is. Dropped first, so "chopped ripe tomatoes"
# would still find "Ripe tomatoes" before "Tomato". Not "minced" (British for ground: minced beef), nor
# "ground", "dried", "crushed" or "toasted", each of which can name another product.
PREPARATION_WORDS = frozenset(
    'chopped diced sliced grated melted softened sifted beaten cubed halved quartered peeled pitted '
    'cooled finely roughly coarsely thinly lightly firmly loosely packed freshly'.split()
)
# Words saying how ripe or how big it is. Dropped only after the preparation words. Not "fresh" (fresh pasta,
# fresh yeast are other products) nor "medium" (medium-dry sherry).
QUALITY_WORDS = frozenset('ripe large small jumbo'.split())
HARMLESS_MODIFIERS = PREPARATION_WORDS | QUALITY_WORDS

_LEVELS = (Confidence.HIGH, Confidence.MEDIUM, Confidence.LOW)


@dataclass(frozen=True)
class CatalogueEntry:
    """What matching reads of a catalogue ingredient: its id, name, aliases and stored plural (#124)."""

    ingredient_id: str
    name: str
    aliases: tuple[str, ...] = ()
    plural_name: str | None = None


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


def name_forms(folded: str) -> set[str]:
    """A folded name and the forms of it with its last word made singular by English rules."""
    head, _, last = folded.rpartition(' ')
    prefix = f'{head} ' if head else ''
    return {folded} | {prefix + form for form in singulars(last)}


def hebrew_forms(folded: str) -> set[str]:
    """The forms of a folded name with its last word made singular by the Hebrew rules (#179); often none."""
    head, _, last = folded.rpartition(' ')
    prefix = f'{head} ' if head else ''
    return {prefix + form for form in hebrew_singulars(last)}


# Hebrew writes "and", "the" and a few more onto the word (#484): והקקאו is "and the cocoa". Longest first.
_HEBREW_PREFIXES = ('וה', 'שה', 'מה', 'בה', 'לה', 'כה', 'ו', 'ה')
_HEBREW_LETTER = re.compile('[\u05d0-\u05ea]')


def hebrew_unprefixed(word: str) -> list[tuple[str, str]]:
    """A folded Hebrew word read without the prefix written onto it, as (prefix, word), longest prefix first; empty
    for a word with none, or with fewer than two letters left. A guess: the caller reads the word whole first."""
    return [
        (prefix, word[len(prefix) :])
        for prefix in _HEBREW_PREFIXES
        if word.startswith(prefix) and len(word) - len(prefix) >= 2 and _HEBREW_LETTER.match(word, len(prefix))
    ]


def _trigrams(folded: str) -> frozenset[str]:
    """Each word padded as `"  word "`, cut into three-letter windows (a word of n letters gives n + 1)."""
    grams: set[str] = set()
    for word in folded.split():
        padded = f'  {word} '
        grams.update(padded[i : i + 3] for i in range(len(padded) - 2))
    return frozenset(grams)


class IngredientIndex:
    """The catalogue prepared for matching many names: built once per draft."""

    def __init__(self, entries: Iterable[CatalogueEntry]) -> None:
        self._sort_key: dict[str, str] = {}
        self._exact: dict[str, str] = {}
        self._spelled: dict[str, set[str]] = {}  # punctuation and plurals folded, marks kept
        self._folded: dict[str, set[str]] = {}  # and marks dropped
        self._hebrew: dict[str, set[str]] = {}  # spelled, then the last word's Hebrew plural folded (#179)
        # Every name and alias's trigrams, by position: which ingredient, how many trigrams; and for each
        # trigram the positions holding it, so scoring a name only visits the names sharing one with it.
        self._keys: list[tuple[str, int]] = []
        self._postings: dict[str, list[int]] = {}
        for entry in entries:
            self._sort_key[entry.ingredient_id] = name_key(entry.name)
            # A stored plural ("loaves of bread") is a name the cook may write, as an alias is.
            plural = (entry.plural_name,) if entry.plural_name else ()
            for name in (entry.name, *entry.aliases, *plural):
                key = name_key(name)
                if not key:
                    continue
                self._exact.setdefault(key, entry.ingredient_id)
                spelled = fold(name, marks=True)
                for form in name_forms(spelled):
                    self._spelled.setdefault(form, set()).add(entry.ingredient_id)
                for form in hebrew_forms(spelled):
                    self._hebrew.setdefault(form, set()).add(entry.ingredient_id)
                folded = fold(name)
                for form in name_forms(folded):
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
        if len(folded) > 2 * MAX_NAME or not folded:  # NFKC can make one character many (U+FDFA: 18)
            return _NOTHING
        if key in self._exact:
            exact = self._exact[key]
            # A Hebrew word one ingredient names and another folds to (זיתים, and זית) is neither (#179).
            found = {exact} | self._hebrew_links(fold(name, marks=True))
            if len(found) > 1:
                return self._tie(found)
            return IngredientMatch(exact, Confidence.HIGH, (), None)
        words = folded.split()
        # Accents are kept for a high match: "rose" is not "Rosé" unless the cook says so.
        tries = [
            (fold(name, marks=True), Confidence.HIGH, self._spelled),
            (folded, Confidence.MEDIUM, self._folded),
            (' '.join(w for w in words if w not in PREPARATION_WORDS), Confidence.MEDIUM, self._folded),
            (' '.join(w for w in words if w not in HARMLESS_MODIFIERS), Confidence.MEDIUM, self._folded),
        ]
        tried: set[tuple[str, Confidence]] = set()
        for attempt, confidence, forms in tries:
            if not attempt or (attempt, confidence) in tried:
                continue
            tried.add((attempt, confidence))
            found = set[str]().union(*(forms.get(form, ()) for form in name_forms(attempt)))
            if forms is self._spelled and (links := self._hebrew_links(attempt) - found):
                # Joined by a Hebrew fold: medium alone, and no match beside another the spelling finds.
                if found or len(links) > 1:
                    return self._tie(found | links)
                return IngredientMatch(links.pop(), Confidence.MEDIUM, (), None)
            if len(found) == 1:
                return IngredientMatch(found.pop(), confidence, (), None)
            if found:
                tied = tuple(Candidate(i, 1.0) for i in sorted(found, key=self._order))
                return IngredientMatch(None, Confidence.LOW, tied[:MAX_CANDIDATES], None)
        plain = tries[3][0] or folded
        return IngredientMatch(None, Confidence.LOW, self._similar(plain), _proposed_name(name))

    def _hebrew_links(self, spelled: str) -> set[str]:
        """The ingredients a Hebrew plural fold joins a spelled name to, either way round (#179)."""
        mine = hebrew_forms(spelled)
        theirs = set[str]().union(*(self._hebrew.get(form, ()) for form in mine | name_forms(spelled)))
        return theirs.union(*(self._spelled.get(form, ()) for form in mine))

    def _tie(self, found: set[str]) -> IngredientMatch:
        """No match, the ingredients found offered as candidates instead."""
        tied = tuple(Candidate(i, 1.0) for i in sorted(found, key=self._order))
        return IngredientMatch(None, Confidence.LOW, tied[:MAX_CANDIDATES], None)

    def _order(self, ingredient_id: str) -> tuple[str, str]:
        return self._sort_key[ingredient_id], ingredient_id

    def _similar(self, folded: str) -> tuple[Candidate, ...]:
        """The ingredients whose name or an alias scores at least MIN_SCORE against `folded`, best first."""
        query = _trigrams(folded)
        shared = Counter[int]()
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


# How much a name may still say, left by a line the parser could not read whole (#384). A bracket holding a number.
_BRACKETED_AMOUNT = re.compile(r'\([^()]*\d[^()]*\)|\[[^\[\]]*\d[^\[\]]*\]')
# A number, a range or a count of a size ("2", "1/2", "1½", "2-3", "2x400"), and a unit written onto it ("400g").
_NUMBER = r'(?:\d+(?:[.,/\u2044]\d+)?[\u00bc-\u00be\u2150-\u215e]?|[\u00bc-\u00be\u2150-\u215e])'
_AMOUNT_WORD = re.compile(rf'{_NUMBER}(?:[-\u2013x\u00d7]{_NUMBER})*[x\u00d7]?(?P<unit>[^\W\d_]\S*)?')
# Words before a unit saying how full it is: an amount's only with a number or unit after them ("level best").
_MEASURE_WORDS = frozenset('heaped heaping level rounded scant generous'.split())
_SPOONS = frozenset({'us_tsp', 'us_tbsp', 'il_tsp', 'il_tbsp'})
_UNIT_WORDS = 3  # the longest unit name ("us fl oz")


def _unit_at(words: list[str], start: int) -> tuple[Unit, int] | None:
    """The unit the words from `start` name, longest first, and how many words it takes."""
    for count in range(min(_UNIT_WORDS, len(words) - start), 0, -1):
        typed = ' '.join(words[start : start + count])
        if typed in NOT_UNITS:
            continue
        try:
            return get_unit(UNLISTED_ALIASES.get(typed, typed)), count
        except UnitError:
            continue
    return None


def _is_plural(typed: str) -> bool:
    """Whether a unit's word is in the plural ("cups", "grams", "כוסות"): a measure whose number was lost, where the
    singular may be the food's own word ("cup cakes", "gram flour")."""
    last = typed.split()[-1]
    return (len(last) > 2 and last.endswith('s')) or last.endswith(('ות', 'ים'))


def _is_ratio(word: str) -> bool:
    """Whether a word is a blend's two parts in a hundred ("80/20", "50/50"), the product's, not an amount."""
    parts = re.fullmatch(r'(\d+)/(\d+)', word)
    return parts is not None and int(parts[1]) + int(parts[2]) == 100


def _without_amount(words: list[str], *, counted: bool = False) -> list[str]:
    """The words after the amount a name starts with ("2 x 400 g tins of", "a heaped tbsp"), if it starts with one.

    `counted`: an amount stood before the words, since taken out ("(15-ounce) cans chickpeas").
    """
    plain = [word.lower().strip(',;:') for word in words]
    # What the last word read was: a number, a measure word, a unit, a container.
    cut, position, before = 0, 0, 'number' if counted else None
    while position < len(plain):
        word = plain[position]
        if (amount := _AMOUNT_WORD.fullmatch(word)) is not None:
            if re.match(r'0\d', word) or _is_ratio(word):  # a grade or a blend, no amount: "00 flour", "80/20 beef"
                break
            tail = amount['unit']
            if tail is not None and (tail in NOT_UNITS or _unit_at([tail], 0) is None):
                break
            position, before = position + 1, 'unit' if tail else 'number'
        elif word in ('a', 'an', 'x', '\u00d7'):
            position += 1  # an amount's only with one after it
            continue
        elif word in _MEASURE_WORDS:
            position, before = position + 1, 'measure'
            continue
        elif word in HEBREW_MEASURE_WORDS:  # after the spoon, never a food's: "כף גדושה"
            position += 1
        elif word in ('of', 'של') and before in ('unit', 'container') and cut == position:
            position += 1
        elif word in CONTAINER_WORDS and before in ('number', 'unit'):
            position, before = position + 1, 'container'
        elif (found := _unit_at(plain, position)) is not None:
            unit, count = found
            after = plain[position + count] if position + count < len(plain) else None
            plural = _is_plural(' '.join(plain[position : position + count]))
            measured = unit.dimension is not Dimension.COUNT and (
                before == 'measure' or after in ('of', 'של') or unit.name in _SPOONS or plural
            )
            if before != 'number' and not measured:
                break
            position, before = position + count, 'unit'
        else:
            break
        cut = position
    return words[cut:]


def _proposed_name(name: str) -> str | None:
    """The name a new ingredient would get: the name as written, without how much or harmless modifiers, capitalised."""
    counted = _BRACKETED_AMOUNT.match(name.lstrip()) is not None
    words = _without_amount(_BRACKETED_AMOUNT.sub(' ', name).split(), counted=counted) or name.split()
    kept = [word for word in words if not set(fold(word).split()) <= HARMLESS_MODIFIERS] or words
    proposal = ' '.join(kept).strip(' ,.;:-')
    # A letter can grow when capitalised ("ß" is "SS"): cut back to what a draft's name may hold.
    return (proposal[:1].upper() + proposal[1:])[:MAX_NAME] if proposal else None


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
