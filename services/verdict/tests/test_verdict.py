import asyncio
import json
from typing import Any, cast

import httpx
import pytest

from services.verdict.api import DEFAULT_CONFIG, app
from services.verdict.contracts import (
    Dimension,
    Gate,
    Rules,
    VerdictCard,
    VerdictRequest,
)
from services.verdict.engine import evaluate


@pytest.fixture
def payload() -> dict[str, Any]:
    example = DEFAULT_CONFIG.parents[1] / "examples" / "worked_example.json"
    return cast(dict[str, Any], json.loads(example.read_text()))


@pytest.fixture
def rules() -> Rules:
    return Rules.model_validate_json(DEFAULT_CONFIG.read_bytes())


def run(payload: dict[str, Any], rules: Rules) -> VerdictCard:
    return evaluate(VerdictRequest.model_validate(payload), rules)


def test_worked_example_and_what_if(payload: dict[str, Any], rules: Rules) -> None:
    card = run(payload, rules)
    assert card == run(payload, rules)
    assert (card.verdict, card.score, card.stability) == ("GO", 70.5, "BORDERLINE")
    assert card.sensitivity.runs == 14
    assert any(
        flip.varied == "weight" and flip.dimension == "feasibility" and flip.after == 20
        and flip.verdict == "PIVOT"
        for flip in card.sensitivity.flips
    )
    assert any(flip.varied == "score" and flip.dimension == "competition" for flip in card.sensitivity.flips)

    change, = card.what_would_make_go.changes
    score = next(item for item in payload["scores"] if item["dimension"] == change.dimension)
    score["score"] = change.new_dimension_score
    varied = run(payload, rules)
    assert (varied.verdict, varied.score, varied.stability) == (change.new_verdict, change.new_score, "STABLE")


@pytest.mark.parametrize("shared_key, same_platform", [(True, False), (False, True)])
def test_evidence_gate_requires_independent_sources_and_platforms(
    payload: dict[str, Any], rules: Rules, shared_key: bool, same_platform: bool
) -> None:
    if shared_key:
        payload["evidence"][2]["independence_key"] = payload["evidence"][1]["independence_key"]
    if same_platform:
        payload["evidence"][0]["source"] = "GITHUB"
    payload["input_evidence"] = [{"evidence_id": "build-plan", "title": "Build plan", "quote": "80 hours."}]
    feasibility = next(row for row in payload["scores"] if row["dimension"] == "feasibility")
    feasibility["evidence_ids"] = ["build-plan"]
    payload["facts"]["estimated_hours"] = 500
    card = run(payload, rules)
    assert card.verdict == "INSUFFICIENT_EVIDENCE"
    assert card.gates[Gate.EVIDENCE] == "fail"
    assert card.gates[Gate.FEASIBILITY] == "not_checked"
    assert card.score is None


def test_feasibility_gate_uses_student_hours(payload: dict[str, Any], rules: Rules) -> None:
    payload["profile"]["available_hours"] = 89
    card = run(payload, rules)
    assert card.verdict == "NO-GO"
    assert card.gates[Gate.FEASIBILITY] == "fail"
    assert card.gates[Gate.RISK] == "not_checked"
    assert "1 hour." in card.reason

    payload["profile"]["available_hours"] = 90
    assert run(payload, rules).gates[Gate.FEASIBILITY] == "pass"

    payload["facts"]["estimated_hours"] = None
    assert run(payload, rules).verdict == "INSUFFICIENT_EVIDENCE"


def test_risk_gate_names_blocker_and_short_circuits(payload: dict[str, Any], rules: Rules) -> None:
    payload["facts"]["risk_blocker"] = "Required consent is unavailable."
    card = run(payload, rules)
    assert card.verdict == "NO-GO"
    assert card.gates[Gate.RISK] == "fail"
    assert card.gates[Gate.DUPLICATE] == "not_checked"
    assert "Required consent is unavailable." in card.reason


def test_duplicate_gate_and_sensitivity_at_exact_differentiation_cutoff(
    payload: dict[str, Any], rules: Rules
) -> None:
    payload["facts"]["duplicate_product"] = "ExampleApp"
    differentiation = payload["scores"][2]
    differentiation["confidence"] = 0.6
    card = run(payload, rules)
    assert card.gates[Gate.DUPLICATE] == "pass"
    assert any(flip.dimension == "differentiation" and flip.verdict == "NO-GO" for flip in card.sensitivity.flips)

    differentiation["score"] = 2.99
    card = run(payload, rules)
    assert card.gates[Gate.DUPLICATE] == "fail"
    assert "ExampleApp" in card.reason


