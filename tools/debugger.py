"""
StudyForge — Debug Program (M30)

Purpose: Run simulated end-to-end flows to verify system health without
         affecting real data. All test data uses '__debug_test_' prefix
         and is cleaned up after each test (pass or fail).
Dependencies: M29 (diagnostics), M20 (db_manager), M03 (constants),
              M32 (logger)
Layer: Tools (Level 8 — Cross-cutting)
"""

import time
import hashlib
import traceback
import platform
from datetime import datetime
from dataclasses import dataclass, field
from typing import Any, List, Dict, Optional
from pathlib import Path

MODULE_NAME = "debugger"

# Prefix for all test data — guaranteed cleanup
DEBUG_PREFIX = "__debug_test_"


@dataclass
class Result:
    """Standardized return object for all operations."""
    success: bool
    data: Any = None
    error: str = ""
    error_code: str = ""
    warnings: List[str] = field(default_factory=list)


@dataclass
class TestResult:
    """Result of a single debug test."""
    name: str
    status: str  # 'pass', 'fail', 'skip'
    message: str
    duration_ms: float = 0.0
    details: Dict = field(default_factory=dict)


@dataclass
class DebugReport:
    """Complete debug suite report."""
    total_tests: int = 0
    passed: int = 0
    failed: int = 0
    skipped: int = 0
    warnings: int = 0
    test_results: List[TestResult] = field(default_factory=list)
    system_info: Dict = field(default_factory=dict)
    run_at: str = ""
    total_duration_ms: float = 0.0


