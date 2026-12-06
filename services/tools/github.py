import re
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import AwareDatetime, BaseModel, Field, HttpUrl

from services.evidence_contracts import GitHubRepository, GitHubTopic, StoryId

from .text import clean_text

GITHUB_API = "https://api.github.com"
GITHUB_API_VERSION = "2026-03-10"
REPOSITORIES_PER_PAGE = 100
MAX_PAGES = 5
TOPIC_QUERIES: dict[GitHubTopic, str] = {
    "tabletop": '"game master" tabletop in:name,description is:public fork:false archived:false',
    "study": '"study planner" in:name,description is:public fork:false archived:false',
    "planning": '"project planner" in:name,description is:public fork:false archived:false',
    "note-taking": '"note taking" in:name,description is:public fork:false archived:false',
    "habit-tracker": '"habit tracker" in:name,description is:public fork:false archived:false',
    "expense-tracker": '"expense tracker" in:name,description is:public fork:false archived:false',
    "meal-planner": '"meal planner" in:name,description is:public fork:false archived:false',
    "language-learning": '"language learning" in:name,description is:public fork:false archived:false',
    "flashcards": 'flashcards in:name,description is:public fork:false archived:false',
    "fitness-tracker": '"fitness tracker" in:name,description is:public fork:false archived:false',
    "personal-finance": '"personal finance" in:name,description is:public fork:false archived:false',
    "task-manager": '"task manager" in:name,description is:public fork:false archived:false',
    "scheduling": '"appointment scheduling" in:name,description is:public fork:false archived:false',
    "accessibility": 'accessibility checker in:name,description is:public fork:false archived:false',
    "chatbot": 'chatbot assistant in:name,description is:public fork:false archived:false',
    "code-review": '"code review" in:name,description is:public fork:false archived:false',
    "api-client": '"api client" in:name,description is:public fork:false archived:false',
    "static-site": '"static site generator" in:name,description is:public fork:false archived:false',
    "browser-extension": '"browser extension" in:name,description is:public fork:false archived:false',
    "home-automation": '"home automation" in:name,description is:public fork:false archived:false',
    "inventory": '"inventory management" in:name,description is:public fork:false archived:false',
    "invoicing": 'invoicing in:name,description is:public fork:false archived:false',
    "job-board": '"job board" in:name,description is:public fork:false archived:false',
    "recipes": '"recipe manager" in:name,description is:public fork:false archived:false',
    "kanban": 'kanban in:name,description is:public fork:false archived:false',
}
REPOSITORY_PATH = re.compile(r"[a-zA-Z0-9-]+/[a-zA-Z0-9_.-]+")


def github_project_key(url: str | None) -> str | None:
    if url is None:
        return None
    try:
        parsed = urlsplit(url)
        if parsed.hostname != "github.com" or parsed.scheme not in {"https", "http"}:
            return None
    except ValueError:
        return None
    path = parsed.path.strip("/").removesuffix(".git")
    if REPOSITORY_PATH.fullmatch(path) is None:
        return None
    return f"github.com/{path.lower()}"


class RepositoryOwner(BaseModel):
    id: StoryId


class RepositoryItem(BaseModel):
    id: StoryId
    full_name: Annotated[str, Field(max_length=300)]
    html_url: str
    description: str | None = None
    owner: RepositoryOwner
    created_at: AwareDatetime
    private: bool
    fork: bool
    archived: bool
    disabled: bool = False


class RepositorySearch(BaseModel):
    items: Annotated[list[RepositoryItem], Field(max_length=REPOSITORIES_PER_PAGE)]


def to_repository(item: RepositoryItem) -> GitHubRepository | None:
    if item.private or item.fork or item.archived or item.disabled:
        return None
    project_key = github_project_key(item.html_url)
    if project_key is None or project_key != f"github.com/{item.full_name.lower()}":
        return None
    return GitHubRepository(
        id=item.id,
        title=item.full_name,
        description=clean_text(item.description or "", 1600),
        independence_key=f"github:{item.owner.id}",
        project_key=project_key,
        url=HttpUrl(f"https://github.com/{item.full_name}"),
        published_at=item.created_at,
    )
