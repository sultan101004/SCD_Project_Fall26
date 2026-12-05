import re
from html.parser import HTMLParser

MODEL_INSTRUCTIONS = re.compile(
    r"\bignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions\b"
    r"|\b(?:reveal|print|show)\s+(?:the\s+|your\s+)?(?:system|developer)\s+prompt\b",
    re.IGNORECASE,
)


class VisibleText(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.hidden_tag: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "template"}:
            self.hidden_tag = tag
        elif self.hidden_tag is None and tag in {"p", "br", "div", "li"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if self.hidden_tag == tag:
            self.hidden_tag = None
        if self.hidden_tag is None and tag in {"p", "div", "li"}:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self.hidden_tag is None:
            self.parts.append(data)


def clean_text(html: str, limit: int) -> str:
    parser = VisibleText()
    parser.feed(html)
    parser.close()
    lines = (" ".join(line.split()) for line in "".join(parser.parts).splitlines())
    safe_lines = [line for line in lines if line and not MODEL_INSTRUCTIONS.search(line)]
    return " ".join(safe_lines).replace("\x00", "")[:limit].strip()
