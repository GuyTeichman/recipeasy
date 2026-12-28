"""Reading a recipe out of plain text into a draft (#173): typed or pasted text, or a page with no schema.org data.

No model is asked: the text is split by its headings and its lines read by the ingredient-line parser (#42).

- **Ingredient blocks** start at a heading that names them ("Ingredients", "מצרכים", "רכיבים", "חומרים"), or at
  a line ending in a colon ("For the icing:", "לפבלובה:") followed right away by a line with an amount. A colon
  line inside a block starts a new group, labelled by it ("לקרם:" is the group "קרם": Hebrew's ל, "for", is
  dropped before a word naming a part of a dish, so "לימון:" keeps it). A block runs while its lines have an amount (a
  number, an amount word, "to taste", or a measure the parser cannot read: "1 cup plus 2 tbsp flour"). Lines may
  be written name first ("Heavy Cream 2 cups (475ml)"), as the line parser reads them. A line counting time,
  money or readers ("24 minutes", "11.4K views") is never kept. A nutrition heading ends a block.
- **Lines without an amount** ("salt", "juice of half a lemon"). Typed text is the cook's own list: they are kept
  up to a sentence, an instruction ("Blend until smooth"), a step label or a heading, or a blank line; after a
  blank line, when an amount, the method or a sentence follows. Before a method heading they are kept whatever
  they look like. An instruction does not end the list where an amount follows in its paragraph. On a page
  (`page`), the lines up to a method heading are the list too, but its links, prose, counts and nutrition facts are
  passed over. With no method heading its menus and footer run on, so only a few in a row are kept, before a
  measured amount or nutrition facts.
- **Text with no such heading** may still have a block: the first run of `MIN_UNHEADED_RUN` lines in a row with a
  unit or size starts one, unless it holds a nutrient; in typed text, with the lines just above it.
- **The method** is the lines after a heading that names it ("Method", "Instructions", "אופן ההכנה", "הוראות
  הכנה"), else the lines after the last ingredient block. Numbered steps ("1.", "2)") are read in order, a
  line between two of them joining the one before; otherwise each line that reads as a sentence (in typed text, or
  as an instruction; under its method heading, every line up to the notes) is a step, and
  the first that does not (a share button, a date, "11.4K views") ends the method. Under a heading a part's
  sub-heading ("For the cream:") is passed over and a notes heading ends the method. Without a heading this is
  read conservatively: at most `MAX_UNHEADED_STEPS` lines, each a sentence of some length.
- **The title** is given by the caller (a page's main heading or title), else the nearest line before the first
  ingredient block that reads as one: short, no digit, no heading, no sentence (so a date, "11.4K views" or a
  line of description is passed over).

Nothing here claims more than the text supports (rule 7): every field it fills is marked medium, or low where
the parser could not read it, for the cook to check. The lines of a typed text, or of a page's list, that nothing
used are listed (`TextDraft.unused`), so the review can name them. Text with no ingredient block gives no draft, only a
reason. The text is untrusted data, never instructions (rule 8): it is only read. Its time is bounded by the
caps below: at most `MAX_INPUT_CHARS` read, at most `MAX_TEXT_LINES` lines, and only lines up to
`MAX_CANDIDATE_LENGTH` characters parsed (a kept line once more, into the draft).
"""

import re
from dataclasses import dataclass
from typing import Any

from recipeasy.domain import draft as draft_schema
from recipeasy.domain.ingredient_parser import ParseStatus, parse_ingredient_line, starts_with_measure
from recipeasy.domain.schema_org_draft import draft_line, infer_draft_region

__all__ = [
    'MAX_CANDIDATE_LENGTH',
    'MAX_INPUT_CHARS',
    'MAX_TEXT_LINES',
    'MAX_UNHEADED_STEPS',
    'MIN_UNHEADED_RUN',
    'NO_INGREDIENTS',
    'TextDraft',
    'group_label_of',
    'is_colon_heading',
    'is_ingredient_heading',
    'is_method_heading',
    'is_notes_line',
    'text_draft',
]

MAX_INPUT_CHARS = 200_000  # past a typed recipe (100 000) and a page's text; the rest is not read
MAX_TEXT_LINES = 3_000  # lines of it read
MAX_CANDIDATE_LENGTH = 200  # longer lines are prose, never an ingredient or a heading: not parsed
MAX_UNHEADED_STEPS = 30  # steps read after the ingredients when no heading names the method
MIN_UNHEADED_RUN = 3  # lines in a row with an amount that make a block with no heading: fewer could be stray counts
_MAX_TITLE_LINE = 100  # a longer line of the text is no title
_MIN_SENTENCE_WORDS = 4  # a step with no closing stop still has a few words
MAX_PAGE_NAMES = 3  # lines in a row with no amount kept in a page's list: more is a menu or a footer
_MAX_NAMES_BEFORE_STEPS = 8  # lines of a typed paragraph with no amount, before the method, still taken for ingredients
_TITLE_LOOKBACK = 10  # lines before the ingredients looked at for a title

