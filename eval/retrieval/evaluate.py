"""Measure retrieval quality against the running knowledge service.

    python -m eval.retrieval.evaluate --knowledge-url http://127.0.0.1:8004
    python -m eval.retrieval.evaluate --write-baseline     # after an intended change

Exits with status 1 when a gated measure drops below eval/retrieval/baseline.json.
"""

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from eval.retrieval.metrics import GATED, Search, evaluate, load_queries, regressions
from services.evidence_contracts import RetrievalDriftReport

HERE = Path(__file__).parent
RESULTS = HERE.parents[1] / "eval" / "results" / "retrieval.json"
LIMIT = 8
DEFAULT_QUERIES = HERE / "queries.jsonl"
DEFAULT_BASELINE = HERE / "baseline.json"


def http_search(client: httpx.Client, strategy: str | None, seen: set[str]) -> Search:
    def search(text: str) -> tuple[list[str], list[str]]:
        payload = {"query": text, "limit": LIMIT}
        if strategy is not None:
            payload["strategy"] = strategy
        response = client.post("/search", json=payload).raise_for_status()
        seen.add(response.headers.get("X-Retrieval-Strategy", "unspecified"))
        rows = response.json()
        return [row["card_id"] for row in rows], [row["source"] for row in rows]

    return search


def measure(knowledge_url: str, queries_path: Path, strategy: str | None = None) -> dict[str, Any]:
    queries = load_queries(queries_path)
    seen: set[str] = set()
    with httpx.Client(base_url=knowledge_url, timeout=10, trust_env=False) as client:
        report = evaluate(queries, http_search(client, strategy, seen))
    report["retrieval_strategies"] = sorted(seen)
    report["query_set_sha256"] = hashlib.sha256(queries_path.read_bytes()).hexdigest()
    return report


def compare_with_baseline(report: dict[str, Any], baseline_path: Path) -> RetrievalDriftReport:
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    if baseline.get("query_set_sha256") != report["query_set_sha256"]:
        raise ValueError("The query labels changed. Compare against a baseline for this query file.")
    return RetrievalDriftReport.model_validate({
        "measured_at": datetime.now(UTC),
        "query_set_sha256": report["query_set_sha256"],
        "queries": report["queries"],
        "retrieval_strategies": report["retrieval_strategies"],
        "baseline": {key: baseline[key] for key in GATED},
        "current": {key: report[key] for key in GATED},
        "regressions": regressions(report, baseline),
        "queries_with_no_relevant_result": report["queries_with_no_relevant_result"],
    })


def publish_report(knowledge_url: str, report: RetrievalDriftReport) -> None:
    with httpx.Client(base_url=knowledge_url, timeout=10, trust_env=False) as client:
        client.put("/retrieval-drift", json=report.model_dump(mode="json")).raise_for_status()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--knowledge-url", default="http://127.0.0.1:8004")
    parser.add_argument("--queries", type=Path, default=DEFAULT_QUERIES)
    parser.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE)
    parser.add_argument("--output", type=Path, default=RESULTS)
    parser.add_argument("--write-baseline", action="store_true")
    parser.add_argument("--publish", action="store_true", help="publish the comparison to the Operations dashboard")
    parser.add_argument("--strategy", choices=("keyword", "hybrid"))
    options = parser.parse_args()

    if options.publish and options.write_baseline:
        parser.error("Publish against the checked-in baseline without --write-baseline.")
    report = measure(options.knowledge_url, options.queries, options.strategy)
    options.output.parent.mkdir(parents=True, exist_ok=True)
    options.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    summary = {key: value for key, value in report.items() if key != "per_query"}
    print(json.dumps(summary, indent=2))

    seen = report["retrieval_strategies"]
    if options.strategy is not None and seen != [options.strategy]:
        raise SystemExit(f"Expected {options.strategy} retrieval, observed {', '.join(seen)}.")
    if options.write_baseline:
        options.baseline.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote {options.baseline}")
        return
    try:
        comparison = compare_with_baseline(report, options.baseline)
        if options.publish:
            publish_report(options.knowledge_url, comparison)
    except (OSError, httpx.HTTPError, ValueError) as exc:
        raise SystemExit(str(exc)) from None
    failures = comparison.regressions
    if failures:
        print("Retrieval quality dropped: " + "; ".join(failures), file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
