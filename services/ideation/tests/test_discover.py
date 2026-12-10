import asyncio
from datetime import UTC, datetime

import httpx
from pydantic import HttpUrl, TypeAdapter

from services.critic.api import app as critic_app
from services.discover_contracts import (
    DiscoverAgentUpdate,
    DiscoverComplete,
    DiscoverEvent,
    DiscoverFailed,
    DiscoverProgress,
    DiscoverStage,
    DiscoverToolUpdate,
    RankedDiscoverResult,
)
from services.evidence_contracts import EvidenceCard, SearchQuery
from services.gateway.api import create_app as create_gateway
from services.ideation.api import app as ideation_app
from services.niche_contracts import TopicMatches, TopicMatchesQuery
from services.niches.analysis import shift_month
from services.niches.api import create_app as create_analyst
from services.orchestrator.api import create_app as create_orchestrator
from services.verdict.api import app as verdict_app
from services.verdict.contracts import Dimension, Gate, GateStatus, Verdict


def read_events(response: httpx.Response) -> list[DiscoverEvent]:
    assert response.status_code == 200, response.text
    assert response.headers["Content-Type"].startswith("text/event-stream")
    assert response.headers["Cache-Control"] == "no-store"
    schema = TypeAdapter[DiscoverEvent](DiscoverEvent)
    return [schema.validate_json(line.removeprefix("data: ")) for line in response.iter_lines() if line.startswith("data: ")]


