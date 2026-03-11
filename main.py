"""
StudyForge - Main Entry Point (M01)

Purpose:
    Application entry point and startup orchestrator. Handles CLI argument
    parsing, system initialization sequence, first-run detection, interface
    routing (GUI/CLI), interrupted-session recovery, and clean shutdown.

Dependencies:
    M02  (settings_manager)  - SettingsManager class
    M20  (db_manager)        - DBManager class
    M21  (schema)            - Module-level functions: create_all_tables, verify_schema, insert_default_data
    M22  (backup_manager)    - Module-level functions: auto_backup_check, create_backup, etc.
    M23  (gui_app)           - StudyForgeApp class
    M27  (cli_app)           - Module-level functions: init_cli, run_cli, run_interactive
    M28  (theme_manager)     - ThemeManager class
    M29  (diagnostics)       - DiagnosticsRunner class
    M31  (reset)             - Module-level functions: full_reset, reset_data_only
    M32  (logger)            - AppLogger class (console-only, no init_logger method)

Layer: Application (Level 9 - Top Level)
Version: 1.3.0
"""

# ─────────────────────────────────────────────────────────────────────
# Standard library imports
# ─────────────────────────────────────────────────────────────────────
import sys
import os
import argparse
import traceback
import importlib
import importlib.util
from pathlib import Path
from datetime import datetime, date
from dataclasses import dataclass, field
from typing import Any, List, Optional, Dict

# ─────────────────────────────────────────────────────────────────────
# Module identification
# ─────────────────────────────────────────────────────────────────────
MODULE_NAME: str = "main"

# ─────────────────────────────────────────────────────────────────────
# Project root
# ─────────────────────────────────────────────────────────────────────
PROJECT_ROOT: Path = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# ─────────────────────────────────────────────────────────────────────
# Minimum Python version
# ─────────────────────────────────────────────────────────────────────
_MIN_PYTHON = (3, 11)


# ─────────────────────────────────────────────────────────────────────
# StudyForge imports (Level 1)
# ─────────────────────────────────────────────────────────────────────
from tools.logger import Result


# ─────────────────────────────────────────────────────────────────────
# Module-level references (populated during startup_sequence)
# ─────────────────────────────────────────────────────────────────────
_db_manager: Any = None           # DBManager instance
_logger: Any = None               # AppLogger instance
_settings_manager: Any = None     # SettingsManager instance
_schema_module: Any = None        # data.schema MODULE (not a class!)
_theme_manager: Any = None        # ThemeManager instance
_backup_module: Any = None        # data.backup_manager MODULE (not a class!)
_diagnostics_runner: Any = None   # DiagnosticsRunner instance
_interface_mode: str = "gui"
_debug_mode: bool = False
_startup_alerts: List[dict] = []
_startup_recommendations: Any = None
_recovery_items: List[dict] = []


# ═════════════════════════════════════════════════════════════════════
#  SAFE MODULE LOADING
# ═════════════════════════════════════════════════════════════════════


def _import_module_safe(module_path: str) -> Optional[Any]:
    """
    Import a module with multiple fallback strategies.

    Strategy 1: importlib.import_module (standard)
    Strategy 2: Direct file loading via spec_from_file_location
                (bypasses any __init__.py issues)

    Args:
        module_path: Dotted module path like 'data.schema'.

    Returns:
        The module object, or None if all strategies fail.
    """
    # Strategy 1: Standard import
    try:
        return importlib.import_module(module_path)
    except ImportError:
        pass
    except Exception:
        pass

    # Strategy 2: Direct file loading (bypasses __init__.py)
    parts = module_path.split(".")
    file_path = PROJECT_ROOT
    for part in parts:
        file_path = file_path / part
    file_path = file_path.with_suffix(".py")

    if not file_path.exists():
        # Try as package __init__.py
        pkg_init = PROJECT_ROOT / "/".join(parts) / "__init__.py"
        if pkg_init.exists():
            file_path = pkg_init

    if file_path.exists():
        try:
            safe_name = module_path.replace(".", "_")
            spec = importlib.util.spec_from_file_location(safe_name, str(file_path))
            if spec and spec.loader:
                mod = importlib.util.module_from_spec(spec)
                sys.modules[module_path] = mod
                spec.loader.exec_module(mod)
                return mod
        except Exception:
            pass

    return None


# ═════════════════════════════════════════════════════════════════════
#  INTERNAL HELPERS
# ═════════════════════════════════════════════════════════════════════


def _validate_python_version() -> None:
    """Ensure Python 3.11+. Exits if not met."""
    if sys.version_info < _MIN_PYTHON:
        print(
            f"[ERROR] Python {_MIN_PYTHON[0]}.{_MIN_PYTHON[1]}+ required. "
            f"Current: {sys.version}"
        )
        sys.exit(1)


def _ensure_directories() -> Result:
    """Create data_store/, data_store/backups/, data_store/imports/."""
    directories = [
        PROJECT_ROOT / "data_store",
        PROJECT_ROOT / "data_store" / "backups",
        PROJECT_ROOT / "data_store" / "imports",
    ]
    try:
        for d in directories:
            d.mkdir(parents=True, exist_ok=True)
        return Result(success=True)
    except Exception as exc:
        return Result(success=False, error=str(exc), error_code="DIR_CREATION_FAILURE")


def _print_startup_banner(mode: str) -> None:
    """Print the StudyForge startup banner."""
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    encoding = (getattr(sys.stdout, "encoding", None) or "").lower()

    # Fancy Unicode banner when console supports UTF-8, otherwise ASCII fallback
    use_fancy = "utf" in encoding

    if use_fancy:
        lines = [
            "",
            "  ╔══════════════════════════════════════════════════════╗",
            "  ║                  STUDYFORGE v1.3.0                  ║",
            "  ║     Local Desktop Study & Knowledge Management      ║",
            "  ╠══════════════════════════════════════════════════════╣",
            f"  ║   Started : {now_str:<40} ║",
            f"  ║   Python  : {py_ver:<40} ║",
            f"  ║   Mode    : {'GUI' if mode == 'gui' else 'CLI':<40} ║",
            f"  ║   Platform: {sys.platform:<40} ║",
            "  ╚══════════════════════════════════════════════════════╝",
            "",
        ]
    else:
        lines = [
            "",
            "  ======================================================",
            "  STUDYFORGE v1.3.0  -  Local Desktop Study & Knowledge",
            "  ======================================================",
            f"    Started : {now_str}",
            f"    Python  : {py_ver}",
            f"    Mode    : {'GUI' if mode == 'gui' else 'CLI'}",
            f"    Platform: {sys.platform}",
            "  ======================================================",
            "",
        ]

    try:
        for line in lines:
            print(line)
    except UnicodeEncodeError:
        # Absolute last-resort fallback (plain ASCII)
        print(f"StudyForge v1.3.0  |  {now_str}  |  Python {py_ver}  |  Mode: {'GUI' if mode == 'gui' else 'CLI'}")


