from enum import StrEnum
from typing import Annotated, Literal

from pydantic import Field

from services.evidence_contracts import EvidenceCard
from services.niche_contracts import GapSignal, NicheId
from services.validation_contracts import IdeaDraft
from services.verdict.contracts import Contract, Hours, Profile, VerdictCard

DiscoverReason = Literal["no_supported_ideas", "not_enough_hours", "all_candidates_rejected"]
DISCOVER_UNAVAILABLE = "Discovery is temporarily unavailable."
DISCOVER_EVENT_TYPE = "text/event-stream"


class DiscoverFeature(StrEnum):
    REFERENCE_BOARD = "reference_board"
    KEYBOARD_REFERENCE_SEARCH = "keyboard_reference_search"
    LOCAL_NOTES = "local_notes"
    OFFLINE_NOTE_SEARCH = "offline_note_search"
    SFML = "sfml"
    DRAG_TO_PLACE = "drag_to_place"
    LIVE_TILE_RELOAD = "live_tile_reload"
    SOLID_TILES = "solid_tiles"
    TIMETABLE_IMPORT = "timetable_import"
    SCHEDULE_CONFLICTS = "schedule_conflicts"
    TASK_DEPENDENCIES = "task_dependencies"
    HANDOFF_CHECKLIST = "handoff_checklist"
    KEYBOARD_AUDIT = "keyboard_audit"
    FOCUS_ORDER_REPORT = "focus_order_report"


class ConfirmedFeature(Contract):
    feature: DiscoverFeature
    quote: str


class OverlapReview(Contract):
    evidence: EvidenceCard
    confirmed_features: list[ConfirmedFeature]
    unconfirmed_features: list[DiscoverFeature]


class DiscoverRequest(Contract):
    profile: Profile
    niche: NicheId | None = None


class NicheSignals(Contract):
    niche: NicheId
    gap_signals: Annotated[list[GapSignal], Field(max_length=3)]


class IdeationRequest(Contract):
    profile: Profile
    niches: Annotated[list[NicheSignals], Field(max_length=6)]


class IdeaCandidate(Contract):
    niche: NicheId
    draft: IdeaDraft
    estimated_hours: Hours
    demo: str
    evidence: GapSignal
    required_features: Annotated[list[DiscoverFeature], Field(min_length=1)]
    overlap_review: OverlapReview | None = None


class DiscoverResult(Contract):
    profile: Profile
    candidates: Annotated[list[IdeaCandidate], Field(max_length=6)]
    rejected: list[IdeaCandidate] = Field(default_factory=list)
    reason: DiscoverReason | None = None


class CritiqueRequest(Contract):
    proposals: DiscoverResult
    niche_evidence: dict[NicheId, Annotated[list[EvidenceCard], Field(max_length=6)]]


class RankedIdea(IdeaCandidate):
    rank: Annotated[int, Field(ge=1)]
    verdict_preview: VerdictCard


class RankedDiscoverResult(Contract):
    profile: Profile
    candidates: list[RankedIdea]
    rejected: list[IdeaCandidate] = Field(default_factory=list)
    reason: DiscoverReason | None = None


class DiscoverStage(StrEnum):
    EVIDENCE = "evidence"
    IDEATION = "ideation"
    CRITIQUE = "critique"
    VALIDATION = "validation"


class DiscoverProgress(Contract):
    type: Literal["progress"] = "progress"
    stage: DiscoverStage


class DiscoverComplete(Contract):
    type: Literal["complete"] = "complete"
    result: RankedDiscoverResult


class DiscoverFailed(Contract):
    type: Literal["failed"] = "failed"
    message: str = DISCOVER_UNAVAILABLE


DiscoverEvent = Annotated[DiscoverProgress | DiscoverComplete | DiscoverFailed, Field(discriminator="type")]


def discover_event_frame(event: DiscoverEvent) -> str:
    return f"data: {event.model_dump_json()}\n\n"
