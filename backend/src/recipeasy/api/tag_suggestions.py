"""REST endpoints for suggesting type tags (#288): what a run costs, one batch of it, and adding the accepted ones."""

from typing import Annotated, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from recipeasy.api.auth import Owner
from recipeasy.api.deps import Connection, DataDir
from recipeasy.api.errors import CodedError, CodedMessage, Responses
from recipeasy.api.model_errors import ExtractionRunningOut, ReaderChoice, model_call_errors, reader_for
from recipeasy.api.recipe_fields import Id, Revision
from recipeasy.domain.extractor import Provider, text_model
from recipeasy.domain.tag_suggestion import BATCH_RECIPES
from recipeasy.repositories import recipes as recipes_repo
from recipeasy.services import model_budget
from recipeasy.services import tag_suggestion as service

router = APIRouter(prefix='/api/tag-suggestions', tags=['tags'])

MAX_ACCEPTED = 1000
MAX_TAGS = 10


class TagBatchOut(BaseModel):
    """The recipes one call to the model would cover."""

    recipe_ids: list[Id]
    likely_usd: float | None = Field(description='Null for a local model, which costs nothing, or with none')


class TagSuggestionEstimate(BaseModel):
    """What suggesting type tags for every untagged recipe would send, to which model, and what it is likely to cost."""

    provider: Literal['anthropic', 'ollama'] | None = Field(description='Null when no model is configured')
    model: str | None
    local: bool | None = Field(description='True: runs on this machine, so nothing leaves it and nothing is charged')
    type_tags: int = Field(description='How many type tags there are to suggest from')
    batches: list[TagBatchOut] = Field(
        description='The recipes with no type tag, by title, as the calls a run makes one after another: send each '
        'to `POST /api/tag-suggestions`'
    )
    likely_usd: float | None = Field(
        description='All the batches together, worked out locally (nothing is sent): their input and a usual reply'
    )
    month_spent_usd: float | None = Field(description="This calendar month's spend (UTC), settled and reserved")
    monthly_cap_usd: float | None
    over_cap: bool = Field(description="Whether this month's cap has no room for the first call's worst case")


@router.get('/estimate', dependencies=[Owner])
def estimate_tag_suggestions(request: Request, conn: Connection, reader: ReaderChoice = None) -> TagSuggestionEstimate:
    """How many recipes have no type tag, and what asking the model about them is likely to cost. Nothing is sent."""
    with model_call_errors():
        extractor = request.app.state.readers.get(conn, reader)
    budget = request.app.state.budget
    found = service.estimate(conn, extractor, budget)
    paid = extractor is not None and not extractor.local

    def dollars(microusd: int | None) -> float | None:
        return None if microusd is None else float(model_budget.usd(microusd))

    return TagSuggestionEstimate(
        provider=extractor and extractor.provider,
        model=extractor and text_model(extractor),
        local=None if extractor is None else extractor.local,
        type_tags=found.type_tags,
        batches=[TagBatchOut(recipe_ids=b.recipe_ids, likely_usd=dollars(b.likely_microusd)) for b in found.batches],
        likely_usd=dollars(sum(b.likely_microusd or 0 for b in found.batches)) if paid else None,
        month_spent_usd=float(model_budget.month_spent_usd(conn)) if paid else None,
        monthly_cap_usd=float(budget.monthly_cap_usd) if paid else None,
        over_cap=found.over_cap,
    )


class TagSuggestionsIn(BaseModel):
    """One batch of an estimate."""

    model_config = ConfigDict(extra='forbid')

    recipe_ids: Annotated[list[Id], Field(min_length=1, max_length=BATCH_RECIPES)]
    reader: Provider = Field(description="The reader to ask: the estimate's `provider`, as the cook was told")


class TagSuggestionOut(BaseModel):
    """What the model suggests for one recipe. A suggestion only: nothing is stored."""

    recipe_id: Id
    title: str
    revision: int = Field(description='The recipe as it was read: send it back to accept the tags')
    tag_ids: list[Id] = Field(
        description='Existing type tags, the most specific that fit; empty when the model suggested none'
    )


