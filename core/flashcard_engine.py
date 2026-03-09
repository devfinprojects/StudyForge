"""
StudyForge — Flashcard Engine (M11)

Purpose:
    Manage flashcard study sessions with card flip interface,
    Leitner spaced repetition system (I5), smart ordering (I12),
    and session tracking via the flashcard_sessions table.

Dependencies:
    M06 (question_manager) — Question CRUD, Leitner updates, stats
    M33 (question_cache)   — Pre-fetching cards for instant loading
    M20 (db_manager)       — Database operations
    M03 (constants)        — Enums, thresholds, Leitner intervals
    M32 (logger)           — Centralized logging

Layer: Application (Level 6)
"""

import json
import math
import random
import threading
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

MODULE_NAME = "flashcard_engine"


# ---------------------------------------------------------------------------
# Data Classes
# ---------------------------------------------------------------------------

@dataclass
class FlashcardConfig:
    """Configuration collected from the pre-start configuration dialog."""
    topic_ids: List[int] = field(default_factory=list)
    subtopic_ids: List[int] = field(default_factory=list)
    card_count: int = 20
    timer_per_card: Optional[int] = None      # seconds; None = no timer
    ordering: str = "random"                   # random / smart / spaced_repetition
    difficulty_filter: str = "all"             # all / easy / medium / hard
    type_filter: str = "all"                   # all / mcq / true_false / etc.


@dataclass
class FlashcardResult:
    """Aggregated results returned after a flashcard session completes."""
    session_id: int = 0
    total_cards: int = 0
    know_count: int = 0
    dont_know_count: int = 0
    partial_count: int = 0
    mastery_pct: float = 0.0
    duration_seconds: int = 0
    cards_per_minute: float = 0.0
    topic_breakdown: Dict[str, Dict[str, int]] = field(default_factory=dict)
    difficulty_breakdown: Dict[str, Dict[str, int]] = field(default_factory=dict)
    missed_card_ids: List[int] = field(default_factory=list)


@dataclass
class Result:
    """Standardized return object used by all operation functions."""
    success: bool
    data: Any = None
    error: str = ""
    error_code: str = ""
    warnings: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Internal session state (lives in memory only)
# ---------------------------------------------------------------------------

@dataclass
class _SessionState:
    """In-memory state for a single active flashcard session."""
    session_id: int
    config: FlashcardConfig
    cards: List[dict]
    current_index: int = 0
    ratings: Dict[int, str] = field(default_factory=dict)       # question_id → rating
    card_times: Dict[int, float] = field(default_factory=dict)   # question_id → seconds
    started_at: datetime = field(default_factory=datetime.now)
    last_card_at: Optional[datetime] = None
    is_completed: bool = False


# ---------------------------------------------------------------------------
# FlashcardEngine
# ---------------------------------------------------------------------------

