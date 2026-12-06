import asyncio
import logging
import os
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

import httpx
from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, status
from fastapi.responses import PlainTextResponse, StreamingResponse
from pydantic import TypeAdapter

from services.discover_contracts import (
    DISCOVER_EVENT_TYPE,
    DISCOVER_UNAVAILABLE,
    CritiqueRequest,
    DiscoverComplete,
    DiscoverEvent,
    DiscoverFailed,
    DiscoverProgress,
    DiscoverRequest,
    DiscoverResult,
    DiscoverStage,
    IdeaCandidate,
    IdeationRequest,
    NicheSignals,
    RankedDiscoverResult,
    discover_event_frame,
)
from services.evidence_contracts import SearchQuery
from services.niche_contracts import NicheQuery, NicheReport
from services.orchestrator.assist import assist_scores
from services.orchestrator.challenge import challenge
from services.orchestrator.demand import score_demand_pain
from services.orchestrator.learning import score_learning
from services.orchestrator.market import (
    distinct_differentiation,
    score_competition,
    score_feasibility,
)
from services.orchestrator.ranking import rank_candidates
from services.orchestrator.risk import score_risk
from services.orchestrator.telemetry import Telemetry
from services.scoring_contracts import ModelJudgment, ScoreRequest
from services.validation_contracts import (
    ActiveRun,
    ChallengeOutcome,
    ChallengeRequest,
    CompletedRun,
    ExampleIdea,
    FailedRun,
    IdeaVersion,
    IdeaVersionRef,
    Readiness,
    RunAccepted,
    RunIdea,
    ScoringBudget,
    TerminalRun,
    ValidationReplay,
    ValidationRequest,
    ValidationRun,
    WhatIfApplied,
    WhatIfApply,
    WhatIfOrigin,
)
from services.verdict.contracts import (
    Dimension,
    DimensionScore,
    Evidence,
    GateFacts,
    Profile,
    VerdictCard,
    VerdictRequest,
)

EXAMPLE_PATH = Path(__file__).resolve().parents[2] / "examples" / "worked_example.json"
RunOwner = Annotated[UUID | None, Header()]
logger = logging.getLogger(__name__)
EVIDENCE_SCHEMA = TypeAdapter(list[Evidence])
RUN_SCHEMA = TypeAdapter[ValidationRun](ValidationRun)


def original_idea_request(
    run: ActiveRun, idea: IdeaVersion, evidence: list[Evidence], *, provisional_estimate: bool = False
) -> VerdictRequest:
    risk = idea.risk_review
    alternative = idea.alternative_review
    source = next((item for item in evidence if alternative is not None and item.url == alternative.source_url), None)
    overlap = alternative if alternative is not None and alternative.finding != "distinct" else None
    differentiation = None
    if overlap is not None and source is not None:
        differentiation = DimensionScore(
            dimension=Dimension.DIFFERENTIATION,
            score=3 if overlap.finding == "overlap_with_gap" else 2,
            confidence=0,
            evidence_ids=[source.evidence_id],
            reason=f"Your comparison with {overlap.product} · {overlap.note}",
            rubric_version="alternative-comparison@v1",
            model="student-review",
        )
    elif alternative is not None and alternative.finding == "distinct" and source is not None:
        differentiation = distinct_differentiation(alternative.product, alternative.note, source)
    scores = {
        Dimension.DEMAND: score_demand_pain(idea.problem, evidence),
        Dimension.COMPETITION: score_competition(idea, evidence),
        Dimension.FEASIBILITY: score_feasibility(
            idea, run.profile.available_hours, evidence, provisional_estimate=provisional_estimate,
        ),
        Dimension.RISK: score_risk(idea, evidence),
        Dimension.LEARNING: score_learning(idea, run.profile.goal, evidence),
    }
    if differentiation is not None:
        scores[Dimension.DIFFERENTIATION] = differentiation
    for dimension in Dimension:
        if dimension not in scores:
            scores[dimension] = DimensionScore(
                dimension=dimension,
                score=None,
                confidence=0,
                evidence_ids=[],
                reason="This dimension is waiting for its evidence scorer.",
                rubric_version="unscored@v1",
                model="unscored",
            )
    return VerdictRequest(
        run_id=str(run.run_id),
        idea_id=str(idea.idea_id),
        version=idea.version,
        profile=run.profile,
        facts=GateFacts(
            estimated_hours=idea.estimated_hours,
            risk_blocker=risk.note if risk is not None and risk.status == "blocker" else None,
            duplicate_product=overlap.product if overlap is not None else None,
            risk_assessed=risk is not None,
            duplicate_assessed=source is not None,
        ),
        evidence=evidence,
        rubric_set_version="idea-validation@v1",
        scores=[scores[dimension] for dimension in Dimension],
    )


