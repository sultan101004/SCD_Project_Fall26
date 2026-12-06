"""Record workflow timing with one trace identifier per run."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic
from uuid import UUID


@dataclass
class Measure:
    calls: int = 0
    seconds: float = 0


class Telemetry:
    def __init__(self) -> None:
        self.measures: dict[tuple[str, str, str], Measure] = {}

    @contextmanager
    def step(self, run_id: UUID, workflow: str, stage: str) -> Iterator[None]:
        started = monotonic()
        outcome = "failed"
        try:
            yield
            outcome = "completed"
        finally:
            elapsed = monotonic() - started
            measure = self.measures.setdefault((workflow, stage, outcome), Measure())
            measure.calls += 1
            measure.seconds += elapsed
            print(json.dumps({
                "run_id": str(run_id), "workflow": workflow, "stage": stage, "status": outcome,
                "time": datetime.now(UTC).isoformat(), "duration_ms": round(elapsed * 1000, 2),
            }), flush=True)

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
