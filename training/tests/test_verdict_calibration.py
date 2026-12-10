import json
from pathlib import Path

import pytest

from eval.verdict import DEFAULT_RULES, read_rules, select_and_check
from services.verdict.contracts import Verdict


def test_threshold_selection_is_non_leaking_and_prefers_baseline_on_a_tie(tmp_path):
    repo = Path(__file__).resolve().parents[2]
    request = json.loads((repo / "examples" / "worked_example.json").read_text())
    files = [tmp_path / item for item in ("tuning.jsonl", "holdout.jsonl", "training.jsonl")]
    files[2].write_text('{"idea_id":"train-only"}\n')
    for label, path in zip(("tune", "held"), files[:2]):
        path.write_text("".join(json.dumps({
            "reviewed_by": "synthetic unit-test fixture",
            "expected": verdict.value,
            "request": request | {"idea_id": f"{label}-{index}", "run_id": f"{label}-{index}"},
        }) + "\n" for index, verdict in enumerate(Verdict)))
    baseline = read_rules(DEFAULT_RULES)
    candidate = baseline.model_copy(update={"version": "threshold-test-candidate"})
    report = select_and_check(*files, baseline, [candidate])
    assert report["selected_rules_version"] == baseline.version
    assert report["holdout_cases"] == len(Verdict)
    with pytest.raises(ValueError, match="disjoint"):
        select_and_check(files[0], files[0], files[2], baseline, [candidate])