@pytest.mark.parametrize("score, expected", [(2.49, "NO-GO"), (2.5, "PIVOT"), (3.49, "PIVOT"), (3.5, "GO")])
def test_weighted_threshold_edges(payload: dict[str, Any], rules: Rules, score: float, expected: str) -> None:
    for item in payload["scores"]:
        item["score"] = score
    assert run(payload, rules).verdict == expected


def test_goal_selects_weights(payload: dict[str, Any], rules: Rules) -> None:
    payload["profile"]["goal"] = "startup"
    card = run(payload, rules)
    assert (card.verdict, card.score) == ("PIVOT", 64.5)

    payload["profile"]["goal"] = "course_project"
    card = run(payload, rules)
    assert (card.verdict, card.score) == ("GO", 73)


def test_floor_and_learning_exception(payload: dict[str, Any], rules: Rules) -> None:
    for item in payload["scores"]:
        item["score"] = 5
    demand, learning = payload["scores"][0], payload["scores"][-1]
    learning["score"] = 0
    assert run(payload, rules).verdict == "GO"

    learning["score"] = 5
    demand["score"] = 1.5
    assert run(payload, rules).verdict == "GO"
    demand["score"] = 1.49
    card = run(payload, rules)
    assert card.verdict == "PIVOT"
    assert card.score is not None and card.score > 70
    assert "demand_pain" in card.reason

    for item in payload["scores"]:
        item["score"] = 1
    assert run(payload, rules).verdict == "NO-GO"


def test_confidence_boundary_and_missing_scores(payload: dict[str, Any], rules: Rules) -> None:
    rules.thresholds.confidence = 0.53
    for item in payload["scores"]:
        item["confidence"] = 0.5
    card = run(payload, rules)
    assert (card.verdict, card.confidence) == ("GO", 0.53)

    payload["scores"][0]["confidence"] = 0.49
    assert run(payload, rules).verdict == "INSUFFICIENT_EVIDENCE"
    payload["scores"][0].update(score=None, confidence=0, evidence_ids=[])
    card = run(payload, rules)
    assert card.verdict == "INSUFFICIENT_EVIDENCE"
    assert "demand_pain" in card.reason
    assert card.score is None


def test_what_if_finds_smallest_half_point_improvement(payload: dict[str, Any], rules: Rules) -> None:
    for item in payload["scores"]:
        item["score"] = 3.4
    card = run(payload, rules)
    assert card.verdict == "PIVOT"
    change, = card.what_would_make_go.changes
    assert change.new_dimension_score == 3.9
    assert change.new_verdict == "GO"


def test_challenge_penalties_ignore_unsupported_and_score_deduction_is_capped(
    payload: dict[str, Any], rules: Rules
) -> None:
    payload["objections"] = [
        {"claim_id": str(index), "dimension": "competition", "supported": True, "evidence_ids": ["card_b#c0"]}
        for index in range(3)
    ]
    payload["objections"].append(
        {"claim_id": "unsupported", "dimension": "risk", "supported": False, "evidence_ids": []}
    )
    scores = {score.dimension: score for score in run(payload, rules).scores}
    assert scores[Dimension.COMPETITION].score == 1
    assert scores[Dimension.COMPETITION].confidence == 0.4
    assert scores[Dimension.RISK].score == 3.5


def test_api_serves_card_and_preview_and_rejects_malformed_citations(payload: dict[str, Any]) -> None:
    async def check_api() -> None:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            assert (await client.get("/health")).json() == {"status": "alive"}
            assert (await client.get("/ready")).status_code == 200
            verdict = await client.post("/verdict", json=payload)
            assert verdict.status_code == 200
            assert verdict.json()["evidence"][0]["url"] == "https://example.com/discussion"
            preview = await client.post("/whatif", json=payload)
            assert preview.status_code == 200
            assert preview.json() == verdict.json()["what_would_make_go"]

            payload["scores"][0]["evidence_ids"] = ["phantom#c0"]
            assert (await client.post("/verdict", json=payload)).status_code == 422
            payload["scores"][0]["evidence_ids"] = []
            assert (await client.post("/verdict", json=payload)).status_code == 422

    asyncio.run(check_api())
