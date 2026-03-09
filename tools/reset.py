"""
StudyForge - Reset Module (M31)

Purpose: System reset functionality including full reset, data-only reset,
         and settings-only reset. Provides safe reset operations with backup
         creation before any destructive actions.

Dependencies:
    - M20 (db_manager)       - Database operations
    - M21 (schema)           - Table creation and verification
    - M02 (settings_manager) - Settings CRUD and defaults
    - M22 (backup_manager)   - Backup creation before reset
    - M03 (constants)        - Enums, defaults, table names
    - M32 (logger)           - Centralized logging

Layer: Tools (Level 8)
"""

import os
import shutil
import traceback
from datetime import datetime
from pathlib import Path
from dataclasses import dataclass, field
from typing import Any, List, Optional, Dict

from config import constants as C

MODULE_NAME = "reset"


# =============================================================================
# STANDARDIZED RETURN TYPES
# =============================================================================

@dataclass
class Result:
    """Standardized return object for all operations."""
    success: bool
    data: Any = None
    error: str = ""
    error_code: str = ""
    warnings: List[str] = field(default_factory=list)


@dataclass
class ResetStats:
    """Statistics collected before reset for audit logging."""
    total_topics: int = 0
    total_subtopics: int = 0
    total_content_blocks: int = 0
    total_questions: int = 0
    total_books: int = 0
    total_exam_sessions: int = 0
    total_flashcard_sessions: int = 0
    total_annotations: int = 0
    total_concepts: int = 0
    total_import_records: int = 0
    total_study_streak_days: int = 0
    total_log_entries: int = 0
    db_size_mb: float = 0.0
    backup_created: bool = False
    backup_path: str = ""
    reset_type: str = ""
    reset_timestamp: str = ""

    def to_dict(self) -> Dict:
        """Convert to dictionary for serialization and logging."""
        return {
            'total_topics': self.total_topics,
            'total_subtopics': self.total_subtopics,
            'total_content_blocks': self.total_content_blocks,
            'total_questions': self.total_questions,
            'total_books': self.total_books,
            'total_exam_sessions': self.total_exam_sessions,
            'total_flashcard_sessions': self.total_flashcard_sessions,
            'total_annotations': self.total_annotations,
            'total_concepts': self.total_concepts,
            'total_import_records': self.total_import_records,
            'total_study_streak_days': self.total_study_streak_days,
            'total_log_entries': self.total_log_entries,
            'db_size_mb': self.db_size_mb,
            'backup_created': self.backup_created,
            'backup_path': self.backup_path,
            'reset_type': self.reset_type,
            'reset_timestamp': self.reset_timestamp,
        }


# =============================================================================
# RESET MANAGER CLASS
# =============================================================================

