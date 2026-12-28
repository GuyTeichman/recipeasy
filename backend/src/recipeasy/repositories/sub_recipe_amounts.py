"""Amounts asked of a sub-recipe: whether its yields convert them, and which lines a yield change would strand
or make mean something else.

What they are taken against is read here too: the stored extra yields, and the yields a variant gives
(`variant_yields`: its own main and extra yields, patch format v2, and its measured weight).
"""

import json
import math
import sqlite3
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, replace
from typing import Any, TypedDict

from recipeasy.domain.errors import InUseError, InvalidFieldError, UnreadableError
from recipeasy.domain.patch import (
    AddLine,
    LineBody,
    Operation,
    ReplaceLine,
    SwitchSubVariant,
    meta_overrides,
    parse_operations,
)
from recipeasy.domain.ranges import plain_number
from recipeasy.domain.recipe import ExtraYield, IngredientLine, Recipe, share_unit, takes_multiple, typed_multiple
from recipeasy.domain.scaling import (
    IncompatibleYieldError,
    NoYieldError,
    fits_two_yields,
    is_weight_unit,
    sub_recipe_factor,
    takes_measured_weight,
)
from recipeasy.repositories import patch_uses

ExtraPairs = tuple[tuple[float, str], ...]

SAME_WEIGHT = 0.01
"""How far apart, relatively, two weights of one recipe (a yield, its measured weight, a variant's) may be and still
say one weight: 1%. A cook who makes 1 lb (453.6 g) reads 454 g on the scale, or rounds 505 g to 500 g; a line moving
from one to the other takes as much as before."""


@dataclass(frozen=True)
class Yields:
    """What an amount of a recipe is taken against: its main yield, its measured weight and its extra yields."""

    quantity: float | None
    unit: str | None
    measured_weight_g: float | None
    extras: ExtraPairs = ()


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
    yields = variant_yields(conn, line.sub_recipe_variant_id, _stored_yields(conn, line.sub_recipe_id, sub))
    problem = _amount_problem(line.quantity, _unit_read(conn, line, yields), sub['title'], yields)
    if problem is not None:
        field, message = problem
        raise InvalidFieldError((*loc, field), message)


def _unit_read(conn: sqlite3.Connection, line: IngredientLine, yields: Yields) -> str | None:
    """The line's unit as resolution reads it against the variant it chooses: a multiple's typed word that a variant's
    own yield unit names is a share of it (`recipe.share_unit`); with no own yield unit, the unit as stored."""
    if 'yield_unit' not in variant_meta(conn, line.sub_recipe_variant_id):
        return line.unit
    return share_unit(line.unit, line.quantity_text, yields.unit)


@dataclass(frozen=True)
class PatchLine:
    """A line a patch adds or puts in place, as it stands once the patch is applied: its body, the variant it takes
    (one a switch in the patch chose, or that a replaced line chose and keeps), and where in the patch each was set."""

    body: LineBody
    variant_id: str | None
    body_at: int
    switch_at: int | None = None


def patch_lines(conn: sqlite3.Connection, operations: Sequence[Operation]) -> dict[str, PatchLine]:
    """Each line the operations add or replace, by line id, followed through the patch as `patch.apply` follows it."""
    found: dict[str, PatchLine] = {}
    for index, op in enumerate(operations):
        if isinstance(op, AddLine):
            found[op.line.id] = PatchLine(op.line, None, index)
        elif isinstance(op, ReplaceLine):
            before = found.get(op.line_id)
            if before is not None:
                sub, variant, switch_at = before.body.sub_recipe_id, before.variant_id, before.switch_at
            else:
                row = conn.execute(
                    'SELECT sub_recipe_id, sub_recipe_variant_id FROM ingredient_line WHERE id = ?', (op.line_id,)
                ).fetchone()
                sub, variant, switch_at = (None, None, None) if row is None else (*row, None)
            # A variant is one recipe's: kept while the line names the same sub-recipe, dropped otherwise.
            kept = op.line.sub_recipe_id is not None and op.line.sub_recipe_id == sub
            found[op.line_id] = PatchLine(op.line, variant if kept else None, index, switch_at if kept else None)
        elif isinstance(op, SwitchSubVariant) and op.line_id in found:
            found[op.line_id] = replace(found[op.line_id], variant_id=op.variant_id, switch_at=index)
    return found