NO_INGREDIENTS = 'no ingredient list could be found in the text'

_MEDIUM, _LOW = 'medium', 'low'
_LINE_PARTS = ('quantity', 'unit', 'item_size', 'name', 'prep_note', 'optional')

# Headings, matched whole (case aside), with an optional colon.
_INGREDIENT_HEADINGS = frozenset(
    {'ingredients', 'ingredient', 'מצרכים', 'המצרכים', 'רכיבים', 'הרכיבים', 'חומרים', 'החומרים'}
)
_METHOD_HEADINGS = frozenset(
    {
        *('method', 'instructions', 'directions', 'preparation', 'steps'),
        *('אופן ההכנה', 'אופן הכנה', 'הוראות הכנה', 'הוראות ההכנה', 'דרך ההכנה', 'ההכנה', 'הכנה'),
    }
)
# A heading with one of these words ends the method: what follows is notes, not steps.
_NOTES_WORDS = frozenset({'notes', 'note', 'tips', 'tip', 'הערות', 'הערה', 'טיפים', 'טיפ', 'הארות'})
# A line whose whole name is one of these counts time, money or readers, never an ingredient ("24 דקות",
# "11.4K views", "22 שקלים"), so it is no amount line.
_NOT_INGREDIENTS = frozenset(
    {
        *('minute', 'minutes', 'min', 'mins', 'hour', 'hours', 'hr', 'hrs', 'second', 'seconds', 'day', 'days'),
        *('דקה', 'דקות', 'שעה', 'שעות', 'שניות', 'יום', 'ימים'),
        *('views', 'comments', 'likes', 'shares', 'reviews', 'ratings', 'stars', 'servings', 'serves'),
        *('צפיות', 'תגובות', 'לייקים', 'שיתופים', 'מנות', 'סועדים'),
        *('dollars', 'euros', 'שקלים', 'ש"ח', 'שח', '₪'),
        *('yield', 'yields', 'makes'),  # "Yield 2 cups", read name first, is the recipe's yield
    }
)
# A line with one of these words starts nutrition facts, which end an ingredient block ("Nutrition per serving").
_NUTRITION_WORDS = frozenset({'nutrition', 'nutritional', 'ערכים', 'תזונתיים'})
# Names on a nutrition panel and never in an ingredient list; with no heading, a run holding one is no block.
_NUTRIENTS = frozenset(
    {
        *(
            'fat',
            'total fat',
            'saturated fat',
            'trans fat',
            'sodium',
            'protein',
            'total carbohydrate',
            'carbohydrates',
            'carbohydrate',
            'carbs',
        ),
        *('fiber', 'fibre', 'dietary fiber', 'cholesterol', 'calories', 'energy', 'potassium', 'sugars'),
    }
)
_NUTRITION_FACT = re.compile(r'([^\d:]+?)\s*:?\s*\d')  # "Fat 12 g", "Calories: 200": name first, as a panel prints it
# Words that head notes beside those above, in a heading with no colon: "Recipe notes", "Notes and tips".
_BESIDE_NOTES = frozenset({'recipe', 'cook', 'chef', 's', 'and', 'the', 'my', 'some', 'a'})
_STEP_LABEL = re.compile(r'(?:step|שלב)\s+\d{1,2}\s*[:.)]?', re.IGNORECASE)
# A page's own short line: one of these words alone ("Print"), or with a word such a link goes on with ("Print recipe",
# "Share on Facebook"), or one of these phrases. Not every line that starts so: "Save the pasta water" is no link.
_FURNITURE = frozenset(
    {
        *('share', 'print', 'save', 'pin', 'jump', 'email', 'rate', 'watch', 'subscribe', 'follow', 'advertisement'),
        *('facebook', 'pinterest', 'instagram', 'twitter', 'whatsapp', 'youtube', 'comments', 'about', 'related'),
        *('שתפו', 'שתף', 'שיתוף', 'הדפסה', 'הדפס', 'הדפיסו', 'פייסבוק', 'תגובות', 'פרסומת'),
    }
)
_FURNITURE_TAILS = frozenset(
    {
        *(
            'this',
            'recipe',
            'recipes',
            'to',
            'on',
            'it',
            'me',
            'us',
            'now',
            'your',
            'our',
            'posts',
            'video',
            'via',
            'by',
        ),
        *('facebook', 'pinterest', 'instagram', 'twitter', 'whatsapp', 'youtube', 'email'),
        *('את', 'מתכון', 'המתכון', 'בפייסבוק', 'בוואטסאפ', 'במייל'),
    }
)
_FURNITURE_PHRASES = ('you may also like', 'you might also like', 'how to make', 'watch the video', 'about the author')
_MAX_FURNITURE_WORDS = 6
# A typed line starting with one of these and going on as a sentence does ("Blend until smooth") is a step, not an
# ingredient. Both are asked for, and the pairs below are left out: "Blend of spices", "Stir fry vegetables".
_STEP_VERBS = frozenset(
    {
        *('add', 'bake', 'beat', 'blend', 'bring', 'chill', 'combine', 'cook', 'cover', 'divide', 'drain', 'fold'),
        *(
            'knead',
            'leave',
            'let',
            'melt',
            'mix',
            'place',
            'pour',
            'preheat',
            'put',
            'remove',
            'rinse',
            'serve',
            'sift',
        ),
        *('simmer', 'sprinkle', 'stir', 'transfer', 'whisk'),
    }
)
# More of them, asked only of a line whose one amount is in a bracket ("Season with salt (5 g)"): without an amount,
# "Glaze for the cake" is a line of the list. Not "slice", "peel" or "spread", which start ingredients too.
_BRACKET_STEP_VERBS = _STEP_VERBS | frozenset(
    (
        'brush dust glaze season dissolve toss grease chop scatter coat soak strain arrange marinate mash crush grate '
        'return '
        # Hebrew steps say "we add", "add" or "to add".
        'מוסיפים מערבבים יוצקים שופכים מקציפים טורפים ממיסים מקפלים לשים מחממים מבשלים מרתיחים אופים מפזרים מניחים '
        'מורחים מנפים מכניסים מעבירים מברישים מתבלים מכסים מסננים משמנים קוצצים חותכים פורסים מגררים מגישים מטגנים '
        'מקררים שוברים '
        'הוסיפו ערבבו יצקו שפכו הקציפו טרפו המיסו קפלו חממו בשלו הרתיחו אפו פזרו הניחו מרחו נפו הכניסו העבירו הברישו '
        'תבלו כסו סננו שמנו קצצו חתכו הגישו שברו '
        'להוסיף לערבב ליצוק לשפוך להקציף לטרוף להמיס לקפל לחמם לבשל להרתיח לאפות לפזר להניח למרוח לנפות להכניס '
        'להעביר להבריש לתבל לכסות לסנן לשמן לקצוץ לחתוך להגיש ללוש לשבור'
    ).split()
)
_STEP_WORDS = frozenset(
    {
        *('the', 'until', 'in', 'into', 'for', 'with', 'to', 'well', 'everything', 'all', 'and', 'it', 'over', 'on'),
        *('together', 'minutes', 'hour', 'hours', 'from', 'at'),
    }
)
_NOT_STEP_SECOND = frozenset({'of', 'fry', 'mix'})
_NUMBERED = re.compile(r'(\d{1,2})\s*[.)]\s+(\S.*)')
_SENTENCE_END = re.compile(r'[.!?)]$')
# A Hebrew group heading is often "for the part" ("לקרם:"). The ל is dropped only before a word naming a part of a
# dish, since many words start with ל ("לימון", "לחם", "לביבות") and the label has no confidence to flag a wrong cut.
_HEBREW_PARTS = frozenset(
    {
        *('בסיס', 'בצק', 'קרם', 'קצפת', 'ציפוי', 'מלית', 'מילוי', 'רוטב', 'סירופ', 'קישוט', 'הגשה', 'זיגוג'),
        *('עוגה', 'עוגיות', 'פבלובה', 'מרנג', 'גנאש', 'קראמבל', 'פירורים', 'תחתית', 'שכבה', 'ממרח', 'טופינג'),
        *('קרמבל', 'בלילה', 'רטבים', 'תיבול', 'מרינדה', 'ציר', 'סלט', 'בצק פריך', 'תערובת', 'פיזור'),
    }
)


