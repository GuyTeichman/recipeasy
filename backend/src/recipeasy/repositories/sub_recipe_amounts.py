"""Amounts asked of a sub-recipe: whether its yields convert them, and which lines a yield change would strand
or make mean something else.

What they are taken against is read here too: the stored extra yields, and the measured weight a variant gives.
"""

import json
import math
import sqlite3
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from typing import Any

from recipeasy.domain.errors import InUseError, InvalidFieldError
from recipeasy.domain.patch import Operation, meta_overrides, parse_operations
from recipeasy.domain.ranges import plain_number
from recipeasy.domain.recipe import ExtraYield, IngredientLine, Recipe, takes_multiple
from recipeasy.domain.scaling import (
    IncompatibleYieldError,
    NoYieldError,
    fits_two_yields,
    is_weight_unit,
    sub_recipe_factor,
    takes_measured_weight,
)

ExtraPairs = tuple[tuple[float, str], ...]

SAME_WEIGHT = 0.01
"""How far apart, relatively, a yield and a measured weight may be and still say one weight: 1%. A cook who makes 1 lb
(453.6 g) reads 454 g on the scale, or rounds 505 g to 500 g; a line moving between the two takes as much as before."""


def check_sub_recipe_amounts(conn: sqlite3.Connection, recipe: Recipe) -> None:
    """Check the amount of each of the recipe's sub-recipe lines."""
    for index, line in enumerate(recipe.lines):
        check_sub_recipe_amount(conn, line, ('lines', index))


def check_sub_recipe_amount(conn: sqlite3.Connection, line: IngredientLine, loc: tuple[str | int, ...]) -> None:
    """A sub-recipe line takes a multiple, an amount its sub-recipe's yield (or, for a weight, its measured weight)
    converts to, or nothing ("as needed")."""
    if line.sub_recipe_id is None:
        return
    sub = conn.execute(
        'SELECT title, yield_quantity, yield_unit, measured_weight_g FROM recipe WHERE id = ?', (line.sub_recipe_id,)
    ).fetchone()
    weight = variant_measured_weight(conn, line.sub_recipe_variant_id, sub['measured_weight_g'])
    problem = _amount_problem(
        line.quantity,
        line.unit,
        sub['title'],
        sub['yield_quantity'],
        sub['yield_unit'],
        weight,
        extra_yield_pairs(conn, line.sub_recipe_id),
    )
    if problem is not None:
        field, message = problem
        raise InvalidFieldError((*loc, field), message)


def variant_measured_weight(
    conn: sqlite3.Connection,
    variant_id: str | None,
    base_weight: float | None,
    operations: Sequence[Operation] | None = None,
) -> float | None:
    """The measured weight of a sub-recipe as its variant `variant_id` resolves it (None: the sub-recipe itself).

    The base's `base_weight`, unless the variant's set_meta overrides it, folded as resolution folds it
    (``patch.meta_overrides``). `operations` are the variant's, read from the database when not given; a
    variant that is gone, or whose stored patch cannot be read, is taken as its base.
    """
    if variant_id is None:
        return base_weight
    if operations is None:
        row = conn.execute('SELECT format_version, operations FROM variant WHERE id = ?', (variant_id,)).fetchone()
        if row is None:
            return base_weight
        try:
            operations = parse_operations(json.loads(row['operations']), row['format_version'])
        except ValueError:  # InvalidFieldError, or JSON that is no patch: never block a check on corrupt data
            return base_weight
    return meta_overrides(operations).get('measured_weight_g', base_weight)


@dataclass(frozen=True)
class _AmountUser:
    """A line asking for an amount of a recipe: whose it is, its amount, and the variant of the recipe it takes."""

    name: str  # "'Trifle'", or "variant 'Light' of 'Cake'"
    in_variant: bool
    quantity: float | None
    unit: str | None
    variant_id: str | None


# A patch's switch_sub_variant, with the stored line it switches (its amount) and the variant it switches to.
# Elements are read through the parent array, so one that is no object gives NULLs.
_SWITCHES = """
SELECT v.name, b.title, l.quantity, l.unit, l.sub_recipe_id,
       json_extract(v.operations, o.fullkey || '.variant_id') AS switch_to
FROM variant v JOIN recipe b ON b.id = v.base_recipe_id, json_each(v.operations) AS o
JOIN ingredient_line l ON l.id = json_extract(v.operations, o.fullkey || '.line_id')
WHERE json_extract(v.operations, o.fullkey || '.op') = 'switch_sub_variant'
"""


