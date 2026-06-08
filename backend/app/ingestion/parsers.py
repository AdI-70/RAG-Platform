"""
Document parsers for all supported file types.
Extracts clean, structured text while preserving:
- Headings and section hierarchy
- Page numbers (PDF)
- Source offsets (character positions)
- Tables (as formatted text)

Supported: PDF, DOCX, Markdown, HTML, TXT, YAML/OpenAPI
"""

import hashlib
import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from app.core.logging import get_logger

logger = get_logger(__name__)


@dataclass
class ParsedSection:
    """A single section extracted from a document."""

    heading: Optional[str]  # section heading/title
    text: str  # section body text
    page_number: Optional[int]  # page number (PDF only)
    char_start: int  # character offset in full document text
    char_end: int
    level: int = 0  # heading level (0=body, 1=H1, 2=H2, etc.)


@dataclass
class ParsedDocument:
    """Result of parsing a document file."""

    title: str
    sections: List[ParsedSection]
    full_text: str
    file_type: str
    page_count: int = 0
    metadata: dict = field(default_factory=dict)
    parse_errors: List[str] = field(default_factory=list)

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(self.full_text.encode("utf-8")).hexdigest()

    @property
    def is_empty(self) -> bool:
        return not self.full_text.strip()


class BaseParser:
    """Abstract base parser."""

    def parse(self, content: bytes, filename: str) -> ParsedDocument:
        raise NotImplementedError

    @staticmethod
    def _normalize_whitespace(text: str) -> str:
        """Remove excessive blank lines and normalize spaces."""
        # Collapse 3+ consecutive blank lines into 2
        text = re.sub(r"\n{3,}", "\n\n", text)
        # Remove trailing whitespace on each line
        text = "\n".join(line.rstrip() for line in text.splitlines())
        return text.strip()

    @staticmethod
    def _remove_boilerplate(text: str) -> str:
        """Strip common boilerplate patterns."""
        patterns = [
            r"Copyright\s+©\s+\d{4}.*?\n",
            r"All rights reserved\.?\n",
            r"Page \d+ of \d+",
            r"^\s*\d+\s*$",  # lone page numbers
        ]
        for pattern in patterns:
            text = re.sub(pattern, "", text, flags=re.MULTILINE | re.IGNORECASE)
        return text


class PDFParser(BaseParser):
    """Parse PDF files using PyMuPDF (fitz)."""

    def parse(self, content: bytes, filename: str) -> ParsedDocument:
        try:
            import fitz  # PyMuPDF
        except ImportError:
            raise RuntimeError("PyMuPDF not installed. Run: pip install pymupdf")

        sections: List[ParsedSection] = []
        full_text_parts: List[str] = []
        char_offset = 0
        errors: List[str] = []

        try:
            doc = fitz.open(stream=content, filetype="pdf")
        except Exception as e:
            return ParsedDocument(
                title=Path(filename).stem,
                sections=[],
                full_text="",
                file_type="pdf",
                parse_errors=[f"Failed to open PDF: {e}"],
            )

        title = doc.metadata.get("title", "") or Path(filename).stem

        for page_num, page in enumerate(doc, start=1):
            try:
                # Extract text with layout preservation
                blocks = page.get_text(
                    "blocks"
                )  # list of (x0, y0, x1, y1, text, block_no, block_type)
                page_text_parts = []

                for block in blocks:
                    if block[6] == 0:  # text block (not image)
                        block_text = block[4].strip()
                        if block_text:
                            page_text_parts.append(block_text)

                page_text = "\n".join(page_text_parts)
                page_text = self._normalize_whitespace(page_text)
                page_text = self._remove_boilerplate(page_text)

                if not page_text:
                    continue

                page_start = char_offset
                full_text_parts.append(page_text)
                char_offset += len(page_text) + 1  # +1 for newline separator

                sections.append(
                    ParsedSection(
                        heading=None,
                        text=page_text,
                        page_number=page_num,
                        char_start=page_start,
                        char_end=char_offset,
                        level=0,
                    )
                )
            except Exception as e:
                errors.append(f"Page {page_num} extraction error: {e}")
                logger.warning("PDF page extraction error", page=page_num, error=str(e))

        doc.close()
        full_text = "\n".join(full_text_parts)

        return ParsedDocument(
            title=title,
            sections=sections,
            full_text=full_text,
            file_type="pdf",
            page_count=len(doc) if not doc.is_closed else page_num,
            metadata={
                "author": doc.metadata.get("author", ""),
                "subject": doc.metadata.get("subject", ""),
            },
            parse_errors=errors,
        )


