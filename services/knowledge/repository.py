from datetime import datetime
from pathlib import Path

import httpx
import psycopg
from psycopg.types.json import Jsonb
from pydantic import BaseModel, TypeAdapter

from services.cache import ResultCache, cache_key
from services.evidence_contracts import (
    CollectionReport,
    EvidenceCard,
    RetrievalDriftReport,
    SearchQuery,
)
from services.niche_contracts import TopicMatches, TopicMatchesQuery

from .embeddings import Embeddings, document_text, rerank, semantic_order

SCHEMA = Path(__file__).with_name("schema.sql")
TOPIC_CARD_LIMIT = 250
CARDS = TypeAdapter(list[EvidenceCard])

FILTERS = """
    (cardinality(%(sources)s::text[]) = 0 OR c.payload ->> 'source' = ANY(%(sources)s::text[]))
    AND (%(after)s::timestamptz IS NULL OR c.published_at >= %(after)s::timestamptz)
    AND (%(before)s::timestamptz IS NULL OR c.published_at < %(before)s::timestamptz)
    AND (%(niche)s::text IS NULL OR c.document @@ phraseto_tsquery('english', %(niche)s::text))
"""
SIGNATURE = """
    encode(sha256(convert_to(
        'search_document: ' || (c.payload ->> 'title') || chr(10) || COALESCE(c.payload ->> 'quote', ''),
        'UTF8'
    )), 'hex')
"""

SEARCH_SQL = f"""
WITH tokens AS (
    SELECT lexeme
    FROM unnest(tsvector_to_array(to_tsvector('english', %(query)s))) AS token(lexeme)
    WHERE length(lexeme) >= 3
), search AS (
    SELECT array_agg(lexeme) AS terms,
           to_tsquery('simple', string_agg(quote_literal(lexeme), ' | ')) AS query
    FROM tokens
), matches AS (
    SELECT payload, published_at, card_id, payload ->> 'source' AS source,
           COALESCE(NULLIF(payload ->> 'project_key', ''), card_id) AS project,
           ts_rank_cd(document, search.query, 32) AS rank,
           cardinality(search.terms) AS query_size,
           (SELECT count(*) FROM unnest(search.terms) AS term
            WHERE term = ANY(tsvector_to_array(document))) AS matched_terms
    FROM evidence_cards AS c CROSS JOIN search
    WHERE document @@ search.query AND {FILTERS}
), ranked AS (
    SELECT *, max(matched_terms) OVER (PARTITION BY source) AS strongest_match
    FROM matches
), distinct_projects AS (
    SELECT *, row_number() OVER (
        PARTITION BY project ORDER BY matched_terms DESC, rank DESC, published_at DESC, card_id
    ) AS project_order
    FROM ranked
    WHERE matched_terms >= GREATEST(LEAST(2, query_size), ceil(strongest_match * 0.6))
), by_platform AS (
    SELECT *, row_number() OVER (
        PARTITION BY source ORDER BY rank DESC, published_at DESC, card_id
    ) AS source_order
    FROM distinct_projects WHERE project_order = 1
)
SELECT payload
FROM by_platform
ORDER BY source_order, rank DESC, published_at DESC, card_id
LIMIT %(limit)s
"""

VECTORS_SQL = f"""
SELECT c.card_id, e.vector
FROM evidence_embeddings AS e JOIN evidence_cards AS c USING (card_id)
WHERE e.model = %(model)s AND e.signature = {SIGNATURE} AND {FILTERS}
"""

SEMANTIC_CARDS_SQL = f"""
SELECT c.payload
FROM evidence_embeddings AS e JOIN evidence_cards AS c USING (card_id)
WHERE c.card_id = ANY(%(ids)s) AND e.model = %(model)s AND e.signature = {SIGNATURE} AND {FILTERS}
"""

PENDING_SQL = f"""
SELECT c.payload, {SIGNATURE}
FROM evidence_cards AS c
WHERE NOT EXISTS (
    SELECT 1 FROM evidence_embeddings AS e
    WHERE e.card_id = c.card_id AND e.model = %s AND e.signature = {SIGNATURE}
)
ORDER BY c.card_id
LIMIT %s
"""

