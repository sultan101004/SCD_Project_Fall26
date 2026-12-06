import asyncio
from datetime import UTC, datetime
from uuid import uuid4

import httpx

from services.gateway.tests.test_validate import validate_gateway
from services.orchestrator.challenge import challenge
from services.validation_contracts import BuildTask, IdeaVersion, RiskReview
from services.verdict.api import app as verdict_app
from services.verdict.contracts import (
    Dimension,
    DimensionScore,
    Evidence,
    Goal,
    Objection,
    Profile,
)

PROFILE = Profile(goal=Goal.PORTFOLIO, available_hours=100)


def idea(hours: float = 40) -> IdeaVersion:
    return IdeaVersion(
        idea_id=uuid4(), version=1, title="Lab planner", problem="Lab schedules overlap for university students",
        target_users="University students", build_tasks=[BuildTask(name="Build", hours=hours)],
        risk_review=RiskReview(status="no_blocker", note="Synthetic."), created_at=datetime.now(UTC),
    )


def result(index: int, title: str, quote: str, source: str = "hackernews", key: str | None = None) -> Evidence:
    return Evidence.model_validate({
        "evidence_id": f"c{index}#c0", "card_id": f"c{index}", "source": source,
        "independence_key": key or f"k{index}", "url": f"https://example.com/{index}", "title": title, "quote": quote,
    })


def score(dimension: Dimension, value: float, ids: list[str], **features: float) -> DimensionScore:
    return DimensionScore(
        dimension=dimension, score=value, confidence=0.6, evidence_ids=ids, reason="Because.",
        rubric_version="test@v1", model="rules-based", features=features,
    )


def rule(dimension: Dimension, value: float, ids: list[str], evidence: list[Evidence], plan: IdeaVersion | None = None,
         earlier: list[Objection] | None = None, **features: float) -> Objection | None:
    return challenge(
        dimension, plan or idea(), PROFILE, [score(dimension, value, ids, **features)], evidence, earlier or []
    )


def test_demand_score_resting_on_two_sources_is_challenged_successfully() -> None:
    evidence = [result(1, "Ask HN", "x", key="a"), result(2, "Ask HN", "y", key="a"), result(3, "Ask HN", "z", key="b")]
    ruling = rule(Dimension.DEMAND, 3, ["c1#c0", "c2#c0", "c3#c0"], evidence)
    assert ruling is not None and ruling.supported
    assert ruling.claim_id == "demand_pain:thin_support" and ruling.evidence_ids == ["c1#c0", "c2#c0", "c3#c0"]
    assert "accepts the objection" in (ruling.critic_note or "")
    wide = [*evidence, result(4, "Ask HN", "w", key="c")]
    defended = rule(Dimension.DEMAND, 4, [item.evidence_id for item in wide], wide)
    assert defended is not None and not defended.supported and defended.evidence_ids == []


def test_competition_objection_needs_an_uncounted_launch_that_matches_the_idea() -> None:
    launch = result(1, "Our launch", "We built a lab planner for university students with overlapping schedules.")
    plain = result(2, "Ask HN", "Lab planner for students?")
    assert rule(Dimension.COMPETITION, 4, ["c2#c0"], [plain, launch]).supported  # type: ignore[union-attr]
    nothing = rule(Dimension.COMPETITION, 4, ["c2#c0"], [plain])
    assert nothing is not None and not nothing.supported and "no evidence" in (nothing.critic_note or "")
    assert rule(Dimension.COMPETITION, 3, ["c2#c0"], [plain, launch]).supported is False  # type: ignore[union-attr]


def test_feasibility_objection_depends_on_hours_share() -> None:
    evidence = [result(1, "org/tool", "A tool", source="github")]
    assert rule(Dimension.FEASIBILITY, 3.5, ["c1#c0"], evidence, idea(80)).supported  # type: ignore[union-attr]
    comfortable = rule(Dimension.FEASIBILITY, 4.5, ["c1#c0"], evidence, idea(50))
    assert comfortable is not None and not comfortable.supported


def test_risk_objection_cites_concerns_the_review_did_not_cover() -> None:
    evidence = [result(1, "org/tool", "It stores personal data.", source="github"), result(2, "Ask HN", "Plain.")]
    ruling = rule(Dimension.RISK, 4.5, ["c2#c0"], evidence)
    assert ruling is not None and ruling.supported and ruling.evidence_ids == ["c1#c0"]


