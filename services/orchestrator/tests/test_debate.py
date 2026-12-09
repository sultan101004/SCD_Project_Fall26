import asyncio

from services.critic.overlap import review_proposals
from services.critic.tests.test_overlap import FEATURES, card
from services.discover_contracts import (
    CritiqueRequest,
    DiscoverResult,
    IdeaCandidate,
    NicheSignals,
)
from services.niche_contracts import GapSignal
from services.orchestrator.debate import APPROVED_ROUNDS, debate
from services.validation_contracts import IdeaDraft
from services.verdict.contracts import Goal, Profile


def test_later_round_rejects_one_cited_duplicate_without_merging_partial_products() -> None:
    problem = "I was tired of cloud-locked notes."
    candidate = IdeaCandidate(
        niche="note-taking",
        draft=IdeaDraft(title="Offline notes search", problem=problem, target_users="People with local notes"),
        estimated_hours=18,
        demo="Search a note while offline.",
        evidence=GapSignal(kind="firsthand_problem", excerpt=problem, evidence=card(1, problem)),
        required_features=FEATURES,
    )
    proposals = DiscoverResult(
        profile=Profile(goal=Goal.PORTFOLIO, available_hours=30), candidates=[candidate],
    )
    cards = [
        card(2, "It's a local-first notes app."),
        card(3, "Offline note search."),
        *(card(i, "Irrelevant release notes.") for i in range(4, 8)),
        card(8, "It's a local-first notes app. You can search notes offline."),
    ]

    async def critic(request: CritiqueRequest) -> DiscoverResult:
        return review_proposals(request)

    async def exercise() -> None:
        niches = [NicheSignals(niche="note-taking", gap_signals=[candidate.evidence])]
        survive, rounds = await debate(proposals, niches, {"note-taking": cards}, critic)
        assert len(survive.candidates) == 1 and not survive.rejected
        assert [record.round for record in rounds] == [1, 2]
        assert rounds[0].cited_gap_ids == ["hn:1"]
        rejected, rounds = await debate(
            proposals, niches, {"note-taking": cards}, critic, max_rounds=APPROVED_ROUNDS,
        )
        assert not rejected.candidates and len(rejected.rejected) == 1
        overlap = rejected.rejected[0].overlap_review
        assert overlap is not None and overlap.evidence.evidence_id == "hn:8"
        assert rounds[-1].rejected_titles == ["Offline notes search"]
        assert rejected.reason == "all_candidates_rejected"

        unsupported, rounds = await debate(proposals, [], {"note-taking": cards}, critic)
        assert not unsupported.candidates and not rounds

    asyncio.run(exercise())
