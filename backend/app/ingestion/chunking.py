"""Turn a Zoho help page into clean sections, then into search chunks."""

import re
from dataclasses import dataclass, field

from bs4 import BeautifulSoup, NavigableString, Tag

CONTENT_SELECTOR = ".resource-content-wrap"
INDIA_EDITION_CLASS = "edition-in"
MIN_CONTENT_CHARS = 200

# Starting values, to be tuned against retrieval results.
MAX_TOKENS = 450
OVERLAP_TOKENS = 60

REMOVED_TAGS = ("script", "style", "noscript", "nav", "button", "form", "iframe", "svg", "img", "video")
REMOVED_SELECTORS = (
    ".table-of-contents",
    ".rating-section",
    ".llm-popover",
    # "Available Plans" boxes and edition labels: plan facts come only from
    # the verified plan_features table, never from search.
    ".zfc-help-additional-data",
    ".header-label-badge",
    # "Ask Zia" chat pop-up, found in 51 pages' chunks on 2026-11-07.
    ".center-popup-wizard-backdrop",
    '[style*="display:none"]',
    '[style*="display: none"]',
)
HEADINGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4}
INLINE_TAGS = {
    "a", "abbr", "b", "code", "em", "i", "kbd", "mark", "small", "span", "strong", "sub", "sup", "u",
}


class ContentError(Exception):
    """The page does not look like an India help page; never index it."""


@dataclass
class Block:
    text: str
    is_table: bool = False


@dataclass
class Section:
    headings: tuple[str, ...]
    blocks: list[Block] = field(default_factory=list)


@dataclass
class CleanPage:
    title: str
    sections: list[Section]

    @property
    def text(self) -> str:
        return "\n".join(
            "\n".join((*section.headings, *(block.text for block in section.blocks)))
            for section in self.sections
        )


@dataclass
class Chunk:
    heading_path: str
    content: str
    token_count: int


def estimate_tokens(text: str) -> int:
    """Rough count (about 4 characters per token), enough to size chunks."""
    return max(1, round(len(text) / 4))


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


class _Walker:
    def __init__(self) -> None:
        self.stack: list[tuple[int, str]] = []
        self.sections: list[Section] = [Section(())]
        self.inline: list[str] = []

    def add_block(self, block: Block) -> None:
        self.sections[-1].blocks.append(block)

    def flush(self) -> None:
        text = _squash(" ".join(self.inline))
        self.inline = []
        if text:
            self.add_block(Block(text))

    def heading(self, level: int, text: str) -> None:
        self.flush()
        self.stack = [item for item in self.stack if item[0] < level] + [(level, text)]
        self.sections.append(Section(tuple(name for _, name in self.stack)))

    def walk(self, node: Tag) -> None:
        for child in node.children:
            if type(child) is NavigableString:
                self.inline.append(str(child))
            elif not isinstance(child, Tag):
                continue
            elif child.name in HEADINGS:
                text = _squash(child.get_text(" "))
                if text:
                    self.heading(HEADINGS[child.name], text)
            elif child.name == "table":
                self.flush()
                if table := _table_text(child):
                    self.add_block(Block(table, is_table=True))
            elif child.name in ("ul", "ol"):
                self.flush()
                for item in child.find_all("li", recursive=False):
                    if text := _squash(item.get_text(" ")):
                        self.add_block(Block(f"- {text}"))
            elif child.name in INLINE_TAGS:
                self.inline.append(child.get_text(" "))
            else:
                self.flush()
                self.walk(child)
                self.flush()


def _table_text(table: Tag) -> str:
    rows = []
    for row in table.find_all("tr"):
        cells = [_squash(cell.get_text(" ")) for cell in row.find_all(["th", "td"])]
        if any(cells):
            rows.append("| " + " | ".join(cells) + " |")
    if len(rows) > 1:
        columns = rows[0].count(" | ") + 1
        rows.insert(1, "|" + " --- |" * columns)
    return "\n".join(rows)


def clean_html(html: str) -> CleanPage:
    soup = BeautifulSoup(html, "lxml")
    body = soup.find("body")
    if body is None or INDIA_EDITION_CLASS not in (body.get("class") or []):
        raise ContentError("page is not marked as the India edition")

    root = soup.select_one(CONTENT_SELECTOR)
    if root is None:
        raise ContentError(f"content block {CONTENT_SELECTOR} not found")

    for element in root.find_all(REMOVED_TAGS):
        element.decompose()
    for selector in REMOVED_SELECTORS:
        for element in root.select(selector):
            element.decompose()

    walker = _Walker()
    walker.walk(root)
    walker.flush()

    title_tag = root.find("h1") or soup.find("h1")
    title = _squash(title_tag.get_text(" ")) if title_tag else ""
    sections = [section for section in walker.sections if section.blocks]
    page = CleanPage(title, sections)
    if not title or len(page.text) < MIN_CONTENT_CHARS:
        raise ContentError("page has too little content")
    return page


def _split_text(text: str, limit: int) -> list[str]:
    sentences = re.split(r"(?<=[.!?])\s+", text)
    parts: list[str] = []
    current = ""
    for sentence in sentences:
        while estimate_tokens(sentence) > limit:
            cut = limit * 4
            sentence, rest = sentence[:cut], sentence[cut:]
            parts.extend(filter(None, (current, sentence)))
            current, sentence = "", rest
        joined = f"{current} {sentence}".strip()
        if current and estimate_tokens(joined) > limit:
            parts.append(current)
            current = sentence
        else:
            current = joined
    return parts + ([current] if current else [])


def _split_table(text: str, limit: int) -> list[str]:
    """Split only at row boundaries, repeating the header in every part."""
    lines = text.split("\n")
    header, rows = lines[:2], lines[2:]
    parts: list[str] = []
    current: list[str] = []
    for row in rows:
        if current and estimate_tokens("\n".join(header + current + [row])) > limit:
            parts.append("\n".join(header + current))
            current = []
        current.append(row)
    return parts + (["\n".join(header + current)] if current else [])


def _pieces(blocks: list[Block], limit: int) -> list[tuple[str, bool]]:
    pieces: list[tuple[str, bool]] = []
    for block in blocks:
        if estimate_tokens(block.text) <= limit:
            pieces.append((block.text, block.is_table))
        elif block.is_table:
            pieces.extend((part, True) for part in _split_table(block.text, limit))
        else:
            pieces.extend((part, False) for part in _split_text(block.text, limit))
    return pieces


def chunk_page(page: CleanPage) -> list[Chunk]:
    chunks: list[Chunk] = []

    for section in page.sections:
        path = " > ".join(section.headings) or page.title
        # Every chunk repeats the heading path, so reserve room for it.
        limit = max(100, MAX_TOKENS - estimate_tokens(path) - 1)

        def emit(pieces: list[str]) -> None:
            # The heading path is part of the content so keyword search can match it.
            content = "\n\n".join([path, *pieces])
            chunks.append(Chunk(path, content, estimate_tokens(content)))

        pending: list[tuple[str, bool]] = []
        for text, is_table in _pieces(section.blocks, limit):
            size = estimate_tokens("\n\n".join([path, *(item[0] for item in pending), text]))
            if pending and size > MAX_TOKENS:
                emit([item[0] for item in pending])
                tail_text, tail_is_table = pending[-1]
                fits = estimate_tokens(f"{tail_text}\n\n{text}") <= limit
                keep_tail = not tail_is_table and estimate_tokens(tail_text) <= OVERLAP_TOKENS and fits
                pending = [(tail_text, False)] if keep_tail else []
            pending.append((text, is_table))
        if pending:
            emit([item[0] for item in pending])

    return chunks
