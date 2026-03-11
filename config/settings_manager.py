"""
StudyForge Settings Manager Module (M02)
==========================================
Manages all application settings with in-memory caching,
type conversion, validation, persistence, and wizard data collection.

Dependencies: M20 (db_manager), M03 (constants), M32 (logger)
Layer: Config (Level 3)

Features:
- Load all settings to memory dict on startup for performance
- Type-safe get/set with automatic conversion (str/int/float/bool/json)
- Write-through: set_setting writes to DB immediately + updates cache
- Missing key auto-recovery: inserts default value if key not found
- Category-based grouping for UI display
- Validation rules enforcement (enum values, numeric ranges)
- Wizard data collection for first-run initialization
- Export/import settings as JSON for backup/transfer
- Thread-safe via db_manager's locking

Author: StudyForge Team
Version: 1.3.0
"""

# ============================================================
# STANDARD LIBRARY IMPORTS
# ============================================================
import json
from datetime import datetime
from typing import Any, Dict, List, Optional, Union


# ============================================================
# STUDYFORGE IMPORTS (Level 0-1)
# ============================================================
from config.constants import (
    MODULE_NAMES,
    TABLE_NAMES,
    DEFAULT_SETTINGS,
    SETTING_CATEGORIES,
    VALIDATION_RULES,
    SettingDataTypes,
    APP_VERSION,
)
from tools.logger import get_logger, Result


# ============================================================
# MODULE IDENTITY
# ============================================================
MODULE_NAME = "settings_manager"
MODULE_ID = "M02"


# ============================================================
# SETTINGS MANAGER CLASS
# ============================================================

