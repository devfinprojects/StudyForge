"""
StudyPilot Schema Module (M21)
===============================
Database schema creation, verification, migration, and default data insertion.
Creates all 18 tables defined in the PRD with full column definitions.

Dependencies: M20 (db_manager), M03 (constants)
Layer: Data (Level 2)

Features:
- Creates all 18 tables with CREATE TABLE IF NOT EXISTS
- Verifies existing schema matches expected definitions
- Auto-adds missing columns via ALTER TABLE
- Inserts protected default data (General topic, Uncategorized subtopic)
- Provides DDL retrieval for any table

Author: StudyPilot Team
Version: 1.3.0
"""

# ============================================================
# STANDARD LIBRARY IMPORTS
# ============================================================
import os
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple


# ============================================================
# STUDYPILOT IMPORTS (Level 0-1)
# ============================================================
from config.constants import (
    MODULE_NAMES,
    TABLE_NAMES,
    COLUMN_SCHEMAS,
    TABLE_UNIQUE_CONSTRAINTS,
    DEFAULT_SETTINGS,
    PROTECTED_TOPIC_ID,
    PROTECTED_SUBTOPIC_ID,
    APP_VERSION,
)
from tools.logger import get_logger, Result


# ============================================================
# MODULE IDENTITY
# ============================================================
MODULE_NAME = "schema"
MODULE_ID = "M21"


# ============================================================
# HELPER: BUILD DDL FROM COLUMN SCHEMAS
# ============================================================

def _build_column_ddl(column: Dict) -> str:
    """
    Build a single column DDL string from column schema dict.

    Args:
        column: Dict with keys: name, type, constraint.

    Returns:
        SQL column definition string.
        Example: "name TEXT NOT NULL UNIQUE"
    """
    name = column["name"]
    col_type = column["type"]
    constraint = column.get("constraint", "").strip()

    if constraint:
        return f"{name} {col_type} {constraint}"
    else:
        return f"{name} {col_type}"


def _build_create_table_ddl(table_name: str) -> Optional[str]:
    """
    Build complete CREATE TABLE IF NOT EXISTS statement for a table.

    Reads column definitions from COLUMN_SCHEMAS in constants.
    Adds table-level unique constraints from TABLE_UNIQUE_CONSTRAINTS.

    Args:
        table_name: Name of the table to generate DDL for.

    Returns:
        Complete SQL CREATE TABLE statement, or None if table not in schema.
    """
    if table_name not in COLUMN_SCHEMAS:
        return None

    columns = COLUMN_SCHEMAS[table_name]
    column_lines = []

    for col in columns:
        column_lines.append(f"    {_build_column_ddl(col)}")

    # Add table-level unique constraints if any
    if table_name in TABLE_UNIQUE_CONSTRAINTS:
        column_lines.append(f"    {TABLE_UNIQUE_CONSTRAINTS[table_name]}")

    columns_sql = ",\n".join(column_lines)

    ddl = f"CREATE TABLE IF NOT EXISTS {table_name} (\n{columns_sql}\n)"

    return ddl


# ============================================================
# CORE FUNCTIONS
# ============================================================

