"""Turning an import draft into a variant (#275): propose its patch against a base, and save it (with its base).

The comparison is `domain.variant_proposal`; this reads what it compares from the database. A base is a saved recipe,
or another import still in review, read as a **stand-in**: the recipe its draft would save, its line and step ids
worked out from the import's id and each line's place (`stand_in_id`), so a patch proposed against the stand-in
still applies once the base is saved under those very ids (`save_with_base`). A base draft edited since the proposal
gives other ids to other lines, so a save with the cook's operations names the base draft's `updated_at` it was
proposed against, and is refused (409) when the draft has moved on.

Nothing here invents an operation: the patch is format v1 as stored (ADR-0003), checked and saved by the variant
path every variant takes (`variants.create_variant`, which runs `variant_review.check_save`).
"""

import hashlib
import sqlite3
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from recipeasy import db
from recipeasy.domain.catalogue import Tag, top_category
from recipeasy.domain.errors import ConflictError, InvalidFieldError, NotFoundError
from recipeasy.domain.names import name_key
from recipeasy.domain.patch import AddTag, Operation
from recipeasy.domain.recipe import Recipe
from recipeasy.domain.regions import infer_region
from recipeasy.domain.resolution import stale_operations
from recipeasy.domain.variant import Variant, sub_recipe_name
from recipeasy.domain.variant_proposal import (
    DraftReading,
    Problem,
    ProblemReason,
    Proposal,
    UnreadLine,
    propose,
    read_draft,
    unread_lines,
)
from recipeasy.repositories import catalogue, library_writes
from recipeasy.repositories import imports as imports_repo
from recipeasy.repositories import recipes as recipes_repo
from recipeasy.repositories import resolution as resolution_repo
from recipeasy.repositories import tags as tags_repo
from recipeasy.repositories import variants as variants_repo
from recipeasy.repositories.imports import ImportJob

__all__ = [
    'BaseRef',
    'ProposalResult',
    'propose_variant',
    'save_as_variant',
    'VariationToSave',
    'save_with_base',
    'save_with_variations',
    'stand_in_id',
]

DraftHolds = Literal['whole_recipe', 'changes_only']
Pairs = Sequence[tuple[int, str | None]]  # the cook's pairings: (draft index, base id or None), in the order sent


def stand_in_id(import_id: str, kind: str, index: int) -> str:
    """The id a base draft's `index`th line, step or tag (or its recipe, index 0) has as a stand-in, and keeps once
    saved by `save_with_base`: a lowercase uuid4, the same for the same import and place."""
    digest = hashlib.sha256(f'recipeasy stand-in base\0{import_id}\0{kind}\0{index}'.encode()).digest()
    return str(uuid.UUID(bytes=digest[:16], version=4))


@dataclass(frozen=True)
class BaseRef:
    """What a proposal was made against: a saved recipe, or an import in review read as a stand-in."""

    kind: Literal['recipe', 'import']
    recipe_id: str  # the stand-in's id for an import: the id the recipe will have if saved with `save_with_base`
    title: str
    import_id: str | None = None
    import_updated_at: str | None = None  # the base draft as compared; a save with operations names it
    problems: tuple[Problem, ...] = ()  # why an import's draft could not be saved as the base yet (#323)
    unread_lines: tuple[UnreadLine, ...] = ()  # an import's lines the comparison is without (#318)


@dataclass(frozen=True)
class ProposalResult:
    """A proposal, what it was made against, and whether the draft was read as a whole variant or its changes."""

    base: BaseRef
    draft_holds: DraftHolds
    proposal: Proposal
    draft_updated_at: str  # the import's draft as compared: a save with these operations names it
    base_recipe: Recipe  # the base as compared (a stand-in for an import), to show its lines and steps by id
    sub_recipe_names: Mapping[str, str] = field(
        default_factory=dict[str, str]
    )  # what each line naming one uses, by line id