class TagSuggestionsOut(BaseModel):
    """One call's suggestions."""

    suggestions: list[TagSuggestionOut]
    skipped: list[Id] = Field(description='Not sent: they have a type tag by now, or were deleted')


_SUGGEST_ERRORS: Responses = {
    402: {'model': CodedMessage, 'description': "`over_budget`: it could pass this month's cap; nothing was sent"},
    409: {
        'model': ExtractionRunningOut | CodedMessage,
        'description': '`extraction_running`: the model is in use (`busy` says by what, and since when); '
        '`no_type_tags`: there is nothing to suggest from',
    },
    502: {
        'model': CodedMessage,
        'description': '`unusable_reply`: the model answered, and was paid, but nothing in it can be used (another '
        'batch may still go well); `model_unreachable`, `model_auth` or `model_failed`',
    },
    503: {'model': CodedMessage, 'description': '`extraction_off`, or `model_busy` (with Retry-After)'},
}


@router.post('', dependencies=[Owner], responses=_SUGGEST_ERRORS)
def suggest_type_tags(
    request: Request, conn: Connection, data_dir: DataDir, body: TagSuggestionsIn
) -> TagSuggestionsOut:
    """Have the model of `reader` suggest type tags for one batch of untagged recipes. Stores nothing.

    What is sent is each recipe's title and the names of its ingredients and sub-recipes, and the names of the type tags
    and how they are arranged; nothing else. Runs only when asked, one at a time with the reading of imports, under the
    same cost caps. A refusal of the document or the per-call cap is a 422 with the code `document_refused` or
    `over_import_cap`.
    """
    extractor = reader_for(request, conn, body.reader)
    try:
        with model_call_errors(conn):
            found = service.suggest(
                conn, data_dir, body.recipe_ids, extractor, slot=request.app.state.extraction,
                budget=request.app.state.budget,
            )  # fmt: skip
    except service.NoTypeTagsError as exc:
        raise CodedError(409, 'no_type_tags', str(exc)) from exc
    except service.UnusableReplyError as exc:
        raise CodedError(502, 'unusable_reply', str(exc)) from exc
    return TagSuggestionsOut(
        suggestions=[
            TagSuggestionOut(
                recipe_id=s.recipe.id, title=s.recipe.title, revision=s.recipe.revision, tag_ids=list(s.tag_ids)
            )
            for s in found.suggestions
        ],
        skipped=found.skipped,
    )


class AcceptedTagsIn(BaseModel):
    """The type tags the cook accepted, or chose, for one recipe."""

    model_config = ConfigDict(extra='forbid')

    recipe_id: Id
    revision: Revision = Field(description='The revision its suggestion came with')
    tag_ids: Annotated[list[Id], Field(min_length=1, max_length=MAX_TAGS)]


class AcceptTagsIn(BaseModel):
    """The recipes to add type tags to."""

    model_config = ConfigDict(extra='forbid')

    recipes: Annotated[list[AcceptedTagsIn], Field(max_length=MAX_ACCEPTED)]


class AcceptedTagsOut(BaseModel):
    """What became of one recipe's tags."""

    recipe_id: Id
    status: Literal['added', 'changed', 'gone', 'tag_gone'] = Field(
        description='`added`, or it had them all already; or nothing was added to it, as the recipe was saved since '
        '(`changed`) or deleted (`gone`), or one of the tags was deleted or is no longer a type tag (`tag_gone`)'
    )


class AcceptTagsOut(BaseModel):
    """What became of each recipe, in the order sent."""

    results: list[AcceptedTagsOut]


@router.post('/accept', dependencies=[Owner])
def accept_type_tags(conn: Connection, body: AcceptTagsIn) -> AcceptTagsOut:
    """Add existing type tags to recipes, changing nothing else of them but their revision (not `updated_at`).

    Each recipe is on its own: one saved since its suggestion is left as it is and said so, the others get their tags.
    """
    additions = [recipes_repo.TagAddition(r.recipe_id, r.revision, tuple(r.tag_ids)) for r in body.recipes]
    statuses = recipes_repo.add_type_tags(conn, additions)
    return AcceptTagsOut(
        results=[
            AcceptedTagsOut(recipe_id=addition.recipe_id, status=status)
            for addition, status in zip(additions, statuses, strict=True)
        ]
    )
