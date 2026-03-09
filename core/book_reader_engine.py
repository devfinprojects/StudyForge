"""
StudyForge - Book Reader Engine (M10)

Purpose: PDF book library management, page rendering, annotations, reading
         progress tracking, and knowledge-base integration.  Implements
         Book Reader Mode (Mode 2) where users read full PDF books with
         bookmarks, highlights, notes, and persistent progress.

Layer: Application (Level 6)
Dependencies: M20 (db_manager), M03 (constants), M32 (logger)
              M05 (knowledge_manager) — used by send_to_knowledge_base

Author: StudyForge
Version: 1.3.0
"""

import os
import hashlib
import traceback
from pathlib import Path
from datetime import datetime
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Any, Tuple

from config.constants import (
    ANNOTATION_TYPES,
    SUPPORTED_FORMATS,
    Result,
)
from tools.logger import AppLogger
from data.db_manager import DBManager


MODULE_NAME = "book_reader_engine"


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class BookMeta:
    """Metadata for a single book in the library."""

    book_id: int = 0
    title: str = ""
    author: str = ""
    file_path: str = ""
    file_hash: str = ""
    total_pages: int = 0
    current_page: int = 1
    reading_pct: float = 0.0
    cover_image: Optional[bytes] = None
    file_size_mb: float = 0.0
    topic_id: Optional[int] = None
    is_processed: bool = False
    added_at: str = ""
    last_read_at: Optional[str] = None


@dataclass
class AnnotationData:
    """Represents a single annotation on a book page."""

    annotation_id: int = 0
    book_id: int = 0
    page_number: int = 0
    annotation_type: str = "highlight"
    content: str = ""
    position_data: Dict[str, Any] = field(default_factory=dict)
    color: str = "#FFFF00"
    linked_question_id: Optional[int] = None
    created_at: str = ""


@dataclass
class PageResult:
    """Result of rendering a single book page."""

    page_number: int = 0
    total_pages: int = 0
    image_data: bytes = b""
    text_content: str = ""
    width: int = 0
    height: int = 0
    annotations: List[AnnotationData] = field(default_factory=list)


@dataclass
class SearchHit:
    """A single search result within a book."""

    page_number: int = 0
    snippet: str = ""
    match_count: int = 0


# ---------------------------------------------------------------------------
# Book Reader Engine
# ---------------------------------------------------------------------------