def propose_variant(
    conn: sqlite3.Connection,
    job_id: str,
    *,
    base_recipe_id: str | None = None,
    base_import_id: str | None = None,
    draft_holds: DraftHolds | None = None,
    line_pairs: Pairs = (),
    step_pairs: Pairs = (),
    create_tags: Sequence[str] = (),
) -> ProposalResult:
    """Propose the patch turning a base into an import's draft; nothing is written.

    With neither base given, the draft's `variant_of_import` is the base: its recipe if saved, else its draft as a
    stand-in. `draft_holds` defaults to what the draft was read as (`_holds_whole`). `line_pairs` and
    `step_pairs` are the cook's own pairings, made before the rest (`variant_proposal.propose`), and `create_tags`
    the new tags the cook asked for, which only a save creates.
    NotFoundError, ConflictError (saved, or no draft) or InvalidFieldError (no base to compare with, or a
    pairing that names a line or step there is not) as the API maps them.
    """
    with db.read_snapshot(conn):
        job = _job_in_review(conn, job_id)
        draft = _draft(job, 'import')
        base, base_ref = _base(conn, job, draft, base_recipe_id, base_import_id)
        holds = draft_holds or ('whole_recipe' if _holds_whole(draft) else 'changes_only')
        proposal = _propose(
            conn,
            base,
            draft,
            whole=holds == 'whole_recipe',
            line_pairs=line_pairs,
            step_pairs=step_pairs,
            base_unread=base_ref.unread_lines,
            create_tags=create_tags,
        )
        library = resolution_repo.library(conn)
        # By name alone, so that a variant whose patch cannot be read is named too.
        variant_names = {row['id']: row['name'] for row in conn.execute('SELECT id, name FROM variant')}
        used: dict[str, str] = {}
        for line in base.lines:
            if line.sub_recipe_id is not None and (sub := library.recipe(line.sub_recipe_id)) is not None:
                used[line.id] = sub_recipe_name(sub.title, variant_names.get(line.sub_recipe_variant_id or ''))
    return ProposalResult(base_ref, holds, proposal, job.updated_at, base, used)


def save_as_variant(
    conn: sqlite3.Connection,
    job_id: str,
    *,
    base_recipe_id: str,
    name: str,
    operations: Callable[[], tuple[Operation, ...]],
    updated_at: str | None = None,
    create_tags: Sequence[str] = (),
) -> imports_repo.SavedVariantJob:
    """Save an import as a variant of a saved recipe, with the operations given, and mark the import saved.

    `operations` gives them as stored, read inside the transaction (a typed portion is read against the base as it is
    then). Every variant rule applies, as for `POST /api/recipes/{id}/variants`; nothing is written if one fails.
    `updated_at`, if given, is the draft the operations were proposed from: one edited since is a ConflictError.
    `create_tags` names tags of the draft to add, created in the same transaction if new (#448).
    """
    with db.transaction(conn):
        imports_repo.check_in_review(conn, job_id)
        job = _job_in_review(conn, job_id)
        _check_unchanged(job, updated_at)
        draft = job.draft or {}
        return imports_repo.save_job_as_variant(
            conn,
            job_id,
            lambda: _create_variant(
                conn,
                base_recipe_id,
                name,
                _with_new_tags(conn, base_recipe_id, draft, operations(), create_tags),
                draft.get('source'),
            ),
        )


@dataclass(frozen=True)
class SavedWithBase:
    """The base recipe and the variant saved together, and the photos neither import's save took."""

    recipe: Recipe
    variant: Variant
    unused_photos: tuple[str, ...]


def save_with_base(
    conn: sqlite3.Connection,
    job_id: str,
    *,
    base_import_id: str,
    name: str | None,
    operations: Callable[[Recipe], tuple[Operation, ...]] | None,
    base_updated_at: str | None,
    updated_at: str | None = None,
    create_tags: Sequence[str] = (),
) -> SavedWithBase:
    """Save a base import as a recipe and this import as its variant, in one transaction: both or neither.

    The base is saved as its stand-in, under the stand-in's ids, so the cook's `operations` (proposed against the
    stand-in) target the saved lines; they then name the base draft they were proposed against (`base_updated_at`).
    Without operations, the proposal is made now and saved, refused if it has problems: the cook must see those.
    `name` defaults to the draft's title; `create_tags` is as for `save_as_variant`.
    """
    saved = save_with_variations(
        conn,
        base_import_id,
        [VariationToSave(job_id, name, operations, updated_at, create_tags)],
        base_updated_at=base_updated_at,
        where=(),
        base_field='base_import_id',
    )
    return SavedWithBase(saved.recipe, saved.variants[0], saved.unused_photos)


