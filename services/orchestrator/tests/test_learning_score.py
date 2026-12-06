from datetime import UTC, datetime
from uuid import uuid4

from services.orchestrator.learning import score_learning
from services.validation_contracts import BuildTask, IdeaVersion
from services.verdict.contracts import Evidence, Goal


def idea(problem: str, tasks: list[str] | None = None) -> IdeaVersion:
    return IdeaVersion(
        idea_id=uuid4(), version=1, title="Planner", problem=problem, target_users="Developers",
        build_tasks=[BuildTask(name=name, hours=10) for name in tasks or []], created_at=datetime.now(UTC),
    )


def result(index: int, quote: str) -> Evidence:
    return Evidence.model_validate({
        "evidence_id": f"card:{index}#c0", "card_id": f"card:{index}", "source": "github",
        "independence_key": f"author-{index}", "url": f"https://example.com/{index}",
        "title": f"Project {index}", "quote": quote,
    })


def test_broad_deployed_measurable_plan_scores_high_and_cites_related_projects() -> None:
    evidence = [result(1, "A Postgres analytics dashboard"), result(2, "An open-source LLM benchmark"), result(3, "Notes")]
    plan = idea(
        "Evaluate an LLM with a benchmark and publish an open-source dashboard on a Postgres database.",
        ["Deploy with Docker"],
    )
    score = score_learning(plan, Goal.PORTFOLIO, evidence)
    assert score.score == 5
    assert score.evidence_ids == ["card:1#c0", "card:2#c0"]
    assert score.features["related_projects"] == 2
    assert "machine learning" in score.reason and "data" in score.reason


def test_goal_changes_how_much_breadth_counts() -> None:
    evidence = [result(1, "A Postgres dashboard")]
    plan = idea("Show a dashboard from a Postgres database.")
    portfolio = score_learning(plan, Goal.PORTFOLIO, evidence).score
    course = score_learning(plan, Goal.COURSE_PROJECT, evidence).score
    startup = score_learning(plan, Goal.STARTUP, evidence).score
    assert (portfolio, course, startup) == (3.0, 2.5, 2.0)


def test_unrelated_evidence_lowers_confidence_and_says_so() -> None:
    score = score_learning(idea("Plan a lab schedule."), Goal.COURSE_PROJECT, [result(1, "A cooking site")])
    assert score.score == 1
    assert score.evidence_ids == ["card:1#c0"] and score.confidence == 0.25
    assert "only show the topic area" in score.reason


def test_learning_abstains_without_evidence() -> None:
    score = score_learning(idea("Plan a lab schedule."), Goal.PORTFOLIO, [])
    assert score.score is None and score.confidence == 0 and score.evidence_ids == []
