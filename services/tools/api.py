import asyncio
import json
import os
import re
from collections import OrderedDict
from dataclasses import asdict, dataclass
from email.utils import parsedate_to_datetime
from time import monotonic, time
from typing import Annotated, Literal

import httpx
from fastapi import FastAPI, HTTPException, Path, Query, Response, status
from pydantic import Field, TypeAdapter, ValidationError

from services.evidence_contracts import (
    GitHubRepository,
    GitHubTopic,
    HackerNewsStory,
    HackerNewsTheme,
    ProductHuntLaunch,
    ProductHuntTopic,
    StoryId,
)
from services.validation_contracts import Readiness

from .github import (
    GITHUB_API,
    GITHUB_API_VERSION,
    MAX_PAGES,
    REPOSITORIES_PER_PAGE,
    TOPIC_QUERIES,
    RepositorySearch,
    to_repository,
)
from .hacker_news import PublicItem, to_story
from .hn_search import HITS_PER_PAGE, HN_SEARCH_API, THEME_QUERIES, SearchPage, to_item
from .hn_search import MAX_PAGES as HN_MAX_PAGES
from .hosted_scoring import hosted_scoring_from_environment
from .product_hunt import (
    POST_QUERY,
    POSTS_PER_TOPIC,
    PRODUCT_HUNT_API,
    PRODUCT_HUNT_FEED,
    TOPIC_SLUGS,
    PostsResponse,
    decode_launch_feed,
    to_launch,
)
from .robots import RobotsPolicy
from .text import track_sanitizer

HN_API = "https://hacker-news.firebaseio.com"
CACHE_LIMIT = 256
ROBOTS_TTL = 3600
ROBOTS_FAILURE_TTL = 60
USER_AGENT = "CS4032-Idea-Validator"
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


HN_SEARCH = PublicSource("Hacker News search", HN_SEARCH_API, 0.5, {"Accept": "application/json"})
PRODUCT_HUNT = PublicSource("Product Hunt", PRODUCT_HUNT_API, 2.0, {"Accept": "application/json"})
PRODUCT_HUNT_ATOM = PublicSource("Product Hunt public feed", PRODUCT_HUNT_FEED, 2.0, {"Accept": "application/atom+xml"})
PUBLIC_SOURCES = (HACKER_NEWS, HN_SEARCH, GITHUB, PRODUCT_HUNT, PRODUCT_HUNT_ATOM)


APPROVED_PATHS = {
    HACKER_NEWS.url: re.compile(r"/v0/(?:(?:ask|show)stories|item/[1-9][0-9]*)\.json"),
    HN_SEARCH.url: re.compile(r"/api/v1/search"),
    GITHUB.url: re.compile(r"/search/repositories"),
    PRODUCT_HUNT.url: re.compile(r"/v2/api/graphql"),
    PRODUCT_HUNT_ATOM.url: re.compile(r"/feed"),
}


@dataclass
class ToolCounters:
    requests: int = 0
    cache_hits: int = 0
    cache_misses: int = 0
    upstream_requests: int = 0
    upstream_errors: int = 0
    upstream_rate_limits: int = 0
    backoff_rejections: int = 0
    robots_fetches: int = 0
    robots_denials: int = 0
    sanitizer_lines_blocked: int = 0


def retry_delay(headers: httpx.Headers) -> float:
    retry_after = headers.get("Retry-After", "")
    reset = headers.get("X-RateLimit-Reset", "")
    reported_delay = int(retry_after) if retry_after.isdecimal() else 0
    if retry_after and not retry_after.isdecimal():
        try:
            reported_delay = max(0, int(parsedate_to_datetime(retry_after).timestamp() - time()))
        except (TypeError, ValueError, OverflowError):
            reported_delay = 0
    reset_delay = int(reset) - time() if reset.isdecimal() and headers.get("X-RateLimit-Remaining") == "0" else 0
    return max(60, reported_delay, reset_delay)


