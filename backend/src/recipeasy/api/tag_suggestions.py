"""REST endpoints for suggesting type tags (#288): what a run costs, the run in the background (#584), the suggestions
it leaves, and adding the accepted ones. `POST /api/tag-suggestions` (one batch inside the request) is the older way,
kept for the web app in use until it moves onto runs."""

from typing import Annotated, Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from recipeasy import db
from recipeasy.api.auth import Owner
from recipeasy.api.deps import Connection, DataDir
from recipeasy.api.errors import CodedError, CodedMessage, Responses
from recipeasy.api.model_errors import (
    BusyOut,
    ExtractionRunningOut,
    ReaderChoice,
    busy_out,
    model_call_errors,
    reader_for,
)
from recipeasy.api.recipe_fields import Id, Revision
from recipeasy.domain.extractor import Provider, text_model
from recipeasy.domain.shelves import is_untagged
from recipeasy.domain.tag_suggestion import BATCH_RECIPES
from recipeasy.repositories import recipes as recipes_repo
from recipeasy.repositories import tag_suggestions as suggestions_repo
from recipeasy.repositories import tags as tags_repo
from recipeasy.services import model_budget, tag_runs
from recipeasy.services import tag_suggestion as service

router = APIRouter(prefix='/api/tag-suggestions', tags=['tags'])

MAX_ACCEPTED = 1000
MAX_TAGS = 10
MAX_BATCHES = 1000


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
        description='The recipes with no type tag and no suggestion waiting, by title, as the calls a run makes one '
        'after another: send them to `POST /api/tag-suggestions/runs`'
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


@router.post('', dependencies=[Owner], responses=_SUGGEST_ERRORS, deprecated=True)
def suggest_type_tags(
    request: Request, conn: Connection, data_dir: DataDir, body: TagSuggestionsIn
) -> TagSuggestionsOut:
    """Have the model of `reader` suggest type tags for one batch of untagged recipes. Stores nothing. The older way,
    for the web app in use before runs (#584): `POST /api/tag-suggestions/runs` replaces it, and it goes with that page.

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
    A recipe that got them lets its waiting suggestion go, in the same transaction (#584).
    """
    additions = [recipes_repo.TagAddition(r.recipe_id, r.revision, tuple(r.tag_ids)) for r in body.recipes]
    with db.transaction(conn):
        statuses = recipes_repo.add_type_tags(conn, additions)
        added = [a.recipe_id for a, status in zip(additions, statuses, strict=True) if status == 'added']
        suggestions_repo.delete(conn, added)
    return AcceptTagsOut(
        results=[
            AcceptedTagsOut(recipe_id=addition.recipe_id, status=status)
            for addition, status in zip(additions, statuses, strict=True)
        ]
    )


# ---- a run in the background (#584) ----


class TagRunIn(BaseModel):
    """The batches of an estimate, as the cook was shown their cost, and the reader they were shown for."""

    model_config = ConfigDict(extra='forbid')

    reader: Provider = Field(description="The reader to ask: the estimate's `provider`, as the cook was told")
    batches: Annotated[
        list[Annotated[list[Id], Field(min_length=1, max_length=BATCH_RECIPES)]],
        Field(min_length=1, max_length=MAX_BATCHES),
    ] = Field(description="The estimate's batches' `recipe_ids`, in order: a call each")


class TagRunOut(BaseModel):
    """A run of the model over untagged recipes, as far as it has gone."""

    id: Id
    state: Literal['queued', 'running', 'done', 'stopped', 'failed']
    provider: Provider
    model: str = Field(description='The model that takes text, as it was when the run began')
    local: bool = Field(
        description='On this PC: a stop cuts the call in progress off. Claude: a stop lets it finish, as it is paid '
        'for, and sends nothing more'
    )
    batches: int = Field(description='How many calls it makes')
    recipes: int = Field(description='How many recipes they are about')
    batches_done: int = Field(description='How many have been asked about, their replies used or not')
    asking: int | None = Field(description='The batch being asked about now, from 1; null unless it is running')
    stop_requested: bool
    skipped: int = Field(description='Recipes not sent: tagged, deleted or suggested for since the run was planned')
    failures: list[str] = Field(description='Why replies could not be used, each once; their batches were not kept')
    waiting: BusyOut | None = Field(description='What the run waits for, when the model is in use by something else')
    error: str | None = Field(description='Why it failed, in plain words; only if `failed`')
    error_code: str | None = Field(
        description='`interrupted` (the server stopped mid-run), `unusable_replies`, `over_budget`, '
        '`over_import_cap`, `document_refused`, `no_type_tags`, `model_unreachable`, `model_auth`, `model_failed`, '
        '`model_busy` or `failed`; only if `failed`'
    )
    started_at: str
    finished_at: str | None


def _run_out(request: Request, conn: Connection, run: suggestions_repo.Run) -> TagRunOut:
    runs: tag_runs.TagRuns = request.app.state.tag_runs
    waiting = runs.waiting if run.going_on and runs.running(run.id) else None
    asking = min(run.batches_done + 1, len(run.batches)) if run.state == 'running' else None
    return TagRunOut(
        id=run.id, state=run.state, provider=run.provider, model=run.model, local=run.provider == 'ollama',
        batches=len(run.batches), recipes=len({recipe_id for b in run.batches for recipe_id in b}),
        batches_done=run.batches_done,
        asking=asking, stop_requested=run.stop_requested, skipped=run.skipped, failures=run.failures,
        waiting=busy_out(conn, waiting), error=run.error, error_code=run.error_code, started_at=run.started_at,
        finished_at=run.finished_at,
    )  # fmt: skip


