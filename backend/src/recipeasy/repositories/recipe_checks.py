"""What a recipe must pass before it is written, against what is stored: ids, references, names and cycles.

`check` is the whole of a recipe save's; a variant's patch lines pass `check_line_references`, and its free text (its
lines', steps' and own details', #287) `check_patch_texts`, and its own yields the recipe's yield rules once resolved
(`check_variant_yields`; a base edit, `check_variants_keep_their_yields`). Amounts of a sub-recipe are checked in
`sub_recipe_amounts`.
"""

import json
import math
import sqlite3
from collections.abc import Collection, Sequence
from dataclasses import replace

from recipeasy.domain.catalogue import Region
from recipeasy.domain.errors import CycleError, InUseError, InvalidFieldError
from recipeasy.domain.limits import MAX_SOURCE
from recipeasy.domain.patch import (
    AddLine,
    AddStep,
    Operation,
    ReplaceLine,
    ReplaceStep,
    SetMeta,
    check_own_yields,
    line_from_body,
    own_yields,
    parse_operations,
    sets_own_yields,
)
from recipeasy.domain.recipe import (
    LINE_TEXT_CAPS,
    RECIPE_TEXT_CAPS,
    IngredientLine,
    Recipe,
    Step,
    check_line_text_lengths,
    check_step_text_length,
    check_text_length,
    normalise_line,
    recipe_name_key,
    validate_recipe,
    validate_yields,
)
from recipeasy.domain.scaling import is_weight_unit
from recipeasy.domain.variant import Variant
from recipeasy.repositories import catalogue, patch_uses, tags
from recipeasy.repositories.sub_recipe_amounts import check_sub_recipe_amount, check_sub_recipe_amounts, extra_yields_of


def check(
    conn: sqlite3.Connection, recipe: Recipe, minted_ids: Collection[str], *, before: Recipe | None = None
) -> None:
    """Refuse the save, naming the field, before anything is written; `before` is the stored recipe it replaces."""
    validate_recipe(recipe, before=before)
    _check_ids(conn, recipe.id, 'ingredient_line', 'lines', 'line', recipe.lines, minted_ids)
    _check_ids(conn, recipe.id, 'step', 'steps', 'step', recipe.steps, minted_ids)
    for index, line in enumerate(recipe.lines):
        if line.ingredient_id is not None and not _exists(conn, 'ingredient', line.ingredient_id):
            raise InvalidFieldError(('lines', index, 'ingredient_id'), f'no ingredient with id {line.ingredient_id}')
        if line.sub_recipe_id is not None and not _exists(conn, 'recipe', line.sub_recipe_id):
            raise InvalidFieldError(('lines', index, 'sub_recipe_id'), f'no recipe with id {line.sub_recipe_id}')
        if line.sub_recipe_variant_id is not None:
            _check_variant_of_sub_recipe(conn, index, line)
    _check_normalised(conn, recipe)
    _check_cycles(conn, recipe)
    check_sub_recipe_amounts(conn, recipe)
    tags.check_tags(conn, recipe.tags)
    _check_names(conn, recipe)


