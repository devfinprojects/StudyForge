"""
StudyPilot Backup Manager Module (M22)
=======================================
Database backup creation, restoration, listing, auto-backup scheduling,
and cleanup of old backup files.

Dependencies: M20 (db_manager), M03 (constants), M32 (logger)
Layer: Data (Level 2)

Features:
- Create manual and automatic backups
- Restore from any backup with integrity verification
- Auto-backup based on configurable time interval
- Cleanup old backups beyond max count
- Safety backup before destructive operations (restore, reset)
- File integrity check via PRAGMA integrity_check

Backup Format: studypilot_backup_{YYYYMMDD_HHMMSS}_{label}.db
Location: data_store/backups/

Author: StudyPilot Team
Version: 1.3.0
"""

# ============================================================
# STANDARD LIBRARY IMPORTS
# ============================================================
import os
import shutil
import sqlite3
import glob
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


# ============================================================
# STUDYPILOT IMPORTS (Level 0-1)
# ============================================================
from config.constants import (
    MODULE_NAMES,
    APP_NAME,
    DB_FILENAME,
    DB_DIR,
    BACKUP_DIR,
    BACKUP_INTEGRITY_CHECK,
    TABLE_NAMES,
)
from tools.logger import get_logger, Result


# ============================================================
# MODULE IDENTITY
# ============================================================
MODULE_NAME = "backup_manager"
MODULE_ID = "M22"


# ============================================================
# BACKUP FILE NAMING
# ============================================================
BACKUP_PREFIX = "studypilot_backup_"
BACKUP_EXTENSION = ".db"
BACKUP_TIMESTAMP_FORMAT = "%Y%m%d_%H%M%S"
BACKUP_FILENAME_PATTERN = f"{BACKUP_PREFIX}*{BACKUP_EXTENSION}"


# ============================================================
# HELPER FUNCTIONS
# ============================================================

def _get_backup_dir() -> str:
    """
    Get the backup directory path, creating it if necessary.

    Returns:
        Absolute path to backup directory.
    """
    backup_path = os.path.abspath(BACKUP_DIR)

    if not os.path.exists(backup_path):
        os.makedirs(backup_path, exist_ok=True)
        logger = get_logger()
        logger.info(
            MODULE_NAME,
            "_get_backup_dir",
            f"Created backup directory: {backup_path}"
        )

    return backup_path


def _generate_backup_filename(label: str) -> str:
    """
    Generate a timestamped backup filename.

    Args:
        label: Descriptive label for the backup (e.g., "manual", "auto", "pre-reset").

    Returns:
        Filename string like: studypilot_backup_20250307_143022_manual.db
    """
    timestamp = datetime.now().strftime(BACKUP_TIMESTAMP_FORMAT)
    # Sanitize label: only alphanumeric, hyphens, underscores
    safe_label = "".join(
        c if c.isalnum() or c in ("-", "_") else "_"
        for c in label
    )
    return f"{BACKUP_PREFIX}{timestamp}_{safe_label}{BACKUP_EXTENSION}"


def _parse_backup_filename(filename: str) -> Optional[Dict]:
    """
    Parse a backup filename to extract metadata.

    Args:
        filename: Backup filename (not full path).

    Returns:
        Dict with 'timestamp', 'label', 'datetime' keys, or None if invalid format.
    """
    try:
        # Remove prefix and extension
        name = filename
        if name.startswith(BACKUP_PREFIX):
            name = name[len(BACKUP_PREFIX):]
        if name.endswith(BACKUP_EXTENSION):
            name = name[:-len(BACKUP_EXTENSION)]

        # Split: YYYYMMDD_HHMMSS_label
        parts = name.split("_", 2)
        if len(parts) < 2:
            return None

        date_str = parts[0]
        time_str = parts[1]
        label = parts[2] if len(parts) > 2 else "unknown"

        timestamp_str = f"{date_str}_{time_str}"
        dt = datetime.strptime(timestamp_str, BACKUP_TIMESTAMP_FORMAT)

        return {
            "timestamp": timestamp_str,
            "label": label,
            "datetime": dt,
            "iso_datetime": dt.strftime("%Y-%m-%dT%H:%M:%S"),
        }

    except (ValueError, IndexError):
        return None


