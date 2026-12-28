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
    RemoveLine,
    ReplaceLine,
    SwitchSubVariant,
    meta_overrides,
    parse_operations,
)
from recipeasy.domain.ranges import plain_number
from recipeasy.domain.recipe import (
    ExtraYield,
    IngredientLine,
    Recipe,
    names_yield_unit,
    share_unit,
    takes_multiple,
    typed_multiple,
)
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


@dataclass(frozen=True)
class Switch:
    """A stored line a patch switches and leaves as stored: the variant it ends up taking, and where that was set."""

    variant_id: str | None
    at: int


@dataclass(frozen=True)
class PatchLines:
    """The lines a patch changes, followed through it as `patch.apply` follows them: those it adds or puts in place
    (`put_in`, by line id), and the stored lines it only switches (`switched`). A line the patch removes is in
    neither: it asks for nothing."""

    put_in: dict[str, PatchLine]
    switched: dict[str, Switch]


def patch_lines(conn: sqlite3.Connection, operations: Sequence[Operation]) -> PatchLines:
    """The lines the operations add, replace or switch, as they stand once the patch is applied (`PatchLines`).

    A line replaced keeps the variant it took, whether the stored line chose it or a switch before the replace did,
    while it names the same sub-recipe (`patch._replace_line`).
    """
    put_in: dict[str, PatchLine] = {}
    switched: dict[str, Switch] = {}
    for index, op in enumerate(operations):
        if isinstance(op, AddLine):
            put_in[op.line.id] = PatchLine(op.line, None, index)
        elif isinstance(op, ReplaceLine):
            before = put_in.get(op.line_id)
            if before is not None:
                sub, variant, switch_at = before.body.sub_recipe_id, before.variant_id, before.switch_at
            else:
                row = conn.execute(
                    'SELECT sub_recipe_id, sub_recipe_variant_id FROM ingredient_line WHERE id = ?', (op.line_id,)
                ).fetchone()
                sub, variant, switch_at = (None, None, None) if row is None else (*row, None)
                if (switch := switched.pop(op.line_id, None)) is not None:
                    variant, switch_at = switch.variant_id, switch.at
            # A variant is one recipe's: kept while the line names the same sub-recipe, dropped otherwise.
            kept = op.line.sub_recipe_id is not None and op.line.sub_recipe_id == sub
            put_in[op.line_id] = PatchLine(op.line, variant if kept else None, index, switch_at if kept else None)
        elif isinstance(op, SwitchSubVariant):
            if op.line_id in put_in:
                put_in[op.line_id] = replace(put_in[op.line_id], variant_id=op.variant_id, switch_at=index)
            else:
                switched[op.line_id] = Switch(op.variant_id, index)
        elif isinstance(op, RemoveLine):
            put_in.pop(op.line_id, None)
            switched.pop(op.line_id, None)
    return PatchLines(put_in, switched)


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
    # A patch's multiple ('x') by the word the cook typed ("batch" of "1 batch"): resolution reads that word against
    # the yield unit of a variant setting its own (`resolution._with_sub_yields`), so it is read so where the yields
    # it is taken at are such a variant's (`_unit_of`). None for a stored line, whose unit was settled when saved.
    word: str | None = None
    # A stored line the patch only switches: the patch holds no amount for it (the hint to retype one says so).
    switched_only: bool = False


def _patch_user(
    patch: patch_uses.StoredPatch,
    quantity: float | None,
    unit: str | None,
    text: str | None,
    variant_id: str | None,
    *,
    switched_only: bool = False,
) -> _AmountUser:
    word = typed_multiple(unit, text)
    return _AmountUser(_in_variant(patch), True, quantity, unit, variant_id, word, switched_only)


