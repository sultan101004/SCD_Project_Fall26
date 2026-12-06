import asyncio
from uuid import uuid4

import httpx

from services.gateway.tests.test_validate import validate_gateway
from services.orchestrator.tests.test_whatif import DRAFT, posts
from services.verdict.api import app as verdict_app


def test_two_runs_compare_on_all_six_dimensions_and_stay_private() -> None:
    async def exercise() -> None:
        transport = validate_gateway(httpx.ASGITransport(app=verdict_app), httpx.MockTransport(posts))
        async with (
            httpx.AsyncClient(base_url="http://gateway", transport=transport) as client,
            httpx.AsyncClient(base_url="http://gateway", transport=transport) as stranger,
        ):
            assert (await client.get(f"/compare?left={uuid4()}&right={uuid4()}")).status_code == 401
            await client.post("/auth/register", json={"email": "cmp@example.com", "password": "passphrase for comparing"})
            await stranger.post("/auth/register", json={"email": "other@example.com", "password": "passphrase for strangers"})

            async def run(draft: dict[str, object], hours: int) -> str:
                idea = (await client.post("/ideas", json=draft)).json()
                accepted = await client.post("/validate", json={
                    "goal": "portfolio", "available_hours": hours, "idea": {"idea_id": idea["idea_id"], "version": 1},
                })
                return str(accepted.headers["Location"].rsplit("/", 1)[1])

            lean = await run(DRAFT | {"title": "Lean planner", "build_tasks": [{"name": "Build", "hours": 40}]}, 110)
            heavy = await run(DRAFT | {"title": "Heavy planner", "build_tasks": [{"name": "Build", "hours": 100}]}, 110)

            response = await client.get(f"/compare?left={lean}&right={heavy}")
            assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
            result = response.json()
            assert [row["dimension"] for row in result["dimensions"]] == [
                "demand_pain", "competition", "differentiation", "feasibility", "risk", "learning",
            ]
            by_name = {row["dimension"]: row for row in result["dimensions"]}
            assert (by_name["feasibility"]["left"], by_name["feasibility"]["right"]) == (5, 2.5)
            assert by_name["feasibility"]["ahead"] == "left" and by_name["demand_pain"]["ahead"] == "tie"
            assert result["left"]["title"] == "Lean planner" and result["same_profile"] is True
            assert result["left"]["score"] > result["right"]["score"]
            assert result["summary"].startswith("Lean planner scores")
            assert "Lean planner leads on 1 dimension" in result["summary"]

            assert (await stranger.get(f"/compare?left={lean}&right={heavy}")).status_code == 404
            assert (await client.get(f"/compare?left={lean}&right={uuid4()}")).status_code == 404
            sample = await client.post("/validate", json={"goal": "portfolio", "available_hours": 120})
            sample_id = sample.headers["Location"].rsplit("/", 1)[1]
            assert (await client.get(f"/compare?left={lean}&right={sample_id}")).status_code == 409

    asyncio.run(exercise())
