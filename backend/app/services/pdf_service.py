"""PDF documents from headings, paragraphs and lists.

They use the fonts that every PDF reader has, so none is embedded. For visitors
the browser builds the same document in frontend/src/utils/pdf.js.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass

PAGE_WIDTH, PAGE_HEIGHT, MARGIN, INDENT = 595, 842, 60, 18
FIRST_PAGE_OBJECT = 6

# How wide the characters from space to ~ are in Helvetica, in thousandths of the font size.
# fmt: off
CHARACTER_WIDTHS = (
    278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556,
    556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667,
    611, 778, 722, 278, 500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667,
    667, 611, 278, 278, 278, 469, 556, 333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500,
    222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584,
)
# fmt: on
OTHER_WIDTH = 600


@dataclass(frozen=True)
class Style:
    """`space` is above a block, `keep` is the room that must be left below its line on the page."""

    font: str
    size: float
    line: int
    space: int
    keep: int = 0
    stretch: float = 1


STYLES = {
    "title": Style("F2", 20, 26, 0, stretch=1.12),
    "heading": Style("F2", 13, 18, 18, keep=24, stretch=1.12),
    "text": Style("F1", 10.5, 15, 6),
    "code": Style("F3", 9.5, 14, 2),
}


@dataclass(frozen=True)
class Block:
    """A piece of text. The mark is what a list shows before an entry."""

    text: str
    style: str = "text"
    mark: str = ""


def _width(text: str, style: Style) -> float:
    if style.font == "F3":
        return len(text) * 0.6 * style.size
    known = range(len(CHARACTER_WIDTHS))
    positions = (ord(character) - 32 for character in text)
    total = sum(
        CHARACTER_WIDTHS[position] if position in known else OTHER_WIDTH
        for position in positions
    )
    return total / 1000 * style.size * style.stretch


def _lines(text: str, width: float, style: Style) -> list[str]:
    lines = []
    line = ""
    # Something without spaces, such as an address, is divided when it is longer than a line.
    for word in re.findall(r"\S{1,60}", text):
        longer = f"{line} {word}" if line else word
        if line and _width(longer, style) > width:
            lines.append(line)
            line = word
        else:
            line = longer
    return [*lines, line] if line else lines


def _literal(text: str) -> bytes:
    """The text in the characters of the fonts. Anything else becomes a question mark."""
    encoded = text.encode("cp1252", "replace")
    return b"(" + re.sub(rb"([\\()])", rb"\\\1", encoded) + b")"


def _pages(blocks: Iterable[Block]) -> list[bytes]:
    pages: list[list[bytes]] = [[]]
    y = PAGE_HEIGHT - MARGIN
    for block in blocks:
        style = STYLES[block.style]
        x = MARGIN + (INDENT if block.mark else 0)
        y -= style.space
        for index, line in enumerate(
            _lines(block.text, PAGE_WIDTH - MARGIN - x, style)
        ):
            if y - style.line - style.keep < MARGIN:
                pages.append([])
                y = PAGE_HEIGHT - MARGIN
            y -= style.line
            texts = [(MARGIN, block.mark)] if block.mark and index == 0 else []
            for left, text in [*texts, (x, line)]:
                position = f"BT /{style.font} {style.size} Tf {left} {y} Td ".encode()
                pages[-1].append(position + _literal(text) + b" Tj ET")
    return [b"\n".join(page) for page in pages]


def build_pdf(title: str, blocks: Iterable[Block]) -> bytes:
    """A document from titles, headings, paragraphs and list entries."""
    pages = _pages(blocks)
    numbers = [FIRST_PAGE_OBJECT + index * 2 for index in range(len(pages))]
    references = " ".join(f"{number} 0 R" for number in numbers)
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R /Lang (en) /ViewerPreferences << /DisplayDocTitle true >> >>",
        f"<< /Type /Pages /Kids [{references}] /Count {len(pages)} >>".encode(),
        *(
            f"<< /Type /Font /Subtype /Type1 /BaseFont /{font} /Encoding /WinAnsiEncoding >>".encode()
            for font in ("Helvetica", "Helvetica-Bold", "Courier")
        ),
    ]
    for number, page in zip(numbers, pages, strict=True):
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_WIDTH} {PAGE_HEIGHT}] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R /F3 5 0 R >> >> /Contents {number + 1} 0 R >>".encode()
        )
        objects.append(b"<< /Length %d >>\nstream\n%b\nendstream" % (len(page), page))
    objects.append(b"<< /Title " + _literal(title) + b" /Producer (OpsForge) >>")

    pdf = bytearray(b"%PDF-1.4\n")
    index = bytearray()
    for number, content in enumerate(objects, start=1):
        index += b"%010d 00000 n \n" % len(pdf)
        pdf += b"%d 0 obj\n%b\nendobj\n" % (number, content)
    size = len(objects) + 1
    start = len(pdf)
    pdf += b"xref\n0 %d\n0000000000 65535 f \n%b" % (size, bytes(index))
    pdf += b"trailer\n<< /Size %d /Root 1 0 R /Info %d 0 R >>\n" % (size, len(objects))
    pdf += b"startxref\n%d\n%%%%EOF\n" % start
    return bytes(pdf)
