from datetime import UTC, datetime

import pytest
from pydantic import HttpUrl

from services.critic.overlap import review_proposals
from services.discover_contracts import (
    CritiqueRequest,
    DiscoverFeature,
    DiscoverResult,
    IdeaCandidate,
)
from services.evidence_contracts import EvidenceCard
from services.niche_contracts import GapSignal
from services.validation_contracts import IdeaDraft
from services.verdict.contracts import Goal, Profile

FEATURES = [DiscoverFeature.LOCAL_NOTES, DiscoverFeature.OFFLINE_NOTE_SEARCH]


def card(identifier: int, quote: str, title: str = "Show HN: A notes app") -> EvidenceCard:
    published = datetime(2026, 7, 1, tzinfo=UTC)
    return EvidenceCard(
        evidence_id=f"hn:{identifier}", card_id=f"hn:{identifier}", independence_key=f"author-{identifier}",
        source="hackernews", url=HttpUrl(f"https://news.ycombinator.com/item?id={identifier}"),
        title=title, quote=quote, published_at=published, collected_at=published,
    )


def review(alternatives: list[EvidenceCard]) -> DiscoverResult:
    problem = "I was tired of cloud-locked notes."
    idea = IdeaCandidate(
        niche="note-taking",
        draft=IdeaDraft(title="Offline notes search", problem=problem, target_users="People with local notes"),
        estimated_hours=18,
        demo="Search a note while offline.",
        evidence=GapSignal(kind="firsthand_problem", excerpt=problem, evidence=card(1, problem)),
        required_features=FEATURES,
    )
    return review_proposals(CritiqueRequest(
        proposals=DiscoverResult(
            profile=Profile(goal=Goal.PORTFOLIO, available_hours=30), candidates=[idea],
        ),
        niche_evidence={"note-taking": alternatives},
    ))


def test_full_overlap_rejects_the_draft_and_retains_the_exact_quotes() -> None:
    competing = card(2, "It's a local-first notes app. You can search notes offline.")
    result = review([competing])
    assert result.candidates == []
    assert result.reason == "all_candidates_rejected"
    rejected, = result.rejected
    objection = rejected.overlap_review
    assert objection is not None
    assert objection.evidence == competing
    assert objection.unconfirmed_features == []
    assert [match.quote for match in objection.confirmed_features] == [
        "It's a local-first notes app.", "You can search notes offline.",
    ]


@pytest.mark.parametrize("other_claim", [
    "You can't search notes offline.",
    "We plan to add offline note search.",
    "You can search notes offline.",
])
def test_features_from_different_products_do_not_combine(other_claim: str) -> None:
    result = review([card(2, "It's a local-first notes app."), card(3, other_claim)])
    assert result.rejected == []
    kept, = result.candidates
    objection = kept.overlap_review
    assert objection is not None
    assert objection.evidence.evidence_id == "hn:2"
    assert objection.unconfirmed_features == [DiscoverFeature.OFFLINE_NOTE_SEARCH]


@pytest.mark.parametrize("missing", ["You can't search notes offline.", "Offline note search is planned."])
def test_unavailable_feature_does_not_count_for_same_product(missing: str) -> None:
    result = review([card(2, f"It's a local-first notes app. {missing}")])
    assert result.rejected == []
    kept, = result.candidates
    assert kept.overlap_review is not None
    assert kept.overlap_review.unconfirmed_features == [DiscoverFeature.OFFLINE_NOTE_SEARCH]


def test_a_request_for_a_product_is_not_an_existing_product() -> None:
    result = review([card(2, "Local-first notes app. Offline note search.", "Ask HN: Does this exist?")])
    kept, = result.candidates
    assert kept.overlap_review is None
