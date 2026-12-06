import re
from collections.abc import Iterable
from fractions import Fraction
from math import floor

from services.validation_contracts import IdeaVersion
from services.verdict.contracts import Evidence


def idea_text(idea: IdeaVersion) -> str:
    tasks = " ".join(task.name for task in idea.build_tasks)
    return f"{idea.title}. {idea.problem}. {idea.target_users}. {tasks}".casefold()


def evidence_text(item: Evidence) -> str:
    return f"{item.title or ''}. {item.quote or ''}".casefold()


def round_half(value: float) -> float:
    # Scores move in half points. Halfway values round up, not to even, so 4.25 gives 4.5.
    return float(floor(Fraction(value).limit_denominator(1000) * 2 + Fraction(1, 2)) / 2)


def matching(patterns: dict[str, re.Pattern[str]], text: str) -> set[str]:
    return {name for name, pattern in patterns.items() if pattern.search(text)}


def distinct_by_source(items: Iterable[Evidence]) -> list[Evidence]:
    """Keep the first item from each independent source."""
    seen: set[str] = set()
    unique = []
    for item in items:
        if item.independence_key not in seen:
            seen.add(item.independence_key)
            unique.append(item)
    return unique


def sourced_confidence(base: float, per_source: float, sources: int, cap: float) -> float:
    return min(cap, round(base + per_source * sources, 2))
