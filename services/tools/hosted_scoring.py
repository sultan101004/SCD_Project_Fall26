"""Trusted Tools-only, fixed Groq scoring route with no caller-selected provider or URL."""

import os
from secrets import compare_digest
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Response

from services.scorer.judge import Completer, completer_from_environment, judge
from services.scorer.relay import RELAY_ROUTE, TokenCounts
from services.scoring_contracts import ModelJudgment, ScoreRequest


def hosted_scoring_router(completer: Completer | None, secret: str) -> APIRouter:
    router = APIRouter()

    @router.post(RELAY_ROUTE, include_in_schema=False)
    async def score(
        request: ScoreRequest, response: Response,
        relay_token: Annotated[str, Header(alias="X-Scoring-Relay-Token", max_length=256)] = "",
    ) -> ModelJudgment:
        if completer is None or len(secret) < 32:
            raise HTTPException(503, "Hosted scoring is not enabled for this Tools instance.")
        if not compare_digest(relay_token.encode(), secret.encode()):
            raise HTTPException(403, "Invalid scoring relay credential.")
        usages: list[TokenCounts | None] = []
        result = await judge(completer, request, on_usage=usages.append, attempts=1)
        if result is None:
            raise HTTPException(502, "Hosted provider did not return a valid rubric judgment.")
        if usages and (usage := usages[0]) is not None:
            response.headers["X-Input-Tokens"], response.headers["X-Output-Tokens"] = map(str, usage)
        return result

    return router


def hosted_scoring_from_environment() -> APIRouter:
    return hosted_scoring_router(completer_from_environment(), os.environ.get("SCORER_RELAY_TOKEN", ""))