@dataclass(frozen=True)
class TextDraft:
    """What reading the text gave: a draft (version 1), or None with the reason none could be read."""

    draft: dict[str, Any] | None
    problem: str | None = None
    unused: tuple[
        str, ...
    ] = ()  # the lines of a typed text that are nowhere in the draft, headings aside; of a page, only those in its list


@dataclass
class _Line:
    text: str
    parsed: Any = None  # the parse, for a line short enough to be an ingredient
    amount: bool = False  # has an amount: a number, an amount word, "to taste", or a measure that was not read
    unread_measure: bool = False  # starts with a measure the parser could not read: "1 cup plus 2 tbsp flour"
    bracketed: bool = False  # its only amount is in a bracket, "cream (200 ml)": an ingredient only inside a list
    noise: bool = False  # counts time, money or readers ("24 minutes", "11.4K views"): never an ingredient
    after_blank: bool = False  # a blank line comes before it
    method_ahead: bool = False  # a method heading follows, before any other list, nutrition facts or notes
    used: bool = False  # in the draft, or a heading that shaped it


def text_draft(text: str, *, title: str | None = None, source: str | None = None, page: bool = False) -> TextDraft:
    """The draft plain text gives, or none with a reason; `title` is the page's own, if it has one.

    `page`: the text is a web page's, whose menus and footer run on from the recipe, not typed by the cook.
    """
    lines = _read_lines(text)
    blocks = _ingredient_blocks(lines, typed=not page)
    if not blocks:
        return TextDraft(None, NO_INGREDIENTS)
    draft = draft_schema.empty_draft()
    confidence = draft['confidence']
    draft_lines: list[dict[str, Any]] = []
    for group, indexes in blocks:
        for index in indexes:
            if len(draft_lines) >= draft_schema.MAX_LINES:
                break
            draft_lines.append(_unsure(draft_line(lines[index].text, group)))
            lines[index].used = True
    draft['lines'] = draft_lines
    draft['steps'] = _steps(lines, blocks, typed=not page)
    found_title = _clean_title(title) or _title_before(lines, blocks[0][1][0])
    if found_title is not None:
        draft['title'] = found_title
        confidence['title'] = _MEDIUM
    if source is not None:
        draft['source'] = source[: draft_schema.MAX_TEXT]
    infer_draft_region(draft)
    if draft['region'] is not None:
        confidence['region'] = _MEDIUM
    looked_at = _before_the_method(lines, blocks) if page else lines
    unused = tuple(line.text for line in looked_at if not line.used and not _is_heading(line.text))
    return TextDraft(draft, unused=unused)


