"""Type tags suggested for the recipes on the Untagged shelf (#288): what a run would cost, and one call of it.

A run is a few calls, one batch of recipes each, made one after another by a thread of the server's (`tag_runs`, #584);
a call that fails loses its own batch only, and the cook can stop between two. Each goes the way an import's reading
does (`model_extraction`): one use of the model at a time, its input counted and its worst case reserved against the
caps before it is sent, and settled after. What a run suggests waits in `tag_suggestion` until the cook accepts it
(`repositories.recipes.add_type_tags`), skips it or clears them all; the estimate leaves those recipes out.

`suggest` is the older way, one batch inside the request, which stores nothing but the ledger row: the web app in use
before #584 calls it, and the web change that moves the page onto runs removes it.
"""

import json
import logging
import math
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from recipeasy import db
from recipeasy.domain import tag_suggestion as tagging
from recipeasy.domain.errors import ConflictError
from recipeasy.domain.extractor import Extractor, ModelDocument, ModelReply, PaidExtractor, cost_microusd
from recipeasy.domain.model_draft import ModelReplyError
from recipeasy.domain.recipe import Recipe
from recipeasy.domain.shelves import is_untagged
from recipeasy.repositories import recipes as recipes_repo
from recipeasy.repositories import tag_suggestions as suggestions_repo
from recipeasy.repositories import tags as tags_repo
from recipeasy.services import model_budget
from recipeasy.services.model_extraction import ExtractionSlot, Outcome, charged_call, one_at_a_time

log = logging.getLogger(__name__)

SLOT_NAME = 'type tags'
"""What holds the extraction slot meanwhile: no import's id, so no import says it is being read."""

_PROBLEMS: dict[Outcome, str] = {
    'refused': 'The model declined these recipes',
    'truncated': 'The model did not finish its answer, so none of it was used',
    'invalid_output': "The model's answer could not be read",
}


class NoTypeTagsError(ConflictError):
    """There is no type tag to suggest from."""


class UnusableReplyError(Exception):
    """The model answered, and was paid, but nothing in the answer can be used. str() says why, in plain words."""


@dataclass(frozen=True)
class Batch:
    """The recipes of one call, and what it is likely to cost in micro-dollars (None for a local model, or none)."""

    recipe_ids: list[str]
    likely_microusd: int | None


@dataclass(frozen=True)
class Estimate:
    """A run over every untagged recipe, as calls; and whether this month's cap has no room for the first of them."""

    batches: list[Batch]
    type_tags: int
    over_cap: bool


@dataclass(frozen=True)
class Suggestion:
    """The type tags suggested for a recipe as it was at `revision`; none when the model named none that exists."""

    recipe: Recipe
    tag_ids: tuple[str, ...]


@dataclass(frozen=True)
class Suggested:
    """One call's suggestions, and the recipes asked about that were not sent: tagged since, or deleted."""

    suggestions: list[Suggestion]
    skipped: list[str]


def _library(
    conn: sqlite3.Connection, *, waiting: bool = True
) -> tuple[list[Recipe], dict[str, str], tagging.Vocabulary]:
    """The untagged recipes, by title (without those with a suggestion waiting, unless `waiting`); every recipe's title
    by its id, for the sub-recipes; and the type tags. All from one state of the database.
    """
    with db.read_snapshot(conn):
        recipes = recipes_repo.list_recipes(conn)
        pending: set[str] = set() if waiting else suggestions_repo.pending_ids(conn)
        untagged = [recipe for recipe in recipes if is_untagged(recipe.tags) and recipe.id not in pending]
        titles = {recipe.id: recipe.title for recipe in recipes}
        return untagged, titles, tagging.Vocabulary.of(tags_repo.list_tags(conn), tags_repo.links(conn))


def _likely_input_tokens(document: ModelDocument) -> int:
    """The input a call is likely to have, worked out here: a token is 2 characters or more, so rather too many."""
    task = tagging.TASK
    chars = len(document.text) + len(task.system) + len(task.instruction) + len(json.dumps(task.schema))
    return math.ceil(chars / 2)


def _worst_usd(paid: PaidExtractor, tokens: int) -> Decimal:
    """A call's worst case, its likely input worked out here and the task's whole reply limit."""
    pricing = model_budget.CallPricing(paid.price, paid.fallback_price)
    return model_budget.usd(model_budget.worst_case_microusd(pricing, tokens, tagging.TASK.max_tokens))


def check_run(
    conn: sqlite3.Connection, extractor: Extractor, budget: model_budget.Budget, first: Sequence[str]
) -> None:
    """Refuse a run at once, nothing sent (#584): NoTypeTagsError with no type tags to suggest from, and, for a paid
    model, BudgetExceededError when this month's cap has no room for the worst case of its `first` batch, worked out
    as the estimate's `over_cap` is."""
    untagged, titles, vocabulary = _library(conn)
    if not vocabulary.tags:
        raise NoTypeTagsError('there are no type tags to suggest from; add some first')
    wanted = set(first)
    recipes = [recipe for recipe in untagged if recipe.id in wanted]
    if extractor.local or not recipes:
        return
    paid: PaidExtractor = extractor  # pyright: ignore[reportAssignmentType]  # not local, so paid: the one other kind
    worst = _worst_usd(paid, _likely_input_tokens(tagging.document_for(recipes, vocabulary, titles)))
    spent = model_budget.month_spent_usd(conn)
    if spent + worst > budget.monthly_cap_usd:
        raise model_budget.BudgetExceededError(
            f'this month ${spent:.2f} of ${budget.monthly_cap_usd:.2f} is spent or reserved, and the first call could '
            f'cost up to ${worst:.2f}; raise RECIPEASY_MODEL_MONTHLY_CAP_USD to go on'
        )


