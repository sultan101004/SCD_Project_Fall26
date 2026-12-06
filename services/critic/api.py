from fastapi import FastAPI

from services.discover_contracts import CritiqueRequest, DiscoverResult
from services.validation_contracts import Readiness

from .overlap import review_proposals

app = FastAPI(title="Idea Critic")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "alive"}


@app.get("/ready")
def ready() -> Readiness:
    return Readiness()


@app.post("/check")
def check(request: CritiqueRequest) -> DiscoverResult:
    return review_proposals(request)