def _amount_users(conn: sqlite3.Connection, recipe_id: str) -> list[_AmountUser]:
    """Every line asking for an amount of the recipe `recipe_id`, of any of its variants or of itself."""
    users = [
        _AmountUser(repr(row['title']), False, row['quantity'], row['unit'], row['sub_recipe_variant_id'])
        for row in conn.execute(
            'SELECT r.title, l.quantity, l.unit, l.sub_recipe_variant_id FROM ingredient_line l '
            'JOIN recipe r ON r.id = l.recipe_id WHERE l.sub_recipe_id = ?',
            (recipe_id,),
        )
    ]
    # Patch line bodies name no variant: a patch chooses one only with switch_sub_variant.
    users += [
        _AmountUser(f'variant {row["name"]!r} of {row["title"]!r}', True, row['quantity'], row['unit'], None)
        for row in conn.execute(
            'SELECT v.name, b.title, '
            "json_extract(v.operations, o.fullkey || '.line.quantity') AS quantity, "
            "json_extract(v.operations, o.fullkey || '.line.unit') AS unit "
            'FROM variant v JOIN recipe b ON b.id = v.base_recipe_id, json_each(v.operations) AS o '
            "WHERE json_extract(v.operations, o.fullkey || '.op') IN ('add_line', 'replace_line') "
            "AND json_extract(v.operations, o.fullkey || '.line.sub_recipe_id') = ?",
            (recipe_id,),
        )
    ]
    users += [
        _AmountUser(
            f'variant {row["name"]!r} of {row["title"]!r}', True, row['quantity'], row['unit'], row['switch_to']
        )
        for row in conn.execute(f'{_SWITCHES} AND l.sub_recipe_id = ?', (recipe_id,))
    ]
    return users


def _variant_users(conn: sqlite3.Connection, variant_id: str) -> list[_AmountUser]:
    """Every line asking for an amount of the variant `variant_id`: lines choosing it, and patches switching to it."""
    users = [
        _AmountUser(repr(row['title']), False, row['quantity'], row['unit'], variant_id)
        for row in conn.execute(
            'SELECT r.title, l.quantity, l.unit FROM ingredient_line l JOIN recipe r ON r.id = l.recipe_id '
            'WHERE l.sub_recipe_variant_id = ?',
            (variant_id,),
        )
    ]
    users += [
        _AmountUser(f'variant {row["name"]!r} of {row["title"]!r}', True, row['quantity'], row['unit'], variant_id)
        for row in conn.execute(
            f"{_SWITCHES} AND json_extract(v.operations, o.fullkey || '.variant_id') = ?", (variant_id,)
        )
    ]
    return users


Yield = tuple[float | None, str | None, Callable[[_AmountUser], float | None], ExtraPairs]
"""A yield quantity and unit, the measured weight a given user's line takes the recipe at, and its extra yields."""


def _stranded(users: list[_AmountUser], title: str, old: Yield, new: Yield) -> list[_AmountUser]:
    """The users whose amount converted under `old` and no longer does under `new`."""

    def problem(user: _AmountUser, yield_: Yield) -> tuple[str, str] | None:
        quantity, unit = user.quantity, user.unit
        return _amount_problem(quantity, unit, title, yield_[0], yield_[1], yield_[2](user), yield_[3])

    return [user for user in users if problem(user, old) is None and problem(user, new) is not None]


@dataclass(frozen=True)
class _Whole:
    """What the whole recipe weighs to a line by weight: `grams`, by its measured weight, or by a yield."""

    grams: float
    measured_weight_g: float | None
    by_measured_weight: bool


@dataclass(frozen=True)
class _Reread:
    """A user whose amount is read another way (`_reread`); for a weight taken from the measured weight before or
    after the edit, what the whole recipe weighed to it, and would."""

    user: _AmountUser
    before: _Whole | None = None
    after: _Whole | None = None


