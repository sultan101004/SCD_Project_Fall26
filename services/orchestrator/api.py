import asyncio
import logging
import os
import re
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from contextlib import aclosing, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID, uuid4

import httpx
from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, status
from fastapi.responses import PlainTextResponse, StreamingResponse
from pydantic import TypeAdapter

from services.discover_contracts import (
    DISCOVER_EVENT_TYPE,
    DISCOVER_UNAVAILABLE,
    CritiqueRequest,
    DebateRound,
    DeepSearchStatus,
    DiscoverAgentUpdate,
    DiscoverComplete,
    DiscoverEvent,
    DiscoverFailed,
    DiscoverProgress,
    DiscoverRequest,
    DiscoverResult,
    DiscoverStage,
    DiscoverToolUpdate,
    DiscoveryToolCall,
    IdeaCandidate,
    IdeationRequest,
    NicheSignals,
    RankedDiscoverResult,
    discover_event_frame,
)
from services.evidence_contracts import EvidenceCard, SearchQuery
from services.niche_contracts import (
    NicheId,
    NicheQuery,
    NicheReport,
    TopicMatches,
    TopicMatchesQuery,
)
from services.orchestrator.assist import assist_scores
from services.orchestrator.challenge import challenge
from services.orchestrator.debate import APPROVED_ROUNDS, STANDARD_ROUNDS, debate
from services.orchestrator.demand import score_demand_pain
from services.orchestrator.learning import score_learning
from services.orchestrator.market import (
    distinct_differentiation,
    score_competition,
    score_feasibility,
)
from services.orchestrator.ranking import rank_candidates
from services.orchestrator.risk import score_risk
from services.orchestrator.roles import SCORING_ROLES, ScoringRole
from services.orchestrator.telemetry import Telemetry
from services.orchestrator.workflow import DiscoverWorkflow, repeatable_post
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
    ValidationActivity,
    ValidationReplay,
    ValidationRequest,
    ValidationRun,
    WhatIfApplied,
    WhatIfApply,
    WhatIfOrigin,
    WorkflowTrace,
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


def score_functions(
    run: ActiveRun, idea: IdeaVersion, evidence: list[Evidence], *, provisional_estimate: bool = False,
) -> dict[Dimension, Callable[[], DimensionScore]]:
    return {
        Dimension.DEMAND: lambda: score_demand_pain(idea.problem, evidence),
        Dimension.COMPETITION: lambda: score_competition(idea, evidence),
        Dimension.DIFFERENTIATION: lambda: score_differentiation(idea, evidence),
        Dimension.FEASIBILITY: lambda: score_feasibility(
            idea, run.profile.available_hours, evidence, provisional_estimate=provisional_estimate,
        ),
        Dimension.RISK: lambda: score_risk(idea, evidence),
        Dimension.LEARNING: lambda: score_learning(idea, run.profile.goal, evidence),
    }


def affected_scoring(previous: IdeaVersion, current: IdeaVersion) -> set[Dimension]:
    # Only called after verifying identical profile and retrieval inputs. Retain dependencies
    # conservatively: task names are part of both competition and learning's idea text.
    affected: set[Dimension] = set()
    if previous.build_tasks != current.build_tasks:
        affected.add(Dimension.FEASIBILITY)
        if [task.name for task in previous.build_tasks] != [task.name for task in current.build_tasks]:
            affected.update((Dimension.COMPETITION, Dimension.LEARNING, Dimension.RISK))
    if previous.risk_review != current.risk_review:
        affected.add(Dimension.RISK)
    if previous.alternative_review != current.alternative_review:
        affected.add(Dimension.DIFFERENTIATION)
    return affected


def reusable_validation(previous: CompletedRun | None, run: ActiveRun, idea: IdeaVersion) -> bool:
    if previous is None or previous.replay_inputs is None or previous.verdict_input is None:
        return False
    if previous.profile != run.profile or previous.challenged_run or previous.replay_inputs.hosted_judgments:
        return False
    old = previous.replay_inputs.idea
    return all(getattr(old, field) == getattr(idea, field) for field in ("title", "problem", "target_users"))


def alternative_evidence(idea: IdeaVersion, evidence: list[Evidence]) -> Evidence | None:
    alternative = idea.alternative_review
    return next((item for item in evidence if alternative is not None and item.url == alternative.source_url), None)