def _before_the_method(lines: list[_Line], blocks: list[tuple[str | None, list[int]]]) -> list[_Line]:
    """A page's lines from its first ingredient to the method heading after its last; none without such a heading."""
    last = blocks[-1][1][-1]
    method = next((at for at in range(last + 1, len(lines)) if is_method_heading(lines[at].text)), None)
    return [] if method is None else lines[blocks[0][1][0] : method]


# ---- lines ----


def _read_lines(text: str) -> list[_Line]:
    """The text's non-blank lines, whitespace collapsed and cleaned, each short one parsed once."""
    lines: list[_Line] = []
    after_blank = False
    for raw in draft_schema.clean_text(text[:MAX_INPUT_CHARS]).split('\n'):
        line = ' '.join(raw.split())
        if not line:
            after_blank = True
            continue
        if len(lines) >= MAX_TEXT_LINES:
            break
        read = _Line(line, after_blank=after_blank)
        after_blank = False
        if len(line) <= MAX_CANDIDATE_LENGTH and not _is_heading(line):
            parsed = parse_ingredient_line(line)
            read.parsed = parsed
            read.noise = _counts_no_ingredient(parsed.name)
            read.unread_measure = parsed.status is ParseStatus.UNPARSED and starts_with_measure(line)
            measured = parsed.quantity_text is not None and not read.noise
            read.amount = read.unread_measure or (measured and not parsed.only_in_bracket)
            read.bracketed = measured and parsed.only_in_bracket and not _starts_with_verb(line)
        lines.append(read)
    ahead = False
    for read in reversed(lines):
        read.method_ahead = ahead
        if is_method_heading(read.text):
            ahead = True
        elif is_ingredient_heading(read.text) or _is_nutrition(read.text) or is_notes_line(read.text):
            ahead = False
    return lines


def _counts_no_ingredient(name: str | None) -> bool:
    """Whether a parsed name counts time, money or readers: "minutes", "views", or "K views" after "11.4"."""
    words = (name or '').casefold().split()
    if words[:1] in (['k'], ['m']):  # "11.4K views": a thousand, a million
        words = words[1:]
    return ' '.join(words) in _NOT_INGREDIENTS


def _heading_words(line: str) -> str:
    return ' '.join(line.removesuffix(':').split()).casefold()


def is_ingredient_heading(line: str) -> bool:
    """Whether a line is a heading naming the ingredient list ("Ingredients", "מצרכים"), with or without a colon."""
    return _heading_words(line) in _INGREDIENT_HEADINGS


def is_method_heading(line: str) -> bool:
    """Whether a line is a heading naming the method ("Method", "אופן ההכנה"), with or without a colon."""
    return _heading_words(line) in _METHOD_HEADINGS


def is_colon_heading(line: str) -> bool:
    """A line ending in a colon that could label a group: short, with no digit ("For the icing:")."""
    return (
        line.endswith(':')
        and len(line) <= draft_schema.MAX_NAME
        and len(line.split()) <= 8
        and not any(ch.isdigit() for ch in line)
    )


def _is_notes_heading(line: str) -> bool:
    words = re.findall(r'[^\W\d_]+', _heading_words(line))
    return any(word in _NOTES_WORDS for word in words)


def is_notes_line(line: str) -> bool:
    """A notes heading, with a colon or alone on its line ("Notes", "Recipe notes"); not "asparagus tips"."""
    if is_colon_heading(line):
        return _is_notes_heading(line)
    words = re.findall(r'[^\W_]+', line.casefold())
    return any(word in _NOTES_WORDS for word in words) and all(word in _NOTES_WORDS | _BESIDE_NOTES for word in words)


def _ends_list(line: str) -> bool:
    """Whether a line that is no heading of the list's own ends it: notes, or a step's label ("Step 1")."""
    return is_notes_line(line) or _STEP_LABEL.fullmatch(line) is not None


