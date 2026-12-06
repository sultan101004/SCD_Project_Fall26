from typing import Annotated

from pydantic import Field

from services.verdict.contracts import (
    Confidence,
    Contract,
    Dimension,
    DimensionScore,
    Evidence,
    Hours,
    Label,
    ScoreValue,
)


class ScoredIdea(Contract):
    title: Annotated[str, Field(min_length=1, max_length=120)]
    problem: Annotated[str, Field(min_length=1, max_length=1500)]
    target_users: Annotated[str, Field(min_length=1, max_length=300)]
    estimated_hours: Hours | None = None


class ScoreRequest(Contract):
    dimension: Dimension
    rubric_version: Label
    idea: ScoredIdea
    evidence: Annotated[list[Evidence], Field(min_length=1, max_length=12)]
    baseline: DimensionScore


class ModelJudgment(Contract):
    score: ScoreValue
    confidence: Confidence
    evidence_ids: Annotated[list[Label], Field(min_length=1, max_length=12)]
    reason: Annotated[str, Field(min_length=1, max_length=500)]
    model: Label