class ResetManager:
    """
    Manages all reset operations for the StudyForge system.

    Three reset levels:
        1. Full Reset       — Deletes everything, recreates from scratch
        2. Data-Only Reset  — Keeps settings, clears all study data
        3. Settings-Only    — Resets settings to defaults, keeps data

    All destructive operations create a safety backup first.
    Confirmation strings must match exactly to prevent accidental resets.
    """

    FULL_RESET_CONFIRMATION = "RESET"
    DATA_RESET_CONFIRMATION = "RESET_DATA"

    # Data tables ordered for FK-safe deletion (children before parents)
    DATA_TABLES_DELETE_ORDER = [
        'exam_answers', 'book_annotations', 'flashcard_sessions',
        'exam_sessions', 'learning_progress', 'cross_references',
        'concepts', 'content_blocks', 'questions', 'study_streaks',
        'import_history', 'subtopics', 'topics', 'library_books',
        'diagnostics_results', 'change_log', 'app_log',
    ]

    SYSTEM_TABLES = ['settings']

    PROTECTED_TOPIC_ID = 1
    PROTECTED_TOPIC_NAME = "General"
    PROTECTED_SUBTOPIC_ID = 1
    PROTECTED_SUBTOPIC_NAME = "Uncategorized"
    DEFAULT_TOPIC_COLOR = "#4A90D9"

    def __init__(self, db_manager=None, schema_manager=None,
                 settings_manager=None, backup_manager=None, logger=None):
        """
        Initialize ResetManager with required dependencies.

        Args:
            db_manager: Database manager instance (M20)
            schema_manager: Schema manager instance (M21)
            settings_manager: Settings manager instance (M02)
            backup_manager: Backup manager instance (M22)
            logger: Logger instance (M32)
        """
        self._db = db_manager
        self._schema = schema_manager
        self._settings = settings_manager
        self._backup = backup_manager
        self._logger = logger
        self._is_resetting = False
        self._last_reset_stats: Optional[ResetStats] = None

    # =========================================================================
    # LOGGING HELPER
    # =========================================================================

    def _log(self, level: str, function: str, message: str,
             details: Optional[Dict] = None) -> None:
        """Log via centralized logger, fall back to print."""
        if self._logger:
            try:
                self._logger.log(level, MODULE_NAME, function, message, details)
                return
            except Exception:
                pass
        print(f"[{level}] [{MODULE_NAME}.{function}] {message}")

    # =========================================================================
    # PUBLIC RESET OPERATIONS
    # =========================================================================

    def full_reset(self, confirmation: str) -> Result:
        """
        Complete system reset — deletes ALL data and settings.

        Flow:
            1. Validate confirmation == "RESET"
            2. Collect pre-reset statistics
            3. Create safety backup (pre-reset-{timestamp})
            4. Close DB → delete DB file → reconnect (new file)
            5. Recreate all tables via schema manager
            6. Reset settings to defaults, set system_initialized=false
            7. Insert default data (General topic, Uncategorized subtopic)
            8. Ensure required directories exist
            9. Log and return stats

        Args:
            confirmation: Must be exactly "RESET"

        Returns:
            Result with reset statistics on success

        Side Effects:
            Creates backup, deletes and recreates database,
            sets system_initialized=false (triggers wizard on next launch)
        """
        self._log("DEBUG", "full_reset", "Entered")

        validation = self._validate_confirmation(
            confirmation, self.FULL_RESET_CONFIRMATION)
        if not validation.success:
            return validation

        if self._is_resetting:
            return Result(success=False, error="Reset already in progress",
                          error_code="RESET_IN_PROGRESS")

        self._is_resetting = True
        try:
            # Collect stats before destruction
            stats = self._collect_pre_reset_stats("full_reset")

            # Safety backup
            backup_result = self._create_pre_reset_backup("full-reset")
            stats.backup_created = backup_result.success
            stats.backup_path = backup_result.data or ""
            if not backup_result.success:
                self._log("WARNING", "full_reset",
                          f"Backup failed (proceeding): {backup_result.error}")

            # Close connection
            if self._db:
                try:
                    self._db.disconnect()
                except Exception as e:
                    self._log("WARNING", "full_reset",
                              f"Disconnect warning: {e}")

            # Delete database file
            db_path = self._get_db_path()
            del_result = self._delete_database_file(db_path)
            if not del_result.success:
                self._try_reconnect()
                self._is_resetting = False
                return del_result

            # Reconnect (creates new empty database)
            recon = self._try_reconnect()
            if not recon.success:
                self._is_resetting = False
                return Result(success=False,
                              error=f"Reconnect failed: {recon.error}",
                              error_code="RECONNECT_FAILED")

            # Recreate all tables
            schema_res = self._recreate_tables(all_tables=True)
            if not schema_res.success:
                self._is_resetting = False
                return schema_res

            # Reset settings to defaults
            self._reset_all_settings_to_defaults()

            # Set system_initialized = false
            self._write_setting('system_initialized', 'false')

            # Insert default data
            self._insert_default_data()

            # Ensure directories
            self._ensure_directories()

            # Finalize
            stats.reset_timestamp = datetime.now().isoformat()
            self._log("INFO", "full_reset",
                      "Full system reset completed", stats.to_dict())
            self._record_change_log("Full system reset performed")

            self._last_reset_stats = stats
            self._is_resetting = False

            return Result(success=True, data=stats.to_dict())

        except Exception as e:
            self._is_resetting = False
            tb = traceback.format_exc()
            self._log("CRITICAL", "full_reset", f"Unexpected: {e}",
                      {"traceback": tb})
            self._try_reconnect()
            return Result(success=False, error=str(e),
                          error_code="UNEXPECTED_ERROR")

    def reset_data_only(self, confirmation: str) -> Result:
        """
        Reset all study data while preserving settings.

        Flow:
            1. Validate confirmation == "RESET_DATA"
            2. Collect pre-reset statistics
            3. Create safety backup
            4. Drop all data tables (keep settings)
            5. Recreate data tables
            6. Insert default data
            7. Clean import cache
            8. Log and return stats

        Args:
            confirmation: Must be exactly "RESET_DATA"

        Returns:
            Result with reset statistics on success

        Side Effects:
            All study data deleted, settings preserved,
            default topic/subtopic recreated
        """
        self._log("DEBUG", "reset_data_only", "Entered")

        validation = self._validate_confirmation(
            confirmation, self.DATA_RESET_CONFIRMATION)
        if not validation.success:
            return validation

        if self._is_resetting:
            return Result(success=False, error="Reset already in progress",
                          error_code="RESET_IN_PROGRESS")

        self._is_resetting = True
        warnings = []

        try:
            stats = self._collect_pre_reset_stats("data_only")

            # Safety backup
            backup_result = self._create_pre_reset_backup("data-reset")
            stats.backup_created = backup_result.success
            stats.backup_path = backup_result.data or ""
            if not backup_result.success:
                warnings.append(f"Backup failed: {backup_result.error}")

            # Drop data tables
            drop_res = self._drop_data_tables()
            if not drop_res.success:
                self._is_resetting = False
                return drop_res

            # Recreate data tables (settings untouched)
            schema_res = self._recreate_tables(all_tables=True)
            if not schema_res.success:
                self._is_resetting = False
                return schema_res

            # Insert default data
            self._insert_default_data()

            # Clean import cache
            cache_res = self._clean_import_cache()
            if not cache_res.success:
                warnings.append(f"Cache cleanup: {cache_res.error}")

            stats.reset_timestamp = datetime.now().isoformat()
            self._log("INFO", "reset_data_only",
                      "Data-only reset completed", stats.to_dict())
            self._record_change_log("Data-only reset performed")

            self._last_reset_stats = stats
            self._is_resetting = False

            return Result(success=True, data=stats.to_dict(),
                          warnings=warnings)

        except Exception as e:
            self._is_resetting = False
            tb = traceback.format_exc()
            self._log("CRITICAL", "reset_data_only", f"Unexpected: {e}",
                      {"traceback": tb})
            return Result(success=False, error=str(e),
                          error_code="UNEXPECTED_ERROR")

    def reset_settings_only(self) -> Result:
        """
        Reset all settings to default values. Preserves all study data.
        Does NOT require confirmation (non-destructive to study data).

        Preserves: system_initialized (stays true), first_run_date.

        Returns:
            Result with count of reset settings

        Side Effects:
            All settings overwritten with defaults (except system_initialized
            and first_run_date). Theme may change, AI config cleared.
        """
        self._log("DEBUG", "reset_settings_only", "Entered")

        if self._is_resetting:
            return Result(success=False, error="Reset already in progress",
                          error_code="RESET_IN_PROGRESS")

        self._is_resetting = True
        warnings = []

        try:
            defaults = self._get_default_settings()
            if not defaults:
                self._is_resetting = False
                return Result(success=False,
                              error="Could not load default settings",
                              error_code="DEFAULTS_NOT_FOUND")

            preserve_keys = {'system_initialized', 'first_run_date'}
            reset_count = 0
            failed_keys = []

            for key, info in defaults.items():
                if key in preserve_keys:
                    continue

                value = info.get('value', '') if isinstance(info, dict) else info
                try:
                    if self._settings:
                        result = self._settings.set_setting(key, value)
                        if result and result.success:
                            reset_count += 1
                        else:
                            failed_keys.append(key)
                    elif self._db:
                        self._write_setting(key, str(value))
                        reset_count += 1
                    else:
                        failed_keys.append(key)
                except Exception as e:
                    failed_keys.append(key)
                    warnings.append(f"Failed '{key}': {e}")

            # Reload settings cache
            if self._settings:
                try:
                    self._settings.load_all_settings()
                except Exception as e:
                    warnings.append(f"Cache reload failed: {e}")

            self._log("INFO", "reset_settings_only",
                      f"Settings reset: {reset_count} done, "
                      f"{len(failed_keys)} failed")
            self._record_change_log(
                f"Settings reset: {reset_count} restored to defaults")

            self._is_resetting = False

            return Result(
                success=True,
                data={
                    "reset_count": reset_count,
                    "total_settings": len(defaults),
                    "failed_keys": failed_keys,
                    "preserved_keys": list(preserve_keys),
                },
                warnings=warnings
            )

        except Exception as e:
            self._is_resetting = False
            tb = traceback.format_exc()
            self._log("CRITICAL", "reset_settings_only",
                      f"Unexpected: {e}", {"traceback": tb})
            return Result(success=False, error=str(e),
                          error_code="UNEXPECTED_ERROR")

    # =========================================================================
    # PUBLIC QUERY METHODS
    # =========================================================================

    def get_last_reset_stats(self) -> Optional[Dict]:
        """Get statistics from the most recent reset operation."""
        return self._last_reset_stats.to_dict() if self._last_reset_stats else None

    def is_reset_in_progress(self) -> bool:
        """Check if a reset operation is currently running."""
        return self._is_resetting

    def get_reset_info(self) -> Dict:
        """Get descriptions and requirements for each reset mode."""
        return {
            "full_reset": {
                "description": "Delete ALL data and settings. "
                               "Returns to first-run state.",
                "confirmation_required": self.FULL_RESET_CONFIRMATION,
                "creates_backup": True,
                "preserves_settings": False,
                "preserves_data": False,
                "triggers_wizard": True,
            },
            "data_only_reset": {
                "description": "Delete all study data. "
                               "Settings and preferences preserved.",
                "confirmation_required": self.DATA_RESET_CONFIRMATION,
                "creates_backup": True,
                "preserves_settings": True,
                "preserves_data": False,
                "triggers_wizard": False,
            },
            "settings_only_reset": {
                "description": "Reset all settings to defaults. "
                               "Study data preserved.",
                "confirmation_required": None,
                "creates_backup": False,
                "preserves_settings": False,
                "preserves_data": True,
                "triggers_wizard": False,
            },
        }

    def get_current_data_summary(self) -> Dict:
        """Get summary of data that would be affected by reset."""
        self._log("DEBUG", "get_current_data_summary", "Entered")
        return self._collect_pre_reset_stats("summary").to_dict()

    def verify_post_reset_state(self) -> Result:
        """
        Verify system validity after a reset.
        Checks critical tables, default data, settings, and directories.

        Returns:
            Result: success=True if system is valid
        """
        self._log("DEBUG", "verify_post_reset_state", "Entered")

        issues = []
        warnings = []

        if not self._db:
            issues.append("Database manager not available")
        else:
            # Check critical tables
            for table in ['settings', 'topics', 'subtopics',
                          'content_blocks', 'questions']:
                try:
                    if not self._db.table_exists(table):
                        issues.append(f"Missing table: {table}")
                except Exception as e:
                    issues.append(f"Cannot check {table}: {e}")

            # Check default topic
            try:
                row = self._db.fetch_one(
                    "SELECT id FROM topics WHERE id = ?",
                    (self.PROTECTED_TOPIC_ID,))
                if not row:
                    warnings.append("Default 'General' topic missing")
            except Exception:
                warnings.append("Cannot verify default topic")

            # Check default subtopic
            try:
                row = self._db.fetch_one(
                    "SELECT id FROM subtopics WHERE id = ?",
                    (self.PROTECTED_SUBTOPIC_ID,))
                if not row:
                    warnings.append("Default 'Uncategorized' subtopic missing")
            except Exception:
                warnings.append("Cannot verify default subtopic")

        # Check directories
        for dp in [self._get_backup_dir(), self._get_imports_dir()]:
            if not os.path.exists(dp):
                warnings.append(f"Directory missing: {dp}")

        if issues:
            self._log("ERROR", "verify_post_reset_state",
                      f"Verification failed: {issues}")
            return Result(success=False,
                          error="; ".join(issues),
                          error_code="INVALID_POST_RESET_STATE",
                          warnings=warnings)

        self._log("INFO", "verify_post_reset_state", "State verified OK")
        return Result(success=True,
                      data={"status": "valid"},
                      warnings=warnings)

    # =========================================================================
    # PRIVATE HELPERS — VALIDATION
    # =========================================================================

    def _validate_confirmation(self, provided: str,
                               expected: str) -> Result:
        """Validate confirmation string matches expected value exactly."""
        if not provided:
            return Result(
                success=False,
                error=f"Confirmation required. Type '{expected}' to confirm.",
                error_code="EMPTY_CONFIRMATION")

        if provided.strip() != expected:
            self._log("WARNING", "_validate_confirmation",
                      f"Invalid confirmation: '{provided}' != '{expected}'")
            return Result(
                success=False,
                error=f"Invalid confirmation. Type exactly '{expected}'.",
                error_code="INVALID_CONFIRMATION")

        return Result(success=True)

    # =========================================================================
    # PRIVATE HELPERS — STATISTICS
    # =========================================================================

    def _collect_pre_reset_stats(self, reset_type: str) -> ResetStats:
        """Collect current data counts for audit logging before reset."""
        stats = ResetStats(reset_type=reset_type)
        if not self._db:
            return stats

        table_attr_map = {
            'topics': 'total_topics',
            'subtopics': 'total_subtopics',
            'content_blocks': 'total_content_blocks',
            'questions': 'total_questions',
            'library_books': 'total_books',
            'exam_sessions': 'total_exam_sessions',
            'flashcard_sessions': 'total_flashcard_sessions',
            'book_annotations': 'total_annotations',
            'concepts': 'total_concepts',
            'import_history': 'total_import_records',
            'study_streaks': 'total_study_streak_days',
            'app_log': 'total_log_entries',
        }

        for table, attr in table_attr_map.items():
            try:
                row = self._db.fetch_one(
                    f"SELECT COUNT(*) as cnt FROM {table}", ())
                if row:
                    setattr(stats, attr,
                            row.get('cnt', 0) if isinstance(row, dict) else 0)
            except Exception:
                setattr(stats, attr, -1)

        # DB file size
        try:
            db_path = self._get_db_path()
            if os.path.exists(db_path):
                stats.db_size_mb = round(
                    os.path.getsize(db_path) / (1024 * 1024), 2)
        except Exception:
            pass

        return stats

    # =========================================================================
    # PRIVATE HELPERS — BACKUP
    # =========================================================================

    def _create_pre_reset_backup(self, label_prefix: str) -> Result:
        """Create safety backup before destructive operation."""
        self._log("DEBUG", "_create_pre_reset_backup",
                  f"Creating backup: {label_prefix}")

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        label = f"pre-{label_prefix}-{timestamp}"

        if self._backup:
            try:
                result = self._backup.create_backup(label=label)
                if result and result.success:
                    return result
                return Result(success=False,
                              error=result.error if result else "Unknown",
                              error_code="BACKUP_FAILED")
            except Exception as e:
                self._log("WARNING", "_create_pre_reset_backup", str(e))
                return Result(success=False, error=str(e),
                              error_code="BACKUP_EXCEPTION")

        # Manual fallback — direct file copy
        return self._manual_backup_copy(label)

    def _manual_backup_copy(self, label: str) -> Result:
        """Fallback: copy DB file directly when backup_manager unavailable."""
        try:
            db_path = self._get_db_path()
            if not os.path.exists(db_path):
                return Result(success=False, error="DB file not found",
                              error_code="DB_NOT_FOUND")

            backup_dir = self._get_backup_dir()
            os.makedirs(backup_dir, exist_ok=True)

            backup_path = os.path.join(
                backup_dir, f"studyforge_backup_{label}.db")

            # Disconnect for clean copy
            if self._db:
                try:
                    self._db.disconnect()
                except Exception:
                    pass

            shutil.copy2(db_path, backup_path)

            # Reconnect
            if self._db:
                try:
                    self._db.connect()
                except Exception:
                    pass

            # Verify
            if os.path.exists(backup_path):
                if os.path.getsize(db_path) == os.path.getsize(backup_path):
                    return Result(success=True, data=backup_path)
                return Result(success=False, error="Size mismatch",
                              error_code="BACKUP_SIZE_MISMATCH")

            return Result(success=False, error="Backup file not created",
                          error_code="BACKUP_NOT_CREATED")

        except PermissionError:
            return Result(success=False, error="Permission denied",
                          error_code="PERMISSION_DENIED")
        except Exception as e:
            return Result(success=False, error=str(e),
                          error_code="BACKUP_ERROR")

    # =========================================================================
    # PRIVATE HELPERS — DATABASE OPERATIONS
    # =========================================================================

    def _delete_database_file(self, db_path: str) -> Result:
        """Delete the database file and any associated journal/WAL files."""
        self._log("DEBUG", "_delete_database_file", f"Deleting: {db_path}")
        try:
            if os.path.exists(db_path):
                os.remove(db_path)
                # Remove journal/WAL/SHM sidecar files
                for suffix in ['-journal', '-wal', '-shm']:
                    sidecar = db_path + suffix
                    if os.path.exists(sidecar):
                        os.remove(sidecar)
                self._log("INFO", "_delete_database_file", "DB file deleted")
                return Result(success=True)
            else:
                return Result(success=True,
                              warnings=["DB file was already absent"])

        except PermissionError:
            return Result(success=False,
                          error="Permission denied. Close other applications.",
                          error_code="PERMISSION_DENIED")
        except OSError as e:
            return Result(success=False, error=str(e),
                          error_code="OS_ERROR")

    def _try_reconnect(self) -> Result:
        """Attempt to reconnect to the database (creates file if absent)."""
        if not self._db:
            return Result(success=False, error="No DB manager",
                          error_code="NO_DB_MANAGER")
        try:
            result = self._db.connect()
            if result and result.success:
                self._log("INFO", "_try_reconnect", "Reconnected")
                return Result(success=True)
            return Result(success=False,
                          error=result.error if result else "Unknown",
                          error_code="RECONNECT_FAILED")
        except Exception as e:
            return Result(success=False, error=str(e),
                          error_code="RECONNECT_EXCEPTION")

    def _drop_data_tables(self) -> Result:
        """Drop all data tables (preserving settings). FK-safe order."""
        self._log("DEBUG", "_drop_data_tables", "Dropping data tables")

        if not self._db:
            return Result(success=False, error="No DB manager",
                          error_code="NO_DB_MANAGER")

        errors = []
        dropped = []

        try:
            self._db.execute("PRAGMA foreign_keys = OFF", ())

            for table in self.DATA_TABLES_DELETE_ORDER:
                try:
                    self._db.execute(f"DROP TABLE IF EXISTS {table}", ())
                    dropped.append(table)
                except Exception as e:
                    errors.append(f"{table}: {e}")
                    self._log("WARNING", "_drop_data_tables",
                              f"Failed to drop {table}: {e}")

            self._db.execute("PRAGMA foreign_keys = ON", ())

            self._log("INFO", "_drop_data_tables",
                      f"Dropped {len(dropped)} tables, {len(errors)} errors")
            return Result(success=True,
                          data={"dropped": dropped, "errors": errors},
                          warnings=[f"Drop failed: {e}" for e in errors])

        except Exception as e:
            try:
                self._db.execute("PRAGMA foreign_keys = ON", ())
            except Exception:
                pass
            return Result(success=False, error=str(e),
                          error_code="DROP_ERROR")

    def _recreate_tables(self, all_tables: bool = True) -> Result:
        """Recreate tables using schema manager (CREATE IF NOT EXISTS)."""
        self._log("DEBUG", "_recreate_tables",
                  f"Recreating tables (all={all_tables})")

        if self._schema:
            try:
                result = self._schema.create_all_tables()
                if result and result.success:
                    self._log("INFO", "_recreate_tables", "Tables recreated")
                    return Result(success=True)
                return Result(success=False,
                              error=result.error if result else "Unknown",
                              error_code="SCHEMA_FAILED")
            except Exception as e:
                return Result(success=False, error=str(e),
                              error_code="SCHEMA_EXCEPTION")
        else:
            return self._create_tables_from_constants()

    def _create_tables_from_constants(self) -> Result:
        """Fallback: create tables using DDL from constants module."""
        if not self._db:
            return Result(success=False, error="No DB manager",
                          error_code="NO_DB_MANAGER")
        try:
            if hasattr(C, 'TABLE_DDL'):
                for table_name, ddl in C.TABLE_DDL.items():
                    self._db.execute(ddl, ())
                return Result(success=True)

            if hasattr(C, 'COLUMN_SCHEMAS') and hasattr(C, 'TABLE_NAMES'):
                for key, name in C.TABLE_NAMES.items():
                    if not self._db.table_exists(name):
                        cols = C.COLUMN_SCHEMAS.get(key, [])
                        if cols:
                            col_parts = []
                            for c in cols:
                                if isinstance(c, dict):
                                    part = f"{c['name']} {c['type']}"
                                    if c.get('constraints'):
                                        part += f" {c['constraints']}"
                                    if c.get('default') is not None:
                                        d = c['default']
                                        part += f" DEFAULT '{d}'" \
                                            if isinstance(d, str) \
                                            else f" DEFAULT {d}"
                                    col_parts.append(part)
                                else:
                                    col_parts.append(str(c))
                            ddl = (f"CREATE TABLE IF NOT EXISTS {name} "
                                   f"({', '.join(col_parts)})")
                            self._db.execute(ddl, ())
                return Result(success=True)

            return Result(success=False, error="No schema definitions found",
                          error_code="NO_SCHEMAS")
        except Exception as e:
            return Result(success=False, error=str(e),
                          error_code="DDL_ERROR")

    # =========================================================================
    # PRIVATE HELPERS — SETTINGS
    # =========================================================================

    def _reset_all_settings_to_defaults(self) -> Result:
        """Reset all settings to default values."""
        self._log("DEBUG", "_reset_all_settings_to_defaults", "Entered")

        if self._settings:
            try:
                result = self._settings.reset_to_defaults()
                if result and result.success:
                    return result
            except Exception as e:
                self._log("WARNING", "_reset_all_settings_to_defaults",
                          f"Settings manager failed: {e}")

        # Direct fallback
        return self._direct_reset_all_settings()

    def _direct_reset_all_settings(self) -> Result:
        """Directly reset settings via DB when settings_manager unavailable."""
        if not self._db:
            return Result(success=False, error="No DB manager",
                          error_code="NO_DB_MANAGER")
        try:
            defaults = self._get_default_settings()
            if not defaults:
                return Result(success=False, error="No defaults available",
                              error_code="NO_DEFAULTS")

            self._db.execute("DELETE FROM settings", ())

            now = datetime.now().isoformat()
            count = 0
            for key, info in defaults.items():
                if isinstance(info, dict):
                    val = str(info.get('value', ''))
                    dt = info.get('data_type', 'str')
                    cat = info.get('category', 'general')
                    desc = info.get('description', '')
                else:
                    val, dt, cat, desc = str(info), 'str', 'general', ''

                try:
                    self._db.execute(
                        "INSERT INTO settings "
                        "(key,value,data_type,category,description,updated_at) "
                        "VALUES (?,?,?,?,?,?)",
                        (key, val, dt, cat, desc, now))
                    count += 1
                except Exception:
                    pass

            return Result(success=True, data={"reset_count": count})

        except Exception as e:
            return Result(success=False, error=str(e),
                          error_code="DIRECT_RESET_ERROR")

    def _write_setting(self, key: str, value: str) -> None:
        """Write a single setting value directly via DB."""
        if self._settings:
            try:
                self._settings.set_setting(key, value)
                return
            except Exception:
                pass

        if self._db:
            now = datetime.now().isoformat()
            try:
                result = self._db.execute(
                    "UPDATE settings SET value=?, updated_at=? WHERE key=?",
                    (value, now, key))
                # If no rows updated, insert
                if result and hasattr(result, 'data') and result.data:
                    cursor = result.data
                    if hasattr(cursor, 'rowcount') and cursor.rowcount == 0:
                        self._db.execute(
                            "INSERT INTO settings "
                            "(key,value,data_type,category,description,"
                            "updated_at) VALUES (?,?,'str','system','',?)",
                            (key, value, now))
            except Exception as e:
                self._log("WARNING", "_write_setting",
                          f"Write failed for '{key}': {e}")

    def _get_default_settings(self) -> Dict:
        """Load default settings from constants module."""
        if hasattr(C, 'DEFAULT_SETTINGS'):
            return C.DEFAULT_SETTINGS

        # Minimal hardcoded fallback
        return {
            'system_initialized': {'value': 'false', 'data_type': 'bool',
                                   'category': 'system',
                                   'description': 'First-run completed'},
            'system_version': {'value': '1.3.0', 'data_type': 'str',
                               'category': 'system',
                               'description': 'App version'},
            'theme_mode': {'value': 'dark', 'data_type': 'str',
                           'category': 'display',
                           'description': 'Current theme'},
            'font_size': {'value': '14', 'data_type': 'int',
                          'category': 'display',
                          'description': 'Base font size'},
            'ai_provider': {'value': 'off', 'data_type': 'str',
                            'category': 'ai',
                            'description': 'AI provider'},
            'ai_model': {'value': '', 'data_type': 'str',
                         'category': 'ai',
                         'description': 'AI model'},
            'default_timer_sec': {'value': '60', 'data_type': 'int',
                                  'category': 'modes',
                                  'description': 'Timer seconds'},
            'default_question_count': {'value': '20', 'data_type': 'int',
                                       'category': 'modes',
                                       'description': 'Question count'},
            'backup_frequency_hrs': {'value': '24', 'data_type': 'int',
                                     'category': 'system',
                                     'description': 'Backup interval'},
            'backup_max_count': {'value': '10', 'data_type': 'int',
                                 'category': 'system',
                                 'description': 'Max backups'},
            'log_level': {'value': 'INFO', 'data_type': 'str',
                          'category': 'system',
                          'description': 'Log level'},
        }

    # =========================================================================
    # PRIVATE HELPERS — DEFAULT DATA
    # =========================================================================

    def _insert_default_data(self) -> Result:
        """Insert protected default topic and subtopic after reset."""
        self._log("DEBUG", "_insert_default_data", "Inserting defaults")

        if self._schema:
            try:
                result = self._schema.insert_default_data()
                if result and result.success:
                    return result
            except Exception as e:
                self._log("WARNING", "_insert_default_data",
                          f"Schema manager fallback: {e}")

        if not self._db:
            return Result(success=False, error="No DB manager",
                          error_code="NO_DB_MANAGER")

        try:
            now = datetime.now().isoformat()

            self._db.execute(
                "INSERT OR IGNORE INTO topics "
                "(id,name,description,color_code,sort_order,"
                "created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
                (self.PROTECTED_TOPIC_ID, self.PROTECTED_TOPIC_NAME,
                 "Default topic for uncategorized content",
                 self.DEFAULT_TOPIC_COLOR, 0, now, now))

            self._db.execute(
                "INSERT OR IGNORE INTO subtopics "
                "(id,topic_id,name,description,sort_order,mastery_pct,"
                "created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)",
                (self.PROTECTED_SUBTOPIC_ID, self.PROTECTED_TOPIC_ID,
                 self.PROTECTED_SUBTOPIC_NAME,
                 "Default subtopic for unassigned content",
                 0, 0.0, now, now))

            self._log("INFO", "_insert_default_data",
                      "Default topic and subtopic inserted")
            return Result(success=True)

        except Exception as e:
            self._log("ERROR", "_insert_default_data", str(e))
            return Result(success=False, error=str(e),
                          error_code="DEFAULT_DATA_ERROR")

    # =========================================================================
    # PRIVATE HELPERS — FILE SYSTEM
    # =========================================================================

    def _get_db_path(self) -> str:
        """Resolve database file path from constants or db_manager."""
        if hasattr(C, 'DB_FILE_PATH'):
            return str(C.DB_FILE_PATH)
        if self._db and hasattr(self._db, 'db_path'):
            return str(self._db.db_path)
        return os.path.join("data_store", "studyforge.db")

    def _get_backup_dir(self) -> str:
        """Resolve backup directory path."""
        if hasattr(C, 'BACKUPS_DIR'):
            return str(C.BACKUPS_DIR)
        return os.path.join("data_store", "backups")

    def _get_imports_dir(self) -> str:
        """Resolve imports cache directory path."""
        if hasattr(C, 'IMPORTS_DIR'):
            return str(C.IMPORTS_DIR)
        return os.path.join("data_store", "imports")

    def _ensure_directories(self) -> Result:
        """Create required directories if they don't exist."""
        errors = []
        db_dir = os.path.dirname(self._get_db_path()) or "data_store"
        for dir_path in [db_dir, self._get_backup_dir(),
                         self._get_imports_dir()]:
            try:
                os.makedirs(dir_path, exist_ok=True)
            except Exception as e:
                errors.append(f"{dir_path}: {e}")

        if errors:
            return Result(success=False, error="; ".join(errors),
                          error_code="DIR_CREATION_FAILED")
        return Result(success=True)

    def _clean_import_cache(self) -> Result:
        """Remove all files from the imports cache directory."""
        imports_dir = self._get_imports_dir()
        if not os.path.exists(imports_dir):
            return Result(success=True, data={"removed": 0})

        removed = 0
        errors = []
        try:
            for item in os.listdir(imports_dir):
                item_path = os.path.join(imports_dir, item)
                try:
                    if os.path.isfile(item_path):
                        os.remove(item_path)
                        removed += 1
                    elif os.path.isdir(item_path):
                        shutil.rmtree(item_path)
                        removed += 1
                except Exception as e:
                    errors.append(f"{item}: {e}")

            return Result(success=True, data={"removed": removed},
                          warnings=[f"Failed: {e}" for e in errors])

        except Exception as e:
            return Result(success=False, error=str(e),
                          error_code="CACHE_CLEANUP_ERROR")

    # =========================================================================
    # PRIVATE HELPERS — CHANGE LOG
    # =========================================================================

    def _record_change_log(self, summary: str) -> None:
        """Record reset event in the change_log table."""
        if not self._db:
            return
        try:
            now = datetime.now().isoformat()
            self._db.execute(
                "INSERT INTO change_log "
                "(timestamp,change_type,summary,functions_affected,"
                "modules_affected,schema_changes) VALUES (?,?,?,?,?,?)",
                (now, 'config', summary, '["reset"]',
                 '["reset"]', ''))
        except Exception:
            pass  # Change log failure is non-critical


