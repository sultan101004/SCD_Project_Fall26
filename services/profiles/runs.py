from collections.abc import Callable
from typing import Protocol
from uuid import UUID

from psycopg import Connection
from psycopg.rows import class_row
from psycopg.types.json import Jsonb
from pydantic import TypeAdapter

from services.validation_contracts import (
    ActiveRun,
    RunHistory,
    RunSummary,
    TerminalRun,
    ValidationRun,
    WorkflowTrace,
)

ACTIVE_LIMIT = 100
RUN_TIMEOUT_SECONDS = 70
GUEST_HISTORY_LIMIT = 100
HISTORY_PAGE_SIZE = 20
RUN_TIMEOUT_MESSAGE = "This run stopped before it could finish. Start a new validation."
RUN_SCHEMA = TypeAdapter[ValidationRun](ValidationRun)

RunConnection = Connection[tuple[object, ...]]


class RunStore(Protocol):
    def start(self, owner_id: UUID | None, run: ActiveRun) -> bool: ...
    def finish(self, owner_id: UUID | None, run: TerminalRun) -> bool: ...
    def read(self, owner_id: UUID | None, run_id: UUID) -> ValidationRun | None: ...
    def history(self, owner_id: UUID, before: UUID | None) -> RunHistory: ...
    def save_trace(self, owner_id: UUID, trace: WorkflowTrace) -> bool: ...
    def read_trace(self, owner_id: UUID, run_id: UUID) -> WorkflowTrace | None: ...


def expire_runs(connection: RunConnection) -> None:
    connection.execute(
        """
        UPDATE validation_runs
        SET payload = payload || jsonb_build_object('status', 'failed', 'error', %s::text)
        WHERE status = 'running'
          AND started_at <= CURRENT_TIMESTAMP - make_interval(secs => %s)
        """,
        (RUN_TIMEOUT_MESSAGE, RUN_TIMEOUT_SECONDS),
    )


class RunRepository:
    def __init__(self, connect: Callable[[], RunConnection]) -> None:
        self.connect = connect

    def start(self, owner_id: UUID | None, run: ActiveRun) -> bool:
        payload = Jsonb(run.model_dump(mode="json"))
        idea_id = run.idea.idea_id if run.idea is not None else None
        version = run.idea.version if run.idea is not None else None
        with self.connect() as connection:
            connection.execute("SELECT pg_advisory_xact_lock(hashtext('idea-validator-start-run'))")
            expire_runs(connection)
            saved = connection.execute(
                """
                INSERT INTO validation_runs (run_id, account_id, payload, idea_id, idea_version)
                SELECT %s, %s, %s, %s, %s
                WHERE (SELECT count(*) FROM validation_runs WHERE status = 'running') < %s
                ON CONFLICT (run_id) DO NOTHING RETURNING run_id
                """,
                (run.run_id, owner_id, payload, idea_id, version, ACTIVE_LIMIT),
            ).fetchone()
            if saved is None:
                current = connection.execute(
                    """
                    SELECT 1 FROM validation_runs
                    WHERE run_id = %s AND account_id IS NOT DISTINCT FROM %s
                      AND jsonb_strip_nulls(payload) = jsonb_strip_nulls(%s)
                    """,
                    (run.run_id, owner_id, payload),
                ).fetchone()
                return current is not None
            if owner_id is None:
                connection.execute(
                    """
                    DELETE FROM validation_runs
                    WHERE run_id IN (
                        SELECT run_id FROM validation_runs
                        WHERE account_id IS NULL AND status <> 'running'
                        ORDER BY started_at DESC, run_id DESC OFFSET %s
                    )
                    """,
                    (GUEST_HISTORY_LIMIT,),
                )
            return True

    def finish(self, owner_id: UUID | None, run: TerminalRun) -> bool:
        payload = Jsonb(run.model_dump(mode="json"))
        with self.connect() as connection:
            expire_runs(connection)
            updated = connection.execute(
                """
                UPDATE validation_runs SET payload = %s
                WHERE run_id = %s AND account_id IS NOT DISTINCT FROM %s AND status = 'running'
                  AND payload -> 'profile' = %s
                  AND jsonb_strip_nulls(COALESCE(payload -> 'idea', 'null'::jsonb)) = %s
                RETURNING run_id
                """,
                (
                    payload,
                    run.run_id,
                    owner_id,
                    Jsonb(run.profile.model_dump(mode="json")),
                    Jsonb(run.idea.model_dump(mode="json", exclude_none=True) if run.idea is not None else None),
                ),
            ).fetchone()
            if updated is not None:
                return True
            current = connection.execute(
                """
                SELECT 1 FROM validation_runs
                WHERE run_id = %s AND account_id IS NOT DISTINCT FROM %s
                  AND jsonb_strip_nulls(payload) = jsonb_strip_nulls(%s)
                """,
                (run.run_id, owner_id, payload),
            ).fetchone()
            return current is not None

    def read(self, owner_id: UUID | None, run_id: UUID) -> ValidationRun | None:
        with self.connect() as connection:
            expire_runs(connection)
            row = connection.execute(
                "SELECT payload FROM validation_runs WHERE run_id = %s AND account_id IS NOT DISTINCT FROM %s",
                (run_id, owner_id),
            ).fetchone()
            return None if row is None else RUN_SCHEMA.validate_python(row[0])

    def save_trace(self, owner_id: UUID, trace: WorkflowTrace) -> bool:
        with self.connect() as connection:
            saved = connection.execute(
                """
                INSERT INTO validation_run_traces (run_id, payload)
                SELECT run_id, %s FROM validation_runs
                WHERE run_id = %s AND account_id = %s AND status IN ('completed', 'failed')
                ON CONFLICT (run_id) DO UPDATE SET payload = validation_run_traces.payload
                WHERE validation_run_traces.payload = EXCLUDED.payload
                RETURNING run_id
                """,
                (Jsonb(trace.model_dump(mode="json", exclude_none=True)), trace.run_id, owner_id),
            ).fetchone()
            return saved is not None

    def read_trace(self, owner_id: UUID, run_id: UUID) -> WorkflowTrace | None:
        with self.connect() as connection:
            row = connection.execute(
                """
                SELECT trace.payload FROM validation_run_traces AS trace
                JOIN validation_runs AS run USING (run_id)
                WHERE run_id = %s AND run.account_id = %s
                """,
                (run_id, owner_id),
            ).fetchone()
            return None if row is None else WorkflowTrace.model_validate(row[0])

    def history(self, owner_id: UUID, before: UUID | None) -> RunHistory:
        parameters = {"owner": owner_id, "before": before, "limit": HISTORY_PAGE_SIZE + 1}
        with self.connect() as connection, connection.cursor(row_factory=class_row(RunSummary)) as cursor:
            expire_runs(connection)
            cursor.execute(
                """
                SELECT run_id, started_at, status, payload -> 'profile' AS profile,
                    payload -> 'idea' AS idea,
                    payload #>> '{verdict,verdict}' AS verdict,
                    payload #> '{verdict,score}' AS score
                FROM validation_runs
                WHERE account_id = %(owner)s
                  AND (%(before)s::uuid IS NULL OR (started_at, run_id) < (
                      SELECT started_at, run_id FROM validation_runs
                      WHERE run_id = %(before)s AND account_id = %(owner)s
                  ))
                ORDER BY started_at DESC, run_id DESC
                LIMIT %(limit)s
                """,
                parameters,
            )
            rows = cursor.fetchall()
        page = rows[:HISTORY_PAGE_SIZE]
        return RunHistory(runs=page, next_before=page[-1].run_id if len(rows) > len(page) else None)
