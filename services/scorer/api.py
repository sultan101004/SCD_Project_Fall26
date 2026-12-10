import logging

from fastapi import FastAPI, HTTPException, Response, status

from services.scoring_contracts import ModelJudgment, ScoreRequest
from services.validation_contracts import Readiness

from .judge import Completer, LocalCompleter, judge, local_from_environment
from .relay import ToolsRelay, relay_from_environment

logger = logging.getLogger(__name__)


def create_app(
    completer: Completer | None, fallback: Completer | None = None, *, hosted: ToolsRelay | None = None,
) -> FastAPI:
    api = FastAPI(title="Scoring Model")

    @api.get("/health")
    def health() -> dict[str, str]:
        return {"status": "alive"}

    @api.get("/ready")
    def ready() -> Readiness:
        if completer is None and hosted is None:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "No scoring model is configured.")
        return Readiness()

    @api.post("/score")
    async def score(request: ScoreRequest, response: Response) -> ModelJudgment:
        if completer is None and hosted is None:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "No scoring model is configured.")
        usages: list[tuple[int, int] | None] = []
        result = await judge(
            completer, request, on_usage=usages.append, attempts=1 if hosted else 2,
        ) if completer is not None else None
        local_only = isinstance(completer, LocalCompleter)
        if result is None and hosted is not None:
            local_only = False
            logger.info("Trying explicitly enabled Tools fallback for %s", request.dimension.value)
            result, tokens = await hosted.score(request)
            usages.append(tokens)
        if result is None and fallback is not None:
            local_only = False
            logger.warning("Local scorer failed for %s. Trying the hosted fallback.", request.dimension.value)
            result = await judge(fallback, request, on_usage=usages.append)
        receipt_headers = {"X-Cost-USD": "0"} if local_only else {}
        complete = [usage for usage in usages if usage is not None]
        if complete:
            receipt_headers["X-Input-Tokens"] = str(sum(item[0] for item in complete))
            receipt_headers["X-Output-Tokens"] = str(sum(item[1] for item in complete))
            receipt_headers["X-Token-Usage-Complete"] = "1" if len(complete) == len(usages) else "0"
        if result is None:
            logger.warning("The scoring model gave no valid judgment for %s", request.dimension.value)
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY, "The scoring model did not return a valid judgment.", headers=receipt_headers,
            )
        response.headers.update(receipt_headers)
        return result

    return api


app = create_app(local_from_environment(), hosted=relay_from_environment())
