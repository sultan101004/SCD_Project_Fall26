ALTER TABLE idea_versions
    ADD COLUMN feasibility_review jsonb
    CHECK (jsonb_typeof(feasibility_review) = 'object');
