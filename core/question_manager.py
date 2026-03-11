"""
StudyForge - Question Manager (M06)

Purpose: Complete question CRUD operations, question bank management,
         duplicate detection (SHA256 + fuzzy), bulk import from CSV/XLSX/JSON,
         spaced repetition via Leitner system, performance statistics tracking,
         and multi-type answer validation.

Dependencies:
    - M20: db_manager (database query execution)
    - M03: constants (enums, thresholds, intervals, Result)
    - M32: logger (centralized logging)

Layer: Domain (Level 4)
"""

import csv
import hashlib
import json
import os
import traceback
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from config.constants import (
    QUESTION_TYPES,
    DIFFICULTY_LEVELS,
    SOURCE_TYPES,
    LEITNER_INTERVALS,
    FUZZY_MATCH_THRESHOLD,
    )
from data.db_manager import DBManager
from tools.logger import Result, AppLogger

# ──────────────────────────────────────────────────────
# Optional dependency imports with graceful fallbacks
# ──────────────────────────────────────────────────────
try:
    from thefuzz import fuzz
    FUZZY_AVAILABLE = True
except ImportError:
    FUZZY_AVAILABLE = False

try:
    import openpyxl
    OPENPYXL_AVAILABLE = True
except ImportError:
    OPENPYXL_AVAILABLE = False

# Module identity
MODULE_NAME = "question_manager"

# Valid question types as a flat list for validation
_VALID_TYPES = ["mcq", "true_false", "fill_blank", "short_answer", "match"]
_VALID_DIFFICULTIES = ["easy", "medium", "hard"]
_VALID_SOURCES = ["manual", "csv_import", "ai_generated", "nlp_generated"]


