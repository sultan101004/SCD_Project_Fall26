"""Exercise the scoring and calibration workflows on explicitly fictional fixtures."""

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from eval.verdict import DEFAULT_RULES, read_rules
from services.scorer.judge import RUBRICS
from services.scoring_contracts import ModelJudgment, ScoredIdea, ScoreRequest
from services.verdict.contracts import (
    Dimension,
    DimensionScore,
    Evidence,
    GateFacts,
    Goal,
    Rules,
    Verdict,
    VerdictRequest,
)
from services.verdict.engine import evaluate
from training.prepare import write_rows
from training.review import checked_label

ROOT = Path(__file__).resolve().parents[1]
TOPICS = (
    "Offline note indexing", "Tile editor", "Budget planning", "Study rooms", "Team scheduling",
    "Accessible forms", "Inventory tagging", "Travel planning", "Lab booking", "Workflow checklists",
)
# Expected verdicts are authored from the scenario design before either ruleset is run.
TUNING_CASES = (
    ("ready prototype", 4.0, None, Verdict.GO),
    ("limited novelty pilot", 3.5, None, Verdict.PIVOT),
    ("limited coverage pilot", 3.5, None, Verdict.PIVOT),
    ("earlier prototype needed", 3.0, None, Verdict.PIVOT),
    ("weak value proposition", 2.0, None, Verdict.NO_GO),
    ("insufficient independent reports", 4.5, "evidence", Verdict.INSUFFICIENT),
    ("delivery exceeds term", 4.5, "time", Verdict.NO_GO),
    ("permission unavailable", 4.5, "risk", Verdict.NO_GO),
)
HOLDOUT_CASES = (
    ("approved campus pilot", 3.75, None, Verdict.GO),
    ("offline rehearsal recommended", 3.55, None, Verdict.PIVOT),
    ("scope still too broad", 3.2, None, Verdict.PIVOT),
    ("single-purpose trial accepted", 3.85, None, Verdict.GO),
    ("no clear benefit for target users", 2.25, None, Verdict.NO_GO),
    ("corroboration unavailable", 4.0, "evidence", Verdict.INSUFFICIENT),
    ("small team exceeds its hours", 3.9, "time", Verdict.NO_GO),
    ("required usage rights denied", 4.6, "risk", Verdict.NO_GO),
)


def training_fixtures(split: str, count: int) -> list[dict[str, Any]]:
    rows = []
    namespace = "synthetic-labels"
    for index in range(count):
        topic = TOPICS[index % len(TOPICS)]
        idea_id = f"{namespace}/{split}/{index + 1}"
        idea = ScoredIdea(
            title=f"Fictional {topic.lower()} prototype {index + 1}",
            problem=f"Exercise the scoring rubric for a fictional {topic.lower()} student prototype.",
            target_users="Fictional students in a rubric test case.",
        )
        for axis, dimension in enumerate(Dimension):
            rubric = RUBRICS[dimension]
            level = rubric["levels"][(index + 2 * axis + (split == "review")) % len(rubric["levels"])]
            card_id = f"{idea_id}/{dimension.value}"
            card = Evidence(
                card_id=card_id, evidence_id=f"{card_id}#c0", source="synthetic",
                independence_key=card_id, url="https://example.org/",
                title="Fictional rubric scenario",
                quote=level["example"],
            )
            request = ScoreRequest(
                dimension=dimension, rubric_version=f"{dimension.value}@{rubric['version']}",
                idea=idea, evidence=[card],
                baseline=DimensionScore(
                    dimension=dimension, score=None, confidence=0, evidence_ids=[],
                    reason="Synthetic fixture without a prior score.", rubric_version="fixture@v1", model="unscored",
                ),
            )
            judgment = ModelJudgment(
                score=level["score"], confidence=1, evidence_ids=[card.evidence_id],
                reason=f"Synthetic rubric anchor: {level['anchor']}", model="synthetic-rubric-fixture",
            )
            if split == "review":
                checked = checked_label(request, judgment.model_dump(mode="json"))
                matched_anchor = next(item for item in rubric["levels"] if item["example"] == card.quote)
                if checked.score != matched_anchor["score"]:
                    raise ValueError(f"Rubric anchor mismatch for {card_id}")
            rows.append({
                "idea_id": idea_id, "split": split, "label_origin": "synthetic-rubric-fixture",
                "request": request.model_dump(mode="json"), "label": judgment.model_dump(mode="json"),
                "reviewed_by": None,
                "verification": "automated-schema-citation-and-anchor" if split == "review" else None,
            })
    return rows


