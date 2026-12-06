import os
from pathlib import Path

from fastapi import FastAPI, Response
from pydantic import TypeAdapter

from services.cache import ResultCache, cache_from_environment, cache_key

from .contracts import Rules, VerdictCard, VerdictRequest, WhatIfResult
from .engine import evaluate

DEFAULT_CONFIG = Path(__file__).resolve().parents[2] / "config" / "verdict.json"
CARD = TypeAdapter(VerdictCard)


def create_app(config_path: Path, cache: ResultCache | None = None) -> FastAPI:
    rules = Rules.model_validate_json(config_path.read_bytes())
    api = FastAPI(title="Verdict Engine", version=rules.version)
    namespace = cache_key("rules:v1", rules.model_dump_json().encode())

    def decide(request: VerdictRequest, response: Response) -> VerdictCard:
        if cache is None:
            response.headers["X-Cache"] = "bypass"
            return evaluate(request, rules)
        key = cache_key(namespace, request.model_dump_json(exclude={"run_id"}).encode())
        cached = cache.read(key, CARD)
        if cached is not None:
            response.headers["X-Cache"] = "hit"
            return cached.model_copy(update={"run_id": request.run_id})
        result = evaluate(request, rules)
        cache.write(key, CARD.dump_json(result))
        response.headers["X-Cache"] = "miss"
        return result

    @api.get("/health")
    def health() -> dict[str, str]:
        return {"status": "alive"}

    @api.get("/ready")
    def ready() -> dict[str, str]:
        return {"status": "ready", "version": rules.version}

    @api.post("/verdict")
    def verdict(request: VerdictRequest, response: Response) -> VerdictCard:
        return decide(request, response)

    @api.post("/whatif")
    def what_if(request: VerdictRequest, response: Response) -> WhatIfResult:
        return decide(request, response).what_would_make_go

    return api


app = create_app(Path(os.environ.get("VERDICT_CONFIG_PATH", DEFAULT_CONFIG)), cache_from_environment())
