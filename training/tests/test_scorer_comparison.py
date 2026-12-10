import json
from pathlib import Path

import httpx
import pytest

from training.compare import checked_holdout, compare, summarize


def sample() -> dict:
    path = Path(__file__).resolve().parents[1] / "data" / "review.jsonl"
    row = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
    row["label"] = {
        "model": "human-reviewed", "score": 2, "confidence": .7, "reason": "Training test fixture.",
        "evidence_ids": [row["request"]["evidence"][0]["evidence_id"]],
    }
    return row


def test_real_draft_is_not_mistaken_for_human_review(tmp_path):
    raw_path = Path(__file__).resolve().parents[1] / "data" / "review.jsonl"
    training = tmp_path / "training.jsonl"
    training.write_text('{"idea_id":"example"}\n' * 300)
    with pytest.raises(ValueError, match="found 0"):
        checked_holdout(raw_path, training)
    training.write_text(json.dumps({"idea_id": sample()["idea_id"]}) + "\n" + training.read_text())
    with pytest.raises(ValueError, match="held-out idea"):
        checked_holdout(raw_path, training)


def test_fallback_model_response_is_excluded():
    row = sample()
    response = row["label"] | {"model": "hosted-fallback"}
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=response))
    attempts = {}
    metrics, results = compare("http://local", [row], "tuned", transport=transport, attempts=attempts)
    assert metrics["valid_response_rate"] == 1
    assert metrics["unexpected_model_responses_excluded"] == 1
    assert results == {}
    attempt = next(iter(attempts.values()))
    assert attempt["status"] == "wrong_model"
    assert attempt["observed_model"] == "hosted-fallback"
    assert attempt["latency_ms"] >= 0


def test_shared_sample_needed_for_a_conclusion_and_regression_is_grounded():
    observations = {
        name: {"same": {"absolute_error": error}}
        for name, error in [("base", 0), ("tuned", 1), ("hosted", .5)]
    }
    result = summarize({}, observations)
    assert result["paired_rows"] == 1
    assert result["conclusion"].startswith("Inconclusive")
    assert result["fine_tuning_regression_example"]["increase_in_absolute_error"] == 1
