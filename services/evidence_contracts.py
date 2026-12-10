from typing import Annotated, Literal, Self, get_args

from pydantic import AwareDatetime, Field, HttpUrl, model_validator

from services.verdict.contracts import Confidence, Contract, Evidence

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
    strategy: Literal["hybrid", "keyword"] = "hybrid"
    sources: Annotated[list[Literal["github", "hackernews", "producthunt"]], Field(max_length=3)] = Field(
        default_factory=list,
    )
    published_after: AwareDatetime | None = None
    published_before: AwareDatetime | None = None
    niche: Annotated[str, Field(min_length=1, max_length=100)] | None = None

    @model_validator(mode="after")
    def check_date_range(self) -> Self:
        if (
            self.published_after is not None and self.published_before is not None
            and self.published_after >= self.published_before
        ):
            raise ValueError("published_after must precede published_before")
        return self


class CollectionReport(Contract):
    saved: int
    total: int


class RetrievalMeasures(Contract):
    recall_at_5: Confidence
    precision_at_5: Confidence
    hit_rate_at_5: Confidence
    mrr: Confidence


class RetrievalDriftReport(Contract):
    measured_at: AwareDatetime
    query_set_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    queries: Annotated[int, Field(ge=1, le=1000)]
    retrieval_strategies: Annotated[list[Literal["keyword", "hybrid", "unspecified"]], Field(min_length=1, max_length=3)]
    baseline: RetrievalMeasures
    current: RetrievalMeasures
    regressions: Annotated[list[Annotated[str, Field(max_length=120)]], Field(max_length=4)]
    queries_with_no_relevant_result: Annotated[list[Annotated[str, Field(max_length=60)]], Field(max_length=1000)]