class FlashcardEngine:
    """
    Flashcard mode engine with Leitner spaced-repetition integration.

    Responsibilities
    ----------------
    * Create / manage / complete / abandon flashcard sessions.
    * Fetch and order cards according to random / smart (I12) / spaced-rep.
    * Rate each card (Know / Don't Know / Partial) and update Leitner boxes.
    * Provide session summaries, missed-card lists, and review sessions.
    * Track per-session analytics and update study_streaks.

    Thread safety
    -------------
    A threading.Lock guards ``_active_sessions`` so that GUI timer
    callbacks and main-thread calls do not race.
    """

    def __init__(self, question_manager, question_cache, db_manager,
                 settings_manager, logger):
        """
        Initialise the FlashcardEngine.

        Args:
            question_manager: M06 instance — question CRUD and Leitner.
            question_cache:   M33 instance — prefetch / cache questions.
            db_manager:       M20 instance — raw DB access.
            settings_manager: M02 instance — read feature flags / settings.
            logger:           M32 instance — centralised logging.
        """
        self._qm = question_manager
        self._cache = question_cache
        self._db = db_manager
        self._settings = settings_manager
        self._log = logger
        self._active_sessions: Dict[int, _SessionState] = {}
        self._lock = threading.Lock()

        self._log.debug(MODULE_NAME, "__init__", "FlashcardEngine initialised")

    # ------------------------------------------------------------------
    # PUBLIC — Session lifecycle
    # ------------------------------------------------------------------

    def create_flashcard_session(self, config: FlashcardConfig) -> Result:
        """
        Initialise a new flashcard session.

        Steps
        -----
        1. Validate *config*.
        2. Fetch matching questions from the question bank.
        3. Apply ordering algorithm (random / smart / spaced_repetition).
        4. Create a ``flashcard_sessions`` DB record.
        5. Populate ``question_cache`` for instant card loading.
        6. Store an ``_SessionState`` in memory.

        Args:
            config: ``FlashcardConfig`` with all user selections.

        Returns:
            ``Result(data=session_id)`` on success.

        Side Effects:
            Inserts into ``flashcard_sessions``; populates question cache.
        """
        self._log.debug(MODULE_NAME, "create_flashcard_session", "Entered",
                        {"card_count": config.card_count,
                         "ordering": config.ordering})
        try:
            # --- validate ---
            vr = self._validate_config(config)
            if not vr.success:
                return vr

            # --- fetch questions ---
            questions = self._fetch_matching_questions(config)
            if not questions:
                self._log.warning(MODULE_NAME, "create_flashcard_session",
                                  "No questions match filters")
                return Result(
                    success=False,
                    error="No questions match your filters. "
                          "Adjust selection or add more questions.",
                    error_code="NO_MATCHING_QUESTIONS",
                )

            warnings: List[str] = []
            available = len(questions)
            if available < config.card_count:
                warnings.append(
                    f"Only {available} questions available "
                    f"(requested {config.card_count}). Using all available."
                )
                config.card_count = available

            # --- order ---
            ordered = self._apply_ordering(questions, config)
            ordered = ordered[: config.card_count]

            # --- DB record ---
            session_id = self._insert_session_record(config)
            if session_id is None:
                return Result(success=False,
                              error="Failed to create session record",
                              error_code="DB_INSERT_FAILED")

            # --- cache ---
            skey = self._session_key(session_id)
            self._cache.prefetch(skey, ordered)

            # --- in-memory state ---
            state = _SessionState(
                session_id=session_id,
                config=config,
                cards=ordered,
                started_at=datetime.now(),
                last_card_at=datetime.now(),
            )
            with self._lock:
                self._active_sessions[session_id] = state

            self._log.info(
                MODULE_NAME, "create_flashcard_session",
                f"Session {session_id} created — {len(ordered)} cards",
                {"session_id": session_id, "card_count": len(ordered)},
            )
            return Result(success=True, data=session_id, warnings=warnings)

        except Exception as exc:
            self._log.error(MODULE_NAME, "create_flashcard_session",
                            f"Unexpected error: {exc}",
                            {"traceback": traceback.format_exc()})
            return Result(success=False, error=str(exc),
                          error_code="UNEXPECTED_ERROR")

    # ------------------------------------------------------------------

    def get_next_card(self, session_id: int) -> Optional[dict]:
        """
        Return the next flashcard from the session.

        The returned dict has ``front`` (question) and ``back`` (answer)
        plus metadata needed by the UI.

        Args:
            session_id: Active session ID.

        Returns:
            A card dict, or ``None`` when no more cards remain.
        """
        self._log.debug(MODULE_NAME, "get_next_card", "Entered",
                        {"session_id": session_id})
        try:
            with self._lock:
                state = self._active_sessions.get(session_id)

            if state is None:
                self._log.warning(MODULE_NAME, "get_next_card",
                                  f"Session not found: {session_id}")
                return None

            if state.is_completed or state.current_index >= len(state.cards):
                self._log.debug(MODULE_NAME, "get_next_card",
                                "No more cards or session completed")
                return None

            card_data = state.cards[state.current_index]
            formatted = self._format_card(card_data,
                                          state.current_index + 1,
                                          len(state.cards))

            self._log.debug(
                MODULE_NAME, "get_next_card",
                f"Card {state.current_index + 1}/{len(state.cards)}",
            )
            return formatted

        except Exception as exc:
            self._log.error(MODULE_NAME, "get_next_card",
                            f"Error: {exc}",
                            {"traceback": traceback.format_exc()})
            return None

    # ------------------------------------------------------------------

    def rate_card(self, session_id: int, question_id: int,
                  rating: str) -> Result:
        """
        Rate a flashcard and advance to the next card.

        Ratings
        -------
        * ``know``      — Leitner box++ (max 5), next review pushed out.
        * ``dont_know`` — Leitner box = 1, next review = soon.
        * ``partial``   — Leitner box unchanged, moderate review interval.

        Args:
            session_id:  Active session ID.
            question_id: Question being rated.
            rating:      One of ``'know'``, ``'dont_know'``, ``'partial'``.

        Returns:
            ``Result`` with remaining-card info.

        Side Effects:
            Updates Leitner box, question stats; may complete session.
        """
        self._log.debug(MODULE_NAME, "rate_card", "Entered",
                        {"session_id": session_id,
                         "question_id": question_id,
                         "rating": rating})
        try:
            valid_ratings = ("know", "dont_know", "partial")
            if rating not in valid_ratings:
                return Result(
                    success=False,
                    error=f"Invalid rating '{rating}'. "
                          f"Must be one of {valid_ratings}",
                    error_code="INVALID_RATING",
                )

            with self._lock:
                state = self._active_sessions.get(session_id)

            if state is None:
                return Result(success=False, error="Session not found",
                              error_code="SESSION_NOT_FOUND")
            if state.is_completed:
                return Result(success=False, error="Session already completed",
                              error_code="SESSION_COMPLETED")

            # ---- record rating + time ----
            state.ratings[question_id] = rating
            now = datetime.now()
            ref = state.last_card_at or state.started_at
            card_time = max((now - ref).total_seconds(), 0.0)
            state.card_times[question_id] = card_time
            state.last_card_at = now

            # ---- Leitner update ----
            self._update_leitner_for_rating(question_id, rating)

            # ---- question stats ----
            is_correct = rating == "know"
            self._qm.update_question_stats(question_id, is_correct)

            # ---- advance index ----
            state.current_index += 1

            # ---- possibly complete ----
            if state.current_index >= len(state.cards):
                self._complete_session(session_id)

            self._log.info(MODULE_NAME, "rate_card",
                           f"Rated q={question_id} as '{rating}'",
                           {"session_id": session_id})

            return Result(success=True, data={
                "rating": rating,
                "cards_remaining": max(len(state.cards) - state.current_index, 0),
                "is_complete": state.is_completed,
            })

        except Exception as exc:
            self._log.error(MODULE_NAME, "rate_card",
                            f"Error: {exc}",
                            {"traceback": traceback.format_exc()})
            return Result(success=False, error=str(exc),
                          error_code="UNEXPECTED_ERROR")

    # ------------------------------------------------------------------

    def get_session_summary(self, session_id: int) -> Optional[FlashcardResult]:
        """
        Return summary statistics for a flashcard session.

        Checks in-memory state first; falls back to DB for historical
        sessions.

        Args:
            session_id: Session to summarise.

        Returns:
            ``FlashcardResult`` or ``None`` if not found.
        """
        self._log.debug(MODULE_NAME, "get_session_summary", "Entered",
                        {"session_id": session_id})
        try:
            with self._lock:
                state = self._active_sessions.get(session_id)
            if state is not None:
                return self._result_from_state(state)
            return self._result_from_db(session_id)
        except Exception as exc:
            self._log.error(MODULE_NAME, "get_session_summary",
                            f"Error: {exc}",
                            {"traceback": traceback.format_exc()})
            return None

    # ------------------------------------------------------------------

    def get_missed_cards(self, session_id: int) -> List[dict]:
        """
        Return cards rated *Don't Know* or *Partial* from a session.

        Used by the "Review Missed Cards" button to create a follow-up
        session containing only weak cards.

        Args:
            session_id: Completed session ID.

        Returns:
            List of card dicts with an extra ``user_rating`` key.
        """
        self._log.debug(MODULE_NAME, "get_missed_cards", "Entered",
                        {"session_id": session_id})
        try:
            with self._lock:
                state = self._active_sessions.get(session_id)

            missed: List[dict] = []
            if state is not None:
                for card in state.cards:
                    qid = card.get("id")
                    r = state.ratings.get(qid, "")
                    if r in ("dont_know", "partial"):
                        c = dict(card)
                        c["user_rating"] = r
                        missed.append(c)
            # If session not in memory, we cannot reconstruct per-card
            # ratings because flashcard_sessions lacks a per-answer table.

            self._log.info(MODULE_NAME, "get_missed_cards",
                           f"Found {len(missed)} missed cards")
            return missed

        except Exception as exc:
            self._log.error(MODULE_NAME, "get_missed_cards",
                            f"Error: {exc}",
                            {"traceback": traceback.format_exc()})
            return []

    # ------------------------------------------------------------------

    def create_review_session(self, session_id: int) -> Result:
        """
        Create a new session from the missed cards of *session_id*.

        Convenience wrapper: collects missed cards → creates a smart-
        ordered follow-up session.

        Args:
            session_id: Previous session ID to review.

        Returns:
            ``Result(data=new_session_id)`` on success.
        """
        self._log.debug(MODULE_NAME, "create_review_session", "Entered",
                        {"original_session_id": session_id})
        try:
            missed = self.get_missed_cards(session_id)
            if not missed:
                return Result(success=False,
                              error="No missed cards to review",
                              error_code="NO_MISSED_CARDS")

            with self._lock:
                orig = self._active_sessions.get(session_id)

            cfg = FlashcardConfig(
                topic_ids=orig.config.topic_ids if orig else [],
                subtopic_ids=orig.config.subtopic_ids if orig else [],
                card_count=len(missed),
                timer_per_card=orig.config.timer_per_card if orig else None,
                ordering="smart",
            )

            new_id = self._insert_session_record(cfg)
            if new_id is None:
                return Result(success=False,
                              error="Failed to create review session",
                              error_code="DB_INSERT_FAILED")

            ordered = self._apply_smart_ordering(missed)
            skey = self._session_key(new_id)
            self._cache.prefetch(skey, ordered)

            new_state = _SessionState(
                session_id=new_id, config=cfg, cards=ordered,
                started_at=datetime.now(), last_card_at=datetime.now(),
            )
            with self._lock:
                self._active_sessions[new_id] = new_state

            self._log.info(MODULE_NAME, "create_review_session",
                           f"Review session {new_id} with {len(missed)} cards")
            return Result(success=True, data=new_id)

        except Exception as exc:
            self._log.error(MODULE_NAME, "create_review_session",
                            f"Error: {exc}",
                            {"traceback": traceback.format_exc()})
            return Result(success=False, error=str(exc),
                          error_code="UNEXPECTED_ERROR")

    # ------------------------------------------------------------------

    def abandon_session(self, session_id: int) -> Result:
        """
        Abandon an active flashcard session, saving partial progress.

        Args:
            session_id: Session to abandon.

        Returns:
            ``Result`` with count of cards reviewed.
        """
        self._log.debug(MODULE_NAME, "abandon_session", "Entered",
                        {"session_id": session_id})
        try:
            with self._lock:
                state = self._active_sessions.get(session_id)

            if state is None:
                return Result(success=False, error="Session not found",
                              error_code="SESSION_NOT_FOUND")
            if state.is_completed:
                return Result(success=False,
                              error="Session already completed",
                              error_code="SESSION_COMPLETED")

            self._save_session_to_db(state, completed=False)
            self._cache.invalidate(self._session_key(session_id))
            state.is_completed = True

            self._log.info(MODULE_NAME, "abandon_session",
                           f"Session {session_id} abandoned",
                           {"reviewed": state.current_index,
                            "total": len(state.cards)})
            return Result(success=True, data={
                "cards_reviewed": state.current_index,
                "total_cards": len(state.cards),
            })

        except Exception as exc:
            self._log.error(MODULE_NAME, "abandon_session",
                            f"Error: {exc}",
                            {"traceback": traceback.format_exc()})
            return Result(success=False, error=str(exc),
                          error_code="UNEXPECTED_ERROR")

    # ------------------------------------------------------------------
    # PUBLIC — Spaced-repetition queries
    # ------------------------------------------------------------------

    def get_due_flashcards(
        self,
        topic_ids: Optional[List[int]] = None,
        subtopic_ids: Optional[List[int]] = None,
    ) -> List[dict]:
        """
        Return questions due for spaced-repetition review right now.

        Args:
            topic_ids:    Optional topic filter.
            subtopic_ids: Optional subtopic filter.

        Returns:
            List of question dicts where ``next_review_at <= now``.
        """
        self._log.debug(MODULE_NAME, "get_due_flashcards", "Entered")
        try:
            if not self._feature_enabled("feature_spaced_rep"):
                return []

            due = self._qm.get_due_for_review(
                subtopic_ids=subtopic_ids or []
            )
            if topic_ids and due:
                due = self._filter_by_topics(due, topic_ids)

            self._log.info(MODULE_NAME, "get_due_flashcards",
                           f"{len(due)} cards due for review")
            return due
        except Exception as exc:
            self._log.error(MODULE_NAME, "get_due_flashcards",
                            f"Error: {exc}")
            return []

    def get_due_count(self, topic_ids: Optional[List[int]] = None) -> int:
        """Return count of flashcards currently due for review."""
        self._log.debug(MODULE_NAME, "get_due_count", "Entered")
        try:
            return len(self.get_due_flashcards(topic_ids=topic_ids))
        except Exception:
            return 0

    # ------------------------------------------------------------------
    # PUBLIC — Analytics helpers
    # ------------------------------------------------------------------

    def get_leitner_distribution(
        self, topic_ids: Optional[List[int]] = None
    ) -> Dict[int, int]:
        """
        Return the count of non-archived questions in each Leitner box.

        Args:
            topic_ids: Optional topic filter.

        Returns:
            ``{1: n, 2: n, 3: n, 4: n, 5: n}``
        """
        self._log.debug(MODULE_NAME, "get_leitner_distribution", "Entered")
        try:
            dist: Dict[int, int] = {b: 0 for b in range(1, 6)}
            query = (
                "SELECT q.leitner_box, COUNT(*) AS cnt "
                "FROM questions q "
                "JOIN subtopics s ON q.subtopic_id = s.id "
                "WHERE q.is_archived = 0"
            )
            params: list = []
            if topic_ids:
                ph = ",".join("?" for _ in topic_ids)
                query += f" AND s.topic_id IN ({ph})"
                params.extend(topic_ids)
            query += " GROUP BY q.leitner_box ORDER BY q.leitner_box"

            rows = self._db.fetch_all(query, tuple(params))
            if rows:
                for r in rows:
                    box = r.get("leitner_box", 1)
                    if 1 <= box <= 5:
                        dist[box] = r.get("cnt", 0)
            return dist
        except Exception as exc:
            self._log.error(MODULE_NAME, "get_leitner_distribution",
                            f"Error: {exc}")
            return {b: 0 for b in range(1, 6)}

    def get_mastery_by_leitner_box(self) -> Dict[int, dict]:
        """
        Return mastery stats grouped by Leitner box for analytics.

        Returns:
            ``{box: {count, avg_accuracy, description}}``
        """
        self._log.debug(MODULE_NAME, "get_mastery_by_leitner_box", "Entered")
        descs = {
            1: "New / Needs Review",
            2: "Learning",
            3: "Familiar",
            4: "Known",
            5: "Mastered",
        }
        try:
            result: Dict[int, dict] = {}
            for box in range(1, 6):
                row = self._db.fetch_one(
                    "SELECT COUNT(*) AS cnt, AVG(accuracy_rate) AS avg_acc "
                    "FROM questions WHERE leitner_box = ? AND is_archived = 0",
                    (box,),
                )
                result[box] = {
                    "count": (row.get("cnt", 0) if row else 0),
                    "avg_accuracy": round(
                        float(row.get("avg_acc", 0) or 0), 2
                    ) if row else 0.0,
                    "description": descs.get(box, ""),
                }
            return result
        except Exception as exc:
            self._log.error(MODULE_NAME, "get_mastery_by_leitner_box",
                            f"Error: {exc}")
            return {
                b: {"count": 0, "avg_accuracy": 0.0, "description": descs.get(b, "")}
                for b in range(1, 6)
            }

    def get_session_history(self, limit: int = 20) -> List[dict]:
        """
        Return the most recent flashcard session records.

        Args:
            limit: Maximum rows to return.

        Returns:
            List of session summary dicts, newest first.
        """
        self._log.debug(MODULE_NAME, "get_session_history", "Entered",
                        {"limit": limit})
        try:
            rows = self._db.fetch_all(
                "SELECT id, topic_ids, total_cards, know_count, "
                "dont_know_count, partial_count, mastery_pct, "
                "started_at, completed_at "
                "FROM flashcard_sessions ORDER BY started_at DESC LIMIT ?",
                (limit,),
            )
            return [dict(r) for r in rows] if rows else []
        except Exception as exc:
            self._log.error(MODULE_NAME, "get_session_history",
                            f"Error: {exc}")
            return []

    def get_overall_flashcard_stats(self) -> dict:
        """
        Return aggregate statistics across all flashcard sessions.

        Used by the dashboard and analytics pages.
        """
        self._log.debug(MODULE_NAME, "get_overall_flashcard_stats", "Entered")
        try:
            cnt_row = self._db.fetch_one(
                "SELECT COUNT(*) AS cnt FROM flashcard_sessions", ()
            )
            total_sessions = cnt_row.get("cnt", 0) if cnt_row else 0

            avg_row = self._db.fetch_one(
                "SELECT AVG(mastery_pct) AS am FROM flashcard_sessions "
                "WHERE completed_at IS NOT NULL", ()
            )
            avg_mastery = round(float(avg_row.get("am", 0) or 0), 2) if avg_row else 0.0

            tot_row = self._db.fetch_one(
                "SELECT SUM(know_count) AS tk, SUM(dont_know_count) AS td, "
                "SUM(partial_count) AS tp FROM flashcard_sessions", ()
            )
            tk = int(tot_row.get("tk", 0) or 0) if tot_row else 0
            td = int(tot_row.get("td", 0) or 0) if tot_row else 0
            tp = int(tot_row.get("tp", 0) or 0) if tot_row else 0

            return {
                "total_sessions": total_sessions,
                "avg_mastery_pct": avg_mastery,
                "total_know": tk,
                "total_dont_know": td,
                "total_partial": tp,
                "total_cards_reviewed": tk + td + tp,
                "leitner_distribution": self.get_leitner_distribution(),
                "cards_due_for_review": self.get_due_count(),
            }
        except Exception as exc:
            self._log.error(MODULE_NAME, "get_overall_flashcard_stats",
                            f"Error: {exc}")
            return {
                "total_sessions": 0, "avg_mastery_pct": 0.0,
                "total_know": 0, "total_dont_know": 0,
                "total_partial": 0, "total_cards_reviewed": 0,
                "leitner_distribution": {b: 0 for b in range(1, 6)},
                "cards_due_for_review": 0,
            }

    # ------------------------------------------------------------------
    # PUBLIC — Session introspection helpers
    # ------------------------------------------------------------------

    def get_session_progress(self, session_id: int) -> Optional[dict]:
        """
        Return live progress data for an active session.

        Returns:
            Dict with current_index, counts, mastery, elapsed; or ``None``.
        """
        self._log.debug(MODULE_NAME, "get_session_progress", "Entered",
                        {"session_id": session_id})
        try:
            with self._lock:
                state = self._active_sessions.get(session_id)
            if state is None:
                return None

            k = self._count_rating(state, "know")
            d = self._count_rating(state, "dont_know")
            p = self._count_rating(state, "partial")
            total = k + d + p
            mastery = self._calc_mastery(k, d, p)
            elapsed = int((datetime.now() - state.started_at).total_seconds())

            return {
                "session_id": session_id,
                "current_index": state.current_index,
                "total_cards": len(state.cards),
                "cards_remaining": max(len(state.cards) - state.current_index, 0),
                "know_count": k,
                "dont_know_count": d,
                "partial_count": p,
                "current_mastery_pct": mastery,
                "elapsed_seconds": elapsed,
                "is_completed": state.is_completed,
            }
        except Exception as exc:
            self._log.error(MODULE_NAME, "get_session_progress",
                            f"Error: {exc}")
            return None

    def get_card_at_index(self, session_id: int, index: int) -> Optional[dict]:
        """
        Return a specific card by zero-based index.

        Args:
            session_id: Active session ID.
            index:      Zero-based card position.

        Returns:
            Formatted card dict or ``None``.
        """
        self._log.debug(MODULE_NAME, "get_card_at_index", "Entered",
                        {"session_id": session_id, "index": index})
        try:
            with self._lock:
                state = self._active_sessions.get(session_id)
            if state is None or index < 0 or index >= len(state.cards):
                return None
            return self._format_card(state.cards[index],
                                     index + 1, len(state.cards))
        except Exception as exc:
            self._log.error(MODULE_NAME, "get_card_at_index",
                            f"Error: {exc}")
            return None

    def get_active_session_ids(self) -> List[int]:
        """Return IDs of all non-completed sessions."""
        with self._lock:
            return [sid for sid, s in self._active_sessions.items()
                    if not s.is_completed]

    def has_active_session(self) -> bool:
        """``True`` if at least one active (non-completed) session exists."""
        with self._lock:
            return any(not s.is_completed
                       for s in self._active_sessions.values())

    def cleanup_session(self, session_id: int) -> None:
        """
        Remove session state from memory and invalidate its cache entry.
        """
        self._log.debug(MODULE_NAME, "cleanup_session", "Entered",
                        {"session_id": session_id})
        try:
            with self._lock:
                self._active_sessions.pop(session_id, None)
            self._cache.invalidate(self._session_key(session_id))
        except Exception as exc:
            self._log.error(MODULE_NAME, "cleanup_session", f"Error: {exc}")

    # ==================================================================
    # PRIVATE — Validation
    # ==================================================================

    def _validate_config(self, cfg: FlashcardConfig) -> Result:
        """Validate all fields of a ``FlashcardConfig``."""
        self._log.debug(MODULE_NAME, "_validate_config", "Entered")

        if cfg.card_count <= 0:
            return Result(success=False,
                          error="Card count must be > 0",
                          error_code="INVALID_CARD_COUNT")
        if cfg.timer_per_card is not None and cfg.timer_per_card <= 0:
            return Result(success=False,
                          error="Timer must be > 0 seconds",
                          error_code="INVALID_TIMER")

        valid_orderings = ("random", "smart", "spaced_repetition")
        if cfg.ordering not in valid_orderings:
            return Result(success=False,
                          error=f"Invalid ordering '{cfg.ordering}'. "
                                f"Must be one of {valid_orderings}",
                          error_code="INVALID_ORDERING")

        valid_diffs = ("all", "easy", "medium", "hard")
        if cfg.difficulty_filter not in valid_diffs:
            return Result(success=False,
                          error=f"Invalid difficulty filter '{cfg.difficulty_filter}'",
                          error_code="INVALID_DIFFICULTY")

        return Result(success=True)

    # ==================================================================
    # PRIVATE — Question fetching
    # ==================================================================

    def _fetch_matching_questions(self, cfg: FlashcardConfig) -> List[dict]:
        """Query question_manager for questions matching *cfg* filters."""
        self._log.debug(MODULE_NAME, "_fetch_matching_questions", "Entered")

        difficulties = (
            [cfg.difficulty_filter] if cfg.difficulty_filter != "all" else None
        )
        types = [cfg.type_filter] if cfg.type_filter != "all" else None

        # Spaced-rep ordering: prefer due-for-review cards
        if cfg.ordering == "spaced_repetition":
            due = self._qm.get_due_for_review(
                subtopic_ids=cfg.subtopic_ids or []
            )
            if cfg.topic_ids:
                due = self._filter_by_topics(due, cfg.topic_ids)
            if due:
                return due

        # General fetch
        qs = self._qm.get_questions(
            topic_ids=cfg.topic_ids or None,
            subtopic_ids=cfg.subtopic_ids or None,
            types=types,
            difficulties=difficulties,
            include_archived=False,
        )
        return qs if qs else []

    # ==================================================================
    # PRIVATE — Ordering algorithms
    # ==================================================================

    def _apply_ordering(self, questions: List[dict],
                        cfg: FlashcardConfig) -> List[dict]:
        """Dispatch to the correct ordering algorithm."""
        self._log.debug(MODULE_NAME, "_apply_ordering", "Entered",
                        {"ordering": cfg.ordering, "n": len(questions)})

        if cfg.ordering == "smart":
            return self._apply_smart_ordering(questions)
        elif cfg.ordering == "spaced_repetition":
            return self._apply_spaced_rep_ordering(questions)
        else:
            return self._apply_random_ordering(questions)

    def _apply_random_ordering(self, questions: List[dict]) -> List[dict]:
        """Shuffle questions randomly."""
        shuffled = list(questions)
        random.shuffle(shuffled)
        return shuffled

    def _apply_smart_ordering(self, questions: List[dict]) -> List[dict]:
        """
        Smart ordering (I12).

        ``priority = (1 - accuracy_rate) × decay_factor × (1 / leitner_box)``

        Weakest, most-forgotten cards appear first.
        """
        self._log.debug(MODULE_NAME, "_apply_smart_ordering", "Entered")
        now = datetime.now()
        scored: List[Tuple[float, dict]] = []

        for q in questions:
            accuracy = float(q.get("accuracy_rate", 0.0))
            box = max(int(q.get("leitner_box", 1)), 1)
            asked = int(q.get("times_asked", 0))

            # Decay factor: how overdue is the card?
            decay = 1.0
            nr = q.get("next_review_at")
            if nr:
                try:
                    rd = datetime.fromisoformat(nr)
                    overdue_days = (now - rd).days
                    decay = max(1.0, 1.0 + overdue_days * 0.1)
                except (ValueError, TypeError):
                    decay = 1.0
            else:
                decay = 2.0       # never scheduled → high priority

            newness = 1.5 if asked == 0 else 1.0
            priority = (1.0 - accuracy) * decay * (1.0 / box) * newness
            scored.append((priority, q))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [q for _, q in scored]

    def _apply_spaced_rep_ordering(self, questions: List[dict]) -> List[dict]:
        """Order by how overdue each card is (most overdue first)."""
        self._log.debug(MODULE_NAME, "_apply_spaced_rep_ordering", "Entered")
        now = datetime.now()
        due: List[Tuple[int, dict]] = []
        not_due: List[dict] = []

        for q in questions:
            nr = q.get("next_review_at")
            if nr:
                try:
                    rd = datetime.fromisoformat(nr)
                    if rd <= now:
                        due.append(((now - rd).days, q))
                    else:
                        not_due.append(q)
                except (ValueError, TypeError):
                    not_due.append(q)
            else:
                due.append((999, q))    # never scheduled → show first

        due.sort(key=lambda x: x[0], reverse=True)
        ordered = [q for _, q in due]
        random.shuffle(not_due)
        ordered.extend(not_due)
        return ordered

    # ==================================================================
    # PRIVATE — Leitner helpers
    # ==================================================================

    def _update_leitner_for_rating(self, question_id: int,
                                   rating: str) -> None:
        """
        Update Leitner box for a single question based on rating.

        * know      → question_manager.update_leitner_box(id, True)
        * dont_know → question_manager.update_leitner_box(id, False)
        * partial   → keep box, set moderate review interval
        """
        self._log.debug(MODULE_NAME, "_update_leitner_for_rating", "Entered",
                        {"question_id": question_id, "rating": rating})
        try:
            if not self._feature_enabled("feature_spaced_rep"):
                return

            if rating == "know":
                self._qm.update_leitner_box(question_id, True)
            elif rating == "dont_know":
                self._qm.update_leitner_box(question_id, False)
            elif rating == "partial":
                self._set_partial_review(question_id)

        except Exception as exc:
            self._log.error(MODULE_NAME, "_update_leitner_for_rating",
                            f"Error: {exc}")

    def _set_partial_review(self, question_id: int) -> None:
        """
        Keep the current Leitner box but set a moderate review interval
        (half the interval of the current box).
        """
        try:
            from config.constants import LEITNER_INTERVALS
            intervals = LEITNER_INTERVALS
        except ImportError:
            intervals = {1: 1, 2: 3, 3: 7, 4: 14, 5: 30}

        try:
            q = self._qm.get_question(question_id)
            if not q:
                return
            box = q.get("leitner_box", 1)
            half_interval = max(1, intervals.get(box, 1) // 2)
            next_rev = (datetime.now() + timedelta(days=half_interval)).isoformat()
            self._db.execute(
                "UPDATE questions SET next_review_at = ?, updated_at = ? "
                "WHERE id = ?",
                (next_rev, datetime.now().isoformat(), question_id),
            )
        except Exception as exc:
            self._log.error(MODULE_NAME, "_set_partial_review",
                            f"Error: {exc}")

    # ==================================================================
    # PRIVATE — Session completion & persistence
    # ==================================================================

    def _complete_session(self, session_id: int) -> None:
        """Mark session as completed, persist to DB, update streak."""
        self._log.debug(MODULE_NAME, "_complete_session", "Entered",
                        {"session_id": session_id})
        try:
            with self._lock:
                state = self._active_sessions.get(session_id)
            if state is None:
                return

            state.is_completed = True
            self._save_session_to_db(state, completed=True)
            self._cache.invalidate(self._session_key(session_id))
            self._update_study_streak(state)

            k = self._count_rating(state, "know")
            d = self._count_rating(state, "dont_know")
            p = self._count_rating(state, "partial")
            self._log.info(
                MODULE_NAME, "_complete_session",
                f"Session {session_id} completed: K={k} D={d} P={p}",
            )
        except Exception as exc:
            self._log.error(MODULE_NAME, "_complete_session",
                            f"Error: {exc}")

    def _save_session_to_db(self, state: _SessionState,
                            completed: bool) -> None:
        """Write session summary back to ``flashcard_sessions`` table."""
        self._log.debug(MODULE_NAME, "_save_session_to_db", "Entered")
        try:
            k = self._count_rating(state, "know")
            d = self._count_rating(state, "dont_know")
            p = self._count_rating(state, "partial")
            mastery = self._calc_mastery(k, d, p)
            comp_at = datetime.now().isoformat() if completed else None

            self._db.execute(
                "UPDATE flashcard_sessions SET know_count = ?, "
                "dont_know_count = ?, partial_count = ?, mastery_pct = ?, "
                "completed_at = ?, total_cards = ? WHERE id = ?",
                (k, d, p, mastery, comp_at, len(state.cards),
                 state.session_id),
            )
        except Exception as exc:
            self._log.error(MODULE_NAME, "_save_session_to_db",
                            f"Error: {exc}")

    def _insert_session_record(self, cfg: FlashcardConfig) -> Optional[int]:
        """INSERT a new row into ``flashcard_sessions``; return its id."""
        self._log.debug(MODULE_NAME, "_insert_session_record", "Entered")
        try:
            now = datetime.now().isoformat()
            tid_json = json.dumps(cfg.topic_ids)
            result = self._db.execute(
                "INSERT INTO flashcard_sessions "
                "(topic_ids, total_cards, know_count, dont_know_count, "
                "partial_count, mastery_pct, started_at) "
                "VALUES (?, ?, 0, 0, 0, 0.0, ?)",
                (tid_json, cfg.card_count, now),
            )
            if result.success and result.data:
                return result.data.lastrowid
            return None
        except Exception as exc:
            self._log.error(MODULE_NAME, "_insert_session_record",
                            f"Error: {exc}")
            return None

    # ==================================================================
    # PRIVATE — Study streak
    # ==================================================================

    def _update_study_streak(self, state: _SessionState) -> None:
        """Add/update today's row in ``study_streaks``."""
        self._log.debug(MODULE_NAME, "_update_study_streak", "Entered")
        try:
            today = datetime.now().strftime("%Y-%m-%d")
            total_rated = (self._count_rating(state, "know")
                           + self._count_rating(state, "dont_know")
                           + self._count_rating(state, "partial"))
            dur_min = max(
                int((datetime.now() - state.started_at).total_seconds() / 60),
                1,
            )

            existing = self._db.fetch_one(
                "SELECT * FROM study_streaks WHERE date = ?", (today,)
            )
            if existing:
                modes = json.loads(existing.get("modes_used", "[]"))
                if "flashcard" not in modes:
                    modes.append("flashcard")
                self._db.execute(
                    "UPDATE study_streaks SET total_minutes = total_minutes + ?, "
                    "modes_used = ?, questions_answered = questions_answered + ? "
                    "WHERE date = ?",
                    (dur_min, json.dumps(modes), total_rated, today),
                )
            else:
                self._db.execute(
                    "INSERT INTO study_streaks "
                    "(date, total_minutes, modes_used, questions_answered, "
                    "content_read) VALUES (?, ?, ?, ?, 0)",
                    (today, dur_min, json.dumps(["flashcard"]), total_rated),
                )
        except Exception as exc:
            self._log.error(MODULE_NAME, "_update_study_streak",
                            f"Error: {exc}")

    # ==================================================================
    # PRIVATE — Result builders
    # ==================================================================

    def _result_from_state(self, state: _SessionState) -> FlashcardResult:
        """Build ``FlashcardResult`` from in-memory session state."""
        k = self._count_rating(state, "know")
        d = self._count_rating(state, "dont_know")
        p = self._count_rating(state, "partial")
        mastery = self._calc_mastery(k, d, p)
        dur = int((datetime.now() - state.started_at).total_seconds())
        total = k + d + p
        cpm = round(total / (dur / 60.0), 2) if dur > 0 else 0.0

        missed_ids = [qid for qid, r in state.ratings.items()
                      if r in ("dont_know", "partial")]

        return FlashcardResult(
            session_id=state.session_id,
            total_cards=len(state.cards),
            know_count=k,
            dont_know_count=d,
            partial_count=p,
            mastery_pct=mastery,
            duration_seconds=dur,
            cards_per_minute=cpm,
            topic_breakdown=self._topic_breakdown(state),
            difficulty_breakdown=self._difficulty_breakdown(state),
            missed_card_ids=missed_ids,
        )

    def _result_from_db(self, session_id: int) -> Optional[FlashcardResult]:
        """Build ``FlashcardResult`` from the DB record."""
        try:
            row = self._db.fetch_one(
                "SELECT * FROM flashcard_sessions WHERE id = ?",
                (session_id,),
            )
            if not row:
                return None

            dur = 0
            sa = row.get("started_at", "")
            ca = row.get("completed_at", "")
            if sa and ca:
                try:
                    dur = int(
                        (datetime.fromisoformat(ca)
                         - datetime.fromisoformat(sa)).total_seconds()
                    )
                except (ValueError, TypeError):
                    pass

            k = int(row.get("know_count", 0))
            d = int(row.get("dont_know_count", 0))
            p = int(row.get("partial_count", 0))
            total = k + d + p
            cpm = round(total / (dur / 60.0), 2) if dur > 0 else 0.0

            return FlashcardResult(
                session_id=session_id,
                total_cards=int(row.get("total_cards", 0)),
                know_count=k,
                dont_know_count=d,
                partial_count=p,
                mastery_pct=float(row.get("mastery_pct", 0.0)),
                duration_seconds=dur,
                cards_per_minute=cpm,
            )
        except Exception as exc:
            self._log.error(MODULE_NAME, "_result_from_db",
                            f"Error: {exc}")
            return None

    # ==================================================================
    # PRIVATE — Breakdown builders
    # ==================================================================

    def _topic_breakdown(self, state: _SessionState) -> Dict[str, Dict[str, int]]:
        """Per-topic Know / Don't Know / Partial counts."""
        bd: Dict[str, Dict[str, int]] = {}
        for card in state.cards:
            qid = card.get("id")
            rating = state.ratings.get(qid)
            if rating is None:
                continue
            sid = card.get("subtopic_id")
            names = self._subtopic_topic_names(sid) if sid else {}
            tname = names.get("topic_name", "Unknown")
            if tname not in bd:
                bd[tname] = {"know": 0, "dont_know": 0, "partial": 0, "total": 0}
            bd[tname][rating] = bd[tname].get(rating, 0) + 1
            bd[tname]["total"] += 1
        return bd

    def _difficulty_breakdown(self, state: _SessionState) -> Dict[str, Dict[str, int]]:
        """Per-difficulty Know / Don't Know / Partial counts."""
        bd: Dict[str, Dict[str, int]] = {}
        for card in state.cards:
            qid = card.get("id")
            rating = state.ratings.get(qid)
            if rating is None:
                continue
            diff = card.get("difficulty", "medium")
            if diff not in bd:
                bd[diff] = {"know": 0, "dont_know": 0, "partial": 0, "total": 0}
            bd[diff][rating] = bd[diff].get(rating, 0) + 1
            bd[diff]["total"] += 1
        return bd

    # ==================================================================
    # PRIVATE — Formatting helpers
    # ==================================================================

    def _format_card(self, card_data: dict, card_num: int,
                     total: int) -> dict:
        """
        Transform a raw question dict into the display-ready card format
        expected by the UI (front / back structure).
        """
        sid = card_data.get("subtopic_id")
        names = self._subtopic_topic_names(sid) if sid else {}

        return {
            "question_id": card_data.get("id"),
            "front": card_data.get("question_text", ""),
            "back": card_data.get("correct_answer", ""),
            "explanation": card_data.get("explanation", ""),
            "hint": card_data.get("hint", ""),
            "difficulty": card_data.get("difficulty", "medium"),
            "question_type": card_data.get("question_type", "short_answer"),
            "subtopic_name": names.get("subtopic_name", ""),
            "topic_name": names.get("topic_name", ""),
            "card_number": card_num,
            "total_cards": total,
            "leitner_box": card_data.get("leitner_box", 1),
            "accuracy_rate": card_data.get("accuracy_rate", 0.0),
            "options": card_data.get("options", "[]"),
            "is_bookmarked": card_data.get("is_bookmarked", 0),
        }

    def _subtopic_topic_names(self, subtopic_id: int) -> dict:
        """Look up subtopic + topic display names."""
        try:
            row = self._db.fetch_one(
                "SELECT s.name AS subtopic_name, t.name AS topic_name "
                "FROM subtopics s JOIN topics t ON s.topic_id = t.id "
                "WHERE s.id = ?",
                (subtopic_id,),
            )
            return dict(row) if row else {"subtopic_name": "", "topic_name": ""}
        except Exception:
            return {"subtopic_name": "", "topic_name": ""}

    # ==================================================================
    # PRIVATE — Utility
    # ==================================================================

    @staticmethod
    def _session_key(session_id: int) -> str:
        """Generate the question_cache key for a session."""
        return f"flashcard_{session_id}"

    @staticmethod
    def _count_rating(state: _SessionState, rating: str) -> int:
        """Count how many cards received *rating*."""
        return sum(1 for r in state.ratings.values() if r == rating)

    @staticmethod
    def _calc_mastery(know: int, dont_know: int, partial: int) -> float:
        """
        Mastery %: Know = full credit, Partial = half credit,
        Don't Know = zero.
        """
        total = know + dont_know + partial
        if total == 0:
            return 0.0
        return round(((know * 100.0) + (partial * 50.0)) / total, 2)

    def _feature_enabled(self, key: str) -> bool:
        """Check whether a boolean feature flag is enabled."""
        val = self._settings.get_setting(key)
        if val is None:
            return False
        return str(val).lower() in ("true", "1", "yes")

    def _filter_by_topics(self, questions: List[dict],
                          topic_ids: List[int]) -> List[dict]:
        """Keep only questions whose subtopic belongs to *topic_ids*."""
        if not topic_ids:
            return questions
        try:
            ph = ",".join("?" for _ in topic_ids)
            rows = self._db.fetch_all(
                f"SELECT id FROM subtopics WHERE topic_id IN ({ph})",
                tuple(topic_ids),
            )
            if not rows:
                return []
            valid = {r["id"] for r in rows}
            return [q for q in questions if q.get("subtopic_id") in valid]
        except Exception:
            return questions