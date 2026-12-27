"""Suggesting which ingredient lines each imported step uses, from the step's text (#46): for the cook to confirm.

A suggestion is only ever offered, never saved on its own, and it claims no more than the text says (rule 7):

- **Names.** A line is named by its parsed name, or its matched ingredient's name, an alias or its stored plural
  (#124) (*high*), compared as ingredient matching folds names (`ingredient_matching.fold`: case, punctuation,
  accents, and the last word's plural or singular; a Hebrew plural folded by the regular rules is only *medium*,
  as in matching, #179). Less surely (*medium*) by that name without harmless modifiers
  ("finely chopped walnuts" as "walnuts"), or by its last word alone ("caster sugar" as "sugar"), unless that word
  names something a recipe makes ("soy sauce" is never "the sauce"), and only right after a determiner, a linking
  word, an amount, a harmless modifier, or the sentence's first word: "lemon juice" is not the orange juice, "cocoa
  powder" not the baking powder. At each place in the text the longest name wins, so "brown sugar" is not also "sugar".
- **Ambiguous names offer choices.** A name two or more lines answer to ("sugar" beside brown and white sugar, or
  the cake's sugar and the icing's) is offered as a choice between them, *low*: the cook picks one or none. More
  than `MAX_CHOICES` lines is no suggestion at all.
- **Not every mention is an input.** A name that starts a sentence, or is followed by "the", "a" or "your" with no
  determiner before it, reads as a verb ("Butter and flour a tin", "cream the butter", but not "add the eggs a
  little at a time"); one followed by a word for something made from it reads
  as that thing ("the egg mixture", "the egg wash"). Neither is suggested.
- **Portions.** A fraction is suggested only when it stands right before the name, at most with harmless
  modifiers between: "half the butter", "a third of the melted butter", "¼ of the sugar". "The remaining butter",
  "the other half of the butter", an amount ("2 tbsp of the butter") or a line named twice in the step ("half the
  butter … then the rest", also through a name it shares) suggest the line with no portion: the whole, or
  whatever is left.
- **Hebrew prefixes** (#484). A word with "and", "the" and the like written onto it (והקקאו, "and the cocoa") is read
  whole first, then without the prefix; a ה is its "the". A Hebrew name's noun is its first word (שמנת מתוקה, a
  cream), so that is the word that names it less surely.

**Order.** Words alone cannot say which of two sugars a step takes, or which step made "the egg mixture": the
order rules (`step_order`, #484) settle that afterwards, from the recipe's order, and say why of each suggestion.

Pure and bounded: one pass over each step's words, looking up only names that start with the word at hand; a
fraction is looked for in at most `_PORTION_WINDOW` characters before a name.
"""

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from recipeasy.domain import step_order
from recipeasy.domain.draft import MAX_CHOICES, MAX_NAME, MAX_SUGGESTIONS
from recipeasy.domain.ingredient_matching import (
    HARMLESS_MODIFIERS,
    PREPARATION_WORDS,
    CatalogueEntry,
    fold,
    hebrew_forms,
    hebrew_unprefixed,
    name_forms,
)

HIGH, MEDIUM, LOW = 'high', 'medium', 'low'
_RANK = {HIGH: 2, MEDIUM: 1, LOW: 0}