@dataclass(frozen=True)
class VariationToSave:
    """One import to save as a variant of the base: its name (None: the draft's title) and operations (None: the
    proposal made now, refused if it has problems), given the base as saved."""

    job_id: str
    name: str | None
    operations: Callable[[Recipe], tuple[Operation, ...]] | None
    updated_at: str | None = None  # the draft the operations were proposed from; one edited since is refused
    create_tags: Sequence[str] = ()  # tags of the draft to add, created first if new


@dataclass(frozen=True)
class SavedWithVariations:
    """The base recipe, each variant saved on it in the order given, and the photos no import's save took."""

    recipe: Recipe
    variants: tuple[Variant, ...]
    unused_photos: tuple[str, ...]


def save_with_variations(
    conn: sqlite3.Connection,
    base_import_id: str,
    variations: Sequence[VariationToSave],
    *,
    base_updated_at: str | None,
    where: tuple[str | int, ...] = ('variations',),
    base_field: str = 'base_import',
) -> SavedWithVariations:
    """Save a base import as a recipe and each of `variations` as its variant, in one transaction: all or none.

    As `save_with_base`, for each variation in turn; a refusal names the variation by its place in `variations`
    (under `where`), and nothing is written. Operations sent for any variation need `base_updated_at`.
    """
    job_ids = [variation.job_id for variation in variations]
    if base_import_id in job_ids:
        loc = (*where, job_ids.index(base_import_id), 'import_id') if where else (base_field,)
        raise InvalidFieldError(loc, 'an import cannot be the base of its own variant')
    for index, job_id in enumerate(job_ids):
        if job_id in job_ids[:index]:
            raise InvalidFieldError((*where, index, 'import_id'), 'this import is in the list already')
    # One library write: the base and every variant are saved, and their resolved rows rebuilt once, at its end.
    with library_writes.library_write(conn) as write:
        write.no_rows()  # its own writes are to the import jobs; the saves inside say what they change
        drafts = [
            _own_draft(conn, v) if where == () else _variation_draft(conn, v, where, i)
            for i, v in enumerate(variations)
        ]
        base_job = _job_in_review(conn, base_import_id, field=base_field)
        if any(variation.operations is not None for variation in variations):
            if base_updated_at is None:
                raise InvalidFieldError(
                    ('base_updated_at',), "give the base import's updated_at the operations were proposed against"
                )
            if base_updated_at != base_job.updated_at:
                raise ConflictError(
                    f"the original recipe's import {base_import_id} has changed since the operations were proposed: "
                    'propose again'
                )
        reading = _stand_in(conn, base_job)
        _refuse_problems(reading.problems, reading.unsure, ('base_import',))
        try:
            saved_base = imports_repo.save_job(
                conn,
                base_import_id,
                reading.recipe,
                minted_ids=_minted_ids(reading),
                step_photos=_step_photos(base_job, reading),
            )
        except InvalidFieldError as error:
            raise InvalidFieldError(('base_import', *error.loc), error.message) from None
        variants: list[Variant] = []
        unused = [*saved_base.unused_photos]
        for index, (variation, draft) in enumerate(zip(variations, drafts, strict=True)):
            at = (*where, index) if where else ()
            if variation.operations is None:
                proposal = _propose(
                    conn, saved_base.recipe, draft, whole=_holds_whole(draft), create_tags=variation.create_tags
                )
                _refuse_problems(proposal.problems, frozenset(), (*at, 'proposal'))
                ops = proposal.operations
            else:
                ops = variation.operations(saved_base.recipe)
            ops = _with_new_tags(conn, saved_base.recipe.id, draft, ops, variation.create_tags, at)
            variant_name = variation.name or (draft.get('title') or '').strip()
            if not variant_name:
                raise InvalidFieldError((*at, 'name'), 'name the variant: the draft has no title')
            source = draft.get('source')
            try:
                saved = imports_repo.save_job_as_variant(
                    conn,
                    variation.job_id,
                    lambda ops=ops, variant_name=variant_name, source=source: _create_variant(
                        conn, saved_base.recipe.id, variant_name, ops, source
                    ),
                )
            except InvalidFieldError as error:
                raise InvalidFieldError((*at, *error.loc), error.message) from None
            variants.append(saved.variant)
            unused += saved.unused_photos
    return SavedWithVariations(recipes_repo.get_recipe(conn, saved_base.recipe.id), tuple(variants), tuple(unused))


