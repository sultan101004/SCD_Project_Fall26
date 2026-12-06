"""Assemble Report.pdf from the project report and checked-in evidence."""

from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from pypdf import PdfReader, PdfWriter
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
PDF_DIR = ROOT / "output" / "pdf"
EVIDENCE = ROOT / "docs" / "evidence"
BASE = PDF_DIR / "CS4032-Project-Report-Draft.pdf"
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
    source = PdfReader(BASE)
    sections = heading("TECHNICAL REFERENCE", "Architecture and boundaries")
    sections += [
        diagram(),
        paragraph("Figure 1. Discover and Validate share the gateway and deterministic Verdict Engine. "
                  "The collection workflow reaches public APIs through the tool service.", "caption"),
        paragraph("Persistence and cache scope", "heading"),
        paragraph("PostgreSQL stores account, idea, version and result records and the public evidence corpus. "
                  "Redis stores expiring search and verdict results. Ingesting evidence changes the search cache revision. "
                  "Verdict cache keys include the profile and active rules, and cached results preserve the new run ID."),
        paragraph("Network boundary", "heading"),
        paragraph("The test cluster restricts public access to the tool service. The hosted Groq pilot runs from the "
                  "local terminal. Figure 16 shows the tool service returning HTTP 200 while the gateway times out."),
        paragraph("Evidence references", "heading"),
        paragraph("The capture index in docs/submission-status.md links the repository evidence. The appendix "
                  "includes screenshots from the running app, GitHub, and live terminal sessions."),
        PageBreak(),
    ]
    sections += heading("SCREENSHOT EVIDENCE", "Profile and verdict")
    sections += figure("profile-and-verdict.png",
                       "Figure 2. A 120-hour Portfolio profile receives GO at 70.5, with all four gates passed.",
                       127 * mm)
    sections += figure("feasibility-challenge.png",
                       "Figure 3. The critic accepts the challenge to feasibility and lowers the score by 0.5.",
                       29 * mm)
    sections.append(PageBreak())

    sections += heading("SCREENSHOT EVIDENCE", "Discover on desktop and mobile")
    desktop = [screenshot("discover.png", 115 * mm, 120 * mm),
               paragraph("Figure 4. Discover ranks drafts and shows the supporting evidence.", "caption")]
    mobile = [screenshot("discover-mobile.png", 44 * mm, 120 * mm),
              paragraph("Figure 5. Discover fits a narrow mobile viewport.", "caption")]
    sections.append(Table([[desktop, mobile]], colWidths=(120 * mm, 50 * mm),
                          style=[("VALIGN", (0, 0), (-1, -1), "TOP")]))
    sections.append(PageBreak())

    sections += heading("SCREENSHOT EVIDENCE", "Review gates and what-if")
    sections += figure("insufficient-evidence.png",
                       "Figure 6. Validation pauses at the missing legal and safety assessment.")
    sections += figure("what-if-version-2.png",
                       "Figure 7. Applying the proposal created Version 2. The projected GO at 70 became "
                       "an actual PIVOT at 66 after the extra research time was added.")
    sections.append(PageBreak())

    sections += heading("SCREENSHOT AND RESULTS", "Operations and replay")
    sections += figure("operations.png",
                       "Figure 8. The Operations dashboard reports workflow stages, outcomes and latency.",
                       105 * mm)
    sections += figure("live-replay-terminal.png",
                       "Figure 9. Live validation, exact verdict replays, correlated trace events and the Redis cache check.",
                       95 * mm)
    sections.append(PageBreak())

    sections += heading("LIVE TERMINAL EVIDENCE", "Retrieval and drift")
    sections += figure("live-retrieval-terminal.png",
                       "Figure 10. The Compose evaluation ran 25 queries and the comparison passed the drift gate.",
                       182 * mm)
    sections.append(PageBreak())

    sections += heading("SCREENSHOT EVIDENCE", "Pull requests and required checks")
    sections += figure("pr1-merge-conflict.png",
                       "Figure 11. PR #1 initially had a merge conflict. Captured before the conflict was resolved.")
    sections += figure("github-pr2-merged.png",
                       "Figure 12. PR #2 integrated Discover, delivery and evaluation into main.")
    sections.append(PageBreak())

    sections += heading("SCREENSHOT EVIDENCE", "Failing and successful CI runs")
    sections += figure("github-actions-failure.png",
                       "Figure 13. Run 47651202871 failed because retrieval could not write its report "
                       "to the read-only temporary path.")
    sections += figure("github-actions-success.png",
                       "Figure 14. Run 47651659192 passed on revision 17272ee after the storage fix.")
    sections.append(PageBreak())

    sections += heading("LIVE TERMINAL EVIDENCE", "Kubernetes and protection")
    sections += figure("live-cluster-terminal.png",
                       "Figure 15. The live test cluster shows running pods, bound volumes, the failed rollout "
                       "image, the restored image, and the later commit-tagged release.",
                       111 * mm)
    sections += figure("live-network-terminal.png",
                       "Figure 16. GitHub reports the required checks on main. The tool service reaches "
                       "the public endpoint and the gateway times out.",
                       100 * mm)
    sections.append(PageBreak())
    sections += heading("SUBMISSION CHECKLIST", "Evidence still to collect")
    sections += [
        paragraph("The report includes the profile, Discover, verdict, challenge, what-if, insufficient-evidence, "
                  "Operations and GitHub screenshots. The live terminal screenshots show the cluster, "
                  "retrieval comparison, verdict replays and network check."),
        paragraph("Hosted scoring and fine-tuning", "heading"),
        paragraph("A working Groq key, at least 300 accepted training labels, 60 student-checked held-out labels, "
                  "a CUDA run and the base, tuned and hosted comparison are required. Include the measured failure "
                  "case and model-serving evidence after the evaluation."),
        paragraph("Calibration and platform", "heading"),
        paragraph("Collect independent verdict labels, compare the before and after confusion matrices, and add "
                  "Jenkins success and failure captures."),
        paragraph("Submission approval", "heading"),
        paragraph("Both students must confirm contributions and sign. Review the live checklist and then submit "
                  "the repository link, Report.pdf and the required records through GCR."),
    ]

    def footer(canvas, document) -> None:
        width, _ = A4
        canvas.setStrokeColor(PAPER)
        canvas.line(19 * mm, 15 * mm, width - 19 * mm, 15 * mm)
        canvas.setFont("ReportSans", 9)
        canvas.setFillColor(MUTED)
        canvas.drawString(19 * mm, 10 * mm, "CS4032  |  Idea Generator with Go / No-Go")
        canvas.drawRightString(width - 19 * mm, 10 * mm, f"Report  /  {len(source.pages) + document.page}")

    buffer = BytesIO()
    document = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=19 * mm, rightMargin=19 * mm,
                                 topMargin=19 * mm, bottomMargin=22 * mm)
    document.build(sections, onFirstPage=footer, onLaterPages=footer)
    buffer.seek(0)
    writer = PdfWriter()
    writer.append(source, "Project report")
    writer.append(buffer, "Evidence and remaining requirements")
    writer.add_metadata({"/Title": "CS4032 Project Report", "/Author": "SCD project team"})
    with (PDF_DIR / "Report.pdf").open("wb") as output:
        writer.write(output)


if __name__ == "__main__":
    main()
