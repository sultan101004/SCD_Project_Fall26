import argparse
import logging
import os
from datetime import UTC, datetime

import httpx
from pydantic import HttpUrl, TypeAdapter

from services.evidence_contracts import (
    GITHUB_TOPICS,
    PRODUCT_HUNT_TOPICS,
    CollectionReport,
    EvidenceCard,
    GitHubRepository,
    HackerNewsStory,
    ProductHuntLaunch,
    StoryId,
)

FEED_SCHEMA = TypeAdapter(list[StoryId])
STORY_SCHEMA = TypeAdapter[HackerNewsStory | None](HackerNewsStory | None)
REPOSITORY_SCHEMA = TypeAdapter(list[GitHubRepository])
LAUNCH_SCHEMA = TypeAdapter(list[ProductHuntLaunch])
SOURCES = ("all", "hackernews", "github", "producthunt")
FEEDS = ("ask", "show")
logger = logging.getLogger(__name__)


def collect_hacker_news(tools: httpx.Client, per_feed: int, collected_at: datetime) -> list[EvidenceCard]:
    cards: dict[int, EvidenceCard] = {}
    for feed in FEEDS:
        try:
            response = tools.get(f"/hn/feeds/{feed}").raise_for_status()
            ids = FEED_SCHEMA.validate_json(response.content)
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Could not collect the %s feed (%s).", feed, type(exc).__name__)
            continue
        for story_id in ids[:per_feed]:
            if story_id in cards:
                continue
            try:
                result = tools.get(f"/hn/items/{story_id}").raise_for_status()
                story = STORY_SCHEMA.validate_json(result.content)
            except (httpx.HTTPError, ValueError) as exc:
                logger.warning("Stopped collecting %s at story %s (%s).", feed, story_id, type(exc).__name__)
                break
            if story is None:
                continue
            card_id = f"hn:{story.id}"
            cards[story.id] = EvidenceCard(
                card_id=card_id,
                evidence_id=f"{card_id}#c0",
                title=story.title,
                quote=story.text or None,
                source="hackernews",
                independence_key=story.independence_key,
                project_key=story.project_key,
                url=HttpUrl(f"https://news.ycombinator.com/item?id={story.id}"),
                published_at=story.published_at,
                collected_at=collected_at,
            )
    return list(cards.values())


def collect_github(tools: httpx.Client, collected_at: datetime) -> list[EvidenceCard]:
    cards: dict[int, EvidenceCard] = {}
    for topic in GITHUB_TOPICS:
        try:
            result = tools.get(f"/github/repositories/{topic}").raise_for_status()
            repositories = REPOSITORY_SCHEMA.validate_json(result.content)
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Could not collect the GitHub %s topic (%s).", topic, type(exc).__name__)
            continue
        for repository in repositories:
            card_id = f"gh:{repository.id}"
            cards[repository.id] = EvidenceCard(
                card_id=card_id,
                evidence_id=f"{card_id}#c0",
                title=repository.title,
                quote=repository.description or None,
                source="github",
                independence_key=repository.independence_key,
                project_key=repository.project_key,
                url=repository.url,
                published_at=repository.published_at,
                collected_at=collected_at,
            )
    return list(cards.values())


def collect_product_hunt(tools: httpx.Client, collected_at: datetime) -> list[EvidenceCard]:
    cards: dict[int, EvidenceCard] = {}
    for topic in PRODUCT_HUNT_TOPICS:
        try:
            result = tools.get(f"/producthunt/posts/{topic}").raise_for_status()
            launches = LAUNCH_SCHEMA.validate_json(result.content)
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Could not collect the Product Hunt %s topic (%s).", topic, type(exc).__name__)
            continue
        for launch in launches:
            card_id = f"ph:{launch.id}"
            cards[launch.id] = EvidenceCard(
                card_id=card_id,
                evidence_id=f"{card_id}#c0",
                title=launch.title,
                quote=launch.description or None,
                source="producthunt",
                independence_key=launch.independence_key,
                project_key=launch.project_key,
                url=launch.url,
                published_at=launch.published_at,
                collected_at=collected_at,
            )
    return list(cards.values())


def ingest(tool_url: str, knowledge_url: str, per_feed: int, source: str = "all") -> CollectionReport:
    collected_at = datetime.now(UTC)
    batches = []
    with httpx.Client(base_url=tool_url, timeout=15, trust_env=False) as tools:
        if source in ("all", "hackernews"):
            batches.append(collect_hacker_news(tools, per_feed, collected_at))
        if source in ("all", "github"):
            batches.append(collect_github(tools, collected_at))
        if source in ("all", "producthunt"):
            batches.append(collect_product_hunt(tools, collected_at))
    if not any(batches):
        raise ValueError("No usable evidence was returned.")
    saved = total = 0
    with httpx.Client(base_url=knowledge_url, timeout=5, trust_env=False) as knowledge:
        for batch in filter(None, batches):
            result = knowledge.post("/ingest", json=[card.model_dump(mode="json") for card in batch])
            report = CollectionReport.model_validate_json(result.raise_for_status().content)
            saved += report.saved
            total = report.total
    return CollectionReport(saved=saved, total=total)


def main() -> None:
    parser = argparse.ArgumentParser(description="Collect public Hacker News stories, GitHub repositories and Product Hunt launches.")
    parser.add_argument("--per-feed", type=int, choices=range(1, 41), metavar="1-40", default=24)
    parser.add_argument("--source", choices=SOURCES, default="all")
    options = parser.parse_args()
    try:
        report = ingest(
            os.environ.get("TOOL_URL", "http://127.0.0.1:8005"),
            os.environ.get("KNOWLEDGE_URL", "http://127.0.0.1:8004"),
            options.per_feed,
            options.source,
        )
    except (httpx.HTTPError, ValueError) as exc:
        raise SystemExit(f"Evidence collection could not finish: {exc}") from exc
    print(f"Saved {report.saved} public evidence cards. The knowledge base has {report.total} cards.")


if __name__ == "__main__":
    main()