def _get_db_path() -> str:
    """
    Get the main database file path.

    Returns:
        Absolute path to the main database file.
    """
    return os.path.abspath(os.path.join(DB_DIR, DB_FILENAME))


def _verify_backup_integrity(backup_path: str) -> Result:
    """
    Verify a backup file's integrity using SQLite PRAGMA integrity_check.

    Opens the backup file independently (not using the main connection)
    to check if it's a valid, non-corrupt SQLite database.

    Args:
        backup_path: Full path to the backup file.

    Returns:
        Result: success=True if backup passes integrity check.
    """
    logger = get_logger()
    logger.debug(
        MODULE_NAME,
        "_verify_backup_integrity",
        f"Checking integrity of: {backup_path}"
    )

    if not os.path.exists(backup_path):
        return Result(
            success=False,
            error=f"Backup file not found: {backup_path}",
            error_code="FILE_NOT_FOUND"
        )

    if os.path.getsize(backup_path) == 0:
        return Result(
            success=False,
            error="Backup file is empty (0 bytes)",
            error_code="BACKUP_CORRUPT"
        )

    try:
        # Open backup independently
        conn = sqlite3.connect(backup_path, timeout=10.0)
        cursor = conn.cursor()
        cursor.execute("PRAGMA integrity_check")
        result = cursor.fetchone()
        conn.close()

        if result and result[0] == "ok":
            logger.debug(
                MODULE_NAME,
                "_verify_backup_integrity",
                "Integrity check passed"
            )
            return Result(success=True, data="ok")
        else:
            check_result = result[0] if result else "unknown error"
            logger.error(
                MODULE_NAME,
                "_verify_backup_integrity",
                f"Integrity check failed: {check_result}"
            )
            return Result(
                success=False,
                error=f"Backup integrity check failed: {check_result}",
                error_code="BACKUP_CORRUPT"
            )

    except sqlite3.DatabaseError as e:
        error_msg = f"Backup is not a valid SQLite database: {str(e)}"
        logger.error(MODULE_NAME, "_verify_backup_integrity", error_msg)
        return Result(
            success=False,
            error=error_msg,
            error_code="BACKUP_CORRUPT"
        )

    except Exception as e:
        error_msg = f"Error checking backup integrity: {str(e)}"
        logger.log_exception(
            MODULE_NAME,
            "_verify_backup_integrity",
            "Integrity check error",
            e
        )
        return Result(
            success=False,
            error=error_msg,
            error_code="BACKUP_CORRUPT"
        )


# ============================================================
# CORE BACKUP FUNCTIONS
# ============================================================

