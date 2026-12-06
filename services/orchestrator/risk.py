import re

from services.orchestrator.features import (
    distinct_by_source,
    evidence_text,
    idea_text,
    matching,
    round_half,
    sourced_confidence,
)
from services.validation_contracts import IdeaVersion
from services.verdict.contracts import Dimension, DimensionScore, Evidence

RUBRIC_VERSION = "risk-score@v1"
MAX_CITATIONS = 4
CONCERNS: dict[str, re.Pattern[str]] = {
    "privacy": re.compile(
        r"\b(?:personal (?:data|information)|pii|gdpr|ferpa|private (?:messages|data|logs)|biometric|"
        r"location tracking|track(?:s|ing)? (?:users|students|locations?)|student records|health records|"
        r"medical records|face recognition|facial recognition|browsing history|contacts?)\b"
    ),
    "safety": re.compile(
        r"\b(?:children|minors|kids|medical advice|diagnos(?:is|e)|self[- ]harm|weapons?|drones?|"
        r"financial advice|investment advice|emergency|medication|therapy)\b"
    ),
    "platform": re.compile(
        r"\b(?:unofficial api|scrap(?:e|es|er|ing)|reverse[- ]engineer(?:ed|ing)?|instagram|tiktok|linkedin|"
        r"whatsapp|discord bot|twitter api|app store|terms of service|rate[- ]limits?|api keys?)\b"
    ),
    "legal": re.compile(
        r"\b(?:copyright(?:ed)?|licen[sc](?:e|ed|ing)|patents?|trademarks?|gambling|betting|"
        r"pirat(?:e|ed|ing|y)|paywalled|crypto(?:currency)? trading|contracts?|compliance)\b"
    ),
}


def score_risk(idea: IdeaVersion, evidence: list[Evidence]) -> DimensionScore:
    review = idea.risk_review

    def abstain(reason: str) -> DimensionScore:
        return DimensionScore(
            dimension=Dimension.RISK, score=None, confidence=0, evidence_ids=[], reason=reason,
            rubric_version=RUBRIC_VERSION, model="rules-based",
        )

    if review is None:
        return abstain("Complete the legal and safety review for this version before it can be scored.")
    if review.status == "blocker":
        return abstain("Your review names a blocker, so the risk check decides this run. Resolve it to be scored.")
    if not evidence:
        return abstain("There was no retrieved evidence to check for risks that similar projects report.")

    own = matching(CONCERNS, idea_text(idea))
    neighbouring: dict[str, list[Evidence]] = {}
    for item in evidence:
        for concern in matching(CONCERNS, evidence_text(item)) - own:
            neighbouring.setdefault(concern, []).append(item)

    # Concerns you reviewed and accepted cost half a point. Ones raised only by similar projects cost
    # half a point each, up to a point in total, because nobody has reviewed them for this idea.
    penalty = 0.5 * len(own) + min(1.0, 0.5 * len(neighbouring))
    score = round_half(max(1.0, 5.0 - penalty))
    flagged = {item.evidence_id for items in neighbouring.values() for item in items}
    supporting = [item for item in evidence if item.evidence_id in flagged]
    cited = distinct_by_source(supporting or evidence)[:MAX_CITATIONS]
    sources = len({item.independence_key for item in evidence})

    parts = []
    if own:
        parts.append(f"Your idea touches {', '.join(sorted(own))}, which you reviewed as having no blocker.")
    if neighbouring:
        parts.append(
            f"Similar projects in the evidence raise {', '.join(sorted(neighbouring))} concerns you have not addressed."
        )
    if not parts:
        parts.append(
            f"Checked {len(evidence)} retrieved results for privacy, safety, platform and legal concerns "
            "and found none."
        )
    return DimensionScore(
        dimension=Dimension.RISK,
        score=score,
        confidence=sourced_confidence(0.30, 0.08, sources, 0.70),
        evidence_ids=[item.evidence_id for item in cited],
        reason=" ".join(parts),
        rubric_version=RUBRIC_VERSION,
        model="rules-based",
        features={
            "concerns_in_idea": float(len(own)),
            "concerns_in_evidence": float(len(neighbouring)),
            "results_checked": float(len(evidence)),
        },
    )