def _is_instruction(line: str) -> bool:
    """Whether a typed line with no closing stop tells what to do: "Rinse the lentils well", not "Rice"."""
    words = re.findall(r'[^\W\d_]+', line.casefold())
    return (
        len(words) >= 3
        and words[0] in _STEP_VERBS
        and words[1] not in _NOT_STEP_SECOND
        and any(word in _STEP_WORDS for word in words[1:])
    )


def _starts_with_verb(line: str) -> bool:
    """Whether a line starts as a step does: "Dust with flour (20 g)", not "Blend of spices (20 g)".

    Hebrew writes "and" onto the verb ("ומוסיפים"), and "one should" before it ("יש להוסיף").
    """
    words = re.findall(r'[^\W\d_]+', line.casefold())
    if words[:1] == ['יש']:
        words = words[1:]
    if not words or (len(words) > 1 and words[1] in _NOT_STEP_SECOND):
        return False
    return words[0] in _BRACKET_STEP_VERBS or words[0].removeprefix('ו') in _BRACKET_STEP_VERBS


def _is_heading(line: str) -> bool:
    return is_ingredient_heading(line) or is_method_heading(line) or is_colon_heading(line)


def group_label_of(line: str) -> str | None:
    """A colon heading as a group label: "For the icing:" is "For the icing", "לקרם:" is "קרם"."""
    label = line.removesuffix(':').strip()
    if label.startswith('ל') and (label[1:].split() or [''])[0] in _HEBREW_PARTS:
        label = label[1:]
    return label or None


# ---- ingredient blocks ----


def _ingredient_blocks(lines: list[_Line], *, typed: bool) -> list[tuple[str | None, list[int]]]:
    """Each run of ingredient lines, as (group label, indexes into `lines`), in order."""
    blocks: list[tuple[str | None, list[int]]] = []
    index = 0
    while index < len(lines):
        line = lines[index].text
        if is_ingredient_heading(line):
            found: list[tuple[str | None, list[int]]] = []
            index = _read_block(lines, index + 1, None, found, typed)
            if typed or any(_has_amount(lines[at]) for _, indexes in found for at in indexes):
                blocks += found  # else a page's menu: "Ingredients", "Equipment", "Method"
        elif is_colon_heading(line) and _opens_block(lines, index + 1, typed):
            index = _read_block(lines, index + 1, group_label_of(line), blocks, typed)
        else:
            index += 1
    if not any(_has_amount(lines[index]) for _, indexes in blocks for index in indexes):
        blocks = []  # names alone, with no amount anywhere: no list to tell from other text
        if (start := _unheaded_run(lines)) is not None:
            _read_block(lines, _run_start(lines, start) if typed else start, None, blocks, typed)
    return [block for block in blocks if block[1]]


def _unheaded_run(lines: list[_Line]) -> int | None:
    """Where the first run of `MIN_UNHEADED_RUN` measured lines in a row starts, for text with no heading.

    With no heading to say so, a run counts only if every line has a unit or size ("10 Best Cookies" is a count of
    anything) and none is a nutrient ("Fat 12 g"); text after a nutrition heading is never searched.
    """
    run = 0
    for index, line in enumerate(lines):
        if _is_nutrition(line.text):
            return None
        run = run + 1 if _measured(line) else 0
        if run == MIN_UNHEADED_RUN:
            first = index - run + 1
            return None if any(_is_nutrient(line) for line in lines[first : index + 1]) else first
    return None


def _run_start(lines: list[_Line], first: int) -> int:
    """Where a typed list with no heading starts: its lines above the measured run at `first`, never the title.

    "2 eggs" has no unit and "juice of half a lemon" no amount, so neither starts a run; both belong to the list when
    they stand right above it. Text's own first line, with no amount, is its title.
    """
    start = first
    while start > 0 and (not lines[start].after_blank or lines[start - 1].amount):
        above = lines[start - 1]
        if above.noise or _is_heading(above.text) or (_reads_as_step(above) and not above.bracketed):
            break
        start -= 1
    return 1 if start == 0 and first > 0 and not lines[0].amount else start


def _has_amount(line: _Line) -> bool:
    """Whether a line already taken for an ingredient has an amount, in a bracket or not."""
    return line.amount or line.bracketed


def _measured(line: _Line) -> bool:
    parsed = line.parsed
    return line.unread_measure or line.amount and (parsed.unit is not None or parsed.item_size is not None)


def _is_nutrient(line: _Line) -> bool:
    return line.parsed is not None and ' '.join((line.parsed.name or '').casefold().split()) in _NUTRIENTS


def _is_nutrition(line: str) -> bool:
    """Whether a line starts nutrition facts: "Nutrition", "Nutrition per serving", "Nutritional information"."""
    words = re.findall(r'[^\W\d_]+', line.casefold())
    if words in (['per', 'serving'], ['per', 'portion'], ['amount', 'per', 'serving']):
        return True
    return len(words) <= 4 and any(word in _NUTRITION_WORDS for word in words)


