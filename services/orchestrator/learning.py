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
from services.verdict.contracts import Dimension, DimensionScore, Evidence, Goal

RUBRIC_VERSION = "learning-value@v1"
MAX_CITATIONS = 4
SKILL_AREAS: dict[str, re.Pattern[str]] = {
    "machine learning": re.compile(
        r"\b(?:machine learning|ml|neural|fine[- ]?tun(?:e|ing)|embeddings?|llm|language model|classifier|"
        r"retrieval|rag|nlp|training data)\b"
    ),
    "backend": re.compile(r"\b(?:api|backend|server|microservices?|queue|authentication|rest|graphql)\b"),
    "data": re.compile(r"\b(?:database|sql|postgres|data pipeline|etl|analytics|dataset|index(?:ing)?)\b"),
    "frontend": re.compile(r"\b(?:frontend|front-end|web app|dashboard|interface|react|ui|accessib\w+)\b"),
    "cloud and devops": re.compile(
        r"\b(?:docker|kubernetes|deploy(?:ment|ed)?|ci/cd|pipeline|cloud|monitoring|observability)\b"
    ),
    "mobile": re.compile(r"\b(?:mobile|android|ios|flutter|react native)\b"),
    "security": re.compile(r"\b(?:security|encryption|authorization|sandbox(?:ing)?|threat model)\b"),
    "systems": re.compile(r"\b(?:compiler|kernel|operating system|concurrency|embedded|networking|protocol)\b"),
    "evaluation": re.compile(r"\b(?:benchmark|evaluat(?:e|ion)|testing|metrics?|measure(?:ment)?)\b"),
}
CV_SIGNALS: dict[str, re.Pattern[str]] = {
    "public artifact": re.compile(r"\b(?:open[- ]source|publish(?:ed)?|demo|github|release|portfolio)\b"),
    "measurable result": re.compile(r"\b(?:benchmark|metrics?|evaluat(?:e|ion)|accuracy|latency|throughput)\b"),
    "deployed system": re.compile(r"\b(?:deploy(?:ed|ment)?|live|hosted|production|kubernetes|docker)\b"),
}
# A course project is graded on depth, a startup on traction, so breadth of skills counts for less there.
GOAL_BONUS = {Goal.PORTFOLIO: 0.5, Goal.COURSE_PROJECT: 0.0, Goal.STARTUP: -0.5}


def score_learning(idea: IdeaVersion, goal: Goal, evidence: list[Evidence]) -> DimensionScore:
    if not evidence:
        return DimensionScore(
            dimension=Dimension.LEARNING, score=None, confidence=0, evidence_ids=[],
            reason="There was no retrieved evidence showing how public projects in this area teach or present these skills.",
            rubric_version=RUBRIC_VERSION, model="rules-based",
        )
    text = idea_text(idea)
    areas = matching(SKILL_AREAS, text)
    signals = matching(CV_SIGNALS, text)
    # Public projects that use the same skills show the work is recognisable on a CV.
    related = [item for item in evidence if matching(SKILL_AREAS, evidence_text(item)) & areas]
    cited = distinct_by_source(related or evidence)[:MAX_CITATIONS]

    breadth = min(2.5, 0.75 * len(areas))
    score = round_half(min(5.0, max(0.5, 1.0 + breadth + 0.5 * len(signals) + GOAL_BONUS[goal])))
    skills = ", ".join(sorted(areas)) if areas else "no specific skill areas"
    shown = ", ".join(sorted(signals)) if signals else "no CV-ready outcome"
    return DimensionScore(
        dimension=Dimension.LEARNING,
        score=score,
        confidence=sourced_confidence(0.25, 0.08, len({item.independence_key for item in related}), 0.65),
        evidence_ids=[item.evidence_id for item in cited],
        reason=(
            f"The plan exercises {skills} and offers {shown}. "
            f"{len(related)} retrieved projects use the same skills."
            if related else
            f"The plan exercises {skills} and offers {shown}. "
            "No retrieved project used the same skills, so the cited results only show the topic area."
        ),
        rubric_version=RUBRIC_VERSION,
        model="rules-based",
        features={
            "skill_areas": float(len(areas)),
            "cv_signals": float(len(signals)),
            "related_projects": float(len(related)),
        },
    )
