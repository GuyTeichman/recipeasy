"""The cloud cost caps (#45): every call to a paid model is reserved at its worst case before it is sent.

- **Per import**: a request whose exact input (counted by the free token-counting endpoint) is over
  `RECIPEASY_MODEL_MAX_INPUT_TOKENS`, or a document whose worst case (all its parts, for a long PDF) is over
  `RECIPEASY_MODEL_IMPORT_CAP_USD`, is refused unsent.
- **Per month** (calendar month, UTC): the worst case is reserved in the `model_usage` ledger, in the same write
  transaction as the check against `RECIPEASY_MODEL_MONTHLY_CAP_USD`, so two callers (the server and a batch run)
  can never pass the cap together. After the call the row is settled at what the reply's usage says it cost.
- The worst case is the input plus a full reply (`MAX_TOKENS`, or the lower limit a call is sent with, #288), and
  again on the named fallback model if there is one, rounded up: the cap is never passed, whatever the model does. A
  call whose cost cannot be known (a timeout, a crash) keeps its reservation as its cost.

A local model costs nothing and is never reserved. No function here sends anything.
"""

import sqlite3
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from recipeasy import db
from recipeasy.config import Settings
from recipeasy.domain import step_input_reading
from recipeasy.domain.errors import ConflictError
from recipeasy.domain.extractor import ModelReply, ModelTask, PaidExtractor, Price, cost_microusd
from recipeasy.providers.anthropic import MAX_TOKENS

UsageOutcome = Literal['ok', 'invalid_output', 'no_recipe', 'refused', 'truncated', 'error']

MICRO = Decimal(1_000_000)
# A typical transcription's reply, for the likely cost shown on the button; the cap always uses the worst case.
TYPICAL_OUTPUT_TOKENS = 3_000
_MONTH = "strftime('%Y-%m', 'now')"


class BudgetExceededError(ConflictError):
    """This month's spend and the call's worst case together would pass the monthly cap: nothing was sent."""


class OverLimitError(Exception):
    """The document alone is over the per-import cap (cost or input tokens): nothing was sent."""


@dataclass(frozen=True)
class Budget:
    """The caps in force: dollars a month, dollars an import, input tokens an import."""

    monthly_cap_usd: Decimal
    import_cap_usd: Decimal
    max_input_tokens: int

    @classmethod
    def from_settings(cls, settings: Settings) -> 'Budget':
        """The caps from `RECIPEASY_MODEL_*` settings."""
        return cls(settings.model_monthly_cap_usd, settings.model_import_cap_usd, settings.model_max_input_tokens)


@dataclass(frozen=True)
class CallPricing:
    """The prices one call may be charged at: the model's, and its server-side fallback's if it has one."""

    price: Price
    fallback: Price | None


def worst_case_microusd(pricing: CallPricing, input_tokens: int, max_output_tokens: int = MAX_TOKENS) -> int:
    """The most one call with this input can cost: a full reply, and the fallback's full reply too."""
    worst = cost_microusd(pricing.price, input_tokens, max_output_tokens)
    if pricing.fallback is not None:
        worst += cost_microusd(pricing.fallback, input_tokens, max_output_tokens)
    return worst


def likely_microusd(pricing: CallPricing, input_tokens: int) -> int:
    """What a call usually costs: the input and a typical reply, with no fallback."""
    return cost_microusd(pricing.price, input_tokens, TYPICAL_OUTPUT_TOKENS)


def likely_step_inputs_microusd(price: Price) -> int:
    """What asking the step inputs after a reading usually costs (#484): the task and a draft, and a typical reply."""
    return cost_microusd(price, step_input_reading.TYPICAL_INPUT_TOKENS, step_input_reading.TYPICAL_OUTPUT_TOKENS)


def usd(microusd: int) -> Decimal:
    """Millionths of a dollar as dollars."""
    return Decimal(microusd) / MICRO


def _month_spent_microusd(conn: sqlite3.Connection) -> int:
    row = conn.execute(
        f'SELECT coalesce(sum(coalesce(cost_microusd, reserved_microusd)), 0) FROM model_usage'
        f' WHERE substr(created_at, 1, 7) = {_MONTH}'
    ).fetchone()
    return int(row[0])


def month_spent_usd(conn: sqlite3.Connection) -> Decimal:
    """This calendar month's spend (UTC): settled calls at their cost, unsettled ones at their reservation."""
    return usd(_month_spent_microusd(conn))