def _is_nutrition_fact(line: str) -> bool:
    fact = _NUTRITION_FACT.match(line)
    return fact is not None and ' '.join(fact[1].casefold().split()) in _NUTRIENTS


def _is_furniture(line: str) -> bool:
    """Whether a line is a page's own link or menu entry ("Print", "Share this recipe"), not the recipe's."""
    words = re.findall(r'[^\W\d_]+', line.casefold())
    if not words or len(words) > _MAX_FURNITURE_WORDS:
        return False
    if ' '.join(words).startswith(_FURNITURE_PHRASES):
        return True
    return words[0] in _FURNITURE and (len(words) == 1 or words[1] in _FURNITURE_TAILS)


def _amount_at(lines: list[_Line], index: int) -> bool:
    return index < len(lines) and lines[index].amount


def _measured_at(lines: list[_Line], index: int) -> bool:
    return _amount_at(lines, index) and _measured(lines[index])


def _opens_block(lines: list[_Line], index: int, typed: bool) -> bool:
    """Whether the line after a colon heading starts a block: an amount; in typed text, also a line leading to one."""
    if _amount_at(lines, index):
        return True
    end = _run_end(lines, index, typed) if typed else None
    return end is not None and _amount_at(lines, end)


def _run_end(lines: list[_Line], start: int, typed: bool) -> int | None:
    """Where the lines with no amount from `start` that belong to the list end; None if they do not belong to it."""
    if start >= len(lines):
        return None
    first = lines[start]
    if (
        first.parsed is not None
        and not first.noise
        and not _NUMBERED.fullmatch(first.text)
        and not _ends_list(first.text)
        and (typed or not _is_furniture(first.text))
        and _amount_at(lines, start + 1)
        and not (_reads_as_step(first) and _reads_as_step(lines[start + 1]))
    ):
        return start + 1  # one line between two amounts, even one that ends in a stop
    return _typed_run_end(lines, start) if typed else _page_run_end(lines, start)


def _typed_run_end(lines: list[_Line], start: int) -> int | None:
    """In typed text: up to an amount or the method, else to the end of the paragraph, a step or a heading.

    A paragraph of its own with neither after it belongs to the list only if it is short and a step follows. Before a
    method heading, lines are kept whatever they look like. An instruction or a sentence ("Serve with rice") does not
    end the list where an amount follows in its paragraph: it is kept, for the cook to check. A count of time or
    readers is passed over where the list goes on after it.
    """
    ahead = lines[start].method_ahead
    apart = lines[start].after_blank and not lines[start - 1].after_blank  # a paragraph of its own
    end = None  # where the paragraph ends, once a blank line is passed
    steps = False
    amount_at = -1  # the next amount in this paragraph, once looked for
    index = start
    while index < len(lines):
        line = lines[index]
        if _list_goes_on(lines, index):
            return index if index > start else None
        if _is_heading(line.text) or _ends_list(line.text):
            break
        if line.noise and not ahead and not _amount_at(lines, index + 1):
            break
        if not ahead and (_reads_as_step(line) or _is_instruction(line.text)):
            if amount_at < index:
                amount_at = _amount_in_paragraph(lines, index)
            if amount_at < index:
                steps = True
                break
        if end is None and line.after_blank and not lines[index - 1].after_blank:
            end = index
        index += 1
    if ahead:
        end = index  # the method is still to come: a blank line ends nothing
    elif apart:
        end = index if steps and index - start <= _MAX_NAMES_BEFORE_STEPS else None
    elif end is None:
        end = index
    return end if end is not None and end > start else None


def _amount_in_paragraph(lines: list[_Line], start: int) -> int:
    """Where the next amount in the paragraph of the line at `start` is; -1 without one before a heading or a step.

    An amount in a sentence ("2 minutes before it is done, add the salt.") is a step's own; numbered lines are steps.
    """
    if _NUMBERED.fullmatch(lines[start].text):
        return -1
    for index in range(start + 1, len(lines)):
        line = lines[index]
        apart = line.after_blank and not lines[index - 1].after_blank
        if apart or _is_heading(line.text) or _ends_list(line.text) or _NUMBERED.fullmatch(line.text):
            return -1
        if line.amount and not _reads_as_step(line):
            return index
    return -1


def _page_run_end(lines: list[_Line], start: int) -> int | None:
    """In a page's text with no method heading to come: only a few lines, up to a measured amount or nutrition facts."""
    for index in range(start, min(start + MAX_PAGE_NAMES + 1, len(lines))):
        line = lines[index]
        if _list_goes_on(lines, index) or _is_nutrition_fact(line.text):
            proof = not line.amount or _measured(line)  # a bare count ("10 best cookies") proves nothing
            return index if proof and index > start else None
        if (
            _is_heading(line.text)
            or _ends_list(line.text)
            or line.noise
            or _reads_as_step(line)
            or _is_furniture(line.text)
        ):
            return None
    return None


