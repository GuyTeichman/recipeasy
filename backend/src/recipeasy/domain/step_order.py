"""The order rules (#484): what a step uses, read from the recipe's order, after the text rules (#46) named its lines.

A recipe is written in the order it is made, and the author's rules say how a cook reads it:

- **Lines in list order.** A name two or more lines answer to ("sugar" beside two sugars) is the first of them no
  earlier step used, preferring one in the group whose label the step names ("For the syrup, …") or that the step's
  other lines are in (*medium*, "first unused sugar"). "Both sugars" are the first two. When every one is used
  already, the choice stays the cook's.
- **A line is used once,** unless the text splits it: "half the butter", "the rest of the butter", "a little of the
  butter", "the egg whites" of separated eggs. A line used whole and named again is still offered, at *low*
  ("already used in step 2").
- **Every step but the last is used once.** A step's result goes on to the one step that takes it (more only when a
  part of it is named apart, which these rules never guess):
  - a **set-up** step, every sentence of which heats the oven or prepares a tin, feeds the first later step that
    bakes, or puts something in the tin ("Pour into the tin and bake"; never "over a pan of simmering water");
  - a step that **starts something new** ("Meanwhile", "In another bowl", "For the syrup") takes no earlier step;
  - a **named part** links to that part's latest step: a group's label ("brush with the syrup"), or "the X mixture"
    where X is a line an earlier step used (*medium*, "named");
  - otherwise a step **follows on** from the latest result not used yet (*low*, "follows on from step 3"), and a
    made thing named but not found ("the sauce") also takes the latest other one unused;
  - the **last step** takes every result still unused: everything ends up in the dish.

Where they mislead (a list not in use order, a part started with no cue, the second of two lines used first) is why
each is only offered, with its reason, never an input until the cook confirms it (rule 7).

Pure and bounded: each step looks back over the earlier steps once, with the words of each read once.
"""

import re
from collections.abc import Iterable
from typing import Any

from recipeasy.domain.draft import MAX_NAME, MAX_SUGGESTIONS
from recipeasy.domain.ingredient_matching import fold, hebrew_unprefixed, name_forms

HIGH, MEDIUM, LOW = 'high', 'medium', 'low'

NAMED, LOOSELY = 'named', 'named loosely'
SET_UP_LATER = 'set up in step {}'
FOLLOWS_ON = 'follows on from step {}'
LATEST_UNUSED = 'the latest part not used yet'
WHAT_IS_LEFT = 'the last step takes what is left'
USED_ALREADY = 'already used in step {}'
ALL_USED = 'each one is used already'