INDEX_SQL = f"""
INSERT INTO evidence_embeddings (card_id, model, signature, vector)
SELECT c.card_id, %s, %s, %s
FROM evidence_cards AS c
WHERE c.card_id = %s AND {SIGNATURE} = %s
ON CONFLICT (card_id, model) DO UPDATE SET signature = EXCLUDED.signature, vector = EXCLUDED.vector
"""

TOPIC_MATCHES_SQL = """
WITH phrases AS (
    SELECT phraseto_tsquery('english', phrase) AS query
    FROM unnest(%s::text[]) AS topics(phrase)
), topic AS (
    SELECT string_agg('(' || query::text || ')', ' | ')::tsquery AS query
    FROM phrases
    WHERE numnode(query) > 0
)
SELECT payload
FROM evidence_cards CROSS JOIN topic
WHERE document @@ topic.query
    AND published_at >= (%s::date::timestamp AT TIME ZONE 'UTC')
    AND published_at < (%s::date::timestamp AT TIME ZONE 'UTC')
ORDER BY published_at DESC, card_id
LIMIT %s
"""


class SourceCoverage(BaseModel):
    source: str
    cards: int
    curated_cards: int
    oldest_published_at: datetime
    latest_published_at: datetime
    latest_collected_at: datetime


class CorpusCoverage(BaseModel):
    total_cards: int
    sources: list[SourceCoverage]


