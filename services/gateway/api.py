import asyncio
import os
from collections.abc import AsyncIterator
from pathlib import Path
from time import monotonic
from typing import Annotated, TypeVar
from uuid import UUID

import httpx
from fastapi import Cookie, FastAPI, HTTPException, Request, Response, status
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    PlainTextResponse,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, TypeAdapter, ValidationError

from services.auth_contracts import (
    SESSION_COOKIE,
    SESSION_SECONDS,
    Account,
    AuthSession,
    Credentials,
    Registration,
)
from services.discover_contracts import (
    DISCOVER_EVENT_TYPE,
    DiscoverFailed,
    DiscoverRequest,
    RankedDiscoverResult,
    discover_event_frame,
)
from services.evidence_contracts import RetrievalDriftReport
from services.gateway.compare import compare_runs
from services.niche_contracts import NicheQuery, NicheReport
from services.validation_contracts import (
    ChallengeOutcome,
    ChallengeRequest,
    Comparison,
    CompletedRun,
    ExampleIdea,
    IdeaDraft,
    IdeaEdit,
    IdeaVersion,
    Readiness,
    RunAccepted,
    RunHistory,
    ScoringBudget,
    ValidationActivity,
    ValidationRequest,
    ValidationRun,
    WhatIfApplied,
    WhatIfApply,
)
from services.verdict.contracts import Profile

WEB_DIR = Path(__file__).with_name("web")
DEFAULT_PROFILE_URL = "http://127.0.0.1:8003"
DEFAULT_NICHES_URL = "http://127.0.0.1:8006"
DEFAULT_KNOWLEDGE_URL = "http://127.0.0.1:8004"
DEFAULT_TOOLS_URL = "http://127.0.0.1:8005"
ResponseType = TypeVar("ResponseType")
Upstream = tuple[str, httpx.AsyncBaseTransport | None]
SessionCookie = Annotated[str | None, Cookie(alias=SESSION_COOKIE)]
AUTH_WINDOW_SECONDS = 60
AUTH_MAX_ATTEMPTS = 12
AUTH_MAX_CLIENTS = 1000


class SourceCoverage(BaseModel):
    source: str
    cards: int
    curated_cards: int = 0
    oldest_published_at: str | None = None
    latest_published_at: str | None = None
    latest_collected_at: str | None = None


class Coverage(BaseModel):
    total_cards: int
    sources: list[SourceCoverage]


class ToolCounters(BaseModel):
    requests: int
    cache_hits: int
    cache_misses: int
    upstream_requests: int
    upstream_errors: int
    upstream_rate_limits: int
    backoff_rejections: int
    robots_denials: int
    sanitizer_lines_blocked: int = 0
    minimum_spacing_seconds: float
    backoff_remaining_seconds: float
    configured: bool


class ToolsStats(BaseModel):
    scope: str
    sources: dict[str, ToolCounters]


class TraceDetails(BaseModel):
    service: str | None = None
    operation: str | None = None
    dimension: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    token_usage_complete: bool | None = None
    cost_usd: float | None = None
    call_limit: int | None = None
    calls: int | None = None


class TraceEvent(BaseModel):
    run_id: UUID
    workflow: str
    stage: str
    status: str
    time: str
    duration_ms: float | None = None
    details: TraceDetails | None = None


class WorkflowTrace(BaseModel):
    run_id: UUID
    events: list[TraceEvent]


def session_headers(token: str | None) -> dict[str, str]:
    return {"X-Session-Token": token} if token is not None else {}


def require_same_origin(request: Request) -> None:
    origin = request.headers.get("Origin")
    if origin is not None and origin != f"{request.url.scheme}://{request.url.netloc}":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This action must come from the application.")


def require_no_whatif(idea: IdeaDraft) -> None:
    # The origin of a what-if version is recorded by the orchestrator from a saved verdict, never by the client.
    if idea.whatif is not None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Apply a proposed change from a verdict card.")


