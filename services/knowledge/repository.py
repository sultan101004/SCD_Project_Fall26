from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb
from pydantic import TypeAdapter

from services.cache import ResultCache, cache_key
from services.evidence_contracts import CollectionReport, EvidenceCard, SearchQuery
from services.niche_contracts import TopicMatches, TopicMatchesQuery

SCHEMA = Path(__file__).with_name("schema.sql")
TOPIC_CARD_LIMIT = 250
CARDS = TypeAdapter(list[EvidenceCard])

SEARCH_SQL = """
WITH tokens AS (
    SELECT lexeme
    FROM unnest(tsvector_to_array(to_tsvector('english', %s))) AS token(lexeme)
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
    FROM evidence_cards CROSS JOIN search
    WHERE document @@ search.query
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
LIMIT %s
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


class EvidenceRepository:
    def __init__(self, database_url: str, cache: ResultCache | None = None) -> None:
        self.database_url = database_url
        self.cache = cache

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
                """,
                [
                    (card.card_id, card.published_at, Jsonb(card.model_dump(mode="json")))
                    for card in sorted(unique.values(), key=lambda item: item.card_id)
                ],
            )
            connection.execute("UPDATE evidence_search_revision SET revision = gen_random_uuid()")
            row = connection.execute("SELECT count(*) FROM evidence_cards").fetchone()
            if row is None or not isinstance(row[0], int):
                raise RuntimeError("Could not count evidence cards.")
            return CollectionReport(saved=len(unique), total=row[0])

    def search(self, search: SearchQuery) -> tuple[list[EvidenceCard], str]:
        with self.connect() as connection:
            key = None
            if self.cache is not None:
                row = connection.execute("SELECT revision FROM evidence_search_revision").fetchone()
                if row is not None:
                    key = cache_key(f"retrieval:v1:{row[0]}", search.model_dump_json().encode())
                    cached = self.cache.read(key, CARDS)
                    if cached is not None:
                        return cached, "hit"
            rows = connection.execute(SEARCH_SQL, (search.query, search.limit)).fetchall()
        cards = [EvidenceCard.model_validate(row[0]) for row in rows]
        if self.cache is not None and key is not None:
            self.cache.write(key, CARDS.dump_json(cards))
        return cards, "miss" if key is not None else "bypass"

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
