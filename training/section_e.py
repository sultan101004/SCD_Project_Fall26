"""Audit the Section E inputs and prepare two blind review packets."""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from services.scorer.judge import RUBRICS
from services.scoring_contracts import ScoreRequest

from .labels import read_rows
from .prepare import write_rows
from .review import checked_label

DATA = Path("training/data")
REVIEWERS = ("student", "ammar")


def index(rows, split):
    indexed = {}
    for row in rows:
        idea_id = row["idea_id"]
        request = ScoreRequest.model_validate(row["request"])
        key = (idea_id, request.dimension.value)
        if row["split"] != split or not isinstance(idea_id, str) or not idea_id.strip() or key in indexed:
            raise ValueError(f"Invalid split or duplicate example: {key}.")
        indexed[key] = row
    return indexed


def audit():
    report = {}
    splits = {}
    for split, minimum in (("train", 300), ("review", 60)):
        source = DATA / f"{split}.jsonl"
        completed = DATA / f"{split}-human.jsonl"
        if not completed.exists():
            completed = DATA / f"{split}-labelled.jsonl"
        original = index(read_rows(source), split)
        saved = index(read_rows(completed), split) if completed.exists() else original
        if saved.keys() != original.keys() or any(row["request"] != original[key]["request"] for key, row in saved.items()):
            raise ValueError(f"{completed} does not match the original requests.")
        labels = Counter()
        reviewers = Counter()
        for row in saved.values():
            if row["label"] is not None:
                label = checked_label(ScoreRequest.model_validate(row["request"]), row["label"])
                labels[label.model] += 1
                if isinstance(row["reviewed_by"], str) and row["reviewed_by"].strip():
                    reviewers[row["reviewed_by"].strip()] += 1
            elif row["reviewed_by"]:
                raise ValueError("A row has a reviewer but no judgment.")
        splits[split] = {
            "ideas": {key[0] for key in original},
            "cards": {card["card_id"] for row in original.values() for card in row["request"]["evidence"]},
        }
        count = (labels if split == "train" else reviewers).total()
        report[split] = {
            "source_file": str(source), "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
            "audited_file": str(completed if completed.exists() else source),
            "audited_sha256": hashlib.sha256((completed if completed.exists() else source).read_bytes()).hexdigest(),
            "requests": len(original), "ideas": len(splits[split]["ideas"]), "labelled": labels.total(),
            "labels_by_model": dict(labels), "review_records": reviewers.total(),
            "review_records_by_name": dict(reviewers), "review_checks_remaining": max(0, 60 - reviewers.total()),
            "threshold": minimum, "remaining": max(0, minimum - count),
        }
    report["overlap"] = {key: sorted(splits["train"][key] & splits["review"][key]) for key in ("ideas", "cards")}
    if any(report["overlap"].values()):
        raise ValueError("The training and review sets share ideas or evidence cards.")
    return report


def packets(split):
    # Allocate whole ideas so each reviewer considers all six dimensions independently.
    source = index(read_rows(DATA / f"{split}.jsonl"), split)
    ideas = sorted({idea for idea, _ in source})
    return {
        reviewer: [row for (idea, _), row in source.items() if idea in ideas[slot::2][:6]]
        for slot, reviewer in enumerate(REVIEWERS)
    }


def prepare(directory, split):
    directory.mkdir(parents=True, exist_ok=True)
    for reviewer, rows in packets(split).items():
        machine = directory / f"{reviewer}.jsonl"
        sheet = directory / f"{reviewer}.md"
        if machine.exists() or sheet.exists():
            raise FileExistsError(f"Review packet already exists for {reviewer}.")
        write_rows(machine, [row | {"label": None, "reviewed_by": None} for row in rows])
        parts = [
            f"# Blind {split} review sheet for {reviewer}",
            "Review 30 or more examples. Score on the rubric’s 0–5 scale in whole or half points.",
            "Record confidence from 0 to 1, the evidence IDs you checked, and a reason. Skip unsupported rows.",
            f"Use the matching JSONL file with `python -m training.review ... --reviewer YOUR_NAME --limit 30 --blind --split {split}`.",
        ]
        last = None
        for row in rows:
            req = ScoreRequest.model_validate(row["request"])
            if row["idea_id"] != last:
                last = row["idea_id"]
                parts.extend([f"## {req.idea.title}", f"Idea ID — `{last}`", req.idea.problem,
                              f"Users — {req.idea.target_users}", f"Estimated hours — {req.idea.estimated_hours}"])
                for card in req.evidence:
                    parts.append(f"- `{card.evidence_id}` · {card.title or card.card_id} · <{card.url}>\n  {card.quote or ''}")
            anchors = "\n".join(f"- {level['score']} — {level['anchor']}" for level in RUBRICS[req.dimension]["levels"])
            parts.extend([f"### {req.dimension.value}", anchors,
                          "Score ___  |  Confidence ___  |  Evidence IDs ___  |  Reason ___"])
        sheet.write_text("\n\n".join(parts) + "\n", encoding="utf-8")


def merge(directory, split):
    combined = []
    names = set()
    for reviewer, original in packets(split).items():
        saved = index(read_rows(directory / f"{reviewer}.jsonl"), split)
        expected = index(original, split)
        if saved.keys() != expected.keys() or any(row["request"] != expected[key]["request"] for key, row in saved.items()):
            raise ValueError(f"Review inputs changed for {reviewer}.")
        checked = [row for row in saved.values() if row["reviewed_by"]]
        reviewers = {row["reviewed_by"].strip() for row in checked}
        if len(checked) < 30 or len(reviewers) != 1 or "" in reviewers or names & reviewers:
            raise ValueError("Each packet needs at least 30 checks signed by one distinct reviewer.")
        names.update(reviewers)
        for row in checked:
            checked_label(ScoreRequest.model_validate(row["request"]), row["label"])
        combined.extend(checked)
    source = index(read_rows(DATA / f"{split}.jsonl"), split)
    labelled = DATA / f"{split}-labelled.jsonl"
    if split == "train" and labelled.exists():
        audit()
        source = index(read_rows(labelled), split)
    source.update(index(combined, split))
    output = DATA / f"{split}-human.jsonl"
    with output.open("x", encoding="utf-8") as handle:
        for row in source.values():
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["audit", "prepare", "merge"])
    parser.add_argument("--split", choices=["train", "review"], default="review")
    parser.add_argument("--directory", type=Path)
    args = parser.parse_args()
    directory = args.directory or Path("output/section-e") / ("training-review" if args.split == "train" else "review")
    try:
        if args.command == "audit":
            print(json.dumps(audit(), indent=2))
        elif args.command == "prepare":
            audit()
            prepare(directory, args.split)
        else:
            merge(directory, args.split)
    except (OSError, KeyError, ValueError) as exc:
        raise SystemExit(str(exc)) from None


if __name__ == "__main__":
    main()
