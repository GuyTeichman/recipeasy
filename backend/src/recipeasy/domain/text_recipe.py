"""Reading a recipe out of plain text into a draft (#173): typed or pasted text, or a page with no schema.org data.

No model is asked: the text is split by its headings and its lines read by the ingredient-line parser (#42).

- **Ingredient blocks** start at a heading that names them ("Ingredients", "מצרכים", "רכיבים", "חומרים"), or at
  a line ending in a colon ("For the icing:", "לפבלובה:") followed right away by a line with an amount. A colon
  line inside a block starts a new group, labelled by it ("לקרם:" is the group "קרם": Hebrew's ל, "for", is
  dropped before a word naming a part of a dish, so "לימון:" keeps it). A block runs while its lines have an amount (a
  number, an amount word, "to taste", or a measure the parser cannot read: "1 cup plus 2 tbsp flour"). Lines
  without one ("salt", "juice of half a lemon") are kept, as no ingredient may go missing unseen, where what
  follows shows they are in the list: another amount, a method heading or a nutrition heading. Typed text is the
  cook's own list, so there they are kept with nothing after them too, up to a blank line, a sentence or a
  numbered step; a page's text (`page`) goes on into its footer, so there they are not. A line counting time,
  money or readers ("24 minutes", "11.4K views") is never kept, and ends the block unless a method heading is
  still to come. Lines may be written name first ("Heavy Cream 2 cups (475ml)"), as the line parser reads them.
  Text with no such heading at all may still have a block: the first run of `MIN_UNHEADED_RUN` lines in a row
  with a unit or size starts one, unless it holds a nutrient; in typed text, with the lines just above it. A
  nutrition heading ("Nutrition per serving") ends a block.
- **The method** is the lines after a heading that names it ("Method", "Instructions", "אופן ההכנה", "הוראות
  הכנה"), else the lines after the last ingredient block. Numbered steps ("1.", "2)") are read in order, a
  line between two of them joining the one before; otherwise each line that reads as a sentence is a step, and
  the first that does not (a share button, a date, "11.4K views") ends the method. Under a heading a part's
  sub-heading ("For the cream:") is passed over and a notes heading ends the method. Without a heading this is
  read conservatively: at most `MAX_UNHEADED_STEPS` lines, each a sentence of some length.
- **The title** is given by the caller (a page's main heading or title), else the nearest line before the first
  ingredient block that reads as one: short, no digit, no heading, no sentence (so a date, "11.4K views" or a
  line of description is passed over).

Nothing here claims more than the text supports (rule 7): every field it fills is marked medium, or low where
the parser could not read it, for the cook to check. Text with no ingredient block gives no draft, only a
reason. The text is untrusted data, never instructions (rule 8): it is only read. Its time is bounded by the
caps below: at most `MAX_INPUT_CHARS` read, at most `MAX_TEXT_LINES` lines, and only lines up to
`MAX_CANDIDATE_LENGTH` characters parsed (a kept line once more, into the draft).
"""

import re
from dataclasses import dataclass
from typing import Any

from recipeasy.domain import draft as draft_schema
from recipeasy.domain.ingredient_parser import ParseStatus, parse_ingredient_line, starts_with_measure
from recipeasy.domain.schema_org import draft_line, infer_draft_region

__all__ = [
    'MAX_CANDIDATE_LENGTH',
    'MAX_INPUT_CHARS',
    'MAX_TEXT_LINES',
    'MAX_UNHEADED_STEPS',
    'MIN_UNHEADED_RUN',
    'NO_INGREDIENTS',
    'TextDraft',
    'text_draft',
]