class BookReaderEngine:
    """
    Manages the PDF book library, page rendering, annotations, and
    reading progress.

    Books are stored as references in ``library_books`` (T06) with their
    metadata.  Page rendering uses PyMuPDF's ``page.get_pixmap()`` to
    produce images.  Annotations (highlights, notes, bookmarks) are
    persisted in ``book_annotations`` (T07).  Reading position is saved
    on every page change so sessions can be resumed exactly.
    """

    def __init__(
        self,
        db_manager: DBManager,
        logger: AppLogger,
    ) -> None:
        """
        Initialise the BookReaderEngine.

        Args:
            db_manager: Database manager instance (M20).
            logger:     Application logger instance (M32).
        """
        self._db = db_manager
        self._logger = logger

        # Cache of open fitz.Document handles keyed by book_id
        self._open_docs: Dict[int, Any] = {}

        # Default zoom factor (1.0 = 100 %)
        self._zoom_factor: float = 1.5

        self._logger.debug(MODULE_NAME, "__init__", "BookReaderEngine initialised")

    # ------------------------------------------------------------------
    # Library management
    # ------------------------------------------------------------------

    def add_book(self, file_path: str) -> Result:
        """
        Add a PDF file to the library.

        Extracts metadata (title, author, page count, cover thumbnail,
        file size) and stores a ``library_books`` record.  The file itself
        remains at its original location — only its path is saved.

        Args:
            file_path: Absolute or relative path to a PDF file.

        Returns:
            Result with ``data = book_id`` on success.
        """
        self._logger.debug(
            MODULE_NAME, "add_book", f"Entered with file_path={file_path}"
        )

        try:
            p = Path(file_path).resolve()

            # --- validation -------------------------------------------------
            if not p.exists():
                return Result(
                    success=False,
                    error=f"File not found: {file_path}",
                    error_code="FILE_NOT_FOUND",
                )

            if not p.is_file():
                return Result(
                    success=False,
                    error=f"Path is not a file: {file_path}",
                    error_code="NOT_A_FILE",
                )

            if p.suffix.lower() != ".pdf":
                return Result(
                    success=False,
                    error="Only PDF files can be added to the library",
                    error_code="NOT_PDF",
                )

            # --- hash & duplicate check --------------------------------------
            file_hash = self._compute_file_hash(str(p))

            existing = self._db.fetch_one(
                "SELECT id, title FROM library_books WHERE file_hash = ?",
                (file_hash,),
            )
            if existing:
                return Result(
                    success=False,
                    error=f"This book is already in the library as '{existing.get('title', '')}'",
                    error_code="DUPLICATE_BOOK",
                    data={"existing_id": existing["id"]},
                )

            # --- extract metadata via PyMuPDF --------------------------------
            try:
                import fitz
            except ImportError as exc:
                self._logger.error(
                    MODULE_NAME, "add_book", "PyMuPDF (fitz) not installed"
                )
                return Result(
                    success=False,
                    error="PyMuPDF is required. Install via: pip install PyMuPDF",
                    error_code="MISSING_DEPENDENCY",
                )

            try:
                doc = fitz.open(str(p))
            except Exception as exc:
                self._logger.error(
                    MODULE_NAME, "add_book", f"Cannot open PDF: {exc}"
                )
                return Result(
                    success=False,
                    error=f"Cannot open PDF: {exc}",
                    error_code="PDF_OPEN_ERROR",
                )

            total_pages = len(doc)
            meta = doc.metadata or {}

            title = (meta.get("title") or "").strip()
            if not title:
                title = p.stem  # fallback to filename without extension

            author = (meta.get("author") or "").strip()

            # Cover thumbnail from first page
            cover_image: Optional[bytes] = None
            try:
                if total_pages > 0:
                    first_page = doc[0]
                    pix = first_page.get_pixmap(
                        matrix=fitz.Matrix(0.3, 0.3)
                    )
                    cover_image = pix.tobytes("png")
            except Exception as cover_exc:
                self._logger.warning(
                    MODULE_NAME,
                    "add_book",
                    f"Could not generate cover thumbnail: {cover_exc}",
                )

            doc.close()

            file_size_mb = round(p.stat().st_size / (1024 * 1024), 2)
            now = datetime.utcnow().isoformat()

            # --- insert record -----------------------------------------------
            insert_res = self._db.execute(
                """
                INSERT INTO library_books
                    (title, author, file_path, file_hash, total_pages,
                     current_page, reading_pct, cover_image, file_size_mb,
                     is_processed, added_at)
                VALUES (?, ?, ?, ?, ?, 1, 0.0, ?, ?, 0, ?)
                """,
                (
                    title,
                    author,
                    str(p),
                    file_hash,
                    total_pages,
                    cover_image,
                    file_size_mb,
                    now,
                ),
            )

            if not insert_res.success:
                return insert_res

            book_id = insert_res.data.lastrowid

            self._logger.info(
                MODULE_NAME,
                "add_book",
                f"Book added: id={book_id}, title='{title}', pages={total_pages}",
            )
            return Result(success=True, data=book_id)

        except Exception as exc:
            tb = traceback.format_exc()
            self._logger.error(
                MODULE_NAME, "add_book", f"Unexpected error: {exc}",
                {"traceback": tb},
            )
            return Result(success=False, error=str(exc), error_code="UNEXPECTED_ERROR")

    # ------------------------------------------------------------------

    def remove_book(self, book_id: int) -> Result:
        """
        Remove a book from the library, including all its annotations.

        Args:
            book_id: The library_books.id to remove.

        Returns:
            Result indicating success or failure.
        """
        self._logger.debug(
            MODULE_NAME, "remove_book", f"Entered with book_id={book_id}"
        )

        try:
            book = self._db.fetch_one(
                "SELECT id, title FROM library_books WHERE id = ?", (book_id,)
            )
            if book is None:
                return Result(
                    success=False,
                    error=f"Book {book_id} not found",
                    error_code="NOT_FOUND",
                )

            # Close any open document handle
            self._close_doc(book_id)

            # Delete annotations first (child records)
            self._db.execute(
                "DELETE FROM book_annotations WHERE book_id = ?", (book_id,)
            )

            # Delete the book record
            self._db.execute(
                "DELETE FROM library_books WHERE id = ?", (book_id,)
            )

            self._logger.info(
                MODULE_NAME,
                "remove_book",
                f"Book removed: id={book_id}, title='{book.get('title', '')}'",
            )
            return Result(success=True)

        except Exception as exc:
            tb = traceback.format_exc()
            self._logger.error(
                MODULE_NAME, "remove_book", f"Error: {exc}",
                {"traceback": tb},
            )
            return Result(success=False, error=str(exc), error_code="UNEXPECTED_ERROR")

    # ------------------------------------------------------------------

    def get_library(self) -> List[dict]:
        """
        Return all books in the library as a list of dicts.

        Each dict contains all ``library_books`` columns (cover_image is
        included but may be large — callers should handle lazily).

        Returns:
            List of book dicts sorted by most-recently-read first, then
            by title.
        """
        self._logger.debug(MODULE_NAME, "get_library", "Entered")

        try:
            rows = self._db.fetch_all(
                """
                SELECT id, title, author, file_path, file_hash, total_pages,
                       current_page, reading_pct, cover_image, file_size_mb,
                       topic_id, is_processed, added_at, last_read_at
                FROM library_books
                ORDER BY
                    CASE WHEN last_read_at IS NOT NULL THEN 0 ELSE 1 END,
                    last_read_at DESC,
                    title ASC
                """,
                (),
            )
            books = [dict(r) for r in rows] if rows else []
            self._logger.debug(
                MODULE_NAME, "get_library", f"Returning {len(books)} books"
            )
            return books

        except Exception as exc:
            self._logger.error(
                MODULE_NAME, "get_library", f"Error: {exc}"
            )
            return []

    # ------------------------------------------------------------------

    def get_book(self, book_id: int) -> dict:
        """
        Return a single book's metadata.

        Args:
            book_id: The library_books.id.

        Returns:
            Dict of book data, or empty dict if not found.
        """
        self._logger.debug(
            MODULE_NAME, "get_book", f"Entered with book_id={book_id}"
        )

        try:
            row = self._db.fetch_one(
                "SELECT * FROM library_books WHERE id = ?", (book_id,)
            )
            return dict(row) if row else {}

        except Exception as exc:
            self._logger.error(
                MODULE_NAME, "get_book", f"Error: {exc}"
            )
            return {}

    # ------------------------------------------------------------------
    # Reading
    # ------------------------------------------------------------------

    def open_book(self, book_id: int) -> Result:
        """
        Open a book for reading.  Returns the last-read page rendered as
        an image together with metadata.

        Updates ``last_read_at`` on the book record.

        Args:
            book_id: The library_books.id to open.

        Returns:
            Result with data = {
                'page_image': bytes,
                'page_number': int,
                'total_pages': int,
                'title': str,
                'author': str,
                'reading_pct': float,
                'annotations': List[dict],
            }
        """
        self._logger.debug(
            MODULE_NAME, "open_book", f"Entered with book_id={book_id}"
        )

        try:
            book = self._db.fetch_one(
                "SELECT * FROM library_books WHERE id = ?", (book_id,)
            )
            if book is None:
                return Result(
                    success=False,
                    error=f"Book {book_id} not found",
                    error_code="NOT_FOUND",
                )

            file_path = book.get("file_path", "")
            if not Path(file_path).exists():
                return Result(
                    success=False,
                    error=f"PDF file not found at: {file_path}. It may have been moved or deleted.",
                    error_code="FILE_NOT_FOUND",
                )

            current_page = max(int(book.get("current_page", 1) or 1), 1)
            total_pages = int(book.get("total_pages", 0) or 0)

            # Ensure page is within range
            if current_page > total_pages and total_pages > 0:
                current_page = total_pages

            # Render the page
            page_result = self._render_page(book_id, file_path, current_page)

            # Update last_read_at
            now = datetime.utcnow().isoformat()
            self._db.execute(
                "UPDATE library_books SET last_read_at = ? WHERE id = ?",
                (now, book_id),
            )

            # Fetch annotations for this page
            annotations = self.get_annotations(book_id, current_page)

            data = {
                "page_image": page_result.image_data,
                "page_number": current_page,
                "total_pages": total_pages,
                "title": book.get("title", ""),
                "author": book.get("author", ""),
                "reading_pct": float(book.get("reading_pct", 0.0) or 0.0),
                "annotations": annotations,
                "text_content": page_result.text_content,
                "page_width": page_result.width,
                "page_height": page_result.height,
            }

            self._logger.info(
                MODULE_NAME,
                "open_book",
                f"Opened book {book_id} at page {current_page}/{total_pages}",
            )
            return Result(success=True, data=data)

        except Exception as exc:
            tb = traceback.format_exc()
            self._logger.error(
                MODULE_NAME, "open_book", f"Error: {exc}",
                {"traceback": tb},
            )
            return Result(success=False, error=str(exc), error_code="UNEXPECTED_ERROR")

    # ------------------------------------------------------------------

    def get_page(self, book_id: int, page_num: int) -> bytes:
        """
        Render a specific page of a book as a PNG image.

        Also saves the reading position (calls ``save_position``).

        Args:
            book_id:  The library_books.id.
            page_num: 1-based page number.

        Returns:
            PNG image bytes, or empty bytes on error.
        """
        self._logger.debug(
            MODULE_NAME, "get_page",
            f"Entered with book_id={book_id}, page_num={page_num}",
        )

        try:
            book = self._db.fetch_one(
                "SELECT file_path, total_pages FROM library_books WHERE id = ?",
                (book_id,),
            )
            if book is None:
                self._logger.error(
                    MODULE_NAME, "get_page", f"Book {book_id} not found"
                )
                return b""

            file_path = book.get("file_path", "")
            total_pages = int(book.get("total_pages", 0) or 0)

            if page_num < 1 or (total_pages > 0 and page_num > total_pages):
                self._logger.warning(
                    MODULE_NAME, "get_page",
                    f"Invalid page {page_num} for book with {total_pages} pages",
                )
                return b""

            page_result = self._render_page(book_id, file_path, page_num)

            # Auto-save position
            self.save_position(book_id, page_num)

            return page_result.image_data

        except Exception as exc:
            tb = traceback.format_exc()
            self._logger.error(
                MODULE_NAME, "get_page", f"Error: {exc}",
                {"traceback": tb},
            )
            return b""

    # ------------------------------------------------------------------

    def save_position(self, book_id: int, page_num: int) -> Result:
        """
        Persist the current reading position for a book.

        Updates ``current_page``, ``reading_pct``, and ``last_read_at``.

        Args:
            book_id:  The library_books.id.
            page_num: 1-based page number.

        Returns:
            Result indicating success or failure.
        """
        self._logger.debug(
            MODULE_NAME, "save_position",
            f"Entered with book_id={book_id}, page_num={page_num}",
        )

        try:
            book = self._db.fetch_one(
                "SELECT total_pages FROM library_books WHERE id = ?",
                (book_id,),
            )
            if book is None:
                return Result(
                    success=False,
                    error=f"Book {book_id} not found",
                    error_code="NOT_FOUND",
                )

            total = int(book.get("total_pages", 0) or 0)
            pct = round((page_num / max(total, 1)) * 100, 1)
            now = datetime.utcnow().isoformat()

            self._db.execute(
                """
                UPDATE library_books
                SET current_page = ?, reading_pct = ?, last_read_at = ?
                WHERE id = ?
                """,
                (page_num, pct, now, book_id),
            )

            self._logger.debug(
                MODULE_NAME, "save_position",
                f"Position saved: page {page_num}/{total} ({pct}%)",
            )
            return Result(
                success=True,
                data={"current_page": page_num, "reading_pct": pct},
            )

        except Exception as exc:
            tb = traceback.format_exc()
            self._logger.error(
                MODULE_NAME, "save_position", f"Error: {exc}",
                {"traceback": tb},
            )
            return Result(success=False, error=str(exc), error_code="UNEXPECTED_ERROR")

    # ------------------------------------------------------------------
    # Zoom
    # ------------------------------------------------------------------

    def set_zoom(self, factor: float) -> Result:
        """
        Set the rendering zoom factor.

        Args:
            factor: Zoom multiplier (e.g. 1.0 = 100 %, 2.0 = 200 %).

        Returns:
            Result indicating success.
        """
        self._logger.debug(
            MODULE_NAME, "set_zoom", f"Entered with factor={factor}"
        )

        if factor < 0.25:
            factor = 0.25
        if factor > 5.0:
            factor = 5.0

        self._zoom_factor = factor
        return Result(success=True, data={"zoom_factor": self._zoom_factor})

    # ------------------------------------------------------------------

    def get_zoom(self) -> float:
        """Return the current zoom factor."""
        return self._zoom_factor

    # ------------------------------------------------------------------
    # Annotations
    # ------------------------------------------------------------------

    def add_annotation(
        self,
        book_id: int,
        page: int,
        annotation_type: str,
        content: str = "",
        position: Optional[Dict[str, Any]] = None,
        color: str = "#FFFF00",
    ) -> Result:
        """
        Add an annotation (highlight, note, or bookmark) to a book page.

        Args:
            book_id:         The library_books.id.
            page:            1-based page number.
            annotation_type: One of 'highlight', 'note', 'bookmark'.
            content:         Text content of the note or highlighted text.
            position:        Optional dict with x, y, w, h coordinates.
            color:           Hex colour for highlight.

        Returns:
            Result with ``data = annotation_id``.
        """
        self._logger.debug(
            MODULE_NAME, "add_annotation",
            f"Entered: book={book_id}, page={page}, type={annotation_type}",
        )

        try:
            # Validate book exists
            book = self._db.fetch_one(
                "SELECT id FROM library_books WHERE id = ?", (book_id,)
            )
            if book is None:
                return Result(
                    success=False,
                    error=f"Book {book_id} not found",
                    error_code="NOT_FOUND",
                )

            # Validate annotation type
            valid_types = ("highlight", "note", "bookmark")
            if annotation_type not in valid_types:
                return Result(
                    success=False,
                    error=f"Invalid annotation type '{annotation_type}'. "
                          f"Must be one of {valid_types}",
                    error_code="INVALID_TYPE",
                )

            import json as _json

            position_json = _json.dumps(position or {}, ensure_ascii=False)
            now = datetime.utcnow().isoformat()

            insert_res = self._db.execute(
                """
                INSERT INTO book_annotations
                    (book_id, page_number, annotation_type, content,
                     position_data, color, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (book_id, page, annotation_type, content,
                 position_json, color, now),
            )

            if not insert_res.success:
                return insert_res

            annotation_id = insert_res.data.lastrowid

            self._logger.info(
                MODULE_NAME, "add_annotation",
                f"Annotation added: id={annotation_id}, type={annotation_type}, "
                f"page={page}",
            )
            return Result(success=True, data=annotation_id)

        except Exception as exc:
            tb = traceback.format_exc()
            self._logger.error(
                MODULE_NAME, "add_annotation", f"Error: {exc}",
                {"traceback": tb},
            )
            return Result(success=False, error=str(exc), error_code="UNEXPECTED_ERROR")

    # ------------------------------------------------------------------

    def get_annotations(
        self, book_id: int, page: Optional[int] = None
    ) -> List[dict]:
        """
        Retrieve annotations for a book, optionally filtered by page.

        Args:
            book_id: The library_books.id.
            page:    Optional 1-based page number.  If ``None`` returns all
                     annotations for the entire book.

        Returns:
            List of annotation dicts.
        """
        self._logger.debug(
            MODULE_NAME, "get_annotations",
            f"Entered: book={book_id}, page={page}",
        )

        try:
            import json as _json

            if page is not None:
                rows = self._db.fetch_all(
                    """
                    SELECT * FROM book_annotations
                    WHERE book_id = ? AND page_number = ?
                    ORDER BY created_at ASC
                    """,
                    (book_id, page),
                )
            else:
                rows = self._db.fetch_all(
                    """
                    SELECT * FROM book_annotations
                    WHERE book_id = ?
                    ORDER BY page_number ASC, created_at ASC
                    """,
                    (book_id,),
                )

            result: List[dict] = []
            for r in (rows or []):
                d = dict(r)
                # Parse position_data from JSON string
                pos_raw = d.get("position_data", "{}")
                if isinstance(pos_raw, str):
                    try:
                        d["position_data"] = _json.loads(pos_raw)
                    except (ValueError, TypeError):
                        d["position_data"] = {}
                result.append(d)

            self._logger.debug(
                MODULE_NAME, "get_annotations",
                f"Returning {len(result)} annotations",
            )
            return result

        except Exception as exc:
            self._logger.error(
                MODULE_NAME, "get_annotations", f"Error: {exc}"
            )
            return []

    # ------------------------------------------------------------------

    def delete_annotation(self, annotation_id: int) -> Result:
        """
        Delete a single annotation.

        Args:
            annotation_id: The book_annotations.id.

        Returns:
            Result indicating success or failure.
        """
        self._logger.debug(
            MODULE_NAME, "delete_annotation",
            f"Entered with annotation_id={annotation_id}",
        )

        try:
            existing = self._db.fetch_one(
                "SELECT id FROM book_annotations WHERE id = ?",
                (annotation_id,),
            )
            if existing is None:
                return Result(
                    success=False,
                    error=f"Annotation {annotation_id} not found",
                    error_code="NOT_FOUND",
                )

            self._db.execute(
                "DELETE FROM book_annotations WHERE id = ?",
                (annotation_id,),
            )

            self._logger.info(
                MODULE_NAME, "delete_annotation",
                f"Annotation {annotation_id} deleted",
            )
            return Result(success=True)

        except Exception as exc:
            tb = traceback.format_exc()
            self._logger.error(
                MODULE_NAME, "delete_annotation", f"Error: {exc}",
                {"traceback": tb},
            )
            return Result(success=False, error=str(exc), error_code="UNEXPECTED_ERROR")

    # ------------------------------------------------------------------

    def get_all_highlights(self, book_id: int) -> List[dict]:
        """
        Return all highlight annotations for a book (convenience wrapper
        used by AI question generation from highlights — I20).

        Args:
            book_id: The library_books.id.

        Returns:
            List of highlight annotation dicts.
        """
        self._logger.debug(
            MODULE_NAME, "get_all_highlights",
            f"Entered with book_id={book_id}",
        )

        try:
            rows = self._db.fetch_all(
                """
                SELECT * FROM book_annotations
                WHERE book_id = ? AND annotation_type = 'highlight'
                ORDER BY page_number ASC, created_at ASC
                """,
                (book_id,),
            )
            return [dict(r) for r in rows] if rows else []

        except Exception as exc:
            self._logger.error(
                MODULE_NAME, "get_all_highlights", f"Error: {exc}"
            )
            return []

    # ------------------------------------------------------------------

    def get_bookmarks(self, book_id: int) -> List[dict]:
        """
        Return all bookmark annotations for a book.

        Args:
            book_id: The library_books.id.

        Returns:
            List of bookmark annotation dicts.
        """
        self._logger.debug(
            MODULE_NAME, "get_bookmarks",
            f"Entered with book_id={book_id}",
        )

        try:
            rows = self._db.fetch_all(
                """
                SELECT * FROM book_annotations
                WHERE book_id = ? AND annotation_type = 'bookmark'
                ORDER BY page_number ASC
                """,
                (book_id,),
            )
            return [dict(r) for r in rows] if rows else []

        except Exception as exc:
            self._logger.error(
                MODULE_NAME, "get_bookmarks", f"Error: {exc}"
            )
            return []

    # ------------------------------------------------------------------
    # Knowledge-base integration
    # ------------------------------------------------------------------

    def send_to_knowledge_base(
        self, annotation_id: int, subtopic_id: int
    ) -> Result:
        """
        Export a highlighted text annotation to the knowledge base as a
        new ``content_block``.

        Args:
            annotation_id: The book_annotations.id (must be a highlight).
            subtopic_id:   Target subtopic_id in the knowledge hierarchy.

        Returns:
            Result with ``data = block_id`` on success.
        """
        self._logger.debug(
            MODULE_NAME, "send_to_knowledge_base",
            f"Entered: annotation_id={annotation_id}, subtopic_id={subtopic_id}",
        )

        try:
            ann = self._db.fetch_one(
                "SELECT * FROM book_annotations WHERE id = ?",
                (annotation_id,),
            )
            if ann is None:
                return Result(
                    success=False,
                    error=f"Annotation {annotation_id} not found",
                    error_code="NOT_FOUND",
                )

            content = ann.get("content", "")
            if not content or not content.strip():
                return Result(
                    success=False,
                    error="Annotation has no text content to export",
                    error_code="EMPTY_CONTENT",
                )

            book_id = ann.get("book_id")
            page_number = ann.get("page_number")

            # Look up the import_history id for this book (if it was imported)
            source_file_id = None
            if book_id:
                book = self._db.fetch_one(
                    "SELECT file_path FROM library_books WHERE id = ?",
                    (book_id,),
                )
                if book:
                    ih = self._db.fetch_one(
                        "SELECT id FROM import_history WHERE file_path = ? LIMIT 1",
                        (book.get("file_path", ""),),
                    )
                    if ih:
                        source_file_id = ih["id"]

            # Import KnowledgeManager lazily to avoid circular import at module
            # level (M10 is Level 6, M05 is Level 4 — safe direction)
            from core.knowledge_manager import KnowledgeManager

            # We need an instance — try to get one from the module-level cache
            # if available, otherwise build a lightweight one
            try:
                from core.knowledge_manager import get_knowledge_manager
                km = get_knowledge_manager(self._db, self._logger)
            except (ImportError, TypeError):
                km = KnowledgeManager(self._db, self._logger)

            result = km.create_content_block(
                subtopic_id=subtopic_id,
                text=content.strip(),
                content_type="text",
                source_id=source_file_id,
                page=page_number,
            )

            if result.success:
                self._logger.info(
                    MODULE_NAME, "send_to_knowledge_base",
                    f"Highlight exported as content block {result.data}",
                )

            return result

        except Exception as exc:
            tb = traceback.format_exc()
            self._logger.error(
                MODULE_NAME, "send_to_knowledge_base", f"Error: {exc}",
                {"traceback": tb},
            )
            return Result(success=False, error=str(exc), error_code="UNEXPECTED_ERROR")

    # ------------------------------------------------------------------
    # In-book search
    # ------------------------------------------------------------------

    def search_in_book(
        self, book_id: int, query: str
    ) -> List[Dict[str, Any]]:
        """
        Search for *query* in every page of the book, returning matching
        pages with text snippets.

        Args:
            book_id: The library_books.id.
            query:   The search string.

        Returns:
            List of dicts with keys: ``page``, ``snippet``, ``match_count``.
        """
        self._logger.debug(
            MODULE_NAME, "search_in_book",
            f"Entered: book_id={book_id}, query='{query}'",
        )

        if not query or not query.strip():
            return []

        try:
            book = self._db.fetch_one(
                "SELECT file_path, total_pages FROM library_books WHERE id = ?",
                (book_id,),
            )
            if book is None:
                self._logger.error(
                    MODULE_NAME, "search_in_book", f"Book {book_id} not found"
                )
                return []

            file_path = book.get("file_path", "")
            if not Path(file_path).exists():
                self._logger.error(
                    MODULE_NAME, "search_in_book",
                    f"File not found: {file_path}",
                )
                return []

            try:
                import fitz
            except ImportError:
                self._logger.error(
                    MODULE_NAME, "search_in_book",
                    "PyMuPDF not installed",
                )
                return []

            doc = self._get_or_open_doc(book_id, file_path)
            if doc is None:
                return []

            query_lower = query.lower().strip()
            results: List[Dict[str, Any]] = []

            for page_idx in range(len(doc)):
                try:
                    page = doc[page_idx]
                    text = page.get_text("text")
                    if not text:
                        continue

                    text_lower = text.lower()
                    count = text_lower.count(query_lower)
                    if count == 0:
                        continue

                    # Build snippet around first occurrence
                    pos = text_lower.find(query_lower)
                    start = max(pos - 60, 0)
                    end = min(pos + len(query) + 60, len(text))
                    snippet = text[start:end].replace("\n", " ").strip()
                    if start > 0:
                        snippet = "..." + snippet
                    if end < len(text):
                        snippet = snippet + "..."

                    results.append({
                        "page": page_idx + 1,
                        "snippet": snippet,
                        "match_count": count,
                    })

                except Exception as page_exc:
                    self._logger.warning(
                        MODULE_NAME, "search_in_book",
                        f"Error searching page {page_idx + 1}: {page_exc}",
                    )

            self._logger.info(
                MODULE_NAME, "search_in_book",
                f"Found {len(results)} pages matching '{query}'",
            )
            return results

        except Exception as exc:
            tb = traceback.format_exc()
            self._logger.error(
                MODULE_NAME, "search_in_book", f"Error: {exc}",
                {"traceback": tb},
            )
            return []

    # ------------------------------------------------------------------
    # Book metadata editing
    # ------------------------------------------------------------------

    def update_book_metadata(
        self,
        book_id: int,
        title: Optional[str] = None,
        author: Optional[str] = None,
        topic_id: Optional[int] = None,
    ) -> Result:
        """
        Update editable metadata fields on a book.

        Args:
            book_id:  The library_books.id.
            title:    New title (or None to keep current).
            author:   New author (or None to keep current).
            topic_id: New associated topic (or None to keep current).

        Returns:
            Result indicating success or failure.
        """
        self._logger.debug(
            MODULE_NAME, "update_book_metadata",
            f"Entered: book_id={book_id}",
        )

        try:
            book = self._db.fetch_one(
                "SELECT id FROM library_books WHERE id = ?", (book_id,)
            )
            if book is None:
                return Result(
                    success=False,
                    error=f"Book {book_id} not found",
                    error_code="NOT_FOUND",
                )

            updates: List[str] = []
            params: List[Any] = []

            if title is not None:
                updates.append("title = ?")
                params.append(title.strip())

            if author is not None:
                updates.append("author = ?")
                params.append(author.strip())

            if topic_id is not None:
                updates.append("topic_id = ?")
                params.append(topic_id)

            if not updates:
                return Result(success=True, warnings=["No fields to update"])

            params.append(book_id)
            sql = f"UPDATE library_books SET {', '.join(updates)} WHERE id = ?"

            self._db.execute(sql, tuple(params))

            self._logger.info(
                MODULE_NAME, "update_book_metadata",
                f"Book {book_id} metadata updated: {updates}",
            )
            return Result(success=True)

        except Exception as exc:
            tb = traceback.format_exc()
            self._logger.error(
                MODULE_NAME, "update_book_metadata", f"Error: {exc}",
                {"traceback": tb},
            )
            return Result(success=False, error=str(exc), error_code="UNEXPECTED_ERROR")

    # ------------------------------------------------------------------
    # Library search & sort helpers
    # ------------------------------------------------------------------

    def search_library(self, query: str) -> List[dict]:
        """
        Search books by title or author.

        Args:
            query: Search string (case-insensitive partial match).

        Returns:
            List of matching book dicts.
        """
        self._logger.debug(
            MODULE_NAME, "search_library", f"Entered with query='{query}'"
        )

        try:
            pattern = f"%{query}%"
            rows = self._db.fetch_all(
                """
                SELECT id, title, author, file_path, total_pages,
                       current_page, reading_pct, file_size_mb,
                       added_at, last_read_at
                FROM library_books
                WHERE title LIKE ? OR author LIKE ?
                ORDER BY title ASC
                """,
                (pattern, pattern),
            )
            return [dict(r) for r in rows] if rows else []

        except Exception as exc:
            self._logger.error(
                MODULE_NAME, "search_library", f"Error: {exc}"
            )
            return []

    # ------------------------------------------------------------------

    def get_text_for_page(self, book_id: int, page_num: int) -> str:
        """
        Extract plain text from a specific page without rendering an image.
        Useful for annotation text extraction and question generation.

        Args:
            book_id:  The library_books.id.
            page_num: 1-based page number.

        Returns:
            Page text, or empty string on error.
        """
        self._logger.debug(
            MODULE_NAME, "get_text_for_page",
            f"Entered: book_id={book_id}, page_num={page_num}",
        )

        try:
            book = self._db.fetch_one(
                "SELECT file_path FROM library_books WHERE id = ?",
                (book_id,),
            )
            if book is None:
                return ""

            file_path = book.get("file_path", "")
            if not Path(file_path).exists():
                return ""

            try:
                import fitz
            except ImportError:
                return ""

            doc = self._get_or_open_doc(book_id, file_path)
            if doc is None or page_num < 1 or page_num > len(doc):
                return ""

            page = doc[page_num - 1]
            return page.get_text("text") or ""

        except Exception as exc:
            self._logger.error(
                MODULE_NAME, "get_text_for_page", f"Error: {exc}"
            )
            return ""

    # ------------------------------------------------------------------

    def get_text_for_range(
        self, book_id: int, start_page: int, end_page: int
    ) -> str:
        """
        Extract concatenated text for a range of pages.

        Args:
            book_id:    The library_books.id.
            start_page: 1-based start page (inclusive).
            end_page:   1-based end page (inclusive).

        Returns:
            Combined text of all pages in range.
        """
        self._logger.debug(
            MODULE_NAME, "get_text_for_range",
            f"Entered: book={book_id}, pages={start_page}-{end_page}",
        )

        parts: List[str] = []
        for pg in range(start_page, end_page + 1):
            text = self.get_text_for_page(book_id, pg)
            if text.strip():
                parts.append(text)

        return "\n\n".join(parts)

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------

    def close_all(self) -> None:
        """Close all cached PyMuPDF document handles."""
        self._logger.debug(MODULE_NAME, "close_all", "Entered")

        for bid in list(self._open_docs.keys()):
            self._close_doc(bid)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _render_page(
        self, book_id: int, file_path: str, page_num: int
    ) -> PageResult:
        """
        Render a single page to PNG bytes using PyMuPDF, including highlights.

        Args:
            book_id:   The library_books.id (for doc caching).
            file_path: Absolute file path to the PDF.
            page_num:  1-based page number.

        Returns:
            A ``PageResult`` with image data, text, and dimensions.
        """
        import fitz

        doc = self._get_or_open_doc(book_id, file_path)
        if doc is None:
            return PageResult(page_number=page_num)

        total_pages = len(doc)
        idx = max(min(page_num - 1, total_pages - 1), 0)

        page = doc[idx]

        # Draw highlights if any
        annotations = self.get_annotations(book_id, page_num)
        for ann in annotations:
            if ann.get("annotation_type") == "highlight":
                pos = ann.get("position_data", {})
                if pos and all(k in pos for k in ("x", "y", "w", "h")):
                    # Map canvas coords back if they were stored that way,
                    # but usually we want PDF coords.
                    # For MVP, we'll just draw what we have if it matches.
                    try:
                        rect = fitz.Rect(pos["x"], pos["y"], pos["x"] + pos["w"], pos["y"] + pos["h"])
                        page.add_highlight_annot(rect)
                    except Exception:
                        pass

        zoom = self._zoom_factor
        mat = fitz.Matrix(zoom, zoom)
        pix = page.get_pixmap(matrix=mat)

        image_data = pix.tobytes("png")
        text_content = page.get_text("text") or ""
        width = pix.width
        height = pix.height

        return PageResult(
            page_number=page_num,
            total_pages=total_pages,
            image_data=image_data,
            text_content=text_content,
            width=width,
            height=height,
        )

    # ------------------------------------------------------------------

    def _get_or_open_doc(self, book_id: int, file_path: str) -> Any:
        """
        Return a cached fitz.Document or open a new one and cache it.

        Args:
            book_id:   Key for the internal cache.
            file_path: PDF file path.

        Returns:
            A ``fitz.Document`` instance, or None on failure.
        """
        if book_id in self._open_docs:
            doc = self._open_docs[book_id]
            # Verify the doc is still usable
            try:
                _ = len(doc)
                return doc
            except Exception:
                # Stale handle — reopen
                self._close_doc(book_id)

        try:
            import fitz
            doc = fitz.open(file_path)
            self._open_docs[book_id] = doc
            return doc
        except Exception as exc:
            self._logger.error(
                MODULE_NAME, "_get_or_open_doc",
                f"Cannot open PDF: {exc}",
            )
            return None

    # ------------------------------------------------------------------

    def _close_doc(self, book_id: int) -> None:
        """Close and remove a cached document handle."""
        doc = self._open_docs.pop(book_id, None)
        if doc is not None:
            try:
                doc.close()
            except Exception:
                pass

    # ------------------------------------------------------------------

    @staticmethod
    def _compute_file_hash(path: str) -> str:
        """Compute SHA-256 hash of a file in 64 KiB chunks."""
        sha = hashlib.sha256()
        with open(path, "rb") as fh:
            while True:
                chunk = fh.read(65536)
                if not chunk:
                    break
                sha.update(chunk)
        return sha.hexdigest()


# ---------------------------------------------------------------------------
# Module-level convenience
# ---------------------------------------------------------------------------

_instance: Optional[BookReaderEngine] = None


def get_book_reader_engine(
    db_manager: DBManager,
    logger: AppLogger,
) -> BookReaderEngine:
    """
    Return a module-level singleton ``BookReaderEngine`` instance.

    Args:
        db_manager: DBManager instance.
        logger:     AppLogger instance.

    Returns:
        BookReaderEngine singleton.
    """
    global _instance
    if _instance is None:
        _instance = BookReaderEngine(db_manager, logger)
    return _instance