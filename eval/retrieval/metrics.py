"""Retrieval quality measures over hand-labelled queries. Pure functions with no service dependency."""

import json
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

K = 5


@dataclass(frozen=True)
class Query:
    id: str
    text: str
    relevant: frozenset[str]
    note: str = ""


@dataclass(frozen=True)
class QueryResult:
    id: str
    first_relevant_rank: int | None
    recall_at_5: float
    precision_at_5: float
    sources_in_results: int
    returned: int


def load_queries(path: Path) -> list[Query]:
    queries = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        queries.append(Query(row["id"], row["query"], frozenset(row["relevant"]), row.get("note", "")))
    if len({query.id for query in queries}) != len(queries):
        raise ValueError("Query ids must be unique.")
    if any(not query.relevant for query in queries):
        raise ValueError("Every query needs at least one relevant card.")
    return queries


def score_query(query: Query, card_ids: Sequence[str], sources: Sequence[str]) -> QueryResult:
    ranks = [rank for rank, card_id in enumerate(card_ids, start=1) if card_id in query.relevant]
    top = card_ids[:K]
    hits = sum(card_id in query.relevant for card_id in top)
    return QueryResult(
        id=query.id,
        first_relevant_rank=ranks[0] if ranks else None,
        recall_at_5=hits / len(query.relevant),
        precision_at_5=hits / K,
        sources_in_results=len(set(sources)),
        returned=len(card_ids),
    )


def summarize(results: Sequence[QueryResult]) -> dict[str, object]:
    count = len(results)
    return {
        "queries": count,
        "recall_at_5": round(sum(r.recall_at_5 for r in results) / count, 4),
        "precision_at_5": round(sum(r.precision_at_5 for r in results) / count, 4),
        "hit_rate_at_5": round(sum(r.first_relevant_rank is not None and r.first_relevant_rank <= K for r in results) / count, 4),
        "mrr": round(sum(1 / r.first_relevant_rank for r in results if r.first_relevant_rank) / count, 4),
        "mean_sources_in_results": round(sum(r.sources_in_results for r in results) / count, 2),
        "queries_with_no_relevant_result": [r.id for r in results if r.first_relevant_rank is None],
    }


Search = Callable[[str], tuple[list[str], list[str]]]


def evaluate(queries: Sequence[Query], search: Search) -> dict[str, object]:
    results = [score_query(query, *search(query.text)) for query in queries]
    return summarize(results) | {"per_query": [asdict(result) for result in results]}


GATED = ("recall_at_5", "precision_at_5", "hit_rate_at_5", "mrr")


def regressions(current: dict[str, object], baseline: dict[str, object], tolerance: float = 0.02) -> list[str]:
    """Name each gated measure that fell below the baseline by more than the tolerance."""
    failures = []
    for name in GATED:
        now, before = current[name], baseline[name]
        if isinstance(now, float) and isinstance(before, float) and now < before - tolerance:
            failures.append(f"{name} fell from {before} to {now}")
    return failures
