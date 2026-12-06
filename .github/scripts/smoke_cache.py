"""Check cache hits through the internal service APIs from the orchestrator network."""

import json
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen
from uuid import uuid4


def post(url: str, payload: dict[str, Any]) -> tuple[str, Any]:
    request = Request(url, json.dumps(payload).encode(), {"Content-Type": "application/json"})
    with urlopen(request, timeout=10) as response:
        return response.headers["X-Cache"], json.load(response)


def main() -> None:
    example = json.loads(Path("/app/examples/worked_example.json").read_text())
    example["idea_id"] = str(uuid4())
    url = "http://verdict:8000/verdict"
    first, initial = post(url, example)
    example["run_id"] = str(uuid4())
    second, repeated = post(url, example)
    assert (first, second) == ("miss", "hit"), (first, second)
    assert repeated == initial | {"run_id": example["run_id"]}
    example["profile"]["available_hours"] = 60
    third, shorter = post(url, example)
    assert third == "miss" and shorter["verdict"] == "NO-GO"
    print("Verdict: cold miss, repeated hit with the new run ID, different profile miss.")

    query = {"query": f"student planning notes {uuid4().hex}", "limit": 5}
    first, cards = post("http://knowledge:8000/search", query)
    second, repeated_cards = post("http://knowledge:8000/search", query)
    assert (first, second) == ("miss", "hit") and cards == repeated_cards, (first, second)
    print(f"Retrieval: cold miss, repeated hit, identical {len(cards)} cards.")


if __name__ == "__main__":
    main()