# ---- helpers ----


def _variation_draft(
    conn: sqlite3.Connection, variation: 'VariationToSave', where: tuple[str | int, ...], index: int
) -> dict[str, Any]:
    """A variation's draft, refused at its place in the list: unknown (422), saved, with no draft or edited since
    its operations were proposed (409)."""
    try:
        job = imports_repo.get_job(conn, variation.job_id)
    except NotFoundError:
        raise InvalidFieldError((*where, index, 'import_id'), f'no import with id {variation.job_id}') from None
    if job.status != 'review':
        raise ConflictError(f'import {variation.job_id} has already been saved')
    _check_unchanged(job, variation.updated_at)
    return _draft(job, 'import')


def _own_draft(conn: sqlite3.Connection, variation: 'VariationToSave') -> dict[str, Any]:
    """The draft of the one import `save_with_base` saves: unknown (404), saved, no draft or edited since (409)."""
    job = _job_in_review(conn, variation.job_id)
    _check_unchanged(job, variation.updated_at)
    return _draft(job, 'import')


def _check_unchanged(job: ImportJob, updated_at: str | None) -> None:
    """ConflictError if the job's draft was edited since `updated_at` (None: not checked)."""
    if updated_at is not None and updated_at != job.updated_at:
        raise ConflictError(f'the import {job.id} has changed since its operations were proposed: propose again')


def _job_in_review(conn: sqlite3.Connection, job_id: str, *, field: str | None = None) -> ImportJob:
    try:
        job = imports_repo.get_job(conn, job_id)
    except NotFoundError:
        if field is None:
            raise
        raise InvalidFieldError((field,), f'no import with id {job_id}') from None
    if job.status != 'review':
        raise ConflictError(f'import {job_id} has already been saved')
    return job


def _draft(job: ImportJob, what: str) -> dict[str, Any]:
    if job.draft is None:
        raise ConflictError(f'the {what} {job.id} has no draft to compare: fill it in, or read it, first')
    return job.draft


def _holds_whole(draft: dict[str, Any]) -> bool:
    """Whether a draft lists the whole recipe: any but one a model read as a variant given only as its changes, which
    a link to its base says, or, when that link was dropped, its changes in words."""
    return bool(draft.get('variant_complete')) or not (draft.get('variant_of_import') or draft.get('variant_changes'))


def _base(
    conn: sqlite3.Connection,
    job: ImportJob,
    draft: dict[str, Any],
    base_recipe_id: str | None,
    base_import_id: str | None,
) -> tuple[Recipe, BaseRef]:
    if base_recipe_id is not None and base_import_id is not None:
        raise InvalidFieldError(('base_import_id',), 'give a base recipe or a base import, not both')
    if base_recipe_id is None and base_import_id is None:
        base_import_id = draft.get('variant_of_import')
        if base_import_id is None:
            raise InvalidFieldError(('base_recipe_id',), 'give the base recipe or the base import to compare with')
        try:
            base_job = imports_repo.get_job(conn, base_import_id)
        except NotFoundError:
            raise InvalidFieldError(
                ('base_recipe_id',),
                'the import this draft was read as a variant of is gone: pick a saved recipe as the original recipe',
            ) from None
        if base_job.status == 'saved' and base_job.recipe_id is not None:
            base_recipe_id, base_import_id = base_job.recipe_id, None
    if base_recipe_id is not None:
        try:
            recipe = recipes_repo.get_recipe(conn, base_recipe_id)
        except NotFoundError:
            raise InvalidFieldError(('base_recipe_id',), f'no recipe with id {base_recipe_id}') from None
        return recipe, BaseRef('recipe', recipe.id, recipe.title)
    assert base_import_id is not None
    if base_import_id == job.id:
        raise InvalidFieldError(('base_import_id',), 'an import cannot be the base of its own variant')
    base_job = _job_in_review(conn, base_import_id, field='base_import_id')
    reading = _stand_in(conn, base_job)
    problems = _base_problems(conn, base_job, reading)
    unread = unread_lines(_draft(base_job, "original recipe's import"), reading)
    ref = BaseRef('import', reading.recipe.id, reading.recipe.title, base_job.id, base_job.updated_at, problems, unread)
    return reading.recipe, ref


