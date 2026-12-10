#!/usr/bin/env python3
"""Probe real SCD completion deployment with labelled synthetic worked-example inputs."""
import argparse
import json
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic, sleep
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
GATES = ("evidence", "feasibility", "risk", "duplicate")


def request(base, path, payload=None):
    data = None if payload is None else json.dumps(payload).encode()
    req = Request(base.rstrip("/") + path, data=data, headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=10) as response:
        return response.status, response.headers, json.load(response)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def verdict_cases(fixture):
    base = deepcopy(fixture)
    yield ("baseline", base, "GO", ("pass",) * 4, None)
    evidence = deepcopy(base)
    evidence["evidence"][2]["independence_key"] = evidence["evidence"][1]["independence_key"]
    yield ("independent-evidence gate", evidence, "INSUFFICIENT_EVIDENCE",
           ("fail", "not_checked", "not_checked", "not_checked"), "At least 3 independent sources")
    feasibility = deepcopy(base)
    feasibility["profile"]["available_hours"] = 89
    yield ("feasibility gate, 89h vs 90h", feasibility, "NO-GO",
           ("pass", "fail", "not_checked", "not_checked"), "exceeds available time by 1 hour")
    risk = deepcopy(base)
    risk["facts"]["risk_blocker"] = "Required consent is unavailable (synthetic test)."
    yield ("risk gate", risk, "NO-GO",
           ("pass", "pass", "fail", "not_checked"), "Required consent is unavailable")
    duplicate = deepcopy(base)
    duplicate["facts"]["duplicate_product"] = "Synthetic ExampleApp"
    score = next(item for item in duplicate["scores"] if item["dimension"] == "differentiation")
    score["score"] = 2.99
    yield ("duplicate gate", duplicate, "NO-GO",
           ("pass", "pass", "pass", "fail"), "Synthetic ExampleApp already offers the same core features")


def gateway_case(base, hours, expected, expected_gate):
    status, _, response = request(base, "/validate", {"goal": "portfolio", "available_hours": hours})
    require(status == 202 and "run_id" in response, f"Validate submission failed: {status} {response}")
    identifier = response["run_id"]
    deadline = monotonic() + 35
    while monotonic() < deadline:
        _, _, run = request(base, f"/runs/{identifier}")
        if run["status"] == "completed":
            card = run["verdict"]
            require(card["verdict"] == expected and card["gates"]["feasibility"] == expected_gate,
                    f"Gateway {hours}h had unexpected outcome: {card}")
            return {"hours": hours, "verdict": card["verdict"], "feasibility": expected_gate, "reason": card["reason"]}
        require(run["status"] != "failed", f"Gateway {hours}h failed: {run.get('error')}")
        sleep(0.25)
    raise TimeoutError(f"Gateway {hours}h validation did not complete")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verdict-url", default="http://127.0.0.1:18084")
    parser.add_argument("--gateway-url", help="Optionally run public Validate flow at 120h and 60h")
    parser.add_argument("--fixture", type=Path, default=ROOT / "examples" / "worked_example.json")
    args = parser.parse_args()
    fixture = json.loads(args.fixture.read_text())
    _, _, ready = request(args.verdict_url, "/ready")
    require(ready.get("status") == "ready", f"Verdict service not ready: {ready}")
    print(json.dumps({"captured_at_utc": datetime.now(UTC).isoformat(),
                      "rules_version": ready.get("version"), "verdict_url": args.verdict_url,
                      "fixture": args.fixture.name, "fixture_kind": "synthetic worked-example inputs",
                      "execution": "live HTTP; no direct Python engine calls"}, sort_keys=True), flush=True)
    for name, payload, expected, states, reason in verdict_cases(fixture):
        status, headers, card = request(args.verdict_url, "/verdict", payload)
        gates = dict(zip(GATES, states, strict=True))
        require(status == 200 and card["verdict"] == expected and card["gates"] == gates,
                f"{name}: unexpected status or gate result: {status} {card}")
        require(reason is None or reason in card["reason"], f"{name}: wrong reason: {card['reason']}")
        print(json.dumps({"case": name, "status": status, "verdict": card["verdict"], "gates": card["gates"],
                              "reason": card["reason"], "stability": card.get("stability"),
                              "cache": headers.get("X-Cache")}, sort_keys=True), flush=True)
    if args.gateway_url:
        for hours, expected, gate in ((120, "GO", "pass"), (60, "NO-GO", "fail")):
            print(json.dumps(dict(case="gateway worked example", **gateway_case(args.gateway_url, hours, expected, gate)),
                             sort_keys=True), flush=True)
    print("PASS: four hard gates and baseline" + ("; two gateway runs" if args.gateway_url else ""))


if __name__ == "__main__":
    main()
