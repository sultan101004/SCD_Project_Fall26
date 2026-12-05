CREATE TABLE student_ideas (
    idea_id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES student_accounts (account_id) ON DELETE CASCADE,
    UNIQUE (idea_id, account_id)
);

CREATE INDEX student_ideas_account ON student_ideas (account_id);

CREATE TABLE idea_versions (
    idea_id uuid NOT NULL REFERENCES student_ideas (idea_id) ON DELETE CASCADE,
    version integer NOT NULL CHECK (version > 0),
    title text NOT NULL,
    problem text NOT NULL,
    target_users text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (idea_id, version)
);

ALTER TABLE validation_runs
    ADD COLUMN idea_id uuid,
    ADD COLUMN idea_version integer,
    ADD CONSTRAINT validation_runs_idea_version
        FOREIGN KEY (idea_id, idea_version) REFERENCES idea_versions (idea_id, version) ON DELETE CASCADE,
    ADD CONSTRAINT validation_runs_idea_owner
        FOREIGN KEY (idea_id, account_id) REFERENCES student_ideas (idea_id, account_id) ON DELETE CASCADE,
    ADD CONSTRAINT validation_runs_idea_reference CHECK (
        (idea_id IS NULL AND idea_version IS NULL)
        OR (idea_id IS NOT NULL AND idea_version IS NOT NULL AND account_id IS NOT NULL)
    );