# A sentence that only gets the oven or a tin ready: it starts so, and says the oven or the tin.
_SET_UP = re.compile(
    r'\s*(?:pre-?heat|(?:heat|turn on|set) the oven|line|grease|oil|butter and flour|spray|'
    r'מחממים|לחמם|חממו|משמנים|לשמן|מרפדים|לרפד)\b',
    re.IGNORECASE,
)
_OVEN_OR_TIN = re.compile(
    r'\b(?:oven|tins?|pans?|trays?|dish(?:es)?|moulds?|molds?|sheets?|ramekins?|cases)\b|°', re.IGNORECASE
)
_OVEN_OR_TIN_HE = frozenset({'תנור', 'תבנית', 'תבניות', 'מגש', 'מגשים'})
# What a set-up step's oven or tin is used by: a step that bakes, or puts something in "the tin".
_BAKES = re.compile(r'\b(?:bake[sd]?|baking|roast|oven)\b', re.IGNORECASE)
_BAKES_HE = frozenset({'אופים', 'לאפות', 'אפו', 'תנור'})
_TINS = r'(?:tins?|pans?|trays?|dish(?:es)?|moulds?|molds?|sheets?|ramekins?|cases)'
_INTO_THE_TIN = re.compile(rf'\b(?:the|prepared|lined|greased|your|both)\s+(?:\w+\s+)?{_TINS}\b', re.IGNORECASE)
_TINS_HE = frozenset({'תבנית', 'תבניות', 'מגש', 'מגשים'})
# Words that start something new: no earlier step goes into it.
_STARTS_NEW = re.compile(
    r'\s*(?:meanwhile|separately|in (?:a|another) (?:(?:clean|separate|second|large|small|medium|mixing)\s+)*'
    r'(?:bowl|pan|saucepan|pot|jug)|in another|'
    r'בינתיים|במקביל|בקערה (?:נפרדת|אחרת)|להכנת)',
    re.IGNORECASE,
)
# "For the syrup, …": something new only when it names a part (a group's label, or a thing a recipe makes), never
# "For the best results".
_PART = re.compile(r'\s*(?:for|to make) the (\w+)', re.IGNORECASE)
# Something a recipe makes: "the egg mixture", "the sauce".
_MADE_WORDS = (
    'mixture mix batter dough sauce dressing syrup glaze filling topping meringue ganache buttercream custard '
    'marinade paste sponges? cake crust'
).split()
_MADE = re.compile(rf'\b(?:the\s+)?(\w+\s+)?({"|".join(_MADE_WORDS)})\b', re.IGNORECASE)
# Before "mixture", words that name no line: "the" or "each" mixture.
_NOT_A_LEAD = frozenset('the a an each both your every all with over into and this that'.split())
# Before a name, words that split its line ("the rest of the butter"); after it, the part of an egg used.
_SPLITS = re.compile(
    r'(?:\b(?:rest|remainder|remaining|reserved|other half|some|little|bit|more)\s+(?:of\s+)?(?:the\s+)?'
    r'(?:\w+\s+)?)$',
    re.IGNORECASE,
)
_EGG_PARTS = re.compile(r'\s*(?:yolks?|whites?|zest|juice)\b', re.IGNORECASE)
_BOTH = re.compile(r'\bboth\s*$', re.IGNORECASE)
_SENTENCES = re.compile(r'[^.!?\n]+')
_WINDOW = 60  # characters before a name looked at for "the rest of"


def _words(text: str) -> set[str]:
    """The text's folded words, each also as its singulars and without a Hebrew prefix ("הציפוי" is "ציפוי")."""
    found: set[str] = set()
    for word in fold(text).split():
        found |= name_forms(word)
        found |= {bare for _, bare in hebrew_unprefixed(word)}
    return found


def _names(label: str) -> set[str]:
    """What names a part made by a group: its label's last word ("Chocolate ganache" is "ganache"), English, or its
    first, Hebrew; a label like "For the syrup:" reads as "syrup"."""
    words = [word for word in fold(label).split() if word not in ('for', 'the', 'to', 'make', 'a')]
    if not words:
        return set()
    head = words[0] if '\u05d0' <= words[0][:1] <= '\u05ea' else words[-1]
    found = name_forms(head)
    for _, bare in hebrew_unprefixed(head):  # a label "לציפוי" ("for the topping")
        found.add(bare)
    return found


def _is_set_up(text: str) -> bool:
    """Whether every sentence of a step gets the oven or a tin ready ("Line a tin", "Preheat the oven")."""
    parts = [part for part in _SENTENCES.findall(text) if part.strip()]
    return bool(parts) and all(
        _SET_UP.match(part) and (_OVEN_OR_TIN.search(part) or _words(part) & _OVEN_OR_TIN_HE) for part in parts
    )


def _starts_new(text: str, labels: list[str | None]) -> bool:
    """Whether a step's words start a part of its own: "Meanwhile", "In another bowl", "For the syrup"."""
    if _STARTS_NEW.match(text):
        return True
    match = _PART.match(text)
    if match is None:
        return False
    word = name_forms(fold(match.group(1)))
    return bool(word & _MADE_NAMES or any(word & _names(label) for label in labels if label))


_MADE_NAMES = frozenset(word.rstrip('?').removesuffix('s') for word in _MADE_WORDS) | {'sponges'}


def _fills_or_bakes(text: str, words: set[str]) -> bool:
    return bool(_BAKES.search(text) or _INTO_THE_TIN.search(text) or words & (_BAKES_HE | _TINS_HE))


