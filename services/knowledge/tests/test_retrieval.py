from datetime import UTC, datetime
from typing import Literal
from unittest.mock import MagicMock, Mock

from pydantic import HttpUrl

from services.evidence_contracts import EvidenceCard, SearchQuery
from services.knowledge.embeddings import Embeddings, rerank
from services.knowledge.repository import EvidenceRepository


def card(identifier: str, source: Literal["github", "hackernews"], project: str | None = None) -> EvidenceCard:
    return EvidenceCard(
        card_id=identifier,
        evidence_id=f"{identifier}#c0",
        title="Open source notes",
        quote="A public example",
        source=source,
        independence_key=identifier,
        project_key=project,
        url=HttpUrl("https://example.org/project"),
        published_at=datetime(2025, 1, 1, tzinfo=UTC),
        collected_at=datetime(2026, 3, 4, tzinfo=UTC),
    )


def test_hybrid_can_return_ranked_semantic_evidence_without_keyword_matches() -> None:
    repository = EvidenceRepository("unused", embeddings=Embeddings("http://localhost"))
    connection = MagicMock()
    connection.execute.return_value.fetchall.return_value = []
    scope = MagicMock()
    scope.__enter__.return_value = connection
    repository.connect = Mock(return_value=scope)  # type: ignore[method-assign]
    result = card("hackernews:2", "hackernews")
    semantic = Mock(return_value=[result])
    repository.semantic_search = semantic  # type: ignore[method-assign]
    query = SearchQuery(
        query="study retrieval for offline students",
        sources=["hackernews"],
        published_after=datetime(2025, 1, 1, tzinfo=UTC),
        niche="note taking",
        limit=1,
    )

    assert repository.search(query) == ([result], "bypass", "hybrid")
    assert repository.embeddings is not None
    semantic.assert_called_once_with(
        query.query,
        {"query": query.query, "limit": 4, "sources": ["hackernews"], "after": query.published_after,
         "before": None, "niche": "note taking"},
        repository.embeddings,
        4,
    )


def test_rerank_merges_sources_without_counting_same_project_twice() -> None:
    first = card("github:1", "github", "repo-a")
    duplicate = card("hackernews:2", "hackernews", "repo-a")
    otherwise = card("github:3", "github", "repo-b")
    independent = card("hackernews:4", "hackernews")
    assert rerank([first, otherwise], [first, duplicate, independent], limit=2) == [first, independent]


def test_coverage_reports_counts_and_publication_collection_dates_separately() -> None:
    repository = EvidenceRepository("unused")
    scope = MagicMock()
    when = datetime(2025, 2, 2, tzinfo=UTC)
    last = datetime(2026, 2, 2, tzinfo=UTC)
    scope.__enter__.return_value.execute.return_value.fetchall.return_value = [
        ("github", 5, 0, when, last, last), ("producthunt", 3, 2, when, when, last),
    ]
    repository.connect = Mock(return_value=scope)  # type: ignore[method-assign]
    coverage = repository.coverage()
    assert coverage.total_cards == 8
    assert [source.cards for source in coverage.sources] == [5, 3]
    assert coverage.sources[1].curated_cards == 2
    assert coverage.sources[1].latest_published_at == when
    assert coverage.sources[1].latest_collected_at == last