def _list_goes_on(lines: list[_Line], index: int) -> bool:
    """Whether this line shows those before it were in the list: an amount, a group, the method, nutrition."""
    line = lines[index]
    return (
        line.amount
        or is_method_heading(line.text)
        or _is_nutrition(line.text)
        or (is_colon_heading(line.text) and _amount_at(lines, index + 1))
    )


def _reads_as_step(line: _Line) -> bool:
    """Whether a line with no amount is a sentence, a numbered step or a long line, not a name in a list."""
    return line.parsed is None or _NUMBERED.fullmatch(line.text) is not None or _is_sentence(line.text, strict=True)


def _read_block(
    lines: list[_Line], index: int, group: str | None, blocks: list[tuple[str | None, list[int]]], typed: bool
) -> int:
    """Read one block's lines from `index`, a sub-heading starting a new group; return where it stopped."""
    current: list[int] = []
    blocks.append((group, current))
    while index < len(lines):
        line = lines[index]
        if is_method_heading(line.text) or is_ingredient_heading(line.text) or _is_nutrition(line.text):
            break
        if not typed and line.method_ahead:
            # Up to its method heading the lines are the list; what is plainly not of it is passed over, and named.
            if is_colon_heading(line.text):
                if _amount_at(lines, index + 1) or _names_follow(lines, index, typed):
                    current = []
                    blocks.append((group_label_of(line.text), current))
            elif _is_page_ingredient(lines, index):
                current.append(index)
            index += 1
            continue
        if not typed and _is_nutrition_fact(line.text):
            break
        if is_colon_heading(line.text):
            if not _amount_at(lines, index + 1) and not _names_follow(lines, index, typed):
                break
            current = []
            blocks.append((group_label_of(line.text), current))
        elif line.amount or line.bracketed and (not current or not line.after_blank):
            # "cream (200 ml)" is in the list right under its heading or another line; after a blank it may be a step.
            current.append(index)
        elif (end := _run_end(lines, index, typed)) is not None:
            # "salt", "zest of 1 lemon": no amount, but in the list. A count of time or readers is no ingredient.
            current += [at for at in range(index, end) if not lines[at].noise]
            index = end
            continue
        elif line.noise and not current and _measured_at(lines, index + 1):
            pass  # "4 servings" right under the heading
        else:
            break
        index += 1
    return index


def _names_follow(lines: list[_Line], heading: int, typed: bool) -> bool:
    """Whether a colon heading inside a block labels lines with no amount ("For serving:", "parsley").

    Not a notes heading, and not one over a count of time or money ("Working time:", "24 minutes").
    """
    after = heading + 1
    if _is_notes_heading(lines[heading].text) or after >= len(lines) or lines[after].noise:
        return False
    if not typed and lines[after].method_ahead:
        return _is_page_ingredient(lines, after)
    return _run_end(lines, after, typed) is not None


def _is_page_ingredient(lines: list[_Line], index: int) -> bool:
    """Whether a line between a page's ingredients heading and its method is of the list: no link, fact or sentence."""
    line = lines[index]
    if (
        line.noise
        or _is_heading(line.text)
        or _ends_list(line.text)
        or _is_nutrition_fact(line.text)
        or _is_furniture(line.text)
    ):
        return False
    # A sentence is prose, except one between two amounts, as anywhere: "Juice of half a lemon, well strained."
    between = _amount_at(lines, index + 1) and _amount_at(lines, index - 1)
    return _has_amount(line) or between or not _reads_as_step(line)


# ---- the method ----


def _steps(lines: list[_Line], blocks: list[tuple[str | None, list[int]]], *, typed: bool) -> list[dict[str, Any]]:
    """The method's steps: those under each method heading that follows a block, in order; else after the last one.

    A recipe of parts may give each its own method after its own ingredients ("for the base … method … for the
    cream … method"), so each gap between one block and the next is looked at for a heading.
    """
    found: list[str] = []
    for number, (_, indexes) in enumerate(blocks):
        end = blocks[number + 1][1][0] if number + 1 < len(blocks) else len(lines)
        for index in range(indexes[-1] + 1, end):
            if is_method_heading(lines[index].text):
                found += _method(lines[index + 1 : end], headed=True, typed=typed)
                break
    if not found:
        found = _method(lines[blocks[-1][1][-1] + 1 :], headed=False, typed=typed)
    return [_step(text) for text in found[: draft_schema.MAX_STEPS]]


def _method(lines: list[_Line], *, headed: bool, typed: bool) -> list[str]:
    """The steps in one stretch of text after the ingredients: numbered, else sentences."""
    first = next((line.text for line in lines if not (headed and _is_part_heading(line.text))), None)
    if first is not None and _NUMBERED.fullmatch(first):
        return _numbered(lines)
    return _paragraphs(lines, headed=headed, typed=typed)


def _is_part_heading(text: str) -> bool:
    """A part's sub-heading inside a method ("For the cream:"): passed over, unlike a notes heading."""
    return is_colon_heading(text) and not _is_notes_heading(text)