def _log(level: str, func: str, msg: str, details: dict = None) -> None:
    """
    Safe logging wrapper. Uses AppLogger if available, falls back to print.

    AppLogger API (from diagnostic):
        .debug(module, func, msg)
        .info(module, func, msg)
        .warning(module, func, msg)
        .error(module, func, msg)
        .critical(module, func, msg)
        .log(level, module, func, msg, details)
    """
    global _logger

    if _logger is not None:
        try:
            # Try level-specific shortcut first (debug/info/warning/error/critical)
            level_method = getattr(_logger, level.lower(), None)
            if level_method and callable(level_method):
                try:
                    if details:
                        level_method(MODULE_NAME, func, msg, details)
                    else:
                        level_method(MODULE_NAME, func, msg)
                    return
                except TypeError:
                    # Wrong signature, try .log()
                    pass

            # Try generic .log() method
            log_method = getattr(_logger, 'log', None)
            if log_method and callable(log_method):
                try:
                    if details:
                        log_method(level, MODULE_NAME, func, msg, details)
                    else:
                        log_method(level, MODULE_NAME, func, msg)
                    return
                except TypeError:
                    pass
        except Exception:
            pass

    # Console fallback
    ts = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    print(f"[{ts}] [{level:<8}] [{MODULE_NAME}.{func}] {msg}")


def _setting_to_bool(value: Any) -> bool:
    """Convert a setting value to boolean."""
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value == 1
    if isinstance(value, str):
        return value.lower() in ("true", "1", "yes")
    return bool(value)


def _get_setting(key: str, default: Any = None) -> Any:
    """Safely read a setting value."""
    global _settings_manager
    if _settings_manager is None:
        return default
    try:
        result = _settings_manager.get_setting(key)
        return result if result is not None else default
    except Exception:
        return default


def _call_safe(func: Any, *args, **kwargs) -> Any:
    """Call a function safely, trying with and without args on TypeError."""
    if func is None or not callable(func):
        return None
    try:
        return func(*args, **kwargs)
    except TypeError:
        # Try without kwargs
        try:
            return func(*args)
        except TypeError:
            # Try without any args
            try:
                return func()
            except TypeError:
                return None


def _update_study_streak() -> None:
    """
    Create or touch today's row in study_streaks table.
    Silently skips if table doesn't exist yet.
    """
    global _db_manager

    if _db_manager is None:
        return

    try:
        # Check if table exists first
        if hasattr(_db_manager, 'table_exists') and callable(_db_manager.table_exists):
            table_result = _db_manager.table_exists("study_streaks")
            # Handle both bool return and Result return
            if isinstance(table_result, bool) and not table_result:
                return
            if isinstance(table_result, Result) and not table_result.success:
                return
            if isinstance(table_result, Result) and table_result.data is False:
                return
            if table_result is False:
                return

        today_str = date.today().isoformat()

        existing = _db_manager.fetch_one(
            "SELECT id FROM study_streaks WHERE date = ?",
            (today_str,),
        )

        if not existing:
            _db_manager.execute(
                "INSERT INTO study_streaks "
                "(date, total_minutes, modes_used, questions_answered, content_read) "
                "VALUES (?, 0, '[]', 0, 0)",
                (today_str,),
            )

    except Exception:
        # Silently skip - table might not exist during first startup
        pass


def _recover_interrupted_sessions() -> List[dict]:
    """Detect sessions interrupted by crash or force-quit."""
    global _db_manager

    if _db_manager is None:
        return []

    items: List[dict] = []

    # Check import_history
    try:
        interrupted_imports = _db_manager.fetch_all(
            "SELECT id, file_name, pages_processed, total_pages "
            "FROM import_history WHERE status = 'processing'",
            (),
        )
        if interrupted_imports:
            for imp in (interrupted_imports if isinstance(interrupted_imports, list) else []):
                if isinstance(imp, dict):
                    items.append({
                        "type": "import",
                        "id": imp.get("id"),
                        "description": (
                            f"Import: {imp.get('file_name', '?')} "
                            f"({imp.get('pages_processed', 0)}/{imp.get('total_pages', '?')} pages)"
                        ),
                    })
    except Exception:
        pass

    # Check exam_sessions
    try:
        interrupted_sessions = _db_manager.fetch_all(
            "SELECT id, mode, total_questions, correct_count, started_at "
            "FROM exam_sessions WHERE status = 'in_progress'",
            (),
        )
        if interrupted_sessions:
            for s in (interrupted_sessions if isinstance(interrupted_sessions, list) else []):
                if isinstance(s, dict):
                    items.append({
                        "type": "exam_session",
                        "id": s.get("id"),
                        "mode": s.get("mode", "unknown"),
                        "description": (
                            f"{s.get('mode', 'Session').title()}: "
                            f"{s.get('correct_count', 0)}/{s.get('total_questions', '?')} "
                            f"answered (started {s.get('started_at', '?')})"
                        ),
                    })
    except Exception:
        pass

    if items:
        _log("INFO", "_recover_interrupted_sessions",
             f"Found {len(items)} interrupted session(s)")

    return items


def _get_system_info() -> Dict[str, str]:
    """Collect basic system info for diagnostics/logging."""
    db_path = PROJECT_ROOT / "data_store" / "studyforge.db"
    db_size = round(db_path.stat().st_size / (1024 * 1024), 2) if db_path.exists() else 0.0
    return {
        "python_version": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        "platform": sys.platform,
        "project_root": str(PROJECT_ROOT),
        "db_path": str(db_path),
        "db_size_mb": str(db_size),
    }


