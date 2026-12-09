import hashlib
import re
from typing import Annotated
from urllib.parse import urlsplit
from xml.etree import ElementTree

from pydantic import AwareDatetime, BaseModel, Field, HttpUrl

from services.evidence_contracts import ProductHuntLaunch, ProductHuntTopic

from .github import github_project_key
from .text import clean_text

PRODUCT_HUNT_API = "https://api.producthunt.com"
PRODUCT_HUNT_FEED = "https://www.producthunt.com"
ATOM = "{http://www.w3.org/2005/Atom}"
ATOM_POST_ID = re.compile(r"tag:www\.producthunt\.com,2005:Post/([1-9][0-9]{0,9})")
FEED_PARAGRAPH = re.compile(r"<p>(.*?)</p>", re.DOTALL | re.IGNORECASE)
POSTS_PER_TOPIC = 20
POST_QUERY = """
query Posts($topic: String!, $first: Int!) {
  posts(topic: $topic, first: $first, order: VOTES) {
    edges { node { id name tagline description url website createdAt } }
  }
}
"""
TOPIC_SLUGS: dict[ProductHuntTopic, str] = {
    "developer-tools": "developer-tools",
    "productivity": "productivity",
    "education": "education",
    "artificial-intelligence": "artificial-intelligence",
    "open-source": "open-source",
    "design-tools": "design-tools",
    "health-fitness": "health-and-fitness",
    "fintech": "fintech",
    "games": "games",
    "saas": "saas",
}


def product_hunt_page(url: str) -> str | None:
    """Keep only the public product page, without tracking parameters."""
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    if parsed.scheme != "https" or parsed.hostname not in {"producthunt.com", "www.producthunt.com"}:
        return None
    return f"https://www.producthunt.com{parsed.path}"


class PostNode(BaseModel):
    # GraphQL sends ids as strings, so this model is not strict.
    id: Annotated[int, Field(gt=0)]
    name: Annotated[str, Field(min_length=1)]
    tagline: str = ""
    description: str | None = None
    url: str
    website: str | None = None
    createdAt: AwareDatetime


class PostEdge(BaseModel):
    node: PostNode


class PostConnection(BaseModel):
    edges: Annotated[list[PostEdge], Field(max_length=POSTS_PER_TOPIC)]


class PostsData(BaseModel):
    posts: PostConnection


class PostsResponse(BaseModel):
    data: PostsData


def to_launch(node: PostNode) -> ProductHuntLaunch | None:
    page = product_hunt_page(node.url)
    title = clean_text(f"{node.name}: {node.tagline}" if node.tagline else node.name, 300)
    if page is None or not title:
        return None
    text = clean_text(node.description or node.tagline, 1600)
    return ProductHuntLaunch(
        id=node.id,
        title=title,
        description=text,
        # Each launch is its own source, so one product listed in many topics counts once.
        independence_key=f"producthunt:{hashlib.sha256(str(node.id).encode()).hexdigest()[:16]}",
        project_key=github_project_key(node.website),
        url=HttpUrl(page),
        published_at=node.createdAt,
    )


def decode_launch_feed(payload: bytes) -> list[ProductHuntLaunch]:
    if len(payload) > 256_000:
        raise ValueError("Product Hunt feed is too large.")
    xml = payload.decode("utf-8")
    if "<!DOCTYPE" in xml or "<!ENTITY" in xml:
        raise ValueError("Product Hunt feed must not contain XML entities or a document type declaration.")
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError as exc:
        raise ValueError("Product Hunt feed is not valid Atom XML.") from exc
    if root.tag != f"{ATOM}feed":
        raise ValueError("Expected an Atom feed from Product Hunt.")
    launches = []
    for entry in root.findall(f"{ATOM}entry")[:50]:
        identifier = ATOM_POST_ID.fullmatch(entry.findtext(f"{ATOM}id", ""))
        link = entry.find(f"{ATOM}link[@rel='alternate']")
        if identifier is None or link is None:
            continue
        page = product_hunt_page(link.get("href", ""))
        if page is None or not urlsplit(page).path.startswith("/products/"):
            continue
        content = FEED_PARAGRAPH.search(entry.findtext(f"{ATOM}content", ""))
        try:
            node = PostNode.model_validate({
                "id": identifier[1], "name": entry.findtext(f"{ATOM}title", "").strip(),
                "description": content[1] if content else None, "url": page,
                "createdAt": entry.findtext(f"{ATOM}published", ""),
            })
        except ValueError:
            continue
        if (launch := to_launch(node)) is not None:
            launches.append(launch)
    return launches
