from datetime import UTC, datetime
from uuid import uuid4

import pytest

from services.orchestrator.market import (
    distinct_differentiation,
    score_competition,
    score_feasibility,
)
from services.validation_contracts import BuildTask, IdeaVersion
from services.verdict.contracts import Evidence


def idea(hours: float | None = 40) -> IdeaVersion:
    return IdeaVersion(
        idea_id=uuid4(), version=1, title="Lab planner", problem="Lab schedules overlap for students",
        target_users="University students",
        build_tasks=[BuildTask(name="Build", hours=hours)] if hours is not None else [], created_at=datetime.now(UTC),
    )


def result(index: int, title: str, quote: str, source: str = "github") -> Evidence:
    return Evidence.model_validate({
        "evidence_id": f"card:{index}#c0", "card_id": f"card:{index}", "source": source,
        "independence_key": f"author-{index}", "url": f"https://example.com/{index}", "title": title, "quote": quote,
    })


def test_competition_counts_matching_products_not_discussions() -> None:
    evidence = [
        result(1, "org/lab-planner", "Lab schedules for students", "github"),
        result(2, "Show HN: Lab planner", "Fix overlapping lab schedules for students", "hackernews"),
        result(3, "Ask HN: Lab schedules overlap?", "Lab schedules overlap for students", "hackernews"),
        result(4, "org/unrelated", "A cooking recipe app", "github"),
    ]
    score = score_competition(idea(), evidence)
    assert score.score == 3.5 and score.features["direct_competitors"] == 2
    assert score.evidence_ids == ["card:1#c0", "card:2#c0"]


@pytest.mark.parametrize(("rivals", "expected"), [(0, 5), (1, 4), (3, 3), (5, 2.5), (8, 2), (12, 1.5)])
def test_competition_score_falls_as_products_accumulate(rivals: int, expected: float) -> None:
    evidence = [result(index, f"org/lab-planner-{index}", "Lab schedules for students") for index in range(rivals)]
    evidence.append(result(99, "Ask HN: anything", "Unrelated discussion", "hackernews"))
    score = score_competition(idea(), evidence)
    assert score.score == expected
    assert score.evidence_ids


def test_competition_abstains_without_evidence() -> None:
    score = score_competition(idea(), [])
    assert score.score is None and score.evidence_ids == []


@pytest.mark.parametrize(
    ("hours", "expected"), [(40, 5), (60, 4.5), (70, 4), (80, 3.5), (90, 3), (100, 2.5), (130, 1)]
)
def test_feasibility_rewards_spare_hours(hours: float, expected: float) -> None:
    score = score_feasibility(idea(hours), 100, [result(1, "org/tool", "A tool")])
    assert score.score == expected
    assert score.features["available_hours"] == 100 and score.evidence_ids == ["card:1#c0"]


def test_feasibility_abstains_without_an_estimate_or_comparables() -> None:
    assert score_feasibility(idea(None), 100, [result(1, "org/tool", "A tool")]).score is None
    assert score_feasibility(idea(40), 100, []).score is None


def test_distinct_comparison_scores_four_with_student_review_confidence() -> None:
    score = distinct_differentiation("Other App", "It serves staff.", result(1, "Other App", "For staff"))
    assert (score.score, score.confidence, score.model) == (4, 0.4, "student-review")
    assert score.evidence_ids == ["card:1#c0"]