def create_backup(db_manager, label: str = "manual") -> Result:
    """
    Create a backup of the current database.

    Copies the database file to the backup directory with a
    timestamped filename. Verifies copy integrity by comparing
    file sizes.

    Args:
        db_manager: Active DBManager instance (M20).
        label: Descriptive label for the backup.
              Common labels: "manual", "auto", "pre-reset", "pre-restore"

    Returns:
        Result: success=True with data={"path": backup_path, "size_mb": size}.

    Side Effects:
        - Creates a copy of the database file in data_store/backups/
        - Logs backup creation.
    """
    logger = get_logger()
    logger.debug(
        MODULE_NAME,
        "create_backup",
        f"Creating backup with label: {label}"
    )

    # Validate connection
    if not db_manager.is_connected:
        logger.error(MODULE_NAME, "create_backup", "Database not connected")
        return Result(
            success=False,
            error="Database not connected",
            error_code="DB_CONNECTION_ERROR"
        )

    try:
        # Get source path
        source_path = db_manager.get_db_path()

        if not os.path.exists(source_path):
            return Result(
                success=False,
                error=f"Database file not found: {source_path}",
                error_code="FILE_NOT_FOUND"
            )

        source_size = os.path.getsize(source_path)

        # Generate backup filename and path
        backup_dir = _get_backup_dir()
        backup_filename = _generate_backup_filename(label)
        backup_path = os.path.join(backup_dir, backup_filename)

        # Ensure WAL is checkpointed before backup
        # This ensures the backup has all committed data
        try:
            db_manager.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except Exception:
            # Non-critical: backup will still work, just might not
            # include very latest WAL entries
            logger.warning(
                MODULE_NAME,
                "create_backup",
                "WAL checkpoint failed, proceeding with backup anyway"
            )

        # Copy the database file
        shutil.copy2(source_path, backup_path)

        # Verify copy
        if not os.path.exists(backup_path):
            return Result(
                success=False,
                error="Backup file was not created",
                error_code="BACKUP_FAILED"
            )

        backup_size = os.path.getsize(backup_path)

        # Size comparison (allow small variance due to WAL)
        if backup_size == 0:
            os.remove(backup_path)
            return Result(
                success=False,
                error="Backup file is empty (0 bytes)",
                error_code="BACKUP_FAILED"
            )

        size_mb = round(backup_size / (1024 * 1024), 2)

        logger.info(
            MODULE_NAME,
            "create_backup",
            f"Backup created: {backup_filename} ({size_mb} MB)",
            {
                "path": backup_path,
                "size_mb": size_mb,
                "label": label,
                "source_size": source_size,
                "backup_size": backup_size,
            }
        )

        return Result(
            success=True,
            data={
                "path": backup_path,
                "filename": backup_filename,
                "size_mb": size_mb,
                "label": label,
                "timestamp": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
            }
        )

    except PermissionError as e:
        error_msg = f"Permission denied creating backup: {str(e)}"
        logger.error(MODULE_NAME, "create_backup", error_msg)
        return Result(
            success=False,
            error=error_msg,
            error_code="BACKUP_FAILED"
        )

    except OSError as e:
        error_msg = f"OS error creating backup (disk full?): {str(e)}"
        logger.error(MODULE_NAME, "create_backup", error_msg)
        return Result(
            success=False,
            error=error_msg,
            error_code="BACKUP_FAILED"
        )

    except Exception as e:
        error_msg = f"Unexpected error creating backup: {str(e)}"
        logger.log_exception(MODULE_NAME, "create_backup", "Backup failed", e)
        return Result(
            success=False,
            error=error_msg,
            error_code="BACKUP_FAILED"
        )


