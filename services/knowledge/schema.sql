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

CREATE TABLE IF NOT EXISTS evidence_search_revision (
    singleton boolean PRIMARY KEY DEFAULT TRUE CHECK (singleton),
    revision uuid NOT NULL DEFAULT gen_random_uuid()
);

INSERT INTO evidence_search_revision (singleton) VALUES (TRUE) ON CONFLICT DO NOTHING;

CREATE TABLE IF NOT EXISTS evidence_embeddings (
    card_id text NOT NULL REFERENCES evidence_cards (card_id) ON DELETE CASCADE,
    model text NOT NULL,
    signature text NOT NULL,
    vector bytea NOT NULL,
    PRIMARY KEY (card_id, model)
);

CREATE TABLE IF NOT EXISTS retrieval_drift_report (
    singleton boolean PRIMARY KEY DEFAULT TRUE CHECK (singleton),
    measured_at timestamptz NOT NULL,
    payload jsonb NOT NULL
);
