import asyncio
import json

import httpx

from services.orchestrator.assist import blend
from services.scoring_contracts import ModelJudgment
from services.verdict.api import app as verdict_app
from services.verdict.contracts import Dimension, DimensionScore

BASELINE = DimensionScore(
    dimension=Dimension.RISK, score=4, confidence=0.5, evidence_ids=["a#c0"], reason="Rules.",
    rubric_version="risk-score@v1", model="rules-based", features={"results_checked": 3},
)


def judgment(score: float, confidence: float = 0.8, ids: list[str] | None = None) -> ModelJudgment:
    return ModelJudgment(score=score, confidence=confidence, evidence_ids=ids or ["b#c0"], reason="Because.", model="m")


def test_agreement_averages_scores_adds_citations_and_raises_confidence() -> None:
    blended = blend(BASELINE, judgment(4.5), {"a#c0", "b#c0"})
    assert (blended.score, blended.confidence) == (4.5, 0.6)
    assert blended.evidence_ids == ["a#c0", "b#c0"]
    assert blended.model == "rules-based+m" and blended.rubric_version == "risk-score@v1+assist"
    assert blended.features == {"results_checked": 3, "model_score": 4.5, "rules_score": 4}
    assert blended.reason.startswith("Rules. Model judgment agrees")
    assert "Because." not in blended.reason  # Never expose the model's unchecked free-text claim.


def test_disagreement_lowers_confidence_and_is_reported() -> None:
    mild = blend(BASELINE, judgment(2.5), {"a#c0", "b#c0"})
    strong = blend(BASELINE, judgment(1, ids=["a#c0"]), {"a#c0"})
    assert (mild.score, mild.confidence) == (3.5, 0.5)
    assert (strong.score, strong.confidence) == (2.5, 0.35)
    assert "differs (1 against 4 from rules)" in strong.reason


def test_unsupported_citations_and_abstentions_leave_the_rules_score_alone() -> None:
    assert blend(BASELINE, judgment(1, ids=["unknown"]), {"a#c0"}) == BASELINE
    assert blend(BASELINE, judgment(1, ids=["a#c0", "unknown"]), {"a#c0"}) == BASELINE
    abstained = BASELINE.model_copy(update={"score": None, "confidence": 0, "evidence_ids": []})
    assert blend(abstained, judgment(5), {"b#c0"}) == abstained


def test_orchestrator_uses_the_scorer_and_falls_back_when_it_fails() -> None:
    evidence = [
        {
            "evidence_id": f"c{index}#c0", "card_id": f"c{index}", "source": "github" if index == 1 else "hackernews",
            "independence_key": f"k{index}", "url": f"https://example.com/{index}", "title": f"Lab planner {index}",
            "quote": "Lab schedules for students.",
        }
        for index in range(1, 4)
    ]
    draft = {
        "title": "Lab planner", "problem": "Lab schedules overlap.", "target_users": "Students",
        "build_tasks": [{"name": "Build", "hours": 40}],
        "risk_review": {"status": "no_blocker", "note": "Synthetic data."},
    }

    async def run(
        scorer: httpx.MockTransport | None, *, approve: bool = False, max_calls: int = 6,
    ) -> dict[str, DimensionScore]:
        from eval.verdict import DEFAULT_RULES, read_rules, replay
        from services.gateway.api import create_app as create_gateway
        from services.orchestrator.api import create_app as create_orchestrator
        from services.profiles.api import create_app as create_profiles
        from services.profiles.tests.fakes import (
            MemoryIdeaStore,
            MemoryProfileStore,
            MemoryRunStore,
        )
        from services.validation_contracts import CompletedRun, ScoringBudget

        profile_transport = httpx.ASGITransport(
            app=create_profiles(MemoryProfileStore(), MemoryRunStore(), MemoryIdeaStore())
        )
        orchestrator = create_orchestrator(
            "http://verdict", transport=httpx.ASGITransport(app=verdict_app), profile_transport=profile_transport,
            knowledge_transport=httpx.MockTransport(lambda _: httpx.Response(200, json=evidence)),
            scorer_url="http://scorer" if scorer else None, scorer_transport=scorer,
            scoring_budget=ScoringBudget(max_calls=max_calls, estimated_usd=0.01),
        )
        gateway = create_gateway(
            "http://orchestrator", transport=httpx.ASGITransport(app=orchestrator), profile_transport=profile_transport
        )
        async with httpx.AsyncClient(base_url="http://gateway", transport=httpx.ASGITransport(app=gateway)) as client:
            await client.post("/auth/register", json={"email": "assist@example.com", "password": "passphrase for assisted scoring"})
            idea = (await client.post("/ideas", json=draft)).json()
            accepted = await client.post("/validate", json={
                "goal": "portfolio", "available_hours": 100, "idea": {"idea_id": idea["idea_id"], "version": 1},
                "approve_hosted_scoring": approve,
            })
            finished = await client.get(accepted.headers["Location"])
            completed = CompletedRun.model_validate_json(finished.content)
            activity = await client.get(f'{accepted.headers["Location"]}/activity')
            assert activity.status_code == 200, activity.text
            assert activity.headers["Cache-Control"] == "no-store"
            events = activity.json()["trace"]["events"]
            budgets = [event["details"] for event in events if event["stage"] == "hosted_budget"]
            if approve and scorer:
                assert budgets[0]["call_limit"] == max_calls and budgets[0]["estimated_usd"] == 0.01
                usage = [event["details"] for event in events if event["stage"] == "scorer_usage"]
                assert usage and all(
                    row["input_tokens"] == 120 and row["output_tokens"] == 32
                    and row["cost_usd"] == (0.0 if row["dimension"] == "risk" else None)
                    and row["token_usage_complete"] == (row["dimension"] != "risk")
                    for row in usage
                )
            else:
                assert not budgets
            result = await asyncio.to_thread(replay, completed, read_rules(DEFAULT_RULES))
            assert result["exact_match"] is True and result["upstream_inputs_match"] is True
            return {row.dimension.value: row for row in completed.verdict.scores}

    def model(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body["dimension"] == "learning":
            return httpx.Response(502, json={"detail": "The scoring model did not return a valid judgment."})
        headers = {"X-Input-Tokens": "120", "X-Output-Tokens": "32"}
        if body["dimension"] == "risk":
            headers.update({"X-Cost-USD": "0", "X-Token-Usage-Complete": "0"})
        return httpx.Response(200, headers=headers, json={
            "score": 5, "confidence": 0.9, "evidence_ids": [body["evidence"][0]["evidence_id"]],
            "reason": "Clean.", "model": "test-model",
        })

    assisted = asyncio.run(run(httpx.MockTransport(model), approve=True))
    plain = asyncio.run(run(None))
    assert plain["risk"].model == "rules-based" and assisted["risk"].model == "rules-based+test-model"
    assert assisted["risk"].features["model_score"] == 5
    assert assisted["learning"] == plain["learning"]

    called = []

    def counted(request: httpx.Request) -> httpx.Response:
        called.append(request)
        return model(request)

    assert asyncio.run(run(httpx.MockTransport(counted))) == plain
    assert not called
    asyncio.run(run(httpx.MockTransport(counted), approve=True, max_calls=1))
    assert len(called) == 1