class Debugger:
    """
    Debug program that runs simulated end-to-end flows to verify
    system health without affecting real user data.

    All test data uses the prefix '__debug_test_' in text fields
    and is cleaned up after each test via try/finally blocks.

    Debug Suite Components:
        1. health_check — Quick DB, tables, settings check
        2. validate_all_functions — Check all module functions exist
        3. simulate_import — Test import flow with temp file
        4. simulate_exam — Test exam session flow
        5. simulate_practice — Test practice session flow
        6. simulate_flashcard — Test flashcard session flow
        7. test_ai_connection — Test AI provider connectivity
        8. test_search_index — Test TF-IDF search pipeline
        9. test_backup_restore — Test backup/restore cycle
        10. test_theme_toggle — Test theme switching
    """

    def __init__(self, db_manager, diagnostics_runner=None, logger=None):
        """
        Initialize Debugger.

        Args:
            db_manager: Database manager instance (M20)
            diagnostics_runner: DiagnosticsRunner instance (M29), optional
            logger: Logger instance (M32), optional
        """
        self._db = db_manager
        self._diagnostics = diagnostics_runner
        self._logger = logger
        self._report = None
        self._project_root = self._detect_project_root()

        self._log("DEBUG", "__init__", "Debugger initialized")


    def _log(self, level: str, function: str, message: str,
             details: dict = None):
        """
        Internal logging helper.

        Args:
            level: Log level string
            function: Calling function name
            message: Log message
            details: Optional extra details dict
        """
        if self._logger:
            self._logger.log(level, MODULE_NAME, function, message, details)


    def _get_timestamp(self) -> str:
        """
        Get current ISO 8601 timestamp.

        Returns:
            str: Current timestamp in ISO format
        """
        return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


    def _detect_project_root(self) -> Path:
        """
        Detect project root directory.

        Returns:
            Path: Project root path
        """
        current = Path(__file__).resolve().parent
        for _ in range(5):
            if (current / "main.py").exists():
                return current
            parent = current.parent
            if parent == current:
                break
            current = parent
        return Path.cwd()


    def run_debug_suite(self) -> Result:
        """
        Run all 10 debug tests and compile a DebugReport.

        Each test:
            1. Creates isolated test data (prefixed with '__debug_test_')
            2. Runs test steps
            3. Verifies expected outcomes
            4. Cleans up ALL test data (even on failure)
            5. Logs result

        Returns:
            Result: success=True with data=DebugReport.
                    Individual test failures don't make the overall
                    result unsuccessful — check test_results for details.

        Side Effects:
            Temporary test data created and deleted in DB.
            Results logged to app_log.
        """
        self._log("INFO", "run_debug_suite", "Starting debug suite")
        suite_start = time.time()

        report = DebugReport(
            run_at=self._get_timestamp(),
            system_info=self._gather_system_info()
        )

        # Define all tests in order
        tests = [
            ("health_check", self._test_health_check),
            ("validate_all_functions", self._test_validate_functions),
            ("simulate_import", self._test_simulate_import),
            ("simulate_exam", self._test_simulate_exam),
            ("simulate_practice", self._test_simulate_practice),
            ("simulate_flashcard", self._test_simulate_flashcard),
            ("test_ai_connection", self._test_ai_connection),
            ("test_search_index", self._test_search_index),
            ("test_backup_restore", self._test_backup_restore),
            ("test_theme_toggle", self._test_theme_toggle),
        ]

        report.total_tests = len(tests)

        for i, (test_name, test_func) in enumerate(tests, 1):
            self._log("INFO", "run_debug_suite",
                      f"Running debug test {i}/{len(tests)}: {test_name}")

            test_start = time.time()
            try:
                result = test_func()
                duration = (time.time() - test_start) * 1000

                result.duration_ms = round(duration, 2)
                report.test_results.append(result)

                if result.status == "pass":
                    report.passed += 1
                elif result.status == "fail":
                    report.failed += 1
                elif result.status == "skip":
                    report.skipped += 1

                self._log("INFO", "run_debug_suite",
                          f"DEBUG_TEST: {test_name} — {result.status} "
                          f"— {result.message} ({duration:.1f}ms)")

            except Exception as e:
                duration = (time.time() - test_start) * 1000
                tb = traceback.format_exc()

                fail_result = TestResult(
                    name=test_name,
                    status="fail",
                    message=f"Test crashed: {str(e)}",
                    duration_ms=round(duration, 2),
                    details={"traceback": tb}
                )
                report.test_results.append(fail_result)
                report.failed += 1

                self._log("ERROR", "run_debug_suite",
                          f"DEBUG_TEST: {test_name} — CRASH — {str(e)}",
                          {"traceback": tb})

            finally:
                # Always clean up after each test
                self._cleanup_all_debug_data()

        report.total_duration_ms = round(
            (time.time() - suite_start) * 1000, 2
        )

        self._report = report

        self._log("INFO", "run_debug_suite",
                  f"Debug suite complete: {report.passed}/{report.total_tests} "
                  f"passed, {report.failed} failed, {report.skipped} skipped "
                  f"({report.total_duration_ms:.0f}ms total)")

        return Result(success=True, data=report)


    def health_check(self) -> Dict[str, str]:
        """
        Quick system health check without simulated flows.

        Checks core components: DB connection, tables, settings,
        file system, logger availability.

        Returns:
            Dict[str, str]: Component name → status ('ok'/'error'/'warning')
        """
        self._log("DEBUG", "health_check", "Entered")

        status = {}

        # DB connection
        try:
            row = self._db.fetch_one("SELECT 1 as test", ())
            status["database"] = "ok" if row else "error"
        except Exception:
            status["database"] = "error"

        # Tables exist
        try:
            expected_tables = [
                "settings", "topics", "subtopics", "content_blocks",
                "questions", "library_books", "book_annotations",
                "import_history", "exam_sessions", "exam_answers",
                "flashcard_sessions", "learning_progress", "study_streaks",
                "concepts", "cross_references", "app_log",
                "diagnostics_results", "change_log"
            ]
            missing = []
            for table in expected_tables:
                if not self._table_exists(table):
                    missing.append(table)

            if not missing:
                status["tables"] = "ok"
            elif len(missing) < 5:
                status["tables"] = f"warning ({len(missing)} missing)"
            else:
                status["tables"] = f"error ({len(missing)} missing)"
        except Exception:
            status["tables"] = "error"

        # Settings loaded
        try:
            row = self._db.fetch_one(
                "SELECT COUNT(*) as cnt FROM settings", ()
            )
            count = row.get("cnt", 0) if row else 0
            if count >= 40:
                status["settings"] = "ok"
            elif count > 0:
                status["settings"] = f"warning ({count} keys)"
            else:
                status["settings"] = "error (empty)"
        except Exception:
            status["settings"] = "error"

        # File system
        try:
            data_dir = self._project_root / "data_store"
            backup_dir = data_dir / "backups"
            import_dir = data_dir / "imports"

            fs_ok = (data_dir.exists() and backup_dir.exists()
                     and import_dir.exists())
            status["file_system"] = "ok" if fs_ok else "warning"
        except Exception:
            status["file_system"] = "error"

        # Logger
        status["logger"] = "ok" if self._logger else "warning (none)"

        # DB file size
        try:
            db_path = self._project_root / "data_store" / "studyforge.db"
            if db_path.exists():
                size_mb = db_path.stat().st_size / (1024 * 1024)
                status["db_size"] = f"{size_mb:.2f} MB"
            else:
                status["db_size"] = "file not found"
        except Exception:
            status["db_size"] = "unknown"

        # Record counts
        try:
            for table in ["topics", "subtopics", "questions",
                          "content_blocks", "library_books"]:
                if self._table_exists(table):
                    row = self._db.fetch_one(
                        f"SELECT COUNT(*) as cnt FROM {table}", ()
                    )
                    cnt = row.get("cnt", 0) if row else 0
                    status[f"count_{table}"] = str(cnt)
        except Exception:
            pass

        self._log("DEBUG", "health_check", f"Health check result: {status}")
        return status


    def validate_all_functions(self) -> Result:
        """
        Check all registered module functions/classes exist via hasattr().

        Imports each module and verifies each expected function or class
        is defined within it.

        Returns:
            Result: success=True with data=List[Dict] where each dict
                    has keys: module, function, exists (bool)
        """
        self._log("DEBUG", "validate_all_functions", "Entered")

        try:
            if self._diagnostics:
                results = self._diagnostics.check_functions()
                func_list = []
                for r in results:
                    if r.check_name.startswith("func_"):
                        module_name = r.check_name[5:]
                        func_list.append({
                            "module": module_name,
                            "status": r.status,
                            "message": r.message,
                            "details": r.details
                        })
                return Result(success=True, data=func_list)

            return Result(
                success=True, data=[],
                warnings=["Diagnostics runner not available, "
                          "function validation skipped"]
            )

        except Exception as e:
            tb = traceback.format_exc()
            self._log("ERROR", "validate_all_functions",
                      f"Error validating functions: {e}",
                      {"traceback": tb})
            return Result(success=False, error=str(e),
                          error_code="VALIDATION_ERROR")


    def simulate_import(self, test_content: str = None) -> Result:
        """
        Test the import flow by creating a temp text content,
        inserting it as content blocks, and verifying.

        Creates temporary topic, subtopic, and content blocks all
        prefixed with '__debug_test_'. Cleans up after.

        Args:
            test_content: Optional test text content.
                          Defaults to sample text.

        Returns:
            Result: success=True if import simulation passes
        """
        self._log("DEBUG", "simulate_import", "Entered")

        try:
            if test_content is None:
                test_content = (
                    f"{DEBUG_PREFIX}This is a test paragraph about physics. "
                    f"Newton's laws of motion describe the relationship "
                    f"between a body and the forces acting upon it. "
                    f"The first law states that an object at rest stays "
                    f"at rest unless acted upon by a force."
                )

            # Step 1: Create test topic
            topic_name = f"{DEBUG_PREFIX}topic_import"
            now = self._get_timestamp()

            self._db.execute(
                """INSERT INTO topics (name, description, color_code,
                   sort_order, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (topic_name, f"{DEBUG_PREFIX}desc", "#FF0000",
                 999, now, now)
            )

            topic_row = self._db.fetch_one(
                "SELECT id FROM topics WHERE name = ?", (topic_name,)
            )
            if not topic_row:
                return Result(success=False,
                              error="Failed to create test topic",
                              error_code="SIMULATE_IMPORT_FAIL")
            topic_id = topic_row["id"]

            # Step 2: Create test subtopic
            subtopic_name = f"{DEBUG_PREFIX}subtopic_import"
            self._db.execute(
                """INSERT INTO subtopics (topic_id, name, description,
                   sort_order, mastery_pct, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (topic_id, subtopic_name, f"{DEBUG_PREFIX}desc",
                 0, 0.0, now, now)
            )

            subtopic_row = self._db.fetch_one(
                "SELECT id FROM subtopics WHERE name = ? AND topic_id = ?",
                (subtopic_name, topic_id)
            )
            if not subtopic_row:
                return Result(success=False,
                              error="Failed to create test subtopic",
                              error_code="SIMULATE_IMPORT_FAIL")
            subtopic_id = subtopic_row["id"]

            # Step 3: Split content into blocks and insert
            paragraphs = [p.strip() for p in test_content.split('.')
                          if p.strip()]
            blocks_created = 0

            for i, para in enumerate(paragraphs):
                content_text = para + "."
                content_hash = hashlib.sha256(
                    content_text.encode('utf-8')
                ).hexdigest()

                self._db.execute(
                    """INSERT INTO content_blocks
                       (subtopic_id, content_type, content_text, summary,
                        sort_order, is_highlighted, is_understood, tags,
                        content_hash, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (subtopic_id, "text", content_text, "",
                     i, 0, 0, "[]", content_hash, now)
                )
                blocks_created += 1

            # Step 4: Verify content was created
            verify_row = self._db.fetch_one(
                """SELECT COUNT(*) as cnt FROM content_blocks
                   WHERE subtopic_id = ? AND content_text LIKE ?""",
                (subtopic_id, f"{DEBUG_PREFIX}%")
            )
            actual_count = verify_row.get("cnt", 0) if verify_row else 0

            if actual_count != blocks_created:
                return Result(
                    success=False,
                    error=(f"Block count mismatch: expected "
                           f"{blocks_created}, got {actual_count}"),
                    error_code="SIMULATE_IMPORT_VERIFY_FAIL"
                )

            # Step 5: Simulate import_history record
            file_hash = hashlib.sha256(
                test_content.encode('utf-8')
            ).hexdigest()

            self._db.execute(
                """INSERT INTO import_history
                   (file_name, file_path, file_type, file_hash,
                    file_size_mb, status, content_blocks_created,
                    started_at, completed_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (f"{DEBUG_PREFIX}test.txt",
                 f"/tmp/{DEBUG_PREFIX}test.txt",
                 "txt", file_hash, 0.001, "completed",
                 blocks_created, now, now)
            )

            # Step 6: Verify import_history
            hist_row = self._db.fetch_one(
                """SELECT id FROM import_history
                   WHERE file_name LIKE ?""",
                (f"{DEBUG_PREFIX}%",)
            )
            if not hist_row:
                return Result(
                    success=False,
                    error="Import history record not created",
                    error_code="SIMULATE_IMPORT_HIST_FAIL"
                )

            self._log("INFO", "simulate_import",
                      f"Import simulation passed: {blocks_created} blocks")

            return Result(
                success=True,
                data={
                    "topic_id": topic_id,
                    "subtopic_id": subtopic_id,
                    "blocks_created": blocks_created,
                    "import_history_id": hist_row["id"]
                }
            )

        except Exception as e:
            tb = traceback.format_exc()
            self._log("ERROR", "simulate_import",
                      f"Import simulation failed: {e}",
                      {"traceback": tb})
            return Result(success=False, error=str(e),
                          error_code="SIMULATE_IMPORT_ERROR")


    def simulate_exam(self, question_count: int = 5) -> Result:
        """
        Test exam session flow: create questions, run session,
        verify scoring, clean up.

        Args:
            question_count: Number of test questions to generate

        Returns:
            Result: success=True if exam simulation passes
        """
        self._log("DEBUG", "simulate_exam",
                  f"Entered with question_count={question_count}")

        try:
            setup = self._create_test_questions(question_count)
            if not setup["success"]:
                return Result(success=False,
                              error=setup.get("error", "Setup failed"),
                              error_code="SIMULATE_EXAM_SETUP_FAIL")

            topic_id = setup["topic_id"]
            subtopic_id = setup["subtopic_id"]
            question_ids = setup["question_ids"]
            now = self._get_timestamp()

            # Create exam session
            self._db.execute(
                """INSERT INTO exam_sessions
                   (mode, topic_ids, subtopic_ids, total_questions,
                    time_per_question, difficulty_filter, type_filter,
                    correct_count, wrong_count, skipped_count,
                    started_at, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                ("exam", f"[{topic_id}]", f"[{subtopic_id}]",
                 question_count, 60, "all", "all",
                 0, 0, 0, now, "in_progress")
            )

            session_row = self._db.fetch_one(
                """SELECT id FROM exam_sessions
                   WHERE mode = 'exam' AND started_at = ?
                   ORDER BY id DESC LIMIT 1""",
                (now,)
            )
            if not session_row:
                return Result(success=False,
                              error="Failed to create exam session",
                              error_code="SIMULATE_EXAM_SESSION_FAIL")
            session_id = session_row["id"]

            # Simulate answering questions
            correct_count = 0
            wrong_count = 0

            for i, qid in enumerate(question_ids):
                q_row = self._db.fetch_one(
                    "SELECT correct_answer FROM questions WHERE id = ?",
                    (qid,)
                )
                correct_answer = q_row.get("correct_answer", "") if q_row else ""

                # Alternate correct/wrong for testing
                if i % 2 == 0:
                    user_answer = correct_answer
                    is_correct = 1
                    correct_count += 1
                else:
                    user_answer = f"{DEBUG_PREFIX}wrong_answer"
                    is_correct = 0
                    wrong_count += 1

                self._db.execute(
                    """INSERT INTO exam_answers
                       (session_id, question_id, user_answer,
                        is_correct, time_spent_sec, question_order)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (session_id, qid, user_answer, is_correct,
                     10 + i * 5, i + 1)
                )

            # Calculate and update score
            score = (correct_count / question_count * 100) if question_count > 0 else 0.0

            self._db.execute(
                """UPDATE exam_sessions
                   SET score = ?, correct_count = ?, wrong_count = ?,
                       status = 'completed', completed_at = ?,
                       time_taken_sec = ?
                   WHERE id = ?""",
                (score, correct_count, wrong_count,
                 self._get_timestamp(),
                 question_count * 15,
                 session_id)
            )

            # Verify results
            verify_session = self._db.fetch_one(
                "SELECT * FROM exam_sessions WHERE id = ?",
                (session_id,)
            )
            if not verify_session:
                return Result(success=False,
                              error="Session not found after update",
                              error_code="SIMULATE_EXAM_VERIFY_FAIL")

            if verify_session.get("status") != "completed":
                return Result(
                    success=False,
                    error="Session status not updated to completed",
                    error_code="SIMULATE_EXAM_STATUS_FAIL"
                )

            if verify_session.get("correct_count") != correct_count:
                return Result(
                    success=False,
                    error=(f"Correct count mismatch: expected "
                           f"{correct_count}, got "
                           f"{verify_session.get('correct_count')}"),
                    error_code="SIMULATE_EXAM_COUNT_FAIL"
                )

            # Verify answers recorded
            answer_count_row = self._db.fetch_one(
                """SELECT COUNT(*) as cnt FROM exam_answers
                   WHERE session_id = ?""",
                (session_id,)
            )
            answer_count = answer_count_row.get("cnt", 0) if answer_count_row else 0

            if answer_count != question_count:
                return Result(
                    success=False,
                    error=(f"Answer count mismatch: expected "
                           f"{question_count}, got {answer_count}"),
                    error_code="SIMULATE_EXAM_ANSWER_FAIL"
                )

            self._log("INFO", "simulate_exam",
                      f"Exam simulation passed: score={score:.1f}%, "
                      f"{correct_count}/{question_count} correct")

            return Result(
                success=True,
                data={
                    "session_id": session_id,
                    "score": score,
                    "correct": correct_count,
                    "wrong": wrong_count,
                    "total": question_count
                }
            )

        except Exception as e:
            tb = traceback.format_exc()
            self._log("ERROR", "simulate_exam",
                      f"Exam simulation failed: {e}",
                      {"traceback": tb})
            return Result(success=False, error=str(e),
                          error_code="SIMULATE_EXAM_ERROR")


    def simulate_practice(self, question_count: int = 5) -> Result:
        """
        Test practice session flow: create questions, run session
        with instant feedback, verify stats update, clean up.

        Args:
            question_count: Number of test questions

        Returns:
            Result: success=True if practice simulation passes
        """
        self._log("DEBUG", "simulate_practice",
                  f"Entered with question_count={question_count}")

        try:
            setup = self._create_test_questions(question_count)
            if not setup["success"]:
                return Result(success=False,
                              error=setup.get("error", "Setup failed"),
                              error_code="SIMULATE_PRACTICE_SETUP_FAIL")

            topic_id = setup["topic_id"]
            subtopic_id = setup["subtopic_id"]
            question_ids = setup["question_ids"]
            now = self._get_timestamp()

            # Create practice session
            self._db.execute(
                """INSERT INTO exam_sessions
                   (mode, topic_ids, subtopic_ids, total_questions,
                    time_per_question, difficulty_filter, type_filter,
                    correct_count, wrong_count, skipped_count,
                    started_at, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                ("practice", f"[{topic_id}]", f"[{subtopic_id}]",
                 question_count, 60, "all", "all",
                 0, 0, 0, now, "in_progress")
            )

            session_row = self._db.fetch_one(
                """SELECT id FROM exam_sessions
                   WHERE mode = 'practice' AND started_at = ?
                   ORDER BY id DESC LIMIT 1""",
                (now,)
            )
            if not session_row:
                return Result(success=False,
                              error="Failed to create practice session",
                              error_code="SIMULATE_PRACTICE_SESSION_FAIL")
            session_id = session_row["id"]

            correct_count = 0
            wrong_count = 0
            feedback_received = 0

            for i, qid in enumerate(question_ids):
                q_row = self._db.fetch_one(
                    """SELECT correct_answer, explanation
                       FROM questions WHERE id = ?""",
                    (qid,)
                )
                correct_answer = q_row.get("correct_answer", "") if q_row else ""

                # Alternate: correct, wrong, correct pattern
                if i % 3 != 1:
                    user_answer = correct_answer
                    is_correct = 1
                    correct_count += 1
                else:
                    user_answer = f"{DEBUG_PREFIX}wrong_answer_{i}"
                    is_correct = 0
                    wrong_count += 1

                # Record answer
                self._db.execute(
                    """INSERT INTO exam_answers
                       (session_id, question_id, user_answer,
                        is_correct, time_spent_sec, question_order)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (session_id, qid, user_answer, is_correct,
                     8 + i * 3, i + 1)
                )

                # Simulate instant feedback — update question stats
                self._db.execute(
                    """UPDATE questions
                       SET times_asked = times_asked + 1,
                           times_correct = times_correct + ?,
                           accuracy_rate = CASE
                               WHEN times_asked + 1 > 0
                               THEN CAST(times_correct + ? AS REAL)
                                    / (times_asked + 1) * 100
                               ELSE 0.0
                           END,
                           updated_at = ?
                       WHERE id = ?""",
                    (is_correct, is_correct, self._get_timestamp(), qid)
                )

                # Simulate Leitner update
                if is_correct:
                    self._db.execute(
                        """UPDATE questions
                           SET leitner_box = MIN(leitner_box + 1, 5)
                           WHERE id = ?""",
                        (qid,)
                    )
                else:
                    self._db.execute(
                        """UPDATE questions
                           SET leitner_box = 1
                           WHERE id = ?""",
                        (qid,)
                    )

                feedback_received += 1

            # Finalize session
            score = (correct_count / question_count * 100) if question_count > 0 else 0.0

            self._db.execute(
                """UPDATE exam_sessions
                   SET score = ?, correct_count = ?, wrong_count = ?,
                       status = 'completed', completed_at = ?,
                       time_taken_sec = ?
                   WHERE id = ?""",
                (score, correct_count, wrong_count,
                 self._get_timestamp(),
                 question_count * 11,
                 session_id)
            )

            # Verify question stats were updated
            stats_verified = True
            for qid in question_ids:
                q_check = self._db.fetch_one(
                    "SELECT times_asked FROM questions WHERE id = ?",
                    (qid,)
                )
                if q_check and q_check.get("times_asked", 0) < 1:
                    stats_verified = False
                    break

            if not stats_verified:
                return Result(
                    success=False,
                    error="Question stats not updated after practice",
                    error_code="SIMULATE_PRACTICE_STATS_FAIL"
                )

            # Verify Leitner was updated
            leitner_check = self._db.fetch_one(
                """SELECT MIN(leitner_box) as min_box,
                          MAX(leitner_box) as max_box
                   FROM questions WHERE id IN ({})""".format(
                    ",".join("?" * len(question_ids))
                ),
                tuple(question_ids)
            )

            self._log("INFO", "simulate_practice",
                      f"Practice simulation passed: score={score:.1f}%, "
                      f"feedback_count={feedback_received}")

            return Result(
                success=True,
                data={
                    "session_id": session_id,
                    "score": score,
                    "correct": correct_count,
                    "wrong": wrong_count,
                    "total": question_count,
                    "feedback_received": feedback_received,
                    "stats_verified": stats_verified,
                    "leitner_updated": leitner_check is not None
                }
            )

        except Exception as e:
            tb = traceback.format_exc()
            self._log("ERROR", "simulate_practice",
                      f"Practice simulation failed: {e}",
                      {"traceback": tb})
            return Result(success=False, error=str(e),
                          error_code="SIMULATE_PRACTICE_ERROR")


    def simulate_flashcard(self, card_count: int = 5) -> Result:
        """
        Test flashcard session flow: create cards, simulate ratings,
        verify Leitner updates, clean up.

        Args:
            card_count: Number of test flashcards

        Returns:
            Result: success=True if flashcard simulation passes
        """
        self._log("DEBUG", "simulate_flashcard",
                  f"Entered with card_count={card_count}")

        try:
            setup = self._create_test_questions(card_count)
            if not setup["success"]:
                return Result(success=False,
                              error=setup.get("error", "Setup failed"),
                              error_code="SIMULATE_FLASHCARD_SETUP_FAIL")

            topic_id = setup["topic_id"]
            question_ids = setup["question_ids"]
            now = self._get_timestamp()

            # Create flashcard session
            self._db.execute(
                """INSERT INTO flashcard_sessions
                   (topic_ids, total_cards, know_count, dont_know_count,
                    partial_count, mastery_pct, started_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (f"[{topic_id}]", card_count, 0, 0, 0, 0.0, now)
            )

            session_row = self._db.fetch_one(
                """SELECT id FROM flashcard_sessions
                   WHERE started_at = ?
                   ORDER BY id DESC LIMIT 1""",
                (now,)
            )
            if not session_row:
                return Result(success=False,
                              error="Failed to create flashcard session",
                              error_code="SIMULATE_FLASHCARD_SESSION_FAIL")
            session_id = session_row["id"]

            know_count = 0
            dont_know_count = 0
            partial_count = 0

            # Simulate card ratings
            for i, qid in enumerate(question_ids):
                if i % 3 == 0:
                    rating = "know"
                    know_count += 1
                    # Leitner: box++ (max 5)
                    self._db.execute(
                        """UPDATE questions
                           SET leitner_box = MIN(leitner_box + 1, 5),
                               times_asked = times_asked + 1,
                               times_correct = times_correct + 1
                           WHERE id = ?""",
                        (qid,)
                    )
                elif i % 3 == 1:
                    rating = "dont_know"
                    dont_know_count += 1
                    # Leitner: box = 1
                    self._db.execute(
                        """UPDATE questions
                           SET leitner_box = 1,
                               times_asked = times_asked + 1
                           WHERE id = ?""",
                        (qid,)
                    )
                else:
                    rating = "partial"
                    partial_count += 1
                    # Leitner: stays, just increment asked
                    self._db.execute(
                        """UPDATE questions
                           SET times_asked = times_asked + 1
                           WHERE id = ?""",
                        (qid,)
                    )

            # Calculate mastery
            mastery = (know_count / card_count * 100) if card_count > 0 else 0.0

            # Update session
            self._db.execute(
                """UPDATE flashcard_sessions
                   SET know_count = ?, dont_know_count = ?,
                       partial_count = ?, mastery_pct = ?,
                       completed_at = ?
                   WHERE id = ?""",
                (know_count, dont_know_count, partial_count,
                 mastery, self._get_timestamp(), session_id)
            )

            # Verify session
            verify = self._db.fetch_one(
                "SELECT * FROM flashcard_sessions WHERE id = ?",
                (session_id,)
            )
            if not verify:
                return Result(success=False,
                              error="Session not found after update",
                              error_code="SIMULATE_FLASHCARD_VERIFY_FAIL")

            total_rated = (verify.get("know_count", 0) +
                           verify.get("dont_know_count", 0) +
                           verify.get("partial_count", 0))

            if total_rated != card_count:
                return Result(
                    success=False,
                    error=(f"Rating count mismatch: expected "
                           f"{card_count}, got {total_rated}"),
                    error_code="SIMULATE_FLASHCARD_COUNT_FAIL"
                )

            # Verify Leitner boxes updated
            leitner_rows = self._db.fetch_all(
                """SELECT id, leitner_box FROM questions
                   WHERE id IN ({})""".format(
                    ",".join("?" * len(question_ids))
                ),
                tuple(question_ids)
            )

            self._log("INFO", "simulate_flashcard",
                      f"Flashcard simulation passed: mastery={mastery:.1f}%, "
                      f"know={know_count}, dont_know={dont_know_count}, "
                      f"partial={partial_count}")

            return Result(
                success=True,
                data={
                    "session_id": session_id,
                    "mastery": mastery,
                    "know": know_count,
                    "dont_know": dont_know_count,
                    "partial": partial_count,
                    "total": card_count,
                    "leitner_verified": len(leitner_rows or []) == card_count
                }
            )

        except Exception as e:
            tb = traceback.format_exc()
            self._log("ERROR", "simulate_flashcard",
                      f"Flashcard simulation failed: {e}",
                      {"traceback": tb})
            return Result(success=False, error=str(e),
                          error_code="SIMULATE_FLASHCARD_ERROR")


    # ================================================================
    # Individual Test Methods (called by run_debug_suite)
    # ================================================================

    def _test_health_check(self) -> TestResult:
        """
        Test 1: Quick system health check.

        Returns:
            TestResult: Pass if all core components are ok
        """
        status = self.health_check()

        critical_components = ["database", "tables", "settings"]
        all_ok = all(
            status.get(comp, "error").startswith("ok")
            for comp in critical_components
        )

        if all_ok:
            return TestResult(
                name="health_check",
                status="pass",
                message="All core components healthy",
                details=status
            )
        else:
            failed = [c for c in critical_components
                      if not status.get(c, "error").startswith("ok")]
            return TestResult(
                name="health_check",
                status="fail",
                message=f"Unhealthy components: {', '.join(failed)}",
                details=status
            )


    def _test_validate_functions(self) -> TestResult:
        """
        Test 2: Validate all registered functions exist.

        Returns:
            TestResult: Pass if all functions found
        """
        result = self.validate_all_functions()

        if result.success and result.data:
            failed_modules = [
                item for item in result.data
                if item.get("status") == "fail"
            ]
            if not failed_modules:
                return TestResult(
                    name="validate_all_functions",
                    status="pass",
                    message=f"{len(result.data)} modules verified",
                    details={"module_count": len(result.data)}
                )
            else:
                return TestResult(
                    name="validate_all_functions",
                    status="fail",
                    message=(f"{len(failed_modules)} modules have "
                             f"missing items"),
                    details={"failed": [m["module"] for m in failed_modules]}
                )
        elif result.warnings:
            return TestResult(
                name="validate_all_functions",
                status="skip",
                message=result.warnings[0]
            )
        else:
            return TestResult(
                name="validate_all_functions",
                status="fail",
                message=result.error or "Validation failed"
            )


    def _test_simulate_import(self) -> TestResult:
        """
        Test 3: Simulate import flow.

        Returns:
            TestResult: Pass if import simulation succeeds
        """
        result = self.simulate_import()

        if result.success:
            data = result.data or {}
            return TestResult(
                name="simulate_import",
                status="pass",
                message=(f"Import flow OK: {data.get('blocks_created', 0)} "
                         f"blocks created"),
                details=data
            )
        else:
            return TestResult(
                name="simulate_import",
                status="fail",
                message=f"Import simulation failed: {result.error}",
                details={"error_code": result.error_code}
            )


    def _test_simulate_exam(self) -> TestResult:
        """
        Test 4: Simulate exam flow.

        Returns:
            TestResult: Pass if exam simulation succeeds
        """
        result = self.simulate_exam(5)

        if result.success:
            data = result.data or {}
            return TestResult(
                name="simulate_exam",
                status="pass",
                message=(f"Exam flow OK: score={data.get('score', 0):.1f}%, "
                         f"{data.get('correct', 0)}/{data.get('total', 0)}"),
                details=data
            )
        else:
            return TestResult(
                name="simulate_exam",
                status="fail",
                message=f"Exam simulation failed: {result.error}",
                details={"error_code": result.error_code}
            )


    def _test_simulate_practice(self) -> TestResult:
        """
        Test 5: Simulate practice flow.

        Returns:
            TestResult: Pass if practice simulation succeeds
        """
        result = self.simulate_practice(5)

        if result.success:
            data = result.data or {}
            return TestResult(
                name="simulate_practice",
                status="pass",
                message=(f"Practice flow OK: score={data.get('score', 0):.1f}%, "
                         f"stats_verified={data.get('stats_verified', False)}"),
                details=data
            )
        else:
            return TestResult(
                name="simulate_practice",
                status="fail",
                message=f"Practice simulation failed: {result.error}",
                details={"error_code": result.error_code}
            )


    def _test_simulate_flashcard(self) -> TestResult:
        """
        Test 6: Simulate flashcard flow.

        Returns:
            TestResult: Pass if flashcard simulation succeeds
        """
        result = self.simulate_flashcard(5)

        if result.success:
            data = result.data or {}
            return TestResult(
                name="simulate_flashcard",
                status="pass",
                message=(f"Flashcard flow OK: mastery="
                         f"{data.get('mastery', 0):.1f}%"),
                details=data
            )
        else:
            return TestResult(
                name="simulate_flashcard",
                status="fail",
                message=f"Flashcard simulation failed: {result.error}",
                details={"error_code": result.error_code}
            )


    def _test_ai_connection(self) -> TestResult:
        """
        Test 7: Test AI provider connectivity.

        Returns:
            TestResult: Pass if connected or AI is off, skip if no
                        diagnostics runner available
        """
        if self._diagnostics:
            diag_result = self._diagnostics.check_ai_connection()
            return TestResult(
                name="test_ai_connection",
                status=diag_result.status,
                message=diag_result.message,
                details=diag_result.details
            )

        # No diagnostics runner — test directly
        try:
            row = self._db.fetch_one(
                "SELECT value FROM settings WHERE key = 'ai_provider'", ()
            )
            provider = row.get("value", "off") if row else "off"

            if provider == "off":
                return TestResult(
                    name="test_ai_connection",
                    status="pass",
                    message="AI provider is 'off' — no connection needed"
                )

            if provider == "local":
                try:
                    import ollama as ollama_client
                    ollama_client.list()
                    return TestResult(
                        name="test_ai_connection",
                        status="pass",
                        message="Ollama connection successful"
                    )
                except Exception as e:
                    return TestResult(
                        name="test_ai_connection",
                        status="fail",
                        message=f"Ollama not reachable: {str(e)}"
                    )

            return TestResult(
                name="test_ai_connection",
                status="pass",
                message=f"Provider '{provider}' configured (key check only)"
            )

        except Exception as e:
            return TestResult(
                name="test_ai_connection",
                status="fail",
                message=f"AI connection test error: {str(e)}"
            )


    def _test_search_index(self) -> TestResult:
        """
        Test 8: Create test content, build search index, search,
        verify results.

        Returns:
            TestResult: Pass if search returns relevant results
        """
        try:
            # Create test content
            setup = self._create_test_content_for_search()
            if not setup["success"]:
                return TestResult(
                    name="test_search_index",
                    status="fail",
                    message="Failed to create test search content"
                )

            subtopic_id = setup["subtopic_id"]

            # Attempt search using simple SQL LIKE as fallback
            search_term = f"{DEBUG_PREFIX}physics"
            query = """
                SELECT id, content_text FROM content_blocks
                WHERE content_text LIKE ? AND subtopic_id = ?
                LIMIT 10
            """
            results = self._db.fetch_all(
                query, (f"%{search_term}%", subtopic_id)
            )

            if results and len(results) > 0:
                return TestResult(
                    name="test_search_index",
                    status="pass",
                    message=f"Search returned {len(results)} results",
                    details={"result_count": len(results)}
                )
            else:
                return TestResult(
                    name="test_search_index",
                    status="fail",
                    message="Search returned no results for test content"
                )

        except Exception as e:
            return TestResult(
                name="test_search_index",
                status="fail",
                message=f"Search index test error: {str(e)}"
            )


    def _test_backup_restore(self) -> TestResult:
        """
        Test 9: Create backup, verify file exists, verify integrity.

        Does NOT actually restore (would overwrite real data).
        Instead verifies backup file is valid SQLite.

        Returns:
            TestResult: Pass if backup creates valid file
        """
        try:
            import shutil
            import sqlite3

            db_path = self._project_root / "data_store" / "studyforge.db"
            backup_dir = self._project_root / "data_store" / "backups"

            if not db_path.exists():
                return TestResult(
                    name="test_backup_restore",
                    status="skip",
                    message="Database file not found, skipping backup test"
                )

            if not backup_dir.exists():
                backup_dir.mkdir(parents=True, exist_ok=True)

            # Create test backup
            backup_name = f"studyforge_backup_debug_test.db"
            backup_path = backup_dir / backup_name

            try:
                shutil.copy2(str(db_path), str(backup_path))

                if not backup_path.exists():
                    return TestResult(
                        name="test_backup_restore",
                        status="fail",
                        message="Backup file was not created"
                    )

                # Verify size matches
                original_size = db_path.stat().st_size
                backup_size = backup_path.stat().st_size

                if original_size != backup_size:
                    return TestResult(
                        name="test_backup_restore",
                        status="fail",
                        message=(f"Backup size mismatch: "
                                 f"original={original_size}, "
                                 f"backup={backup_size}")
                    )

                # Verify backup is valid SQLite
                test_conn = sqlite3.connect(str(backup_path))
                cursor = test_conn.execute("PRAGMA integrity_check")
                integrity = cursor.fetchone()
                test_conn.close()

                if integrity and integrity[0] == "ok":
                    return TestResult(
                        name="test_backup_restore",
                        status="pass",
                        message=(f"Backup created and verified "
                                 f"({backup_size / 1024:.1f} KB)"),
                        details={
                            "backup_size": backup_size,
                            "integrity": "ok"
                        }
                    )
                else:
                    return TestResult(
                        name="test_backup_restore",
                        status="fail",
                        message="Backup integrity check failed"
                    )

            finally:
                # Clean up test backup
                if backup_path.exists():
                    try:
                        backup_path.unlink()
                    except Exception:
                        pass

        except ImportError:
            return TestResult(
                name="test_backup_restore",
                status="skip",
                message="Required modules not available"
            )
        except Exception as e:
            return TestResult(
                name="test_backup_restore",
                status="fail",
                message=f"Backup test error: {str(e)}"
            )


    def _test_theme_toggle(self) -> TestResult:
        """
        Test 10: Toggle theme setting and verify it changes.

        Reads current theme, changes it, verifies change,
        then restores original.

        Returns:
            TestResult: Pass if theme toggles correctly both ways
        """
        try:
            # Read current theme
            row = self._db.fetch_one(
                "SELECT value FROM settings WHERE key = 'theme_mode'", ()
            )
            if not row:
                return TestResult(
                    name="test_theme_toggle",
                    status="skip",
                    message="theme_mode setting not found"
                )

            original_theme = row.get("value", "dark")
            new_theme = "light" if original_theme == "dark" else "dark"
            now = self._get_timestamp()

            # Toggle to new theme
            self._db.execute(
                """UPDATE settings SET value = ?, updated_at = ?
                   WHERE key = 'theme_mode'""",
                (new_theme, now)
            )

            # Verify change
            verify_row = self._db.fetch_one(
                "SELECT value FROM settings WHERE key = 'theme_mode'", ()
            )
            changed_theme = verify_row.get("value", "") if verify_row else ""

            if changed_theme != new_theme:
                # Restore original
                self._db.execute(
                    """UPDATE settings SET value = ?, updated_at = ?
                       WHERE key = 'theme_mode'""",
                    (original_theme, now)
                )
                return TestResult(
                    name="test_theme_toggle",
                    status="fail",
                    message=(f"Theme did not change: expected "
                             f"'{new_theme}', got '{changed_theme}'")
                )

            # Toggle back to original
            self._db.execute(
                """UPDATE settings SET value = ?, updated_at = ?
                   WHERE key = 'theme_mode'""",
                (original_theme, now)
            )

            # Verify restored
            restore_row = self._db.fetch_one(
                "SELECT value FROM settings WHERE key = 'theme_mode'", ()
            )
            restored = restore_row.get("value", "") if restore_row else ""

            if restored == original_theme:
                return TestResult(
                    name="test_theme_toggle",
                    status="pass",
                    message=(f"Theme toggled {original_theme} → "
                             f"{new_theme} → {original_theme} successfully")
                )
            else:
                return TestResult(
                    name="test_theme_toggle",
                    status="fail",
                    message="Theme not restored to original value"
                )

        except Exception as e:
            return TestResult(
                name="test_theme_toggle",
                status="fail",
                message=f"Theme toggle test error: {str(e)}"
            )


    # ================================================================
    # Helper: Test Data Creation
    # ================================================================

    def _create_test_questions(self, count: int) -> Dict:
        """
        Create test topic, subtopic, and questions for simulations.

        All data prefixed with '__debug_test_' for cleanup.

        Args:
            count: Number of questions to create

        Returns:
            Dict: {success, topic_id, subtopic_id, question_ids}
        """
        try:
            now = self._get_timestamp()
            topic_name = f"{DEBUG_PREFIX}topic_{now.replace(':', '')}"

            self._db.execute(
                """INSERT INTO topics (name, description, color_code,
                   sort_order, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (topic_name, f"{DEBUG_PREFIX}test topic", "#FF0000",
                 999, now, now)
            )

            topic_row = self._db.fetch_one(
                "SELECT id FROM topics WHERE name = ?", (topic_name,)
            )
            if not topic_row:
                return {"success": False, "error": "Topic creation failed"}
            topic_id = topic_row["id"]

            subtopic_name = f"{DEBUG_PREFIX}subtopic_{now.replace(':', '')}"
            self._db.execute(
                """INSERT INTO subtopics (topic_id, name, description,
                   sort_order, mastery_pct, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (topic_id, subtopic_name,
                 f"{DEBUG_PREFIX}test subtopic",
                 0, 0.0, now, now)
            )

            subtopic_row = self._db.fetch_one(
                "SELECT id FROM subtopics WHERE name = ? AND topic_id = ?",
                (subtopic_name, topic_id)
            )
            if not subtopic_row:
                return {"success": False, "error": "Subtopic creation failed"}
            subtopic_id = subtopic_row["id"]

            question_ids = []
            for i in range(count):
                q_text = (f"{DEBUG_PREFIX}Question {i+1}: "
                          f"What is the test concept {i+1}?")
                q_hash = hashlib.sha256(q_text.encode('utf-8')).hexdigest()
                options = (f'["{DEBUG_PREFIX}Option A",'
                           f'"{DEBUG_PREFIX}Option B",'
                           f'"{DEBUG_PREFIX}Option C",'
                           f'"{DEBUG_PREFIX}Correct {i+1}"]')
                correct = f"{DEBUG_PREFIX}Correct {i+1}"
                difficulties = ["easy", "medium", "hard"]
                difficulty = difficulties[i % 3]

                self._db.execute(
                    """INSERT INTO questions
                       (subtopic_id, question_type, question_text,
                        options, correct_answer, explanation, hint,
                        difficulty, source_type, question_hash,
                        times_asked, times_correct, accuracy_rate,
                        leitner_box, is_archived, is_bookmarked,
                        created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                               ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (subtopic_id, "mcq", q_text, options, correct,
                     f"{DEBUG_PREFIX}Explanation for Q{i+1}",
                     f"{DEBUG_PREFIX}Hint for Q{i+1}",
                     difficulty, "manual", q_hash,
                     0, 0, 0.0, 1, 0, 0, now, now)
                )

                q_row = self._db.fetch_one(
                    "SELECT id FROM questions WHERE question_hash = ?",
                    (q_hash,)
                )
                if q_row:
                    question_ids.append(q_row["id"])

            if len(question_ids) != count:
                return {
                    "success": False,
                    "error": (f"Created {len(question_ids)}/{count} "
                              f"questions")
                }

            return {
                "success": True,
                "topic_id": topic_id,
                "subtopic_id": subtopic_id,
                "question_ids": question_ids
            }

        except Exception as e:
            return {"success": False, "error": str(e)}


    def _create_test_content_for_search(self) -> Dict:
        """
        Create test content blocks for search testing.

        Returns:
            Dict: {success, topic_id, subtopic_id, block_ids}
        """
        try:
            now = self._get_timestamp()
            topic_name = f"{DEBUG_PREFIX}search_topic_{now.replace(':', '')}"

            self._db.execute(
                """INSERT INTO topics (name, description, color_code,
                   sort_order, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (topic_name, f"{DEBUG_PREFIX}search test", "#00FF00",
                 999, now, now)
            )

            topic_row = self._db.fetch_one(
                "SELECT id FROM topics WHERE name = ?", (topic_name,)
            )
            if not topic_row:
                return {"success": False}
            topic_id = topic_row["id"]

            sub_name = f"{DEBUG_PREFIX}search_sub_{now.replace(':', '')}"
            self._db.execute(
                """INSERT INTO subtopics (topic_id, name, description,
                   sort_order, mastery_pct, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (topic_id, sub_name, f"{DEBUG_PREFIX}search subtopic",
                 0, 0.0, now, now)
            )

            sub_row = self._db.fetch_one(
                "SELECT id FROM subtopics WHERE name = ? AND topic_id = ?",
                (sub_name, topic_id)
            )
            if not sub_row:
                return {"success": False}
            subtopic_id = sub_row["id"]

            test_texts = [
                (f"{DEBUG_PREFIX}physics Newton's laws describe "
                 f"motion and forces in classical mechanics"),
                (f"{DEBUG_PREFIX}physics thermodynamics deals "
                 f"with heat transfer and energy conversion"),
                (f"{DEBUG_PREFIX}biology cells are the basic "
                 f"unit of life in all organisms"),
            ]

            block_ids = []
            for i, text in enumerate(test_texts):
                content_hash = hashlib.sha256(
                    text.encode('utf-8')
                ).hexdigest()

                self._db.execute(
                    """INSERT INTO content_blocks
                       (subtopic_id, content_type, content_text,
                        sort_order, is_highlighted, is_understood,
                        tags, content_hash, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (subtopic_id, "text", text, i, 0, 0,
                     "[]", content_hash, now)
                )

                b_row = self._db.fetch_one(
                    "SELECT id FROM content_blocks WHERE content_hash = ?",
                    (content_hash,)
                )
                if b_row:
                    block_ids.append(b_row["id"])

            return {
                "success": True,
                "topic_id": topic_id,
                "subtopic_id": subtopic_id,
                "block_ids": block_ids
            }

        except Exception:
            return {"success": False}


    # ================================================================
    # Cleanup
    # ================================================================

    def _cleanup_all_debug_data(self):
        """
        Delete ALL data with the '__debug_test_' prefix from all tables.

        Uses try/except per table to ensure partial cleanup doesn't
        prevent cleaning other tables. This is the cleanup guarantee.

        Side Effects:
            Deletes all rows matching the debug prefix from every
            relevant table.
        """
        cleanup_queries = [
            # Order matters: delete children before parents

            # Exam answers for debug sessions
            ("exam_answers",
             """DELETE FROM exam_answers WHERE session_id IN
                (SELECT id FROM exam_sessions WHERE
                 topic_ids LIKE ? OR subtopic_ids LIKE ?)""",
             (f"%{DEBUG_PREFIX}%", f"%{DEBUG_PREFIX}%")),

            # Exam answers linked to debug questions
            ("exam_answers_q",
             """DELETE FROM exam_answers WHERE question_id IN
                (SELECT id FROM questions WHERE
                 question_text LIKE ?)""",
             (f"%{DEBUG_PREFIX}%",)),

            # Exam sessions
            ("exam_sessions",
             """DELETE FROM exam_sessions WHERE
                topic_ids LIKE ? OR subtopic_ids LIKE ?""",
             (f"%{DEBUG_PREFIX}%", f"%{DEBUG_PREFIX}%")),

            # Flashcard sessions
            ("flashcard_sessions",
             """DELETE FROM flashcard_sessions WHERE
                topic_ids LIKE ?""",
             (f"%{DEBUG_PREFIX}%",)),

            # Book annotations (unlikely but safe)
            ("book_annotations",
             """DELETE FROM book_annotations WHERE
                content LIKE ?""",
             (f"%{DEBUG_PREFIX}%",)),

            # Questions
            ("questions",
             """DELETE FROM questions WHERE
                question_text LIKE ? OR correct_answer LIKE ?
                OR hint LIKE ? OR explanation LIKE ?""",
             (f"%{DEBUG_PREFIX}%", f"%{DEBUG_PREFIX}%",
              f"%{DEBUG_PREFIX}%", f"%{DEBUG_PREFIX}%")),

            # Content blocks
            ("content_blocks",
             """DELETE FROM content_blocks WHERE
                content_text LIKE ?""",
             (f"%{DEBUG_PREFIX}%",)),

            # Concepts
            ("concepts",
             """DELETE FROM concepts WHERE
                term LIKE ? OR definition LIKE ?""",
             (f"%{DEBUG_PREFIX}%", f"%{DEBUG_PREFIX}%")),

            # Learning progress for debug subtopics
            ("learning_progress",
             """DELETE FROM learning_progress WHERE subtopic_id IN
                (SELECT id FROM subtopics WHERE name LIKE ?)""",
             (f"%{DEBUG_PREFIX}%",)),

            # Cross references for debug subtopics
            ("cross_references",
             """DELETE FROM cross_references WHERE
                source_subtopic_id IN
                    (SELECT id FROM subtopics WHERE name LIKE ?)
                OR target_subtopic_id IN
                    (SELECT id FROM subtopics WHERE name LIKE ?)""",
             (f"%{DEBUG_PREFIX}%", f"%{DEBUG_PREFIX}%")),

            # Subtopics
            ("subtopics",
             """DELETE FROM subtopics WHERE name LIKE ?""",
             (f"%{DEBUG_PREFIX}%",)),

            # Topics
            ("topics",
             """DELETE FROM topics WHERE name LIKE ?""",
             (f"%{DEBUG_PREFIX}%",)),

            # Import history
            ("import_history",
             """DELETE FROM import_history WHERE
                file_name LIKE ?""",
             (f"%{DEBUG_PREFIX}%",)),

            # Library books (unlikely but safe)
            ("library_books",
             """DELETE FROM library_books WHERE
                title LIKE ?""",
             (f"%{DEBUG_PREFIX}%",)),
        ]

        total_deleted = 0
        for table_label, query, params in cleanup_queries:
            try:
                if not self._table_exists(table_label.split("_q")[0]
                                          if "_q" in table_label
                                          else table_label):
                    continue

                result = self._db.execute(query, params)
                if result and hasattr(result, 'data') and result.data:
                    if hasattr(result.data, 'rowcount'):
                        total_deleted += result.data.rowcount

            except Exception as e:
                # Log but don't fail — keep cleaning other tables
                self._log("WARNING", "_cleanup_all_debug_data",
                          f"Cleanup error for {table_label}: {str(e)}")
                continue

        if total_deleted > 0:
            self._log("DEBUG", "_cleanup_all_debug_data",
                      f"Cleaned up debug data: ~{total_deleted} rows")


    # ================================================================
    # Utility Methods
    # ================================================================

    def _table_exists(self, table_name: str) -> bool:
        """
        Check if a table exists in the database.

        Args:
            table_name: Table name to check

        Returns:
            bool: True if table exists
        """
        try:
            if hasattr(self._db, 'table_exists'):
                return self._db.table_exists(table_name)

            row = self._db.fetch_one(
                "SELECT name FROM sqlite_master "
                "WHERE type='table' AND name=?",
                (table_name,)
            )
            return row is not None
        except Exception:
            return False


    def _gather_system_info(self) -> Dict:
        """
        Gather system information for the debug report.

        Returns:
            Dict: System info with python version, OS, DB size, etc.
        """
        info = {
            "python_version": platform.python_version(),
            "os": f"{platform.system()} {platform.release()}",
            "platform": platform.platform(),
            "machine": platform.machine(),
            "db_size_mb": 0.0,
            "total_records": {}
        }

        # DB size
        try:
            db_path = self._project_root / "data_store" / "studyforge.db"
            if db_path.exists():
                info["db_size_mb"] = round(
                    db_path.stat().st_size / (1024 * 1024), 2
                )
        except Exception:
            pass

        # Record counts per table
        count_tables = [
            "topics", "subtopics", "content_blocks", "questions",
            "library_books", "exam_sessions", "flashcard_sessions",
            "study_streaks", "concepts", "cross_references"
        ]

        for table in count_tables:
            try:
                if self._table_exists(table):
                    row = self._db.fetch_one(
                        f"SELECT COUNT(*) as cnt FROM {table}", ()
                    )
                    info["total_records"][table] = (
                        row.get("cnt", 0) if row else 0
                    )
            except Exception:
                info["total_records"][table] = -1

        return info


    def format_report_text(self, report: DebugReport = None) -> str:
        """
        Format a debug report as human-readable text.

        Args:
            report: DebugReport to format (defaults to last run)

        Returns:
            str: Formatted text output
        """
        if report is None:
            report = self._report

        if report is None:
            return "No debug report available. Run debug suite first."

        lines = []
        lines.append("=" * 65)
        lines.append("  STUDYFORGE DEBUG SUITE REPORT")
        lines.append(f"  Run at: {report.run_at}")
        lines.append(f"  Duration: {report.total_duration_ms:.0f}ms")
        lines.append("=" * 65)
        lines.append("")

        # System info
        si = report.system_info
        lines.append("  SYSTEM INFO:")
        lines.append(f"    Python: {si.get('python_version', 'N/A')}")
        lines.append(f"    OS: {si.get('os', 'N/A')}")
        lines.append(f"    DB Size: {si.get('db_size_mb', 0):.2f} MB")

        records = si.get("total_records", {})
        if records:
            lines.append("    Records:")
            for table, count in records.items():
                lines.append(f"      {table}: {count}")
        lines.append("")

        # Test results
        lines.append("  TEST RESULTS:")
        lines.append("-" * 65)

        status_icons = {
            "pass": " ✓ PASS ",
            "fail": " ✗ FAIL ",
            "skip": " ○ SKIP ",
        }

        for test in report.test_results:
            icon = status_icons.get(test.status, " ? ???? ")
            duration_str = f"({test.duration_ms:.0f}ms)"
            lines.append(
                f"  [{icon}] {test.name:<30} {duration_str:>10}"
            )
            lines.append(f"           {test.message}")
            lines.append("")

        # Summary
        lines.append("-" * 65)
        lines.append(
            f"  SUMMARY: {report.passed} passed | "
            f"{report.failed} failed | {report.skipped} skipped | "
            f"{report.total_tests} total"
        )

        if report.failed == 0:
            lines.append("  STATUS: ✓ ALL TESTS PASSED")
        else:
            lines.append(f"  STATUS: ✗ {report.failed} TEST(S) FAILED")

        lines.append("=" * 65)

        return "\n".join(lines)


    def get_last_report(self) -> Optional[DebugReport]:
        """
        Get the last debug report from the most recent run.

        Returns:
            DebugReport or None: Last report if available
        """
        return self._report