# A name of more words than this is never looked for: names in a step are short ("self-raising flour").
MAX_NAME_WORDS = 8
# Words for something a recipe makes. Right after a name, they make the name describe it ("the egg mixture"); as
# a name's last word, they never name the line alone ("soy sauce" is not "the sauce").
MADE_WORDS = frozenset(
    'mixture mix batter dough filling sauce wash glaze syrup paste crust base topping layer liquid water juices '
    'dressing marinade pan tin bowl dish'.split()
)
# Right after a name with no determiner before it, these make it a verb: "cream the butter", "flour a surface" (but
# not "add the eggs a little at a time").
_OBJECT_WORDS = frozenset('the a an your'.split())
_DETERMINERS = frozenset(
    'the a an your this that these those its their some any all both each more extra remaining reserved rest '
    'leftover other'.split()
)
# Words that may stand right before a name taken less surely (by its last word, or without its modifiers), so that
# "the flour" is the self-raising flour but "lemon juice" is not the orange juice: determiners, linking words,
# amounts and units. Any other word before it may make it another thing ("cocoa powder", "caster sugar").
_LEAD_WORDS = _DETERMINERS | frozenset(
    'of in into with and or to then over onto on plus from by for at as '
    'g kg mg ml l cl dl tsp tbsp t cup cups oz lb lbs teaspoon teaspoons tablespoon tablespoons pinch dash'.split()
)
# Before a fraction, these make it what is left ("the other half"): the whole of what remains, no portion.
_REMAINDER_WORDS = frozenset('other remaining second last final rest'.split())
_SENTENCE_ENDS = frozenset('.!?\n')  # not ':' or ';': "For the topping: butter, …"
# Characters a word is made of, as `fold` keeps them: letters, digits and marks; apostrophes join and fold drops.
_WORD = re.compile(r"(?:[^\W_]|[̀-֑ͯ-ׇ᪰-᫿᷀-᷿⃐-⃿︠-︯]|['’ʼ׳״])+")

_FRACTIONS = {
    'half': '½',
    'a third': '⅓',
    'one third': '⅓',
    'two thirds': '⅔',
    'a quarter': '¼',
    'one quarter': '¼',
    'a fourth': '¼',
    'three quarters': '¾',
    'three fourths': '¾',
    '½': '½',
    '⅓': '⅓',
    '⅔': '⅔',
    '¼': '¼',
    '¾': '¾',
    '1/2': '½',
    '1/3': '⅓',
    '2/3': '⅔',
    '1/4': '¼',
    '3/4': '¾',
}
_MODIFIER_RUN = r'(?:(?:{})\s+)*'.format('|'.join(sorted(HARMLESS_MODIFIERS)))
# "half the", "half of", "half of the"; every other fraction needs "of" ("a third of the butter"). Read at the end
# of the text before a name, so only a fraction standing right before it counts.
# Matched against the text lowercased, the fraction slash read as "/", and case-sensitively: a case-insensitive match
# would also take look-alikes ("ſ" folds to "s") that are no fraction the text clearly says. A word fraction may be
# hyphenated ("two-thirds").
_PORTION = re.compile(
    r'(?<![\w/])(?:(?P<half>half)\s+(?:of\s+(?:(?:the|your)\s+)?|(?:the|your)\s+)'
    r'|(?P<fraction>{})\s+of\s+(?:(?:the|your)\s+)?){}$'.format(
        '|'.join(
            re.escape(f).replace(r'\ ', r'[\s-]+') for f in sorted(_FRACTIONS, key=len, reverse=True) if f != 'half'
        ),
        _MODIFIER_RUN,
    )
)
_LAST_WORD = re.compile(r'(\S+)\s*$')
_PORTION_WINDOW = 120


@dataclass(frozen=True)
class Suggestion:
    """A line (or lines to choose between) a step's text seems to use, by index into the draft's lines.

    `mention` is the step's text that named it; `portion` a fraction the text says (`'½'`), else None (the whole,
    or whatever is left); `confidence` is high, medium, or low for a choice between lines.
    """

    lines: tuple[int, ...]
    mention: str
    portion: str | None
    confidence: str


@dataclass(frozen=True)
class _Token:
    word: str  # folded
    start: int
    end: int
    sentence_start: bool
    gap_after: str  # the text up to the next word


def _tokens(text: str) -> list[_Token]:
    """The text's words, folded as names are, with where each is and what separates it from the next."""
    raw = [(m.start(), m.end()) for m in _WORD.finditer(text)]
    tokens: list[_Token] = []
    previous_end = 0
    for n, (start, end) in enumerate(raw):
        gap_before = text[previous_end:start]
        sentence_start = n == 0 or any(ch in _SENTENCE_ENDS for ch in gap_before)
        gap_after = text[end : raw[n + 1][0]] if n + 1 < len(raw) else text[end:]
        words = fold(text[start:end]).split()  # "½" folds to "1 2": its parts share its place
        for k, word in enumerate(words):
            last = k == len(words) - 1
            tokens.append(_Token(word, start, end, sentence_start and k == 0, gap_after if last else ''))
        previous_end = end
    return tokens