def _split_here(text: str, mention: str) -> bool:
    """Whether the step's text takes only part of a line where it names it: "the rest of the butter"."""
    at = text.find(mention)
    if at < 0:
        return False
    return bool(_SPLITS.search(text[max(0, at - _WINDOW) : at]) or _EGG_PARTS.match(text, at + len(mention)))


def order_suggestions(draft: dict[str, Any]) -> dict[str, Any]:
    """Settle the text rules' line suggestions by the recipe's order, add the earlier steps each step seems to use,
    and say why of each (see the module's docstring); return the draft."""
    lines, steps = draft.get('lines', []), draft.get('steps', [])
    labels = [line.get('group_label') for line in lines]
    used: dict[int, int] = {}  # a line -> the first step that used it
    whole: dict[int, int] = {}  # a line -> the first step that used it whole
    line_words: list[set[str]] = [_words(line.get('name') or '') for line in lines]
    step_words: list[set[str]] = []  # each step's: the words of the lines it was the first to use
    taken_by: dict[int, int] = {}  # a step -> the step that took its result
    part: dict[int, set[str]] = {}  # a step -> the words that name the part it makes
    set_ups: set[int] = set()  # the set-up steps no later step used yet
    groups: list[set[str | None]] = []  # each step's: the groups of the lines it names

    def head(step: int) -> int:
        while step in taken_by:
            step = taken_by[step]
        return step

    for i, step in enumerate(steps):
        text = step.get('text') or ''
        words = _words(text)
        kept = _settle_lines(step.get('suggested_inputs', []), text, words, labels, used, whole)
        mine = [s['lines'][0] for s in kept if len(s['lines']) == 1]
        step_words.append(set())
        for index in mine:
            if index not in used:
                used[index] = i
                step_words[i] |= line_words[index]
        for s in kept:
            if len(s['lines']) == 1 and s['portion'] is None and not _split_here(text, s['mention']):
                whole.setdefault(s['lines'][0], i)

        links: list[dict[str, Any]] = []
        groups.append({labels[index] for index in mine})
        # Lines all of other groups than the step before's: a part of its own, as the list is (the cake after the
        # syrup). It still links a part it names.
        new_part = bool(i and groups[i] and groups[i - 1] and not groups[i] & groups[i - 1])

        last = i == len(steps) - 1
        # A set-up step uses no line whole: "grease the tin with a little of the butter" at most.
        if _is_set_up(text) and not any(whole.get(index) == i for index in mine):
            set_ups.add(i)
        elif not _starts_new(text, labels):
            heads = sorted({head(j) for j in range(i) if j not in set_ups and head(j) != i})
            for j in heads:  # a part a group makes, by its label
                if part.get(j) and part[j] & words:
                    _link(links, i, j, MEDIUM, NAMED, _said(text, part[j]))
            unresolved = False
            for match in _MADE.finditer(text):
                lead, made = (match.group(1) or '').strip(), match.group(2)
                if lead and fold(lead) not in _NOT_A_LEAD:
                    lead_forms = name_forms(fold(lead))
                    maker = next((j for j in range(i - 1, -1, -1) if lead_forms & step_words[j]), None)
                    if maker is not None:
                        _link(links, i, head(maker), MEDIUM, NAMED, f'{lead} {made}'[:MAX_NAME])
                    else:
                        unresolved = True
                elif fold(made) != 'cream' and not any(part.get(s['steps'][0], set()) & _words(made) for s in links):
                    unresolved = True
            if not links and not new_part:
                latest = next((j for j in range(i - 1, -1, -1) if j not in set_ups and j not in taken_by), None)
                if latest is not None:
                    _link(links, i, latest, LOW, FOLLOWS_ON.format(latest + 1))
            if unresolved and not new_part:
                taken = {s['steps'][0] for s in links}
                other = next((h for h in reversed(heads) if h not in taken and h not in taken_by), None)
                if other is not None:
                    _link(links, i, other, LOW, LATEST_UNUSED)
            if _fills_or_bakes(text, words):
                for j in sorted(set_ups):
                    _link(links, i, j, LOW, SET_UP_LATER.format(j + 1))
        if last:  # everything ends up in the dish, whatever the last step's words
            for j in range(i):
                if j not in taken_by and all(j not in s['steps'] for s in links):
                    _link(links, i, j, LOW, WHAT_IS_LEFT)
        for s in links:
            taken_by.setdefault(s['steps'][0], i)
            set_ups.discard(s['steps'][0])
        part[i] = _part_of(text, mine, labels, links, part)
        step['suggested_inputs'] = (kept + links)[:MAX_SUGGESTIONS]
    return draft


