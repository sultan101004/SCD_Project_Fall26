"""Review draft judgments against their public evidence without editing JSONL by hand."""

import argparse
import json
from pathlib import Path
from typing import Any

from services.scorer.judge import RUBRICS
from services.scoring_contracts import ModelJudgment, ScoreRequest

from .labels import checkpoint, label_file_lock, read_rows


def checked_label(request: ScoreRequest, label: dict[str, Any]) -> ModelJudgment:
    judgment = ModelJudgment.model_validate(label)
    if judgment.score * 2 != round(judgment.score * 2):
        raise ValueError("Use a whole or half-point score.")
    if not set(judgment.evidence_ids) <= {card.evidence_id for card in request.evidence}:
        raise ValueError("Every citation must match an evidence ID displayed above.")
    return judgment


def show(request: ScoreRequest, label: dict[str, Any] | None) -> None:
    print(f"\n{request.idea.title}  |  {request.dimension.value}")
    print(f"{request.idea.problem}\nTarget users: {request.idea.target_users}")
    for level in RUBRICS[request.dimension]["levels"]:
        print(f"  {level['score']}: {level['anchor']}")
    for card in request.evidence:
        print(f"\n[{card.evidence_id}] {card.title or card.card_id}\n{card.url}\n{card.quote or ''}")
    if label is not None:
        print(f"\nDraft judgment\n{json.dumps(label, indent=2, ensure_ascii=False)}")


def revise(label: dict[str, Any]) -> dict[str, Any]:
    score = input("Score (Enter keeps the draft): ").strip()
    confidence = input("Confidence (Enter keeps the draft): ").strip()
    citations = input("Evidence IDs separated by commas (Enter keeps the draft): ").strip()
    reason = input("Reason (Enter keeps the draft): ").strip()
    return label | {
        "score": float(score) if score else label["score"],
        "confidence": float(confidence) if confidence else label["confidence"],
        "evidence_ids": [item.strip() for item in citations.split(",")] if citations else label["evidence_ids"],
        "reason": reason or label["reason"],
    }


def enter_label() -> dict[str, Any]:
    return {
        "model": "human-review",
        "score": float(input("Score (0–5, whole or half point): ").strip()),
        "confidence": float(input("Confidence (0–1): ").strip()),
        "evidence_ids": [
            item.strip() for item in input("Evidence IDs, separated by commas: ").split(",") if item.strip()
        ],
        "reason": input("Reason grounded in the evidence: ").strip(),
    }


def review(path: Path, reviewer: str, limit: int | None = None, *, blind: bool = False, split: str = "review") -> int:
    rows = read_rows(path)
    if any(row["split"] != split for row in rows):
        raise ValueError(f"Select the separate {split} review file.")
    pending = [row for row in rows if not row["reviewed_by"]]
    checked = 0
    for row in pending:
        request = ScoreRequest.model_validate(row["request"])
        label = None if blind else row["label"]
        show(request, label)
        while True:
            prompt = "[n] Enter human score, [s] Skip, [q] Quit: "
            if label is not None:
                prompt = "[a] Accept, [e] Edit, " + prompt
            answer = input(prompt).strip().lower()
            if answer == "q":
                return checked
            if answer == "s":
                break
            if answer not in {"a", "e", "n"} or (answer in {"a", "e"} and label is None):
                continue
            try:
                if answer == "n":
                    proposed = enter_label()
                else:
                    assert label is not None
                    proposed = revise(label) if answer == "e" else label
                judgment = checked_label(request, proposed)
            except ValueError as error:
                print(error)
                continue
            if answer == "e" and input("Save this correction and mark as checked? [y/N] ").strip().lower() != "y":
                continue
            if answer == "n" and input("Save this human score? [y/N] ").strip().lower() != "y":
                continue
            row["label"] = judgment.model_dump(mode="json")
            row["reviewed_by"] = reviewer
            checkpoint(path, rows)
            checked += 1
            print(f"Saved {request.dimension.value}.")
            break
        if checked == limit:
            break
    return checked


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("review_file", type=Path)
    parser.add_argument("--reviewer", required=True)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--split", choices=["train", "review"], default="review")
    parser.add_argument("--blind", action="store_true", help="Hide model drafts; record only independently entered scores.")
    args = parser.parse_args()
    if not args.reviewer.strip() or (args.limit is not None and args.limit < 1):
        parser.error("Use a reviewer name and a positive limit.")
    with label_file_lock(args.review_file):
        try:
            checked = review(args.review_file, args.reviewer.strip(), args.limit, blind=args.blind, split=args.split)
        except (EOFError, KeyboardInterrupt):
            raise SystemExit("\nStopped. Previously checked rows are saved.") from None
        except ValueError as error:
            raise SystemExit(str(error)) from None
    print(f"Checked {checked} rows in this session.")


if __name__ == "__main__":
    main()
