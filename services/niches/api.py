import asyncio
import os
from datetime import UTC, date, datetime

import httpx
from fastapi import FastAPI, HTTPException, status
from pydantic import ValidationError

from services.niche_contracts import (
    NicheId,
    NicheQuery,
    NicheReport,
    TopicMatches,
    TopicMatchesQuery,
)
from services.validation_contracts import Readiness

from .analysis import CATALOG, shift_month, summarize


def create_app(
    knowledge_url: str, transport: httpx.AsyncBaseTransport | None = None, *, as_of: date | None = None
) -> FastAPI:
    api = FastAPI(title="Niche and Trend Analyst")

    @api.get("/health")
    def health() -> dict[str, str]:
        return {"status": "alive"}

    @api.get("/ready")
    def ready() -> Readiness:
        return Readiness()

    @api.post("/niches")
    async def analyze(query: NicheQuery) -> NicheReport:
        until = (as_of or datetime.now(UTC).date()).replace(day=1)
        start = shift_month(until, -12)
        selected = [query.niche] if query.niche is not None else list(CATALOG)

        async with httpx.AsyncClient(base_url=knowledge_url, timeout=3.5, trust_env=False, transport=transport) as client:
            async def fetch(niche: NicheId) -> TopicMatches:
                body = TopicMatchesQuery(phrases=CATALOG[niche].phrases, start_month=start, until_month=until)
                response = await client.post("/topic-matches", json=body.model_dump(mode="json"))
                response.raise_for_status()
                return TopicMatches.model_validate_json(response.content)

            results = await asyncio.gather(*(fetch(niche) for niche in selected), return_exceptions=True)
            summaries = []
            for niche, result in zip(selected, results, strict=True):
                if isinstance(result, (httpx.HTTPError, ValidationError)):
                    raise HTTPException(
                        status.HTTP_503_SERVICE_UNAVAILABLE, "Niche evidence is temporarily unavailable."
                    ) from result
                if isinstance(result, BaseException):
                    raise result
                summaries.append(summarize(niche, result, start))

        summaries.sort(key=lambda niche: (-len(niche.gap_signals), -niche.independent_matches, niche.niche))
        return NicheReport(start_month=start, until_month=until, niches=summaries)

    return api


as_of = os.environ.get("NICHES_AS_OF")
app = create_app(
    os.environ.get("KNOWLEDGE_URL", "http://127.0.0.1:8004"),
    as_of=date.fromisoformat(as_of) if as_of else None,
)
