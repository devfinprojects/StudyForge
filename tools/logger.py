"""
StudyForge Logger Module (M32)
==============================
Centralized logging system that writes to both console and database.
Provides the standardized Result dataclass used by ALL modules.

Dependencies: M03 (constants)
Note: M20 (db_manager) is injected AFTER initialization.
      Logger starts in console-only mode, then upgrades to DB+console.

Layer: Foundation (Level 1)
Author: StudyForge Team
Version: 1.3.0
"""

# ============================================================
# STANDARD LIBRARY IMPORTS
# ============================================================
import json
import traceback
import threading
from enum import Enum
from datetime import datetime
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Union


# ============================================================
# STUDYFORGE IMPORTS (Level 0 only)
# ============================================================
from config.constants import (
    MODULE_NAMES,
    LogLevels,
    TABLE_NAMES,
    APP_NAME,
    APP_VERSION,
)


# ============================================================
# MODULE IDENTITY
# ============================================================
MODULE_NAME = "logger"
MODULE_ID = "M32"


# ============================================================
# RESULT DATACLASS (Used by ALL modules)
# ============================================================

@dataclass
class Result:
    """
    Standardized return object for all operations across StudyForge.

    Every function that performs an operation (create, update, delete,
    import, export, etc.) returns a Result object. Pure getters may
    return raw data directly.

    Attributes:
        success: Whether the operation completed successfully.
        data: The return data (any type). None if no data to return.
        error: Human-readable error message. Empty string if no error.
        error_code: Machine-readable error code from ERROR_CODES. Empty if no error.
        warnings: List of non-fatal warning messages.

    Usage:
        result = some_operation()
        if result.success:
            process(result.data)
        else:
            handle_error(result.error, result.error_code)
    """
    success: bool
    data: Any = None
    error: str = ""
    error_code: str = ""
    warnings: List[str] = field(default_factory=list)

    def __str__(self) -> str:
        """Human-readable string representation."""
        if self.success:
            warning_str = f" (warnings: {len(self.warnings)})" if self.warnings else ""
            return f"Result(success=True{warning_str})"
        else:
            return f"Result(success=False, error='{self.error}', code='{self.error_code}')"

    def __repr__(self) -> str:
        """Detailed representation for debugging."""
        return (
            f"Result(success={self.success}, data={type(self.data).__name__}, "
            f"error='{self.error}', error_code='{self.error_code}', "
            f"warnings={self.warnings})"
        )

    def add_warning(self, warning: str) -> None:
        """
        Add a warning message to the result.

        Args:
            warning: Warning message string to add.
        """
        self.warnings.append(warning)

    @property
    def has_warnings(self) -> bool:
        """Check if result has any warnings."""
        return len(self.warnings) > 0


# ============================================================
# LOG LEVEL PRIORITY (for filtering)
# ============================================================

LOG_LEVEL_PRIORITY = {
    LogLevels.DEBUG.value: 0,
    LogLevels.INFO.value: 1,
    LogLevels.WARNING.value: 2,
    LogLevels.ERROR.value: 3,
    LogLevels.CRITICAL.value: 4,
}


# ============================================================
# CONSOLE COLOR CODES (for terminal output)
# ============================================================

CONSOLE_COLORS = {
    LogLevels.DEBUG.value: "\033[36m",      # Cyan
    LogLevels.INFO.value: "\033[32m",       # Green
    LogLevels.WARNING.value: "\033[33m",    # Yellow
    LogLevels.ERROR.value: "\033[31m",      # Red
    LogLevels.CRITICAL.value: "\033[35m",   # Magenta
}

CONSOLE_RESET = "\033[0m"
CONSOLE_BOLD = "\033[1m"
CONSOLE_DIM = "\033[2m"


# ============================================================
# APP LOGGER CLASS
# ============================================================

