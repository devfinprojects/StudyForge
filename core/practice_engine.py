"""
StudyForge — Practice Engine (M08)

Purpose:
    Guided testing with instant feedback after each question.
    Supports adaptive difficulty (I10), hint display, confidence
    scoring (I15), per-question Leitner updates, and session analytics.

    Sessions are stored in ``exam_sessions`` (mode='practice') and
    per-answer records in ``exam_answers``.

Dependencies:
    M06 (question_manager) — Question CRUD, stats, Leitner, answer check
    M33 (question_cache)   — Pre-fetching questions for instant loading
    M20 (db_manager)       — Database operations
    M03 (constants)        — Enums, thresholds, difficulty levels
    M32 (logger)           — Centralized logging

Layer: Application (Level 6)
"""

import json
import random
import threading
import traceback
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

MODULE_NAME = "practice_engine"


# ---------------------------------------------------------------------------
# Data Classes
# ---------------------------------------------------------------------------

@dataclass
class PracticeConfig:
    """Configuration collected from the pre-start configuration dialog."""
    topic_ids: List[int] = field(default_factory=list)
    subtopic_ids: List[int] = field(default_factory=list)
    question_count: int = 20
    time_per_question: int = 60          # seconds; 0 = no timer
    difficulty_filter: str = "all"       # all / easy / medium / hard
    type_filter: str = "all"             # all / mcq / true_false / etc.
    show_hints: bool = True
    adaptive_difficulty: bool = True
    confidence_enabled: bool = True


@dataclass
class PracticeResult:
    """Aggregated results returned after a practice session completes."""
    session_id: int = 0
    total_questions: int = 0
    correct_count: int = 0
    wrong_count: int = 0
    skipped_count: int = 0
    score_pct: float = 0.0
    total_time_sec: int = 0
    avg_time_per_question: float = 0.0
    topic_breakdown: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    subtopic_breakdown: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    difficulty_breakdown: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    type_breakdown: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    weak_subtopics: List[dict] = field(default_factory=list)
    wrong_answers: List[dict] = field(default_factory=list)
    confidence_analysis: Dict[str, int] = field(default_factory=dict)
    difficulty_progression: List[str] = field(default_factory=list)


@dataclass
class AnswerFeedback:
    """Instant feedback returned after each answer submission."""
    is_correct: bool = False
    correct_answer: str = ""
    explanation: str = ""
    hint: str = ""
    user_answer: str = ""
    question_text: str = ""
    question_type: str = ""
    time_spent_sec: int = 0
    question_number: int = 0
    total_questions: int = 0
    running_accuracy: float = 0.0
    next_difficulty: str = "medium"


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
class _AnswerRecord:
    """Single answer within a practice session."""
    question_id: int
    user_answer: str
    is_correct: bool
    time_spent_sec: int
    confidence_level: Optional[int]
    question_order: int
    difficulty: str
    subtopic_id: int
    question_type: str
    question_text: str
    correct_answer: str
    explanation: str


@dataclass
class _PracticeState:
    """In-memory state for a single active practice session."""
    session_id: int
    config: PracticeConfig
    questions: List[dict]
    current_index: int = 0
    answers: List[_AnswerRecord] = field(default_factory=list)
    hint_used: Dict[int, bool] = field(default_factory=dict)
    started_at: datetime = field(default_factory=datetime.now)
    is_completed: bool = False
    rolling_window: List[bool] = field(default_factory=list)
    difficulty_progression: List[str] = field(default_factory=list)
    current_difficulty: str = "medium"


# ---------------------------------------------------------------------------
# PracticeEngine
# ---------------------------------------------------------------------------

