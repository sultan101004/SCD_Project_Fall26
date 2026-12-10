import asyncio
import json
from typing import Any
from uuid import UUID, uuid4

import httpx

from services.orchestrator.api import create_app
from services.verdict.api import app as verdict_app


def test_validation_trace_is_visible_only_to_the_run_owner() -> None:
    owner = str(uuid4())
    saved: dict[str, dict[str, Any]] = {}

    def profile(request: httpx.Request) -> httpx.Response:
        if request.headers.get("X-Run-Owner") != owner:
            return httpx.Response(404)
        if request.url.path.endswith("/trace"):
            return httpx.Response(404)
        if request.method in {"POST", "PUT"}:
            payload = json.loads(request.content)
            saved[payload["run_id"]] = payload
            return httpx.Response(200, json={"run_id": payload["run_id"]})
        run = saved.get(request.url.path.rsplit("/", 1)[-1])
        return httpx.Response(200, json=run) if run is not None else httpx.Response(404)

    async def exercise() -> None:
        called = asyncio.Event()
        release = asyncio.Event()
        verdict = httpx.ASGITransport(app=verdict_app)

        async def hold_verdict(request: httpx.Request) -> httpx.Response:
            called.set()
            await release.wait()
            return await verdict.handle_async_request(request)

        app = create_app(
            "http://verdict", httpx.MockTransport(hold_verdict), profile_transport=httpx.MockTransport(profile),
        )
        async with httpx.AsyncClient(base_url="http://orchestrator", transport=httpx.ASGITransport(app=app)) as client:
            launch = asyncio.create_task(client.post("/validate", json={
                "goal": "portfolio", "available_hours": 120,
            }, headers={"X-Run-Owner": owner}))
            try:
                await asyncio.wait_for(called.wait(), timeout=5)
                run = next(iter(saved))
                path = f"/runs/{run}/activity"
                assert (await client.get(path)).status_code == 404
                assert (await client.get(path, headers={"X-Run-Owner": str(uuid4())})).status_code == 404
                active = (await client.get(path, headers={"X-Run-Owner": owner})).json()
                assert active["run"]["status"] == "running"
                assert [(e["stage"], e["status"]) for e in active["trace"]["events"]] == [
                    ("verdict", "started"), ("tool_call", "started"),
                ]
            finally:
                release.set()
                response = await launch
            run = response.json()["run_id"]
            finished = (await client.get(path, headers={"X-Run-Owner": owner})).json()
            assert finished["run"]["status"] == "completed"
            assert [e["status"] for e in finished["trace"]["events"]] == ["started", "started", "completed", "completed"]
            trace = f"/runs/{run}/trace"
            assert (await client.get(trace)).status_code == 401
            assert (await client.get(trace, headers={"X-Run-Owner": str(uuid4())})).status_code == 404
            result = await client.get(trace, headers={"X-Run-Owner": owner})
            assert result.status_code == 200, result.text
            events = result.json()["events"]
            assert all(event["run_id"] == run and event["status"] == "completed" for event in events)
            assert events[0]["details"] == {"service": "verdict", "operation": "decide"}
            assert events[0]["duration_ms"] >= 0

    asyncio.run(exercise())


def test_trace_is_durable_across_workers_and_scoped_to_owner() -> None:
    from services.profiles.api import create_app as create_profiles
    from services.profiles.tests.fakes import (
        MemoryIdeaStore,
        MemoryProfileStore,
        MemoryRunStore,
    )

    records = MemoryRunStore()
    profiles = httpx.ASGITransport(app=create_profiles(
        MemoryProfileStore(), records, MemoryIdeaStore(),
    ))
    verdict = httpx.ASGITransport(app=verdict_app)
    first = create_app("http://verdict", verdict, profile_transport=profiles)
    second = create_app("http://verdict", verdict, profile_transport=profiles)
    owner = uuid4()
    headers = {"X-Run-Owner": str(owner)}

    async def exercise() -> None:
        async with (
            httpx.AsyncClient(base_url="http://worker1", transport=httpx.ASGITransport(app=first)) as worker1,
            httpx.AsyncClient(base_url="http://worker2", transport=httpx.ASGITransport(app=second)) as worker2,
        ):
            response = await worker1.post("/validate", json={
                "goal": "portfolio", "available_hours": 120,
            }, headers=headers)
            assert response.status_code == 202
            run_id = response.json()["run_id"]
            path = f"/runs/{run_id}/trace"
            stored = await worker2.get(path, headers=headers)
            assert stored.status_code == 200 and len(stored.json()["events"]) == 2
            assert records.read_trace(owner, UUID(run_id)) is not None
            assert (await worker2.get(path)).status_code == 401
            assert (await worker2.get(path, headers={"X-Run-Owner": str(uuid4())})).status_code == 404
            async with httpx.AsyncClient(base_url="http://profiles", transport=profiles) as profile:
                assert (await profile.put(path, headers=headers, json=stored.json())).status_code == 204
                tampered = stored.json()
                tampered["events"][0]["details"]["prompt"] = "Do not store personal data."
                assert (await profile.put(path, headers=headers, json=tampered)).status_code == 422
                assert (await worker2.get(path, headers=headers)).json() == stored.json()

    asyncio.run(exercise())