def variant_yields(
    conn: sqlite3.Connection,
    variant_id: str | None,
    base: Yields,
    operations: Sequence[Operation] | None = None,
) -> Yields:
    """The yields of a sub-recipe as its variant `variant_id` resolves them (None: the sub-recipe itself, `base`).

    The base's, but for what the variant's set_meta sets for itself (its main yield and extra yields, v2, and its
    measured weight), folded as resolution folds them (``patch.meta_overrides``). `operations` are the variant's,
    read from the database when not given; a variant that is gone, or whose stored patch cannot be read, is taken as
    its base.
    """
    if variant_id is None:
        return base
    return overlaid(base, variant_meta(conn, variant_id) if operations is None else meta_overrides(operations))


def variant_meta(conn: sqlite3.Connection, variant_id: str | None) -> dict[str, Any]:
    """What the stored variant's set_meta operations set (``patch.meta_overrides``); {} for none, or a patch that is
    gone or cannot be read."""
    if variant_id is None:
        return {}
    row = conn.execute('SELECT format_version, operations FROM variant WHERE id = ?', (variant_id,)).fetchone()
    if row is None:
        return {}
    try:
        return meta_overrides(parse_operations(json.loads(row['operations']), row['format_version']))
    except ValueError:  # InvalidFieldError, or JSON that is no patch: never block a check on corrupt data
        return {}


def overlaid(base: Yields, meta: dict[str, Any]) -> Yields:
    """`base` with what a variant's set_meta overrides (`meta`, as ``patch.meta_overrides`` gives it) in its place."""
    extras = meta.get('extra_yields')
    return Yields(
        meta.get('yield_quantity', base.quantity),
        meta.get('yield_unit', base.unit),
        meta.get('measured_weight_g', base.measured_weight_g),
        base.extras if extras is None else tuple((extra.quantity, extra.unit) for extra in extras),
    )


def _stored_yields(conn: sqlite3.Connection, recipe_id: str, row: sqlite3.Row) -> Yields:
    """The stored recipe's yields: its `row`'s yield quantity, unit and measured weight, and its extra yields."""
    extras = extra_yield_pairs(conn, recipe_id)
    return Yields(row['yield_quantity'], row['yield_unit'], row['measured_weight_g'], extras)


@dataclass(frozen=True)
class _AmountUser:
    """A line asking for an amount of a recipe: whose it is, its amount, and the variant of the recipe it takes."""

    name: str  # "'Trifle'", or "variant 'Light' of 'Cake'"
    in_variant: bool
    quantity: float | None
    unit: str | None
    variant_id: str | None


def _amount_users(conn: sqlite3.Connection, recipe_id: str, what: str) -> list[_AmountUser]:
    """Every line asking for an amount of the recipe `recipe_id` (`what`, in a cook's words), of any of its variants
    or of itself.

    A patch's references are those `patch_refs` reports. An operation this version cannot read that names the recipe,
    or one of the lines taking it, may ask for an amount no one can check: UnreadableError. A patch's line is taken
    through the variant it ends up choosing (`patch_lines`), and read as resolution reads it (`_typed`).
    """
    users = [
        _AmountUser(repr(row['title']), False, row['quantity'], row['unit'], row['sub_recipe_variant_id'])
        for row in conn.execute(
            'SELECT r.title, l.quantity, l.unit, l.sub_recipe_variant_id FROM ingredient_line l '
            'JOIN recipe r ON r.id = l.recipe_id WHERE l.sub_recipe_id = ?',
            (recipe_id,),
        )
    ]
    for patch in patch_uses.stored_patches(conn, [recipe_id]):
        _refuse_unread(patch, [recipe_id], what)
        # A sub-recipe sits only in a line body (`patch.REFERENCES`).
        if any(ref.kind == 'sub_recipe' and ref.target_id == recipe_id for ref in patch.refs):
            for line in patch_lines(conn, patch.operations).values():
                if line.body.sub_recipe_id == recipe_id:
                    unit = _typed(line.body.unit, line.body.quantity_text, _sets_unit(conn, line.variant_id))
                    users.append(_AmountUser(_in_variant(patch), True, line.body.quantity, unit, line.variant_id))
    # A switch of a stored line taking the recipe asks for that line's amount, of the variant switched to.
    lines = {
        row['id']: row
        for row in conn.execute(
            'SELECT id, quantity, quantity_text, unit FROM ingredient_line WHERE sub_recipe_id = ?', (recipe_id,)
        )
    }
    for patch in patch_uses.stored_patches(conn, lines) if lines else ():
        _refuse_unread(patch, lines, what)
        replaced = patch_lines(conn, patch.operations)
        for op in patch.operations:
            if isinstance(op, SwitchSubVariant) and op.line_id in lines and op.line_id not in replaced:
                switched = lines[op.line_id]
                unit = _typed(switched['unit'], switched['quantity_text'], _sets_unit(conn, op.variant_id))
                users.append(_AmountUser(_in_variant(patch), True, switched['quantity'], unit, op.variant_id))
    return users