def create_app(
    transport: httpx.AsyncBaseTransport | None = None, product_hunt_token: str | None = None
) -> FastAPI:
    api = FastAPI(title="Evidence Tool Layer")
    locks = {source.url: asyncio.Lock() for source in PUBLIC_SOURCES}
    cached: OrderedDict[tuple[str, str, str], tuple[float, bytes]] = OrderedDict()
    next_request_at: dict[str, float] = {}
    backoff_until: dict[str, float] = {}

    sources = PUBLIC_SOURCES
    metrics = {source.url: ToolCounters() for source in sources}
    policies: dict[str, tuple[float, RobotsPolicy]] = {}

    def upstream_client(source: PublicSource, token: str | None = None) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=source.url,
            timeout=5,
            trust_env=False,
            follow_redirects=False,
            transport=transport,
            headers={
                "User-Agent": f"{USER_AGENT}/0.1",
                **source.headers,
                **({"Authorization": f"Bearer {token}"} if token else {}),
            },
        )

    async def robots_policy(source: PublicSource) -> RobotsPolicy:
        previous = policies.get(source.url)
        if previous is not None and monotonic() < previous[0]:
            return previous[1]
        metrics[source.url].robots_fetches += 1
        ttl: float
        try:
            # Robots checks never receive the source API token, nor follow redirects.
            async with upstream_client(source) as client:
                response = await client.get("/robots.txt", headers={"Accept": "text/plain"})
            if response.status_code in (404, 410):
                policy, ttl = RobotsPolicy(), ROBOTS_TTL
            elif response.status_code == 200 and len(response.content) <= 512_000:
                policy = RobotsPolicy.parse(response.text, USER_AGENT)
                ttl = ROBOTS_TTL
            else:
                policy, ttl = RobotsPolicy(blocked=True), ROBOTS_FAILURE_TTL
                if response.status_code in (403, 429):
                    ttl = max(ttl, retry_delay(response.headers))
        except httpx.HTTPError:
            policy, ttl = RobotsPolicy(blocked=True), ROBOTS_FAILURE_TTL
        policies[source.url] = (monotonic() + ttl, policy)
        return policy

    async def fetch(
        source: PublicSource,
        path: str,
        ttl: int,
        response: Response,
        params: dict[str, str | int] | None = None,
        graphql: dict[str, object] | None = None,
        token: str | None = None,
    ) -> bytes:
        allowed = APPROVED_PATHS.get(source.url)
        if allowed is None or not allowed.fullmatch(path):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Destination is not an approved public API path.")
        stats = metrics[source.url]
        stats.requests += 1
        response.headers["X-Tool-Source"] = source.name
        key = (source.url, path, str(httpx.QueryParams(params)) + json.dumps(graphql, sort_keys=True))
        unavailable = f"{source.name} is temporarily unavailable."
        async with locks[source.url]:
            entry = cached.get(key)
            if entry is not None and monotonic() < entry[0]:
                stats.cache_hits += 1
                response.headers["X-Tool-Cache"] = "hit"
                cached.move_to_end(key)
                return entry[1]
            stats.cache_misses += 1
            response.headers["X-Tool-Cache"] = "miss"
            remaining = backoff_until.get(source.url, 0) - monotonic()
            if remaining > 0:
                stats.backoff_rejections += 1
                raise HTTPException(
                    status.HTTP_503_SERVICE_UNAVAILABLE,
                    unavailable,
                    headers={"Retry-After": str(max(1, int(remaining + 0.999)))},
                )
            policy = await robots_policy(source)
            target = path + (f"?{httpx.QueryParams(params)}" if params else "")
            if not policy.allows(target):
                stats.robots_denials += 1
                raise HTTPException(
                    status.HTTP_503_SERVICE_UNAVAILABLE, f"{source.name} robots policy does not allow this request.",
                )
            await asyncio.sleep(max(0, next_request_at.get(source.url, 0) - monotonic()))
            next_request_at[source.url] = monotonic() + max(source.spacing, policy.delay)
            stats.upstream_requests += 1
            try:
                async with upstream_client(source, token) as client:
                    result = (
                        await client.post(path, json=graphql) if graphql is not None
                        else await client.get(path, params=params)
                    )
                    result.raise_for_status()
            except httpx.HTTPStatusError as exc:
                stats.upstream_errors += 1
                headers = None
                if exc.response.status_code in (403, 429):
                    stats.upstream_rate_limits += 1
                    delay = retry_delay(exc.response.headers)
                    backoff_until[source.url] = monotonic() + delay
                    headers = {"Retry-After": str(max(1, int(delay + 0.999)))}
                raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, unavailable, headers=headers) from exc
            except httpx.HTTPError as exc:
                stats.upstream_errors += 1
                raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, unavailable) from exc
            cached[key] = (monotonic() + ttl, result.content)
            cached.move_to_end(key)
            if len(cached) > CACHE_LIMIT:
                cached.popitem(last=False)
            return result.content

    def count_sanitized(source: PublicSource, removed: int) -> None:
        metrics[source.url].sanitizer_lines_blocked += removed

    @api.get("/health")
    def health() -> dict[str, str]:
        return {"status": "alive"}

    @api.get("/ready")
    def ready() -> Readiness:
        return Readiness()

    @api.get("/stats")
    async def stats() -> dict[str, object]:
        now = monotonic()
        return {
            "scope": "this tool process; no credentials or upstream payloads",
            "sources": {
                source.name: {
                    **asdict(metrics[source.url]),
                    "minimum_spacing_seconds": source.spacing,
                    "backoff_remaining_seconds": round(max(0, backoff_until.get(source.url, 0) - now), 2),
                    "robots_policy_cached": source.url in policies and policies[source.url][0] > now,
                    "configured": source != PRODUCT_HUNT or bool(product_hunt_token),
                }
                for source in sources
            },
        }

    @api.get("/hn/feeds/{feed}")
    async def stories(feed: Literal["ask", "show"], response: Response) -> list[StoryId]:
        try:
            return FEED_SCHEMA.validate_json(await fetch(HACKER_NEWS, f"/v0/{feed}stories.json", ttl=300, response=response))
        except ValidationError as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Hacker News returned an invalid feed.") from exc

    @api.get("/hn/items/{story_id}")
    async def item(story_id: Annotated[int, Path(gt=0, le=2_147_483_647)], response: Response) -> HackerNewsStory | None:
        raw = await fetch(HACKER_NEWS, f"/v0/item/{story_id}.json", ttl=3600, response=response)
        try:
            public = PublicItem.model_validate_json(raw)
        except ValidationError:
            return None
        with track_sanitizer(lambda removed: count_sanitized(HACKER_NEWS, removed)):
            return to_story(public) if public.id == story_id else None

    @api.get("/hn/search/{theme}")
    async def search_stories(
        theme: HackerNewsTheme, response: Response, page: Annotated[int, Query(ge=0, lt=HN_MAX_PAGES)] = 0
    ) -> list[HackerNewsStory]:
        payload = await fetch(
            HN_SEARCH, "/api/v1/search", ttl=3600, response=response,
            params={
                "query": THEME_QUERIES[theme], "tags": "(ask_hn,show_hn)", "hitsPerPage": HITS_PER_PAGE, "page": page,
            },
        )
        try:
            result = SearchPage.model_validate_json(payload)
        except ValidationError as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Hacker News search returned invalid results.") from exc
        items = (to_item(hit) for hit in result.hits)
        with track_sanitizer(lambda removed: count_sanitized(HN_SEARCH, removed)):
            return [story for item in items if item is not None and (story := to_story(item)) is not None]

    @api.get("/github/repositories/{topic}")
    async def repositories(
        topic: GitHubTopic, response: Response, page: Annotated[int, Query(ge=1, le=MAX_PAGES)] = 1
    ) -> list[GitHubRepository]:
        payload = await fetch(
            GITHUB, "/search/repositories", ttl=1800, response=response,
            params={"q": TOPIC_QUERIES[topic], "sort": "stars", "per_page": REPOSITORIES_PER_PAGE, "page": page},
        )
        try:
            result = RepositorySearch.model_validate_json(payload)
        except ValidationError as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, "GitHub returned an invalid repository feed.") from exc
        with track_sanitizer(lambda removed: count_sanitized(GITHUB, removed)):
            return [repository for item in result.items if (repository := to_repository(item)) is not None]

    @api.get("/producthunt/feed")
    async def product_hunt_feed(response: Response) -> list[ProductHuntLaunch]:
        payload = await fetch(
            PRODUCT_HUNT_ATOM, "/feed", ttl=1800, response=response, params={"category": "undefined"},
        )
        response.headers["X-Product-Hunt-Topics"] = "enabled" if product_hunt_token else "disabled"
        try:
            with track_sanitizer(lambda removed: count_sanitized(PRODUCT_HUNT_ATOM, removed)):
                return decode_launch_feed(payload)
        except ValueError as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Product Hunt returned an invalid Atom feed.") from exc

    @api.get("/producthunt/posts/{topic}")
    async def product_hunt_posts(topic: ProductHuntTopic, response: Response) -> list[ProductHuntLaunch]:
        if not product_hunt_token:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Product Hunt is not configured.")
        payload = await fetch(
            PRODUCT_HUNT, "/v2/api/graphql", ttl=1800, response=response, token=product_hunt_token,
            graphql={"query": POST_QUERY, "variables": {"topic": TOPIC_SLUGS[topic], "first": POSTS_PER_TOPIC}},
        )
        try:
            result = PostsResponse.model_validate_json(payload)
        except ValidationError as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Product Hunt returned an invalid post list.") from exc
        with track_sanitizer(lambda removed: count_sanitized(PRODUCT_HUNT, removed)):
            return [launch for edge in result.data.posts.edges if (launch := to_launch(edge.node)) is not None]

    return api


app = create_app(product_hunt_token=os.environ.get("PRODUCT_HUNT_TOKEN") or None)
app.include_router(hosted_scoring_from_environment())
