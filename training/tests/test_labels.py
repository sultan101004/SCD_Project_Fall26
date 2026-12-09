import asyncio
import json
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

from services.scorer.judge import GroqCompleter
from training import labels
from training.prepare import write_rows

SOURCE = Path(labels.__file__).parent / "data" / "train.jsonl"


def setup_pilot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, statuses: Iterator[int],
) -> tuple[Path, Path, list[str]]:
    source = tmp_path / "train.jsonl"
    write_rows(source, labels.read_rows(SOURCE)[:8])
    attempted: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        prompt = json.loads(json.loads(request.content)["messages"][1]["content"])
        attempted.append(prompt["dimension"])
        status = next(statuses, 200)
        if status == 429:
            return httpx.Response(429, headers={"retry-after": "1"})
        if status == 400:
            return httpx.Response(status, json={"error": {
                "type": "invalid_request_error",
                "message": "Your credit balance is too low. Key: test-key",
            }})
        return httpx.Response(status, json={"choices": [{"message": {"content": json.dumps({
            "score": 3, "confidence": 0.5, "evidence_ids": [prompt["evidence"][0]["id"]],
            "reason": "Evidence supports the estimate.",
        })}}]})

    completer = GroqCompleter("test-key", transport=httpx.MockTransport(respond))
    monkeypatch.setattr(labels, "completer_from_environment", lambda: completer)
    return source, tmp_path / "train-labelled.jsonl", attempted


def test_pilot_limits_attempts_and_resumes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source, output, attempted = setup_pilot(tmp_path, monkeypatch, iter(()))
    dimensions = [row["request"]["dimension"] for row in labels.read_rows(source)]

    asyncio.run(labels.label(source, output, limit=6))
    assert attempted == dimensions[:6]
    saved = labels.read_rows(output)
    assert all(row["label"] is not None for row in saved[:6])
    assert all(row["label"] is None for row in saved[6:])

    asyncio.run(labels.label(source, output, limit=6))
    assert attempted == dimensions
    assert labels.read_rows(output)[:6] == saved[:6]
    assert all(row["label"] is not None for row in labels.read_rows(output))


def test_api_error_stops_and_keeps_the_last_checkpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    source, output, attempted = setup_pilot(tmp_path, monkeypatch, iter((200, 401)))
    with pytest.raises(SystemExit, match="HTTP 401"):
        asyncio.run(labels.label(source, output, limit=6))
    assert len(attempted) == 2
    assert sum(row["label"] is not None for row in labels.read_rows(output)) == 1


def test_bad_request_shows_provider_message_without_the_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    source, output, attempted = setup_pilot(tmp_path, monkeypatch, iter((400,)))
    with pytest.raises(SystemExit, match=r"HTTP 400\. Your credit balance is too low") as caught:
        asyncio.run(labels.label(source, output, limit=6))
    assert "test-key" not in str(caught.value)
    assert len(attempted) == 1


def test_non_json_error_shows_body_and_response_metadata() -> None:
    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions", headers={"authorization": "Bearer test-key"})
    response = httpx.Response(
        400, request=request, text="Request blocked for test-key.\nTry again.",
        headers={"content-type": "text/plain; charset=utf-8", "request-id": "req_test"},
    )
    error = httpx.HTTPStatusError("Bad Request", request=request, response=response)
    assert labels.describe_api_error(error) == (
        "Groq returned HTTP 400. Request blocked for [redacted]. Try again. (text/plain, req_test)"
    )


def test_groq_rate_limit_shows_retry_delay_without_the_key() -> None:
    request = httpx.Request(
        "POST", "https://api.groq.com/openai/v1/chat/completions", headers={"authorization": "Bearer test-key"},
    )
    response = httpx.Response(
        429, request=request, json={"error": {"message": "Quota reached for test-key."}},
        headers={"retry-after": "30"},
    )
    error = httpx.HTTPStatusError("Too Many Requests", request=request, response=response)
    detail = labels.describe_api_error(error)
    assert detail.startswith("Groq returned HTTP 429. Quota reached for [redacted].")
    assert detail.endswith("Retry after 30 seconds. Rerun to continue from the saved labels.")


def test_short_quota_reset_retries_the_same_row(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source, output, attempted = setup_pilot(tmp_path, monkeypatch, iter((429, 429, 200, 200)))
    delays: list[int] = []

    async def sleep(seconds: int) -> None:
        delays.append(seconds)

    monkeypatch.setattr(labels.asyncio, "sleep", sleep)
    asyncio.run(labels.label(source, output, limit=2, wait_for_quota=True))
    assert delays == [5, 5]
    assert attempted == ["demand_pain", "demand_pain", "demand_pain", "competition"]
    assert sum(row["label"] is not None for row in labels.read_rows(output)) == 2