def _amount_users(conn: sqlite3.Connection, recipe_id: str, what: str) -> list[_AmountUser]:
    """Every line asking for an amount of the recipe `recipe_id` (`what`, in a cook's words), of any of its variants
    or of itself.

    A patch's references are those `patch_refs` reports. An operation this version cannot read that names the recipe,
    or one of the lines taking it, may ask for an amount no one can check: UnreadableError. A patch's line is taken
    as it ends up once the patch is applied (`patch_lines`): through the variant it then chooses, its body or, for a
    stored line it only switches, the stored amount.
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
            for line in patch_lines(conn, patch.operations).put_in.values():
                if line.body.sub_recipe_id == recipe_id:
                    body = line.body
                    users.append(_patch_user(patch, body.quantity, body.unit, body.quantity_text, line.variant_id))
    # A switch of a stored line taking the recipe asks for that line's amount, of the variant switched to.
    lines = {
        row['id']: row
        for row in conn.execute(
            'SELECT id, quantity, quantity_text, unit FROM ingredient_line WHERE sub_recipe_id = ?', (recipe_id,)
        )
    }
    for patch in patch_uses.stored_patches(conn, lines) if lines else ():
        _refuse_unread(patch, lines, what)
        for line_id, switch in patch_lines(conn, patch.operations).switched.items():
            if (row := lines.get(line_id)) is not None:
                users.append(
                    _patch_user(
                        patch, row['quantity'], row['unit'], row['quantity_text'], switch.variant_id, switched_only=True
                    )
                )
    return users


def _variant_users(conn: sqlite3.Connection, variant_id: str, what: str) -> list[_AmountUser]:
    """Every line asking for an amount of the variant `variant_id` (`what`): lines choosing it, and patches switching
    a line to it, a stored one or one the patch adds or puts in place, as the line ends up (`patch_lines`).
    UnreadableError if an operation this version cannot read names it."""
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
        for line in lines.put_in.values():
            if line.variant_id == variant_id:
                body = line.body
                users.append(_patch_user(patch, body.quantity, body.unit, body.quantity_text, variant_id))
        for line_id, switch in lines.switched.items():
            if switch.variant_id != variant_id:
                continue
            row = conn.execute(
                'SELECT quantity, quantity_text, unit FROM ingredient_line WHERE id = ?', (line_id,)
            ).fetchone()
            if row is not None:  # a switch of a line that is gone asks for nothing
                users.append(
                    _patch_user(
                        patch, row['quantity'], row['unit'], row['quantity_text'], variant_id, switched_only=True
                    )
                )
    return users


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
    own_unit: bool = False  # the yields are a variant's that sets its own yield unit (patch v2)


def _unit_of(user: _AmountUser, taken: _Taken) -> str | None:
    """The user's unit as resolution reads it at `taken`: a patch's typed multiple's word, where a variant's own yield
    unit names it, is a share of that yield ("1 batch" of 2 batches, `recipe.share_unit`); else the unit as stored."""
    if user.word is not None and taken.own_unit and names_yield_unit(user.word, taken.yields.unit):
        return user.word
    return user.unit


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
        taken = yield_(user)
        return _amount_problem(user.quantity, _unit_of(user, taken), title, taken.yields)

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
    # Read another way because a patch's typed multiple is read by its word at one side only (`_unit_of`).
    by_word: bool = False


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
        taken_before, taken_after = old(user), new(user)
        # A patch's typed multiple may read as a share at one and a multiple at the other (`_unit_of`).
        unit_before, unit_after = _unit_of(user, taken_before), _unit_of(user, taken_after)
        yields_before, yields_after = _args(taken_before.yields), _args(taken_after.yields)
        same_kind = takes_multiple(unit_before, taken_before.yields.unit) == takes_multiple(
            unit_after, taken_after.yields.unit
        )
        sources = (
            taken_before.whose if _measured(unit_before, yields_before) else _BY_YIELD,
            taken_after.whose if _measured(unit_after, yields_after) else _BY_YIELD,
        )
        crosses = sources[0] != sources[1]
        moved = crosses and taken_before.yields.measured_weight_g is not None
        if (
            not weight_set_or_cleared
            and same_kind
            and unit_before == unit_after
            and not moved
            and not fits_two_yields(unit_before, **yields_before)
        ):
            return None
        try:
            before = sub_recipe_factor(quantity, unit_before, **yields_before)
            after = sub_recipe_factor(quantity, unit_after, **yields_after)
        except (NoYieldError, IncompatibleYieldError):
            return None  # no factor at all: `_stranded` answers for that
        if math.isclose(before, after, rel_tol=SAME_WEIGHT if crosses else 1e-9):
            return None
        if sources == (_BY_YIELD, _BY_YIELD):
            return _Reread(user, by_word=unit_before != unit_after)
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
    # A multiple works with any yield, but "1 batch" is a multiple only until it is read by its word: then the amount
    # must be typed so that it reads the same either way.
    tip = '(a multiple, unit "x", works with any yield)'
    by_word = [one.user for one in reread if one.by_word and one.user.word is not None]
    if by_word:
        word = by_word[0].word
        # A line the patch put in has its amount there to retype; a stored line it only switches has none yet.
        if all(user.switched_only for user in by_word):
            fix = 'have the patch replace the line with its own amount'
        else:
            fix = 'give the amount in the patch'
        tip = (
            f'(a typed "{word}" is read against a variant\'s own yield unit: {fix}, as a multiple such as "1 x" or '
            f'a share such as "½ {word}")'
        )
    raise InUseError(f'{", ".join(names)} {takes} an amount of {what} {why}{change} {tip}{hint}')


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
            whose = "the variant's measured weight" if own else 'its measured weight'
            return _Taken(overlaid(base, meta), whose, 'yield_unit' in meta)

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
    # A patch's typed "1 batch" is read by its word only against a variant's own yield unit (`_unit_of`): setting the
    # base's own yield as the variant's, or clearing it back to the base's, can change what such a line takes.
    unit_set_or_cleared = ('yield_unit' in old_meta) != ('yield_unit' in new_meta)
    if old_yields == new_yields and not unit_set_or_cleared:
        return
    title = f'variant {name!r} of {base["title"]!r}'

    def taken(meta: dict[str, Any], yields: Yields) -> Yield:
        own = meta.get('measured_weight_g') is not None
        whose = "the variant's measured weight" if own else "the original recipe's measured weight"
        # The variant's own yield unit before, and after: a patch's "1 batch" may be read by its word at one only.
        found = _Taken(yields, whose, 'yield_unit' in meta)
        return lambda _: found

    def with_weight(grams: float) -> tuple[str, Yield]:
        if weight_only:
            called, yields = 'measured weight', replace(new_yields, measured_weight_g=grams)
        else:
            called, yields = _weighed(new_yields, grams)
        meta = new_meta | {'measured_weight_g': grams} if called == 'measured weight' else new_meta
        return called, taken(meta, yields)

    users = _variant_users(conn, variant_id, title)
    before = taken(old_meta, old_yields)
    weight_only = not unit_set_or_cleared and (old_yields.quantity, old_yields.unit, old_yields.extras) == (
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

    main_differs = (old_yields.quantity, old_yields.unit) != (new_yields.quantity, new_yields.unit)
    changed = (
        ('yield', main_differs or unit_set_or_cleared),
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


def check_switched_lines_read_the_same(conn: sqlite3.Connection, recipe: Recipe) -> None:
    """Refuse an edit of a recipe's line text that changes what a patch switching that line takes, though its amount
    as stored does not change (#287 review).

    A recipe's line is settled when saved, but a patch switching it to a variant with its own yield unit reads a
    multiple's typed word against that unit (`_unit_of`): retyping "1 x" as "1 batch" (still a multiple of a recipe
    making cakes) would make the switched line half of a variant making 2 batches. Refused where the reading there,
    a multiple or a share, changes while the stored unit stays; InUseError names the patch. A changed unit, or another
    sub-recipe, is a new amount the patch takes as it is, as any change of the line's number is.
    """
    stored = {
        row['id']: row
        for row in conn.execute(
            'SELECT id, quantity_text, unit, sub_recipe_id FROM ingredient_line '
            'WHERE recipe_id = ? AND sub_recipe_id IS NOT NULL',
            (recipe.id,),
        )
    }
    retyped = {
        line.id: (stored[line.id], line)
        for line in recipe.lines
        if line.id in stored
        and stored[line.id]['sub_recipe_id'] == line.sub_recipe_id
        and stored[line.id]['unit'] == line.unit
        and stored[line.id]['quantity_text'] != line.quantity_text
    }
    if not retyped:
        return
    refused: list[str] = []
    word = None  # the typed word read as a share, on one side or the other
    for patch in patch_uses.stored_patches(conn, retyped):
        _refuse_unread(patch, retyped, f'recipe {recipe.title!r}')
        for line_id, switch in patch_lines(conn, patch.operations).switched.items():
            if line_id not in retyped or switch.variant_id is None:
                continue
            row, line = retyped[line_id]
            target = conn.execute(
                'SELECT v.name, v.base_recipe_id, r.title FROM variant v JOIN recipe r ON r.id = v.base_recipe_id '
                'WHERE v.id = ?',
                (switch.variant_id,),
            ).fetchone()
            meta = variant_meta(conn, switch.variant_id)
            if target is None or target['base_recipe_id'] != line.sub_recipe_id or 'yield_unit' not in meta:
                continue  # a stale switch, or a variant whose yield unit is the base's: read as stored
            unit = meta['yield_unit']
            before = share_unit(row['unit'], row['quantity_text'], unit)
            after = share_unit(line.unit, line.quantity_text, unit)
            if (before == row['unit']) == (after == line.unit):
                continue  # a multiple, or a share of the yield, either way ("1 batch" and "1 batches")
            word = after if before == row['unit'] else before
            made = f'{meta["yield_quantity"]:g} {unit}' if meta.get('yield_quantity') is not None else unit
            refused.append(
                f'{_in_variant(patch)} switches the line {row["quantity_text"]!r} to variant {target["name"]!r} of '
                f'{target["title"]!r}, making {made}: there {_reading(row["quantity_text"], before, row["unit"])}, '
                f'and {_reading(line.quantity_text, after, row["unit"])}'
            )
    if refused:
        raise InUseError(
            f'{"; ".join(refused)}. Keep the text, or have the patch replace the line with its own amount (a '
            f'multiple, such as "1 x", or a share, such as "½ {word}")'
        )


def _reading(text: str | None, read: str | None, stored_unit: str | None) -> str:
    """What `text` is when read as `read`: the stored multiple, or a share of the variant's yield."""
    return f'{text!r} is {"a multiple of it" if read == stored_unit else "a share of its yield"}'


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
