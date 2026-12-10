import asyncio
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Protocol
from uuid import UUID

import psycopg
from fastapi import FastAPI, Header, HTTPException, Path, Request, Response, status
from fastapi.responses import JSONResponse

from services.auth_contracts import Account, AuthSession, Credentials, Registration
from services.validation_contracts import (
    ActiveRun,
    CompletedRun,
    IdeaDraft,
    IdeaEdit,
    IdeaVersion,
    Readiness,
    RunAccepted,
    RunHistory,
    TerminalRun,
    ValidationRun,
    WorkflowTrace,
)
from services.verdict.contracts import Profile

from .accounts import Accounts, AccountStore
from .ideas import IdeaRepository, IdeaStore, StaleIdeaVersion
from .repository import DEMO_PROFILE_KEY, ProfileRepository
from .runs import RunRepository, RunStore

SessionHeader = Annotated[str | None, Header()]
RunOwner = Annotated[UUID | None, Header()]
VersionPath = Annotated[int, Path(ge=1, le=2_147_483_647)]
logger = logging.getLogger(__name__)


class ProfileStore(AccountStore, Protocol):
    def migrate(self) -> None: ...
    def check_ready(self) -> None: ...
    def get(self, profile_key: str) -> Profile | None: ...
    def save(self, profile_key: str, profile: Profile) -> None: ...


