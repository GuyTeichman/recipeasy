"""Reading a recipe out of plain text into a draft (#173): typed or pasted text, or a page with no schema.org data.

No model is asked: the text is split by its headings and its lines read by the ingredient-line parser (#42).

- **Ingredient blocks** start at a heading that names them ("Ingredients", "מצרכים", "רכיבים", "חומרים"), or at
  a line ending in a colon ("For the icing:", "לפבלובה:") followed right away by a line with an amount. A colon
  line inside a block starts a new group, labelled by it ("לקרם:" is the group "קרם": Hebrew's ל, "for", is
  dropped, as the label names the part, not what it is for). A block runs while its lines have an amount (a
  number, an amount word, "to taste"); a line without one is kept only between two that have one, so a block
  ends at two lines in a row with no amount, at a long line, or at the next heading. A line counting time, money
  or readers ("24 minutes", "11.4K views") has no amount here.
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
`MAX_CANDIDATE_LENGTH` characters parsed, each once.
"""

import re
from dataclasses import dataclass
from typing import Any

from recipeasy.domain import draft as draft_schema
from recipeasy.domain.ingredient_parser import ParseStatus, parse_ingredient_line
from recipeasy.domain.schema_org import draft_line, infer_draft_region

__all__ = [
    'MAX_CANDIDATE_LENGTH',
    'MAX_INPUT_CHARS',
    'MAX_TEXT_LINES',
    'MAX_UNHEADED_STEPS',
    'NO_INGREDIENTS',
    'TextDraft',
    'text_draft',
]

MAX_INPUT_CHARS = 200_000  # past a typed recipe (100 000) and a page's text; the rest is not read
MAX_TEXT_LINES = 3_000  # lines of it read
MAX_CANDIDATE_LENGTH = 200  # longer lines are prose, never an ingredient or a heading: not parsed
MAX_UNHEADED_STEPS = 30  # steps read after the ingredients when no heading names the method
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
        *('dollars', 'euros', 'pounds sterling', 'שקלים', 'ש"ח', 'שח', '₪'),
    }
)
_NUMBERED = re.compile(r'(\d{1,2})\s*[.)]\s+(\S.*)')
_SENTENCE_END = re.compile(r'[.!?)]$')
_HEBREW_FOR = re.compile(r'ל(?=[א-ת]{2})')


@dataclass(frozen=True)
class TextDraft:
    """What reading the text gave: a draft (version 1), or None with the reason none could be read."""

    draft: dict[str, Any] | None
    problem: str | None = None


@dataclass
class _Line:
    text: str
    parsed: Any = None  # the parse, for a line short enough to be an ingredient
    amount: bool = False  # parsed with an amount: a number, an amount word or "to taste"


def text_draft(text: str, *, title: str | None = None, source: str | None = None) -> TextDraft:
    """The draft plain text gives, or none with a reason; `title` is the page's own, if it has one."""
    lines = _read_lines(text)
    blocks = _ingredient_blocks(lines)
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
    last = blocks[-1][1][-1]
    draft['steps'] = _steps(lines, last)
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
    lines = []
    for raw in draft_schema.clean_text(text[:MAX_INPUT_CHARS]).split('\n'):
        line = ' '.join(raw.split())
        if not line:
            continue
        if len(lines) >= MAX_TEXT_LINES:
            break
        read = _Line(line)
        if len(line) <= MAX_CANDIDATE_LENGTH and not _is_heading(line):
            parsed = parse_ingredient_line(line)
            read.parsed = parsed
            read.amount = (
                parsed.status is ParseStatus.PARSED
                and parsed.quantity_text is not None
                and (parsed.name or '').casefold() not in _NOT_INGREDIENTS
            )
        lines.append(read)
    return lines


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


def _is_heading(line: str) -> bool:
    return _is_ingredient_heading(line) or _is_method_heading(line) or _is_colon_heading(line)


def _group_label(line: str) -> str | None:
    """A colon heading as a group label: "For the icing:" is "For the icing", "לקרם:" is "קרם"."""
    label = line.removesuffix(':').strip()
    label = _HEBREW_FOR.sub('', label, count=1) if _HEBREW_FOR.match(label) else label
    return label or None


# ---- ingredient blocks ----


def _ingredient_blocks(lines: list[_Line]) -> list[tuple[str | None, list[int]]]:
    """Each run of ingredient lines, as (group label, indexes into `lines`), in order."""
    blocks: list[tuple[str | None, list[int]]] = []
    index = 0
    while index < len(lines):
        line = lines[index].text
        if _is_ingredient_heading(line):
            index = _read_block(lines, index + 1, None, blocks)
        elif _is_colon_heading(line) and _amount_at(lines, index + 1):
            index = _read_block(lines, index + 1, _group_label(line), blocks)
        else:
            index += 1
    return [block for block in blocks if block[1]]


def _amount_at(lines: list[_Line], index: int) -> bool:
    return index < len(lines) and lines[index].amount


def _read_block(lines: list[_Line], index: int, group: str | None, blocks: list) -> int:
    """Read one block's lines from `index`, a sub-heading starting a new group; return where it stopped."""
    current: list[int] = []
    blocks.append((group, current))
    while index < len(lines):
        line = lines[index]
        if _is_method_heading(line.text) or _is_ingredient_heading(line.text):
            break
        if _is_colon_heading(line.text):
            if not _amount_at(lines, index + 1):
                break
            current = []
            blocks.append((_group_label(line.text), current))
        elif line.amount:
            current.append(index)
        elif line.parsed is not None and line.parsed.status is ParseStatus.PARSED and _amount_at(lines, index + 1):
            current.append(index)  # "zest of 1 lemon": no amount, but between two lines that have one
        else:
            break
        index += 1
    return index


# ---- the method ----


def _steps(lines: list[_Line], last_ingredient: int) -> list[dict[str, Any]]:
    """The method's steps: after its heading if one follows the ingredients, else after the last ingredient."""
    start, headed = last_ingredient + 1, False
    for index in range(last_ingredient + 1, len(lines)):
        if _is_method_heading(lines[index].text):
            start, headed = index + 1, True
            break
    texts = [line.text for line in lines[start:]]
    if texts and _NUMBERED.fullmatch(texts[0]):
        found = _numbered(texts)
    else:
        found = _paragraphs(texts, draft_schema.MAX_STEPS if headed else MAX_UNHEADED_STEPS, headed)
    return [_step(text) for text in found[: draft_schema.MAX_STEPS]]


def _numbered(texts: list[str]) -> list[str]:
    """Numbered steps in order from 1; a line between two joins the one before; anything after the last is not read."""
    steps: list[str] = []
    pending: list[str] = []  # unnumbered lines since the last numbered one
    for text in texts:
        numbered = _NUMBERED.fullmatch(text)
        if numbered is not None and int(numbered[1]) == len(steps) + 1:
            if steps and pending:
                steps[-1] = ' '.join([steps[-1], *pending])
            pending = []
            steps.append(numbered[2])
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
            if headed and _is_colon_heading(text) and not _is_notes_heading(text):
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
