"""Compare retrieval runs over the same labelled queries."""

import argparse
import json
from pathlib import Path
from typing import Any

from .metrics import GATED, regressions


def drift(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    checksum = before.get("query_set_sha256")
    if not checksum or checksum != after.get("query_set_sha256"):
        raise ValueError("Use retrieval results produced from the same query and label file.")
    previous = {row["id"]: row for row in before["per_query"]}
    current = {row["id"]: row for row in after["per_query"]}
    if previous.keys() != current.keys():
        raise ValueError("Retrieval reports differ in query coverage.")
    changes = {}
    for query_id in sorted(current):
        old_row = previous[query_id]
        new_row = current[query_id]
        if any(old_row[key] != new_row[key] for key in ("first_relevant_rank", "recall_at_5")):
            changes[query_id] = {
                "first_relevant_rank": [old_row["first_relevant_rank"], new_row["first_relevant_rank"]],
                "recall_at_5": [old_row["recall_at_5"], new_row["recall_at_5"]],
            }
    return {
        "query_set_sha256": checksum,
        "queries": len(current),
        "metrics": {
            name: {"before": before[name], "after": after[name], "change": round(after[name] - before[name], 4)}
            for name in GATED
        },
        "regressions": regressions(after, before),
        "query_changes": changes,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args()
    try:
        before, after = (json.loads(path.read_text(encoding="utf-8")) for path in (args.before, args.after))
        report = drift(before, after)
    except (OSError, ValueError, KeyError) as error:
        raise SystemExit(str(error)) from None
    print(json.dumps(report, indent=2))
    if report["regressions"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
