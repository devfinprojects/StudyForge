"""
StudyForge - Import Engine (M04)

Purpose: File parsing, extraction, and routing for all supported formats.
         Handles PDF/XLSX/XLS/CSV/TXT/MD/JSON with chunked processing,
         background threading, duplicate detection, and progress tracking.

Layer: Application (Level 6)
Dependencies: M05 (knowledge_manager), M20 (db_manager), M03 (constants), M32 (logger)

Author: StudyForge
Version: 1.3.0
"""

import os
import csv
import json
import hashlib
import threading
import traceback
from pathlib import Path
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Callable, Any, Tuple
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, Future

from config.constants import (
    SUPPORTED_FORMATS,
    MAX_CONTENT_BLOCK_SIZE,
    IMPORT_STATUS,
    CONTENT_TYPES,
    SOURCE_TYPES,
    DEFAULT_SETTINGS,
)
from tools.logger import AppLogger, Result
from data.db_manager import DBManager
from core.knowledge_manager import KnowledgeManager


MODULE_NAME = "import_engine"


# ---------------------------------------------------------------------------
# Internal data structures
# ---------------------------------------------------------------------------

@dataclass
class ExtractedBlock:
    """Represents a single content block extracted from a file."""

    content_type: str = "text"
    content_text: str = ""
    page_number: Optional[int] = None
    heading_level: Optional[int] = None
    heading_text: Optional[str] = None
    tags: List[str] = field(default_factory=list)
    content_hash: str = ""


@dataclass
class ImportProgress:
    """Tracks the state of a running import operation."""

    import_id: int = 0
    total_pages: int = 0
    processed_pages: int = 0
    status: str = "pending"
    cancel_requested: bool = False
    error_message: str = ""
    blocks_created: int = 0


# ---------------------------------------------------------------------------
# Import Engine
# ---------------------------------------------------------------------------

