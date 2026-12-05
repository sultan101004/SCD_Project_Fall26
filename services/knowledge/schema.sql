CREATE TABLE IF NOT EXISTS evidence_cards (
    card_id text PRIMARY KEY,
    published_at timestamptz NOT NULL,
    payload jsonb NOT NULL,
    document tsvector GENERATED ALWAYS AS (
        setweight(to_tsvector('english', payload ->> 'title'), 'A')
        || setweight(to_tsvector('english', COALESCE(payload ->> 'quote', '')), 'B')
    ) STORED
);

CREATE INDEX IF NOT EXISTS evidence_cards_document ON evidence_cards USING gin (document);
