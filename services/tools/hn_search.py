from typing import Annotated

from pydantic import BaseModel, Field

from services.evidence_contracts import HackerNewsTheme, StoryId

from .hacker_news import PublicItem

HN_SEARCH_API = "https://hn.algolia.com"
HITS_PER_PAGE = 100
MAX_PAGES = 10
THEME_QUERIES: dict[HackerNewsTheme, str] = {
    "developer-tools": "developer tools",
    "study": "study planner",
    "project-management": "project management",
    "game-master": "tabletop game master",
    "note-taking": "note taking",
    "accessibility": "accessibility",
    "education": "learn to code education",
    "health": "health tracking",
    "personal-finance": "personal finance budgeting",
    "open-source": "open source alternative",
    "ai-assistant": "ai assistant",
    "scheduling": "scheduling calendar",
    "students": "students university",
    "productivity": "productivity workflow",
    "automation": "automation",
    "small-business": "small business tool",
    "remote-work": "remote work",
    "privacy": "privacy",
    "data-visualization": "data visualization",
    "mobile-app": "mobile app",
    "marketplace": "marketplace",
    "community": "community platform",
    "writing": "writing tool",
    "hardware": "hardware project",
    "climate": "climate",
}


class SearchHit(BaseModel):
    objectID: str
    title: str | None = None
    story_text: str | None = None
    author: str | None = None
    created_at_i: int = Field(ge=0, le=253402300799)
    url: str | None = None


class SearchPage(BaseModel):
    hits: Annotated[list[SearchHit], Field(max_length=HITS_PER_PAGE)]


def to_item(hit: SearchHit) -> PublicItem | None:
    if not hit.objectID.isdecimal() or not hit.title or not hit.author:
        return None
    identifier: StoryId = int(hit.objectID)
    if identifier <= 0:
        return None
    return PublicItem(
        id=identifier, type="story", by=hit.author, title=hit.title, text=hit.story_text, url=hit.url,
        time=hit.created_at_i,
    )