def create_all_tables(db_manager) -> Result:
    """
    Create all 18 database tables defined in the PRD.

    Uses CREATE TABLE IF NOT EXISTS so it's safe to call multiple times
    (idempotent). Tables are created in order to respect foreign key
    dependencies.

    Args:
        db_manager: Active DBManager instance (M20).

    Returns:
        Result: success=True with data containing created/existing counts.

    Side Effects:
        - Creates tables in the database if they don't exist.
        - Logs creation of each table.
    """
    logger = get_logger()
    logger.debug(MODULE_NAME, "create_all_tables", "Starting table creation")

    if not db_manager.is_connected:
        logger.error(MODULE_NAME, "create_all_tables", "Database not connected")
        return Result(
            success=False,
            error="Database not connected",
            error_code="DB_CONNECTION_ERROR"
        )

    # Order matters for foreign key dependencies
    # Tables with no FK dependencies first, then those that reference them
    creation_order = [
        "settings",             # T01: No FK
        "topics",               # T02: No FK
        "app_log",              # T16: No FK
        "diagnostics_results",  # T17: No FK
        "change_log",           # T18: No FK
        "subtopics",            # T03: FK → topics
        "import_history",       # T08: FK → topics
        "library_books",        # T06: FK → topics
        "content_blocks",       # T04: FK → subtopics, import_history
        "questions",            # T05: FK → subtopics, library_books
        "book_annotations",     # T07: FK → library_books, questions
        "exam_sessions",        # T09: No FK (stores IDs as JSON)
        "exam_answers",         # T10: FK → exam_sessions, questions
        "flashcard_sessions",   # T11: No FK (stores IDs as JSON)
        "learning_progress",    # T12: FK → subtopics
        "study_streaks",        # T13: No FK
        "concepts",             # T14: FK → subtopics, content_blocks, library_books
        "cross_references",     # T15: FK → subtopics
    ]

    created_count = 0
    existing_count = 0
    errors = []

    for table_name in creation_order:
        try:
            # Check if table already exists
            already_exists = db_manager.table_exists(table_name)

            # Build DDL
            ddl = _build_create_table_ddl(table_name)

            if ddl is None:
                error_msg = f"No schema definition found for table: {table_name}"
                logger.error(MODULE_NAME, "create_all_tables", error_msg)
                errors.append(error_msg)
                continue

            # Execute CREATE TABLE
            result = db_manager.execute(ddl)

            if result.success:
                if already_exists:
                    existing_count += 1
                    logger.debug(
                        MODULE_NAME,
                        "create_all_tables",
                        f"Table '{table_name}' already exists"
                    )
                else:
                    created_count += 1
                    logger.info(
                        MODULE_NAME,
                        "create_all_tables",
                        f"Created table: {table_name}"
                    )
            else:
                error_msg = f"Failed to create table '{table_name}': {result.error}"
                logger.error(MODULE_NAME, "create_all_tables", error_msg)
                errors.append(error_msg)

        except Exception as e:
            error_msg = f"Exception creating table '{table_name}': {str(e)}"
            logger.log_exception(
                MODULE_NAME,
                "create_all_tables",
                f"Failed to create {table_name}",
                e
            )
            errors.append(error_msg)

    # Build result
    total = len(creation_order)
    success_count = created_count + existing_count

    if errors:
        logger.warning(
            MODULE_NAME,
            "create_all_tables",
            f"Table creation completed with {len(errors)} errors",
            {"errors": errors}
        )
        result = Result(
            success=success_count > 0,
            data={
                "total": total,
                "created": created_count,
                "existing": existing_count,
                "failed": len(errors),
            },
            error=f"{len(errors)} tables failed to create"
        )
        for err in errors:
            result.add_warning(err)
        return result
    else:
        logger.info(
            MODULE_NAME,
            "create_all_tables",
            f"All {total} tables ready: {created_count} created, "
            f"{existing_count} already existed"
        )
        return Result(
            success=True,
            data={
                "total": total,
                "created": created_count,
                "existing": existing_count,
                "failed": 0,
            }
        )


