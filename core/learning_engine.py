"""
StudyForge - Learning Engine (M09)

Purpose: Sequential reading of organized content for absorption and progress
         tracking.  Implements Learning Mode (Mode 1) where users read content
         block by block through the Topic → Subtopic → Content hierarchy,
         marking blocks as read / understood / highlighted, with reading-time
         estimation and session logging.

Layer: Application (Level 6)
Dependencies: M05 (knowledge_manager), M20 (db_manager), M03 (constants), M32 (logger)

Author: StudyForge
Version: 1.3.0
"""

import traceback
from datetime import datetime
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Any, Tuple

from config.constants import (
    READING_WPM,
    CONTENT_TYPES,
    DEFAULT_SETTINGS,
    )
from tools.logger import Result, AppLogger
from data.db_manager import DBManager
from core.knowledge_manager import KnowledgeManager


MODULE_NAME = "learning_engine"


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class TopicProgress:
    """Aggregated progress information for a single topic."""

    topic_id: int = 0
    topic_name: str = ""
    description: str = ""
    color_code: str = "#4A90D9"
    total_subtopics: int = 0
    completed_subtopics: int = 0
    total_blocks: int = 0
    read_blocks: int = 0
    understood_blocks: int = 0
    progress_pct: float = 0.0
    last_accessed_at: Optional[str] = None


@dataclass
class SubtopicProgress:
    """Aggregated progress information for a single subtopic."""

    subtopic_id: int = 0
    subtopic_name: str = ""
    topic_id: int = 0
    description: str = ""
    total_blocks: int = 0
    read_blocks: int = 0
    understood_blocks: int = 0
    progress_pct: float = 0.0
    mastery_pct: float = 0.0
    reading_time_remaining_min: int = 0
    last_accessed_at: Optional[str] = None


@dataclass
class ContentBlockView:
    """A content block with its reading state for display in learning mode."""

    block_id: int = 0
    subtopic_id: int = 0
    content_type: str = "text"
    content_text: str = ""
    summary: str = ""
    page_number: Optional[int] = None
    sort_order: int = 0
    is_highlighted: bool = False
    is_understood: bool = False
    is_read: bool = False
    tags: List[str] = field(default_factory=list)
    source_file: Optional[str] = None
    word_count: int = 0
    estimated_read_time_sec: int = 0


@dataclass
class LearningSession:
    """Tracks an active learning session in memory."""

    subtopic_id: int = 0
    blocks: List[ContentBlockView] = field(default_factory=list)
    current_index: int = 0
    started_at: str = ""
    blocks_read_this_session: int = 0
    blocks_understood_this_session: int = 0
    total_time_sec: int = 0


# ---------------------------------------------------------------------------
# Learning Engine
# ---------------------------------------------------------------------------

