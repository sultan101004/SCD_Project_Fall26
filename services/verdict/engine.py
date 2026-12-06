from collections import Counter
from dataclasses import dataclass
from fractions import Fraction

from .contracts import (
    Dimension,
    DimensionScore,
    Gate,
    GateStatus,
    Rules,
    Scenario,
    Sensitivity,
    Stability,
    Thresholds,
    Verdict,
    VerdictCard,
    VerdictRequest,
    Versions,
    WhatIfChange,
    WhatIfResult,
)

Values = dict[Dimension, Fraction]
HALF = Fraction(1, 2)
TENTH = Fraction(1, 10)


@dataclass(frozen=True)
class Decision:
    verdict: Verdict
    reason: str
    score: Fraction | None = None
    confidence: Fraction | None = None
    next_step: str | None = None


def number(value: float) -> Fraction:
    # Use the decimal representation so threshold comparisons do not depend on float rounding.
    return Fraction(str(value))


def adjusted_scores(request: VerdictRequest) -> dict[Dimension, DimensionScore]:
    penalties = Counter(item.dimension for item in request.objections if item.supported)
    scores = {}
    for result in request.scores:
        if result.score is not None and penalties[result.dimension]:
            count = penalties[result.dimension]
            result = result.model_copy(
                update={
                    "score": float(max(Fraction(), number(result.score) - min(2, count) * HALF)),
                    "confidence": float(max(Fraction(), number(result.confidence) - count * TENTH)),
                }
            )
        scores[result.dimension] = result
    return scores


def check_gates(
    request: VerdictRequest, values: Values, sources: int, platforms: int
) -> tuple[dict[Gate, GateStatus], Decision | None]:
    gates = dict.fromkeys(Gate, GateStatus.NOT_CHECKED)
    facts = request.facts
    if sources < 3 or platforms < 2:
        gates[Gate.EVIDENCE] = GateStatus.FAIL
        source_label = "source" if sources == 1 else "sources"
        platform_label = "platform" if platforms == 1 else "platforms"
        return gates, Decision(
            Verdict.INSUFFICIENT,
            f"Found {sources} independent {source_label} on {platforms} {platform_label}. "
            "At least 3 independent sources on 2 platforms are required.",
            next_step="Gather corroborating evidence until both source requirements are met.",
        )
    gates[Gate.EVIDENCE] = GateStatus.PASS

    if facts.estimated_hours is None:
        return gates, Decision(
            Verdict.INSUFFICIENT,
            "A build effort estimate is missing.",
            next_step="Estimate the effort for the proposed scope in hours.",
        )
    if facts.estimated_hours > request.profile.available_hours:
        gates[Gate.FEASIBILITY] = GateStatus.FAIL
        gap = number(facts.estimated_hours) - number(request.profile.available_hours)
        unit = "hour" if gap == 1 else "hours"
        return gates, Decision(
            Verdict.NO_GO,
            f"Build effort exceeds available time by {float(gap):g} {unit}.",
            next_step=f"Reduce the estimated effort or free up at least {float(gap):g} {unit}.",
        )
    gates[Gate.FEASIBILITY] = GateStatus.PASS

    if facts.risk_blocker is not None:
        gates[Gate.RISK] = GateStatus.FAIL
        return gates, Decision(
            Verdict.NO_GO,
            f"Legal or safety blocker — {facts.risk_blocker}",
            next_step="Revise the idea to resolve the named blocker.",
        )
    if not facts.risk_assessed:
        return gates, Decision(
            Verdict.INSUFFICIENT,
            "The legal and safety assessment is still pending.",
            next_step="Assess the idea’s legal and safety risks.",
        )
    gates[Gate.RISK] = GateStatus.PASS

    if facts.duplicate_product is not None:
        differentiation = values.get(Dimension.DIFFERENTIATION)
        if differentiation is None:
            return gates, Decision(
                Verdict.INSUFFICIENT,
                f"Differentiation evidence is missing for the comparison with {facts.duplicate_product}.",
                next_step="Find evidence that compares the proposed core features and target users.",
            )
        if differentiation < 3:
            gates[Gate.DUPLICATE] = GateStatus.FAIL
            return gates, Decision(
                Verdict.NO_GO,
                f"{facts.duplicate_product} already offers the same core features to the same users.",
                next_step="Change the target users or demonstrate differentiation of at least 3 out of 5.",
            )
    if not facts.duplicate_assessed:
        return gates, Decision(
            Verdict.INSUFFICIENT,
            "The check for existing alternatives is still pending.",
            next_step="Compare the idea with existing products for the same users.",
        )
    gates[Gate.DUPLICATE] = GateStatus.PASS
    return gates, None