def score_differentiation(idea: IdeaVersion, evidence: list[Evidence]) -> DimensionScore:
    alternative = idea.alternative_review
    source = alternative_evidence(idea, evidence)
    if alternative is None or source is None:
        return unscored_dimension(Dimension.DIFFERENTIATION)
    if alternative.finding == "distinct":
        return distinct_differentiation(alternative.product, alternative.note, source)
    return DimensionScore(
        dimension=Dimension.DIFFERENTIATION,
        score=3 if alternative.finding == "overlap_with_gap" else 2,
        confidence=0,
        evidence_ids=[source.evidence_id],
        reason=f"Your comparison with {alternative.product} · {alternative.note}",
        rubric_version="alternative-comparison@v1",
        model="student-review",
    )


def unscored_dimension(dimension: Dimension) -> DimensionScore:
    return DimensionScore(
        dimension=dimension, score=None, confidence=0, evidence_ids=[],
        reason="This dimension is waiting for its evidence scorer.",
        rubric_version="unscored@v1", model="unscored",
    )


def original_idea_request(
    run: ActiveRun, idea: IdeaVersion, evidence: list[Evidence], *, provisional_estimate: bool = False,
    computed: dict[Dimension, DimensionScore] | None = None,
) -> VerdictRequest:
    risk = idea.risk_review
    alternative = idea.alternative_review
    source = alternative_evidence(idea, evidence)
    overlap = alternative if alternative is not None and alternative.finding != "distinct" else None
    scores = (
        {dimension: score() for dimension, score in score_functions(
            run, idea, evidence, provisional_estimate=provisional_estimate,
        ).items()}
        if computed is None else dict(computed)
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
        scores=[scores.get(dimension) or unscored_dimension(dimension) for dimension in Dimension],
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

    def record_debate_round(trace_id: UUID, result: DebateRound) -> None:
        telemetry.record(trace_id, "discover", "debate_round", "completed", details=result.model_dump(mode="json"))

    def discover_tool_calls(trace_id: UUID) -> list[DiscoveryToolCall]:
        return [
            DiscoveryToolCall.model_validate({
                **event["details"], "status": event["status"], "duration_ms": event["duration_ms"],
            })
            for event in telemetry.trace(trace_id)
            if event["stage"] == "tool_call" and event["status"] != "started"
        ]

    async def look_for_more(
        run_id: UUID, report: NicheReport, candidates: list[IdeaCandidate],
    ) -> tuple[dict[NicheId, list[EvidenceCard]], int]:
        # Zero additional calls before approval, and no more than two local corpus queries after it.
        by_niche = {candidate.niche: candidate for candidate in reversed(candidates)}
        shortlist = [
            (candidate, phrases) for candidate in by_niche.values()
            if (phrases := list(dict.fromkeys(re.findall(r"[a-z][a-z0-9-]{3,}", candidate.draft.title.lower())))[:4])
        ][:2]

        async def one(phrases: list[str]) -> list[EvidenceCard]:
            query = TopicMatchesQuery(phrases=phrases, start_month=report.start_month, until_month=report.until_month)
            try:
                with telemetry.tool(run_id, "discover", "knowledge", "approved_topic_match"):
                    async with httpx.AsyncClient(
                        base_url=knowledge_url, timeout=4, trust_env=False, transport=knowledge_transport,
                    ) as client:
                        response = await client.post("/topic-matches", json=query.model_dump(mode="json"))
                        return TopicMatches.model_validate_json(response.raise_for_status().content).cards
            except (httpx.HTTPError, ValueError):
                # Optional enrichment must not turn an evidence-backed baseline into a failed run.
                return []

        results = await asyncio.gather(*(one(phrases) for _, phrases in shortlist))
        return dict(zip((candidate.niche for candidate, _ in shortlist), results, strict=True)), len(shortlist)

    async def discover_events(request: DiscoverRequest, trace_id: UUID) -> AsyncGenerator[DiscoverEvent, None]:
        query = NicheQuery(niche=request.niche)
        workflow = DiscoverWorkflow()

        def retrying(service: str) -> None:
            telemetry.record(trace_id, "discover", "connection_retry", "retrying", details={"service": service})

        try:
            workflow.advance(DiscoverStage.EVIDENCE)
            yield DiscoverProgress(stage=DiscoverStage.EVIDENCE)
            with (
                telemetry.step(trace_id, "discover", DiscoverStage.EVIDENCE.value),
                telemetry.tool(trace_id, "discover", "gap_analyst", "find_niches"),
            ):
                async with httpx.AsyncClient(
                    base_url=niches_url, timeout=4, trust_env=False, transport=niches_transport
                ) as client:
                    response = await repeatable_post(
                        client, "/niches", query.model_dump(mode="json"), lambda: retrying("gap_analyst"),
                    )
                    report = NicheReport.model_validate_json(response.raise_for_status().content)

            workflow.advance(DiscoverStage.IDEATION)
            yield DiscoverProgress(stage=DiscoverStage.IDEATION)
            with telemetry.step(trace_id, "discover", DiscoverStage.IDEATION.value):
                ideas = IdeationRequest(
                    profile=request.profile,
                    niches=[NicheSignals(niche=niche.niche, gap_signals=niche.gap_signals) for niche in report.niches],
                )
                with telemetry.tool(trace_id, "discover", "ideator", "propose"):
                    async with httpx.AsyncClient(
                        base_url=ideation_url, timeout=2, trust_env=False, transport=ideation_transport
                    ) as client:
                        response = await repeatable_post(
                            client, "/propose", ideas.model_dump(mode="json"), lambda: retrying("ideator"),
                        )
                        proposals = DiscoverResult.model_validate_json(response.raise_for_status().content)
            if not proposals.candidates:
                workflow.complete()
                yield DiscoverComplete(result=RankedDiscoverResult(
                    trace_id=trace_id, profile=request.profile, candidates=[], reason=proposals.reason,
                    tool_calls=discover_tool_calls(trace_id),
                ))
                return

            workflow.advance(DiscoverStage.CRITIQUE)
            yield DiscoverProgress(stage=DiscoverStage.CRITIQUE)
            with telemetry.step(trace_id, "discover", DiscoverStage.CRITIQUE.value):
                async def review(critique: CritiqueRequest) -> DiscoverResult:
                    with telemetry.tool(trace_id, "discover", "skeptic_critic", "check_overlap"):
                        async with httpx.AsyncClient(
                            base_url=critic_url, timeout=2, trust_env=False, transport=critic_transport
                        ) as client:
                            response = await repeatable_post(
                                client, "/check", critique.model_dump(mode="json"), lambda: retrying("skeptic_critic"),
                            )
                            return DiscoverResult.model_validate_json(response.raise_for_status().content)

                pool = {
                    niche.niche: list({card.evidence_id: card for card in [
                        *(signal.evidence for signal in niche.gap_signals), *niche.evidence,
                    ]}.values())[:6]
                    for niche in report.niches
                }
                deep_lookups = 0
                if request.approve_deep_search:
                    extra, deep_lookups = await look_for_more(trace_id, report, proposals.candidates)
                    for niche_name, cards in extra.items():
                        existing = pool.get(niche_name, [])
                        used = {item.evidence_id for item in existing}
                        pool[niche_name] = [*existing, *(card for card in cards if card.evidence_id not in used)][:9]
                reviewed, rounds = await debate(
                    proposals, ideas.niches, pool, review,
                    max_rounds=APPROVED_ROUNDS if request.approve_deep_search else STANDARD_ROUNDS,
                )
                for debate_round in rounds:
                    record_debate_round(trace_id, debate_round)

            previews = []
            if reviewed.candidates:
                workflow.advance(DiscoverStage.VALIDATION)
                yield DiscoverProgress(stage=DiscoverStage.VALIDATION)
                with telemetry.step(trace_id, "discover", DiscoverStage.VALIDATION.value):
                    previews = await asyncio.gather(
                        *(preview_candidate(candidate, request.profile, trace_id) for candidate in reviewed.candidates)
                    )
            workflow.complete()
            yield DiscoverComplete(result=RankedDiscoverResult(
                trace_id=trace_id,
                debate=rounds,
                deep_search=DeepSearchStatus(
                    approval_required=not request.approve_deep_search and bool(reviewed.candidates),
                    approved=request.approve_deep_search,
                    lookups_used=deep_lookups,
                    lookup_limit=2 if request.approve_deep_search else 0,
                ),
                tool_calls=discover_tool_calls(trace_id),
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
        async with aclosing(discover_events(request, uuid4())) as events:
            async for event in events:
                if isinstance(event, DiscoverComplete):
                    return event.result
                if isinstance(event, DiscoverFailed):
                    break
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, DISCOVER_UNAVAILABLE)

    @api.post("/discover/events", response_class=StreamingResponse)
    async def stream_discovery(request: DiscoverRequest) -> StreamingResponse:
        async def frames() -> AsyncIterator[str]:
            trace_id = uuid4()
            queue: asyncio.Queue[DiscoverEvent | None] = asyncio.Queue()

            def on_activity(event: dict[str, Any]) -> None:
                stage = event["stage"]
                if stage == "tool_call":
                    queue.put_nowait(DiscoverToolUpdate(tool_call=DiscoveryToolCall.model_validate({
                        **event["details"], "status": event["status"], "duration_ms": event["duration_ms"],
                    })))
                elif stage in DiscoverStage or stage.startswith("score_"):
                    queue.put_nowait(DiscoverAgentUpdate(stage=stage, status=event["status"]))

            async def produce() -> None:
                try:
                    with telemetry.observe(trace_id, on_activity):
                        async with aclosing(discover_events(request, trace_id)) as events:
                            async for event in events:
                                queue.put_nowait(event)
                finally:
                    queue.put_nowait(None)

            producer = asyncio.create_task(produce())
            try:
                while (event := await queue.get()) is not None:
                    yield discover_event_frame(event)
            finally:
                if not producer.done():
                    producer.cancel()
                with suppress(asyncio.CancelledError):
                    await producer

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

    async def judge(request: ScoreRequest, run_id: UUID) -> ModelJudgment | None:
        if scorer_url is None:
            return None
        with telemetry.tool(run_id, "validate", "scorer", "judge_dimension", dimension=request.dimension.value):
            async with httpx.AsyncClient(
                base_url=scorer_url, timeout=httpx.Timeout(55, connect=2), trust_env=False, transport=scorer_transport
            ) as client:
                response = await client.post("/score", json=request.model_dump(mode="json"))

                def usage(name: str) -> int | None:
                    value = response.headers.get(name)
                    return int(value) if value is not None and value.isascii() and value.isdigit() and len(value) < 10 else None

                input_tokens = usage("X-Input-Tokens")
                output_tokens = usage("X-Output-Tokens")
                token_usage_complete = None
                if input_tokens is not None and output_tokens is not None:
                    token_usage_complete = response.headers.get("X-Token-Usage-Complete") != "0"
                cost = response.headers.get("X-Cost-USD", "")
                cost_usd = float(cost) if re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,9})?", cost) else None
                if response.is_success or any(value is not None for value in (input_tokens, output_tokens, cost_usd)):
                    telemetry.record(run_id, "validate", "scorer_usage", "completed", details={
                        "dimension": request.dimension.value, "input_tokens": input_tokens,
                        "output_tokens": output_tokens, "token_usage_complete": token_usage_complete,
                        "cost_usd": cost_usd,
                    })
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

    def local_trace(run_id: UUID, *, include_started: bool = False) -> WorkflowTrace | None:
        events = [
            event for event in telemetry.trace(run_id) if include_started or event["status"] != "started"
        ]
        return WorkflowTrace.model_validate({"run_id": run_id, "events": events}) if events else None

    async def persist_trace(run_id: UUID, owner: UUID | None) -> None:
        if owner is None:
            return
        try:
            trace = local_trace(run_id)
            if trace is None:
                return
            async with httpx.AsyncClient(
                base_url=profile_url, timeout=2, trust_env=False, transport=profile_transport,
            ) as client:
                for attempt in range(2):
                    try:
                        response = await client.put(
                            f"/runs/{run_id}/trace", headers={"X-Run-Owner": str(owner)},
                            json=trace.model_dump(mode="json", exclude_none=True),
                        )
                    except httpx.RequestError:
                        if attempt == 1:
                            raise
                    else:
                        response.raise_for_status()
                        break
        except (httpx.HTTPError, ValueError) as exc:
            # The stored verdict remains useful even when the diagnostic tool is unavailable.
            logger.warning("Could not persist validation trace (%s)", type(exc).__name__)

    async def request_verdict(request: VerdictRequest) -> VerdictCard:
        async with httpx.AsyncClient(
            base_url=verdict_url, timeout=5, trust_env=False, transport=transport
        ) as client:
            response = await client.post("/verdict", json=request.model_dump(mode="json"))
            card = VerdictCard.model_validate_json(response.raise_for_status().content)
        if (card.run_id, card.idea_id, card.version) != (request.run_id, request.idea_id, request.version):
            raise ValueError("Verdict response does not match the current run")
        return card

    async def score_parallel(
        run: ActiveRun, idea: IdeaVersion, evidence: list[Evidence], *, discovery_trace: UUID | None = None,
        previous: CompletedRun | None = None,
    ) -> VerdictRequest:
        provisional = discovery_trace is not None
        functions = score_functions(run, idea, evidence, provisional_estimate=provisional)
        scores: dict[Dimension, DimensionScore] = {}
        if previous is not None and previous.verdict_input is not None and previous.replay_inputs is not None:
            affected = affected_scoring(previous.replay_inputs.idea, idea)
            scores = {
                score.dimension: score for score in previous.verdict_input.scores
                if score.dimension in functions and score.dimension not in affected
            }

        cached = frozenset(scores)

        async def score_group(role: ScoringRole) -> list[DimensionScore]:
            if not role.needed(cached):
                return []
            with telemetry.step(
                discovery_trace or run.run_id, "discover" if discovery_trace else "validate", f"score_{role.name}",
            ):
                return await asyncio.to_thread(role.execute, functions, cached)

        results = await asyncio.gather(*(score_group(role) for role in SCORING_ROLES))
        scores.update({score.dimension: score for group in results for score in group})
        return original_idea_request(run, idea, evidence, provisional_estimate=provisional, computed=scores)

    async def preview_candidate(candidate: IdeaCandidate, profile: Profile, trace_id: UUID) -> VerdictCard:
        # Draft previews use a transient identity and leave student assessments pending.
        draft = candidate.draft.model_dump(exclude={"risk_review", "alternative_review", "whatif"})
        idea = IdeaVersion(**draft, idea_id=uuid4(), version=1, created_at=datetime.now(UTC))
        with telemetry.tool(trace_id, "discover", "knowledge", "search_preview_evidence"):
            evidence = await search_evidence(idea)
        gap = candidate.evidence.evidence
        if not any(item.evidence_id == gap.evidence_id or item.card_id == gap.card_id for item in evidence):
            # Pass the same genuine gap source into the validation scoring pipeline without
            # counting multiple occurrences of the same card as independent sources.
            evidence.insert(0, Evidence.model_validate(gap.model_dump(include=set(Evidence.model_fields))))
        run = ActiveRun(run_id=uuid4(), profile=profile)
        request = await score_parallel(run, idea, evidence, discovery_trace=trace_id)
        with telemetry.tool(trace_id, "discover", "verdict", "preview"):
            return await request_verdict(request)

    async def decide(
        run: ActiveRun, request: VerdictRequest, replay_inputs: ValidationReplay | None = None,
    ) -> TerminalRun:
        try:
            with (
                telemetry.step(run.run_id, "validate", "verdict"),
                telemetry.tool(run.run_id, "validate", "verdict", "decide"),
            ):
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

    async def evaluate(
        run: ActiveRun, version: IdeaVersion | None, approve_hosted: bool, previous: CompletedRun | None,
    ) -> TerminalRun:
        replay_inputs = None
        if version is None:
            request = example.model_copy(update={"profile": run.profile, "run_id": str(run.run_id)})
        else:
            try:
                reuse = (
                    previous if not approve_hosted and reusable_validation(previous, run, version) else None
                )
                if reuse is not None and reuse.verdict_input is not None:
                    evidence = reuse.verdict_input.evidence
                    telemetry.record(run.run_id, "validate", "evidence_reuse", "completed")
                else:
                    with (
                        telemetry.step(run.run_id, "validate", "evidence"),
                        telemetry.tool(run.run_id, "validate", "knowledge", "search_evidence"),
                    ):
                        evidence = await search_evidence(version)
                request = await score_parallel(run, version, evidence, previous=reuse)
                replay_inputs = ValidationReplay(idea=version)
                if approve_hosted and budget.max_calls:
                    judgments: dict[Dimension, ModelJudgment | None] = {}

                    async def recorded_judge(score_request: ScoreRequest) -> ModelJudgment | None:
                        result = None
                        try:
                            result = await judge(score_request, run.run_id)
                            if result is not None and not set(result.evidence_ids) <= {
                                item.evidence_id for item in score_request.evidence
                            }:
                                telemetry.record(run.run_id, "validate", "unsupported_claim", "blocked", details={
                                    "dimension": score_request.dimension.value,
                                })
                                result = None
                            return result
                        finally:
                            judgments[score_request.dimension] = result

                    with telemetry.step(run.run_id, "validate", "hosted_scoring"):
                        request = await assist_scores(request, version, evidence, recorded_judge, max_calls=budget.max_calls)
                    telemetry.record(run.run_id, "validate", "hosted_budget", "completed", details={
                        "call_limit": budget.max_calls, "calls": len(judgments),
                    })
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

    async def validate(
        run: ActiveRun, owner: UUID | None, version: IdeaVersion | None, approve_hosted: bool,
        previous: CompletedRun | None,
    ) -> None:
        result = await evaluate(run, version, approve_hosted, previous)
        try:
            await store_run("PUT", f"/runs/{run.run_id}", result, owner)
        except httpx.HTTPError as exc:
            logger.warning("Could not store the result for run %s (%s)", run.run_id, type(exc).__name__)
        else:
            await persist_trace(run.run_id, owner)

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
        *, approve_hosted: bool = False, previous: CompletedRun | None = None,
    ) -> RunAccepted:
        run = ActiveRun(
            run_id=uuid4(), profile=profile, idea=run_idea(version) if version is not None else None
        )
        try:
            await store_run("POST", "/runs", run, owner)
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Could not start a validation run.") from exc
        if version is not None and approve_hosted and budget.max_calls:
            telemetry.record(run.run_id, "validate", "hosted_budget", "started", details={
                "call_limit": budget.max_calls, "estimated_usd": budget.estimated_usd,
            })
        background.add_task(validate, run, owner, version, approve_hosted, previous)
        return RunAccepted(run_id=run.run_id)

    @api.post("/validate", status_code=status.HTTP_202_ACCEPTED)
    async def start_run(
        submission: ValidationRequest, background: BackgroundTasks, x_run_owner: RunOwner = None
    ) -> RunAccepted:
        version = await load_idea(submission.idea, x_run_owner) if submission.idea is not None else None
        profile = Profile(goal=submission.goal, available_hours=submission.available_hours)
        return await launch(profile, version, x_run_owner, background, approve_hosted=submission.approve_hosted_scoring)

    async def load_run(run_id: UUID, owner: UUID | None) -> ValidationRun:
        headers = {"X-Run-Owner": str(owner)} if owner is not None else {}
        try:
            async with httpx.AsyncClient(
                base_url=profile_url, timeout=2, trust_env=False, transport=profile_transport
            ) as client:
                response = await client.get(f"/runs/{run_id}", headers=headers)
                response.raise_for_status()
                return RUN_SCHEMA.validate_json(response.content)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "Validation run was not found.") from exc
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Could not load this run.") from exc
        except (httpx.RequestError, ValueError) as exc:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Could not load this run.") from exc

    async def stored_trace(run_id: UUID, owner: UUID) -> WorkflowTrace | None:
        try:
            async with httpx.AsyncClient(
                base_url=profile_url, timeout=2, trust_env=False, transport=profile_transport,
            ) as client:
                response = await client.get(f"/runs/{run_id}/trace", headers={"X-Run-Owner": str(owner)})
                if response.status_code != 404:
                    persisted = WorkflowTrace.model_validate_json(response.raise_for_status().content)
                    if persisted.run_id != run_id:
                        raise ValueError("Saved trace refers to a different validation run.")
                    return persisted
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Trace storage is unavailable.") from exc
        return None

    @api.get("/runs/{run_id}/activity")
    async def run_activity(run_id: UUID, x_run_owner: RunOwner = None) -> ValidationActivity:
        run = await load_run(run_id, x_run_owner)
        if run.run_id != run_id:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Run storage returned a different run.")
        trace = local_trace(run_id, include_started=True)
        if trace is None and x_run_owner is not None and not isinstance(run, ActiveRun):
            trace = await stored_trace(run_id, x_run_owner)
        return ValidationActivity(run=run, trace=trace)

    @api.get("/runs/{run_id}/trace", response_model_exclude_none=True)
    async def run_trace(run_id: UUID, x_run_owner: RunOwner = None) -> WorkflowTrace:
        if x_run_owner is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in to view your own run trace.")
        persisted = await stored_trace(run_id, x_run_owner)
        if persisted is not None:
            return persisted

        # Compatible with in-flight runs and staggered migrations; authenticate before using memory.
        owned = await load_run(run_id, x_run_owner)
        trace = local_trace(run_id) if owned.run_id == run_id else None
        if trace is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Validation trace was not found.")
        return trace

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
        started = await launch(saved.profile, version, x_run_owner, background, previous=saved)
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
            telemetry.record(rerun.run_id, "validate", "challenge_ruling", "completed", details={
                "service": "critic", "operation": "recheck_score", "dimension": body.dimension.value,
            })
            result = await decide(rerun, request)
            await store_run("PUT", f"/runs/{rerun.run_id}", result, x_run_owner)
            await persist_trace(rerun.run_id, x_run_owner)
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