class PracticeEngine:
    """
    Practice mode engine with instant feedback and adaptive difficulty.

    Responsibilities
    ----------------
    * Create / manage / complete practice sessions.
    * Pre-fetch questions via question_cache for instant loading.
    * Deliver instant feedback after each answer submission.
    * Track rolling accuracy window for adaptive difficulty (I10).
    * Provide hints when enabled and available.
    * Record confidence ratings per question (I15).
    * Generate comprehensive result summaries with breakdowns.
    * Update question stats and Leitner boxes immediately per answer.
    * Update study streaks on session completion.

    Thread safety
    -------------
    A threading.Lock guards ``_active_sessions``.
    """

    # Adaptive difficulty constants
    _WINDOW_SIZE = 5
    _UPGRADE_THRESHOLD = 3      # correct in a row to upgrade
    _DOWNGRADE_THRESHOLD = 2    # wrong in a row to downgrade
    _DIFFICULTY_ORDER = ["easy", "medium", "hard"]

    def __init__(self, question_manager, question_cache, db_manager,
                 settings_manager, logger):
        """
        Initialise the PracticeEngine.

        Args:
            question_manager: M06 instance — question CRUD, stats, Leitner.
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
        self._active_sessions: Dict[int, _PracticeState] = {}
        self._lock = threading.Lock()

        self._log.debug(MODULE_NAME, "__init__", "PracticeEngine initialised")

    # ------------------------------------------------------------------
    # PUBLIC — Session lifecycle
    # ------------------------------------------------------------------

    def create_practice_session(self, config: PracticeConfig) -> Result:
        """
        Initialise a new practice session.

        Steps
        -----
        1. Validate *config*.
        2. Fetch matching questions from the question bank.
        3. Randomly select up to ``config.question_count`` questions.
        4. If adaptive difficulty enabled, balance initial pool across
           difficulties.
        5. Create an ``exam_sessions`` record (mode='practice').
        6. Populate ``question_cache`` for instant loading.
        7. Store a ``_PracticeState`` in memory.

        Args:
            config: ``PracticeConfig`` with all user selections.

        Returns:
            ``Result(data=session_id)`` on success.

        Side Effects:
            Inserts into ``exam_sessions``; populates question cache.
        """
        self._log.debug(MODULE_NAME, "create_practice_session", "Entered",
                        {"question_count": config.question_count,
                         "difficulty": config.difficulty_filter})
        try:
            # --- apply settings overrides ---
            config = self._apply_settings_overrides(config)

            # --- validate ---
            vr = self._validate_config(config)
            if not vr.success:
                return vr

            # --- fetch questions ---
            questions = self._fetch_matching_questions(config)
            if not questions:
                self._log.warning(MODULE_NAME, "create_practice_session",
                                  "No questions match filters")
                return Result(
                    success=False,
                    error="No questions match your filters. "
                          "Adjust selection or add more questions.",
                    error_code="NO_MATCHING_QUESTIONS",
                )

            warnings: List[str] = []
            available = len(questions)
            if available < config.question_count:
                warnings.append(
                    f"Only {available} questions available "
                    f"(requested {config.question_count}). Using all available."
                )
                config.question_count = available

            # --- select & order ---
            selected = self._select_questions(questions, config)

            # --- DB record ---
            session_id = self._insert_session_record(config)
            if session_id is None:
                return Result(success=False,
                              error="Failed to create session record",
                              error_code="DB_INSERT_FAILED")

            # --- cache ---
            skey = self._session_key(session_id)
            self._cache.prefetch(skey, selected)

            # --- in-memory state ---
            state = _PracticeState(
                session_id=session_id,
                config=config,
                questions=selected,
                started_at=datetime.now(),
                current_difficulty="medium",
            )
            with self._lock:
                self._active_sessions[session_id] = state

            self._log.info(
                MODULE_NAME, "create_practice_session",
                f"Session {session_id} created — {len(selected)} questions",
                {"session_id": session_id,
                 "question_count": len(selected)},
            )
            return Result(success=True, data=session_id, warnings=warnings)

        except Exception as exc:
            self._log.error(MODULE_NAME, "create_practice_session",
                            f"Unexpected error: {exc}",
                            {"traceback": traceback.format_exc()})
            return Result(success=False, error=str(exc),
                          error_code="UNEXPECTED_ERROR")

    # ------------------------------------------------------------------

    def get_next_question(self, session_id: int) -> Optional[dict]:
        """
        Return the next question, applying adaptive difficulty if enabled.

        When adaptive difficulty (I10) is active, the engine may swap
        the upcoming question for one of a different difficulty based
        on the rolling accuracy window.

        Args:
            session_id: Active session ID.

        Returns:
            Formatted question dict, or ``None`` if no more questions.
        """
        self._log.debug(MODULE_NAME, "get_next_question", "Entered",
                        {"session_id": session_id})
        try:
            with self._lock:
                state = self._active_sessions.get(session_id)

            if state is None:
                self._log.warning(MODULE_NAME, "get_next_question",
                                  f"Session not found: {session_id}")
                return None

            if state.is_completed or state.current_index >= len(state.questions):
                self._log.debug(MODULE_NAME, "get_next_question",
                                "No more questions or session completed")
                return None

            # --- adaptive difficulty swap (I10) ---
            if state.config.adaptive_difficulty:
                self._maybe_swap_difficulty(state)

            question = state.questions[state.current_index]
            formatted = self._format_question(
                question,
                state.current_index + 1,
                len(state.questions),
                state,
            )

            self._log.debug(
                MODULE_NAME, "get_next_question",
                f"Q {state.current_index + 1}/{len(state.questions)} "
                f"(difficulty={question.get('difficulty', 'medium')})",
            )
            return formatted

        except Exception as exc:
            self._log.error(MODULE_NAME, "get_next_question",
                            f"Error: {exc}",
                            {"traceback": traceback.format_exc()})
            return None

    # ------------------------------------------------------------------

    def submit_answer(self, session_id: int, question_id: int,
                      answer: str, time_spent: int = 0,
                      confidence: Optional[int] = None) -> Result:
        """
        Record an answer and return instant feedback.

        Steps
        -----
        1. Validate inputs.
        2. Check answer via ``question_manager.check_answer()``.
        3. Record answer in ``exam_answers``.
        4. Update question stats and Leitner box immediately.
        5. Update rolling accuracy window for adaptive difficulty.
        6. Build ``AnswerFeedback`` with correct/wrong + explanation.
        7. Advance to next question index.
        8. If last question, complete session automatically.

        Args:
            session_id:  Active session ID.
            question_id: Question being answered.
            answer:      User's answer text.
            time_spent:  Seconds spent on this question.
            confidence:  Optional confidence rating 1-5.

        Returns:
            ``Result(data=AnswerFeedback)`` on success.

        Side Effects:
            Inserts into ``exam_answers``; updates question stats and
            Leitner boxes; may complete session.
        """
        self._log.debug(MODULE_NAME, "submit_answer", "Entered",
                        {"session_id": session_id,
                         "question_id": question_id})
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

            # --- validate confidence ---
            if confidence is not None:
                if not (1 <= confidence <= 5):
                    confidence = None

            # --- check answer ---
            check = self._qm.check_answer(question_id, answer)
            if not check.success:
                return Result(success=False,
                              error=f"Failed to check answer: {check.error}",
                              error_code="ANSWER_CHECK_FAILED")

            is_correct = check.data.get("is_correct", False)
            correct_answer = check.data.get("correct_answer", "")
            explanation = check.data.get("explanation", "")

            # --- find question data ---
            q_data = self._find_question_in_state(state, question_id)
            q_text = q_data.get("question_text", "") if q_data else ""
            q_type = q_data.get("question_type", "") if q_data else ""
            q_diff = q_data.get("difficulty", "medium") if q_data else "medium"
            q_sub = q_data.get("subtopic_id", 0) if q_data else 0
            q_hint = q_data.get("hint", "") if q_data else ""

            # --- record answer in memory ---
            order = state.current_index + 1
            record = _AnswerRecord(
                question_id=question_id,
                user_answer=answer,
                is_correct=is_correct,
                time_spent_sec=time_spent,
                confidence_level=confidence,
                question_order=order,
                difficulty=q_diff,
                subtopic_id=q_sub,
                question_type=q_type,
                question_text=q_text,
                correct_answer=correct_answer,
                explanation=explanation,
            )
            state.answers.append(record)

            # --- record in DB ---
            self._insert_answer_record(state.session_id, record)

            # --- update question stats + Leitner immediately ---
            self._qm.update_question_stats(question_id, is_correct)
            if self._feature_enabled("feature_spaced_rep"):
                self._qm.update_leitner_box(question_id, is_correct)

            # --- update rolling window ---
            state.rolling_window.append(is_correct)
            if len(state.rolling_window) > self._WINDOW_SIZE:
                state.rolling_window.pop(0)

            # --- track difficulty progression ---
            state.difficulty_progression.append(q_diff)

            # --- compute running accuracy ---
            correct_so_far = sum(1 for a in state.answers if a.is_correct)
            total_so_far = len(state.answers)
            running_acc = round(
                (correct_so_far / total_so_far * 100) if total_so_far > 0 else 0.0,
                1,
            )

            # --- compute next difficulty for display ---
            next_diff = self._compute_next_difficulty(state)
            state.current_difficulty = next_diff

            # --- build feedback ---
            feedback = AnswerFeedback(
                is_correct=is_correct,
                correct_answer=correct_answer,
                explanation=explanation,
                hint=q_hint,
                user_answer=answer,
                question_text=q_text,
                question_type=q_type,
                time_spent_sec=time_spent,
                question_number=order,
                total_questions=len(state.questions),
                running_accuracy=running_acc,
                next_difficulty=next_diff,
            )

            # --- advance ---
            state.current_index += 1

            # --- complete if last ---
            if state.current_index >= len(state.questions):
                self._complete_session(session_id)

            self._log.info(
                MODULE_NAME, "submit_answer",
                f"Q{order}: {'correct' if is_correct else 'wrong'} "
                f"(running {running_acc}%)",
                {"session_id": session_id, "question_id": question_id},
            )
            return Result(success=True, data=feedback)

        except Exception as exc:
            self._log.error(MODULE_NAME, "submit_answer",
                            f"Error: {exc}",
                            {"traceback": traceback.format_exc()})
            return Result(success=False, error=str(exc),
                          error_code="UNEXPECTED_ERROR")

    # ------------------------------------------------------------------

    def get_hint(self, session_id: int, question_id: int) -> str:
        """
        Return the hint for a question if hints are enabled.

        Args:
            session_id:  Active session ID.
            question_id: Question to get hint for.

        Returns:
            Hint text, or empty string if unavailable.

        Side Effects:
            Logs hint usage for analytics.
        """
        self._log.debug(MODULE_NAME, "get_hint", "Entered",
                        {"session_id": session_id,
                         "question_id": question_id})
        try:
            with self._lock:
                state = self._active_sessions.get(session_id)

            if state is None:
                return ""

            if not state.config.show_hints:
                self._log.debug(MODULE_NAME, "get_hint",
                                "Hints disabled for session")
                return ""

            q_data = self._find_question_in_state(state, question_id)
            hint = q_data.get("hint", "") if q_data else ""

            if not hint:
                # Try fetching from DB if not in cached data
                q = self._qm.get_question(question_id)
                hint = q.get("hint", "") if q else ""

            if hint:
                state.hint_used[question_id] = True
                self._log.info(MODULE_NAME, "get_hint",
                               f"Hint used for q={question_id}")
            else:
                self._log.debug(MODULE_NAME, "get_hint",
                                "No hint available")

            return hint

        except Exception as exc:
            self._log.error(MODULE_NAME, "get_hint", f"Error: {exc}")
            return ""

    # ------------------------------------------------------------------

    def get_practice_result(self, session_id: int) -> Optional[PracticeResult]:
        """
        Return the full result summary for a practice session.

        Checks in-memory state first; falls back to DB for historical
        sessions.

        Args:
            session_id: Session to summarise.

        Returns:
            ``PracticeResult`` or ``None`` if not found.
        """
        self._log.debug(MODULE_NAME, "get_practice_result", "Entered",
                        {"session_id": session_id})
        try:
            with self._lock:
                state = self._active_sessions.get(session_id)
            if state is not None:
                return self._result_from_state(state)
            return self._result_from_db(session_id)
        except Exception as exc:
            self._log.error(MODULE_NAME, "get_practice_result",
                            f"Error: {exc}",
                            {"traceback": traceback.format_exc()})
            return None

    # ------------------------------------------------------------------

    def get_wrong_answers(self, session_id: int) -> List[dict]:
        """
        Return all wrong and skipped answers from a practice session.

        Used by the "Review Wrong Answers" button on the results screen.

        Args:
            session_id: Completed session ID.

        Returns:
            List of dicts with question, user_answer, correct_answer,
            explanation, and time_spent.
        """
        self._log.debug(MODULE_NAME, "get_wrong_answers", "Entered",
                        {"session_id": session_id})
        try:
            with self._lock:
                state = self._active_sessions.get(session_id)

            wrong: List[dict] = []

            if state is not None:
                for ans in state.answers:
                    if not ans.is_correct:
                        wrong.append({
                            "question_id": ans.question_id,
                            "question_text": ans.question_text,
                            "question_type": ans.question_type,
                            "difficulty": ans.difficulty,
                            "user_answer": ans.user_answer,
                            "correct_answer": ans.correct_answer,
                            "explanation": ans.explanation,
                            "time_spent_sec": ans.time_spent_sec,
                            "confidence_level": ans.confidence_level,
                            "subtopic_id": ans.subtopic_id,
                        })
            else:
                wrong = self._wrong_from_db(session_id)

            self._log.info(MODULE_NAME, "get_wrong_answers",
                           f"Found {len(wrong)} wrong answers")
            return wrong

        except Exception as exc:
            self._log.error(MODULE_NAME, "get_wrong_answers",
                            f"Error: {exc}",
                            {"traceback": traceback.format_exc()})
            return []

    # ------------------------------------------------------------------

    def create_weak_area_session(self, session_id: int) -> Result:
        """
        Create a new practice session targeting only the weak subtopics
        identified in a previous session's results.

        Args:
            session_id: Previous session ID to analyse.

        Returns:
            ``Result(data=new_session_id)`` on success.
        """
        self._log.debug(MODULE_NAME, "create_weak_area_session", "Entered",
                        {"original_session_id": session_id})
        try:
            result = self.get_practice_result(session_id)
            if result is None:
                return Result(success=False, error="Session not found",
                              error_code="SESSION_NOT_FOUND")

            weak_ids = [w.get("subtopic_id") for w in result.weak_subtopics
                        if w.get("subtopic_id")]
            if not weak_ids:
                return Result(success=False,
                              error="No weak areas identified",
                              error_code="NO_WEAK_AREAS")

            with self._lock:
                orig = self._active_sessions.get(session_id)

            new_config = PracticeConfig(
                topic_ids=orig.config.topic_ids if orig else [],
                subtopic_ids=weak_ids,
                question_count=orig.config.question_count if orig else 10,
                time_per_question=orig.config.time_per_question if orig else 60,
                difficulty_filter="all",
                type_filter=orig.config.type_filter if orig else "all",
                show_hints=True,
                adaptive_difficulty=True,
                confidence_enabled=orig.config.confidence_enabled if orig else True,
            )

            return self.create_practice_session(new_config)

        except Exception as exc:
            self._log.error(MODULE_NAME, "create_weak_area_session",
                            f"Error: {exc}",
                            {"traceback": traceback.format_exc()})
            return Result(success=False, error=str(exc),
                          error_code="UNEXPECTED_ERROR")

    # ------------------------------------------------------------------

    def abandon_session(self, session_id: int) -> Result:
        """
        Abandon an active practice session, saving partial progress.

        Args:
            session_id: Session to abandon.

        Returns:
            ``Result`` with partial score data.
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

            self._save_session_to_db(state, status="abandoned")
            self._cache.invalidate(self._session_key(session_id))
            state.is_completed = True

            correct = sum(1 for a in state.answers if a.is_correct)
            answered = len(state.answers)

            self._log.info(MODULE_NAME, "abandon_session",
                           f"Session {session_id} abandoned: "
                           f"{correct}/{answered} answered",
                           {"session_id": session_id})
            return Result(success=True, data={
                "answered": answered,
                "correct": correct,
                "total_questions": len(state.questions),
                "partial_score_pct": round(
                    (correct / answered * 100) if answered > 0 else 0.0, 1
                ),
            })

        except Exception as exc:
            self._log.error(MODULE_NAME, "abandon_session",
                            f"Error: {exc}",
                            {"traceback": traceback.format_exc()})
            return Result(success=False, error=str(exc),
                          error_code="UNEXPECTED_ERROR")

    # ------------------------------------------------------------------
    # PUBLIC — Session introspection
    # ------------------------------------------------------------------

    def get_session_progress(self, session_id: int) -> Optional[dict]:
        """
        Return live progress data for an active session.

        Returns:
            Dict with current_index, running accuracy, counts, elapsed.
        """
        self._log.debug(MODULE_NAME, "get_session_progress", "Entered",
                        {"session_id": session_id})
        try:
            with self._lock:
                state = self._active_sessions.get(session_id)
            if state is None:
                return None

            correct = sum(1 for a in state.answers if a.is_correct)
            answered = len(state.answers)
            elapsed = int((datetime.now() - state.started_at).total_seconds())

            return {
                "session_id": session_id,
                "current_index": state.current_index,
                "total_questions": len(state.questions),
                "questions_remaining": max(
                    len(state.questions) - state.current_index, 0
                ),
                "correct_count": correct,
                "wrong_count": answered - correct,
                "running_accuracy": round(
                    (correct / answered * 100) if answered > 0 else 0.0, 1
                ),
                "elapsed_seconds": elapsed,
                "is_completed": state.is_completed,
                "current_difficulty": state.current_difficulty,
                "hints_used": sum(1 for v in state.hint_used.values() if v),
            }
        except Exception as exc:
            self._log.error(MODULE_NAME, "get_session_progress",
                            f"Error: {exc}")
            return None

    def check_time_remaining(self, session_id: int,
                             question_start_time: Optional[datetime] = None
                             ) -> int:
        """
        Return seconds remaining for the current question's timer.

        Args:
            session_id:          Active session ID.
            question_start_time: When this question was displayed.

        Returns:
            Remaining seconds (0 if no timer or expired).
        """
        self._log.debug(MODULE_NAME, "check_time_remaining", "Entered")
        try:
            with self._lock:
                state = self._active_sessions.get(session_id)
            if state is None:
                return 0
            if state.config.time_per_question <= 0:
                return 0
            if question_start_time is None:
                return state.config.time_per_question

            elapsed = int((datetime.now() - question_start_time).total_seconds())
            remaining = max(state.config.time_per_question - elapsed, 0)
            return remaining
        except Exception:
            return 0

    def has_active_session(self) -> bool:
        """``True`` if at least one active (non-completed) session exists."""
        with self._lock:
            return any(not s.is_completed
                       for s in self._active_sessions.values())

    def get_active_session_ids(self) -> List[int]:
        """Return IDs of all non-completed practice sessions."""
        with self._lock:
            return [sid for sid, s in self._active_sessions.items()
                    if not s.is_completed]

    def cleanup_session(self, session_id: int) -> None:
        """Remove session from memory and invalidate cache."""
        self._log.debug(MODULE_NAME, "cleanup_session", "Entered",
                        {"session_id": session_id})
        try:
            with self._lock:
                self._active_sessions.pop(session_id, None)
            self._cache.invalidate(self._session_key(session_id))
        except Exception as exc:
            self._log.error(MODULE_NAME, "cleanup_session", f"Error: {exc}")

    # ------------------------------------------------------------------
    # PUBLIC — History / analytics helpers
    # ------------------------------------------------------------------

    def get_session_history(self, limit: int = 20) -> List[dict]:
        """
        Return the most recent practice session records.

        Args:
            limit: Maximum rows to return.

        Returns:
            List of session summary dicts, newest first.
        """
        self._log.debug(MODULE_NAME, "get_session_history", "Entered",
                        {"limit": limit})
        try:
            rows = self._db.fetch_all(
                "SELECT id, topic_ids, subtopic_ids, total_questions, "
                "score, correct_count, wrong_count, skipped_count, "
                "time_taken_sec, started_at, completed_at, status "
                "FROM exam_sessions WHERE mode = 'practice' "
                "ORDER BY started_at DESC LIMIT ?",
                (limit,),
            )
            return [dict(r) for r in rows] if rows else []
        except Exception as exc:
            self._log.error(MODULE_NAME, "get_session_history",
                            f"Error: {exc}")
            return []

    def get_overall_practice_stats(self) -> dict:
        """Aggregate statistics across all practice sessions."""
        self._log.debug(MODULE_NAME, "get_overall_practice_stats", "Entered")
        try:
            cnt = self._db.fetch_one(
                "SELECT COUNT(*) AS cnt FROM exam_sessions "
                "WHERE mode = 'practice'", ()
            )
            total_sessions = cnt.get("cnt", 0) if cnt else 0

            avg = self._db.fetch_one(
                "SELECT AVG(score) AS avg_s FROM exam_sessions "
                "WHERE mode = 'practice' AND status = 'completed'", ()
            )
            avg_score = round(float(avg.get("avg_s", 0) or 0), 2) if avg else 0.0

            totals = self._db.fetch_one(
                "SELECT SUM(correct_count) AS tc, SUM(wrong_count) AS tw, "
                "SUM(skipped_count) AS ts, SUM(time_taken_sec) AS tt "
                "FROM exam_sessions WHERE mode = 'practice'", ()
            )
            tc = int(totals.get("tc", 0) or 0) if totals else 0
            tw = int(totals.get("tw", 0) or 0) if totals else 0
            ts = int(totals.get("ts", 0) or 0) if totals else 0
            tt = int(totals.get("tt", 0) or 0) if totals else 0

            return {
                "total_sessions": total_sessions,
                "avg_score_pct": avg_score,
                "total_correct": tc,
                "total_wrong": tw,
                "total_skipped": ts,
                "total_time_sec": tt,
                "total_answered": tc + tw + ts,
                "overall_accuracy": round(
                    (tc / (tc + tw) * 100) if (tc + tw) > 0 else 0.0, 2
                ),
            }
        except Exception as exc:
            self._log.error(MODULE_NAME, "get_overall_practice_stats",
                            f"Error: {exc}")
            return {
                "total_sessions": 0, "avg_score_pct": 0.0,
                "total_correct": 0, "total_wrong": 0,
                "total_skipped": 0, "total_time_sec": 0,
                "total_answered": 0, "overall_accuracy": 0.0,
            }

    # ==================================================================
    # PRIVATE — Validation
    # ==================================================================

    def _validate_config(self, cfg: PracticeConfig) -> Result:
        """Validate all fields of a ``PracticeConfig``."""
        self._log.debug(MODULE_NAME, "_validate_config", "Entered")

        if cfg.question_count <= 0:
            return Result(success=False,
                          error="Question count must be > 0",
                          error_code="INVALID_QUESTION_COUNT")
        if cfg.time_per_question < 0:
            return Result(success=False,
                          error="Timer must be >= 0 seconds",
                          error_code="INVALID_TIMER")

        valid_diffs = ("all", "easy", "medium", "hard")
        if cfg.difficulty_filter not in valid_diffs:
            return Result(success=False,
                          error=f"Invalid difficulty filter '{cfg.difficulty_filter}'",
                          error_code="INVALID_DIFFICULTY")

        return Result(success=True)

    def _apply_settings_overrides(self, cfg: PracticeConfig) -> PracticeConfig:
        """Apply global settings to config where user didn't specify."""
        self._log.debug(MODULE_NAME, "_apply_settings_overrides", "Entered")
        try:
            if cfg.show_hints:
                val = self._settings.get_setting("practice_show_hints")
                cfg.show_hints = str(val).lower() in ("true", "1", "yes")

            cfg.adaptive_difficulty = self._feature_enabled("feature_adaptive_diff")
            cfg.confidence_enabled = self._feature_enabled("feature_confidence")

        except Exception as exc:
            self._log.warning(MODULE_NAME, "_apply_settings_overrides",
                              f"Failed to read settings: {exc}")
        return cfg

    # ==================================================================
    # PRIVATE — Question fetching and selection
    # ==================================================================

    def _fetch_matching_questions(self, cfg: PracticeConfig) -> List[dict]:
        """Query question_manager for questions matching *cfg* filters."""
        self._log.debug(MODULE_NAME, "_fetch_matching_questions", "Entered")

        difficulties = (
            [cfg.difficulty_filter] if cfg.difficulty_filter != "all" else None
        )
        types = [cfg.type_filter] if cfg.type_filter != "all" else None

        qs = self._qm.get_questions(
            topic_ids=cfg.topic_ids or None,
            subtopic_ids=cfg.subtopic_ids or None,
            types=types,
            difficulties=difficulties,
            include_archived=False,
        )
        return qs if qs else []

    def _select_questions(self, pool: List[dict],
                          cfg: PracticeConfig) -> List[dict]:
        """
        Select and order questions from pool.

        If adaptive difficulty is enabled, balance the initial selection
        across difficulty levels so the engine has room to swap.
        """
        self._log.debug(MODULE_NAME, "_select_questions", "Entered",
                        {"pool_size": len(pool),
                         "target": cfg.question_count})

        count = min(cfg.question_count, len(pool))

        if cfg.adaptive_difficulty and cfg.difficulty_filter == "all":
            selected = self._balanced_selection(pool, count)
        else:
            selected = random.sample(pool, count)

        # Prioritise spaced-rep due questions if feature enabled
        if self._feature_enabled("feature_spaced_rep"):
            selected = self._prioritise_due(selected)

        return selected

    def _balanced_selection(self, pool: List[dict],
                            count: int) -> List[dict]:
        """
        Select questions balanced across easy / medium / hard so the
        adaptive engine has questions to swap to.
        """
        by_diff: Dict[str, List[dict]] = {
            "easy": [], "medium": [], "hard": [],
        }
        for q in pool:
            d = q.get("difficulty", "medium")
            if d in by_diff:
                by_diff[d].append(q)
            else:
                by_diff["medium"].append(q)

        # Target: 30% easy, 40% medium, 30% hard (adjusted to available)
        targets = {
            "easy": max(int(count * 0.3), 1),
            "medium": max(int(count * 0.4), 1),
            "hard": max(int(count * 0.3), 1),
        }

        selected: List[dict] = []
        for diff, target in targets.items():
            avail = by_diff.get(diff, [])
            take = min(target, len(avail))
            selected.extend(random.sample(avail, take))

        # Fill remainder if under-selected
        remaining_pool = [q for q in pool if q not in selected]
        deficit = count - len(selected)
        if deficit > 0 and remaining_pool:
            extra = random.sample(remaining_pool,
                                  min(deficit, len(remaining_pool)))
            selected.extend(extra)

        random.shuffle(selected)
        return selected[:count]

    def _prioritise_due(self, questions: List[dict]) -> List[dict]:
        """Move spaced-rep due questions earlier in the list."""
        now = datetime.now()
        due: List[dict] = []
        not_due: List[dict] = []

        for q in questions:
            nr = q.get("next_review_at")
            if nr:
                try:
                    if datetime.fromisoformat(nr) <= now:
                        due.append(q)
                        continue
                except (ValueError, TypeError):
                    pass
            not_due.append(q)

        return due + not_due

    # ==================================================================
    # PRIVATE — Adaptive difficulty (I10)
    # ==================================================================

    def _maybe_swap_difficulty(self, state: _PracticeState) -> None:
        """
        Check rolling window and potentially swap the upcoming question
        for one of a different difficulty from the cache.

        Rule (I10):
        - 3 correct in a row in last 5 → prefer harder
        - 2 wrong in a row (last 2) → prefer easier
        """
        self._log.debug(MODULE_NAME, "_maybe_swap_difficulty", "Entered")

        if not state.rolling_window:
            return

        idx = state.current_index
        if idx >= len(state.questions):
            return

        desired = self._compute_next_difficulty(state)
        current_q = state.questions[idx]
        current_diff = current_q.get("difficulty", "medium")

        if current_diff == desired:
            return  # already correct difficulty

        # Try to find a swap candidate later in the list
        for j in range(idx + 1, len(state.questions)):
            if state.questions[j].get("difficulty", "medium") == desired:
                state.questions[idx], state.questions[j] = (
                    state.questions[j], state.questions[idx]
                )
                self._log.debug(
                    MODULE_NAME, "_maybe_swap_difficulty",
                    f"Swapped Q at {idx} ({current_diff}) "
                    f"with Q at {j} ({desired})",
                )
                return

        # Also try the cache
        skey = self._session_key(state.session_id)
        if hasattr(self._cache, "swap_difficulty"):
            self._cache.swap_difficulty(skey, idx, desired)

    def _compute_next_difficulty(self, state: _PracticeState) -> str:
        """Determine ideal difficulty based on rolling window."""
        window = state.rolling_window
        if not window:
            return "medium"

        current_idx = self._DIFFICULTY_ORDER.index(state.current_difficulty) \
            if state.current_difficulty in self._DIFFICULTY_ORDER else 1

        # Check last N for consecutive correct
        last_n = window[-self._UPGRADE_THRESHOLD:]
        if (len(last_n) >= self._UPGRADE_THRESHOLD
                and all(last_n)):
            new_idx = min(current_idx + 1, len(self._DIFFICULTY_ORDER) - 1)
            return self._DIFFICULTY_ORDER[new_idx]

        # Check last 2 for consecutive wrong
        last_2 = window[-self._DOWNGRADE_THRESHOLD:]
        if (len(last_2) >= self._DOWNGRADE_THRESHOLD
                and not any(last_2)):
            new_idx = max(current_idx - 1, 0)
            return self._DIFFICULTY_ORDER[new_idx]

        return state.current_difficulty

    # ==================================================================
    # PRIVATE — Session completion & persistence
    # ==================================================================

    def _complete_session(self, session_id: int) -> None:
        """Mark session completed, persist to DB, update streak."""
        self._log.debug(MODULE_NAME, "_complete_session", "Entered",
                        {"session_id": session_id})
        try:
            with self._lock:
                state = self._active_sessions.get(session_id)
            if state is None:
                return

            state.is_completed = True
            self._save_session_to_db(state, status="completed")
            self._cache.invalidate(self._session_key(session_id))
            self._update_study_streak(state)

            correct = sum(1 for a in state.answers if a.is_correct)
            total = len(state.answers)
            self._log.info(
                MODULE_NAME, "_complete_session",
                f"Session {session_id} completed: {correct}/{total}",
            )
        except Exception as exc:
            self._log.error(MODULE_NAME, "_complete_session",
                            f"Error: {exc}")

    def _save_session_to_db(self, state: _PracticeState,
                            status: str = "completed") -> None:
        """Write session summary back to ``exam_sessions`` table."""
        self._log.debug(MODULE_NAME, "_save_session_to_db", "Entered")
        try:
            correct = sum(1 for a in state.answers if a.is_correct)
            wrong = sum(1 for a in state.answers if not a.is_correct
                        and a.user_answer)
            skipped = sum(1 for a in state.answers if not a.user_answer)
            # Count unanswered questions as skipped
            unanswered = len(state.questions) - len(state.answers)
            skipped += unanswered

            total = len(state.questions)
            score = round((correct / total * 100) if total > 0 else 0.0, 2)
            total_time = sum(a.time_spent_sec for a in state.answers)
            comp_at = datetime.now().isoformat()

            self._db.execute(
                "UPDATE exam_sessions SET score = ?, correct_count = ?, "
                "wrong_count = ?, skipped_count = ?, time_taken_sec = ?, "
                "completed_at = ?, status = ? WHERE id = ?",
                (score, correct, wrong, skipped, total_time,
                 comp_at, status, state.session_id),
            )
        except Exception as exc:
            self._log.error(MODULE_NAME, "_save_session_to_db",
                            f"Error: {exc}")

    def _insert_session_record(self, cfg: PracticeConfig) -> Optional[int]:
        """INSERT a new row into ``exam_sessions``; return its id."""
        self._log.debug(MODULE_NAME, "_insert_session_record", "Entered")
        try:
            now = datetime.now().isoformat()
            tid_json = json.dumps(cfg.topic_ids)
            sid_json = json.dumps(cfg.subtopic_ids)
            diff_filter = cfg.difficulty_filter if cfg.difficulty_filter != "all" else "all"
            type_filter = cfg.type_filter if cfg.type_filter != "all" else "all"

            result = self._db.execute(
                "INSERT INTO exam_sessions "
                "(mode, topic_ids, subtopic_ids, total_questions, "
                "time_per_question, difficulty_filter, type_filter, "
                "score, correct_count, wrong_count, skipped_count, "
                "started_at, status) "
                "VALUES ('practice', ?, ?, ?, ?, ?, ?, 0, 0, 0, 0, ?, "
                "'in_progress')",
                (tid_json, sid_json, cfg.question_count,
                 cfg.time_per_question if cfg.time_per_question > 0 else None,
                 diff_filter, type_filter, now),
            )
            if result.success and result.data:
                return result.data.lastrowid
            return None
        except Exception as exc:
            self._log.error(MODULE_NAME, "_insert_session_record",
                            f"Error: {exc}")
            return None

    def _insert_answer_record(self, session_id: int,
                              record: _AnswerRecord) -> None:
        """INSERT a single answer into ``exam_answers``."""
        self._log.debug(MODULE_NAME, "_insert_answer_record", "Entered")
        try:
            self._db.execute(
                "INSERT INTO exam_answers "
                "(session_id, question_id, user_answer, is_correct, "
                "time_spent_sec, confidence_level, question_order) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (session_id, record.question_id, record.user_answer,
                 1 if record.is_correct else 0,
                 record.time_spent_sec, record.confidence_level,
                 record.question_order),
            )
        except Exception as exc:
            self._log.error(MODULE_NAME, "_insert_answer_record",
                            f"Error: {exc}")

    # ==================================================================
    # PRIVATE — Study streak
    # ==================================================================

    def _update_study_streak(self, state: _PracticeState) -> None:
        """Add / update today's row in ``study_streaks``."""
        self._log.debug(MODULE_NAME, "_update_study_streak", "Entered")
        try:
            today = datetime.now().strftime("%Y-%m-%d")
            answered = len(state.answers)
            dur_min = max(
                int((datetime.now() - state.started_at).total_seconds() / 60),
                1,
            )

            existing = self._db.fetch_one(
                "SELECT * FROM study_streaks WHERE date = ?", (today,)
            )
            if existing:
                modes = json.loads(existing.get("modes_used", "[]"))
                if "practice" not in modes:
                    modes.append("practice")
                self._db.execute(
                    "UPDATE study_streaks SET total_minutes = total_minutes + ?, "
                    "modes_used = ?, questions_answered = questions_answered + ? "
                    "WHERE date = ?",
                    (dur_min, json.dumps(modes), answered, today),
                )
            else:
                self._db.execute(
                    "INSERT INTO study_streaks "
                    "(date, total_minutes, modes_used, questions_answered, "
                    "content_read) VALUES (?, ?, ?, ?, 0)",
                    (today, dur_min, json.dumps(["practice"]), answered),
                )
        except Exception as exc:
            self._log.error(MODULE_NAME, "_update_study_streak",
                            f"Error: {exc}")

    # ==================================================================
    # PRIVATE — Result builders
    # ==================================================================

    def _result_from_state(self, state: _PracticeState) -> PracticeResult:
        """Build ``PracticeResult`` from in-memory state."""
        correct = sum(1 for a in state.answers if a.is_correct)
        wrong = sum(1 for a in state.answers if not a.is_correct
                    and a.user_answer)
        skipped = (len(state.questions) - len(state.answers)
                   + sum(1 for a in state.answers if not a.user_answer))
        total = len(state.questions)
        score = round((correct / total * 100) if total > 0 else 0.0, 2)
        total_time = sum(a.time_spent_sec for a in state.answers)
        avg_time = round(total_time / len(state.answers), 1) \
            if state.answers else 0.0

        # --- topic breakdown ---
        topic_bd = self._build_topic_breakdown(state.answers)

        # --- subtopic breakdown ---
        subtopic_bd = self._build_subtopic_breakdown(state.answers)

        # --- difficulty breakdown ---
        diff_bd = self._build_difficulty_breakdown(state.answers)

        # --- type breakdown ---
        type_bd = self._build_type_breakdown(state.answers)

        # --- weak subtopics ---
        weak = self._identify_weak_subtopics(subtopic_bd)

        # --- wrong answers ---
        wrong_list = [
            {
                "question_id": a.question_id,
                "question_text": a.question_text,
                "question_type": a.question_type,
                "difficulty": a.difficulty,
                "user_answer": a.user_answer,
                "correct_answer": a.correct_answer,
                "explanation": a.explanation,
                "time_spent_sec": a.time_spent_sec,
            }
            for a in state.answers if not a.is_correct
        ]

        # --- confidence analysis (I15) ---
        conf = self._build_confidence_analysis(state.answers)

        return PracticeResult(
            session_id=state.session_id,
            total_questions=total,
            correct_count=correct,
            wrong_count=wrong,
            skipped_count=skipped,
            score_pct=score,
            total_time_sec=total_time,
            avg_time_per_question=avg_time,
            topic_breakdown=topic_bd,
            subtopic_breakdown=subtopic_bd,
            difficulty_breakdown=diff_bd,
            type_breakdown=type_bd,
            weak_subtopics=weak,
            wrong_answers=wrong_list,
            confidence_analysis=conf,
            difficulty_progression=list(state.difficulty_progression),
        )

    def _result_from_db(self, session_id: int) -> Optional[PracticeResult]:
        """Build ``PracticeResult`` from DB records."""
        self._log.debug(MODULE_NAME, "_result_from_db", "Entered")
        try:
            session = self._db.fetch_one(
                "SELECT * FROM exam_sessions WHERE id = ? AND mode = 'practice'",
                (session_id,),
            )
            if not session:
                return None

            answers = self._db.fetch_all(
                "SELECT ea.*, q.question_text, q.question_type, "
                "q.difficulty, q.correct_answer, q.explanation, "
                "q.subtopic_id "
                "FROM exam_answers ea "
                "JOIN questions q ON ea.question_id = q.id "
                "WHERE ea.session_id = ? ORDER BY ea.question_order",
                (session_id,),
            )

            correct = int(session.get("correct_count", 0))
            wrong = int(session.get("wrong_count", 0))
            skipped = int(session.get("skipped_count", 0))
            total = int(session.get("total_questions", 0))
            score = float(session.get("score", 0.0))
            total_time = int(session.get("time_taken_sec", 0) or 0)
            answered_count = correct + wrong
            avg_time = round(total_time / answered_count, 1) \
                if answered_count > 0 else 0.0

            # Build breakdowns from answer records
            records = []
            for a in (answers or []):
                records.append(_AnswerRecord(
                    question_id=int(a.get("question_id", 0)),
                    user_answer=a.get("user_answer", ""),
                    is_correct=bool(a.get("is_correct", 0)),
                    time_spent_sec=int(a.get("time_spent_sec", 0) or 0),
                    confidence_level=a.get("confidence_level"),
                    question_order=int(a.get("question_order", 0)),
                    difficulty=a.get("difficulty", "medium"),
                    subtopic_id=int(a.get("subtopic_id", 0) or 0),
                    question_type=a.get("question_type", ""),
                    question_text=a.get("question_text", ""),
                    correct_answer=a.get("correct_answer", ""),
                    explanation=a.get("explanation", ""),
                ))

            topic_bd = self._build_topic_breakdown(records)
            subtopic_bd = self._build_subtopic_breakdown(records)
            diff_bd = self._build_difficulty_breakdown(records)
            type_bd = self._build_type_breakdown(records)
            weak = self._identify_weak_subtopics(subtopic_bd)
            wrong_list = [
                {
                    "question_id": r.question_id,
                    "question_text": r.question_text,
                    "question_type": r.question_type,
                    "difficulty": r.difficulty,
                    "user_answer": r.user_answer,
                    "correct_answer": r.correct_answer,
                    "explanation": r.explanation,
                    "time_spent_sec": r.time_spent_sec,
                }
                for r in records if not r.is_correct
            ]
            conf = self._build_confidence_analysis(records)

            return PracticeResult(
                session_id=session_id,
                total_questions=total,
                correct_count=correct,
                wrong_count=wrong,
                skipped_count=skipped,
                score_pct=score,
                total_time_sec=total_time,
                avg_time_per_question=avg_time,
                topic_breakdown=topic_bd,
                subtopic_breakdown=subtopic_bd,
                difficulty_breakdown=diff_bd,
                type_breakdown=type_bd,
                weak_subtopics=weak,
                wrong_answers=wrong_list,
                confidence_analysis=conf,
            )
        except Exception as exc:
            self._log.error(MODULE_NAME, "_result_from_db",
                            f"Error: {exc}",
                            {"traceback": traceback.format_exc()})
            return None

    def _wrong_from_db(self, session_id: int) -> List[dict]:
        """Fetch wrong answers from ``exam_answers`` table."""
        try:
            rows = self._db.fetch_all(
                "SELECT ea.user_answer, ea.time_spent_sec, "
                "ea.confidence_level, ea.question_order, "
                "q.id AS question_id, q.question_text, q.question_type, "
                "q.difficulty, q.correct_answer, q.explanation, "
                "q.subtopic_id "
                "FROM exam_answers ea "
                "JOIN questions q ON ea.question_id = q.id "
                "WHERE ea.session_id = ? AND ea.is_correct = 0 "
                "ORDER BY ea.question_order",
                (session_id,),
            )
            return [dict(r) for r in rows] if rows else []
        except Exception as exc:
            self._log.error(MODULE_NAME, "_wrong_from_db", f"Error: {exc}")
            return []

    # ==================================================================
    # PRIVATE — Breakdown builders
    # ==================================================================

    def _build_topic_breakdown(
        self, answers: List[_AnswerRecord]
    ) -> Dict[str, Dict[str, Any]]:
        """Per-topic correct / total / accuracy breakdown."""
        bd: Dict[str, Dict[str, Any]] = {}
        for a in answers:
            names = self._subtopic_topic_names(a.subtopic_id)
            tname = names.get("topic_name", "Unknown")
            if tname not in bd:
                bd[tname] = {"correct": 0, "total": 0, "accuracy": 0.0,
                             "avg_time": 0.0, "total_time": 0}
            bd[tname]["total"] += 1
            bd[tname]["total_time"] += a.time_spent_sec
            if a.is_correct:
                bd[tname]["correct"] += 1

        for topic, data in bd.items():
            t = data["total"]
            data["accuracy"] = round(
                (data["correct"] / t * 100) if t > 0 else 0.0, 1
            )
            data["avg_time"] = round(
                data["total_time"] / t if t > 0 else 0.0, 1
            )
        return bd

    def _build_subtopic_breakdown(
        self, answers: List[_AnswerRecord]
    ) -> Dict[str, Dict[str, Any]]:
        """Per-subtopic correct / total / accuracy breakdown."""
        bd: Dict[str, Dict[str, Any]] = {}
        for a in answers:
            names = self._subtopic_topic_names(a.subtopic_id)
            sname = names.get("subtopic_name", "Unknown")
            key = f"{sname} (id:{a.subtopic_id})"
            if key not in bd:
                bd[key] = {
                    "subtopic_id": a.subtopic_id,
                    "subtopic_name": sname,
                    "topic_name": names.get("topic_name", "Unknown"),
                    "correct": 0, "total": 0, "accuracy": 0.0,
                }
            bd[key]["total"] += 1
            if a.is_correct:
                bd[key]["correct"] += 1

        for data in bd.values():
            t = data["total"]
            data["accuracy"] = round(
                (data["correct"] / t * 100) if t > 0 else 0.0, 1
            )
        return bd

    def _build_difficulty_breakdown(
        self, answers: List[_AnswerRecord]
    ) -> Dict[str, Dict[str, Any]]:
        """Per-difficulty correct / total / accuracy breakdown."""
        bd: Dict[str, Dict[str, Any]] = {}
        for a in answers:
            d = a.difficulty or "medium"
            if d not in bd:
                bd[d] = {"correct": 0, "total": 0, "accuracy": 0.0,
                         "avg_time": 0.0, "total_time": 0}
            bd[d]["total"] += 1
            bd[d]["total_time"] += a.time_spent_sec
            if a.is_correct:
                bd[d]["correct"] += 1

        for data in bd.values():
            t = data["total"]
            data["accuracy"] = round(
                (data["correct"] / t * 100) if t > 0 else 0.0, 1
            )
            data["avg_time"] = round(
                data["total_time"] / t if t > 0 else 0.0, 1
            )
        return bd

    def _build_type_breakdown(
        self, answers: List[_AnswerRecord]
    ) -> Dict[str, Dict[str, Any]]:
        """Per-question-type correct / total / accuracy breakdown."""
        bd: Dict[str, Dict[str, Any]] = {}
        for a in answers:
            qt = a.question_type or "unknown"
            if qt not in bd:
                bd[qt] = {"correct": 0, "total": 0, "accuracy": 0.0}
            bd[qt]["total"] += 1
            if a.is_correct:
                bd[qt]["correct"] += 1

        for data in bd.values():
            t = data["total"]
            data["accuracy"] = round(
                (data["correct"] / t * 100) if t > 0 else 0.0, 1
            )
        return bd

    def _build_confidence_analysis(
        self, answers: List[_AnswerRecord]
    ) -> Dict[str, int]:
        """
        Analyse confidence vs accuracy (I15).

        Categories:
        - overconfident: high confidence (4-5) + wrong
        - underconfident: low confidence (1-2) + correct
        - calibrated: confidence matches outcome
        - unrated: no confidence provided
        """
        analysis = {
            "overconfident": 0,
            "underconfident": 0,
            "calibrated": 0,
            "unrated": 0,
        }
        for a in answers:
            if a.confidence_level is None:
                analysis["unrated"] += 1
                continue
            if a.confidence_level >= 4 and not a.is_correct:
                analysis["overconfident"] += 1
            elif a.confidence_level <= 2 and a.is_correct:
                analysis["underconfident"] += 1
            else:
                analysis["calibrated"] += 1
        return analysis

    def _identify_weak_subtopics(
        self, subtopic_bd: Dict[str, Dict[str, Any]]
    ) -> List[dict]:
        """
        Identify the weakest subtopics (accuracy < 50%) from the
        subtopic breakdown.
        """
        weak: List[dict] = []
        for key, data in subtopic_bd.items():
            if data.get("accuracy", 100) < 50.0 and data.get("total", 0) > 0:
                weak.append({
                    "subtopic_id": data.get("subtopic_id", 0),
                    "subtopic_name": data.get("subtopic_name", "Unknown"),
                    "topic_name": data.get("topic_name", "Unknown"),
                    "accuracy": data.get("accuracy", 0.0),
                    "correct": data.get("correct", 0),
                    "total": data.get("total", 0),
                })
        weak.sort(key=lambda x: x["accuracy"])
        return weak

    # ==================================================================
    # PRIVATE — Formatting
    # ==================================================================

    def _format_question(self, question: dict, q_num: int,
                         total: int, state: _PracticeState) -> dict:
        """
        Transform a raw question dict into the display-ready format
        expected by the UI.
        """
        sid = question.get("subtopic_id")
        names = self._subtopic_topic_names(sid) if sid else {}

        correct = sum(1 for a in state.answers if a.is_correct)
        answered = len(state.answers)
        running_acc = round(
            (correct / answered * 100) if answered > 0 else 0.0, 1
        )

        return {
            "question_id": question.get("id"),
            "question_text": question.get("question_text", ""),
            "question_type": question.get("question_type", "mcq"),
            "options": question.get("options", "[]"),
            "difficulty": question.get("difficulty", "medium"),
            "hint_available": bool(question.get("hint")),
            "subtopic_name": names.get("subtopic_name", ""),
            "topic_name": names.get("topic_name", ""),
            "question_number": q_num,
            "total_questions": total,
            "time_per_question": state.config.time_per_question,
            "show_hints": state.config.show_hints,
            "confidence_enabled": state.config.confidence_enabled,
            "running_accuracy": running_acc,
            "current_difficulty": state.current_difficulty,
            "is_bookmarked": question.get("is_bookmarked", 0),
            "leitner_box": question.get("leitner_box", 1),
        }

    def _find_question_in_state(self, state: _PracticeState,
                                question_id: int) -> Optional[dict]:
        """Find a question dict in the session's question list."""
        for q in state.questions:
            if q.get("id") == question_id:
                return q
        return None

    # ==================================================================
    # PRIVATE — Name lookup
    # ==================================================================

    def _subtopic_topic_names(self, subtopic_id: int) -> dict:
        """Look up subtopic + topic display names."""
        try:
            row = self._db.fetch_one(
                "SELECT s.name AS subtopic_name, t.name AS topic_name "
                "FROM subtopics s JOIN topics t ON s.topic_id = t.id "
                "WHERE s.id = ?",
                (subtopic_id,),
            )
            return dict(row) if row else {
                "subtopic_name": "", "topic_name": ""
            }
        except Exception:
            return {"subtopic_name": "", "topic_name": ""}

    # ==================================================================
    # PRIVATE — Utility
    # ==================================================================

    @staticmethod
    def _session_key(session_id: int) -> str:
        """Generate the question_cache key for a practice session."""
        return f"practice_{session_id}"

    def _feature_enabled(self, key: str) -> bool:
        """Check whether a boolean feature flag is enabled."""
        val = self._settings.get_setting(key)
        if val is None:
            return False
        return str(val).lower() in ("true", "1", "yes")