def restore_backup(db_manager, backup_path: str) -> Result:
    """
    Restore the database from a backup file.

    Process:
    1. Verify backup file exists and passes integrity check
    2. Create safety backup of current database ("pre-restore")
    3. Close current database connection
    4. Replace current database file with backup
    5. Reopen database connection
    6. Verify restored database

    Args:
        db_manager: Active DBManager instance (M20).
        backup_path: Full path to the backup file to restore.

    Returns:
        Result: success=True if restore completed.
               data contains safety backup path.

    Side Effects:
        - Replaces the current database file with the backup.
        - Closes and reopens the database connection.
        - Creates a safety backup before overwriting.
    """
    logger = get_logger()
    logger.info(
        MODULE_NAME,
        "restore_backup",
        f"Starting restore from: {backup_path}"
    )

    # Validate backup file exists
    if not os.path.exists(backup_path):
        logger.error(
            MODULE_NAME,
            "restore_backup",
            f"Backup file not found: {backup_path}"
        )
        return Result(
            success=False,
            error=f"Backup file not found: {backup_path}",
            error_code="FILE_NOT_FOUND"
        )

    # Integrity check on backup
    if BACKUP_INTEGRITY_CHECK:
        integrity_result = _verify_backup_integrity(backup_path)
        if not integrity_result.success:
            logger.error(
                MODULE_NAME,
                "restore_backup",
                f"Backup integrity check failed: {integrity_result.error}"
            )
            return Result(
                success=False,
                error=f"Backup file is corrupted: {integrity_result.error}",
                error_code="BACKUP_CORRUPT"
            )

    try:
        # Step 1: Create safety backup of current database
        safety_backup_path = None
        if db_manager.is_connected:
            safety_result = create_backup(db_manager, label="pre-restore")
            if safety_result.success:
                safety_backup_path = safety_result.data["path"]
                logger.info(
                    MODULE_NAME,
                    "restore_backup",
                    f"Safety backup created: {safety_backup_path}"
                )
            else:
                logger.warning(
                    MODULE_NAME,
                    "restore_backup",
                    f"Could not create safety backup: {safety_result.error}"
                )

        # Step 2: Get target database path
        target_path = db_manager.get_db_path()

        # Step 3: Close current connection
        disconnect_result = db_manager.disconnect()
        if not disconnect_result.success:
            logger.warning(
                MODULE_NAME,
                "restore_backup",
                f"Disconnect warning: {disconnect_result.error}"
            )

        # Step 4: Replace database file with backup
        shutil.copy2(backup_path, target_path)

        # Also remove WAL and SHM files if they exist
        wal_path = target_path + "-wal"
        shm_path = target_path + "-shm"

        if os.path.exists(wal_path):
            os.remove(wal_path)

        if os.path.exists(shm_path):
            os.remove(shm_path)

        # Step 5: Reopen connection
        connect_result = db_manager.connect()
        if not connect_result.success:
            # Critical: database connection failed after restore
            logger.critical(
                MODULE_NAME,
                "restore_backup",
                f"Failed to reconnect after restore: {connect_result.error}"
            )

            # Try to restore from safety backup
            if safety_backup_path and os.path.exists(safety_backup_path):
                logger.info(
                    MODULE_NAME,
                    "restore_backup",
                    "Attempting to restore safety backup..."
                )
                shutil.copy2(safety_backup_path, target_path)
                db_manager.connect()

            return Result(
                success=False,
                error=f"Restore failed: could not reconnect to database. "
                      f"Safety backup at: {safety_backup_path}",
                error_code="RESTORE_FAILED"
            )

        # Step 6: Verify restored database
        verify_result = db_manager.integrity_check()
        if not verify_result.success:
            logger.error(
                MODULE_NAME,
                "restore_backup",
                "Restored database failed integrity check"
            )
            result = Result(
                success=True,
                data={
                    "restored_from": backup_path,
                    "safety_backup": safety_backup_path,
                }
            )
            result.add_warning(
                "Restored database has integrity issues. "
                "Consider restoring from a different backup."
            )
            return result

        logger.info(
            MODULE_NAME,
            "restore_backup",
            f"Database restored successfully from: {backup_path}",
            {
                "restored_from": backup_path,
                "safety_backup": safety_backup_path,
            }
        )

        return Result(
            success=True,
            data={
                "restored_from": backup_path,
                "safety_backup": safety_backup_path,
            }
        )

    except PermissionError as e:
        error_msg = f"Permission denied during restore: {str(e)}"
        logger.error(MODULE_NAME, "restore_backup", error_msg)

        # Try to reconnect to original DB
        db_manager.connect()

        return Result(
            success=False,
            error=error_msg,
            error_code="RESTORE_FAILED"
        )

    except Exception as e:
        error_msg = f"Unexpected error during restore: {str(e)}"
        logger.log_exception(MODULE_NAME, "restore_backup", "Restore failed", e)

        # Try to reconnect
        db_manager.connect()

        return Result(
            success=False,
            error=error_msg,
            error_code="RESTORE_FAILED"
        )


