"""Measure three /score endpoints on human-checked scoring requests."""

import argparse
import json
from pathlib import Path
from statistics import mean
from time import monotonic
from typing import Any

import httpx
from pydantic import ValidationError

from services.scoring_contracts import ModelJudgment, ScoreRequest


def compare(url: str, rows: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, float]]:
    errors = {}
    latencies = []
    valid = 0
    with httpx.Client(base_url=url, timeout=30, trust_env=False) as client:
        for row in rows:
            request = ScoreRequest.model_validate(row["request"])
            expected = ModelJudgment.model_validate(row["label"])
            started = monotonic()
            try:
                response = client.post("/score", json=request.model_dump(mode="json")).raise_for_status()
                observed = ModelJudgment.model_validate_json(response.content)
            except (httpx.HTTPError, ValidationError):
                continue
            finally:
                latencies.append(round((monotonic() - started) * 1000))
            valid += 1
            if set(observed.evidence_ids) <= {card.evidence_id for card in request.evidence}:
                errors[f"{row['idea_id']}:{request.dimension.value}"] = abs(expected.score - observed.score)
    return {
        "rows": len(rows), "valid_response_rate": valid / len(rows),
        "valid_citation_rate": len(errors) / len(rows),
        "mean_absolute_error": mean(errors.values()) if errors else None,
        "within_one_point": sum(error <= 1 for error in errors.values()) / len(errors) if errors else None,
        "mean_latency_ms": mean(latencies), "cost_per_score": None,
    }, errors


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("review", type=Path)
    parser.add_argument("output", type=Path)
    for key in ("base", "tuned", "hosted"):
        parser.add_argument(f"--{key}-url", required=True)
    args = parser.parse_args()
    rows = [
        row for line in args.review.read_text().splitlines()
        if line.strip() and (row := json.loads(line))["reviewed_by"] and row["label"] is not None
    ]
    identifiers = {(row["idea_id"], row["request"]["dimension"]) for row in rows}
    if len(identifiers) < 60 or len(rows) != len(identifiers) or any(row["split"] != "review" for row in rows):
        raise SystemExit("Comparison requires at least 60 unique human-checked held-out examples.")
    base, base_errors = compare(args.base_url, rows)
    tuned, tuned_errors = compare(args.tuned_url, rows)
    hosted, _ = compare(args.hosted_url, rows)
    worse = [
        (key, tuned_errors[key] - base_errors[key])
        for key in tuned_errors.keys() & base_errors.keys() if tuned_errors[key] > base_errors[key]
    ]
    report = {"base": base, "tuned": tuned, "hosted": hosted, "fine_tuning_regression_example": max(
        worse, key=lambda row: (row[1], row[0]), default=None,
    )}
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
