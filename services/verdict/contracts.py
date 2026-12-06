from enum import StrEnum
from typing import Annotated, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    StringConstraints,
    model_validator,
)

Label = Annotated[str, Field(min_length=1)]
ScoreValue = Annotated[float, Field(strict=True, ge=0, le=5)]
Confidence = Annotated[float, Field(strict=True, ge=0, le=1)]
Percent = Annotated[float, Field(strict=True, ge=0, le=100)]
Hours = Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False)]
FeatureValue = Annotated[float, Field(strict=True, allow_inf_nan=False)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Dimension(StrEnum):
    DEMAND = "demand_pain"
    COMPETITION = "competition"
    DIFFERENTIATION = "differentiation"
    FEASIBILITY = "feasibility"
    RISK = "risk"
    LEARNING = "learning"


class Goal(StrEnum):
    STARTUP = "startup"
    PORTFOLIO = "portfolio"
    COURSE_PROJECT = "course_project"


class Verdict(StrEnum):
    GO = "GO"
    PIVOT = "PIVOT"
    NO_GO = "NO-GO"
    INSUFFICIENT = "INSUFFICIENT_EVIDENCE"


class Stability(StrEnum):
    STABLE = "STABLE"
    BORDERLINE = "BORDERLINE"


class Gate(StrEnum):
    EVIDENCE = "evidence"
    FEASIBILITY = "feasibility"
    RISK = "risk"
    DUPLICATE = "duplicate"


class GateStatus(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    NOT_CHECKED = "not_checked"


class Thresholds(Contract):
    T_go: Percent
    T_no: Percent
    floor: ScoreValue
    confidence: Confidence

    @model_validator(mode="after")
    def check_order(self) -> Self:
        if self.T_no >= self.T_go:
            raise ValueError("T_no must be lower than T_go")
        return self


class Rules(Contract):
    version: Label
    profile_weights_version: Label
    weights: dict[Goal, dict[Dimension, Annotated[int, Field(strict=True, ge=0, lt=100)]]]
    thresholds: Thresholds

    @model_validator(mode="after")
    def check_weights(self) -> Self:
        if self.weights.keys() != set(Goal):
            raise ValueError("weights must cover every profile goal")
        for weights in self.weights.values():
            if weights.keys() != set(Dimension) or sum(weights.values()) != 100:
                raise ValueError("each goal must cover six dimensions with weights totaling 100")
        return self


class Profile(Contract):
    goal: Goal
    available_hours: Hours


class GateFacts(Contract):
    estimated_hours: Hours | None
    risk_blocker: Label | None
    duplicate_product: Label | None
    risk_assessed: bool = True
    duplicate_assessed: bool = True


class Evidence(Contract):
    evidence_id: Label
    card_id: Label
    source: Annotated[str, StringConstraints(min_length=1, to_lower=True)]
    independence_key: Label
    url: HttpUrl
    title: Annotated[str, Field(min_length=1, max_length=300)] | None = None
    quote: Annotated[str, Field(min_length=1, max_length=1600)] | None = None


class InputEvidence(Contract):
    evidence_id: Label
    title: Annotated[str, Field(min_length=1, max_length=300)]
    quote: Annotated[str, Field(min_length=1, max_length=1600)]


class DimensionScore(Contract):
    dimension: Dimension
    score: ScoreValue | None
    confidence: Confidence
    evidence_ids: list[Label]
    reason: Label
    rubric_version: Label
    model: Label
    features: dict[str, FeatureValue] = Field(default_factory=dict)

    @model_validator(mode="after")
    def check_support(self) -> Self:
        if self.score is None:
            if self.confidence != 0:
                raise ValueError("an abstention requires zero confidence")
        elif not self.evidence_ids:
            raise ValueError("a numeric score requires evidence")
        return self


class Objection(Contract):
    claim_id: Label
    dimension: Dimension
    evidence_ids: list[Label]
    supported: Annotated[bool, Field(strict=True)]

    @model_validator(mode="after")
    def check_support(self) -> Self:
        if self.supported and not self.evidence_ids:
            raise ValueError("a supported objection requires evidence")
        return self


class VerdictRequest(Contract):
    idea_id: Label
    version: Annotated[int, Field(strict=True, ge=1)]
    run_id: Label
    profile: Profile
    facts: GateFacts
    rubric_set_version: Label
    scores: Annotated[list[DimensionScore], Field(min_length=6, max_length=6)]
    evidence: list[Evidence]
    input_evidence: list[InputEvidence] | None = None
    objections: list[Objection] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_references(self) -> Self:
        if {item.dimension for item in self.scores} != set(Dimension):
            raise ValueError("exactly one score or abstention is required per dimension")
        if len({item.claim_id for item in self.objections}) != len(self.objections):
            raise ValueError("objection claim IDs must be unique")

        evidence_ids: set[str] = set()
        card_provenance: dict[str, tuple[str, str]] = {}
        for item in self.evidence:
            if item.evidence_id in evidence_ids:
                raise ValueError("evidence IDs must be unique")
            evidence_ids.add(item.evidence_id)
            provenance = (item.source, item.independence_key)
            if card_provenance.setdefault(item.card_id, provenance) != provenance:
                raise ValueError("chunks of the same card must share source and independence key")

        for input_item in self.input_evidence or []:
            if input_item.evidence_id in evidence_ids:
                raise ValueError("evidence IDs must be unique")
            evidence_ids.add(input_item.evidence_id)

        citations = {identifier for score in self.scores for identifier in score.evidence_ids}
        citations.update(identifier for objection in self.objections for identifier in objection.evidence_ids)
        if citations - evidence_ids:
            raise ValueError("citations must reference supplied evidence IDs")
        return self


class Scenario(Contract):
    varied: str
    dimension: Dimension
    before: float
    after: float
    verdict: Verdict


class Sensitivity(Contract):
    runs: int = 0
    flips: list[Scenario] = Field(default_factory=list)


class WhatIfChange(Contract):
    change: str
    dimension: Dimension
    new_dimension_score: float
    new_score: float
    new_verdict: Verdict
    stability: Stability


class WhatIfResult(Contract):
    current_verdict: Verdict
    stable_go_required: bool
    changes: list[WhatIfChange]
    next_step: str | None = None


class Versions(Contract):
    engine: str
    rubrics: str
    profile_weights: str


class VerdictCard(Contract):
    idea_id: str
    version: int
    run_id: str
    verdict: Verdict
    reason: str
    stability: Stability | None
    score: float | None
    confidence: float | None
    gates: dict[Gate, GateStatus]
    independent_sources: int
    platforms: int
    weights: dict[Dimension, int]
    thresholds: Thresholds
    scores: list[DimensionScore]
    weakest_dimension: Dimension | None
    evidence: list[Evidence]
    input_evidence: list[InputEvidence] | None = None
    what_would_make_go: WhatIfResult
    sensitivity: Sensitivity
    versions: Versions
