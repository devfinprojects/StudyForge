"""
StudyPilot DB Manager Module (M20)
===================================
SQLite database connection, query execution, and transaction management.
Single point of database access for the entire application.

Dependencies: M03 (constants), M32 (logger)
Layer: Foundation (Level 1)

Features:
- Thread-safe operations via threading.Lock
- WAL journal mode for better concurrency
- Foreign key enforcement enabled
- Row factory returns dict-like rows
- Auto-creates database directory if missing
- Retry logic for locked database scenarios
- Transaction support (begin/commit/rollback)

Author: StudyPilot Team
Version: 1.3.0
"""

# ============================================================
# STANDARD LIBRARY IMPORTS
# ============================================================
import os
import sqlite3
import threading
import time
from pathlib import Path
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple, Union


# ============================================================
# STUDYPILOT IMPORTS (Level 0-1)
# ============================================================
from config.constants import (
    MODULE_NAMES,
    APP_NAME,
    DB_FILENAME,
    DB_DIR,
    DB_MAX_RETRIES,
    DB_RETRY_DELAY_MS,
    TABLE_NAMES,
)
from tools.logger import get_logger, Result


# ============================================================
# MODULE IDENTITY
# ============================================================
MODULE_NAME = "db_manager"
MODULE_ID = "M20"


# ============================================================
# DB MANAGER CLASS
# ============================================================

