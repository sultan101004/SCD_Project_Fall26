"""Label a draft set with the configured hosted scorer and export checked labels for training."""

import argparse
import asyncio
import json
from pathlib import Path

from services.scorer.judge import (
    SYSTEM,
    build_prompt,
    completer_from_environment,
    judge,
)
from services.scoring_contracts import ModelJudgment, ScoreRequest

from .prepare import write_rows


async def label(source: Path, output: Path) -> None:
    completer = completer_from_environment()
    if completer is None:
        raise SystemExit("Configure ANTHROPIC_API_KEY before generating hosted draft labels.")
    rows = [json.loads(line) for line in source.read_text().splitlines() if line.strip()]
    for row in rows:
        if row["label"] is None:
            result = await judge(completer, ScoreRequest.model_validate(row["request"]))
            if result is not None:
                row["label"] = result.model_dump(mode="json")
    write_rows(output, rows)
    print(f"Labelled {sum(row['label'] is not None for row in rows)} of {len(rows)} rows.")


def export(source: Path, output: Path, review: bool) -> None:
    selected = []
    for line in source.read_text().splitlines():
        row = json.loads(line)
        if row["split"] != ("review" if review else "train"):
            raise ValueError("Training and review inputs must use separate ideas.")
        if row["label"] is None or (review and not row["reviewed_by"]):
            continue
        request = ScoreRequest.model_validate(row["request"])
        result = ModelJudgment.model_validate(row["label"])
        if not set(result.evidence_ids) <= {card.evidence_id for card in request.evidence}:
            raise ValueError(f"Invalid citation for {row['idea_id']} / {request.dimension}")
        selected.append({
            "idea_id": row["idea_id"],
            "messages": [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": build_prompt(request)},
                {"role": "assistant", "content": result.model_dump_json(exclude={"model"})},
            ],
        })
    minimum = 60 if review else 300
    if len(selected) < minimum:
        raise SystemExit(f"Need {minimum} {'human-checked' if review else 'labelled training'} rows. Have {len(selected)}.")
    write_rows(output, selected)
    print(f"Exported {len(selected)} examples.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("label", "export-train", "export-review"))
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.command == "label":
        asyncio.run(label(args.source, args.output))
    else:
        export(args.source, args.output, review=args.command == "export-review")


if __name__ == "__main__":
    main()
