from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from pydantic import HttpUrl

from services.evidence_contracts import GITHUB_TOPICS, EvidenceCard
from services.scout.main import (
    collect,
    collect_github,
    collect_hacker_news_search,
    collect_product_hunt,
    read_snapshot,
    write_snapshot,
)


def test_product_hunt_cards_keep_source_url_and_skip_unavailable_topics() -> None:
    launch = {
        "id": 7, "title": "Lab Planner: Plan labs", "description": "Plans labs.",
        "independence_key": "producthunt:abc", "project_key": None,
        "url": "https://www.producthunt.com/posts/lab-planner", "published_at": "2026-01-02T03:04:05Z",
    }

    def tools(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/developer-tools"):
            return httpx.Response(200, json=[launch, launch])
        return httpx.Response(503, json={"detail": "Product Hunt is not configured."})

    client = httpx.Client(base_url="http://tools", transport=httpx.MockTransport(tools))
    cards = collect_product_hunt(client, datetime(2026, 1, 3, tzinfo=UTC))
    card, = cards
    assert (card.card_id, card.evidence_id, card.source) == ("ph:7", "ph:7#c0", "producthunt")
    assert str(card.url) == "https://www.producthunt.com/posts/lab-planner"
    assert card.independence_key == "producthunt:abc"


def test_snapshot_round_trips_and_is_sorted(tmp_path: Path) -> None:
    def card(identifier: int) -> EvidenceCard:
        return EvidenceCard(
            card_id=f"hn:{identifier}", evidence_id=f"hn:{identifier}#c0", title="Show HN: Tool", quote=None,
            source="hackernews", independence_key="hackernews:a",
            url=HttpUrl(f"https://news.ycombinator.com/item?id={identifier}"),
            published_at=datetime(2026, 1, 1, tzinfo=UTC), collected_at=datetime(2026, 1, 2, tzinfo=UTC),
        )

    path = tmp_path / "cards.jsonl"
    write_snapshot(path, [card(2), card(1)])
    assert [line.split('"card_id":"')[1][:4] for line in path.read_text(encoding="utf-8").splitlines()] == ["hn:1", "hn:2"]
    assert read_snapshot(path) == [card(1), card(2)]


def test_search_and_repository_pages_are_requested_up_to_the_depth() -> None:
    paths: list[tuple[str, str]] = []

    def tools(request: httpx.Request) -> httpx.Response:
        paths.append((request.url.path.split("/")[1], request.url.params["page"]))
        return httpx.Response(200, json=[])

    client = httpx.Client(base_url="http://tools", transport=httpx.MockTransport(tools))
    when = datetime(2026, 1, 3, tzinfo=UTC)
    assert collect_github(client, when, depth=2) == [] and collect_hacker_news_search(client, when, depth=2) == []
    assert {page for kind, page in paths if kind == "github"} == {"1", "2"}
    assert {page for kind, page in paths if kind == "hn"} == {"0", "1"}
    assert len([1 for kind, _ in paths if kind == "github"]) == 2 * len(GITHUB_TOPICS)


def test_failed_source_does_not_discard_other_source_cards(monkeypatch: pytest.MonkeyPatch) -> None:
    paths: list[str] = []
    repository = {
        "id": 321,
        "title": "Study helper",
        "description": "Organize weekly plans.",
        "independence_key": "github:1",
        "project_key": "github.com/owner/study",
        "url": "https://github.com/owner/study",
        "published_at": "2026-06-04T03:20:10Z",
    }
    story = {
        "id": 100,
        "title": "Show HN: Local planner",
        "text": "A public description",
        "independence_key": "hackernews:100",
        "project_key": "github.com/another/plan",
        "published_at": "2026-06-04T03:20:10Z",
    }

    def tools(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        paths.append(path)
        if path.startswith("/producthunt/"):
            return httpx.Response(503)
        if path.startswith("/github/"):
            return httpx.Response(200, json=[repository])
        if path == "/hn/feeds/ask":
            return httpx.Response(503)
        if path == "/hn/feeds/show":
            return httpx.Response(200, json=[story["id"]])
        if path == "/hn/items/100":
            return httpx.Response(200, json=story)
        return httpx.Response(200, json=[])

    client = httpx.Client(base_url="http://tools", transport=httpx.MockTransport(tools))
    monkeypatch.setattr(httpx, "Client", lambda **_: client)
    cards = collect("http://tools", per_feed=1, source="all", depth=1)

    assert {card.card_id for card in cards} == {"hn:100", "gh:321"}
    assert "/hn/items/100" in paths
    assert any(path.startswith("/producthunt/") for path in paths)


def test_product_hunt_tokenless_feed_skips_topic_endpoints() -> None:
    paths = []

    def respond(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return httpx.Response(200, json=[{
            "id": 7, "title": "Planner", "description": "A public feed launch.",
            "independence_key": "producthunt:public", "project_key": None,
            "url": "https://www.producthunt.com/products/planner", "published_at": "2026-01-02T03:04:05Z",
        }], headers={"X-Product-Hunt-Topics": "disabled"})

    with httpx.Client(base_url="http://tools", transport=httpx.MockTransport(respond)) as client:
        card, = collect_product_hunt(client, datetime.now(UTC))
    assert card.card_id == "ph:7"
    assert paths == ["/producthunt/feed"]
