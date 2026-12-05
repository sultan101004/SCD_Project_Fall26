from pathlib import Path
from uuid import UUID

import psycopg
from psycopg.rows import class_row

from services.auth_contracts import SESSION_SECONDS, Account
from services.verdict.contracts import Profile

MIGRATIONS_PATH = Path(__file__).with_name("migrations")
DEMO_PROFILE_KEY = "local-demo"


class LoginRecord(Account):
    password_hash: str


class ProfileRepository:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def connect(self) -> psycopg.Connection[tuple[object, ...]]:
        return psycopg.connect(self.database_url, connect_timeout=3, options="-c statement_timeout=3000")

    def migrate(self) -> None:
        with self.connect() as connection:
            connection.execute("SELECT pg_advisory_xact_lock(hashtext('idea-validator-profiles-schema'))")
            connection.execute("""
                CREATE TABLE IF NOT EXISTS profile_migrations (version text PRIMARY KEY)
            """)
            for migration in sorted(MIGRATIONS_PATH.glob("*.sql")):
                applied = connection.execute(
                    "SELECT version FROM profile_migrations WHERE version = %s", (migration.name,)
                ).fetchone()
                if applied is None:
                    connection.execute(migration.read_text(encoding="utf-8"))
                    connection.execute("INSERT INTO profile_migrations VALUES (%s)", (migration.name,))

    def check_ready(self) -> None:
        with self.connect() as connection:
            connection.execute("SELECT 1 FROM student_profiles LIMIT 1")

    def get(self, profile_key: str) -> Profile | None:
        with self.connect() as connection, connection.cursor(row_factory=class_row(Profile)) as cursor:
            cursor.execute(
                "SELECT goal, available_hours FROM student_profiles WHERE profile_key = %s",
                (profile_key,),
            )
            return cursor.fetchone()

    def save(self, profile_key: str, profile: Profile) -> None:
        account_id = None if profile_key == DEMO_PROFILE_KEY else UUID(profile_key)
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO student_profiles (profile_key, account_id, goal, available_hours)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (profile_key) DO UPDATE
                SET goal = EXCLUDED.goal, available_hours = EXCLUDED.available_hours
                """,
                (profile_key, account_id, profile.goal.value, profile.available_hours),
            )

    def create_account(self, account: Account, password_hash: str, token_hash: str) -> bool:
        with self.connect() as connection:
            inserted = connection.execute(
                """
                INSERT INTO student_accounts (account_id, email, password_hash)
                VALUES (%s, %s, %s) ON CONFLICT (email) DO NOTHING RETURNING account_id
                """,
                (account.account_id, account.email, password_hash),
            ).fetchone()
            if inserted is None:
                return False
            self._insert_session(connection, account.account_id, token_hash)
        return True

    def find_login(self, email: str) -> tuple[Account, str] | None:
        with self.connect() as connection, connection.cursor(row_factory=class_row(LoginRecord)) as cursor:
            cursor.execute(
                "SELECT account_id, email, password_hash FROM student_accounts WHERE email = %s",
                (email,),
            )
            record = cursor.fetchone()
        if record is None:
            return None
        return Account(account_id=record.account_id, email=record.email), record.password_hash

    def start_session(self, account_id: UUID, token_hash: str) -> None:
        with self.connect() as connection:
            self._insert_session(connection, account_id, token_hash)

    def _insert_session(
        self, connection: psycopg.Connection[tuple[object, ...]], account_id: UUID, token_hash: str
    ) -> None:
        connection.execute(
            """
            INSERT INTO student_sessions (token_hash, account_id, expires_at)
            VALUES (%s, %s, CURRENT_TIMESTAMP + make_interval(secs => %s))
            """,
            (token_hash, account_id, SESSION_SECONDS),
        )

    def find_session(self, token_hash: str) -> Account | None:
        with self.connect() as connection, connection.cursor(row_factory=class_row(Account)) as cursor:
            cursor.execute(
                """
                SELECT a.account_id, a.email
                FROM student_sessions AS s JOIN student_accounts AS a USING (account_id)
                WHERE s.token_hash = %s AND s.expires_at > CURRENT_TIMESTAMP
                """,
                (token_hash,),
            )
            return cursor.fetchone()

    def end_session(self, token_hash: str) -> None:
        with self.connect() as connection:
            connection.execute("DELETE FROM student_sessions WHERE token_hash = %s", (token_hash,))
