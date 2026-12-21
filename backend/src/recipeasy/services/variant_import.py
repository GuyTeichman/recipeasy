"""Turning an import draft into a variant (#275): propose its patch against a base, and save it (with its base).

The comparison is `domain.variant_proposal`; this reads what it compares from the database. A base is a saved recipe,
or another import still in review, read as a **stand-in**: the recipe its draft would save, its line and step ids
worked out from the import's id and each line's place (`stand_in_id`), so a patch proposed against the stand-in
still applies once the base is saved under those very ids (`save_with_base`). A base draft edited since the proposal
gives other ids to other lines, so a save with the cook's operations names the base draft's `updated_at` it was
proposed against, and is refused (409) when the draft has moved on.

Nothing here invents an operation: the patch is format v1 as stored (ADR-0003), checked and saved by the variant
path every variant takes (`variants.create_variant`, `variant_review.check_save`).
"""

import hashlib
import sqlite3
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Any, Literal

from recipeasy import db
from recipeasy.domain.catalogue import top_category
from recipeasy.domain.errors import ConflictError, InvalidFieldError, NotFoundError
from recipeasy.domain.patch import Operation
from recipeasy.domain.recipe import Recipe
from recipeasy.domain.regions import infer_region
from recipeasy.domain.resolution import stale_operations
from recipeasy.domain.variant import Variant
from recipeasy.domain.variant_proposal import DraftReading, Problem, ProblemReason, Proposal, propose, read_draft
from recipeasy.repositories import catalogue, variant_review
from recipeasy.repositories import imports as imports_repo
from recipeasy.repositories import recipes as recipes_repo
from recipeasy.repositories import resolution as resolution_repo
from recipeasy.repositories import variants as variants_repo
from recipeasy.repositories.imports import ImportJob

__all__ = [
    'BaseRef',
    'ProposalResult',
    'propose_variant',
    'save_as_variant',
    'save_with_base',
    'stand_in_id',
]

DraftHolds = Literal['whole_recipe', 'changes_only']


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


@dataclass(frozen=True)
class ProposalResult:
    """A proposal, what it was made against, and whether the draft was read as a whole variant or its changes."""

    base: BaseRef
    draft_holds: DraftHolds
    proposal: Proposal


def propose_variant(
    conn: sqlite3.Connection,
    job_id: str,
    *,
    base_recipe_id: str | None = None,
    base_import_id: str | None = None,
    draft_holds: DraftHolds | None = None,
) -> ProposalResult:
    """Propose the patch turning a base into an import's draft; nothing is written.

    With neither base given, the draft's `variant_of_import` is the base: its recipe if saved, else its draft as a
    stand-in. `draft_holds` defaults to the changes only for a draft a model read as a variant (it transcribes only
    what the variant changes), else the whole recipe. NotFoundError, ConflictError (saved, or no draft) or
    InvalidFieldError (no base to compare with) as the API maps them.
    """
    with db.read_snapshot(conn):
        job = _job_in_review(conn, job_id)
        draft = _draft(job, 'import')
        base, base_ref = _base(conn, job, draft, base_recipe_id, base_import_id)
        holds = draft_holds or ('changes_only' if draft.get('variant_of_import') else 'whole_recipe')
        proposal = _propose(conn, base, draft, whole=holds == 'whole_recipe')
    return ProposalResult(base_ref, holds, proposal)


def save_as_variant(
    conn: sqlite3.Connection,
    job_id: str,
    *,
    base_recipe_id: str,
    name: str,
    operations: Callable[[], tuple[Operation, ...]],
) -> imports_repo.SavedVariantJob:
    """Save an import as a variant of a saved recipe, with the operations given, and mark the import saved.

    `operations` gives them as stored, read inside the transaction (a typed portion is read against the base as it is
    then). Every variant rule applies, as for `POST /api/recipes/{id}/variants`; nothing is written if one fails.
    """
    with db.transaction(conn):
        imports_repo.check_in_review(conn, job_id)
        return imports_repo.save_job_as_variant(
            conn, job_id, lambda: _create_variant(conn, base_recipe_id, name, operations())
        )


