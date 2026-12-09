"""Build the project report from recorded measurements and original screenshots."""

import json
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab import rl_config
from reportlab.graphics.shapes import Drawing, Line, Polygon, Rect, String
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Image,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
)

ROOT = Path(__file__).resolve().parents[1]
rl_config.useA85 = 0
REPORT = ROOT / "output" / "pdf" / "Report.pdf"
EVIDENCE = ROOT / "docs" / "evidence"
RESULTS = ROOT / "eval" / "results"
GREEN = HexColor("#14644D")
INK = HexColor("#172F27")
MUTED = HexColor("#51665E")
PAPER = HexColor("#E8F3ED")
FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")
pdfmetrics.registerFont(TTFont("ReportSans", FONT_DIR / "DejaVuSans.ttf"))
pdfmetrics.registerFont(TTFont("ReportBold", FONT_DIR / "DejaVuSans-Bold.ttf"))
STYLES = {
    "label": ParagraphStyle("label", fontName="ReportBold", fontSize=10, leading=13, textColor=GREEN),
    "title": ParagraphStyle("title", fontName="ReportBold", fontSize=27, leading=32, textColor=INK, spaceAfter=13),
    "heading": ParagraphStyle("heading", fontName="ReportBold", fontSize=13, leading=17, textColor=GREEN,
                              spaceBefore=10, spaceAfter=5),
    "body": ParagraphStyle("body", fontName="ReportSans", fontSize=11, leading=15, textColor=INK, spaceAfter=8),
    "caption": ParagraphStyle("caption", fontName="ReportSans", fontSize=9.5, leading=12.5, textColor=MUTED,
                              spaceBefore=6, spaceAfter=9),
}


def paragraph(text: str, style: str = "body") -> Paragraph:
    return Paragraph(escape(text), STYLES[style])


def heading(label: str, title: str) -> list:
    return [paragraph(label, "label"), Spacer(1, 8), paragraph(title, "title")]


def screenshot(name: str, max_width: float = 169 * mm, max_height: float = 99 * mm) -> Image:
    path = EVIDENCE / name
    width, height = ImageReader(str(path)).getSize()
    scale = min(max_width / width, max_height / height)
    return Image(str(path), width * scale, height * scale, hAlign="CENTER")


def figure(name: str, caption: str, max_height: float = 99 * mm) -> list:
    return [screenshot(name, max_height=max_height), paragraph(caption, "caption")]


def diagram() -> Drawing:
    paths = [
        ("Discover", ["Browser + Gateway", "Orchestrator", "Niches + evidence", "Ideation + critic", "Verdict Engine"]),
        ("Validate", ["Browser + Gateway", "Orchestrator", "Profile + search", "Rubric scorers", "Verdict Engine"]),
        ("Collection", ["Scheduled scout", "Tool service", "Public APIs", "Evidence store", "PostgreSQL"]),
    ]
    drawing = Drawing(480, 182)
    for index, (label, steps) in enumerate(paths):
        y = 144 - index * 58
        drawing.add(String(0, y + 27, label, fontName="ReportBold", fontSize=11, fillColor=GREEN))
        for step, name in enumerate(steps):
            x = step * 97
            drawing.add(Rect(x, y, 88, 21, rx=4, ry=4, fillColor=PAPER, strokeColor=None))
            drawing.add(String(x + 44, y + 7, name, textAnchor="middle",
                               fontName="ReportSans", fontSize=8.3, fillColor=INK))
            if step + 1 < len(steps):
                drawing.add(Line(x + 89, y + 10, x + 96, y + 10, strokeColor=GREEN))
                drawing.add(Polygon([x + 92, y + 13, x + 96, y + 10, x + 92, y + 7],
                                    fillColor=GREEN, strokeColor=None))
    return drawing


