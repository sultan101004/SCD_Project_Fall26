from datetime import UTC, datetime
from uuid import uuid4

from services.orchestrator.risk import score_risk
from services.validation_contracts import IdeaVersion, RiskReview
from services.verdict.contracts import Evidence

REVIEWED = RiskReview(status="no_blocker", note="Checked.")


def idea(problem: str, review: RiskReview | None = REVIEWED) -> IdeaVersion:
    return IdeaVersion(
        idea_id=uuid4(), version=1, title="Study planner", problem=problem, target_users="Students",
        risk_review=review, created_at=datetime.now(UTC),
    )


def result(index: int, quote: str, source: str = "hackernews") -> Evidence:
    return Evidence.model_validate({
        "evidence_id": f"card:{index}#c0", "card_id": f"card:{index}", "source": source,
        "independence_key": f"author-{index}", "url": f"https://example.com/{index}",
        "title": f"Result {index}", "quote": quote,
    })


def test_clean_idea_with_clean_evidence_scores_five_and_cites_what_was_checked() -> None:
    evidence = [result(index, "A scheduling tool for lab sections.") for index in range(5)]
    score = score_risk(idea("Lab sections overlap."), evidence)
    assert score.score == 5
    assert score.evidence_ids == [item.evidence_id for item in evidence[:4]]
    assert score.features["results_checked"] == 5
    assert "found none" in score.reason
    assert score.model == "rules-based" and score.rubric_version == "risk-score@v1"


def test_reviewed_concerns_cost_half_a_point_each() -> None:
    evidence = [result(index, "A tool.") for index in range(3)]
    score = score_risk(idea("It stores personal data and uses an unofficial API."), evidence)
    assert score.score == 4
    assert "platform" in score.reason and "privacy" in score.reason
    assert score.features["concerns_in_idea"] == 2


def test_concerns_only_raised_by_similar_projects_are_cited_and_capped() -> None:
    evidence = [
        result(1, "We scrape LinkedIn and track students."),
        result(2, "It handles copyright and gambling licences."),
        result(3, "Plain scheduling tool."),
    ]
    score = score_risk(idea("Lab sections overlap."), evidence)
    assert score.score == 4
    assert score.evidence_ids == ["card:1#c0", "card:2#c0"]
    assert score.features["concerns_in_evidence"] == 3
    assert "have not addressed" in score.reason


def test_risk_abstains_until_reviewed_when_blocked_or_without_evidence() -> None:
    evidence = [result(1, "A tool.")]
    pending = score_risk(idea("Lab sections overlap.", review=None), evidence)
    blocked = score_risk(idea("Lab sections overlap.", RiskReview(status="blocker", note="No permission.")), evidence)
    unsupported = score_risk(idea("Lab sections overlap."), [])
    for abstained in (pending, blocked, unsupported):
        assert abstained.score is None and abstained.confidence == 0 and abstained.evidence_ids == []
    assert "Complete the legal and safety review" in pending.reason
    assert "decides this run" in blocked.reason
