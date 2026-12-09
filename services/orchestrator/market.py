import re

from services.orchestrator.demand import COMMON_WORDS, WORDS
from services.orchestrator.features import (
    distinct_by_source,
    evidence_text,
    idea_text,
    sourced_confidence,
)
from services.validation_contracts import IdeaVersion
from services.verdict.contracts import Dimension, DimensionScore, Evidence, Hours

COMPETITION_RUBRIC = "competition-density@v1"
FEASIBILITY_RUBRIC = "feasibility-margin@v1"
DISTINCT_RUBRIC = "alternative-comparison@v1"
MAX_CITATIONS = 4
PRODUCT_TITLE = re.compile(r"^show hn:", re.IGNORECASE)
# (largest competitor count, score). More direct products leave less room to enter.
COMPETITION_BANDS = ((0, 5.0), (1, 4.0), (2, 3.5), (4, 3.0), (6, 2.5), (9, 2.0))
# (largest share of available hours the plan may use, score). Spare hours are margin.
FEASIBILITY_BANDS = ((0.5, 5.0), (0.6, 4.5), (0.7, 4.0), (0.8, 3.5), (0.9, 3.0), (1.0, 2.5))


def is_product(item: Evidence) -> bool:
    return item.source == "github" or PRODUCT_TITLE.match(item.title or "") is not None


def score_competition(idea: IdeaVersion, evidence: list[Evidence]) -> DimensionScore:
    if not evidence:
        return DimensionScore(
            dimension=Dimension.COMPETITION, score=None, confidence=0, evidence_ids=[],
            reason="There was no retrieved evidence to count existing products from.",
            rubric_version=COMPETITION_RUBRIC, model="rules-based",
        )
    terms = set(WORDS.findall(idea_text(idea))) - COMMON_WORDS
    rivals: dict[str, Evidence] = {}
    for item in evidence:
        shared = terms.intersection(WORDS.findall(evidence_text(item)))
        if is_product(item) and len(shared) >= 2:
            rivals.setdefault(item.card_id, item)
    count = len(rivals)
    score = next((value for limit, value in COMPETITION_BANDS if count <= limit), 1.5)
    cited = distinct_by_source(rivals.values() if rivals else evidence)[:MAX_CITATIONS]
    reason = (
        f"Found {count} existing {'product' if count == 1 else 'products'} that match this idea's problem and users."
        if rivals else
        "No retrieved launch or repository matched this idea's problem and users. "
        "The cited results are the discussions that were checked."
    )
    return DimensionScore(
        dimension=Dimension.COMPETITION,
        score=score,
        confidence=sourced_confidence(0.30, 0.08, len({item.independence_key for item in evidence}), 0.70),
        evidence_ids=[item.evidence_id for item in cited],
        reason=reason,
        rubric_version=COMPETITION_RUBRIC,
        model="rules-based",
        features={"direct_competitors": float(count), "results_checked": float(len(evidence))},
    )


def score_feasibility(
    idea: IdeaVersion, available_hours: Hours, evidence: list[Evidence], *, provisional_estimate: bool = False
) -> DimensionScore:
    estimate = idea.estimated_hours
    if estimate is None or not evidence:
        return DimensionScore(
            dimension=Dimension.FEASIBILITY, score=None, confidence=0, evidence_ids=[],
            reason="A build estimate and comparable public projects are needed to score feasibility."
            if estimate is None else "There were no comparable public projects to cite for this estimate.",
            rubric_version=FEASIBILITY_RUBRIC, model="rules-based",
        )
    share = estimate / available_hours if available_hours > 0 else None
    score = next((value for limit, value in FEASIBILITY_BANDS if share is not None and share <= limit), 1.0)
    hours_line = (
        f"The plan uses {share:.0%} of {available_hours:g} available hours"
        if share is not None else "No build hours are available"
    )
    comparable = [item for item in evidence if is_product(item)]
    cited = distinct_by_source(comparable or evidence)[:3]
    margin = available_hours - estimate
    detail = f"{margin:g} spare hours" if margin >= 0 else f"{-margin:g} hours short"
    provenance = "The estimate is provisional." if provisional_estimate else "The estimate is your own."
    return DimensionScore(
        dimension=Dimension.FEASIBILITY,
        score=score,
        # The estimate is the student's own, so confidence is capped below the evidence-backed scorers.
        confidence=sourced_confidence(0.30, 0.05, len({item.independence_key for item in comparable}), 0.60),
        evidence_ids=[item.evidence_id for item in cited],
        reason=(
            f"{hours_line} ({detail}). "
            f"{provenance} The cited projects are comparable public work."
        ),
        rubric_version=FEASIBILITY_RUBRIC,
        model="rules-based",
        features={
            "estimated_hours": estimate, "available_hours": available_hours,
            **({"hours_share": round(share, 3)} if share is not None else {}),
        },
    )


def distinct_differentiation(product: str, note: str, source: Evidence) -> DimensionScore:
    return DimensionScore(
        dimension=Dimension.DIFFERENTIATION,
        score=4,
        confidence=0.4,
        evidence_ids=[source.evidence_id],
        reason=f"Your comparison with {product} found different users or core features · {note}",
        rubric_version=DISTINCT_RUBRIC,
        model="student-review",
    )
