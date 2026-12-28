"""REST endpoints turning an import's draft into a variant of a base recipe (#275), under /api/imports/{id}.

`variant-proposal` compares the draft with a base and returns the patch it proposes (format v1, ADR-0003), how each
line and step was paired (certain or a guess) and what the draft cannot express; it writes nothing. `save-as-variant`
saves the cook's operations (the proposal, possibly edited) as a variant of a saved recipe, and `save-with-base` saves
a base still in review as a recipe and this import as its variant, both or neither. Either marks the import saved,
as `save` does, and its review photo and its draft's source (#286) become the variant's own. `save-with-variations`
saves a base import and several of its variations at once, all or none (#290). Owner only.
"""

from collections.abc import Callable, Mapping, Sequence
from typing import Literal, TypedDict

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from recipeasy import photos
from recipeasy.api.auth import Owner
from recipeasy.api.deps import Connection, DataDir
from recipeasy.api.errors import CONFLICT, IMPORT_READING, NOT_FOUND
from recipeasy.api.recipe_fields import Id, Name, VariantName
from recipeasy.api.recipe_responses import RecipeOut
from recipeasy.api.variant_portions import OperationIn, stored_operations
from recipeasy.api.variants import OPERATIONS_DESCRIPTION, VariantOut
from recipeasy.domain.display import entered_amount
from recipeasy.domain.draft import MAX_LINES, MAX_STEPS, MAX_TAGS
from recipeasy.domain.patch import Operation
from recipeasy.domain.recipe import IngredientLine, Recipe
from recipeasy.domain.variant_proposal import LineBasis, Problem, ProblemReason, StepBasis
from recipeasy.repositories import recipes as recipes_repo
from recipeasy.repositories import resolution as resolution_repo
from recipeasy.services import variant_import

router = APIRouter(prefix='/api/imports', tags=['imports'])

DraftHolds = Literal['whole_recipe', 'changes_only']
Change = Literal['same', 'rescale', 'replace', 'swap', 'add', 'remove', 'kept']

CREATE_TAGS = (
    "Names of the draft's tags the cook asked to create (#448), the proposal's `new_tags`: each is added to the "
    'variant, stored with it if no tag has that name. 422 for a name the draft has no tag of'
)


class _AsStored(TypedDict):
    """The route options spread into each variant route (typed, so each one is checked against FastAPI's)."""

    response_model_exclude_unset: bool


# Each response holds only the fields an operation was given, so an explicit null stays distinct from "not given".
_AS_STORED: _AsStored = {'response_model_exclude_unset': True}


class LinePairIn(BaseModel):
    """The cook's own pairing of a draft line: the base line it is, or none (a line the variant adds)."""

    model_config = ConfigDict(extra='forbid')

    draft_line: int = Field(ge=0, description="Its index in the draft's `lines`")
    base_line_id: Id | None = Field(description='The base line it is; null to pair it with none')


class StepPairIn(BaseModel):
    """The cook's own pairing of a draft step: the base step it is, or none (a step the variant adds)."""

    model_config = ConfigDict(extra='forbid')

    draft_step: int = Field(ge=0, description="Its index in the draft's `steps`")
    base_step_id: Id | None = Field(description='The base step it is; null to pair it with none')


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
        "'changes_only' for a draft a model read as a variant (`variant_of_import`, or "
        '`variant_changes` alone) and not as a complete one (`variant_complete`)',
    )
    line_pairs: list[LinePairIn] = Field(
        default_factory=list[LinePairIn],
        max_length=MAX_LINES,
        description="The cook's pairings of draft lines, made before the rest (basis 'cook'); 422 at one naming a line "
        'the draft could not read, a base line there is not, or a line twice',
    )
    step_pairs: list[StepPairIn] = Field(
        default_factory=list[StepPairIn],
        max_length=MAX_STEPS,
        description="The cook's pairings of draft steps, as `line_pairs`",
    )
    create_tags: list[Name] = Field(
        default_factory=list,
        max_length=MAX_TAGS,
        description="Names of the draft's tags the cook asked to create (#448): one no tag has yet is in `new_tags`, "
        'for the save to create, and is no problem. Nothing is created here',
    )


