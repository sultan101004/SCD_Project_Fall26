"""Measure retrieval quality against the running knowledge service.

    python -m eval.retrieval.evaluate --knowledge-url http://127.0.0.1:8004
    python -m eval.retrieval.evaluate --write-baseline     # after an intended change

Exits with status 1 when a gated measure drops below eval/retrieval/baseline.json.
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path

import httpx

from eval.retrieval.metrics import Query, Search, evaluate, load_queries, regressions

HERE = Path(__file__).parent
RESULTS = HERE.parents[1] / "eval" / "results" / "retrieval.json"
LIMIT = 8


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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--knowledge-url", default="http://127.0.0.1:8004")
    parser.add_argument("--queries", type=Path, default=HERE / "queries.jsonl")
    parser.add_argument("--baseline", type=Path, default=HERE / "baseline.json")
    parser.add_argument("--output", type=Path, default=RESULTS)
    parser.add_argument("--write-baseline", action="store_true")
    parser.add_argument("--strategy", choices=("keyword", "hybrid"))
    options = parser.parse_args()

    queries: list[Query] = load_queries(options.queries)
    seen: set[str] = set()
    with httpx.Client(base_url=options.knowledge_url, timeout=10, trust_env=False) as client:
        report = evaluate(queries, http_search(client, options.strategy, seen))
    report["retrieval_strategies"] = sorted(seen)
    report["query_set_sha256"] = hashlib.sha256(options.queries.read_bytes()).hexdigest()
    options.output.parent.mkdir(parents=True, exist_ok=True)
    options.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    summary = {key: value for key, value in report.items() if key != "per_query"}
    print(json.dumps(summary, indent=2))

    if options.strategy is not None and seen != {options.strategy}:
        raise SystemExit(f"Expected {options.strategy} retrieval, observed {', '.join(sorted(seen))}.")
    if options.write_baseline:
        options.baseline.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote {options.baseline}")
        return
    baseline = json.loads(options.baseline.read_text(encoding="utf-8"))
    if baseline.get("query_set_sha256") != report["query_set_sha256"]:
        raise SystemExit("The query labels changed. Compare against a baseline for this query file.")
    failures = regressions(report, baseline)
    if failures:
        print("Retrieval quality dropped: " + "; ".join(failures), file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
