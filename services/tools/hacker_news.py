import hashlib
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field

from services.evidence_contracts import HackerNewsStory, StoryId

from .github import github_project_key
from .text import clean_text


class PublicItem(BaseModel):
    id: StoryId
    type: Literal["story"]
    by: str = Field(min_length=1)
    title: str = Field(min_length=1)
    text: str | None = None
    url: str | None = None
    time: int = Field(ge=0, le=253402300799)
    deleted: bool = False
    dead: bool = False


def to_story(item: PublicItem) -> HackerNewsStory | None:
    if item.dead or item.deleted:
        return None
    title = clean_text(item.title, 300)
    if not title:
        return None
    author = hashlib.sha256(item.by.encode("utf-8")).hexdigest()
    return HackerNewsStory(
        id=item.id,
        title=title,
        text=clean_text(item.text or "", 1600),
        independence_key=f"hackernews:{author}",
        published_at=datetime.fromtimestamp(item.time, UTC),
        project_key=github_project_key(item.url),
    )