class LearningEngine:
    """
    Implements Learning Mode (Mode 1).

    Provides sequential, block-by-block reading of organised content with
    progress tracking at both the subtopic and topic level.  Supports
    marking blocks as read / understood / highlighted, adding notes,
    estimating remaining reading time (I14), and persisting progress
    across sessions.

    All progress is stored in the ``learning_progress`` table (T12)
    and individual ``content_blocks`` records (T04).
    """

    def __init__(
        self,
        db_manager: DBManager,
        knowledge_manager: KnowledgeManager,
        logger: AppLogger,
    ) -> None:
        """
        Initialise the LearningEngine.

        Args:
            db_manager:  Database manager instance (M20).
            knowledge_manager:  Knowledge manager instance (M05).
            logger:  Application logger instance (M32).
        """
        self._db = db_manager
        self._km = knowledge_manager
        self._logger = logger
        self._active_session: Optional[LearningSession] = None
        self._reading_wpm: int = self._resolve_reading_wpm()

        self._logger.debug(MODULE_NAME, "__init__", "LearningEngine initialised")

    # ------------------------------------------------------------------
    # Topic-level queries
    # ------------------------------------------------------------------

    def get_learning_topics(self) -> List[TopicProgress]:
        """
        Return every topic together with aggregated reading-progress data
        suitable for the topic-selection screen.

        Returns:
            List of ``TopicProgress`` objects sorted by ``sort_order``.
        """
        self._logger.debug(MODULE_NAME, "get_learning_topics", "Entered")

        try:
            topics = self._db.fetch_all(
                "SELECT * FROM topics ORDER BY sort_order ASC, name ASC",
                (),
            )

            if not topics:
                self._logger.info(
                    MODULE_NAME, "get_learning_topics", "No topics found"
                )
                return []

            result: List[TopicProgress] = []

            for t in topics:
                topic_id = t["id"]

                # Aggregate block counts across all subtopics
                agg = self._db.fetch_one(
                    """
                    SELECT
                        COUNT(cb.id) AS total_blocks,
                        SUM(CASE WHEN lp_read.block_id IS NOT NULL THEN 1 ELSE
                            CASE WHEN cb.is_understood = 1 THEN 1 ELSE 0 END
                        END) AS read_blocks,
                        SUM(CASE WHEN cb.is_understood = 1 THEN 1 ELSE 0 END) AS understood_blocks
                    FROM content_blocks cb
                    JOIN subtopics st ON cb.subtopic_id = st.id
                    LEFT JOIN (
                        SELECT DISTINCT block_id FROM _learning_read_blocks
                    ) lp_read ON lp_read.block_id = cb.id
                    WHERE st.topic_id = ?
                    """,
                    (topic_id,),
                )

                # Fallback — the helper table may not exist; use learning_progress
                if agg is None or agg.get("total_blocks") is None:
                    agg = self._aggregate_topic_progress_fallback(topic_id)

                total_blocks = int(agg.get("total_blocks", 0) or 0)
                read_blocks = int(agg.get("read_blocks", 0) or 0)
                understood_blocks = int(agg.get("understood_blocks", 0) or 0)

                # Subtopic counts
                sub_counts = self._db.fetch_one(
                    """
                    SELECT
                        COUNT(id) AS total_subs,
                        SUM(CASE WHEN mastery_pct >= 100.0 THEN 1 ELSE 0 END) AS done_subs
                    FROM subtopics WHERE topic_id = ?
                    """,
                    (topic_id,),
                )
                total_subs = int((sub_counts or {}).get("total_subs", 0) or 0)
                done_subs = int((sub_counts or {}).get("done_subs", 0) or 0)

                progress_pct = 0.0
                if total_blocks > 0:
                    progress_pct = round((read_blocks / total_blocks) * 100, 1)

                # Last accessed
                last_row = self._db.fetch_one(
                    """
                    SELECT MAX(lp.last_accessed_at) AS last_at
                    FROM learning_progress lp
                    JOIN subtopics st ON lp.subtopic_id = st.id
                    WHERE st.topic_id = ?
                    """,
                    (topic_id,),
                )
                last_at = (last_row or {}).get("last_at")

                tp = TopicProgress(
                    topic_id=topic_id,
                    topic_name=t.get("name", ""),
                    description=t.get("description", ""),
                    color_code=t.get("color_code", "#4A90D9"),
                    total_subtopics=total_subs,
                    completed_subtopics=done_subs,
                    total_blocks=total_blocks,
                    read_blocks=read_blocks,
                    understood_blocks=understood_blocks,
                    progress_pct=progress_pct,
                    last_accessed_at=last_at,
                )
                result.append(tp)

            self._logger.debug(
                MODULE_NAME,
                "get_learning_topics",
                f"Returning {len(result)} topics",
            )
            return result

        except Exception as exc:
            tb = traceback.format_exc()
            self._logger.error(
                MODULE_NAME,
                "get_learning_topics",
                f"Error: {exc}",
                {"traceback": tb},
            )
            return []

    # ------------------------------------------------------------------
    # Subtopic-level queries
    # ------------------------------------------------------------------

    def get_learning_subtopics(self, topic_id: int) -> List[SubtopicProgress]:
        """
        Return every subtopic under *topic_id* with per-subtopic progress.

        Args:
            topic_id: The parent topic id.

        Returns:
            List of ``SubtopicProgress`` objects sorted by ``sort_order``.
        """
        self._logger.debug(
            MODULE_NAME,
            "get_learning_subtopics",
            f"Entered with topic_id={topic_id}",
        )

        try:
            subtopics = self._db.fetch_all(
                "SELECT * FROM subtopics WHERE topic_id = ? ORDER BY sort_order ASC, name ASC",
                (topic_id,),
            )

            if not subtopics:
                self._logger.info(
                    MODULE_NAME,
                    "get_learning_subtopics",
                    f"No subtopics for topic {topic_id}",
                )
                return []

            result: List[SubtopicProgress] = []

            for st in subtopics:
                sid = st["id"]

                # Ensure learning_progress row exists
                self._ensure_learning_progress(sid)

                lp = self._db.fetch_one(
                    "SELECT * FROM learning_progress WHERE subtopic_id = ?",
                    (sid,),
                )

                total_b = int((lp or {}).get("total_blocks", 0) or 0)
                read_b = int((lp or {}).get("read_blocks", 0) or 0)
                understood_b = int((lp or {}).get("understood_blocks", 0) or 0)
                pct = float((lp or {}).get("progress_pct", 0.0) or 0.0)
                last_at = (lp or {}).get("last_accessed_at")

                # Reading time estimate
                unread_count = max(total_b - read_b, 0)
                remaining_min = self._estimate_reading_minutes_for_blocks(sid, unread_count)

                sp = SubtopicProgress(
                    subtopic_id=sid,
                    subtopic_name=st.get("name", ""),
                    topic_id=topic_id,
                    description=st.get("description", ""),
                    total_blocks=total_b,
                    read_blocks=read_b,
                    understood_blocks=understood_b,
                    progress_pct=pct,
                    mastery_pct=float(st.get("mastery_pct", 0.0) or 0.0),
                    reading_time_remaining_min=remaining_min,
                    last_accessed_at=last_at,
                )
                result.append(sp)

            self._logger.debug(
                MODULE_NAME,
                "get_learning_subtopics",
                f"Returning {len(result)} subtopics",
            )
            return result

        except Exception as exc:
            tb = traceback.format_exc()
            self._logger.error(
                MODULE_NAME,
                "get_learning_subtopics",
                f"Error: {exc}",
                {"traceback": tb},
            )
            return []

    # ------------------------------------------------------------------
    # Content sequence
    # ------------------------------------------------------------------

    def get_content_sequence(self, subtopic_id: int) -> List[ContentBlockView]:
        """
        Return an ordered list of content blocks for sequential reading.

        Each block carries its read/understood/highlighted state so the UI
        can render progress indicators.

        Args:
            subtopic_id: The subtopic to read.

        Returns:
            List of ``ContentBlockView`` objects in ``sort_order``.
        """
        self._logger.debug(
            MODULE_NAME,
            "get_content_sequence",
            f"Entered with subtopic_id={subtopic_id}",
        )

        try:
            self._ensure_learning_progress(subtopic_id)

            rows = self._db.fetch_all(
                """
                SELECT cb.*,
                       ih.file_name AS source_file_name
                FROM content_blocks cb
                LEFT JOIN import_history ih ON cb.source_file_id = ih.id
                WHERE cb.subtopic_id = ?
                ORDER BY cb.sort_order ASC, cb.id ASC
                """,
                (subtopic_id,),
            )

            if not rows:
                self._logger.info(
                    MODULE_NAME,
                    "get_content_sequence",
                    f"No content for subtopic {subtopic_id}",
                )
                return []

            # Determine which blocks have been read
            lp = self._db.fetch_one(
                "SELECT read_blocks FROM learning_progress WHERE subtopic_id = ?",
                (subtopic_id,),
            )
            read_count = int((lp or {}).get("read_blocks", 0) or 0)

            blocks: List[ContentBlockView] = []

            for idx, row in enumerate(rows):
                tags = self._parse_json_safe(row.get("tags", "[]"))
                text = row.get("content_text", "")
                wc = len(text.split()) if text else 0
                est_sec = int((wc / max(self._reading_wpm, 1)) * 60)

                is_read = idx < read_count
                is_understood = bool(row.get("is_understood", 0))
                # If understood, it's implicitly read
                if is_understood:
                    is_read = True

                bv = ContentBlockView(
                    block_id=row["id"],
                    subtopic_id=subtopic_id,
                    content_type=row.get("content_type", "text"),
                    content_text=text,
                    summary=row.get("summary", ""),
                    page_number=row.get("page_number"),
                    sort_order=row.get("sort_order", 0),
                    is_highlighted=bool(row.get("is_highlighted", 0)),
                    is_understood=is_understood,
                    is_read=is_read,
                    tags=tags if isinstance(tags, list) else [],
                    source_file=row.get("source_file_name"),
                    word_count=wc,
                    estimated_read_time_sec=est_sec,
                )
                blocks.append(bv)

            self._logger.debug(
                MODULE_NAME,
                "get_content_sequence",
                f"Returning {len(blocks)} blocks",
            )
            return blocks

        except Exception as exc:
            tb = traceback.format_exc()
            self._logger.error(
                MODULE_NAME,
                "get_content_sequence",
                f"Error: {exc}",
                {"traceback": tb},
            )
            return []

    # ------------------------------------------------------------------
    # Block-level actions
    # ------------------------------------------------------------------

    def mark_block_read(self, block_id: int) -> Result:
        """
        Mark a single content block as read and update learning progress.

        Args:
            block_id: The content_blocks.id to mark.

        Returns:
            Result indicating success or failure.
        """
        self._logger.debug(
            MODULE_NAME, "mark_block_read", f"Entered with block_id={block_id}"
        )

        try:
            block = self._db.fetch_one(
                "SELECT * FROM content_blocks WHERE id = ?", (block_id,)
            )
            if block is None:
                return Result(
                    success=False,
                    error=f"Content block {block_id} not found",
                    error_code="NOT_FOUND",
                )

            subtopic_id = block["subtopic_id"]
            self._ensure_learning_progress(subtopic_id)

            # Increment read_blocks in learning_progress (idempotent check)
            lp = self._db.fetch_one(
                "SELECT * FROM learning_progress WHERE subtopic_id = ?",
                (subtopic_id,),
            )

            total_blocks = int((lp or {}).get("total_blocks", 0) or 0)
            read_blocks = int((lp or {}).get("read_blocks", 0) or 0)

            # Count actual position of this block
            block_order_row = self._db.fetch_one(
                """
                SELECT COUNT(*) AS pos FROM content_blocks
                WHERE subtopic_id = ? AND (sort_order < ? OR (sort_order = ? AND id <= ?))
                """,
                (subtopic_id, block.get("sort_order", 0), block.get("sort_order", 0), block_id),
            )
            block_position = int((block_order_row or {}).get("pos", 0) or 0)

            new_read = max(read_blocks, block_position)
            if total_blocks <= 0:
                total_blocks = self._count_blocks(subtopic_id)

            new_pct = round((new_read / max(total_blocks, 1)) * 100, 1)
            now = datetime.utcnow().isoformat()

            self._db.execute(
                """
                UPDATE learning_progress
                SET read_blocks = ?, progress_pct = ?, last_accessed_at = ?
                WHERE subtopic_id = ?
                """,
                (new_read, new_pct, now, subtopic_id),
            )

            # Track in active session
            if (
                self._active_session
                and self._active_session.subtopic_id == subtopic_id
            ):
                self._active_session.blocks_read_this_session += 1

            # Update study streak
            self._update_study_streak("learning", blocks_read=1)

            self._logger.info(
                MODULE_NAME,
                "mark_block_read",
                f"Block {block_id} marked read — subtopic {subtopic_id} "
                f"progress: {new_read}/{total_blocks} ({new_pct}%)",
            )
            return Result(success=True, data={"progress_pct": new_pct})

        except Exception as exc:
            tb = traceback.format_exc()
            self._logger.error(
                MODULE_NAME,
                "mark_block_read",
                f"Error: {exc}",
                {"traceback": tb},
            )
            return Result(success=False, error=str(exc), error_code="UNEXPECTED_ERROR")

    # ------------------------------------------------------------------

    def mark_block_understood(self, block_id: int) -> Result:
        """
        Mark a content block as understood.  Also marks it as read if it
        was not already.  Updates both the ``content_blocks`` row and the
        ``learning_progress`` row.

        Args:
            block_id: The content_blocks.id to mark.

        Returns:
            Result indicating success or failure.
        """
        self._logger.debug(
            MODULE_NAME,
            "mark_block_understood",
            f"Entered with block_id={block_id}",
        )

        try:
            block = self._db.fetch_one(
                "SELECT * FROM content_blocks WHERE id = ?", (block_id,)
            )
            if block is None:
                return Result(
                    success=False,
                    error=f"Content block {block_id} not found",
                    error_code="NOT_FOUND",
                )

            subtopic_id = block["subtopic_id"]

            # Update the block itself
            now = datetime.utcnow().isoformat()
            self._db.execute(
                "UPDATE content_blocks SET is_understood = 1 WHERE id = ?",
                (block_id,),
            )

            # Also ensure it is marked as read
            self.mark_block_read(block_id)

            # Recount understood blocks
            understood_row = self._db.fetch_one(
                """
                SELECT COUNT(*) AS cnt FROM content_blocks
                WHERE subtopic_id = ? AND is_understood = 1
                """,
                (subtopic_id,),
            )
            understood_count = int((understood_row or {}).get("cnt", 0) or 0)

            self._db.execute(
                """
                UPDATE learning_progress
                SET understood_blocks = ?, last_accessed_at = ?
                WHERE subtopic_id = ?
                """,
                (understood_count, now, subtopic_id),
            )

            # Update subtopic mastery
            total = self._count_blocks(subtopic_id)
            mastery = round((understood_count / max(total, 1)) * 100, 1)
            self._db.execute(
                "UPDATE subtopics SET mastery_pct = ?, updated_at = ? WHERE id = ?",
                (mastery, now, subtopic_id),
            )

            # Track session
            if (
                self._active_session
                and self._active_session.subtopic_id == subtopic_id
            ):
                self._active_session.blocks_understood_this_session += 1

            self._logger.info(
                MODULE_NAME,
                "mark_block_understood",
                f"Block {block_id} marked understood — mastery {mastery}%",
            )
            return Result(
                success=True,
                data={"understood_count": understood_count, "mastery_pct": mastery},
            )

        except Exception as exc:
            tb = traceback.format_exc()
            self._logger.error(
                MODULE_NAME,
                "mark_block_understood",
                f"Error: {exc}",
                {"traceback": tb},
            )
            return Result(success=False, error=str(exc), error_code="UNEXPECTED_ERROR")

    # ------------------------------------------------------------------

    def highlight_block(self, block_id: int, highlighted: bool = True) -> Result:
        """
        Toggle the highlight flag on a content block.

        Args:
            block_id:    The content_blocks.id.
            highlighted: True to highlight, False to remove highlight.

        Returns:
            Result indicating success or failure.
        """
        self._logger.debug(
            MODULE_NAME,
            "highlight_block",
            f"Entered with block_id={block_id}, highlighted={highlighted}",
        )

        try:
            block = self._db.fetch_one(
                "SELECT id FROM content_blocks WHERE id = ?", (block_id,)
            )
            if block is None:
                return Result(
                    success=False,
                    error=f"Content block {block_id} not found",
                    error_code="NOT_FOUND",
                )

            self._db.execute(
                "UPDATE content_blocks SET is_highlighted = ? WHERE id = ?",
                (1 if highlighted else 0, block_id),
            )

            self._logger.info(
                MODULE_NAME,
                "highlight_block",
                f"Block {block_id} highlight={'on' if highlighted else 'off'}",
            )
            return Result(success=True)

        except Exception as exc:
            tb = traceback.format_exc()
            self._logger.error(
                MODULE_NAME,
                "highlight_block",
                f"Error: {exc}",
                {"traceback": tb},
            )
            return Result(success=False, error=str(exc), error_code="UNEXPECTED_ERROR")

    # ------------------------------------------------------------------

    def add_note_to_block(self, block_id: int, note_text: str) -> Result:
        """
        Append a user note to a content block's tags array.

        Args:
            block_id:  The content_blocks.id.
            note_text: The note content.

        Returns:
            Result indicating success or failure.
        """
        self._logger.debug(
            MODULE_NAME,
            "add_note_to_block",
            f"Entered with block_id={block_id}",
        )

        try:
            block = self._db.fetch_one(
                "SELECT id, tags FROM content_blocks WHERE id = ?", (block_id,)
            )
            if block is None:
                return Result(
                    success=False,
                    error=f"Content block {block_id} not found",
                    error_code="NOT_FOUND",
                )

            import json as _json

            tags = self._parse_json_safe(block.get("tags", "[]"))
            if not isinstance(tags, list):
                tags = []

            note_entry = f"note:{note_text}"
            tags.append(note_entry)

            self._db.execute(
                "UPDATE content_blocks SET tags = ? WHERE id = ?",
                (_json.dumps(tags, ensure_ascii=False), block_id),
            )

            self._logger.info(
                MODULE_NAME,
                "add_note_to_block",
                f"Note added to block {block_id}",
            )
            return Result(success=True)

        except Exception as exc:
            tb = traceback.format_exc()
            self._logger.error(
                MODULE_NAME,
                "add_note_to_block",
                f"Error: {exc}",
                {"traceback": tb},
            )
            return Result(success=False, error=str(exc), error_code="UNEXPECTED_ERROR")

    # ------------------------------------------------------------------
    # Reading time estimation (I14)
    # ------------------------------------------------------------------

    def get_reading_time_estimate(self, subtopic_id: int) -> int:
        """
        Estimate the remaining reading time in minutes for a subtopic
        based on unread content blocks and an average reading speed.

        Uses the ``READING_WPM`` constant (default 200 words per minute).

        Args:
            subtopic_id: The subtopic to estimate.

        Returns:
            Estimated minutes remaining (integer, rounded up).
        """
        self._logger.debug(
            MODULE_NAME,
            "get_reading_time_estimate",
            f"Entered with subtopic_id={subtopic_id}",
        )

        try:
            self._ensure_learning_progress(subtopic_id)

            lp = self._db.fetch_one(
                "SELECT total_blocks, read_blocks FROM learning_progress WHERE subtopic_id = ?",
                (subtopic_id,),
            )

            total = int((lp or {}).get("total_blocks", 0) or 0)
            read = int((lp or {}).get("read_blocks", 0) or 0)
            unread = max(total - read, 0)

            if unread == 0:
                return 0

            return self._estimate_reading_minutes_for_blocks(subtopic_id, unread)

        except Exception as exc:
            self._logger.error(
                MODULE_NAME,
                "get_reading_time_estimate",
                f"Error: {exc}",
            )
            return 0

    # ------------------------------------------------------------------
    # Progress queries
    # ------------------------------------------------------------------

    def get_learning_progress(self, subtopic_id: int) -> dict:
        """
        Return the full learning_progress record for a subtopic.

        Args:
            subtopic_id: The subtopic id.

        Returns:
            Dict with columns from ``learning_progress``, or empty dict
            if not found.
        """
        self._logger.debug(
            MODULE_NAME,
            "get_learning_progress",
            f"Entered with subtopic_id={subtopic_id}",
        )

        try:
            self._ensure_learning_progress(subtopic_id)

            row = self._db.fetch_one(
                "SELECT * FROM learning_progress WHERE subtopic_id = ?",
                (subtopic_id,),
            )
            return dict(row) if row else {}

        except Exception as exc:
            self._logger.error(
                MODULE_NAME,
                "get_learning_progress",
                f"Error: {exc}",
            )
            return {}

    # ------------------------------------------------------------------

    def get_overall_learning_stats(self) -> dict:
        """
        Compute system-wide learning statistics.

        Returns:
            Dict with keys:
                total_topics, total_subtopics, total_blocks,
                total_read, total_understood, overall_progress_pct,
                overall_mastery_pct, estimated_total_remaining_min.
        """
        self._logger.debug(
            MODULE_NAME, "get_overall_learning_stats", "Entered"
        )

        try:
            topic_count = self._db.fetch_one(
                "SELECT COUNT(*) AS cnt FROM topics", ()
            )
            sub_count = self._db.fetch_one(
                "SELECT COUNT(*) AS cnt FROM subtopics", ()
            )

            agg = self._db.fetch_one(
                """
                SELECT
                    COALESCE(SUM(total_blocks), 0)      AS total_blocks,
                    COALESCE(SUM(read_blocks), 0)        AS total_read,
                    COALESCE(SUM(understood_blocks), 0)  AS total_understood
                FROM learning_progress
                """,
                (),
            )

            total_blocks = int((agg or {}).get("total_blocks", 0) or 0)
            total_read = int((agg or {}).get("total_read", 0) or 0)
            total_understood = int((agg or {}).get("total_understood", 0) or 0)

            progress_pct = 0.0
            mastery_pct = 0.0
            if total_blocks > 0:
                progress_pct = round((total_read / total_blocks) * 100, 1)
                mastery_pct = round((total_understood / total_blocks) * 100, 1)

            # Rough time estimate for all unread
            unread = max(total_blocks - total_read, 0)
            word_row = self._db.fetch_one(
                """
                SELECT COALESCE(SUM(LENGTH(content_text) - LENGTH(REPLACE(content_text, ' ', '')) + 1), 0) AS wc
                FROM content_blocks cb
                JOIN learning_progress lp ON cb.subtopic_id = lp.subtopic_id
                """,
                (),
            )
            total_words = int((word_row or {}).get("wc", 0) or 0)
            avg_words_per_block = total_words / max(total_blocks, 1)
            est_remaining_min = int(
                (unread * avg_words_per_block) / max(self._reading_wpm, 1)
            )

            stats = {
                "total_topics": int((topic_count or {}).get("cnt", 0) or 0),
                "total_subtopics": int((sub_count or {}).get("cnt", 0) or 0),
                "total_blocks": total_blocks,
                "total_read": total_read,
                "total_understood": total_understood,
                "overall_progress_pct": progress_pct,
                "overall_mastery_pct": mastery_pct,
                "estimated_total_remaining_min": est_remaining_min,
            }

            self._logger.debug(
                MODULE_NAME,
                "get_overall_learning_stats",
                f"Stats: {stats}",
            )
            return stats

        except Exception as exc:
            tb = traceback.format_exc()
            self._logger.error(
                MODULE_NAME,
                "get_overall_learning_stats",
                f"Error: {exc}",
                {"traceback": tb},
            )
            return {}

    # ------------------------------------------------------------------
    # Session management
    # ------------------------------------------------------------------

    def start_session(self, subtopic_id: int) -> Result:
        """
        Begin a learning session for *subtopic_id*.

        Loads the content sequence into memory and records the starting
        position so that progress during this session can be tracked.

        Args:
            subtopic_id: The subtopic to study.

        Returns:
            Result with data = initial ``LearningSession`` dict.
        """
        self._logger.debug(
            MODULE_NAME,
            "start_session",
            f"Entered with subtopic_id={subtopic_id}",
        )

        try:
            blocks = self.get_content_sequence(subtopic_id)
            if not blocks:
                return Result(
                    success=False,
                    error="No content available for this subtopic",
                    error_code="NO_CONTENT",
                )

            # Find the first unread block as starting position
            start_idx = 0
            for i, b in enumerate(blocks):
                if not b.is_read:
                    start_idx = i
                    break
            else:
                # All read — start at beginning for re-read
                start_idx = 0

            now = datetime.utcnow().isoformat()
            session = LearningSession(
                subtopic_id=subtopic_id,
                blocks=blocks,
                current_index=start_idx,
                started_at=now,
                blocks_read_this_session=0,
                blocks_understood_this_session=0,
                total_time_sec=0,
            )
            self._active_session = session

            # Update last_accessed_at
            self._db.execute(
                "UPDATE learning_progress SET last_accessed_at = ? WHERE subtopic_id = ?",
                (now, subtopic_id),
            )

            self._logger.info(
                MODULE_NAME,
                "start_session",
                f"Session started for subtopic {subtopic_id} at block index {start_idx}",
            )

            return Result(
                success=True,
                data={
                    "subtopic_id": subtopic_id,
                    "total_blocks": len(blocks),
                    "current_index": start_idx,
                    "started_at": now,
                },
            )

        except Exception as exc:
            tb = traceback.format_exc()
            self._logger.error(
                MODULE_NAME,
                "start_session",
                f"Error: {exc}",
                {"traceback": tb},
            )
            return Result(success=False, error=str(exc), error_code="UNEXPECTED_ERROR")

    # ------------------------------------------------------------------

    def get_current_block(self) -> Result:
        """
        Return the content block at the current reading position.

        Returns:
            Result with data = ``ContentBlockView`` dict, or error if
            no active session.
        """
        self._logger.debug(MODULE_NAME, "get_current_block", "Entered")

        if self._active_session is None:
            return Result(
                success=False,
                error="No active learning session",
                error_code="NO_SESSION",
            )

        session = self._active_session
        if session.current_index < 0 or session.current_index >= len(session.blocks):
            return Result(
                success=False,
                error="Current index out of range",
                error_code="INDEX_OUT_OF_RANGE",
            )

        block = session.blocks[session.current_index]
        return Result(success=True, data=self._block_view_to_dict(block))

    # ------------------------------------------------------------------

    def navigate_next(self) -> Result:
        """
        Move to the next content block in the active session.

        Returns:
            Result with data = next ``ContentBlockView`` dict, or error
            if at the end.
        """
        self._logger.debug(MODULE_NAME, "navigate_next", "Entered")

        if self._active_session is None:
            return Result(
                success=False,
                error="No active learning session",
                error_code="NO_SESSION",
            )

        session = self._active_session
        if session.current_index + 1 >= len(session.blocks):
            return Result(
                success=False,
                error="Already at the last block",
                error_code="END_OF_CONTENT",
            )

        session.current_index += 1
        block = session.blocks[session.current_index]

        self._logger.debug(
            MODULE_NAME,
            "navigate_next",
            f"Moved to index {session.current_index}",
        )
        return Result(success=True, data=self._block_view_to_dict(block))

    # ------------------------------------------------------------------

    def navigate_previous(self) -> Result:
        """
        Move to the previous content block in the active session.

        Returns:
            Result with data = previous ``ContentBlockView`` dict, or error
            if at the start.
        """
        self._logger.debug(MODULE_NAME, "navigate_previous", "Entered")

        if self._active_session is None:
            return Result(
                success=False,
                error="No active learning session",
                error_code="NO_SESSION",
            )

        session = self._active_session
        if session.current_index <= 0:
            return Result(
                success=False,
                error="Already at the first block",
                error_code="START_OF_CONTENT",
            )

        session.current_index -= 1
        block = session.blocks[session.current_index]

        self._logger.debug(
            MODULE_NAME,
            "navigate_previous",
            f"Moved to index {session.current_index}",
        )
        return Result(success=True, data=self._block_view_to_dict(block))

    # ------------------------------------------------------------------

    def navigate_to_index(self, index: int) -> Result:
        """
        Jump to a specific block index within the active session.

        Args:
            index: Zero-based block index.

        Returns:
            Result with data = ``ContentBlockView`` dict.
        """
        self._logger.debug(
            MODULE_NAME, "navigate_to_index", f"Entered with index={index}"
        )

        if self._active_session is None:
            return Result(
                success=False,
                error="No active learning session",
                error_code="NO_SESSION",
            )

        session = self._active_session
        if index < 0 or index >= len(session.blocks):
            return Result(
                success=False,
                error=f"Index {index} out of range (0-{len(session.blocks) - 1})",
                error_code="INDEX_OUT_OF_RANGE",
            )

        session.current_index = index
        block = session.blocks[session.current_index]
        return Result(success=True, data=self._block_view_to_dict(block))

    # ------------------------------------------------------------------

    def end_session(self) -> Result:
        """
        End the active learning session, persist progress, and update
        the daily study streak.

        Returns:
            Result with data = session summary dict.
        """
        self._logger.debug(MODULE_NAME, "end_session", "Entered")

        if self._active_session is None:
            return Result(
                success=False,
                error="No active learning session",
                error_code="NO_SESSION",
            )

        session = self._active_session

        now = datetime.utcnow().isoformat()
        # Calculate elapsed time
        try:
            started = datetime.fromisoformat(session.started_at)
            elapsed_sec = int((datetime.utcnow() - started).total_seconds())
        except (ValueError, TypeError):
            elapsed_sec = 0

        session.total_time_sec = elapsed_sec

        # Update learning_progress.last_accessed_at
        self._db.execute(
            "UPDATE learning_progress SET last_accessed_at = ? WHERE subtopic_id = ?",
            (now, session.subtopic_id),
        )

        # Update study streak with session duration
        self._update_study_streak(
            "learning",
            minutes=max(elapsed_sec // 60, 1),
            blocks_read=session.blocks_read_this_session,
        )

        summary = {
            "subtopic_id": session.subtopic_id,
            "blocks_read": session.blocks_read_this_session,
            "blocks_understood": session.blocks_understood_this_session,
            "total_time_sec": elapsed_sec,
            "total_time_display": self._format_duration(elapsed_sec),
            "final_index": session.current_index,
            "total_blocks": len(session.blocks),
        }

        self._active_session = None

        self._logger.info(
            MODULE_NAME,
            "end_session",
            f"Session ended: {summary}",
        )
        return Result(success=True, data=summary)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _ensure_learning_progress(self, subtopic_id: int) -> None:
        """
        Guarantee that a ``learning_progress`` row exists for the given
        subtopic.  If one does not exist, create it with accurate block
        counts computed from the ``content_blocks`` table.

        Args:
            subtopic_id: The subtopic id.
        """
        existing = self._db.fetch_one(
            "SELECT id FROM learning_progress WHERE subtopic_id = ?",
            (subtopic_id,),
        )
        if existing:
            # Refresh total_blocks in case new content was imported
            total = self._count_blocks(subtopic_id)
            understood = self._count_understood_blocks(subtopic_id)
            self._db.execute(
                """
                UPDATE learning_progress
                SET total_blocks = ?, understood_blocks = ?
                WHERE subtopic_id = ?
                """,
                (total, understood, subtopic_id),
            )
            return

        total = self._count_blocks(subtopic_id)
        understood = self._count_understood_blocks(subtopic_id)

        self._db.execute(
            """
            INSERT INTO learning_progress
                (subtopic_id, total_blocks, read_blocks, understood_blocks, progress_pct)
            VALUES (?, ?, 0, ?, 0.0)
            """,
            (subtopic_id, total, understood),
        )

    # ------------------------------------------------------------------

    def _count_blocks(self, subtopic_id: int) -> int:
        """Return the number of content_blocks for *subtopic_id*."""
        row = self._db.fetch_one(
            "SELECT COUNT(*) AS cnt FROM content_blocks WHERE subtopic_id = ?",
            (subtopic_id,),
        )
        return int((row or {}).get("cnt", 0) or 0)

    # ------------------------------------------------------------------

    def _count_understood_blocks(self, subtopic_id: int) -> int:
        """Return the number of understood content_blocks for *subtopic_id*."""
        row = self._db.fetch_one(
            "SELECT COUNT(*) AS cnt FROM content_blocks WHERE subtopic_id = ? AND is_understood = 1",
            (subtopic_id,),
        )
        return int((row or {}).get("cnt", 0) or 0)

    # ------------------------------------------------------------------

    def _estimate_reading_minutes_for_blocks(
        self, subtopic_id: int, unread_count: int
    ) -> int:
        """
        Estimate reading time for *unread_count* blocks by averaging
        the word count of all blocks in the subtopic.

        Args:
            subtopic_id:  The subtopic to estimate.
            unread_count: Number of unread blocks remaining.

        Returns:
            Estimated minutes (rounded up, minimum 1 if any unread).
        """
        if unread_count <= 0:
            return 0

        word_row = self._db.fetch_one(
            """
            SELECT
                COALESCE(
                    SUM(LENGTH(content_text) - LENGTH(REPLACE(content_text, ' ', '')) + 1),
                    0
                ) AS total_words,
                COUNT(*) AS block_count
            FROM content_blocks
            WHERE subtopic_id = ?
            """,
            (subtopic_id,),
        )

        total_words = int((word_row or {}).get("total_words", 0) or 0)
        block_count = int((word_row or {}).get("block_count", 0) or 0)

        if block_count == 0 or total_words == 0:
            return 1

        avg_words = total_words / block_count
        total_unread_words = avg_words * unread_count
        minutes = total_unread_words / max(self._reading_wpm, 1)

        return max(int(minutes + 0.9999), 1)  # round up

    # ------------------------------------------------------------------

    def _aggregate_topic_progress_fallback(self, topic_id: int) -> dict:
        """
        Fallback aggregation when the optimised join query fails (e.g.
        helper table not available).  Sums learning_progress rows for all
        subtopics under *topic_id*.

        Args:
            topic_id: The topic to aggregate.

        Returns:
            Dict with total_blocks, read_blocks, understood_blocks.
        """
        row = self._db.fetch_one(
            """
            SELECT
                COALESCE(SUM(lp.total_blocks), 0)      AS total_blocks,
                COALESCE(SUM(lp.read_blocks), 0)        AS read_blocks,
                COALESCE(SUM(lp.understood_blocks), 0)  AS understood_blocks
            FROM learning_progress lp
            JOIN subtopics st ON lp.subtopic_id = st.id
            WHERE st.topic_id = ?
            """,
            (topic_id,),
        )
        return dict(row) if row else {"total_blocks": 0, "read_blocks": 0, "understood_blocks": 0}

    # ------------------------------------------------------------------

    def _resolve_reading_wpm(self) -> int:
        """
        Read the reading-speed constant from M03.  Defaults to 200 if
        the constant is unavailable.

        Returns:
            Words per minute as int.
        """
        try:
            wpm = int(READING_WPM) if READING_WPM else 200
            return max(wpm, 50)  # sanity floor
        except (TypeError, ValueError):
            return 200

    # ------------------------------------------------------------------

    def _update_study_streak(
        self,
        mode: str,
        minutes: int = 0,
        blocks_read: int = 0,
        questions_answered: int = 0,
    ) -> None:
        """
        Upsert today's row in ``study_streaks``.

        Args:
            mode:               The study mode label.
            minutes:            Minutes to add.
            blocks_read:        Content blocks read to add.
            questions_answered: Questions answered to add.
        """
        import json as _json

        today = datetime.utcnow().strftime("%Y-%m-%d")

        try:
            row = self._db.fetch_one(
                "SELECT * FROM study_streaks WHERE date = ?", (today,)
            )

            if row is None:
                modes_used = _json.dumps([mode])
                self._db.execute(
                    """
                    INSERT INTO study_streaks
                        (date, total_minutes, modes_used, questions_answered, content_read)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (today, minutes, modes_used, questions_answered, blocks_read),
                )
            else:
                existing_minutes = int(row.get("total_minutes", 0) or 0)
                existing_q = int(row.get("questions_answered", 0) or 0)
                existing_c = int(row.get("content_read", 0) or 0)
                existing_modes = self._parse_json_safe(row.get("modes_used", "[]"))
                if not isinstance(existing_modes, list):
                    existing_modes = []
                if mode not in existing_modes:
                    existing_modes.append(mode)

                self._db.execute(
                    """
                    UPDATE study_streaks
                    SET total_minutes = ?, modes_used = ?,
                        questions_answered = ?, content_read = ?
                    WHERE date = ?
                    """,
                    (
                        existing_minutes + minutes,
                        _json.dumps(existing_modes),
                        existing_q + questions_answered,
                        existing_c + blocks_read,
                        today,
                    ),
                )

        except Exception as exc:
            self._logger.warning(
                MODULE_NAME,
                "_update_study_streak",
                f"Could not update streak: {exc}",
            )

    # ------------------------------------------------------------------

    @staticmethod
    def _parse_json_safe(raw: Any) -> Any:
        """Safely parse a JSON string, returning the raw value on failure."""
        import json as _json

        if isinstance(raw, (list, dict)):
            return raw
        try:
            return _json.loads(str(raw))
        except (ValueError, TypeError):
            return raw

    # ------------------------------------------------------------------

    @staticmethod
    def _block_view_to_dict(bv: ContentBlockView) -> dict:
        """Convert a ``ContentBlockView`` dataclass to a plain dict."""
        return {
            "block_id": bv.block_id,
            "subtopic_id": bv.subtopic_id,
            "content_type": bv.content_type,
            "content_text": bv.content_text,
            "summary": bv.summary,
            "page_number": bv.page_number,
            "sort_order": bv.sort_order,
            "is_highlighted": bv.is_highlighted,
            "is_understood": bv.is_understood,
            "is_read": bv.is_read,
            "tags": bv.tags,
            "source_file": bv.source_file,
            "word_count": bv.word_count,
            "estimated_read_time_sec": bv.estimated_read_time_sec,
        }

    # ------------------------------------------------------------------

    @staticmethod
    def _format_duration(seconds: int) -> str:
        """Format *seconds* as a human-readable string like ``12m 30s``."""
        if seconds < 60:
            return f"{seconds}s"
        mins = seconds // 60
        secs = seconds % 60
        if mins < 60:
            return f"{mins}m {secs}s"
        hours = mins // 60
        mins = mins % 60
        return f"{hours}h {mins}m {secs}s"


# ---------------------------------------------------------------------------
# Module-level convenience
# ---------------------------------------------------------------------------

_instance: Optional[LearningEngine] = None


def get_learning_engine(
    db_manager: DBManager,
    knowledge_manager: KnowledgeManager,
    logger: AppLogger,
) -> LearningEngine:
    """
    Return a module-level singleton ``LearningEngine`` instance.

    Args:
        db_manager:        DBManager instance.
        knowledge_manager: KnowledgeManager instance.
        logger:            AppLogger instance.

    Returns:
        LearningEngine singleton.
    """
    global _instance
    if _instance is None:
        _instance = LearningEngine(db_manager, knowledge_manager, logger)
    return _instance