import asyncio
import json
from uuid import uuid4

import httpx
import pytest

from services.gateway.api import create_app as create_gateway
from services.orchestrator.api import create_app as create_orchestrator
from services.profiles.api import create_app as create_profiles
from services.profiles.tests.fakes import (
    MemoryIdeaStore,
    MemoryProfileStore,
    MemoryRunStore,
)
from services.verdict.api import app as verdict_app


def validate_gateway(
    verdict_transport: httpx.AsyncBaseTransport,
    knowledge_transport: httpx.AsyncBaseTransport | None = None,
) -> httpx.ASGITransport:
    profiles = create_profiles(MemoryProfileStore(), MemoryRunStore(), MemoryIdeaStore())
    profile_transport = httpx.ASGITransport(app=profiles)
    def empty_knowledge(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[] if request.url.path == "/search" else {"status": "ready"})

    orchestrator = create_orchestrator(
        "http://verdict",
        transport=verdict_transport,
        profile_transport=profile_transport,
        knowledge_transport=knowledge_transport or httpx.MockTransport(empty_knowledge),
    )
    gateway = create_gateway(
        "http://orchestrator",
        transport=httpx.ASGITransport(app=orchestrator),
        profile_transport=profile_transport,
    )
    return httpx.ASGITransport(app=gateway)


def test_same_example_returns_different_verdicts_for_different_profiles() -> None:
    async def exercise() -> None:
        transport = validate_gateway(httpx.ASGITransport(app=verdict_app))
        async with httpx.AsyncClient(base_url="http://gateway", transport=transport) as client:
            page = await client.get("/")
            assert page.status_code == 200
            assert "Validate an idea" in page.text
            assert (await client.get("/assets/validate.js")).status_code == 200
            assert (await client.get("/ready")).status_code == 200
            example = (await client.get("/example")).json()
            assert example["estimated_hours"] == 90
            profile = example["default_profile"]

            roomy, limited = await asyncio.gather(
                client.post("/validate", json=profile),
                client.post("/validate", json=profile | {"available_hours": 60}),
            )
            assert roomy.status_code == limited.status_code == 202
            assert roomy.json()["run_id"] != limited.json()["run_id"]
            go_url, no_go_url = (response.headers["Location"] for response in (roomy, limited))
            go_response, no_go_response = await asyncio.gather(client.get(go_url), client.get(no_go_url))
            assert go_response.headers["Cache-Control"] == "no-store"
            go = go_response.json()
            no_go = no_go_response.json()
            assert go["status"] == no_go["status"] == "completed"
            assert go["verdict"]["run_id"] == roomy.json()["run_id"]
            assert no_go["verdict"]["run_id"] == limited.json()["run_id"]
            assert (go["verdict"]["verdict"], go["verdict"]["score"]) == ("GO", 70.5)
            assert no_go["verdict"]["verdict"] == "NO-GO"
            assert no_go["verdict"]["gates"]["feasibility"] == "fail"
            assert "30 hours" in no_go["verdict"]["reason"]

            assert (await client.get(f"/runs/{uuid4()}")).status_code == 404
            assert (await client.post("/validate", json=profile | {"available_hours": -1})).status_code == 422

    asyncio.run(exercise())


def test_run_is_pollable_while_engine_is_working_and_reports_failure() -> None:
    async def exercise() -> None:
        verdict_requested = asyncio.get_running_loop().create_future()
        release_verdict = asyncio.Event()

        async def time_out(request: httpx.Request) -> httpx.Response:
            verdict_requested.set_result(json.loads(request.content)["run_id"])
            await release_verdict.wait()
            raise httpx.ReadTimeout("test timeout", request=request)

        transport = validate_gateway(httpx.MockTransport(time_out))
        async with httpx.AsyncClient(base_url="http://gateway", transport=transport) as client:
            request = asyncio.create_task(
                client.post("/validate", json={"goal": "portfolio", "available_hours": 120})
            )
            try:
                run_id = await asyncio.wait_for(verdict_requested, timeout=2)
                run_url = f"/runs/{run_id}"
                active = (await client.get(run_url)).json()
                assert active["status"] == "running"
            finally:
                release_verdict.set()
                started = await request

            assert started.headers["Location"] == run_url
            failed = (await client.get(run_url)).json()
            assert failed["status"] == "failed"
            assert failed["error"] == "The Verdict Engine could not complete this run."

    asyncio.run(exercise())


