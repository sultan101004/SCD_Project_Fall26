from datetime import date
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from services.evidence_contracts import EvidenceCard
from services.verdict.contracts import Contract

NicheId = Literal["study-planning", "tabletop", "project-management", "note-taking", "accessibility", "2d-game-tools"]
Phrase = Annotated[str, Field(min_length=2, max_length=80)]


class NicheQuery(Contract):
    niche: NicheId | None = None


class TopicMatchesQuery(Contract):
    phrases: Annotated[list[Phrase], Field(min_length=1, max_length=6)]
    start_month: date
    until_month: date

    @model_validator(mode="after")
    def check_window(self) -> Self:
        if self.start_month.day != 1 or self.until_month.day != 1:
            raise ValueError("Use the first day of each boundary month.")
        if not 0 < (self.until_month - self.start_month).days <= 366:
            raise ValueError("Use a forward date range of at most one year.")
        return self


class TopicMatches(Contract):
    cards: list[EvidenceCard]
    truncated: bool


class MonthlyActivity(Contract):
    month: date
    independent_matches: int


class GapSignal(Contract):
    kind: Literal["tool_request", "firsthand_problem"]
    excerpt: Annotated[str, Field(min_length=1, max_length=1600)]
    evidence: EvidenceCard


class NicheMarketSignal(Contract):
    status: Literal["rising", "flat", "falling", "saturated", "insufficient_evidence"]
    reason: str
    recent_distinct_projects: int
    recent_gap_authors: int
    recent_project_sources: list[str]


class Niche(Contract):
    niche: NicheId
    title: str
    trend: Literal["rising", "steady", "falling", "insufficient_evidence"]
    independent_matches: int
    monthly_activity: list[MonthlyActivity]
    truncated: bool
    evidence: list[EvidenceCard]
    gap_signals: list[GapSignal]
    market_signal: NicheMarketSignal | None = None


class NicheReport(Contract):
    start_month: date
    until_month: date
    niches: list[Niche]
