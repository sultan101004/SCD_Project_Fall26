import asyncio

import httpx

from services.tools.api import create_app


def hit(identifier: str, **changes: object) -> dict[str, object]:
    return {
        "objectID": identifier, "title": "Show HN: Lab planner", "story_text": "<p>Plans labs.</p>",
        "author": "someone", "created_at_i": 1730000000, "url": "https://github.com/Author/Lab-Planner",
    } | changes


def test_theme_search_uses_a_fixed_query_pages_and_keeps_only_valid_stories() -> None:
    requested: list[httpx.Request] = []

    def upstream(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        requested.append(request)
        return httpx.Response(200, json={"hits": [
            hit("10"), hit("11", title=None), hit("12", author=None), hit("abc"), hit("13", story_text=None, url=None),
        ]})

    async def exercise() -> None:
        service = create_app(httpx.MockTransport(upstream))
        async with httpx.AsyncClient(base_url="http://tools", transport=httpx.ASGITransport(app=service)) as client:
            response = await client.get("/hn/search/study", params={"page": 2, "query": "untrusted"})
            stories = response.json()
            assert [story["id"] for story in stories] == [10, 13]
            assert stories[0]["text"] == "Plans labs." and stories[0]["project_key"] == "github.com/author/lab-planner"
            assert stories[0]["independence_key"].startswith("hackernews:")
            assert (await client.get("/hn/search/study", params={"page": 10})).status_code == 422
            assert (await client.get("/hn/search/not-a-theme")).status_code == 422
            remote, = requested
            assert remote.url.host == "hn.algolia.com" and remote.url.path == "/api/v1/search"
            assert remote.url.params["query"] == "study planner" and remote.url.params["page"] == "2"
            assert remote.url.params["tags"] == "(ask_hn,show_hn)" and remote.url.params["hitsPerPage"] == "100"

    asyncio.run(exercise())
