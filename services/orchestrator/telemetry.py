"""Record workflow timing with one trace identifier per run."""

import json
from collections import OrderedDict, deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic
from typing import Any
from uuid import UUID


@dataclass
class Measure:
    calls: int = 0
    seconds: float = 0


class Telemetry:
    def __init__(self) -> None:
        self.measures: dict[tuple[str, str, str], Measure] = {}
        self._traces: OrderedDict[UUID, deque[dict[str, Any]]] = OrderedDict()
        self._listeners: dict[UUID, Callable[[dict[str, Any]], None]] = {}

    @contextmanager
    def observe(self, run_id: UUID, listener: Callable[[dict[str, Any]], None]) -> Iterator[None]:
        self._listeners[run_id] = listener
        try:
            yield
        finally:
            self._listeners.pop(run_id, None)

    def record(
        self, run_id: UUID, workflow: str, stage: str, outcome: str, *,
        duration_ms: float | None = None, details: dict[str, Any] | None = None,
    ) -> None:
        event: dict[str, Any] = {
            "run_id": str(run_id), "workflow": workflow, "stage": stage, "status": outcome,
            "time": datetime.now(UTC).isoformat(), "duration_ms": duration_ms,
        }
        if details is not None:
            event["details"] = details
        trace = self._traces.setdefault(run_id, deque(maxlen=128 if workflow == "discover" else 64))
        trace.append(event)
        self._traces.move_to_end(run_id)
        if len(self._traces) > 128:
            self._traces.popitem(last=False)
        print(json.dumps(event), flush=True)
        listener = self._listeners.get(run_id)
        if listener is not None:
            listener(event)

    def trace(self, run_id: UUID) -> list[dict[str, Any]]:
        return list(self._traces.get(run_id, ()))

    @contextmanager
    def step(self, run_id: UUID, workflow: str, stage: str) -> Iterator[None]:
        started = monotonic()
        outcome = "failed"
        self.record(run_id, workflow, stage, "started")
        try:
            yield
            outcome = "completed"
        finally:
            elapsed = monotonic() - started
            measure = self.measures.setdefault((workflow, stage, outcome), Measure())
            measure.calls += 1
            measure.seconds += elapsed
            self.record(run_id, workflow, stage, outcome, duration_ms=round(elapsed * 1000, 2))

    @contextmanager
    def tool(
        self, run_id: UUID, workflow: str, service: str, operation: str, *, dimension: str | None = None,
    ) -> Iterator[None]:
        started = monotonic()
        outcome = "failed"
        details = {"service": service, "operation": operation}
        if dimension is not None:
            details["dimension"] = dimension
        self.record(run_id, workflow, "tool_call", "started", details=details)
        try:
            yield
            outcome = "completed"
        finally:
            elapsed = round((monotonic() - started) * 1000, 2)
            self.record(run_id, workflow, "tool_call", outcome, duration_ms=elapsed, details=details)


    def prometheus(self) -> str:
        lines = [
            "# TYPE idea_workflow_steps_total counter",
            "# TYPE idea_workflow_step_seconds_total counter",
        ]
        for (workflow, stage, outcome), measure in sorted(self.measures.items()):
            labels = f'workflow="{workflow}",stage="{stage}",status="{outcome}"'
            lines.append(f"idea_workflow_steps_total{{{labels}}} {measure.calls}")
            lines.append(f"idea_workflow_step_seconds_total{{{labels}}} {measure.seconds:.6f}")
        return "\n".join(lines) + "\n"
