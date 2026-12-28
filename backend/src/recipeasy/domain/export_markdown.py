"""The readable half of an export (#49): each recipe and named variant as a Markdown file, and an index.

Markdown is for people, never read back: `recipeasy.json` is the export's data. A file shows what the cook wrote,
resolved for a variant (its patch applied to its base): the title, what it makes, servings, times, complexity, tin,
region, source and manual tags; the lines as typed, with their grams in brackets where known, each ingredient named
as the recipe view names it (#124: "4 eggs", "200 g butter"); a sub-recipe line
linking to that recipe's (or variant's) file; numbered steps, with their photos as relative links into the zip's
`photos/`; then the description and notes.

Derived diet and allergen tags are left out: a file that outlives the app cannot be updated when an ingredient's
flags change, and a tag read later as a claim must not go stale (AGENTS.md rule 7). A variant whose patch has stale
operations starts by saying how many could not be applied, and why. A variant whose patch cannot be read has no file;
the index lists it as unreadable.

Text is the cook's (or an imported page's), so it is escaped: Markdown punctuation that would turn it into a link,
an image, HTML or a heading is backslash-escaped, which a renderer shows as the plain character (rule 8).
"""

import math
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal

from recipeasy.domain.display import (
    DisplayPreference,
    display_line,
    display_multiple,
    display_quantity,
    display_servings,
    name_follows_count,
    number_text,
    typed_amount,
)
from recipeasy.domain.inflection import counted_name, fold_unit, line_name
from recipeasy.domain.patch import StaleOperation, StaleReason
from recipeasy.domain.recipe import IngredientLine, Recipe, Step, asks_for_multiple
from recipeasy.domain.units import GRAM, Dimension, Quantity, Unit, UnknownUnitError, get_unit

__all__ = [
    'FOLDER',
    'NEEDS_REVIEW',
    'OK',
    'UNREADABLE',
    'UNRESOLVABLE',
    'IndexEntry',
    'RecipeFile',
    'file_names',
    'index_markdown',
    'recipe_markdown',
]

FOLDER = 'markdown'
OK = 'ok'
NEEDS_REVIEW = 'needs review'
UNREADABLE = 'unreadable (made by a newer Recipeasy, or damaged)'
UNRESOLVABLE = 'its changes could not be applied'
_SLUG_LENGTH = 60

_THIRDS = {1 / 3: '⅓', 2 / 3: '⅔'}
_COMMON = _THIRDS | {1 / 8: '⅛', 1 / 4: '¼', 3 / 8: '⅜', 1 / 2: '½', 5 / 8: '⅝', 3 / 4: '¾', 7 / 8: '⅞'}

_SIZES = {'each': '', 's': 'small', 'm': 'medium', 'l': 'large', 'xl': 'extra large'}
_REGIONS = {'us': 'US', 'eu': 'EU/UK'}

_OPERATIONS = {
    'replace_line': 'change a line',
    'add_line': 'add a line',
    'remove_line': 'remove a line',
    'rescale_line': 'rescale a line',
    'switch_sub_variant': "switch a sub-recipe's variant",
    'replace_step': 'change a step',
    'add_step': 'add a step',
    'remove_step': 'remove a step',
    'add_tag': 'add a tag',
    'remove_tag': 'remove a tag',
    'set_meta': "change the recipe's details",
}
_TARGETS = {
    'line_id': 'line',
    'after_line_id': 'line',
    'step_id': 'step',
    'after_step_id': 'step',
    'tag_id': 'tag',
    'variant_id': 'variant',
}
_REASONS = {
    StaleReason.NOT_A_SUB_RECIPE_LINE: 'the line it switches no longer names a sub-recipe',
    StaleReason.NOT_A_VARIANT_OF_THE_SUB_RECIPE: "the variant it picks is not one of that sub-recipe's",
    StaleReason.INPUT_NOT_EARLIER: 'a step it uses no longer comes before it',
    StaleReason.AMOUNT_NOT_CONVERTIBLE: "a step's amount of a line cannot be put in the line's unit",
    StaleReason.OUT_OF_RANGE: 'an amount would be too large or too small',
}