class DOCXParser(BaseParser):
    """Parse DOCX files using python-docx, preserving heading structure."""

    def parse(self, content: bytes, filename: str) -> ParsedDocument:
        try:
            from docx import Document as DocxDocument
        except ImportError:
            raise RuntimeError(
                "python-docx not installed. Run: pip install python-docx"
            )

        sections: List[ParsedSection] = []
        full_text_parts: List[str] = []
        char_offset = 0
        current_heading: Optional[str] = None
        current_level: int = 0
        current_body: List[str] = []
        section_start = 0

        try:
            doc = DocxDocument(io.BytesIO(content))
        except Exception as e:
            return ParsedDocument(
                title=Path(filename).stem,
                sections=[],
                full_text="",
                file_type="docx",
                parse_errors=[f"Failed to open DOCX: {e}"],
            )

        def flush_section():
            nonlocal char_offset, section_start
            if current_body:
                body_text = "\n".join(current_body).strip()
                if body_text:
                    text = (
                        f"{'#' * max(current_level, 1)} {current_heading}\n{body_text}"
                        if current_heading
                        else body_text
                    )
                    text = self._normalize_whitespace(text)
                    end = char_offset + len(text)
                    sections.append(
                        ParsedSection(
                            heading=current_heading,
                            text=text,
                            page_number=None,
                            char_start=char_offset,
                            char_end=end,
                            level=current_level,
                        )
                    )
                    full_text_parts.append(text)
                    char_offset = end + 1

        title = Path(filename).stem
        for para in doc.paragraphs:
            style_name = para.style.name.lower()
            text = para.text.strip()
            if not text:
                continue

            if style_name.startswith("heading"):
                flush_section()
                # Extract heading level
                try:
                    level = int(style_name.split()[-1])
                except (ValueError, IndexError):
                    level = 1
                if level == 1 and not title:
                    title = text
                current_heading = text
                current_level = level
                current_body = []
                section_start = char_offset
            else:
                current_body.append(text)

        flush_section()  # flush last section

        full_text = "\n\n".join(full_text_parts)
        return ParsedDocument(
            title=title,
            sections=sections,
            full_text=full_text,
            file_type="docx",
            page_count=0,
        )


class MarkdownParser(BaseParser):
    """Parse Markdown files preserving heading structure."""

    # Regex for ATX headings (# H1, ## H2, etc.)
    _HEADING_RE = re.compile(r"^(#{1,6})\s+(.+)$", re.MULTILINE)

    def parse(self, content: bytes, filename: str) -> ParsedDocument:
        try:
            text = content.decode(self._detect_encoding(content))
        except (UnicodeDecodeError, LookupError):
            text = content.decode("utf-8", errors="replace")

        sections: List[ParsedSection] = []
        char_offset = 0

        # Split into sections by headings
        parts = self._HEADING_RE.split(text)
        # parts alternates: [pre-heading text, hashes, heading-text, body, hashes, ...]

        title = Path(filename).stem
        first_heading = True

        # Handle pre-heading content
        if parts and not parts[0].startswith("#"):
            pre = self._normalize_whitespace(parts[0])
            if pre:
                sections.append(
                    ParsedSection(
                        heading=None,
                        text=pre,
                        page_number=None,
                        char_start=0,
                        char_end=len(pre),
                        level=0,
                    )
                )
                char_offset = len(pre) + 1

        # Process heading groups (hashes, heading_text, body)
        i = 1
        while i + 2 <= len(parts):
            hashes = parts[i]
            heading_text = parts[i + 1].strip() if i + 1 < len(parts) else ""
            body = parts[i + 2].strip() if i + 2 < len(parts) else ""

            level = len(hashes)
            if first_heading and level == 1:
                title = heading_text
                first_heading = False

            section_text = (
                f"{'#' * level} {heading_text}\n\n{body}"
                if body
                else f"{'#' * level} {heading_text}"
            )
            section_text = self._normalize_whitespace(section_text)

            end = char_offset + len(section_text)
            sections.append(
                ParsedSection(
                    heading=heading_text,
                    text=section_text,
                    page_number=None,
                    char_start=char_offset,
                    char_end=end,
                    level=level,
                )
            )
            char_offset = end + 1
            i += 3

        full_text = self._normalize_whitespace(text)
        return ParsedDocument(
            title=title,
            sections=sections,
            full_text=full_text,
            file_type="md",
            page_count=0,
        )

    @staticmethod
    def _detect_encoding(content: bytes) -> str:
        try:
            import chardet

            result = chardet.detect(content[:4096])
            return result.get("encoding", "utf-8") or "utf-8"
        except ImportError:
            return "utf-8"


