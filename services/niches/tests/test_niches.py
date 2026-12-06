import asyncio
from datetime import UTC, date, datetime

import httpx
import pytest
from pydantic import HttpUrl

from services.evidence_contracts import EvidenceCard
from services.gateway.api import create_app as create_gateway
from services.niche_contracts import NicheReport, TopicMatches, TopicMatchesQuery
from services.niches.analysis import CATALOG, shift_month, summarize, trend_for
from services.niches.api import create_app as create_analyst


def test_gateway_reports_cited_gaps_and_deduplicates_activity() -> None:
    def knowledge(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/topic-matches"
        query = TopicMatchesQuery.model_validate_json(request.content)
        assert query.phrases == CATALOG["note-taking"].phrases
        assert shift_month(query.start_month, 12) == query.until_month
        last_month = shift_month(query.until_month, -1)
        timestamp = datetime(last_month.year, last_month.month, 15, tzinfo=UTC)
        card = EvidenceCard(
            evidence_id="hn:1",
            card_id="hn:1",
            independence_key="hn:1",
            project_key="project:notes",
            source="hackernews",
            url=HttpUrl("https://news.ycombinator.com/item?id=1"),
            title="Ask HN: Looking for a note-taking app",
            quote="I can't find a note-taking app with offline search.",
            published_at=timestamp,
            collected_at=timestamp,
        )
        repost = card.model_copy(update={"evidence_id": "github:2", "card_id": "github:2", "source": "github"})
        unrelated_problem = card.model_copy(update={
            "evidence_id": "hn:3",
            "card_id": "hn:3",
            "title": "Show HN: A new keyboard",
            "quote": "I was tired of my mechanical keyboard. I also use it with my note-taking app.",
        })
        matches = TopicMatches(cards=[unrelated_problem, card, repost], truncated=False)
        return httpx.Response(200, json=matches.model_dump(mode="json"))

    analyst = create_analyst("http://knowledge", transport=httpx.MockTransport(knowledge))
    gateway = create_gateway("http://orchestrator", niches_transport=httpx.ASGITransport(app=analyst))

    async def exercise() -> None:
        async with httpx.AsyncClient(base_url="http://gateway", transport=httpx.ASGITransport(app=gateway)) as client:
            response = await client.post("/niches", json={"niche": "note-taking"})
            assert response.status_code == 200, response.text
            report = NicheReport.model_validate_json(response.content)
            niche, = report.niches
            assert niche.independent_matches == 1
            assert [month.independent_matches for month in niche.monthly_activity] == [0] * 11 + [1]
            assert niche.trend == "insufficient_evidence"
            signal, = niche.gap_signals
            assert (signal.kind, signal.evidence.evidence_id) == ("firsthand_problem", "hn:1")
            assert (await client.post("/niches", json={"niche": "unknown"})).status_code == 422

    asyncio.run(exercise())


def test_analyst_reports_unavailable_evidence_as_unavailable() -> None:
    analyst = create_analyst("http://knowledge", transport=httpx.MockTransport(lambda _: httpx.Response(503)))
    gateway = create_gateway("http://orchestrator", niches_transport=httpx.ASGITransport(app=analyst))

    async def exercise() -> None:
        async with httpx.AsyncClient(base_url="http://gateway", transport=httpx.ASGITransport(app=gateway)) as client:
            response = await client.post("/niches", json={})
            assert response.status_code == 503

    asyncio.run(exercise())


@pytest.mark.parametrize(
    ("counts", "truncated", "expected"),
    [
        ([1, 1, 1, 2, 2, 2], False, "rising"),
        ([2, 2, 2, 1, 1, 1], False, "falling"),
        ([3, 3, 3, 2, 4, 4], False, "steady"),
        ([0, 0, 0, 1, 1, 1], False, "insufficient_evidence"),
        ([1, 1, 1, 4, 4, 4], True, "insufficient_evidence"),
    ],
)
def test_activity_trend(counts: list[int], truncated: bool, expected: str) -> None:
    assert trend_for(counts, truncated) == expected


def test_empty_evidence_has_zero_counts_and_no_gaps() -> None:
    niche = summarize("accessibility", TopicMatches(cards=[], truncated=False), date(2025, 12, 1))
    assert len(niche.monthly_activity) == 12
    assert niche.independent_matches == 0
    assert niche.gap_signals == []
    assert niche.trend == "insufficient_evidence"