def test_idea_versions_are_private_and_original_runs_abstain() -> None:
    async def exercise() -> None:
        transport = validate_gateway(httpx.ASGITransport(app=verdict_app))
        async with (
            httpx.AsyncClient(base_url="http://gateway", transport=transport) as author,
            httpx.AsyncClient(base_url="http://gateway", transport=transport) as reader,
        ):
            draft = {"title": "Shared Study Planner", "problem": "Study sessions overlap.", "target_users": "Students"}
            profile = {"goal": "portfolio", "available_hours": 120}
            assert (await author.post("/ideas", json=draft)).status_code == 401
            credentials = {"email": "author@example.com", "password": "test passphrase for idea author"}
            assert (await author.post("/auth/register", json=credentials)).status_code == 201
            saved = await author.post("/ideas", json=draft)
            assert saved.status_code == 201
            idea_id = saved.json()["idea_id"]
            assert saved.json()["version"] == 1
            versions_url = f"/ideas/{idea_id}/versions"

            first_input = profile | {"idea": {"idea_id": idea_id, "version": 1}}
            accepted = await author.post("/validate", json=first_input)
            assert accepted.status_code == 202
            first_url = accepted.headers["Location"]

            edit = draft | {"title": "Lab Study Planner", "target_users": "Lab partners", "expected_version": 1}
            updated = await author.post(versions_url, json=edit)
            assert updated.status_code == 201
            assert updated.json()["version"] == 2
            assert (await author.post(versions_url, json=edit)).json()["version"] == 2
            assert (await author.post(versions_url, json=edit | {"title": "Unrelated stale edit"})).status_code == 409
            versions = (await author.get(versions_url)).json()
            assert [(item["version"], item["target_users"]) for item in versions] == [(2, "Lab partners"), (1, "Students")]

            first_run = (await author.get(first_url)).json()
            assert first_run["idea"] == {
                "idea_id": idea_id, "version": 1, "title": draft["title"],
                "estimated_hours": None, "risk_review": None, "alternative_review": None, "feasibility_review": None,
            }
            card = first_run["verdict"]
            assert (card["verdict"], card["score"], card["independent_sources"]) == ("INSUFFICIENT_EVIDENCE", None, 0)
            assert (card["idea_id"], card["version"], card["evidence"]) == (idea_id, 1, [])
            assert len(card["scores"]) == 6 and all(score["score"] is None for score in card["scores"])

            second_input = profile | {"idea": {"idea_id": idea_id, "version": 2}}
            second = await author.post("/validate", json=second_input)
            assert second.status_code == 202
            history = (await author.get("/runs")).json()["runs"]
            assert [run["idea"]["version"] for run in history] == [2, 1]
            assert (await author.post("/validate", json=profile | {"idea": {"idea_id": idea_id, "version": 3}})).status_code == 404

            assert (await reader.post("/auth/register", json=credentials | {"email": "reader@example.com"})).status_code == 201
            assert (await reader.get("/ideas")).json() == []
            assert (await reader.get(versions_url)).status_code == 404
            assert (await reader.post(versions_url, json=edit)).status_code == 404
            assert (await reader.post("/validate", json=first_input)).status_code == 404

    asyncio.run(exercise())