def _reread(users: list[_AmountUser], old: Yield, new: Yield, *, weight_set_or_cleared: bool = False) -> list[_Reread]:
    """The users whose amount is read another way under the new yields, and so takes a different amount of the recipe:
    a share of the yield before and a multiple after, or the reverse, or a share of another yield, where the old
    ones held two it fits (``scaling.fits_two_yields``: "6 cookie" of 12 "cookie", once only 24 "cookies" are left).
    Where it fits one, that yield's new count is the cook's to change: "1 loaf" of 1 loaf, then of 2 loaves.

    A weight that moves between a yield and a measured weight is read another way too ("250 g" of a recipe making 500 g
    and weighed at 1000 g, once it makes 2 layers, #407), unless the two agree within `SAME_WEIGHT`. A measured weight
    given in the same edit counts as the cook's own new number only when none was stored before. A variant's weight
    set or cleared is an edit of nothing else (`weight_set_or_cleared`), so every line then counts.

    "1 batch" of 2 batches is half the recipe, and of 24 cookies one whole recipe: both convert, so nothing else
    would say that the line now takes twice as much. Of 1 batch it is one whole recipe either way, so that edit is
    fine. What a line means is worked out from the yield unit at each read, not stored with it. One with no quantity
    ("as needed") takes no amount to change.
    """

    def reread(user: _AmountUser, quantity: float) -> _Reread | None:
        unit = user.unit
        yields_before, yields_after = (
            {
                'yield_quantity': amount,
                'yield_unit': yield_unit,
                'measured_weight_g': weight(user),
                'extra_yields': extras,
            }
            for amount, yield_unit, weight, extras in (old, new)
        )
        same_kind = takes_multiple(unit, old[1]) == takes_multiple(unit, new[1])
        by_weight = _measured(unit, yields_before), _measured(unit, yields_after)
        crosses = by_weight[0] != by_weight[1]
        moved = crosses and old[2](user) is not None
        if not weight_set_or_cleared and same_kind and not moved and not fits_two_yields(unit, **yields_before):
            return None
        try:
            before = sub_recipe_factor(quantity, unit, **yields_before)
            after = sub_recipe_factor(quantity, unit, **yields_after)
        except (NoYieldError, IncompatibleYieldError):
            return None  # no factor at all: `_stranded` answers for that
        if math.isclose(before, after, rel_tol=SAME_WEIGHT if crosses else 1e-9):
            return None
        if not any(by_weight):
            return _Reread(user)
        wholes = (
            _Whole(1 / sub_recipe_factor(1, 'g', **y), y['measured_weight_g'], y_by_weight)
            for y, y_by_weight in zip((yields_before, yields_after), by_weight, strict=True)
        )
        return _Reread(user, *wholes)

    found = (reread(user, user.quantity) for user in users if user.quantity is not None)
    return [one for one in found if one is not None]


def _measured(unit: str | None, yields: dict[str, Any]) -> bool:
    return takes_measured_weight(unit, yield_unit=yields['yield_unit'], measured_weight_g=yields['measured_weight_g'])


def _refuse_stranding(
    stranded: list[_AmountUser],
    what: str,
    changed: str,
    *,
    weigh: str | None,
    reread: Sequence[_Reread] = (),
    of_variant: bool = False,
    recipe_weight: float | None = None,
) -> None:
    """Raise InUseError naming the stranded users, and those `reread` (see `_reread`), in order; `weigh` names what a
    measured weight would serve. `of_variant` and `recipe_weight` are for `_weights_differ`."""
    # Said of both kinds when any is reread: an amount that no longer converts does not mean the same either.
    why = f'that its new {changed} cannot be converted to or scaled from'
    if reread:
        why = f'that would not mean the same with its new {changed}'
    refused = [*stranded, *(one.user for one in reread)]
    if not refused:
        return
    names = sorted({user.name for user in refused if not user.in_variant})
    names += sorted({user.name for user in refused if user.in_variant})
    count = len(names)
    takes = 'takes' if count == 1 else 'take'
    if not any(user.in_variant for user in refused):
        which = 'that recipe' if count == 1 else 'those recipes'
    else:
        which = 'it' if count == 1 else 'them'
    # A weight amount converts through a measured weight whatever the yield: say so when that would help. Not of one
    # reread: it converts already, to a weight yield, which a measured weight is refused beside or never used with.
    hint = ''
    if weigh is not None and any(is_weight_unit(user.unit) for user in stranded):
        hint = f', or give {weigh} a measured weight'
    cause = '' if stranded else _weights_differ(reread, of_variant, recipe_weight)
    raise InUseError(
        f'{", ".join(names)} {takes} an amount of {what} {why}{cause or ";"} '
        f'{"Change" if cause.endswith(".") else "change"} {which} first (a multiple, unit "x", works with any yield)'
        f'{hint}'
    )


def _weights_differ(reread: Sequence[_Reread], of_variant: bool, recipe_weight: float | None) -> str:
    """Why weights would be taken from another whole, and the weight that keeps the amounts; '' when the lines do not
    all share one cause.

    `of_variant` says the edit is of a variant, which sets only its measured weight, and `recipe_weight` is the
    measured weight an edited recipe would have: a line whose variant has its own is not helped by another.
    """
    causes = {(one.before, one.after) for one in reread}
    if len(causes) != 1:
        return ''
    [(before, after)] = causes
    if before is None or after is None:
        return ''
    old, new = (plain_number(round(whole.grams, 1)) for whole in (before, after))
    by_old, by_new = ('its measured weight' if w.by_measured_weight else 'its yield' for w in (before, after))
    if of_variant and before.by_measured_weight and after.by_measured_weight:
        by_new = "the base recipe's measured weight"  # a variant's own, cleared
    cause = f': the whole recipe counted as {old} g ({by_old}) and would count as {new} g ({by_new}).'
    if of_variant or (after.by_measured_weight and after.measured_weight_g == recipe_weight):
        return f'{cause} A measured weight of {old} g keeps the amounts; or'
    if not after.by_measured_weight:
        return f'{cause} A yield of {old} g keeps the amounts; or'
    return cause