# Inline punctuation that makes links, images, emphasis, code or HTML; escaped wherever it appears.
_INLINE = re.compile(r'([\\`*_\[\]<>])')
# What starts a heading, quote, list, table or rule at the start of a line.
_BLOCK_START = re.compile(r'^(\s*)(#{1,6}(?=\s|$)|[-+=~](?=[\s=~-]|$)|\d{1,9}[.)](?=\s|$))')


@dataclass(frozen=True)
class RecipeFile:
    """One file: a recipe, or a variant resolved on its base, with what it links to."""

    recipe: Recipe  # resolved: lines with their ingredient names and grams, tags with their names
    variant_name: str | None = None  # None for a base recipe
    variant_source: str | None = None  # a variant's own source (#286); `recipe.source` is its base's
    base_file: str | None = None  # a variant's base's file name
    stale: tuple[StaleOperation, ...] = ()  # a variant's operations that could not be applied


@dataclass(frozen=True)
class IndexEntry:
    """A base recipe in the index, with its variants: (name, file name or None, status).

    A status is OK or NEEDS_REVIEW; for a variant with no file, why it has none.
    """

    title: str
    file: str
    variants: tuple[tuple[str, str | None, str], ...] = ()


def file_names(entries: Sequence[tuple[str, str]]) -> dict[str, str]:
    """A file name per id, from (id, title) pairs: `<slug>-<first 8 of the id>.md`, the whole id if that is taken.

    The slug keeps letters and digits of any script, lowercased, other runs as one hyphen, at most 60 characters,
    so a name is readable and never a path.
    """
    names: dict[str, str] = {}
    taken: set[str] = set()
    for entry_id, title in entries:
        slug = _slug(title)
        name = f'{slug}-{entry_id[:8]}.md'
        if name in taken:
            name = f'{slug}-{entry_id}.md'
        taken.add(name)
        names[entry_id] = name
    return names


def index_markdown(entries: Sequence[IndexEntry]) -> str:
    """`index.md`: every recipe, its variants under it, each a link to its file."""
    out = [
        '# Recipeasy export',
        '',
        'Every recipe, with its variants under it. These files are for reading; `recipeasy.json` holds the data.',
        '',
    ]
    for entry in entries:
        out.append(f'- [{_inline(entry.title)}]({entry.file})')
        for name, file, status in entry.variants:
            if file is None:
                out.append(f'  - {_start(_inline(name))}: {status}, so not shown here')
            else:
                out.append(f'  - [{_inline(name)}]({file})' + (' (needs review)' if status == NEEDS_REVIEW else ''))
    return '\n'.join(out) + '\n'


def recipe_markdown(
    page: RecipeFile,
    *,
    links: Mapping[tuple[str, str | None], tuple[str, str | None]],
    densities: Mapping[str, float | None],
    plurals: Mapping[str, str | None] | None = None,
) -> str:
    """One recipe's or variant's file.

    `links` maps (recipe id, variant id or None) to the title a sub-recipe line shows and its file (None when the
    variant has no file); `densities` gives each ingredient's density, to weigh a line measured by volume; `plurals`
    each ingredient's stored plural, for a name that follows a count above 1 (none: the English rule's).
    """
    recipe = page.recipe
    out = [f'# {_inline(recipe.title)}' + (f': {_inline(page.variant_name)}' if page.variant_name else '')]
    if page.variant_name is None and recipe.aliases:  # a recipe's other names (#268); a variant has its own name
        out += ['', 'Also known as: ' + ', '.join(_inline(alias) for alias in recipe.aliases)]
    # A variant's own source, credited beside its base's; the same source is said once, as the base's.
    base_source = (recipe.source or '').strip()
    credited = page.variant_source if page.variant_source != base_source else None
    if page.base_file is not None:
        base = f'[{_inline(recipe.title)}]({page.base_file})'
        if credited:
            of = f' (source: {_inline(base_source)})' if base_source else ''
            out += ['', f'Variant by: {_inline(credited)} · based on {base}{of}.']
        else:
            out += ['', f'A variant of {base}.']
    if page.stale:
        count = len(page.stale)
        changes = '1 change' if count == 1 else f'{count} changes'
        out += ['', f'**Needs review: {changes} could not be applied.**', '']
        out += [
            f'- Change {stale.index + 1} ({_OPERATIONS[stale.operation.op]}): {_reason(stale)}.' for stale in page.stale
        ]
    if recipe.photo:
        out += ['', f'![{_inline(recipe.title)}](../{recipe.photo})']
    facts = _facts(replace(recipe, source=None) if credited else recipe)
    if facts:
        out += ['', *(f'- {fact}' for fact in facts)]
    if recipe.lines:
        out += ['', '## Ingredients']
        group: str | None = None
        for index, line in enumerate(recipe.lines):
            if line.group_label != group or index == 0:
                group = line.group_label
                if group:
                    out += ['', f'### {_inline(group)}']
                out.append('')
            out.append(f'- {_start(_line(line, links, densities, plurals or {}))}')
    if recipe.steps:
        out += ['', '## Steps', '']
        for number, step in enumerate(recipe.steps, start=1):
            out.append(_step(number, step))
    for heading, text in (('Description', recipe.description), ('Notes', recipe.notes)):
        if text and text.strip():
            out += ['', f'## {heading}', '', _block(text)]
    return '\n'.join(out) + '\n'