def _variant_users(conn: sqlite3.Connection, variant_id: str, what: str, *, typed: bool = False) -> list[_AmountUser]:
    """Every line asking for an amount of the variant `variant_id` (`what`): lines choosing it, and patches switching
    a line to it, a stored one or one the patch adds or puts in place. UnreadableError if an operation this version
    cannot read names it. `typed`: the variant sets, or will set, its own yield unit, so a patch's multiple is read
    by the word typed (`_typed`), as resolution reads it then."""
    users = [
        _AmountUser(repr(row['title']), False, row['quantity'], row['unit'], variant_id)
        for row in conn.execute(
            'SELECT r.title, l.quantity, l.unit FROM ingredient_line l JOIN recipe r ON r.id = l.recipe_id '
            'WHERE l.sub_recipe_variant_id = ?',
            (variant_id,),
        )
    ]
    for patch in patch_uses.stored_patches(conn, [variant_id]):
        _refuse_unread(patch, [variant_id], what)
        # A variant sits only in a switch (`patch.REFERENCES`); a line the patch puts in is followed through it.
        lines = patch_lines(conn, patch.operations)
        for line in lines.values():
            if line.variant_id == variant_id:
                unit = _typed(line.body.unit, line.body.quantity_text, typed)
                users.append(_AmountUser(_in_variant(patch), True, line.body.quantity, unit, variant_id))
        for ref in patch.refs:
            if (
                ref.kind == 'variant'
                and ref.target_id == variant_id
                and isinstance(ref.operation, SwitchSubVariant)
                and ref.operation.line_id not in lines
            ):
                row = conn.execute(
                    'SELECT quantity, quantity_text, unit FROM ingredient_line WHERE id = ?', (ref.operation.line_id,)
                ).fetchone()
                if row is not None:  # a switch of a line that is gone asks for nothing
                    unit = _typed(row['unit'], row['quantity_text'], typed)
                    users.append(_AmountUser(_in_variant(patch), True, row['quantity'], unit, variant_id))
    return users


def _sets_unit(conn: sqlite3.Connection, variant_id: str | None) -> bool:
    return 'yield_unit' in variant_meta(conn, variant_id)


def _typed(unit: str | None, quantity_text: str | None, typed: bool) -> str | None:
    """A patch's multiple ('x') by the word the cook typed ("batch"), when the variant it takes sets its own yield
    unit: resolution then reads that word against it (`recipe.share_unit`). Read so, a yield unit change that makes
    "1 batch" a share, or no longer one, is seen."""
    return (typed_multiple(unit, quantity_text) or unit) if typed else unit


def _refuse_unread(patch: patch_uses.StoredPatch, ids: Collection[str], what: str) -> None:
    """Refuse the change if an operation of `patch` this version cannot read names any of `ids`: it may take an amount
    of `what` that the change strands, and no one can tell (as a tag merge is refused, `tags`)."""
    if not patch.unread_ids.isdisjoint(ids):
        raise UnreadableError(f'{what} may be used by {_in_variant(patch)}, which this version cannot read')


def _in_variant(patch: patch_uses.StoredPatch) -> str:
    return f'variant {patch.name!r} of {patch.base_title!r}'