def check_patch_texts(
    conn: sqlite3.Connection,
    variant: Variant,
    *,
    kept: tuple[Operation, ...] = (),
    kept_source: str | None = None,
) -> None:
    """Refuse free text a variant's patch puts in past its cap, as its base's own would be (#365), or a source past
    `MAX_SOURCE`. Text the base has, or the stored version (`kept`, `kept_source`), is left alone, as a recipe's is.

    A `set_meta`'s own texts (a description, notes, a tin size: v2, ADR-0007) have the recipe's caps; the caps are
    this save rule, not the format's, so a later cap never makes a stored patch unreadable.
    """
    rows = conn.execute(
        'SELECT group_label, unit, prep_note FROM ingredient_line WHERE recipe_id = ?', (variant.base_recipe_id,)
    ).fetchall()
    bodies = [op.line for op in kept if isinstance(op, AddLine | ReplaceLine)]
    stored = {
        name: {row[name] for row in rows} | {getattr(body, name) for body in bodies} for name, _, _ in LINE_TEXT_CAPS
    }
    texts = {
        row['text'] for row in conn.execute('SELECT text FROM step WHERE recipe_id = ?', (variant.base_recipe_id,))
    }
    texts |= {op.step.text for op in kept if isinstance(op, AddStep | ReplaceStep)}
    own = _kept_meta_texts(conn, variant.base_recipe_id, kept)
    for index, op in enumerate(variant.operations):
        if isinstance(op, AddLine | ReplaceLine):
            check_line_text_lengths(line_from_body(op.line, ''), ('operations', index, 'line'), kept=stored)
        elif isinstance(op, AddStep | ReplaceStep):
            check_step_text_length(op.step.text, ('operations', index, 'step', 'text'), kept=texts)
        elif isinstance(op, SetMeta):
            for name, cap, called in _META_TEXT_CAPS:
                if name in op.model_fields_set:
                    check_text_length(getattr(op, name), cap, ('operations', index, name), called, kept=own[name])
    check_text_length(variant.source, MAX_SOURCE, ('source',), 'the source', kept=(kept_source,))


_META_TEXT_CAPS = tuple(cap for cap in RECIPE_TEXT_CAPS if cap[0] in SetMeta.model_fields)
"""The recipe's free-text fields a `set_meta` can set, with their caps."""


def _kept_meta_texts(
    conn: sqlite3.Connection, base_recipe_id: str, kept: tuple[Operation, ...]
) -> dict[str, set[str | None]]:
    """Each text a `set_meta` sets -> the values a save leaves alone: the base's own, and the stored patch's."""
    names = [name for name, _, _ in _META_TEXT_CAPS]
    row = conn.execute(f'SELECT {", ".join(names)} FROM recipe WHERE id = ?', (base_recipe_id,)).fetchone()
    return {
        name: {row[name] if row is not None else None}
        | {getattr(op, name) for op in kept if isinstance(op, SetMeta) and name in op.model_fields_set}
        for name in names
    }


def check_variant_yields(
    conn: sqlite3.Connection, variant: Variant, operations: Sequence[Operation], *, kept: Sequence[Operation] = ()
) -> None:
    """Refuse a variant whose yields, as it resolves, break the recipe's yield rules (`recipe.validate_yields`): extra
    yields with no main yield, in batches, two in one measure, or one by weight beside a measured weight (#287).

    Its yields are its base's but for what its set_meta sets itself. The error is at the set_meta that sets the field
    at fault (`operations.<i>.<field>`), or, when the base's is at fault, the one that sets what it clashes with. As
    for a recipe, two yields in one measure that the stored version (`kept`) already resolved to are left alone.
    """
    if sets_own_yields(operations):  # else its yields are its base's, which passed these rules when it was saved
        check_own_yields(_base_yields(conn, variant.base_recipe_id), operations, kept=kept)


def check_variants_keep_their_yields(conn: sqlite3.Connection, recipe: Recipe) -> None:
    """Refuse a base edit that would break a variant's own yields under the recipe's yield rules, naming the variant
    (#287, the author's decision): a measured weight beside its own extra yield by weight, say, or no main yield
    beside its own extra yields. InUseError, as a yield change stranding a line is; the variant is the cook's to change.

    A variant whose patch this Recipeasy cannot read is left out: nothing can tell what it sets.
    """
    before = _base_yields(conn, recipe.id)
    fields = ('yield_quantity', 'yield_unit', 'yield_label', 'measured_weight_g', 'extra_yields')
    if all(getattr(before, name) == getattr(recipe, name) for name in fields):
        return  # an edit that keeps the yields never blocks on a variant broken before this rule
    rows = conn.execute(
        'SELECT name, format_version, operations FROM variant WHERE base_recipe_id = ? ORDER BY name_key, id',
        (recipe.id,),
    ).fetchall()
    for row in rows:
        try:
            operations = parse_operations(json.loads(row['operations']), row['format_version'])
        except ValueError:
            continue
        if not sets_own_yields(operations):
            continue
        resolved = replace(recipe, **own_yields(operations))
        try:
            validate_yields(resolved, before=replace(before, **own_yields(operations)))
        except InvalidFieldError as error:
            raise InUseError(_breaks_variant(f'variant {row["name"]!r} of {recipe.title!r}', resolved, error)) from None


