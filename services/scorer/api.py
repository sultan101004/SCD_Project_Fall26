import logging

from fastapi import FastAPI, HTTPException, status

from services.scoring_contracts import ModelJudgment, ScoreRequest
from services.validation_contracts import Readiness

from .judge import Completer, completer_from_environment, judge

logger = logging.getLogger(__name__)


def create_app(completer: Completer | None) -> FastAPI:
    api = FastAPI(title="Scoring Model")

    @api.get("/health")
    def health() -> dict[str, str]:
        return {"status": "alive"}

    @api.get("/ready")
    def ready() -> Readiness:
        if completer is None:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "No scoring model is configured.")
        return Readiness()

    @api.post("/score")
    async def score(request: ScoreRequest) -> ModelJudgment:
        if completer is None:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "No scoring model is configured.")
        result = await judge(completer, request)
        if result is None:
            logger.warning("The scoring model gave no valid judgment for %s", request.dimension.value)
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The scoring model did not return a valid judgment.")
        return result

    return api


app = create_app(completer_from_environment())