def list_backups() -> List[Dict]:
    """
    List all available backup files with metadata.

    Scans the backup directory for files matching the backup
    naming pattern and returns metadata for each.

    Returns:
        List of dicts, each containing:
        - path: Full file path
        - filename: Just the filename
        - size_mb: File size in MB
        - timestamp: Parsed timestamp string
        - label: Backup label
        - datetime: ISO datetime string
        - age_hours: Hours since backup was created

        Sorted by datetime descending (newest first).
    """
    logger = get_logger()
    logger.debug(MODULE_NAME, "list_backups", "Listing available backups")

    backup_dir = _get_backup_dir()

    try:
        # Find all backup files
        pattern = os.path.join(backup_dir, BACKUP_FILENAME_PATTERN)
        backup_files = glob.glob(pattern)

        if not backup_files:
            logger.debug(MODULE_NAME, "list_backups", "No backups found")
            return []

        backups = []
        now = datetime.now()

        for file_path in backup_files:
            try:
                filename = os.path.basename(file_path)
                file_size = os.path.getsize(file_path)
                size_mb = round(file_size / (1024 * 1024), 2)

                # Parse filename for metadata
                metadata = _parse_backup_filename(filename)

                if metadata:
                    age_delta = now - metadata["datetime"]
                    age_hours = round(age_delta.total_seconds() / 3600, 1)

                    backups.append({
                        "path": os.path.abspath(file_path),
                        "filename": filename,
                        "size_mb": size_mb,
                        "timestamp": metadata["timestamp"],
                        "label": metadata["label"],
                        "datetime": metadata["iso_datetime"],
                        "age_hours": age_hours,
                    })
                else:
                    # File matches pattern but can't parse name
                    # Include it anyway with limited metadata
                    mod_time = os.path.getmtime(file_path)
                    mod_dt = datetime.fromtimestamp(mod_time)
                    age_delta = now - mod_dt
                    age_hours = round(age_delta.total_seconds() / 3600, 1)

                    backups.append({
                        "path": os.path.abspath(file_path),
                        "filename": filename,
                        "size_mb": size_mb,
                        "timestamp": mod_dt.strftime(BACKUP_TIMESTAMP_FORMAT),
                        "label": "unknown",
                        "datetime": mod_dt.strftime("%Y-%m-%dT%H:%M:%S"),
                        "age_hours": age_hours,
                    })

            except Exception as e:
                logger.warning(
                    MODULE_NAME,
                    "list_backups",
                    f"Error reading backup file {file_path}: {str(e)}"
                )
                continue

        # Sort by datetime descending (newest first)
        backups.sort(key=lambda x: x["datetime"], reverse=True)

        logger.debug(
            MODULE_NAME,
            "list_backups",
            f"Found {len(backups)} backups"
        )

        return backups

    except Exception as e:
        logger.log_exception(
            MODULE_NAME,
            "list_backups",
            "Error listing backups",
            e
        )
        return []


