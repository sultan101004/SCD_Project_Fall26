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


def test_can_collect_independent_human_label_without_hosted_draft(tmp_path, monkeypatch):
    from pathlib import Path

    from training.labels import read_rows

    source = Path(__file__).resolve().parents[1] / "data" / "review.jsonl"
    path = tmp_path / "human-review.jsonl"
    path.write_text(source.read_text())
    evidence_id = read_rows(path)[0]["request"]["evidence"][0]["evidence_id"]
    answers = iter(["n", "2", "0.7", evidence_id, "Synthetic test judgment.", "y"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    assert review(path, "test reviewer", limit=1, blind=True) == 1
    first = read_rows(path)[0]
    assert first["reviewed_by"] == "test reviewer"
    assert first["label"]["model"] == "human-review"
    assert first["label"]["evidence_ids"] == [evidence_id]
