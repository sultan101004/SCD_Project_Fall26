import asyncio

import httpx
import psycopg

from services.auth_contracts import SESSION_COOKIE
from services.gateway.api import create_app as create_gateway
from services.orchestrator.api import create_app as create_orchestrator
from services.profiles.api import create_app as create_profiles
from services.profiles.tests.fakes import (
    MemoryIdeaStore,
    MemoryProfileStore,
    MemoryRunStore,
)
from services.verdict.api import app as verdict_app
from services.verdict.contracts import Profile


def test_profile_can_be_read_and_replaced_through_gateway() -> None:
    store = MemoryProfileStore()
    profiles = create_profiles(store, MemoryRunStore(), MemoryIdeaStore())
    gateway = create_gateway("http://orchestrator", profile_transport=httpx.ASGITransport(app=profiles))

    async def exercise() -> None:
        async with httpx.AsyncClient(base_url="http://gateway", transport=httpx.ASGITransport(app=gateway)) as client:
            initial = await client.get("/profile")
            assert initial.status_code == 200
            assert initial.json() is None
            assert initial.headers["Cache-Control"] == "no-store"

            first = {"goal": "course_project", "available_hours": 102.5}
            updated = {"goal": "portfolio", "available_hours": 0}
            for profile in (first, updated):
                answer = await client.put("/profile", json=profile)
                assert answer.status_code == 200
                assert answer.json() == profile
                assert (await client.get("/profile")).json() == profile

            invalid = await client.put("/profile", json=updated | {"available_hours": -1})
            assert invalid.status_code == 422
            assert (await client.get("/profile")).json() == updated
            assert len(store.profiles) == 1

    asyncio.run(exercise())


def test_storage_failure_is_reported_as_unsaved() -> None:
    class UnavailableStore(MemoryProfileStore):
        def save(self, profile_key: str, profile: Profile) -> None:
            raise psycopg.OperationalError("database offline")

    profiles = create_profiles(UnavailableStore(), MemoryRunStore(), MemoryIdeaStore())
    gateway = create_gateway("http://orchestrator", profile_transport=httpx.ASGITransport(app=profiles))

    async def exercise() -> None:
        async with httpx.AsyncClient(base_url="http://gateway", transport=httpx.ASGITransport(app=gateway)) as client:
            result = await client.put("/profile", json={"goal": "portfolio", "available_hours": 10})
            assert result.status_code == 503
            assert (await client.get("/profile")).json() is None

    asyncio.run(exercise())


def test_accounts_isolate_profiles_and_runs_and_logout_revokes_the_session() -> None:
    store = MemoryProfileStore()
    profiles = create_profiles(store, MemoryRunStore(), MemoryIdeaStore())
    profile_transport = httpx.ASGITransport(app=profiles)
    orchestrator = create_orchestrator(
        "http://verdict", transport=httpx.ASGITransport(app=verdict_app), profile_transport=profile_transport
    )
    gateway = create_gateway(
        "http://orchestrator",
        transport=httpx.ASGITransport(app=orchestrator),
        profile_transport=profile_transport,
    )
    transport = httpx.ASGITransport(app=gateway)

    async def exercise() -> None:
        async with (
            httpx.AsyncClient(base_url="http://gateway", transport=transport) as alice,
            httpx.AsyncClient(base_url="http://gateway", transport=transport) as bob,
        ):
            guest_profile = {"goal": "portfolio", "available_hours": 91}
            personal_profile = {"goal": "course_project", "available_hours": 108}
            assert (await alice.put("/profile", json=guest_profile)).json() == guest_profile
            credentials = {"email": "Alice@example.com", "password": "test passphrase for account A"}
            registered = await alice.post("/auth/register", json=credentials)
            assert registered.status_code == 201
            assert set(registered.json()) == {"account_id", "email"}
            assert registered.json()["email"] == "alice@example.com"
            assert "httponly" in registered.headers["Set-Cookie"].lower()
            token = alice.cookies[SESSION_COOKIE]
            assert token not in store.sessions
            assert store.accounts["alice@example.com"][1].startswith("pbkdf2_sha256$")
            assert credentials["password"] not in store.accounts["alice@example.com"][1]
            assert (await alice.get("/profile")).json() is None
            assert (await alice.put("/profile", json=personal_profile)).json() == personal_profile
            run_location = (await alice.post("/validate", json=personal_profile)).headers["Location"]
            assert (await alice.get(run_location)).status_code == 200
            await alice.put("/profile", json=personal_profile | {"available_hours": 89})
            history = (await alice.get("/runs")).json()["runs"]
            assert len(history) == 1
            assert run_location == f"/runs/{history[0]['run_id']}"
            assert history[0]["profile"] == personal_profile
            assert history[0]["verdict"] == "GO"
            assert (await bob.get(run_location)).status_code == 404
            assert (await bob.get("/profile")).json() == guest_profile
            assert (await bob.get("/runs")).status_code == 401

            other = credentials | {"email": "bob@example.com"}
            assert (await bob.post("/auth/register", json=other)).status_code == 201
            assert (await bob.get("/profile")).json() is None
            assert (await bob.get("/runs")).json()["runs"] == []
            owner = registered.json()["account_id"]
            assert (await bob.get(run_location, headers={"X-Run-Owner": owner})).status_code == 404
            assert (await bob.put("/profile", json=personal_profile | {"available_hours": 5})).status_code == 200

            assert (await alice.post("/auth/logout")).status_code == 204
            assert SESSION_COOKIE not in alice.cookies
            assert (await alice.get("/profile")).json() == guest_profile
            assert (await alice.get("/profile", headers={"Cookie": f"{SESSION_COOKIE}={token}"})).status_code == 401
            assert (await alice.post("/auth/login", json=credentials | {"password": "wrong"})).status_code == 401
            assert (await alice.post("/auth/login", json=credentials)).status_code == 200
            assert (await alice.get("/profile")).json() == personal_profile | {"available_hours": 89}
            assert (await alice.get(run_location)).status_code == 200

    asyncio.run(exercise())


def test_auth_checks_origin_and_does_not_echo_invalid_credentials() -> None:
    profiles = create_profiles(MemoryProfileStore(), MemoryRunStore(), MemoryIdeaStore())
    gateway = create_gateway("http://orchestrator", profile_transport=httpx.ASGITransport(app=profiles))

    async def exercise() -> None:
        async with httpx.AsyncClient(base_url="http://gateway", transport=httpx.ASGITransport(app=gateway)) as client:
            password = "redact-this"
            rejected = await client.post("/auth/register", json={"email": "alice@example.com", "password": password})
            assert rejected.status_code == 422
            assert password not in rejected.text
            foreign = await client.post(
                "/auth/login",
                json={"email": "alice@example.com", "password": "test passphrase for account A"},
                headers={"Origin": "http://other.example"},
            )
            assert foreign.status_code == 403

    asyncio.run(exercise())