class ProposalProblemOut(BaseModel):
    """Part of the draft the proposal leaves out, for the cook to fix (never guessed)."""

    part: Literal['line', 'step', 'recipe', 'tag']
    index: int | None = Field(description="The line's or step's index in the draft")
    reason: ProblemReason
    message: str
    field: str | None


class BaseUnreadLineOut(BaseModel):
    """A line of a base still in review that the comparison is without, until it is fixed in the base's review."""

    index: int = Field(description="Its index in the base draft's `lines`")
    text: str
    reason: ProblemReason = Field(
        description="'no_ingredient' when it is not matched to your catalogue yet: it may be there under another name"
    )
    after_line_id: Id | None = Field(description='The `base_lines` line just before it; null when it comes first')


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
    problems: list[ProposalProblemOut] = Field(
        description="What a save of this base would be refused for now (#323), to fix in its own review; a part's "
        "index is in the base's draft. Empty for a saved recipe"
    )
    unread_lines: list[BaseUnreadLineOut] = Field(
        description="The base draft's lines that `problems` keeps out of `base_lines` (#318), in order: a line the "
        'proposal adds may replace one. Empty for a saved recipe'
    )


class BaseLineOut(BaseModel):
    """A line of the base, as a proposal shows it."""

    id: Id
    text: str = Field(description='Its amount and what it measures, as the base has them')
    group_label: str | None
    ingredient_id: Id | None
    sub_recipe_id: Id | None


class BaseStepOut(BaseModel):
    """A step of the base, as a proposal shows it."""

    id: Id
    text: str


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
        "line that could not be read; 'cook': as the cook paired them (`line_pairs`)"
    )


class StepPairingOut(BaseModel):
    """How a base step and a draft step were matched, and what the proposal does with them."""

    base_step_id: Id | None
    draft_step: int | None = Field(description="Its index in the draft's `steps`")
    change: Change
    certain: bool
    basis: StepBasis | None = Field(
        description="'text': the same text; 'similar_text'; 'place': similar, in place; 'cook': as the cook paired them"
    )


class VariantProposalOut(BaseModel):
    """A proposed variant: its name and patch, how the draft was paired with the base, and what is left out."""

    base: ProposalBaseOut
    draft_updated_at: str = Field(
        description="This import's draft as compared: a save with these operations sends it back as `updated_at`"
    )
    base_lines: list[BaseLineOut] = Field(description="The base's lines, in order, by the ids the pairings name")
    base_steps: list[BaseStepOut] = Field(description="The base's steps, in order")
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
    new_tags: list[str] = Field(
        description="The draft's tags, of those in the request's `create_tags`, that do not exist yet: a save sends "
        'them back as its `create_tags`'
    )
    complete: bool = Field(description='True when there are no problems: the operations say all the draft does')


class SaveAsVariantIn(BaseModel):
    """The variant to save: its base recipe, name and operations (the proposal's, possibly edited)."""

    model_config = ConfigDict(extra='forbid')

    base_recipe_id: Id
    name: VariantName
    operations: list[OperationIn] = Field(description=OPERATIONS_DESCRIPTION)
    updated_at: str | None = Field(
        default=None, description="The proposal's `draft_updated_at`: a draft edited since is a 409 (#290)"
    )
    create_tags: list[Name] = Field(default_factory=list, max_length=MAX_TAGS, description=CREATE_TAGS)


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
    updated_at: str | None = Field(
        default=None, description="The proposal's `draft_updated_at`: this draft edited since is a 409 (#290)"
    )
    create_tags: list[Name] = Field(default_factory=list, max_length=MAX_TAGS, description=CREATE_TAGS)