def create_app(repository: ProfileStore, runs: RunStore, ideas: IdeaStore) -> FastAPI:
    accounts = Accounts(repository)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        await asyncio.to_thread(repository.migrate)
        yield

    api = FastAPI(title="Student Profiles", lifespan=lifespan)

    def account_for_token(token: str | None) -> Account | None:
        if token is None:
            return None
        account = accounts.current_account(token)
        if account is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in again to continue.")
        return account

    def require_idea_owner(owner: UUID | None) -> UUID:
        if owner is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in to save and validate your own ideas.")
        return owner

    @api.exception_handler(psycopg.Error)
    async def database_error(_: Request, exc: psycopg.Error) -> JSONResponse:
        logger.warning("Profile database operation failed (%s)", type(exc).__name__)
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": "Profile storage is temporarily unavailable."},
        )

    @api.get("/health")
    def health() -> dict[str, str]:
        return {"status": "alive"}

    @api.get("/ready")
    def ready() -> Readiness:
        repository.check_ready()
        return Readiness()

    @api.post("/auth/register", status_code=status.HTTP_201_CREATED)
    def register(credentials: Registration) -> AuthSession:
        session = accounts.register(credentials)
        if session is None:
            raise HTTPException(status.HTTP_409_CONFLICT, "An account already uses this email address.")
        return session

    @api.post("/auth/login")
    def login(credentials: Credentials) -> AuthSession:
        session = accounts.login(credentials)
        if session is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Email or password is incorrect.")
        return session

    @api.get("/auth/me")
    def me(x_session_token: SessionHeader = None) -> Account | None:
        return account_for_token(x_session_token)

    @api.post("/auth/logout")
    def logout(x_session_token: SessionHeader = None) -> bool:
        accounts.logout(x_session_token)
        return True

    @api.get("/profile")
    def get_profile(response: Response, x_session_token: SessionHeader = None) -> Profile | None:
        account = account_for_token(x_session_token)
        profile_key = str(account.account_id) if account is not None else DEMO_PROFILE_KEY
        response.headers["Cache-Control"] = "no-store"
        return repository.get(profile_key)

    @api.put("/profile")
    def save_profile(profile: Profile, response: Response, x_session_token: SessionHeader = None) -> Profile:
        account = account_for_token(x_session_token)
        profile_key = str(account.account_id) if account is not None else DEMO_PROFILE_KEY
        repository.save(profile_key, profile)
        response.headers["Cache-Control"] = "no-store"
        return profile

    @api.get("/ideas")
    def list_ideas(x_run_owner: RunOwner = None) -> list[IdeaVersion]:
        return ideas.latest(require_idea_owner(x_run_owner))

    @api.post("/ideas", status_code=status.HTTP_201_CREATED)
    def create_idea(idea: IdeaDraft, x_run_owner: RunOwner = None) -> IdeaVersion:
        return ideas.create(require_idea_owner(x_run_owner), idea)

    @api.get("/ideas/{idea_id}/versions")
    def list_versions(idea_id: UUID, x_run_owner: RunOwner = None) -> list[IdeaVersion]:
        versions = ideas.versions(require_idea_owner(x_run_owner), idea_id)
        if not versions:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Idea was not found.")
        return versions

    @api.get("/ideas/{idea_id}/versions/{version}")
    def get_version(idea_id: UUID, version: VersionPath, x_run_owner: RunOwner = None) -> IdeaVersion:
        result = ideas.read(require_idea_owner(x_run_owner), idea_id, version)
        if result is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Idea version was not found.")
        return result

    @api.post("/ideas/{idea_id}/versions", status_code=status.HTTP_201_CREATED)
    def edit_idea(idea_id: UUID, idea: IdeaEdit, x_run_owner: RunOwner = None) -> IdeaVersion:
        try:
            result = ideas.edit(require_idea_owner(x_run_owner), idea_id, idea)
        except StaleIdeaVersion as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, "Reload the latest version before editing.") from exc
        if result is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Idea was not found.")
        return result

    @api.post("/runs", status_code=status.HTTP_201_CREATED)
    def start_run(run: ActiveRun, x_run_owner: RunOwner = None) -> RunAccepted:
        if not runs.start(x_run_owner, run):
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "All validation slots are busy.")
        return RunAccepted(run_id=run.run_id)

    @api.put("/runs/{run_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
    def finish_run(run_id: UUID, run: TerminalRun, x_run_owner: RunOwner = None) -> Response:
        if run.run_id != run_id or (isinstance(run, CompletedRun) and run.verdict.run_id != str(run_id)):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The result does not match this run.")
        if isinstance(run, CompletedRun) and run.idea is not None and (
            run.verdict.idea_id, run.verdict.version
        ) != (str(run.idea.idea_id), run.idea.version):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The result does not match this idea version.")
        if not runs.finish(x_run_owner, run):
            raise HTTPException(status.HTTP_409_CONFLICT, "The validation run cannot be updated.")
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @api.get("/runs/{run_id}")
    def get_run(run_id: UUID, x_run_owner: RunOwner = None) -> ValidationRun:
        run = runs.read(x_run_owner, run_id)
        if run is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Validation run was not found.")
        return run

    @api.put("/runs/{run_id}/trace", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
    def save_trace(run_id: UUID, trace: WorkflowTrace, x_run_owner: RunOwner = None) -> Response:
        owner = require_idea_owner(x_run_owner)
        if trace.run_id != run_id:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Trace belongs to a different run.")
        if not runs.save_trace(owner, trace):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "A writable validation trace was not found.")
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @api.get("/runs/{run_id}/trace", response_model_exclude_none=True)
    def get_trace(run_id: UUID, response: Response, x_run_owner: RunOwner = None) -> WorkflowTrace:
        owner = require_idea_owner(x_run_owner)
        response.headers["Cache-Control"] = "no-store"
        trace = runs.read_trace(owner, run_id)
        if trace is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Validation trace was not found.")
        return trace

    @api.get("/runs")
    def history(x_run_owner: RunOwner = None, before: UUID | None = None) -> RunHistory:
        if x_run_owner is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in to see your validation history.")
        return runs.history(x_run_owner, before)

    return api


postgres = ProfileRepository(
    os.environ.get("DATABASE_URL", "postgresql://idea_validator@127.0.0.1:5432/idea_validator")
)
app = create_app(postgres, RunRepository(postgres.connect), IdeaRepository(postgres.connect))
