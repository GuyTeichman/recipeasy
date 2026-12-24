"""Which model reads imports, and what the cloud one has cost this month (#45): the line in Settings."""

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from recipeasy.api.auth import Owner
from recipeasy.api.deps import Connection
from recipeasy.domain.extractor import model_names
from recipeasy.services import model_budget

router = APIRouter(prefix='/api', tags=['imports'])


class ModelUsageOut(BaseModel):
    """The default reader, and Claude's cost this calendar month (UTC) against its cap, whichever is the default."""

    provider: Literal['anthropic', 'ollama'] | None = Field(description='Null when model extraction is off')
    model: str | None
    local: bool | None = Field(description='True: runs on this machine, so nothing leaves it and nothing is charged')
    month_spent_usd: float | None = Field(description='Settled and reserved, by the app and batch runs together')
    monthly_cap_usd: float | None


@router.get('/model-usage', dependencies=[Owner])
def get_model_usage(request: Request, conn: Connection) -> ModelUsageOut:
    """The model that reads imports, and this month's cloud spend against the cap."""
    reader = request.app.state.readers.describe(conn)
    if reader is None:
        return ModelUsageOut(provider=None, model=None, local=None, month_spent_usd=None, monthly_cap_usd=None)
    return ModelUsageOut(
        provider=reader.provider,
        model=model_names(reader),
        local=reader.local,
        month_spent_usd=float(model_budget.month_spent_usd(conn)),
        monthly_cap_usd=float(request.app.state.budget.monthly_cap_usd),
    )