def verify_schema(db_manager) -> Result:
    """
    Verify that all tables and columns match the expected schema.

    Checks each table exists and has all expected columns.
    Auto-repairs missing columns by adding them with ALTER TABLE.

    Args:
        db_manager: Active DBManager instance (M20).

    Returns:
        Result: success=True if schema is valid (or was repaired).
               data contains list of issues found.

    Side Effects:
        - May add missing columns via ALTER TABLE ADD COLUMN.
        - Logs all issues found and repairs made.
    """
    logger = get_logger()
    logger.debug(MODULE_NAME, "verify_schema", "Starting schema verification")

    if not db_manager.is_connected:
        logger.error(MODULE_NAME, "verify_schema", "Database not connected")
        return Result(
            success=False,
            error="Database not connected",
            error_code="DB_CONNECTION_ERROR"
        )

    issues = []
    repaired = []
    failures = []

    for table_name, expected_columns in COLUMN_SCHEMAS.items():
        # Check table exists
        if not db_manager.table_exists(table_name):
            issue = {
                "type": "missing_table",
                "table": table_name,
                "message": f"Table '{table_name}' does not exist",
                "repaired": False,
            }

            # Try to auto-create
            ddl = _build_create_table_ddl(table_name)
            if ddl:
                result = db_manager.execute(ddl)
                if result.success:
                    issue["repaired"] = True
                    issue["message"] += " → AUTO-CREATED"
                    repaired.append(table_name)
                    logger.warning(
                        MODULE_NAME,
                        "verify_schema",
                        f"Auto-created missing table: {table_name}"
                    )
                else:
                    failures.append(table_name)
                    logger.error(
                        MODULE_NAME,
                        "verify_schema",
                        f"Failed to auto-create table: {table_name}"
                    )

            issues.append(issue)
            continue

        # Check columns
        actual_columns = db_manager.get_table_columns(table_name)
        if actual_columns is None:
            issues.append({
                "type": "column_read_error",
                "table": table_name,
                "message": f"Cannot read columns for table '{table_name}'",
                "repaired": False,
            })
            continue

        actual_col_names = {col["name"] for col in actual_columns}

        for expected_col in expected_columns:
            col_name = expected_col["name"]

            if col_name not in actual_col_names:
                issue = {
                    "type": "missing_column",
                    "table": table_name,
                    "column": col_name,
                    "message": (
                        f"Column '{col_name}' missing from "
                        f"table '{table_name}'"
                    ),
                    "repaired": False,
                }

                # Try to auto-add column
                repair_result = _add_missing_column(
                    db_manager, table_name, expected_col
                )

                if repair_result.success:
                    issue["repaired"] = True
                    issue["message"] += " → AUTO-ADDED"
                    repaired.append(f"{table_name}.{col_name}")
                    logger.warning(
                        MODULE_NAME,
                        "verify_schema",
                        f"Auto-added missing column: {table_name}.{col_name}"
                    )
                else:
                    failures.append(f"{table_name}.{col_name}")
                    logger.error(
                        MODULE_NAME,
                        "verify_schema",
                        f"Failed to add column: {table_name}.{col_name}: "
                        f"{repair_result.error}"
                    )

                issues.append(issue)

    # Build result
    if not issues:
        logger.info(
            MODULE_NAME,
            "verify_schema",
            "Schema verification passed: all tables and columns present"
        )
        return Result(
            success=True,
            data={
                "issues": [],
                "repaired": [],
                "failures": [],
                "status": "pass",
            }
        )

    all_repaired = len(failures) == 0
    status = "repaired" if all_repaired else "failed"

    logger.info(
        MODULE_NAME,
        "verify_schema",
        f"Schema verification: {len(issues)} issues found, "
        f"{len(repaired)} repaired, {len(failures)} failed",
        {"issues_count": len(issues)}
    )

    return Result(
        success=all_repaired,
        data={
            "issues": issues,
            "repaired": repaired,
            "failures": failures,
            "status": status,
        }
    )


def _add_missing_column(db_manager, table_name: str, column: Dict) -> Result:
    """
    Add a missing column to an existing table via ALTER TABLE.

    Constructs appropriate DEFAULT clause from the column constraint.

    Args:
        db_manager: Active DBManager instance.
        table_name: Name of the table to alter.
        column: Column schema dict with name, type, constraint.

    Returns:
        Result: success=True if column was added.
    """
    logger = get_logger()

    col_name = column["name"]
    col_type = column["type"]
    constraint = column.get("constraint", "")

    # Extract DEFAULT value from constraint for ALTER TABLE
    default_clause = _extract_default_for_alter(col_type, constraint)

    # Build ALTER TABLE statement
    alter_sql = f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_type}"

    if default_clause:
        alter_sql += f" {default_clause}"

    logger.debug(
        MODULE_NAME,
        "_add_missing_column",
        f"Adding column: {alter_sql}"
    )

    return db_manager.execute(alter_sql)


