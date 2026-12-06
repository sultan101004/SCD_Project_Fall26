import math
import os
import struct
from collections.abc import Iterable

import httpx
from pydantic import BaseModel

from services.evidence_contracts import EvidenceCard

DEFAULT_MODEL = "nomic-embed-text:latest"


class EmbeddingResponse(BaseModel):
    embeddings: list[list[float]]


class Embeddings:
    def __init__(self, url: str, model: str = DEFAULT_MODEL) -> None:
        self.url = url
        self.model = model

    def embed(self, inputs: list[str], timeout: float) -> list[bytes]:
        with httpx.Client(base_url=self.url, timeout=httpx.Timeout(timeout, connect=0.75), trust_env=False) as client:
            response = client.post("/api/embed", json={
                "model": self.model, "input": inputs, "keep_alive": "90s",
            }).raise_for_status()
        vectors = EmbeddingResponse.model_validate_json(response.content).embeddings
        if len(vectors) != len(inputs) or not vectors or len({len(vector) for vector in vectors}) != 1:
            raise ValueError("Embedding response does not match the requested batch.")
        encoded = []
        for vector in vectors:
            norm = math.hypot(*vector)
            if not math.isfinite(norm) or norm <= 0:
                raise ValueError("Embedding returned a zero or non-finite vector.")
            encoded.append(struct.pack(f"<{len(vector)}f", *(value / norm for value in vector)))
        return encoded


def embeddings_from_environment() -> Embeddings | None:
    url = os.environ.get("EMBEDDING_URL")
    return Embeddings(url, os.environ.get("EMBEDDING_MODEL") or DEFAULT_MODEL) if url else None


def document_text(card: EvidenceCard) -> str:
    return f"search_document: {card.title}\n{card.quote or ''}"


def semantic_order(query: bytes, rows: Iterable[tuple[str, bytes]], limit: int) -> list[str]:
    layout = struct.Struct(f"<{len(query) // 4}f")
    query_values = layout.unpack(query)
    ranked = [
        (sum(a * b for a, b in zip(query_values, layout.unpack(vector), strict=True)), card_id)
        for card_id, vector in rows if len(vector) == len(query)
    ]
    ranked.sort(key=lambda row: (-row[0], row[1]))
    return [card_id for _, card_id in ranked[:limit]]


def rerank(keyword: list[EvidenceCard], semantic: list[EvidenceCard], limit: int) -> list[EvidenceCard]:
    scores: dict[str, float] = {}
    cards = {}
    for ranking, weight in ((keyword, 2), (semantic, 1)):
        for rank, card in enumerate(ranking, 1):
            cards[card.card_id] = card
            scores[card.card_id] = scores.get(card.card_id, 0.0) + weight / (60 + rank)
    projects = set()
    ranked = []
    for card_id in sorted(scores, key=lambda identifier: (-scores[identifier], identifier)):
        card = cards[card_id]
        project = card.project_key or card.card_id
        if project in projects:
            continue
        projects.add(project)
        ranked.append(card)
    result = ranked[:limit]
    if len(result) > 1 and len({card.source for card in result}) == 1:
        alternative = next((card for card in ranked[limit:] if card.source != result[0].source), None)
        if alternative is not None:
            result[-1] = alternative
    return result