class VariationIn(BaseModel):
    """One import to save as a variant of the base."""

    model_config = ConfigDict(extra='forbid')

    import_id: Id
    name: Name | None = Field(default=None, description="The variant's name; default: the draft's title")
    operations: list[OperationIn] | None = Field(
        default=None,
        description='The patch, as proposed against the base import (its stand-in ids); default: the proposal made '
        'now, refused if it has problems',
    )
    updated_at: str | None = Field(
        default=None, description="Its proposal's `draft_updated_at`: a draft edited since is a 409"
    )
    create_tags: list[Name] = Field(default_factory=list, max_length=MAX_TAGS, description=CREATE_TAGS)


class SaveWithVariationsIn(BaseModel):
    """Save this import as a recipe and each variation as its variant."""

    model_config = ConfigDict(extra='forbid')

    variations: list[VariationIn] = Field(min_length=1, max_length=50)
    base_updated_at: str | None = Field(
        default=None,
        description="With any variation's `operations`: the proposals' `base.import_updated_at`; a base draft changed "
        'since is a 409',
    )


class SavedWithVariationsOut(BaseModel):
    """The base recipe and its new variants, in the order sent."""

    recipe: RecipeOut
    variants: list[VariantOut]


class SavedWithBaseOut(BaseModel):
    """The base recipe and its new variant."""

    recipe: RecipeOut
    variant: VariantOut


def _problems_out(problems: Sequence[Problem]) -> list[ProposalProblemOut]:
    return [
        ProposalProblemOut(part=p.part, index=p.index, reason=p.reason, message=p.message, field=p.field)
        for p in problems
    ]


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
        line_pairs=[(pair.draft_line, pair.base_line_id) for pair in body.line_pairs],
        step_pairs=[(pair.draft_step, pair.base_step_id) for pair in body.step_pairs],
        create_tags=body.create_tags,
    )
    proposal = result.proposal
    return VariantProposalOut(
        base=ProposalBaseOut(
            kind=result.base.kind,
            recipe_id=result.base.recipe_id,
            title=result.base.title,
            import_id=result.base.import_id,
            import_updated_at=result.base.import_updated_at,
            problems=_problems_out(result.base.problems),
            unread_lines=[
                BaseUnreadLineOut(index=u.index, text=u.text, reason=u.reason, after_line_id=u.after_line_id)
                for u in result.base.unread_lines
            ],
        ),
        draft_updated_at=result.draft_updated_at,
        base_lines=[
            BaseLineOut(
                id=line.id,
                text=_line_text(line, result.sub_recipe_names),
                group_label=line.group_label,
                ingredient_id=line.ingredient_id,
                sub_recipe_id=line.sub_recipe_id,
            )
            for line in result.base_recipe.lines
        ],
        base_steps=[BaseStepOut(id=step.id, text=step.text) for step in result.base_recipe.steps],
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
        problems=_problems_out(proposal.problems),
        not_expressed=list(proposal.not_expressed),
        new_tags=[tag.name for tag in proposal.new_tags],
        complete=not proposal.problems,
    )


@router.post(
    '/{job_id}/save-as-variant',
    dependencies=[Owner],
    status_code=201,
    responses=NOT_FOUND | IMPORT_READING,
    **_AS_STORED,
)
def save_import_as_variant(conn: Connection, data_dir: DataDir, job_id: str, body: SaveAsVariantIn) -> VariantOut:
    """Save the import as a variant of a saved recipe, and mark it saved; its photo and source become the variant's.

    Its step photos are not kept, accepted ones too: a variant's own steps can't hold photos (#310). They are deleted,
    so say so before saving while the import's `step_photos` has any accepted.

    Every variant rule applies, as for `POST /api/recipes/{id}/variants`: 422 at an operation whose target the base
    does not have, 409 if the name is taken or the import is saved already; nothing is written then. The import
    records the base as the recipe it was saved as.
    """

    def operations() -> tuple[Operation, ...]:
        return _stored(conn, body.operations, lambda: recipes_repo.get_recipe(conn, body.base_recipe_id))

    saved = variant_import.save_as_variant(
        conn,
        job_id,
        base_recipe_id=body.base_recipe_id,
        name=body.name,
        operations=operations,
        updated_at=body.updated_at,
        create_tags=body.create_tags,
    )
    for photo in saved.unused_photos:  # offered and never taken, or a step's: only now that the save committed
        photos.remove(data_dir, photo)
    return VariantOut.from_domain(saved.variant)


