import re
from dataclasses import dataclass

from services.orchestrator.demand import COMMON_WORDS, WORDS
from services.orchestrator.features import evidence_text, idea_text, matching
from services.orchestrator.market import is_product
from services.orchestrator.risk import CONCERNS
from services.validation_contracts import IdeaVersion
from services.verdict.contracts import (
    Dimension,
    DimensionScore,
    Evidence,
    Objection,
    Profile,
)

LAUNCH = re.compile(r"\b(?:we launched|i launched|we built|i built|introducing|now available|just released|we released)\b")
MAX_CITATIONS = 4
MIN_SCORE = {
    Dimension.DEMAND: 3, Dimension.COMPETITION: 3.5, Dimension.DIFFERENTIATION: 3,
    Dimension.FEASIBILITY: 3, Dimension.RISK: 4, Dimension.LEARNING: 3,
}


@dataclass(frozen=True)
class Claim:
    claim_id: str
    dimension: Dimension
    text: str
    evidence_ids: list[str]


def shared_terms(idea: IdeaVersion, item: Evidence) -> int:
    terms = set(WORDS.findall(idea_text(idea))) - COMMON_WORDS
    return len(terms.intersection(WORDS.findall(evidence_text(item))))


def hours_share(idea: IdeaVersion, profile: Profile) -> float | None:
    if idea.estimated_hours is None or profile.available_hours <= 0:
        return None
    return idea.estimated_hours / profile.available_hours


def independent_sources(ids: list[str], evidence: dict[str, Evidence]) -> int:
    return len({evidence[i].independence_key for i in ids if i in evidence})


def holds(claim: Claim, idea: IdeaVersion, profile: Profile, score: DimensionScore, evidence: dict[str, Evidence]) -> bool:
    """Re-check a claim from the cited evidence and the idea alone."""
    cited = [evidence[i] for i in claim.evidence_ids if i in evidence]
    if score.score is None or score.score < MIN_SCORE[claim.dimension] or len(cited) != len(claim.evidence_ids) or not cited:
        return False
    match claim.claim_id.split(":", 1)[1]:
        case "thin_support":
            return independent_sources(claim.evidence_ids, evidence) <= 2
        case "unlisted_rival":
            return all(
                not is_product(i) and LAUNCH.search(evidence_text(i)) is not None and shared_terms(idea, i) >= 3
                for i in cited
            )
        case "closer_match":
            return all(is_product(i) and shared_terms(idea, i) >= 4 for i in cited)
        case "thin_margin":
            share = hours_share(idea, profile)
            return share is not None and share > 0.75
        case "unreviewed_concern":
            own = matching(CONCERNS, idea_text(idea))
            return all(matching(CONCERNS, evidence_text(i)) - own for i in cited)
        case "unshown_skills":
            return score.features.get("related_projects") == 0
    return False


def propose(
    dimension: Dimension, idea: IdeaVersion, profile: Profile, score: DimensionScore, evidence: list[Evidence]
) -> Claim | None:
    """The skeptic argues against one score using only the retrieved evidence."""
    cited = score.evidence_ids[:MAX_CITATIONS]
    by_id = {item.evidence_id: item for item in evidence}
    if dimension is Dimension.DEMAND:
        found = independent_sources(score.evidence_ids, by_id)
        return Claim(f"{dimension}:thin_support", dimension,
                     f"Only {found} independent firsthand source(s) back this demand score, which is too few to call "
                     "the problem recurring.", cited)
    if dimension is Dimension.COMPETITION:
        rivals = [i.evidence_id for i in evidence if not is_product(i) and LAUNCH.search(evidence_text(i))
                  and shared_terms(idea, i) >= 3]
        return Claim(f"{dimension}:unlisted_rival", dimension,
                     "Discussions describe launches that match this idea but were not counted as products.",
                     rivals[:MAX_CITATIONS])
    if dimension is Dimension.DIFFERENTIATION:
        closer = [i.evidence_id for i in evidence if is_product(i) and shared_terms(idea, i) >= 4
                  and i.evidence_id not in score.evidence_ids]
        return Claim(f"{dimension}:closer_match", dimension,
                     "Another product matches the idea more closely than the one it was compared with.",
                     closer[:MAX_CITATIONS])
    if dimension is Dimension.FEASIBILITY:
        share = hours_share(idea, profile)
        return Claim(f"{dimension}:thin_margin", dimension,
                     f"Using {share:.0%} of the available hours leaves too little slack for overruns."
                     if share is not None else "No build estimate leaves a margin to defend.", cited)
    if dimension is Dimension.RISK:
        own = matching(CONCERNS, idea_text(idea))
        flagged = [i.evidence_id for i in evidence if matching(CONCERNS, evidence_text(i)) - own]
        return Claim(f"{dimension}:unreviewed_concern", dimension,
                     "Similar projects in the evidence raise concerns this idea's review does not cover.",
                     flagged[:MAX_CITATIONS])
    return Claim(f"{dimension}:unshown_skills", dimension,
                 "No retrieved public project uses these skills, so their CV value is unverified.", cited)


def challenge(
    dimension: Dimension, idea: IdeaVersion, profile: Profile, scores: list[DimensionScore],
    evidence: list[Evidence], earlier: list[Objection],
) -> Objection | None:
    """Return the critic's ruling on the skeptic's objection, or None when there is nothing new to rule on."""
    score = next(item for item in scores if item.dimension == dimension)
    if score.score is None:
        return None
    claim = propose(dimension, idea, profile, score, evidence)
    if claim is None or any(item.claim_id == claim.claim_id for item in earlier):
        return None
    by_id = {item.evidence_id: item for item in evidence}
    supported = holds(claim, idea, profile, score, by_id)
    if supported:
        note = "The critic re-checked the cited evidence and accepts the objection. The score is lowered by 0.5."
    elif not claim.evidence_ids:
        note = "The skeptic found no evidence for this objection, so it was discarded."
    else:
        note = "The critic could not confirm the objection from the cited evidence, so the score stands."
    return Objection(
        claim_id=claim.claim_id, dimension=dimension, supported=supported, claim=claim.text, critic_note=note,
        evidence_ids=claim.evidence_ids if supported else [],
    )
