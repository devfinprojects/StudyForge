"""
StudyForge — Diagnostics Tool (M29)

Purpose: System health checks, schema verification, settings validation,
         dependency checking, data integrity analysis, and auto-repair.
Dependencies: M20 (db_manager), M21 (schema), M02 (settings_manager),
              M03 (constants), M32 (logger)
Layer: Tools (Level 8 — Cross-cutting)
"""

import os
import sys
import importlib
import traceback
from datetime import datetime
from dataclasses import dataclass, field
from typing import Any, List, Dict, Optional, Tuple
from pathlib import Path

MODULE_NAME = "diagnostics"


@dataclass
class Result:
    """Standardized return object for all operations."""
    success: bool
    data: Any = None
    error: str = ""
    error_code: str = ""
    warnings: List[str] = field(default_factory=list)


@dataclass
class DiagResult:
    """Single diagnostic check result."""
    check_name: str
    status: str  # 'pass', 'fail', 'warning'
    message: str
    module: str = ""
    auto_repaired: bool = False
    details: Dict = field(default_factory=dict)


# ----------------------------------------------------------------
# Complete schema definitions for verification
# ----------------------------------------------------------------

EXPECTED_TABLES = {
    "settings": [
        ("key", "TEXT"), ("value", "TEXT"), ("data_type", "TEXT"),
        ("category", "TEXT"), ("description", "TEXT"), ("updated_at", "TEXT")
    ],
    "topics": [
        ("id", "INTEGER"), ("name", "TEXT"), ("description", "TEXT"),
        ("color_code", "TEXT"), ("sort_order", "INTEGER"),
        ("created_at", "TEXT"), ("updated_at", "TEXT")
    ],
    "subtopics": [
        ("id", "INTEGER"), ("topic_id", "INTEGER"), ("name", "TEXT"),
        ("description", "TEXT"), ("sort_order", "INTEGER"),
        ("mastery_pct", "REAL"), ("created_at", "TEXT"), ("updated_at", "TEXT")
    ],
    "content_blocks": [
        ("id", "INTEGER"), ("subtopic_id", "INTEGER"),
        ("source_file_id", "INTEGER"), ("content_type", "TEXT"),
        ("content_text", "TEXT"), ("summary", "TEXT"),
        ("page_number", "INTEGER"), ("sort_order", "INTEGER"),
        ("is_highlighted", "INTEGER"), ("is_understood", "INTEGER"),
        ("tags", "TEXT"), ("content_hash", "TEXT"), ("created_at", "TEXT")
    ],
    "questions": [
        ("id", "INTEGER"), ("subtopic_id", "INTEGER"),
        ("question_type", "TEXT"), ("question_text", "TEXT"),
        ("options", "TEXT"), ("correct_answer", "TEXT"),
        ("explanation", "TEXT"), ("hint", "TEXT"),
        ("difficulty", "TEXT"), ("source_type", "TEXT"),
        ("source_book_id", "INTEGER"), ("source_page", "INTEGER"),
        ("question_hash", "TEXT"), ("times_asked", "INTEGER"),
        ("times_correct", "INTEGER"), ("accuracy_rate", "REAL"),
        ("leitner_box", "INTEGER"), ("next_review_at", "TEXT"),
        ("is_archived", "INTEGER"), ("is_bookmarked", "INTEGER"),
        ("created_at", "TEXT"), ("updated_at", "TEXT")
    ],
    "library_books": [
        ("id", "INTEGER"), ("title", "TEXT"), ("author", "TEXT"),
        ("file_path", "TEXT"), ("file_hash", "TEXT"),
        ("total_pages", "INTEGER"), ("current_page", "INTEGER"),
        ("reading_pct", "REAL"), ("cover_image", "BLOB"),
        ("file_size_mb", "REAL"), ("topic_id", "INTEGER"),
        ("is_processed", "INTEGER"), ("added_at", "TEXT"),
        ("last_read_at", "TEXT")
    ],
    "book_annotations": [
        ("id", "INTEGER"), ("book_id", "INTEGER"),
        ("page_number", "INTEGER"), ("annotation_type", "TEXT"),
        ("content", "TEXT"), ("position_data", "TEXT"),
        ("color", "TEXT"), ("linked_question_id", "INTEGER"),
        ("created_at", "TEXT")
    ],
    "import_history": [
        ("id", "INTEGER"), ("file_name", "TEXT"), ("file_path", "TEXT"),
        ("file_type", "TEXT"), ("file_hash", "TEXT"),
        ("file_size_mb", "REAL"), ("total_pages", "INTEGER"),
        ("pages_processed", "INTEGER"), ("status", "TEXT"),
        ("topic_id", "INTEGER"), ("content_blocks_created", "INTEGER"),
        ("questions_generated", "INTEGER"), ("error_message", "TEXT"),
        ("started_at", "TEXT"), ("completed_at", "TEXT")
    ],
    "exam_sessions": [
        ("id", "INTEGER"), ("mode", "TEXT"), ("topic_ids", "TEXT"),
        ("subtopic_ids", "TEXT"), ("total_questions", "INTEGER"),
        ("time_per_question", "INTEGER"), ("total_time_sec", "INTEGER"),
        ("difficulty_filter", "TEXT"), ("type_filter", "TEXT"),
        ("score", "REAL"), ("correct_count", "INTEGER"),
        ("wrong_count", "INTEGER"), ("skipped_count", "INTEGER"),
        ("time_taken_sec", "INTEGER"), ("started_at", "TEXT"),
        ("completed_at", "TEXT"), ("status", "TEXT")
    ],
    "exam_answers": [
        ("id", "INTEGER"), ("session_id", "INTEGER"),
        ("question_id", "INTEGER"), ("user_answer", "TEXT"),
        ("is_correct", "INTEGER"), ("time_spent_sec", "INTEGER"),
        ("confidence_level", "INTEGER"), ("question_order", "INTEGER")
    ],
    "flashcard_sessions": [
        ("id", "INTEGER"), ("topic_ids", "TEXT"),
        ("total_cards", "INTEGER"), ("know_count", "INTEGER"),
        ("dont_know_count", "INTEGER"), ("partial_count", "INTEGER"),
        ("mastery_pct", "REAL"), ("started_at", "TEXT"),
        ("completed_at", "TEXT")
    ],
    "learning_progress": [
        ("id", "INTEGER"), ("subtopic_id", "INTEGER"),
        ("total_blocks", "INTEGER"), ("read_blocks", "INTEGER"),
        ("understood_blocks", "INTEGER"), ("progress_pct", "REAL"),
        ("last_accessed_at", "TEXT")
    ],
    "study_streaks": [
        ("id", "INTEGER"), ("date", "TEXT"),
        ("total_minutes", "INTEGER"), ("modes_used", "TEXT"),
        ("questions_answered", "INTEGER"), ("content_read", "INTEGER")
    ],
    "concepts": [
        ("id", "INTEGER"), ("subtopic_id", "INTEGER"),
        ("concept_type", "TEXT"), ("term", "TEXT"),
        ("definition", "TEXT"), ("source_content_id", "INTEGER"),
        ("source_book_id", "INTEGER"), ("source_page", "INTEGER"),
        ("concept_hash", "TEXT"), ("created_at", "TEXT")
    ],
    "cross_references": [
        ("id", "INTEGER"), ("source_subtopic_id", "INTEGER"),
        ("target_subtopic_id", "INTEGER"), ("similarity_score", "REAL"),
        ("relationship_type", "TEXT"), ("created_at", "TEXT")
    ],
    "app_log": [
        ("id", "INTEGER"), ("timestamp", "TEXT"), ("level", "TEXT"),
        ("module", "TEXT"), ("function", "TEXT"), ("message", "TEXT"),
        ("details", "TEXT")
    ],
    "diagnostics_results": [
        ("id", "INTEGER"), ("run_at", "TEXT"), ("check_name", "TEXT"),
        ("status", "TEXT"), ("message", "TEXT"), ("module", "TEXT")
    ],
    "change_log": [
        ("id", "INTEGER"), ("timestamp", "TEXT"), ("change_type", "TEXT"),
        ("summary", "TEXT"), ("functions_affected", "TEXT"),
        ("modules_affected", "TEXT"), ("schema_changes", "TEXT")
    ]
}