_RUN_ERRORS: Responses = {
    402: {'model': CodedMessage, 'description': "`over_budget`: the first call could pass this month's cap"},
    409: {
        'model': ExtractionRunningOut | CodedMessage,
        'description': '`extraction_running`: the model is in use (`busy` says by what, and since when); '
        '`run_going_on`: a run is queued or running already; `no_type_tags`: there is nothing to suggest from',
    },
    503: {'model': CodedMessage, 'description': '`extraction_off`: no model is set up'},
}


@router.post('/runs', dependencies=[Owner], status_code=202, responses=_RUN_ERRORS)
def start_tag_run(request: Request, conn: Connection, body: TagRunIn) -> TagRunOut:
    """Start suggesting type tags for these batches in the background, a call each, one after another; answers at once.

    Poll `GET /api/tag-suggestions/run`; each batch's suggestions wait in `GET /api/tag-suggestions` as they arrive.
    What is sent is as `POST /api/tag-suggestions` says, under the same caps, one use of the model at a time:
    between two batches an import may be read first, and the run waits for it. Nothing is sent when it is refused.
    """
    extractor = reader_for(request, conn, body.reader)
    try:
        with model_call_errors(conn):
            run = request.app.state.tag_runs.start(conn, extractor, body.batches, budget=request.app.state.budget)
    except tag_runs.RunGoingOnError as exc:
        raise CodedError(409, 'run_going_on', str(exc)) from exc
    except service.NoTypeTagsError as exc:
        raise CodedError(409, 'no_type_tags', str(exc)) from exc
    return _run_out(request, conn, run)


@router.get('/run', dependencies=[Owner])
def get_tag_run(request: Request, conn: Connection) -> TagRunOut | None:
    """The run started last, whatever its state; null if there was never one. One said to go on with nothing running
    it (the server stopped mid-run) is marked failed, as `interrupted`, first."""
    run = request.app.state.tag_runs.latest(conn)
    return None if run is None else _run_out(request, conn, run)


@router.post('/run/stop', dependencies=[Owner], responses={404: {'model': CodedMessage}})
def stop_tag_run(request: Request, conn: Connection) -> TagRunOut:
    """Stop the run going on: no batch after this one is asked about. On this PC the call in progress is cut off and
    nothing of it is kept; Claude's is let finish, as it is paid for, and kept. A run that has ended is left as it is.
    """
    try:
        run = request.app.state.tag_runs.request_stop(conn)
    except tag_runs.NoRunError as exc:
        raise CodedError(404, 'no_run', str(exc)) from exc
    return _run_out(request, conn, run)


class PendingSuggestionOut(BaseModel):
    """What the model suggested for one recipe, waiting for the cook."""

    recipe_id: Id
    title: str
    revision: int = Field(description='The recipe as it was read: send it back to accept the tags')
    tag_ids: list[Id] = Field(
        description='Existing type tags, the most specific that fit; empty when the model suggested none'
    )
    changed: bool = Field(
        description='The recipe was saved since: accepting is refused (`changed`) until it is asked again'
    )
    lost: bool = Field(description='A tag suggested was deleted, merged or is no longer a type tag, so it is left out')


class PendingSuggestionsOut(BaseModel):
    """The suggestions waiting, by title."""

    suggestions: list[PendingSuggestionOut]


@router.get('', dependencies=[Owner])
def list_tag_suggestions(conn: Connection) -> PendingSuggestionsOut:
    """The suggestions waiting for the cook, by title. A recipe given a type tag since is left out, and its suggestion
    let go."""
    with db.read_snapshot(conn):
        waiting = {p.recipe_id: p for p in suggestions_repo.pending(conn)}
        recipes = [r for r in recipes_repo.list_recipes(conn) if r.id in waiting]
        types = {tag.id for tag in tags_repo.list_tags(conn) if tag.kind == 'type'}
    tagged = [r.id for r in recipes if not is_untagged(r.tags)]
    if tagged:
        suggestions_repo.delete(conn, tagged)
    out: list[PendingSuggestionOut] = []
    for recipe in recipes:
        if not is_untagged(recipe.tags):
            continue
        found = waiting[recipe.id]
        kept = [tag_id for tag_id in found.tag_ids if tag_id in types]
        out.append(
            PendingSuggestionOut(
                recipe_id=recipe.id,
                title=recipe.title,
                revision=found.revision,
                tag_ids=kept,
                changed=recipe.revision != found.revision,
                lost=len(kept) != len(found.tag_ids),
            )  # fmt: skip
        )
    return PendingSuggestionsOut(suggestions=out)


@router.delete('/{recipe_id}', dependencies=[Owner], status_code=204)
def skip_tag_suggestion(conn: Connection, recipe_id: str) -> Response:
    """Let one recipe's suggestion go, adding nothing; the same if it has none. It can be asked about again."""
    suggestions_repo.delete(conn, [recipe_id])
    return Response(status_code=204)


@router.delete('', dependencies=[Owner], status_code=204)
def clear_tag_suggestions(conn: Connection) -> Response:
    """Let every suggestion waiting go, adding nothing."""
    suggestions_repo.delete_all(conn)
    return Response(status_code=204)
