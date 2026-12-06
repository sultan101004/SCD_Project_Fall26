from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, HttpUrl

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