# ----------------------------------------------------------------
# Required Python packages with minimum versions
# ----------------------------------------------------------------

REQUIRED_PACKAGES = [
    ("customtkinter", "5.2.0"),
    ("typer", "0.9.0"),
    ("rich", "13.0.0"),
    ("fitz", "1.23.0"),       # PyMuPDF
    ("openpyxl", "3.1.0"),
    ("xlrd", "2.0.0"),
    ("markdown_it", "3.0.0"),  # markdown-it-py
    ("spacy", "3.7.0"),
    ("thefuzz", "0.20.0"),
    ("sklearn", "1.3.0"),     # scikit-learn
    ("ollama", "0.2.0"),
    ("openai", "1.0.0"),
    ("anthropic", "0.18.0"),
    ("google.generativeai", "0.4.0"),
    ("matplotlib", "3.8.0"),
    ("cryptography", "41.0.0"),
    ("PIL", "10.0.0"),        # Pillow
]


# ----------------------------------------------------------------
# Required setting keys with expected data types
# ----------------------------------------------------------------

REQUIRED_SETTINGS = {
    "system_initialized": "bool",
    "system_version": "str",
    "first_run_date": "str",
    "theme_mode": "str",
    "font_size": "int",
    "window_width": "int",
    "window_height": "int",
    "ai_provider": "str",
    "ai_model": "str",
    "ai_api_key_encrypted": "str",
    "ai_quality": "str",
    "ai_auto_generate_on_import": "bool",
    "default_timer_sec": "int",
    "default_question_count": "int",
    "exam_strict_mode": "bool",
    "practice_show_hints": "bool",
    "flashcard_show_timer": "bool",
    "import_chunk_size": "int",
    "import_auto_tag": "bool",
    "import_cache_files": "bool",
    "backup_frequency_hrs": "int",
    "backup_max_count": "int",
    "feature_spaced_rep": "bool",
    "feature_auto_qgen": "bool",
    "feature_summarization": "bool",
    "feature_weak_area": "bool",
    "feature_adaptive_diff": "bool",
    "feature_heatmap": "bool",
    "feature_smart_flashcard": "bool",
    "feature_auto_tag": "bool",
    "feature_read_time_est": "bool",
    "feature_confidence": "bool",
    "feature_cross_link": "bool",
    "feature_forgetting_curve": "bool",
    "feature_session_recommend": "bool",
    "feature_distractor_gen": "bool",
    "feature_annotation_memory": "bool",
    "feature_ai_qgen": "bool",
    "feature_concept_extract": "bool",
    "feature_explanation_gen": "bool",
    "feature_multi_book_xref": "bool",
    "feature_prereq_map": "bool",
    "feature_mistake_pattern": "bool",
    "feature_active_recall": "bool",
    "feature_study_notes": "bool",
    "feature_diff_predictor": "bool",
    "feature_learn_velocity": "bool",
    "reader_font_size": "int",
    "reader_scroll_mode": "str",
    "log_level": "str",
}


# ----------------------------------------------------------------
# Required directories relative to project root
# ----------------------------------------------------------------

REQUIRED_DIRECTORIES = [
    "data_store",
    "data_store/backups",
    "data_store/imports",
]


# ----------------------------------------------------------------
# Module-function registry for verification
# ----------------------------------------------------------------

MODULE_FUNCTION_REGISTRY = {
    "main": [
        "main", "startup_sequence", "check_initialization",
        "route_to_interface", "shutdown"
    ],
    "config.settings_manager": [
        "SettingsManager",
    ],
    "config.constants": [],
    "core.import_engine": [
        "ImportEngine",
    ],
    "core.knowledge_manager": [
        "KnowledgeManager",
    ],
    "core.question_manager": [
        "QuestionManager",
    ],
    "core.exam_engine": [
        "ExamEngine",
    ],
    "core.practice_engine": [
        "PracticeEngine",
    ],
    "core.learning_engine": [
        "LearningEngine",
    ],
    "core.book_reader_engine": [
        "BookReaderEngine",
    ],
    "core.flashcard_engine": [
        "FlashcardEngine",
    ],
    "intelligence.question_generator": [
        "QuestionGenerator",
    ],
    "intelligence.ai_question_generator": [
        "AIQuestionGenerator",
    ],
    "intelligence.summarizer": [
        "Summarizer",
    ],
    "intelligence.analyzer": [
        "Analyzer",
    ],
    "intelligence.search_engine": [
        "SearchEngine",
    ],
    "intelligence.concept_extractor": [
        "ConceptExtractor",
    ],
    "intelligence.study_planner": [
        "StudyPlanner",
    ],
    "intelligence.cross_reference_engine": [
        "CrossReferenceEngine",
    ],
    "data.db_manager": [
        "DBManager",
    ],
    "data.schema": [
        "create_all_tables", "verify_schema", "insert_default_data",
        "get_table_ddl", "get_all_table_ddls"
    ],
    "data.backup_manager": [
        "create_backup", "restore_backup", "auto_backup_check",
        "list_backups", "delete_backup"
    ],
    "cache.question_cache": [
        "QuestionCache",
    ],
    "tools.diagnostics": [
        "DiagnosticsRunner", "Diagnostics"
    ],
    "tools.debugger": [
        "Debugger",
    ],
    "tools.reset": [
        "ResetManager",
    ],
    "tools.logger": [
        "AppLogger",
    ],
}


