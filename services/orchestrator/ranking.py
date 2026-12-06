from services.discover_contracts import IdeaCandidate, RankedIdea
from services.verdict.contracts import GateStatus, Verdict, VerdictCard

VERDICT_ORDER = (Verdict.GO, Verdict.PIVOT, Verdict.INSUFFICIENT, Verdict.NO_GO)


def ranking_key(assessment: tuple[IdeaCandidate, VerdictCard]) -> tuple[int, float, int]:
    _, card = assessment
    score = card.score if card.score is not None else -1
    checks_passed = sum(status == GateStatus.PASS for status in card.gates.values())
    return VERDICT_ORDER.index(card.verdict), -score, -checks_passed


def rank_candidates(assessments: list[tuple[IdeaCandidate, VerdictCard]]) -> list[RankedIdea]:
    return [
        RankedIdea(**candidate.model_dump(), rank=rank, verdict_preview=card)
        for rank, (candidate, card) in enumerate(sorted(assessments, key=ranking_key), start=1)
    ]
