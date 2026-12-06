"""Replay a saved verdict or compare two rulesets using student-reviewed verdicts."""

import argparse
import asyncio
import json
from pathlib import Path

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


def calibrate(source: Path, baseline: Rules, candidate: Rules) -> dict[str, object]:
    cases = [
        ReviewedVerdict.model_validate_json(line)
        for line in source.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    if not cases or any(not case.reviewed_by.strip() for case in cases):
        raise ValueError("Provide a set of verdicts independently reviewed by a student.")
    if len({case.request.run_id for case in cases}) != len(cases):
        raise ValueError("Each reviewed validation run must appear only once.")
    return {"cases": len(cases), "before": confusion(cases, baseline), "after": confusion(cases, candidate)}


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
    args = parser.parse_args()

    try:
        if args.command == "replay":
            report = replay(CompletedRun.model_validate_json(args.run.read_bytes()), read_rules(args.rules))
        else:
            report = calibrate(args.reviews, read_rules(args.before), read_rules(args.after))
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from None
    print(json.dumps(report, indent=2))
    if args.command == "replay" and not report["exact_match"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
