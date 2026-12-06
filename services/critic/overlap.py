import re

from services.discover_contracts import (
    ConfirmedFeature,
    CritiqueRequest,
    DiscoverFeature,
    DiscoverResult,
    IdeaCandidate,
    OverlapReview,
)
from services.evidence_contracts import EvidenceCard

PATTERNS = {
    DiscoverFeature.REFERENCE_BOARD: re.compile(
        r"\b(?:pin (?:\w+ ){0,3}(?:rules|references)|(?:website|pdf)\b.*\bplace\b.*\b(?:grid|board))\b"
    ),
    DiscoverFeature.KEYBOARD_REFERENCE_SEARCH: re.compile(
        r"\b(?:keyboard(?:-only)? (?:reference )?search|search (?:for )?(?:rules|references) using (?:only )?the keyboard)\b"
    ),
    DiscoverFeature.LOCAL_NOTES: re.compile(r"\b(?:local-first (?:markdown )?notes app|stor(?:e|es|ed) notes locally)\b"),
    DiscoverFeature.OFFLINE_NOTE_SEARCH: re.compile(
        r"\b(?:offline (?:note search|search (?:across|for) (?:your )?notes)|"
        r"search (?:your )?notes (?:offline|without (?:an )?internet(?: connection)?))\b"
    ),
    DiscoverFeature.SFML: re.compile(r"\b(?:built (?:with|for) sfml|supports sfml|sfml (?:support|integration|game))\b"),
    DiscoverFeature.DRAG_TO_PLACE: re.compile(r"\b(?:drag(?: and |-)drop tiles|drag tiles onto (?:the|a) (?:grid|map))\b"),
    DiscoverFeature.LIVE_TILE_RELOAD: re.compile(
        r"\b(?:hot[- ]reload(?:ing)? (?:of )?tile(?:map| map|s)|"
        r"reload(?:s)? (?:tile edits|the tile map) (?:in|while) (?:the |a )?(?:running game|game is running))\b"
    ),
    DiscoverFeature.SOLID_TILES: re.compile(r"\b(?:mark tiles as solid|solid tile flags|tile collision)\b"),
    DiscoverFeature.TIMETABLE_IMPORT: re.compile(r"\b(?:import\w* (?:a |your )?(?:class )?timetables?|timetable import)\b"),
    DiscoverFeature.SCHEDULE_CONFLICTS: re.compile(
        r"\b(?:detect\w* (?:schedule conflicts|overlaps)|flag\w* overlapping (?:blocks|sessions))\b"
    ),
    DiscoverFeature.TASK_DEPENDENCIES: re.compile(r"\b(?:task dependencies|dependency tracking)\b"),
    DiscoverFeature.HANDOFF_CHECKLIST: re.compile(r"\b(?:handoff checklists?|handover checklists?)\b"),
    DiscoverFeature.KEYBOARD_AUDIT: re.compile(r"\b(?:keyboard accessibility audit|keyboard-only testing)\b"),
    DiscoverFeature.FOCUS_ORDER_REPORT: re.compile(r"\b(?:focus order report|report\w* (?:the )?tab order)\b"),
}
LAUNCH = re.compile(r"\b(?:i|we) (?:built|launched|released)\b", re.IGNORECASE)
SENTENCES = re.compile(r"(?<=[.!?])\s+|[\n\r]+")
UNSUPPORTED_WORDING = re.compile(
    r"\b(?:no|not|never|can't|cannot|won't|doesn't|don't|haven't|lack(?:s|ing)?|looking for|"
    r"want to|plan(?:s|ning)? to|would like|would support|should support|coming soon|"
    r"still need|wish|unlike|instead of|will support|planned|roadmap|future release)\b"
)


def is_comparison_source(card: EvidenceCard) -> bool:
    if card.source in {"github", "producthunt"}:
        return True
    title = card.title.casefold()
    return card.source == "hackernews" and (
        title.startswith("show hn:") or (not title.startswith("ask hn:") and LAUNCH.search(card.quote or "") is not None)
    )


def check_claim(features: list[DiscoverFeature], card: EvidenceCard) -> OverlapReview | None:
    """Verify a duplicate objection from one product's description."""
    if not is_comparison_source(card):
        return None
    excerpts = []
    for excerpt in SENTENCES.split(card.quote or ""):
        normalized = excerpt.casefold().replace("’", "'")
        if "?" not in normalized and not UNSUPPORTED_WORDING.search(normalized):
            excerpts.append((excerpt, normalized))

    confirmed = []
    unconfirmed = []
    for feature in features:
        quote = next((excerpt for excerpt, text in excerpts if PATTERNS[feature].search(text)), None)
        if quote is None:
            unconfirmed.append(feature)
        else:
            confirmed.append(ConfirmedFeature(feature=feature, quote=quote))
    if not confirmed:
        return None
    return OverlapReview(evidence=card, confirmed_features=confirmed, unconfirmed_features=unconfirmed)


def review_candidate(candidate: IdeaCandidate, evidence: list[EvidenceCard]) -> IdeaCandidate:
    # The skeptic shortlists published comparisons that mention a feature. The critic checks each citation alone.
    hints = [PATTERNS[feature] for feature in candidate.required_features]
    claims = [
        card for card in {item.evidence_id: item for item in evidence}.values()
        if any(pattern.search((card.quote or "").casefold()) for pattern in hints)
    ]
    reviews = [
        review for card in claims if (review := check_claim(candidate.required_features, card)) is not None
    ]
    strongest = max(reviews, key=lambda review: len(review.confirmed_features), default=None)
    return candidate.model_copy(update={"overlap_review": strongest})


def review_proposals(request: CritiqueRequest) -> DiscoverResult:
    survivors = []
    rejected = []
    for candidate in request.proposals.candidates:
        reviewed = review_candidate(candidate, request.niche_evidence.get(candidate.niche, []))
        if reviewed.overlap_review is not None and not reviewed.overlap_review.unconfirmed_features:
            rejected.append(reviewed)
        else:
            survivors.append(reviewed)
    return DiscoverResult(
        profile=request.proposals.profile,
        candidates=survivors,
        rejected=rejected,
        reason="all_candidates_rejected" if rejected and not survivors else request.proposals.reason,
    )
