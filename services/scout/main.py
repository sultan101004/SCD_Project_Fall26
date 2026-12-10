import argparse
import logging
import os
from collections import Counter
from datetime import UTC, datetime
from itertools import product
from pathlib import Path

import httpx
from pydantic import HttpUrl, TypeAdapter

from eval.retrieval.evaluate import (
    DEFAULT_BASELINE,
    DEFAULT_QUERIES,
    compare_with_baseline,
    measure,
    publish_report,
)
from services.evidence_contracts import (
    GITHUB_TOPICS,
    HACKER_NEWS_THEMES,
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
INGEST_BATCH = 100
logger = logging.getLogger(__name__)


def hacker_news_card(story: HackerNewsStory, collected_at: datetime) -> EvidenceCard:
    card_id = f"hn:{story.id}"
    return EvidenceCard(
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
            cards[story.id] = hacker_news_card(story, collected_at)
    return list(cards.values())


def collect_github(tools: httpx.Client, collected_at: datetime, depth: int = 1) -> list[EvidenceCard]:
    cards: dict[int, EvidenceCard] = {}
    for topic, page in product(GITHUB_TOPICS, range(1, depth + 1)):
        try:
            result = tools.get(f"/github/repositories/{topic}", params={"page": page}).raise_for_status()
            repositories = REPOSITORY_SCHEMA.validate_json(result.content)
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Could not collect GitHub %s page %s (%s).", topic, page, type(exc).__name__)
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


def collect_hacker_news_search(tools: httpx.Client, collected_at: datetime, depth: int) -> list[EvidenceCard]:
    cards: dict[int, EvidenceCard] = {}
    for theme, page in product(HACKER_NEWS_THEMES, range(depth)):
        try:
            result = tools.get(f"/hn/search/{theme}", params={"page": page}).raise_for_status()
            stories = TypeAdapter(list[HackerNewsStory]).validate_json(result.content)
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Could not search Hacker News for %s page %s (%s).", theme, page, type(exc).__name__)
            continue
        for story in stories:
            cards[story.id] = hacker_news_card(story, collected_at)
    return list(cards.values())


def collect_product_hunt(tools: httpx.Client, collected_at: datetime) -> list[EvidenceCard]:
    launches: dict[int, ProductHuntLaunch] = {}
    scan_topics = True
    try:
        feed = tools.get("/producthunt/feed").raise_for_status()
        launches.update((launch.id, launch) for launch in LAUNCH_SCHEMA.validate_json(feed.content))
        scan_topics = feed.headers.get("X-Product-Hunt-Topics") != "disabled"
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("Could not collect the Product Hunt public feed (%s).", type(exc).__name__)

    for topic in PRODUCT_HUNT_TOPICS if scan_topics else ():
        try:
            result = tools.get(f"/producthunt/posts/{topic}").raise_for_status()
            launches.update((launch.id, launch) for launch in LAUNCH_SCHEMA.validate_json(result.content))
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Could not collect the Product Hunt %s topic (%s).", topic, type(exc).__name__)
    return [
        EvidenceCard(
            card_id=f"ph:{launch.id}", evidence_id=f"ph:{launch.id}#c0",
            title=launch.title, quote=launch.description or None, source="producthunt",
            independence_key=launch.independence_key, project_key=launch.project_key,
            url=launch.url, published_at=launch.published_at, collected_at=collected_at,
        )
        for launch in launches.values()
    ]


def collect(tool_url: str, per_feed: int, source: str, depth: int) -> list[EvidenceCard]:
    collected_at = datetime.now(UTC)
    cards: dict[str, EvidenceCard] = {}
    with httpx.Client(base_url=tool_url, timeout=30, trust_env=False) as tools:
        if source in ("all", "hackernews"):
            for card in collect_hacker_news(tools, per_feed, collected_at):
                cards[card.card_id] = card
            for card in collect_hacker_news_search(tools, collected_at, depth):
                cards.setdefault(card.card_id, card)
        if source in ("all", "github"):
            for card in collect_github(tools, collected_at, depth):
                cards[card.card_id] = card
        if source in ("all", "producthunt"):
            for card in collect_product_hunt(tools, collected_at):
                cards[card.card_id] = card
    return list(cards.values())


def save(knowledge_url: str, cards: list[EvidenceCard]) -> CollectionReport:
    if not cards:
        raise ValueError("No usable evidence was returned.")
    saved = total = 0
    with httpx.Client(base_url=knowledge_url, timeout=15, trust_env=False) as knowledge:
        for start in range(0, len(cards), INGEST_BATCH):
            batch = cards[start:start + INGEST_BATCH]
            result = knowledge.post("/ingest", json=[card.model_dump(mode="json") for card in batch])
            report = CollectionReport.model_validate_json(result.raise_for_status().content)
            saved += report.saved
            total = report.total
    return CollectionReport(saved=saved, total=total)


def write_snapshot(path: Path, cards: list[EvidenceCard]) -> None:
    ordered = sorted(cards, key=lambda card: card.card_id)
    path.write_text("".join(card.model_dump_json() + "\n" for card in ordered), encoding="utf-8")


def read_snapshot(path: Path) -> list[EvidenceCard]:
    return [EvidenceCard.model_validate_json(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def ingest(tool_url: str, knowledge_url: str, per_feed: int, source: str = "all", depth: int = 1) -> CollectionReport:
    return save(knowledge_url, collect(tool_url, per_feed, source, depth))


def main() -> None:
    parser = argparse.ArgumentParser(description="Collect public Hacker News stories, GitHub repositories and Product Hunt launches.")
    parser.add_argument("--per-feed", type=int, choices=range(1, 41), metavar="1-40", default=24)
    parser.add_argument("--source", choices=SOURCES, default="all")
    parser.add_argument(
        "--depth", type=int, choices=range(1, 6), metavar="1-5", default=1,
        help="pages per GitHub topic and per Hacker News search theme (100 results each)",
    )
    parser.add_argument("--snapshot", type=Path, help="also write the collected cards to this JSON Lines file")
    parser.add_argument("--from-snapshot", type=Path, help="load cards from a snapshot instead of the internet")
    parser.add_argument("--publish-drift", action="store_true", help="measure and publish retrieval quality after ingestion")
    options = parser.parse_args()
    knowledge_url = os.environ.get("KNOWLEDGE_URL", "http://127.0.0.1:8004")
    try:
        if options.from_snapshot is not None:
            cards = read_snapshot(options.from_snapshot)
            origin = "local snapshot; not a live collection"
        else:
            cards = collect(
                os.environ.get("TOOL_URL", "http://127.0.0.1:8005"), options.per_feed, options.source, options.depth
            )
            if options.snapshot is not None and cards:
                write_snapshot(options.snapshot, cards)
            origin = "live tool collection"
        report = save(knowledge_url, cards)
    except (httpx.HTTPError, ValueError) as exc:
        raise SystemExit(f"Evidence collection could not finish: {exc}") from exc
    print(f"Saved {report.saved} public evidence cards. The knowledge base has {report.total} cards.")
    counts = Counter(card.source for card in cards)
    breakdown = ", ".join(f"{source}={counts[source]}" for source in SOURCES[1:])
    print(f"Evidence provenance ({origin}): {breakdown}.")
    if options.publish_drift:
        try:
            comparison = compare_with_baseline(measure(knowledge_url, DEFAULT_QUERIES), DEFAULT_BASELINE)
            publish_report(knowledge_url, comparison)
        except (httpx.HTTPError, OSError, ValueError) as exc:
            raise SystemExit(f"Could not publish retrieval drift: {exc}") from exc
        print(comparison.model_dump_json())


if __name__ == "__main__":
    main()