def _base_problems(conn: sqlite3.Connection, base_job: ImportJob, reading: DraftReading) -> tuple[Problem, ...]:
    """What `save_with_variations` would refuse the base for: each part not read or not checked, else the first rule
    of a recipe it breaks."""
    problems = reading.problems + tuple(
        Problem('recipe', None, ProblemReason.UNSURE, f'the import could not read the {name}; check it', field=name)
        for name in sorted(reading.unsure)
    )
    if problems:
        return problems
    try:
        recipes_repo.check_new(conn, reading.recipe, minted_ids=_minted_ids(reading))
        imports_repo.accepted_by_step(conn, base_job.id, _step_photos(base_job, reading))
    except InvalidFieldError as error:
        match error.loc:
            case ('lines', int(index), *_):
                return (Problem('line', reading.line_index[index], ProblemReason.REFUSED, error.message),)
            case ('steps', int(index), *_):
                return (Problem('step', reading.step_index[index], ProblemReason.REFUSED, error.message),)
            case _:
                pass  # a field of the recipe itself: answered below
        return (Problem('recipe', None, ProblemReason.REFUSED, error.message, field=str(error.loc[0])),)
    return ()


def _minted_ids(reading: DraftReading) -> set[str]:
    return {line.id for line in reading.recipe.lines} | {step.id for step in reading.recipe.steps}


def _step_photos(base_job: ImportJob, reading: DraftReading) -> list[list[str]]:
    """The ids of the photos on each step the reading kept."""
    return [_draft(base_job, "original recipe's import")['steps'][index]['photos'] for index in reading.step_index]


def _stand_in(conn: sqlite3.Connection, base_job: ImportJob) -> DraftReading:
    """The recipe a base import's draft would save, under the ids it keeps if saved with its variant."""
    draft = _draft(base_job, "original recipe's import")
    reading = read_draft(
        draft,
        recipe_id=stand_in_id(base_job.id, 'recipe', 0),
        mint=lambda kind, index: stand_in_id(base_job.id, kind, index),
    )
    # The catalogue's names, as a saved recipe's lines have them, so a line of the variant that could not be read is
    # held against the stand-in's line of that name as against a saved one's.
    names = {line.ingredient_id: _ingredient_name(conn, line.ingredient_id) for line in reading.recipe.lines}
    lines = tuple(
        replace(line, ingredient_name=names.get(line.ingredient_id) or line.ingredient_name)
        for line in reading.recipe.lines
    )
    recipe = replace(reading.recipe, lines=lines)
    if recipe.region is None:
        # As the review saves a draft with no region: the app works it out from the lines and steps.
        recipe = replace(recipe, region=infer_region(recipe.lines, recipe.steps, ()).region, region_inferred=True)
    return replace(reading, recipe=recipe)


def _ingredient_name(conn: sqlite3.Connection, ingredient_id: str | None) -> str | None:
    if ingredient_id is None:
        return None
    try:
        return catalogue.get_ingredient(conn, ingredient_id).name
    except NotFoundError:
        return None


def _propose(
    conn: sqlite3.Connection,
    base: Recipe,
    draft: dict[str, Any],
    *,
    whole: bool,
    line_pairs: Pairs = (),
    step_pairs: Pairs = (),
    base_unread: Sequence[UnreadLine] = (),
    create_tags: Sequence[str] = (),
) -> Proposal:
    """Compare, then check the proposal applies to its base with no stale operation (a bug if one does)."""
    library = resolution_repo.library(conn)
    categories = {category.id: category for category in catalogue.list_categories(conn)}

    def category_of(ingredient_id: str) -> str | None:
        ingredient = library.ingredient(ingredient_id)
        top = top_category(ingredient.category_id, categories) if ingredient is not None else None
        return None if top is None else top.id

    reading = read_draft(draft, recipe_id=str(uuid.uuid4()), mint=lambda kind, index: str(uuid.uuid4()))
    lines = _checked_pairs(line_pairs, 'line', reading.line_index, [line.id for line in base.lines])
    steps = _checked_pairs(step_pairs, 'step', reading.step_index, [step.id for step in base.steps])
    proposal = propose(
        base,
        reading,
        whole=whole,
        category_of=category_of,
        tags=library.tags,
        create_tags=create_tags,
        new_id=lambda: str(uuid.uuid4()),
        line_pairs=lines,
        step_pairs=steps,
        base_unread=base_unread,
    )
    patch = Variant(id='', base_recipe_id=base.id, name='', operations=proposal.operations)
    stale = stale_operations(base, patch, library)
    if not stale:
        return proposal
    extra = tuple(
        Problem(
            'recipe',
            None,
            ProblemReason.DOES_NOT_APPLY,
            f'operation {found.index + 1} ({found.operation.op}) does not apply to the original recipe: {found.reason}',
        )
        for found in stale
    )
    return replace(proposal, problems=proposal.problems + extra)