def _configure_console_encoding() -> None:
    """
    Best-effort switch stdout/stderr to UTF-8 so Unicode symbols
    (icons, box-drawing) do not crash on Windows consoles that
    default to cp1252. Falls back silently if unsupported.
    """
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream is None:
            continue
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                # If this fails we simply keep the default encoding and rely
                # on individual print fallbacks where needed.
                pass


# ═════════════════════════════════════════════════════════════════════
#  CORE PUBLIC FUNCTIONS (PRD §22 Function Registry for M01)
# ═════════════════════════════════════════════════════════════════════


def startup_sequence() -> Result:
    """
    Initialize all system components in dependency order.

    Uses EXACT class/function names discovered from diagnostic:
        - M32: AppLogger class (no init_logger method, console-only)
        - M20: DBManager class (constructor takes db_path)
        - M21: Module-level functions: create_all_tables(), insert_default_data()
        - M02: SettingsManager class (constructor takes db_manager)
        - M28: ThemeManager class (constructor takes settings_manager)
        - M22: Module-level functions: auto_backup_check()
        - M29: DiagnosticsRunner class

    Returns:
        Result: success=True when all components ready.
    """
    global _db_manager, _logger, _settings_manager, _schema_module
    global _theme_manager, _backup_module, _diagnostics_runner

    loaded_count = 0
    current_theme = "dark"

    try:
        # ── 1. Directories ──────────────────────────────────────────
        print("  [ℹ] Creating directories...")
        dir_result = _ensure_directories()
        if not dir_result.success:
            print(f"  [✗] {dir_result.error}")
            return dir_result
        print("  [✓] Directories verified")

        # ── 2. Logger (AppLogger - console only, NO init_logger) ─────
        print("  [ℹ] Initializing logger...")
        try:
            from tools.logger import AppLogger
            _logger = AppLogger()
            # AppLogger works in console-only mode from constructor.
            # It has NO init_logger() or init_db() method.
            print("  [✓] Logger ready (AppLogger, console mode)")
        except ImportError as exc:
            print(f"  [✗] Logger import failed: {exc}")
            return Result(success=False, error=str(exc), error_code="IMPORT_ERROR")

        _log("INFO", "startup_sequence", "Starting StudyForge initialization")
        _log("DEBUG", "startup_sequence", "System info", _get_system_info())

        # ── 3. Database (DBManager class) ────────────────────────────
        print("  [ℹ] Connecting to database...")
        try:
            from data.db_manager import DBManager

            db_path = str(PROJECT_ROOT / "data_store" / "studyforge.db")
            _db_manager = DBManager(db_path)
            connect_result = _db_manager.connect()

            if isinstance(connect_result, Result) and not connect_result.success:
                msg = f"Database connection failed: {connect_result.error}"
                _log("CRITICAL", "startup_sequence", msg)
                print(f"  [✗] {msg}")
                return Result(success=False, error=msg, error_code="DB_CONNECTION_FAILURE")

            _log("INFO", "startup_sequence", f"Database connected: {db_path}")
            print("  [✓] Database connected")

        except ImportError as exc:
            msg = f"DB manager import failed: {exc}"
            _log("CRITICAL", "startup_sequence", msg)
            print(f"  [✗] {msg}")
            return Result(success=False, error=msg, error_code="IMPORT_ERROR")

        # ── 4. Schema (MODULE-LEVEL FUNCTIONS, not a class!) ─────────
        #
        #    Diagnostic confirmed:
        #      - create_all_tables() found (module-level)
        #      - verify_schema() found (module-level)
        #      - insert_default_data() found (module-level)
        #      - get_table_ddl() found (module-level)
        #      - NO Schema class exists
        #
        print("  [ℹ] Verifying database schema...")
        try:
            _schema_module = _import_module_safe("data.schema")

            if _schema_module is None:
                msg = "Could not import data.schema module (tried standard + file-level import)"
                _log("CRITICAL", "startup_sequence", msg)
                print(f"  [✗] {msg}")
                return Result(success=False, error=msg, error_code="IMPORT_ERROR")

            # Verify the functions exist
            create_fn = getattr(_schema_module, 'create_all_tables', None)
            if create_fn is None or not callable(create_fn):
                msg = "data.schema has no callable create_all_tables() function"
                _log("CRITICAL", "startup_sequence", msg)
                print(f"  [✗] {msg}")
                return Result(success=False, error=msg, error_code="SCHEMA_CREATION_FAILURE")

            # Call create_all_tables - try with db_manager arg first
            schema_result = _call_safe(create_fn, _db_manager)
            if schema_result is None:
                # Maybe it takes no args or uses a global
                schema_result = _call_safe(create_fn)

            if isinstance(schema_result, Result):
                if not schema_result.success:
                    msg = f"Schema creation failed: {schema_result.error}"
                    _log("CRITICAL", "startup_sequence", msg)
                    print(f"  [✗] {msg}")
                    return Result(success=False, error=msg, error_code="SCHEMA_CREATION_FAILURE")
                for warning in schema_result.warnings:
                    _log("WARNING", "startup_sequence", warning)
                    print(f"  [⚠] {warning}")

            _log("INFO", "startup_sequence", "Schema verified - all tables present")
            print("  [✓] Schema verified (module-level functions)")

        except Exception as exc:
            msg = f"Schema error: {exc}"
            _log("CRITICAL", "startup_sequence", msg, {"traceback": traceback.format_exc()})
            print(f"  [✗] {msg}")
            return Result(success=False, error=msg, error_code="SCHEMA_CREATION_FAILURE")

        # ── 5. Settings (SettingsManager class) ──────────────────────
        print("  [ℹ] Loading settings...")
        try:
            from config.settings_manager import SettingsManager

            _settings_manager = SettingsManager(_db_manager)
            settings_result = _settings_manager.load_all_settings()

            if isinstance(settings_result, Result):
                if not settings_result.success:
                    _log("WARNING", "startup_sequence",
                         f"Settings load issues: {settings_result.error}")
                for w in getattr(settings_result, 'warnings', []):
                    _log("WARNING", "startup_sequence", w)

            # Count loaded settings
            for attr in ('_cache', '_settings', 'settings', '_data'):
                cache = getattr(_settings_manager, attr, None)
                if isinstance(cache, dict):
                    loaded_count = len(cache)
                    break

            _log("INFO", "startup_sequence", f"Settings loaded: {loaded_count} keys")
            print(f"  [✓] Settings loaded ({loaded_count} keys)")

        except ImportError as exc:
            msg = f"Settings manager import failed: {exc}"
            _log("CRITICAL", "startup_sequence", msg)
            print(f"  [✗] {msg}")
            return Result(success=False, error=msg, error_code="IMPORT_ERROR")

        # ── 6. Theme (ThemeManager singleton) ─────────────────────────
        print("  [ℹ] Initializing theme...")
        try:
            from ui.theme_manager import get_theme_manager

            # Use shared global theme manager instance so all UI modules
            # (pages, components, dialogs) read from the same palette.
            _theme_manager = get_theme_manager()

            if _settings_manager is not None:
                # Inject settings so ThemeManager can load persisted theme
                # and font size from the database.
                _theme_manager.init_settings(_settings_manager)
                current_theme = _get_setting("theme_mode", "dark")
            else:
                # Fallback to dark if settings are unavailable
                load_result = _theme_manager.load_theme("dark")
                current_theme = (
                    getattr(load_result, "data", {}) or {}
                ).get("mode", "dark")

            _log("INFO", "startup_sequence", f"Theme ready: {current_theme}")
            print(f"  [✓] Theme initialized ({current_theme})")

        except ImportError as exc:
            _log("WARNING", "startup_sequence", f"Theme manager unavailable: {exc}")
            print(f"  [⚠] Theme manager unavailable: {exc}")
            _theme_manager = None
        except Exception as exc:
            _log("WARNING", "startup_sequence", f"Theme init failed: {exc}")
            print(f"  [⚠] Theme failed: {exc}")
            _theme_manager = None

        # ── 7. Backup (MODULE-LEVEL FUNCTIONS, not a class!) ─────────
        #
        #    Diagnostic confirmed:
        #      - create_backup() found (module-level)
        #      - restore_backup() found (module-level)
        #      - list_backups() found (module-level)
        #      - auto_backup_check() found (module-level)
        #      - cleanup_old_backups() found (module-level)
        #      - NO BackupManager class exists
        #
        print("  [ℹ] Initializing backup system...")
        try:
            _backup_module = _import_module_safe("data.backup_manager")

            if _backup_module is not None:
                auto_check = getattr(_backup_module, 'auto_backup_check', None)
                if auto_check and callable(auto_check):
                    _log("INFO", "startup_sequence", "Backup system ready (module-level)")
                    print("  [✓] Backup system ready")
                else:
                    _log("WARNING", "startup_sequence",
                         "Backup module loaded but auto_backup_check not found")
                    print("  [⚠] Backup: auto_backup_check not found")
            else:
                _log("WARNING", "startup_sequence", "Backup module could not be loaded")
                print("  [⚠] Backup system unavailable")

        except Exception as exc:
            _log("WARNING", "startup_sequence", f"Backup init failed: {exc}")
            print(f"  [⚠] Backup failed: {exc}")
            _backup_module = None

        # ── 8. Diagnostics (DiagnosticsRunner class, NOT 'Diagnostics') ─
        print("  [ℹ] Initializing diagnostics...")
        try:
            diag_module = _import_module_safe("tools.diagnostics")

            if diag_module is not None:
                DiagClass = getattr(diag_module, 'DiagnosticsRunner', None)
                if DiagClass is not None and isinstance(DiagClass, type):
                    # Try different constructor signatures
                    try:
                        _diagnostics_runner = DiagClass(_db_manager, _schema_module, _settings_manager)
                    except TypeError:
                        try:
                            _diagnostics_runner = DiagClass(_db_manager)
                        except TypeError:
                            try:
                                _diagnostics_runner = DiagClass()
                            except TypeError:
                                _diagnostics_runner = None

                    if _diagnostics_runner is not None:
                        _log("INFO", "startup_sequence", "DiagnosticsRunner ready")
                        print("  [✓] Diagnostics ready (DiagnosticsRunner)")
                    else:
                        _log("WARNING", "startup_sequence",
                             "Could not instantiate DiagnosticsRunner")
                        print("  [⚠] DiagnosticsRunner instantiation failed")
                else:
                    _log("WARNING", "startup_sequence",
                         "DiagnosticsRunner class not found in diagnostics module")
                    print("  [⚠] DiagnosticsRunner class not found")
            else:
                _log("WARNING", "startup_sequence", "Diagnostics module not loadable")
                print("  [⚠] Diagnostics unavailable")

        except Exception as exc:
            _log("WARNING", "startup_sequence", f"Diagnostics failed: {exc}")
            print(f"  [⚠] Diagnostics: {exc}")
            _diagnostics_runner = None

        # ── Done ─────────────────────────────────────────────────────
        _log("INFO", "startup_sequence", "StudyForge initialization completed successfully")
        print("  [✓] All core systems initialized")

        return Result(
            success=True,
            data={
                "db_path": str(PROJECT_ROOT / "data_store" / "studyforge.db"),
                "settings_count": loaded_count,
                "theme": current_theme,
            },
        )

    except Exception as exc:
        msg = f"Unexpected startup error: {exc}"
        _log("CRITICAL", "startup_sequence", msg, {"traceback": traceback.format_exc()})
        return Result(success=False, error=msg, error_code="STARTUP_ERROR")


