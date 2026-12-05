import os
from pathlib import Path

from fastapi import FastAPI

from .contracts import Rules, VerdictCard, VerdictRequest, WhatIfResult
from .engine import evaluate

DEFAULT_CONFIG = Path(__file__).resolve().parents[2] / "config" / "verdict.json"


def create_app(config_path: Path) -> FastAPI:
    rules = Rules.model_validate_json(config_path.read_bytes())
    api = FastAPI(title="Verdict Engine", version=rules.version)

    @api.get("/health")
    def health() -> dict[str, str]:
        return {"status": "alive"}

    @api.get("/ready")
    def ready() -> dict[str, str]:
        return {"status": "ready", "version": rules.version}

    @api.post("/verdict")
    def verdict(request: VerdictRequest) -> VerdictCard:
        return evaluate(request, rules)

    @api.post("/whatif")
    def what_if(request: VerdictRequest) -> WhatIfResult:
        return evaluate(request, rules).what_would_make_go

    return api


app = create_app(Path(os.environ.get("VERDICT_CONFIG_PATH", DEFAULT_CONFIG)))
