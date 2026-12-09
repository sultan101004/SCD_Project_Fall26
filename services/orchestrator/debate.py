"""Bound skeptical evidence review to a maximum of three distinct evidence batches."""

from collections.abc import Awaitable, Callable

from services.discover_contracts import (
    CritiqueRequest,
    DebateRound,
    DiscoverResult,
    IdeaCandidate,
    NicheSignals,
)
from services.evidence_contracts import EvidenceCard
from services.niche_contracts import NicheId

Review = Callable[[CritiqueRequest], Awaitable[DiscoverResult]]
ROUND_SIZE = 3
STANDARD_ROUNDS = 2
APPROVED_ROUNDS = 3


def candidate_key(candidate: IdeaCandidate) -> tuple[str, str]:
    return candidate.niche, candidate.draft.title


def gap_is_supported(candidate: IdeaCandidate, niches: list[NicheSignals]) -> bool:
    return any(
        candidate.evidence in niche.gap_signals for niche in niches if niche.niche == candidate.niche
    )


def has_support(candidate: IdeaCandidate, cards: list[EvidenceCard]) -> bool:
    review = candidate.overlap_review
    return (
        review is not None and review.evidence in cards
        and all(item.quote and item.quote in (review.evidence.quote or "") for item in review.confirmed_features)
    )


async def debate(
    proposals: DiscoverResult,
    niches: list[NicheSignals],
    evidence: dict[NicheId, list[EvidenceCard]],
    review: Review,
    *,
    max_rounds: int = STANDARD_ROUNDS,
) -> tuple[DiscoverResult, list[DebateRound]]:
    # Ideator can only use gaps supplied, with quotations, by the Gap Analyst.
    survivors = [idea for idea in proposals.candidates if gap_is_supported(idea, niches)]
    rejected = list(proposals.rejected)
    rounds = []
    pooled = {
        niche: list({item.evidence_id: item for item in cards}.values())
        for niche, cards in evidence.items()
    }
    for number in range(1, min(max_rounds, APPROVED_ROUNDS) + 1):
        start = (number - 1) * ROUND_SIZE
        batch = {idea.niche: pooled.get(idea.niche, [])[start:start + ROUND_SIZE] for idea in survivors}
        if not survivors or not any(batch.values()):
            break
        current = proposals.model_copy(update={"candidates": survivors, "rejected": []})
        outcome = await review(CritiqueRequest(proposals=current, niche_evidence=batch))
        incoming = {candidate_key(idea): idea for idea in survivors}
        outputs = [*outcome.candidates, *outcome.rejected]
        if len(outputs) != len(incoming) or {candidate_key(idea) for idea in outputs} != set(incoming):
            raise ValueError("Skeptic returned unexpected proposals")

        revised = []
        for idea in outcome.candidates:
            original = incoming[candidate_key(idea)]
            first, second = original.overlap_review, idea.overlap_review
            if second is not None and not has_support(idea, batch[original.niche]):
                raise ValueError("Skeptic cited evidence not supplied in its review round")
            if second is not None and (
                first is None or len(second.confirmed_features) > len(first.confirmed_features)
            ):
                original = original.model_copy(update={"overlap_review": second})
            revised.append(original)
        for idea in outcome.rejected:
            original = incoming[candidate_key(idea)]
            if (
                idea.overlap_review is None or idea.overlap_review.unconfirmed_features
                or not has_support(idea, batch[original.niche])
                or {item.feature for item in idea.overlap_review.confirmed_features} != set(original.required_features)
            ):
                raise ValueError("Skeptic rejected a proposal without full overlap evidence")
            rejected.append(original.model_copy(update={"overlap_review": idea.overlap_review}))
        rounds.append(DebateRound(
            round=number,
            proposals_reviewed=len(incoming),
            cited_gap_ids=list(dict.fromkeys(idea.evidence.evidence.evidence_id for idea in survivors)),
            comparison_ids_checked=list(dict.fromkeys(card.evidence_id for cards in batch.values() for card in cards)),
            rejected_titles=[idea.draft.title for idea in outcome.rejected],
            survivor_titles=[idea.draft.title for idea in revised],
        ))
        survivors = revised

    reason = (("all_candidates_rejected" if rejected else "no_supported_ideas") if not survivors else proposals.reason)
    return proposals.model_copy(update={"candidates": survivors, "rejected": rejected, "reason": reason}), rounds