class HTMLParser(BaseParser):
    """Parse HTML files using BeautifulSoup, preserving heading hierarchy."""

    def parse(self, content: bytes, filename: str) -> ParsedDocument:
        try:
            from bs4 import BeautifulSoup
        except ImportError:
            raise RuntimeError("beautifulsoup4 not installed")

        try:
            encoding = self._detect_encoding(content)
            soup = BeautifulSoup(content, "lxml", from_encoding=encoding)
        except Exception:
            soup = BeautifulSoup(content, "html.parser")

        # Remove script, style, nav, footer tags
        for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
            tag.decompose()

        title_tag = soup.find("title")
        title = title_tag.get_text(strip=True) if title_tag else Path(filename).stem

        sections: List[ParsedSection] = []
        char_offset = 0

        # Collect all headings and their following content
        heading_tags = soup.find_all(re.compile(r"^h[1-6]$"))

        if not heading_tags:
            # No headings — treat whole body as one section
            body = soup.get_text(separator="\n")
            body = self._normalize_whitespace(body)
            sections.append(
                ParsedSection(
                    heading=None,
                    text=body,
                    page_number=None,
                    char_start=0,
                    char_end=len(body),
                    level=0,
                )
            )
            return ParsedDocument(
                title=title, sections=sections, full_text=body, file_type="html"
            )

        for htag in heading_tags:
            level = int(htag.name[1])
            heading_text = htag.get_text(strip=True)

            # Collect siblings until next heading
            body_parts = []
            for sibling in htag.find_next_siblings():
                if sibling.name and re.match(r"^h[1-6]$", sibling.name):
                    break
                body_parts.append(sibling.get_text(separator=" "))

            body = " ".join(body_parts)
            body = self._normalize_whitespace(body)
            section_text = (
                f"{'#' * level} {heading_text}\n\n{body}"
                if body
                else f"{'#' * level} {heading_text}"
            )
            section_text = self._normalize_whitespace(section_text)

            end = char_offset + len(section_text)
            sections.append(
                ParsedSection(
                    heading=heading_text,
                    text=section_text,
                    page_number=None,
                    char_start=char_offset,
                    char_end=end,
                    level=level,
                )
            )
            char_offset = end + 1

        full_text = "\n\n".join(s.text for s in sections)
        return ParsedDocument(
            title=title, sections=sections, full_text=full_text, file_type="html"
        )

    @staticmethod
    def _detect_encoding(content: bytes) -> str:
        try:
            import chardet

            result = chardet.detect(content[:4096])
            return result.get("encoding", "utf-8") or "utf-8"
        except ImportError:
            return "utf-8"