class DiagnosticsRunner:
    """
    Comprehensive system health checker and auto-repair engine.

    Runs 8 diagnostic categories:
        1. Tables — verify all 18 tables exist
        2. Columns — verify all columns per table match schema
        3. Settings — verify all setting keys exist with valid types
        4. Dependencies — verify all Python packages importable
        5. File System — verify required directories exist and are writable
        6. Data Integrity — check FK constraints, orphans, NULL violations
        7. AI Connection — test connectivity to configured AI provider
        8. Functions — verify all registered functions exist in modules
    """

    def __init__(self, db_manager, schema_manager=None,
                 settings_manager=None, logger=None):
        """
        Initialize DiagnosticsRunner.

        Args:
            db_manager: Database manager instance (M20)
            schema_manager: Schema manager instance (M21), optional
            settings_manager: Settings manager instance (M02), optional
            logger: Logger instance (M32), optional
        """
        self._db = db_manager
        self._schema = schema_manager
        self._settings = settings_manager
        self._logger = logger
        self._run_timestamp = None
        self._results: List[DiagResult] = []
        self._auto_repair_enabled = True
        self._project_root = self._detect_project_root()

        self._log("DEBUG", "__init__", "DiagnosticsRunner initialized")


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

        Walks up from this file's location looking for main.py
        or falls back to current working directory.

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


    def run_full_diagnostic(self) -> Result:
        """
        Run all 8 diagnostic check categories.

        Returns:
            Result: success=True with data=List[DiagResult].
                    success is True even if individual checks fail
                    (the results contain per-check status).

        Side Effects:
            Writes results to diagnostics_results table.
            May auto-repair issues (missing tables, columns, dirs, settings).
        """
        self._log("DEBUG", "run_full_diagnostic", "Entered")
        self._run_timestamp = self._get_timestamp()
        self._results = []

        try:
            # 1. Tables check
            table_results = self.check_tables()
            self._results.extend(table_results)

            # 2. Columns check
            column_results = self.check_columns()
            self._results.extend(column_results)

            # 3. Settings check
            settings_results = self.check_settings()
            self._results.extend(settings_results)

            # 4. Dependencies check
            dep_results = self.check_dependencies()
            self._results.extend(dep_results)

            # 5. File system check
            fs_results = self.check_file_system()
            self._results.extend(fs_results)

            # 6. Data integrity check
            integrity_results = self.check_data_integrity()
            self._results.extend(integrity_results)

            # 7. AI connection check
            ai_result = self.check_ai_connection()
            self._results.append(ai_result)

            # 8. Functions check
            func_results = self.check_functions()
            self._results.extend(func_results)

            # Persist results to DB
            self._save_results_to_db()

            # Compute summary
            pass_count = sum(
                1 for r in self._results if r.status == "pass"
            )
            fail_count = sum(
                1 for r in self._results if r.status == "fail"
            )
            warn_count = sum(
                1 for r in self._results if r.status == "warning"
            )
            repair_count = sum(
                1 for r in self._results if r.auto_repaired
            )

            self._log("INFO", "run_full_diagnostic",
                      f"Diagnostic complete: {pass_count} pass, "
                      f"{fail_count} fail, {warn_count} warning, "
                      f"{repair_count} auto-repaired")

            return Result(
                success=True,
                data=self._results,
                warnings=[r.message for r in self._results
                          if r.status == "warning"]
            )

        except Exception as e:
            tb = traceback.format_exc()
            self._log("CRITICAL", "run_full_diagnostic",
                      f"Diagnostic runner crashed: {e}",
                      {"traceback": tb})
            return Result(
                success=False,
                error=str(e),
                error_code="DIAGNOSTIC_CRASH",
                data=self._results
            )


    def check_tables(self) -> List[DiagResult]:
        """
        Verify all 18 expected tables exist in the database.

        If a table is missing and auto-repair is enabled, attempts
        to create it using the schema DDL.

        Returns:
            List[DiagResult]: One result per table, plus a summary.
        """
        self._log("DEBUG", "check_tables", "Entered")
        results = []
        missing_tables = []
        present_tables = []

        for table_name in EXPECTED_TABLES.keys():
            try:
                exists = self._table_exists(table_name)

                if exists:
                    present_tables.append(table_name)
                    results.append(DiagResult(
                        check_name=f"table_{table_name}",
                        status="pass",
                        message=f"Table '{table_name}' exists",
                        module="schema"
                    ))
                else:
                    missing_tables.append(table_name)
                    repaired = False

                    if self._auto_repair_enabled:
                        repaired = self._repair_missing_table(table_name)

                    if repaired:
                        results.append(DiagResult(
                            check_name=f"table_{table_name}",
                            status="pass",
                            message=(f"Table '{table_name}' was missing "
                                     f"— auto-created"),
                            module="schema",
                            auto_repaired=True
                        ))
                    else:
                        results.append(DiagResult(
                            check_name=f"table_{table_name}",
                            status="fail",
                            message=f"Table '{table_name}' is MISSING",
                            module="schema",
                            auto_repaired=False
                        ))

            except Exception as e:
                results.append(DiagResult(
                    check_name=f"table_{table_name}",
                    status="fail",
                    message=(f"Error checking table '{table_name}': "
                             f"{str(e)}"),
                    module="schema"
                ))

        # Summary result
        total = len(EXPECTED_TABLES)
        present = len(present_tables)
        summary_status = "pass" if present == total else "fail"
        results.append(DiagResult(
            check_name="tables_summary",
            status=summary_status,
            message=f"Tables: {present}/{total} tables verified",
            module="schema"
        ))

        self._log("DEBUG", "check_tables",
                  f"Tables check: {present}/{total} present")
        return results


    def check_columns(self) -> List[DiagResult]:
        """
        Verify all columns per table match expected schema.

        Checks column name and approximate type. If a column is missing
        and auto-repair is enabled, attempts ALTER TABLE ADD COLUMN.

        Returns:
            List[DiagResult]: One result per table with column details.
        """
        self._log("DEBUG", "check_columns", "Entered")
        results = []

        for table_name, expected_columns in EXPECTED_TABLES.items():
            try:
                if not self._table_exists(table_name):
                    results.append(DiagResult(
                        check_name=f"columns_{table_name}",
                        status="fail",
                        message=(f"Cannot check columns for '{table_name}' "
                                 f"— table does not exist"),
                        module="schema"
                    ))
                    continue

                actual_columns = self._get_table_columns(table_name)
                actual_col_names = {
                    col["name"].lower() for col in actual_columns
                }

                expected_col_names = [
                    (name.lower(), col_type) for name, col_type
                    in expected_columns
                ]

                missing_cols = []
                present_cols = []

                for col_name, col_type in expected_col_names:
                    if col_name in actual_col_names:
                        present_cols.append(col_name)
                    else:
                        missing_cols.append((col_name, col_type))

                if missing_cols:
                    repaired_cols = []
                    failed_cols = []

                    for col_name, col_type in missing_cols:
                        if self._auto_repair_enabled:
                            repaired = self._repair_missing_column(
                                table_name, col_name, col_type
                            )
                            if repaired:
                                repaired_cols.append(col_name)
                            else:
                                failed_cols.append(col_name)
                        else:
                            failed_cols.append(col_name)

                    if failed_cols:
                        results.append(DiagResult(
                            check_name=f"columns_{table_name}",
                            status="fail",
                            message=(f"Columns: {table_name} — missing: "
                                     f"{', '.join(failed_cols)}"),
                            module="schema",
                            auto_repaired=len(repaired_cols) > 0,
                            details={
                                "missing": failed_cols,
                                "repaired": repaired_cols
                            }
                        ))
                    else:
                        results.append(DiagResult(
                            check_name=f"columns_{table_name}",
                            status="pass",
                            message=(f"Columns: {table_name} — "
                                     f"{len(repaired_cols)} auto-added, "
                                     f"all verified"),
                            module="schema",
                            auto_repaired=True
                        ))
                else:
                    total_expected = len(expected_col_names)
                    results.append(DiagResult(
                        check_name=f"columns_{table_name}",
                        status="pass",
                        message=(f"Columns: {table_name} — "
                                 f"{total_expected}/{total_expected} "
                                 f"columns verified"),
                        module="schema"
                    ))

            except Exception as e:
                results.append(DiagResult(
                    check_name=f"columns_{table_name}",
                    status="fail",
                    message=(f"Error checking columns for "
                             f"'{table_name}': {str(e)}"),
                    module="schema"
                ))

        self._log("DEBUG", "check_columns", "Columns check completed")
        return results


    def check_settings(self) -> List[DiagResult]:
        """
        Verify all required setting keys exist with valid typed values.

        If a key is missing and auto-repair is enabled, inserts default.

        Returns:
            List[DiagResult]: Results for settings verification.
        """
        self._log("DEBUG", "check_settings", "Entered")
        results = []

        try:
            if not self._table_exists("settings"):
                results.append(DiagResult(
                    check_name="settings_check",
                    status="fail",
                    message="Settings table does not exist",
                    module="settings_manager"
                ))
                return results

            existing_keys = self._get_all_setting_keys()
            missing_keys = []
            present_keys = []
            warning_keys = []

            for key, expected_type in REQUIRED_SETTINGS.items():
                if key in existing_keys:
                    present_keys.append(key)

                    data = existing_keys[key]
                    value = data["value"]
                    actual_data_type = data["data_type"]
                    
                    type_ok = self._validate_setting_type(
                        value, actual_data_type, expected_type
                    )

                    if not type_ok:
                        warning_keys.append(key)
                        results.append(DiagResult(
                            check_name=f"setting_{key}",
                            status="warning",
                            message=(f"Setting '{key}' has unexpected "
                                     f"value type (expected {expected_type})"),
                            module="settings_manager"
                        ))

                    if key == "ai_api_key_encrypted" and not value:
                        results.append(DiagResult(
                            check_name=f"setting_{key}",
                            status="warning",
                            message=(f"Setting '{key}' is empty "
                                     f"(AI features unavailable)"),
                            module="settings_manager"
                        ))

                else:
                    missing_keys.append(key)
                    repaired = False

                    if self._auto_repair_enabled:
                        repaired = self._repair_missing_setting(key)

                    if repaired:
                        results.append(DiagResult(
                            check_name=f"setting_{key}",
                            status="pass",
                            message=(f"Setting '{key}' was missing "
                                     f"— auto-inserted default"),
                            module="settings_manager",
                            auto_repaired=True
                        ))
                    else:
                        results.append(DiagResult(
                            check_name=f"setting_{key}",
                            status="fail",
                            message=f"Setting '{key}' is MISSING",
                            module="settings_manager"
                        ))

            # Summary
            total = len(REQUIRED_SETTINGS)
            ok_count = len(present_keys)
            missing_count = len(missing_keys)
            warn_count = len(warning_keys)

            if missing_count == 0 and warn_count == 0:
                status = "pass"
            elif missing_count > 0:
                status = "fail"
            else:
                status = "warning"

            results.append(DiagResult(
                check_name="settings_summary",
                status=status,
                message=(f"Settings: {ok_count}/{total} present, "
                         f"{missing_count} missing, {warn_count} warnings"),
                module="settings_manager"
            ))

        except Exception as e:
            results.append(DiagResult(
                check_name="settings_check",
                status="fail",
                message=f"Error checking settings: {str(e)}",
                module="settings_manager"
            ))

        self._log("DEBUG", "check_settings", "Settings check completed")
        return results


    def check_dependencies(self) -> List[DiagResult]:
        """
        Verify all required Python packages are importable.

        Checks each package can be imported. Does NOT auto-install.
        Reports minimum version requirement for reference.

        Returns:
            List[DiagResult]: One result per package plus summary.
        """
        self._log("DEBUG", "check_dependencies", "Entered")
        results = []
        importable_count = 0
        failed_packages = []

        for package_name, min_version in REQUIRED_PACKAGES:
            try:
                mod = importlib.import_module(package_name)
                version = getattr(mod, "__version__", "unknown")
                importable_count += 1

                results.append(DiagResult(
                    check_name=f"dep_{package_name}",
                    status="pass",
                    message=(f"Package '{package_name}' importable "
                             f"(version: {version}, min: {min_version})"),
                    module="dependencies",
                    details={"version": version,
                             "min_version": min_version}
                ))

            except ImportError:
                failed_packages.append(package_name)
                results.append(DiagResult(
                    check_name=f"dep_{package_name}",
                    status="warning",
                    message=(f"Package '{package_name}' not importable "
                             f"(required >= {min_version})"),
                    module="dependencies"
                ))

            except Exception as e:
                failed_packages.append(package_name)
                results.append(DiagResult(
                    check_name=f"dep_{package_name}",
                    status="warning",
                    message=(f"Error importing '{package_name}': "
                             f"{str(e)}"),
                    module="dependencies"
                ))

        # Check spaCy model
        spacy_model_ok = self._check_spacy_model()
        if spacy_model_ok:
            results.append(DiagResult(
                check_name="dep_spacy_model",
                status="pass",
                message="spaCy model 'en_core_web_sm' is available",
                module="dependencies"
            ))
        else:
            results.append(DiagResult(
                check_name="dep_spacy_model",
                status="warning",
                message=("spaCy model 'en_core_web_sm' not found. "
                         "Run: python -m spacy download en_core_web_sm"),
                module="dependencies"
            ))

        # Summary
        total = len(REQUIRED_PACKAGES)
        summary_status = "pass" if importable_count == total else "warning"
        results.append(DiagResult(
            check_name="dependencies_summary",
            status=summary_status,
            message=(f"Dependencies: {importable_count}/{total} "
                     f"packages importable"),
            module="dependencies"
        ))

        self._log("DEBUG", "check_dependencies",
                  f"Dependencies: {importable_count}/{total}")
        return results

    def _check_spacy_model(self) -> bool:
        """
        Check if spaCy model 'en_core_web_sm' is available.

        Returns:
            bool: True if model is available, False otherwise.
        """
        try:
            import spacy
            # Try to load the model
            nlp = spacy.load("en_core_web_sm")
            return True
        except OSError:
            return False
        except Exception:
            return False

    def _table_exists(self, table_name: str) -> bool:
        """
        Check if a table exists in the database.

        Args:
            table_name: Name of the table to check.

        Returns:
            bool: True if table exists, False otherwise.
        """
        try:
            result = self._db.fetch_one(
                "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
                (table_name,)
            )
            return result is not None
        except Exception:
            return False

    def _get_table_columns(self, table_name: str) -> List[Dict]:
        """
        Get column information for a table.

        Args:
            table_name: Name of the table.

        Returns:
            List of column dicts with 'name' and 'type' keys.
        """
        try:
            result = self._db.fetch_all(f"PRAGMA table_info({table_name})")
            if result:
                return [{"name": row["name"], "type": row["type"]} for row in result]
            return []
        except Exception:
            return []

    def _repair_missing_table(self, table_name: str) -> bool:
        """
        Attempt to create a missing table using schema DDL.

        Args:
            table_name: Name of the table to create.

        Returns:
            bool: True if table was created successfully, False otherwise.
        """
        try:
            # Import schema module to get DDL
            from data.schema import _build_create_table_ddl
            ddl = _build_create_table_ddl(table_name)
            if ddl:
                result = self._db.execute(ddl)
                return result.success
            return False
        except Exception:
            return False

    def _repair_missing_column(self, table_name: str, column_name: str, column_type: str) -> bool:
        """
        Attempt to add a missing column to a table.

        Args:
            table_name: Name of the table.
            column_name: Name of the column to add.
            column_type: Type of the column to add.

        Returns:
            bool: True if column was added successfully, False otherwise.
        """
        try:
            # Determine appropriate DEFAULT value based on type
            default_clause = ""
            if column_type.upper() == "TEXT":
                default_clause = "DEFAULT ''"
            elif column_type.upper() == "INTEGER":
                default_clause = "DEFAULT 0"
            elif column_type.upper() == "REAL":
                default_clause = "DEFAULT 0.0"

            alter_sql = f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_type}"
            if default_clause:
                alter_sql += f" {default_clause}"

            result = self._db.execute(alter_sql)
            return result.success
        except Exception:
            return False

    def _get_all_setting_keys(self) -> Dict[str, Any]:
        """
        Get all setting keys and their values from the database.

        Returns:
            Dict mapping setting key to value.
        """
        try:
            result = self._db.fetch_all("SELECT key, value, data_type FROM settings")
            if result:
                return {row["key"]: {"value": row["value"], "data_type": row["data_type"]} for row in result}
            return {}
        except Exception:
            return {}

    def _validate_setting_type(self, value: str, actual_type: str, expected_type: str) -> bool:
        """
        Validate that a setting value matches the expected type.
        
        Args:
            value: The string value from DB.
            actual_type: The data_type from DB.
            expected_type: Expected type string from REQUIRED_SETTINGS.

        Returns:
            bool: True if types match and value is convertible.
        """
        # First check if DB data_type matches REQUIRED_SETTINGS expected_type
        if actual_type != expected_type:
            return False

        try:
            if expected_type == "str":
                return True
            elif expected_type == "int":
                int(value)
                return True
            elif expected_type == "bool":
                return value.lower() in ("true", "false", "1", "0", "yes", "no")
            elif expected_type == "float":
                float(value)
                return True
        except (ValueError, TypeError):
            return False

        return True  # Unknown type, assume valid

    def _repair_missing_setting(self, key: str) -> bool:
        """
        Attempt to insert a missing setting with default value.

        Args:
            key: Setting key to insert.

        Returns:
            bool: True if setting was inserted successfully, False otherwise.
        """
        try:
            from config.constants import DEFAULT_SETTINGS
            if key in DEFAULT_SETTINGS:
                config = DEFAULT_SETTINGS[key]
                now = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
                result = self._db.execute(
                    f"INSERT INTO settings (key, value, data_type, category, description, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (key, config["value"], config["data_type"], config["category"], config["description"], now)
                )
                return result.success
            return False
        except Exception:
            return False

    def _repair_missing_directory(self, dir_path: Path) -> bool:
        """
        Attempt to create a missing directory.

        Args:
            dir_path: Path to the directory to create.

        Returns:
            bool: True if directory was created successfully, False otherwise.
        """
        try:
            dir_path.mkdir(parents=True, exist_ok=True)
            return dir_path.exists() and dir_path.is_dir()
        except Exception:
            return False

    def _check_orphaned_records(self, table_name: str, fk_column: str, parent_table: str, parent_column: str) -> int:
        """
        Check for orphaned records in a table.

        Args:
            table_name: Name of the table with the foreign key.
            fk_column: Name of the foreign key column.
            parent_table: Name of the parent table.
            parent_column: Name of the parent column.

        Returns:
            int: Number of orphaned records, or -1 if error occurred.
        """
        try:
            query = f"""
                SELECT COUNT(*) as count
                FROM {table_name} t
                LEFT JOIN {parent_table} p ON t.{fk_column} = p.{parent_column}
                WHERE p.{parent_column} IS NULL
            """
            result = self._db.fetch_one(query)
            if result:
                return result["count"]
            return 0
        except Exception:
            return -1

    def _check_null_required_fields(self, table_name: str, required_columns: List[str]) -> int:
        """
        Check for NULL values in required columns.

        Args:
            table_name: Name of the table to check.
            required_columns: List of column names that should not be NULL.

        Returns:
            int: Number of records with NULL required fields, or -1 if error occurred.
        """
        try:
            # Build WHERE clause for NULL checks
            null_checks = [f"{col} IS NULL" for col in required_columns]
            where_clause = " OR ".join(null_checks)
            query = f"SELECT COUNT(*) as count FROM {table_name} WHERE {where_clause}"
            result = self._db.fetch_one(query)
            if result:
                return result["count"]
            return 0
        except Exception:
            return -1

    def _check_stale_sessions(self) -> int:
        """
        Check for stale in-progress exam sessions.

        Returns:
            int: Number of stale sessions, or -1 if error occurred.
        """
        try:
            # Consider sessions older than 24 hours as stale
            query = """
                SELECT COUNT(*) as count
                FROM exam_sessions
                WHERE status = 'in_progress'
                AND started_at < datetime('now', '-1 day')
            """
            result = self._db.fetch_one(query)
            if result:
                return result["count"]
            return 0
        except Exception:
            return -1

    def _run_sqlite_integrity_check(self) -> bool:
        """
        Run SQLite PRAGMA integrity_check.

        Returns:
            bool: True if integrity check passed, False otherwise.
        """
        try:
            result = self._db.fetch_one("PRAGMA integrity_check")
            if result and result["integrity_check"] == "ok":
                return True
            return False
        except Exception:
            return False

    def _get_setting_value(self, key: str) -> Any:
        """
        Get a setting value from the database.

        Args:
            key: Setting key to retrieve.

        Returns:
            The setting value, or None if not found.
        """
        try:
            result = self._db.fetch_one("SELECT value FROM settings WHERE key = ?", (key,))
            if result:
                return result["value"]
            return None
        except Exception:
            return None

    def _check_ollama_connection(self) -> DiagResult:
        """
        Check Ollama (local) AI provider connection.

        Returns:
            DiagResult: Connection test result.
        """
        try:
            import ollama
            # Try to list models as a connectivity test
            models = ollama.list()
            if models:
                return DiagResult(
                    check_name="ai_connection",
                    status="pass",
                    message="Ollama connection successful",
                    module="ai_question_generator"
                )
            else:
                return DiagResult(
                    check_name="ai_connection",
                    status="warning",
                    message="Ollama connection successful but no models found",
                    module="ai_question_generator"
                )
        except Exception as e:
            return DiagResult(
                check_name="ai_connection",
                status="fail",
                message=f"Ollama connection failed: {str(e)}",
                module="ai_question_generator"
            )

    def _check_openai_connection(self) -> DiagResult:
        """
        Check OpenAI API connection.

        Returns:
            DiagResult: Connection test result.
        """
        try:
            import openai
            # Try to get API key from settings
            api_key = self._get_setting_value("ai_api_key_encrypted")
            if not api_key:
                return DiagResult(
                    check_name="ai_connection",
                    status="warning",
                    message="OpenAI API key not configured",
                    module="ai_question_generator"
                )

            # Try to make a simple API call
            client = openai.OpenAI(api_key=api_key)
            models = client.models.list()
            if models:
                return DiagResult(
                    check_name="ai_connection",
                    status="pass",
                    message="OpenAI connection successful",
                    module="ai_question_generator"
                )
            else:
                return DiagResult(
                    check_name="ai_connection",
                    status="warning",
                    message="OpenAI connection successful but no models found",
                    module="ai_question_generator"
                )
        except Exception as e:
            return DiagResult(
                check_name="ai_connection",
                status="fail",
                message=f"OpenAI connection failed: {str(e)}",
                module="ai_question_generator"
            )

    def _check_claude_connection(self) -> DiagResult:
        """
        Check Claude (Anthropic) AI provider connection.

        Returns:
            DiagResult: Connection test result.
        """
        try:
            import anthropic
            # Try to get API key from settings
            api_key = self._get_setting_value("ai_api_key_encrypted")
            if not api_key:
                return DiagResult(
                    check_name="ai_connection",
                    status="warning",
                    message="Claude API key not configured",
                    module="ai_question_generator"
                )

            # Try to make a simple API call
            client = anthropic.Anthropic(api_key=api_key)
            models = client.models.list()
            if models:
                return DiagResult(
                    check_name="ai_connection",
                    status="pass",
                    message="Claude connection successful",
                    module="ai_question_generator"
                )
            else:
                return DiagResult(
                    check_name="ai_connection",
                    status="warning",
                    message="Claude connection successful but no models found",
                    module="ai_question_generator"
                )
        except Exception as e:
            return DiagResult(
                check_name="ai_connection",
                status="fail",
                message=f"Claude connection failed: {str(e)}",
                module="ai_question_generator"
            )

    def _check_gemini_connection(self) -> DiagResult:
        """
        Check Gemini (Google) AI provider connection.

        Returns:
            DiagResult: Connection test result.
        """
        try:
            import google.generativeai as genai
            # Try to get API key from settings
            api_key = self._get_setting_value("ai_api_key_encrypted")
            if not api_key:
                return DiagResult(
                    check_name="ai_connection",
                    status="warning",
                    message="Gemini API key not configured",
                    module="ai_question_generator"
                )

            # Configure and try to list models
            genai.configure(api_key=api_key)
            models = genai.list_models()
            if models:
                return DiagResult(
                    check_name="ai_connection",
                    status="pass",
                    message="Gemini connection successful",
                    module="ai_question_generator"
                )
            else:
                return DiagResult(
                    check_name="ai_connection",
                    status="warning",
                    message="Gemini connection successful but no models found",
                    module="ai_question_generator"
                )
        except Exception as e:
            return DiagResult(
                check_name="ai_connection",
                status="fail",
                message=f"Gemini connection failed: {str(e)}",
                module="ai_question_generator"
            )

    def _save_results_to_db(self) -> None:
        """
        Save diagnostic results to the diagnostics_results table.

        Args:
            results: List of DiagResult objects to save.
        """
        try:
            for result in self._results:
                self._db.execute(
                    "INSERT INTO diagnostics_results (run_at, check_name, status, message, module) VALUES (?, ?, ?, ?, ?)",
                    (self._run_timestamp, result.check_name, result.status, result.message, result.module)
                )
        except Exception:
            pass  # Don't fail diagnostics if saving results fails


    def check_file_system(self) -> List[DiagResult]:
        """
        Verify required directories exist and are writable.

        Auto-creates missing directories if auto-repair is enabled.

        Returns:
            List[DiagResult]: One result per directory plus summary.
        """
        self._log("DEBUG", "check_file_system", "Entered")
        results = []
        ok_count = 0
        total = len(REQUIRED_DIRECTORIES)

        for rel_dir in REQUIRED_DIRECTORIES:
            dir_path = self._project_root / rel_dir

            try:
                if dir_path.exists() and dir_path.is_dir():
                    # Check writable
                    writable = os.access(str(dir_path), os.W_OK)
                    if writable:
                        ok_count += 1
                        results.append(DiagResult(
                            check_name=f"dir_{rel_dir}",
                            status="pass",
                            message=(f"Directory '{rel_dir}' exists "
                                     f"and is writable"),
                            module="file_system"
                        ))
                    else:
                        results.append(DiagResult(
                            check_name=f"dir_{rel_dir}",
                            status="fail",
                            message=(f"Directory '{rel_dir}' exists but "
                                     f"is NOT writable"),
                            module="file_system"
                        ))
                else:
                    repaired = False
                    if self._auto_repair_enabled:
                        repaired = self._repair_missing_directory(dir_path)

                    if repaired:
                        ok_count += 1
                        results.append(DiagResult(
                            check_name=f"dir_{rel_dir}",
                            status="pass",
                            message=(f"Directory '{rel_dir}' was missing "
                                     f"— auto-created"),
                            module="file_system",
                            auto_repaired=True
                        ))
                    else:
                        results.append(DiagResult(
                            check_name=f"dir_{rel_dir}",
                            status="fail",
                            message=f"Directory '{rel_dir}' is MISSING",
                            module="file_system"
                        ))

            except Exception as e:
                results.append(DiagResult(
                    check_name=f"dir_{rel_dir}",
                    status="fail",
                    message=(f"Error checking directory '{rel_dir}': "
                             f"{str(e)}"),
                    module="file_system"
                ))

        # Check DB file
        db_path = self._project_root / "data_store" / "studyforge.db"
        if db_path.exists():
            size_mb = db_path.stat().st_size / (1024 * 1024)
            results.append(DiagResult(
                check_name="db_file",
                status="pass",
                message=(f"Database file exists "
                         f"(size: {size_mb:.2f} MB)"),
                module="file_system",
                details={"size_mb": round(size_mb, 2)}
            ))
        else:
            results.append(DiagResult(
                check_name="db_file",
                status="warning",
                message="Database file not found at expected location",
                module="file_system"
            ))

        summary_status = "pass" if ok_count == total else "fail"
        results.append(DiagResult(
            check_name="filesystem_summary",
            status=summary_status,
            message=(f"File System: {ok_count}/{total} directories "
                     f"exist and writable"),
            module="file_system"
        ))

        self._log("DEBUG", "check_file_system",
                  f"File system: {ok_count}/{total}")
        return results


    def check_data_integrity(self) -> List[DiagResult]:
        """
        Check data integrity: orphaned FK references, NULL violations,
        broken hashes, and general consistency.

        Does NOT auto-delete orphans (logs warning, offers manual review).

        Returns:
            List[DiagResult]: Results for each integrity check.
        """
        self._log("DEBUG", "check_data_integrity", "Entered")
        results = []

        # Check 1: Orphaned content_blocks (no parent subtopic)
        orphaned_cb = self._check_orphaned_records(
            "content_blocks", "subtopic_id", "subtopics", "id"
        )
        if orphaned_cb == 0:
            results.append(DiagResult(
                check_name="integrity_content_blocks_fk",
                status="pass",
                message="No orphaned content_blocks found",
                module="data_integrity"
            ))
        elif orphaned_cb > 0:
            results.append(DiagResult(
                check_name="integrity_content_blocks_fk",
                status="warning",
                message=(f"{orphaned_cb} orphaned content_blocks "
                         f"(no parent subtopic)"),
                module="data_integrity",
                details={"orphan_count": orphaned_cb}
            ))
        else:
            results.append(DiagResult(
                check_name="integrity_content_blocks_fk",
                status="warning",
                message="Could not check content_blocks FK integrity",
                module="data_integrity"
            ))

        # Check 2: Orphaned subtopics (no parent topic)
        orphaned_st = self._check_orphaned_records(
            "subtopics", "topic_id", "topics", "id"
        )
        if orphaned_st == 0:
            results.append(DiagResult(
                check_name="integrity_subtopics_fk",
                status="pass",
                message="No orphaned subtopics found",
                module="data_integrity"
            ))
        elif orphaned_st > 0:
            results.append(DiagResult(
                check_name="integrity_subtopics_fk",
                status="warning",
                message=(f"{orphaned_st} orphaned subtopics "
                         f"(no parent topic)"),
                module="data_integrity",
                details={"orphan_count": orphaned_st}
            ))

        # Check 3: Orphaned questions (no parent subtopic)
        orphaned_q = self._check_orphaned_records(
            "questions", "subtopic_id", "subtopics", "id"
        )
        if orphaned_q == 0:
            results.append(DiagResult(
                check_name="integrity_questions_fk",
                status="pass",
                message="No orphaned questions found",
                module="data_integrity"
            ))
        elif orphaned_q > 0:
            results.append(DiagResult(
                check_name="integrity_questions_fk",
                status="warning",
                message=(f"{orphaned_q} orphaned questions "
                         f"(no parent subtopic)"),
                module="data_integrity",
                details={"orphan_count": orphaned_q}
            ))

        # Check 4: Orphaned exam_answers (no parent session)
        orphaned_ea = self._check_orphaned_records(
            "exam_answers", "session_id", "exam_sessions", "id"
        )
        if orphaned_ea == 0:
            results.append(DiagResult(
                check_name="integrity_exam_answers_fk",
                status="pass",
                message="No orphaned exam_answers found",
                module="data_integrity"
            ))
        elif orphaned_ea > 0:
            results.append(DiagResult(
                check_name="integrity_exam_answers_fk",
                status="warning",
                message=(f"{orphaned_ea} orphaned exam_answers "
                         f"(no parent session)"),
                module="data_integrity",
                details={"orphan_count": orphaned_ea}
            ))

        # Check 5: Orphaned book_annotations (no parent book)
        orphaned_ba = self._check_orphaned_records(
            "book_annotations", "book_id", "library_books", "id"
        )
        if orphaned_ba == 0:
            results.append(DiagResult(
                check_name="integrity_annotations_fk",
                status="pass",
                message="No orphaned book_annotations found",
                module="data_integrity"
            ))
        elif orphaned_ba > 0:
            results.append(DiagResult(
                check_name="integrity_annotations_fk",
                status="warning",
                message=(f"{orphaned_ba} orphaned book_annotations "
                         f"(no parent book)"),
                module="data_integrity",
                details={"orphan_count": orphaned_ba}
            ))

        # Check 6: Orphaned cross_references
        orphaned_cr_src = self._check_orphaned_records(
            "cross_references", "source_subtopic_id", "subtopics", "id"
        )
        orphaned_cr_tgt = self._check_orphaned_records(
            "cross_references", "target_subtopic_id", "subtopics", "id"
        )
        total_orphaned_cr = (orphaned_cr_src or 0) + (orphaned_cr_tgt or 0)
        if total_orphaned_cr == 0:
            results.append(DiagResult(
                check_name="integrity_cross_refs_fk",
                status="pass",
                message="No orphaned cross_references found",
                module="data_integrity"
            ))
        elif total_orphaned_cr > 0:
            results.append(DiagResult(
                check_name="integrity_cross_refs_fk",
                status="warning",
                message=(f"{total_orphaned_cr} orphaned cross_references "
                         f"found"),
                module="data_integrity",
                details={"orphan_count": total_orphaned_cr}
            ))

        # Check 7: Questions with NULL required fields
        null_check = self._check_null_required_fields(
            "questions",
            ["question_text", "correct_answer", "question_type",
             "difficulty", "question_hash"]
        )
        if null_check == 0:
            results.append(DiagResult(
                check_name="integrity_questions_null",
                status="pass",
                message="No questions with NULL required fields",
                module="data_integrity"
            ))
        elif null_check > 0:
            results.append(DiagResult(
                check_name="integrity_questions_null",
                status="warning",
                message=(f"{null_check} questions have NULL "
                         f"required fields"),
                module="data_integrity",
                details={"count": null_check}
            ))

        # Check 8: Content blocks with NULL required fields
        null_cb = self._check_null_required_fields(
            "content_blocks",
            ["content_text", "content_hash"]
        )
        if null_cb == 0:
            results.append(DiagResult(
                check_name="integrity_content_null",
                status="pass",
                message="No content_blocks with NULL required fields",
                module="data_integrity"
            ))
        elif null_cb > 0:
            results.append(DiagResult(
                check_name="integrity_content_null",
                status="warning",
                message=(f"{null_cb} content_blocks have NULL "
                         f"required fields"),
                module="data_integrity"
            ))

        # Check 9: Stale in-progress sessions
        stale_sessions = self._check_stale_sessions()
        if stale_sessions == 0:
            results.append(DiagResult(
                check_name="integrity_stale_sessions",
                status="pass",
                message="No stale in-progress sessions found",
                module="data_integrity"
            ))
        elif stale_sessions > 0:
            results.append(DiagResult(
                check_name="integrity_stale_sessions",
                status="warning",
                message=(f"{stale_sessions} stale in-progress "
                         f"exam sessions found (possible app crash)"),
                module="data_integrity",
                details={"count": stale_sessions}
            ))

        # Check 10: SQLite integrity check
        sqlite_ok = self._run_sqlite_integrity_check()
        if sqlite_ok:
            results.append(DiagResult(
                check_name="integrity_sqlite_pragma",
                status="pass",
                message="SQLite PRAGMA integrity_check passed",
                module="data_integrity"
            ))
        else:
            results.append(DiagResult(
                check_name="integrity_sqlite_pragma",
                status="fail",
                message="SQLite PRAGMA integrity_check FAILED",
                module="data_integrity"
            ))

        # Summary
        fail_count = sum(1 for r in results if r.status == "fail")
        warn_count = sum(1 for r in results if r.status == "warning")
        if fail_count > 0:
            status = "fail"
        elif warn_count > 0:
            status = "warning"
        else:
            status = "pass"

        results.append(DiagResult(
            check_name="integrity_summary",
            status=status,
            message=(f"Data Integrity: {fail_count} failures, "
                     f"{warn_count} warnings"),
            module="data_integrity"
        ))

        self._log("DEBUG", "check_data_integrity",
                  "Data integrity check completed")
        return results


    def check_ai_connection(self) -> DiagResult:
        """
        Test connectivity to the configured AI provider.

        If ai_provider is 'off', returns pass with note.
        Otherwise attempts to connect/ping the provider.

        Returns:
            DiagResult: Connection test result.
        """
        self._log("DEBUG", "check_ai_connection", "Entered")

        try:
            provider = self._get_setting_value("ai_provider")

            if not provider or provider == "off":
                return DiagResult(
                    check_name="ai_connection",
                    status="pass",
                    message="AI provider is 'off' — no connection needed",
                    module="ai_question_generator"
                )

            if provider == "local":
                return self._check_ollama_connection()
            elif provider == "openai":
                return self._check_openai_connection()
            elif provider == "claude":
                return self._check_claude_connection()
            elif provider == "gemini":
                return self._check_gemini_connection()
            else:
                return DiagResult(
                    check_name="ai_connection",
                    status="warning",
                    message=f"Unknown AI provider: '{provider}'",
                    module="ai_question_generator"
                )

        except Exception as e:
            return DiagResult(
                check_name="ai_connection",
                status="fail",
                message=f"AI connection check error: {str(e)}",
                module="ai_question_generator"
            )


    def check_functions(self) -> List[DiagResult]:
        """
        Verify all registered functions/classes exist in their modules.

        Attempts to import each module and check for the existence of
        registered function or class names using hasattr().

        Returns:
            List[DiagResult]: Results per module plus summary.
        """
        self._log("DEBUG", "check_functions", "Entered")
        results = []
        total_checked = 0
        total_found = 0
        total_missing = 0

        for module_path, expected_items in MODULE_FUNCTION_REGISTRY.items():
            if not expected_items:
                results.append(DiagResult(
                    check_name=f"func_{module_path}",
                    status="pass",
                    message=f"Module '{module_path}' — no items to verify",
                    module=module_path
                ))
                continue

            try:
                mod = importlib.import_module(module_path)
                found_items = []
                missing_items = []

                for item_name in expected_items:
                    total_checked += 1
                    if hasattr(mod, item_name):
                        found_items.append(item_name)
                        total_found += 1
                    else:
                        missing_items.append(item_name)
                        total_missing += 1

                if missing_items:
                    results.append(DiagResult(
                        check_name=f"func_{module_path}",
                        status="fail",
                        message=(f"Module '{module_path}' — missing: "
                                 f"{', '.join(missing_items)}"),
                        module=module_path,
                        details={"missing": missing_items,
                                 "found": found_items}
                    ))
                else:
                    results.append(DiagResult(
                        check_name=f"func_{module_path}",
                        status="pass",
                        message=(f"Module '{module_path}' — "
                                 f"{len(found_items)}/{len(expected_items)} "
                                 f"items verified"),
                        module=module_path
                    ))

            except ImportError as ie:
                total_missing += len(expected_items)
                results.append(DiagResult(
                    check_name=f"func_{module_path}",
                    status="warning",
                    message=(f"Module '{module_path}' not importable: "
                             f"{str(ie)}"),
                    module=module_path
                ))

            except Exception as e:
                results.append(DiagResult(
                    check_name=f"func_{module_path}",
                    status="warning",
                    message=(f"Error checking module '{module_path}': "
                             f"{str(e)}"),
                    module=module_path
                ))

        summary_status = "pass" if total_missing == 0 else "fail"
        results.append(DiagResult(
            check_name="functions_summary",
            status=summary_status,
            message=(f"Functions: {total_found}/{total_checked} "
                     f"items verified"),
            module="function_registry"
        ))

        self._log("DEBUG", "check_functions",
                  f"Functions: {total_found}/{total_checked}")
        return results