def test_learning_objection_and_repeat_and_abstention() -> None:
    evidence = [result(1, "org/tool", "A tool.", source="github")]
    ruling = rule(Dimension.LEARNING, 3, ["c1#c0"], evidence, related_projects=0)
    assert ruling is not None and ruling.supported
    assert rule(Dimension.LEARNING, 3, ["c1#c0"], evidence, earlier=[ruling], related_projects=0) is None
    abstained = challenge(
        Dimension.LEARNING, idea(), PROFILE,
        [DimensionScore(dimension=Dimension.LEARNING, score=None, confidence=0, evidence_ids=[], reason="x",
                        rubric_version="t", model="m")], evidence, [],
    )
    assert abstained is None


def test_challenge_creates_a_rescored_run_and_defends_scores_it_cannot_dispute() -> None:
    def posts(_: httpx.Request) -> httpx.Response:
        rows = [
            ("hackernews", "a", "Ask HN: Lab scheduling", "Every week I struggle to reconcile lab schedules."),
            ("hackernews", "a", "Ask HN: Another post", "I struggle with conflicting lab schedules."),
            ("hackernews", "b", "Ask HN: Lab timetables", "We have to manually check overlapping lab schedules."),
            ("github", "d", "Lab scheduling demo", "I struggle with lab schedules."),
        ]
        return httpx.Response(200, json=[
            {"evidence_id": f"demand:{i}", "card_id": f"demand:{i}", "source": s, "independence_key": a,
             "url": f"https://example.com/{i}", "title": t, "quote": q}
            for i, (s, a, t, q) in enumerate(rows)
        ])

    async def exercise() -> None:
        transport = validate_gateway(httpx.ASGITransport(app=verdict_app), httpx.MockTransport(posts))
        async with httpx.AsyncClient(base_url="http://gateway", transport=transport) as client:
            guest = await client.post(f"/runs/{uuid4()}/challenge", json={"dimension": "demand_pain"})
            assert guest.status_code == 401
            await client.post("/auth/register", json={"email": "c@example.com", "password": "passphrase for challenges"})
            saved = (await client.post("/ideas", json={
                "title": "Lab planner", "problem": "Lab schedules overlap.", "target_users": "Students",
                "build_tasks": [{"name": "Build", "hours": 80}],
                "risk_review": {"status": "no_blocker", "note": "Synthetic."},
                "alternative_review": {"finding": "distinct", "product": "Lab scheduling demo",
                                       "note": "Different users.", "source_url": "https://example.com/3"},
            })).json()
            accepted = await client.post("/validate", json={
                "goal": "portfolio", "available_hours": 110, "idea": {"idea_id": saved["idea_id"], "version": 1},
            })
            original_url = accepted.headers["Location"]
            original = (await client.get(original_url)).json()
            before = next(r for r in original["verdict"]["scores"] if r["dimension"] == "demand_pain")
            assert original["verdict"]["challenges"] == []
            run_id = original_url.rsplit("/", 1)[1]
            path = f"/runs/{run_id}/challenge"

            defended = await client.post(path, json={"dimension": "feasibility"})
            assert defended.status_code == 200
            assert defended.json()["run_id"] is None and defended.json()["objection"]["supported"] is False

            won = (await client.post(path, json={"dimension": "demand_pain"})).json()
            assert won["objection"]["supported"] and won["run_id"] not in (None, run_id)
            rerun = (await client.get(f"/runs/{won['run_id']}")).json()
            after = next(r for r in rerun["verdict"]["scores"] if r["dimension"] == "demand_pain")
            assert rerun["challenged_run"] == run_id
            assert (before["score"], after["score"]) == (3, 2.5)
            assert after["confidence"] == round(before["confidence"] - 0.1, 2)
            assert [c["claim_id"] for c in rerun["verdict"]["challenges"]] == ["demand_pain:thin_support"]
            assert (await client.get(original_url)).json() == original

            again = await client.post(f"/runs/{won['run_id']}/challenge", json={"dimension": "demand_pain"})
            assert again.json()["run_id"] is None and "nothing new" in again.json()["message"]
            assert (await client.post(f"/runs/{uuid4()}/challenge", json={"dimension": "risk"})).status_code == 404

    asyncio.run(exercise())