def create_app(
    verdict_url: str,
    transport: httpx.AsyncBaseTransport | None = None,
    *,
    profile_url: str = "http://127.0.0.1:8003",
    profile_transport: httpx.AsyncBaseTransport | None = None,
    knowledge_url: str = "http://127.0.0.1:8004",
    knowledge_transport: httpx.AsyncBaseTransport | None = None,
    scorer_url: str | None = None,
    scorer_transport: httpx.AsyncBaseTransport | None = None,
    scoring_budget: ScoringBudget | None = None,
    niches_url: str = "http://127.0.0.1:8006",
    niches_transport: httpx.AsyncBaseTransport | None = None,
    ideation_url: str = "http://127.0.0.1:8007",
    ideation_transport: httpx.AsyncBaseTransport | None = None,
    critic_url: str = "http://127.0.0.1:8008",
    critic_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    api = FastAPI(title="Idea Orchestrator")
    telemetry = Telemetry()
    budget = (scoring_budget or ScoringBudget(max_calls=6)) if scorer_url else ScoringBudget(max_calls=0)

    @api.get("/scoring-budget")
    async def get_scoring_budget() -> ScoringBudget:
        return budget

    @api.get("/metrics", response_class=PlainTextResponse)
    async def metrics() -> str:
        return telemetry.prometheus()

    example = VerdictRequest.model_validate_json(EXAMPLE_PATH.read_bytes())

    async def discover_events(request: DiscoverRequest) -> AsyncGenerator[DiscoverEvent, None]:
        query = NicheQuery(niche=request.niche)
        trace_id = uuid4()
        try:
            yield DiscoverProgress(stage=DiscoverStage.EVIDENCE)
            with telemetry.step(trace_id, "discover", DiscoverStage.EVIDENCE.value):
                async with httpx.AsyncClient(
                    base_url=niches_url, timeout=4, trust_env=False, transport=niches_transport
                ) as client:
                    response = await client.post("/niches", json=query.model_dump(mode="json"))
                    report = NicheReport.model_validate_json(response.raise_for_status().content)

            yield DiscoverProgress(stage=DiscoverStage.IDEATION)
            with telemetry.step(trace_id, "discover", DiscoverStage.IDEATION.value):
                ideas = IdeationRequest(
                    profile=request.profile,
                    niches=[NicheSignals(niche=niche.niche, gap_signals=niche.gap_signals) for niche in report.niches],
                )
                async with httpx.AsyncClient(
                    base_url=ideation_url, timeout=2, trust_env=False, transport=ideation_transport
                ) as client:
                    response = await client.post("/propose", json=ideas.model_dump(mode="json"))
                    proposals = DiscoverResult.model_validate_json(response.raise_for_status().content)
            if not proposals.candidates:
                yield DiscoverComplete(result=RankedDiscoverResult(
                    profile=request.profile, candidates=[], reason=proposals.reason,
                ))
                return

            yield DiscoverProgress(stage=DiscoverStage.CRITIQUE)
            with telemetry.step(trace_id, "discover", DiscoverStage.CRITIQUE.value):
                critique = CritiqueRequest(
                    proposals=proposals,
                    niche_evidence={
                        niche.niche: [*(signal.evidence for signal in niche.gap_signals), *niche.evidence]
                        for niche in report.niches
                    },
                )
                async with httpx.AsyncClient(
                    base_url=critic_url, timeout=2, trust_env=False, transport=critic_transport
                ) as client:
                    response = await client.post("/check", json=critique.model_dump(mode="json"))
                    reviewed = DiscoverResult.model_validate_json(response.raise_for_status().content)

            previews = []
            if reviewed.candidates:
                yield DiscoverProgress(stage=DiscoverStage.VALIDATION)
                with telemetry.step(trace_id, "discover", DiscoverStage.VALIDATION.value):
                    previews = await asyncio.gather(
                        *(preview_candidate(candidate, request.profile) for candidate in reviewed.candidates)
                    )
            yield DiscoverComplete(result=RankedDiscoverResult(
                profile=request.profile,
                candidates=rank_candidates(list(zip(reviewed.candidates, previews, strict=True))),
                rejected=reviewed.rejected,
                reason=reviewed.reason,
            ))
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Discovery failed (%s)", type(exc).__name__)
            yield DiscoverFailed()

    @api.post("/discover")
    async def discover(request: DiscoverRequest) -> RankedDiscoverResult:
        async with aclosing(discover_events(request)) as events:
            async for event in events:
                if isinstance(event, DiscoverComplete):
                    return event.result
                if isinstance(event, DiscoverFailed):
                    break
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, DISCOVER_UNAVAILABLE)

    @api.post("/discover/events", response_class=StreamingResponse)
    async def stream_discovery(request: DiscoverRequest) -> StreamingResponse:
        async def frames() -> AsyncIterator[str]:
            async with aclosing(discover_events(request)) as events:
                async for event in events:
                    yield discover_event_frame(event)

        return StreamingResponse(frames(), media_type=DISCOVER_EVENT_TYPE, headers={"Cache-Control": "no-store"})

    async def load_idea(reference: IdeaVersionRef, owner: UUID | None) -> IdeaVersion:
        if owner is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in to validate your own ideas.")
        try:
            async with httpx.AsyncClient(
                base_url=profile_url, timeout=2, trust_env=False, transport=profile_transport
            ) as client:
                response = await client.get(
                    f"/ideas/{reference.idea_id}/versions/{reference.version}",
                    headers={"X-Run-Owner": str(owner)},
                )
                response.raise_for_status()
                version = IdeaVersion.model_validate_json(response.content)
                if (version.idea_id, version.version) != (reference.idea_id, reference.version):
                    raise ValueError("Idea storage returned an unexpected version.")
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "Idea version was not found.") from exc
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Could not load this idea version.") from exc
        except (httpx.RequestError, ValueError) as exc:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Could not load this idea version.") from exc
        return version

    async def search_evidence(idea: IdeaVersion) -> list[Evidence]:
        query = SearchQuery(query=f"{idea.title} {idea.problem} {idea.target_users}")
        async with httpx.AsyncClient(
            base_url=knowledge_url, timeout=4, trust_env=False, transport=knowledge_transport
        ) as client:
            response = await client.post("/search", json=query.model_dump(mode="json"))
            response.raise_for_status()
            return EVIDENCE_SCHEMA.validate_json(response.content)

    async def judge(request: ScoreRequest) -> ModelJudgment | None:
        if scorer_url is None:
            return None
        async with httpx.AsyncClient(
            base_url=scorer_url, timeout=18, trust_env=False, transport=scorer_transport
        ) as client:
            response = await client.post("/score", json=request.model_dump(mode="json"))
            response.raise_for_status()
            return ModelJudgment.model_validate_json(response.content)

    async def store_run(method: str, path: str, run: ValidationRun, owner: UUID | None) -> None:
        headers = {"X-Run-Owner": str(owner)} if owner is not None else {}
        async with httpx.AsyncClient(
            base_url=profile_url, timeout=2, trust_env=False, transport=profile_transport
        ) as client:
            for attempt in range(2):
                try:
                    response = await client.request(method, path, json=run.model_dump(mode="json"), headers=headers)
                    response.raise_for_status()
                except httpx.RequestError:
                    if attempt == 1:
                        raise
                else:
                    if method == "POST" and RunAccepted.model_validate_json(response.content).run_id != run.run_id:
                        raise ValueError("Run storage returned an unexpected run ID")
                    return

    async def request_verdict(request: VerdictRequest) -> VerdictCard:
        async with httpx.AsyncClient(
            base_url=verdict_url, timeout=5, trust_env=False, transport=transport
        ) as client:
            response = await client.post("/verdict", json=request.model_dump(mode="json"))
            card = VerdictCard.model_validate_json(response.raise_for_status().content)
        if (card.run_id, card.idea_id, card.version) != (request.run_id, request.idea_id, request.version):
            raise ValueError("Verdict response does not match the current run")
        return card

    async def preview_candidate(candidate: IdeaCandidate, profile: Profile) -> VerdictCard:
        # Draft previews use a transient identity and leave student assessments pending.
        draft = candidate.draft.model_dump(exclude={"risk_review", "alternative_review", "whatif"})
        idea = IdeaVersion(**draft, idea_id=uuid4(), version=1, created_at=datetime.now(UTC))
        evidence = await search_evidence(idea)
        run = ActiveRun(run_id=uuid4(), profile=profile)
        return await request_verdict(original_idea_request(run, idea, evidence, provisional_estimate=True))

    async def decide(
        run: ActiveRun, request: VerdictRequest, replay_inputs: ValidationReplay | None = None,
    ) -> TerminalRun:
        try:
            with telemetry.step(run.run_id, "validate", "verdict"):
                card = await request_verdict(request)
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Verdict evaluation failed for run %s (%s)", run.run_id, type(exc).__name__)
            return FailedRun(
                run_id=run.run_id,
                profile=run.profile,
                idea=run.idea,
                challenged_run=run.challenged_run,
                error="The Verdict Engine could not complete this run.",
            )
        return CompletedRun(
            run_id=run.run_id, profile=run.profile, idea=run.idea, challenged_run=run.challenged_run,
            verdict=card, verdict_input=request, replay_inputs=replay_inputs,
        )

    async def evaluate(run: ActiveRun, version: IdeaVersion | None, approve_hosted: bool) -> TerminalRun:
        replay_inputs = None
        if version is None:
            request = example.model_copy(update={"profile": run.profile, "run_id": str(run.run_id)})
        else:
            try:
                with telemetry.step(run.run_id, "validate", "evidence"):
                    evidence = await search_evidence(version)
                request = original_idea_request(run, version, evidence)
                replay_inputs = ValidationReplay(idea=version)
                if approve_hosted and budget.max_calls:
                    judgments: dict[Dimension, ModelJudgment | None] = {}

                    async def recorded_judge(score_request: ScoreRequest) -> ModelJudgment | None:
                        result = None
                        try:
                            result = await judge(score_request)
                            return result
                        finally:
                            judgments[score_request.dimension] = result

                    with telemetry.step(run.run_id, "validate", "hosted_scoring"):
                        request = await assist_scores(request, version, evidence, recorded_judge, max_calls=budget.max_calls)
                    replay_inputs.hosted_judgments = judgments
            except (httpx.HTTPError, ValueError) as exc:
                logger.warning("Evidence search failed for run %s (%s)", run.run_id, type(exc).__name__)
                return FailedRun(
                    run_id=run.run_id,
                    profile=run.profile,
                    idea=run.idea,
                    error="The evidence search service could not complete this run.",
                )
        return await decide(run, request, replay_inputs)

    async def validate(run: ActiveRun, owner: UUID | None, version: IdeaVersion | None, approve_hosted: bool) -> None:
        result = await evaluate(run, version, approve_hosted)
        try:
            await store_run("PUT", f"/runs/{run.run_id}", result, owner)
        except httpx.HTTPError as exc:
            logger.warning("Could not store the result for run %s (%s)", run.run_id, type(exc).__name__)

    @api.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "alive"}

    @api.get("/ready")
    async def ready() -> Readiness:
        async def check_service(url: str, service_transport: httpx.AsyncBaseTransport | None) -> None:
            async with httpx.AsyncClient(
                base_url=url, timeout=2, trust_env=False, transport=service_transport
            ) as client:
                response = await client.get("/ready")
                response.raise_for_status()

        try:
            await asyncio.gather(
                check_service(verdict_url, transport),
                check_service(profile_url, profile_transport),
                check_service(knowledge_url, knowledge_transport),
            )
        except httpx.HTTPError as exc:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Validation is temporarily unavailable.") from exc
        return Readiness()

    @api.get("/example")
    async def get_example() -> ExampleIdea:
        return ExampleIdea(
            title="Campus Study Spot Finder",
            description="Help students find a free study room and see when its availability was last confirmed.",
            estimated_hours=example.facts.estimated_hours,
            default_profile=example.profile,
        )

    def run_idea(version: IdeaVersion) -> RunIdea:
        return RunIdea(
            idea_id=version.idea_id,
            version=version.version,
            title=version.title,
            estimated_hours=version.estimated_hours,
            risk_review=version.risk_review,
            alternative_review=version.alternative_review,
            whatif=version.whatif,
        )

    async def launch(
        profile: Profile, version: IdeaVersion | None, owner: UUID | None, background: BackgroundTasks,
        *, approve_hosted: bool = False,
    ) -> RunAccepted:
        run = ActiveRun(
            run_id=uuid4(), profile=profile, idea=run_idea(version) if version is not None else None
        )
        try:
            await store_run("POST", "/runs", run, owner)
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Could not start a validation run.") from exc
        background.add_task(validate, run, owner, version, approve_hosted)
        return RunAccepted(run_id=run.run_id)

    @api.post("/validate", status_code=status.HTTP_202_ACCEPTED)
    async def start_run(
        submission: ValidationRequest, background: BackgroundTasks, x_run_owner: RunOwner = None
    ) -> RunAccepted:
        version = await load_idea(submission.idea, x_run_owner) if submission.idea is not None else None
        profile = Profile(goal=submission.goal, available_hours=submission.available_hours)
        return await launch(profile, version, x_run_owner, background, approve_hosted=submission.approve_hosted_scoring)

    async def load_run(run_id: UUID, owner: UUID) -> ValidationRun:
        try:
            async with httpx.AsyncClient(
                base_url=profile_url, timeout=2, trust_env=False, transport=profile_transport
            ) as client:
                response = await client.get(f"/runs/{run_id}", headers={"X-Run-Owner": str(owner)})
                response.raise_for_status()
                return RUN_SCHEMA.validate_json(response.content)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "Validation run was not found.") from exc
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Could not load this run.") from exc
        except (httpx.RequestError, ValueError) as exc:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Could not load this run.") from exc

    @api.post("/ideas/{idea_id}/whatif", status_code=status.HTTP_201_CREATED)
    async def apply_whatif(
        idea_id: UUID, body: WhatIfApply, background: BackgroundTasks, x_run_owner: RunOwner = None
    ) -> WhatIfApplied:
        if x_run_owner is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in to apply a change.")
        saved = await load_run(body.run_id, x_run_owner)
        if not isinstance(saved, CompletedRun) or saved.idea is None or (
            saved.idea.idea_id, saved.idea.version
        ) != (idea_id, body.expected_version):
            raise HTTPException(
                status.HTTP_409_CONFLICT, "Apply a change from a completed run of the version you are editing."
            )
        changes = saved.verdict.what_would_make_go.changes
        if body.change_index >= len(changes):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "That proposed change does not exist.")
        change = changes[body.change_index]
        current = await load_idea(IdeaVersionRef(idea_id=idea_id, version=body.expected_version), x_run_owner)
        scope = ("title", "problem", "target_users", "build_tasks", "risk_review", "alternative_review")
        if all(getattr(current, field) == getattr(body, field) for field in scope):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Change the idea so it addresses the proposal, then apply it."
            )
        origin = WhatIfOrigin(
            run_id=body.run_id, from_version=body.expected_version, dimension=change.dimension, change=change.change,
            projected_score=change.new_score, projected_verdict=change.new_verdict,
        )
        edit = body.model_dump(mode="json", exclude={"run_id", "change_index", "whatif"})
        try:
            async with httpx.AsyncClient(
                base_url=profile_url, timeout=2, trust_env=False, transport=profile_transport
            ) as client:
                response = await client.post(
                    f"/ideas/{idea_id}/versions",
                    json=edit | {"whatif": origin.model_dump(mode="json")},
                    headers={"X-Run-Owner": str(x_run_owner)},
                )
                response.raise_for_status()
                version = IdeaVersion.model_validate_json(response.content)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (404, 409):
                raise HTTPException(exc.response.status_code, "Reload the latest version before editing.") from exc
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Could not save the new version.") from exc
        except (httpx.RequestError, ValueError) as exc:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Could not save the new version.") from exc
        started = await launch(saved.profile, version, x_run_owner, background)
        return WhatIfApplied(idea=version, run_id=started.run_id)

    @api.post("/runs/{run_id}/challenge")
    async def challenge_run(run_id: UUID, body: ChallengeRequest, x_run_owner: RunOwner = None) -> ChallengeOutcome:
        if x_run_owner is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in to challenge a score.")
        saved = await load_run(run_id, x_run_owner)
        if not isinstance(saved, CompletedRun) or saved.idea is None:
            raise HTTPException(status.HTTP_409_CONFLICT, "Only a completed run of your own idea can be challenged.")

        version = await load_idea(saved.idea, x_run_owner)
        card = saved.verdict
        objection = challenge(body.dimension, version, saved.profile, card.scores, card.evidence, card.challenges)
        if objection is None:
            return ChallengeOutcome(message="There was nothing new to challenge for this score. It stands.")
        if not objection.supported:
            return ChallengeOutcome(objection=objection, message=objection.critic_note or "The score stands.")

        rerun = ActiveRun(run_id=uuid4(), profile=saved.profile, idea=saved.idea, challenged_run=saved.run_id)
        request = original_idea_request(rerun, version, card.evidence).model_copy(update={
            "scores": card.scores, "objections": [*card.challenges, objection],
        })
        try:
            await store_run("POST", "/runs", rerun, x_run_owner)
            result = await decide(rerun, request)
            await store_run("PUT", f"/runs/{rerun.run_id}", result, x_run_owner)
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Could not save the challenge result.") from exc
        return ChallengeOutcome(
            objection=objection, run_id=rerun.run_id,
            message="The critic accepted the objection. The re-scored verdict is saved as a new run.",
        )

    return api


app = create_app(
    os.environ.get("VERDICT_URL", "http://127.0.0.1:8002"),
    profile_url=os.environ.get("PROFILE_URL", "http://127.0.0.1:8003"),
    knowledge_url=os.environ.get("KNOWLEDGE_URL", "http://127.0.0.1:8004"),
    scorer_url=os.environ.get("SCORER_URL") or None,
    scoring_budget=ScoringBudget(
        max_calls=int(os.environ.get("SCORER_MAX_CALLS", "6")),
        estimated_usd=float(estimate) if (estimate := os.environ.get("SCORER_ESTIMATED_USD")) else None,
    ),
    niches_url=os.environ.get("NICHES_URL", "http://127.0.0.1:8006"),
    ideation_url=os.environ.get("IDEATION_URL", "http://127.0.0.1:8007"),
    critic_url=os.environ.get("CRITIC_URL", "http://127.0.0.1:8008"),
)