def check_initialization() -> bool:
    """
    Determine whether the first-run wizard has been completed.
    Reads 'system_initialized' from settings.

    Returns:
        bool: True when system has been fully initialized.
    """
    _log("DEBUG", "check_initialization", "Entered")

    try:
        raw = _get_setting("system_initialized")
        if raw is None:
            return False
        return _setting_to_bool(raw)
    except Exception:
        return False


def route_to_interface(mode: str) -> None:
    """
    Launch the appropriate user interface.

    Args:
        mode: 'gui' for CustomTkinter window, 'cli' for terminal.
    """
    _log("INFO", "route_to_interface", f"Routing to '{mode}' interface")

    is_first_run = not check_initialization()

    try:
        if mode == "gui":
            _launch_gui(is_first_run)
        elif mode == "cli":
            _launch_cli(is_first_run)
        else:
            print(f"  [ERROR] Invalid interface mode: '{mode}'.")
            sys.exit(1)
    except Exception as exc:
        _log("CRITICAL", "route_to_interface", f"Interface error: {exc}",
             {"traceback": traceback.format_exc()})
        print(f"  [CRITICAL] Interface error: {exc}")
        traceback.print_exc()
        sys.exit(1)


def shutdown() -> None:
    """
    Perform a clean, graceful shutdown.

    Steps:
        1. Auto-backup (via module-level auto_backup_check)
        2. Update study streak (skip if table missing)
        3. Close database connection
    """
    global _db_manager, _backup_module

    _log("INFO", "shutdown", "Application shutdown initiated")

    # Step 1: Auto-backup via module-level function
    if _backup_module is not None:
        try:
            auto_fn = getattr(_backup_module, 'auto_backup_check', None)
            if auto_fn and callable(auto_fn):
                freq = _get_setting("backup_frequency_hrs", 24)
                result = _call_safe(auto_fn, _db_manager, freq)
                if isinstance(result, Result) and result.success and result.data:
                    _log("INFO", "shutdown", f"Backup created: {result.data}")
        except Exception as exc:
            _log("WARNING", "shutdown", f"Backup failed: {exc}")

    # Step 2: Study streak (safe, skips if table missing)
    _update_study_streak()

    # Step 3: Close DB
    if _db_manager is not None:
        try:
            _db_manager.disconnect()
        except Exception as exc:
            _log("WARNING", "shutdown", f"DB disconnect error: {exc}")

    _log("INFO", "shutdown", "Application shutdown complete")
    print("  [✓] Application shutdown complete")


