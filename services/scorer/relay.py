"""Fixed internal client for hosted scoring; scorer has no direct provider credential."""

import os

import httpx
from pydantic import ValidationError

from services.scoring_contracts import ModelJudgment, ScoreRequest

from .judge import GROQ_MODEL, free_hosted_enabled

RELAY_BASE = "http://tools:8000"
RELAY_ROUTE = "/internal/scoring/groq"
TokenCounts = tuple[int, int]
RelayResult = tuple[ModelJudgment | None, TokenCounts | None]


class ToolsRelay:
    def __init__(self, token: str, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.token = token
        self.transport = transport

    async def score(self, request: ScoreRequest) -> RelayResult:
        try:
            async with httpx.AsyncClient(
                base_url=RELAY_BASE, timeout=9, trust_env=False, transport=self.transport,
                headers={"X-Scoring-Relay-Token": self.token},
            ) as client:
                result = await client.post(RELAY_ROUTE, json=request.model_dump(mode="json"))
                result.raise_for_status()
            judgment = ModelJudgment.model_validate_json(result.content)
            if judgment.model != GROQ_MODEL or not set(judgment.evidence_ids) <= {
                card.evidence_id for card in request.evidence
            }:
                return None, None
        except (httpx.HTTPError, ValidationError):
            return None, None
        try:
            tokens = (int(result.headers["X-Input-Tokens"]), int(result.headers["X-Output-Tokens"]))
            return judgment, tokens if min(tokens) >= 0 else None
        except (KeyError, ValueError):
            return judgment, None


def relay_from_environment() -> ToolsRelay | None:
    token = os.environ.get("SCORER_RELAY_TOKEN", "")
    return ToolsRelay(token) if len(token) >= 32 and free_hosted_enabled() else None
