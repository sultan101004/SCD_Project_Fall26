"""Prepare distinct, evidence-backed draft scoring examples and a held-out review queue."""

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from services.evidence_contracts import EvidenceCard
from services.scoring_contracts import ScoredIdea, ScoreRequest
from services.verdict.contracts import Dimension, DimensionScore

WORDS = re.compile(r"[^\W\d_]{4,}")
TOPICS = {"study", "notes", "student", "schedule", "editor", "planning", "project", "browser", "workflow", "learning", "tabletop", "finance"}


def terms(text: str) -> set[str]:
    return set(WORDS.findall(text.casefold()))


def pool_for(card: EvidenceCard) -> str:
    key = card.project_key or card.card_id
    value = hashlib.sha256(key.encode()).digest()[0]
    return "review" if value < 51 else "train"


def write_rows(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def examples(cards: list[EvidenceCard], split: str, count: int) -> list[dict[str, Any]]:
    pool = [card for card in cards if pool_for(card) == split]
    indexed = [(card, terms(f"{card.title} {card.quote or ''}")) for card in pool]
    distinct: dict[str, tuple[EvidenceCard, set[str]]] = {}
    for card, vocabulary in indexed:
        if len(card.quote or "") >= 70 and vocabulary & TOPICS:
            distinct.setdefault(card.project_key or card.card_id, (card, vocabulary))
    # Mix topics and sources using a stable order independent of snapshot insertion.
    eligible = sorted(distinct.values(), key=lambda entry: hashlib.sha256(entry[0].card_id.encode()).hexdigest())
    if len(eligible) < count:
        raise ValueError(f"Only {len(eligible)} distinct {split} ideas have usable evidence.")
    rows = []
    for index, (anchor, vocabulary) in enumerate(eligible[:count]):
        similar = sorted(
            ((card, len(vocabulary & words)) for card, words in indexed
             if card.independence_key != anchor.independence_key
             and (anchor.project_key is None or card.project_key != anchor.project_key)
             and vocabulary & words),
            key=lambda entry: (-entry[1], entry[0].card_id),
        )
        evidence = [anchor]
        independence = {anchor.independence_key}
        projects = {anchor.project_key or anchor.card_id}
        for card, _ in similar:
            key = card.project_key or card.card_id
            if card.independence_key not in independence and key not in projects:
                evidence.append(card)
                independence.add(card.independence_key)
                projects.add(key)
                if len(evidence) == 5:
                    break
        idea = ScoredIdea(
            title=f"Student prototype informed by {anchor.title}"[:120],
            problem=(anchor.quote or anchor.title)[:1500],
            target_users="Students trying to solve the problem described in the cited project.",
            estimated_hours=(12, 24, 40, 60, 100, 160)[index % 6],
        )
        for dimension in Dimension:
            # A blank baseline asks the hosted model or reviewer for a judgment.
            request = ScoreRequest(
                dimension=dimension, rubric_version="scoring-review@v1", idea=idea, evidence=[card for card in evidence],
                baseline=DimensionScore(
                    dimension=dimension, score=None, confidence=0, evidence_ids=[],
                    reason="Awaiting first assessment.", rubric_version="scoring-review@v1", model="unlabelled",
                ),
            )
            rows.append({
                "idea_id": anchor.project_key or anchor.card_id,
                "split": split,
                "request": request.model_dump(mode="json"),
                "label": None,
                "reviewed_by": None,
            })
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, default=Path("data/cards-snapshot.jsonl"))
    parser.add_argument("--output-dir", type=Path, default=Path("training/data"))
    args = parser.parse_args()
    cards = [EvidenceCard.model_validate_json(line) for line in args.snapshot.read_text().splitlines() if line.strip()]
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for split, count in [("train", 64), ("review", 12)]:
        rows = examples(cards, split, count)
        write_rows(args.output_dir / f"{split}.jsonl", rows)
        print(f"{split}: {len(rows)} draft examples across {count} disjoint ideas")


if __name__ == "__main__":
    main()
