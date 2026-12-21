"""REST endpoints turning an import's draft into a variant of a base recipe (#275), under /api/imports/{id}.

`variant-proposal` compares the draft with a base and returns the patch it proposes (format v1, ADR-0003), how each
line and step was paired (certain or a guess) and what the draft cannot express; it writes nothing. `save-as-variant`
saves the cook's operations (the proposal, possibly edited) as a variant of a saved recipe, and `save-with-base` saves
a base still in review as a recipe and this import as its variant, both or neither. Either marks the import saved,
as `save` does, and its review photo becomes the variant's own. Owner only.
"""

from collections.abc import Callable
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from recipeasy import photos
from recipeasy.api.auth import Owner
from recipeasy.api.deps import Connection, DataDir
from recipeasy.api.errors import CONFLICT, NOT_FOUND
from recipeasy.api.recipes import Id, Name, RecipeOut
from recipeasy.api.variant_portions import OperationIn, stored_operations
from recipeasy.api.variants import OPERATIONS_DESCRIPTION, VariantOut
from recipeasy.domain.patch import Operation
from recipeasy.domain.recipe import Recipe
from recipeasy.domain.variant_proposal import LineBasis, ProblemReason, StepBasis
from recipeasy.repositories import recipes as recipes_repo
from recipeasy.repositories import resolution as resolution_repo
from recipeasy.services import variant_import

router = APIRouter(prefix='/api/imports', tags=['imports'])

DraftHolds = Literal['whole_recipe', 'changes_only']
Change = Literal['same', 'rescale', 'replace', 'swap', 'add', 'remove', 'kept']

# Each response holds only the fields an operation was given, so an explicit null stays distinct from "not given".
_AS_STORED = {'response_model_exclude_unset': True}


class VariantProposalIn(BaseModel):
    """What to compare the import's draft with: a saved recipe, or another import still in review."""

    model_config = ConfigDict(extra='forbid')

    base_recipe_id: Id | None = Field(default=None, description='A saved recipe to be the base')
    base_import_id: Id | None = Field(
        default=None,
        description="Another import in review to be the base, read as the recipe its draft would save ('a stand-in')",
    )
    draft_holds: DraftHolds | None = Field(
        default=None,
        description="'whole_recipe': what the draft lacks is removed; 'changes_only': it is kept. Default: "
        "'changes_only' for a draft a model read as a variant (`variant_of_import`), which holds only the changes",
    )


class ProposalBaseOut(BaseModel):
    """What the proposal was made against."""

    kind: Literal['recipe', 'import']
    recipe_id: Id = Field(
        description="The base recipe's id; for an import, the id its recipe will have if saved with `save-with-base`"
    )
    title: str
    import_id: Id | None = Field(description='The base import, when the base is still in review')
    import_updated_at: str | None = Field(
        description="The base import's draft as compared: `save-with-base` with operations sends it back"
    )


class LinePairingOut(BaseModel):
    """How a base line and a draft line were matched, and what the proposal does with them."""

    base_line_id: Id | None = Field(description="The base's line; null for a line the draft adds")
    draft_line: int | None = Field(description="Its index in the draft's `lines`; null for a base line alone")
    change: Change = Field(
        description="'same' (no operation), 'rescale', 'replace' (unit, note, size or optional flag), 'swap' (another "
        "ingredient in the base line's place: its steps keep using it), 'add', 'remove', or 'kept' (a base line the "
        'draft does not list: a changes-only draft, or a line of its name the draft could not read)'
    )
    certain: bool = Field(description='False for a guess the cook should check')
    basis: LineBasis | None = Field(
        description="Why they were paired: the same 'ingredient' (in its group, or 'ingredient_other_group'), the "
        "same 'place' between paired lines, the same top 'category', or both; 'name': kept by the name of a draft "
        'line that could not be read'
    )


class StepPairingOut(BaseModel):
    """How a base step and a draft step were matched, and what the proposal does with them."""

    base_step_id: Id | None
    draft_step: int | None = Field(description="Its index in the draft's `steps`")
    change: Change
    certain: bool
    basis: StepBasis | None = Field(description="'text': the same text; 'similar_text'; 'place': similar, in place")


class ProposalProblemOut(BaseModel):
    """Part of the draft the proposal leaves out, for the cook to fix (never guessed)."""

    part: Literal['line', 'step', 'recipe', 'tag']
    index: int | None = Field(description="The line's or step's index in the draft")
    reason: ProblemReason
    message: str
    field: str | None


class VariantProposalOut(BaseModel):
    """A proposed variant: its name and patch, how the draft was paired with the base, and what is left out."""

    base: ProposalBaseOut
    draft_holds: DraftHolds
    name: str | None = Field(description="The draft's title, the variant's name by default")
    operations: list[Operation] = Field(description='The proposed patch, as `POST /api/recipes/{id}/variants` takes it')
    lines: list[LinePairingOut]
    steps: list[StepPairingOut]
    problems: list[ProposalProblemOut] = Field(
        description='What the draft cannot express yet (an unmatched ingredient, an unread amount, a new tag), left '
        'out of the operations'
    )
    not_expressed: list[str] = Field(
        description="What the draft changes that no patch operation can, kept from the base: 'yield', "
        "'extra_yields', 'tin_size', 'description', 'notes', 'line_order', 'step_order'"
    )
    complete: bool = Field(description='True when there are no problems: the operations say all the draft does')


