"""Stage Groq training drafts and validate them separately from human reviews."""
import argparse
import hashlib
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from services.scoring_contracts import ScoreRequest

from .labels import read_rows
from .review import checked_label
from .section_e import index

SOURCE = Path("training/data/train.jsonl")
MODEL = "openai/gpt-oss-120b"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path: Path, rows: list) -> None:
    with path.open("x", encoding="utf-8") as file:
        for row in rows:
            file.write(json.dumps(row, ensure_ascii=False) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("audit", "validate"))
    parser.add_argument("draft", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if (args.action == "validate") != bool(args.output):
        parser.error("Supply --output only when validating.")
    original = index(read_rows(SOURCE), "train")
    drafts = index(read_rows(args.draft), "train")
    if drafts.keys() != original.keys() or any(row["request"] != original[key]["request"] for key, row in drafts.items()):
        raise SystemExit("Draft rows must match the original training requests.")
    counts: Counter[str] = Counter()
    examples: list[dict] = []
    accepted = []
    checked_at = datetime.now(UTC).isoformat()
    source_hash, draft_hash = digest(SOURCE), digest(args.draft)
    for key, row in drafts.items():
        label = row["label"]
        status = "missing_label" if label is None else "valid_machine_label"
        try:
            if row.get("reviewed_by"):
                status = "unexpected_human_review"
            elif label is not None:
                judgment = checked_label(ScoreRequest.model_validate(row["request"]), label)
                if judgment.model != MODEL:
                    status = "unexpected_model"
        except ValueError:
            status = "invalid_judgment"
        counts[status] += 1
        if status != "valid_machine_label" and len(examples) < 3:
            examples.append({"idea_id": key[0], "dimension": key[1], "status": status})
        accepted.append(original[key] | {
            "label": label if status == "valid_machine_label" else None,
            "reviewed_by": None,
            "label_origin": "groq-machine-validated" if status == "valid_machine_label" else None,
            "label_provenance": {
                "provider": "Groq", "model": MODEL, "source_sha256": source_hash,
                "draft_sha256": draft_hash, "validated_at": checked_at,
            } if status == "valid_machine_label" else None,
        })
    if args.output:
        save(args.output, accepted)
    print(json.dumps({"source_sha256": source_hash, "draft_sha256": draft_hash,
                      "counts": dict(counts), "examples": examples}, indent=2))


if __name__ == "__main__":
    main()