@router.post(
    '/{job_id}/save-with-base',
    dependencies=[Owner],
    status_code=201,
    responses=NOT_FOUND | IMPORT_READING,
    **_AS_STORED,
)
def save_import_with_base(conn: Connection, data_dir: DataDir, job_id: str, body: SaveWithBaseIn) -> SavedWithBaseOut:
    """Save a base import as a recipe and this import as its variant, in one transaction: if either fails, neither is.

    The base is saved from its draft as stored, every recipe rule applying (422 under `base_import`); the variant
    from `operations`, or the proposal made now. 409 if either import is saved already, or the base draft changed
    since `base_updated_at`. The base's accepted step photos are saved on its steps (422 while one is on no step); this
    import's are deleted, as `save-as-variant` says.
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
        updated_at=body.updated_at,
        create_tags=body.create_tags,
    )
    for photo in saved.unused_photos:
        photos.remove(data_dir, photo)
    return SavedWithBaseOut(recipe=RecipeOut.from_domain(saved.recipe), variant=VariantOut.from_domain(saved.variant))


@router.post(
    '/{job_id}/save-with-variations',
    dependencies=[Owner],
    status_code=201,
    responses=NOT_FOUND | IMPORT_READING,
    **_AS_STORED,
)
def save_import_with_variations(
    conn: Connection, data_dir: DataDir, job_id: str, body: SaveWithVariationsIn
) -> SavedWithVariationsOut:
    """Save this import as a recipe and each variation as its variant, in one transaction: all or none (#290).

    As `save-with-base` for each variation in turn, this import the base: 422 under `variations`, at the variation's
    place, for one that cannot be saved; 409 if any import is saved already, a name is taken twice, or the base draft
    changed since `base_updated_at`. Each review photo becomes its variant's own. Step photos are
    kept for the base and deleted for each variation, as `save-with-base` says.
    """

    def operations(sent: list[OperationIn] | None) -> Callable[[Recipe], tuple[Operation, ...]] | None:
        if sent is None:
            return None
        return lambda base: _stored(conn, sent, lambda: base)

    saved = variant_import.save_with_variations(
        conn,
        job_id,
        [
            variant_import.VariationToSave(
                variation.import_id,
                variation.name,
                operations(variation.operations),
                variation.updated_at,
                variation.create_tags,
            )
            for variation in body.variations
        ],
        base_updated_at=body.base_updated_at,
    )
    for photo in saved.unused_photos:
        photos.remove(data_dir, photo)
    return SavedWithVariationsOut(
        recipe=RecipeOut.from_domain(saved.recipe), variants=[VariantOut.from_domain(v) for v in saved.variants]
    )


def _line_text(line: IngredientLine, sub_recipe_names: Mapping[str, str]) -> str:
    """A base line in a few words: "200 g All-purpose flour, sifted (optional)"."""
    what = line.ingredient_name or sub_recipe_names.get(line.id, 'a recipe')
    text = ' '.join(part for part in (entered_amount(line), what) if part)
    if line.prep_note:
        text += f', {line.prep_note}'
    return f'{text} (optional)' if line.optional else text


def _stored(conn: Connection, operations: list[OperationIn], base: Callable[[], Recipe]) -> tuple[Operation, ...]:
    """The operations as stored, a typed portion read against the base as the operations before it leave it."""
    return stored_operations(operations, lambda: (base(), resolution_repo.library(conn)))