def _joined(gap: str) -> bool:
    """Whether two words are side by side: only spaces or a hyphen between them."""
    return gap.strip(' \t-') == '' and '\n' not in gap


class StepInputSuggester:
    """A draft's lines prepared for finding their names in step text: built once per draft."""

    def __init__(self, lines: Sequence[dict[str, Any]], catalogue: Iterable[CatalogueEntry]) -> None:
        wanted = {line.get('ingredient_id') for line in lines} - {None}
        entries = {entry.ingredient_id: entry for entry in catalogue if entry.ingredient_id in wanted}
        # Each name's folded words, and the lines it names with how surely.
        self._names: dict[tuple[str, ...], dict[int, str]] = {}
        self._lengths: dict[str, set[int]] = {}  # first word -> the lengths of names starting with it
        for index, line in enumerate(lines):
            if line.get('status') == 'unparsed':
                continue
            names = [line.get('name')]
            ingredient_id = line.get('ingredient_id')
            entry = entries.get(ingredient_id) if isinstance(ingredient_id, str) else None
            if entry is not None:
                # A stored plural ("loaves of bread") is a name the cook may write, as ingredient matching reads it.
                names += [entry.name, *entry.aliases, *((entry.plural_name,) if entry.plural_name else ())]
            for name in names:
                if name and len(name) <= MAX_NAME:
                    self._add_name(index, fold(name))

    def _add_name(self, index: int, folded: str) -> None:
        words = folded.split()
        if not words:
            return
        self._add(index, folded, HIGH)
        without_preparation = ' '.join(w for w in words if w not in PREPARATION_WORDS)
        without_modifiers = ' '.join(w for w in words if w not in HARMLESS_MODIFIERS)
        for shorter in (without_preparation, without_modifiers):
            if shorter and shorter != folded:
                self._add(index, shorter, MEDIUM)
        # The noun of a name, alone and less surely: its last word in English ("caster sugar" as "sugar"), its first
        # in Hebrew, which puts the noun first (שמנת מתוקה, a cream, as שמנת; #484).
        head = words[0] if _is_hebrew(words[0]) else words[-1]
        if len(words) > 1 and len(head) >= 3 and not head.isdigit() and head not in MADE_WORDS:
            self._add(index, head, MEDIUM)

    def _add(self, index: int, folded: str, confidence: str) -> None:
        # A Hebrew plural folded by rule is only medium (#179): the cook checks.
        forms = [(form, confidence) for form in name_forms(folded)]
        forms += [(form, MEDIUM if confidence == HIGH else confidence) for form in hebrew_forms(folded)]
        for form, confidence in forms:
            key = tuple(form.split())
            if len(key) > MAX_NAME_WORDS:
                continue
            found = self._names.setdefault(key, {})
            if index not in found or _RANK[confidence] > _RANK[found[index]]:
                found[index] = confidence
            self._lengths.setdefault(key[0], set()).add(len(key))

    def _lookup(self, tokens: list[_Token], at: int) -> tuple[int, dict[int, str], bool] | None:
        """The longest name starting at word `at` (side by side words only), with the lines it names, and whether a
        Hebrew "the" was written onto its first word (#484): a word is read whole first, then without its prefix."""
        hit = self._lookup_as(tokens, at, tokens[at].word)
        if hit is not None:
            return (*hit, False)
        for prefix, bare in hebrew_unprefixed(tokens[at].word):
            hit = self._lookup_as(tokens, at, bare)
            if hit is not None:
                return (*hit, 'ה' in prefix)
        return None

    def _lookup_as(self, tokens: list[_Token], at: int, first: str) -> tuple[int, dict[int, str]] | None:
        """As `_lookup`, the first word read as `first`."""
        lengths = set(self._lengths.get(first, ()))
        for form in (name_forms(first) | hebrew_forms(first)) - {first}:
            if 1 in self._lengths.get(form, ()):
                lengths.add(1)
        for length in sorted(lengths, reverse=True):
            end = at + length
            if end > len(tokens) or not all(_joined(tokens[k].gap_after) for k in range(at, end - 1)):
                continue
            words = (first, *(token.word for token in tokens[at + 1 : end]))
            found: dict[int, str] | None = None
            for last in name_forms(words[-1]):
                found = self._names.get((*words[:-1], last))
                if found:
                    break
            found = dict(found or {})
            # The word's Hebrew singular, only medium (#179); a line it names beside another is a choice.
            for last in hebrew_forms(words[-1]):
                for index, level in self._names.get((*words[:-1], last), {}).items():
                    found.setdefault(index, MEDIUM if level == HIGH else level)
            if found:
                return length, found
        return None

    def suggest(self, text: str) -> list[Suggestion]:
        """The lines `text` seems to use, in the order it first names them (see the module's docstring)."""
        tokens = _tokens(text)
        mentions: dict[tuple[int, ...], list[tuple[str, str | None, str]]] = {}
        at = 0
        while at < len(tokens) and len(mentions) < MAX_SUGGESTIONS:
            hit = self._lookup(tokens, at)
            if hit is None:
                at += 1
                continue
            length, found, the = hit
            first, last = tokens[at], tokens[at + length - 1]
            previous = tokens[at - 1] if at > 0 and _joined(tokens[at - 1].gap_after) else None
            at += length
            following = tokens[at].word if at < len(tokens) and _joined(last.gap_after) else None
            # Not "lightly flour a surface"; a Hebrew ה written onto the name is its "the" (החמאה, "the butter").
            led = the or (previous is not None and previous.word in _DETERMINERS)
            if first.sentence_start or following in MADE_WORDS or (following in _OBJECT_WORDS and not led):
                continue
            # A name taken less surely, right after a word that may make it something else: "lemon juice" is not
            # the orange juice, "cocoa powder" not the baking powder.
            unsure = any(level != HIGH for level in found.values())
            if (
                unsure
                and not the
                and previous is not None
                and not previous.sentence_start
                and not _leads(previous.word)
            ):
                continue
            if len(found) > MAX_CHOICES:
                continue
            lines = tuple(sorted(found))
            confidence = found[lines[0]] if len(lines) == 1 else LOW
            mention = text[first.start : last.end][:MAX_NAME]
            mentions.setdefault(lines, []).append((mention, _portion(text, first.start), confidence))
        # A line named more than once in the step, alone or among choices, is used whole: half now, the rest later.
        named = Counter(index for lines, said in mentions.items() for index in lines for _ in said)
        return [
            Suggestion(
                lines,
                said[0][0],
                said[0][1] if all(named[index] == 1 for index in lines) else None,
                said[0][2],
            )
            for lines, said in mentions.items()
        ]