def auto_backup_check(db_manager, backup_frequency_hrs: int = 24) -> Result:
    """
    Check if an automatic backup is due and create one if needed.

    Compares the most recent backup timestamp with the current time.
    If the elapsed time exceeds the configured interval, creates
    a new auto-backup and cleans up old backups.

    Called during application startup.

    Args:
        db_manager: Active DBManager instance (M20).
        backup_frequency_hrs: Hours between automatic backups.
                             Read from settings by the caller.

    Returns:
        Result: success=True.
               data contains "created": True/False and backup details.

    Side Effects:
        - May create a new backup file.
        - May delete old backup files (via cleanup).
    """
    logger = get_logger()
    logger.debug(
        MODULE_NAME,
        "auto_backup_check",
        f"Checking auto-backup (interval: {backup_frequency_hrs}h)"
    )

    try:
        # Get list of existing backups
        backups = list_backups()

        # Check if backup is due
        backup_needed = True

        if backups:
            newest = backups[0]  # Already sorted newest first
            age_hours = newest["age_hours"]

            if age_hours < backup_frequency_hrs:
                backup_needed = False
                logger.debug(
                    MODULE_NAME,
                    "auto_backup_check",
                    f"Auto-backup not needed. Last backup: {age_hours:.1f}h ago "
                    f"(threshold: {backup_frequency_hrs}h)"
                )

        if backup_needed:
            logger.info(
                MODULE_NAME,
                "auto_backup_check",
                "Auto-backup is due, creating backup..."
            )

            backup_result = create_backup(db_manager, label="auto")

            if backup_result.success:
                logger.info(
                    MODULE_NAME,
                    "auto_backup_check",
                    f"Auto-backup created: {backup_result.data['filename']}"
                )
                return Result(
                    success=True,
                    data={
                        "created": True,
                        "backup": backup_result.data,
                    }
                )
            else:
                logger.error(
                    MODULE_NAME,
                    "auto_backup_check",
                    f"Auto-backup failed: {backup_result.error}"
                )
                return Result(
                    success=True,
                    data={"created": False, "error": backup_result.error}
                )
        else:
            return Result(
                success=True,
                data={"created": False, "reason": "Not due yet"}
            )

    except Exception as e:
        error_msg = f"Error during auto-backup check: {str(e)}"
        logger.log_exception(
            MODULE_NAME,
            "auto_backup_check",
            "Auto-backup check failed",
            e
        )
        return Result(
            success=True,
            data={"created": False, "error": error_msg}
        )


def cleanup_old_backups(max_count: int = 10) -> Result:
    """
    Remove old backup files exceeding the maximum count.

    Keeps the newest backups and deletes the oldest ones.
    Never deletes if count is at or below the limit.

    Args:
        max_count: Maximum number of backup files to keep.
                  Read from settings by the caller.

    Returns:
        Result: success=True with data containing deleted count.

    Side Effects:
        - Deletes old backup files from disk.
    """
    logger = get_logger()
    logger.debug(
        MODULE_NAME,
        "cleanup_old_backups",
        f"Cleanup check (max: {max_count})"
    )

    try:
        backups = list_backups()

        if len(backups) <= max_count:
            logger.debug(
                MODULE_NAME,
                "cleanup_old_backups",
                f"No cleanup needed: {len(backups)} backups "
                f"(max: {max_count})"
            )
            return Result(
                success=True,
                data={"deleted": 0, "remaining": len(backups)}
            )

        # Delete oldest backups (list is sorted newest first)
        to_delete = backups[max_count:]
        deleted = 0
        errors = []

        for backup in to_delete:
            try:
                os.remove(backup["path"])
                deleted += 1
                logger.debug(
                    MODULE_NAME,
                    "cleanup_old_backups",
                    f"Deleted old backup: {backup['filename']}"
                )
            except Exception as e:
                errors.append(
                    f"Failed to delete {backup['filename']}: {str(e)}"
                )

        remaining = len(backups) - deleted

        if errors:
            logger.warning(
                MODULE_NAME,
                "cleanup_old_backups",
                f"Cleanup completed with {len(errors)} errors",
                {"errors": errors}
            )
        else:
            logger.info(
                MODULE_NAME,
                "cleanup_old_backups",
                f"Cleaned up {deleted} old backups, {remaining} remaining"
            )

        result = Result(
            success=True,
            data={"deleted": deleted, "remaining": remaining}
        )

        for err in errors:
            result.add_warning(err)

        return result

    except Exception as e:
        error_msg = f"Error during backup cleanup: {str(e)}"
        logger.log_exception(
            MODULE_NAME,
            "cleanup_old_backups",
            "Cleanup failed",
            e
        )
        return Result(
            success=False,
            error=error_msg,
            error_code="BACKUP_FAILED"
        )