def weighted_decision(
    values: Values,
    weights: Values,
    confidence: Fraction,
    thresholds: Thresholds,
    duplicate_product: str | None,
) -> Decision:
    # Sensitivity can move differentiation across the duplicate gate even when the baseline passed.
    if duplicate_product is not None and values[Dimension.DIFFERENTIATION] < 3:
        return Decision(Verdict.NO_GO, f"{duplicate_product} already serves the same users with those features.")

    score = sum((weights[dimension] * values[dimension] for dimension in Dimension), Fraction()) / 5
    if confidence < number(thresholds.confidence):
        return Decision(
            Verdict.INSUFFICIENT,
            "Overall confidence is below the minimum. More corroborating evidence is needed.",
            score,
            confidence,
        )
    if score < number(thresholds.T_no):
        return Decision(Verdict.NO_GO, "Weighted score is below the minimum for PIVOT.", score, confidence)

    floor_breaches = [
        dimension
        for dimension in Dimension
        if dimension != Dimension.LEARNING and values[dimension] < number(thresholds.floor)
    ]
    if floor_breaches:
        weakest = min(floor_breaches, key=values.__getitem__)
        return Decision(Verdict.PIVOT, f"{weakest.value} is below the required floor.", score, confidence)
    if score < number(thresholds.T_go):
        weakest = min(Dimension, key=values.__getitem__)
        return Decision(
            Verdict.PIVOT,
            f"Weighted score is below the GO threshold. Weakest dimension: {weakest.value}.",
            score,
            confidence,
        )
    return Decision(Verdict.GO, "All gates, the score threshold, and dimension floors pass.", score, confidence)


def sensitivity(
    values: Values,
    weights: Values,
    confidence: Fraction,
    thresholds: Thresholds,
    duplicate_product: str | None,
    least_confident: Dimension,
    baseline: Verdict,
) -> Sensitivity:
    flips = []
    for dimension in Dimension:
        for multiplier in (Fraction(4, 5), Fraction(6, 5)):
            original = weights[dimension]
            varied = min(Fraction(100), original * multiplier)
            scale = (100 - varied) / (100 - original)
            redistributed = {key: weight * scale for key, weight in weights.items()}
            redistributed[dimension] = varied
            decision = weighted_decision(values, redistributed, confidence, thresholds, duplicate_product)
            if decision.verdict != baseline:
                flips.append(Scenario(
                    varied="weight", dimension=dimension, before=float(original),
                    after=float(varied), verdict=decision.verdict,
                ))

    original = values[least_confident]
    for delta in (-1, 1):
        varied = min(Fraction(5), max(Fraction(), original + delta))
        candidate = values | {least_confident: varied}
        decision = weighted_decision(candidate, weights, confidence, thresholds, duplicate_product)
        if decision.verdict != baseline:
            flips.append(Scenario(
                varied="score", dimension=least_confident, before=float(original),
                after=float(varied), verdict=decision.verdict,
            ))
    return Sensitivity(runs=2 * (len(Dimension) + 1), flips=flips)


