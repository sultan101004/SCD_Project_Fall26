CREATE TABLE validation_runs (
    run_id uuid PRIMARY KEY,
    account_id uuid REFERENCES student_accounts (account_id) ON DELETE CASCADE,
    started_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    payload jsonb NOT NULL,
    status text GENERATED ALWAYS AS (payload ->> 'status') STORED NOT NULL
        CHECK (status IN ('running', 'completed', 'failed'))
);

CREATE INDEX validation_runs_owner_history ON validation_runs (account_id, started_at DESC, run_id DESC);
CREATE INDEX validation_runs_active ON validation_runs (started_at) WHERE status = 'running';
