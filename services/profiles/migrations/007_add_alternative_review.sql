ALTER TABLE idea_versions
    ADD COLUMN alternative_review jsonb
    CHECK (jsonb_typeof(alternative_review) = 'object');