def _facts(recipe: Recipe) -> list[str]:
    facts: list[str] = []
    if recipe.yield_label:
        facts.append(f'Makes: {_inline(recipe.yield_label)}')
    elif recipe.yield_quantity is not None and recipe.yield_unit is not None:
        facts.append(f'Makes: {_inline(_entered(recipe.yield_quantity, recipe.yield_unit))}')
    for extra in recipe.extra_yields:  # the same batch in other terms (#257)
        besides = '; '.join(_inline(text) for text in (extra.note, extra.tin) if text)
        facts.append(
            f'Or makes: {_inline(_entered(extra.quantity, extra.unit))}' + (f' ({besides})' if besides else '')
        )
    servings = display_servings(recipe.servings_low, recipe.servings_high)
    if servings is not None:
        facts.append(f'Serves: {servings}')
    if recipe.work_time_s is not None:
        facts.append(f'Work time: {_duration(recipe.work_time_s)}')
    if recipe.total_time_s is not None:
        facts.append(f'Total time: {_duration(recipe.total_time_s)}')
    if recipe.complexity is not None:
        facts.append(f'Complexity: {recipe.complexity} of 10')
    if recipe.tin_size:
        facts.append(f'Tin: {_inline(recipe.tin_size)}')
    if recipe.region is not None:
        facts.append(f'Region: {_REGIONS[recipe.region]}' + (' (inferred)' if recipe.region_inferred else ''))
    if recipe.measured_weight_g is not None:
        facts.append(f'Weighs: {_grams(recipe.measured_weight_g)}')
    if recipe.source:
        facts.append(f'Source: {_inline(recipe.source)}')
    if recipe.tags:
        facts.append('Tags: ' + ', '.join(_inline(tag.name) for tag in sorted(recipe.tags, key=lambda t: t.name)))
    return facts


def _line(
    line: IngredientLine,
    links: Mapping[tuple[str, str | None], tuple[str, str | None]],
    densities: Mapping[str, float | None],
    plurals: Mapping[str, str | None],
) -> str:
    counted = None
    if line.sub_recipe_id is not None:
        title, file = links[(line.sub_recipe_id, line.sub_recipe_variant_id)]
        name = f'[{_inline(title)}]({file})' if file else _inline(title)
    else:
        stored = line.ingredient_name or ''
        counted = _name_follows_count(line, stored)
        if counted is None:
            name = _inline(line_name(stored))
        else:
            plural = plurals.get(line.ingredient_id) if line.ingredient_id is not None else None
            name = _inline(counted_name(stored, plural, counted[1]))
    if asks_for_multiple(line) and line.quantity is not None:
        text = f'{_inline(_multiple(line.quantity))} {name}'
    else:
        size = _SIZES.get(line.item_size or 'each', '')
        shown = _inline(counted[0]) if counted is not None else _amount(line)
        amount = ' '.join(part for part in (shown, size) if part)
        text = f'{amount} {name}' if amount else name
    if line.prep_note:
        text += f', {_inline(line.prep_note)}'
    grams = _line_grams(line, densities)
    if grams is not None:
        text += f' ({grams})'
    if line.optional:
        text += ' (optional)'
    return text