class DBManager:
    """
    SQLite database manager for StudyPilot.

    Provides all database operations: connect, disconnect, execute,
    fetch, and transaction management. Thread-safe via Lock.

    This is the ONLY class that directly touches SQLite.
    All other modules access the database through this class.

    Usage:
        db = DBManager()
        result = db.connect()
        if result.success:
            rows = db.fetch_all("SELECT * FROM topics")
            db.execute("INSERT INTO topics (name) VALUES (?)", ("Physics",))
            db.disconnect()
    """

    def __init__(self, db_path: Optional[str] = None) -> None:
        """
        Initialize DB Manager with database path.

        Does NOT connect automatically. Call connect() explicitly.

        Args:
            db_path: Full path to SQLite database file.
                    If None, uses default: data_store/studyforge.db
        """
        self._logger = get_logger()
        self._logger.debug(MODULE_NAME, "__init__", "Initializing DB Manager")

        # Set database path
        if db_path is None:
            self._db_path = os.path.join(DB_DIR, DB_FILENAME)
        else:
            self._db_path = db_path

        # Connection state
        self._connection: Optional[sqlite3.Connection] = None
        self._connected = False

        # Thread safety
        self._lock = threading.Lock()

        # Transaction state
        self._in_transaction = False

        self._logger.debug(
            MODULE_NAME,
            "__init__",
            f"DB Manager initialized with path: {self._db_path}"
        )

    # --------------------------------------------------------
    # CONNECTION MANAGEMENT
    # --------------------------------------------------------

    def connect(self) -> Result:
        """
        Open connection to SQLite database.

        Creates the database directory and file if they don't exist.
        Configures WAL journal mode and enables foreign keys.

        Returns:
            Result: success=True if connected, success=False with error details.

        Side Effects:
            - Creates data_store/ directory if missing
            - Creates studyforge.db file if missing
            - Sets WAL journal mode
            - Enables foreign key constraints
        """
        self._logger.debug(MODULE_NAME, "connect", "Attempting database connection")

        try:
            # Create directory if it doesn't exist
            db_dir = os.path.dirname(self._db_path)
            if db_dir and not os.path.exists(db_dir):
                os.makedirs(db_dir, exist_ok=True)
                self._logger.info(
                    MODULE_NAME,
                    "connect",
                    f"Created database directory: {db_dir}"
                )

            # Check if this is a new database
            is_new_db = not os.path.exists(self._db_path)

            # Open connection
            self._connection = sqlite3.connect(
                self._db_path,
                check_same_thread=False,
                timeout=30.0
            )

            # Enable row factory for dict-like access
            self._connection.row_factory = sqlite3.Row

            # Configure database settings
            self._configure_connection()

            self._connected = True

            if is_new_db:
                self._logger.info(
                    MODULE_NAME,
                    "connect",
                    f"New database created at: {self._db_path}"
                )
            else:
                self._logger.info(
                    MODULE_NAME,
                    "connect",
                    f"Connected to existing database: {self._db_path}"
                )

            return Result(success=True, data={"path": self._db_path, "new": is_new_db})

        except sqlite3.OperationalError as e:
            error_msg = f"SQLite operational error: {str(e)}"
            self._logger.error(MODULE_NAME, "connect", error_msg)
            return Result(success=False, error=error_msg, error_code="DB_CONNECTION_ERROR")

        except PermissionError as e:
            error_msg = f"Permission denied accessing database: {str(e)}"
            self._logger.error(MODULE_NAME, "connect", error_msg)
            return Result(success=False, error=error_msg, error_code="DB_CONNECTION_ERROR")

        except Exception as e:
            error_msg = f"Unexpected error connecting to database: {str(e)}"
            self._logger.log_exception(MODULE_NAME, "connect", "Connection failed", e)
            return Result(success=False, error=error_msg, error_code="DB_CONNECTION_ERROR")

    def disconnect(self) -> Result:
        """
        Close the database connection.

        Commits any pending transaction before closing.

        Returns:
            Result: success=True if disconnected cleanly.

        Side Effects:
            - Commits pending transaction if any
            - Closes SQLite connection
            - Sets connected flag to False
        """
        self._logger.debug(MODULE_NAME, "disconnect", "Closing database connection")

        try:
            if self._connection is not None:
                # Commit any pending transaction
                if self._in_transaction:
                    self._logger.warning(
                        MODULE_NAME,
                        "disconnect",
                        "Committing pending transaction before disconnect"
                    )
                    self._connection.commit()
                    self._in_transaction = False

                self._connection.close()
                self._connection = None

            self._connected = False

            self._logger.info(MODULE_NAME, "disconnect", "Database connection closed")
            return Result(success=True)

        except Exception as e:
            error_msg = f"Error closing database: {str(e)}"
            self._logger.log_exception(MODULE_NAME, "disconnect", "Disconnect failed", e)
            self._connected = False
            self._connection = None
            return Result(success=False, error=error_msg, error_code="DB_CONNECTION_ERROR")

    def _configure_connection(self) -> None:
        """
        Configure SQLite connection settings.

        Sets WAL journal mode, enables foreign keys,
        and applies performance optimizations.
        """
        if self._connection is None:
            return

        cursor = self._connection.cursor()

        # WAL mode for better concurrency
        cursor.execute("PRAGMA journal_mode=WAL")

        # Enable foreign key enforcement
        cursor.execute("PRAGMA foreign_keys=ON")

        # Performance settings
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA cache_size=-8000")  # 8MB cache
        cursor.execute("PRAGMA temp_store=MEMORY")

        self._connection.commit()

        self._logger.debug(
            MODULE_NAME,
            "_configure_connection",
            "Database configured: WAL mode, FK enabled, cache 8MB"
        )

    # --------------------------------------------------------
    # QUERY EXECUTION
    # --------------------------------------------------------

    def execute(self, query: str, params: tuple = ()) -> Result:
        """
        Execute a single SQL query (INSERT, UPDATE, DELETE, CREATE, etc.).

        Thread-safe. Retries on database locked errors.

        Args:
            query: SQL query string with ? placeholders.
            params: Tuple of parameter values for placeholders.

        Returns:
            Result: success=True with data=cursor on success.
                   success=False with error details on failure.

        Side Effects:
            - Modifies database for INSERT/UPDATE/DELETE
            - Auto-commits if not in explicit transaction
        """
        self._logger.debug(
            MODULE_NAME,
            "execute",
            f"Executing query: {query[:80]}...",
            {"param_count": len(params)}
        )

        if not self._check_connection():
            return Result(
                success=False,
                error="Database not connected",
                error_code="DB_CONNECTION_ERROR"
            )

        retry_count = 0
        last_error = None

        while retry_count <= DB_MAX_RETRIES:
            try:
                with self._lock:
                    cursor = self._connection.cursor()
                    cursor.execute(query, params)

                    # Auto-commit if not in explicit transaction
                    if not self._in_transaction:
                        self._connection.commit()

                self._logger.debug(
                    MODULE_NAME,
                    "execute",
                    f"Query executed successfully. Rows affected: {cursor.rowcount}"
                )

                return Result(success=True, data=cursor)

            except sqlite3.OperationalError as e:
                if "locked" in str(e).lower() and retry_count < DB_MAX_RETRIES:
                    retry_count += 1
                    wait_time = DB_RETRY_DELAY_MS / 1000.0
                    self._logger.warning(
                        MODULE_NAME,
                        "execute",
                        f"Database locked, retry {retry_count}/{DB_MAX_RETRIES} "
                        f"after {wait_time}s",
                    )
                    time.sleep(wait_time)
                    last_error = e
                    continue
                else:
                    error_msg = f"SQL operational error: {str(e)}"
                    self._logger.error(
                        MODULE_NAME,
                        "execute",
                        error_msg,
                        {"query": query[:200], "params": str(params)[:200]}
                    )
                    return Result(success=False, error=error_msg, error_code="DB_QUERY_ERROR")

            except sqlite3.IntegrityError as e:
                error_msg = f"Integrity constraint violation: {str(e)}"
                self._logger.error(
                    MODULE_NAME,
                    "execute",
                    error_msg,
                    {"query": query[:200], "params": str(params)[:200]}
                )
                return Result(success=False, error=error_msg, error_code="DB_QUERY_ERROR")

            except Exception as e:
                error_msg = f"Unexpected query error: {str(e)}"
                self._logger.log_exception(MODULE_NAME, "execute", "Query failed", e)
                return Result(success=False, error=error_msg, error_code="DB_QUERY_ERROR")

        # All retries exhausted
        error_msg = f"Database locked after {DB_MAX_RETRIES} retries: {str(last_error)}"
        self._logger.error(MODULE_NAME, "execute", error_msg)
        return Result(success=False, error=error_msg, error_code="DB_LOCKED")

    def execute_many(self, query: str, params_list: List[tuple]) -> Result:
        """
        Execute a query with multiple parameter sets (batch operation).

        More efficient than calling execute() in a loop for bulk inserts.

        Args:
            query: SQL query string with ? placeholders.
            params_list: List of parameter tuples.

        Returns:
            Result: success=True with data={"rowcount": n} on success.

        Side Effects:
            - Modifies database for INSERT/UPDATE/DELETE
            - Auto-commits if not in explicit transaction
        """
        self._logger.debug(
            MODULE_NAME,
            "execute_many",
            f"Executing batch query: {query[:80]}...",
            {"batch_size": len(params_list)}
        )

        if not self._check_connection():
            return Result(
                success=False,
                error="Database not connected",
                error_code="DB_CONNECTION_ERROR"
            )

        if not params_list:
            self._logger.warning(MODULE_NAME, "execute_many", "Empty params list, skipping")
            return Result(success=True, data={"rowcount": 0})

        try:
            with self._lock:
                cursor = self._connection.cursor()
                cursor.executemany(query, params_list)

                if not self._in_transaction:
                    self._connection.commit()

            self._logger.info(
                MODULE_NAME,
                "execute_many",
                f"Batch executed: {cursor.rowcount} rows affected"
            )

            return Result(success=True, data={"rowcount": cursor.rowcount})

        except sqlite3.IntegrityError as e:
            error_msg = f"Batch integrity error: {str(e)}"
            self._logger.error(MODULE_NAME, "execute_many", error_msg)
            return Result(success=False, error=error_msg, error_code="DB_QUERY_ERROR")

        except Exception as e:
            error_msg = f"Batch execution failed: {str(e)}"
            self._logger.log_exception(MODULE_NAME, "execute_many", "Batch failed", e)
            return Result(success=False, error=error_msg, error_code="DB_QUERY_ERROR")

    # --------------------------------------------------------
    # DATA FETCHING
    # --------------------------------------------------------

    def fetch_one(self, query: str, params: tuple = ()) -> Optional[Dict]:
        """
        Execute a SELECT query and return a single row as dict.

        Args:
            query: SQL SELECT query with ? placeholders.
            params: Tuple of parameter values.

        Returns:
            Dict with column names as keys, or None if no rows found.
            Returns None on error (error is logged).
        """
        self._logger.debug(
            MODULE_NAME,
            "fetch_one",
            f"Fetching one: {query[:80]}..."
        )

        if not self._check_connection():
            self._logger.error(MODULE_NAME, "fetch_one", "Database not connected")
            return None

        try:
            with self._lock:
                cursor = self._connection.cursor()
                cursor.execute(query, params)
                row = cursor.fetchone()

            if row is None:
                self._logger.debug(MODULE_NAME, "fetch_one", "No row found")
                return None

            result = dict(row)
            self._logger.debug(
                MODULE_NAME,
                "fetch_one",
                f"Row fetched with {len(result)} columns"
            )
            return result

        except Exception as e:
            self._logger.log_exception(
                MODULE_NAME,
                "fetch_one",
                f"Fetch failed for query: {query[:100]}",
                e
            )
            return None

    def fetch_all(self, query: str, params: tuple = ()) -> Optional[List[Dict]]:
        """
        Execute a SELECT query and return all rows as list of dicts.

        Args:
            query: SQL SELECT query with ? placeholders.
            params: Tuple of parameter values.

        Returns:
            List of dicts (one dict per row), or None on error.
            Returns empty list if no rows found.
        """
        self._logger.debug(
            MODULE_NAME,
            "fetch_all",
            f"Fetching all: {query[:80]}..."
        )

        if not self._check_connection():
            self._logger.error(MODULE_NAME, "fetch_all", "Database not connected")
            return None

        try:
            with self._lock:
                cursor = self._connection.cursor()
                cursor.execute(query, params)
                rows = cursor.fetchall()

            if not rows:
                self._logger.debug(MODULE_NAME, "fetch_all", "No rows found")
                return []

            result = [dict(row) for row in rows]
            self._logger.debug(
                MODULE_NAME,
                "fetch_all",
                f"Fetched {len(result)} rows"
            )
            return result

        except Exception as e:
            self._logger.log_exception(
                MODULE_NAME,
                "fetch_all",
                f"Fetch failed for query: {query[:100]}",
                e
            )
            return None

    def fetch_scalar(self, query: str, params: tuple = ()) -> Any:
        """
        Execute a query and return a single scalar value.

        Useful for COUNT(*), MAX(), MIN(), etc.

        Args:
            query: SQL query that returns a single value.
            params: Tuple of parameter values.

        Returns:
            The scalar value, or None if no result or error.
        """
        self._logger.debug(
            MODULE_NAME,
            "fetch_scalar",
            f"Fetching scalar: {query[:80]}..."
        )

        if not self._check_connection():
            return None

        try:
            with self._lock:
                cursor = self._connection.cursor()
                cursor.execute(query, params)
                row = cursor.fetchone()

            if row is None:
                return None

            # Return first column value
            return row[0]

        except Exception as e:
            self._logger.log_exception(
                MODULE_NAME,
                "fetch_scalar",
                f"Scalar fetch failed",
                e
            )
            return None

    # --------------------------------------------------------
    # TRANSACTION MANAGEMENT
    # --------------------------------------------------------

    def begin_transaction(self) -> Result:
        """
        Start an explicit database transaction.

        While in a transaction, execute() will NOT auto-commit.
        You must call commit() or rollback() to end the transaction.

        Returns:
            Result: success=True if transaction started.

        Side Effects:
            - Sets _in_transaction flag
            - Subsequent execute() calls won't auto-commit
        """
        self._logger.debug(MODULE_NAME, "begin_transaction", "Starting transaction")

        if not self._check_connection():
            return Result(
                success=False,
                error="Database not connected",
                error_code="DB_CONNECTION_ERROR"
            )

        if self._in_transaction:
            self._logger.warning(
                MODULE_NAME,
                "begin_transaction",
                "Already in transaction"
            )
            return Result(
                success=False,
                error="Already in transaction",
                error_code="DB_QUERY_ERROR"
            )

        try:
            with self._lock:
                self._connection.execute("BEGIN")
            self._in_transaction = True

            self._logger.debug(MODULE_NAME, "begin_transaction", "Transaction started")
            return Result(success=True)

        except Exception as e:
            error_msg = f"Failed to begin transaction: {str(e)}"
            self._logger.error(MODULE_NAME, "begin_transaction", error_msg)
            return Result(success=False, error=error_msg, error_code="DB_QUERY_ERROR")

    def commit(self) -> Result:
        """
        Commit the current transaction.

        Writes all changes since begin_transaction() to disk.

        Returns:
            Result: success=True if committed.

        Side Effects:
            - Writes pending changes to disk
            - Clears _in_transaction flag
        """
        self._logger.debug(MODULE_NAME, "commit", "Committing transaction")

        if not self._check_connection():
            return Result(
                success=False,
                error="Database not connected",
                error_code="DB_CONNECTION_ERROR"
            )

        if not self._in_transaction:
            self._logger.warning(
                MODULE_NAME,
                "commit",
                "No active transaction to commit"
            )
            return Result(
                success=False,
                error="No active transaction",
                error_code="DB_QUERY_ERROR"
            )

        try:
            with self._lock:
                self._connection.commit()
            self._in_transaction = False

            self._logger.debug(MODULE_NAME, "commit", "Transaction committed")
            return Result(success=True)

        except Exception as e:
            error_msg = f"Failed to commit transaction: {str(e)}"
            self._logger.error(MODULE_NAME, "commit", error_msg)
            return Result(success=False, error=error_msg, error_code="DB_QUERY_ERROR")

    def rollback(self) -> Result:
        """
        Rollback the current transaction.

        Discards all changes since begin_transaction().

        Returns:
            Result: success=True if rolled back.

        Side Effects:
            - Discards pending changes
            - Clears _in_transaction flag
        """
        self._logger.debug(MODULE_NAME, "rollback", "Rolling back transaction")

        if not self._check_connection():
            return Result(
                success=False,
                error="Database not connected",
                error_code="DB_CONNECTION_ERROR"
            )

        if not self._in_transaction:
            self._logger.warning(
                MODULE_NAME,
                "rollback",
                "No active transaction to rollback"
            )
            return Result(
                success=False,
                error="No active transaction",
                error_code="DB_QUERY_ERROR"
            )

        try:
            with self._lock:
                self._connection.rollback()
            self._in_transaction = False

            self._logger.info(MODULE_NAME, "rollback", "Transaction rolled back")
            return Result(success=True)

        except Exception as e:
            error_msg = f"Failed to rollback: {str(e)}"
            self._logger.error(MODULE_NAME, "rollback", error_msg)
            self._in_transaction = False
            return Result(success=False, error=error_msg, error_code="DB_QUERY_ERROR")

    # --------------------------------------------------------
    # TABLE OPERATIONS
    # --------------------------------------------------------

    def table_exists(self, table_name: str) -> bool:
        """
        Check if a table exists in the database.

        Args:
            table_name: Name of the table to check.

        Returns:
            True if table exists, False otherwise or on error.
        """
        if not self._check_connection():
            return False

        try:
            query = """
                SELECT COUNT(*) FROM sqlite_master
                WHERE type='table' AND name=?
            """
            result = self.fetch_scalar(query, (table_name,))
            exists = result is not None and result > 0

            self._logger.debug(
                MODULE_NAME,
                "table_exists",
                f"Table '{table_name}' exists: {exists}"
            )
            return exists

        except Exception as e:
            self._logger.log_exception(
                MODULE_NAME,
                "table_exists",
                f"Check failed for table '{table_name}'",
                e
            )
            return False

    def get_table_columns(self, table_name: str) -> Optional[List[Dict]]:
        """
        Get column information for a table.

        Args:
            table_name: Name of the table.

        Returns:
            List of dicts with column info: {cid, name, type, notnull, dflt_value, pk}
            None if table doesn't exist or error.
        """
        if not self._check_connection():
            return None

        try:
            query = f"PRAGMA table_info({table_name})"
            with self._lock:
                cursor = self._connection.cursor()
                cursor.execute(query)
                rows = cursor.fetchall()

            if not rows:
                return None

            columns = []
            for row in rows:
                columns.append({
                    "cid": row[0],
                    "name": row[1],
                    "type": row[2],
                    "notnull": row[3],
                    "default_value": row[4],
                    "is_pk": row[5],
                })

            self._logger.debug(
                MODULE_NAME,
                "get_table_columns",
                f"Table '{table_name}': {len(columns)} columns"
            )
            return columns

        except Exception as e:
            self._logger.log_exception(
                MODULE_NAME,
                "get_table_columns",
                f"Failed to get columns for '{table_name}'",
                e
            )
            return None

    def get_table_row_count(self, table_name: str) -> int:
        """
        Get the number of rows in a table.

        Args:
            table_name: Name of the table.

        Returns:
            Row count, or 0 on error.
        """
        result = self.fetch_scalar(f"SELECT COUNT(*) FROM {table_name}")
        return result if result is not None else 0

    # --------------------------------------------------------
    # DATABASE INFO
    # --------------------------------------------------------

    def get_db_path(self) -> str:
        """Get the database file path."""
        return self._db_path

    def get_db_size_mb(self) -> float:
        """
        Get database file size in megabytes.

        Returns:
            File size in MB, or 0.0 if file doesn't exist.
        """
        try:
            if os.path.exists(self._db_path):
                size_bytes = os.path.getsize(self._db_path)
                return round(size_bytes / (1024 * 1024), 2)
            return 0.0
        except Exception:
            return 0.0

    def get_all_tables(self) -> List[str]:
        """
        Get list of all table names in the database.

        Returns:
            List of table name strings. Empty list on error.
        """
        if not self._check_connection():
            return []

        try:
            query = "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            rows = self.fetch_all(query)
            if rows:
                return [row["name"] for row in rows]
            return []
        except Exception:
            return []

    def integrity_check(self) -> Result:
        """
        Run SQLite integrity check on the database.

        Returns:
            Result: success=True if database passes integrity check.
                   data contains the check result string.
        """
        self._logger.info(MODULE_NAME, "integrity_check", "Running integrity check")

        if not self._check_connection():
            return Result(
                success=False,
                error="Database not connected",
                error_code="DB_CONNECTION_ERROR"
            )

        try:
            result = self.fetch_scalar("PRAGMA integrity_check")

            if result == "ok":
                self._logger.info(
                    MODULE_NAME,
                    "integrity_check",
                    "Database integrity check passed"
                )
                return Result(success=True, data="ok")
            else:
                self._logger.error(
                    MODULE_NAME,
                    "integrity_check",
                    f"Integrity check failed: {result}"
                )
                return Result(
                    success=False,
                    error=f"Integrity check failed: {result}",
                    error_code="DB_CORRUPT"
                )

        except Exception as e:
            error_msg = f"Integrity check error: {str(e)}"
            self._logger.log_exception(
                MODULE_NAME,
                "integrity_check",
                "Check failed",
                e
            )
            return Result(success=False, error=error_msg, error_code="DB_CORRUPT")

    def vacuum(self) -> Result:
        """
        Run VACUUM to reclaim space and defragment the database.

        Cannot be run inside a transaction.

        Returns:
            Result: success=True if vacuum completed.
        """
        self._logger.info(MODULE_NAME, "vacuum", "Running VACUUM")

        if self._in_transaction:
            return Result(
                success=False,
                error="Cannot VACUUM during transaction",
                error_code="DB_QUERY_ERROR"
            )

        try:
            with self._lock:
                self._connection.execute("VACUUM")

            self._logger.info(MODULE_NAME, "vacuum", "VACUUM completed")
            return Result(success=True)

        except Exception as e:
            error_msg = f"VACUUM failed: {str(e)}"
            self._logger.error(MODULE_NAME, "vacuum", error_msg)
            return Result(success=False, error=error_msg, error_code="DB_QUERY_ERROR")

    # --------------------------------------------------------
    # CONNECTION STATE
    # --------------------------------------------------------

    def get_connection(self) -> Optional[sqlite3.Connection]:
        """
        Get the raw SQLite connection object.

        Use with caution - prefer execute/fetch methods.
        Needed for backup operations that require raw connection.

        Returns:
            sqlite3.Connection or None if not connected.
        """
        if self._connected and self._connection is not None:
            return self._connection
        return None

    @property
    def is_connected(self) -> bool:
        """Check if database is currently connected."""
        return self._connected and self._connection is not None

    @property
    def in_transaction(self) -> bool:
        """Check if currently in an explicit transaction."""
        return self._in_transaction

    def _check_connection(self) -> bool:
        """
        Verify database connection is active.

        Logs error if not connected.

        Returns:
            True if connected, False otherwise.
        """
        if not self._connected or self._connection is None:
            self._logger.error(
                MODULE_NAME,
                "_check_connection",
                "Database operation attempted without active connection"
            )
            return False
        return True

    def get_status(self) -> Dict:
        """
        Get database manager status information.

        Returns:
            Dict with connection state and database info.
        """
        return {
            "connected": self._connected,
            "in_transaction": self._in_transaction,
            "db_path": self._db_path,
            "db_exists": os.path.exists(self._db_path),
            "db_size_mb": self.get_db_size_mb(),
            "table_count": len(self.get_all_tables()) if self._connected else 0,
        }

    # --------------------------------------------------------
    # CONTEXT MANAGER SUPPORT
    # --------------------------------------------------------

    def __enter__(self):
        """Support 'with' statement - auto connect."""
        self.connect()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Support 'with' statement - auto disconnect."""
        if exc_type is not None:
            # Exception occurred - rollback if in transaction
            if self._in_transaction:
                self.rollback()
        self.disconnect()
        return False  # Don't suppress exceptions

    # --------------------------------------------------------
    # STRING REPRESENTATION
    # --------------------------------------------------------

    def __str__(self) -> str:
        """Human-readable string representation."""
        status = "connected" if self._connected else "disconnected"
        return f"DBManager({self._db_path}, {status})"

    def __repr__(self) -> str:
        """Detailed representation for debugging."""
        return (
            f"DBManager(path='{self._db_path}', connected={self._connected}, "
            f"in_transaction={self._in_transaction})"
        )


# ============================================================
# END OF DB MANAGER MODULE
# ============================================================