class EvidenceRepository:
    def __init__(
        self, database_url: str, cache: ResultCache | None = None, embeddings: Embeddings | None = None,
    ) -> None:
        self.database_url = database_url
        self.cache = cache
        self.embeddings = embeddings

    def connect(self) -> psycopg.Connection[tuple[object, ...]]:
        return psycopg.connect(self.database_url, connect_timeout=2, options="-c statement_timeout=3000")

    def initialize(self) -> None:
        with self.connect() as connection:
            connection.execute("SELECT pg_advisory_xact_lock(hashtext('idea-validator-evidence-schema'))")
            connection.execute(SCHEMA.read_text(encoding="utf-8"))

    def check_ready(self) -> None:
        with self.connect() as connection:
            connection.execute("SELECT 1 FROM evidence_cards LIMIT 1")

    def ingest(self, cards: list[EvidenceCard]) -> CollectionReport:
        unique = {card.card_id: card for card in cards}
        with self.connect() as connection, connection.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO evidence_cards (card_id, published_at, payload)
                VALUES (%s, %s, %s)
                ON CONFLICT (card_id) DO UPDATE
                SET published_at = EXCLUDED.published_at, payload = EXCLUDED.payload
                WHERE (evidence_cards.published_at, evidence_cards.payload)
                    IS DISTINCT FROM (EXCLUDED.published_at, EXCLUDED.payload)
                """,
                [
                    (card.card_id, card.published_at, Jsonb(card.model_dump(mode="json")))
                    for card in sorted(unique.values(), key=lambda item: item.card_id)
                ],
            )
            if cursor.rowcount > 0:
                connection.execute("UPDATE evidence_search_revision SET revision = gen_random_uuid()")
            row = connection.execute("SELECT count(*) FROM evidence_cards").fetchone()
            if row is None or not isinstance(row[0], int):
                raise RuntimeError("Could not count evidence cards.")
            return CollectionReport(saved=len(unique), total=row[0])

    def coverage(self) -> CorpusCoverage:
        with self.connect() as connection:
            rows = connection.execute(
                """
                SELECT payload ->> 'source', count(*), count(*) FILTER (WHERE card_id LIKE 'ph-curated:%'),
                       min(published_at), max(published_at),
                       max((payload ->> 'collected_at')::timestamptz)
                FROM evidence_cards
                GROUP BY payload ->> 'source'
                ORDER BY count(*) DESC, payload ->> 'source'
                """
            ).fetchall()
        sources = [
            SourceCoverage.model_validate(dict(zip(
                (
                    "source", "cards", "curated_cards", "oldest_published_at",
                    "latest_published_at", "latest_collected_at",
                ),
                row,
                strict=True,
            )))
            for row in rows
        ]
        return CorpusCoverage(total_cards=sum(source.cards for source in sources), sources=sources)

    def save_drift_report(self, report: RetrievalDriftReport) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO retrieval_drift_report (measured_at, payload) VALUES (%s, %s)
                ON CONFLICT (singleton) DO UPDATE SET
                    measured_at = EXCLUDED.measured_at, payload = EXCLUDED.payload
                WHERE retrieval_drift_report.measured_at < EXCLUDED.measured_at
                """,
                (report.measured_at, Jsonb(report.model_dump(mode="json"))),
            )

    def drift_report(self) -> RetrievalDriftReport | None:
        with self.connect() as connection:
            row = connection.execute("SELECT payload FROM retrieval_drift_report WHERE singleton").fetchone()
        return RetrievalDriftReport.model_validate(row[0]) if row is not None else None

    def search(self, search: SearchQuery) -> tuple[list[EvidenceCard], str, str]:
        embeddings = self.embeddings if search.strategy == "hybrid" else None
        model = f"hybrid:{embeddings.model}" if embeddings is not None else "keyword"
        params: dict[str, object] = {
            "query": search.query, "limit": search.limit if embeddings is None else 4 * search.limit,
            "sources": search.sources, "after": search.published_after, "before": search.published_before,
            "niche": search.niche,
        }
        with self.connect() as connection:
            key = None
            if self.cache is not None:
                row = connection.execute("SELECT revision FROM evidence_search_revision").fetchone()
                if row is not None:
                    key = cache_key(f"retrieval:v2:{model}:{row[0]}", search.model_dump_json().encode())
                    cached = self.cache.read(key, CARDS)
                    if cached is not None:
                        return cached, "hit", "hybrid" if embeddings is not None else "keyword"
            rows = connection.execute(SEARCH_SQL, params).fetchall()
        cards = [EvidenceCard.model_validate(row[0]) for row in rows]
        strategy = "keyword"
        if embeddings is not None:
            semantic = self.semantic_search(search.query, params, embeddings, 4 * search.limit)
            if semantic:
                cards = rerank(cards, semantic, search.limit)
                strategy = "hybrid"
            else:
                key = None
        cards = cards[:search.limit]
        cache_status = "bypass"
        if self.cache is not None and key is not None:
            self.cache.write(key, CARDS.dump_json(cards))
            cache_status = "miss"
        return cards, cache_status, strategy

    def semantic_search(
        self, query: str, params: dict[str, object], embeddings: Embeddings, limit: int,
    ) -> list[EvidenceCard]:
        with self.connect() as connection:
            vectors = connection.execute(VECTORS_SQL, params | {"model": embeddings.model}).fetchall()
        if not vectors:
            return []
        try:
            query_vector, = embeddings.embed([f"search_query: {query}"], timeout=2.5)
        except (httpx.HTTPError, ValueError):
            return []
        ranked_vectors = ((card, vector) for card, vector in vectors
                          if isinstance(card, str) and isinstance(vector, bytes))
        ids = semantic_order(query_vector, ranked_vectors, limit)
        with self.connect() as connection:
            rows = connection.execute(SEMANTIC_CARDS_SQL, params | {"ids": ids, "model": embeddings.model}).fetchall()
        validated = [EvidenceCard.model_validate(payload) for (payload,) in rows]
        cards = {card.card_id: card for card in validated}
        return [cards[card_id] for card_id in ids if card_id in cards]

    def index_batch(self, embeddings: Embeddings, batch_size: int) -> int:
        with self.connect() as connection:
            rows = connection.execute(PENDING_SQL, (embeddings.model, batch_size)).fetchall()
        if not rows:
            return 0
        cards = [EvidenceCard.model_validate(payload) for payload, _ in rows]
        vectors = embeddings.embed([document_text(card) for card in cards], timeout=90)
        with self.connect() as connection, connection.cursor() as cursor:
            cursor.executemany(INDEX_SQL, [
                (embeddings.model, signature, vector, card.card_id, signature)
                for card, (_, signature), vector in zip(cards, rows, vectors, strict=True)
            ])
            connection.execute("UPDATE evidence_search_revision SET revision = gen_random_uuid()")
        return len(rows)

    def topic_matches(self, query: TopicMatchesQuery) -> TopicMatches:
        with self.connect() as connection:
            rows = connection.execute(
                TOPIC_MATCHES_SQL,
                (query.phrases, query.start_month, query.until_month, TOPIC_CARD_LIMIT + 1),
            ).fetchall()
        return TopicMatches(
            cards=[EvidenceCard.model_validate(row[0]) for row in rows[:TOPIC_CARD_LIMIT]],
            truncated=len(rows) > TOPIC_CARD_LIMIT,
        )
