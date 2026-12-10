import asyncio
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

import psycopg
from fastapi import FastAPI, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import Field

from services.cache import cache_from_environment
from services.evidence_contracts import (
    CollectionReport,
    EvidenceCard,
    RetrievalDriftReport,
    SearchQuery,
)
from services.niche_contracts import TopicMatches, TopicMatchesQuery
from services.validation_contracts import Readiness
from services.verdict.contracts import Evidence

from .embeddings import embeddings_from_environment
from .repository import CorpusCoverage, EvidenceRepository

logger = logging.getLogger(__name__)


def create_app(repository: EvidenceRepository) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        await asyncio.to_thread(repository.initialize)
        yield

    api = FastAPI(title="Idea Evidence Store", lifespan=lifespan)

    @api.exception_handler(psycopg.Error)
    async def database_error(_: Request, exc: psycopg.Error) -> JSONResponse:
        logger.warning("Evidence storage operation failed (%s)", type(exc).__name__)
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": "Evidence storage is temporarily unavailable."},
        )

    @api.get("/health")
    def health() -> dict[str, str]:
        return {"status": "alive"}

    @api.get("/ready")
    def ready() -> Readiness:
        repository.check_ready()
        return Readiness()

    @api.get("/coverage")
    def coverage() -> CorpusCoverage:
        return repository.coverage()

    @api.get("/retrieval-drift")
    def drift_report() -> RetrievalDriftReport | None:
        return repository.drift_report()

    @api.put("/retrieval-drift", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
    def publish_drift_report(report: RetrievalDriftReport) -> Response:
        repository.save_drift_report(report)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @api.post("/ingest")
    def ingest(cards: Annotated[list[EvidenceCard], Field(min_length=1, max_length=100)]) -> CollectionReport:
        return repository.ingest(cards)

    @api.post("/search")
    def search(query: SearchQuery, response: Response) -> list[Evidence]:
        cards, cache_status, strategy = repository.search(query)
        response.headers["X-Cache"] = cache_status
        response.headers["X-Retrieval-Strategy"] = strategy
        return list(cards)

    @api.post("/topic-matches")
    def topic_matches(query: TopicMatchesQuery) -> TopicMatches:
        return repository.topic_matches(query)

    return api


app = create_app(EvidenceRepository(
    os.environ.get("EVIDENCE_DATABASE_URL", "postgresql://idea_evidence@127.0.0.1:5432/idea_evidence"),
    cache_from_environment(),
    embeddings_from_environment(),
))
