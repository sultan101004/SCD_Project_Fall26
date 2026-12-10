from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, Field, HttpUrl, model_validator

from services.verdict.contracts import (
    Confidence,
    Contract,
    Dimension,
    Hours,
    ModelJudgment,
    Objection,
    Percent,
    Profile,
    Stability,
    Verdict,
    VerdictCard,
    VerdictRequest,
)


class ExampleIdea(Contract):
    title: str
    description: str
    estimated_hours: Hours | None
    default_profile: Profile


VersionNumber = Annotated[int, Field(strict=True, ge=1, le=2_147_483_647)]


class BuildTask(Contract):
    name: Annotated[str, Field(min_length=1, max_length=120)]
    hours: Annotated[float, Field(strict=True, gt=0, le=100_000)]


class RiskReview(Contract):
    status: Literal["no_blocker", "blocker"]
    note: Annotated[str, Field(min_length=1, max_length=500)]


class AlternativeReview(Contract):
    finding: Literal["distinct", "overlap_no_gap", "overlap_with_gap"]
    product: Annotated[str, Field(min_length=1, max_length=120)]
    source_url: HttpUrl
    note: Annotated[str, Field(min_length=1, max_length=500)]


class WhatIfOrigin(Contract):
    """The proposed change from an earlier verdict that this version was written to test."""

    run_id: UUID
    from_version: VersionNumber
    dimension: Dimension
    change: Annotated[str, Field(max_length=500)]
    projected_score: Percent
    projected_verdict: Verdict


class IdeaDraft(Contract):
    title: Annotated[str, Field(min_length=1, max_length=120)]
    problem: Annotated[str, Field(min_length=1, max_length=1500)]
    target_users: Annotated[str, Field(min_length=1, max_length=300)]
    build_tasks: Annotated[list[BuildTask], Field(max_length=20)] = Field(default_factory=list)
    risk_review: RiskReview | None = None
    alternative_review: AlternativeReview | None = None
    whatif: WhatIfOrigin | None = None

    @property
    def estimated_hours(self) -> float | None:
        if not self.build_tasks:
            return None
        return float(sum(Decimal(str(task.hours)) for task in self.build_tasks))


class IdeaEdit(IdeaDraft):
    expected_version: VersionNumber


class IdeaVersionRef(Contract):
    idea_id: UUID
    version: VersionNumber


class IdeaVersion(IdeaDraft, IdeaVersionRef):
    created_at: datetime


class RunIdea(IdeaVersionRef):
    title: str
    estimated_hours: Hours | None = None
    risk_review: RiskReview | None = None
    alternative_review: AlternativeReview | None = None
    whatif: WhatIfOrigin | None = None


class WhatIfApply(IdeaEdit):
    run_id: UUID
    change_index: Annotated[int, Field(strict=True, ge=0, le=9)] = 0


class WhatIfApplied(Contract):
    idea: IdeaVersion
    run_id: UUID


class ValidationRequest(Profile):
    idea: IdeaVersionRef | None = None
    approve_hosted_scoring: bool = False


class ScoringBudget(Contract):
    max_calls: Annotated[int, Field(ge=0, le=6)]
    estimated_usd: Annotated[float, Field(ge=0, allow_inf_nan=False)] | None = None


class RunAccepted(Contract):
    run_id: UUID


class RunInputs(RunAccepted):
    profile: Profile
    idea: RunIdea | None = None
    challenged_run: UUID | None = None


class ActiveRun(RunInputs):
    status: Literal["running"] = "running"


class ValidationReplay(Contract):
    idea: IdeaVersion
    hosted_judgments: dict[Dimension, ModelJudgment | None] | None = None


class CompletedRun(RunInputs):
    status: Literal["completed"] = "completed"
    verdict: VerdictCard
    verdict_input: VerdictRequest | None = None
    replay_inputs: ValidationReplay | None = None


class FailedRun(RunInputs):
    status: Literal["failed"] = "failed"
    error: str


ValidationRun = Annotated[ActiveRun | CompletedRun | FailedRun, Field(discriminator="status")]
TerminalRun = Annotated[CompletedRun | FailedRun, Field(discriminator="status")]


TraceStage = Literal[
    "tool_call", "verdict", "evidence", "evidence_reuse", "score_demand_and_learning",
    "score_competition_and_differentiation", "score_feasibility", "score_risk", "hosted_scoring",
    "scorer_usage", "hosted_budget", "unsupported_claim", "challenge_ruling",
]
TraceStat = Annotated[int, Field(ge=0, le=1_000_000_000)]


class WorkflowTraceDetails(Contract):
    # Enumerated scalar metadata only. This deliberately cannot store questions, prompts,
    # source text, arbitrary labels, provider messages or any owner profile fields.
    service: Literal["knowledge", "scorer", "verdict", "critic"] | None = None
    operation: Literal["search_evidence", "judge_dimension", "decide", "recheck_score"] | None = None
    dimension: Dimension | None = None
    input_tokens: TraceStat | None = None
    output_tokens: TraceStat | None = None
    token_usage_complete: bool | None = None
    cost_usd: Annotated[float, Field(ge=0, allow_inf_nan=False)] | None = None
    call_limit: Annotated[int, Field(ge=0, le=6)] | None = None
    calls: Annotated[int, Field(ge=0, le=6)] | None = None
    estimated_usd: Annotated[float, Field(ge=0, allow_inf_nan=False)] | None = None


class WorkflowTraceEvent(RunAccepted):
    workflow: Literal["validate"]
    stage: TraceStage
    status: Literal["started", "completed", "failed", "blocked"]
    time: AwareDatetime
    duration_ms: Annotated[float, Field(ge=0, allow_inf_nan=False)] | None = None
    details: WorkflowTraceDetails | None = None


class WorkflowTrace(RunAccepted):
    events: Annotated[list[WorkflowTraceEvent], Field(min_length=1, max_length=64)]

    @model_validator(mode="after")
    def verify_run(self) -> Self:
        if any(event.run_id != self.run_id for event in self.events):
            raise ValueError("Every trace event must refer to this run.")
        return self


class ValidationActivity(Contract):
    run: ValidationRun
    trace: WorkflowTrace | None = None


class RunSummary(RunInputs):
    started_at: datetime
    status: Literal["running", "completed", "failed"]
    verdict: Verdict | None = None
    score: Percent | None = None


class RunHistory(Contract):
    runs: list[RunSummary]
    next_before: UUID | None = None


class ChallengeRequest(Contract):
    dimension: Dimension


class ChallengeOutcome(Contract):
    objection: Objection | None = None
    run_id: UUID | None = None
    message: str


class ComparedRun(Contract):
    run_id: UUID
    title: str
    version: VersionNumber
    profile: Profile
    verdict: Verdict
    score: Percent | None
    confidence: Confidence | None
    stability: Stability | None


class DimensionComparison(Contract):
    dimension: Dimension
    left: float | None
    right: float | None
    ahead: Literal["left", "right", "tie"] | None


class Comparison(Contract):
    left: ComparedRun
    right: ComparedRun
    dimensions: list[DimensionComparison]
    same_profile: bool
    summary: str


class Readiness(Contract):
    status: Literal["ready"] = "ready"
