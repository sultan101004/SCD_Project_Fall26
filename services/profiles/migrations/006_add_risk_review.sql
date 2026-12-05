ALTER TABLE idea_versions
    ADD COLUMN risk_review jsonb
    CHECK (jsonb_typeof(risk_review) = 'object');