def create_app(
    orchestrator_url: str,
    transport: httpx.AsyncBaseTransport | None = None,
    *,
    profile_url: str = DEFAULT_PROFILE_URL,
    profile_transport: httpx.AsyncBaseTransport | None = None,
    secure_cookies: bool = False,
    niches_url: str = DEFAULT_NICHES_URL,
    niches_transport: httpx.AsyncBaseTransport | None = None,
    knowledge_url: str = DEFAULT_KNOWLEDGE_URL,
    knowledge_transport: httpx.AsyncBaseTransport | None = None,
    tools_url: str = DEFAULT_TOOLS_URL,
    tools_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    api = FastAPI(title="Idea Validator")
    api.mount("/assets", StaticFiles(directory=WEB_DIR), name="assets")
    orchestrator = (orchestrator_url, transport)
    profiles = (profile_url, profile_transport)
    niches = (niches_url, niches_transport)
    knowledge = (knowledge_url, knowledge_transport)
    tools = (tools_url, tools_transport)
    attempts: dict[str, tuple[float, int]] = {}

    async def forward(
        upstream: Upstream,
        method: str,
        path: str,
        schema: TypeAdapter[ResponseType],
        body: dict[str, object] | None = None,
        headers: dict[str, str] | None = None,
        *,
        timeout: float = 4,
    ) -> ResponseType:
        base_url, upstream_transport = upstream
        try:
            async with httpx.AsyncClient(
                base_url=base_url, timeout=timeout, trust_env=False, transport=upstream_transport
            ) as client:
                response = await client.request(method, path, json=body, headers=headers)
                response.raise_for_status()
            return schema.validate_json(response.content)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404 and path.startswith("/runs/"):
                raise HTTPException(status.HTTP_404_NOT_FOUND, "Validation run was not found.") from exc
            if exc.response.status_code == 404 and (path.startswith("/ideas/") or path == "/validate"):
                raise HTTPException(status.HTTP_404_NOT_FOUND, "Idea or version was not found.") from exc
            if exc.response.status_code == 401:
                detail = "Email or password is incorrect." if path == "/auth/login" else "Sign in again to continue."
                raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail) from exc
            if exc.response.status_code == 409 and path == "/auth/register":
                raise HTTPException(status.HTTP_409_CONFLICT, "An account already uses this email address.") from exc
            if exc.response.status_code == 422 and path.endswith("/whatif"):
                problem = exc.response.json() if exc.response.content else {}
                reason = problem.get("detail") if isinstance(problem, dict) else None
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    reason if isinstance(reason, str) else "Change the idea so it addresses the proposal.",
                ) from exc
            if exc.response.status_code == 409 and path.endswith("/challenge"):
                raise HTTPException(status.HTTP_409_CONFLICT, "Only a completed run of your own idea can be challenged.") from exc
            if exc.response.status_code == 409 and path.startswith("/ideas/"):
                raise HTTPException(status.HTTP_409_CONFLICT, "Reload the latest version before editing.") from exc
            if exc.response.status_code == 503:
                raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Service is temporarily unavailable.") from exc
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Service returned an unexpected response.") from exc
        except httpx.RequestError as exc:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Service is temporarily unavailable.") from exc
        except ValidationError as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Service returned an unexpected response.") from exc

    def check_auth_attempt(request: Request) -> None:
        require_same_origin(request)
        client = request.client.host if request.client else "unknown"
        now = monotonic()
        for key, (started, _) in list(attempts.items()):
            if now - started >= AUTH_WINDOW_SECONDS:
                del attempts[key]
        started, count = attempts.get(client, (now, 0))
        if count >= AUTH_MAX_ATTEMPTS or (client not in attempts and len(attempts) >= AUTH_MAX_CLIENTS):
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "Too many sign-in or registration attempts. Try again in a minute.",
                headers={"Retry-After": str(AUTH_WINDOW_SECONDS)},
            )
        attempts[client] = (started, count + 1)

    async def complete_sign_in(path: str, request: Request, credentials: Credentials, response: Response) -> Account:
        check_auth_attempt(request)
        session = await forward(
            profiles,
            "POST",
            path,
            TypeAdapter(AuthSession),
            {"email": credentials.email, "password": credentials.password.get_secret_value()},
        )
        response.set_cookie(
            SESSION_COOKIE, session.token, max_age=SESSION_SECONDS, httponly=True, secure=secure_cookies, samesite="lax"
        )
        response.headers["Cache-Control"] = "no-store"
        return session.account

    async def signed_in_account(token: str | None) -> Account | None:
        if token is None:
            return None
        return await forward(
            profiles, "GET", "/auth/me", TypeAdapter[Account | None](Account | None), headers=session_headers(token)
        )

    async def run_headers(token: str | None) -> dict[str, str]:
        account = await signed_in_account(token)
        return {"X-Run-Owner": str(account.account_id)} if account is not None else {}

    async def idea_headers(token: str | None) -> dict[str, str]:
        headers = await run_headers(token)
        if not headers:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in to save and validate your own ideas.")
        return headers

    @api.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> Response:
        if request.url.path.startswith("/auth/"):
            return JSONResponse(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                content={"detail": "Enter a valid email and password. New passwords need 15 to 128 characters."},
            )
        return await request_validation_exception_handler(request, exc)

    @api.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(WEB_DIR / "index.html")

    @api.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "alive"}

    @api.get("/ready")
    async def ready() -> Readiness:
        orchestrator_status, _ = await asyncio.gather(
            forward(orchestrator, "GET", "/ready", TypeAdapter(Readiness)),
            forward(profiles, "GET", "/ready", TypeAdapter(Readiness)),
        )
        return orchestrator_status

    @api.get("/example")
    async def example() -> ExampleIdea:
        return await forward(orchestrator, "GET", "/example", TypeAdapter(ExampleIdea))

    @api.post("/auth/register", status_code=status.HTTP_201_CREATED)
    async def register(credentials: Registration, request: Request, response: Response) -> Account:
        return await complete_sign_in("/auth/register", request, credentials, response)

    @api.post("/auth/login")
    async def login(credentials: Credentials, request: Request, response: Response) -> Account:
        return await complete_sign_in("/auth/login", request, credentials, response)

    @api.get("/auth/me")
    async def me(response: Response, token: SessionCookie = None) -> Account | None:
        response.headers["Cache-Control"] = "no-store"
        try:
            return await signed_in_account(token)
        except HTTPException as exc:
            if exc.status_code != status.HTTP_401_UNAUTHORIZED:
                raise
            response.delete_cookie(SESSION_COOKIE, httponly=True, secure=secure_cookies, samesite="lax")
            return None

    @api.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
    async def logout(request: Request, token: SessionCookie = None) -> Response:
        require_same_origin(request)
        if token is not None:
            await forward(profiles, "POST", "/auth/logout", TypeAdapter(bool), headers=session_headers(token))
        response = Response(status_code=status.HTTP_204_NO_CONTENT, headers={"Cache-Control": "no-store"})
        response.delete_cookie(SESSION_COOKIE, httponly=True, secure=secure_cookies, samesite="lax")
        return response

    @api.get("/profile")
    async def get_profile(response: Response, token: SessionCookie = None) -> Profile | None:
        response.headers["Cache-Control"] = "no-store"
        return await forward(
            profiles, "GET", "/profile", TypeAdapter[Profile | None](Profile | None), headers=session_headers(token)
        )

    @api.put("/profile")
    async def save_profile(
        profile: Profile, request: Request, response: Response, token: SessionCookie = None
    ) -> Profile:
        require_same_origin(request)
        response.headers["Cache-Control"] = "no-store"
        return await forward(
            profiles, "PUT", "/profile", TypeAdapter(Profile), profile.model_dump(mode="json"), session_headers(token)
        )

    @api.get("/ideas")
    async def list_ideas(response: Response, token: SessionCookie = None) -> list[IdeaVersion]:
        response.headers["Cache-Control"] = "no-store"
        return await forward(
            profiles, "GET", "/ideas", TypeAdapter(list[IdeaVersion]), headers=await idea_headers(token)
        )

    @api.post("/ideas", status_code=status.HTTP_201_CREATED)
    async def create_idea(idea: IdeaDraft, request: Request, token: SessionCookie = None) -> IdeaVersion:
        require_same_origin(request)
        require_no_whatif(idea)
        return await forward(
            profiles, "POST", "/ideas", TypeAdapter(IdeaVersion), idea.model_dump(mode="json"), await idea_headers(token)
        )

    @api.get("/ideas/{idea_id}/versions")
    async def list_versions(
        idea_id: UUID, response: Response, token: SessionCookie = None
    ) -> list[IdeaVersion]:
        response.headers["Cache-Control"] = "no-store"
        return await forward(
            profiles,
            "GET",
            f"/ideas/{idea_id}/versions",
            TypeAdapter(list[IdeaVersion]),
            headers=await idea_headers(token),
        )

    @api.post("/ideas/{idea_id}/versions", status_code=status.HTTP_201_CREATED)
    async def edit_idea(idea_id: UUID, idea: IdeaEdit, request: Request, token: SessionCookie = None) -> IdeaVersion:
        require_same_origin(request)
        require_no_whatif(idea)
        return await forward(
            profiles,
            "POST",
            f"/ideas/{idea_id}/versions",
            TypeAdapter(IdeaVersion),
            idea.model_dump(mode="json", exclude_unset=True),
            await idea_headers(token),
        )

    @api.post("/ideas/{idea_id}/whatif", status_code=status.HTTP_201_CREATED)
    async def apply_whatif(
        idea_id: UUID, body: WhatIfApply, request: Request, token: SessionCookie = None
    ) -> WhatIfApplied:
        require_same_origin(request)
        require_no_whatif(body)
        return await forward(
            orchestrator,
            "POST",
            f"/ideas/{idea_id}/whatif",
            TypeAdapter(WhatIfApplied),
            body.model_dump(mode="json", exclude_unset=True),
            await idea_headers(token),
        )

    @api.get("/scoring-budget")
    async def scoring_budget() -> ScoringBudget:
        return await forward(orchestrator, "GET", "/scoring-budget", TypeAdapter(ScoringBudget))

    @api.post("/validate", status_code=status.HTTP_202_ACCEPTED)
    async def validate(
        submission: ValidationRequest, request: Request, response: Response, token: SessionCookie = None
    ) -> RunAccepted:
        require_same_origin(request)
        headers = await (idea_headers(token) if submission.idea is not None else run_headers(token))
        run = await forward(
            orchestrator,
            "POST",
            "/validate",
            TypeAdapter(RunAccepted),
            submission.model_dump(mode="json", exclude_none=True),
            headers,
        )
        response.headers["Location"] = f"/runs/{run.run_id}"
        return run

    @api.get("/compare")
    async def compare(left: UUID, right: UUID, response: Response, token: SessionCookie = None) -> Comparison:
        headers = await idea_headers(token)
        response.headers["Cache-Control"] = "no-store"
        first, second = [
            await forward(
                profiles, "GET", f"/runs/{run_id}", TypeAdapter[ValidationRun](ValidationRun), headers=headers
            )
            for run_id in (left, right)
        ]
        if not (
            isinstance(first, CompletedRun) and isinstance(second, CompletedRun)
            and first.idea is not None and second.idea is not None
        ):
            raise HTTPException(status.HTTP_409_CONFLICT, "Compare two completed runs of your own ideas.")
        return compare_runs(first, second)

    @api.get("/runs/{run_id}")
    async def get_run(run_id: UUID, response: Response, token: SessionCookie = None) -> ValidationRun:
        response.headers["Cache-Control"] = "no-store"
        return await forward(
            profiles,
            "GET",
            f"/runs/{run_id}",
            TypeAdapter[ValidationRun](ValidationRun),
            headers=await run_headers(token),
        )

    @api.post("/runs/{run_id}/challenge")
    async def challenge_run(
        run_id: UUID, body: ChallengeRequest, request: Request, token: SessionCookie = None
    ) -> ChallengeOutcome:
        require_same_origin(request)
        return await forward(
            orchestrator,
            "POST",
            f"/runs/{run_id}/challenge",
            TypeAdapter(ChallengeOutcome),
            body.model_dump(mode="json"),
            await idea_headers(token),
        )

    @api.get("/runs/{run_id}/activity")
    async def run_activity(run_id: UUID, response: Response, token: SessionCookie = None) -> ValidationActivity:
        response.headers["Cache-Control"] = "no-store"
        return await forward(
            orchestrator, "GET", f"/runs/{run_id}/activity", TypeAdapter(ValidationActivity),
            headers=await run_headers(token),
        )

    @api.get("/runs")
    async def run_history(response: Response, before: UUID | None = None, token: SessionCookie = None) -> RunHistory:
        headers = await run_headers(token)
        if not headers:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in to see your validation history.")
        response.headers["Cache-Control"] = "no-store"
        path = f"/runs?before={before}" if before is not None else "/runs"
        return await forward(profiles, "GET", path, TypeAdapter(RunHistory), headers=headers)

    @api.post("/niches")
    async def analyze_niches(query: NicheQuery) -> NicheReport:
        return await forward(niches, "POST", "/niches", TypeAdapter(NicheReport), query.model_dump(mode="json"))

    @api.post("/discover")
    async def discover(request: DiscoverRequest) -> RankedDiscoverResult:
        return await forward(
            orchestrator, "POST", "/discover", TypeAdapter(RankedDiscoverResult), request.model_dump(mode="json"),
            timeout=20,
        )

    @api.post("/discover/events", response_class=StreamingResponse)
    async def stream_discovery(request: DiscoverRequest) -> StreamingResponse:
        async def frames() -> AsyncIterator[str | bytes]:
            try:
                async with httpx.AsyncClient(
                    base_url=orchestrator_url, timeout=20, trust_env=False, transport=transport,
                ) as client, client.stream(
                    "POST", "/discover/events", json=request.model_dump(mode="json"),
                    headers={"Accept": DISCOVER_EVENT_TYPE},
                ) as response:
                    response.raise_for_status()
                    if response.headers.get("content-type", "").split(";", 1)[0] != DISCOVER_EVENT_TYPE:
                        yield discover_event_frame(DiscoverFailed())
                        return
                    async for chunk in response.aiter_bytes():
                        yield chunk
            except httpx.HTTPError:
                yield discover_event_frame(DiscoverFailed())

        return StreamingResponse(
            frames(), media_type=DISCOVER_EVENT_TYPE,
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    @api.get("/runs/{run_id}/trace", response_model_exclude_none=True)
    async def run_trace(run_id: UUID, response: Response, token: SessionCookie = None) -> WorkflowTrace:
        headers = await run_headers(token)
        if not headers:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in to inspect traces for your own runs.")
        response.headers["Cache-Control"] = "no-store"
        return await forward(orchestrator, "GET", f"/runs/{run_id}/trace", TypeAdapter(WorkflowTrace), headers=headers)

    @api.get("/operations/coverage")
    async def operations_coverage(response: Response) -> Coverage:
        response.headers["Cache-Control"] = "no-store"
        return await forward(knowledge, "GET", "/coverage", TypeAdapter(Coverage))

    @api.get("/operations/tools")
    async def operations_tools(response: Response) -> ToolsStats:
        response.headers["Cache-Control"] = "no-store"
        return await forward(tools, "GET", "/stats", TypeAdapter(ToolsStats))

    @api.get("/operations/drift")
    async def operations_drift(response: Response) -> RetrievalDriftReport | None:
        response.headers["Cache-Control"] = "no-store"
        return await forward(
            knowledge, "GET", "/retrieval-drift",
            TypeAdapter[RetrievalDriftReport | None](RetrievalDriftReport | None),
        )

    @api.get("/operations", include_in_schema=False)
    async def operations() -> FileResponse:
        return FileResponse(WEB_DIR / "operations.html")

    @api.get("/metrics", response_class=PlainTextResponse)
    async def metrics() -> PlainTextResponse:
        try:
            async with httpx.AsyncClient(
                base_url=orchestrator_url, timeout=4, trust_env=False, transport=transport,
            ) as client:
                response = await client.get("/metrics")
                return PlainTextResponse(response.raise_for_status().text, headers={"Cache-Control": "no-store"})
        except httpx.HTTPError as exc:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Workflow metrics are unavailable.") from exc

    return api


app = create_app(
    os.environ.get("ORCHESTRATOR_URL", "http://127.0.0.1:8001"),
    profile_url=os.environ.get("PROFILE_URL", DEFAULT_PROFILE_URL),
    secure_cookies=os.environ.get("AUTH_COOKIE_SECURE") == "1",
    niches_url=os.environ.get("NICHES_URL", DEFAULT_NICHES_URL),
    knowledge_url=os.environ.get("KNOWLEDGE_URL", DEFAULT_KNOWLEDGE_URL),
    tools_url=os.environ.get("TOOL_URL", DEFAULT_TOOLS_URL),
)
