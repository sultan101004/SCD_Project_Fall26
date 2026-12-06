import re
from dataclasses import dataclass

from services.discover_contracts import (
    DiscoverFeature,
    DiscoverResult,
    IdeaCandidate,
    IdeationRequest,
)
from services.niche_contracts import NicheId
from services.validation_contracts import BuildTask, IdeaDraft
from services.verdict.contracts import Goal


@dataclass(frozen=True)
class Plan:
    niche: NicheId
    signal: re.Pattern[str]
    title: str
    target_users: str
    tasks: tuple[tuple[str, int], ...]
    demo: str
    required_features: tuple[DiscoverFeature, ...]
    preferred_goal: Goal


PLANS = (
    Plan(
        niche="tabletop",
        signal=re.compile(r"\b(?:tab juggling|too many tabs|switching (?:between )?tabs)\b", re.IGNORECASE),
        title="Tabletop session quick-reference board",
        target_users="Game masters who switch between reference tabs during play",
        tasks=(("Create a board with pinned references", 10), ("Add keyboard search", 6), ("Test a session scenario", 4)),
        demo="Find a pinned rule using only the keyboard while keeping the session board open.",
        required_features=(DiscoverFeature.REFERENCE_BOARD, DiscoverFeature.KEYBOARD_REFERENCE_SEARCH),
        preferred_goal=Goal.COURSE_PROJECT,
    ),
    Plan(
        niche="note-taking",
        signal=re.compile(r"\b(?:cloud[- ]locked|offline|internet connection)\b", re.IGNORECASE),
        title="Offline search for local notes",
        target_users="People who want to find their notes without an internet connection",
        tasks=(("Index a folder of plain-text notes", 8), ("Build a local search view", 6), ("Test search offline", 4)),
        demo="Disconnect from the internet, search a folder of notes, and open the matching note.",
        required_features=(DiscoverFeature.LOCAL_NOTES, DiscoverFeature.OFFLINE_NOTE_SEARCH),
        preferred_goal=Goal.PORTFOLIO,
    ),
    Plan(
        niche="2d-game-tools",
        signal=re.compile(r"\b(?:recompil\w*|reload\w*|restart\w*)\b", re.IGNORECASE),
        title="SFML tile editor with live updates",
        target_users="Students building small 2D games with SFML and C++",
        tasks=(
            ("Add tilesheet selection and drag-to-place editing", 14),
            ("Store the tile grid and solid flags", 8),
            ("Reload edits in a running SFML sample game", 14),
            ("Test and document wall and floor behavior", 4),
        ),
        demo="Drag a wall tile onto the grid, release it, and confirm that it blocks the player in the running game.",
        required_features=(
            DiscoverFeature.SFML, DiscoverFeature.DRAG_TO_PLACE, DiscoverFeature.LIVE_TILE_RELOAD, DiscoverFeature.SOLID_TILES,
        ),
        preferred_goal=Goal.PORTFOLIO,
    ),
    Plan(
        niche="study-planning",
        signal=re.compile(r"\b(?:study (?:plans?|planning|schedule[sd]?)|timetable|overlap\w*)\b", re.IGNORECASE),
        title="Study timetable conflict checker",
        target_users="Students fitting study sessions around existing classes",
        tasks=(("Import a timetable from CSV", 5), ("Flag overlapping study blocks", 8), ("Test sample weeks", 5)),
        demo="Import a class timetable, add an overlapping study block and show the conflict and free time.",
        required_features=(DiscoverFeature.TIMETABLE_IMPORT, DiscoverFeature.SCHEDULE_CONFLICTS),
        preferred_goal=Goal.COURSE_PROJECT,
    ),
    Plan(
        niche="project-management",
        signal=re.compile(r"\b(?:handoffs?|dependenc\w*|blocked|task manag\w*|project manag\w*)\b", re.IGNORECASE),
        title="Team task handoff checklist",
        target_users="Small student teams coordinating shared project work",
        tasks=(("Track a task owner and dependencies", 8), ("Generate a handoff checklist", 8), ("Test blocked tasks", 6)),
        demo="Block one task on another and show who needs to act before the next student can take over.",
        required_features=(DiscoverFeature.TASK_DEPENDENCIES, DiscoverFeature.HANDOFF_CHECKLIST),
        preferred_goal=Goal.COURSE_PROJECT,
    ),
    Plan(
        niche="accessibility",
        signal=re.compile(r"\b(?:accessibility|keyboard|focus|screen reader)\b", re.IGNORECASE),
        title="Keyboard focus audit worksheet",
        target_users="Web developers reviewing keyboard access in a small site",
        tasks=(("Record keyboard focus order", 7), ("Flag missing or skipped controls", 7), ("Export an audit worksheet", 6)),
        demo="Tab through a small form and export a report that flags a control skipped by the keyboard.",
        required_features=(DiscoverFeature.KEYBOARD_AUDIT, DiscoverFeature.FOCUS_ORDER_REPORT),
        preferred_goal=Goal.PORTFOLIO,
    ),
)


def propose(request: IdeationRequest) -> DiscoverResult:
    evidence_by_niche = {niche.niche: niche.gap_signals for niche in request.niches}
    ranked_plans = sorted(
        PLANS, key=lambda plan: (plan.preferred_goal != request.profile.goal, sum(hours for _, hours in plan.tasks), plan.title)
    )
    candidates = []
    found_matching_evidence = False

    for plan in ranked_plans:
        evidence = next(
            (signal for signal in evidence_by_niche.get(plan.niche, []) if plan.signal.search(signal.excerpt)), None
        )
        if evidence is None:
            continue
        found_matching_evidence = True
        estimated_hours = sum(hours for _, hours in plan.tasks)
        if estimated_hours > request.profile.available_hours:
            continue
        candidates.append(IdeaCandidate(
            niche=plan.niche,
            draft=IdeaDraft(
                title=plan.title,
                problem=evidence.excerpt[:1500],
                target_users=plan.target_users,
                build_tasks=[BuildTask(name=name, hours=hours) for name, hours in plan.tasks],
            ),
            estimated_hours=estimated_hours,
            demo=plan.demo,
            evidence=evidence,
            required_features=list(plan.required_features),
        ))

    if candidates:
        return DiscoverResult(profile=request.profile, candidates=candidates)
    return DiscoverResult(
        profile=request.profile, candidates=[],
        reason="not_enough_hours" if found_matching_evidence else "no_supported_ideas",
    )
