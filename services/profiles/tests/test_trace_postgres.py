import os
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from services.profiles.repository import ProfileRepository
from services.profiles.runs import RunRepository
from services.validation_contracts import ActiveRun, FailedRun, WorkflowTrace
from services.verdict.contracts import Goal, Profile


def test_postgres_trace_migration_ownership_and_cascade() -> None:
    url = os.environ.get("TRACE_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Provide TRACE_TEST_POSTGRES_URL for disposable PostgreSQL integration testing.")

    database = ProfileRepository(url)
    database.migrate()
    database.migrate()
    first, second = RunRepository(database.connect), RunRepository(database.connect)
    owner, stranger, run_id = uuid4(), uuid4(), uuid4()
    profile = Profile(goal=Goal.PORTFOLIO, available_hours=120)
    event = {
        "run_id": run_id, "workflow": "validate", "stage": "tool_call", "status": "completed",
        "time": datetime.now(UTC), "duration_ms": 1,
        "details": {"service": "verdict", "operation": "decide"},
    }
    trace = WorkflowTrace.model_validate({"run_id": run_id, "events": [event]})
    with database.connect() as connection:
        connection.execute(
            "INSERT INTO student_accounts (account_id, email, password_hash) VALUES (%s, %s, %s)",
            (owner, f"trace-test-{owner}@example.test", "not-a-real-password"),
        )
    try:
        assert first.start(owner, ActiveRun(run_id=run_id, profile=profile))
        with database.connect() as connection:
            connection.execute(
                "UPDATE validation_runs SET started_at = now() - interval '45 seconds' WHERE run_id = %s", (run_id,),
            )
        assert isinstance(first.read(owner, run_id), ActiveRun)
        assert not first.save_trace(owner, trace)
        assert first.finish(owner, FailedRun(run_id=run_id, profile=profile, error="Synthetic test."))
        assert not first.save_trace(stranger, trace)
        assert first.save_trace(owner, trace)
        assert first.save_trace(owner, trace)
        different = WorkflowTrace.model_validate({"run_id": run_id, "events": [event | {"duration_ms": 2}]})
        assert not second.save_trace(owner, different)
        assert second.read_trace(owner, run_id) == trace
        assert second.read_trace(stranger, run_id) is None
        with database.connect() as connection:
            scalar, stored = connection.execute(
                "SELECT jsonb_array_length(payload -> 'events'), payload FROM validation_run_traces WHERE run_id = %s",
                (run_id,),
            ).fetchone() or (0, None)
            assert scalar == 1 and stored == trace.model_dump(mode="json", exclude_none=True)
        with pytest.raises(ValueError):
            WorkflowTrace.model_validate({"run_id": run_id, "events": [event] * 65})
    finally:
        with database.connect() as connection:
            connection.execute("DELETE FROM student_accounts WHERE account_id = %s", (owner,))
    with database.connect() as connection:
        assert connection.execute(
            "SELECT 1 FROM validation_run_traces WHERE run_id = %s", (run_id,)
        ).fetchone() is None