def check_import(budget: Budget, pricing: CallPricing, input_tokens: int, task: ModelTask | None = None) -> int:
    """The call's worst case in micro-dollars; OverLimitError if the document alone is over a per-import cap.

    A call with a `task` reads no import (#288): the caps hold for each such call, and the refusal says so.
    """
    size, cost, one = f'the document is {input_tokens:,} tokens', 'reading it', 'one import'
    if task is not None:
        size, cost, one = f'this call would send {input_tokens:,} tokens', 'this call', 'one call'
    if input_tokens > budget.max_input_tokens:
        raise OverLimitError(
            f'{size}; {one} may send at most {budget.max_input_tokens:,} (RECIPEASY_MODEL_MAX_INPUT_TOKENS)'
        )
    worst = worst_case_microusd(pricing, input_tokens, MAX_TOKENS if task is None else task.max_tokens)
    if usd(worst) > budget.import_cap_usd:
        raise OverLimitError(
            f'{cost} could cost up to ${usd(worst):.2f}; {one} may cost at most '
            f'${budget.import_cap_usd:.2f} (RECIPEASY_MODEL_IMPORT_CAP_USD)'
        )
    return worst


def check_parts(budget: Budget, pricing: CallPricing, parts_tokens: Sequence[int]) -> None:
    """OverLimitError if a document sent in parts is over a per-import cap: each part, or all of them together."""
    for tokens in parts_tokens:
        check_import(budget, pricing, tokens)
    check_total(budget, pricing, parts_tokens)


def check_total(budget: Budget, pricing: CallPricing, parts_tokens: Sequence[int]) -> None:
    """OverLimitError if these parts' worst cases together are over the per-import cost cap."""
    worst = sum(worst_case_microusd(pricing, tokens) for tokens in parts_tokens)
    if usd(worst) > budget.import_cap_usd:
        raise OverLimitError(
            f'reading it in {len(parts_tokens)} parts could cost up to ${usd(worst):.2f}; one import may cost at '
            f'most ${budget.import_cap_usd:.2f} (RECIPEASY_MODEL_IMPORT_CAP_USD)'
        )


def reserve(
    conn: sqlite3.Connection,
    budget: Budget,
    pricing: CallPricing,
    provider: str,
    model: str,
    input_tokens: int,
    job_id: str | None,
    task: ModelTask | None = None,
) -> str:
    """Reserve a call's worst case against the caps, before it is sent; the ledger row's id.

    `job_id` is the import it reads, or None for a call about no import. `task` is the document's, if it has one
    (type tags, #288): its reply limit is what is reserved.

    OverLimitError (per import) or BudgetExceededError (the month) if it does not fit; then nothing is written.
    """
    worst = check_import(budget, pricing, input_tokens, task)
    usage_id = str(uuid.uuid4())
    # One write transaction (BEGIN IMMEDIATE): the sum and the insert see no other reservation in between.
    with db.transaction(conn):
        spent = _month_spent_microusd(conn)
        if usd(spent + worst) > budget.monthly_cap_usd:
            asking = 'reading this' if task is None else 'this call'
            raise BudgetExceededError(
                f'this month ${usd(spent):.2f} of ${budget.monthly_cap_usd:.2f} is spent or reserved, and {asking} '
                f'could cost up to ${usd(worst):.2f}; raise RECIPEASY_MODEL_MONTHLY_CAP_USD to go on'
            )
        conn.execute(
            'INSERT INTO model_usage (id, import_job_id, provider, model, reserved_microusd) VALUES (?, ?, ?, ?, ?)',
            (usage_id, job_id, provider, model, worst),
        )
    return usage_id


def settle(
    conn: sqlite3.Connection,
    usage_id: str,
    *,
    cost_microusd: int | None,
    input_tokens: int | None,
    output_tokens: int | None,
    outcome: UsageOutcome,
) -> None:
    """Settle a reserved call at its cost; `cost_microusd` None keeps the reservation as the cost (unknown)."""
    with db.transaction(conn):
        conn.execute(
            'UPDATE model_usage SET outcome = ?, input_tokens = ?, output_tokens = ?,'
            " cost_microusd = coalesce(?, reserved_microusd), settled_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')"
            " WHERE id = ? AND outcome = 'pending'",
            (outcome, input_tokens, output_tokens, cost_microusd, usage_id),
        )


def settle_abandoned(conn: sqlite3.Connection) -> int:
    """Settle, at their reservation, calls a crash left pending (at start-up, when none can be running)."""
    with db.transaction(conn):
        cursor = conn.execute(
            "UPDATE model_usage SET outcome = 'error', cost_microusd = reserved_microusd,"
            " settled_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE outcome = 'pending'"
        )
    return cursor.rowcount


def reply_cost(extractor: PaidExtractor, reply: ModelReply) -> int | None:
    """What a reply cost by its usage; None (keep the reservation) when the fallback answered, as the split of its
    tokens between the two models is not known here."""
    if not reply.usage_exact or reply.fallback or reply.input_tokens is None or reply.output_tokens is None:
        return None
    return cost_microusd(extractor.price, reply.input_tokens, reply.output_tokens)