def estimate(conn: sqlite3.Connection, extractor: Extractor | None, budget: model_budget.Budget) -> Estimate:
    """What a run would send, in which calls, and its likely cost, worked out here: nothing is sent anywhere. A recipe
    with a suggestion waiting is left out: it was asked about already."""
    untagged, titles, vocabulary = _library(conn, waiting=False)
    batches: list[Batch] = []
    over_cap = False
    for recipes in tagging.batches(untagged, titles):
        likely = None
        if extractor is not None and not extractor.local:
            paid: PaidExtractor = extractor  # pyright: ignore[reportAssignmentType]  # not local, so paid: the one other kind
            tokens = _likely_input_tokens(tagging.document_for(recipes, vocabulary, titles))
            likely = cost_microusd(paid.price, tokens, tagging.typical_output_tokens(len(recipes)))
            if not batches:
                over_cap = model_budget.month_spent_usd(conn) + _worst_usd(paid, tokens) > budget.monthly_cap_usd
        batches.append(Batch([recipe.id for recipe in recipes], likely))
    return Estimate(batches, len(vocabulary.tags), over_cap)


def suggest(
    conn: sqlite3.Connection,
    data_dir: Path,
    recipe_ids: Sequence[str],
    extractor: Extractor,
    *,
    slot: ExtractionSlot,
    budget: model_budget.Budget,
) -> Suggested:
    """Ask the model for the type tags of one batch of recipes; nothing is stored but the call's cost.

    A recipe with a type tag by now, or gone, is not sent; with none left, nothing is. Raises NoTypeTagsError,
    UnusableReplyError, and what an import's reading does: ExtractionRunningError, DocumentRefusedError,
    ExtractionFailedError, `model_budget.OverLimitError` and `BudgetExceededError`.
    """
    with one_at_a_time(slot, data_dir, SLOT_NAME, kind='tag_suggestions'):
        return ask(conn, recipe_ids, extractor, budget=budget)


def ask(
    conn: sqlite3.Connection,
    recipe_ids: Sequence[str],
    extractor: Extractor,
    *,
    budget: model_budget.Budget,
    waiting: bool = True,
) -> Suggested:
    """One batch's call, the model held already (`one_at_a_time`, or a run's thread); raises as `suggest` does, and
    CallCancelledError for a call stopped while it ran (#584). Not `waiting`: a recipe with a suggestion waiting is not
    sent either (a run's batch)."""
    untagged, titles, vocabulary = _library(conn, waiting=waiting)
    wanted = set(recipe_ids)
    recipes = [recipe for recipe in untagged if recipe.id in wanted]
    sent = {recipe.id for recipe in recipes}
    skipped = [recipe_id for recipe_id in dict.fromkeys(recipe_ids) if recipe_id not in sent]
    if not recipes:
        return Suggested([], skipped)
    if not vocabulary.tags:
        raise NoTypeTagsError('there are no type tags to suggest from; add some first')
    document = tagging.document_for(recipes, vocabulary, titles, local=extractor.local)
    extractor.check(document)
    tokens: int | None = None
    if not extractor.local:
        paid: PaidExtractor = extractor  # pyright: ignore[reportAssignmentType]  # not local, so paid: the one other kind
        tokens = paid.count_input_tokens(document)

    def read(reply: ModelReply) -> tuple[list[tuple[str, ...]], Outcome]:
        if reply.stop == 'refusal':
            return [], 'refused'
        if reply.stop == 'max_tokens':
            return [], 'truncated'
        try:
            return tagging.parse_reply(reply.text, len(recipes), vocabulary), 'ok'
        except ModelReplyError:
            return [], 'invalid_output'

    reply, found, outcome = charged_call(
        conn, extractor, document, tokens=tokens, job_id=None, budget=budget, read=read
    )
    # Never the content: only what identifies the call.
    log.info(
        'type tags for %d recipe(s): %s %s answered: %s, %s in / %s out tokens',
        len(recipes), extractor.provider, reply.model, outcome, reply.input_tokens, reply.output_tokens,
    )  # fmt: skip
    if outcome != 'ok':
        problem = _PROBLEMS[outcome]
        if outcome == 'truncated' and extractor.local:
            # Its reply limit is the batch's: one that ran on may go well again, or another model may do better.
            problem += ': try again, or use another model'
        raise UnusableReplyError(problem)
    return Suggested([Suggestion(recipe, ids) for recipe, ids in zip(recipes, found, strict=True)], skipped)