def _extract_default_for_alter(col_type: str, constraint: str) -> str:
    """
    Extract or generate a DEFAULT clause for ALTER TABLE ADD COLUMN.

    SQLite requires ALTER TABLE ADD COLUMN to have a DEFAULT value
    for NOT NULL columns (since existing rows need a value).

    Args:
        col_type: Column data type (TEXT, INTEGER, REAL, BLOB).
        constraint: Column constraint string from schema.

    Returns:
        DEFAULT clause string, or empty string if not needed.
    """
    # Check if constraint already has a DEFAULT
    constraint_upper = constraint.upper()

    if "DEFAULT" in constraint_upper:
        # Extract the DEFAULT part
        parts = constraint.split("DEFAULT")
        if len(parts) > 1:
            default_val = parts[-1].strip()
            # Remove trailing constraint keywords
            for keyword in ["NOT NULL", "UNIQUE", "REFERENCES", "PRIMARY"]:
                idx = default_val.upper().find(keyword)
                if idx > 0:
                    default_val = default_val[:idx].strip()
            return f"DEFAULT {default_val}"

    # If NOT NULL but no DEFAULT, provide sensible defaults
    if "NOT NULL" in constraint_upper:
        if col_type == "TEXT":
            return "DEFAULT ''"
        elif col_type == "INTEGER":
            return "DEFAULT 0"
        elif col_type == "REAL":
            return "DEFAULT 0.0"
        elif col_type == "BLOB":
            return ""
        else:
            return "DEFAULT ''"

    return ""


def insert_default_data(db_manager) -> Result:
    """
    Insert protected default data required for system operation.

    Creates:
    - Topic "General" (id=1) - cannot be deleted
    - Subtopic "Uncategorized" (id=1, topic_id=1) - cannot be deleted
    - All default settings from DEFAULT_SETTINGS

    Safe to call multiple times - uses INSERT OR IGNORE to skip
    existing records.

    Args:
        db_manager: Active DBManager instance (M20).

    Returns:
        Result: success=True with data containing insertion counts.

    Side Effects:
        - Inserts default topic and subtopic if not present.
        - Inserts all default settings if not present.
    """
    logger = get_logger()
    logger.debug(MODULE_NAME, "insert_default_data", "Inserting default data")

    if not db_manager.is_connected:
        logger.error(MODULE_NAME, "insert_default_data", "Database not connected")
        return Result(
            success=False,
            error="Database not connected",
            error_code="DB_CONNECTION_ERROR"
        )

    now = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    inserted_counts = {
        "topics": 0,
        "subtopics": 0,
        "settings": 0,
    }
    errors = []

    # --- Insert default topic: "General" ---
    try:
        existing_topic = db_manager.fetch_one(
            f"SELECT id FROM {TABLE_NAMES['topics']} WHERE id = ?",
            (PROTECTED_TOPIC_ID,)
        )

        if existing_topic is None:
            result = db_manager.execute(
                f"""
                INSERT INTO {TABLE_NAMES['topics']}
                (id, name, description, color_code, sort_order, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    PROTECTED_TOPIC_ID,
                    "General",
                    "Default topic for uncategorized content",
                    "#4A90D9",
                    0,
                    now,
                    now,
                )
            )

            if result.success:
                inserted_counts["topics"] = 1
                logger.info(
                    MODULE_NAME,
                    "insert_default_data",
                    "Created default topic: General (id=1)"
                )
            else:
                errors.append(f"Failed to create default topic: {result.error}")
        else:
            logger.debug(
                MODULE_NAME,
                "insert_default_data",
                "Default topic 'General' already exists"
            )

    except Exception as e:
        error_msg = f"Error creating default topic: {str(e)}"
        logger.log_exception(MODULE_NAME, "insert_default_data", error_msg, e)
        errors.append(error_msg)

    # --- Insert default subtopic: "Uncategorized" ---
    try:
        existing_subtopic = db_manager.fetch_one(
            f"SELECT id FROM {TABLE_NAMES['subtopics']} WHERE id = ?",
            (PROTECTED_SUBTOPIC_ID,)
        )

        if existing_subtopic is None:
            result = db_manager.execute(
                f"""
                INSERT INTO {TABLE_NAMES['subtopics']}
                (id, topic_id, name, description, sort_order, mastery_pct,
                 created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    PROTECTED_SUBTOPIC_ID,
                    PROTECTED_TOPIC_ID,
                    "Uncategorized",
                    "Default subtopic for unassigned content",
                    0,
                    0.0,
                    now,
                    now,
                )
            )

            if result.success:
                inserted_counts["subtopics"] = 1
                logger.info(
                    MODULE_NAME,
                    "insert_default_data",
                    "Created default subtopic: Uncategorized (id=1)"
                )
            else:
                errors.append(f"Failed to create default subtopic: {result.error}")
        else:
            logger.debug(
                MODULE_NAME,
                "insert_default_data",
                "Default subtopic 'Uncategorized' already exists"
            )

    except Exception as e:
        error_msg = f"Error creating default subtopic: {str(e)}"
        logger.log_exception(MODULE_NAME, "insert_default_data", error_msg, e)
        errors.append(error_msg)

    # --- Insert all default settings ---
    try:
        settings_inserted = _insert_default_settings(db_manager, now)
        inserted_counts["settings"] = settings_inserted

    except Exception as e:
        error_msg = f"Error inserting default settings: {str(e)}"
        logger.log_exception(MODULE_NAME, "insert_default_data", error_msg, e)
        errors.append(error_msg)

    # --- Build result ---
    if errors:
        result = Result(
            success=True,
            data=inserted_counts,
        )
        for err in errors:
            result.add_warning(err)

        logger.warning(
            MODULE_NAME,
            "insert_default_data",
            f"Default data insertion completed with {len(errors)} warnings",
            {"counts": inserted_counts, "errors": errors}
        )
        return result
    else:
        logger.info(
            MODULE_NAME,
            "insert_default_data",
            f"Default data insertion complete",
            {"counts": inserted_counts}
        )
        return Result(success=True, data=inserted_counts)


