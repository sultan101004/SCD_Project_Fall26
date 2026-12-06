import json
from pathlib import Path

import pytest

from eval.retrieval.metrics import (
    Query,
    evaluate,
    load_queries,
    regressions,
    score_query,
)


def query(*relevant: str) -> Query:
    return Query("q", "text", frozenset(relevant))


def test_scores_count_only_the_first_five_results() -> None:
    result = score_query(query("a", "b", "z"), ["x", "a", "y", "b", "w", "z"], ["github", "hackernews"] * 3)
    assert result.first_relevant_rank == 2
    assert result.recall_at_5 == pytest.approx(2 / 3)
    assert result.precision_at_5 == pytest.approx(2 / 5)
    assert result.sources_in_results == 2 and result.returned == 6


def test_recall_counts_all_relevant_cards_in_the_denominator() -> None:
    relevant = [f"card-{index}" for index in range(10)]
    result = score_query(query(*relevant), relevant[:5], ["github"] * 5)
    assert result.recall_at_5 == 0.5
    assert result.precision_at_5 == 1.0


def test_no_relevant_result_is_reported_by_query_id() -> None:
    queries = [Query("hit", "a", frozenset({"a"})), Query("miss", "b", frozenset({"zzz"}))]
    report = evaluate(queries, lambda text: ([text, "other"], ["github", "github"]))
    assert report["queries"] == 2 and report["recall_at_5"] == 0.5 and report["hit_rate_at_5"] == 0.5
    assert report["mrr"] == 0.5 and report["queries_with_no_relevant_result"] == ["miss"]


def test_regression_gate_allows_a_small_dip_and_names_big_drops() -> None:
    baseline: dict[str, object] = {"recall_at_5": 0.7, "precision_at_5": 0.8, "hit_rate_at_5": 0.9, "mrr": 0.6}
    assert regressions(baseline | {"recall_at_5": 0.69, "mrr": 0.75}, baseline) == []
    failures = regressions(baseline | {"recall_at_5": 0.5, "precision_at_5": 0.6, "mrr": 0.2}, baseline)
    assert [failure.split(" ")[0] for failure in failures] == ["recall_at_5", "precision_at_5", "mrr"]


def test_query_file_needs_unique_ids_and_labelled_cards(tmp_path: Path) -> None:
    path = tmp_path / "queries.jsonl"
    path.write_text(json.dumps({"id": "a", "query": "x", "relevant": ["c1"]}) + "\n\n", encoding="utf-8")
    assert load_queries(path)[0].relevant == frozenset({"c1"})
    path.write_text(json.dumps({"id": "a", "query": "x", "relevant": []}) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="relevant"):
        load_queries(path)
    row = json.dumps({"id": "a", "query": "x", "relevant": ["c1"]})
    path.write_text(f"{row}\n{row}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="unique"):
        load_queries(path)
