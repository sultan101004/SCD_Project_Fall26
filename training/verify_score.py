"""Verify a scorer uses the expected model on a genuine held-out request."""
import argparse
import json
from pathlib import Path

import httpx

from services.scoring_contracts import ScoreRequest

from .labels import read_rows
from .review import checked_label


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("holdout", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--url", required=True)
    parser.add_argument("--model", required=True)
    args = parser.parse_args()
    try:
        row = next((row for row in read_rows(args.holdout) if row["split"] == "review"
                    and row["label"] is not None and row["reviewed_by"]), None)
        if row is None:
            raise ValueError("No human-reviewed holdout example is available.")
        request = ScoreRequest.model_validate(row["request"])
        checked_label(request, row["label"])
        with httpx.Client(base_url=args.url, timeout=60, trust_env=False) as client:
            response = client.post("/score", json=request.model_dump(mode="json")).raise_for_status()
        judgment = checked_label(request, response.json())
        if judgment.model != args.model:
            raise ValueError(f"Observed {judgment.model!r}, expected {args.model!r}.")
        with args.output.open("x", encoding="utf-8") as file:
            json.dump({"idea_id": row["idea_id"], "dimension": request.dimension.value,
                       "judgment": judgment.model_dump(mode="json")}, file, indent=2)
            file.write("\n")
    except (OSError, ValueError, httpx.HTTPError) as exc:
        raise SystemExit(str(exc)) from None


if __name__ == "__main__":
    main()