class SettingsManager:
    """
    Manages application-wide settings for StudyForge.

    Settings are stored in the SQLite 'settings' table and cached
    in memory for fast access. Every read comes from cache, every
    write goes to both DB and cache (write-through pattern).

    Type Conversion:
        Settings are stored as TEXT in SQLite. The data_type column
        indicates the intended Python type. get_setting() automatically
        converts the string value to the correct Python type.

        - "str"   → str   (no conversion)
        - "int"   → int   (via int())
        - "float" → float (via float())
        - "bool"  → bool  ("true"/"false" → True/False)
        - "json"  → Any   (via json.loads())

    Usage:
        settings = SettingsManager(db_manager)
        settings.load_all_settings()

        theme = settings.get_setting("theme_mode")        # → "dark"
        timer = settings.get_setting("default_timer_sec")  # → 60 (int)
        strict = settings.get_setting("exam_strict_mode")  # → True (bool)

        settings.set_setting("theme_mode", "light")        # Writes to DB + cache
    """

    def __init__(self, db_manager) -> None:
        """
        Initialize SettingsManager with a database manager.

        Does NOT load settings automatically. Call load_all_settings()
        explicitly after initialization.

        Args:
            db_manager: Active DBManager instance (M20).
        """
        self._logger = get_logger()
        self._logger.debug(MODULE_NAME, "__init__", "Initializing Settings Manager")

        self._db_manager = db_manager
        self._cache: Dict[str, Dict] = {}
        self._loaded = False

        self._logger.debug(
            MODULE_NAME,
            "__init__",
            "Settings Manager initialized (cache empty, call load_all_settings)"
        )

    # --------------------------------------------------------
    # LOADING
    # --------------------------------------------------------

    def load_all_settings(self) -> Dict:
        """
        Load all settings from database into memory cache.

        Reads every row from the settings table and stores in _cache.
        For each key in DEFAULT_SETTINGS that is missing from the DB,
        auto-inserts the default value and logs a WARNING.

        Called once during startup after schema is created.

        Returns:
            Dict of all settings: {key: converted_value}

        Side Effects:
            - Populates _cache with all settings
            - May insert missing default settings into DB
            - Sets _loaded flag to True
        """
        self._logger.debug(
            MODULE_NAME,
            "load_all_settings",
            "Loading all settings from database"
        )

        if not self._db_manager.is_connected:
            self._logger.error(
                MODULE_NAME,
                "load_all_settings",
                "Database not connected"
            )
            return {}

        try:
            # Read all settings from DB
            rows = self._db_manager.fetch_all(
                f"SELECT * FROM {TABLE_NAMES['settings']}"
            )

            # Populate cache
            self._cache = {}

            if rows:
                for row in rows:
                    key = row["key"]
                    self._cache[key] = {
                        "value": row["value"],
                        "data_type": row["data_type"],
                        "category": row["category"],
                        "description": row.get("description", ""),
                        "updated_at": row.get("updated_at", ""),
                    }

            self._logger.debug(
                MODULE_NAME,
                "load_all_settings",
                f"Loaded {len(self._cache)} settings from database"
            )

            # Check for missing defaults and auto-insert
            missing_count = self._insert_missing_defaults()

            self._loaded = True

            self._logger.info(
                MODULE_NAME,
                "load_all_settings",
                f"Settings loaded: {len(self._cache)} total, "
                f"{missing_count} missing defaults inserted"
            )

            # Return simple key→value dict with type conversion
            return self._get_all_converted()

        except Exception as e:
            self._logger.log_exception(
                MODULE_NAME,
                "load_all_settings",
                "Failed to load settings",
                e
            )
            return {}

    def _insert_missing_defaults(self) -> int:
        """
        Check for missing default settings and insert them.

        Compares keys in DEFAULT_SETTINGS with keys in cache.
        Any missing keys are inserted into DB and added to cache.

        Returns:
            Count of missing settings that were inserted.
        """
        missing_count = 0
        now = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")

        for key, config in DEFAULT_SETTINGS.items():
            if key not in self._cache:
                self._logger.warning(
                    MODULE_NAME,
                    "_insert_missing_defaults",
                    f"Missing setting '{key}', inserting default: '{config['value']}'"
                )

                # Insert into DB
                result = self._db_manager.execute(
                    f"""
                    INSERT OR IGNORE INTO {TABLE_NAMES['settings']}
                    (key, value, data_type, category, description, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        key,
                        config["value"],
                        config["data_type"],
                        config["category"],
                        config["description"],
                        now,
                    )
                )

                if result.success:
                    # Add to cache
                    self._cache[key] = {
                        "value": config["value"],
                        "data_type": config["data_type"],
                        "category": config["category"],
                        "description": config["description"],
                        "updated_at": now,
                    }
                    missing_count += 1
                else:
                    self._logger.error(
                        MODULE_NAME,
                        "_insert_missing_defaults",
                        f"Failed to insert default for '{key}': {result.error}"
                    )

        return missing_count

    # --------------------------------------------------------
    # GET SETTINGS
    # --------------------------------------------------------

    def get_setting(self, key: str) -> Any:
        """
        Get a single setting value with automatic type conversion.

        Reads from in-memory cache for performance.
        If key is not found in cache, attempts to recover by
        inserting the default value.

        Type conversion based on data_type:
            - "str"   → str
            - "int"   → int
            - "float" → float
            - "bool"  → bool (true/false strings)
            - "json"  → parsed JSON object

        Args:
            key: Setting key name (e.g., "theme_mode", "default_timer_sec").

        Returns:
            The setting value converted to its correct Python type.
            Returns the default value if key not found.
            Returns None if key has no default either.
        """
        # Check cache first
        if key in self._cache:
            return self._convert_value(
                self._cache[key]["value"],
                self._cache[key]["data_type"]
            )

        # Key not in cache — try to recover
        self._logger.warning(
            MODULE_NAME,
            "get_setting",
            f"Setting '{key}' not in cache, attempting recovery"
        )

        # Check if it has a default
        if key in DEFAULT_SETTINGS:
            default_config = DEFAULT_SETTINGS[key]
            default_value = default_config["value"]

            # Insert into DB and cache
            now = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
            self._db_manager.execute(
                f"""
                INSERT OR IGNORE INTO {TABLE_NAMES['settings']}
                (key, value, data_type, category, description, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    key,
                    default_config["value"],
                    default_config["data_type"],
                    default_config["category"],
                    default_config["description"],
                    now,
                )
            )

            self._cache[key] = {
                "value": default_config["value"],
                "data_type": default_config["data_type"],
                "category": default_config["category"],
                "description": default_config["description"],
                "updated_at": now,
            }

            self._logger.info(
                MODULE_NAME,
                "get_setting",
                f"Recovered setting '{key}' with default: '{default_value}'"
            )

            return self._convert_value(
                default_config["value"],
                default_config["data_type"]
            )

        # No default exists
        self._logger.error(
            MODULE_NAME,
            "get_setting",
            f"Setting '{key}' not found and has no default"
        )
        return None

    def get_setting_raw(self, key: str) -> Optional[str]:
        """
        Get a setting value as raw string without type conversion.

        Args:
            key: Setting key name.

        Returns:
            Raw string value, or None if not found.
        """
        if key in self._cache:
            return self._cache[key]["value"]
        return None

    def get_setting_info(self, key: str) -> Optional[Dict]:
        """
        Get full setting information including metadata.

        Args:
            key: Setting key name.

        Returns:
            Dict with value, data_type, category, description, updated_at.
            None if key not found.
        """
        if key in self._cache:
            info = dict(self._cache[key])
            info["key"] = key
            info["converted_value"] = self._convert_value(
                info["value"], info["data_type"]
            )
            return info
        return None

    def get_all_by_category(self, category: str) -> Dict[str, Any]:
        """
        Get all settings in a specific category with converted values.

        Args:
            category: Category string (e.g., "system", "display", "ai").

        Returns:
            Dict mapping key to converted value for all settings
            in the specified category. Empty dict if no matches.
        """
        self._logger.debug(
            MODULE_NAME,
            "get_all_by_category",
            f"Getting settings for category: {category}"
        )

        result = {}

        for key, data in self._cache.items():
            if data["category"] == category:
                result[key] = self._convert_value(
                    data["value"], data["data_type"]
                )

        return result

    def get_all_settings(self) -> Dict[str, Any]:
        """
        Get all settings as a flat dict with converted values.

        Returns:
            Dict mapping every key to its converted value.
        """
        return self._get_all_converted()

    def get_all_settings_detailed(self) -> Dict[str, Dict]:
        """
        Get all settings with full metadata.

        Returns:
            Dict mapping key to full info dict including
            value, data_type, category, description, converted_value.
        """
        result = {}

        for key, data in self._cache.items():
            info = dict(data)
            info["key"] = key
            info["converted_value"] = self._convert_value(
                data["value"], data["data_type"]
            )
            result[key] = info

        return result

    def get_categories(self) -> List[str]:
        """
        Get list of all setting categories that have settings.

        Returns:
            Sorted list of unique category strings.
        """
        categories = set()
        for data in self._cache.values():
            categories.add(data["category"])
        return sorted(list(categories))

    # --------------------------------------------------------
    # SET SETTINGS
    # --------------------------------------------------------

    def set_setting(self, key: str, value: Any) -> Result:
        """
        Write a single setting value to DB and update cache.

        Validates the value before writing if validation rules exist.
        Converts Python types to string for storage.

        Args:
            key: Setting key name.
            value: New value (will be converted to string for storage).

        Returns:
            Result: success=True if setting was updated.

        Side Effects:
            - Updates the settings table in the database.
            - Updates the in-memory cache.
        """
        self._logger.debug(
            MODULE_NAME,
            "set_setting",
            f"Setting '{key}' = '{value}'"
        )

        # Determine data type
        data_type = "str"
        category = "general"
        description = ""

        if key in self._cache:
            data_type = self._cache[key]["data_type"]
            category = self._cache[key]["category"]
            description = self._cache[key].get("description", "")
        elif key in DEFAULT_SETTINGS:
            data_type = DEFAULT_SETTINGS[key]["data_type"]
            category = DEFAULT_SETTINGS[key]["category"]
            description = DEFAULT_SETTINGS[key]["description"]

        # Validate
        validation_result = self.validate_setting(key, value)
        if not validation_result.success:
            self._logger.warning(
                MODULE_NAME,
                "set_setting",
                f"Validation failed for '{key}': {validation_result.error}"
            )
            return validation_result

        # Convert value to string for storage
        str_value = self._to_string(value, data_type)

        now = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")

        # Check if key exists in DB
        existing = self._db_manager.fetch_one(
            f"SELECT key FROM {TABLE_NAMES['settings']} WHERE key = ?",
            (key,)
        )

        if existing:
            # UPDATE existing
            result = self._db_manager.execute(
                f"""
                UPDATE {TABLE_NAMES['settings']}
                SET value = ?, updated_at = ?
                WHERE key = ?
                """,
                (str_value, now, key)
            )
        else:
            # INSERT new
            result = self._db_manager.execute(
                f"""
                INSERT INTO {TABLE_NAMES['settings']}
                (key, value, data_type, category, description, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (key, str_value, data_type, category, description, now)
            )

        if result.success:
            # Update cache
            self._cache[key] = {
                "value": str_value,
                "data_type": data_type,
                "category": category,
                "description": description,
                "updated_at": now,
            }

            self._logger.info(
                MODULE_NAME,
                "set_setting",
                f"Setting updated: '{key}' = '{str_value}'"
            )

            return Result(success=True, data={"key": key, "value": str_value})
        else:
            self._logger.error(
                MODULE_NAME,
                "set_setting",
                f"Failed to write setting '{key}': {result.error}"
            )
            return Result(
                success=False,
                error=f"Failed to save setting: {result.error}",
                error_code="DB_QUERY_ERROR"
            )

    def set_multiple(self, settings: Dict[str, Any]) -> Result:
        """
        Set multiple settings at once.

        Validates and writes each setting. Continues on individual
        failures and reports all results.

        Args:
            settings: Dict mapping key to new value.

        Returns:
            Result: success=True if all settings updated.
                   data contains success/failure counts.
        """
        self._logger.debug(
            MODULE_NAME,
            "set_multiple",
            f"Setting {len(settings)} settings"
        )

        success_count = 0
        failure_count = 0
        errors = []

        for key, value in settings.items():
            result = self.set_setting(key, value)
            if result.success:
                success_count += 1
            else:
                failure_count += 1
                errors.append(f"{key}: {result.error}")

        total_result = Result(
            success=failure_count == 0,
            data={
                "total": len(settings),
                "success": success_count,
                "failed": failure_count,
            }
        )

        for err in errors:
            total_result.add_warning(err)

        if failure_count > 0:
            total_result.error = f"{failure_count} settings failed to update"

        self._logger.info(
            MODULE_NAME,
            "set_multiple",
            f"Set {success_count}/{len(settings)} settings, {failure_count} failed"
        )

        return total_result

    # --------------------------------------------------------
    # VALIDATION
    # --------------------------------------------------------

    def validate_setting(self, key: str, value: Any) -> Result:
        """
        Validate a setting value before writing.

        Checks:
        1. Type compatibility with declared data_type
        2. Enum membership for constrained values
        3. Numeric range for bounded values

        Args:
            key: Setting key name.
            value: Value to validate.

        Returns:
            Result: success=True if value is valid.
                   error contains description of validation failure.
        """
        # Check validation rules
        if key in VALIDATION_RULES:
            rule = VALIDATION_RULES[key]
            rule_type = rule.get("type")

            if rule_type == "enum":
                valid_values = rule.get("values", [])
                str_value = str(value)
                if str_value not in valid_values:
                    return Result(
                        success=False,
                        error=f"Invalid value '{value}' for '{key}'. "
                              f"Must be one of: {valid_values}",
                        error_code="VALIDATION_ERROR"
                    )

            elif rule_type == "range":
                try:
                    num_value = float(value)
                    min_val = rule.get("min", float("-inf"))
                    max_val = rule.get("max", float("inf"))

                    if num_value < min_val or num_value > max_val:
                        return Result(
                            success=False,
                            error=f"Value {value} for '{key}' out of range "
                                  f"[{min_val}, {max_val}]",
                            error_code="VALIDATION_ERROR"
                        )
                except (ValueError, TypeError):
                    return Result(
                        success=False,
                        error=f"Value '{value}' for '{key}' must be numeric",
                        error_code="VALIDATION_ERROR"
                    )

        # Check data type compatibility
        data_type = None
        if key in self._cache:
            data_type = self._cache[key]["data_type"]
        elif key in DEFAULT_SETTINGS:
            data_type = DEFAULT_SETTINGS[key]["data_type"]

        if data_type:
            type_check = self._validate_type(value, data_type)
            if not type_check.success:
                return type_check

        return Result(success=True)

    def _validate_type(self, value: Any, data_type: str) -> Result:
        """
        Validate that a value can be converted to the expected type.

        Args:
            value: Value to check.
            data_type: Expected type string (str/int/float/bool/json).

        Returns:
            Result: success=True if value is type-compatible.
        """
        try:
            if data_type == SettingDataTypes.INT.value:
                int(value)
            elif data_type == SettingDataTypes.FLOAT.value:
                float(value)
            elif data_type == SettingDataTypes.BOOL.value:
                str_val = str(value).lower()
                if str_val not in ("true", "false", "1", "0", "yes", "no"):
                    return Result(
                        success=False,
                        error=f"Boolean value must be true/false, got '{value}'",
                        error_code="VALIDATION_ERROR"
                    )
            elif data_type == SettingDataTypes.JSON.value:
                if isinstance(value, str):
                    json.loads(value)
                # If not string, it will be serialized, which is fine
            # str type always passes
            return Result(success=True)

        except (ValueError, TypeError, json.JSONDecodeError) as e:
            return Result(
                success=False,
                error=f"Type mismatch: expected {data_type}, "
                      f"got '{value}' ({type(value).__name__}): {str(e)}",
                error_code="VALIDATION_ERROR"
            )

    # --------------------------------------------------------
    # RESET
    # --------------------------------------------------------

    def reset_to_defaults(self) -> Result:
        """
        Reset all settings to their default values.

        Overwrites every setting in DEFAULT_SETTINGS with its default.
        Settings not in DEFAULT_SETTINGS are left unchanged.

        Returns:
            Result: success=True with count of reset settings.

        Side Effects:
            - Overwrites all default settings in DB and cache.
        """
        self._logger.info(
            MODULE_NAME,
            "reset_to_defaults",
            "Resetting all settings to defaults"
        )

        now = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
        reset_count = 0
        errors = []

        for key, config in DEFAULT_SETTINGS.items():
            try:
                result = self._db_manager.execute(
                    f"""
                    INSERT OR REPLACE INTO {TABLE_NAMES['settings']}
                    (key, value, data_type, category, description, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        key,
                        config["value"],
                        config["data_type"],
                        config["category"],
                        config["description"],
                        now,
                    )
                )

                if result.success:
                    self._cache[key] = {
                        "value": config["value"],
                        "data_type": config["data_type"],
                        "category": config["category"],
                        "description": config["description"],
                        "updated_at": now,
                    }
                    reset_count += 1
                else:
                    errors.append(f"Failed to reset '{key}': {result.error}")

            except Exception as e:
                errors.append(f"Error resetting '{key}': {str(e)}")

        self._logger.info(
            MODULE_NAME,
            "reset_to_defaults",
            f"Reset {reset_count}/{len(DEFAULT_SETTINGS)} settings"
        )

        result = Result(
            success=len(errors) == 0,
            data={"reset": reset_count, "failed": len(errors)}
        )

        for err in errors:
            result.add_warning(err)

        return result

    # --------------------------------------------------------
    # WIZARD
    # --------------------------------------------------------

    def collect_wizard_settings(self, data: Dict[str, Any]) -> Result:
        """
        Save all settings collected from the first-run wizard.

        Validates and writes each setting from the wizard data.
        Sets system_initialized to true and first_run_date.

        Args:
            data: Dict of setting key → value from wizard steps.

        Returns:
            Result: success=True if all wizard settings saved.

        Side Effects:
            - Writes all wizard settings to DB and cache.
            - Sets system_initialized = true.
            - Sets first_run_date to current timestamp.
        """
        self._logger.info(
            MODULE_NAME,
            "collect_wizard_settings",
            f"Saving wizard settings ({len(data)} values)"
        )

        # Set the wizard data
        result = self.set_multiple(data)

        if not result.success:
            self._logger.error(
                MODULE_NAME,
                "collect_wizard_settings",
                f"Some wizard settings failed: {result.error}"
            )

        # Set initialization flags
        now = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
        self.set_setting("system_initialized", "true")
        self.set_setting("first_run_date", now)
        self.set_setting("system_version", APP_VERSION)

        self._logger.info(
            MODULE_NAME,
            "collect_wizard_settings",
            "Wizard settings saved, system marked as initialized"
        )

        return Result(
            success=True,
            data={
                "settings_saved": result.data.get("success", 0) if result.data else 0,
                "initialized": True,
                "first_run_date": now,
            }
        )

    # --------------------------------------------------------
    # EXPORT / IMPORT
    # --------------------------------------------------------

    def export_settings(self) -> str:
        """
        Export all settings as a JSON string.

        Returns:
            JSON string containing all settings with metadata.
        """
        self._logger.debug(MODULE_NAME, "export_settings", "Exporting settings")

        export_data = {
            "export_version": APP_VERSION,
            "export_date": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
            "settings": {}
        }

        for key, data in self._cache.items():
            export_data["settings"][key] = {
                "value": data["value"],
                "data_type": data["data_type"],
                "category": data["category"],
                "description": data.get("description", ""),
            }

        try:
            json_str = json.dumps(export_data, indent=2, ensure_ascii=False)
            self._logger.info(
                MODULE_NAME,
                "export_settings",
                f"Exported {len(self._cache)} settings"
            )
            return json_str
        except Exception as e:
            self._logger.log_exception(
                MODULE_NAME,
                "export_settings",
                "Export serialization failed",
                e
            )
            return "{}"

    def import_settings(self, json_str: str) -> Result:
        """
        Import settings from a JSON string.

        Validates each setting before importing. Only updates
        settings that have matching keys in DEFAULT_SETTINGS
        (ignores unknown keys).

        Args:
            json_str: JSON string from export_settings().

        Returns:
            Result: success=True with import counts.

        Side Effects:
            - Updates matching settings in DB and cache.
        """
        self._logger.info(MODULE_NAME, "import_settings", "Importing settings")

        try:
            data = json.loads(json_str)
        except json.JSONDecodeError as e:
            return Result(
                success=False,
                error=f"Invalid JSON: {str(e)}",
                error_code="VALIDATION_ERROR"
            )

        if "settings" not in data:
            return Result(
                success=False,
                error="JSON missing 'settings' key",
                error_code="VALIDATION_ERROR"
            )

        settings_data = data["settings"]
        imported = 0
        skipped = 0
        errors = []

        for key, info in settings_data.items():
            # Only import known settings
            if key not in DEFAULT_SETTINGS and key not in self._cache:
                skipped += 1
                continue

            value = info.get("value", "")

            result = self.set_setting(key, value)
            if result.success:
                imported += 1
            else:
                errors.append(f"{key}: {result.error}")

        self._logger.info(
            MODULE_NAME,
            "import_settings",
            f"Import complete: {imported} imported, {skipped} skipped, "
            f"{len(errors)} failed"
        )

        result = Result(
            success=True,
            data={
                "imported": imported,
                "skipped": skipped,
                "failed": len(errors),
            }
        )

        for err in errors:
            result.add_warning(err)

        return result

    # --------------------------------------------------------
    # TYPE CONVERSION HELPERS
    # --------------------------------------------------------

    def _convert_value(self, value: str, data_type: str) -> Any:
        """
        Convert a string value to its declared Python type.

        Args:
            value: String value from database.
            data_type: Type declaration (str/int/float/bool/json).

        Returns:
            Converted Python value. Returns the original string
            if conversion fails.
        """
        if value is None:
            return None

        try:
            if data_type == SettingDataTypes.STR.value:
                return value

            elif data_type == SettingDataTypes.INT.value:
                return int(value)

            elif data_type == SettingDataTypes.FLOAT.value:
                return float(value)

            elif data_type == SettingDataTypes.BOOL.value:
                return value.lower() in ("true", "1", "yes")

            elif data_type == SettingDataTypes.JSON.value:
                return json.loads(value)

            else:
                return value

        except (ValueError, TypeError, json.JSONDecodeError) as e:
            self._logger.warning(
                MODULE_NAME,
                "_convert_value",
                f"Type conversion failed for '{value}' to {data_type}: {str(e)}"
            )
            return value

    def _to_string(self, value: Any, data_type: str) -> str:
        """
        Convert a Python value to string for database storage.

        Args:
            value: Python value of any type.
            data_type: Declared data type for proper formatting.

        Returns:
            String representation for storage.
        """
        if value is None:
            return ""

        try:
            if data_type == SettingDataTypes.BOOL.value:
                if isinstance(value, bool):
                    return "true" if value else "false"
                return str(value).lower()

            elif data_type == SettingDataTypes.JSON.value:
                if isinstance(value, str):
                    # Verify it's valid JSON
                    json.loads(value)
                    return value
                return json.dumps(value, ensure_ascii=False)

            else:
                return str(value)

        except Exception:
            return str(value)

    def _get_all_converted(self) -> Dict[str, Any]:
        """
        Get all cached settings with type conversion applied.

        Returns:
            Dict mapping key to converted Python value.
        """
        result = {}
        for key, data in self._cache.items():
            result[key] = self._convert_value(data["value"], data["data_type"])
        return result

    # --------------------------------------------------------
    # FEATURE FLAGS (Convenience)
    # --------------------------------------------------------

    def is_feature_enabled(self, feature_key: str) -> bool:
        """
        Check if a feature flag is enabled.

        Convenience method for checking feature_* settings.

        Args:
            feature_key: Feature setting key (e.g., "feature_spaced_rep").
                        Can also pass just the feature name without prefix
                        (e.g., "spaced_rep" → looks up "feature_spaced_rep").

        Returns:
            True if feature is enabled, False otherwise.
        """
        # Add prefix if not present
        if not feature_key.startswith("feature_"):
            feature_key = f"feature_{feature_key}"

        value = self.get_setting(feature_key)

        if value is None:
            return False

        if isinstance(value, bool):
            return value

        return str(value).lower() in ("true", "1", "yes")

    def get_all_features(self) -> Dict[str, bool]:
        """
        Get all feature flags as a dict.

        Returns:
            Dict mapping feature key to boolean enabled state.
        """
        features = {}
        for key in self._cache:
            if key.startswith("feature_"):
                features[key] = self.is_feature_enabled(key)
        return features

    # --------------------------------------------------------
    # STATUS & PROPERTIES
    # --------------------------------------------------------

    @property
    def is_loaded(self) -> bool:
        """Check if settings have been loaded from database."""
        return self._loaded

    @property
    def setting_count(self) -> int:
        """Get total number of settings in cache."""
        return len(self._cache)

    @property
    def is_initialized(self) -> bool:
        """Check if the system has been initialized (wizard completed)."""
        return self.get_setting("system_initialized") is True

    def get_status(self) -> Dict:
        """
        Get settings manager status information.

        Returns:
            Dict with status information.
        """
        return {
            "loaded": self._loaded,
            "setting_count": len(self._cache),
            "categories": self.get_categories(),
            "system_initialized": self.is_initialized,
            "system_version": self.get_setting("system_version"),
        }

    def __str__(self) -> str:
        """Human-readable string representation."""
        return f"SettingsManager(loaded={self._loaded}, count={len(self._cache)})"

    def __repr__(self) -> str:
        """Detailed representation for debugging."""
        return (
            f"SettingsManager(loaded={self._loaded}, "
            f"count={len(self._cache)}, "
            f"initialized={self.is_initialized})"
        )


# ============================================================
# END OF SETTINGS MANAGER MODULE
# ============================================================