class SaveAsVariantIn(BaseModel):
    """The variant to save: its base recipe, name and operations (the proposal's, possibly edited)."""

    model_config = ConfigDict(extra='forbid')

    base_recipe_id: Id
    name: Name = Field(description="Unique among the base's variants, compared by name key")
    operations: list[OperationIn] = Field(description=OPERATIONS_DESCRIPTION)


class SaveWithBaseIn(BaseModel):
    """Save a base import as a recipe and this import as its variant."""

    model_config = ConfigDict(extra='forbid')

    base_import_id: Id
    name: Name | None = Field(default=None, description="The variant's name; default: the draft's title")
    operations: list[OperationIn] | None = Field(
        default=None,
        description='The patch, as proposed against the base import (its stand-in ids); default: the proposal made '
        'now, refused if it has problems',
    )
    base_updated_at: str | None = Field(
        default=None,
        description="With `operations`: the proposal's `base.import_updated_at`; a base draft changed since is a 409",
    )


class SavedWithBaseOut(BaseModel):
    """The base recipe and its new variant."""

    recipe: RecipeOut
    variant: VariantOut


@router.post('/{job_id}/variant-proposal', dependencies=[Owner], responses=NOT_FOUND | CONFLICT, **_AS_STORED)
def propose_import_variant(conn: Connection, job_id: str, body: VariantProposalIn) -> VariantProposalOut:
    """Propose the patch that makes this import's draft a variant of a base; nothing is written.

    With no base given, the draft's `variant_of_import` is (its recipe once saved). 409 if the import is saved or has
    no draft; 422 when there is no base to compare with.
    """
    result = variant_import.propose_variant(
        conn,
        job_id,
        base_recipe_id=body.base_recipe_id,
        base_import_id=body.base_import_id,
        draft_holds=body.draft_holds,
    )
    proposal = result.proposal
    return VariantProposalOut(
        base=ProposalBaseOut(
            kind=result.base.kind,
            recipe_id=result.base.recipe_id,
            title=result.base.title,
            import_id=result.base.import_id,
            import_updated_at=result.base.import_updated_at,
        ),
        draft_holds=result.draft_holds,
        name=proposal.name,
        operations=list(proposal.operations),
        lines=[
            LinePairingOut(
                base_line_id=p.base_line_id, draft_line=p.draft_line, change=p.change, certain=p.certain, basis=p.basis
            )
            for p in proposal.lines
        ],
        steps=[
            StepPairingOut(
                base_step_id=p.base_step_id, draft_step=p.draft_step, change=p.change, certain=p.certain, basis=p.basis
            )
            for p in proposal.steps
        ],
        problems=[
            ProposalProblemOut(part=p.part, index=p.index, reason=p.reason, message=p.message, field=p.field)
            for p in proposal.problems
        ],
        not_expressed=list(proposal.not_expressed),
        complete=not proposal.problems,
    )


@router.post(
    '/{job_id}/save-as-variant', dependencies=[Owner], status_code=201, responses=NOT_FOUND | CONFLICT, **_AS_STORED
)
def save_import_as_variant(conn: Connection, data_dir: DataDir, job_id: str, body: SaveAsVariantIn) -> VariantOut:
    """Save the import as a variant of a saved recipe, and mark it saved; its review photo becomes the variant's.

    Every variant rule applies, as for `POST /api/recipes/{id}/variants`: 422 at an operation whose target the base
    does not have, 409 if the name is taken or the import is saved already; nothing is written then. The import
    records the base as the recipe it was saved as.
    """

    def operations() -> tuple[Operation, ...]:
        return _stored(conn, body.operations, lambda: recipes_repo.get_recipe(conn, body.base_recipe_id))

    saved = variant_import.save_as_variant(
        conn, job_id, base_recipe_id=body.base_recipe_id, name=body.name, operations=operations
    )
    if saved.unused_photo is not None:  # a photo offered and never taken: only now that the save committed
        photos.remove(data_dir, saved.unused_photo)
    return VariantOut.from_domain(saved.variant)


@router.post(
    '/{job_id}/save-with-base', dependencies=[Owner], status_code=201, responses=NOT_FOUND | CONFLICT, **_AS_STORED
)
def save_import_with_base(conn: Connection, data_dir: DataDir, job_id: str, body: SaveWithBaseIn) -> SavedWithBaseOut:
    """Save a base import as a recipe and this import as its variant, in one transaction: if either fails, neither is.

    The base is saved from its draft as stored, every recipe rule applying (422 under `base_import`); the variant
    from `operations`, or the proposal made now. 409 if either import is saved already, or the base draft changed
    since `base_updated_at`.
    """
    sent = body.operations

    def operations(base: Recipe) -> tuple[Operation, ...]:
        assert sent is not None
        return _stored(conn, sent, lambda: base)

    saved = variant_import.save_with_base(
        conn,
        job_id,
        base_import_id=body.base_import_id,
        name=body.name,
        operations=None if sent is None else operations,
        base_updated_at=body.base_updated_at,
    )
    for photo in saved.unused_photos:
        photos.remove(data_dir, photo)
    return SavedWithBaseOut(recipe=RecipeOut.from_domain(saved.recipe), variant=VariantOut.from_domain(saved.variant))


def _stored(conn: Connection, operations: list[OperationIn], base: Callable[[], Recipe]) -> tuple[Operation, ...]:
    """The operations as stored, a typed portion read against the base as the operations before it leave it."""
    return stored_operations(operations, lambda: (base(), resolution_repo.library(conn)))