@dataclass(frozen=True)
class _Taken:
    """The yields a line takes the recipe at (through the variant it chooses), and whose measured weight that is, in a
    cook's words."""

    yields: Yields
    whose: str


Yield = Callable[[_AmountUser], _Taken]
"""The yields each user's line takes the recipe at, before or after an edit."""


class _YieldArgs(TypedDict):
    """One user's view of a `Yield`, as `sub_recipe_factor` and `fits_two_yields` take it by keyword."""

    yield_quantity: float | None
    yield_unit: str | None
    measured_weight_g: float | None
    extra_yields: ExtraPairs


def _args(yields: Yields) -> _YieldArgs:
    return _YieldArgs(
        yield_quantity=yields.quantity,
        yield_unit=yields.unit,
        measured_weight_g=yields.measured_weight_g,
        extra_yields=yields.extras,
    )


_BY_YIELD = 'its yield'


def _stranded(users: list[_AmountUser], title: str, old: Yield, new: Yield) -> list[_AmountUser]:
    """The users whose amount converted under `old` and no longer does under `new`."""

    def problem(user: _AmountUser, yield_: Yield) -> tuple[str, str] | None:
        return _amount_problem(user.quantity, user.unit, title, yield_(user).yields)

    return [user for user in users if problem(user, old) is None and problem(user, new) is not None]


@dataclass(frozen=True)
class _Whole:
    """What the whole recipe weighs to a line by weight, in grams, and what says so."""

    grams: float
    source: str


@dataclass(frozen=True)
class _Reread:
    """A user whose amount is read another way (`_reread`); for a weight taken from the measured weight before or
    after the edit, what the whole recipe weighed to it, and would."""

    user: _AmountUser
    wholes: tuple[_Whole, _Whole] | None = None


def _reread(users: list[_AmountUser], old: Yield, new: Yield, *, weight_set_or_cleared: bool = False) -> list[_Reread]:
    """The users whose amount is read another way under the new yields, and so takes a different amount of the recipe:
    a share of the yield before and a multiple after, or the reverse, or a share of another yield, where the old
    ones held two it fits (``scaling.fits_two_yields``: "6 cookie" of 12 "cookie", once only 24 "cookies" are left).
    Where it fits one, that yield's new count is the cook's to change: "1 loaf" of 1 loaf, then of 2 loaves.

    A weight that moves between a yield and a measured weight is read another way too ("250 g" of a recipe making 500 g
    and weighed at 1000 g, once it makes 2 layers, #407), and so is one that moves from a variant's own measured weight
    to its base's, unless the two agree within `SAME_WEIGHT`. A measured weight given in the same edit counts as the
    cook's own new number only when none was stored before. A variant's weight set or cleared is an edit of nothing
    else (`weight_set_or_cleared`), so every line then counts.

    "1 batch" of 2 batches is half the recipe, and of 24 cookies one whole recipe: both convert, so nothing else
    would say that the line now takes twice as much. Of 1 batch it is one whole recipe either way, so that edit is
    fine. What a line means is worked out from the yield unit at each read, not stored with it. One with no quantity
    ("as needed") takes no amount to change.
    """

    def reread(user: _AmountUser, quantity: float) -> _Reread | None:
        unit = user.unit
        taken_before, taken_after = old(user), new(user)
        yields_before, yields_after = _args(taken_before.yields), _args(taken_after.yields)
        same_kind = takes_multiple(unit, taken_before.yields.unit) == takes_multiple(unit, taken_after.yields.unit)
        sources = (
            taken_before.whose if _measured(unit, yields_before) else _BY_YIELD,
            taken_after.whose if _measured(unit, yields_after) else _BY_YIELD,
        )
        crosses = sources[0] != sources[1]
        moved = crosses and taken_before.yields.measured_weight_g is not None
        if not weight_set_or_cleared and same_kind and not moved and not fits_two_yields(unit, **yields_before):
            return None
        try:
            before = sub_recipe_factor(quantity, unit, **yields_before)
            after = sub_recipe_factor(quantity, unit, **yields_after)
        except (NoYieldError, IncompatibleYieldError):
            return None  # no factor at all: `_stranded` answers for that
        if math.isclose(before, after, rel_tol=SAME_WEIGHT if crosses else 1e-9):
            return None
        if sources == (_BY_YIELD, _BY_YIELD):
            return _Reread(user)
        whole_before, whole_after = (1 / sub_recipe_factor(1, 'g', **y) for y in (yields_before, yields_after))
        return _Reread(user, (_Whole(whole_before, sources[0]), _Whole(whole_after, sources[1])))

    found = (reread(user, user.quantity) for user in users if user.quantity is not None)
    return [one for one in found if one is not None]