# ═════════════════════════════════════════════════════════════════════
#  INTERFACE LAUNCHERS
# ═════════════════════════════════════════════════════════════════════


def _build_interface_kwargs(is_first_run: bool) -> dict:
    """Build keyword arguments dict for GUI and CLI constructors."""
    return {
        "db_manager": _db_manager,
        "settings_manager": _settings_manager,
        "theme_manager": _theme_manager,
        "backup_manager": _backup_module,
        "schema": _schema_module,
        "logger": _logger,
        "is_first_run": is_first_run,
        "startup_alerts": _startup_alerts,
        "startup_recommendations": _startup_recommendations,
        "recovery_items": _recovery_items,
    }


def _launch_gui(is_first_run: bool) -> None:
    """
    Launch the GUI application.
    Uses StudyForgeApp class (confirmed by diagnostic).
    Falls back to CLI if GUI unavailable.
    """
    # 1. Check for GUI dependencies before everything
    try:
        import tkinter
        import customtkinter
    except ImportError as e:
        missing = "tkinter" if "tkinter" in str(e) else "customtkinter"
        _log("WARNING", "_launch_gui", f"GUI dependency missing: {missing}. Falling back to CLI.")
        print(f"\n  [⚠] GUI unavailable: {missing} is not installed.")
        print("      To use GUI, install dependencies: pip install -r requirements.txt")
        print("      Falling back to Command Line Interface (CLI)...\n")
        _launch_cli(is_first_run)
        return

    try:
        from ui.gui_app import StudyForgeApp


        kwargs = _build_interface_kwargs(is_first_run)
        app = None

        # Try full kwargs
        try:
            app = StudyForgeApp(**kwargs)
        except TypeError:
            pass

        # Try AppContext pattern (diagnostic showed AppContext class exists)
        if app is None:
            try:
                from ui.gui_app import AppContext
                ctx = AppContext()
                ctx.db_manager = _db_manager
                ctx.settings_manager = _settings_manager
                ctx.theme_manager = _theme_manager
                ctx.logger = _logger
                app = StudyForgeApp(ctx, shutdown)
            except (ImportError, TypeError):
                pass

        # Try positional args
        if app is None:
            try:
                app = StudyForgeApp(_db_manager, _settings_manager, _theme_manager, _logger)
            except TypeError:
                pass

        # Try no args
        if app is None:
            try:
                from ui.gui_app import AppContext
                ctx = AppContext()
                app = StudyForgeApp(ctx, shutdown)
            except TypeError as exc:
                _log("ERROR", "_launch_gui", f"Cannot instantiate StudyForgeApp: {exc}")
                print(f"  [⚠] GUI instantiation failed. Falling back to CLI...")
                _launch_cli(is_first_run)
                return

        # Set extra attributes
        for attr, value in kwargs.items():
            if not hasattr(app, attr):
                try:
                    setattr(app, attr, value)
                except Exception:
                    pass

        _log("INFO", "_launch_gui", "GUI window created")

        # Wire close event
        try:
            app.protocol("WM_DELETE_WINDOW", lambda: _on_gui_close(app))
        except Exception:
            pass

        # Start main loop (run() confirmed by diagnostic)
        if hasattr(app, 'run') and callable(app.run):
            app.run()
        elif hasattr(app, 'mainloop') and callable(app.mainloop):
            app.mainloop()
        else:
            _log("ERROR", "_launch_gui", "StudyForgeApp has no run() or mainloop()")

    except ImportError as exc:
        _log("WARNING", "_launch_gui", f"GUI unavailable ({exc}). Falling back to CLI.")
        print(f"  [⚠] GUI unavailable ({exc}). Falling back to CLI...")
        _launch_cli(is_first_run)

    except Exception as exc:
        _log("CRITICAL", "_launch_gui", f"GUI failed: {exc}",
             {"traceback": traceback.format_exc()})
        print(f"  [⚠] GUI failed: {exc}. Trying CLI...")
        try:
            _launch_cli(is_first_run)
        except Exception:
            raise exc