def _said(text: str, names: set[str]) -> str:
    """The step's word that names a part, as written."""
    for word in text.split():
        if _words(word) & names:
            return word.strip('.,;:!?()"\'')[:MAX_NAME]
    return ''


def _part_of(
    text: str, mine: list[int], labels: list[str | None], links: list[dict[str, Any]], part: dict[int, set[str]]
) -> set[str]:
    """The words that name the part a step makes: the parts it brings together by name, else its lines' group
    label, else the part it carries on, else the one a "For the syrup, …" starts."""
    named = [s['steps'][0] for s in links if s['reason'] == NAMED]
    if named:
        return set[str]().union(*(part.get(j, set()) for j in named))
    for index in mine:
        if label := labels[index]:
            return _names(label)
    carried = [s['steps'][0] for s in links if not s['reason'].startswith('set up')]
    if len(carried) == 1 and part.get(carried[0]):
        return part[carried[0]]
    match = _PART.match(text)
    return _names(match.group(1)) if match else set()


def _link(links: list[dict[str, Any]], at: int, to: int, confidence: str, reason: str, mention: str = '') -> None:
    """Add an earlier step to step `at`'s links, unless it is there already."""
    if to != at and all(to not in s['steps'] for s in links):
        links.append(_step(to, confidence, reason, mention))


def _step(to: int, confidence: str, reason: str, mention: str) -> dict[str, Any]:
    return {'lines': [], 'steps': [to], 'mention': mention, 'portion': None, 'confidence': confidence, 'reason': reason}


def _settle_lines(
    suggestions: Iterable[dict[str, Any]],
    text: str,
    words: set[str],
    labels: list[str | None],
    used: dict[int, int],
    whole: dict[int, int],
) -> list[dict[str, Any]]:
    """A step's line suggestions settled by order: each choice to the first line unused, a line used whole lowered."""
    suggestions = [s for s in suggestions if s.get('lines')]
    singles = [s['lines'][0] for s in suggestions if len(s['lines']) == 1]
    groups_here: set[str | None] = {labels[index] for index in singles}
    here = set(singles)  # a line this step takes already: a choice settles on another
    kept: list[dict[str, Any]] = []
    for s in suggestions:
        s = dict(s, reason=NAMED if s.get('confidence') == HIGH else LOOSELY)
        if len(s['lines']) > 1:
            options: list[int] = [index for index in s['lines'] if index not in used and index not in here]
            if not options:
                kept.append(s | {'confidence': LOW, 'reason': ALL_USED})
                continue
            named = [index for index in options for label in (labels[index],) if label and _names(label) & words]
            near = [index for index in options if labels[index] in groups_here]
            picks = named or near or options
            at_name = text.find(s['mention'])
            count = 2 if at_name >= 0 and _BOTH.search(text[:at_name]) and len(picks) >= 2 else 1
            what = s['mention'].lower()
            for index in picks[:count]:
                here.add(index)
                label = labels[index] if (named or near) else None
                reason = f'first unused {what}' + (f' in {label}' if label else '')
                kept.append(s | {'lines': [index], 'confidence': MEDIUM, 'reason': reason[:MAX_NAME]})
            continue
        index = s['lines'][0]
        if index in whole and s.get('portion') is None and not _split_here(text, s['mention']):
            s = s | {'confidence': LOW, 'reason': USED_ALREADY.format(whole[index] + 1)}
        kept.append(s)
    return kept
