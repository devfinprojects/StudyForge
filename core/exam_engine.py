"""
StudyForge — Exam Engine (M07)

Purpose:
    Strict timed simulation of real exam conditions.  No feedback is
    shown until the entire exam is submitted.  Supports per-question
    timers OR a single total exam timer, strict mode (no going back /
    changing answers) and non-strict mode (free navigation).

    Sessions are stored in ``exam_sessions`` (mode='exam') and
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
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

MODULE_NAME = "exam_engine"


# ---------------------------------------------------------------------------
# Data Classes
# ---------------------------------------------------------------------------

@dataclass
class ExamConfig:
    """Configuration collected from the pre-start configuration dialog."""
    topic_ids: List[int] = field(default_factory=list)
    subtopic_ids: List[int] = field(default_factory=list)
    question_count: int = 20
    time_per_question: int = 60          # seconds; 0 = no per-question timer
    total_time_sec: int = 0              # total exam time; 0 = use per-question
    difficulty_filter: str = "all"       # all / easy / medium / hard
    type_filter: str = "all"             # all / mcq / true_false / etc.
    strict_mode: bool = True             # True: no back, no changes
    confidence_enabled: bool = True


@dataclass
class ExamResult:
    """Aggregated results returned after an exam is submitted."""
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
    all_answers: List[dict] = field(default_factory=list)
    wrong_answers: List[dict] = field(default_factory=list)
    confidence_analysis: Dict[str, int] = field(default_factory=dict)
    time_per_question_list: List[dict] = field(default_factory=list)
    passed: bool = False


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
class _PendingAnswer:
    """An answer recorded during the exam, before final submission."""
    question_id: int
    user_answer: str = ""
    time_spent_sec: int = 0
    confidence_level: Optional[int] = None
    question_order: int = 0
    answered_at: Optional[datetime] = None
    is_submitted: bool = False        # True once user commits this answer


@dataclass
class _ExamState:
    """In-memory state for a single active exam session."""
    session_id: int
    config: ExamConfig
    questions: List[dict]
    current_index: int = 0
    pending_answers: Dict[int, _PendingAnswer] = field(default_factory=dict)
    started_at: datetime = field(default_factory=datetime.now)
    question_start_times: Dict[int, datetime] = field(default_factory=dict)
    is_completed: bool = False
    is_submitted: bool = False
    total_timer_end: Optional[datetime] = None   # set when total_time used
    per_q_timer_ends: Dict[int, datetime] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# ExamEngine
# ---------------------------------------------------------------------------

class ExamEngine:
    """
    Exam mode engine — strict timed assessment simulation.

    Key differences from Practice mode
    -----------------------------------
    * **No feedback** during the exam; feedback only after submission.
    * **Hints are never shown.**
    * **Strict mode** prevents going back or changing answers.
    * **Non-strict mode** allows free navigation and answer changes
      before final submission.
    * Timer can be **per-question** or **total exam** (mutually
      exclusive behaviour decided by config).
    * All question stats and Leitner boxes are updated only **after**
      the entire exam is submitted.

    Thread safety
    -------------
    A ``threading.Lock`` guards ``_active_sessions``.
    """

    _PASS_THRESHOLD = 50.0   # minimum % to count as "passed"

    def __init__(self, question_manager, question_cache, db_manager,
                 settings_manager, logger):
        """
        Initialise the ExamEngine.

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
        self._active_sessions: Dict[int, _ExamState] = {}
        self._lock = threading.Lock()

        self._log.debug(MODULE_NAME, "__init__", "ExamEngine initialised")

    # ------------------------------------------------------------------
    # PUBLIC — Session lifecycle
    # ------------------------------------------------------------------

    def create_exam_session(self, config: ExamConfig) -> Result:
        """
        Initialise a new exam session.

        Steps
        -----
        1. Validate *config*.
        2. Apply settings overrides (strict mode default, confidence).
        3. Fetch matching questions from the question bank.
        4. Randomly select up to ``config.question_count`` questions.
        5. Create an ``exam_sessions`` record (mode='exam').
        6. Populate ``question_cache`` for instant loading.
        7. Compute timer end-points.
        8. Store an ``_ExamState`` in memory.

        Args:
            config: ``ExamConfig`` with all user selections.

        Returns:
            ``Result(data=session_id)`` on success.

        Side Effects:
            Inserts into ``exam_sessions``; populates question cache.
        """
        self._log.debug(MODULE_NAME, "create_exam_session", "Entered",
                        {"question_count": config.question_count,
                         "strict": config.strict_mode})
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
                self._log.warning(MODULE_NAME, "create_exam_session",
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

            # --- select & shuffle ---
            selected = random.sample(questions,
                                     min(config.question_count, len(questions)))

            # --- prioritise due-for-review if spaced rep on ---
            if self._feature_enabled("feature_spaced_rep"):
                selected = self._prioritise_due(selected)

            # --- DB record ---
            session_id = self._insert_session_record(config)
            if session_id is None:
                return Result(success=False,
                              error="Failed to create session record",
                              error_code="DB_INSERT_FAILED")

            # --- cache ---
            skey = self._session_key(session_id)
            self._cache.prefetch(skey, selected)

            # --- compute timer ---
            now = datetime.now()
            total_end: Optional[datetime] = None
            per_q_ends: Dict[int, datetime] = {}

            if config.total_time_sec > 0:
                total_end = now + timedelta(seconds=config.total_time_sec)
            elif config.time_per_question > 0:
                # per-question timers are set dynamically when question shown
                pass

            # --- in-memory state ---
            state = _ExamState(
                session_id=session_id,
                config=config,
                questions=selected,
                started_at=now,
                total_timer_end=total_end,
            )
            with self._lock:
                self._active_sessions[session_id] = state

            self._log.info(
                MODULE_NAME, "create_exam_session",
                f"Exam session {session_id} created — {len(selected)} questions",
                {"session_id": session_id,
                 "question_count": len(selected),
                 "strict": config.strict_mode},
            )
            return Result(success=True, data=session_id, warnings=warnings)

        except Exception as exc:
            self._log.error(MODULE_NAME, "create_exam_session",
                            f"Unexpected error: {exc}",
                            {"traceback": traceback.format_exc()})
            return Result(success=False, error=str(exc),
                          error_code="UNEXPECTED_ERROR")

    # ------------------------------------------------------------------

    def get_next_question(self, session_id: int) -> Optional[dict]:
        """
        Return the next question in strict mode, or the current-index
        question for display.

        In strict mode the index always advances forward; in non-strict
        mode the UI may call ``get_question_at`` instead.

        Starts the per-question timer when the question is fetched.

        Args:
            session_id: Active session ID.

        Returns:
            Formatted question dict, or ``None`` when no more remain.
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

            if state.is_completed or state.is_submitted:
                return None

            # --- check total timer ---
            if self._is_total_timer_expired(state):
                self._auto_submit_remaining(state)
                self._finalize_exam(session_id)
                return None

            if state.current_index >= len(state.questions):
                self._log.debug(MODULE_NAME, "get_next_question",
                                "No more questions")
                return None

            question = state.questions[state.current_index]
            qid = question.get("id")

            # --- start per-question timer ---
            now = datetime.now()
            state.question_start_times[qid] = now
            if (state.config.time_per_question > 0
                    and state.config.total_time_sec <= 0):
                state.per_q_timer_ends[qid] = (
                    now + timedelta(seconds=state.config.time_per_question)
                )

            formatted = self._format_question(
                question,
                state.current_index + 1,
                len(state.questions),
                state,
            )

            self._log.debug(
                MODULE_NAME, "get_next_question",
                f"Q {state.current_index + 1}/{len(state.questions)}",
            )
            return formatted

        except Exception as exc:
            self._log.error(MODULE_NAME, "get_next_question",
                            f"Error: {exc}",
                            {"traceback": traceback.format_exc()})
            return None

    # ------------------------------------------------------------------

    def get_question_at(self, session_id: int, index: int) -> Optional[dict]:
        """
        Return a question by zero-based index (non-strict mode only).

        Args:
            session_id: Active session ID.
            index:      Zero-based position.

        Returns:
            Formatted question dict, or ``None``.
        """
        self._log.debug(MODULE_NAME, "get_question_at", "Entered",
                        {"session_id": session_id, "index": index})
        try:
            with self._lock:
                state = self._active_sessions.get(session_id)

            if state is None or state.is_submitted:
                return None

            if state.config.strict_mode:
                self._log.warning(MODULE_NAME, "get_question_at",
                                  "Cannot navigate in strict mode")
                return None

            if index < 0 or index >= len(state.questions):
                return None

            # --- check total timer ---
            if self._is_total_timer_expired(state):
                self._auto_submit_remaining(state)
                self._finalize_exam(session_id)
                return None

            question = state.questions[index]
            qid = question.get("id")

            # Track question start time for this visit
            now = datetime.now()
            if qid not in state.question_start_times:
                state.question_start_times[qid] = now
            if (state.config.time_per_question > 0
                    and state.config.total_time_sec <= 0
                    and qid not in state.per_q_timer_ends):
                state.per_q_timer_ends[qid] = (
                    now + timedelta(seconds=state.config.time_per_question)
                )

            state.current_index = index

            return self._format_question(
                question, index + 1, len(state.questions), state
            )

        except Exception as exc:
            self._log.error(MODULE_NAME, "get_question_at",
                            f"Error: {exc}",
                            {"traceback": traceback.format_exc()})
            return None

    # ------------------------------------------------------------------

    def submit_answer(self, session_id: int, question_id: int,
                      answer: str, time_spent: int = 0,
                      confidence: Optional[int] = None) -> Result:
        """
        Record (but do NOT evaluate) an answer during the exam.

        In strict mode, this also advances to the next question.
        In non-strict mode, the answer is stored and can be changed
        later by calling this function again with a different answer.

        **No feedback is returned** — this is an exam, not practice.

        Args:
            session_id:  Active session ID.
            question_id: Question being answered.
            answer:      User's answer text.
            time_spent:  Seconds spent on this question.
            confidence:  Optional confidence rating 1-5 (I15).

        Returns:
            ``Result`` with navigation info (next index, etc.).

        Side Effects:
            Stores ``_PendingAnswer`` in memory.  Advances index in
            strict mode.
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
            if state.is_submitted:
                return Result(success=False,
                              error="Exam already submitted",
                              error_code="EXAM_SUBMITTED")

            # --- check total timer ---
            if self._is_total_timer_expired(state):
                self._auto_submit_remaining(state)
                self._finalize_exam(session_id)
                return Result(success=False,
                              error="Time expired — exam auto-submitted",
                              error_code="TIME_EXPIRED")

            # --- check per-question timer ---
            if self._is_question_timer_expired(state, question_id):
                # Auto-submit empty for this question, move on
                answer = ""
                self._log.info(MODULE_NAME, "submit_answer",
                               f"Per-question timer expired for q={question_id}")

            # --- strict mode: no changing previous answers ---
            if state.config.strict_mode:
                existing = state.pending_answers.get(question_id)
                if existing and existing.is_submitted:
                    return Result(
                        success=False,
                        error="Cannot change answer in strict mode",
                        error_code="STRICT_MODE_NO_CHANGE",
                    )

            # --- validate confidence ---
            if confidence is not None:
                if not (1 <= confidence <= 5):
                    confidence = None

            # --- calculate time if not provided ---
            if time_spent <= 0:
                start = state.question_start_times.get(question_id)
                if start:
                    time_spent = max(
                        int((datetime.now() - start).total_seconds()), 0
                    )

            # --- determine question order ---
            order = self._get_question_order(state, question_id)

            # --- store pending answer ---
            pa = _PendingAnswer(
                question_id=question_id,
                user_answer=answer,
                time_spent_sec=time_spent,
                confidence_level=confidence,
                question_order=order,
                answered_at=datetime.now(),
                is_submitted=True,
            )
            state.pending_answers[question_id] = pa

            # --- strict mode: auto-advance ---
            if state.config.strict_mode:
                state.current_index += 1

            # --- check if all answered ---
            all_answered = len(state.pending_answers) >= len(state.questions)
            remaining = len(state.questions) - len(state.pending_answers)

            self._log.info(
                MODULE_NAME, "submit_answer",
                f"Answer recorded for q={question_id} "
                f"({remaining} remaining)",
                {"session_id": session_id},
            )

            return Result(success=True, data={
                "answer_recorded": True,
                "current_index": state.current_index,
                "total_questions": len(state.questions),
                "answered_count": len(state.pending_answers),
                "remaining_count": remaining,
                "all_answered": all_answered,
                "is_strict": state.config.strict_mode,
            })

        except Exception as exc:
            self._log.error(MODULE_NAME, "submit_answer",
                            f"Error: {exc}",
                            {"traceback": traceback.format_exc()})
            return Result(success=False, error=str(exc),
                          error_code="UNEXPECTED_ERROR")

    # ------------------------------------------------------------------

    def submit_exam(self, session_id: int) -> Result:
        """
        Finalize the exam: evaluate all answers, calculate scores,
        update question stats and Leitner boxes, persist results.

        This is called when the user clicks "Submit Exam" or when
        the total timer expires.

        Args:
            session_id: Active session ID.

        Returns:
            ``Result(data=ExamResult)`` on success.

        Side Effects:
            Updates ``exam_sessions``, inserts into ``exam_answers``,
            updates question stats and Leitner boxes, updates study
            streaks.
        """
        self._log.debug(MODULE_NAME, "submit_exam", "Entered",
                        {"session_id": session_id})
        try:
            with self._lock:
                state = self._active_sessions.get(session_id)

            if state is None:
                return Result(success=False, error="Session not found",
                              error_code="SESSION_NOT_FOUND")
            if state.is_submitted:
                return Result(success=False,
                              error="Exam already submitted",
                              error_code="ALREADY_SUBMITTED")

            # --- fill skipped questions with empty ---
            self._fill_unanswered(state)

            # --- evaluate all answers ---
            evaluated = self._evaluate_all_answers(state)

            # --- persist answers to DB ---
            self._persist_answers(state, evaluated)

            # --- update question stats + Leitner (all at once) ---
            self._update_all_question_stats(evaluated)

            # --- calculate scores ---
            exam_result = self._calculate_result(state, evaluated)

            # --- persist session result ---
            self._save_session_to_db(state, exam_result)

            # --- update study streak ---
            self._update_study_streak(state)

            # --- mark done ---
            state.is_submitted = True
            state.is_completed = True
            self._cache.invalidate(self._session_key(session_id))

            self._log.info(
                MODULE_NAME, "submit_exam",
                f"Exam {session_id} submitted: "
                f"{exam_result.correct_count}/{exam_result.total_questions} "
                f"({exam_result.score_pct}%)",
            )
            return Result(success=True, data=exam_result)

        except Exception as exc:
            self._log.error(MODULE_NAME, "submit_exam",
                            f"Error: {exc}",
                            {"traceback": traceback.format_exc()})
            return Result(success=False, error=str(exc),
                          error_code="UNEXPECTED_ERROR")

    # ------------------------------------------------------------------

    def get_exam_result(self, session_id: int) -> Optional[ExamResult]:
        """
        Retrieve the result for a completed exam.

        Checks in-memory first; falls back to DB for historical exams.

        Args:
            session_id: Session to retrieve.

        Returns:
            ``ExamResult`` or ``None`` if not found / not yet submitted.
        """
        self._log.debug(MODULE_NAME, "get_exam_result", "Entered",
                        {"session_id": session_id})
        try:
            with self._lock:
                state = self._active_sessions.get(session_id)

            if state is not None and state.is_submitted:
                evaluated = self._evaluate_all_answers(state)
                return self._calculate_result(state, evaluated)

            return self._result_from_db(session_id)

        except Exception as exc:
            self._log.error(MODULE_NAME, "get_exam_result",
                            f"Error: {exc}",
                            {"traceback": traceback.format_exc()})
            return None

    # ------------------------------------------------------------------

    def abandon_exam(self, session_id: int) -> Result:
        """
        Abandon an in-progress exam, saving partial state.

        Args:
            session_id: Session to abandon.

        Returns:
            ``Result`` with count of answers recorded.

        Side Effects:
            Sets status='abandoned' in ``exam_sessions``, invalidates
            cache.
        """
        self._log.debug(MODULE_NAME, "abandon_exam", "Entered",
                        {"session_id": session_id})
        try:
            with self._lock:
                state = self._active_sessions.get(session_id)

            if state is None:
                return Result(success=False, error="Session not found",
                              error_code="SESSION_NOT_FOUND")
            if state.is_submitted:
                return Result(success=False,
                              error="Exam already submitted",
                              error_code="ALREADY_SUBMITTED")

            # Persist whatever answers were given (without evaluation)
            self._persist_pending_only(state)

            # Update session as abandoned
            now = datetime.now().isoformat()
            elapsed = int(
                (datetime.now() - state.started_at).total_seconds()
            )
            self._db.execute(
                "UPDATE exam_sessions SET status = 'abandoned', "
                "completed_at = ?, time_taken_sec = ?, "
                "skipped_count = ? WHERE id = ?",
                (now, elapsed,
                 len(state.questions) - len(state.pending_answers),
                 state.session_id),
            )

            state.is_completed = True
            self._cache.invalidate(self._session_key(session_id))

            self._log.info(
                MODULE_NAME, "abandon_exam",
                f"Exam {session_id} abandoned "
                f"({len(state.pending_answers)}/{len(state.questions)} answered)",
            )
            return Result(success=True, data={
                "answered": len(state.pending_answers),
                "total_questions": len(state.questions),
            })

        except Exception as exc:
            self._log.error(MODULE_NAME, "abandon_exam",
                            f"Error: {exc}",
                            {"traceback": traceback.format_exc()})
            return Result(success=False, error=str(exc),
                          error_code="UNEXPECTED_ERROR")

    # ------------------------------------------------------------------

    def check_time_remaining(self, session_id: int) -> int:
        """
        Return seconds remaining for the exam (total or current question).

        If a total timer is set, returns total remaining.
        If per-question timer is set, returns remaining for the current
        question.
        If no timer, returns 0.

        Args:
            session_id: Active session ID.

        Returns:
            Remaining seconds (0 if expired or no timer).
        """
        self._log.debug(MODULE_NAME, "check_time_remaining", "Entered",
                        {"session_id": session_id})
        try:
            with self._lock:
                state = self._active_sessions.get(session_id)

            if state is None:
                return 0
            if state.is_submitted or state.is_completed:
                return 0

            now = datetime.now()

            # Total timer takes priority
            if state.total_timer_end is not None:
                remaining = max(
                    int((state.total_timer_end - now).total_seconds()), 0
                )
                return remaining

            # Per-question timer
            if state.config.time_per_question > 0:
                idx = state.current_index
                if idx < len(state.questions):
                    qid = state.questions[idx].get("id")
                    end = state.per_q_timer_ends.get(qid)
                    if end:
                        return max(int((end - now).total_seconds()), 0)
                    # Not started yet — full time available
                    return state.config.time_per_question

            return 0

        except Exception as exc:
            self._log.error(MODULE_NAME, "check_time_remaining",
                            f"Error: {exc}")
            return 0

    # ------------------------------------------------------------------

    def get_question_time_remaining(self, session_id: int,
                                    question_id: int) -> int:
        """
        Return seconds remaining for a specific question's timer.

        Args:
            session_id:  Active session ID.
            question_id: Question to check.

        Returns:
            Remaining seconds.
        """
        self._log.debug(MODULE_NAME, "get_question_time_remaining", "Entered")
        try:
            with self._lock:
                state = self._active_sessions.get(session_id)
            if state is None or state.config.time_per_question <= 0:
                return 0
            if state.config.total_time_sec > 0:
                return self.check_time_remaining(session_id)

            end = state.per_q_timer_ends.get(question_id)
            if end is None:
                return state.config.time_per_question
            remaining = max(int((end - datetime.now()).total_seconds()), 0)
            return remaining
        except Exception:
            return 0

    # ------------------------------------------------------------------
    # PUBLIC — Session introspection
    # ------------------------------------------------------------------

    def get_session_progress(self, session_id: int) -> Optional[dict]:
        """
        Return live progress data for an active exam session.

        Returns:
            Dict with current index, answered count, time remaining,
            answer status per question (answered/unanswered).
        """
        self._log.debug(MODULE_NAME, "get_session_progress", "Entered",
                        {"session_id": session_id})
        try:
            with self._lock:
                state = self._active_sessions.get(session_id)
            if state is None:
                return None

            answered_ids = set(state.pending_answers.keys())
            question_status = []
            for i, q in enumerate(state.questions):
                qid = q.get("id")
                question_status.append({
                    "index": i,
                    "question_id": qid,
                    "is_answered": qid in answered_ids,
                })

            elapsed = int(
                (datetime.now() - state.started_at).total_seconds()
            )
            remaining = self.check_time_remaining(session_id)

            return {
                "session_id": session_id,
                "current_index": state.current_index,
                "total_questions": len(state.questions),
                "answered_count": len(state.pending_answers),
                "unanswered_count": len(state.questions) - len(state.pending_answers),
                "elapsed_seconds": elapsed,
                "time_remaining": remaining,
                "is_strict": state.config.strict_mode,
                "is_submitted": state.is_submitted,
                "is_completed": state.is_completed,
                "question_status": question_status,
            }
        except Exception as exc:
            self._log.error(MODULE_NAME, "get_session_progress",
                            f"Error: {exc}")
            return None

    def get_answer_status(self, session_id: int) -> List[dict]:
        """
        Return which questions have been answered (for exam overview
        in non-strict mode).
        """
        self._log.debug(MODULE_NAME, "get_answer_status", "Entered")
        try:
            with self._lock:
                state = self._active_sessions.get(session_id)
            if state is None:
                return []

            status = []
            for i, q in enumerate(state.questions):
                qid = q.get("id")
                pa = state.pending_answers.get(qid)
                status.append({
                    "index": i,
                    "question_id": qid,
                    "is_answered": pa is not None and pa.is_submitted,
                    "user_answer_preview": (
                        pa.user_answer[:50] if pa and pa.user_answer else ""
                    ),
                })
            return status
        except Exception:
            return []

    def has_active_session(self) -> bool:
        """``True`` if at least one active (non-completed) exam exists."""
        with self._lock:
            return any(
                not s.is_completed for s in self._active_sessions.values()
            )

    def get_active_session_ids(self) -> List[int]:
        """Return IDs of all non-completed exam sessions."""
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
        Return the most recent exam session records.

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
                "FROM exam_sessions WHERE mode = 'exam' "
                "ORDER BY started_at DESC LIMIT ?",
                (limit,),
            )
            return [dict(r) for r in rows] if rows else []
        except Exception as exc:
            self._log.error(MODULE_NAME, "get_session_history",
                            f"Error: {exc}")
            return []

    def get_overall_exam_stats(self) -> dict:
        """Aggregate statistics across all completed exam sessions."""
        self._log.debug(MODULE_NAME, "get_overall_exam_stats", "Entered")
        try:
            cnt = self._db.fetch_one(
                "SELECT COUNT(*) AS cnt FROM exam_sessions "
                "WHERE mode = 'exam'", ()
            )
            total_sessions = cnt.get("cnt", 0) if cnt else 0

            completed = self._db.fetch_one(
                "SELECT COUNT(*) AS cnt FROM exam_sessions "
                "WHERE mode = 'exam' AND status = 'completed'", ()
            )
            completed_count = completed.get("cnt", 0) if completed else 0

            avg = self._db.fetch_one(
                "SELECT AVG(score) AS avg_s FROM exam_sessions "
                "WHERE mode = 'exam' AND status = 'completed'", ()
            )
            avg_score = round(
                float(avg.get("avg_s", 0) or 0), 2
            ) if avg else 0.0

            best = self._db.fetch_one(
                "SELECT MAX(score) AS mx FROM exam_sessions "
                "WHERE mode = 'exam' AND status = 'completed'", ()
            )
            best_score = round(
                float(best.get("mx", 0) or 0), 2
            ) if best else 0.0

            totals = self._db.fetch_one(
                "SELECT SUM(correct_count) AS tc, SUM(wrong_count) AS tw, "
                "SUM(skipped_count) AS ts, SUM(time_taken_sec) AS tt "
                "FROM exam_sessions WHERE mode = 'exam'", ()
            )
            tc = int(totals.get("tc", 0) or 0) if totals else 0
            tw = int(totals.get("tw", 0) or 0) if totals else 0
            ts = int(totals.get("ts", 0) or 0) if totals else 0
            tt = int(totals.get("tt", 0) or 0) if totals else 0

            return {
                "total_sessions": total_sessions,
                "completed_sessions": completed_count,
                "avg_score_pct": avg_score,
                "best_score_pct": best_score,
                "total_correct": tc,
                "total_wrong": tw,
                "total_skipped": ts,
                "total_time_sec": tt,
                "overall_accuracy": round(
                    (tc / (tc + tw) * 100) if (tc + tw) > 0 else 0.0, 2
                ),
            }
        except Exception as exc:
            self._log.error(MODULE_NAME, "get_overall_exam_stats",
                            f"Error: {exc}")
            return {
                "total_sessions": 0, "completed_sessions": 0,
                "avg_score_pct": 0.0, "best_score_pct": 0.0,
                "total_correct": 0, "total_wrong": 0,
                "total_skipped": 0, "total_time_sec": 0,
                "overall_accuracy": 0.0,
            }

    # ==================================================================
    # PRIVATE — Validation
    # ==================================================================

    def _validate_config(self, cfg: ExamConfig) -> Result:
        """Validate all fields of an ``ExamConfig``."""
        self._log.debug(MODULE_NAME, "_validate_config", "Entered")

        if cfg.question_count <= 0:
            return Result(success=False,
                          error="Question count must be > 0",
                          error_code="INVALID_QUESTION_COUNT")

        if cfg.time_per_question < 0:
            return Result(success=False,
                          error="Per-question timer must be >= 0",
                          error_code="INVALID_TIMER")

        if cfg.total_time_sec < 0:
            return Result(success=False,
                          error="Total time must be >= 0",
                          error_code="INVALID_TOTAL_TIMER")

        if cfg.time_per_question == 0 and cfg.total_time_sec == 0:
            # Both zero means untimed exam — allowed but warn
            pass

        valid_diffs = ("all", "easy", "medium", "hard")
        if cfg.difficulty_filter not in valid_diffs:
            return Result(success=False,
                          error=f"Invalid difficulty filter "
                                f"'{cfg.difficulty_filter}'",
                          error_code="INVALID_DIFFICULTY")

        return Result(success=True)

    def _apply_settings_overrides(self, cfg: ExamConfig) -> ExamConfig:
        """Apply global settings defaults to exam config."""
        self._log.debug(MODULE_NAME, "_apply_settings_overrides", "Entered")
        try:
            strict_val = self._settings.get_setting("exam_strict_mode")
            if strict_val is not None:
                cfg.strict_mode = str(strict_val).lower() in (
                    "true", "1", "yes"
                )
            cfg.confidence_enabled = self._feature_enabled(
                "feature_confidence"
            )
        except Exception as exc:
            self._log.warning(MODULE_NAME, "_apply_settings_overrides",
                              f"Settings read error: {exc}")
        return cfg

    # ==================================================================
    # PRIVATE — Question fetching
    # ==================================================================

    def _fetch_matching_questions(self, cfg: ExamConfig) -> List[dict]:
        """Query question_manager for questions matching *cfg* filters."""
        self._log.debug(MODULE_NAME, "_fetch_matching_questions", "Entered")

        difficulties = (
            [cfg.difficulty_filter]
            if cfg.difficulty_filter != "all" else None
        )
        types = (
            [cfg.type_filter] if cfg.type_filter != "all" else None
        )

        qs = self._qm.get_questions(
            topic_ids=cfg.topic_ids or None,
            subtopic_ids=cfg.subtopic_ids or None,
            types=types,
            difficulties=difficulties,
            include_archived=False,
        )
        return qs if qs else []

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

        random.shuffle(due)
        random.shuffle(not_due)
        return due + not_due

    # ==================================================================
    # PRIVATE — Timer checks
    # ==================================================================

    def _is_total_timer_expired(self, state: _ExamState) -> bool:
        """Return ``True`` if the total exam timer has expired."""
        if state.total_timer_end is None:
            return False
        return datetime.now() >= state.total_timer_end

    def _is_question_timer_expired(self, state: _ExamState,
                                   question_id: int) -> bool:
        """Return ``True`` if the per-question timer has expired."""
        end = state.per_q_timer_ends.get(question_id)
        if end is None:
            return False
        return datetime.now() >= end

    # ==================================================================
    # PRIVATE — Auto-submit helpers
    # ==================================================================

    def _auto_submit_remaining(self, state: _ExamState) -> None:
        """Submit empty answers for all unanswered questions (timer expired)."""
        self._log.info(MODULE_NAME, "_auto_submit_remaining",
                       "Auto-submitting remaining questions")
        for i, q in enumerate(state.questions):
            qid = q.get("id")
            if qid not in state.pending_answers:
                state.pending_answers[qid] = _PendingAnswer(
                    question_id=qid,
                    user_answer="",
                    time_spent_sec=0,
                    confidence_level=None,
                    question_order=i + 1,
                    answered_at=datetime.now(),
                    is_submitted=True,
                )

    def _fill_unanswered(self, state: _ExamState) -> None:
        """Ensure every question has a pending answer (empty if skipped)."""
        for i, q in enumerate(state.questions):
            qid = q.get("id")
            if qid not in state.pending_answers:
                state.pending_answers[qid] = _PendingAnswer(
                    question_id=qid,
                    user_answer="",
                    time_spent_sec=0,
                    confidence_level=None,
                    question_order=i + 1,
                    answered_at=datetime.now(),
                    is_submitted=True,
                )

    def _finalize_exam(self, session_id: int) -> None:
        """Shortcut: evaluate + persist + mark done after auto-submit."""
        self._log.debug(MODULE_NAME, "_finalize_exam", "Entered")
        try:
            with self._lock:
                state = self._active_sessions.get(session_id)
            if state is None or state.is_submitted:
                return

            evaluated = self._evaluate_all_answers(state)
            self._persist_answers(state, evaluated)
            self._update_all_question_stats(evaluated)
            exam_result = self._calculate_result(state, evaluated)
            self._save_session_to_db(state, exam_result)
            self._update_study_streak(state)

            state.is_submitted = True
            state.is_completed = True
            self._cache.invalidate(self._session_key(session_id))

            self._log.info(
                MODULE_NAME, "_finalize_exam",
                f"Exam {session_id} auto-finalized: {exam_result.score_pct}%",
            )
        except Exception as exc:
            self._log.error(MODULE_NAME, "_finalize_exam", f"Error: {exc}")

    # ==================================================================
    # PRIVATE — Answer evaluation
    # ==================================================================

    def _evaluate_all_answers(
        self, state: _ExamState
    ) -> List[dict]:
        """
        Evaluate every pending answer against the correct answer.

        Returns a list of dicts with full evaluation details per question.
        """
        self._log.debug(MODULE_NAME, "_evaluate_all_answers", "Entered")
        evaluated: List[dict] = []

        for i, q in enumerate(state.questions):
            qid = q.get("id")
            pa = state.pending_answers.get(qid)
            user_answer = pa.user_answer if pa else ""
            time_spent = pa.time_spent_sec if pa else 0
            confidence = pa.confidence_level if pa else None
            order = pa.question_order if pa else (i + 1)

            # Check answer via question_manager
            check = self._qm.check_answer(qid, user_answer)
            is_correct = False
            correct_answer = q.get("correct_answer", "")
            explanation = q.get("explanation", "")

            if check.success and check.data:
                is_correct = check.data.get("is_correct", False)
                correct_answer = check.data.get("correct_answer", correct_answer)
                explanation = check.data.get("explanation", explanation)

            # Determine if skipped (empty answer)
            is_skipped = not user_answer.strip()

            subtopic_id = q.get("subtopic_id", 0)
            names = self._subtopic_topic_names(subtopic_id)

            evaluated.append({
                "question_id": qid,
                "question_text": q.get("question_text", ""),
                "question_type": q.get("question_type", ""),
                "difficulty": q.get("difficulty", "medium"),
                "subtopic_id": subtopic_id,
                "subtopic_name": names.get("subtopic_name", ""),
                "topic_name": names.get("topic_name", ""),
                "options": q.get("options", "[]"),
                "user_answer": user_answer,
                "correct_answer": correct_answer,
                "explanation": explanation,
                "is_correct": is_correct,
                "is_skipped": is_skipped,
                "time_spent_sec": time_spent,
                "confidence_level": confidence,
                "question_order": order,
            })

        return evaluated

    # ==================================================================
    # PRIVATE — Persistence
    # ==================================================================

    def _persist_answers(self, state: _ExamState,
                         evaluated: List[dict]) -> None:
        """INSERT all evaluated answers into ``exam_answers``."""
        self._log.debug(MODULE_NAME, "_persist_answers", "Entered",
                        {"count": len(evaluated)})
        try:
            for ev in evaluated:
                self._db.execute(
                    "INSERT INTO exam_answers "
                    "(session_id, question_id, user_answer, is_correct, "
                    "time_spent_sec, confidence_level, question_order) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (state.session_id,
                     ev["question_id"],
                     ev["user_answer"],
                     1 if ev["is_correct"] else 0,
                     ev["time_spent_sec"],
                     ev["confidence_level"],
                     ev["question_order"]),
                )
        except Exception as exc:
            self._log.error(MODULE_NAME, "_persist_answers",
                            f"Error: {exc}")

    def _persist_pending_only(self, state: _ExamState) -> None:
        """Persist pending answers without evaluation (for abandon)."""
        self._log.debug(MODULE_NAME, "_persist_pending_only", "Entered")
        try:
            for qid, pa in state.pending_answers.items():
                self._db.execute(
                    "INSERT INTO exam_answers "
                    "(session_id, question_id, user_answer, is_correct, "
                    "time_spent_sec, confidence_level, question_order) "
                    "VALUES (?, ?, ?, 0, ?, ?, ?)",
                    (state.session_id, pa.question_id, pa.user_answer,
                     pa.time_spent_sec, pa.confidence_level,
                     pa.question_order),
                )
        except Exception as exc:
            self._log.error(MODULE_NAME, "_persist_pending_only",
                            f"Error: {exc}")

    def _update_all_question_stats(self, evaluated: List[dict]) -> None:
        """Update stats + Leitner for every evaluated question."""
        self._log.debug(MODULE_NAME, "_update_all_question_stats", "Entered")
        spaced = self._feature_enabled("feature_spaced_rep")
        for ev in evaluated:
            qid = ev["question_id"]
            correct = ev["is_correct"]
            try:
                self._qm.update_question_stats(qid, correct)
                if spaced:
                    self._qm.update_leitner_box(qid, correct)
            except Exception as exc:
                self._log.error(
                    MODULE_NAME, "_update_all_question_stats",
                    f"Failed for q={qid}: {exc}",
                )

    def _insert_session_record(self, cfg: ExamConfig) -> Optional[int]:
        """INSERT a new row into ``exam_sessions``; return its id."""
        self._log.debug(MODULE_NAME, "_insert_session_record", "Entered")
        try:
            now = datetime.now().isoformat()
            tid_json = json.dumps(cfg.topic_ids)
            sid_json = json.dumps(cfg.subtopic_ids)

            result = self._db.execute(
                "INSERT INTO exam_sessions "
                "(mode, topic_ids, subtopic_ids, total_questions, "
                "time_per_question, total_time_sec, difficulty_filter, "
                "type_filter, score, correct_count, wrong_count, "
                "skipped_count, started_at, status) "
                "VALUES ('exam', ?, ?, ?, ?, ?, ?, ?, 0, 0, 0, 0, ?, "
                "'in_progress')",
                (tid_json, sid_json, cfg.question_count,
                 cfg.time_per_question if cfg.time_per_question > 0 else None,
                 cfg.total_time_sec if cfg.total_time_sec > 0 else None,
                 cfg.difficulty_filter, cfg.type_filter, now),
            )
            if result.success and result.data:
                return result.data.lastrowid
            return None
        except Exception as exc:
            self._log.error(MODULE_NAME, "_insert_session_record",
                            f"Error: {exc}")
            return None

    def _save_session_to_db(self, state: _ExamState,
                            result: ExamResult) -> None:
        """UPDATE the session row with final results."""
        self._log.debug(MODULE_NAME, "_save_session_to_db", "Entered")
        try:
            now = datetime.now().isoformat()
            self._db.execute(
                "UPDATE exam_sessions SET score = ?, correct_count = ?, "
                "wrong_count = ?, skipped_count = ?, time_taken_sec = ?, "
                "completed_at = ?, status = 'completed' WHERE id = ?",
                (result.score_pct, result.correct_count,
                 result.wrong_count, result.skipped_count,
                 result.total_time_sec, now, state.session_id),
            )
        except Exception as exc:
            self._log.error(MODULE_NAME, "_save_session_to_db",
                            f"Error: {exc}")

    # ==================================================================
    # PRIVATE — Result building
    # ==================================================================

    def _calculate_result(self, state: _ExamState,
                          evaluated: List[dict]) -> ExamResult:
        """Build a complete ``ExamResult`` from evaluated answers."""
        total = len(state.questions)
        correct = sum(1 for e in evaluated if e["is_correct"])
        skipped = sum(1 for e in evaluated if e["is_skipped"])
        wrong = total - correct - skipped
        score = round((correct / total * 100) if total > 0 else 0.0, 2)
        total_time = int(
            (datetime.now() - state.started_at).total_seconds()
        )
        answered = total - skipped
        avg_time = round(total_time / answered, 1) if answered > 0 else 0.0

        topic_bd = self._build_topic_breakdown(evaluated)
        subtopic_bd = self._build_subtopic_breakdown(evaluated)
        diff_bd = self._build_difficulty_breakdown(evaluated)
        type_bd = self._build_type_breakdown(evaluated)
        weak = self._identify_weak_subtopics(subtopic_bd)

        all_answers = [
            {
                "question_id": e["question_id"],
                "question_text": e["question_text"],
                "question_type": e["question_type"],
                "difficulty": e["difficulty"],
                "subtopic_name": e["subtopic_name"],
                "topic_name": e["topic_name"],
                "options": e["options"],
                "user_answer": e["user_answer"],
                "correct_answer": e["correct_answer"],
                "explanation": e["explanation"],
                "is_correct": e["is_correct"],
                "is_skipped": e["is_skipped"],
                "time_spent_sec": e["time_spent_sec"],
            }
            for e in evaluated
        ]

        wrong_list = [a for a in all_answers if not a["is_correct"]]

        conf = self._build_confidence_analysis(evaluated)

        time_list = [
            {
                "question_order": e["question_order"],
                "question_id": e["question_id"],
                "time_spent_sec": e["time_spent_sec"],
                "is_correct": e["is_correct"],
                "difficulty": e["difficulty"],
            }
            for e in evaluated
        ]

        return ExamResult(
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
            all_answers=all_answers,
            wrong_answers=wrong_list,
            confidence_analysis=conf,
            time_per_question_list=time_list,
            passed=score >= self._PASS_THRESHOLD,
        )

    def _result_from_db(self, session_id: int) -> Optional[ExamResult]:
        """Reconstruct ``ExamResult`` from persisted DB records."""
        self._log.debug(MODULE_NAME, "_result_from_db", "Entered")
        try:
            session = self._db.fetch_one(
                "SELECT * FROM exam_sessions "
                "WHERE id = ? AND mode = 'exam'",
                (session_id,),
            )
            if not session:
                return None

            answers = self._db.fetch_all(
                "SELECT ea.*, q.question_text, q.question_type, "
                "q.difficulty, q.correct_answer, q.explanation, "
                "q.options, q.subtopic_id "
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
            answered = correct + wrong
            avg_time = round(
                total_time / answered, 1
            ) if answered > 0 else 0.0

            evaluated: List[dict] = []
            for a in (answers or []):
                sid = int(a.get("subtopic_id", 0) or 0)
                names = self._subtopic_topic_names(sid)
                user_ans = a.get("user_answer", "")
                evaluated.append({
                    "question_id": int(a.get("question_id", 0)),
                    "question_text": a.get("question_text", ""),
                    "question_type": a.get("question_type", ""),
                    "difficulty": a.get("difficulty", "medium"),
                    "subtopic_id": sid,
                    "subtopic_name": names.get("subtopic_name", ""),
                    "topic_name": names.get("topic_name", ""),
                    "options": a.get("options", "[]"),
                    "user_answer": user_ans,
                    "correct_answer": a.get("correct_answer", ""),
                    "explanation": a.get("explanation", ""),
                    "is_correct": bool(a.get("is_correct", 0)),
                    "is_skipped": not user_ans.strip(),
                    "time_spent_sec": int(a.get("time_spent_sec", 0) or 0),
                    "confidence_level": a.get("confidence_level"),
                    "question_order": int(a.get("question_order", 0)),
                })

            topic_bd = self._build_topic_breakdown(evaluated)
            subtopic_bd = self._build_subtopic_breakdown(evaluated)
            diff_bd = self._build_difficulty_breakdown(evaluated)
            type_bd = self._build_type_breakdown(evaluated)
            weak = self._identify_weak_subtopics(subtopic_bd)

            all_answers = [
                {
                    "question_id": e["question_id"],
                    "question_text": e["question_text"],
                    "question_type": e["question_type"],
                    "difficulty": e["difficulty"],
                    "subtopic_name": e["subtopic_name"],
                    "topic_name": e["topic_name"],
                    "options": e["options"],
                    "user_answer": e["user_answer"],
                    "correct_answer": e["correct_answer"],
                    "explanation": e["explanation"],
                    "is_correct": e["is_correct"],
                    "is_skipped": e["is_skipped"],
                    "time_spent_sec": e["time_spent_sec"],
                }
                for e in evaluated
            ]
            wrong_list = [a for a in all_answers if not a["is_correct"]]
            conf = self._build_confidence_analysis(evaluated)
            time_list = [
                {
                    "question_order": e["question_order"],
                    "question_id": e["question_id"],
                    "time_spent_sec": e["time_spent_sec"],
                    "is_correct": e["is_correct"],
                    "difficulty": e["difficulty"],
                }
                for e in evaluated
            ]

            return ExamResult(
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
                all_answers=all_answers,
                wrong_answers=wrong_list,
                confidence_analysis=conf,
                time_per_question_list=time_list,
                passed=score >= self._PASS_THRESHOLD,
            )
        except Exception as exc:
            self._log.error(MODULE_NAME, "_result_from_db",
                            f"Error: {exc}",
                            {"traceback": traceback.format_exc()})
            return None

    # ==================================================================
    # PRIVATE — Breakdown builders
    # ==================================================================

    def _build_topic_breakdown(
        self, evaluated: List[dict]
    ) -> Dict[str, Dict[str, Any]]:
        """Per-topic correct / total / accuracy breakdown."""
        bd: Dict[str, Dict[str, Any]] = {}
        for e in evaluated:
            tname = e.get("topic_name", "Unknown")
            if tname not in bd:
                bd[tname] = {"correct": 0, "total": 0, "accuracy": 0.0,
                             "avg_time": 0.0, "total_time": 0}
            bd[tname]["total"] += 1
            bd[tname]["total_time"] += e.get("time_spent_sec", 0)
            if e["is_correct"]:
                bd[tname]["correct"] += 1
        for data in bd.values():
            t = data["total"]
            data["accuracy"] = round(
                (data["correct"] / t * 100) if t > 0 else 0.0, 1
            )
            data["avg_time"] = round(
                data["total_time"] / t if t > 0 else 0.0, 1
            )
        return bd

    def _build_subtopic_breakdown(
        self, evaluated: List[dict]
    ) -> Dict[str, Dict[str, Any]]:
        """Per-subtopic correct / total / accuracy breakdown."""
        bd: Dict[str, Dict[str, Any]] = {}
        for e in evaluated:
            sname = e.get("subtopic_name", "Unknown")
            sid = e.get("subtopic_id", 0)
            key = f"{sname} (id:{sid})"
            if key not in bd:
                bd[key] = {
                    "subtopic_id": sid,
                    "subtopic_name": sname,
                    "topic_name": e.get("topic_name", "Unknown"),
                    "correct": 0, "total": 0, "accuracy": 0.0,
                }
            bd[key]["total"] += 1
            if e["is_correct"]:
                bd[key]["correct"] += 1
        for data in bd.values():
            t = data["total"]
            data["accuracy"] = round(
                (data["correct"] / t * 100) if t > 0 else 0.0, 1
            )
        return bd

    def _build_difficulty_breakdown(
        self, evaluated: List[dict]
    ) -> Dict[str, Dict[str, Any]]:
        """Per-difficulty correct / total / accuracy breakdown."""
        bd: Dict[str, Dict[str, Any]] = {}
        for e in evaluated:
            d = e.get("difficulty", "medium")
            if d not in bd:
                bd[d] = {"correct": 0, "total": 0, "accuracy": 0.0,
                         "avg_time": 0.0, "total_time": 0}
            bd[d]["total"] += 1
            bd[d]["total_time"] += e.get("time_spent_sec", 0)
            if e["is_correct"]:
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
        self, evaluated: List[dict]
    ) -> Dict[str, Dict[str, Any]]:
        """Per-question-type correct / total / accuracy breakdown."""
        bd: Dict[str, Dict[str, Any]] = {}
        for e in evaluated:
            qt = e.get("question_type", "unknown")
            if qt not in bd:
                bd[qt] = {"correct": 0, "total": 0, "accuracy": 0.0}
            bd[qt]["total"] += 1
            if e["is_correct"]:
                bd[qt]["correct"] += 1
        for data in bd.values():
            t = data["total"]
            data["accuracy"] = round(
                (data["correct"] / t * 100) if t > 0 else 0.0, 1
            )
        return bd

    def _build_confidence_analysis(
        self, evaluated: List[dict]
    ) -> Dict[str, int]:
        """
        Analyse confidence vs accuracy (I15).

        Categories:
        - overconfident:  high confidence (4-5) + wrong
        - underconfident: low confidence (1-2) + correct
        - calibrated:     confidence matches outcome
        - unrated:        no confidence provided
        """
        analysis = {
            "overconfident": 0,
            "underconfident": 0,
            "calibrated": 0,
            "unrated": 0,
        }
        for e in evaluated:
            conf = e.get("confidence_level")
            if conf is None:
                analysis["unrated"] += 1
                continue
            if conf >= 4 and not e["is_correct"]:
                analysis["overconfident"] += 1
            elif conf <= 2 and e["is_correct"]:
                analysis["underconfident"] += 1
            else:
                analysis["calibrated"] += 1
        return analysis

    def _identify_weak_subtopics(
        self, subtopic_bd: Dict[str, Dict[str, Any]]
    ) -> List[dict]:
        """Subtopics with accuracy < 50%."""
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
    # PRIVATE — Study streak
    # ==================================================================

    def _update_study_streak(self, state: _ExamState) -> None:
        """Add / update today's row in ``study_streaks``."""
        self._log.debug(MODULE_NAME, "_update_study_streak", "Entered")
        try:
            today = datetime.now().strftime("%Y-%m-%d")
            answered = len(state.pending_answers)
            dur_min = max(
                int((datetime.now() - state.started_at).total_seconds() / 60),
                1,
            )

            existing = self._db.fetch_one(
                "SELECT * FROM study_streaks WHERE date = ?", (today,)
            )
            if existing:
                modes = json.loads(existing.get("modes_used", "[]"))
                if "exam" not in modes:
                    modes.append("exam")
                self._db.execute(
                    "UPDATE study_streaks SET "
                    "total_minutes = total_minutes + ?, "
                    "modes_used = ?, "
                    "questions_answered = questions_answered + ? "
                    "WHERE date = ?",
                    (dur_min, json.dumps(modes), answered, today),
                )
            else:
                self._db.execute(
                    "INSERT INTO study_streaks "
                    "(date, total_minutes, modes_used, questions_answered, "
                    "content_read) VALUES (?, ?, ?, ?, 0)",
                    (today, dur_min, json.dumps(["exam"]), answered),
                )
        except Exception as exc:
            self._log.error(MODULE_NAME, "_update_study_streak",
                            f"Error: {exc}")

    # ==================================================================
    # PRIVATE — Formatting
    # ==================================================================

    def _format_question(self, question: dict, q_num: int,
                         total: int, state: _ExamState) -> dict:
        """
        Transform a raw question dict into the display-ready format
        for the exam UI.  Hints are **never** included.
        """
        sid = question.get("subtopic_id")
        names = self._subtopic_topic_names(sid) if sid else {}
        qid = question.get("id")

        # Check if already answered (non-strict review)
        pa = state.pending_answers.get(qid)
        previous_answer = pa.user_answer if pa and pa.is_submitted else None

        # Time remaining for this question
        time_rem = 0
        if state.config.total_time_sec > 0 and state.total_timer_end:
            time_rem = max(
                int((state.total_timer_end - datetime.now()).total_seconds()),
                0,
            )
        elif state.config.time_per_question > 0:
            end = state.per_q_timer_ends.get(qid)
            if end:
                time_rem = max(
                    int((end - datetime.now()).total_seconds()), 0
                )
            else:
                time_rem = state.config.time_per_question

        return {
            "question_id": qid,
            "question_text": question.get("question_text", ""),
            "question_type": question.get("question_type", "mcq"),
            "options": question.get("options", "[]"),
            "difficulty": question.get("difficulty", "medium"),
            "subtopic_name": names.get("subtopic_name", ""),
            "topic_name": names.get("topic_name", ""),
            "question_number": q_num,
            "total_questions": total,
            "time_remaining": time_rem,
            "is_strict": state.config.strict_mode,
            "confidence_enabled": state.config.confidence_enabled,
            "previous_answer": previous_answer,
            "is_answered": pa is not None and pa.is_submitted,
            # Exam mode: hints NEVER shown
            "hint_available": False,
            "show_hints": False,
        }

    # ==================================================================
    # PRIVATE — Utility
    # ==================================================================

    def _get_question_order(self, state: _ExamState,
                            question_id: int) -> int:
        """Determine the 1-based display order for a question."""
        for i, q in enumerate(state.questions):
            if q.get("id") == question_id:
                return i + 1
        return state.current_index + 1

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

    @staticmethod
    def _session_key(session_id: int) -> str:
        """Generate the question_cache key for an exam session."""
        return f"exam_{session_id}"

    def _feature_enabled(self, key: str) -> bool:
        """Check whether a boolean feature flag is enabled."""
        val = self._settings.get_setting(key)
        if val is None:
            return False
        return str(val).lower() in ("true", "1", "yes")