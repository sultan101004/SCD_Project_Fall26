from typing import Annotated, Literal, get_args

from pydantic import AwareDatetime, Field, HttpUrl

from services.verdict.contracts import Contract, Evidence

StoryId = Annotated[int, Field(strict=True, gt=0)]
GitHubTopic = Literal[
    "tabletop", "study", "planning", "note-taking", "habit-tracker", "expense-tracker", "meal-planner",
    "language-learning", "flashcards", "fitness-tracker", "personal-finance", "task-manager", "scheduling",
    "accessibility", "chatbot", "code-review", "api-client", "static-site", "browser-extension",
    "home-automation", "inventory", "invoicing", "job-board", "recipes", "kanban",
]
GITHUB_TOPICS: tuple[GitHubTopic, ...] = get_args(GitHubTopic)
HackerNewsTheme = Literal[
    "developer-tools", "study", "project-management", "game-master", "note-taking", "accessibility", "education",
    "health", "personal-finance", "open-source", "ai-assistant", "scheduling", "students", "productivity",
    "automation", "small-business", "remote-work", "privacy", "data-visualization", "mobile-app", "marketplace",
    "community", "writing", "hardware", "climate",
]
HACKER_NEWS_THEMES: tuple[HackerNewsTheme, ...] = get_args(HackerNewsTheme)
ProductHuntTopic = Literal[
    "developer-tools", "productivity", "education", "artificial-intelligence", "open-source",
    "design-tools", "health-fitness", "fintech", "games", "saas",
]
PRODUCT_HUNT_TOPICS: tuple[ProductHuntTopic, ...] = (
    "developer-tools", "productivity", "education", "artificial-intelligence", "open-source",
    "design-tools", "health-fitness", "fintech", "games", "saas",
)


class HackerNewsStory(Contract):
    id: StoryId
    title: Annotated[str, Field(min_length=1, max_length=300)]
    text: Annotated[str, Field(max_length=1600)]
    independence_key: Annotated[str, Field(min_length=1)]
    published_at: AwareDatetime
    project_key: str | None = None


class GitHubRepository(Contract):
    id: StoryId
    title: Annotated[str, Field(min_length=1, max_length=300)]
    description: Annotated[str, Field(max_length=1600)]
    independence_key: Annotated[str, Field(min_length=1)]
    project_key: Annotated[str, Field(min_length=1)]
    url: HttpUrl
    published_at: AwareDatetime


class ProductHuntLaunch(Contract):
    id: StoryId
    title: Annotated[str, Field(min_length=1, max_length=300)]
    description: Annotated[str, Field(max_length=1600)]
    independence_key: Annotated[str, Field(min_length=1)]
    project_key: str | None = None
    url: HttpUrl
    published_at: AwareDatetime


class EvidenceCard(Evidence):
    title: Annotated[str, Field(min_length=1, max_length=300)]
    published_at: AwareDatetime
    collected_at: AwareDatetime
    project_key: str | None = None


class SearchQuery(Contract):
    query: Annotated[str, Field(min_length=1, max_length=2048)]
    limit: Annotated[int, Field(strict=True, ge=1, le=20)] = 8


class CollectionReport(Contract):
    saved: int
    total: int
