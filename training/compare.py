"""Compare base/tuned/hosted scorers on disjoint, human-checked examples."""

import argparse
import hashlib
import json
from pathlib import Path
from statistics import mean
from time import monotonic
from typing import Any

import httpx
from pydantic import ValidationError

from services.scoring_contracts import ModelJudgment, ScoreRequest

from .labels import read_rows
from .review import checked_label


def checked_holdout(review: Path, training: Path) -> list[dict[str, Any]]:
    train_rows = read_rows(training)
    if len(train_rows) < 300 or any(not row.get("idea_id") for row in train_rows):
        raise ValueError("Supply the exact exported training JSONL with at least 300 rows.")
    train_ideas = {row["idea_id"] for row in train_rows}
    source = read_rows(review)
    rows = []
    identifiers = set()
    for row in source:
        if row.get("split") != "review" or row.get("idea_id") in train_ideas:
            raise ValueError("Every review example must be from a held-out idea, absent from training.")
        if row.get("label_origin") == "synthetic-rubric-fixture":
            raise ValueError("Synthetic rubric fixtures cannot serve as human-checked references.")
        request = ScoreRequest.model_validate(row["request"])
        identifier = (row["idea_id"], request.dimension.value)
        if identifier in identifiers:
            raise ValueError(f"Duplicate review example: {identifier}.")
        identifiers.add(identifier)
        reviewer = row.get("reviewed_by")
        if isinstance(reviewer, str) and reviewer.strip() and row.get("label") is not None:
            checked_label(request, row["label"])
            rows.append(row)
    if len(rows) < 60:
        raise ValueError(f"Comparison requires 60 unique human-checked rows; found {len(rows)}.")
    return rows


def compare(
    url: str, rows: list[dict[str, Any]], expected_model: str,
    *, transport: httpx.BaseTransport | None = None,
    attempts: dict[str, dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    observations = {}
    latencies = []
    valid = 0
    wrong_model = 0
    with httpx.Client(base_url=url, timeout=60, trust_env=False, transport=transport) as client:
        for row in rows:
            request = ScoreRequest.model_validate(row["request"])
            expected = ModelJudgment.model_validate(row["label"])
            identifier = f"{row['idea_id']}:{request.dimension.value}"
            attempt = {"expected_score": expected.score, "human_citations": expected.evidence_ids,
                       "rubric_version": request.rubric_version, "status": "request_failed"}
            if attempts is not None:
                attempts[identifier] = attempt
            started = monotonic()
            try:
                response = client.post("/score", json=request.model_dump(mode="json")).raise_for_status()
                observed = ModelJudgment.model_validate_json(response.content)
            except httpx.HTTPStatusError as error:
                attempt["http_status"] = error.response.status_code
                continue
            except httpx.RequestError:
                continue
            except ValidationError:
                attempt["status"] = "invalid_response"
                continue
            finally:
                latency = round((monotonic() - started) * 1000)
                latencies.append(latency)
                attempt["latency_ms"] = latency
            valid += 1
            attempt["observed_model"] = observed.model
            if observed.model != expected_model:
                attempt["status"] = "wrong_model"
                wrong_model += 1
                continue
            try:
                checked_label(request, observed.model_dump(mode="json"))
            except ValueError:
                attempt["status"] = "invalid_judgment"
                continue
            error = abs(expected.score - observed.score)
            observations[identifier] = {
                "observed_score": observed.score, "expected_score": expected.score,
                "absolute_error": error, "rubric_version": request.rubric_version,
                "observed_citations": observed.evidence_ids, "human_citations": expected.evidence_ids,
            }
            attempt.update(observations[identifier], status="scored")
    errors = [float(item["absolute_error"]) for item in observations.values()]
    return {
        "model": expected_model,
        "rows": len(rows),
        "valid_response_rate": valid / len(rows),
        "unexpected_model_responses_excluded": wrong_model,
        "validated_coverage": len(errors) / len(rows),
        "mean_absolute_error": mean(errors) if errors else None,
        "within_one_point": sum(error <= 1 for error in errors) / len(errors) if errors else None,
        "mean_latency_ms_including_failures": mean(latencies),
        "verified_cost_per_score": None,
    }, observations


def summarize(reports: dict, observations: dict) -> dict:
    common = set.intersection(*(set(rows) for rows in observations.values()))
    paired = {
        name: mean(rows[key]["absolute_error"] for key in common) if common else None
        for name, rows in observations.items()
    }
    worse = [
        (float(observations["tuned"][key]["absolute_error"]) - float(observations["base"][key]["absolute_error"]), key)
        for key in common
        if observations["tuned"][key]["absolute_error"] > observations["base"][key]["absolute_error"]
    ]
    example = None
    if worse:
        delta, key = max(worse)
        example = {
            "case": key, "increase_in_absolute_error": delta,
            **{name: rows[key] for name, rows in observations.items()},
        }
    if len(common) < 60:
        conclusion = "Inconclusive: fewer than 60 comparable human-checked responses across all three models."
    elif paired["tuned"] < paired["base"]:
        conclusion = "Tuned improved mean absolute error over base on the common reviewed set."
    elif paired["tuned"] > paired["base"]:
        conclusion = "Tuned worsened mean absolute error versus base on the common reviewed set."
    else:
        conclusion = "Tuned tied base mean absolute error on the common reviewed set."
    return {
        "models": reports, "paired_rows": len(common), "paired_mean_absolute_error": paired,
        "conclusion": conclusion, "fine_tuning_regression_example": example,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("review", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--training", type=Path, required=True)
    for key in ("base", "tuned", "hosted"):
        parser.add_argument(f"--{key}-url", required=True)
        parser.add_argument(f"--{key}-model", required=True)
    args = parser.parse_args()
    kinds = ("base", "tuned", "hosted")
    models = {name: getattr(args, f"{name}_model") for name in kinds}
    destinations = {name: getattr(args, f"{name}_url").rstrip("/") for name in kinds}
    if len(set(models.values())) != 3 or len(set(destinations.values())) != 3:
        parser.error("Use three distinct endpoints and three distinct expected model identities.")
    if args.output.resolve() in {args.review.resolve(), args.training.resolve()}:
        parser.error("Output cannot overwrite the training or review inputs.")
    try:
        rows = checked_holdout(args.review, args.training)
    except (OSError, ValueError, KeyError) as exc:
        raise SystemExit(str(exc)) from exc
    reports = {}
    observations = {}
    attempts: dict[str, dict[str, dict[str, Any]]] = {name: {} for name in kinds}
    for name in kinds:
        reports[name], observations[name] = compare(destinations[name], rows, models[name], attempts=attempts[name])
    report = summarize(reports, observations) | {
        "review_sha256": hashlib.sha256(args.review.read_bytes()).hexdigest(),
        "training_sha256": hashlib.sha256(args.training.read_bytes()).hexdigest(),
        "checked_rows": len(rows),
        "per_example": attempts,
    }
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(report, file, indent=2)
        file.write("\n")


if __name__ == "__main__":
    main()
