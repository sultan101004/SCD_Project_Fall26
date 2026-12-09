import asyncio

import httpx

from services.tools.api import create_app
from services.tools.robots import RobotsPolicy


def test_specific_groups_wildcards_and_longest_match() -> None:
    policy = RobotsPolicy.parse(
        """
        User-agent: *
        Disallow: /
        User-agent: CS4032-IDEA-VALIDATOR
        Crawl-delay: 3
        Disallow: /v0/*
        Allow: /v0/askstories.json$
        User-agent: CS4032-Idea-Validator
        Allow: /v0/item/12.json
        """,
        "CS4032-Idea-Validator",
    )
    assert policy.allows("/v0/askstories.json")
    assert not policy.allows("/v0/askstories.json?extra=1")
    assert policy.allows("/v0/item/12.json")
    assert not policy.allows("/v0/item/99.json")
    assert policy.delay == 3


def test_a_disallowed_source_is_isolated_and_cache_visibility_is_real() -> None:
    requests: list[httpx.Request] = []

    def upstream(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/robots.txt":
            assert "Authorization" not in request.headers
            return httpx.Response(
                200,
                text="User-agent: *\nDisallow: /v2/api/" if request.url.host == "api.producthunt.com" else "",
            )
        assert (request.url.host, request.url.path) == ("hacker-news.firebaseio.com", "/v0/askstories.json")
        return httpx.Response(200, json=[42])

    async def exercise() -> None:
        app = create_app(httpx.MockTransport(upstream), product_hunt_token="fixture-only")
        async with httpx.AsyncClient(base_url="http://tools", transport=httpx.ASGITransport(app=app)) as client:
            blocked = await client.get("/producthunt/posts/developer-tools")
            assert blocked.status_code == 503 and "robots policy" in blocked.json()["detail"]
            first = await client.get("/hn/feeds/ask")
            second = await client.get("/hn/feeds/ask")
            assert first.json() == second.json() == [42]
            assert (first.headers["X-Tool-Cache"], second.headers["X-Tool-Cache"]) == ("miss", "hit")
            counters = (await client.get("/stats")).json()["sources"]
            assert counters["Product Hunt"]["robots_denials"] == 1
            assert counters["Product Hunt"]["upstream_requests"] == 0
            assert counters["Hacker News"]["cache_hits"] == 1
            assert counters["Hacker News"]["upstream_requests"] == 1
        assert [r.url.path for r in requests] == ["/robots.txt", "/robots.txt", "/v0/askstories.json"]

    asyncio.run(exercise())


def test_unavailable_robots_is_cached_without_trying_public_api() -> None:
    paths: list[str] = []

    def upstream(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return httpx.Response(503)

    async def exercise() -> None:
        app = create_app(httpx.MockTransport(upstream))
        async with httpx.AsyncClient(base_url="http://tools", transport=httpx.ASGITransport(app=app)) as client:
            assert (await client.get("/hn/feeds/show")).status_code == 503
            assert (await client.get("/hn/feeds/ask")).status_code == 503
            assert paths == ["/robots.txt"]

    asyncio.run(exercise())