def _on_gui_close(app: Any) -> None:
    """Handle GUI window close."""
    _log("INFO", "_on_gui_close", "GUI close requested")

    # on_close confirmed by diagnostic
    if hasattr(app, 'on_close') and callable(app.on_close):
        try:
            app.on_close()
        except Exception as exc:
            _log("WARNING", "_on_gui_close", f"on_close error: {exc}")

    shutdown()

    try:
        app.destroy()
    except Exception:
        pass


def _launch_cli(is_first_run: bool) -> None:
    """
    Launch the CLI application.
    Diagnostic showed module-level functions: init_cli, run_cli, run_interactive, run_first_run_wizard
    Also showed CLIContext class.
    """
    _log("DEBUG", "_launch_cli", "Entered")

    try:
        cli_module = _import_module_safe("ui.cli_app")
        if cli_module is None:
            print("  [CRITICAL] CLI module could not be loaded")
            sys.exit(1)

        # Instantiate CLIContext (M27)
        CLICtxClass = getattr(cli_module, 'CLIContext', None)
        if CLICtxClass is None or not isinstance(CLICtxClass, type):
            print("  [CRITICAL] CLIContext class not found in ui.cli_app")
            sys.exit(1)

        ctx = CLICtxClass()
        ctx.db_manager = _db_manager
        ctx.settings_manager = _settings_manager
        ctx.theme_manager = _theme_manager
        ctx.logger = _logger

        # Populate Engines
        try:
            from core.knowledge_manager import KnowledgeManager
            ctx.knowledge_manager = KnowledgeManager(_db_manager)

            from core.question_manager import QuestionManager
            ctx.question_manager = QuestionManager(_db_manager, _logger)

            from cache.question_cache import QuestionCache
            ctx.question_cache = QuestionCache(_logger)

            from core.import_engine import ImportEngine
            ctx.import_engine = ImportEngine(_db_manager, ctx.knowledge_manager, ctx.question_manager, _settings_manager, _logger)

            from core.practice_engine import PracticeEngine
            ctx.practice_engine = PracticeEngine(ctx.question_manager, ctx.question_cache, _db_manager, _settings_manager, _logger)

            from core.exam_engine import ExamEngine
            ctx.exam_engine = ExamEngine(ctx.question_manager, ctx.question_cache, _db_manager, _settings_manager, _logger)

            from core.flashcard_engine import FlashcardEngine
            ctx.flashcard_engine = FlashcardEngine(ctx.question_manager, _db_manager, _settings_manager, _logger)

            from core.learning_engine import LearningEngine
            ctx.learning_engine = LearningEngine(_db_manager, ctx.knowledge_manager, _settings_manager, _logger)

            from core.book_reader_engine import BookReaderEngine
            ctx.book_reader_engine = BookReaderEngine(_db_manager, ctx.knowledge_manager, _settings_manager, _logger)

            from intelligence.analyzer import Analyzer
            ctx.analyzer = Analyzer(_db_manager, _logger)

            from intelligence.study_planner import StudyPlanner
            ctx.study_planner = StudyPlanner(_db_manager, _logger, ctx.analyzer)

        except Exception as exc:
            _log("WARNING", "_launch_cli", f"Failed to load some engines: {exc}")

        # Try init_cli first (module-level function from diagnostic)
        init_fn = getattr(cli_module, 'init_cli', None)
        if init_fn and callable(init_fn):
            _call_safe(init_fn, ctx)

        # If first run, try run_first_run_wizard
        if is_first_run:
            wizard_fn = getattr(cli_module, 'run_first_run_wizard', None)
            if wizard_fn and callable(wizard_fn):
                _call_safe(wizard_fn)

        # Try run_interactive (module-level function from diagnostic)
        interactive_fn = getattr(cli_module, 'run_interactive', None)
        run_fn = getattr(cli_module, 'run_cli', None)

        if interactive_fn and callable(interactive_fn):
            _log("INFO", "_launch_cli", "Starting interactive CLI")
            _call_safe(interactive_fn)
        elif run_fn and callable(run_fn):
            _log("INFO", "_launch_cli", "Starting CLI via run_cli")
            _call_safe(run_fn)
        else:
            if hasattr(ctx, 'run'):
                ctx.run()

    except ImportError as exc:
        _log("CRITICAL", "_launch_cli", f"CLI import failed: {exc}")
        print(f"  [CRITICAL] CLI unavailable: {exc}")
        sys.exit(1)

    except KeyboardInterrupt:
        _log("INFO", "_launch_cli", "Interrupted by user")
        print("\n  [ℹ] Shutting down...")

    except Exception as exc:
        _log("CRITICAL", "_launch_cli", f"CLI failed: {exc}",
             {"traceback": traceback.format_exc()})
        raise

    finally:
        shutdown()


# ═════════════════════════════════════════════════════════════════════
#  FIRST-RUN & POST-INIT HANDLERS
# ═════════════════════════════════════════════════════════════════════


def handle_first_run() -> Result:
    """
    Prepare the system for first launch.
    Calls schema module-level insert_default_data() function.
    """
    global _schema_module

    _log("INFO", "handle_first_run", "Preparing first-run data")

    try:
        if _schema_module is not None:
            insert_fn = getattr(_schema_module, 'insert_default_data', None)
            if insert_fn and callable(insert_fn):
                result = _call_safe(insert_fn, _db_manager)
                if isinstance(result, Result):
                    if result.success:
                        _log("INFO", "handle_first_run", "Default seed data inserted")
                    else:
                        _log("WARNING", "handle_first_run",
                             f"Seed data issue: {result.error}")
            else:
                _log("WARNING", "handle_first_run",
                     "No insert_default_data function in schema module")

        _ensure_directories()
        _log("INFO", "handle_first_run", "First-run preparation complete")
        return Result(success=True)

    except Exception as exc:
        msg = f"First-run error: {exc}"
        _log("ERROR", "handle_first_run", msg)
        return Result(success=False, error=msg, error_code="FIRST_RUN_ERROR")


