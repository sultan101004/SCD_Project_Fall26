"""Small state and retry policies shared by the Discover orchestrator."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx

from services.discover_contracts import DiscoverStage

DISCOVER_STAGES = tuple(DiscoverStage)
TERMINAL_STAGES = frozenset({DiscoverStage.IDEATION, DiscoverStage.CRITIQUE, DiscoverStage.VALIDATION})


@dataclass
class DiscoverWorkflow:
    stage: DiscoverStage | None = None
    terminal: bool = False

    def advance(self, stage: DiscoverStage) -> None:
        position = -1 if self.stage is None else DISCOVER_STAGES.index(self.stage)
        if self.terminal or position + 1 == len(DISCOVER_STAGES) or DISCOVER_STAGES[position + 1] is not stage:
            raise ValueError(f"Invalid discovery transition from {self.stage!s} to {stage!s}.")
        self.stage = stage

    def complete(self) -> None:
        if self.terminal or self.stage not in TERMINAL_STAGES:
            raise ValueError("Discover has not reached a stage which can produce a response.")
        self.terminal = True


async def repeatable_post(
    client: httpx.AsyncClient, path: str, payload: dict[str, Any], on_retry: Callable[[], None],
) -> httpx.Response:
    """Retry one connection failure for an unmetered, read-only operation."""
    try:
        return await client.post(path, json=payload)
    except (httpx.ConnectError, httpx.ConnectTimeout):
        on_retry()
        return await client.post(path, json=payload)
