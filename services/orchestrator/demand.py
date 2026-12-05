import re
from itertools import combinations

from services.verdict.contracts import Dimension, DimensionScore, Evidence

RUBRIC_VERSION = "demand-pain@v1"
WORDS = re.compile(r"\b[^\W\d_]{3,}\b")
COMMON_WORDS = {
    "about", "after", "again", "also", "are", "been", "before", "being", "but", "can", "could", "does",
    "doing", "done", "each", "for", "from", "had", "has", "have", "how", "hours", "into", "just", "like",
    "more", "most", "need", "needs", "often", "only", "other", "our", "over", "people", "problem",
    "problems", "same", "some", "than", "that", "their", "them", "then", "there", "these", "they", "this",
    "those", "through", "time", "too", "use", "used", "using", "very", "want", "was", "well", "were",
    "what", "when", "where", "which", "while", "who", "will", "with", "would", "you", "your",
}
SENTENCES = re.compile(r"(?<=[.!?])\s+|[\n\r]+")
PAIN = re.compile(
    r"\b(?:i|we) (?:often |still |keep )?(?:"
    r"struggl(?:e|ed) (?:to|with)|(?:can't|cannot|couldn't) (?:find|access|finish|track|keep|reconcile)|"
    r"(?:waste|spent|spend) (?:hours|too much time)|"
    r"(?:have|had) (?:been )?locked out|(?:have|had) to (?:manually|redo|reenter)|"
    r"(?:lost|lose|miss|missed) (?:hours|a deadline|deadlines)"
    r")\b"
)
RECURRING = re.compile(r"\b(?:often|repeatedly|regularly|(?:each|every) (?:day|week|month|time|session))\b")


def score_demand_pain(problem: str, evidence: list[Evidence]) -> DimensionScore:
    problem_terms = set(WORDS.findall(problem.casefold())) - COMMON_WORDS
    groups: dict[tuple[str, str], dict[str, tuple[str, bool]]] = {}
    for item in evidence:
        if item.source != "hackernews" or not (item.title or "").casefold().startswith("ask hn:"):
            continue
        text = (item.quote or "").casefold().replace("’", "'")
        for sentence in SENTENCES.split(text):
            if not PAIN.search(sentence):
                continue
            recurring = RECURRING.search(sentence) is not None
            shared = problem_terms.intersection(WORDS.findall(sentence))
            for pair in combinations(sorted(shared), 2):
                reports = groups.setdefault(pair, {})
                previous = reports.get(item.independence_key)
                if previous is None or (recurring and not previous[1]):
                    reports[item.independence_key] = (item.evidence_id, recurring)

    if not groups:
        return DimensionScore(
            dimension=Dimension.DEMAND,
            score=None,
            confidence=0,
            evidence_ids=[],
            reason="The retrieved discussions did not contain a firsthand report matching this problem. "
                   "Look for people describing a difficulty or a costly workaround.",
            rubric_version=RUBRIC_VERSION,
            model="rules-based",
            features={"independent_reports": 0, "recurring_reports": 0},
        )

    terms, reports = max(
        groups.items(), key=lambda group: (len(group[1]), sum(recurring for _, recurring in group[1].values()))
    )
    count = len(reports)
    recurring_count = sum(recurring for _, recurring in reports.values())
    report_label = "report" if count == 1 else "reports"
    score = 5 if count >= 4 and recurring_count >= 2 else min(4, 1 + count)
    return DimensionScore(
        dimension=Dimension.DEMAND,
        score=score,
        confidence=min(0.75, round(0.20 + 0.15 * count, 2)),
        evidence_ids=[evidence_id for evidence_id, _ in reports.values()],
        reason=f"Found {count} independent firsthand {report_label} mentioning {terms[0]} and {terms[1]}. "
               f"{recurring_count} explicitly describe recurring pain.",
        rubric_version=RUBRIC_VERSION,
        model="rules-based",
        features={"independent_reports": count, "recurring_reports": recurring_count},
    )
