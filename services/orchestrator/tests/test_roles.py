import pytest

from services.orchestrator.roles import SCORING_ROLES, FeasibilityOutput, RiskOutput
from services.verdict.contracts import Dimension, DimensionScore


def row(dimension: Dimension, rubric: str) -> DimensionScore:
    return DimensionScore(
        dimension=dimension, score=None, confidence=0, evidence_ids=[],
        reason="No qualified evidence.", rubric_version=rubric, model="rules-based",
    )


def test_each_scoring_role_has_unique_schema_and_disjoint_tools() -> None:
    assert len(SCORING_ROLES) == 4
    assert len({role.output for role in SCORING_ROLES}) == 4
    tools = [tool for role in SCORING_ROLES for tool in role.tools]
    assert len(tools) == len({tool.label for tool in tools})
    assert {tool.dimension for tool in tools} == set(Dimension)
    assert {role.model_json_schema()["title"] for role in (RiskOutput, FeasibilityOutput)} == {"RiskOutput", "FeasibilityOutput"}  # schema is built on request


def test_feasibility_rejects_another_role_or_unapproved_rubric() -> None:
    role = next(role for role in SCORING_ROLES if role.output is FeasibilityOutput)
    valid = row(Dimension.FEASIBILITY, "feasibility-margin@v1")
    with pytest.raises(ValueError, match="outside its declared scope"):
        role.execute({Dimension.FEASIBILITY: lambda: row(Dimension.FEASIBILITY, "forged-rubric")}, set())
    with pytest.raises(ValueError, match="cannot return"):
        role.execute({Dimension.FEASIBILITY: lambda: row(Dimension.RISK, "feasibility-margin@v1")}, set())
    assert role.execute({Dimension.FEASIBILITY: lambda: valid}, set()) == [valid]
    assert role.execute({}, {Dimension.FEASIBILITY}) == []