@dataclass(frozen=True)
class SavedWithBase:
    """The base recipe and the variant saved together, and the suggested photos neither import took."""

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
) -> SavedWithBase:
    """Save a base import as a recipe and this import as its variant, in one transaction: both or neither.

    The base is saved as its stand-in, under the stand-in's ids, so the cook's `operations` (proposed against the
    stand-in) target the saved lines; they then name the base draft they were proposed against (`base_updated_at`).
    Without operations, the proposal is made now and saved, refused if it has problems: the cook must see those.
    `name` defaults to the draft's title.
    """
    if job_id == base_import_id:
        raise InvalidFieldError(('base_import_id',), 'an import cannot be the base of its own variant')
    with db.transaction(conn):
        job = _job_in_review(conn, job_id)
        draft = _draft(job, 'import')
        base_job = _job_in_review(conn, base_import_id, field='base_import_id')
        if operations is not None:
            if base_updated_at is None:
                raise InvalidFieldError(
                    ('base_updated_at',), "give the base import's updated_at the operations were proposed against"
                )
            if base_updated_at != base_job.updated_at:
                raise ConflictError(
                    f'the base import {base_import_id} has changed since the operations were proposed: propose again'
                )
        reading = _stand_in(conn, base_job)
        _refuse_problems(reading.problems, reading.unsure, 'base_import')
        ids = {line.id for line in reading.recipe.lines} | {step.id for step in reading.recipe.steps}
        try:
            saved_base = imports_repo.save_job(conn, base_import_id, reading.recipe, minted_ids=ids)
        except InvalidFieldError as error:
            raise InvalidFieldError(('base_import', *error.loc), error.message) from None
        if operations is None:
            proposal = _propose(conn, saved_base.recipe, draft, whole=_holds_whole(draft))
            _refuse_problems(proposal.problems, frozenset(), 'proposal')
            ops = proposal.operations
        else:
            ops = operations(saved_base.recipe)
        variant_name = name or (draft.get('title') or '').strip()
        if not variant_name:
            raise InvalidFieldError(('name',), 'name the variant: the draft has no title')
        saved = imports_repo.save_job_as_variant(
            conn, job_id, lambda: _create_variant(conn, saved_base.recipe.id, variant_name, ops)
        )
    unused = tuple(photo for photo in (saved_base.unused_photo, saved.unused_photo) if photo is not None)
    return SavedWithBase(recipes_repo.get_recipe(conn, saved_base.recipe.id), saved.variant, unused)


# ---- helpers ----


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
    return not draft.get('variant_of_import')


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
                ('base_recipe_id',), 'the import this draft was read as a variant of is gone: give a base'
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
    ref = BaseRef('import', reading.recipe.id, reading.recipe.title, base_job.id, base_job.updated_at)
    return reading.recipe, ref


def _stand_in(conn: sqlite3.Connection, base_job: ImportJob) -> DraftReading:
    """The recipe a base import's draft would save, under the ids it keeps if saved with its variant."""
    draft = _draft(base_job, 'base import')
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


def _propose(conn: sqlite3.Connection, base: Recipe, draft: dict[str, Any], *, whole: bool) -> Proposal:
    """Compare, then check the proposal applies to its base with no stale operation (a bug if one does)."""
    library = resolution_repo.library(conn)
    categories = {category.id: category for category in catalogue.list_categories(conn)}

    def category_of(ingredient_id: str) -> str | None:
        ingredient = library.ingredient(ingredient_id)
        top = top_category(ingredient.category_id, categories) if ingredient is not None else None
        return None if top is None else top.id

    reading = read_draft(draft, recipe_id=str(uuid.uuid4()), mint=lambda kind, index: str(uuid.uuid4()))
    proposal = propose(
        base,
        reading,
        whole=whole,
        category_of=category_of,
        tags=library.tags,
        new_id=lambda: str(uuid.uuid4()),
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
            f'operation {found.index + 1} ({found.operation.op}) does not apply to the base: {found.reason}',
        )
        for found in stale
    )
    return replace(proposal, problems=proposal.problems + extra)


def _refuse_problems(problems: Sequence[Problem], unsure: frozenset[str], where: str) -> None:
    """422 at the first problem: a draft saved by itself must have none, as the review's own save refuses them."""
    if problems:
        first = problems[0]
        loc: tuple[str | int, ...] = (where, f'{first.part}s', first.index) if first.index is not None else (where,)
        raise InvalidFieldError(loc, first.message)
    if unsure:
        field = sorted(unsure)[0]
        raise InvalidFieldError((where, field), f'the import could not read the {field}; check it first')


def _create_variant(
    conn: sqlite3.Connection, base_recipe_id: str, name: str, operations: Sequence[Operation]
) -> Variant:
    """Store a new variant through the variant path, refusing an operation it would newly break."""
    variant = Variant(id=str(uuid.uuid4()), base_recipe_id=base_recipe_id, name=name, operations=tuple(operations))
    stored = variants_repo.create_variant(conn, variant)
    variant_review.check_save(conn, stored, previous=None)
    return stored