@dataclass(frozen=True)
class SyntheticCase:
    name: str
    expected: Verdict
    request: VerdictRequest


def calibration_fixtures(split: str, goal: Goal) -> list[SyntheticCase]:
    fixture = VerdictRequest.model_validate_json((ROOT / "examples/worked_example.json").read_bytes())
    cases = []
    scenarios = TUNING_CASES if split == "tuning" else HOLDOUT_CASES
    for index, (title, score, blocker, expected) in enumerate(scenarios):
        idea_id = f"synthetic-verdicts/{split}/{index + 1}"
        available_hours = 60 if blocker == "time" else 120
        evidence = fixture.evidence[:2] if blocker == "evidence" else fixture.evidence
        facts = GateFacts(
            estimated_hours=90, risk_blocker="Fictional required permission denied" if blocker == "risk" else None,
            duplicate_product=None,
        )
        request = VerdictRequest(
            idea_id=idea_id, run_id=f"{idea_id}/run", version=1,
            profile=fixture.profile.model_copy(update={"goal": goal, "available_hours": available_hours}),
            facts=facts, rubric_set_version="synthetic-fixtures@v1", evidence=evidence,
            scores=[
                DimensionScore(
                    dimension=item.dimension, score=score, confidence=0.9,
                    evidence_ids=[evidence[0].evidence_id], reason=f"Fictional case: {title}",
                    rubric_version="synthetic-fixtures@v1", model="synthetic-fixture",
                )
                for item in fixture.scores
            ],
        )
        cases.append(SyntheticCase(title, expected, request))
    return cases


def matrix(cases: list[SyntheticCase], rules: Rules) -> dict[str, Any]:
    counts = {expected.value: dict.fromkeys((result.value for result in Verdict), 0) for expected in Verdict}
    for case in cases:
        actual = evaluate(case.request, rules).verdict
        counts[case.expected.value][actual.value] += 1
    return {
        "rules_version": rules.version,
        "matches": sum(counts[label.value][label.value] for label in Verdict),
        "expected_fixture_rows_predicted_columns": counts,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_dir", type=Path)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)

    training_rows = training_fixtures("train", 50)
    checked_rows = training_fixtures("review", 10)
    write_rows(args.output_dir / "synthetic-train.jsonl", training_rows)
    write_rows(args.output_dir / "synthetic-automated-checks.jsonl", checked_rows)
    tuning = calibration_fixtures("tuning", Goal.PORTFOLIO)
    holdout = calibration_fixtures("holdout", Goal.COURSE_PROJECT)
    baseline = read_rules(DEFAULT_RULES)
    candidate = baseline.model_copy(update={
        "version": "synthetic-go72@v1", "thresholds": baseline.thresholds.model_copy(update={"T_go": 72}),
    })
    before = matrix(tuning, baseline)
    trial = matrix(tuning, candidate)
    selected = candidate if trial["matches"] > before["matches"] else baseline
    for name, cases in (("tuning", tuning), ("holdout", holdout)):
        write_rows(args.output_dir / f"synthetic-verdict-{name}.jsonl", [{
            "origin": "authored-synthetic-test-expectation", "case": case.name, "expected": case.expected.value,
            "request": case.request.model_dump(mode="json"),
        } for case in cases])
    report = {
        "provenance": "Fictional rubric and verdict fixtures. No human reviewers or field observations.",
        "training_fixture_labels": len(training_rows), "automated_fixture_checks": len(checked_rows),
        "human_reviewed_count": 0, "tuning_cases": len(tuning), "holdout_cases": len(holdout),
        "tuning": [before, trial], "selected_rules_version": selected.version,
        "holdout": {"baseline": matrix(holdout, baseline), "selected": matrix(holdout, selected)},
        "production_rules_changed": False,
    }
    (args.output_dir / "synthetic-results.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