def _is_hebrew(word: str) -> bool:
    return '\u05d0' <= word[:1] <= '\u05ea'


def _leads(word: str) -> bool:
    """Whether `word` may stand right before a name taken less surely (see `_LEAD_WORDS`)."""
    return word in _LEAD_WORDS or word in HARMLESS_MODIFIERS or word.isdigit()


def _portion(text: str, start: int) -> str | None:
    """The fraction that stands right before a name starting at `start`, if the text clearly says one."""
    before = text[max(0, start - _PORTION_WINDOW) : start].lower().replace('⁄', '/')
    match = _PORTION.search(before)
    if match is None:
        return None
    previous = _LAST_WORD.search(before[: match.start()])
    if previous and (previous.group(1).lower() in _REMAINDER_WORDS or previous.group(1)[-1:].isdigit()):
        return None  # "the other half of", "1 ½ of": not a share of the whole
    return '½' if match.group('half') else _FRACTIONS.get(re.sub(r'[\s-]+', ' ', match.group('fraction')))


def suggest_step_inputs(draft: dict[str, Any], catalogue: Iterable[CatalogueEntry]) -> dict[str, Any]:
    """Fill in every step's suggestions afresh: the lines its text names, settled by the recipe's order with the
    earlier steps it seems to use (`step_order`, #484); return the draft."""
    suggester = StepInputSuggester(draft.get('lines', []), catalogue)
    for step in draft.get('steps', []):
        step['suggested_inputs'] = [
            {
                'lines': list(s.lines),
                'steps': [],
                'mention': s.mention,
                'portion': s.portion,
                'confidence': s.confidence,
                'reason': None,
            }
            for s in suggester.suggest(step.get('text') or '')
        ]
    return step_order.order_suggestions(draft)