def _name_follows_count(line: IngredientLine, name: str) -> tuple[str, float] | None:
    """The amount a line's name follows directly, and the count deciding the name's number; None for any other line.

    As the recipe view reads it (`display.name_follows_count`): a bare count, `piece`, or a count unit that is the
    name's own noun ("2 eggs" of Egg reads "2 eggs", not "2 egg Egg"); any other line keeps its amount as typed. An
    unscaled line keeps its typed text, less a last word naming its unit, so the noun is said once ("1 1/2 eggs",
    "about 2-3 eggs"); a rescaled one, whose typed text is stale, is shown by its number as the app rounds it ("6").
    """
    if not name or line.quantity is None:
        return None
    try:
        shown = display_line(line, DisplayPreference.AS_ENTERED)
    except (UnknownUnitError, ValueError):
        return None
    follows = None if shown is None else name_follows_count(shown, name)
    if follows is None:
        return None
    number, count = follows[0].text, follows[1]
    if line.scaled_by != 1:
        return number, count
    if not line.quantity_text:
        return _entered(line.quantity, None), line.quantity
    if line.unit is None or not line.unit.strip():
        return line.quantity_text, count
    words = line.quantity_text.split()
    unit = get_unit(line.unit)  # known: display_line read it
    named = [_names(word, unit) for word in words]
    if named[-1] and len(words) > 1:
        return ' '.join(words[:-1]), count
    return (line.quantity_text, count) if not any(named) else (number, count)


def _names(word: str, unit: Unit) -> bool:
    """Whether a typed word ("eggs", "Cloves.") is `unit`'s own word."""
    try:
        return get_unit(word.strip('().,')) == unit
    except UnknownUnitError:
        return False


def _amount(line: IngredientLine) -> str:
    """The amount as typed ("1½ cups", "a pinch"); for a line a patch rescaled, its new amount, and for one with
    no typed text, the number and unit entered.

    The typed text is the base's once a line is rescaled (`display`: it is stale), so a rescaled line is
    shown from its quantity and unit, rounded as the app shows them ("2 cups", "1½–3 eggs").
    """
    typed = line.quantity_text
    if line.scaled_by == 1 and typed is None and line.quantity is not None:
        return _inline(_entered(line.quantity, line.unit))
    if line.scaled_by != 1 and line.quantity is not None:
        try:
            shown = display_line(line, DisplayPreference.AS_ENTERED)
        except (UnknownUnitError, ValueError):
            shown = None
        if shown is not None:
            return _inline(shown.text)
        typed = number_text(line.quantity)
    if typed is None or not typed.strip():
        return _inline(line.unit.strip() if line.unit else '')
    # Text that already names its unit ("2 sprigs", "1 cup" of us_cup) is not followed by it again (#148).
    return _inline(typed_amount(typed, line.unit, line.quantity))


def _line_grams(line: IngredientLine, densities: Mapping[str, float | None]) -> str | None:
    """A line's grams, when it is not typed in a weight already and they are known."""
    if line.normalised_quantity is None or asks_for_multiple(line):
        return None
    try:
        if line.unit and get_unit(line.unit).dimension == Dimension.MASS:
            return None
    except UnknownUnitError:
        pass
    if line.normalised_unit == 'g':
        return _grams(line.normalised_quantity)
    density = densities.get(line.ingredient_id) if line.ingredient_id else None
    grams = line.normalised_quantity * density if density else None
    return _grams(grams) if grams is not None and math.isfinite(grams) else None  # 1.5e308 ml of syrup: unknown


def _step(number: int, step: Step) -> str:
    extras: list[str] = []
    if step.duration_s is not None:
        extras.append(_duration(step.duration_s))
    if step.temperature is not None and step.temperature_unit is not None:
        extras.append(f'{number_text(step.temperature)} °{step.temperature_unit}')
    marker = f'{number}. '
    lines = _block(step.text).split('\n')
    text = '\n'.join([lines[0], *(' ' * len(marker) + rest if rest else rest for rest in lines[1:])])
    if extras:
        text += f' ({", ".join(extras)})'
    out = [marker + text]
    for photo in step.photos:
        caption = _inline(photo.caption or f'Step {number}')
        out.append(' ' * len(marker) + f'![{caption}](../{photo.path})')
    return '\n'.join(out)


