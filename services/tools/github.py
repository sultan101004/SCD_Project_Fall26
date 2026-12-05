import re
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import AwareDatetime, BaseModel, Field, HttpUrl

from services.evidence_contracts import GitHubRepository, GitHubTopic, StoryId

from .text import clean_text

GITHUB_API = "https://api.github.com"
GITHUB_API_VERSION = "2026-03-10"
REPOSITORIES_PER_TOPIC = 16
TOPIC_QUERIES: dict[GitHubTopic, str] = {
    "tabletop": '"game master" tabletop in:name,description is:public fork:false archived:false',
    "study": '"study planner" in:name,description is:public fork:false archived:false',
    "planning": '"project planner" in:name,description is:public fork:false archived:false',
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
    items: Annotated[list[RepositoryItem], Field(max_length=REPOSITORIES_PER_TOPIC)]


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
