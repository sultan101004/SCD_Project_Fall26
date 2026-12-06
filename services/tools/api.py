import asyncio
import json
import os
from collections import OrderedDict
from dataclasses import dataclass
from time import monotonic, time
from typing import Annotated, Literal

import httpx
from fastapi import FastAPI, HTTPException, Path, status
from pydantic import Field, TypeAdapter, ValidationError

from services.evidence_contracts import (
    GitHubRepository,
    GitHubTopic,
    HackerNewsStory,
    ProductHuntLaunch,
    ProductHuntTopic,
    StoryId,
)
from services.validation_contracts import Readiness

from .github import (
    GITHUB_API,
    GITHUB_API_VERSION,
    REPOSITORIES_PER_TOPIC,
    TOPIC_QUERIES,
    RepositorySearch,
    to_repository,
)
from .hacker_news import PublicItem, to_story
from .product_hunt import (
    POST_QUERY,
    POSTS_PER_TOPIC,
    PRODUCT_HUNT_API,
    TOPIC_SLUGS,
    PostsResponse,
    to_launch,
)

HN_API = "https://hacker-news.firebaseio.com"
CACHE_LIMIT = 256
FEED_SCHEMA = TypeAdapter[Annotated[list[StoryId], Field(max_length=200)]](
    Annotated[list[StoryId], Field(max_length=200)]
)


@dataclass(frozen=True)
class PublicSource:
    name: str
    url: str
    spacing: float
    headers: dict[str, str]


HACKER_NEWS = PublicSource("Hacker News", HN_API, 0.25, {"Accept": "application/json"})
GITHUB = PublicSource(
    "GitHub",
    GITHUB_API,
    6.1,
    {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": GITHUB_API_VERSION},
)


PRODUCT_HUNT = PublicSource("Product Hunt", PRODUCT_HUNT_API, 2.0, {"Accept": "application/json"})


def retry_delay(headers: httpx.Headers) -> float:
    retry_after = headers.get("Retry-After", "")
    reset = headers.get("X-RateLimit-Reset", "")
    reported_delay = int(retry_after) if retry_after.isdecimal() else 0
    reset_delay = int(reset) - time() if reset.isdecimal() and headers.get("X-RateLimit-Remaining") == "0" else 0
    return max(60, reported_delay, reset_delay)


def create_app(
    transport: httpx.AsyncBaseTransport | None = None, product_hunt_token: str | None = None
) -> FastAPI:
    api = FastAPI(title="Evidence Tool Layer")
    locks = {source.url: asyncio.Lock() for source in (HACKER_NEWS, GITHUB, PRODUCT_HUNT)}
    cached: OrderedDict[tuple[str, str, str], tuple[float, bytes]] = OrderedDict()
    next_request_at: dict[str, float] = {}
    backoff_until: dict[str, float] = {}

    async def fetch(
        source: PublicSource,
        path: str,
        ttl: int,
        params: dict[str, str | int] | None = None,
        graphql: dict[str, object] | None = None,
        token: str | None = None,
    ) -> bytes:
        key = (source.url, path, str(httpx.QueryParams(params)) + json.dumps(graphql, sort_keys=True))
        unavailable = f"{source.name} is temporarily unavailable."
        async with locks[source.url]:
            entry = cached.get(key)
            if entry is not None and monotonic() < entry[0]:
                cached.move_to_end(key)
                return entry[1]
            if monotonic() < backoff_until.get(source.url, 0):
                raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, unavailable)
            await asyncio.sleep(max(0, next_request_at.get(source.url, 0) - monotonic()))
            next_request_at[source.url] = monotonic() + source.spacing
            try:
                async with httpx.AsyncClient(
                    base_url=source.url,
                    timeout=5,
                    trust_env=False,
                    follow_redirects=False,
                    transport=transport,
                    headers={
                        "User-Agent": "CS4032-Idea-Validator/0.1",
                        **source.headers,
                        **({"Authorization": f"Bearer {token}"} if token else {}),
                    },
                ) as client:
                    result = (
                        await client.post(path, json=graphql) if graphql is not None
                        else await client.get(path, params=params)
                    )
                    result.raise_for_status()
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code in (403, 429):
                    backoff_until[source.url] = monotonic() + retry_delay(exc.response.headers)
                raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, unavailable) from exc
            except httpx.HTTPError as exc:
                raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, unavailable) from exc
            cached[key] = (monotonic() + ttl, result.content)
            cached.move_to_end(key)
            if len(cached) > CACHE_LIMIT:
                cached.popitem(last=False)
            return result.content

    @api.get("/health")
    def health() -> dict[str, str]:
        return {"status": "alive"}

    @api.get("/ready")
    def ready() -> Readiness:
        return Readiness()

    @api.get("/hn/feeds/{feed}")
    async def stories(feed: Literal["ask", "show"]) -> list[StoryId]:
        try:
            return FEED_SCHEMA.validate_json(await fetch(HACKER_NEWS, f"/v0/{feed}stories.json", ttl=300))
        except ValidationError as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Hacker News returned an invalid feed.") from exc

    @api.get("/hn/items/{story_id}")
    async def item(story_id: Annotated[int, Path(gt=0, le=2_147_483_647)]) -> HackerNewsStory | None:
        raw = await fetch(HACKER_NEWS, f"/v0/item/{story_id}.json", ttl=3600)
        try:
            public = PublicItem.model_validate_json(raw)
        except ValidationError:
            return None
        return to_story(public) if public.id == story_id else None

    @api.get("/github/repositories/{topic}")
    async def repositories(topic: GitHubTopic) -> list[GitHubRepository]:
        payload = await fetch(
            GITHUB, "/search/repositories", ttl=1800,
            params={"q": TOPIC_QUERIES[topic], "sort": "stars", "per_page": REPOSITORIES_PER_TOPIC},
        )
        try:
            result = RepositorySearch.model_validate_json(payload)
        except ValidationError as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, "GitHub returned an invalid repository feed.") from exc
        return [repository for item in result.items if (repository := to_repository(item)) is not None]

    @api.get("/producthunt/posts/{topic}")
    async def product_hunt_posts(topic: ProductHuntTopic) -> list[ProductHuntLaunch]:
        if not product_hunt_token:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Product Hunt is not configured.")
        payload = await fetch(
            PRODUCT_HUNT, "/v2/api/graphql", ttl=1800, token=product_hunt_token,
            graphql={"query": POST_QUERY, "variables": {"topic": TOPIC_SLUGS[topic], "first": POSTS_PER_TOPIC}},
        )
        try:
            result = PostsResponse.model_validate_json(payload)
        except ValidationError as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Product Hunt returned an invalid post list.") from exc
        return [launch for edge in result.data.posts.edges if (launch := to_launch(edge.node)) is not None]

    return api


app = create_app(product_hunt_token=os.environ.get("PRODUCT_HUNT_TOKEN") or None)