def _breaks_variant(variant: str, resolved: Recipe, error: InvalidFieldError) -> str:
    """Why a base edit would break a variant's own yields, said of the variant: `resolved` is it on the edited base."""
    change = 'Change the variant first, or leave this recipe as it was'
    if error.loc == ('extra_yields',):
        return (
            f'{variant} gives extra yields of its own beside the main yield it keeps from this recipe, which this edit '
            f'takes away. {change}'
        )
    if len(error.loc) == 3 and error.loc[0] == 'extra_yields' and isinstance(error.loc[1], int):
        extra = resolved.extra_yields[error.loc[1]]
        said = f'{extra.quantity:g} {extra.unit}'
        if resolved.measured_weight_g is not None and is_weight_unit(extra.unit):
            return (
                f'{variant} has its own extra yield of {said}, a weight, and an amount by weight would be taken from '
                f'the measured weight this edit gives it instead. {change}'
            )
        return (
            f"{variant} has its own extra yield of {said}, which this edit's yield measures too, so an amount in "
            f'it could be taken from either. {change}'
        )
    return f'{variant} has yields of its own that this edit would break ({error.message}). {change}'


def _base_yields(conn: sqlite3.Connection, recipe_id: str) -> Recipe:
    """The stored recipe with its yields and measured weight, and nothing else the yield rules do not read."""
    row = conn.execute(
        'SELECT title, yield_quantity, yield_unit, yield_label, measured_weight_g FROM recipe WHERE id = ?',
        (recipe_id,),
    ).fetchone()
    return Recipe(
        id=recipe_id,
        title=row['title'],
        yield_quantity=row['yield_quantity'],
        yield_unit=row['yield_unit'],
        yield_label=row['yield_label'],
        measured_weight_g=row['measured_weight_g'],
        extra_yields=extra_yields_of(conn, [recipe_id]).get(recipe_id, ()),
    )


def _check_names(conn: sqlite3.Connection, recipe: Recipe) -> None:
    """Refuse a name another recipe has (#268): an alias that is another's title or alias, a title another's alias.

    Compared by `recipe_name_key`. Titles may repeat, as they always could; only an alias makes a name one recipe's.
    """
    others = conn.execute(
        'SELECT r.title, a.alias_key FROM recipe r LEFT JOIN recipe_alias a ON a.recipe_id = r.id WHERE r.id != ?',
        (recipe.id,),
    ).fetchall()
    titles = {recipe_name_key(row['title']): row['title'] for row in others}
    aliased = {row['alias_key']: row['title'] for row in others if row['alias_key'] is not None}
    title_key = recipe_name_key(recipe.title)
    if title_key in aliased:
        raise InvalidFieldError(('title',), f'{recipe.title!r} is another name of {aliased[title_key]!r}')
    for index, alias in enumerate(recipe.aliases):
        key = recipe_name_key(alias)
        if key in aliased:
            raise InvalidFieldError(('aliases', index), f'{alias!r} is already another name of {aliased[key]!r}')
        if key in titles:
            raise InvalidFieldError(('aliases', index), f'{alias!r} is the title of {titles[key]!r}')


def _check_ids(
    conn: sqlite3.Connection,
    recipe_id: str,
    table: str,
    field: str,
    kind: str,
    items: tuple[IngredientLine, ...] | tuple[Step, ...],
    minted_ids: Collection[str],
) -> None:
    """Every id must be newly minted or already belong to this recipe: stable ids are the app's, never the client's."""
    for index, item in enumerate(items):
        if item.id in minted_ids:
            continue
        row = conn.execute(f'SELECT recipe_id FROM {table} WHERE id = ?', (item.id,)).fetchone()
        if row is None:
            raise InvalidFieldError(
                (field, index, 'id'), f'no {kind} with id {item.id}; leave the id out for a new {kind}'
            )
        if row['recipe_id'] != recipe_id:
            raise InvalidFieldError((field, index, 'id'), f'{kind} {item.id} belongs to another recipe')


