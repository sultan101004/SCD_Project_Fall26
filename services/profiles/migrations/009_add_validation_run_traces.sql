CREATE TABLE validation_run_traces (
    run_id uuid PRIMARY KEY REFERENCES validation_runs (run_id) ON DELETE CASCADE,
    payload jsonb NOT NULL,
    CHECK (jsonb_typeof(payload) = 'object'),
    CHECK (jsonb_typeof(payload -> 'events') = 'array'),
    CHECK (jsonb_array_length(payload -> 'events') BETWEEN 1 AND 64),
    CHECK (octet_length(payload::text) <= 65536)
);