# Create alias for diagnostic compatibility
ResetTool = ResetManager


# =============================================================================
# MODULE-LEVEL CONVENIENCE FUNCTIONS
# =============================================================================

def create_reset_manager(db_manager=None, schema_manager=None,
                         settings_manager=None, backup_manager=None,
                         logger=None) -> ResetManager:
    """Factory function to create a configured ResetManager instance."""
    return ResetManager(
        db_manager=db_manager,
        schema_manager=schema_manager,
        settings_manager=settings_manager,
        backup_manager=backup_manager,
        logger=logger
    )


def full_reset(confirmation: str, db_manager=None, schema_manager=None,
               settings_manager=None, backup_manager=None,
               logger=None) -> Result:
    """Convenience: create manager and execute full reset in one call."""
    mgr = create_reset_manager(db_manager, schema_manager,
                                settings_manager, backup_manager, logger)
    return mgr.full_reset(confirmation)


def reset_data_only(confirmation: str, db_manager=None,
                    schema_manager=None, settings_manager=None,
                    backup_manager=None, logger=None) -> Result:
    """Convenience: create manager and execute data-only reset."""
    mgr = create_reset_manager(db_manager, schema_manager,
                                settings_manager, backup_manager, logger)
    return mgr.reset_data_only(confirmation)


def reset_settings_only(settings_manager=None, db_manager=None,
                        logger=None) -> Result:
    """Convenience: create manager and execute settings-only reset."""
    mgr = create_reset_manager(db_manager=db_manager,
                                settings_manager=settings_manager,
                                logger=logger)
    return mgr.reset_settings_only()