from uuid import UUID

from pydantic import ConfigDict, EmailStr, Field, SecretStr

from services.verdict.contracts import Contract

SESSION_COOKIE = "idea_session"
SESSION_SECONDS = 7 * 24 * 60 * 60


class Credentials(Contract):
    model_config = ConfigDict(str_strip_whitespace=False)

    email: EmailStr
    password: SecretStr = Field(min_length=1, max_length=128)


class Registration(Credentials):
    password: SecretStr = Field(min_length=15, max_length=128)


class Account(Contract):
    account_id: UUID
    email: str


class AuthSession(Contract):
    account: Account
    token: str