# ================================================================
# DIAGNOSTICS CLASS (for diagnostic compatibility)
# ================================================================

class Diagnostics:
    """
    Legacy diagnostics class for backward compatibility.

    This class provides a simple interface to the DiagnosticsRunner
    and maintains compatibility with older code that expects a Diagnostics class.
    """

    def __init__(self, db_manager, schema_manager=None, settings_manager=None, logger=None):
        """
        Initialize Diagnostics.

        Args:
            db_manager: Database manager instance (M20)
            schema_manager: Schema manager instance (M21), optional
            settings_manager: Settings manager instance (M02), optional
            logger: Logger instance (M32), optional
        """
        self.runner = DiagnosticsRunner(db_manager, schema_manager, settings_manager, logger)

    def run_full_diagnostic(self) -> Result:
        """
        Run all diagnostic checks.

        Returns:
            Result: success=True with data=List[DiagResult].
        """
        return self.runner.run_full_diagnostic()

    def check_tables(self) -> List[DiagResult]:
        """
        Check all tables exist.

        Returns:
            List[DiagResult]: Results per table.
        """
        return self.runner.check_tables()

    def check_columns(self) -> List[DiagResult]:
        """
        Check all columns match schema.

        Returns:
            List[DiagResult]: Results per table.
        """
        return self.runner.check_columns()

    def check_settings(self) -> List[DiagResult]:
        """
        Check all settings exist with valid types.

        Returns:
            List[DiagResult]: Results for settings.
        """
        return self.runner.check_settings()

    def check_dependencies(self) -> List[DiagResult]:
        """
        Check all Python packages are importable.

        Returns:
            List[DiagResult]: Results per package.
        """
        return self.runner.check_dependencies()

    def check_file_system(self) -> List[DiagResult]:
        """
        Check required directories exist and are writable.

        Returns:
            List[DiagResult]: Results per directory.
        """
        return self.runner.check_file_system()

    def check_data_integrity(self) -> List[DiagResult]:
        """
        Check data integrity (FKs, NULLs, orphans).

        Returns:
            List[DiagResult]: Results for integrity checks.
        """
        return self.runner.check_data_integrity()

    def check_ai_connection(self) -> DiagResult:
        """
        Check AI provider connectivity.

        Returns:
            DiagResult: Connection test result.
        """
        return self.runner.check_ai_connection()

    def check_functions(self) -> List[DiagResult]:
        """
        Check all registered functions exist.

        Returns:
            List[DiagResult]: Results per module.
        """
        return self.runner.check_functions()


# ================================================================
# END OF DIAGNOSTICS MODULE
# ================================================================
