"""Replay a saved verdict or compare two rulesets using student-reviewed verdicts."""

import argparse
import asyncio
import hashlib
import json
from pathlib import Path
from typing import cast

from services.orchestrator.api import original_idea_request
from services.orchestrator.assist import assist_scores
from services.scoring_contracts import ModelJudgment, ScoreRequest
from services.validation_contracts import ActiveRun, CompletedRun
from services.verdict.contracts import Contract, Label, Rules, Verdict, VerdictRequest
from services.verdict.engine import evaluate

DEFAULT_RULES = Path(__file__).resolve().parents[1] / "config" / "verdict.json"


class ReviewedVerdict(Contract):
    reviewed_by: Label
    expected: Verdict
    request: VerdictRequest


def replay(run: CompletedRun, rules: Rules) -> dict[str, object]:
    request = run.verdict_input
    if request is None:
        raise ValueError("Run a new validation to capture its verdict input.")
    reconstructed = None
    if run.replay_inputs is not None:
        trace = run.replay_inputs
        active = ActiveRun(run_id=run.run_id, profile=run.profile, idea=run.idea, challenged_run=run.challenged_run)
        reconstructed = original_idea_request(active, trace.idea, request.evidence)
        judgments = trace.hosted_judgments
        if judgments is not None:
            async def recorded_judge(score_request: ScoreRequest) -> ModelJudgment | None:
                return judgments[score_request.dimension]

            reconstructed = asyncio.run(assist_scores(
                reconstructed, trace.idea, request.evidence, recorded_judge, max_calls=len(judgments),
            ))
    upstream_match = reconstructed == request if reconstructed is not None else None
    result = evaluate(reconstructed if reconstructed is not None else request, rules)
    return {
        "run_id": str(run.run_id),
        "exact_match": result == run.verdict and upstream_match is not False,
        "upstream_inputs_match": upstream_match,
        "stored": run.verdict.model_dump(mode="json"),
        "replayed": result.model_dump(mode="json"),
    }


def confusion(cases: list[ReviewedVerdict], rules: Rules) -> dict[str, object]:
    matrix = {expected.value: dict.fromkeys((verdict.value for verdict in Verdict), 0) for expected in Verdict}
    results = []
    for case in cases:
        result = evaluate(case.request, rules)
        matrix[case.expected.value][result.verdict.value] += 1
        results.append({
            "idea_id": case.request.idea_id,
            "run_id": case.request.run_id,
            "expected": case.expected.value,
            "predicted": result.verdict.value,
            "score": result.score,
        })
    agreement = sum(matrix[verdict.value][verdict.value] for verdict in Verdict) / len(cases)
    return {
        "rules_version": rules.version,
        "rules": rules.model_dump(mode="json"),
        "human_rows_predicted_columns": matrix,
        "agreement": round(agreement, 4),
        "false_go_on_human_no_go": matrix[Verdict.NO_GO.value][Verdict.GO.value],
        "results": results,
    }


def read_reviews(source: Path) -> list[ReviewedVerdict]:
    cases = [
        ReviewedVerdict.model_validate_json(line)
        for line in source.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    if not cases or any(not case.reviewed_by.strip() for case in cases):
        raise ValueError("Provide a set of verdicts independently reviewed by a student.")
    if len({case.request.run_id for case in cases}) != len(cases):
        raise ValueError("Each reviewed validation run must appear only once.")
    return cases


def calibrate(source: Path, baseline: Rules, candidate: Rules) -> dict[str, object]:
    cases = read_reviews(source)
    return {"cases": len(cases), "before": confusion(cases, baseline), "after": confusion(cases, candidate)}


def select_and_check(
    tuning: Path, holdout: Path, training: Path, baseline: Rules, candidates: list[Rules],
) -> dict[str, object]:
    """Select on the labelled tuning set, then report before/after once on unseen ideas."""
    tune_cases = read_reviews(tuning)
    held_cases = read_reviews(holdout)
    tune_ideas = {case.request.idea_id for case in tune_cases}
    held_ideas = {case.request.idea_id for case in held_cases}
    trained = {
        json.loads(line)["idea_id"] for line in training.read_text(encoding="utf-8").splitlines() if line.strip()
    }
    if tune_ideas & held_ideas or (tune_ideas | held_ideas) & trained:
        raise ValueError("Tuning, held-out verdicts and model training must use disjoint idea IDs.")
    if {case.expected for case in tune_cases} != set(Verdict):
        raise ValueError("The tuning set must include a reviewed example of each verdict class.")
    if {case.expected for case in held_cases} != set(Verdict):
        raise ValueError("The holdout must include a reviewed example of each verdict class.")
    rulesets = [baseline, *candidates]
    versions = [rules.version for rules in rulesets]
    if len(versions) != len(set(versions)):
        raise ValueError("Baseline and candidate configurations must have unique rules versions.")
    tune_scores = [(rules, confusion(tune_cases, rules)) for rules in rulesets]
    winner, _ = min(
        tune_scores, key=lambda pair: (
            cast(int, pair[1]["false_go_on_human_no_go"]), -cast(float, pair[1]["agreement"]),
            pair[0].version != baseline.version, pair[0].version,
        ),
    )
    return {
        "selection_rule": "Minimize false GO on human NO-GO, then maximize agreement; ties retain baseline.",
        "tuning_cases": len(tune_cases),
        "holdout_cases": len(held_cases),
        "selected_rules_version": winner.version,
        "tuning_results": [score for _, score in tune_scores],
        "holdout": {"before": confusion(held_cases, baseline), "after": confusion(held_cases, winner)},
        "input_sha256": {label: hashlib.sha256(path.read_bytes()).hexdigest() for label, path in (
            ("tuning", tuning), ("holdout", holdout), ("training", training),
        )},
    }


def read_rules(path: Path) -> Rules:
    return Rules.model_validate_json(path.read_bytes())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    replay_parser = commands.add_parser("replay", help="Replay a completed validation run saved from the gateway")
    replay_parser.add_argument("run", type=Path)
    replay_parser.add_argument("--rules", type=Path, default=DEFAULT_RULES)
    calibration_parser = commands.add_parser("calibrate", help="Compare two rulesets on reviewed verdict JSONL")
    calibration_parser.add_argument("reviews", type=Path)
    calibration_parser.add_argument("--before", type=Path, default=DEFAULT_RULES)
    calibration_parser.add_argument("--after", type=Path, required=True)
    selection = commands.add_parser("select-and-check", help="Select a candidate on tuning, then check a disjoint holdout")
    selection.add_argument("--tuning", type=Path, required=True)
    selection.add_argument("--holdout", type=Path, required=True)
    selection.add_argument("--trained-on", type=Path, required=True)
    selection.add_argument("--before", type=Path, default=DEFAULT_RULES)
    selection.add_argument("--candidate", type=Path, action="append", required=True)
    args = parser.parse_args()

    try:
        if args.command == "replay":
            report = replay(CompletedRun.model_validate_json(args.run.read_bytes()), read_rules(args.rules))
        elif args.command == "calibrate":
            report = calibrate(args.reviews, read_rules(args.before), read_rules(args.after))
        else:
            report = select_and_check(
                args.tuning, args.holdout, args.trained_on, read_rules(args.before),
                [read_rules(path) for path in args.candidate],
            )
    except (OSError, ValueError, KeyError) as error:
        raise SystemExit(str(error)) from None
    print(json.dumps(report, indent=2))
    if args.command == "replay" and not report["exact_match"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