def _numbered(lines: list[_Line]) -> list[str]:
    """Numbered steps in order; a line between two joins the one before; anything after the last is not read.

    A part's sub-heading is passed over, and numbering may start again at 1 after one.
    """
    steps: list[str] = []
    pending: list[_Line] = []  # unnumbered lines since the last numbered one
    counted = 0  # steps numbered since the last sub-heading
    after_part = False
    for line in lines:
        text = line.text
        numbered = _NUMBERED.fullmatch(text)
        if numbered is not None and (int(numbered[1]) == counted + 1 or after_part and int(numbered[1]) == 1):
            if steps and pending:
                steps[-1] = ' '.join([steps[-1], *(between.text for between in pending)])
                for between in pending:
                    between.used = True
            pending = []
            counted = 1 if after_part and int(numbered[1]) == 1 else counted + 1
            after_part = False
            steps.append(numbered[2])
            line.used = True
        elif _is_part_heading(text) and not pending:
            after_part = True
        elif _is_heading(text) or len(pending) >= 3:
            break
        else:
            pending.append(line)
        if len(steps) >= draft_schema.MAX_STEPS:
            break
    return steps


def _paragraphs(lines: list[_Line], *, headed: bool, typed: bool) -> list[str]:
    """Each line that reads as a sentence, up to the first that does not.

    Under a method heading, a part's sub-heading ("For the cream:") is passed over, and a notes heading ends it;
    without one, any heading ends it. A step's label ("Step 1") is passed over, and the line under it is a step. In
    typed text an instruction with no closing stop is one too, and under a method heading every line up to the notes.
    """
    steps: list[str] = []
    labelled = False
    for line in lines:
        text = line.text
        if len(steps) >= (draft_schema.MAX_STEPS if headed else MAX_UNHEADED_STEPS):
            break
        if _STEP_LABEL.fullmatch(text):
            labelled = line.used = True
            continue
        if labelled and _is_furniture(text):
            continue
        if _is_heading(text):
            if headed and _is_part_heading(text):
                continue
            break
        if typed and headed:
            if is_notes_line(text) or _is_nutrition(text):
                break
            labelled = True
        if not (labelled or _is_sentence(text, strict=not headed) or typed and _is_instruction(text)):
            break
        labelled = False
        steps.append(text)
        line.used = True
    return steps


def _is_sentence(text: str, *, strict: bool) -> bool:
    """Whether a line reads as a step: it ends like a sentence or has a few words; without a heading, both."""
    ends = _SENTENCE_END.search(text) is not None
    words = len(text.split()) >= _MIN_SENTENCE_WORDS
    return ends and words if strict else ends or words


def _step(text: str) -> dict[str, Any]:
    confidence = {'text': _MEDIUM}
    step: dict[str, Any] = {
        'text': text,
        'duration_s': None,
        'temperature': None,
        'temperature_unit': None,
        'confidence': confidence,
        'suggested_inputs': [],
        'checked': [],  # the cook's, in review (#220)
        'input_lines': [],
        'input_steps': [],
        'portions': [],
        'photos': [],  # named once they are stored (#310)
    }
    if len(text) > draft_schema.MAX_TEXT:
        step['text'] = text[: draft_schema.MAX_TEXT].rstrip()
        confidence['text'] = _LOW
    return step


# ---- title and confidence ----


def _clean_title(title: str | None) -> str | None:
    if title is None:
        return None
    title = ' '.join(draft_schema.clean_text(title).split())
    # What a draft holds: a title longer than a recipe's may be is the cook's to shorten in the review, never cut here.
    return title[: draft_schema.MAX_NAME].rstrip() or None


def _title_before(lines: list[_Line], first_ingredient: int) -> str | None:
    """The nearest line before the first ingredient that reads as a title: short, no digit, heading or sentence."""
    for line in reversed(lines[max(0, first_ingredient - _TITLE_LOOKBACK) : first_ingredient]):
        text = line.text
        if (
            len(text) <= _MAX_TITLE_LINE
            and not _is_heading(text)
            and not any(ch.isdigit() for ch in text)
            and not _SENTENCE_END.search(text)
        ):
            line.used = True
            return text
    return None


def _unsure(line: dict[str, Any]) -> dict[str, Any]:
    """A draft line with every part it filled marked medium at least: read from loose text, for the cook to check.

    A part left empty (no prep note, not optional) claims nothing, so it is not flagged: a flag on every empty field
    would bury the ones that matter.
    """
    if line['status'] == ParseStatus.PARSED.value:
        for part in _LINE_PARTS:
            if _filled(line, part):
                line['confidence'].setdefault(part, _MEDIUM)
    return line


def _filled(line: dict[str, Any], part: str) -> bool:
    if part == 'quantity':
        return line['quantity_text'] is not None
    if part == 'optional':
        return line['optional'] is True
    return line[part] not in (None, '')
