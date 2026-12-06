ALTER TABLE idea_versions
    ADD COLUMN whatif jsonb
    CHECK (jsonb_typeof(whatif) = 'object');