def test_discover_passes_a_cited_plan_through_gateway_and_respects_hours() -> None:
    excerpt = "I have to manually change the map and recompile every time I want to test a wall."

    def knowledge(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/topic-matches"
        query = TopicMatchesQuery.model_validate_json(request.content)
        month = shift_month(query.until_month, -1)
        timestamp = datetime(month.year, month.month, 15, tzinfo=UTC)
        cards = []
        if "sfml" in query.phrases:
            cards.append(EvidenceCard(
                evidence_id="hn:sfml-test",
                card_id="hn:sfml-test",
                independence_key="hn:sfml-test",
                source="hackernews",
                url=HttpUrl("https://example.com/sfml-test"),
                title="Ask HN: SFML tile map editor",
                quote=excerpt,
                published_at=timestamp,
                collected_at=timestamp,
            ))
        if "notes app" in query.phrases:
            cards.append(EvidenceCard(
                evidence_id="hn:notes-test",
                card_id="hn:notes-test",
                independence_key="hn:notes-test",
                source="hackernews",
                url=HttpUrl("https://example.com/notes-test"),
                title="Show HN: Local notes app",
                quote="I was tired of cloud-locked notes. I built a local-first notes app. You can search notes offline.",
                published_at=timestamp,
                collected_at=timestamp,
            ))
        if "tabletop" in query.phrases:
            cards.append(EvidenceCard(
                evidence_id="hn:tabletop-test",
                card_id="hn:tabletop-test",
                independence_key="hn:tabletop-test",
                source="hackernews",
                url=HttpUrl("https://example.com/tabletop-test"),
                title="Ask HN: Tabletop game tools",
                quote="I was tired of tab juggling during every game.",
                published_at=timestamp,
                collected_at=timestamp,
            ))
        return httpx.Response(200, json=TopicMatches(cards=cards, truncated=False).model_dump(mode="json"))

    extra_lookups = []

    def search(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/topic-matches":
            extra_lookups.append(TopicMatchesQuery.model_validate_json(request.content))
            return httpx.Response(200, json=TopicMatches(cards=[], truncated=False).model_dump(mode="json"))
        assert request.url.path == "/search"
        query = SearchQuery.model_validate_json(request.content).query
        assert query.startswith(("SFML tile editor", "Tabletop session quick-reference board"))
        platforms = ["hackernews", "github", "github"] if query.startswith("SFML") else ["hackernews"]
        return httpx.Response(200, json=[
            {
                "evidence_id": f"search:{index}",
                "card_id": f"search:{index}",
                "independence_key": f"author:{index}",
                "source": platform,
                "url": f"https://example.com/source/{index}",
                "title": query.split(" I ", 1)[0],
            }
            for index, platform in enumerate(platforms)
        ])

    def unexpected_storage(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"Discover preview accessed persistent storage at {request.url.path}")

    analyst = create_analyst("http://knowledge", httpx.MockTransport(knowledge))
    orchestrator = create_orchestrator(
        "http://verdict", httpx.ASGITransport(app=verdict_app),
        niches_transport=httpx.ASGITransport(app=analyst),
        ideation_transport=httpx.ASGITransport(app=ideation_app),
        critic_transport=httpx.ASGITransport(app=critic_app),
        knowledge_transport=httpx.MockTransport(search),
        profile_transport=httpx.MockTransport(unexpected_storage),
    )
    gateway = create_gateway("http://orchestrator", httpx.ASGITransport(app=orchestrator))

    async def exercise() -> None:
        async with httpx.AsyncClient(base_url="http://gateway", transport=httpx.ASGITransport(app=gateway)) as client:
            inputs = {"profile": {"goal": "portfolio", "available_hours": 40}, "niche": "2d-game-tools"}
            response = await client.post("/discover", json=inputs)
            assert response.status_code == 200, response.text
            result = RankedDiscoverResult.model_validate_json(response.content)
            candidate, = result.candidates
            assert candidate.draft.problem == candidate.evidence.excerpt == excerpt
            assert candidate.estimated_hours == candidate.draft.estimated_hours == 40
            assert candidate.evidence.evidence.evidence_id == "hn:sfml-test"
            assert "Drag a wall tile" in candidate.demo
            preview = candidate.verdict_preview
            assert candidate.rank == 1
            assert result.trace_id is not None
            assert result.deep_search.approval_required and result.deep_search.lookups_used == 0
            assert result.debate[0].cited_gap_ids == ["hn:sfml-test"]
            assert any(call.operation == "check_overlap" for call in result.tool_calls)
            assert extra_lookups == []
            approved = (await client.post("/discover", json=inputs | {"approve_deep_search": True})).json()
            assert approved["deep_search"] == {
                "approval_required": False, "approved": True, "lookup_limit": 2, "lookups_used": 1,
            }
            assert len(extra_lookups) == 1
            assert sum(card.evidence_id == "hn:sfml-test" for card in preview.evidence) == 1
            assert preview.verdict == Verdict.INSUFFICIENT
            assert preview.gates[Gate.EVIDENCE] == preview.gates[Gate.FEASIBILITY] == GateStatus.PASS
            assert preview.gates[Gate.RISK] == preview.gates[Gate.DUPLICATE] == GateStatus.NOT_CHECKED
            assert preview.reason == "The legal and safety assessment is still pending."
            feasibility = next(score for score in preview.scores if score.dimension == Dimension.FEASIBILITY)
            assert "The estimate is provisional." in feasibility.reason

            events = read_events(await client.post("/discover/events", json=inputs))
            assert [event for event in events if isinstance(event, DiscoverProgress)] == [
                DiscoverProgress(stage=stage) for stage in DiscoverStage
            ]
            calls = [event.tool_call for event in events if isinstance(event, DiscoverToolUpdate)]
            assert calls[0].status == "started" and calls[0].duration_ms is None
            assert calls[1].status == "completed" and calls[1].duration_ms is not None
            assert [event.status for event in events if isinstance(event, DiscoverAgentUpdate)
                    and event.stage == "score_risk"] == ["started", "completed"]
            completed = events[-1]
            assert isinstance(completed, DiscoverComplete)
            assert completed.result.candidates[0].draft == candidate.draft
            assert completed.result.candidates[0].verdict_preview.verdict == preview.verdict

            response = await client.post("/discover", json=inputs | {"profile": {
                "goal": "portfolio", "available_hours": 39,
            }})
            result = RankedDiscoverResult.model_validate_json(response.raise_for_status().content)
            assert result.reason == "not_enough_hours"
            assert result.candidates == []
            events = read_events(await client.post("/discover/events", json=inputs | {"profile": {
                "goal": "portfolio", "available_hours": 39,
            }}))
            assert [event for event in events if isinstance(event, DiscoverProgress)] == [
                DiscoverProgress(stage=DiscoverStage.EVIDENCE),
                DiscoverProgress(stage=DiscoverStage.IDEATION),
            ]
            event = events[-1]
            assert isinstance(event, DiscoverComplete)
            assert event.result.reason == result.reason and not event.result.candidates
            assert event.result.trace_id != result.trace_id

            response = await client.post("/discover", json=inputs | {"niche": "accessibility"})
            result = RankedDiscoverResult.model_validate_json(response.raise_for_status().content)
            assert result.reason == "no_supported_ideas"
            assert result.candidates == []

            response = await client.post("/discover", json=inputs | {"niche": "note-taking"})
            result = RankedDiscoverResult.model_validate_json(response.raise_for_status().content)
            assert result.reason == "all_candidates_rejected"
            assert result.candidates == []
            rejected, = result.rejected
            assert rejected.overlap_review is not None
            assert rejected.overlap_review.evidence.evidence_id == "hn:notes-test"

            response = await client.post("/discover", json={
                "profile": {"goal": "course_project", "available_hours": 40},
            })
            result = RankedDiscoverResult.model_validate_json(response.raise_for_status().content)
            first, second = result.candidates
            assert (first.niche, first.rank) == ("2d-game-tools", 1)
            assert (second.niche, second.rank) == ("tabletop", 2)
            assert second.verdict_preview.gates[Gate.EVIDENCE] == GateStatus.FAIL

    asyncio.run(exercise())


def test_discovery_reports_a_terminal_failure_in_both_response_modes() -> None:
    unavailable = httpx.MockTransport(lambda request: httpx.Response(503, request=request))
    orchestrator = create_orchestrator("http://verdict", niches_transport=unavailable)
    gateway = create_gateway("http://orchestrator", httpx.ASGITransport(app=orchestrator))
    missing_orchestrator = create_gateway("http://orchestrator", unavailable)
    body = {"profile": {"goal": "portfolio", "available_hours": 30}}

    async def exercise() -> None:
        async with httpx.AsyncClient(base_url="http://gateway", transport=httpx.ASGITransport(app=gateway)) as client:
            response = await client.post("/discover", json=body)
            assert response.status_code == 503
            events = read_events(await client.post("/discover/events", json=body))
            assert [event for event in events if not isinstance(event, (DiscoverAgentUpdate, DiscoverToolUpdate))] == [
                DiscoverProgress(stage=DiscoverStage.EVIDENCE), DiscoverFailed()
            ]
            assert [event.status for event in events if isinstance(event, DiscoverAgentUpdate)] == ["started", "failed"]
            assert [event.tool_call.status for event in events if isinstance(event, DiscoverToolUpdate)] == [
                "started", "failed"
            ]

        async with httpx.AsyncClient(
            base_url="http://gateway", transport=httpx.ASGITransport(app=missing_orchestrator)
        ) as client:
            assert read_events(await client.post("/discover/events", json=body)) == [DiscoverFailed()]

    asyncio.run(exercise())
