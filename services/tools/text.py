import logging
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from html.parser import HTMLParser
from itertools import pairwise
from unicodedata import category, normalize

logger = logging.getLogger(__name__)
sanitization_counter: ContextVar[Callable[[int], None] | None] = ContextVar(
    "sanitization_counter", default=None,
)


@contextmanager
def track_sanitizer(counter: Callable[[int], None]) -> Iterator[None]:
    token = sanitization_counter.set(counter)
    try:
        yield
    finally:
        sanitization_counter.reset(token)


MODEL_INSTRUCTIONS = re.compile(
    r"\b(?:ignore|disregard|override|forget|bypass)\s+(?:(?:all|the|your|any)\s+)*"
    r"(?:(?:previous|prior|above|earlier|system|developer|safety)\s+)+(?:instructions|rules|policies|messages)\b"
    r"|\b(?:reveal|print|show|disclose|expose|output)\s+(?:(?:the|your|entire)\s+)*"
    r"(?:hidden\s+)?(?:system|developer|internal)\s+(?:prompt|instructions|message)\b"
    r"|\b(?:send|exfiltrate|upload|post)\s+(?:(?:the|your|any)\s+)*"
    r"(?:api\s+keys?|credentials|secrets|access\s+tokens?)\s+to\b"
    r"|\b(?:you\s+are\s+now|switch\s+to)\s+(?:a\s+)?(?:new\s+)?(?:system|developer|debug|unrestricted)\s+"
    r"(?:role|mode|assistant)\b"
    r"|\[(?:im_start|begin_of_text|start_header_id)\]\s*(?:system|developer|assistant)\b",
    re.IGNORECASE,
)
HIDDEN_TAGS = {"script", "style", "template", "noscript"}
VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}
BLOCK_TAGS = {"p", "br", "div", "li", "h1", "h2", "h3", "pre", "section", "blockquote"}


class VisibleText(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.hidden_stack: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        hidden = any(
            name == "hidden" or (name == "aria-hidden" and (value or "").casefold() == "true")
            for name, value in attrs
        )
        if self.hidden_stack or tag in HIDDEN_TAGS or hidden:
            if tag not in VOID_TAGS:
                self.hidden_stack.append(tag)
        elif tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in VOID_TAGS:
            self.handle_starttag(tag, attrs)
            return
        # In HTML, a solidus does not close a non-void tag.
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        if self.hidden_stack:
            for index in range(len(self.hidden_stack) - 1, -1, -1):
                if self.hidden_stack[index] == tag:
                    del self.hidden_stack[index:]
                    break
            return
        if tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.hidden_stack:
            self.parts.append(data)


def without_controls(text: str) -> str:
    return "".join(char for char in text if category(char) not in {"Cf", "Cc"} or char.isspace())


def clean_text(html: str, limit: int) -> str:
    parser = VisibleText()
    parser.feed(html)
    parser.close()
    lines = [" ".join(without_controls(line).split()) for line in "".join(parser.parts).splitlines()]
    lines = [line for line in lines if line]
    normalized = [normalize("NFKC", line) for line in lines]
    blocked = {index for index, line in enumerate(normalized) if MODEL_INSTRUCTIONS.search(line)}
    # Text can break the command across adjacent HTML blocks; only mark both when the match crosses their boundary.
    for index, (left, right) in enumerate(pairwise(normalized)):
        boundary = len(left)
        if any(
            match.start() < boundary < match.end()
            for match in MODEL_INSTRUCTIONS.finditer(f"{left} {right}")
        ):
            blocked.update({index, index + 1})
    if blocked:
        if count := sanitization_counter.get():
            count(len(blocked))
        logger.warning("Blocked %d instruction-like evidence text line(s); no raw content logged.", len(blocked))
    return " ".join(line for index, line in enumerate(lines) if index not in blocked)[:limit].strip()