MAX_INPUT_CHARS = 200_000  # past a typed recipe (100 000) and a page's text; the rest is not read
MAX_TEXT_LINES = 3_000  # lines of it read
MAX_CANDIDATE_LENGTH = 200  # longer lines are prose, never an ingredient or a heading: not parsed
MAX_UNHEADED_STEPS = 30  # steps read after the ingredients when no heading names the method
MIN_UNHEADED_RUN = 3  # lines in a row with an amount that make a block with no heading: fewer could be stray counts
MAX_TITLE = 100
_MIN_SENTENCE_WORDS = 4  # a step with no closing stop still has a few words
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
        *('fat', 'saturated fat', 'trans fat', 'sodium', 'protein', 'carbohydrates', 'carbohydrate', 'carbs'),
        *('fiber', 'fibre', 'dietary fiber', 'cholesterol', 'calories', 'energy', 'potassium', 'sugars'),
    }
)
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


@dataclass
class _Line:
    text: str
    parsed: Any = None  # the parse, for a line short enough to be an ingredient
    amount: bool = False  # has an amount: a number, an amount word, "to taste", or a measure that was not read
    unread_measure: bool = False  # starts with a measure the parser could not read: "1 cup plus 2 tbsp flour"
    noise: bool = False  # counts time, money or readers ("24 minutes", "11.4K views"): never an ingredient
    after_blank: bool = False  # a blank line comes before it
    method_ahead: bool = False  # a method heading follows, before any other list, nutrition facts or notes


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
    draft_lines = []
    for group, indexes in blocks:
        for index in indexes:
            if len(draft_lines) >= draft_schema.MAX_LINES:
                break
            draft_lines.append(_unsure(draft_line(lines[index].text, group)))
    draft['lines'] = draft_lines
    draft['steps'] = _steps(lines, blocks)
    found_title = _clean_title(title) or _title_before(lines, blocks[0][1][0])
    if found_title is not None:
        draft['title'] = found_title
        confidence['title'] = _MEDIUM
    if source is not None:
        draft['source'] = source[: draft_schema.MAX_TEXT]
    infer_draft_region(draft)
    if draft['region'] is not None:
        confidence['region'] = _MEDIUM
    return TextDraft(draft)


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
            read.amount = read.unread_measure or (parsed.quantity_text is not None and not read.noise)
        lines.append(read)
    ahead = False
    for read in reversed(lines):
        read.method_ahead = ahead
        if _is_method_heading(read.text):
            ahead = True
        elif _is_ingredient_heading(read.text) or _is_nutrition(read.text) or _is_notes_colon(read.text):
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


def _is_ingredient_heading(line: str) -> bool:
    return _heading_words(line) in _INGREDIENT_HEADINGS


def _is_method_heading(line: str) -> bool:
    return _heading_words(line) in _METHOD_HEADINGS


def _is_colon_heading(line: str) -> bool:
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


def _is_notes_colon(line: str) -> bool:
    return _is_colon_heading(line) and _is_notes_heading(line)


def _is_heading(line: str) -> bool:
    return _is_ingredient_heading(line) or _is_method_heading(line) or _is_colon_heading(line)


def _group_label(line: str) -> str | None:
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
        if _is_ingredient_heading(line):
            index = _read_block(lines, index + 1, None, blocks, typed)
        elif _is_colon_heading(line) and _opens_block(lines, index + 1, typed):
            index = _read_block(lines, index + 1, _group_label(line), blocks, typed)
        else:
            index += 1
    if not any(lines[index].amount for _, indexes in blocks for index in indexes):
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
        if above.noise or _is_heading(above.text) or _reads_as_step(above):
            break
        start -= 1
    return 1 if start == 0 and first > 0 and not lines[0].amount else start


def _measured(line: _Line) -> bool:
    parsed = line.parsed
    return line.unread_measure or line.amount and (parsed.unit is not None or parsed.item_size is not None)


def _is_nutrient(line: _Line) -> bool:
    return line.parsed is not None and ' '.join((line.parsed.name or '').casefold().split()) in _NUTRIENTS


def _is_nutrition(line: str) -> bool:
    """Whether a line starts nutrition facts: "Nutrition", "Nutrition per serving", "Nutritional information"."""
    words = re.findall(r'[^\W\d_]+', line.casefold())
    return len(words) <= 4 and any(word in _NUTRITION_WORDS for word in words)


