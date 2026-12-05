CREATE TABLE student_accounts (
    account_id uuid PRIMARY KEY,
    email text NOT NULL UNIQUE,
    password_hash text NOT NULL
);

CREATE TABLE student_sessions (
    token_hash text PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES student_accounts (account_id) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL
);

ALTER TABLE student_profiles
    ADD COLUMN account_id uuid UNIQUE REFERENCES student_accounts (account_id) ON DELETE CASCADE,
    ADD CONSTRAINT profile_owner CHECK (
        (account_id IS NULL AND profile_key = 'local-demo')
        OR (account_id IS NOT NULL AND profile_key = account_id::text)
    );