def _check_variant_of_sub_recipe(conn: sqlite3.Connection, index: int, line: IngredientLine) -> None:
    """A line's variant must exist and be a variant of the line's own sub-recipe."""
    row = conn.execute(
        'SELECT v.name, v.base_recipe_id, r.title FROM variant v JOIN recipe r ON r.id = v.base_recipe_id '
        'WHERE v.id = ?',
        (line.sub_recipe_variant_id,),
    ).fetchone()
    loc = ('lines', index, 'sub_recipe_variant_id')
    if row is None:
        raise InvalidFieldError(loc, f'no variant with id {line.sub_recipe_variant_id}')
    if row['base_recipe_id'] != line.sub_recipe_id:
        sub_title = conn.execute('SELECT title FROM recipe WHERE id = ?', (line.sub_recipe_id,)).fetchone()['title']
        raise InvalidFieldError(
            loc, f'{row["name"]!r} is a variant of {row["title"]!r}, not of the sub-recipe {sub_title!r}'
        )


def check_line_references(
    conn: sqlite3.Connection,
    line: IngredientLine,
    loc: tuple[str | int, ...],
    *,
    recipe_id: str,
    recipe_title: str,
    variant_id: str | None = None,
) -> None:
    """The database checks a line must pass to be part of the recipe `recipe_id`, refused at `loc` + the field.

    Its ingredient or sub-recipe exists; its grams are finite; its sub-recipe is not that recipe and
    does not contain it; its amount suits the sub-recipe's yield. A variant's patch lines pass them too,
    with `variant_id` naming that variant, which the sub-recipe must not contain either.
    """
    if line.ingredient_id is not None and not _exists(conn, 'ingredient', line.ingredient_id):
        raise InvalidFieldError((*loc, 'ingredient_id'), f'no ingredient with id {line.ingredient_id}')
    if line.sub_recipe_id is not None and not _exists(conn, 'recipe', line.sub_recipe_id):
        raise InvalidFieldError((*loc, 'sub_recipe_id'), f'no recipe with id {line.sub_recipe_id}')
    # A variant's line is weighed in its base's region: no patch operation changes the region.
    region = conn.execute('SELECT region FROM recipe WHERE id = ?', (recipe_id,)).fetchone()
    _check_line_normalised(conn, line, loc, region['region'] if region is not None else None)
    _check_cycle(conn, line, recipe_id, recipe_title, variant_id)
    check_sub_recipe_amount(conn, line, loc)


def _check_normalised(conn: sqlite3.Connection, recipe: Recipe) -> None:
    for index, line in enumerate(recipe.lines):
        _check_line_normalised(conn, line, ('lines', index), recipe.region)


def _check_line_normalised(
    conn: sqlite3.Connection, line: IngredientLine, loc: tuple[str | int, ...], region: Region | None
) -> None:
    """Refuse a quantity too large to express in grams or millilitres, weighed in `region`: infinity is no amount."""
    ingredient = catalogue.get_ingredient(conn, line.ingredient_id) if line.ingredient_id is not None else None
    normalised = normalise_line(line, ingredient, region=region)
    if normalised is not None and not math.isfinite(normalised.amount):
        amount = f'{line.quantity:g} {line.unit}' if line.unit is not None else f'{line.quantity:g}'
        raise InvalidFieldError((*loc, 'quantity'), f'{amount} is too large to convert to {normalised.unit.name}')


def _check_cycles(conn: sqlite3.Connection, recipe: Recipe) -> None:
    # One walk for all the lines first: it reads every variant's patch, so a cycle-free save (nearly all) pays once.
    # Only when some line closes a loop is each walked alone, to name the first that does.
    starts = [line.sub_recipe_id for line in recipe.lines if line.sub_recipe_id is not None]
    starts += [line.sub_recipe_variant_id for line in recipe.lines if line.sub_recipe_variant_id is not None]
    if not starts or (recipe.id not in starts and not reaches(conn, starts, [recipe.id])):
        return
    for line in recipe.lines:
        _check_cycle(conn, line, recipe.id, recipe.title)