def _measured(unit: str | None, yields: _YieldArgs) -> bool:
    return takes_measured_weight(unit, yield_unit=yields['yield_unit'], measured_weight_g=yields['measured_weight_g'])


def _grams_said(grams: float) -> str:
    """A weight as a message says it, rounded by far less than `SAME_WEIGHT`, so that typing it says the same."""
    return plain_number(round(grams, 1) if grams >= 100 else float(f'{grams:.3g}'))


def _refuse_changes(
    users: list[_AmountUser],
    title: str,
    old: Yield,
    new: Yield,
    *,
    what: str,
    changed: str,
    weigh: str | None = None,
    with_weight: Callable[[float], tuple[str, Yield]],
    reread_under: Callable[[Yield], list[_Reread]],
) -> None:
    """Raise InUseError naming the users the edit from `old` to `new` would strand, and those it would have read
    another way (`reread_under` the new yields: `_reread`), in order.

    `weigh` names what a measured weight would serve. `with_weight` gives the edit with that many grams in place of
    the weight it leaves the lines to, and what that weight is called: it is suggested when it would be saved.
    """
    stranded = _stranded(users, title, old, new)
    reread = reread_under(new)
    refused = [*stranded, *(one.user for one in reread)]
    if not refused:
        return
    # Said of both kinds when any is reread: an amount that no longer converts does not mean the same either.
    why = f'that its new {changed} cannot be converted to or scaled from'
    if reread:
        why = f'that would not mean the same with its new {changed}'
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
    causes = {one.wholes for one in reread}
    change = f'; change {which} first'
    if not stranded and len(causes) == 1 and (wholes := causes.pop()) is not None:
        before, after = (_grams_said(whole.grams) for whole in wholes)
        why += f': the whole recipe counted as {before} g ({wholes[0].source}) and would count as {after} g '
        why += f'({wholes[1].source})'
        change = f'. Change {which} first'
        name, kept = with_weight(float(before))
        if not _stranded(users, title, old, kept) and not reread_under(kept):
            change = f'. A {name} of {before} g keeps the amounts; or change {which} first'
    raise InUseError(
        f'{", ".join(names)} {takes} an amount of {what} {why}{change} (a multiple, unit "x", works with any yield)'
        f'{hint}'
    )


def check_yield_still_serves_users(conn: sqlite3.Connection, recipe: Recipe) -> None:
    """Refuse a yield, extra yield or measured weight change that strands an amount line: it converted before and no
    longer does ("3 cups" of a buttercream whose 6 cups extra yield is removed, #257). A yield unit that turns a
    line's share of the yield into a multiple, or back, or a line's share of one yield into another's, or of the
    measured weight, and so changes how much it takes, is refused the same way (`_reread`).

    The line may be another recipe's, or in a variant's patch (named "variant 'name' of 'base title'"), as a
    line body or a line it switches to one of this recipe's variants. A weight amount of a recipe whose
    yield is not a weight relies on its measured weight, so removing that is refused the same way. A line whose
    chosen variant sets its own yields or weight (`variant_yields`) does not rely on the base's for those.
    """
    old = conn.execute(
        'SELECT yield_quantity, yield_unit, measured_weight_g FROM recipe WHERE id = ?', (recipe.id,)
    ).fetchone()
    old_yields = _stored_yields(conn, recipe.id, old)
    new_yields = Yields(
        recipe.yield_quantity,
        recipe.yield_unit,
        recipe.measured_weight_g,
        tuple((extra.quantity, extra.unit) for extra in recipe.extra_yields),
    )
    if old_yields == new_yields:
        return  # an edit that keeps the yields never blocks on a line stranded before this rule
    metas: dict[str | None, dict[str, Any]] = {}

    def taken(base: Yields) -> Yield:
        def of(user: _AmountUser) -> _Taken:
            if user.variant_id not in metas:
                metas[user.variant_id] = variant_meta(conn, user.variant_id)
            meta = metas[user.variant_id]
            own = meta.get('measured_weight_g') is not None
            return _Taken(overlaid(base, meta), "the variant's measured weight" if own else 'its measured weight')

        return of

    changed = (
        ('yield', (old_yields.quantity, old_yields.unit) != (new_yields.quantity, new_yields.unit)),
        ('extra yields', old_yields.extras != new_yields.extras),
        ('measured weight', old_yields.measured_weight_g != new_yields.measured_weight_g),
    )
    what = ' and '.join(name for name, differs in changed if differs)
    weigh = repr(recipe.title) if new_yields.measured_weight_g is None else None
    users = _amount_users(conn, recipe.id, f'recipe {recipe.title!r}')
    before = taken(old_yields)

    def with_weight(grams: float) -> tuple[str, Yield]:
        name, yields = _weighed(new_yields, grams)
        return name, taken(yields)

    _refuse_changes(
        users,
        recipe.title,
        before,
        taken(new_yields),
        what=repr(recipe.title),
        changed=what,
        weigh=weigh,
        with_weight=with_weight,
        reread_under=lambda new: _reread(users, before, new),
    )


