from fastapi import FastAPI

from services.discover_contracts import DiscoverResult, IdeationRequest
from services.validation_contracts import Readiness

from .plans import propose

app = FastAPI(title="Idea Generator")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "alive"}


@app.get("/ready")
def ready() -> Readiness:
    return Readiness()


@app.post("/propose")
def propose_ideas(request: IdeationRequest) -> DiscoverResult:
    return propose(request)