# What a recipe or variant contains, one step at a time, as resolution would follow it. Nodes are recipe
# and variant ids (both uuids, so they never clash). A recipe contains each of its lines' sub-recipes and
# the variants those lines choose. A variant contains what its base does (conservatively, even lines
# its patch removes), the sub-recipes its patch's line bodies name, and the variants it switches to: those
# edges (`?` first) come from `patch_refs`, never read from the stored JSON here (#367).
_CONTAINS = """
WITH RECURSIVE
  edge(src, dst) AS (
    SELECT json_extract(value, '$[0]'), json_extract(value, '$[1]') FROM json_each(?)
    UNION ALL SELECT recipe_id, sub_recipe_id FROM ingredient_line WHERE sub_recipe_id IS NOT NULL
    UNION ALL SELECT recipe_id, sub_recipe_variant_id FROM ingredient_line WHERE sub_recipe_variant_id IS NOT NULL
    UNION ALL SELECT id, base_recipe_id FROM variant
  ),
  down(id) AS (
    SELECT value FROM json_each(?)
    UNION SELECT edge.dst FROM edge JOIN down ON edge.src = down.id
  )
SELECT 1 FROM down WHERE id IN (SELECT value FROM json_each(?)) LIMIT 1
"""


def reaches(conn: sqlite3.Connection, starts: Collection[str], targets: Collection[str]) -> bool:
    """Whether any recipe or variant in `starts` contains any in `targets` at some depth, as stored now."""
    # UNION (not UNION ALL) in the walk stops on repeats, so a loop already stored cannot hang it.
    params = (json.dumps(_patch_edges(conn)), json.dumps(list(starts)), json.dumps(list(targets)))
    return conn.execute(_CONTAINS, params).fetchone() is not None


def _patch_edges(conn: sqlite3.Connection) -> list[tuple[str, str]]:
    """Each variant -> each sub-recipe its patch's line bodies take and each variant it switches to.

    An operation this version cannot read may take anything it names: an edge to each of its ids (one naming no
    recipe or variant leads nowhere), so the walk errs on the side of finding a cycle.
    """
    edges: list[tuple[str, str]] = []
    for patch in patch_uses.stored_patches(conn):
        contained = {ref.target_id for ref in patch.refs if ref.kind in ('sub_recipe', 'variant')} | patch.unread_ids
        edges += [(patch.variant_id, target) for target in sorted(contained)]
    return edges


def _check_cycle(
    conn: sqlite3.Connection, line: IngredientLine, recipe_id: str, recipe_title: str, variant_id: str | None = None
) -> None:
    """Refuse a sub-recipe that is the recipe `recipe_id`, or already contains it (or `variant_id`) at any depth.

    A line choosing a variant also contains what that variant's patch adds and switches to.
    """
    if line.sub_recipe_id is None:
        return
    if line.sub_recipe_id == recipe_id:
        raise CycleError(f'recipe {recipe_title!r} cannot be a sub-recipe of itself')
    starts = [line.sub_recipe_id] + ([line.sub_recipe_variant_id] if line.sub_recipe_variant_id else [])
    targets = [recipe_id] + ([variant_id] if variant_id else [])
    if reaches(conn, starts, targets):
        what = repr(conn.execute('SELECT title FROM recipe WHERE id = ?', (line.sub_recipe_id,)).fetchone()[0])
        if line.sub_recipe_variant_id is not None:
            row = conn.execute('SELECT name FROM variant WHERE id = ?', (line.sub_recipe_variant_id,)).fetchone()
            if row is not None:
                what += f' (variant {row["name"]!r})'
        raise CycleError(f'{what} already contains {recipe_title!r}, so it cannot be a sub-recipe of {recipe_title!r}')


def _exists(conn: sqlite3.Connection, table: str, row_id: str) -> bool:
    return conn.execute(f'SELECT 1 FROM {table} WHERE id = ?', (row_id,)).fetchone() is not None