def _amount_at(lines: list[_Line], index: int) -> bool:
    return index < len(lines) and lines[index].amount


def _opens_block(lines: list[_Line], index: int, typed: bool) -> bool:
    """Whether the line after a colon heading starts a block: an amount; in typed text, also a line leading to one."""
    if _amount_at(lines, index):
        return True
    end = _run_end(lines, index, typed) if typed else None
    return end is not None and _amount_at(lines, end)


def _run_end(lines: list[_Line], start: int, typed: bool) -> int | None:
    """Where the lines with no amount from `start` that belong to the list end; None if they do not belong to it.

    They do when an amount, a method heading or nutrition facts follow them. With none of these, only in typed text,
    up to the end of their paragraph, a sentence, a numbered step or a heading; a page's text goes on into its footer.
    Before a method heading, typed lines are kept whatever they look like, and counts of time or readers passed over.
    """
    if start >= len(lines):
        return None
    first = lines[start]
    if (
        first.parsed is not None
        and not first.noise
        and not _NUMBERED.fullmatch(first.text)
        and _amount_at(lines, start + 1)
    ):
        return start + 1  # one line between two amounts, even one that ends in a stop
    ahead = first.method_ahead
    end = None  # where the paragraph ends, once a blank line is passed
    index = start
    while index < len(lines):
        line = lines[index]
        if line.amount or _is_method_heading(line.text) or _is_nutrition(line.text):
            return index if index > start else None
        if _is_colon_heading(line.text) and _amount_at(lines, index + 1):
            return index if index > start else None
        if _is_heading(line.text):
            break
        if (line.noise and not ahead) or (_reads_as_step(line) and not (typed and ahead)):
            break
        if end is None and line.after_blank and not lines[index - 1].after_blank:
            end = index
        index += 1
    if ahead:
        end = index  # the method is still to come: a blank line ends nothing
    elif not typed:
        return None
    elif end is None:
        end = index
    return end if end > start else None


def _reads_as_step(line: _Line) -> bool:
    """Whether a line with no amount is a sentence, a numbered step or a long line, not a name in a list."""
    return line.parsed is None or _NUMBERED.fullmatch(line.text) is not None or _is_sentence(line.text, strict=True)


def _read_block(lines: list[_Line], index: int, group: str | None, blocks: list, typed: bool) -> int:
    """Read one block's lines from `index`, a sub-heading starting a new group; return where it stopped."""
    current: list[int] = []
    blocks.append((group, current))
    while index < len(lines):
        line = lines[index]
        if _is_method_heading(line.text) or _is_ingredient_heading(line.text) or _is_nutrition(line.text):
            break
        if _is_colon_heading(line.text):
            if not _amount_at(lines, index + 1) and not _names_follow(lines, index, typed):
                break
            current = []
            blocks.append((_group_label(line.text), current))
        elif line.amount:
            current.append(index)
        elif (end := _run_end(lines, index, typed)) is not None:
            # "salt", "zest of 1 lemon": no amount, but in the list. A count of time or readers is no ingredient.
            current += [at for at in range(index, end) if not lines[at].noise]
            index = end
            continue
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
    return _run_end(lines, after, typed) is not None


# ---- the method ----


def _steps(lines: list[_Line], blocks: list[tuple[str | None, list[int]]]) -> list[dict[str, Any]]:
    """The method's steps: those under each method heading that follows a block, in order; else after the last one.

    A recipe of parts may give each its own method after its own ingredients ("for the base … method … for the
    cream … method"), so each gap between one block and the next is looked at for a heading.
    """
    found: list[str] = []
    for number, (_, indexes) in enumerate(blocks):
        end = blocks[number + 1][1][0] if number + 1 < len(blocks) else len(lines)
        for index in range(indexes[-1] + 1, end):
            if _is_method_heading(lines[index].text):
                found += _method([line.text for line in lines[index + 1 : end]], headed=True)
                break
    if not found:
        found = _method([line.text for line in lines[blocks[-1][1][-1] + 1 :]], headed=False)
    return [_step(text) for text in found[: draft_schema.MAX_STEPS]]