@pytest.mark.parametrize("second_platform", [False, True])
def test_original_validation_still_requires_completed_checks(second_platform: bool) -> None:
    def matching_posts(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/search"
        assert json.loads(request.content)["query"] == "Study Planner Lab schedules overlap. University students"
        return httpx.Response(200, json=[
            {
                "evidence_id": f"hn:{item}#c0",
                "card_id": f"hn:{item}",
                "source": "github" if second_platform and item == 3 else "hackernews",
                "independence_key": f"author-{item}",
                "url": f"https://news.ycombinator.com/item?id={item}",
                "title": f"Test lab scheduling discussion {item}",
                "quote": "A test fixture for retrieval.",
            }
            for item in range(1, 4)
        ])

    async def exercise() -> None:
        transport = validate_gateway(httpx.ASGITransport(app=verdict_app), httpx.MockTransport(matching_posts))
        async with httpx.AsyncClient(base_url="http://gateway", transport=transport) as client:
            credentials = {"email": "evidence@example.com", "password": "test passphrase for evidence"}
            assert (await client.post("/auth/register", json=credentials)).status_code == 201
            idea = (await client.post("/ideas", json={
                "title": "Study Planner",
                "problem": "Lab schedules overlap.",
                "target_users": "University students",
            })).json()
            response = await client.post("/validate", json={
                "goal": "portfolio",
                "available_hours": 120,
                "idea": {"idea_id": idea["idea_id"], "version": 1},
            })
            card = (await client.get(response.headers["Location"])).json()["verdict"]
            assert card["verdict"] == "INSUFFICIENT_EVIDENCE"
            assert (card["independent_sources"], card["platforms"]) == (3, 2 if second_platform else 1)
            assert card["gates"]["evidence"] == ("pass" if second_platform else "fail")
            assert card["gates"]["feasibility"] == "not_checked"
            if second_platform:
                assert card["reason"] == "A build effort estimate is missing."
            assert all(score["score"] is None for score in card["scores"])
            assert [item["title"] for item in card["evidence"]] == [
                f"Test lab scheduling discussion {item}" for item in range(1, 4)
            ]

    asyncio.run(exercise())


def evidence_across_two_platforms(_: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=[
        {
            "evidence_id": str(index),
            "card_id": str(index),
            "source": "github" if index == 1 else "hackernews",
            "independence_key": f"author-{index}",
            "url": f"https://example.com/{index}",
        }
        for index in range(3)
    ])


def test_build_estimates_are_versioned_and_compared_with_the_profile() -> None:
    async def exercise() -> None:
        transport = validate_gateway(
            httpx.ASGITransport(app=verdict_app), httpx.MockTransport(evidence_across_two_platforms)
        )
        async with httpx.AsyncClient(base_url="http://gateway", transport=transport) as client:
            assert (await client.post("/auth/register", json={
                "email": "estimate@example.com", "password": "local test passphrase for estimates"
            })).status_code == 201
            draft = {
                "title": "Benchmark", "problem": "Evaluate game masters", "target_users": "Game developers",
            }
            small_plan = [{"name": "Scenarios", "hours": 20}, {"name": "Build and test", "hours": 60}]
            large_plan = [*small_plan, {"name": "Expand coverage", "hours": 50}]
            saved = await client.post("/ideas", json=draft | {"build_tasks": small_plan})
            assert saved.status_code == 201
            idea_id = saved.json()["idea_id"]

            async def run_idea(version: int, available: float) -> tuple[httpx.Response, str]:
                response = await client.post("/validate", json={
                    "goal": "portfolio", "available_hours": available,
                    "idea": {"idea_id": idea_id, "version": version},
                })
                assert response.status_code == 202
                path = response.headers["Location"]
                return (await client.get(path)).raise_for_status(), path

            first, first_path = await run_idea(1, 110)
            assert first.json()["idea"]["estimated_hours"] == 80
            verdict = first.json()["verdict"]
            assert verdict["gates"]["feasibility"] == "pass"
            assert verdict["gates"]["risk"] == "not_checked"
            assert verdict["reason"] == "The legal and safety assessment is still pending."

            path = f"/ideas/{idea_id}/versions"
            revised = await client.post(path, json=draft | {"expected_version": 1, "build_tasks": large_plan})
            assert revised.status_code == 201 and revised.json()["version"] == 2
            second, _ = await run_idea(2, 110)
            assert second.json()["idea"]["estimated_hours"] == 130
            verdict = second.json()["verdict"]
            assert verdict["verdict"] == "NO-GO"
            assert verdict["gates"]["feasibility"] == "fail"
            assert verdict["reason"] == "Build effort exceeds available time by 20 hours."
            assert (await client.get(first_path)).json()["idea"]["estimated_hours"] == 80

            old_client = await client.post(path, json=draft | {"expected_version": 2, "title": "Renamed benchmark"})
            assert old_client.status_code == 201
            assert old_client.json()["build_tasks"] == large_plan
            revised = await client.post(path, json=draft | {
                "expected_version": 3,
                "build_tasks": [{"name": "First", "hours": 0.1}, {"name": "Second", "hours": 0.2}],
            })
            assert revised.status_code == 201
            fractional, _ = await run_idea(4, 0.3)
            assert fractional.json()["idea"]["estimated_hours"] == 0.3
            assert fractional.json()["verdict"]["gates"]["feasibility"] == "pass"

    asyncio.run(exercise())


def test_risk_review_is_versioned_and_controls_the_risk_gate() -> None:
    async def exercise() -> None:
        transport = validate_gateway(
            httpx.ASGITransport(app=verdict_app), httpx.MockTransport(evidence_across_two_platforms)
        )
        async with httpx.AsyncClient(base_url="http://gateway", transport=transport) as client:
            assert (await client.post("/auth/register", json={
                "email": "review@example.com", "password": "local test passphrase for risk review"
            })).status_code == 201
            draft = {
                "title": "Tabletop benchmark", "problem": "Review game-master responses", "target_users": "Developers",
                "build_tasks": [{"name": "Write scenarios", "hours": 80}],
            }
            blocked_review = {"status": "blocker", "note": "Permission to publish the private logs is unavailable."}
            cleared_review = {"status": "no_blocker", "note": "This version uses scenarios we wrote ourselves."}
            assert (await client.post("/ideas", json=draft | {
                "risk_review": blocked_review | {"note": "  "},
            })).status_code == 422
            saved = await client.post("/ideas", json=draft | {"risk_review": blocked_review})
            assert saved.status_code == 201
            idea_id = saved.json()["idea_id"]
            versions_path = f"/ideas/{idea_id}/versions"
            profile = {"goal": "portfolio", "available_hours": 110}

            blocked = await client.post("/validate", json=profile | {"idea": {"idea_id": idea_id, "version": 1}})
            assert blocked.status_code == 202
            blocked_path = blocked.headers["Location"]
            original = (await client.get(blocked_path)).json()
            assert original["idea"]["risk_review"] == blocked_review
            assert original["verdict"]["verdict"] == "NO-GO"
            assert original["verdict"]["gates"]["risk"] == "fail"
            assert original["verdict"]["gates"]["duplicate"] == "not_checked"
            assert blocked_review["note"] in original["verdict"]["reason"]

            cleared_draft = draft | {"expected_version": 1, "risk_review": cleared_review}
            revised = await client.post(versions_path, json=cleared_draft)
            assert revised.status_code == 201 and revised.json()["version"] == 2
            assert (await client.post(versions_path, json=cleared_draft)).json()["version"] == 2
            advanced = await client.post("/validate", json=profile | {"idea": {"idea_id": idea_id, "version": 2}})
            assert advanced.status_code == 202
            run = (await client.get(advanced.headers["Location"])).json()
            assert run["idea"]["risk_review"] == cleared_review
            card = run["verdict"]
            assert card["verdict"] == "INSUFFICIENT_EVIDENCE"
            assert card["gates"]["risk"] == "pass"
            assert card["reason"] == "The check for existing alternatives is still pending."

            assert (await client.post(versions_path, json=draft | {"expected_version": 2})).json()["version"] == 2
            changed_scope = await client.post(versions_path, json=draft | {
                "expected_version": 2, "target_users": "Tournament organizers",
            })
            assert changed_scope.status_code == 201
            assert changed_scope.json()["version"] == 3 and changed_scope.json()["risk_review"] is None
            assert (await client.get(blocked_path)).json() == original

    asyncio.run(exercise())


def test_alternative_review_requires_retrieved_evidence_and_applies_the_duplicate_cutoff() -> None:
    async def exercise() -> None:
        transport = validate_gateway(
            httpx.ASGITransport(app=verdict_app), httpx.MockTransport(evidence_across_two_platforms)
        )
        async with httpx.AsyncClient(base_url="http://gateway", transport=transport) as client:
            assert (await client.post("/auth/register", json={
                "email": "comparison@example.com", "password": "local passphrase for product comparison",
            })).status_code == 201
            draft = {
                "title": "Tabletop benchmark", "problem": "Review game-master responses", "target_users": "Developers",
                "build_tasks": [{"name": "Write scenarios", "hours": 80}],
                "risk_review": {"status": "no_blocker", "note": "We use scenarios we wrote ourselves."},
            }
            overlap = {
                "finding": "overlap_no_gap", "product": "Example Benchmark",
                "source_url": "https://example.com/unretrieved", "note": "We offer the same scoring to the same users.",
            }
            invalid = await client.post("/ideas", json=draft | {
                "alternative_review": overlap | {"source_url": "file:///private"},
            })
            assert invalid.status_code == 422
            created = await client.post("/ideas", json=draft | {"alternative_review": overlap})
            assert created.status_code == 201
            idea_id = created.json()["idea_id"]
            versions_path = f"/ideas/{idea_id}/versions"

            async def run_idea(version: int) -> str:
                accepted = await client.post("/validate", json={
                    "goal": "portfolio", "available_hours": 110,
                    "idea": {"idea_id": idea_id, "version": version},
                })
                assert accepted.status_code == 202
                return accepted.headers["Location"]

            missing = (await client.get(await run_idea(1))).json()["verdict"]
            assert missing["verdict"] == "INSUFFICIENT_EVIDENCE"
            assert missing["gates"]["duplicate"] == "not_checked"
            assert all(item["score"] is None for item in missing["scores"])
            competition = next(row for row in missing["scores"] if row["dimension"] == "competition")
            assert "source from this run" in competition["reason"]
            assert missing["independent_sources"] == 3

            cited = overlap | {"source_url": "https://example.com/1"}
            assert (await client.post(versions_path, json=draft | {
                "expected_version": 1, "alternative_review": cited,
            })).json()["version"] == 2
            blocked_path = await run_idea(2)
            blocked = (await client.get(blocked_path)).json()
            card = blocked["verdict"]
            assert card["verdict"] == "NO-GO" and card["gates"]["duplicate"] == "fail"
            assert cited["product"] in card["reason"]
            assert blocked["idea"]["alternative_review"] == cited
            score = next(row for row in card["scores"] if row["dimension"] == "differentiation")
            assert score["score"] == 2 and score["evidence_ids"] == ["1"]
            competition = next(row for row in card["scores"] if row["dimension"] == "competition")
            assert competition["score"] == 3 and competition["evidence_ids"] == ["1"]
            assert competition["confidence"] == 0 and cited["product"] in competition["reason"]

            gap = cited | {"finding": "overlap_with_gap", "note": "Our scoring flags inconsistent world state."}
            edit = draft | {"expected_version": 2, "alternative_review": gap}
            assert (await client.post(versions_path, json=edit)).json()["version"] == 3
            assert (await client.post(versions_path, json=edit)).json()["version"] == 3
            passed = (await client.get(await run_idea(3))).json()["verdict"]
            assert passed["verdict"] == "INSUFFICIENT_EVIDENCE" and passed["gates"]["duplicate"] == "pass"
            assert passed["score"] is None
            score = next(row for row in passed["scores"] if row["dimension"] == "differentiation")
            assert score["score"] == 3 and score["evidence_ids"] == ["1"] and gap["note"] in score["reason"]
            assert next(row for row in passed["scores"] if row["dimension"] == "competition") == competition

            distinct = cited | {"finding": "distinct", "note": "The product serves tabletop players."}
            assert (await client.post(versions_path, json=draft | {
                "expected_version": 3, "alternative_review": distinct,
            })).json()["version"] == 4
            distinct_card = (await client.get(await run_idea(4))).json()["verdict"]
            assert distinct_card["gates"]["duplicate"] == "pass"
            assert all(item["score"] is None for item in distinct_card["scores"])
            distinct_competition = next(row for row in distinct_card["scores"] if row["dimension"] == "competition")
            assert "Look for a direct competitor" in distinct_competition["reason"]
            assert (await client.get(blocked_path)).json() == blocked

    asyncio.run(exercise())


def test_demand_score_is_saved_with_independent_firsthand_citations() -> None:
    def matching_posts(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[
            {
                "evidence_id": f"demand:{index}",
                "card_id": f"demand:{index}",
                "source": source,
                "independence_key": author,
                "url": f"https://example.com/{index}",
                "title": title,
                "quote": quote,
            }
            for index, (source, author, title, quote) in enumerate([
                ("hackernews", "a", "Ask HN: Lab scheduling", "Every week I struggle to reconcile lab schedules."),
                ("hackernews", "a", "Ask HN: Another post", "I struggle with conflicting lab schedules."),
                ("hackernews", "b", "Ask HN: Lab timetables", "We have to manually check overlapping lab schedules."),
                ("hackernews", "c", "Show HN: My planner", "I struggle to reconcile lab schedules."),
                ("github", "d", "Lab scheduling demo", "I struggle with lab schedules."),
                ("hackernews", "e", "Ask HN: Training courses", "I struggle to find online courses. Lab schedules are fine."),
            ])
        ])

    async def exercise() -> None:
        transport = validate_gateway(httpx.ASGITransport(app=verdict_app), httpx.MockTransport(matching_posts))
        async with httpx.AsyncClient(base_url="http://gateway", transport=transport) as client:
            assert (await client.post("/auth/register", json={
                "email": "demand@example.com", "password": "local passphrase for demand scoring",
            })).status_code == 201
            draft = {
                "title": "Lab planner", "problem": "Lab schedules overlap.", "target_users": "Students",
                "build_tasks": [{"name": "Build a schedule viewer", "hours": 80}],
                "risk_review": {"status": "no_blocker", "note": "Test schedules are synthetic."},
                "alternative_review": {
                    "finding": "distinct", "product": "Lab scheduling demo", "note": "We address overlapping schedules.",
                    "source_url": "https://example.com/4",
                },
            }
            saved = await client.post("/ideas", json=draft)
            assert saved.status_code == 201
            idea_id = saved.json()["idea_id"]
            accepted = await client.post("/validate", json={
                "goal": "portfolio", "available_hours": 110, "idea": {"idea_id": idea_id, "version": 1},
            })
            assert accepted.status_code == 202
            saved_run = await client.get(accepted.headers["Location"])
            card = saved_run.json()["verdict"]
            assert all(gate == "pass" for gate in card["gates"].values())
            assert card["score"] is None and card["verdict"] == "INSUFFICIENT_EVIDENCE"
            assert "demand_pain" not in card["reason"]
            demand = next(row for row in card["scores"] if row["dimension"] == "demand_pain")
            assert demand["score"] == 3 and demand["confidence"] == 0.5
            assert demand["evidence_ids"] == ["demand:0", "demand:2"]
            assert demand["features"] == {"independent_reports": 2, "recurring_reports": 1}
            assert demand["rubric_version"] == "demand-pain@v1"

    asyncio.run(exercise())


def test_feasibility_scores_time_margin_and_saved_readiness() -> None:
    async def exercise() -> None:
        transport = validate_gateway(
            httpx.ASGITransport(app=verdict_app), httpx.MockTransport(evidence_across_two_platforms)
        )
        async with httpx.AsyncClient(base_url="http://gateway", transport=transport) as client:
            assert (await client.post("/auth/register", json={
                "email": "feasibility@example.com", "password": "local test passphrase for feasibility",
            })).status_code == 201
            draft = {
                "title": "Benchmark", "problem": "Evaluate game-master responses", "target_users": "Developers",
                "build_tasks": [{"name": "Write and score scenarios", "hours": 80}],
                "feasibility_review": {
                    "skills": "ready", "resources": "ready", "note": "I can run Python and pytest on my laptop.",
                },
            }
            created = await client.post("/ideas", json=draft)
            assert created.status_code == 201
            idea_id = created.json()["idea_id"]

            async def run_idea(version: int, hours: int) -> str:
                result = await client.post("/validate", json={
                    "goal": "portfolio", "available_hours": hours, "idea": {"idea_id": idea_id, "version": version},
                })
                assert result.status_code == 202
                return result.headers["Location"]

            first_path = await run_idea(1, 110)
            roomy = (await client.get(first_path)).json()
            card = roomy["verdict"]
            assert roomy["idea"]["feasibility_review"] == draft["feasibility_review"]
            assert (card["independent_sources"], card["platforms"]) == (3, 2)
            feasibility = next(row for row in card["scores"] if row["dimension"] == "feasibility")
            assert feasibility["score"] == 5 and feasibility["features"]["reserve_hours"] == 30
            assert feasibility["evidence_ids"] == [card["input_evidence"][0]["evidence_id"]]
            assert "pytest on my laptop" in card["input_evidence"][0]["quote"]

            for hours, expected in [(80, 2), (81, 3), (90, 4), (100, 5), (79, 0)]:
                result = (await client.get(await run_idea(1, hours))).json()["verdict"]
                score = next(row["score"] for row in result["scores"] if row["dimension"] == "feasibility")
                assert score == expected
                assert result["gates"]["feasibility"] == ("pass" if hours >= 80 else "fail")

            path = f"/ideas/{idea_id}/versions"
            no_compute = {"skills": "ready", "resources": "missing", "note": "The test device is unavailable."}
            changed = await client.post(path, json=draft | {"expected_version": 1, "feasibility_review": no_compute})
            assert changed.status_code == 201 and changed.json()["version"] == 2
            result = (await client.get(await run_idea(2, 110))).json()["verdict"]
            assert result["gates"]["feasibility"] == "pass"
            assert next(row["score"] for row in result["scores"] if row["dimension"] == "feasibility") == 1
            assert (await client.get(first_path)).json() == roomy

    asyncio.run(exercise())
