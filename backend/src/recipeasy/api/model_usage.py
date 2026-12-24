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
    """The configured model, and for a paid one this calendar month's spend (UTC) against its cap."""

    provider: Literal['anthropic', 'ollama'] | None = Field(description='Null when model extraction is off')
    model: str | None
    local: bool | None = Field(description='True: runs on this machine, so nothing leaves it and nothing is charged')
    month_spent_usd: float | None = Field(description='Settled and reserved, by the app and batch runs together')
    monthly_cap_usd: float | None


@router.get('/model-usage', dependencies=[Owner])
def get_model_usage(request: Request, conn: Connection) -> ModelUsageOut:
    """The model that reads imports, and this month's cloud spend against the cap."""
    extractor = request.app.state.extractor
    if extractor is None:
        return ModelUsageOut(provider=None, model=None, local=None, month_spent_usd=None, monthly_cap_usd=None)
    paid = not extractor.local
    return ModelUsageOut(
        provider=extractor.provider,
        model=model_names(extractor),
        local=extractor.local,
        month_spent_usd=float(model_budget.month_spent_usd(conn)) if paid else None,
        monthly_cap_usd=float(request.app.state.budget.monthly_cap_usd) if paid else None,
    )
