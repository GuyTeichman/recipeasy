"""English plurals of ingredient names, and how a name reads inside an ingredient line (#124).

A count followed directly by the name ("3 large eggs", "2 lemons") takes the plural above 1, the
amount as shown (after rounding and scaling) deciding: "1 egg", "½ egg", "<½ egg", "1½ eggs". Only the
last word of a name is inflected ("egg yolks"), by these rules in order:

- a small table of irregular nouns (leaf → leaves, potato → potatoes);
- a word already ending in s stays ("Walnuts", "Rolled oats": plural mass nouns);
- consonant + y → ies (berry → berries); s, x, z, ch, sh → +es (peach → peaches); otherwise +s;
- a word not in the Latin script (Hebrew) is never inflected.

An ingredient's stored plural, when it has one, replaces the rules and is used exactly as stored.

`singulars` reads plurals back for matching (#43); the irregulars table feeds both directions, so a
plural shown is always read back as its singular.

The case rule (`line_name`): inside a line, a name whose first word is plain sentence case ("Egg",
"Garlic clove") and has no later capital starts lower case, so a list does not mix "200 g butter" with
"3 large Egg". "Granny Smith apple" and "UHT milk" keep theirs. Headings, pickers and the catalogue keep
the stored name.
"""

import unicodedata

__all__ = ['IRREGULAR_PLURALS', 'counted_name', 'fold_unit', 'hebrew_singulars', 'line_name', 'plural', 'singulars']

IRREGULAR_PLURALS: dict[str, str] = {
    'leaf': 'leaves',
    'loaf': 'loaves',
    'half': 'halves',
    'knife': 'knives',
    'potato': 'potatoes',
    'tomato': 'tomatoes',
    'mango': 'mangoes',
}
_IRREGULAR_SINGULARS = {plural_: singular for singular, plural_ in IRREGULAR_PLURALS.items()}


def plural(word: str) -> str:
    """The English plural of one word, its first letter's case kept; unchanged if it ends in s or is not Latin."""
    if not word or not _latin(word):
        return word
    lower = word.lower()
    if lower in IRREGULAR_PLURALS:
        found = IRREGULAR_PLURALS[lower]
        return found.upper() if word.isupper() and len(word) > 1 else word[0] + found[1:]
    if lower.endswith('s'):
        return word
    suffix = 'S' if word.isupper() and len(word) > 1 else 's'
    if lower.endswith('y') and len(lower) > 1 and lower[-2] not in 'aeiou':
        return word[:-1] + ('IE' if suffix == 'S' else 'ie') + suffix
    if lower.endswith(('x', 'z', 'ch', 'sh')):
        return word + ('E' if suffix == 'S' else 'e') + suffix
    return word + suffix


def singulars(word: str) -> list[str]:
    """The singular forms an English plural `word` may have (none if it does not look like one)."""
    if word.lower() in _IRREGULAR_SINGULARS:
        return [_IRREGULAR_SINGULARS[word.lower()]]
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


# Hebrew letters that take another shape at the end of a word: what is left of לימונים is לימונ, read as לימון.
_FINAL_FORMS = {'כ': 'ך', 'מ': 'ם', 'נ': 'ן', 'פ': 'ף', 'צ': 'ץ'}
# Irregular plurals the regular rules would read as another kitchen word: פירות (fruit, of פרי) is not פירה
# (mashed potatoes). Matches by the rules are only medium anyway, for the cook to check; these are never made.
_NOT_FOLDED = frozenset({'פירות'})


def hebrew_singulars(word: str) -> list[str]:
    """The singular a regular Hebrew plural `word` may have, for matching only (#179); none if it is not one.

    Two regular endings: ים comes off (תפוחים: תפוח), the last letter left taking its final form (לימונים:
    לימון); ות becomes ה (עגבניות: עגבניה). Conservative: only a word of Hebrew letters alone, of four letters
    or more, so the ending is never most of the word (מים is water, and תות, a strawberry, is not the plural
    of תה, tea). An irregular plural (ביצים, of ביצה) needs a stored plural or alias. Never used for display.
    """
    if len(word) < 4 or word in _NOT_FOLDED or not all('א' <= ch <= 'ת' for ch in word):
        return []
    stem = word[:-2]
    if word.endswith('ים'):
        return [stem[:-1] + _FINAL_FORMS.get(stem[-1], stem[-1])]
    if word.endswith('ות'):
        return [stem + 'ה']
    return []


def fold_unit(unit: str) -> str:
    """A free-text unit as one key for its spellings: lower case, singular ("Cans" and "can" are one unit).

    The irregular nouns above first ("bay leaves" is "bay leaf"), then a plain English plural ending. A word it misses
    stays its own unit, apart rather than wrongly joined. Not `singulars`, which offers several guesses for matching
    ("boxes": "boxe" or "box"), where a key needs one; nor `plural`, which leaves a word ending in s alone ("glass"),
    where a unit says "glasses".
    """
    word = ' '.join(unit.lower().split())
    head, space, last = word.rpartition(' ')
    if last in _IRREGULAR_SINGULARS:
        return head + space + _IRREGULAR_SINGULARS[last]
    if word.endswith(('ches', 'shes', 'sses', 'xes')):
        return word[:-2]
    if word.endswith('s') and not word.endswith('ss'):
        return word[:-1]
    return word


def line_name(name: str) -> str:
    """The name as an ingredient line shows it: a plain sentence-case first word starts lower case."""
    first, _, rest = name.partition(' ')
    plain = first[:1].isupper() and first[1:] == first[1:].lower() and rest == rest.lower()
    return first[0].lower() + name[1:] if plain else name


def counted_name(name: str, plural_name: str | None, amount: float) -> str:
    """The name after a count shown as `amount`: singular at 1 or less, else the stored plural or the rule's."""
    if amount <= 1:
        return line_name(name)
    if plural_name is not None:
        return plural_name
    head, space, last = line_name(name).rpartition(' ')
    return head + space + plural(last)


def _latin(word: str) -> bool:
    """Whether every letter of `word` is in the Latin script (an English rule has nothing to say otherwise)."""
    letters = [ch for ch in word if ch.isalpha()]
    return bool(letters) and all(unicodedata.name(ch, '').startswith('LATIN') for ch in letters)
