"""Bind each parallel scoring role to its own tools, rubrics and output schema."""

from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass

from pydantic import model_validator

from services.orchestrator.demand import RUBRIC_VERSION as DEMAND_RUBRIC
from services.orchestrator.learning import RUBRIC_VERSION as LEARNING_RUBRIC
from services.orchestrator.market import (
    COMPETITION_RUBRIC,
    DISTINCT_RUBRIC,
    FEASIBILITY_RUBRIC,
)
from services.orchestrator.risk import RUBRIC_VERSION as RISK_RUBRIC
from services.verdict.contracts import Contract, Dimension, DimensionScore

ScoreTool = Callable[[], DimensionScore]


class RoleOutput(Contract):
    @model_validator(mode="after")
    def matching_dimensions(self) -> "RoleOutput":
        for name in type(self).model_fields:
            score = getattr(self, name)
            if score is not None and score.dimension.value != name:
                raise ValueError(f"A {name} scorer cannot return a {score.dimension.value} row.")
        return self

    def to_scores(self) -> list[DimensionScore]:
        return [
            score for name in type(self).model_fields if (score := getattr(self, name)) is not None
        ]


class DemandAndLearningOutput(RoleOutput):
    demand_pain: DimensionScore | None = None
    learning: DimensionScore | None = None


class CompetitionAndDifferentiationOutput(RoleOutput):
    competition: DimensionScore | None = None
    differentiation: DimensionScore | None = None


class FeasibilityOutput(RoleOutput):
    feasibility: DimensionScore | None = None


class RiskOutput(RoleOutput):
    risk: DimensionScore | None = None


@dataclass(frozen=True)
class ToolScope:
    dimension: Dimension
    label: str
    rubric: str


@dataclass(frozen=True)
class ScoringRole:
    name: str
    tools: tuple[ToolScope, ...]
    output: type[RoleOutput]

    def needed(self, cached: Collection[Dimension]) -> bool:
        return any(tool.dimension not in cached for tool in self.tools)

    def execute(
        self, implementations: Mapping[Dimension, ScoreTool], cached: Collection[Dimension],
    ) -> list[DimensionScore]:
        result = {}
        for tool in self.tools:
            if tool.dimension in cached:
                continue
            score = implementations[tool.dimension]()
            if score.rubric_version != tool.rubric and (
                score.rubric_version != "unscored@v1" or score.score is not None
            ):
                raise ValueError(f"The {tool.label} tool returned a rubric outside its declared scope.")
            result[tool.dimension.value] = score
        return self.output.model_validate(result).to_scores()


SCORING_ROLES = (
    ScoringRole(
        "demand_and_learning",
        (
            ToolScope(Dimension.DEMAND, "check_firsthand_demand", DEMAND_RUBRIC),
            ToolScope(Dimension.LEARNING, "check_learning_evidence", LEARNING_RUBRIC),
        ),
        DemandAndLearningOutput,
    ),
    ScoringRole(
        "competition_and_differentiation",
        (
            ToolScope(Dimension.COMPETITION, "count_public_alternatives", COMPETITION_RUBRIC),
            ToolScope(Dimension.DIFFERENTIATION, "check_cited_alternative_review", DISTINCT_RUBRIC),
        ),
        CompetitionAndDifferentiationOutput,
    ),
    ScoringRole(
        "feasibility",
        (ToolScope(Dimension.FEASIBILITY, "compute_feasibility_margin", FEASIBILITY_RUBRIC),),
        FeasibilityOutput,
    ),
    ScoringRole(
        "risk",
        (ToolScope(Dimension.RISK, "check_risk_review_and_public_evidence", RISK_RUBRIC),),
        RiskOutput,
    ),
)
