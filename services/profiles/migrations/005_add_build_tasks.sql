ALTER TABLE idea_versions
    ADD COLUMN build_tasks jsonb NOT NULL DEFAULT '[]'::jsonb
    CHECK (jsonb_typeof(build_tasks) = 'array');
