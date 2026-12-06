from collections.abc import Callable
from typing import Protocol
from uuid import UUID, uuid4

from psycopg import Connection, Cursor
from psycopg.rows import class_row
from psycopg.types.json import Jsonb

from services.validation_contracts import IdeaDraft, IdeaEdit, IdeaVersion


class StaleIdeaVersion(Exception):
    pass


class IdeaStore(Protocol):
    def create(self, owner: UUID, draft: IdeaDraft) -> IdeaVersion: ...
    def edit(self, owner: UUID, idea_id: UUID, draft: IdeaEdit) -> IdeaVersion | None: ...
    def latest(self, owner: UUID) -> list[IdeaVersion]: ...
    def versions(self, owner: UUID, idea_id: UUID) -> list[IdeaVersion]: ...
    def read(self, owner: UUID, idea_id: UUID, version: int) -> IdeaVersion | None: ...


def insert_version(cursor: Cursor[IdeaVersion], idea_id: UUID, version: int, draft: IdeaDraft) -> IdeaVersion:
    cursor.execute(
        """
        INSERT INTO idea_versions (
            idea_id, version, title, problem, target_users, build_tasks, risk_review, alternative_review, whatif
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING idea_id, version, title, problem, target_users, build_tasks, risk_review, alternative_review,
                  whatif, created_at
        """,
        (
            idea_id, version, draft.title, draft.problem, draft.target_users,
            Jsonb([task.model_dump(mode="json") for task in draft.build_tasks]),
            Jsonb(draft.risk_review.model_dump(mode="json")) if draft.risk_review is not None else None,
            Jsonb(draft.alternative_review.model_dump(mode="json")) if draft.alternative_review is not None else None,
            Jsonb(draft.whatif.model_dump(mode="json")) if draft.whatif is not None else None,
        ),
    )
    result = cursor.fetchone()
    if result is None:
        raise RuntimeError("Idea version insert did not return the saved version.")
    return result


def prepare_edit(draft: IdeaEdit, current: IdeaVersion) -> tuple[IdeaEdit, bool]:
    if "build_tasks" not in draft.model_fields_set:
        draft = draft.model_copy(update={"build_tasks": current.build_tasks})
    same_scope = (current.title, current.problem, current.target_users, current.build_tasks) == (
        draft.title, draft.problem, draft.target_users, draft.build_tasks
    )
    if same_scope and "risk_review" not in draft.model_fields_set:
        draft = draft.model_copy(update={"risk_review": current.risk_review})
    if same_scope and "alternative_review" not in draft.model_fields_set:
        draft = draft.model_copy(update={"alternative_review": current.alternative_review})
    same_reviews = (
        current.risk_review == draft.risk_review
        and current.alternative_review == draft.alternative_review
        and current.whatif == draft.whatif
    )
    return draft, same_scope and same_reviews


class IdeaRepository:
    def __init__(self, connect: Callable[[], Connection[tuple[object, ...]]]) -> None:
        self.connect = connect

    def create(self, owner: UUID, draft: IdeaDraft) -> IdeaVersion:
        idea_id = uuid4()
        with self.connect() as connection, connection.cursor(row_factory=class_row(IdeaVersion)) as cursor:
            connection.execute(
                "INSERT INTO student_ideas (idea_id, account_id) VALUES (%s, %s)",
                (idea_id, owner),
            )
            return insert_version(cursor, idea_id, 1, draft)

    def edit(self, owner: UUID, idea_id: UUID, draft: IdeaEdit) -> IdeaVersion | None:
        with self.connect() as connection, connection.cursor(row_factory=class_row(IdeaVersion)) as cursor:
            locked = connection.execute(
                "SELECT idea_id FROM student_ideas WHERE idea_id = %s AND account_id = %s FOR UPDATE",
                (idea_id, owner),
            ).fetchone()
            if locked is None:
                return None
            cursor.execute(
                """
                SELECT idea_id, version, title, problem, target_users, build_tasks,
                       risk_review, alternative_review, whatif, created_at
                FROM idea_versions WHERE idea_id = %s ORDER BY version DESC LIMIT 1
                """,
                (idea_id,),
            )
            current = cursor.fetchone()
            if current is None:
                raise RuntimeError("A saved idea has no first version.")
            draft, same_content = prepare_edit(draft, current)
            if same_content and current.version in (draft.expected_version, draft.expected_version + 1):
                return current
            if current.version != draft.expected_version:
                raise StaleIdeaVersion
            return insert_version(cursor, idea_id, current.version + 1, draft)

    def latest(self, owner: UUID) -> list[IdeaVersion]:
        with self.connect() as connection, connection.cursor(row_factory=class_row(IdeaVersion)) as cursor:
            cursor.execute(
                """
                SELECT recent.idea_id, recent.version, recent.title, recent.problem,
                       recent.target_users, recent.build_tasks, recent.risk_review,
                       recent.alternative_review, recent.whatif, recent.created_at
                FROM student_ideas AS ideas
                CROSS JOIN LATERAL (
                    SELECT idea_id, version, title, problem, target_users, build_tasks,
                           risk_review, alternative_review, whatif, created_at
                    FROM idea_versions WHERE idea_id = ideas.idea_id ORDER BY version DESC LIMIT 1
                ) AS recent
                WHERE ideas.account_id = %s ORDER BY recent.created_at DESC, recent.idea_id DESC
                """,
                (owner,),
            )
            return cursor.fetchall()

    def versions(self, owner: UUID, idea_id: UUID) -> list[IdeaVersion]:
        with self.connect() as connection, connection.cursor(row_factory=class_row(IdeaVersion)) as cursor:
            cursor.execute(
                """
                SELECT idea_id, version, title, problem, target_users, build_tasks,
                       risk_review, alternative_review, whatif, created_at
                FROM idea_versions JOIN student_ideas USING (idea_id)
                WHERE idea_id = %s AND account_id = %s ORDER BY version DESC
                """,
                (idea_id, owner),
            )
            return cursor.fetchall()

    def read(self, owner: UUID, idea_id: UUID, version: int) -> IdeaVersion | None:
        with self.connect() as connection, connection.cursor(row_factory=class_row(IdeaVersion)) as cursor:
            cursor.execute(
                """
                SELECT idea_id, version, title, problem, target_users, build_tasks,
                       risk_review, alternative_review, whatif, created_at
                FROM idea_versions JOIN student_ideas USING (idea_id)
                WHERE idea_id = %s AND account_id = %s AND version = %s
                """,
                (idea_id, owner, version),
            )
            return cursor.fetchone()
