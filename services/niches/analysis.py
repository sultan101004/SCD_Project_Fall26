import re
from datetime import UTC, date
from typing import Literal

from services.evidence_contracts import EvidenceCard
from services.niche_contracts import (
    GapSignal,
    MonthlyActivity,
    Niche,
    NicheId,
    NicheMarketSignal,
    TopicMatches,
)
from services.verdict.contracts import Contract


class NicheDefinition(Contract):
    title: str
    phrases: list[str]


CATALOG: dict[NicheId, NicheDefinition] = {
    "study-planning": NicheDefinition(title="Study planning", phrases=["study planner", "study schedule", "study planning"]),
    "tabletop": NicheDefinition(title="Tabletop game tools", phrases=["tabletop", "game master", "virtual tabletop"]),
    "project-management": NicheDefinition(
        title="Project management", phrases=["project management", "task manager", "task management", "kanban"]
    ),
    "note-taking": NicheDefinition(title="Note-taking", phrases=["note taking", "notes app", "meeting notes"]),
    "accessibility": NicheDefinition(title="Accessibility", phrases=["accessibility", "screen reader", "keyboard navigation"]),
    "2d-game-tools": NicheDefinition(title="2D game tools", phrases=["sfml", "tilemap editor", "tile map editor", "tile editor"]),
}
TOOL_REQUEST = re.compile(
    r"\b(?:looking for|recommend|recommendation|does anyone (?:use|know)|is there (?:a|an|any)|"
    r"features you would like|what (?:app|apps|tool|tools|software))\b",
    re.IGNORECASE,
)
FIRSTHAND_PROBLEM = re.compile(
    r"\b(?:i|we) (?:still |often )?(?:struggle(?:d)? (?:with|to)|"
    r"(?:can't|cannot|couldn't) (?:find|use|access|track|keep)|"
    r"(?:waste|spend|spent) (?:hours|too much time)|(?:have|had) to manually|"
    r"(?:got|was|am) (?:fed up|frustrated|tired) (?:with|of|by))\b",
    re.IGNORECASE,
)
WORDS = re.compile(r"[^\W_]+")
SENTENCES = re.compile(r"(?<=[.!?])\s+|[\n\r]+")


def shift_month(month: date, offset: int) -> date:
    year, month_index = divmod(month.year * 12 + month.month - 1 + offset, 12)
    return date(year, month_index + 1, 1)


def trend_for(counts: list[int], truncated: bool) -> Literal["rising", "steady", "falling", "insufficient_evidence"]:
    earlier, recent = sum(counts[-6:-3]), sum(counts[-3:])
    if truncated or earlier + recent < 6:
        return "insufficient_evidence"
    change = recent - earlier
    if abs(change) < 3 or abs(change) * 4 < max(earlier, 1):
        return "steady"
    return "rising" if change > 0 else "falling"


def mentions_topic(text: str, phrases: list[str]) -> bool:
    words = " " + " ".join(WORDS.findall(text.casefold())) + " "
    return any(" " + " ".join(WORDS.findall(phrase.casefold())) + " " in words for phrase in phrases)


def gap_signal(card: EvidenceCard, phrases: list[str]) -> GapSignal | None:
    if card.source != "hackernews":
        return None
    relevant_title = mentions_topic(card.title, phrases)
    for sentence in SENTENCES.split(card.quote or ""):
        if FIRSTHAND_PROBLEM.search(sentence.replace("’", "'")) and (relevant_title or mentions_topic(sentence, phrases)):
            return GapSignal(kind="firsthand_problem", excerpt=sentence, evidence=card)
    if relevant_title and card.title.casefold().startswith("ask hn:") and TOOL_REQUEST.search(card.title):
        return GapSignal(kind="tool_request", excerpt=card.title, evidence=card)
    return None


def market_signal(
    matches: TopicMatches, start: date, phrases: list[str], counts: list[int],
) -> NicheMarketSignal:
    """Classify observed snapshot activity, not market size or yet-to-be-collected gaps."""
    recent_start = shift_month(start, 9)
    until = shift_month(start, 12)
    projects: set[str] = set()
    sources: set[str] = set()
    gaps: set[str] = set()
    for card in matches.cards:
        if not recent_start <= card.published_at.astimezone(UTC).date() < until:
            continue
        if gap_signal(card, phrases) is not None:
            gaps.add(card.independence_key)
        is_public_project = (
            card.source in {"github", "producthunt"}
            or (card.source == "hackernews" and card.title.casefold().startswith("show hn:"))
        )
        if is_public_project and card.project_key:
            projects.add(card.project_key)
            sources.add(card.source)

    trend = trend_for(counts, matches.truncated)
    result: Literal["rising", "flat", "falling", "saturated", "insufficient_evidence"]
    if trend == "insufficient_evidence":
        result = "insufficient_evidence"
        reason = "The snapshot is truncated or contains fewer than six independent matches across six months."
    elif trend != "rising" and len(projects) >= 12 and len(sources) >= 2 and len(gaps) <= 1:
        result = "saturated"
        reason = (
            "In the last three complete months the snapshot has at least 12 distinct public projects "
            "across at least two sources and at most one independent cited unmet need. "
            "This is a competition proxy, not proof of market saturation."
        )
    elif trend == "steady":
        result = "flat"
        reason = "The latest three-month change is below the activity thresholds; no saturation signal qualified."
    else:
        result = trend
        reason = f"Independent monthly activity is {trend}; the sampled evidence does not meet the saturation criteria."
    return NicheMarketSignal(
        status=result, reason=reason, recent_distinct_projects=len(projects),
        recent_gap_authors=len(gaps), recent_project_sources=sorted(sources),
    )


def summarize(niche: NicheId, matches: TopicMatches, start: date) -> Niche:
    definition = CATALOG[niche]
    activity: dict[date, set[str]] = {shift_month(start, offset): set() for offset in range(12)}
    evidence: dict[str, EvidenceCard] = {}
    signals: dict[str, GapSignal] = {}
    for card in matches.cards:
        month = card.published_at.astimezone(UTC).date().replace(day=1)
        if month not in activity:
            continue
        key = card.project_key or card.independence_key
        activity[month].add(key)
        evidence.setdefault(key, card)
        signal = gap_signal(card, definition.phrases)
        if signal is not None:
            signals.setdefault(card.independence_key, signal)

    months = [
        MonthlyActivity(month=month, independent_matches=len(keys))
        for month, keys in activity.items()
    ]
    counts = [month.independent_matches for month in months]
    return Niche(
        niche=niche,
        title=definition.title,
        trend=trend_for(counts, matches.truncated),
        independent_matches=len(evidence),
        monthly_activity=months,
        truncated=matches.truncated,
        evidence=list(evidence.values())[:3],
        gap_signals=list(signals.values())[:3],
        market_signal=market_signal(matches, start, definition.phrases, counts),
    )