def _reason(stale: StaleOperation) -> str:
    if stale.reason in _REASONS:
        return _REASONS[stale.reason]
    if stale.reason == StaleReason.ALREADY_PRESENT:
        return f'the recipe already has the {"line" if stale.operation.op == "add_line" else "step"} it adds'
    op = stale.operation
    for field, what in _TARGETS.items():
        if getattr(op, field, None) == stale.missing_id:
            return f'the {what} it refers to is no longer in the recipe'
    body = getattr(op, 'line', None)
    if body is not None and stale.missing_id in (
        getattr(body, 'ingredient_id', None),
        getattr(body, 'sub_recipe_id', None),
    ):
        return 'the ingredient or recipe it uses is gone'
    return 'something it refers to is no longer in the recipe'


def _duration(seconds: int) -> str:
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    parts = [f'{hours} h' if hours else '', f'{minutes} min' if minutes else '', f'{secs} s' if secs else '']
    return ' '.join(part for part in parts if part) or '0 min'


def _grams(grams: float) -> str:
    return display_quantity(Quantity(grams, GRAM), DisplayPreference.METRIC_WEIGHT).text


def _entered(quantity: float, unit: str | None) -> str:
    """A number and unit as the cook entered them where no typed text was kept, never rounded: "1.1 lb", "3 כוסות".

    A third, which no decimal is, reads as its fraction. A unit in the recipe page's own word, or stored by the
    table's id ("us_cup"), is named as the page names it: "2 cups", "0.9 cup".
    """
    if quantity >= 1e15:
        number = number_text(quantity)  # an absurd amount: its 300 digits would say no more
    else:
        # 15 digits: all a float holds of a typed decimal, without its error (0.1 + 0.2 is 0.3)
        number = _fraction(quantity, _THIRDS) or f'{Decimal(f"{quantity:.15g}"):f}'
    if unit is None or not unit.strip():
        return number
    named = typed_amount(number, unit, quantity)
    word = unit.strip()
    label = named.removeprefix(f'{number} ')
    return named if '_' in word or fold_unit(label) == fold_unit(word) else f'{number} {word}'


def _multiple(quantity: float) -> str:
    """A multiple of a recipe: "⅓×" when it is exactly a common fraction, else as the recipe page shows it, "0.4×"."""
    fraction = _fraction(quantity, _COMMON)
    return display_multiple(quantity).text if fraction is None else f'{fraction}×'


def _fraction(value: float, glyphs: Mapping[float, str]) -> str | None:
    """ "⅓", "1⅔": the value when what follows its whole part is one of `glyphs`, up to float error; else None."""
    whole = math.floor(value)
    glyph = next((g for part, g in glyphs.items() if abs(value - whole - part) < 1e-9), None)
    return None if glyph is None else f'{whole or ""}{glyph}'


def _slug(title: str) -> str:
    text = unicodedata.normalize('NFKC', title).casefold()
    # Combining marks (a Devanagari vowel sign) belong to their letter.
    kept = (c if c.isalnum() or unicodedata.category(c).startswith('M') else '-' for c in text)
    slug = re.sub(r'-+', '-', ''.join(kept)).strip('-')
    return slug[:_SLUG_LENGTH].strip('-') or 'recipe'


def _inline(text: str) -> str:
    """Text on one line with the punctuation that would make Markdown of it escaped."""
    return _INLINE.sub(r'\\\1', ' '.join(text.split()))


def _start(text: str) -> str:
    """Text placed at the start of a line or list item, escaped where it would open a heading or another list."""
    return _BLOCK_START.sub(lambda m: m.group(1) + m.group(2)[:-1] + '\\' + m.group(2)[-1], text)


def _block(text: str) -> str:
    """Paragraphs of text: each line escaped inline and at its start, blank lines kept as paragraph breaks."""
    lines: list[str] = []
    for raw in text.strip().splitlines():
        line = _INLINE.sub(r'\\\1', raw.rstrip())
        lines.append(_start(line))
    return '\n'.join(lines)
