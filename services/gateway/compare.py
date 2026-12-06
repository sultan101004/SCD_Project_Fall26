from typing import Literal

from services.validation_contracts import (
    ComparedRun,
    Comparison,
    CompletedRun,
    DimensionComparison,
)
from services.verdict.contracts import Dimension, DimensionScore

TIE_MARGIN = 0.25


def count(number: int) -> str:
    return f"{number} {'dimension' if number == 1 else 'dimensions'}"


def summarize(run: CompletedRun) -> ComparedRun:
    if run.idea is None:
        raise ValueError("Only runs of your own ideas can be compared.")
    card = run.verdict
    return ComparedRun(
        run_id=run.run_id, title=run.idea.title, version=run.idea.version, profile=run.profile,
        verdict=card.verdict, score=card.score, confidence=card.confidence, stability=card.stability,
    )


def compare_runs(left: CompletedRun, right: CompletedRun) -> Comparison:
    """Line two completed runs up on all six dimensions. A dimension with no score on either side has no leader."""
    left_scores: dict[Dimension, DimensionScore] = {item.dimension: item for item in left.verdict.scores}
    right_scores: dict[Dimension, DimensionScore] = {item.dimension: item for item in right.verdict.scores}
    rows = []
    for dimension in Dimension:
        a, b = left_scores[dimension].score, right_scores[dimension].score
        ahead: Literal["left", "right", "tie"] | None = None
        if a is not None and b is not None:
            ahead = "tie" if abs(a - b) < TIE_MARGIN else "left" if a > b else "right"
        rows.append(DimensionComparison(dimension=dimension, left=a, right=b, ahead=ahead))

    first, second = summarize(left), summarize(right)
    same_profile = first.profile == second.profile
    wins = [sum(row.ahead == side for row in rows) for side in ("left", "right")]
    if first.score is not None and second.score is not None:
        leader = first.title if first.score > second.score else second.title
        gap = abs(first.score - second.score)
        headline = (
            "The two runs have the same combined score."
            if gap == 0 else f"{leader} scores {gap:g} points higher overall."
        )
    else:
        headline = "At least one run has no combined score, so only the dimension scores are compared."
    caution = "" if same_profile else " They used different goals or hours, so weights and feasibility differ."
    return Comparison(
        left=first, right=second, dimensions=rows, same_profile=same_profile,
        summary=f"{headline} {first.title} leads on {count(wins[0])} and {second.title} on {wins[1]}.{caution}",
    )