def _method(texts: list[str], *, headed: bool) -> list[str]:
    """The steps in one stretch of text after the ingredients: numbered, else sentences."""
    first = next((text for text in texts if not (headed and _is_part_heading(text))), None)
    if first is not None and _NUMBERED.fullmatch(first):
        return _numbered(texts)
    return _paragraphs(texts, draft_schema.MAX_STEPS if headed else MAX_UNHEADED_STEPS, headed)


def _is_part_heading(text: str) -> bool:
    """A part's sub-heading inside a method ("For the cream:"): passed over, unlike a notes heading."""
    return _is_colon_heading(text) and not _is_notes_heading(text)


def _numbered(texts: list[str]) -> list[str]:
    """Numbered steps in order; a line between two joins the one before; anything after the last is not read.

    A part's sub-heading is passed over, and numbering may start again at 1 after one.
    """
    steps: list[str] = []
    pending: list[str] = []  # unnumbered lines since the last numbered one
    counted = 0  # steps numbered since the last sub-heading
    after_part = False
    for text in texts:
        numbered = _NUMBERED.fullmatch(text)
        if numbered is not None and (int(numbered[1]) == counted + 1 or after_part and int(numbered[1]) == 1):
            if steps and pending:
                steps[-1] = ' '.join([steps[-1], *pending])
            pending = []
            counted = 1 if after_part and int(numbered[1]) == 1 else counted + 1
            after_part = False
            steps.append(numbered[2])
        elif _is_part_heading(text) and not pending:
            after_part = True
        elif _is_heading(text) or len(pending) >= 3:
            break
        else:
            pending.append(text)
        if len(steps) >= draft_schema.MAX_STEPS:
            break
    return steps


def _paragraphs(texts: list[str], limit: int, headed: bool) -> list[str]:
    """Each line that reads as a sentence, up to the first that does not.

    Under a method heading, a part's sub-heading ("For the cream:") is passed over, and a notes heading ends it;
    without one, any heading ends it.
    """
    steps = []
    for text in texts:
        if len(steps) >= limit:
            break
        if _is_heading(text):
            if headed and _is_part_heading(text):
                continue
            break
        if not _is_sentence(text, strict=not headed):
            break
        steps.append(text)
    return steps


def _is_sentence(text: str, *, strict: bool) -> bool:
    """Whether a line reads as a step: it ends like a sentence or has a few words; without a heading, both."""
    ends = _SENTENCE_END.search(text) is not None
    words = len(text.split()) >= _MIN_SENTENCE_WORDS
    return ends and words if strict else ends or words


def _step(text: str) -> dict[str, Any]:
    step = {
        'text': text,
        'duration_s': None,
        'temperature': None,
        'temperature_unit': None,
        'confidence': {'text': _MEDIUM},
        'suggested_inputs': [],
        'checked': [],  # the cook's, in review (#220)
        'input_lines': [],
        'input_steps': [],
        'portions': [],
        'photos': [],  # named once they are stored (#310)
    }
    if len(text) > draft_schema.MAX_TEXT:
        step['text'] = text[: draft_schema.MAX_TEXT].rstrip()
        step['confidence']['text'] = _LOW
    return step


# ---- title and confidence ----


def _clean_title(title: str | None) -> str | None:
    if title is None:
        return None
    title = ' '.join(draft_schema.clean_text(title).split())
    return title[:MAX_TITLE].rstrip() or None


def _title_before(lines: list[_Line], first_ingredient: int) -> str | None:
    """The nearest line before the first ingredient that reads as a title: short, no digit, heading or sentence."""
    for line in reversed(lines[max(0, first_ingredient - _TITLE_LOOKBACK) : first_ingredient]):
        text = line.text
        if (
            len(text) <= MAX_TITLE
            and not _is_heading(text)
            and not any(ch.isdigit() for ch in text)
            and not _SENTENCE_END.search(text)
        ):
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
