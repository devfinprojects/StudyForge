"""
StudyForge - Question Cache (M33)

Purpose: Pre-fetch and cache questions for study sessions in memory,
         ensuring instant question loading after the loading screen so
         that timers start only once all questions are ready. Provides
         thread-safe access, per-session keying, difficulty swapping
         for adaptive modes, cache invalidation on data mutations,
         and transparent re-fetch on cache miss.

Dependencies:
    - M06: question_manager (question retrieval and filtering)
    - M20: db_manager (direct DB access for pool queries)
    - M03: constants (enums, thresholds, Result)
    - M32: logger (centralized logging)

Layer: Data (Level 4)

Cache Rules (from PRD Section 18.5):
    - Cache lives in memory ONLY (never persisted to DB)
    - Each mode session gets a unique session_key
    - Cache populated BEFORE timer starts
    - Loading screen shown during prefetch
    - If cache miss: re-fetch from DB (transparent to mode engine)
"""

import copy
import json
import random
import threading
import traceback
import uuid
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from config.constants import (
    DIFFICULTY_LEVELS,
    QUESTION_TYPES,
    Result,
)
from data.db_manager import DBManager
from tools.logger import AppLogger

# Module identity
MODULE_NAME = "question_cache"

# Internal sentinel for "no value"
_SENTINEL = object()

# Maximum number of concurrent sessions to keep cached
_MAX_CACHED_SESSIONS = 20

# Pool size multiplier — how many extra questions to fetch for swaps
_POOL_MULTIPLIER = 3


