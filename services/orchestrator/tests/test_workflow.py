import asyncio

import httpx
import pytest

from services.discover_contracts import DiscoverStage
from services.orchestrator.workflow import DiscoverWorkflow, repeatable_post


def test_discover_workflow_prevents_skipping_replaying_and_resuming_terminal_stages() -> None:
    workflow = DiscoverWorkflow()
    with pytest.raises(ValueError, match="Invalid discovery transition"):
        workflow.advance(DiscoverStage.IDEATION)
    workflow.advance(DiscoverStage.EVIDENCE)
    workflow.advance(DiscoverStage.IDEATION)
    workflow.complete()
    with pytest.raises(ValueError, match="Invalid discovery transition"):
        workflow.advance(DiscoverStage.CRITIQUE)


def test_unmetered_query_retries_at_most_one_connection_failure() -> None:
    attempts = []

    def transport(request: httpx.Request) -> httpx.Response:
        attempts.append(request.url.path)
        raise httpx.ConnectError("Unavailable", request=request)

    async def exercise() -> None:
        logged = []
        async with httpx.AsyncClient(base_url="http://internal", transport=httpx.MockTransport(transport)) as client:
            with pytest.raises(httpx.ConnectError):
                await repeatable_post(client, "/niches", {}, lambda: logged.append(True))
        assert attempts == ["/niches", "/niches"]
        assert logged == [True]

    asyncio.run(exercise())