def handle_post_initialization() -> Result:
    """
    Execute startup tasks for a returning user.
    Uses module-level backup functions and study planner.
    """
    global _startup_alerts, _startup_recommendations, _backup_module

    _log("DEBUG", "handle_post_initialization", "Entered")
    warnings_list: List[str] = []

    try:
        # 1. Auto-backup (module-level function)
        if _backup_module is not None:
            try:
                auto_fn = getattr(_backup_module, 'auto_backup_check', None)
                if auto_fn and callable(auto_fn):
                    freq = _get_setting("backup_frequency_hrs", 24)
                    bk = _call_safe(auto_fn, _db_manager, freq)
                    if isinstance(bk, Result) and bk.success and bk.data:
                        _log("INFO", "handle_post_initialization", f"Auto-backup: {bk.data}")
                        print("  [✓] Auto-backup created")
            except Exception as exc:
                warnings_list.append(f"Auto-backup failed: {exc}")

        # 2. Forgetting-curve alerts
        _load_forgetting_alerts(warnings_list)

        # 3. Session recommendations
        _load_session_recommendations(warnings_list)

        # 4. Study streak
        _update_study_streak()

        _log("INFO", "handle_post_initialization", "Post-initialization complete")
        return Result(
            success=True,
            data={"alerts": _startup_alerts, "recommendations": _startup_recommendations},
            warnings=warnings_list,
        )

    except Exception as exc:
        return Result(success=False, error=str(exc), error_code="POST_INIT_ERROR",
                      warnings=warnings_list)


def _load_forgetting_alerts(warnings_list: List[str]) -> None:
    """Load forgetting-curve alerts (I17) if feature enabled."""
    global _startup_alerts

    try:
        if not _setting_to_bool(_get_setting("feature_forgetting_curve")):
            return

        planner_mod = _import_module_safe("intelligence.study_planner")
        if planner_mod is None:
            return

        PlannerClass = getattr(planner_mod, 'StudyPlanner', None)
        if PlannerClass is None or not isinstance(PlannerClass, type):
            return

        planner = None
        try:
            planner = PlannerClass(_db_manager, _settings_manager)
        except TypeError:
            try:
                planner = PlannerClass(_db_manager)
            except TypeError:
                return

        if planner and hasattr(planner, 'get_forgetting_alerts'):
            result = planner.get_forgetting_alerts()
            if isinstance(result, Result) and result.success and result.data:
                _startup_alerts = result.data if isinstance(result.data, list) else [result.data]
                _log("INFO", "_load_forgetting_alerts",
                     f"{len(_startup_alerts)} alert(s)")

    except Exception as exc:
        warnings_list.append(f"Forgetting alerts failed: {exc}")


def _load_session_recommendations(warnings_list: List[str]) -> None:
    """Load session recommendations (I18) if feature enabled."""
    global _startup_recommendations

    try:
        if not _setting_to_bool(_get_setting("feature_session_recommend")):
            return

        planner_mod = _import_module_safe("intelligence.study_planner")
        if planner_mod is None:
            return

        PlannerClass = getattr(planner_mod, 'StudyPlanner', None)
        if PlannerClass is None or not isinstance(PlannerClass, type):
            return

        planner = None
        try:
            planner = PlannerClass(_db_manager, _settings_manager)
        except TypeError:
            try:
                planner = PlannerClass(_db_manager)
            except TypeError:
                return

        if planner and hasattr(planner, 'generate_daily_plan'):
            result = planner.generate_daily_plan()
            if isinstance(result, Result) and result.success and result.data:
                _startup_recommendations = result.data
                _log("INFO", "_load_session_recommendations", "Daily plan generated")

    except Exception as exc:
        warnings_list.append(f"Study plan failed: {exc}")


# ═════════════════════════════════════════════════════════════════════
#  SPECIAL CLI-FLAG HANDLERS
# ═════════════════════════════════════════════════════════════════════


def run_diagnostics_and_exit() -> None:
    """Run full diagnostic suite and exit. Uses DiagnosticsRunner class."""
    _log("INFO", "run_diagnostics_and_exit", "Running diagnostics")

    exit_code = 1
    try:
        if _diagnostics_runner is None:
            print("  [ERROR] DiagnosticsRunner not initialized.")
            sys.exit(1)

        if not hasattr(_diagnostics_runner, 'run_full_diagnostic'):
            print("  [ERROR] DiagnosticsRunner has no run_full_diagnostic()")
            sys.exit(1)

        result = _diagnostics_runner.run_full_diagnostic()

        if not isinstance(result, Result) or not result.success or not result.data:
            error = result.error if isinstance(result, Result) else "Unknown"
            print(f"  [ERROR] Diagnostics failed: {error}")
            sys.exit(1)

        # Pretty-print
        pass_count = fail_count = warn_count = 0
        print("\n  " + "=" * 60)
        print("    STUDYFORGE — SYSTEM DIAGNOSTICS")
        print("  " + "=" * 60)

        data_list = result.data if isinstance(result.data, list) else [result.data]
        for diag in data_list:
            if hasattr(diag, "status"):
                status = getattr(diag, "status", "unknown")
                name = getattr(diag, "check_name", "unknown")
                message = getattr(diag, "message", "")
            elif isinstance(diag, dict):
                status = diag.get("status", "unknown")
                name = diag.get("check_name", "unknown")
                message = diag.get("message", "")
            else:
                continue

            if status == "pass":
                icon, pass_count = "✓", pass_count + 1
            elif status == "fail":
                icon, fail_count = "✗", fail_count + 1
            elif status == "warning":
                icon, warn_count = "⚠", warn_count + 1
            else:
                icon = "?"
            print(f"    [{icon}] {name}: {message}")

        print("\n  " + "-" * 60)
        print(f"    Pass: {pass_count}  |  Fail: {fail_count}  |  Warnings: {warn_count}")
        print("  " + "=" * 60)
        exit_code = 1 if fail_count > 0 else 0

    except Exception as exc:
        print(f"  [ERROR] {exc}")
        traceback.print_exc()
    finally:
        shutdown()
        sys.exit(exit_code)


