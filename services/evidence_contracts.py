from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, HttpUrl

from services.verdict.contracts import Contract, Evidence

StoryId = Annotated[int, Field(strict=True, gt=0)]
GitHubTopic = Literal["tabletop", "study", "planning"]
GITHUB_TOPICS: tuple[GitHubTopic, ...] = ("tabletop", "study", "planning")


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
