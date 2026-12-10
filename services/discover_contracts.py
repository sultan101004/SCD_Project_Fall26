from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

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
    approve_deep_search: bool = False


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


class DebateRound(Contract):
    round: Annotated[int, Field(ge=1, le=3)]
    proposals_reviewed: Annotated[int, Field(ge=0)]
    cited_gap_ids: list[str]
    comparison_ids_checked: list[str]
    rejected_titles: list[str]
    survivor_titles: list[str]


class DeepSearchStatus(Contract):
    approval_required: bool = False
    approved: bool = False
    lookups_used: Annotated[int, Field(ge=0, le=2)] = 0
    lookup_limit: Annotated[int, Field(ge=0, le=2)] = 0


class DiscoveryToolCall(Contract):
    service: str
    operation: str
    status: Literal["started", "completed", "failed"]
    duration_ms: Annotated[float, Field(ge=0)] | None


class RankedDiscoverResult(Contract):
    trace_id: UUID | None = None
    debate: Annotated[list[DebateRound], Field(max_length=3)] = Field(default_factory=list)
    deep_search: DeepSearchStatus = Field(default_factory=DeepSearchStatus)
    tool_calls: list[DiscoveryToolCall] = Field(default_factory=list)
    model_calls: Literal[0] = 0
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


class DiscoverToolUpdate(Contract):
    type: Literal["tool"] = "tool"
    tool_call: DiscoveryToolCall
    model_calls: Literal[0] = 0


class DiscoverAgentUpdate(Contract):
    type: Literal["agent"] = "agent"
    stage: str
    status: Literal["started", "completed", "failed"]


class DiscoverFailed(Contract):
    type: Literal["failed"] = "failed"
    message: str = DISCOVER_UNAVAILABLE


DiscoverEvent = Annotated[
    DiscoverProgress | DiscoverComplete | DiscoverFailed | DiscoverToolUpdate | DiscoverAgentUpdate,
    Field(discriminator="type"),
]


def discover_event_frame(event: DiscoverEvent) -> str:
    return f"data: {event.model_dump_json()}\n\n"