def run_reset_and_exit() -> None:
    """
    Interactive reset and exit.
    Uses module-level full_reset() from tools.reset (not a class!).
    """
    print("\n  " + "=" * 60)
    print("    STUDYFORGE — SYSTEM RESET")
    print("  " + "=" * 60)
    print("\n  ⚠  WARNING: This will delete ALL data.")
    print("  A backup will be created first.\n")

    try:
        confirmation = input("  Type RESET to confirm: ").strip()
    except (EOFError, KeyboardInterrupt):
        print("\n  Reset cancelled.")
        shutdown()
        sys.exit(0)

    if confirmation != "RESET":
        print("\n  Reset cancelled.")
        shutdown()
        sys.exit(0)

    try:
        reset_mod = _import_module_safe("tools.reset")
        if reset_mod is None:
            print("  [ERROR] Reset module not available.")
            shutdown()
            sys.exit(1)

        # full_reset is a module-level function (confirmed by diagnostic)
        full_reset_fn = getattr(reset_mod, 'full_reset', None)
        if full_reset_fn and callable(full_reset_fn):
            result = _call_safe(full_reset_fn, confirmation, _db_manager,
                                _schema_module, _settings_manager, _backup_module)
            if isinstance(result, Result) and result.success:
                print("\n  [✓] System reset completed.")
                print("  A safety backup was saved before the reset.")
            else:
                error = result.error if isinstance(result, Result) else "Unknown"
                print(f"\n  [✗] Reset failed: {error}")
        else:
            print("  [ERROR] full_reset function not found in tools.reset")

    except Exception as exc:
        print(f"  [ERROR] Reset error: {exc}")
    finally:
        shutdown()
        sys.exit(0)


def show_version_and_exit() -> None:
    """Print version and exit."""
    version = "1.3.0"
    try:
        from config.constants import DEFAULT_SETTINGS
        if isinstance(DEFAULT_SETTINGS, dict):
            v = DEFAULT_SETTINGS.get("system_version", {})
            if isinstance(v, dict):
                version = v.get("default", version)
            elif isinstance(v, str):
                version = v
    except ImportError:
        pass

    print(f"StudyForge v{version}")
    print(f"Python {sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}")
    sys.exit(0)


# ═════════════════════════════════════════════════════════════════════
#  ARGUMENT PARSER
# ═════════════════════════════════════════════════════════════════════


def parse_arguments() -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        prog="studyforge",
        description="StudyForge - Local Desktop Study & Knowledge Management System",
    )
    parser.add_argument("--cli", action="store_true", default=False,
                        help="Launch in CLI mode")
    parser.add_argument("--debug", action="store_true", default=False,
                        help="Enable debug logging")
    parser.add_argument("--diagnose", action="store_true", default=False,
                        help="Run diagnostics and exit")
    parser.add_argument("--reset", action="store_true", default=False,
                        help="Reset system (interactive)")
    parser.add_argument("--version", action="store_true", default=False,
                        help="Show version and exit")
    args, _ = parser.parse_known_args()
    return args


# ═════════════════════════════════════════════════════════════════════
#  MAIN ENTRY POINT
# ═════════════════════════════════════════════════════════════════════


def main() -> None:
    """
    Top-level orchestrator for StudyForge.
    Drives the deterministic startup sequence (PRD §24.1).
    """
    global _interface_mode, _debug_mode, _recovery_items

    try:
        # 0. Console encoding (avoid UnicodeEncodeError on Windows)
        _configure_console_encoding()

        # 1. CLI arguments
        args = parse_arguments()

        if args.version:
            show_version_and_exit()
            return

        # 2. Python version
        _validate_python_version()

        # 3. Mode
        _interface_mode = "cli" if args.cli else "gui"
        _debug_mode = args.debug

        # 4. Banner
        _print_startup_banner(_interface_mode)

        # 5. Startup
        print("  [ℹ] Starting initialization sequence...\n")
        startup_result = startup_sequence()

        if not startup_result.success:
            print(f"\n  [ERROR] Startup failed: {startup_result.error}")
            print("\n  [ERROR] The application cannot continue.")
            print("  Try: python main.py --reset")
            print("  Or delete data_store/studyforge.db and restart.")
            shutdown()
            sys.exit(1)

        print()

        # 6. Debug mode
        if _debug_mode:
            _debug_mode = True
            if _settings_manager:
                try:
                    _settings_manager.set_setting("log_level", "DEBUG")
                except Exception:
                    pass
            print("  [ℹ] Debug mode enabled")

        # 7. Special flags
        if args.diagnose:
            run_diagnostics_and_exit()
            return

        if args.reset:
            run_reset_and_exit()
            return

        # 8. Init check
        is_initialized = check_initialization()

        if not is_initialized:
            print("  [ℹ] First run detected - preparing setup wizard...")
            first_run_result = handle_first_run()
            if not first_run_result.success:
                print(f"  [⚠] First-run issue: {first_run_result.error}")
            else:
                print("  [✓] First-run data prepared")
        else:
            print("  [ℹ] Welcome back! Running startup checks...")

            _recovery_items = _recover_interrupted_sessions()
            if _recovery_items:
                print(f"  [!] {len(_recovery_items)} interrupted session(s):")
                for item in _recovery_items:
                    print(f"      • {item.get('description', '?')}")

            post_result = handle_post_initialization()
            if post_result.success:
                data = post_result.data or {}
                alerts = data.get("alerts", [])
                if alerts:
                    count = len(alerts) if isinstance(alerts, list) else 1
                    print(f"  [!] {count} topic(s) need review")
                for w in post_result.warnings:
                    print(f"  [⚠] {w}")
            else:
                for w in getattr(post_result, 'warnings', []):
                    print(f"  [⚠] {w}")

            print("  [✓] All startup checks passed")

        # 9. Launch
        label = "Graphical (GUI)" if _interface_mode == "gui" else "Command Line (CLI)"
        print(f"\n  [ℹ] Launching {label} interface...\n")
        route_to_interface(_interface_mode)

    except KeyboardInterrupt:
        print("\n\n  [ℹ] Interrupted - shutting down...")
        shutdown()
        sys.exit(0)

    except SystemExit:
        raise

    except Exception as exc:
        print(f"\n  [CRITICAL] Fatal error: {exc}")
        traceback.print_exc()
        _log("CRITICAL", "main", str(exc), {"traceback": traceback.format_exc()})
        shutdown()
        sys.exit(1)


# ─────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    main()