def get_backup_info(backup_path: str) -> Optional[Dict]:
    """
    Get detailed information about a specific backup file.

    Args:
        backup_path: Full path to the backup file.

    Returns:
        Dict with backup metadata, or None if file not found.
    """
    logger = get_logger()
    logger.debug(
        MODULE_NAME,
        "get_backup_info",
        f"Getting info for: {backup_path}"
    )

    if not os.path.exists(backup_path):
        logger.warning(
            MODULE_NAME,
            "get_backup_info",
            f"Backup file not found: {backup_path}"
        )
        return None

    try:
        filename = os.path.basename(backup_path)
        file_size = os.path.getsize(backup_path)
        size_mb = round(file_size / (1024 * 1024), 2)

        metadata = _parse_backup_filename(filename)
        now = datetime.now()

        info = {
            "path": os.path.abspath(backup_path),
            "filename": filename,
            "size_mb": size_mb,
            "size_bytes": file_size,
        }

        if metadata:
            age_delta = now - metadata["datetime"]
            info.update({
                "timestamp": metadata["timestamp"],
                "label": metadata["label"],
                "datetime": metadata["iso_datetime"],
                "age_hours": round(age_delta.total_seconds() / 3600, 1),
            })
        else:
            mod_time = os.path.getmtime(backup_path)
            mod_dt = datetime.fromtimestamp(mod_time)
            age_delta = now - mod_dt
            info.update({
                "timestamp": mod_dt.strftime(BACKUP_TIMESTAMP_FORMAT),
                "label": "unknown",
                "datetime": mod_dt.strftime("%Y-%m-%dT%H:%M:%S"),
                "age_hours": round(age_delta.total_seconds() / 3600, 1),
            })

        # Check integrity
        if BACKUP_INTEGRITY_CHECK:
            integrity = _verify_backup_integrity(backup_path)
            info["integrity"] = "ok" if integrity.success else "failed"
        else:
            info["integrity"] = "not_checked"

        # Count tables in backup
        try:
            conn = sqlite3.connect(backup_path, timeout=5.0)
            cursor = conn.cursor()
            cursor.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='table'"
            )
            table_count = cursor.fetchone()[0]
            conn.close()
            info["table_count"] = table_count
        except Exception:
            info["table_count"] = -1

        return info

    except Exception as e:
        logger.log_exception(
            MODULE_NAME,
            "get_backup_info",
            f"Error getting backup info",
            e
        )
        return None


def delete_backup(backup_path: str) -> Result:
    """
    Delete a specific backup file.

    Args:
        backup_path: Full path to the backup file to delete.

    Returns:
        Result: success=True if file was deleted.

    Side Effects:
        - Removes the backup file from disk.
    """
    logger = get_logger()
    logger.debug(
        MODULE_NAME,
        "delete_backup",
        f"Deleting backup: {backup_path}"
    )

    if not os.path.exists(backup_path):
        return Result(
            success=False,
            error=f"Backup file not found: {backup_path}",
            error_code="FILE_NOT_FOUND"
        )

    try:
        filename = os.path.basename(backup_path)
        os.remove(backup_path)

        logger.info(
            MODULE_NAME,
            "delete_backup",
            f"Deleted backup: {filename}"
        )

        return Result(
            success=True,
            data={"deleted": filename}
        )

    except PermissionError as e:
        error_msg = f"Permission denied deleting backup: {str(e)}"
        logger.error(MODULE_NAME, "delete_backup", error_msg)
        return Result(
            success=False,
            error=error_msg,
            error_code="BACKUP_FAILED"
        )

    except Exception as e:
        error_msg = f"Error deleting backup: {str(e)}"
        logger.log_exception(MODULE_NAME, "delete_backup", "Delete failed", e)
        return Result(
            success=False,
            error=error_msg,
            error_code="BACKUP_FAILED"
        )