class TXTParser(BaseParser):
    """Parse plain text files."""

    def parse(self, content: bytes, filename: str) -> ParsedDocument:
        try:
            import chardet

            encoding = (
                chardet.detect(content[:4096]).get("encoding", "utf-8") or "utf-8"
            )
        except ImportError:
            encoding = "utf-8"

        text = content.decode(encoding, errors="replace")
        text = self._normalize_whitespace(text)
        text = self._remove_boilerplate(text)

        section = ParsedSection(
            heading=None,
            text=text,
            page_number=None,
            char_start=0,
            char_end=len(text),
            level=0,
        )
        return ParsedDocument(
            title=Path(filename).stem,
            sections=[section],
            full_text=text,
            file_type="txt",
        )


class YAMLParser(BaseParser):
    """Parse YAML/OpenAPI spec files into readable text."""

    def parse(self, content: bytes, filename: str) -> ParsedDocument:
        import yaml

        try:
            data = yaml.safe_load(content)
        except yaml.YAMLError as e:
            return ParsedDocument(
                title=Path(filename).stem,
                sections=[],
                full_text="",
                file_type="yaml",
                parse_errors=[f"YAML parse error: {e}"],
            )

        lines: List[str] = []
        title = Path(filename).stem

        # Handle OpenAPI spec
        if isinstance(data, dict):
            if "info" in data:
                info = data.get("info", {})
                title = info.get("title", title)
                lines.append(f"# {title}")
                if desc := info.get("description"):
                    lines.append(f"\n{desc}\n")
                if ver := info.get("version"):
                    lines.append(f"**Version:** {ver}\n")

            # Document paths/endpoints
            if "paths" in data:
                lines.append("## API Endpoints\n")
                for path, methods in data["paths"].items():
                    if isinstance(methods, dict):
                        for method, details in methods.items():
                            if isinstance(details, dict):
                                summary = details.get("summary", "")
                                desc = details.get("description", "")
                                lines.append(f"### {method.upper()} {path}")
                                if summary:
                                    lines.append(f"{summary}")
                                if desc:
                                    lines.append(f"{desc}")
                                lines.append("")

            # Document components/schemas
            if "components" in data and "schemas" in data.get("components", {}):
                lines.append("## Schemas\n")
                for schema_name, schema in data["components"]["schemas"].items():
                    desc = (
                        schema.get("description", "")
                        if isinstance(schema, dict)
                        else ""
                    )
                    lines.append(f"### {schema_name}")
                    if desc:
                        lines.append(desc)
                    lines.append("")

        full_text = "\n".join(lines)
        full_text = self._normalize_whitespace(full_text)
        section = ParsedSection(
            heading=None,
            text=full_text,
            page_number=None,
            char_start=0,
            char_end=len(full_text),
            level=0,
        )
        return ParsedDocument(
            title=title, sections=[section], full_text=full_text, file_type="yaml"
        )


# ── Parser factory ────────────────────────────────────────────────────────────
_PARSER_MAP = {
    "pdf": PDFParser,
    "docx": DOCXParser,
    "doc": DOCXParser,
    "md": MarkdownParser,
    "markdown": MarkdownParser,
    "html": HTMLParser,
    "htm": HTMLParser,
    "txt": TXTParser,
    "yaml": YAMLParser,
    "yml": YAMLParser,
}


def get_parser(file_type: str) -> BaseParser:
    """Get the appropriate parser for a given file extension."""
    parser_cls = _PARSER_MAP.get(file_type.lower().lstrip("."))
    if parser_cls is None:
        raise ValueError(
            f"Unsupported file type: {file_type}. Supported: {list(_PARSER_MAP)}"
        )
    return parser_cls()


def parse_document(content: bytes, filename: str, file_type: str) -> ParsedDocument:
    """
    Parse a document from raw bytes.
    Args:
        content: Raw file bytes
        filename: Original filename (used for title extraction)
        file_type: File extension without dot (e.g., 'pdf', 'md')
    Returns:
        ParsedDocument with sections, full text, and metadata
    """
    parser = get_parser(file_type)
    result = parser.parse(content, filename)

    if result.is_empty:
        logger.warning(
            "Document parsed to empty content", filename=filename, file_type=file_type
        )

    if result.parse_errors:
        logger.warning(
            "Document parsed with errors", filename=filename, errors=result.parse_errors
        )

    return result
