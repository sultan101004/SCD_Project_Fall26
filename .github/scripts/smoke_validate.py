"""Check the deployed Compose services using the gateway's public routes."""

import json
import sys
from time import monotonic, sleep
from urllib.request import Request, urlopen


def verify_verdict(base_url: str, hours: int, expected: str, expected_gate: str) -> None:
    payload = json.dumps({"goal": "portfolio", "available_hours": hours}).encode()
    request = Request(
        f"{base_url}/validate",
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=10) as response:
        assert response.status == 202, f"Unexpected submission status: {response.status}"
        run_id = json.load(response)["run_id"]

    deadline = monotonic() + 35
    while monotonic() < deadline:
        with urlopen(f"{base_url}/runs/{run_id}", timeout=10) as response:
            run = json.load(response)
        if run["status"] == "completed":
            card = run["verdict"]
            assert card["verdict"] == expected, card
            assert card["gates"]["feasibility"] == expected_gate, card
            print(f"{hours} hours: {expected}, feasibility {expected_gate}")
            return
        if run["status"] == "failed":
            raise AssertionError(f"Validation {run_id} failed: {run.get('error')}")
        sleep(0.5)

    raise TimeoutError(f"Validation {run_id} did not finish before the deadline")


if __name__ == "__main__":
    gateway_url = sys.argv[1].rstrip("/")
    verify_verdict(gateway_url, 120, "GO", "pass")
    verify_verdict(gateway_url, 60, "NO-GO", "fail")
