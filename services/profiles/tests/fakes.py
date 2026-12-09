from datetime import UTC, datetime
from uuid import UUID, uuid4

from services.auth_contracts import Account
from services.profiles.ideas import StaleIdeaVersion, prepare_edit
from services.profiles.runs import HISTORY_PAGE_SIZE
from services.validation_contracts import (
    ActiveRun,
    CompletedRun,
    IdeaDraft,
    IdeaEdit,
    IdeaVersion,
    RunHistory,
    RunSummary,
    TerminalRun,
    ValidationRun,
    WorkflowTrace,
)
from services.verdict.contracts import Profile


class MemoryProfileStore:
    def __init__(self) -> None:
        self.profiles: dict[str, Profile] = {}
        self.accounts: dict[str, tuple[Account, str]] = {}
        self.sessions: dict[str, UUID] = {}

    def migrate(self) -> None:
        pass

    def check_ready(self) -> None:
        pass

    def get(self, profile_key: str) -> Profile | None:
        return self.profiles.get(profile_key)

    def save(self, profile_key: str, profile: Profile) -> None:
        self.profiles[profile_key] = profile

    def create_account(self, account: Account, password_hash: str, token_hash: str) -> bool:
        if account.email in self.accounts:
            return False
        self.accounts[account.email] = (account, password_hash)
        self.start_session(account.account_id, token_hash)
        return True

    def find_login(self, email: str) -> tuple[Account, str] | None:
        return self.accounts.get(email)

    def start_session(self, account_id: UUID, token_hash: str) -> None:
        self.sessions[token_hash] = account_id

    def find_session(self, token_hash: str) -> Account | None:
        owner = self.sessions.get(token_hash)
        return next((account for account, _ in self.accounts.values() if account.account_id == owner), None)

    def end_session(self, token_hash: str) -> None:
        self.sessions.pop(token_hash, None)


class MemoryRunStore:
    def __init__(self) -> None:
        self.records: dict[tuple[UUID | None, UUID], tuple[datetime, ValidationRun]] = {}
        self.traces: dict[tuple[UUID, UUID], WorkflowTrace] = {}

    def start(self, owner_id: UUID | None, run: ActiveRun) -> bool:
        _, existing = self.records.setdefault((owner_id, run.run_id), (datetime.now(UTC), run))
        return existing == run

    def finish(self, owner_id: UUID | None, run: TerminalRun) -> bool:
        key = (owner_id, run.run_id)
        record = self.records.get(key)
        if record is None:
            return False
        started_at, current = record
        if current.status != "running":
            return current == run
        if current.profile != run.profile or current.idea != run.idea:
            return False
        self.records[key] = (started_at, run)
        return True

    def read(self, owner_id: UUID | None, run_id: UUID) -> ValidationRun | None:
        record = self.records.get((owner_id, run_id))
        return record[1] if record is not None else None

    def save_trace(self, owner_id: UUID, trace: WorkflowTrace) -> bool:
        run = self.read(owner_id, trace.run_id)
        if run is None or run.status == "running":
            return False
        return self.traces.setdefault((owner_id, trace.run_id), trace) == trace

    def read_trace(self, owner_id: UUID, run_id: UUID) -> WorkflowTrace | None:
        return self.traces.get((owner_id, run_id))

    def history(self, owner_id: UUID, before: UUID | None) -> RunHistory:
        records = [record for (owner, _), record in self.records.items() if owner == owner_id]
        records.sort(key=lambda record: (record[0], record[1].run_id), reverse=True)
        if before is not None:
            cursor = next((index for index, (_, run) in enumerate(records) if run.run_id == before), None)
            records = [] if cursor is None else records[cursor + 1:]
        entries = [
            RunSummary(
                run_id=run.run_id, started_at=started_at, profile=run.profile, status=run.status,
                idea=run.idea,
                verdict=run.verdict.verdict if isinstance(run, CompletedRun) else None,
                score=run.verdict.score if isinstance(run, CompletedRun) else None,
            )
            for started_at, run in records[:HISTORY_PAGE_SIZE]
        ]
        return RunHistory(runs=entries, next_before=entries[-1].run_id if len(records) > len(entries) else None)


class MemoryIdeaStore:
    def __init__(self) -> None:
        self.records: dict[tuple[UUID, UUID], list[IdeaVersion]] = {}

    def create(self, owner: UUID, draft: IdeaDraft) -> IdeaVersion:
        version = IdeaVersion(idea_id=uuid4(), version=1, created_at=datetime.now(UTC), **draft.model_dump())
        self.records[(owner, version.idea_id)] = [version]
        return version

    def edit(self, owner: UUID, idea_id: UUID, draft: IdeaEdit) -> IdeaVersion | None:
        versions = self.records.get((owner, idea_id))
        if versions is None:
            return None
        current = versions[0]
        draft, same_content = prepare_edit(draft, current)
        if same_content and current.version in (draft.expected_version, draft.expected_version + 1):
            return current
        if current.version != draft.expected_version:
            raise StaleIdeaVersion
        version = IdeaVersion(
            idea_id=idea_id, version=current.version + 1, created_at=datetime.now(UTC),
            **draft.model_dump(exclude={"expected_version"}),
        )
        versions.insert(0, version)
        return version

    def latest(self, owner: UUID) -> list[IdeaVersion]:
        return [versions[0] for (account, _), versions in self.records.items() if account == owner]

    def versions(self, owner: UUID, idea_id: UUID) -> list[IdeaVersion]:
        return self.records.get((owner, idea_id), [])

    def read(self, owner: UUID, idea_id: UUID, version: int) -> IdeaVersion | None:
        return next((item for item in self.versions(owner, idea_id) if item.version == version), None)
