from pathlib import Path

import pytest

from training.labels import checkpoint, read_rows
from training.review import review


def test_review_only_marks_an_explicitly_accepted_row(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = Path(__file__).resolve().parents[1] / "data" / "review.jsonl"
    rows = read_rows(source)[:2]
    for row in rows:
        row["label"] = {
            "score": 2, "confidence": 0.6, "evidence_ids": [row["request"]["evidence"][0]["evidence_id"]],
            "reason": "Valid fixture judgment.", "model": "fixture",
        }
    path = tmp_path / "review.jsonl"
    checkpoint(path, rows)
    decisions = iter(("s", "a"))
    monkeypatch.setattr("builtins.input", lambda _: next(decisions))

    assert review(path, "Test reviewer", 1) == 1
    assert [row["reviewed_by"] for row in read_rows(path)] == [None, "Test reviewer"]