def _checked_pairs(
    pairs: Pairs, kind: Literal['line', 'step'], read: Sequence[int], base_ids: Sequence[str]
) -> dict[int, str | None]:
    """The cook's pairings by draft index, each refused (422 at its place) unless its draft part was read, and each
    draft part and base id is named once."""
    found: dict[int, str | None] = {}
    taken: set[str] = set()
    for index, (draft_index, base_id) in enumerate(pairs):
        at = (f'{kind}_pairs', index)
        if draft_index not in read:
            raise InvalidFieldError(
                (*at, f'draft_{kind}'), f'the draft has no {kind} {draft_index + 1} the proposal can use: fix it first'
            )
        if draft_index in found:
            raise InvalidFieldError((*at, f'draft_{kind}'), f'{kind} {draft_index + 1} is paired twice')
        if base_id is not None and base_id not in base_ids:
            raise InvalidFieldError((*at, f'base_{kind}_id'), f'the original recipe has no {kind} {base_id}')
        if base_id is not None and base_id in taken:
            raise InvalidFieldError((*at, f'base_{kind}_id'), f"the original recipe's {kind} {base_id} is paired twice")
        found[draft_index] = base_id
        if base_id is not None:
            taken.add(base_id)
    return found


def _refuse_problems(problems: Sequence[Problem], unsure: frozenset[str], where: tuple[str | int, ...]) -> None:
    """422 at the first problem: a draft saved by itself must have none, as the review's own save refuses them."""
    if problems:
        first = problems[0]
        loc = (*where, f'{first.part}s', first.index) if first.index is not None else where
        raise InvalidFieldError(loc, first.message)
    if unsure:
        field = sorted(unsure)[0]
        raise InvalidFieldError((*where, field), f'the import could not read the {field}; check it first')


def _with_new_tags(
    conn: sqlite3.Connection,
    base_recipe_id: str,
    draft: Mapping[str, Any],
    operations: tuple[Operation, ...],
    names: Sequence[str],
    where: tuple[str | int, ...] = (),
) -> tuple[Operation, ...]:
    """The operations, and one adding each tag named that they and the base lack, stored first if it is new.

    Called inside the save's transaction, so a variant refused leaves no tag. InvalidFieldError for a name the draft
    has no tag of: only what the cook reviewed is created. A tag of that name stored meanwhile is taken as it is.
    """
    drafted = {name_key(tag['name']): tag for tag in draft.get('tags') or ()}
    has = {
        row['tag_id'] for row in conn.execute('SELECT tag_id FROM recipe_tag WHERE recipe_id = ?', (base_recipe_id,))
    }
    has |= {operation.tag_id for operation in operations if isinstance(operation, AddTag)}
    added: list[Operation] = []
    for index, name in enumerate(names):
        tag = drafted.get(name_key(name))
        if tag is None:
            raise InvalidFieldError((*where, 'create_tags', index), f'the draft has no tag "{name}"')
        tag_id = tags_repo.store_tag(conn, Tag(str(uuid.uuid4()), tag['name'], tag['kind']))
        if tag_id not in has:
            has.add(tag_id)
            added.append(AddTag(op='add_tag', tag_id=tag_id))
    return (*operations, *added)


def _create_variant(
    conn: sqlite3.Connection, base_recipe_id: str, name: str, operations: Sequence[Operation], source: str | None
) -> Variant:
    """Store a new variant through the variant path, refusing an operation it would newly break.

    `source` is the import's own (#286), kept also when it is the base's (both read from one page): the page shows it
    once, and the variant keeps its credit if the base's source is changed later.
    """
    variant = Variant(
        id=str(uuid.uuid4()),
        base_recipe_id=base_recipe_id,
        name=name,
        operations=tuple(operations),
        source=source,
    )
    return variants_repo.create_variant(conn, variant)  # refused there if it would break an operation
