import asyncio
from uuid import uuid4

import httpx

from services.gateway.api import create_app


def test_operations_aggregates_do_not_forward_unexpected_fields() -> None:
    def knowledge(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/coverage"
        return httpx.Response(200, json={"total_cards": 3, "sources": [
            {"source": "github", "cards": 3, "latest_collected_at": "2026-12-01T00:00:00Z", "raw": "exclude"},
        ]})

    def tools(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/stats"
        counters = dict.fromkeys([
            "requests", "cache_hits", "cache_misses", "upstream_requests", "upstream_errors",
            "upstream_rate_limits", "backoff_rejections", "robots_denials", "minimum_spacing_seconds",
            "backoff_remaining_seconds",
        ], 0)
        return httpx.Response(200, json={"scope": "tool_process", "sources": {
            "GitHub": counters | {"configured": True, "api_key": "exclude"},
        }})

    async def exercise() -> None:
        app = create_app("http://orchestrator", knowledge_transport=httpx.MockTransport(knowledge),
                         tools_transport=httpx.MockTransport(tools))
        async with httpx.AsyncClient(base_url="http://gateway", transport=httpx.ASGITransport(app=app)) as client:
            coverage = await client.get("/operations/coverage")
            stats = await client.get("/operations/tools")
            assert coverage.status_code == stats.status_code == 200
            assert coverage.json()["total_cards"] == 3
            assert stats.json()["sources"]["GitHub"]["cache_hits"] == 0
            assert "raw" not in coverage.json()["sources"][0]
            assert "api_key" not in stats.json()["sources"]["GitHub"]
            assert coverage.headers["Cache-Control"] == stats.headers["Cache-Control"] == "no-store"
            trace = await client.get(f"/runs/{uuid4()}/trace")
            assert trace.status_code == 401

    asyncio.run(exercise())
