import asyncio
import logging
from collections.abc import Awaitable, Callable
from itertools import islice

import httpx

from services.orchestrator.features import round_half
from services.scoring_contracts import ModelJudgment, ScoredIdea, ScoreRequest
from services.validation_contracts import IdeaVersion
from services.verdict.contracts import DimensionScore, Evidence, VerdictRequest

logger = logging.getLogger(__name__)
AGREEMENT = 0.5
DISAGREEMENT = 1.5
MAX_EVIDENCE = 12
Judge = Callable[[ScoreRequest], Awaitable[ModelJudgment | None]]


def blend(baseline: DimensionScore, judgment: ModelJudgment, supplied: set[str]) -> DimensionScore:
    """Combine the rules score with the model's judgment. Code decides the number, never the model alone."""
    if baseline.score is None:
        return baseline
    cited = list(dict.fromkeys(judgment.evidence_ids))
    if not cited or not set(cited) <= supplied:
        return baseline
    gap = abs(judgment.score - baseline.score)
    if gap <= AGREEMENT:
        confidence = min(0.9, baseline.confidence + 0.1)
        note = f"Model judgment agrees ({judgment.score:g}). See the cited evidence."
    else:
        confidence = max(0.0, min(baseline.confidence, judgment.confidence) - (0.15 if gap > DISAGREEMENT else 0.0))
        note = f"Model judgment differs ({judgment.score:g} against {baseline.score:g} from rules). See the cited evidence."
    return baseline.model_copy(update={
        "score": round_half((baseline.score + judgment.score) / 2),
        "confidence": round(confidence, 2),
        "evidence_ids": [*baseline.evidence_ids, *(i for i in cited if i not in baseline.evidence_ids)],
        "reason": f"{baseline.reason} {note}",
        "rubric_version": f"{baseline.rubric_version}+assist",
        "model": f"{baseline.model}+{judgment.model}",
        "features": baseline.features | {"model_score": judgment.score, "rules_score": baseline.score},
    })


async def assist_scores(
    request: VerdictRequest, idea: IdeaVersion, evidence: list[Evidence], judge: Judge, *, max_calls: int = 6,
) -> VerdictRequest:
    scored_idea = ScoredIdea(
        title=idea.title, problem=idea.problem, target_users=idea.target_users, estimated_hours=idea.estimated_hours
    )
    supplied = {item.evidence_id for item in request.evidence}
    eligible = (
        score.dimension for score in request.scores if score.score is not None and score.model == "rules-based"
    )
    allowed = set(islice(eligible, max_calls))

    async def one(score: DimensionScore) -> DimensionScore:
        if score.dimension not in allowed:
            return score
        by_id = {item.evidence_id: item for item in evidence}
        # Show the model what the rules cited first, then the rest of the retrieved results.
        ordered = [by_id[i] for i in score.evidence_ids if i in by_id]
        ordered += [item for item in evidence if item.evidence_id not in score.evidence_ids]
        try:
            judgment = await judge(ScoreRequest(
                dimension=score.dimension, rubric_version=score.rubric_version, idea=scored_idea,
                evidence=ordered[:MAX_EVIDENCE], baseline=score,
            ))
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Model scoring failed for %s (%s)", score.dimension.value, type(exc).__name__)
            return score
        return blend(score, judgment, supplied) if judgment is not None else score

    return request.model_copy(update={"scores": list(await asyncio.gather(*(one(s) for s in request.scores)))})