class AppLogger:
    """
    Centralized logging system for StudyForge.

    Operates in two modes:
    1. Console-only mode (before DB is available)
    2. DB + Console mode (after DB manager is injected)

    Thread-safe: uses threading.Lock for all write operations.

    Usage:
        logger = AppLogger()                    # Console-only
        logger.init_db(db_manager)              # Upgrade to DB+console
        logger.info("module", "function", "message")
        logger.error("module", "function", "error", {"key": "value"})
    """

    def __init__(self) -> None:
        """
        Initialize logger in console-only mode.

        DB logging is enabled later via init_db() once the
        database manager is available during startup.
        """
        self._db_manager = None
        self._db_available = False
        self._lock = threading.Lock()
        self._min_level = LogLevels.INFO.value
        self._console_enabled = True
        self._db_write_failures = 0
        self._max_db_failures = 5
        self._initialized = False

        # Buffer for logs before DB is available
        self._pre_db_buffer: List[Dict] = []
        self._buffer_max_size = 100

        self._log_to_console(
            LogLevels.DEBUG.value,
            MODULE_NAME,
            "__init__",
            f"{APP_NAME} Logger initialized (console-only mode)"
        )

    def init_db(self, db_manager) -> Result:
        """
        Upgrade logger to DB+console mode by injecting the DB manager.

        Called during startup after DB connection is established.
        Flushes any buffered pre-DB log entries to the database.

        Args:
            db_manager: Instance of DBManager (M20) with active connection.

        Returns:
            Result: Success if DB logging enabled, failure if DB not connected.
        """
        self._log_to_console(
            LogLevels.DEBUG.value,
            MODULE_NAME,
            "init_db",
            "Initializing DB logging"
        )

        try:
            if db_manager is None:
                return Result(
                    success=False,
                    error="DB manager is None",
                    error_code="DB_CONNECTION_ERROR"
                )

            self._db_manager = db_manager
            self._db_available = True
            self._db_write_failures = 0
            self._initialized = True

            # Flush buffered logs to DB
            flushed_count = self._flush_buffer()

            self._log_to_console(
                LogLevels.INFO.value,
                MODULE_NAME,
                "init_db",
                f"DB logging enabled. Flushed {flushed_count} buffered entries."
            )

            return Result(success=True, data={"flushed": flushed_count})

        except Exception as e:
            error_msg = f"Failed to initialize DB logging: {str(e)}"
            self._log_to_console(
                LogLevels.ERROR.value,
                MODULE_NAME,
                "init_db",
                error_msg
            )
            return Result(
                success=False,
                error=error_msg,
                error_code="DB_CONNECTION_ERROR"
            )

    def set_level(self, level: str) -> None:
        """
        Set minimum log level for output.

        Messages below this level are silently discarded.

        Args:
            level: One of DEBUG, INFO, WARNING, ERROR, CRITICAL.
        """
        if level in LOG_LEVEL_PRIORITY:
            self._min_level = level
            self._log_to_console(
                LogLevels.DEBUG.value,
                MODULE_NAME,
                "set_level",
                f"Log level set to {level}"
            )
        else:
            self._log_to_console(
                LogLevels.WARNING.value,
                MODULE_NAME,
                "set_level",
                f"Invalid log level: {level}. Keeping {self._min_level}"
            )

    def set_console_enabled(self, enabled: bool) -> None:
        """
        Enable or disable console output.

        Args:
            enabled: True to enable console logging, False to disable.
        """
        self._console_enabled = enabled

    # --------------------------------------------------------
    # MAIN LOG METHOD
    # --------------------------------------------------------

    def log(
        self,
        level: str,
        module: str,
        function: str,
        message: str,
        details: Optional[Dict] = None
    ) -> None:
        """
        Write a log entry to console and database.

        This is the core logging method. All shortcut methods
        (debug, info, warning, error, critical) call this.

        Args:
            level: Log level string (DEBUG/INFO/WARNING/ERROR/CRITICAL).
            module: Source module name (e.g., "import_engine").
            function: Source function name (e.g., "parse_pdf").
            message: Human-readable log message.
            details: Optional dict with extra data (serialized to JSON).

        Thread-safe: Uses lock for DB writes.
        Fallback: If DB write fails, logs to console only.
        """
        # Check minimum level
        if not self._should_log(level):
            return

        timestamp = self._get_timestamp()
        details_json = self._serialize_details(details)

        # Always try console first (fast, no failure risk)
        if self._console_enabled:
            self._log_to_console(level, module, function, message, details)

        # Then try DB write
        if self._db_available:
            self._log_to_db(timestamp, level, module, function, message, details_json)
        else:
            # Buffer for later flush
            self._buffer_log(timestamp, level, module, function, message, details_json)

    # --------------------------------------------------------
    # SHORTCUT METHODS
    # --------------------------------------------------------

    def debug(
        self,
        module: str,
        function: str,
        message: str,
        details: Optional[Dict] = None
    ) -> None:
        """
        Log a DEBUG level message.

        Used for: Detailed flow tracing, variable values, entry/exit points.

        Args:
            module: Source module name.
            function: Source function name.
            message: Debug message.
            details: Optional extra data dict.
        """
        self.log(LogLevels.DEBUG.value, module, function, message, details)

    def info(
        self,
        module: str,
        function: str,
        message: str,
        details: Optional[Dict] = None
    ) -> None:
        """
        Log an INFO level message.

        Used for: Normal operations like import started, session created,
        settings changed, mode entered.

        Args:
            module: Source module name.
            function: Source function name.
            message: Info message.
            details: Optional extra data dict.
        """
        self.log(LogLevels.INFO.value, module, function, message, details)

    def warning(
        self,
        module: str,
        function: str,
        message: str,
        details: Optional[Dict] = None
    ) -> None:
        """
        Log a WARNING level message.

        Used for: Recoverable issues like missing optional config,
        near limits, deprecated usage, fallback behavior triggered.

        Args:
            module: Source module name.
            function: Source function name.
            message: Warning message.
            details: Optional extra data dict.
        """
        self.log(LogLevels.WARNING.value, module, function, message, details)

    def error(
        self,
        module: str,
        function: str,
        message: str,
        details: Optional[Dict] = None
    ) -> None:
        """
        Log an ERROR level message.

        Used for: Failures that stop an operation but not the app.
        Import failed, DB query error, API timeout, file not found.

        Args:
            module: Source module name.
            function: Source function name.
            message: Error message.
            details: Optional extra data dict (should include traceback).
        """
        self.log(LogLevels.ERROR.value, module, function, message, details)

    def critical(
        self,
        module: str,
        function: str,
        message: str,
        details: Optional[Dict] = None
    ) -> None:
        """
        Log a CRITICAL level message.

        Used for: System-level failures that threaten app stability.
        DB corruption, schema mismatch, unhandled exceptions,
        data integrity violations.

        Args:
            module: Source module name.
            function: Source function name.
            message: Critical message.
            details: Optional extra data dict (should include traceback).
        """
        self.log(LogLevels.CRITICAL.value, module, function, message, details)

    # --------------------------------------------------------
    # LOG WITH EXCEPTION (convenience)
    # --------------------------------------------------------

    def log_exception(
        self,
        module: str,
        function: str,
        message: str,
        exception: Exception,
        level: str = LogLevels.ERROR.value
    ) -> None:
        """
        Log an exception with full traceback.

        Convenience method that automatically captures the traceback
        and includes it in the log details.

        Args:
            module: Source module name.
            function: Source function name.
            message: Description of what was happening when the error occurred.
            exception: The caught exception object.
            level: Log level (default ERROR, use CRITICAL for severe).
        """
        tb_str = traceback.format_exc()
        details = {
            "exception_type": type(exception).__name__,
            "exception_message": str(exception),
            "traceback": tb_str,
        }
        full_message = f"{message}: {type(exception).__name__}: {str(exception)}"
        self.log(level, module, function, full_message, details)

    # --------------------------------------------------------
    # QUERY LOGS
    # --------------------------------------------------------

    def get_logs(
        self,
        level: Optional[str] = None,
        module: Optional[str] = None,
        function: Optional[str] = None,
        limit: int = 100,
        since: Optional[str] = None,
        search: Optional[str] = None
    ) -> List[Dict]:
        """
        Query log entries from the database.

        Args:
            level: Filter by log level (exact match). None = all levels.
            module: Filter by module name (exact match). None = all modules.
            function: Filter by function name (exact match). None = all functions.
            limit: Maximum number of entries to return. Default 100.
            since: ISO timestamp - only return logs after this time. None = no filter.
            search: Search string to match against message field. None = no search.

        Returns:
            List of log entry dicts, ordered by timestamp descending (newest first).
            Returns empty list if DB not available.
        """
        if not self._db_available or self._db_manager is None:
            return []

        try:
            query = f"SELECT * FROM {TABLE_NAMES['app_log']} WHERE 1=1"
            params = []

            if level is not None:
                query += " AND level = ?"
                params.append(level)

            if module is not None:
                query += " AND module = ?"
                params.append(module)

            if function is not None:
                query += " AND function = ?"
                params.append(function)

            if since is not None:
                query += " AND timestamp >= ?"
                params.append(since)

            if search is not None:
                query += " AND message LIKE ?"
                params.append(f"%{search}%")

            query += " ORDER BY timestamp DESC LIMIT ?"
            params.append(limit)

            result = self._db_manager.fetch_all(query, tuple(params))
            return result if result else []

        except Exception as e:
            self._log_to_console(
                LogLevels.ERROR.value,
                MODULE_NAME,
                "get_logs",
                f"Failed to query logs: {str(e)}"
            )
            return []

    def get_log_counts(self) -> Dict[str, int]:
        """
        Get count of log entries per level.

        Returns:
            Dict mapping level name to count.
            Example: {"DEBUG": 150, "INFO": 89, "WARNING": 12, "ERROR": 3, "CRITICAL": 0}
        """
        if not self._db_available or self._db_manager is None:
            return {level: 0 for level in LOG_LEVEL_PRIORITY}

        try:
            query = f"""
                SELECT level, COUNT(*) as count
                FROM {TABLE_NAMES['app_log']}
                GROUP BY level
            """
            rows = self._db_manager.fetch_all(query)
            counts = {level: 0 for level in LOG_LEVEL_PRIORITY}
            if rows:
                for row in rows:
                    counts[row["level"]] = row["count"]
            return counts

        except Exception:
            return {level: 0 for level in LOG_LEVEL_PRIORITY}

    # --------------------------------------------------------
    # CLEAR LOGS
    # --------------------------------------------------------

    def clear_logs(
        self,
        before_date: Optional[str] = None,
        level: Optional[str] = None
    ) -> Result:
        """
        Delete old log entries from the database.

        Args:
            before_date: ISO timestamp. Delete logs older than this.
                        If None, deletes ALL logs matching level filter.
            level: Only delete logs of this level. None = all levels.

        Returns:
            Result with data containing count of deleted entries.
        """
        if not self._db_available or self._db_manager is None:
            return Result(
                success=False,
                error="DB not available for log cleanup",
                error_code="DB_CONNECTION_ERROR"
            )

        try:
            query = f"DELETE FROM {TABLE_NAMES['app_log']} WHERE 1=1"
            params = []

            if before_date is not None:
                query += " AND timestamp < ?"
                params.append(before_date)

            if level is not None:
                query += " AND level = ?"
                params.append(level)

            with self._lock:
                result = self._db_manager.execute(query, tuple(params))

            if result.success:
                deleted_count = result.data.rowcount if result.data else 0
                self.info(
                    MODULE_NAME,
                    "clear_logs",
                    f"Cleared {deleted_count} log entries",
                    {"before_date": before_date, "level": level}
                )
                return Result(success=True, data={"deleted": deleted_count})
            else:
                return Result(
                    success=False,
                    error=f"Failed to clear logs: {result.error}",
                    error_code="DB_QUERY_ERROR"
                )

        except Exception as e:
            return Result(
                success=False,
                error=f"Error clearing logs: {str(e)}",
                error_code="DB_QUERY_ERROR"
            )

    # --------------------------------------------------------
    # PRIVATE HELPER METHODS
    # --------------------------------------------------------

    def _should_log(self, level: str) -> bool:
        """
        Check if a message at the given level should be logged.

        Args:
            level: Log level to check.

        Returns:
            True if level meets minimum threshold, False otherwise.
        """
        level_priority = LOG_LEVEL_PRIORITY.get(level, 1)
        min_priority = LOG_LEVEL_PRIORITY.get(self._min_level, 1)
        return level_priority >= min_priority

    def _get_timestamp(self) -> str:
        """
        Get current timestamp in ISO 8601 format.

        Returns:
            ISO timestamp string: YYYY-MM-DDTHH:MM:SS
        """
        return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")

    def _serialize_details(self, details: Optional[Dict]) -> str:
        """
        Serialize details dict to JSON string.

        Handles non-serializable values by converting to string.

        Args:
            details: Dict to serialize. None → '{}'.

        Returns:
            JSON string representation of details.
        """
        if details is None:
            return "{}"

        try:
            # Custom serializer for non-standard types
            def default_serializer(obj):
                if isinstance(obj, (datetime,)):
                    return obj.isoformat()
                if isinstance(obj, Enum):
                    return obj.value
                if isinstance(obj, bytes):
                    return f"<bytes: {len(obj)} bytes>"
                if isinstance(obj, set):
                    return list(obj)
                return str(obj)

            return json.dumps(details, default=default_serializer, ensure_ascii=False)
        except Exception:
            return json.dumps({"raw": str(details)})

    def _log_to_console(
        self,
        level: str,
        module: str,
        function: str,
        message: str,
        details: Optional[Dict] = None
    ) -> None:
        """
        Print formatted log entry to console.

        Format: [TIMESTAMP] [LEVEL] [MODULE.FUNCTION] message

        Args:
            level: Log level string.
            module: Source module name.
            function: Source function name.
            message: Log message.
            details: Optional details (printed if DEBUG level).
        """
        if not self._console_enabled:
            return

        timestamp = self._get_timestamp()
        color = CONSOLE_COLORS.get(level, "")
        reset = CONSOLE_RESET
        dim = CONSOLE_DIM
        bold = CONSOLE_BOLD

        # Format the log line
        formatted = (
            f"{dim}[{timestamp}]{reset} "
            f"{color}{bold}[{level:8s}]{reset} "
            f"{dim}[{module}.{function}]{reset} "
            f"{message}"
        )

        print(formatted)

        # Print details for DEBUG level or ERROR/CRITICAL with details
        if details and level in (LogLevels.DEBUG.value, LogLevels.ERROR.value, LogLevels.CRITICAL.value):
            try:
                details_str = json.dumps(details, indent=2, default=str)
                for line in details_str.split("\n"):
                    print(f"  {dim}{line}{reset}")
            except Exception:
                print(f"  {dim}(details not serializable){reset}")

    def _log_to_db(
        self,
        timestamp: str,
        level: str,
        module: str,
        function: str,
        message: str,
        details_json: str
    ) -> None:
        """
        Write log entry to app_log database table.

        Thread-safe via lock. On failure, falls back to console-only
        and increments failure counter. After max failures, disables
        DB logging to prevent cascade.

        Args:
            timestamp: ISO timestamp string.
            level: Log level string.
            module: Source module name.
            function: Source function name.
            message: Log message.
            details_json: JSON string of details.
        """
        if self._db_write_failures >= self._max_db_failures:
            return

        try:
            query = f"""
                INSERT INTO {TABLE_NAMES['app_log']}
                (timestamp, level, module, function, message, details)
                VALUES (?, ?, ?, ?, ?, ?)
            """
            params = (timestamp, level, module, function, message, details_json)

            with self._lock:
                result = self._db_manager.execute(query, params)

            if not result.success:
                self._db_write_failures += 1
                if self._db_write_failures >= self._max_db_failures:
                    self._log_to_console(
                        LogLevels.WARNING.value,
                        MODULE_NAME,
                        "_log_to_db",
                        f"DB logging disabled after {self._max_db_failures} consecutive failures"
                    )

        except Exception as e:
            self._db_write_failures += 1
            if self._db_write_failures == 1:
                self._log_to_console(
                    LogLevels.WARNING.value,
                    MODULE_NAME,
                    "_log_to_db",
                    f"DB write failed: {str(e)}. Falling back to console."
                )

    def _buffer_log(
        self,
        timestamp: str,
        level: str,
        module: str,
        function: str,
        message: str,
        details_json: str
    ) -> None:
        """
        Buffer a log entry for later DB flush.

        Used when DB is not yet available during early startup.
        Buffer has a maximum size to prevent memory issues.

        Args:
            timestamp: ISO timestamp string.
            level: Log level string.
            module: Source module name.
            function: Source function name.
            message: Log message.
            details_json: JSON string of details.
        """
        if len(self._pre_db_buffer) >= self._buffer_max_size:
            # Drop oldest entry
            self._pre_db_buffer.pop(0)

        self._pre_db_buffer.append({
            "timestamp": timestamp,
            "level": level,
            "module": module,
            "function": function,
            "message": message,
            "details": details_json,
        })

    def _flush_buffer(self) -> int:
        """
        Flush all buffered log entries to the database.

        Called once when DB becomes available via init_db().

        Returns:
            Number of entries successfully flushed.
        """
        if not self._pre_db_buffer:
            return 0

        flushed = 0
        for entry in self._pre_db_buffer:
            try:
                self._log_to_db(
                    entry["timestamp"],
                    entry["level"],
                    entry["module"],
                    entry["function"],
                    entry["message"],
                    entry["details"]
                )
                flushed += 1
            except Exception:
                pass

        self._pre_db_buffer.clear()
        return flushed

    # --------------------------------------------------------
    # STATUS METHODS
    # --------------------------------------------------------

    @property
    def is_db_enabled(self) -> bool:
        """Check if DB logging is currently active."""
        return self._db_available and self._db_write_failures < self._max_db_failures

    @property
    def is_initialized(self) -> bool:
        """Check if logger has been fully initialized with DB."""
        return self._initialized

    @property
    def current_level(self) -> str:
        """Get current minimum log level."""
        return self._min_level

    @property
    def failure_count(self) -> int:
        """Get current DB write failure count."""
        return self._db_write_failures

    def reset_failures(self) -> None:
        """
        Reset DB write failure counter.

        Call this after DB connection is restored to re-enable DB logging.
        """
        self._db_write_failures = 0
        if self._db_manager is not None:
            self._db_available = True
            self._log_to_console(
                LogLevels.INFO.value,
                MODULE_NAME,
                "reset_failures",
                "DB logging re-enabled after failure reset"
            )

    def get_status(self) -> Dict:
        """
        Get logger status information.

        Returns:
            Dict with logger state information.
        """
        return {
            "initialized": self._initialized,
            "db_enabled": self.is_db_enabled,
            "db_available": self._db_available,
            "console_enabled": self._console_enabled,
            "min_level": self._min_level,
            "db_write_failures": self._db_write_failures,
            "buffer_size": len(self._pre_db_buffer),
        }


