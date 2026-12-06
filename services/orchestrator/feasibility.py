from decimal import Decimal

from services.validation_contracts import IdeaVersion
from services.verdict.contracts import Dimension, DimensionScore, InputEvidence

RUBRIC_VERSION = "feasibility@v1"
SKILLS = {
    "ready": "You marked the required skills as ready.",
    "learning_planned": "You included time to learn a required skill.",
    "missing": "A required skill has no learning plan.",
}
RESOURCES = {
    "ready": "You marked the tools and compute as available.",
    "missing": "A required tool or compute resource is missing.",
}


def time_score(reserve: Decimal, available: Decimal) -> int:
    if reserve < 0:
        return 0
    if reserve == 0:
        return 2
    if reserve < available * Decimal("0.10"):
        return 3
    if reserve < available * Decimal("0.20"):
        return 4
    return 5


def score_feasibility(idea: IdeaVersion, available_hours: float) -> tuple[DimensionScore, InputEvidence | None]:
    estimated_hours = idea.estimated_hours
    review = idea.feasibility_review
    if estimated_hours is None or review is None:
        return DimensionScore(
            dimension=Dimension.FEASIBILITY,
            score=None,
            confidence=0,
            evidence_ids=[],
            reason="Save an estimate and review the skills, tools, and compute needed for this version.",
            rubric_version=RUBRIC_VERSION,
            model="build-plan",
        ), None

    available = Decimal(str(available_hours))
    reserve = available - Decimal(str(estimated_hours))
    score = time_score(reserve, available)
    if review.skills == "learning_planned":
        score = min(score, 3)
    if review.skills == "missing" or review.resources == "missing":
        score = min(score, 1)

    hours = float(abs(reserve))
    units = "hour" if hours == 1 else "hours"
    time_reason = f"The plan leaves {hours:g} {units} in reserve."
    if reserve < 0:
        time_reason = f"The plan needs {hours:g} more {units} than you have."
    readiness = f"{SKILLS[review.skills]} {RESOURCES[review.resources]}"
    source = InputEvidence(
        evidence_id=f"build-plan:{idea.idea_id}:{idea.version}",
        title="Saved build plan and hours used in this run",
        quote=f"{estimated_hours:g} estimated build hours and {available_hours:g} hours available. "
              f"{readiness} Your review · {review.note}",
    )
    return DimensionScore(
        dimension=Dimension.FEASIBILITY,
        score=score,
        confidence=0.5,
        evidence_ids=[source.evidence_id],
        reason=f"{time_reason} {readiness}",
        rubric_version=RUBRIC_VERSION,
        model="build-plan",
        features={"estimated_hours": estimated_hours, "available_hours": available_hours, "reserve_hours": float(reserve)},
    ), source