def _insert_default_settings(db_manager, timestamp: str) -> int:
    """
    Insert all default settings from DEFAULT_SETTINGS if not present.

    Uses individual INSERT OR IGNORE to skip existing keys.

    Args:
        db_manager: Active DBManager instance.
        timestamp: ISO timestamp for updated_at field.

    Returns:
        Number of settings inserted.
    """
    logger = get_logger()
    inserted = 0

    for key, config in DEFAULT_SETTINGS.items():
        try:
            # Check if setting already exists
            existing = db_manager.fetch_one(
                f"SELECT key FROM {TABLE_NAMES['settings']} WHERE key = ?",
                (key,)
            )

            if existing is None:
                result = db_manager.execute(
                    f"""
                    INSERT INTO {TABLE_NAMES['settings']}
                    (key, value, data_type, category, description, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        key,
                        config["value"],
                        config["data_type"],
                        config["category"],
                        config["description"],
                        timestamp,
                    )
                )

                if result.success:
                    inserted += 1
                else:
                    logger.warning(
                        MODULE_NAME,
                        "_insert_default_settings",
                        f"Failed to insert setting '{key}': {result.error}"
                    )
            else:
                logger.debug(
                    MODULE_NAME,
                    "_insert_default_settings",
                    f"Setting '{key}' already exists, skipping"
                )

        except Exception as e:
            logger.warning(
                MODULE_NAME,
                "_insert_default_settings",
                f"Error inserting setting '{key}': {str(e)}"
            )

    if inserted > 0:
        logger.info(
            MODULE_NAME,
            "_insert_default_settings",
            f"Inserted {inserted} default settings"
        )

    return inserted


def get_table_ddl(table_name: str) -> Optional[str]:
    """
    Get the CREATE TABLE DDL statement for a specific table.

    Args:
        table_name: Name of the table.

    Returns:
        SQL CREATE TABLE statement string, or None if table not in schema.
    """
    logger = get_logger()
    logger.debug(
        MODULE_NAME,
        "get_table_ddl",
        f"Getting DDL for table: {table_name}"
    )

    ddl = _build_create_table_ddl(table_name)

    if ddl is None:
        logger.warning(
            MODULE_NAME,
            "get_table_ddl",
            f"No schema definition found for table: {table_name}"
        )

    return ddl


def get_all_table_ddls() -> Dict[str, str]:
    """
    Get CREATE TABLE DDL statements for all tables.

    Returns:
        Dict mapping table name to DDL string.
    """
    logger = get_logger()
    logger.debug(MODULE_NAME, "get_all_table_ddls", "Getting all table DDLs")

    ddls = {}
    for table_name in COLUMN_SCHEMAS:
        ddl = _build_create_table_ddl(table_name)
        if ddl:
            ddls[table_name] = ddl

    logger.debug(
        MODULE_NAME,
        "get_all_table_ddls",
        f"Generated DDLs for {len(ddls)} tables"
    )

    return ddls


def get_expected_tables() -> List[str]:
    """
    Get list of all expected table names.

    Returns:
        List of table name strings in creation order.
    """
    return list(COLUMN_SCHEMAS.keys())


def get_expected_columns(table_name: str) -> Optional[List[Dict]]:
    """
    Get expected column definitions for a table.

    Args:
        table_name: Name of the table.

    Returns:
        List of column schema dicts, or None if table not found.
    """
    return COLUMN_SCHEMAS.get(table_name)


def get_schema_summary(db_manager) -> Dict:
    """
    Get a summary of the current database schema status.

    Compares expected schema with actual database state.

    Args:
        db_manager: Active DBManager instance.

    Returns:
        Dict with schema summary information.
    """
    logger = get_logger()
    logger.debug(MODULE_NAME, "get_schema_summary", "Building schema summary")

    summary = {
        "expected_tables": len(COLUMN_SCHEMAS),
        "actual_tables": 0,
        "missing_tables": [],
        "extra_tables": [],
        "table_details": {},
    }

    if not db_manager.is_connected:
        return summary

    # Get actual tables
    actual_tables = db_manager.get_all_tables()
    summary["actual_tables"] = len(actual_tables)

    expected_set = set(COLUMN_SCHEMAS.keys())
    actual_set = set(actual_tables)

    summary["missing_tables"] = sorted(list(expected_set - actual_set))
    summary["extra_tables"] = sorted(list(actual_set - expected_set))

    # Get details per table
    for table_name in sorted(expected_set & actual_set):
        actual_cols = db_manager.get_table_columns(table_name)
        expected_cols = COLUMN_SCHEMAS.get(table_name, [])

        actual_col_names = set()
        if actual_cols:
            actual_col_names = {col["name"] for col in actual_cols}

        expected_col_names = {col["name"] for col in expected_cols}

        row_count = db_manager.get_table_row_count(table_name)

        summary["table_details"][table_name] = {
            "expected_columns": len(expected_cols),
            "actual_columns": len(actual_col_names),
            "missing_columns": sorted(list(expected_col_names - actual_col_names)),
            "extra_columns": sorted(list(actual_col_names - expected_col_names)),
            "row_count": row_count,
        }

    return summary


def drop_all_tables(db_manager) -> Result:
    """
    Drop all StudyPilot tables from the database.

    WARNING: This permanently deletes all data!
    Used only by reset function (M31) after confirmation.

    Tables are dropped in reverse order to respect foreign key constraints.

    Args:
        db_manager: Active DBManager instance.

    Returns:
        Result: success=True with count of dropped tables.

    Side Effects:
        - Permanently deletes all data in all tables.
    """
    logger = get_logger()
    logger.warning(
        MODULE_NAME,
        "drop_all_tables",
        "DROPPING ALL TABLES - This deletes all data!"
    )

    if not db_manager.is_connected:
        return Result(
            success=False,
            error="Database not connected",
            error_code="DB_CONNECTION_ERROR"
        )

    # Reverse order to respect FK dependencies
    drop_order = [
        "cross_references",     # T15: FK → subtopics
        "concepts",             # T14: FK → subtopics, content_blocks, library_books
        "study_streaks",        # T13: No FK
        "learning_progress",    # T12: FK → subtopics
        "flashcard_sessions",   # T11: No FK
        "exam_answers",         # T10: FK → exam_sessions, questions
        "exam_sessions",        # T09: No FK
        "book_annotations",     # T07: FK → library_books, questions
        "questions",            # T05: FK → subtopics, library_books
        "content_blocks",       # T04: FK → subtopics, import_history
        "library_books",        # T06: FK → topics
        "import_history",       # T08: FK → topics
        "subtopics",            # T03: FK → topics
        "topics",               # T02: No FK
        "change_log",           # T18: No FK
        "diagnostics_results",  # T17: No FK
        "app_log",              # T16: No FK
        "settings",             # T01: No FK
    ]

    dropped = 0
    errors = []

    for table_name in drop_order:
        try:
            result = db_manager.execute(f"DROP TABLE IF EXISTS {table_name}")
            if result.success:
                dropped += 1
                logger.debug(
                    MODULE_NAME,
                    "drop_all_tables",
                    f"Dropped table: {table_name}"
                )
            else:
                errors.append(f"Failed to drop {table_name}: {result.error}")

        except Exception as e:
            errors.append(f"Error dropping {table_name}: {str(e)}")

    if errors:
        logger.error(
            MODULE_NAME,
            "drop_all_tables",
            f"Drop completed with {len(errors)} errors",
            {"errors": errors}
        )
        result = Result(
            success=dropped > 0,
            data={"dropped": dropped, "failed": len(errors)}
        )
        for err in errors:
            result.add_warning(err)
        return result
    else:
        logger.info(
            MODULE_NAME,
            "drop_all_tables",
            f"Successfully dropped {dropped} tables"
        )
        return Result(success=True, data={"dropped": dropped, "failed": 0})


def drop_data_tables(db_manager) -> Result:
    """
    Drop all data tables but preserve settings table.

    Used by data-only reset to clear content while keeping configuration.

    Args:
        db_manager: Active DBManager instance.

    Returns:
        Result: success=True with count of dropped tables.

    Side Effects:
        - Deletes all data except settings.
    """
    logger = get_logger()
    logger.warning(
        MODULE_NAME,
        "drop_data_tables",
        "Dropping data tables (preserving settings)"
    )

    if not db_manager.is_connected:
        return Result(
            success=False,
            error="Database not connected",
            error_code="DB_CONNECTION_ERROR"
        )

    # All tables except settings
    data_tables = [
        "cross_references",
        "concepts",
        "study_streaks",
        "learning_progress",
        "flashcard_sessions",
        "exam_answers",
        "exam_sessions",
        "book_annotations",
        "questions",
        "content_blocks",
        "library_books",
        "import_history",
        "subtopics",
        "topics",
        "change_log",
        "diagnostics_results",
        "app_log",
    ]

    dropped = 0
    errors = []

    for table_name in data_tables:
        try:
            result = db_manager.execute(f"DROP TABLE IF EXISTS {table_name}")
            if result.success:
                dropped += 1
            else:
                errors.append(f"Failed to drop {table_name}: {result.error}")
        except Exception as e:
            errors.append(f"Error dropping {table_name}: {str(e)}")

    logger.info(
        MODULE_NAME,
        "drop_data_tables",
        f"Dropped {dropped} data tables, {len(errors)} errors"
    )

    if errors:
        result = Result(success=True, data={"dropped": dropped})
        for err in errors:
            result.add_warning(err)
        return result

    return Result(success=True, data={"dropped": dropped})


def get_table_stats(db_manager) -> Dict[str, int]:
    """
    Get row counts for all tables.

    Args:
        db_manager: Active DBManager instance.

    Returns:
        Dict mapping table name to row count.
    """
    logger = get_logger()
    logger.debug(MODULE_NAME, "get_table_stats", "Getting table statistics")

    stats = {}

    if not db_manager.is_connected:
        return stats

    for table_name in COLUMN_SCHEMAS:
        if db_manager.table_exists(table_name):
            stats[table_name] = db_manager.get_table_row_count(table_name)
        else:
            stats[table_name] = -1  # Table doesn't exist

    return stats


# ============================================================
# END OF SCHEMA MODULE
# ============================================================