class QuestionCache:
    """
    Thread-safe in-memory question cache for study sessions.

    Manages per-session question lists, supports sequential and indexed
    access, difficulty swapping for adaptive modes, and automatic
    invalidation when the underlying question bank changes.

    All public methods are thread-safe via an internal reentrant lock.
    All mutation-triggering operations in other modules should call
    invalidate_all() or invalidate(session_key) as appropriate.

    Attributes:
        _cache: Maps session_key → list of question dicts (the session queue).
        _pools: Maps session_key → list of extra questions for swaps.
        _valid: Maps session_key → boolean validity flag.
        _cursors: Maps session_key → current position index in the queue.
        _metadata: Maps session_key → dict of session metadata (filters, etc.).
        _lock: Threading lock for all cache access.
    """

    def __init__(self, db_manager: DBManager, logger: AppLogger):
        """
        Initialize QuestionCache with database and logger references.

        Args:
            db_manager: DBManager instance for fallback DB queries.
            logger: AppLogger instance for centralized logging.
        """
        self._db = db_manager
        self._logger = logger

        self._cache: Dict[str, List[dict]] = {}
        self._pools: Dict[str, List[dict]] = {}
        self._valid: Dict[str, bool] = {}
        self._cursors: Dict[str, int] = {}
        self._metadata: Dict[str, dict] = {}
        self._lock = threading.RLock()

        self._logger.debug(MODULE_NAME, "__init__", "QuestionCache initialized")

    # ══════════════════════════════════════════════════
    # SECTION 1: SESSION KEY GENERATION
    # ══════════════════════════════════════════════════

    def generate_session_key(self, mode: str = "generic") -> str:
        """
        Generate a unique session key for cache identification.

        Combines the mode label with a UUID4 and timestamp to guarantee
        uniqueness even across rapid successive sessions.

        Args:
            mode: Study mode name (exam, practice, flashcard, etc.).

        Returns:
            Unique session key string.
        """
        self._logger.debug(MODULE_NAME, "generate_session_key", "Entered",
                           {"mode": mode})
        ts = datetime.utcnow().strftime("%Y%m%d%H%M%S%f")
        uid = uuid.uuid4().hex[:12]
        key = f"{mode}_{ts}_{uid}"
        self._logger.debug(MODULE_NAME, "generate_session_key",
                           f"Generated key: {key}")
        return key

    # ══════════════════════════════════════════════════
    # SECTION 2: PREFETCH — LOAD INTO CACHE
    # ══════════════════════════════════════════════════

    def prefetch(
        self,
        session_key: str,
        filters: Dict[str, Any],
        count: Optional[int] = None,
        shuffle: bool = True,
        prioritize_due: bool = False,
        progress_callback: Optional[Callable[[int, int], None]] = None,
    ) -> Result:
        """
        Load questions matching filters into the cache for a session.

        Fetches from the database, optionally prioritises spaced-repetition
        due questions, shuffles if requested, and stores in internal cache
        under the given session_key. Also fetches a larger pool for
        adaptive difficulty swapping.

        This method MUST be called BEFORE the session timer starts. The
        calling UI should show a loading screen during this operation.

        Args:
            session_key: Unique session identifier from generate_session_key().
            filters: Dict with optional keys:
                - topic_ids: List[int] — filter by topic IDs.
                - subtopic_ids: List[int] — filter by subtopic IDs.
                - types: List[str] — filter by question type codes.
                - difficulties: List[str] — filter by difficulty levels.
                - exclude_ids: List[int] — question IDs to exclude.
                - leitner_box: int — filter by specific Leitner box.
                - bookmarked_only: bool — only bookmarked questions.
                - include_archived: bool — include archived questions.
            count: Number of questions for the session queue. If None,
                   all matching questions are included.
            shuffle: Whether to randomize question order.
            prioritize_due: If True, spaced-repetition due questions
                            appear first in the queue.
            progress_callback: Optional callable(current, total) for
                               progress reporting to the UI.

        Returns:
            Result(success=True, data={cached_count, pool_count, session_key})
            Result(success=False, error=...) if insufficient questions.
        """
        self._logger.debug(MODULE_NAME, "prefetch", "Entered", {
            "session_key": session_key,
            "filters": filters,
            "count": count,
        })
        try:
            with self._lock:
                # ── Evict oldest sessions if at capacity ──
                self._evict_if_needed()

                # ── Report progress: starting ──
                if progress_callback:
                    progress_callback(0, 100)

                # ── Build query from filters ──
                all_questions = self._fetch_questions_from_db(filters)

                if progress_callback:
                    progress_callback(30, 100)

                if not all_questions:
                    self._logger.warning(
                        MODULE_NAME, "prefetch",
                        "No questions match filters",
                        {"filters": filters},
                    )
                    return Result(
                        success=False,
                        error="No questions match your filters. Adjust selection.",
                        error_code="NO_QUESTIONS",
                    )

                # ── Separate due-for-review questions if prioritizing ──
                due_questions: List[dict] = []
                other_questions: List[dict] = []

                if prioritize_due:
                    now = datetime.utcnow().isoformat()
                    for q in all_questions:
                        review_at = q.get("next_review_at")
                        if review_at and review_at <= now:
                            due_questions.append(q)
                        else:
                            other_questions.append(q)
                else:
                    other_questions = list(all_questions)

                if progress_callback:
                    progress_callback(50, 100)

                # ── Shuffle within each group ──
                if shuffle:
                    random.shuffle(due_questions)
                    random.shuffle(other_questions)

                # ── Combine: due first, then others ──
                combined = due_questions + other_questions

                # ── Select session queue (limited by count) ──
                effective_count = count if count else len(combined)
                if effective_count > len(combined):
                    effective_count = len(combined)

                session_queue = combined[:effective_count]
                remaining = combined[effective_count:]

                if progress_callback:
                    progress_callback(70, 100)

                # ── Build swap pool from remaining questions ──
                pool_size = min(
                    len(remaining),
                    effective_count * _POOL_MULTIPLIER,
                )
                swap_pool = remaining[:pool_size]

                # ── Store in cache ──
                self._cache[session_key] = [copy.deepcopy(q) for q in session_queue]
                self._pools[session_key] = [copy.deepcopy(q) for q in swap_pool]
                self._valid[session_key] = True
                self._cursors[session_key] = 0
                self._metadata[session_key] = {
                    "filters": copy.deepcopy(filters),
                    "count": effective_count,
                    "total_available": len(all_questions),
                    "due_count": len(due_questions),
                    "created_at": datetime.utcnow().isoformat(),
                    "shuffle": shuffle,
                }

                if progress_callback:
                    progress_callback(100, 100)

                self._logger.info(
                    MODULE_NAME, "prefetch",
                    f"Cached {len(session_queue)} questions "
                    f"(pool: {len(swap_pool)}) for session {session_key}",
                )

                return Result(success=True, data={
                    "cached_count": len(session_queue),
                    "pool_count": len(swap_pool),
                    "session_key": session_key,
                    "total_available": len(all_questions),
                    "due_count": len(due_questions),
                })

        except Exception as e:
            tb = traceback.format_exc()
            self._logger.error(MODULE_NAME, "prefetch",
                               f"Prefetch error: {e}", {"traceback": tb})
            return Result(success=False, error=str(e),
                          error_code="PREFETCH_ERROR")

    # ══════════════════════════════════════════════════
    # SECTION 3: ACCESS — GET QUESTIONS FROM CACHE
    # ══════════════════════════════════════════════════

    def get_next(self, session_key: str) -> Optional[dict]:
        """
        Get the next question from the session cache and advance the cursor.

        If the cache is invalid or exhausted, returns None. The calling
        mode engine should interpret None as "session complete".

        Args:
            session_key: The session's cache key.

        Returns:
            Deep copy of the next question dict, or None if done/invalid.
        """
        self._logger.debug(MODULE_NAME, "get_next", "Entered",
                           {"session_key": session_key})
        try:
            with self._lock:
                if not self._is_session_active(session_key):
                    self._logger.warning(MODULE_NAME, "get_next",
                                         f"Session {session_key} not active/valid")
                    return None

                cache = self._cache[session_key]
                cursor = self._cursors[session_key]

                if cursor >= len(cache):
                    self._logger.debug(MODULE_NAME, "get_next",
                                       f"Session {session_key}: all questions served")
                    return None

                question = copy.deepcopy(cache[cursor])
                question["_cache_index"] = cursor
                question["_cache_position"] = cursor + 1
                question["_cache_total"] = len(cache)
                self._cursors[session_key] = cursor + 1

                self._logger.debug(
                    MODULE_NAME, "get_next",
                    f"Serving Q{question.get('id', '?')} "
                    f"({cursor + 1}/{len(cache)})",
                )
                return question

        except Exception as e:
            self._logger.error(MODULE_NAME, "get_next",
                               f"Error: {e}",
                               {"traceback": traceback.format_exc()})
            return None

    def get_by_index(self, session_key: str, idx: int) -> Optional[dict]:
        """
        Get a specific question by its index in the session queue.

        Does NOT advance the cursor. Used for non-strict exam mode where
        the user can navigate freely between questions.

        Args:
            session_key: The session's cache key.
            idx: Zero-based index in the queue.

        Returns:
            Deep copy of the question dict, or None if index out of range.
        """
        self._logger.debug(MODULE_NAME, "get_by_index", "Entered",
                           {"session_key": session_key, "idx": idx})
        try:
            with self._lock:
                if not self._is_session_active(session_key):
                    return None

                cache = self._cache[session_key]
                if idx < 0 or idx >= len(cache):
                    self._logger.warning(
                        MODULE_NAME, "get_by_index",
                        f"Index {idx} out of range [0, {len(cache)-1}]",
                    )
                    return None

                question = copy.deepcopy(cache[idx])
                question["_cache_index"] = idx
                question["_cache_position"] = idx + 1
                question["_cache_total"] = len(cache)
                return question

        except Exception as e:
            self._logger.error(MODULE_NAME, "get_by_index",
                               f"Error: {e}",
                               {"traceback": traceback.format_exc()})
            return None

    def get_all_questions(self, session_key: str) -> List[dict]:
        """
        Get all questions in the session queue (deep copies).

        Used for non-strict exam mode UI to render the full question list.

        Args:
            session_key: The session's cache key.

        Returns:
            List of question dicts with cache metadata, or empty list.
        """
        self._logger.debug(MODULE_NAME, "get_all_questions", "Entered",
                           {"session_key": session_key})
        try:
            with self._lock:
                if not self._is_session_active(session_key):
                    return []

                cache = self._cache[session_key]
                result = []
                for i, q in enumerate(cache):
                    qc = copy.deepcopy(q)
                    qc["_cache_index"] = i
                    qc["_cache_position"] = i + 1
                    qc["_cache_total"] = len(cache)
                    result.append(qc)
                return result

        except Exception as e:
            self._logger.error(MODULE_NAME, "get_all_questions",
                               f"Error: {e}",
                               {"traceback": traceback.format_exc()})
            return []

    def get_current_index(self, session_key: str) -> int:
        """
        Get the current cursor position (next question index to serve).

        Args:
            session_key: The session's cache key.

        Returns:
            Current cursor index, or -1 if session not found.
        """
        with self._lock:
            return self._cursors.get(session_key, -1)

    def get_remaining_count(self, session_key: str) -> int:
        """
        Get the number of remaining unserved questions in the queue.

        Args:
            session_key: The session's cache key.

        Returns:
            Integer count of remaining questions, or 0.
        """
        with self._lock:
            if session_key not in self._cache:
                return 0
            total = len(self._cache[session_key])
            cursor = self._cursors.get(session_key, 0)
            remaining = max(0, total - cursor)
            return remaining

    def get_total_count(self, session_key: str) -> int:
        """
        Get the total number of questions in the session queue.

        Args:
            session_key: The session's cache key.

        Returns:
            Total queue length, or 0 if session not found.
        """
        with self._lock:
            if session_key not in self._cache:
                return 0
            return len(self._cache[session_key])

    # ══════════════════════════════════════════════════
    # SECTION 4: ADAPTIVE DIFFICULTY — SWAP QUESTIONS
    # ══════════════════════════════════════════════════

    def swap_difficulty(
        self,
        session_key: str,
        idx: int,
        new_difficulty: str,
    ) -> Result:
        """
        Replace a question at the given index with one of a different
        difficulty level from the swap pool.

        Used by adaptive difficulty (I10) in practice and exam modes.
        If no matching question is available in the pool, the original
        question is kept and a warning is returned.

        Args:
            session_key: The session's cache key.
            idx: Index in the session queue of the question to replace.
            new_difficulty: Target difficulty level (easy/medium/hard).

        Returns:
            Result(success=True, data=new_question_dict) on swap.
            Result(success=True, warnings=[...]) if no swap available.
            Result(success=False) on error.
        """
        self._logger.debug(MODULE_NAME, "swap_difficulty", "Entered", {
            "session_key": session_key,
            "idx": idx,
            "new_difficulty": new_difficulty,
        })
        try:
            with self._lock:
                if not self._is_session_active(session_key):
                    return Result(
                        success=False,
                        error=f"Session {session_key} not active",
                        error_code="SESSION_INVALID",
                    )

                cache = self._cache[session_key]
                pool = self._pools.get(session_key, [])

                if idx < 0 or idx >= len(cache):
                    return Result(
                        success=False,
                        error=f"Index {idx} out of range [0, {len(cache)-1}]",
                        error_code="INDEX_ERROR",
                    )

                # ── Find a question in the pool with the target difficulty ──
                swap_idx = None
                for pi, pq in enumerate(pool):
                    if pq.get("difficulty", "").lower() == new_difficulty.lower():
                        swap_idx = pi
                        break

                if swap_idx is None:
                    self._logger.warning(
                        MODULE_NAME, "swap_difficulty",
                        f"No {new_difficulty} question in pool for swap",
                    )
                    return Result(
                        success=True,
                        data=copy.deepcopy(cache[idx]),
                        warnings=[
                            f"No {new_difficulty} question available in pool. "
                            f"Keeping current question."
                        ],
                    )

                # ── Perform the swap ──
                old_question = cache[idx]
                new_question = pool.pop(swap_idx)
                cache[idx] = new_question
                pool.append(old_question)

                self._logger.info(
                    MODULE_NAME, "swap_difficulty",
                    f"Swapped Q{old_question.get('id', '?')} "
                    f"({old_question.get('difficulty', '?')}) → "
                    f"Q{new_question.get('id', '?')} ({new_difficulty})",
                )

                result_q = copy.deepcopy(new_question)
                result_q["_cache_index"] = idx
                result_q["_cache_position"] = idx + 1
                result_q["_cache_total"] = len(cache)

                return Result(success=True, data=result_q)

        except Exception as e:
            tb = traceback.format_exc()
            self._logger.error(MODULE_NAME, "swap_difficulty",
                               f"Error: {e}", {"traceback": tb})
            return Result(success=False, error=str(e),
                          error_code="SWAP_ERROR")

    def swap_next_difficulty(
        self, session_key: str, new_difficulty: str
    ) -> Result:
        """
        Swap the NEXT unserved question with one of a different difficulty.

        Convenience wrapper around swap_difficulty that targets the current
        cursor position. Used by adaptive difficulty when the mode engine
        detects a need to adjust after consecutive correct/wrong answers.

        Args:
            session_key: The session's cache key.
            new_difficulty: Target difficulty level.

        Returns:
            Result from swap_difficulty.
        """
        self._logger.debug(MODULE_NAME, "swap_next_difficulty", "Entered", {
            "session_key": session_key,
            "new_difficulty": new_difficulty,
        })
        with self._lock:
            cursor = self._cursors.get(session_key, 0)
            return self.swap_difficulty(session_key, cursor, new_difficulty)

    # ══════════════════════════════════════════════════
    # SECTION 5: INVALIDATION
    # ══════════════════════════════════════════════════

    def invalidate(self, session_key: str) -> None:
        """
        Mark a specific session's cache as invalid and clear its data.

        Called when a session completes or when the question bank changes
        in a way that affects only specific sessions.

        Args:
            session_key: The session's cache key to invalidate.
        """
        self._logger.debug(MODULE_NAME, "invalidate", "Entered",
                           {"session_key": session_key})
        with self._lock:
            self._valid[session_key] = False
            self._cache.pop(session_key, None)
            self._pools.pop(session_key, None)
            self._cursors.pop(session_key, None)
            self._metadata.pop(session_key, None)
            self._logger.info(MODULE_NAME, "invalidate",
                              f"Session {session_key} invalidated and cleared")

    def invalidate_all(self) -> None:
        """
        Invalidate and clear ALL cached sessions.

        Called when the question bank is modified (create/update/delete),
        topic/subtopic structure changes, or a bulk import completes.
        """
        self._logger.debug(MODULE_NAME, "invalidate_all", "Entered")
        with self._lock:
            count = len(self._cache)
            self._cache.clear()
            self._pools.clear()
            self._valid.clear()
            self._cursors.clear()
            self._metadata.clear()
            self._logger.info(MODULE_NAME, "invalidate_all",
                              f"All caches cleared ({count} sessions)")

    def is_valid(self, session_key: str) -> bool:
        """
        Check whether a session's cache is still valid.

        Args:
            session_key: The session's cache key.

        Returns:
            True if the session exists and is marked valid, False otherwise.
        """
        with self._lock:
            return self._valid.get(session_key, False)

    # ══════════════════════════════════════════════════
    # SECTION 6: SESSION METADATA & STATUS
    # ══════════════════════════════════════════════════

    def get_session_metadata(self, session_key: str) -> Optional[dict]:
        """
        Get metadata for a cached session (filters, counts, created_at).

        Args:
            session_key: The session's cache key.

        Returns:
            Metadata dict or None if session not found.
        """
        with self._lock:
            meta = self._metadata.get(session_key)
            return copy.deepcopy(meta) if meta else None

    def get_session_status(self, session_key: str) -> dict:
        """
        Get a status summary for a cached session.

        Returns:
            Dict with keys: exists, valid, total, cursor, remaining,
            pool_size, created_at.
        """
        with self._lock:
            exists = session_key in self._cache
            total = len(self._cache.get(session_key, []))
            cursor = self._cursors.get(session_key, 0)
            pool_size = len(self._pools.get(session_key, []))
            meta = self._metadata.get(session_key, {})

            return {
                "exists": exists,
                "valid": self._valid.get(session_key, False),
                "total": total,
                "cursor": cursor,
                "remaining": max(0, total - cursor),
                "pool_size": pool_size,
                "created_at": meta.get("created_at", ""),
            }

    def get_active_sessions(self) -> List[dict]:
        """
        Get status summaries for all active (valid) cached sessions.

        Returns:
            List of status dicts, one per active session.
        """
        with self._lock:
            sessions = []
            for key in list(self._cache.keys()):
                if self._valid.get(key, False):
                    status = self.get_session_status(key)
                    status["session_key"] = key
                    sessions.append(status)
            return sessions

    def reset_cursor(self, session_key: str) -> Result:
        """
        Reset the cursor for a session back to position 0.

        Used when re-starting a session without re-fetching questions
        (e.g., "Review Wrong Answers" that re-uses the same cache).

        Args:
            session_key: The session's cache key.

        Returns:
            Result indicating success or failure.
        """
        self._logger.debug(MODULE_NAME, "reset_cursor", "Entered",
                           {"session_key": session_key})
        with self._lock:
            if session_key not in self._cache:
                return Result(success=False,
                              error=f"Session {session_key} not found",
                              error_code="NOT_FOUND")
            self._cursors[session_key] = 0
            self._logger.info(MODULE_NAME, "reset_cursor",
                              f"Cursor reset for session {session_key}")
            return Result(success=True, data=session_key)

    # ══════════════════════════════════════════════════
    # SECTION 7: SUBSET CACHE — WRONG/MISSED QUESTIONS
    # ══════════════════════════════════════════════════

    def create_subset_cache(
        self,
        source_session_key: str,
        new_session_key: str,
        question_ids: List[int],
        shuffle: bool = True,
    ) -> Result:
        """
        Create a new cache session from a subset of questions in an
        existing session. Used for "Review Wrong Answers" and
        "Review Missed Cards" functionality.

        Args:
            source_session_key: The original session's cache key.
            new_session_key: The new session's cache key.
            question_ids: List of question IDs to include from the source.
            shuffle: Whether to randomize the subset order.

        Returns:
            Result(success=True, data={cached_count}) on success.
        """
        self._logger.debug(MODULE_NAME, "create_subset_cache", "Entered", {
            "source": source_session_key,
            "new": new_session_key,
            "count": len(question_ids),
        })
        try:
            with self._lock:
                self._evict_if_needed()

                # ── Try to pull from source cache first, fall back to DB ──
                subset: List[dict] = []

                source_cache = self._cache.get(source_session_key, [])
                source_pool = self._pools.get(source_session_key, [])
                all_source = source_cache + source_pool

                id_set = set(question_ids)
                found_ids = set()

                for q in all_source:
                    qid = q.get("id")
                    if qid in id_set and qid not in found_ids:
                        subset.append(copy.deepcopy(q))
                        found_ids.add(qid)

                # ── Fetch any missing IDs from DB ──
                missing = id_set - found_ids
                if missing:
                    for mid in missing:
                        row = self._fetch_question_by_id(mid)
                        if row:
                            subset.append(row)

                if not subset:
                    return Result(
                        success=False,
                        error="No questions found for subset",
                        error_code="NO_QUESTIONS",
                    )

                if shuffle:
                    random.shuffle(subset)

                self._cache[new_session_key] = subset
                self._pools[new_session_key] = []
                self._valid[new_session_key] = True
                self._cursors[new_session_key] = 0
                self._metadata[new_session_key] = {
                    "source_session": source_session_key,
                    "subset_ids": list(question_ids),
                    "count": len(subset),
                    "created_at": datetime.utcnow().isoformat(),
                    "shuffle": shuffle,
                }

                self._logger.info(
                    MODULE_NAME, "create_subset_cache",
                    f"Subset cache created: {len(subset)} questions "
                    f"in session {new_session_key}",
                )
                return Result(success=True, data={"cached_count": len(subset)})

        except Exception as e:
            tb = traceback.format_exc()
            self._logger.error(MODULE_NAME, "create_subset_cache",
                               f"Error: {e}", {"traceback": tb})
            return Result(success=False, error=str(e),
                          error_code="SUBSET_ERROR")

    # ══════════════════════════════════════════════════
    # SECTION 8: PRIVATE HELPERS — DB FETCH
    # ══════════════════════════════════════════════════

    def _fetch_questions_from_db(self, filters: Dict[str, Any]) -> List[dict]:
        """
        Fetch questions from the database matching the given filters.

        Builds a dynamic SQL query with JOIN to subtopics and topics
        for context. Returns raw dicts with parsed JSON options.

        Args:
            filters: Filter parameters (same schema as prefetch filters).

        Returns:
            List of question dicts with topic/subtopic context.
        """
        self._logger.debug(MODULE_NAME, "_fetch_questions_from_db",
                           "Building query", {"filters": filters})
        try:
            query = """
                SELECT q.*, s.name AS subtopic_name, s.topic_id,
                       t.name AS topic_name
                FROM questions q
                JOIN subtopics s ON q.subtopic_id = s.id
                JOIN topics t ON s.topic_id = t.id
                WHERE 1=1
            """
            params: list = []

            if not filters.get("include_archived", False):
                query += " AND q.is_archived = 0"

            if filters.get("topic_ids"):
                ids = filters["topic_ids"]
                ph = ",".join("?" for _ in ids)
                query += f" AND s.topic_id IN ({ph})"
                params.extend(ids)

            if filters.get("subtopic_ids"):
                ids = filters["subtopic_ids"]
                ph = ",".join("?" for _ in ids)
                query += f" AND q.subtopic_id IN ({ph})"
                params.extend(ids)

            if filters.get("types"):
                types = filters["types"]
                ph = ",".join("?" for _ in types)
                query += f" AND q.question_type IN ({ph})"
                params.extend(types)

            if filters.get("difficulties"):
                diffs = filters["difficulties"]
                ph = ",".join("?" for _ in diffs)
                query += f" AND q.difficulty IN ({ph})"
                params.extend(diffs)

            if filters.get("exclude_ids"):
                ids = filters["exclude_ids"]
                ph = ",".join("?" for _ in ids)
                query += f" AND q.id NOT IN ({ph})"
                params.extend(ids)

            if filters.get("leitner_box") is not None:
                query += " AND q.leitner_box = ?"
                params.append(filters["leitner_box"])

            if filters.get("bookmarked_only"):
                query += " AND q.is_bookmarked = 1"

            query += " ORDER BY q.id ASC"

            rows = self._db.fetch_all(query, tuple(params))
            return self._parse_rows(rows)

        except Exception as e:
            self._logger.error(MODULE_NAME, "_fetch_questions_from_db",
                               f"DB fetch error: {e}",
                               {"traceback": traceback.format_exc()})
            return []

    def _fetch_question_by_id(self, question_id: int) -> Optional[dict]:
        """
        Fetch a single question by ID from the database.

        Args:
            question_id: The question's primary key.

        Returns:
            Parsed question dict, or None if not found.
        """
        try:
            row = self._db.fetch_one(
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
            parsed = self._parse_rows([row])
            return parsed[0] if parsed else None
        except Exception:
            return None

    def _parse_rows(self, rows: Optional[list]) -> List[dict]:
        """
        Convert raw DB rows to dicts with JSON-parsed options field.

        Args:
            rows: Raw rows from db_manager.fetch_all / fetch_one.

        Returns:
            List of normalized question dicts.
        """
        result: List[dict] = []
        for r in (rows or []):
            d = dict(r) if not isinstance(r, dict) else r.copy()
            if "options" in d and isinstance(d["options"], str):
                try:
                    d["options"] = json.loads(d["options"])
                except (json.JSONDecodeError, TypeError):
                    d["options"] = []
            result.append(d)
        return result

    # ══════════════════════════════════════════════════
    # SECTION 9: PRIVATE HELPERS — CACHE MANAGEMENT
    # ══════════════════════════════════════════════════

    def _is_session_active(self, session_key: str) -> bool:
        """
        Check whether a session exists in cache and is valid.

        If the session exists but is marked invalid, transparently
        attempts a re-fetch using stored metadata filters. This
        implements the PRD rule: "If cache miss: re-fetch from DB
        (transparent to mode engine)."

        Args:
            session_key: The session's cache key.

        Returns:
            True if the session is active and valid, False otherwise.
        """
        if session_key not in self._cache:
            return False

        if self._valid.get(session_key, False):
            return True

        # ── Transparent re-fetch attempt ──
        meta = self._metadata.get(session_key)
        if meta and "filters" in meta:
            self._logger.warning(
                MODULE_NAME, "_is_session_active",
                f"Session {session_key} invalid, attempting re-fetch",
            )
            try:
                filters = meta["filters"]
                all_q = self._fetch_questions_from_db(filters)
                if all_q:
                    cursor = self._cursors.get(session_key, 0)
                    # ── Preserve cursor position if possible ──
                    old_ids = [q.get("id") for q in self._cache.get(session_key, [])]
                    new_cache = []
                    for oid in old_ids:
                        match = next((q for q in all_q if q.get("id") == oid), None)
                        if match:
                            new_cache.append(match)
                    # ── Append any new questions at end ──
                    existing_ids = set(q.get("id") for q in new_cache)
                    for q in all_q:
                        if q.get("id") not in existing_ids:
                            new_cache.append(q)

                    self._cache[session_key] = new_cache
                    self._valid[session_key] = True
                    self._cursors[session_key] = min(cursor, len(new_cache))
                    self._logger.info(MODULE_NAME, "_is_session_active",
                                      f"Session {session_key} re-fetched successfully")
                    return True
            except Exception as e:
                self._logger.error(MODULE_NAME, "_is_session_active",
                                   f"Re-fetch failed: {e}")

        return False

    def _evict_if_needed(self) -> None:
        """
        Evict the oldest invalid or completed sessions if the total number
        of cached sessions exceeds _MAX_CACHED_SESSIONS.

        Eviction priority:
        1. Invalid sessions (already marked invalid but not yet cleaned).
        2. Completed sessions (cursor >= total questions).
        3. Oldest sessions by creation timestamp.
        """
        if len(self._cache) < _MAX_CACHED_SESSIONS:
            return

        self._logger.debug(MODULE_NAME, "_evict_if_needed",
                           f"Cache at capacity ({len(self._cache)} sessions), evicting")

        # ── Phase 1: Remove invalid sessions ──
        invalid_keys = [
            k for k in list(self._cache.keys())
            if not self._valid.get(k, False)
        ]
        for k in invalid_keys:
            self._remove_session_data(k)

        if len(self._cache) < _MAX_CACHED_SESSIONS:
            return

        # ── Phase 2: Remove completed sessions ──
        completed_keys = [
            k for k in list(self._cache.keys())
            if self._cursors.get(k, 0) >= len(self._cache.get(k, []))
        ]
        for k in completed_keys:
            self._remove_session_data(k)

        if len(self._cache) < _MAX_CACHED_SESSIONS:
            return

        # ── Phase 3: Remove oldest by creation time ──
        keys_by_time = sorted(
            self._cache.keys(),
            key=lambda k: self._metadata.get(k, {}).get("created_at", ""),
        )
        while len(self._cache) >= _MAX_CACHED_SESSIONS and keys_by_time:
            oldest = keys_by_time.pop(0)
            self._remove_session_data(oldest)

        self._logger.debug(MODULE_NAME, "_evict_if_needed",
                           f"After eviction: {len(self._cache)} sessions")

    def _remove_session_data(self, session_key: str) -> None:
        """Remove all internal data structures for a session."""
        self._cache.pop(session_key, None)
        self._pools.pop(session_key, None)
        self._valid.pop(session_key, None)
        self._cursors.pop(session_key, None)
        self._metadata.pop(session_key, None)

    # ══════════════════════════════════════════════════
    # SECTION 10: UTILITY & DIAGNOSTICS
    # ══════════════════════════════════════════════════

    def get_cache_stats(self) -> dict:
        """
        Get overall cache statistics for diagnostics and monitoring.

        Returns:
            Dict with total_sessions, active_sessions, total_cached_questions,
            total_pool_questions, and memory_estimate_kb.
        """
        with self._lock:
            total_sessions = len(self._cache)
            active = sum(1 for v in self._valid.values() if v)
            total_q = sum(len(v) for v in self._cache.values())
            total_pool = sum(len(v) for v in self._pools.values())

            # ── Rough memory estimate (bytes) ──
            est_bytes = 0
            for key in self._cache:
                est_bytes += len(json.dumps(
                    self._cache[key], default=str
                ).encode("utf-8", errors="replace"))
            for key in self._pools:
                est_bytes += len(json.dumps(
                    self._pools[key], default=str
                ).encode("utf-8", errors="replace"))

            return {
                "total_sessions": total_sessions,
                "active_sessions": active,
                "total_cached_questions": total_q,
                "total_pool_questions": total_pool,
                "memory_estimate_kb": round(est_bytes / 1024, 2),
            }

    def clear_completed_sessions(self) -> int:
        """
        Remove all sessions whose cursor has reached the end of the queue.

        Returns:
            Number of sessions cleared.
        """
        self._logger.debug(MODULE_NAME, "clear_completed_sessions", "Entered")
        with self._lock:
            completed = [
                k for k in list(self._cache.keys())
                if self._cursors.get(k, 0) >= len(self._cache.get(k, []))
            ]
            for k in completed:
                self._remove_session_data(k)

            self._logger.info(
                MODULE_NAME, "clear_completed_sessions",
                f"Cleared {len(completed)} completed sessions",
            )
            return len(completed)

    def __repr__(self) -> str:
        """String representation for debugging."""
        with self._lock:
            active = sum(1 for v in self._valid.values() if v)
            total = len(self._cache)
            return (
                f"<QuestionCache sessions={total} active={active}>"
            )