def _weighed(yields: Yields, grams: float) -> tuple[str, Yields]:
    """`yields` with `grams` in place of the weight a line by weight is taken against, and what that weight is called:
    the yield's, if it is a weight or has an extra yield by weight (which a measured weight is refused beside), else
    the measured weight."""
    if is_weight_unit(yields.unit):
        return 'yield', replace(yields, quantity=grams, unit='g')
    if any(is_weight_unit(unit) for _, unit in yields.extras):
        extras = tuple((grams, 'g') if is_weight_unit(unit) else (count, unit) for count, unit in yields.extras)
        return 'yield', replace(yields, extras=extras)
    return 'measured weight', replace(yields, measured_weight_g=grams)


def check_variant_yields_still_serve_users(
    conn: sqlite3.Connection, variant_id: str, name: str, old: Sequence[Operation], new: Sequence[Operation]
) -> None:
    """Refuse a variant edit whose new yields (its own main or extra yields, v2, or its measured weight) strand an
    amount line that takes that variant, or change how much of the variant the line takes, as a recipe's own yield
    change is refused (`check_yield_still_serves_users`). A measured weight set beside an extra yield by weight, or
    cleared, counts as such a change too (#407).

    The line may choose the variant itself, or be switched to it by another variant's patch. InUseError names them.
    """
    base = conn.execute(
        'SELECT r.id, r.title, r.yield_quantity, r.yield_unit, r.measured_weight_g FROM variant v '
        'JOIN recipe r ON r.id = v.base_recipe_id WHERE v.id = ?',
        (variant_id,),
    ).fetchone()
    stored = _stored_yields(conn, base['id'], base)
    old_meta, new_meta = meta_overrides(old), meta_overrides(new)
    old_yields, new_yields = overlaid(stored, old_meta), overlaid(stored, new_meta)
    if old_yields == new_yields:
        return
    title = f'variant {name!r} of {base["title"]!r}'

    def taken(meta: dict[str, Any], yields: Yields) -> Yield:
        own = meta.get('measured_weight_g') is not None
        found = _Taken(yields, "the variant's measured weight" if own else "the original recipe's measured weight")
        return lambda _: found

    def with_weight(grams: float) -> tuple[str, Yield]:
        if weight_only:
            called, yields = 'measured weight', replace(new_yields, measured_weight_g=grams)
        else:
            called, yields = _weighed(new_yields, grams)
        meta = new_meta | {'measured_weight_g': grams} if called == 'measured weight' else new_meta
        return called, taken(meta, yields)

    users = _variant_users(conn, variant_id, title, typed='yield_unit' in old_meta or 'yield_unit' in new_meta)
    before = taken(old_meta, old_yields)
    weight_only = (old_yields.quantity, old_yields.unit, old_yields.extras) == (
        new_yields.quantity,
        new_yields.unit,
        new_yields.extras,
    )
    # Another number typed is the cook's own; the base's, once the variant's is cleared, is not.
    typed = old_yields.measured_weight_g is not None and new_meta.get('measured_weight_g') is not None

    def reread_under(after: Yield) -> list[_Reread]:
        if not weight_only:
            return _reread(users, before, after)
        return [] if typed else _reread(users, before, after, weight_set_or_cleared=True)

    changed = (
        ('yield', (old_yields.quantity, old_yields.unit) != (new_yields.quantity, new_yields.unit)),
        ('extra yields', old_yields.extras != new_yields.extras),
        ('measured weight', old_yields.measured_weight_g != new_yields.measured_weight_g),
    )
    _refuse_changes(
        users,
        base['title'],
        before,
        taken(new_meta, new_yields),
        what=title,
        changed=' and '.join(what for what, differs in changed if differs),
        with_weight=with_weight,
        reread_under=reread_under,
    )