def main() -> None:
    keyword = json.loads((RESULTS / "retrieval-keyword.json").read_text(encoding="utf-8"))
    hybrid = json.loads((RESULTS / "retrieval-hybrid.json").read_text(encoding="utf-8"))
    nightly = json.loads((RESULTS / "retrieval-jenkins.json").read_text(encoding="utf-8"))
    snapshot, expanded = nightly["idea-completion"], nightly["idea-validator"]
    product_hunt = json.loads((RESULTS / "product-hunt-live.json").read_text(encoding="utf-8"))
    synthetic = json.loads((RESULTS / "synthetic-validation.json").read_text(encoding="utf-8"))
    release = json.loads((RESULTS / "jenkins-credentialed-release.json").read_text(encoding="utf-8"))
    sections = heading("CS4032 SOFTWARE CONSTRUCTION AND DEVELOPMENT", "Idea Generator with Go / No-Go")
    sections += [
        paragraph("Semester project report · 10 December 2026", "caption"),
        paragraph("Purpose", "heading"),
        paragraph("Discover ranks student project proposals using public evidence, the chosen goal and available "
                  "hours. Validate evaluates a student's own idea and shows its citations and verdict. Students "
                  "can challenge a score, apply a suggested change as a new version, or compare completed runs."),
        paragraph("Implementation", "heading"),
        paragraph("The browser supports accounts, saved profiles, idea versions and run history. Discover streams "
                  "tool events, runs bounded debate, and compares demo requirements against published alternatives. "
                  "Extra local lookups require approval. Its SFML tile editor "
                  "proposal includes press, drag and release as the tile placement interaction."),
        paragraph("The gateway starts workflows through the orchestrator. PostgreSQL persists accounts, ideas, "
                  "runs and evidence. Redis caches search and verdict computation. A scheduled scout collects "
                  "public evidence through the tool service. The Operations view reports process-level stage "
                  "counts and mean latency. Orchestrator logs carry run IDs for correlation."),
        paragraph("Repository and records", "heading"),
        Paragraph('<link href="https://github.com/sultan101004/SCD_Project_Fall26" color="#14644D">'
                  'GitHub repository</link> · The source tree includes the evidence index, recorded results, '
                  'design decisions, AI usage and contribution draft.', STYLES["body"]),
    ]
    sections += figure("synthetic-validation-fixtures.png",
                       "Terminal capture. Synthetic export and calibration checks ran with zero human reviews.",
                       62 * mm)
    sections.append(PageBreak())
    sections += heading("VERDICT EVALUATION", "Rules, worked example and replay")
    sections += [
        paragraph("The deterministic engine checks evidence, time feasibility, legal and safety review, and "
                  "existing alternatives. Runs that pass the gates proceed to a weighted score across demand, "
                  "competition, differentiation, feasibility, risk and learning. The six model rubrics provide "
                  "versioned anchors and worked examples."),
        paragraph("Portfolio worked example", "heading"),
        paragraph("The six weights are 15, 15, 15, 25, 10 and 20. The worked example scores are 3.5, 2.0, 3.0, "
                  "4.0, 3.5 and 4.5. At 120 available hours, all gates pass and the weighted score is 70.5. "
                  "The GO threshold is 70, the NO-GO cutoff is 50, and the minimum dimension score is 1.5."),
        paragraph("Reducing the feasibility weight to 20 and rebalancing the other weights gives about 69.9. "
                  "Increasing competition to 3.0 under the original weights gives 73.5. At 60 available hours, "
                  "the 90-hour estimate fails the time gate and produces NO-GO."),
        paragraph("Live Kubernetes requests separately triggered all four hard gates. Duplicate, risk and "
                  "feasibility failures returned NO-GO. Insufficient independent evidence returned "
                  "INSUFFICIENT EVIDENCE and reported the source counts. These probes used synthetic test inputs."),
        paragraph("Saved validation inputs", "heading"),
        paragraph("A live Compose replay matched both worked examples. A saved original-idea run also "
                  "regenerated the upstream scores from the recorded idea and eight retrieved evidence cards and "
                  "reproduced the exact verdict. Accepted hosted judgments, when present, are retained as replay inputs."),
        paragraph("Hosted approval and calibration", "heading"),
        paragraph("Hosted scoring requires per-run approval and follows an operator-configured cap of up to six "
                  "calls. The displayed dollar estimate is an optional configured amount. The calibration CLI "
                  "generates confusion matrices and counts false GO predictions when supplied with an independently "
                  "reviewed verdict holdout. Student calibration results are pending."),
        paragraph("Synthetic workflow check", "heading"),
        paragraph(f"The synthetic exercise exported {synthetic['training_fixture_labels']} fixture labels and ran "
                  f"{synthetic['automated_fixture_checks']} automated schema, citation and rubric checks. "
                  f"On {synthetic['holdout_cases']} fictional verdicts, the baseline matched "
                  f"{synthetic['holdout']['baseline']['matches']} and the selected trial matched "
                  f"{synthetic['holdout']['selected']['matches']}. Production thresholds were retained."),
    ]
    sections.append(PageBreak())
    sections += heading("EVIDENCE AND DELIVERY", "Retrieval and platform verification")
    sections += [
        paragraph("The snapshot contains 1,606 public evidence cards. GitHub and Hacker News contribute 800 each. "
                  "Six Product Hunt cards were curated from public launch pages. "
                  f"Live collection added {product_hunt['unique_live_cards']} cards from Product Hunt's official "
                  "public Atom feed. The Kubernetes repeat kept the Product Hunt count at "
                  f"{product_hunt['kubernetes_rehearsal']['product_hunt_cards_after_both_runs']}."),
        paragraph("Keyword and hybrid retrieval", "heading"),
        paragraph(f"Both runs used the same {hybrid['queries']} queries and the full snapshot. Hybrid retrieval "
                  "combines PostgreSQL keyword ranks with local Ollama embedding ranks and promotes a second "
                  "platform when the returned results would otherwise all share one platform."),
        paragraph(f"Keyword and hybrid precision@5 were {keyword['precision_at_5']:.1%} and "
                  f"{hybrid['precision_at_5']:.1%}. Recall@5 was {keyword['recall_at_5']:.2%} and "
                  f"{hybrid['recall_at_5']:.2%}. Hit rate@5 was {hybrid['hit_rate_at_5']:.0%} for both, and "
                  f"mean reciprocal rank rose from {keyword['mrr']:.2f} to {hybrid['mrr']:.2f}. Mean source "
                  f"counts were {keyword['mean_sources_in_results']:.2f} and {hybrid['mean_sources_in_results']:.2f}. "
                  "The drift gate passed. Relevance judgments await student review."),
        paragraph("CI and the test cluster", "heading"),
        paragraph("GitHub Actions checks code, builds, browser and API smoke tests, retrieval, image scans and "
                  "Kubernetes manifests. The Minikube test used Kubernetes 1.32 with Calico and persistent volumes. "
                  "The tool service reached GitHub while the gateway egress probe timed out. An unavailable image "
                  "failed to roll out, and Kubernetes restored the Verdict Engine with one replica remaining healthy."),
        paragraph("A local Jenkins controller ran the gateway checks and exercised the nightly retrieval stage "
                  f"against two Kubernetes namespaces. The {snapshot['observed_card_count']:,}-card snapshot passed "
                  f"at {snapshot['metrics']['precision_at_5']:.0%} precision@5. The expanded "
                  f"{expanded['observed_card_count']:,}-card corpus reached "
                  f"{expanded['metrics']['precision_at_5']:.1%} against the original labels, triggering the drift gate. "
                  f"A credentialed rehearsal pushed and pulled {len(release['published_image_repositories'])} images "
                  "through a local registry and deployed them to Minikube."),
    ]
    sections += figure("live-product-hunt.png",
                       "Terminal capture. The live scout jobs raised the Product Hunt count from 6 to 56 without duplicates.",
                       58 * mm)
    sections.append(PageBreak())
    sections += heading("SCORER HANDOFF", "Training and evaluation status")
    sections += [
        paragraph("The queues contain 384 draft scoring requests from 64 training ideas and 72 requests from "
                  "12 separate held-out ideas. The live Groq Free CLI pilot saved a GPT-OSS 120B judgment "
                  "for demand and pain with a valid evidence citation. The committed queues contain the "
                  "unlabelled requests."),
        paragraph("Training and review workflow", "heading"),
        paragraph("The labeler checkpoints accepted judgments. The student review CLI shows each rubric, evidence "
                  "and draft score, validates corrections, and records an acceptance or edit under the reviewer's name. "
                  "The export requires at least 300 valid training labels and 60 student-reviewed holdout labels."),
        paragraph("The Colab notebook checks CUDA and runs one training step before full training. The Qwen2.5 1.5B "
                  "trainer uses LoRA rank 8, learning rate 0.0002, two epochs and gradient accumulation over "
                  "eight examples. It exports the adapter, merged weights and settings. Precision is selected "
                  "from GPU support."),
        paragraph("Remaining model evidence", "heading"),
        paragraph("Collect the hosted labels, run the student review, and train on CUDA. Compare the base, "
                  "tuned and hosted models on the same holdout for score agreement, valid citations and responses, "
                  "latency and reported cost. The GPU run, serving demonstration and measured failure case remain pending."),
    ]
    sections += figure("groq-free-first-label.png",
                       "Terminal capture. Groq accepted the Free workspace key and saved the first valid label.",
                       98 * mm)
    sections += [
        PageBreak(),
    ]
    sections += heading("ARCHITECTURE", "Service boundaries and deployment")
    sections += [
        diagram(),
        paragraph("Figure 1. Discover, Validate and collection use distinct service paths.", "caption"),
        paragraph("The two PostgreSQL databases persist user records and public evidence on separate volumes. "
                  "Redis keys include the active rules and profile for verdicts and the corpus revision for search. "
                  "Only the gateway accepts user traffic. Calico isolates service traffic and routes external "
                  "collection through Tools."),
        paragraph("The test-cluster sample showed app pods using 34 to 58 MiB. The gateway HPA reported "
                  "40% CPU utilization against a 75% target. Captures of the rollout, rollback and network checks "
                  "are reproduced on page 9."),
    ]
    sections += figure("jenkins-credentialed-release.png",
                       "Terminal capture. Jenkins verified the credentialed local release in the rehearsal namespace.",
                       70 * mm)
    sections.append(PageBreak())
    sections += heading("APP EVIDENCE", "Discover and the verdict")
    sections += figure("profile-and-verdict.png",
                       "Figure 2. The 120-hour Portfolio profile receives GO at 70.5 with all four gates passed.",
                       114 * mm)
    sections += figure("kubernetes-discover-approval.png",
                       "Figure 3. Discover ranks drafts and waits for approval before deeper retrieval.", 92 * mm)
    sections.append(PageBreak())

    sections += heading("APP EVIDENCE", "Challenge, evidence and what-if")
    sections += figure("feasibility-challenge.png",
                       "Figure 4. The accepted feasibility challenge lowers the score by 0.5.", 35 * mm)
    sections += figure("insufficient-evidence.png", "Figure 5. Validate identifies the missing legal and safety assessment.",
                       72 * mm)
    sections += figure("what-if-version-2.png",
                       "Figure 6. Version 2 records PIVOT at 66 after adding the proposed research time.", 85 * mm)
    sections.append(PageBreak())

    sections += heading("OPERATIONS EVIDENCE", "Retrieval, replay and dashboard")
    sections += figure("live-hybrid-and-replay.png",
                       "Figure 7. Both search strategies ran on the same snapshot and the saved validation replay matched.",
                       86 * mm)
    sections += figure("kubernetes-operations.png",
                       "Figure 8. Kubernetes workflow operations show stage times and corpus coverage.", 80 * mm)
    sections += figure("kubernetes-run-trace.png",
                       "Figure 9. A signed-in validation opened its run trace in the browser.", 30 * mm)
    sections += [
        PageBreak(),
    ]

    sections += heading("PLATFORM EVIDENCE", "Rollout, network and pull requests")
    sections += figure("live-cluster-terminal.png",
                       "Figure 10. Kubernetes pods, bound volumes, failed rollout and restored image.", 75 * mm)
    sections += figure("live-network-terminal.png",
                       "Figure 11. Required checks and a successful Tool egress probe while the gateway timed out.",
                       69 * mm)
    before = [screenshot("pr1-merge-conflict.png", 81 * mm, 48 * mm),
              paragraph("Figure 12. PR #1 had a merge conflict.", "caption")]
    after = [screenshot("github-pr2-merged.png", 81 * mm, 48 * mm),
             paragraph("Figure 13. PR #2 merged after checks.", "caption")]
    sections.append(Table([[before, after]], colWidths=(85 * mm, 85 * mm),
                          style=[("VALIGN", (0, 0), (-1, -1), "TOP")]))
    sections.append(PageBreak())

    sections += heading("DELIVERY EVIDENCE", "GitHub Actions and Jenkins")
    github_failure = [screenshot("github-actions-failure.png", 81 * mm, 52 * mm),
                      paragraph("Figure 14. GitHub Actions failed on the read-only report path.", "caption")]
    github_success = [screenshot("github-actions-success.png", 81 * mm, 52 * mm),
                      paragraph("Figure 15. The corrected GitHub Actions run passed.", "caption")]
    jenkins_failure = [screenshot("jenkins-nightly-failure.png", 81 * mm, 90 * mm),
                       paragraph("Figure 16. Jenkins build #2 failed the drift gate on the expanded corpus.", "caption")]
    jenkins_success = [screenshot("jenkins-nightly-success.png", 81 * mm, 90 * mm),
                       paragraph("Figure 17. Jenkins build #3 passed retrieval on the snapshot corpus.", "caption")]
    sections.append(Table([[github_failure, github_success], [jenkins_failure, jenkins_success]],
                          colWidths=(85 * mm, 85 * mm), style=[("VALIGN", (0, 0), (-1, -1), "TOP")]))
    sections += [
        paragraph("These builds started the scheduled retrieval stage manually. The local credentialed release is on "
                  "page 5. GHCR publishing and the automatic timer remain unverified.", "caption"),
    ]

    def footer(canvas, document) -> None:
        width, _ = A4
        canvas.setStrokeColor(PAPER)
        canvas.line(19 * mm, 15 * mm, width - 19 * mm, 15 * mm)
        canvas.setFont("ReportSans", 9)
        canvas.setFillColor(MUTED)
        canvas.drawString(19 * mm, 10 * mm, "CS4032  |  Idea Generator with Go / No-Go")
        canvas.drawRightString(width - 19 * mm, 10 * mm, f"Report  /  {document.page}")

    document = SimpleDocTemplate(str(REPORT), pagesize=A4, leftMargin=19 * mm, rightMargin=19 * mm,
                                 topMargin=19 * mm, bottomMargin=22 * mm, title="CS4032 Project Report",
                                 author="SCD project team")
    document.build(sections, onFirstPage=footer, onLaterPages=footer)


if __name__ == "__main__":
    main()