def check_yield_still_serves_users(conn: sqlite3.Connection, recipe: Recipe) -> None:
    """Refuse a yield, extra yield or measured weight change that strands an amount line: it converted before and no
    longer does ("3 cups" of a buttercream whose 6 cups extra yield is removed, #257). A yield unit that turns a
    line's share of the yield into a multiple, or back, or a line's share of one yield into another's, or of the
    measured weight, and so changes how much it takes, is refused the same way (`_reread`).

    The line may be another recipe's, or in a variant's patch (named "variant 'name' of 'base title'"), as a
    line body or a line it switches to one of this recipe's variants. A weight amount of a recipe whose
    yield is not a weight relies on its measured weight, so removing that is refused the same way; a line
    whose chosen variant sets its own weight does not rely on the base's.
    """
    old = conn.execute(
        'SELECT yield_quantity, yield_unit, measured_weight_g FROM recipe WHERE id = ?', (recipe.id,)
    ).fetchone()
    old_weight, new_weight = old['measured_weight_g'], recipe.measured_weight_g
    old_yield = (old['yield_quantity'], old['yield_unit'])
    new_yield = (recipe.yield_quantity, recipe.yield_unit)
    old_extras = extra_yield_pairs(conn, recipe.id)
    new_extras = tuple((extra.quantity, extra.unit) for extra in recipe.extra_yields)
    if (*old_yield, old_weight, old_extras) == (*new_yield, new_weight, new_extras):
        return  # an edit that keeps the yields never blocks on a line stranded before this rule

    def weight(base_weight: float | None) -> Callable[[_AmountUser], float | None]:
        return lambda user: variant_measured_weight(conn, user.variant_id, base_weight)

    users = _amount_users(conn, recipe.id)
    old_yields = (*old_yield, weight(old_weight), old_extras)
    new_yields = (*new_yield, weight(new_weight), new_extras)
    stranded = _stranded(users, recipe.title, old_yields, new_yields)
    changed = (
        ('yield', old_yield != new_yield),
        ('extra yields', old_extras != new_extras),
        ('measured weight', old_weight != new_weight),
    )
    what = ' and '.join(name for name, differs in changed if differs)
    weigh = repr(recipe.title) if new_weight is None else None
    reread = _reread(users, old_yields, new_yields)
    _refuse_stranding(stranded, repr(recipe.title), what, weigh=weigh, reread=reread, recipe_weight=new_weight)


def check_variant_weight_still_serves_users(
    conn: sqlite3.Connection, variant_id: str, name: str, old: Sequence[Operation], new: Sequence[Operation]
) -> None:
    """Refuse a variant edit whose new measured weight strands an amount line that takes that variant, or, being set
    beside an extra yield by weight, or cleared, changes how much of the variant the line takes (#407).

    The line may choose the variant itself, or be switched to it by another variant's patch. InUseError names them.
    """
    base = conn.execute(
        'SELECT r.id, r.title, r.yield_quantity, r.yield_unit, r.measured_weight_g FROM variant v '
        'JOIN recipe r ON r.id = v.base_recipe_id WHERE v.id = ?',
        (variant_id,),
    ).fetchone()
    old_weight = variant_measured_weight(conn, variant_id, base['measured_weight_g'], old)
    new_weight = variant_measured_weight(conn, variant_id, base['measured_weight_g'], new)
    if old_weight == new_weight:
        return
    yield_ = (base['yield_quantity'], base['yield_unit'])
    extras = extra_yield_pairs(conn, base['id'])
    title = f'variant {name!r} of {base["title"]!r}'
    users = _variant_users(conn, variant_id)
    old_yields = (*yield_, lambda _: old_weight, extras)
    new_yields = (*yield_, lambda _: new_weight, extras)
    stranded = _stranded(users, base['title'], old_yields, new_yields)
    # Another number typed is the cook's own; the base's, once the variant's is cleared, is not.
    typed = old_weight is not None and meta_overrides(new).get('measured_weight_g') is not None
    reread = [] if typed else _reread(users, old_yields, new_yields, weight_set_or_cleared=True)
    _refuse_stranding(stranded, title, 'measured weight', weigh=None, reread=reread, of_variant=True)


