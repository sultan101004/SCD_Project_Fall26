import asyncio
from typing import Any
from uuid import uuid4

import httpx

from services.gateway.tests.test_validate import validate_gateway
from services.verdict.api import app as verdict_app

ROWS = [
    ("hackernews", "a", "Ask HN: Lab scheduling", "Every week I struggle to reconcile lab schedules."),
    ("hackernews", "a", "Ask HN: Another post", "I struggle with conflicting lab schedules."),
    ("hackernews", "b", "Ask HN: Lab timetables", "We have to manually check overlapping lab schedules."),
    ("github", "d", "Lab scheduling demo", "I struggle with lab schedules."),
    ("hackernews", "e", "Ask HN: Lab notes", "Where do you keep lab notes?"),
    ("github", "f", "org/lab-notes", "Keep lab notes."),
]
DRAFT: dict[str, Any] = {
    "title": "Lab planner", "problem": "Lab schedules overlap.", "target_users": "Students",
    "build_tasks": [{"name": "Build", "hours": 80}],
    "risk_review": {"status": "no_blocker", "note": "Synthetic."},
    "alternative_review": {"finding": "distinct", "product": "Lab scheduling demo",
                           "note": "Different users.", "source_url": "https://example.com/3"},
}


def posts(_: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=[
        {"evidence_id": f"demand:{i}", "card_id": f"demand:{i}", "source": s, "independence_key": a,
         "url": f"https://example.com/{i}", "title": t, "quote": q}
        for i, (s, a, t, q) in enumerate(ROWS)
    ])


def test_applying_a_proposed_change_saves_a_new_version_and_validates_it() -> None:
    async def exercise() -> None:
        evidence_searches = []

        def record_search(request: httpx.Request) -> httpx.Response:
            evidence_searches.append(request.content)
            return posts(request)

        transport = validate_gateway(httpx.ASGITransport(app=verdict_app), httpx.MockTransport(record_search))
        async with httpx.AsyncClient(base_url="http://gateway", transport=transport) as client:
            await client.post("/auth/register", json={"email": "w@example.com", "password": "passphrase for what-if"})
            idea = (await client.post("/ideas", json=DRAFT)).json()
            idea_id = idea["idea_id"]
            accepted = await client.post("/validate", json={
                "goal": "portfolio", "available_hours": 110, "idea": {"idea_id": idea_id, "version": 1},
            })
            first = (await client.get(accepted.headers["Location"])).json()
            run_id = first["run_id"]
            card = first["verdict"]
            change = card["what_would_make_go"]["changes"][0]
            assert card["verdict"] == "PIVOT" and change["new_verdict"] == "GO"

            path = f"/ideas/{idea_id}/whatif"
            edit = DRAFT | {"expected_version": 1, "run_id": run_id, "change_index": 0}
            assert (await client.post(path, json=edit)).status_code == 422  # nothing changed
            assert (await client.post(path, json=edit | {"change_index": 9})).status_code in (404, 422)
            forged = await client.post(f"/ideas/{idea_id}/versions", json=DRAFT | {
                "expected_version": 1,
                "whatif": {"run_id": run_id, "from_version": 1, "dimension": "risk", "change": "x",
                           "projected_score": 99, "projected_verdict": "GO"},
            })
            assert forged.status_code == 422
            assert (await client.post(path, json=edit | {"run_id": str(uuid4())})).status_code == 404

            revised = edit | {"build_tasks": [{"name": "Build", "hours": 60}]}
            applied = await client.post(path, json=revised)
            assert applied.status_code == 201
            saved = applied.json()
            assert saved["idea"]["version"] == 2
            origin = saved["idea"]["whatif"]
            assert (origin["run_id"], origin["from_version"]) == (run_id, 1)
            assert (origin["dimension"], origin["projected_score"]) == (change["dimension"], change["new_score"])

            second = (await client.get(f"/runs/{saved['run_id']}")).json()
            assert len(evidence_searches) == 1  # Same title/problem/users: reuse evidence.
            old_scores = {score["dimension"]: score for score in card["scores"]}
            new_scores = {score["dimension"]: score for score in second["verdict"]["scores"]}
            assert all(old_scores[key] == score for key, score in new_scores.items() if key != "feasibility")
            assert new_scores["feasibility"] != old_scores["feasibility"]
            assert second["status"] == "completed" and second["idea"]["version"] == 2
            assert second["idea"]["whatif"] == origin
            assert second["verdict"]["version"] == 2 and second["verdict"]["run_id"] != run_id
            versions = (await client.get(f"/ideas/{idea_id}/versions")).json()
            assert [(v["version"], v["whatif"] is not None) for v in versions] == [(2, True), (1, False)]
            assert (await client.get(f"/runs/{run_id}")).json() == first

            retry = await client.post(path, json=revised)
            assert retry.status_code == 201 and retry.json()["idea"]["version"] == 2
            assert len((await client.get(f"/ideas/{idea_id}/versions")).json()) == 2
            other = revised | {"target_users": "Someone else entirely"}
            assert (await client.post(path, json=other)).status_code == 409

    asyncio.run(exercise())
