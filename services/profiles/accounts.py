import hashlib
import re
import secrets
from typing import Protocol
from uuid import UUID, uuid4

from services.auth_contracts import Account, AuthSession, Credentials

PASSWORD_ITERATIONS = 600_000
SESSION_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")


class AccountStore(Protocol):
    def create_account(self, account: Account, password_hash: str, token_hash: str) -> bool: ...
    def find_login(self, email: str) -> tuple[Account, str] | None: ...
    def start_session(self, account_id: UUID, token_hash: str) -> None: ...
    def find_session(self, token_hash: str) -> Account | None: ...
    def end_session(self, token_hash: str) -> None: ...


def password_digest(password: str, salt: bytes, iterations: int) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations).hex()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = password_digest(password, salt, PASSWORD_ITERATIONS)
    return f"pbkdf2_sha256${PASSWORD_ITERATIONS}${salt.hex()}${digest}"


DUMMY_HASH = hash_password(secrets.token_urlsafe(32))


def password_matches(password: str, encoded: str) -> bool:
    algorithm, iterations, salt, digest = encoded.split("$")
    if algorithm != "pbkdf2_sha256":
        return False
    candidate = password_digest(password, bytes.fromhex(salt), int(iterations))
    return secrets.compare_digest(candidate, digest)


def session_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class Accounts:
    def __init__(self, repository: AccountStore) -> None:
        self.repository = repository

    def register(self, credentials: Credentials) -> AuthSession | None:
        account = Account(account_id=uuid4(), email=str(credentials.email).casefold())
        password_hash = hash_password(credentials.password.get_secret_value())
        token = secrets.token_urlsafe(32)
        if not self.repository.create_account(account, password_hash, session_digest(token)):
            return None
        return AuthSession(account=account, token=token)

    def login(self, credentials: Credentials) -> AuthSession | None:
        record = self.repository.find_login(str(credentials.email).casefold())
        encoded = record[1] if record is not None else DUMMY_HASH
        valid = password_matches(credentials.password.get_secret_value(), encoded)
        if not valid or record is None:
            return None
        account = record[0]
        token = secrets.token_urlsafe(32)
        self.repository.start_session(account.account_id, session_digest(token))
        return AuthSession(account=account, token=token)

    def current_account(self, token: str) -> Account | None:
        if SESSION_TOKEN_PATTERN.fullmatch(token) is None:
            return None
        return self.repository.find_session(session_digest(token))

    def logout(self, token: str | None) -> None:
        if token is not None and SESSION_TOKEN_PATTERN.fullmatch(token) is not None:
            self.repository.end_session(session_digest(token))