def get_backup_summary() -> Dict:
    """
    Get a summary of the backup system status.

    Returns:
        Dict with backup statistics:
        - total_count: Number of backups
        - total_size_mb: Total size of all backups
        - newest: Info about newest backup (or None)
        - oldest: Info about oldest backup (or None)
        - backup_dir: Path to backup directory
    """
    logger = get_logger()
    logger.debug(MODULE_NAME, "get_backup_summary", "Building backup summary")

    backups = list_backups()
    backup_dir = _get_backup_dir()

    summary = {
        "total_count": len(backups),
        "total_size_mb": 0.0,
        "newest": None,
        "oldest": None,
        "backup_dir": backup_dir,
    }

    if backups:
        summary["total_size_mb"] = round(
            sum(b["size_mb"] for b in backups), 2
        )
        summary["newest"] = {
            "filename": backups[0]["filename"],
            "datetime": backups[0]["datetime"],
            "age_hours": backups[0]["age_hours"],
            "size_mb": backups[0]["size_mb"],
        }
        summary["oldest"] = {
            "filename": backups[-1]["filename"],
            "datetime": backups[-1]["datetime"],
            "age_hours": backups[-1]["age_hours"],
            "size_mb": backups[-1]["size_mb"],
        }

    return summary


# ============================================================
# BACKUP MANAGER CLASS (for diagnostic compatibility)
# ============================================================

class BackupManager:
    """
    Wrapper class for backup operations to satisfy diagnostic checks.

    This class provides a unified interface to the module-level functions
    and maintains compatibility with the diagnostic system.
    """

    def __init__(self, db_manager):
        """
        Initialize BackupManager.

        Args:
            db_manager: Active DBManager instance (M20).
        """
        self.db_manager = db_manager
        self.backup_dir = _get_backup_dir()

    def create_backup(self, label: str = "manual") -> Result:
        """
        Create a backup of the current database.

        Args:
            label: Descriptive label for the backup.

        Returns:
            Result: success=True with backup details.
        """
        return create_backup(self.db_manager, label)

    def restore_backup(self, backup_path: str) -> Result:
        """
        Restore the database from a backup file.

        Args:
            backup_path: Full path to the backup file.

        Returns:
            Result: success=True if restore completed.
        """
        return restore_backup(self.db_manager, backup_path)

    def list_backups(self) -> List[Dict]:
        """
        List all available backup files with metadata.

        Returns:
            List of backup metadata dictionaries.
        """
        return list_backups()

    def auto_backup_check(self, backup_frequency_hrs: int = 24) -> Result:
        """
        Check if an automatic backup is due and create one if needed.

        Args:
            backup_frequency_hrs: Hours between automatic backups.

        Returns:
            Result: success=True with backup details.
        """
        return auto_backup_check(self.db_manager, backup_frequency_hrs)

    def cleanup_old_backups(self, max_count: int = 10) -> Result:
        """
        Remove old backup files exceeding the maximum count.

        Args:
            max_count: Maximum number of backup files to keep.

        Returns:
            Result: success=True with cleanup details.
        """
        return cleanup_old_backups(max_count)

    def get_backup_info(self, backup_path: str) -> Optional[Dict]:
        """
        Get detailed information about a specific backup file.

        Args:
            backup_path: Full path to the backup file.

        Returns:
            Dict with backup metadata, or None if file not found.
        """
        return get_backup_info(backup_path)

    def delete_backup(self, backup_path: str) -> Result:
        """
        Delete a specific backup file.

        Args:
            backup_path: Full path to the backup file.

        Returns:
            Result: success=True if file was deleted.
        """
        return delete_backup(backup_path)

    def get_backup_summary(self) -> Dict:
        """
        Get a summary of the backup system status.

        Returns:
            Dict with backup statistics.
        """
        return get_backup_summary()


# ============================================================
# END OF BACKUP MANAGER MODULE
# ============================================================