# ============================================================
# GLOBAL LOGGER INSTANCE
# ============================================================
# Single instance used across entire application.
# Created at import time in console-only mode.
# Upgraded to DB+console via init_db() during startup.

_global_logger: Optional[AppLogger] = None


def get_logger() -> AppLogger:
    """
    Get the global AppLogger instance.

    Creates the instance on first call (singleton pattern).
    All modules should use this to get the logger:

        from tools.logger import get_logger
        logger = get_logger()
        logger.info("my_module", "my_function", "Hello!")

    Returns:
        The global AppLogger instance.
    """
    global _global_logger
    if _global_logger is None:
        _global_logger = AppLogger()
    return _global_logger


def reset_logger() -> None:
    """
    Reset the global logger instance.

    Used during testing and system reset.
    Creates a fresh logger in console-only mode.
    """
    global _global_logger
    _global_logger = AppLogger()


# ============================================================
# CONVENIENCE FUNCTIONS (module-level shortcuts)
# ============================================================

def log_debug(module: str, function: str, message: str, details: Optional[Dict] = None) -> None:
    """Module-level shortcut for DEBUG logging."""
    get_logger().debug(module, function, message, details)


def log_info(module: str, function: str, message: str, details: Optional[Dict] = None) -> None:
    """Module-level shortcut for INFO logging."""
    get_logger().info(module, function, message, details)


def log_warning(module: str, function: str, message: str, details: Optional[Dict] = None) -> None:
    """Module-level shortcut for WARNING logging."""
    get_logger().warning(module, function, message, details)


def log_error(module: str, function: str, message: str, details: Optional[Dict] = None) -> None:
    """Module-level shortcut for ERROR logging."""
    get_logger().error(module, function, message, details)


def log_critical(module: str, function: str, message: str, details: Optional[Dict] = None) -> None:
    """Module-level shortcut for CRITICAL logging."""
    get_logger().critical(module, function, message, details)


def log_exception(
    module: str,
    function: str,
    message: str,
    exception: Exception,
    level: str = LogLevels.ERROR.value
) -> None:
    """Module-level shortcut for exception logging with traceback."""
    get_logger().log_exception(module, function, message, exception, level)


# ============================================================
# END OF LOGGER MODULE
# ============================================================