from datetime import UTC, datetime

import httpx

from services.scout.main import collect_product_hunt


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