class QuestionManager:
    """
    Manages all question bank operations including CRUD, bulk import,
    duplicate detection, spaced repetition (Leitner), performance stats,
    and answer validation.

    All mutation operations return Result objects. All state changes are
    logged via the centralized AppLogger. Thread-safe for read operations;
    write operations should be serialized by the caller.
    """

    def __init__(self, db_manager: DBManager, logger: AppLogger):
        """
        Initialize QuestionManager with database and logger references.

        Args:
            db_manager: DBManager instance for all database operations.
            logger: AppLogger instance for centralized logging.
        """
        self.db = db_manager
        self.logger = logger
        self.logger.debug(MODULE_NAME, "__init__", "QuestionManager initialized")

    # ══════════════════════════════════════════════════
    # SECTION 1: CREATE / IMPORT OPERATIONS
    # ══════════════════════════════════════════════════

    def create_question(
        self,
        subtopic_id: int,
        question_type: str = "mcq",
        question_text: str = "",
        options: Optional[List[str]] = None,
        correct_answer: str = "",
        explanation: str = "",
        hint: str = "",
        difficulty: str = "medium",
        source_type: str = "manual",
        source_book_id: Optional[int] = None,
        source_page: Optional[int] = None,
    ) -> Result:
        """
        Create a new question in the question bank.

        Validates all fields, computes SHA256 hash for dedup, checks for
        exact and fuzzy duplicates, then inserts into the questions table.

        Args:
            subtopic_id: Parent subtopic ID (must exist in subtopics table).
            question_type: One of: mcq, true_false, fill_blank, short_answer, match.
            question_text: The question content text.
            options: List of answer options (required for MCQ, optional otherwise).
            correct_answer: The correct answer text.
            explanation: Explanation of the correct answer (optional).
            hint: Hint text shown in practice mode (optional).
            difficulty: One of: easy, medium, hard.
            source_type: One of: manual, csv_import, ai_generated, nlp_generated.
            source_book_id: FK to library_books.id (optional).
            source_page: Source page number (optional).

        Returns:
            Result(success=True, data=question_id) on success.
            Result(success=False, error_code=...) on validation/duplicate/DB failure.
        """
        self.logger.debug(MODULE_NAME, "create_question", "Entered", {
            "subtopic_id": subtopic_id, "type": question_type
        })
        try:
            # ── Validate question type ──
            if question_type not in _VALID_TYPES:
                return Result(
                    success=False,
                    error=f"Invalid question type: '{question_type}'. "
                          f"Allowed: {_VALID_TYPES}",
                    error_code="INVALID_TYPE",
                )

            # ── Validate difficulty ──
            if difficulty not in _VALID_DIFFICULTIES:
                return Result(
                    success=False,
                    error=f"Invalid difficulty: '{difficulty}'. "
                          f"Allowed: {_VALID_DIFFICULTIES}",
                    error_code="INVALID_DIFFICULTY",
                )

            # ── Validate text fields ──
            if not question_text or not question_text.strip():
                return Result(success=False, error="Question text cannot be empty",
                              error_code="EMPTY_TEXT")
            if not correct_answer or not correct_answer.strip():
                return Result(success=False, error="Correct answer cannot be empty",
                              error_code="EMPTY_ANSWER")

            # ── Validate subtopic exists ──
            subtopic = self.db.fetch_one(
                "SELECT id FROM subtopics WHERE id = ?", (subtopic_id,)
            )
            if not subtopic:
                return Result(success=False,
                              error=f"Subtopic ID {subtopic_id} does not exist",
                              error_code="INVALID_SUBTOPIC")

            # ── Validate options for question type ──
            if options is None:
                options = []
            opt_result = self._validate_options(question_type, options, correct_answer)
            if not opt_result.success:
                return opt_result

            # ── Normalize source type ──
            if source_type not in _VALID_SOURCES:
                source_type = "manual"

            # ── Compute hash and check exact duplicate ──
            question_hash = self._compute_question_hash(question_text)
            dup_result = self._check_duplicate_exact(question_hash)
            if dup_result.data:
                return Result(
                    success=False,
                    error=f"Duplicate question exists (ID: {dup_result.data})",
                    error_code="DUPLICATE",
                    data=dup_result.data,
                )

            # ── Check fuzzy duplicate (warning only, does not block) ──
            warnings = []
            fuzzy_result = self._check_fuzzy_duplicate(question_text)
            if fuzzy_result.data:
                sim_id, sim_score = fuzzy_result.data
                warnings.append(
                    f"Similar question found (ID: {sim_id}, similarity: {sim_score}%)"
                )

            # ── Insert into database ──
            now = datetime.utcnow().isoformat()
            options_json = json.dumps(options)

            insert_result = self.db.execute(
                """INSERT INTO questions (
                    subtopic_id, question_type, question_text, options,
                    correct_answer, explanation, hint, difficulty,
                    source_type, source_book_id, source_page,
                    question_hash, times_asked, times_correct,
                    accuracy_rate, leitner_box, next_review_at,
                    is_archived, is_bookmarked, created_at, updated_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    subtopic_id, question_type, question_text.strip(),
                    options_json, correct_answer.strip(),
                    (explanation or "").strip(), (hint or "").strip(),
                    difficulty, source_type, source_book_id, source_page,
                    question_hash, 0, 0, 0.0, 1, None, 0, 0, now, now,
                ),
            )

            if not insert_result.success:
                return Result(success=False,
                              error=f"DB insert failed: {insert_result.error}",
                              error_code="DB_ERROR")

            question_id = insert_result.data.lastrowid if insert_result.data else None

            self.logger.info(MODULE_NAME, "create_question",
                             f"Question created: ID={question_id}, type={question_type}",
                             {"subtopic_id": subtopic_id, "difficulty": difficulty})

            return Result(success=True, data=question_id, warnings=warnings)

        except Exception as e:
            tb = traceback.format_exc()
            self.logger.critical(MODULE_NAME, "create_question",
                                 f"Unexpected error: {e}", {"traceback": tb})
            return Result(success=False, error=str(e), error_code="UNEXPECTED_ERROR")

    def bulk_import_questions(self, file_path: str, format: str = "csv") -> Result:
        """
        Import questions in bulk from a CSV, XLSX, or JSON file.

        Parses the file, validates each row, skips duplicates, inserts valid
        questions, and returns a detailed result report.

        Args:
            file_path: Absolute or relative path to the import file.
            format: File format — 'csv', 'xlsx', 'xls', or 'json'.

        Returns:
            Result with data={total_rows, imported, skipped_duplicate,
            skipped_invalid, errors: [{row, reason}]}.
        """
        self.logger.debug(MODULE_NAME, "bulk_import_questions", "Entered",
                          {"file_path": file_path, "format": format})
        try:
            # ── Validate file ──
            if not os.path.isfile(file_path):
                return Result(success=False, error=f"File not found: {file_path}",
                              error_code="FILE_NOT_FOUND")

            # ── Parse based on format ──
            fmt = format.lower()
            if fmt == "csv":
                parse_result = self._parse_csv_questions(file_path)
            elif fmt in ("xlsx", "xls"):
                parse_result = self._parse_xlsx_questions(file_path)
            elif fmt == "json":
                parse_result = self._parse_json_questions(file_path)
            else:
                return Result(success=False,
                              error=f"Unsupported format: {format}",
                              error_code="UNSUPPORTED_FORMAT")

            if not parse_result.success:
                return parse_result

            rows = parse_result.data or []
            if not rows:
                return Result(success=False, error="No valid rows in file",
                              error_code="EMPTY_FILE")

            # ── Process each row ──
            imported = 0
            skipped_dup = 0
            skipped_inv = 0
            errors = []

            for idx, row in enumerate(rows, start=1):
                row_result = self._process_import_row(row, idx)
                if row_result.success:
                    imported += 1
                elif row_result.error_code == "DUPLICATE":
                    skipped_dup += 1
                else:
                    skipped_inv += 1
                    errors.append({"row": idx, "reason": row_result.error})

            report = {
                "total_rows": len(rows),
                "imported": imported,
                "skipped_duplicate": skipped_dup,
                "skipped_invalid": skipped_inv,
                "errors": errors,
            }

            self.logger.info(MODULE_NAME, "bulk_import_questions",
                             f"Bulk import: {imported}/{len(rows)} imported", report)
            return Result(success=True, data=report)

        except Exception as e:
            tb = traceback.format_exc()
            self.logger.error(MODULE_NAME, "bulk_import_questions",
                              f"Import error: {e}", {"traceback": tb})
            return Result(success=False, error=str(e), error_code="IMPORT_ERROR")

    # ══════════════════════════════════════════════════
    # SECTION 2: UPDATE / DELETE OPERATIONS
    # ══════════════════════════════════════════════════

    def update_question(self, question_id: int, **fields) -> Result:
        """
        Update specified fields of an existing question.

        Recomputes question_hash if question_text is changed.

        Args:
            question_id: ID of the question to update.
            **fields: Keyword arguments — allowed keys: question_text, options,
                      correct_answer, explanation, hint, difficulty,
                      question_type, subtopic_id, is_archived, is_bookmarked.

        Returns:
            Result(success=True, data=question_id) on success.
        """
        self.logger.debug(MODULE_NAME, "update_question", "Entered",
                          {"question_id": question_id, "fields": list(fields.keys())})
        try:
            existing = self.db.fetch_one(
                "SELECT * FROM questions WHERE id = ?", (question_id,)
            )
            if not existing:
                return Result(success=False,
                              error=f"Question ID {question_id} not found",
                              error_code="NOT_FOUND")

            allowed = {
                "question_text", "options", "correct_answer", "explanation",
                "hint", "difficulty", "question_type", "subtopic_id",
                "is_archived", "is_bookmarked",
            }
            update = {k: v for k, v in fields.items() if k in allowed}
            if not update:
                return Result(success=False, error="No valid fields to update",
                              error_code="NO_VALID_FIELDS")

            # ── Field-specific validation ──
            if "question_type" in update and update["question_type"] not in _VALID_TYPES:
                return Result(success=False,
                              error=f"Invalid type: {update['question_type']}",
                              error_code="INVALID_TYPE")

            if "difficulty" in update and update["difficulty"] not in _VALID_DIFFICULTIES:
                return Result(success=False,
                              error=f"Invalid difficulty: {update['difficulty']}",
                              error_code="INVALID_DIFFICULTY")

            if "subtopic_id" in update:
                sub = self.db.fetch_one(
                    "SELECT id FROM subtopics WHERE id = ?",
                    (update["subtopic_id"],))
                if not sub:
                    return Result(success=False,
                                  error=f"Subtopic {update['subtopic_id']} not found",
                                  error_code="INVALID_SUBTOPIC")

            if "question_text" in update:
                text = update["question_text"]
                if not text or not text.strip():
                    return Result(success=False, error="Question text cannot be empty",
                                  error_code="EMPTY_TEXT")
                update["question_hash"] = self._compute_question_hash(text)

            if "options" in update and isinstance(update["options"], list):
                update["options"] = json.dumps(update["options"])

            update["updated_at"] = datetime.utcnow().isoformat()

            # ── Build and execute UPDATE ──
            set_parts = [f"{k} = ?" for k in update]
            vals = list(update.values()) + [question_id]

            result = self.db.execute(
                f"UPDATE questions SET {', '.join(set_parts)} WHERE id = ?",
                tuple(vals),
            )
            if not result.success:
                return Result(success=False, error=f"Update failed: {result.error}",
                              error_code="DB_ERROR")

            self.logger.info(MODULE_NAME, "update_question",
                             f"Question {question_id} updated: {list(update.keys())}")
            return Result(success=True, data=question_id)

        except Exception as e:
            tb = traceback.format_exc()
            self.logger.error(MODULE_NAME, "update_question",
                              f"Unexpected error: {e}", {"traceback": tb})
            return Result(success=False, error=str(e), error_code="UNEXPECTED_ERROR")

    def delete_question(self, question_id: int, hard: bool = False) -> Result:
        """
        Delete a question. Soft-delete (archive) by default.

        Args:
            question_id: ID of question to delete.
            hard: If True, permanently removes the record and related exam_answers.
                  If False, sets is_archived=1 (soft delete).

        Returns:
            Result indicating success or failure.
        """
        self.logger.debug(MODULE_NAME, "delete_question", "Entered",
                          {"question_id": question_id, "hard": hard})
        try:
            existing = self.db.fetch_one(
                "SELECT id FROM questions WHERE id = ?", (question_id,))
            if not existing:
                return Result(success=False,
                              error=f"Question ID {question_id} not found",
                              error_code="NOT_FOUND")

            if hard:
                self.db.execute(
                    "DELETE FROM exam_answers WHERE question_id = ?", (question_id,))
                result = self.db.execute(
                    "DELETE FROM questions WHERE id = ?", (question_id,))
                if not result.success:
                    return Result(success=False, error=f"Delete failed: {result.error}",
                                  error_code="DB_ERROR")
                self.logger.info(MODULE_NAME, "delete_question",
                                 f"Question {question_id} permanently deleted")
                return Result(success=True, data=question_id)
            else:
                return self.archive_question(question_id)

        except Exception as e:
            tb = traceback.format_exc()
            self.logger.error(MODULE_NAME, "delete_question",
                              f"Unexpected error: {e}", {"traceback": tb})
            return Result(success=False, error=str(e), error_code="UNEXPECTED_ERROR")

    def archive_question(self, question_id: int) -> Result:
        """
        Archive a question (soft delete — sets is_archived=1).

        Args:
            question_id: ID of question to archive.

        Returns:
            Result indicating success or failure.
        """
        self.logger.debug(MODULE_NAME, "archive_question", "Entered",
                          {"question_id": question_id})
        try:
            existing = self.db.fetch_one(
                "SELECT id FROM questions WHERE id = ?", (question_id,))
            if not existing:
                return Result(success=False,
                              error=f"Question ID {question_id} not found",
                              error_code="NOT_FOUND")

            now = datetime.utcnow().isoformat()
            result = self.db.execute(
                "UPDATE questions SET is_archived = 1, updated_at = ? WHERE id = ?",
                (now, question_id),
            )
            if not result.success:
                return Result(success=False, error=f"Archive failed: {result.error}",
                              error_code="DB_ERROR")

            self.logger.info(MODULE_NAME, "archive_question",
                             f"Question {question_id} archived")
            return Result(success=True, data=question_id)

        except Exception as e:
            tb = traceback.format_exc()
            self.logger.error(MODULE_NAME, "archive_question",
                              f"Unexpected error: {e}", {"traceback": tb})
            return Result(success=False, error=str(e), error_code="UNEXPECTED_ERROR")

    def toggle_bookmark(self, question_id: int) -> Result:
        """
        Toggle the bookmark flag on a question.

        Args:
            question_id: ID of the question.

        Returns:
            Result with data=new_bookmark_status (0 or 1).
        """
        self.logger.debug(MODULE_NAME, "toggle_bookmark", "Entered",
                          {"question_id": question_id})
        try:
            existing = self.db.fetch_one(
                "SELECT id, is_bookmarked FROM questions WHERE id = ?",
                (question_id,),
            )
            if not existing:
                return Result(success=False,
                              error=f"Question ID {question_id} not found",
                              error_code="NOT_FOUND")

            current = existing.get("is_bookmarked", 0) if isinstance(existing, dict) \
                else existing["is_bookmarked"]
            new_status = 0 if current == 1 else 1
            now = datetime.utcnow().isoformat()

            result = self.db.execute(
                "UPDATE questions SET is_bookmarked = ?, updated_at = ? WHERE id = ?",
                (new_status, now, question_id),
            )
            if not result.success:
                return Result(success=False,
                              error=f"Bookmark toggle failed: {result.error}",
                              error_code="DB_ERROR")

            label = "bookmarked" if new_status else "unbookmarked"
            self.logger.info(MODULE_NAME, "toggle_bookmark",
                             f"Question {question_id} {label}")
            return Result(success=True, data=new_status)

        except Exception as e:
            tb = traceback.format_exc()
            self.logger.error(MODULE_NAME, "toggle_bookmark",
                              f"Unexpected error: {e}", {"traceback": tb})
            return Result(success=False, error=str(e), error_code="UNEXPECTED_ERROR")

    # ══════════════════════════════════════════════════
    # SECTION 3: QUERY OPERATIONS
    # ══════════════════════════════════════════════════

    def get_questions(
        self,
        topic_ids: Optional[List[int]] = None,
        subtopic_ids: Optional[List[int]] = None,
        types: Optional[List[str]] = None,
        difficulties: Optional[List[str]] = None,
        count: Optional[int] = None,
        exclude_ids: Optional[List[int]] = None,
        leitner_box: Optional[int] = None,
        bookmarked_only: bool = False,
        include_archived: bool = False,
    ) -> List[dict]:
        """
        Retrieve questions with flexible, composable filters.

        Builds a dynamic SQL query from the supplied filter parameters.
        Joins subtopics and topics for context in returned rows.

        Args:
            topic_ids: Filter by parent topic IDs (via subtopic→topic join).
            subtopic_ids: Filter by direct subtopic IDs.
            types: Filter by question type strings.
            difficulties: Filter by difficulty level strings.
            count: Maximum number of results to return.
            exclude_ids: Question IDs to exclude from results.
            leitner_box: Filter by specific Leitner box number (1-5).
            bookmarked_only: If True, only return bookmarked questions.
            include_archived: If True, include archived questions.

        Returns:
            List of question dicts with parsed options and joined topic/subtopic names.
            Empty list on error or no matches.
        """
        self.logger.debug(MODULE_NAME, "get_questions", "Entered", {
            "topic_ids": topic_ids, "subtopic_ids": subtopic_ids,
            "types": types, "count": count,
        })
        try:
            query = """
                SELECT q.*, s.name AS subtopic_name, s.topic_id,
                       t.name AS topic_name
                FROM questions q
                JOIN subtopics s ON q.subtopic_id = s.id
                JOIN topics t ON s.topic_id = t.id
                WHERE 1=1
            """
            params: List[Any] = []

            if not include_archived:
                query += " AND q.is_archived = 0"

            if topic_ids:
                ph = ",".join("?" for _ in topic_ids)
                query += f" AND s.topic_id IN ({ph})"
                params.extend(topic_ids)

            if subtopic_ids:
                ph = ",".join("?" for _ in subtopic_ids)
                query += f" AND q.subtopic_id IN ({ph})"
                params.extend(subtopic_ids)

            if types:
                ph = ",".join("?" for _ in types)
                query += f" AND q.question_type IN ({ph})"
                params.extend(types)

            if difficulties:
                ph = ",".join("?" for _ in difficulties)
                query += f" AND q.difficulty IN ({ph})"
                params.extend(difficulties)

            if exclude_ids:
                ph = ",".join("?" for _ in exclude_ids)
                query += f" AND q.id NOT IN ({ph})"
                params.extend(exclude_ids)

            if leitner_box is not None:
                query += " AND q.leitner_box = ?"
                params.append(leitner_box)

            if bookmarked_only:
                query += " AND q.is_bookmarked = 1"

            query += " ORDER BY q.id ASC"

            if count:
                query += " LIMIT ?"
                params.append(count)

            results = self.db.fetch_all(query, tuple(params))
            parsed = self._parse_question_rows(results)

            self.logger.debug(MODULE_NAME, "get_questions",
                              f"Returned {len(parsed)} questions")
            return parsed

        except Exception as e:
            self.logger.error(MODULE_NAME, "get_questions",
                              f"Query error: {e}",
                              {"traceback": traceback.format_exc()})
            return []

    def get_question(self, question_id: int) -> Optional[dict]:
        """
        Get a single question by its ID with joined topic/subtopic names.

        Args:
            question_id: The question's primary key.

        Returns:
            Question dict with parsed options, or None if not found.
        """
        self.logger.debug(MODULE_NAME, "get_question", "Entered",
                          {"question_id": question_id})
        try:
            row = self.db.fetch_one(
                """SELECT q.*, s.name AS subtopic_name, s.topic_id,
                          t.name AS topic_name
                   FROM questions q
                   JOIN subtopics s ON q.subtopic_id = s.id
                   JOIN topics t ON s.topic_id = t.id
                   WHERE q.id = ?""",
                (question_id,),
            )
            if not row:
                return None

            parsed = self._parse_question_rows([row])
            return parsed[0] if parsed else None

        except Exception as e:
            self.logger.error(MODULE_NAME, "get_question", f"Error: {e}",
                              {"traceback": traceback.format_exc()})
            return None

    def get_question_count(self, filters: Optional[Dict] = None) -> int:
        """
        Count questions matching the given filters.

        Args:
            filters: Optional dict with keys: topic_ids, subtopic_ids,
                     types, difficulties, include_archived.

        Returns:
            Integer count of matching questions.
        """
        self.logger.debug(MODULE_NAME, "get_question_count", "Entered",
                          {"filters": filters})
        try:
            query = """
                SELECT COUNT(*) AS cnt FROM questions q
                JOIN subtopics s ON q.subtopic_id = s.id
                WHERE 1=1
            """
            params: List[Any] = []
            f = filters or {}

            if not f.get("include_archived", False):
                query += " AND q.is_archived = 0"

            if f.get("topic_ids"):
                ph = ",".join("?" for _ in f["topic_ids"])
                query += f" AND s.topic_id IN ({ph})"
                params.extend(f["topic_ids"])

            if f.get("subtopic_ids"):
                ph = ",".join("?" for _ in f["subtopic_ids"])
                query += f" AND q.subtopic_id IN ({ph})"
                params.extend(f["subtopic_ids"])

            if f.get("types"):
                ph = ",".join("?" for _ in f["types"])
                query += f" AND q.question_type IN ({ph})"
                params.extend(f["types"])

            if f.get("difficulties"):
                ph = ",".join("?" for _ in f["difficulties"])
                query += f" AND q.difficulty IN ({ph})"
                params.extend(f["difficulties"])

            row = self.db.fetch_one(query, tuple(params))
            count = (row.get("cnt", 0) if isinstance(row, dict) else 0) if row else 0
            self.logger.debug(MODULE_NAME, "get_question_count", f"Count={count}")
            return count

        except Exception as e:
            self.logger.error(MODULE_NAME, "get_question_count", f"Error: {e}",
                              {"traceback": traceback.format_exc()})
            return 0

    # ══════════════════════════════════════════════════
    # SECTION 4: STATISTICS & SPACED REPETITION
    # ══════════════════════════════════════════════════

    def update_question_stats(self, question_id: int, is_correct: bool) -> Result:
        """
        Update attempt statistics for a question after an answer.

        Increments times_asked, conditionally increments times_correct,
        and recalculates accuracy_rate as a percentage.

        Args:
            question_id: ID of the answered question.
            is_correct: Whether the user's answer was correct.

        Returns:
            Result with data={times_asked, times_correct, accuracy_rate}.
        """
        self.logger.debug(MODULE_NAME, "update_question_stats", "Entered",
                          {"question_id": question_id, "is_correct": is_correct})
        try:
            existing = self.db.fetch_one(
                "SELECT times_asked, times_correct FROM questions WHERE id = ?",
                (question_id,),
            )
            if not existing:
                return Result(success=False,
                              error=f"Question {question_id} not found",
                              error_code="NOT_FOUND")

            asked = (existing.get("times_asked", 0)
                     if isinstance(existing, dict) else existing["times_asked"]) + 1
            correct = (existing.get("times_correct", 0)
                       if isinstance(existing, dict) else existing["times_correct"])
            correct += 1 if is_correct else 0
            accuracy = round((correct / asked) * 100, 2) if asked > 0 else 0.0
            now = datetime.utcnow().isoformat()

            result = self.db.execute(
                """UPDATE questions
                   SET times_asked=?, times_correct=?, accuracy_rate=?, updated_at=?
                   WHERE id=?""",
                (asked, correct, accuracy, now, question_id),
            )
            if not result.success:
                return Result(success=False, error=f"Stats update failed: {result.error}",
                              error_code="DB_ERROR")

            self.logger.debug(MODULE_NAME, "update_question_stats",
                              f"Q{question_id}: asked={asked}, acc={accuracy}%")
            return Result(success=True, data={
                "times_asked": asked, "times_correct": correct,
                "accuracy_rate": accuracy,
            })

        except Exception as e:
            tb = traceback.format_exc()
            self.logger.error(MODULE_NAME, "update_question_stats",
                              f"Unexpected error: {e}", {"traceback": tb})
            return Result(success=False, error=str(e), error_code="UNEXPECTED_ERROR")

    def update_leitner_box(self, question_id: int, is_correct: bool) -> Result:
        """
        Update the Leitner spaced-repetition box for a question.

        Correct answer → box incremented (max 5), review interval lengthened.
        Wrong answer → box reset to 1, review due soon.

        Leitner intervals: Box1=1d, Box2=3d, Box3=7d, Box4=14d, Box5=30d.

        Args:
            question_id: ID of the question.
            is_correct: Whether the answer was correct.

        Returns:
            Result with data={leitner_box, next_review_at, previous_box}.
        """
        self.logger.debug(MODULE_NAME, "update_leitner_box", "Entered",
                          {"question_id": question_id, "is_correct": is_correct})
        try:
            existing = self.db.fetch_one(
                "SELECT leitner_box FROM questions WHERE id = ?", (question_id,))
            if not existing:
                return Result(success=False,
                              error=f"Question {question_id} not found",
                              error_code="NOT_FOUND")

            prev_box = existing.get("leitner_box", 1) if isinstance(existing, dict) \
                else existing["leitner_box"]
            new_box = min(prev_box + 1, 5) if is_correct else 1
            next_review = self._calculate_next_review(new_box)
            now = datetime.utcnow().isoformat()

            result = self.db.execute(
                """UPDATE questions
                   SET leitner_box=?, next_review_at=?, updated_at=?
                   WHERE id=?""",
                (new_box, next_review, now, question_id),
            )
            if not result.success:
                return Result(success=False,
                              error=f"Leitner update failed: {result.error}",
                              error_code="DB_ERROR")

            self.logger.debug(MODULE_NAME, "update_leitner_box",
                              f"Q{question_id}: box {prev_box}→{new_box}")
            return Result(success=True, data={
                "leitner_box": new_box, "next_review_at": next_review,
                "previous_box": prev_box,
            })

        except Exception as e:
            tb = traceback.format_exc()
            self.logger.error(MODULE_NAME, "update_leitner_box",
                              f"Unexpected error: {e}", {"traceback": tb})
            return Result(success=False, error=str(e), error_code="UNEXPECTED_ERROR")

    def get_due_for_review(
        self, subtopic_ids: Optional[List[int]] = None
    ) -> List[dict]:
        """
        Get questions due for spaced-repetition review (next_review_at <= now).

        Args:
            subtopic_ids: Optional list of subtopic IDs to filter by.

        Returns:
            List of question dicts ordered by review urgency (earliest first).
        """
        self.logger.debug(MODULE_NAME, "get_due_for_review", "Entered",
                          {"subtopic_ids": subtopic_ids})
        try:
            now = datetime.utcnow().isoformat()
            query = """
                SELECT q.*, s.name AS subtopic_name, t.name AS topic_name
                FROM questions q
                JOIN subtopics s ON q.subtopic_id = s.id
                JOIN topics t ON s.topic_id = t.id
                WHERE q.is_archived = 0
                  AND q.next_review_at IS NOT NULL
                  AND q.next_review_at <= ?
            """
            params: List[Any] = [now]

            if subtopic_ids:
                ph = ",".join("?" for _ in subtopic_ids)
                query += f" AND q.subtopic_id IN ({ph})"
                params.extend(subtopic_ids)

            query += " ORDER BY q.next_review_at ASC, q.leitner_box ASC"

            results = self.db.fetch_all(query, tuple(params))
            parsed = self._parse_question_rows(results)

            self.logger.debug(MODULE_NAME, "get_due_for_review",
                              f"{len(parsed)} questions due for review")
            return parsed

        except Exception as e:
            self.logger.error(MODULE_NAME, "get_due_for_review", f"Error: {e}",
                              {"traceback": traceback.format_exc()})
            return []

    # ══════════════════════════════════════════════════
    # SECTION 5: ANSWER CHECKING
    # ══════════════════════════════════════════════════

    def check_answer(self, question_id: int, user_answer: str) -> Result:
        """
        Validate a user's answer against the stored correct answer.

        Type-specific logic:
        - MCQ: case-insensitive exact match of option text.
        - True/False: case-insensitive exact match.
        - Fill-blank: case-insensitive exact match.
        - Short answer: fuzzy match (thefuzz ratio ≥ FUZZY_MATCH_THRESHOLD).
        - Match: JSON pair comparison.

        Args:
            question_id: ID of the question being answered.
            user_answer: The user's submitted answer string.

        Returns:
            Result with data={is_correct, correct_answer, explanation,
            hint, similarity, question_type}.
        """
        self.logger.debug(MODULE_NAME, "check_answer", "Entered",
                          {"question_id": question_id})
        try:
            question = self.get_question(question_id)
            if not question:
                return Result(success=False,
                              error=f"Question {question_id} not found",
                              error_code="NOT_FOUND")

            correct = question.get("correct_answer", "").strip()
            q_type = question.get("question_type", "mcq")
            user_clean = (user_answer or "").strip()
            is_correct = False
            similarity = 100

            if q_type in ("mcq", "true_false", "fill_blank"):
                is_correct = user_clean.lower() == correct.lower()

            elif q_type == "short_answer":
                if FUZZY_AVAILABLE:
                    similarity = fuzz.ratio(user_clean.lower(), correct.lower())
                    is_correct = similarity >= FUZZY_MATCH_THRESHOLD
                else:
                    is_correct = user_clean.lower() == correct.lower()
                    similarity = 100 if is_correct else 0

            elif q_type == "match":
                is_correct = self._check_match_answer(user_clean, correct)

            else:
                is_correct = user_clean.lower() == correct.lower()

            data = {
                "is_correct": is_correct,
                "correct_answer": correct,
                "explanation": question.get("explanation", ""),
                "hint": question.get("hint", ""),
                "similarity": similarity,
                "question_type": q_type,
            }

            self.logger.debug(MODULE_NAME, "check_answer",
                              f"Q{question_id}: {'correct' if is_correct else 'wrong'}")
            return Result(success=True, data=data)

        except Exception as e:
            tb = traceback.format_exc()
            self.logger.error(MODULE_NAME, "check_answer",
                              f"Error: {e}", {"traceback": tb})
            return Result(success=False, error=str(e), error_code="UNEXPECTED_ERROR")

    # ══════════════════════════════════════════════════
    # SECTION 6: PRIVATE HELPERS — HASHING & DEDUP
    # ══════════════════════════════════════════════════

    def _compute_question_hash(self, question_text: str) -> str:
        """Compute SHA256 hash of normalized question text for dedup."""
        normalized = self._normalize_text(question_text)
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    def _normalize_text(self, text: str) -> str:
        """Lowercase, strip, collapse whitespace for consistent comparison."""
        if not text:
            return ""
        return " ".join(text.lower().strip().split())

    def _check_duplicate_exact(self, question_hash: str) -> Result:
        """Check import_history for exact hash match. Returns data=id or None."""
        existing = self.db.fetch_one(
            "SELECT id FROM questions WHERE question_hash = ? AND is_archived = 0",
            (question_hash,),
        )
        eid = (existing.get("id") if isinstance(existing, dict)
               else existing["id"]) if existing else None
        return Result(success=True, data=eid)

    def _check_fuzzy_duplicate(self, question_text: str) -> Result:
        """
        Check for near-duplicate questions via fuzzy string matching.

        Scans the most recent 500 active questions and returns the first
        match above FUZZY_MATCH_THRESHOLD.

        Returns:
            Result with data=(similar_id, score) or data=None.
        """
        if not FUZZY_AVAILABLE:
            return Result(success=True, data=None)
        try:
            rows = self.db.fetch_all(
                """SELECT id, question_text FROM questions
                   WHERE is_archived = 0 ORDER BY id DESC LIMIT 500""", (),
            )
            if not rows:
                return Result(success=True, data=None)

            norm_new = self._normalize_text(question_text)
            for r in rows:
                r_dict = dict(r) if not isinstance(r, dict) else r
                norm_exist = self._normalize_text(r_dict.get("question_text", ""))
                score = fuzz.ratio(norm_new, norm_exist)
                if score >= FUZZY_MATCH_THRESHOLD:
                    return Result(success=True, data=(r_dict.get("id"), score))
            return Result(success=True, data=None)

        except Exception:
            return Result(success=True, data=None)

    # ══════════════════════════════════════════════════
    # SECTION 7: PRIVATE HELPERS — VALIDATION
    # ══════════════════════════════════════════════════

    def _validate_options(
        self, question_type: str, options: List, correct_answer: str
    ) -> Result:
        """
        Validate that options are consistent with the question type.

        MCQ: ≥2 options, correct_answer must be among them.
        True/False: correct_answer must be 'True' or 'False'.
        Match: options must contain 'pairs' key if provided as dict.
        Fill-blank/Short-answer: no option validation needed.
        """
        if question_type == "mcq":
            if not options or len(options) < 2:
                return Result(success=False,
                              error="MCQ requires at least 2 options",
                              error_code="INVALID_OPTIONS")
            opt_lower = [str(o).strip().lower() for o in options]
            if correct_answer.strip().lower() not in opt_lower:
                return Result(
                    success=False,
                    error="Correct answer must match one of the MCQ options",
                    error_code="INVALID_OPTIONS",
                )

        elif question_type == "true_false":
            if correct_answer.strip().lower() not in ("true", "false"):
                return Result(success=False,
                              error="True/False answer must be 'True' or 'False'",
                              error_code="INVALID_OPTIONS")

        elif question_type == "match" and options:
            try:
                data = json.loads(options) if isinstance(options, str) else options
                if isinstance(data, dict) and "pairs" not in data:
                    return Result(success=False,
                                  error="Match options must contain 'pairs' key",
                                  error_code="INVALID_OPTIONS")
            except (json.JSONDecodeError, TypeError):
                return Result(success=False,
                              error="Match options must be valid JSON",
                              error_code="INVALID_OPTIONS")

        return Result(success=True)

    def _calculate_next_review(self, leitner_box: int) -> str:
        """Calculate next_review_at ISO timestamp from Leitner box intervals."""
        intervals = (LEITNER_INTERVALS if isinstance(LEITNER_INTERVALS, dict)
                     else {1: 1, 2: 3, 3: 7, 4: 14, 5: 30})
        days = intervals.get(leitner_box, 1)
        return (datetime.utcnow() + timedelta(days=days)).isoformat()

    def _check_match_answer(self, user_answer: str, correct_answer: str) -> bool:
        """Compare match-type answers by parsing and comparing JSON pairs."""
        try:
            user_data = json.loads(user_answer) if isinstance(user_answer, str) \
                else user_answer
            correct_data = json.loads(correct_answer) if isinstance(correct_answer, str) \
                else correct_answer

            if isinstance(user_data, dict) and isinstance(correct_data, dict):
                return user_data == correct_data
            if isinstance(user_data, list) and isinstance(correct_data, list):
                return (sorted(str(p) for p in user_data) ==
                        sorted(str(p) for p in correct_data))
            return str(user_data).lower().strip() == str(correct_data).lower().strip()
        except (json.JSONDecodeError, TypeError):
            return user_answer.strip().lower() == correct_answer.strip().lower()

    def _parse_question_rows(self, rows: Optional[List]) -> List[dict]:
        """Convert raw DB rows to dicts with parsed JSON options field."""
        parsed = []
        for r in (rows or []):
            d = dict(r) if not isinstance(r, dict) else r.copy()
            if "options" in d and isinstance(d["options"], str):
                try:
                    d["options"] = json.loads(d["options"])
                except (json.JSONDecodeError, TypeError):
                    d["options"] = []
            parsed.append(d)
        return parsed

    # ══════════════════════════════════════════════════
    # SECTION 8: PRIVATE HELPERS — BULK IMPORT PARSERS
    # ══════════════════════════════════════════════════

    def _parse_csv_questions(self, file_path: str) -> Result:
        """
        Parse question rows from a CSV file.

        Tries multiple encodings. Normalizes each row via _normalize_import_row.

        Returns:
            Result with data=list of normalized row dicts.
        """
        self.logger.debug(MODULE_NAME, "_parse_csv_questions", "Parsing CSV")
        try:
            rows: List[dict] = []
            for enc in ("utf-8", "utf-8-sig", "latin-1", "cp1252"):
                try:
                    with open(file_path, "r", encoding=enc, newline="") as f:
                        sample = f.read(8192)
                        f.seek(0)
                        try:
                            dialect = csv.Sniffer().sniff(sample)
                        except csv.Error:
                            dialect = csv.excel
                        reader = csv.DictReader(f, dialect=dialect)
                        for raw in reader:
                            norm = self._normalize_import_row(raw)
                            if norm:
                                rows.append(norm)
                    break
                except UnicodeDecodeError:
                    continue

            if not rows:
                return Result(success=False, error="No valid rows in CSV",
                              error_code="EMPTY_FILE")
            return Result(success=True, data=rows)

        except Exception as e:
            return Result(success=False, error=f"CSV parse error: {e}",
                          error_code="PARSE_ERROR")

    def _parse_xlsx_questions(self, file_path: str) -> Result:
        """Parse question rows from an XLSX/XLS file via openpyxl."""
        self.logger.debug(MODULE_NAME, "_parse_xlsx_questions", "Parsing XLSX")
        try:
            if not OPENPYXL_AVAILABLE:
                return Result(success=False,
                              error="openpyxl not installed for XLSX parsing",
                              error_code="MISSING_DEPENDENCY")

            wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
            ws = wb.active
            if not ws:
                wb.close()
                return Result(success=False, error="No active sheet",
                              error_code="EMPTY_FILE")

            rows: List[dict] = []
            headers: List[str] = []

            for idx, row in enumerate(ws.iter_rows(values_only=True)):
                if idx == 0:
                    headers = [(str(c).strip().lower() if c else "") for c in row]
                    continue
                if not any(c for c in row):
                    continue
                raw = {}
                for ci, cell in enumerate(row):
                    if ci < len(headers) and headers[ci]:
                        raw[headers[ci]] = str(cell) if cell is not None else ""
                norm = self._normalize_import_row(raw)
                if norm:
                    rows.append(norm)

            wb.close()
            if not rows:
                return Result(success=False, error="No valid rows in XLSX",
                              error_code="EMPTY_FILE")
            return Result(success=True, data=rows)

        except Exception as e:
            return Result(success=False, error=f"XLSX parse error: {e}",
                          error_code="PARSE_ERROR")

    def _parse_json_questions(self, file_path: str) -> Result:
        """Parse question objects from a JSON file (array or {questions:[...]})."""
        self.logger.debug(MODULE_NAME, "_parse_json_questions", "Parsing JSON")
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                data = json.load(f)

            if isinstance(data, dict):
                data = data.get("questions", [data])
            if not isinstance(data, list):
                return Result(success=False,
                              error="JSON must be an array of question objects",
                              error_code="INVALID_FORMAT")

            rows = [self._normalize_import_row(item) for item in data
                    if isinstance(item, dict)]
            rows = [r for r in rows if r]

            if not rows:
                return Result(success=False, error="No valid questions in JSON",
                              error_code="EMPTY_FILE")
            return Result(success=True, data=rows)

        except json.JSONDecodeError as e:
            return Result(success=False, error=f"Invalid JSON: {e}",
                          error_code="INVALID_JSON")
        except Exception as e:
            return Result(success=False, error=f"JSON parse error: {e}",
                          error_code="PARSE_ERROR")

    def _normalize_import_row(self, raw: dict) -> Optional[dict]:
        """
        Normalize a raw import row into the standard question field schema.

        Maps various column-name conventions to canonical field names.
        Returns None if the row lacks required fields (question_text, correct_answer).
        """
        if not raw:
            return None

        n = {k.strip().lower().replace(" ", "_"): v for k, v in raw.items() if v}

        q_type = n.get("question_type", n.get("type", "mcq")).strip().lower()
        q_text = n.get("question_text", n.get("question", "")).strip()
        if not q_text:
            return None

        options = []
        for key in ("option_a", "option_b", "option_c", "option_d"):
            val = n.get(key, "").strip()
            if val:
                options.append(val)
        if not options and "options" in n:
            o = n["options"]
            if isinstance(o, list):
                options = o
            elif isinstance(o, str):
                try:
                    options = json.loads(o)
                except (json.JSONDecodeError, TypeError):
                    pass

        answer = n.get("correct_answer", n.get("answer", "")).strip()
        if not answer:
            return None

        return {
            "question_type": q_type,
            "question_text": q_text,
            "options": options,
            "correct_answer": answer,
            "explanation": n.get("explanation", "").strip(),
            "hint": n.get("hint", "").strip(),
            "difficulty": n.get("difficulty", "medium").strip().lower(),
            "topic": n.get("topic", "").strip(),
            "subtopic": n.get("subtopic", "").strip(),
        }

    def _process_import_row(self, row: dict, row_number: int) -> Result:
        """
        Validate and insert one import row. Resolves topic/subtopic by name.

        Returns Result with error_code='DUPLICATE' for duplicate detection,
        other codes for validation failures.
        """
        try:
            q_type = row.get("question_type", "mcq")
            if q_type not in _VALID_TYPES:
                return Result(success=False,
                              error=f"Row {row_number}: invalid type '{q_type}'",
                              error_code="INVALID_TYPE")

            opts = row.get("options", [])
            if q_type == "mcq" and len(opts) < 2:
                return Result(success=False,
                              error=f"Row {row_number}: MCQ needs ≥2 options",
                              error_code="INVALID_OPTIONS")

            subtopic_id = self._resolve_subtopic(
                row.get("topic", ""), row.get("subtopic", ""))

            return self.create_question(
                subtopic_id=subtopic_id,
                question_type=q_type,
                question_text=row.get("question_text", ""),
                options=opts,
                correct_answer=row.get("correct_answer", ""),
                explanation=row.get("explanation", ""),
                hint=row.get("hint", ""),
                difficulty=row.get("difficulty", "medium"),
                source_type="csv_import",
            )
        except Exception as e:
            return Result(success=False,
                          error=f"Row {row_number}: {e}",
                          error_code="PROCESS_ERROR")

    def _resolve_subtopic(self, topic_name: str, subtopic_name: str) -> int:
        """
        Resolve topic+subtopic name pair to a subtopic_id.

        Creates the topic and/or subtopic record if they do not already exist.
        Falls back to General/Uncategorized if names are empty.

        Returns:
            The resolved subtopic ID (integer).
        """
        topic_name = topic_name.strip() if topic_name else "General"
        subtopic_name = subtopic_name.strip() if subtopic_name else "Uncategorized"

        # ── Find or create topic ──
        topic = self.db.fetch_one(
            "SELECT id FROM topics WHERE name = ?", (topic_name,))
        if topic:
            topic_id = topic.get("id") if isinstance(topic, dict) else topic["id"]
        else:
            now = datetime.utcnow().isoformat()
            res = self.db.execute(
                """INSERT INTO topics (name, description, color_code,
                   sort_order, created_at, updated_at)
                   VALUES (?,?,?,?,?,?)""",
                (topic_name, "", "#4A90D9", 0, now, now),
            )
            topic_id = res.data.lastrowid if (res.success and res.data) else 1
            self.logger.info(MODULE_NAME, "_resolve_subtopic",
                             f"Auto-created topic '{topic_name}' (ID: {topic_id})")

        # ── Find or create subtopic ──
        sub = self.db.fetch_one(
            "SELECT id FROM subtopics WHERE topic_id = ? AND name = ?",
            (topic_id, subtopic_name),
        )
        if sub:
            return sub.get("id") if isinstance(sub, dict) else sub["id"]

        now = datetime.utcnow().isoformat()
        res = self.db.execute(
            """INSERT INTO subtopics (topic_id, name, description,
               sort_order, mastery_pct, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?)""",
            (topic_id, subtopic_name, "", 0, 0.0, now, now),
        )
        sid = res.data.lastrowid if (res.success and res.data) else 1
        self.logger.info(MODULE_NAME, "_resolve_subtopic",
                         f"Auto-created subtopic '{subtopic_name}' (ID: {sid})")
        return sid