def check_switch_amount(
    conn: sqlite3.Connection, base_recipe_id: str, line_id: str, switch_to: str | None, loc: tuple[str | int, ...]
) -> None:
    """Refuse switching a stored amount line of `base_recipe_id` to a variant its amount cannot be taken from.

    Nothing is checked when the line is gone or names another recipe: resolution reports that switch as stale.
    """
    line = conn.execute(
        'SELECT l.quantity, l.unit, l.sub_recipe_id, s.title, s.yield_quantity, s.yield_unit, s.measured_weight_g '
        'FROM ingredient_line l JOIN recipe s ON s.id = l.sub_recipe_id WHERE l.id = ? AND l.recipe_id = ?',
        (line_id, base_recipe_id),
    ).fetchone()
    if line is None:
        return
    if switch_to is not None:
        target = conn.execute('SELECT base_recipe_id FROM variant WHERE id = ?', (switch_to,)).fetchone()
        if target is None or target['base_recipe_id'] != line['sub_recipe_id']:
            return
    weight = variant_measured_weight(conn, switch_to, line['measured_weight_g'])
    problem = _amount_problem(
        line['quantity'],
        line['unit'],
        line['title'],
        line['yield_quantity'],
        line['yield_unit'],
        weight,
        extra_yield_pairs(conn, line['sub_recipe_id']),
    )
    if problem is not None:
        raise InvalidFieldError(loc, problem[1])


def _amount_problem(
    quantity: float | None,
    unit: str | None,
    title: str,
    yield_quantity: float | None,
    yield_unit: str | None,
    measured_weight_g: float | None,
    extra_yields: ExtraPairs = (),
) -> tuple[str, str] | None:
    """The field at fault and why `quantity` `unit` of the sub-recipe `title` has no factor; None if it has one."""
    if quantity is None:
        return None  # "as needed": no amount, so no factor to lose
    amount = f'{quantity:g} {unit}' if unit is not None and unit.strip() else f'{quantity:g}'
    # A weight would convert through a measured weight, which the sub-recipe does not have (yet).
    weigh = f', or give {title!r} a measured weight' if is_weight_unit(unit) else ''
    try:
        factor = sub_recipe_factor(
            quantity,
            unit,
            yield_quantity=yield_quantity,
            yield_unit=yield_unit,
            measured_weight_g=measured_weight_g,
            extra_yields=extra_yields,
        )
    except NoYieldError:
        return 'unit', (
            f'{title!r} has no yield quantity to take {amount} from; ask for a multiple (unit "x") instead{weigh}'
        )
    except IncompatibleYieldError:
        yields = [(yield_quantity, yield_unit)] if yield_quantity is not None and yield_unit is not None else []
        yields += list(extra_yields)
        said = ' or '.join(f'{q:g} {u}' for q, u in yields)
        units = ' or '.join(dict.fromkeys(u for _, u in yields))
        return 'unit', (
            f'{title!r} yields {said}, which {amount} cannot be converted to without '
            f'guessing; ask for a multiple (unit "x") or an amount in {units}{weigh}'
        )
    # A factor of infinity or 0 (1e10 cups of a 1e-300 cup yield) is no number of batches to scale by.
    if not (factor > 0 and math.isfinite(factor)):
        return 'quantity', f'{amount} of {title!r} is out of range for its yield ({factor:g} batches)'
    return None


def extra_yields_of(conn: sqlite3.Connection, recipe_ids: Collection[str]) -> dict[str, tuple[ExtraYield, ...]]:
    """The stored extra yields of each of `recipe_ids` that has any, in order."""
    found: dict[str, list[ExtraYield]] = {}
    for row in conn.execute(
        'SELECT recipe_id, quantity, unit, note, tin FROM recipe_extra_yield '
        'WHERE recipe_id IN (SELECT value FROM json_each(?)) ORDER BY recipe_id, position',
        (json.dumps(list(recipe_ids)),),
    ):
        found.setdefault(row['recipe_id'], []).append(
            ExtraYield(quantity=row['quantity'], unit=row['unit'], note=row['note'], tin=row['tin'])
        )
    return {recipe_id: tuple(extras) for recipe_id, extras in found.items()}


def extra_yield_pairs(conn: sqlite3.Connection, recipe_id: str) -> ExtraPairs:
    """The recipe's stored extra yields as (quantity, unit), in order: what a line's amount is taken against."""
    return tuple((extra.quantity, extra.unit) for extra in extra_yields_of(conn, [recipe_id]).get(recipe_id, ()))