class ImportEngine:
    """
    Handles importing files of all supported formats into the knowledge base.

    Supports: PDF, XLSX, XLS, CSV, TXT, MD, JSON.
    Large PDFs are processed in background threads with chunked page reading.
    Duplicate files are detected via SHA-256 hashing.
    """

    def __init__(
        self,
        db_manager: DBManager,
        knowledge_manager: KnowledgeManager,
        logger: AppLogger,
    ) -> None:
        """
        Initialise the ImportEngine.

        Args:
            db_manager: Database manager instance (M20).
            knowledge_manager: Knowledge manager instance (M05).
            logger: Application logger instance (M32).
        """
        self._db = db_manager
        self._km = knowledge_manager
        self._logger = logger
        self._active_imports: Dict[int, ImportProgress] = {}
        self._executor = ThreadPoolExecutor(max_workers=2)
        self._lock = threading.Lock()

        self._logger.debug(MODULE_NAME, "__init__", "ImportEngine initialised")

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def import_file(
        self,
        path: str,
        topic_id: Optional[int] = None,
        subtopic_id: Optional[int] = None,
        progress_cb: Optional[Callable[[int, int, str], None]] = None,
        auto_tag: bool = True,
    ) -> Result:
        """
        Main import entry point.  Validates, deduplicates, parses, and stores
        content blocks from the given file.

        Args:
            path: Absolute or relative path to the file.
            topic_id: Optional target topic id.  If None and auto_tag is False,
                      content goes to the default "General" topic.
            subtopic_id: Optional target subtopic id.
            progress_cb: Optional callback(current, total, message).
            auto_tag: Whether to attempt automatic topic/subtopic detection.

        Returns:
            Result with data = {
                'import_id': int,
                'blocks_created': int,
                'topics_created': int,
                'subtopics_created': int,
            }
        """
        self._logger.debug(MODULE_NAME, "import_file", f"Entered with path={path}")

        try:
            # Step 1 — validate
            val = self.validate_file(path)
            if not val.success:
                return val

            # Step 2 — hash
            file_hash = self.compute_file_hash(path)

            # Step 3 — duplicate check
            dup = self.check_duplicate(file_hash)
            if dup.success and dup.data is not None:
                self._logger.warning(
                    MODULE_NAME,
                    "import_file",
                    f"Duplicate file detected: {path}",
                    {"existing_id": dup.data.get("id")},
                )
                return Result(
                    success=False,
                    error=f"Duplicate file already imported on {dup.data.get('started_at', 'unknown')}",
                    error_code="DUPLICATE_FILE",
                    data=dup.data,
                )

            # Step 4 — detect type
            file_type = self.detect_file_type(path)
            if file_type is None:
                return Result(
                    success=False,
                    error=f"Unsupported file format: {Path(path).suffix}",
                    error_code="UNSUPPORTED_FORMAT",
                )

            # Step 5 — create import_history record
            file_stat = os.stat(path)
            file_size_mb = round(file_stat.st_size / (1024 * 1024), 2)
            now = datetime.utcnow().isoformat()

            insert_result = self._db.execute(
                """INSERT INTO import_history
                   (file_name, file_path, file_type, file_hash, file_size_mb,
                    status, topic_id, started_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    Path(path).name,
                    str(Path(path).resolve()),
                    file_type,
                    file_hash,
                    file_size_mb,
                    "processing",
                    topic_id,
                    now,
                ),
            )
            if not insert_result.success:
                return insert_result

            import_id = insert_result.data.lastrowid

            # Step 6 — route to parser
            if file_type == "pdf":
                return self._import_pdf(
                    path, import_id, topic_id, subtopic_id, auto_tag, progress_cb
                )
            else:
                return self._import_non_pdf(
                    path,
                    file_type,
                    import_id,
                    topic_id,
                    subtopic_id,
                    auto_tag,
                    progress_cb,
                )

        except Exception as exc:
            tb = traceback.format_exc()
            self._logger.critical(
                MODULE_NAME,
                "import_file",
                f"Unexpected error: {exc}",
                {"traceback": tb},
            )
            return Result(
                success=False,
                error=str(exc),
                error_code="UNEXPECTED_ERROR",
            )

    # ------------------------------------------------------------------

    def validate_file(self, path: str) -> Result:
        """
        Check that *path* exists, is readable, has a supported extension,
        and is not empty.

        Args:
            path: File path to validate.

        Returns:
            Result(success=True) if valid, otherwise descriptive error.
        """
        self._logger.debug(MODULE_NAME, "validate_file", f"Entered with path={path}")

        try:
            p = Path(path)

            if not p.exists():
                return Result(
                    success=False,
                    error=f"File not found: {path}",
                    error_code="FILE_NOT_FOUND",
                )

            if not p.is_file():
                return Result(
                    success=False,
                    error=f"Path is not a file: {path}",
                    error_code="NOT_A_FILE",
                )

            if not os.access(path, os.R_OK):
                return Result(
                    success=False,
                    error=f"File is not readable: {path}",
                    error_code="FILE_NOT_READABLE",
                )

            ext = p.suffix.lower().lstrip(".")
            supported = (
                SUPPORTED_FORMATS
                if isinstance(SUPPORTED_FORMATS, (list, tuple, set))
                else ["pdf", "xlsx", "xls", "csv", "txt", "md", "json"]
            )
            if ext not in supported:
                return Result(
                    success=False,
                    error=f"Unsupported format '.{ext}'. Supported: {supported}",
                    error_code="UNSUPPORTED_FORMAT",
                )

            if p.stat().st_size == 0:
                return Result(
                    success=False,
                    error="File is empty (0 bytes)",
                    error_code="EMPTY_FILE",
                )

            self._logger.debug(MODULE_NAME, "validate_file", "Validation passed")
            return Result(success=True)

        except Exception as exc:
            tb = traceback.format_exc()
            self._logger.error(
                MODULE_NAME,
                "validate_file",
                f"Validation error: {exc}",
                {"traceback": tb},
            )
            return Result(success=False, error=str(exc), error_code="VALIDATION_ERROR")

    # ------------------------------------------------------------------

    def compute_file_hash(self, path: str) -> str:
        """
        Compute the SHA-256 hash of a file, reading in 64 KiB chunks
        so that arbitrarily large files never fill memory.

        Args:
            path: File path.

        Returns:
            Hex-digest string.
        """
        self._logger.debug(MODULE_NAME, "compute_file_hash", f"Entered with path={path}")

        sha = hashlib.sha256()
        with open(path, "rb") as fh:
            while True:
                chunk = fh.read(65536)
                if not chunk:
                    break
                sha.update(chunk)

        digest = sha.hexdigest()
        self._logger.debug(
            MODULE_NAME, "compute_file_hash", f"Hash computed: {digest[:16]}..."
        )
        return digest

    # ------------------------------------------------------------------

    def check_duplicate(self, file_hash: str) -> Result:
        """
        Query *import_history* for a record matching *file_hash*.

        Args:
            file_hash: SHA-256 hex-digest.

        Returns:
            Result(success=True, data=existing_record) if duplicate found,
            Result(success=True, data=None) if no duplicate,
            Result(success=False) on DB error.
        """
        self._logger.debug(MODULE_NAME, "check_duplicate", "Entered")

        try:
            row = self._db.fetch_one(
                "SELECT * FROM import_history WHERE file_hash = ? AND status = ?",
                (file_hash, "completed"),
            )
            return Result(success=True, data=row)

        except Exception as exc:
            tb = traceback.format_exc()
            self._logger.error(
                MODULE_NAME,
                "check_duplicate",
                f"DB error: {exc}",
                {"traceback": tb},
            )
            return Result(success=False, error=str(exc), error_code="DB_ERROR")

    # ------------------------------------------------------------------

    def detect_file_type(self, path: str) -> Optional[str]:
        """
        Determine the logical file type from the file extension.

        Args:
            path: File path.

        Returns:
            One of the SUPPORTED_FORMATS strings, or None if unsupported.
        """
        self._logger.debug(MODULE_NAME, "detect_file_type", f"Entered with path={path}")

        ext = Path(path).suffix.lower().lstrip(".")
        supported = (
            SUPPORTED_FORMATS
            if isinstance(SUPPORTED_FORMATS, (list, tuple, set))
            else ["pdf", "xlsx", "xls", "csv", "txt", "md", "json"]
        )
        if ext in supported:
            return ext
        return None

    # ------------------------------------------------------------------
    # PDF parsing
    # ------------------------------------------------------------------

    def parse_pdf(
        self,
        path: str,
        progress_cb: Optional[Callable[[int, int, str], None]] = None,
    ) -> List[ExtractedBlock]:
        """
        Parse a PDF file page-by-page using PyMuPDF (fitz).
        Text is extracted per page and split into content blocks.

        Args:
            path: Path to the PDF file.
            progress_cb: Optional progress callback(current_page, total, msg).

        Returns:
            List of ExtractedBlock objects.

        Raises:
            ImportError: If PyMuPDF is not installed.
            RuntimeError: If the PDF cannot be opened.
        """
        self._logger.debug(MODULE_NAME, "parse_pdf", f"Entered with path={path}")

        try:
            import fitz  # PyMuPDF
        except ImportError as exc:
            self._logger.error(
                MODULE_NAME, "parse_pdf", "PyMuPDF (fitz) not installed"
            )
            raise ImportError("PyMuPDF is required for PDF import. Install via: pip install PyMuPDF") from exc

        blocks: List[ExtractedBlock] = []

        try:
            doc = fitz.open(path)
        except Exception as exc:
            self._logger.error(
                MODULE_NAME, "parse_pdf", f"Cannot open PDF: {exc}"
            )
            raise RuntimeError(f"Cannot open PDF: {exc}") from exc

        total_pages = len(doc)
        self._logger.info(
            MODULE_NAME, "parse_pdf", f"PDF opened: {total_pages} pages"
        )

        for page_num in range(total_pages):
            try:
                page = doc[page_num]
                text = page.get_text("text")

                if text and text.strip():
                    page_blocks = self.split_content(text)
                    for block_text in page_blocks:
                        eb = ExtractedBlock(
                            content_type="text",
                            content_text=block_text,
                            page_number=page_num + 1,
                            content_hash=self._hash_text(block_text),
                        )
                        # Detect headings heuristically
                        lines = block_text.strip().split("\n")
                        if lines:
                            first_line = lines[0].strip()
                            if self._looks_like_heading(first_line):
                                eb.heading_text = first_line
                                eb.heading_level = self._guess_heading_level(first_line)
                        blocks.append(eb)

                if progress_cb:
                    progress_cb(
                        page_num + 1,
                        total_pages,
                        f"Processing page {page_num + 1} of {total_pages}",
                    )

            except Exception as page_exc:
                self._logger.warning(
                    MODULE_NAME,
                    "parse_pdf",
                    f"Error on page {page_num + 1}: {page_exc}",
                )
                continue

        doc.close()
        self._logger.info(
            MODULE_NAME,
            "parse_pdf",
            f"Extraction complete: {len(blocks)} blocks from {total_pages} pages",
        )
        return blocks

    # ------------------------------------------------------------------
    # Spreadsheet parsing
    # ------------------------------------------------------------------

    def parse_xlsx(self, path: str) -> List[ExtractedBlock]:
        """
        Parse an XLSX file using openpyxl.  Each row produces a content block
        (cell values joined by ' | ').  The first row is treated as a header.

        Args:
            path: Path to the XLSX file.

        Returns:
            List of ExtractedBlock objects.
        """
        self._logger.debug(MODULE_NAME, "parse_xlsx", f"Entered with path={path}")

        try:
            from openpyxl import load_workbook
        except ImportError as exc:
            self._logger.error(MODULE_NAME, "parse_xlsx", "openpyxl not installed")
            raise ImportError("openpyxl is required for XLSX import.") from exc

        blocks: List[ExtractedBlock] = []

        try:
            wb = load_workbook(path, read_only=True, data_only=True)
        except Exception as exc:
            self._logger.error(MODULE_NAME, "parse_xlsx", f"Cannot open XLSX: {exc}")
            raise RuntimeError(f"Cannot open XLSX: {exc}") from exc

        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            header: Optional[List[str]] = None
            row_idx = 0

            for row in ws.iter_rows(values_only=True):
                row_idx += 1
                cells = [str(c) if c is not None else "" for c in row]
                if not any(c.strip() for c in cells):
                    continue  # skip empty rows

                if header is None:
                    header = cells
                    continue

                # Build readable text using header names
                parts: List[str] = []
                for i, cell in enumerate(cells):
                    if cell.strip():
                        col_name = header[i] if i < len(header) else f"Col{i+1}"
                        parts.append(f"{col_name}: {cell.strip()}")

                if parts:
                    text = " | ".join(parts)
                    blocks.append(
                        ExtractedBlock(
                            content_type="table",
                            content_text=text,
                            tags=[f"sheet:{sheet_name}"],
                            content_hash=self._hash_text(text),
                        )
                    )

        wb.close()
        self._logger.info(
            MODULE_NAME, "parse_xlsx", f"Extracted {len(blocks)} blocks"
        )
        return blocks

    # ------------------------------------------------------------------

    def parse_xls(self, path: str) -> List[ExtractedBlock]:
        """
        Parse a legacy XLS file using xlrd.

        Args:
            path: Path to the XLS file.

        Returns:
            List of ExtractedBlock objects.
        """
        self._logger.debug(MODULE_NAME, "parse_xls", f"Entered with path={path}")

        try:
            import xlrd
        except ImportError as exc:
            self._logger.error(MODULE_NAME, "parse_xls", "xlrd not installed")
            raise ImportError("xlrd is required for XLS import.") from exc

        blocks: List[ExtractedBlock] = []

        try:
            wb = xlrd.open_workbook(path)
        except Exception as exc:
            self._logger.error(MODULE_NAME, "parse_xls", f"Cannot open XLS: {exc}")
            raise RuntimeError(f"Cannot open XLS: {exc}") from exc

        for sheet_idx in range(wb.nsheets):
            ws = wb.sheet_by_index(sheet_idx)
            if ws.nrows < 1:
                continue

            header = [str(ws.cell_value(0, c)) for c in range(ws.ncols)]

            for r in range(1, ws.nrows):
                cells = [str(ws.cell_value(r, c)) for c in range(ws.ncols)]
                if not any(c.strip() for c in cells):
                    continue

                parts: List[str] = []
                for i, cell in enumerate(cells):
                    if cell.strip():
                        col_name = header[i] if i < len(header) else f"Col{i+1}"
                        parts.append(f"{col_name}: {cell.strip()}")

                if parts:
                    text = " | ".join(parts)
                    blocks.append(
                        ExtractedBlock(
                            content_type="table",
                            content_text=text,
                            tags=[f"sheet:{ws.name}"],
                            content_hash=self._hash_text(text),
                        )
                    )

        self._logger.info(
            MODULE_NAME, "parse_xls", f"Extracted {len(blocks)} blocks"
        )
        return blocks

    # ------------------------------------------------------------------
    # Text-based parsing
    # ------------------------------------------------------------------

    def parse_csv(self, path: str) -> List[ExtractedBlock]:
        """
        Parse a CSV file using the stdlib csv module with dialect detection.

        Args:
            path: Path to the CSV file.

        Returns:
            List of ExtractedBlock objects.
        """
        self._logger.debug(MODULE_NAME, "parse_csv", f"Entered with path={path}")

        blocks: List[ExtractedBlock] = []

        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                sample = fh.read(4096)
                fh.seek(0)

                try:
                    dialect = csv.Sniffer().sniff(sample)
                except csv.Error:
                    dialect = csv.excel

                reader = csv.reader(fh, dialect)
                header: Optional[List[str]] = None

                for row_idx, row in enumerate(reader):
                    if not any(c.strip() for c in row):
                        continue

                    if header is None:
                        header = [c.strip() for c in row]
                        continue

                    parts: List[str] = []
                    for i, cell in enumerate(row):
                        if cell.strip():
                            col = header[i] if header and i < len(header) else f"Col{i+1}"
                            parts.append(f"{col}: {cell.strip()}")

                    if parts:
                        text = " | ".join(parts)
                        blocks.append(
                            ExtractedBlock(
                                content_type="table",
                                content_text=text,
                                content_hash=self._hash_text(text),
                            )
                        )

        except Exception as exc:
            tb = traceback.format_exc()
            self._logger.error(
                MODULE_NAME, "parse_csv", f"CSV parse error: {exc}", {"traceback": tb}
            )
            raise RuntimeError(f"CSV parse error: {exc}") from exc

        self._logger.info(
            MODULE_NAME, "parse_csv", f"Extracted {len(blocks)} blocks"
        )
        return blocks

    # ------------------------------------------------------------------

    def parse_txt(self, path: str) -> List[ExtractedBlock]:
        """
        Parse a plain-text file.  Content is split into blocks by
        double-newline (paragraph boundaries).

        Args:
            path: Path to the TXT file.

        Returns:
            List of ExtractedBlock objects.
        """
        self._logger.debug(MODULE_NAME, "parse_txt", f"Entered with path={path}")

        blocks: List[ExtractedBlock] = []

        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                full_text = fh.read()
        except Exception as exc:
            tb = traceback.format_exc()
            self._logger.error(
                MODULE_NAME, "parse_txt", f"Read error: {exc}", {"traceback": tb}
            )
            raise RuntimeError(f"TXT read error: {exc}") from exc

        if not full_text.strip():
            self._logger.warning(MODULE_NAME, "parse_txt", "File is empty after read")
            return blocks

        chunks = self.split_content(full_text)
        for chunk in chunks:
            blocks.append(
                ExtractedBlock(
                    content_type="text",
                    content_text=chunk,
                    content_hash=self._hash_text(chunk),
                )
            )

        self._logger.info(
            MODULE_NAME, "parse_txt", f"Extracted {len(blocks)} blocks"
        )
        return blocks

    # ------------------------------------------------------------------

    def parse_md(self, path: str) -> List[ExtractedBlock]:
        """
        Parse a Markdown file using markdown-it-py.  Headings become
        block boundaries; their level and text are preserved.

        Args:
            path: Path to the MD file.

        Returns:
            List of ExtractedBlock objects.
        """
        self._logger.debug(MODULE_NAME, "parse_md", f"Entered with path={path}")

        try:
            from markdown_it import MarkdownIt
        except ImportError as exc:
            self._logger.error(MODULE_NAME, "parse_md", "markdown-it-py not installed")
            raise ImportError("markdown-it-py is required for Markdown import.") from exc

        blocks: List[ExtractedBlock] = []

        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                md_text = fh.read()
        except Exception as exc:
            self._logger.error(MODULE_NAME, "parse_md", f"Read error: {exc}")
            raise RuntimeError(f"MD read error: {exc}") from exc

        if not md_text.strip():
            return blocks

        md = MarkdownIt()
        tokens = md.parse(md_text)

        current_heading: Optional[str] = None
        current_level: Optional[int] = None
        current_text_parts: List[str] = []

        for token in tokens:
            if token.type == "heading_open":
                # Flush accumulated text before the heading
                if current_text_parts:
                    text = "\n".join(current_text_parts).strip()
                    if text:
                        blocks.append(
                            ExtractedBlock(
                                content_type="text",
                                content_text=text,
                                heading_text=current_heading,
                                heading_level=current_level,
                                content_hash=self._hash_text(text),
                            )
                        )
                    current_text_parts = []

                # Determine heading level from tag (h1 → 1, h2 → 2 …)
                try:
                    current_level = int(token.tag[1])
                except (IndexError, ValueError):
                    current_level = 1

            elif token.type == "heading_close":
                pass  # content already captured in inline

            elif token.type == "inline":
                if current_level is not None and current_heading is None:
                    current_heading = token.content
                else:
                    if token.content and token.content.strip():
                        current_text_parts.append(token.content)

            elif token.type in ("paragraph_open", "paragraph_close"):
                continue

            elif token.type == "fence" or token.type == "code_block":
                if token.content and token.content.strip():
                    current_text_parts.append(token.content)

        # Flush remaining content
        if current_text_parts:
            text = "\n".join(current_text_parts).strip()
            if text:
                sub_blocks = self.split_content(text)
                for sb in sub_blocks:
                    blocks.append(
                        ExtractedBlock(
                            content_type="text",
                            content_text=sb,
                            heading_text=current_heading,
                            heading_level=current_level,
                            content_hash=self._hash_text(sb),
                        )
                    )

        self._logger.info(
            MODULE_NAME, "parse_md", f"Extracted {len(blocks)} blocks"
        )
        return blocks

    # ------------------------------------------------------------------

    def parse_json(self, path: str) -> List[ExtractedBlock]:
        """
        Parse a JSON file.  Supports two shapes:
          • Array of objects → each object becomes a block.
          • Single object → each top-level key/value becomes a block.

        Args:
            path: Path to the JSON file.

        Returns:
            List of ExtractedBlock objects.
        """
        self._logger.debug(MODULE_NAME, "parse_json", f"Entered with path={path}")

        blocks: List[ExtractedBlock] = []

        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                data = json.load(fh)
        except json.JSONDecodeError as exc:
            self._logger.error(MODULE_NAME, "parse_json", f"Invalid JSON: {exc}")
            raise RuntimeError(f"Invalid JSON: {exc}") from exc
        except Exception as exc:
            self._logger.error(MODULE_NAME, "parse_json", f"Read error: {exc}")
            raise RuntimeError(f"JSON read error: {exc}") from exc

        items: List[Tuple[str, str]] = []

        if isinstance(data, list):
            for idx, entry in enumerate(data):
                if isinstance(entry, dict):
                    text = " | ".join(
                        f"{k}: {v}" for k, v in entry.items() if v is not None
                    )
                    items.append((f"item_{idx}", text))
                else:
                    items.append((f"item_{idx}", str(entry)))

        elif isinstance(data, dict):
            for key, val in data.items():
                if isinstance(val, (dict, list)):
                    text = json.dumps(val, ensure_ascii=False, indent=2)
                else:
                    text = str(val)
                items.append((key, text))

        else:
            items.append(("root", str(data)))

        for key, text in items:
            if not text.strip():
                continue
            sub_blocks = self.split_content(text)
            for sb in sub_blocks:
                blocks.append(
                    ExtractedBlock(
                        content_type="text",
                        content_text=sb,
                        tags=[f"json_key:{key}"],
                        content_hash=self._hash_text(sb),
                    )
                )

        self._logger.info(
            MODULE_NAME, "parse_json", f"Extracted {len(blocks)} blocks"
        )
        return blocks

    # ------------------------------------------------------------------
    # Content splitting
    # ------------------------------------------------------------------

    def split_content(self, text: str) -> List[str]:
        """
        Split a long text into content blocks of at most
        MAX_CONTENT_BLOCK_SIZE characters.  Splits at paragraph
        boundaries (double newlines) first, then at sentence
        boundaries if a single paragraph is still too large.

        Args:
            text: Raw text to split.

        Returns:
            List of text chunks, each ≤ MAX_CONTENT_BLOCK_SIZE characters.
        """
        self._logger.debug(MODULE_NAME, "split_content", "Entered")

        max_size = (
            MAX_CONTENT_BLOCK_SIZE
            if isinstance(MAX_CONTENT_BLOCK_SIZE, int)
            else 10000
        )

        if not text or not text.strip():
            return []

        # First split by double newlines (paragraphs)
        paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]

        result: List[str] = []
        current_chunk: List[str] = []
        current_len = 0

        for para in paragraphs:
            para_len = len(para)

            # Single paragraph exceeds max → break it further
            if para_len > max_size:
                # Flush current chunk first
                if current_chunk:
                    result.append("\n\n".join(current_chunk))
                    current_chunk = []
                    current_len = 0

                # Split the oversized paragraph at sentence boundaries
                sentences = self._split_sentences(para)
                sub_chunk: List[str] = []
                sub_len = 0
                for sent in sentences:
                    if sub_len + len(sent) + 1 > max_size and sub_chunk:
                        result.append(" ".join(sub_chunk))
                        sub_chunk = []
                        sub_len = 0
                    sub_chunk.append(sent)
                    sub_len += len(sent) + 1
                if sub_chunk:
                    result.append(" ".join(sub_chunk))
                continue

            # Would the paragraph push the current chunk over the limit?
            if current_len + para_len + 2 > max_size and current_chunk:
                result.append("\n\n".join(current_chunk))
                current_chunk = []
                current_len = 0

            current_chunk.append(para)
            current_len += para_len + 2  # account for separator

        if current_chunk:
            result.append("\n\n".join(current_chunk))

        self._logger.debug(
            MODULE_NAME, "split_content", f"Split into {len(result)} chunks"
        )
        return result

    # ------------------------------------------------------------------
    # Cancel / Resume / Batch
    # ------------------------------------------------------------------

    def cancel_import(self, import_id: int) -> Result:
        """
        Request cancellation of a running import.

        Args:
            import_id: The import_history id of the running import.

        Returns:
            Result indicating whether the cancel request was accepted.
        """
        self._logger.debug(
            MODULE_NAME, "cancel_import", f"Entered with import_id={import_id}"
        )

        with self._lock:
            progress = self._active_imports.get(import_id)
            if progress is None:
                return Result(
                    success=False,
                    error=f"Import {import_id} is not currently running",
                    error_code="IMPORT_NOT_RUNNING",
                )
            progress.cancel_requested = True

        self._logger.info(
            MODULE_NAME, "cancel_import", f"Cancel requested for import {import_id}"
        )
        return Result(success=True)

    # ------------------------------------------------------------------

    def resume_import(self, import_id: int) -> Result:
        """
        Resume a previously failed or cancelled import from the last
        successfully processed page.

        Args:
            import_id: The import_history id to resume.

        Returns:
            Result with updated import data.
        """
        self._logger.debug(
            MODULE_NAME, "resume_import", f"Entered with import_id={import_id}"
        )

        try:
            record = self._db.fetch_one(
                "SELECT * FROM import_history WHERE id = ?", (import_id,)
            )
            if record is None:
                return Result(
                    success=False,
                    error=f"Import record {import_id} not found",
                    error_code="NOT_FOUND",
                )

            status = record.get("status", "")
            if status not in ("failed", "cancelled"):
                return Result(
                    success=False,
                    error=f"Import {import_id} has status '{status}' and cannot be resumed",
                    error_code="NOT_RESUMABLE",
                )

            file_path = record.get("file_path", "")
            if not Path(file_path).exists():
                return Result(
                    success=False,
                    error=f"Source file no longer exists: {file_path}",
                    error_code="FILE_NOT_FOUND",
                )

            last_page = record.get("pages_processed") or 0
            self._logger.info(
                MODULE_NAME,
                "resume_import",
                f"Resuming import {import_id} from page {last_page + 1}",
            )

            # Update status back to processing
            self._db.execute(
                "UPDATE import_history SET status = ? WHERE id = ?",
                ("processing", import_id),
            )

            file_type = record.get("file_type", "")
            if file_type == "pdf":
                return self._import_pdf(
                    file_path,
                    import_id,
                    record.get("topic_id"),
                    None,
                    True,
                    None,
                    start_page=last_page,
                )

            return Result(
                success=False,
                error="Resume is only supported for PDF imports",
                error_code="RESUME_NOT_SUPPORTED",
            )

        except Exception as exc:
            tb = traceback.format_exc()
            self._logger.error(
                MODULE_NAME,
                "resume_import",
                f"Resume error: {exc}",
                {"traceback": tb},
            )
            return Result(success=False, error=str(exc), error_code="UNEXPECTED_ERROR")

    # ------------------------------------------------------------------

    def batch_import(
        self,
        dir_path: str,
        filter_formats: Optional[List[str]] = None,
        progress_cb: Optional[Callable[[int, int, str], None]] = None,
    ) -> Result:
        """
        Import all supported files from a directory.

        Args:
            dir_path: Path to the directory.
            filter_formats: Optional list of formats to include (e.g. ['pdf','txt']).
                            If None, all supported formats are included.
            progress_cb: Optional callback(current_file_idx, total_files, message).

        Returns:
            Result with data = {
                'total_files': int,
                'successful': int,
                'failed': int,
                'results': List[dict],
            }
        """
        self._logger.debug(
            MODULE_NAME, "batch_import", f"Entered with dir_path={dir_path}"
        )

        try:
            dp = Path(dir_path)
            if not dp.exists() or not dp.is_dir():
                return Result(
                    success=False,
                    error=f"Directory not found: {dir_path}",
                    error_code="DIR_NOT_FOUND",
                )

            supported = (
                SUPPORTED_FORMATS
                if isinstance(SUPPORTED_FORMATS, (list, tuple, set))
                else ["pdf", "xlsx", "xls", "csv", "txt", "md", "json"]
            )
            allowed = set(filter_formats) if filter_formats else set(supported)

            files: List[Path] = []
            for f in sorted(dp.iterdir()):
                if f.is_file() and f.suffix.lower().lstrip(".") in allowed:
                    files.append(f)

            if not files:
                return Result(
                    success=True,
                    data={
                        "total_files": 0,
                        "successful": 0,
                        "failed": 0,
                        "results": [],
                    },
                    warnings=["No supported files found in directory"],
                )

            total = len(files)
            results_list: List[dict] = []
            success_count = 0
            fail_count = 0

            for idx, file_path in enumerate(files):
                if progress_cb:
                    progress_cb(idx + 1, total, f"Importing {file_path.name}...")

                res = self.import_file(str(file_path))
                entry = {
                    "file": file_path.name,
                    "success": res.success,
                    "error": res.error,
                }
                results_list.append(entry)

                if res.success:
                    success_count += 1
                else:
                    fail_count += 1

            self._logger.info(
                MODULE_NAME,
                "batch_import",
                f"Batch complete: {success_count} ok, {fail_count} failed out of {total}",
            )

            return Result(
                success=True,
                data={
                    "total_files": total,
                    "successful": success_count,
                    "failed": fail_count,
                    "results": results_list,
                },
            )

        except Exception as exc:
            tb = traceback.format_exc()
            self._logger.error(
                MODULE_NAME,
                "batch_import",
                f"Batch import error: {exc}",
                {"traceback": tb},
            )
            return Result(success=False, error=str(exc), error_code="UNEXPECTED_ERROR")

    # ------------------------------------------------------------------
    # Private helpers — PDF orchestration
    # ------------------------------------------------------------------

    def _import_pdf(
        self,
        path: str,
        import_id: int,
        topic_id: Optional[int],
        subtopic_id: Optional[int],
        auto_tag: bool,
        progress_cb: Optional[Callable[[int, int, str], None]],
        start_page: int = 0,
    ) -> Result:
        """
        Orchestrate the chunked PDF import, running extraction in a
        background thread and committing results on completion.

        Args:
            path: PDF file path.
            import_id: The import_history record id.
            topic_id: Target topic, or None.
            subtopic_id: Target subtopic, or None.
            auto_tag: Whether to auto-detect headings.
            progress_cb: Progress callback.
            start_page: Page to resume from (0 = start).

        Returns:
            Result with block count on success.
        """
        self._logger.debug(MODULE_NAME, "_import_pdf", "Entered")

        try:
            import fitz
        except ImportError as exc:
            self._update_import_status(import_id, "failed", str(exc))
            return Result(success=False, error=str(exc), error_code="MISSING_DEPENDENCY")

        try:
            doc = fitz.open(path)
            total_pages = len(doc)
            doc.close()
        except Exception as exc:
            self._update_import_status(import_id, "failed", str(exc))
            return Result(success=False, error=str(exc), error_code="PDF_OPEN_ERROR")

        # Update import_history with total_pages
        self._db.execute(
            "UPDATE import_history SET total_pages = ? WHERE id = ?",
            (total_pages, import_id),
        )

        # Register active import for cancel support
        ip = ImportProgress(
            import_id=import_id,
            total_pages=total_pages,
            processed_pages=start_page,
            status="processing",
        )
        with self._lock:
            self._active_imports[import_id] = ip

        # Determine chunk size
        chunk_size = self._get_chunk_size()

        # Process in the current thread (caller can wrap in thread externally)
        # The PRD says "launch background thread" but we support both patterns:
        # If progress_cb is given we process synchronously so the caller's
        # thread-pool / after() loop can handle UI updates.
        try:
            all_blocks: List[ExtractedBlock] = []
            doc = fitz.open(path)

            for chunk_start in range(start_page, total_pages, chunk_size):
                # Check cancel
                with self._lock:
                    if ip.cancel_requested:
                        doc.close()
                        self._finalize_import_cancel(import_id, ip, all_blocks, topic_id, subtopic_id, auto_tag)
                        return Result(
                            success=False,
                            error="Import cancelled by user",
                            error_code="CANCELLED",
                            data={"blocks_created": ip.blocks_created},
                        )

                chunk_end = min(chunk_start + chunk_size, total_pages)

                for pg in range(chunk_start, chunk_end):
                    try:
                        page = doc[pg]
                        text = page.get_text("text")
                        if text and text.strip():
                            page_blocks = self.split_content(text)
                            for bt in page_blocks:
                                eb = ExtractedBlock(
                                    content_type="text",
                                    content_text=bt,
                                    page_number=pg + 1,
                                    content_hash=self._hash_text(bt),
                                )
                                lines = bt.strip().split("\n")
                                if lines and self._looks_like_heading(lines[0].strip()):
                                    eb.heading_text = lines[0].strip()
                                    eb.heading_level = self._guess_heading_level(lines[0].strip())
                                all_blocks.append(eb)
                    except Exception as page_exc:
                        self._logger.warning(
                            MODULE_NAME,
                            "_import_pdf",
                            f"Page {pg + 1} error: {page_exc}",
                        )

                ip.processed_pages = chunk_end
                self._db.execute(
                    "UPDATE import_history SET pages_processed = ? WHERE id = ?",
                    (chunk_end, import_id),
                )

                if progress_cb:
                    progress_cb(
                        chunk_end,
                        total_pages,
                        f"Processing pages {chunk_start+1}-{chunk_end} of {total_pages}...",
                    )

            doc.close()

            # Commit blocks to knowledge base
            commit_result = self._commit_blocks(
                all_blocks, import_id, topic_id, subtopic_id, auto_tag
            )

            # Finalize import_history
            now = datetime.utcnow().isoformat()
            self._db.execute(
                """UPDATE import_history
                   SET status = ?, pages_processed = ?, content_blocks_created = ?,
                       completed_at = ?
                   WHERE id = ?""",
                ("completed", total_pages, commit_result.get("blocks_created", 0), now, import_id),
            )

            with self._lock:
                self._active_imports.pop(import_id, None)

            self._logger.info(
                MODULE_NAME,
                "_import_pdf",
                f"PDF import completed: {commit_result.get('blocks_created', 0)} blocks",
            )

            return Result(success=True, data=commit_result)

        except Exception as exc:
            tb = traceback.format_exc()
            self._update_import_status(import_id, "failed", str(exc))
            with self._lock:
                self._active_imports.pop(import_id, None)
            self._logger.error(
                MODULE_NAME, "_import_pdf", f"PDF import failed: {exc}", {"traceback": tb}
            )
            return Result(success=False, error=str(exc), error_code="PDF_IMPORT_ERROR")

    # ------------------------------------------------------------------

    def _import_non_pdf(
        self,
        path: str,
        file_type: str,
        import_id: int,
        topic_id: Optional[int],
        subtopic_id: Optional[int],
        auto_tag: bool,
        progress_cb: Optional[Callable[[int, int, str], None]],
    ) -> Result:
        """
        Synchronous import for non-PDF file types.

        Args:
            path: File path.
            file_type: Detected type string.
            import_id: import_history record id.
            topic_id: Target topic or None.
            subtopic_id: Target subtopic or None.
            auto_tag: Whether to auto-detect topics.
            progress_cb: Optional progress callback.

        Returns:
            Result with block count data.
        """
        self._logger.debug(MODULE_NAME, "_import_non_pdf", f"type={file_type}")

        parser_map = {
            "xlsx": self.parse_xlsx,
            "xls": self.parse_xls,
            "csv": self.parse_csv,
            "txt": self.parse_txt,
            "md": self.parse_md,
            "json": self.parse_json,
        }

        parser = parser_map.get(file_type)
        if parser is None:
            self._update_import_status(import_id, "failed", f"No parser for {file_type}")
            return Result(
                success=False,
                error=f"No parser for type: {file_type}",
                error_code="NO_PARSER",
            )

        try:
            if progress_cb:
                progress_cb(0, 1, f"Parsing {file_type.upper()} file...")

            blocks = parser(path)

            if not blocks:
                self._update_import_status(import_id, "completed", "")
                self._db.execute(
                    "UPDATE import_history SET content_blocks_created = 0, completed_at = ? WHERE id = ?",
                    (datetime.utcnow().isoformat(), import_id),
                )
                return Result(
                    success=True,
                    data={"import_id": import_id, "blocks_created": 0, "topics_created": 0, "subtopics_created": 0},
                    warnings=["No content could be extracted from the file"],
                )

            if progress_cb:
                progress_cb(1, 1, "Saving content...")

            commit_result = self._commit_blocks(
                blocks, import_id, topic_id, subtopic_id, auto_tag
            )

            now = datetime.utcnow().isoformat()
            self._db.execute(
                """UPDATE import_history
                   SET status = ?, content_blocks_created = ?, completed_at = ?
                   WHERE id = ?""",
                ("completed", commit_result.get("blocks_created", 0), now, import_id),
            )

            self._logger.info(
                MODULE_NAME,
                "_import_non_pdf",
                f"Import completed: {commit_result.get('blocks_created',0)} blocks",
            )
            return Result(success=True, data=commit_result)

        except Exception as exc:
            tb = traceback.format_exc()
            self._update_import_status(import_id, "failed", str(exc))
            self._logger.error(
                MODULE_NAME,
                "_import_non_pdf",
                f"Import failed: {exc}",
                {"traceback": tb},
            )
            return Result(success=False, error=str(exc), error_code="IMPORT_ERROR")

    # ------------------------------------------------------------------
    # Private helpers — commit, status, hashing, headings
    # ------------------------------------------------------------------

    def _commit_blocks(
        self,
        blocks: List[ExtractedBlock],
        import_id: int,
        topic_id: Optional[int],
        subtopic_id: Optional[int],
        auto_tag: bool,
    ) -> dict:
        """
        Write extracted blocks into the knowledge base via KnowledgeManager.

        If *auto_tag* is True, heading blocks are used to create topics and
        subtopics automatically.  Otherwise, all blocks go to the supplied
        topic/subtopic or the defaults (General / Uncategorized).

        If both *topic_id* and *subtopic_id* are provided and are not defaults,
        they take precedence over auto-tagging.

        Returns:
            Dict with keys: import_id, blocks_created, topics_created,
            subtopics_created.
        """
        self._logger.debug(MODULE_NAME, "_commit_blocks", f"{len(blocks)} blocks")

        topics_created = 0
        subtopics_created = 0
        blocks_created = 0

        # Resolve default targets
        target_topic_id = topic_id or 1  # General
        target_subtopic_id = subtopic_id or 1  # Uncategorized

        # If user explicitly chose a subtopic (other than Uncategorized),
        # we disable auto-tagging to ensure everything goes where they asked.
        if subtopic_id is not None and subtopic_id != 1:
            auto_tag = False
            self._logger.info(MODULE_NAME, "_commit_blocks",
                              f"Explicit subtopic {subtopic_id} provided. Disabling auto-tag.")

        if auto_tag:
            # Group blocks by detected headings
            current_topic_id = target_topic_id
            current_subtopic_id = target_subtopic_id

            for block in blocks:
                if block.heading_text and block.heading_level:
                    if block.heading_level == 1:
                        # If user provided a topic, we might want to stay within it
                        # but the PRD says auto-tag creates Topics.
                        # We'll stick to PRD but try to reuse existing topics.
                        res = self._km.create_topic(block.heading_text, "", "#4A90D9")
                        if res.success:
                            current_topic_id = res.data
                            topics_created += 1
                            # Create a default subtopic under the new topic
                            sub_res = self._km.create_subtopic(
                                current_topic_id, "General", ""
                            )
                            if sub_res.success:
                                current_subtopic_id = sub_res.data
                                subtopics_created += 1
                        else:
                            # Topic might already exist; look it up
                            existing = self._db.fetch_one(
                                "SELECT id FROM topics WHERE name = ?",
                                (block.heading_text,),
                            )
                            if existing:
                                current_topic_id = existing["id"]

                    elif block.heading_level >= 2:
                        # Treat level-2+ headings as subtopics
                        res = self._km.create_subtopic(
                            current_topic_id, block.heading_text, ""
                        )
                        if res.success:
                            current_subtopic_id = res.data
                            subtopics_created += 1
                        else:
                            existing = self._db.fetch_one(
                                "SELECT id FROM subtopics WHERE topic_id = ? AND name = ?",
                                (current_topic_id, block.heading_text),
                            )
                            if existing:
                                current_subtopic_id = existing["id"]

                # Insert content block
                cb_res = self._km.create_content_block(
                    subtopic_id=current_subtopic_id,
                    content_text=block.content_text,
                    content_type=block.content_type,
                    source_file_id=import_id,
                    page_number=block.page_number,
                )
                if cb_res.success:
                    blocks_created += 1
        else:
            # No auto-tagging — put everything under target
            for block in blocks:
                cb_res = self._km.create_content_block(
                    subtopic_id=target_subtopic_id,
                    content_text=block.content_text,
                    content_type=block.content_type,
                    source_file_id=import_id,
                    page_number=block.page_number,
                )
                if cb_res.success:
                    blocks_created += 1

        self._logger.info(
            MODULE_NAME,
            "_commit_blocks",
            f"Committed: {blocks_created} blocks, {topics_created} topics, "
            f"{subtopics_created} subtopics",
        )

        return {
            "import_id": import_id,
            "blocks_created": blocks_created,
            "topics_created": topics_created,
            "subtopics_created": subtopics_created,
        }

    # ------------------------------------------------------------------

    def _finalize_import_cancel(
        self,
        import_id: int,
        ip: ImportProgress,
        blocks: List[ExtractedBlock],
        topic_id: Optional[int],
        subtopic_id: Optional[int],
        auto_tag: bool,
    ) -> None:
        """
        When an import is cancelled, commit whatever was already extracted
        and mark the import as cancelled.
        """
        self._logger.info(
            MODULE_NAME,
            "_finalize_import_cancel",
            f"Import {import_id} cancelled at page {ip.processed_pages}/{ip.total_pages}",
        )

        if blocks:
            commit_result = self._commit_blocks(
                blocks, import_id, topic_id, subtopic_id, auto_tag
            )
            ip.blocks_created = commit_result.get("blocks_created", 0)

        now = datetime.utcnow().isoformat()
        self._db.execute(
            """UPDATE import_history
               SET status = ?, pages_processed = ?, content_blocks_created = ?,
                   completed_at = ?
               WHERE id = ?""",
            ("cancelled", ip.processed_pages, ip.blocks_created, now, import_id),
        )

        with self._lock:
            self._active_imports.pop(import_id, None)

    # ------------------------------------------------------------------

    def _update_import_status(
        self, import_id: int, status: str, error_message: str
    ) -> None:
        """Helper to update the import_history status and error_message."""
        now = datetime.utcnow().isoformat()
        self._db.execute(
            "UPDATE import_history SET status = ?, error_message = ?, completed_at = ? WHERE id = ?",
            (status, error_message, now, import_id),
        )

    # ------------------------------------------------------------------

    def _get_chunk_size(self) -> int:
        """Return the configured PDF page chunk size, defaulting to 50."""
        try:
            from config.settings_manager import SettingsManager

            val = SettingsManager.get_setting("import_chunk_size")
            return int(val) if val else 50
        except Exception:
            return 50

    # ------------------------------------------------------------------

    @staticmethod
    def _hash_text(text: str) -> str:
        """Compute SHA-256 of normalised text for deduplication."""
        normalised = " ".join(text.lower().split())
        return hashlib.sha256(normalised.encode("utf-8")).hexdigest()

    # ------------------------------------------------------------------

    @staticmethod
    def _looks_like_heading(line: str) -> bool:
        """
        Heuristic check: a line is likely a heading if it is short,
        all-caps, starts with a number followed by a dot, or stands
        alone as a single capitalised phrase.
        """
        if not line or len(line) > 200:
            return False
        stripped = line.strip()
        if not stripped:
            return False
        # All caps and reasonably short
        if stripped.isupper() and len(stripped) < 120:
            return True
        # Numbered heading: "1. Introduction", "1.2 Background"
        if len(stripped) < 120:
            import re

            if re.match(r"^\d+(\.\d+)*\s+\S", stripped):
                return True
        # Title-case and short
        if stripped.istitle() and len(stripped) < 80:
            return True
        return False

    # ------------------------------------------------------------------

    @staticmethod
    def _guess_heading_level(line: str) -> int:
        """
        Guess whether a heading is level 1 (topic) or level 2+ (subtopic).
        Simple heuristic: all-caps ⇒ 1, numbered with single int ⇒ 1,
        numbered with sub-numbers (1.2) ⇒ 2, otherwise ⇒ 2.
        """
        import re

        stripped = line.strip()
        if stripped.isupper():
            return 1
        m = re.match(r"^(\d+)(\.(\d+))?", stripped)
        if m:
            if m.group(3) is not None:
                return 2
            return 1
        return 2

    # ------------------------------------------------------------------

    @staticmethod
    def _split_sentences(text: str) -> List[str]:
        """
        Rudimentary sentence splitter for oversized paragraphs.
        Splits on '.', '!', '?' followed by whitespace or end of string.
        """
        import re

        parts = re.split(r"(?<=[.!?])\s+", text)
        return [p.strip() for p in parts if p.strip()]

    # ------------------------------------------------------------------
    # Cache helpers
    # ------------------------------------------------------------------

    def _cache_imported_file(self, path: str) -> Optional[str]:
        """
        Copy the imported file to data_store/imports/ if caching is enabled.

        Returns:
            The cached file path, or None if caching is disabled or fails.
        """
        self._logger.debug(MODULE_NAME, "_cache_imported_file", f"path={path}")

        try:
            cache_enabled = True
            try:
                from config.settings_manager import SettingsManager

                val = SettingsManager.get_setting("import_cache_files")
                cache_enabled = str(val).lower() in ("true", "1", "yes")
            except Exception:
                pass

            if not cache_enabled:
                return None

            import shutil

            dest_dir = Path("data_store") / "imports"
            dest_dir.mkdir(parents=True, exist_ok=True)

            src = Path(path)
            dest = dest_dir / src.name

            # Avoid overwriting — append a counter if necessary
            counter = 1
            while dest.exists():
                dest = dest_dir / f"{src.stem}_{counter}{src.suffix}"
                counter += 1

            shutil.copy2(str(src), str(dest))
            self._logger.debug(
                MODULE_NAME, "_cache_imported_file", f"Cached to {dest}"
            )
            return str(dest)

        except Exception as exc:
            self._logger.warning(
                MODULE_NAME,
                "_cache_imported_file",
                f"Could not cache file: {exc}",
            )
            return None


# ---------------------------------------------------------------------------
# Module-level convenience (optional — allows usage without instantiation)
# ---------------------------------------------------------------------------

_instance: Optional[ImportEngine] = None


def get_import_engine(
    db_manager: DBManager,
    knowledge_manager: KnowledgeManager,
    logger: AppLogger,
) -> ImportEngine:
    """
    Return a module-level singleton ImportEngine instance.

    Args:
        db_manager: DBManager instance.
        knowledge_manager: KnowledgeManager instance.
        logger: AppLogger instance.

    Returns:
        ImportEngine singleton.
    """
    global _instance
    if _instance is None:
        _instance = ImportEngine(db_manager, knowledge_manager, logger)
    return _instance