def check_switch_amount(
    conn: sqlite3.Connection,
    base_recipe_id: str,
    line_id: str,
    switch_to: str | None,
    loc: tuple[str | int, ...],
    *,
    body: LineBody | None = None,
) -> None:
    """Refuse switching an amount line of `base_recipe_id` to a variant its amount cannot be taken from: a stored line,
    or `body`, a line the same patch adds or puts in place (#287).

    Nothing is checked when the line is gone or names another recipe: resolution reports that switch as stale.
    """
    if body is not None:
        if body.sub_recipe_id is None:
            return
        sub = conn.execute(
            'SELECT id AS sub_recipe_id, title, yield_quantity, yield_unit, measured_weight_g FROM recipe WHERE id = ?',
            (body.sub_recipe_id,),
        ).fetchone()
        amount = (body.quantity, body.quantity_text, body.unit)
    else:
        sub = conn.execute(
            'SELECT l.quantity, l.quantity_text, l.unit, l.sub_recipe_id, s.title, s.yield_quantity, s.yield_unit, '
            's.measured_weight_g FROM ingredient_line l JOIN recipe s ON s.id = l.sub_recipe_id '
            'WHERE l.id = ? AND l.recipe_id = ?',
            (line_id, base_recipe_id),
        ).fetchone()
        amount = None if sub is None else (sub['quantity'], sub['quantity_text'], sub['unit'])
    if sub is None or amount is None:
        return
    if switch_to is not None:
        target = conn.execute('SELECT base_recipe_id FROM variant WHERE id = ?', (switch_to,)).fetchone()
        if target is None or target['base_recipe_id'] != sub['sub_recipe_id']:
            return
    yields = variant_yields(conn, switch_to, _stored_yields(conn, sub['sub_recipe_id'], sub))
    quantity, text, unit = amount
    line = IngredientLine(
        id=line_id,
        position=0,
        quantity_text=text,
        quantity=quantity,
        unit=unit,
        sub_recipe_id=sub['sub_recipe_id'],
        sub_recipe_variant_id=switch_to,
    )
    problem = _amount_problem(quantity, _unit_read(conn, line, yields), sub['title'], yields)
    if problem is not None:
        raise InvalidFieldError(loc, problem[1])


def _amount_problem(quantity: float | None, unit: str | None, title: str, yields: Yields) -> tuple[str, str] | None:
    """The field at fault and why `quantity` `unit` of the sub-recipe `title`, taken against `yields`, has no factor;
    None if it has one."""
    if quantity is None:
        return None  # "as needed": no amount, so no factor to lose
    amount = f'{quantity:g} {unit}' if unit is not None and unit.strip() else f'{quantity:g}'
    # A weight would convert through a measured weight, which the sub-recipe does not have (yet).
    weigh = f', or give {title!r} a measured weight' if is_weight_unit(unit) else ''
    try:
        factor = sub_recipe_factor(quantity, unit, **_args(yields))
    except NoYieldError:
        return 'unit', (
            f'{title!r} has no yield quantity to take {amount} from; ask for a multiple (unit "x") instead{weigh}'
        )
    except IncompatibleYieldError:
        listed = [(yields.quantity, yields.unit)] if yields.quantity is not None and yields.unit is not None else []
        listed += list(yields.extras)
        said = ' or '.join(f'{q:g} {u}' for q, u in listed)
        units = ' or '.join(dict.fromkeys(u for _, u in listed))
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