def find_improvements(
    request: VerdictRequest,
    rules: Rules,
    values: Values,
    weights: Values,
    least_confident: Dimension,
    decision: Decision,
    current_stability: Stability,
) -> WhatIfResult:
    require_stable = decision.verdict == Verdict.GO
    result = WhatIfResult(current_verdict=decision.verdict, stable_go_required=require_stable, changes=[])
    if require_stable and current_stability == Stability.STABLE:
        return result
    confidence = decision.confidence
    if confidence is None or decision.verdict == Verdict.INSUFFICIENT:
        return result.model_copy(update={"next_step": decision.reason})

    candidates = []
    for dimension, original in values.items():
        # Compare half-point increases, including the last partial step up to the scale maximum.
        for step in range(1, 11):
            varied = min(Fraction(5), original + step * HALF)
            if varied > original:
                candidates.append((varied - original, dimension, varied))
            if varied == 5:
                break

    duplicate = request.facts.duplicate_product
    for _, dimension, varied in sorted(candidates):
        candidate = values | {dimension: varied}
        preview = weighted_decision(candidate, weights, confidence, rules.thresholds, duplicate)
        if preview.verdict != Verdict.GO or preview.score is None:
            continue
        checks = sensitivity(
            candidate, weights, confidence, rules.thresholds, duplicate, least_confident, preview.verdict
        )
        stability = Stability.BORDERLINE if checks.flips else Stability.STABLE
        if require_stable and stability != Stability.STABLE:
            continue
        new_score = float(varied)
        result.changes.append(WhatIfChange(
            change=f"Raise {dimension.value.replace('_', ' ')} to {new_score:g} with stronger evidence.",
            dimension=dimension,
            new_dimension_score=new_score,
            new_score=float(preview.score),
            new_verdict=preview.verdict,
            stability=stability,
        ))
        return result
    return result.model_copy(update={"next_step": "Several dimensions may need to improve together."})


def evaluate(request: VerdictRequest, rules: Rules) -> VerdictCard:
    scores = adjusted_scores(request)
    values = {
        dimension: number(value)
        for dimension in Dimension
        if (value := scores[dimension].score) is not None
    }
    weights = {dimension: Fraction(rules.weights[request.profile.goal][dimension]) for dimension in Dimension}
    sources = len({item.independence_key for item in request.evidence})
    platforms = len({item.source for item in request.evidence})
    gates, stopped = check_gates(request, values, sources, platforms)
    checks = Sensitivity()
    stability = None
    least_confident = min(Dimension, key=lambda dimension: scores[dimension].confidence)

    if stopped is not None:
        decision = stopped
    elif missing := [dimension.value for dimension in Dimension if dimension not in values]:
        decision = Decision(Verdict.INSUFFICIENT, "Missing supported scores for " + ", ".join(missing) + ".")
    else:
        mean = sum((number(score.confidence) for score in scores.values()), Fraction()) / len(Dimension)
        confidence = Fraction(7, 10) * mean + Fraction(3, 10) * min(Fraction(1), Fraction(sources, 5))
        duplicate = request.facts.duplicate_product
        decision = weighted_decision(values, weights, confidence, rules.thresholds, duplicate)
        if decision.verdict != Verdict.INSUFFICIENT:
            checks = sensitivity(
                values, weights, confidence, rules.thresholds, duplicate, least_confident, decision.verdict
            )
            stability = Stability.BORDERLINE if checks.flips else Stability.STABLE

    if stability is None:
        what_if = WhatIfResult(
            current_verdict=decision.verdict, stable_go_required=False,
            changes=[], next_step=decision.next_step or decision.reason,
        )
    else:
        what_if = find_improvements(request, rules, values, weights, least_confident, decision, stability)

    return VerdictCard(
        idea_id=request.idea_id,
        version=request.version,
        run_id=request.run_id,
        verdict=decision.verdict,
        reason=decision.reason,
        stability=stability,
        score=float(decision.score) if decision.score is not None else None,
        confidence=float(decision.confidence) if decision.confidence is not None else None,
        gates=gates,
        independent_sources=sources,
        platforms=platforms,
        weights=rules.weights[request.profile.goal],
        thresholds=rules.thresholds,
        scores=[scores[dimension] for dimension in Dimension],
        weakest_dimension=min(values, key=values.__getitem__) if len(values) == len(Dimension) else None,
        evidence=request.evidence,
        input_evidence=request.input_evidence,
        what_would_make_go=what_if,
        sensitivity=checks,
        versions=Versions(
            engine=rules.version, rubrics=request.rubric_set_version, profile_weights=rules.profile_weights_version
        ),
    )
