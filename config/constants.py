"""
StudyPilot Constants Module (M03)
=================================
All enums, fixed values, default settings, schema definitions,
and naming conventions for the entire application.

Dependencies: None (Level 0 - Foundation)
This module is imported by ALL other modules.
No imports from any other StudyPilot module allowed.

Author: StudyPilot Team
Version: 1.3.0
"""

# ============================================================
# STANDARD LIBRARY IMPORTS ONLY
# ============================================================
from enum import Enum
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


# ============================================================
# MODULE IDENTITY
# ============================================================
MODULE_NAME = "constants"
MODULE_ID = "M03"
MODULE_VERSION = "1.3.0"


# ============================================================
# APPLICATION METADATA
# ============================================================
APP_NAME = "StudyPilot"
APP_VERSION = "1.3.0"
APP_DESCRIPTION = "Local Desktop Study & Knowledge Management System"
DB_FILENAME = "studyforge.db"
DB_DIR = "data_store"
BACKUP_DIR = "data_store/backups"
IMPORTS_DIR = "data_store/imports"


# ============================================================
# ENUM DEFINITIONS
# ============================================================

class QuestionTypes(str, Enum):
    """All supported question types."""
    MCQ = "mcq"
    TRUE_FALSE = "true_false"
    FILL_BLANK = "fill_blank"
    SHORT_ANSWER = "short_answer"
    MATCH = "match"

    @classmethod
    def all_values(cls) -> List[str]:
        """Return all enum values as list."""
        return [item.value for item in cls]

    @classmethod
    def display_names(cls) -> Dict[str, str]:
        """Return mapping of value to display name."""
        return {
            "mcq": "Multiple Choice",
            "true_false": "True/False",
            "fill_blank": "Fill in the Blank",
            "short_answer": "Short Answer",
            "match": "Match the Following",
        }


class DifficultyLevels(str, Enum):
    """Question difficulty levels."""
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"

    @classmethod
    def all_values(cls) -> List[str]:
        """Return all enum values as list."""
        return [item.value for item in cls]


class SessionModes(str, Enum):
    """Study session modes."""
    EXAM = "exam"
    PRACTICE = "practice"

    @classmethod
    def all_values(cls) -> List[str]:
        """Return all enum values as list."""
        return [item.value for item in cls]


class ImportStatus(str, Enum):
    """File import status values."""
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @classmethod
    def all_values(cls) -> List[str]:
        """Return all enum values as list."""
        return [item.value for item in cls]


class LogLevels(str, Enum):
    """Logging severity levels."""
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"

    @classmethod
    def all_values(cls) -> List[str]:
        """Return all enum values as list."""
        return [item.value for item in cls]


class AnnotationTypes(str, Enum):
    """Book annotation types."""
    HIGHLIGHT = "highlight"
    NOTE = "note"
    BOOKMARK = "bookmark"

    @classmethod
    def all_values(cls) -> List[str]:
        """Return all enum values as list."""
        return [item.value for item in cls]


class SourceTypes(str, Enum):
    """Question source types."""
    MANUAL = "manual"
    CSV_IMPORT = "csv_import"
    AI_GENERATED = "ai_generated"
    NLP_GENERATED = "nlp_generated"

    @classmethod
    def all_values(cls) -> List[str]:
        """Return all enum values as list."""
        return [item.value for item in cls]


class ContentTypes(str, Enum):
    """Content block types."""
    TEXT = "text"
    TABLE = "table"
    IMAGE_REF = "image_ref"
    FORMULA = "formula"
    STUDY_NOTE = "study_note"

    @classmethod
    def all_values(cls) -> List[str]:
        """Return all enum values as list."""
        return [item.value for item in cls]


class AIProviders(str, Enum):
    """Supported AI providers."""
    OFF = "off"
    LOCAL = "local"
    OPENAI = "openai"
    CLAUDE = "claude"
    GEMINI = "gemini"

    @classmethod
    def all_values(cls) -> List[str]:
        """Return all enum values as list."""
        return [item.value for item in cls]


class AIQuality(str, Enum):
    """AI generation quality levels."""
    FAST = "fast"
    BALANCED = "balanced"
    THOROUGH = "thorough"

    @classmethod
    def all_values(cls) -> List[str]:
        """Return all enum values as list."""
        return [item.value for item in cls]


class ThemeModes(str, Enum):
    """UI theme modes."""
    LIGHT = "light"
    DARK = "dark"

    @classmethod
    def all_values(cls) -> List[str]:
        """Return all enum values as list."""
        return [item.value for item in cls]


class ReaderScrollModes(str, Enum):
    """Book reader scroll modes."""
    PAGE = "page"
    SCROLL = "scroll"

    @classmethod
    def all_values(cls) -> List[str]:
        """Return all enum values as list."""
        return [item.value for item in cls]


class FlashcardRatings(str, Enum):
    """Flashcard self-assessment ratings."""
    KNOW = "know"
    DONT_KNOW = "dont_know"
    PARTIAL = "partial"

    @classmethod
    def all_values(cls) -> List[str]:
        """Return all enum values as list."""
        return [item.value for item in cls]


class FlashcardOrdering(str, Enum):
    """Flashcard ordering modes."""
    RANDOM = "random"
    SMART = "smart"
    SPACED_REP = "spaced_rep"

    @classmethod
    def all_values(cls) -> List[str]:
        """Return all enum values as list."""
        return [item.value for item in cls]


class SessionStatus(str, Enum):
    """Exam/practice session status."""
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    ABANDONED = "abandoned"

    @classmethod
    def all_values(cls) -> List[str]:
        """Return all enum values as list."""
        return [item.value for item in cls]


class RelationshipTypes(str, Enum):
    """Cross-reference relationship types."""
    SIMILAR = "similar"
    PREREQUISITE = "prerequisite"
    EXTENSION = "extension"

    @classmethod
    def all_values(cls) -> List[str]:
        """Return all enum values as list."""
        return [item.value for item in cls]


class ConceptTypes(str, Enum):
    """Concept classification types."""
    DEFINITION = "definition"
    FORMULA = "formula"
    KEY_TERM = "key_term"
    PRINCIPLE = "principle"

    @classmethod
    def all_values(cls) -> List[str]:
        """Return all enum values as list."""
        return [item.value for item in cls]


class ChangeTypes(str, Enum):
    """Change log entry types."""
    FEATURE = "feature"
    BUGFIX = "bugfix"
    SCHEMA = "schema"
    CONFIG = "config"
    REFACTOR = "refactor"

    @classmethod
    def all_values(cls) -> List[str]:
        """Return all enum values as list."""
        return [item.value for item in cls]


class DiagnosticStatus(str, Enum):
    """Diagnostic check result status."""
    PASS = "pass"
    FAIL = "fail"
    WARNING = "warning"

    @classmethod
    def all_values(cls) -> List[str]:
        """Return all enum values as list."""
        return [item.value for item in cls]


class SettingDataTypes(str, Enum):
    """Setting value data types."""
    STR = "str"
    INT = "int"
    FLOAT = "float"
    BOOL = "bool"
    JSON = "json"

    @classmethod
    def all_values(cls) -> List[str]:
        """Return all enum values as list."""
        return [item.value for item in cls]

# ==============================================================================
# ENUMERATED CONSTANTS (Simple Lists for Backward Compatibility)
# ==============================================================================

# Question types (simple list)
QUESTION_TYPES = QuestionTypes.all_values()

# Difficulty levels (simple list)
DIFFICULTY_LEVELS = DifficultyLevels.all_values()

# Session modes (simple list)
SESSION_MODES = SessionModes.all_values()

# Import status (simple list)
IMPORT_STATUS = ImportStatus.all_values()

# Annotation types (simple list)
ANNOTATION_TYPES = AnnotationTypes.all_values()

# Source types (simple list)
SOURCE_TYPES = SourceTypes.all_values()

# Content types (simple list)
CONTENT_TYPES = ContentTypes.all_values()

# Log levels (simple list)
LOG_LEVELS = LogLevels.all_values()

# ==============================================================================
# STANDARDIZED RETURN TYPES
# ==============================================================================

@dataclass
class Result:
    """Standardized return object for all operations."""
    success: bool
    data: Any = None
    error: str = ""
    error_code: str = ""
    warnings: List[str] = field(default_factory=list)


# ============================================================
# SUPPORTED FILE FORMATS
# ============================================================
SUPPORTED_FORMATS = ["pdf", "xlsx", "xls", "csv", "txt", "md", "json"]

SUPPORTED_EXPORT_FORMATS = ["csv", "xlsx", "json", "pdf"]

SUPPORTED_QUESTION_IMPORT_FORMATS = ["csv", "xlsx", "json"]


# ============================================================
# SPACED REPETITION - LEITNER INTERVALS
# ============================================================
LEITNER_INTERVALS = {
    1: 1,    # Box 1: review every 1 day
    2: 3,    # Box 2: review every 3 days
    3: 7,    # Box 3: review every 7 days
    4: 14,   # Box 4: review every 14 days
    5: 30,   # Box 5: review every 30 days
}

LEITNER_MIN_BOX = 1
LEITNER_MAX_BOX = 5


# ============================================================
# THRESHOLD CONSTANTS
# ============================================================
MAX_CONTENT_BLOCK_SIZE = 10000      # Max characters per content block
MAX_RETRIES = 3                      # Max retry attempts for operations
RETRY_BACKOFF = [1, 2, 4]           # Seconds between retries
FUZZY_MATCH_THRESHOLD = 85          # Percent threshold for fuzzy matching
SIMILARITY_THRESHOLD = 0.7          # Cosine similarity for content grouping
CROSS_REF_THRESHOLD = 0.5           # Cosine similarity for cross-references
READING_WPM = 200                   # Average reading words per minute
MIN_WINDOW_WIDTH = 800              # Minimum window width in pixels
MIN_WINDOW_HEIGHT = 600             # Minimum window height in pixels
MAX_AI_CHUNK_TOKENS = 4000          # Max tokens per AI API chunk
CONFIDENCE_MIN = 1                   # Minimum confidence rating
CONFIDENCE_MAX = 5                   # Maximum confidence rating
WEAK_AREA_THRESHOLD = 40            # Below this accuracy % = weak area
STRONG_AREA_THRESHOLD = 70          # Above this accuracy % = strong area
DIFFICULTY_UPGRADE_THRESHOLD = 80   # Above this % accuracy → upgrade difficulty
DIFFICULTY_DOWNGRADE_THRESHOLD = 40 # Below this % accuracy → downgrade difficulty
ADAPTIVE_WINDOW_SIZE = 5            # Rolling window for adaptive difficulty
ADAPTIVE_CORRECT_TRIGGER = 3        # Correct in window → upgrade
ADAPTIVE_WRONG_TRIGGER = 2          # Wrong in window → downgrade
FORGETTING_RETENTION_THRESHOLD = 0.5  # Below this retention → alert
SUMMARIZATION_RATIO = 0.3           # Default 30% summary ratio
DB_RETRY_DELAY_MS = 100             # SQLite locked retry delay
DB_MAX_RETRIES = 3                  # SQLite locked max retries
BACKUP_INTEGRITY_CHECK = True       # Run PRAGMA integrity_check on restore
DEBUG_TEST_PREFIX = "__debug_test_"  # Prefix for debug test data
PROTECTED_TOPIC_ID = 1              # "General" topic - cannot delete
PROTECTED_SUBTOPIC_ID = 1           # "Uncategorized" subtopic - cannot delete


# ============================================================
# TABLE NAMES
# ============================================================
TABLE_NAMES = {
    "settings": "settings",
    "topics": "topics",
    "subtopics": "subtopics",
    "content_blocks": "content_blocks",
    "questions": "questions",
    "library_books": "library_books",
    "book_annotations": "book_annotations",
    "import_history": "import_history",
    "exam_sessions": "exam_sessions",
    "exam_answers": "exam_answers",
    "flashcard_sessions": "flashcard_sessions",
    "learning_progress": "learning_progress",
    "study_streaks": "study_streaks",
    "concepts": "concepts",
    "cross_references": "cross_references",
    "app_log": "app_log",
    "diagnostics_results": "diagnostics_results",
    "change_log": "change_log",
}


# ============================================================
# DEFAULT SETTINGS (Complete - 50+ keys)
# ============================================================
DEFAULT_SETTINGS = {
    # --- System ---
    "system_initialized": {
        "value": "false",
        "data_type": "bool",
        "category": "system",
        "description": "Whether first-run wizard has been completed",
    },
    "system_version": {
        "value": "1.3.0",
        "data_type": "str",
        "category": "system",
        "description": "Current application version",
    },
    "first_run_date": {
        "value": "",
        "data_type": "str",
        "category": "system",
        "description": "ISO date of first initialization",
    },
    "backup_frequency_hrs": {
        "value": "24",
        "data_type": "int",
        "category": "system",
        "description": "Hours between automatic backups",
    },
    "backup_max_count": {
        "value": "10",
        "data_type": "int",
        "category": "system",
        "description": "Maximum number of backup files to keep",
    },
    "log_level": {
        "value": "INFO",
        "data_type": "str",
        "category": "system",
        "description": "Minimum log level: DEBUG/INFO/WARNING/ERROR/CRITICAL",
    },

    # --- Display ---
    "theme_mode": {
        "value": "dark",
        "data_type": "str",
        "category": "display",
        "description": "UI theme: light or dark",
    },
    "font_size": {
        "value": "14",
        "data_type": "int",
        "category": "display",
        "description": "Base UI font size in pixels",
    },
    "window_width": {
        "value": "1200",
        "data_type": "int",
        "category": "display",
        "description": "Default window width in pixels",
    },
    "window_height": {
        "value": "800",
        "data_type": "int",
        "category": "display",
        "description": "Default window height in pixels",
    },

    # --- AI ---
    "ai_provider": {
        "value": "off",
        "data_type": "str",
        "category": "ai",
        "description": "AI provider: off/local/openai/claude/gemini",
    },
    "ai_model": {
        "value": "gemini-2.5-flash",
        "data_type": "str",
        "category": "ai",
        "description": "Selected AI model name",
    },
    "ai_api_key_encrypted": {
        "value": "",
        "data_type": "str",
        "category": "ai",
        "description": "Encrypted API key for cloud AI providers",
    },
    "ai_quality": {
        "value": "balanced",
        "data_type": "str",
        "category": "ai",
        "description": "AI generation quality: fast/balanced/thorough",
    },
    "ai_auto_generate_on_import": {
        "value": "false",
        "data_type": "bool",
        "category": "ai",
        "description": "Automatically generate questions when importing content",
    },

    # --- Modes ---
    "default_timer_sec": {
        "value": "60",
        "data_type": "int",
        "category": "modes",
        "description": "Default seconds per question in timed modes",
    },
    "default_question_count": {
        "value": "20",
        "data_type": "int",
        "category": "modes",
        "description": "Default number of questions per session",
    },
    "exam_strict_mode": {
        "value": "true",
        "data_type": "bool",
        "category": "modes",
        "description": "Prevent answer changes and backward navigation in exam",
    },
    "practice_show_hints": {
        "value": "true",
        "data_type": "bool",
        "category": "modes",
        "description": "Show hint button during practice mode",
    },
    "flashcard_show_timer": {
        "value": "false",
        "data_type": "bool",
        "category": "modes",
        "description": "Show countdown timer during flashcard sessions",
    },

    # --- Import ---
    "import_chunk_size": {
        "value": "50",
        "data_type": "int",
        "category": "import",
        "description": "Number of PDF pages to process per chunk",
    },
    "import_auto_tag": {
        "value": "true",
        "data_type": "bool",
        "category": "import",
        "description": "Automatically detect topics and subtopics on import",
    },
    "import_cache_files": {
        "value": "true",
        "data_type": "bool",
        "category": "import",
        "description": "Cache imported files locally in data_store/imports/",
    },

    # --- Features (I1-I30 Toggles) ---
    "feature_spaced_rep": {
        "value": "true",
        "data_type": "bool",
        "category": "features",
        "description": "I5: Enable spaced repetition (Leitner system)",
    },
    "feature_auto_qgen": {
        "value": "true",
        "data_type": "bool",
        "category": "features",
        "description": "I1: Enable NLP auto question generation",
    },
    "feature_summarization": {
        "value": "true",
        "data_type": "bool",
        "category": "features",
        "description": "I2: Enable content summarization",
    },
    "feature_weak_area": {
        "value": "true",
        "data_type": "bool",
        "category": "features",
        "description": "I4: Enable weak area prediction",
    },
    "feature_adaptive_diff": {
        "value": "true",
        "data_type": "bool",
        "category": "features",
        "description": "I10: Enable adaptive difficulty during sessions",
    },
    "feature_heatmap": {
        "value": "true",
        "data_type": "bool",
        "category": "features",
        "description": "I11: Enable knowledge gap heatmap",
    },
    "feature_smart_flashcard": {
        "value": "true",
        "data_type": "bool",
        "category": "features",
        "description": "I12: Enable smart flashcard ordering",
    },
    "feature_auto_tag": {
        "value": "true",
        "data_type": "bool",
        "category": "features",
        "description": "I13: Enable auto-tagging on import",
    },
    "feature_read_time_est": {
        "value": "true",
        "data_type": "bool",
        "category": "features",
        "description": "I14: Enable reading time estimates",
    },
    "feature_confidence": {
        "value": "true",
        "data_type": "bool",
        "category": "features",
        "description": "I15: Enable confidence scoring after answers",
    },
    "feature_cross_link": {
        "value": "true",
        "data_type": "bool",
        "category": "features",
        "description": "I16: Enable cross-topic linking",
    },
    "feature_forgetting_curve": {
        "value": "true",
        "data_type": "bool",
        "category": "features",
        "description": "I17: Enable forgetting curve alerts",
    },
    "feature_session_recommend": {
        "value": "true",
        "data_type": "bool",
        "category": "features",
        "description": "I18: Enable session recommendations",
    },
    "feature_distractor_gen": {
        "value": "true",
        "data_type": "bool",
        "category": "features",
        "description": "I19: Enable distractor generation for MCQs",
    },
    "feature_annotation_memory": {
        "value": "true",
        "data_type": "bool",
        "category": "features",
        "description": "I20: Enable PDF annotation memory for question gen",
    },
    "feature_ai_qgen": {
        "value": "false",
        "data_type": "bool",
        "category": "features",
        "description": "I21: Enable AI-powered question generation",
    },
    "feature_concept_extract": {
        "value": "true",
        "data_type": "bool",
        "category": "features",
        "description": "I22: Enable concept/definition extraction",
    },
    "feature_explanation_gen": {
        "value": "false",
        "data_type": "bool",
        "category": "features",
        "description": "I23: Enable AI explanation generation",
    },
    "feature_multi_book_xref": {
        "value": "true",
        "data_type": "bool",
        "category": "features",
        "description": "I24: Enable multi-book cross-referencing",
    },
    "feature_prereq_map": {
        "value": "true",
        "data_type": "bool",
        "category": "features",
        "description": "I25: Enable prerequisite mapping",
    },
    "feature_mistake_pattern": {
        "value": "true",
        "data_type": "bool",
        "category": "features",
        "description": "I26: Enable mistake pattern analysis",
    },
    "feature_active_recall": {
        "value": "true",
        "data_type": "bool",
        "category": "features",
        "description": "I27: Enable active recall scheduling",
    },
    "feature_study_notes": {
        "value": "false",
        "data_type": "bool",
        "category": "features",
        "description": "I28: Enable AI study notes generation",
    },
    "feature_diff_predictor": {
        "value": "true",
        "data_type": "bool",
        "category": "features",
        "description": "I29: Enable question difficulty prediction",
    },
    "feature_learn_velocity": {
        "value": "true",
        "data_type": "bool",
        "category": "features",
        "description": "I30: Enable learning velocity tracking",
    },

    # --- Reader ---
    "reader_font_size": {
        "value": "16",
        "data_type": "int",
        "category": "reader",
        "description": "Book reader font size in pixels",
    },
    "reader_scroll_mode": {
        "value": "page",
        "data_type": "str",
        "category": "reader",
        "description": "Book reader mode: page or scroll",
    },
}


# ============================================================
# SETTING CATEGORIES (for grouping in UI)
# ============================================================
SETTING_CATEGORIES = [
    "system",
    "display",
    "ai",
    "modes",
    "import",
    "features",
    "reader",
]


# ============================================================
# COLUMN SCHEMAS (Full definitions for all 18 tables)
# ============================================================
COLUMN_SCHEMAS = {
    "settings": [
        {"name": "key", "type": "TEXT", "constraint": "PRIMARY KEY NOT NULL"},
        {"name": "value", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "data_type", "type": "TEXT", "constraint": "NOT NULL DEFAULT 'str'"},
        {"name": "category", "type": "TEXT", "constraint": "NOT NULL DEFAULT 'general'"},
        {"name": "description", "type": "TEXT", "constraint": "DEFAULT ''"},
        {"name": "updated_at", "type": "TEXT", "constraint": "NOT NULL"},
    ],
    "topics": [
        {"name": "id", "type": "INTEGER", "constraint": "PRIMARY KEY AUTOINCREMENT"},
        {"name": "name", "type": "TEXT", "constraint": "NOT NULL UNIQUE"},
        {"name": "description", "type": "TEXT", "constraint": "DEFAULT ''"},
        {"name": "color_code", "type": "TEXT", "constraint": "DEFAULT '#4A90D9'"},
        {"name": "sort_order", "type": "INTEGER", "constraint": "NOT NULL DEFAULT 0"},
        {"name": "created_at", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "updated_at", "type": "TEXT", "constraint": "NOT NULL"},
    ],
    "subtopics": [
        {"name": "id", "type": "INTEGER", "constraint": "PRIMARY KEY AUTOINCREMENT"},
        {"name": "topic_id", "type": "INTEGER", "constraint": "NOT NULL REFERENCES topics(id)"},
        {"name": "name", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "description", "type": "TEXT", "constraint": "DEFAULT ''"},
        {"name": "sort_order", "type": "INTEGER", "constraint": "NOT NULL DEFAULT 0"},
        {"name": "mastery_pct", "type": "REAL", "constraint": "NOT NULL DEFAULT 0.0"},
        {"name": "created_at", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "updated_at", "type": "TEXT", "constraint": "NOT NULL"},
    ],
    "content_blocks": [
        {"name": "id", "type": "INTEGER", "constraint": "PRIMARY KEY AUTOINCREMENT"},
        {"name": "subtopic_id", "type": "INTEGER", "constraint": "NOT NULL REFERENCES subtopics(id)"},
        {"name": "source_file_id", "type": "INTEGER", "constraint": "REFERENCES import_history(id)"},
        {"name": "content_type", "type": "TEXT", "constraint": "NOT NULL DEFAULT 'text'"},
        {"name": "content_text", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "summary", "type": "TEXT", "constraint": "DEFAULT ''"},
        {"name": "page_number", "type": "INTEGER", "constraint": ""},
        {"name": "sort_order", "type": "INTEGER", "constraint": "NOT NULL DEFAULT 0"},
        {"name": "is_highlighted", "type": "INTEGER", "constraint": "NOT NULL DEFAULT 0"},
        {"name": "is_understood", "type": "INTEGER", "constraint": "NOT NULL DEFAULT 0"},
        {"name": "tags", "type": "TEXT", "constraint": "DEFAULT '[]'"},
        {"name": "content_hash", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "created_at", "type": "TEXT", "constraint": "NOT NULL"},
    ],
    "questions": [
        {"name": "id", "type": "INTEGER", "constraint": "PRIMARY KEY AUTOINCREMENT"},
        {"name": "subtopic_id", "type": "INTEGER", "constraint": "NOT NULL REFERENCES subtopics(id)"},
        {"name": "question_type", "type": "TEXT", "constraint": "NOT NULL DEFAULT 'mcq'"},
        {"name": "question_text", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "options", "type": "TEXT", "constraint": "DEFAULT '[]'"},
        {"name": "correct_answer", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "explanation", "type": "TEXT", "constraint": "DEFAULT ''"},
        {"name": "hint", "type": "TEXT", "constraint": "DEFAULT ''"},
        {"name": "difficulty", "type": "TEXT", "constraint": "NOT NULL DEFAULT 'medium'"},
        {"name": "source_type", "type": "TEXT", "constraint": "NOT NULL DEFAULT 'manual'"},
        {"name": "source_book_id", "type": "INTEGER", "constraint": "REFERENCES library_books(id)"},
        {"name": "source_page", "type": "INTEGER", "constraint": ""},
        {"name": "question_hash", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "times_asked", "type": "INTEGER", "constraint": "NOT NULL DEFAULT 0"},
        {"name": "times_correct", "type": "INTEGER", "constraint": "NOT NULL DEFAULT 0"},
        {"name": "accuracy_rate", "type": "REAL", "constraint": "NOT NULL DEFAULT 0.0"},
        {"name": "leitner_box", "type": "INTEGER", "constraint": "NOT NULL DEFAULT 1"},
        {"name": "next_review_at", "type": "TEXT", "constraint": ""},
        {"name": "is_archived", "type": "INTEGER", "constraint": "NOT NULL DEFAULT 0"},
        {"name": "is_bookmarked", "type": "INTEGER", "constraint": "NOT NULL DEFAULT 0"},
        {"name": "created_at", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "updated_at", "type": "TEXT", "constraint": "NOT NULL"},
    ],
    "library_books": [
        {"name": "id", "type": "INTEGER", "constraint": "PRIMARY KEY AUTOINCREMENT"},
        {"name": "title", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "author", "type": "TEXT", "constraint": "DEFAULT ''"},
        {"name": "file_path", "type": "TEXT", "constraint": "NOT NULL UNIQUE"},
        {"name": "file_hash", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "total_pages", "type": "INTEGER", "constraint": "NOT NULL DEFAULT 0"},
        {"name": "current_page", "type": "INTEGER", "constraint": "NOT NULL DEFAULT 1"},
        {"name": "reading_pct", "type": "REAL", "constraint": "NOT NULL DEFAULT 0.0"},
        {"name": "cover_image", "type": "BLOB", "constraint": ""},
        {"name": "file_size_mb", "type": "REAL", "constraint": "NOT NULL DEFAULT 0.0"},
        {"name": "topic_id", "type": "INTEGER", "constraint": "REFERENCES topics(id)"},
        {"name": "is_processed", "type": "INTEGER", "constraint": "NOT NULL DEFAULT 0"},
        {"name": "added_at", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "last_read_at", "type": "TEXT", "constraint": ""},
    ],
    "book_annotations": [
        {"name": "id", "type": "INTEGER", "constraint": "PRIMARY KEY AUTOINCREMENT"},
        {"name": "book_id", "type": "INTEGER", "constraint": "NOT NULL REFERENCES library_books(id)"},
        {"name": "page_number", "type": "INTEGER", "constraint": "NOT NULL"},
        {"name": "annotation_type", "type": "TEXT", "constraint": "NOT NULL DEFAULT 'highlight'"},
        {"name": "content", "type": "TEXT", "constraint": "DEFAULT ''"},
        {"name": "position_data", "type": "TEXT", "constraint": "DEFAULT '{}'"},
        {"name": "color", "type": "TEXT", "constraint": "DEFAULT '#FFFF00'"},
        {"name": "linked_question_id", "type": "INTEGER", "constraint": "REFERENCES questions(id)"},
        {"name": "created_at", "type": "TEXT", "constraint": "NOT NULL"},
    ],
    "import_history": [
        {"name": "id", "type": "INTEGER", "constraint": "PRIMARY KEY AUTOINCREMENT"},
        {"name": "file_name", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "file_path", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "file_type", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "file_hash", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "file_size_mb", "type": "REAL", "constraint": "NOT NULL DEFAULT 0.0"},
        {"name": "total_pages", "type": "INTEGER", "constraint": ""},
        {"name": "pages_processed", "type": "INTEGER", "constraint": ""},
        {"name": "status", "type": "TEXT", "constraint": "NOT NULL DEFAULT 'pending'"},
        {"name": "topic_id", "type": "INTEGER", "constraint": "REFERENCES topics(id)"},
        {"name": "content_blocks_created", "type": "INTEGER", "constraint": "NOT NULL DEFAULT 0"},
        {"name": "questions_generated", "type": "INTEGER", "constraint": "NOT NULL DEFAULT 0"},
        {"name": "error_message", "type": "TEXT", "constraint": "DEFAULT ''"},
        {"name": "started_at", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "completed_at", "type": "TEXT", "constraint": ""},
    ],
    "exam_sessions": [
        {"name": "id", "type": "INTEGER", "constraint": "PRIMARY KEY AUTOINCREMENT"},
        {"name": "mode", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "topic_ids", "type": "TEXT", "constraint": "NOT NULL DEFAULT '[]'"},
        {"name": "subtopic_ids", "type": "TEXT", "constraint": "NOT NULL DEFAULT '[]'"},
        {"name": "total_questions", "type": "INTEGER", "constraint": "NOT NULL"},
        {"name": "time_per_question", "type": "INTEGER", "constraint": ""},
        {"name": "total_time_sec", "type": "INTEGER", "constraint": ""},
        {"name": "difficulty_filter", "type": "TEXT", "constraint": "DEFAULT 'all'"},
        {"name": "type_filter", "type": "TEXT", "constraint": "DEFAULT 'all'"},
        {"name": "score", "type": "REAL", "constraint": ""},
        {"name": "correct_count", "type": "INTEGER", "constraint": "DEFAULT 0"},
        {"name": "wrong_count", "type": "INTEGER", "constraint": "DEFAULT 0"},
        {"name": "skipped_count", "type": "INTEGER", "constraint": "DEFAULT 0"},
        {"name": "time_taken_sec", "type": "INTEGER", "constraint": ""},
        {"name": "started_at", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "completed_at", "type": "TEXT", "constraint": ""},
        {"name": "status", "type": "TEXT", "constraint": "NOT NULL DEFAULT 'in_progress'"},
    ],
    "exam_answers": [
        {"name": "id", "type": "INTEGER", "constraint": "PRIMARY KEY AUTOINCREMENT"},
        {"name": "session_id", "type": "INTEGER", "constraint": "NOT NULL REFERENCES exam_sessions(id)"},
        {"name": "question_id", "type": "INTEGER", "constraint": "NOT NULL REFERENCES questions(id)"},
        {"name": "user_answer", "type": "TEXT", "constraint": "DEFAULT ''"},
        {"name": "is_correct", "type": "INTEGER", "constraint": "NOT NULL DEFAULT 0"},
        {"name": "time_spent_sec", "type": "INTEGER", "constraint": ""},
        {"name": "confidence_level", "type": "INTEGER", "constraint": ""},
        {"name": "question_order", "type": "INTEGER", "constraint": "NOT NULL"},
    ],
    "flashcard_sessions": [
        {"name": "id", "type": "INTEGER", "constraint": "PRIMARY KEY AUTOINCREMENT"},
        {"name": "topic_ids", "type": "TEXT", "constraint": "NOT NULL DEFAULT '[]'"},
        {"name": "total_cards", "type": "INTEGER", "constraint": "NOT NULL"},
        {"name": "know_count", "type": "INTEGER", "constraint": "NOT NULL DEFAULT 0"},
        {"name": "dont_know_count", "type": "INTEGER", "constraint": "NOT NULL DEFAULT 0"},
        {"name": "partial_count", "type": "INTEGER", "constraint": "NOT NULL DEFAULT 0"},
        {"name": "mastery_pct", "type": "REAL", "constraint": "NOT NULL DEFAULT 0.0"},
        {"name": "started_at", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "completed_at", "type": "TEXT", "constraint": ""},
    ],
    "learning_progress": [
        {"name": "id", "type": "INTEGER", "constraint": "PRIMARY KEY AUTOINCREMENT"},
        {"name": "subtopic_id", "type": "INTEGER", "constraint": "NOT NULL UNIQUE REFERENCES subtopics(id)"},
        {"name": "total_blocks", "type": "INTEGER", "constraint": "NOT NULL DEFAULT 0"},
        {"name": "read_blocks", "type": "INTEGER", "constraint": "NOT NULL DEFAULT 0"},
        {"name": "understood_blocks", "type": "INTEGER", "constraint": "NOT NULL DEFAULT 0"},
        {"name": "progress_pct", "type": "REAL", "constraint": "NOT NULL DEFAULT 0.0"},
        {"name": "last_accessed_at", "type": "TEXT", "constraint": ""},
    ],
    "study_streaks": [
        {"name": "id", "type": "INTEGER", "constraint": "PRIMARY KEY AUTOINCREMENT"},
        {"name": "date", "type": "TEXT", "constraint": "NOT NULL UNIQUE"},
        {"name": "total_minutes", "type": "INTEGER", "constraint": "NOT NULL DEFAULT 0"},
        {"name": "modes_used", "type": "TEXT", "constraint": "NOT NULL DEFAULT '[]'"},
        {"name": "questions_answered", "type": "INTEGER", "constraint": "NOT NULL DEFAULT 0"},
        {"name": "content_read", "type": "INTEGER", "constraint": "NOT NULL DEFAULT 0"},
    ],
    "concepts": [
        {"name": "id", "type": "INTEGER", "constraint": "PRIMARY KEY AUTOINCREMENT"},
        {"name": "subtopic_id", "type": "INTEGER", "constraint": "NOT NULL REFERENCES subtopics(id)"},
        {"name": "concept_type", "type": "TEXT", "constraint": "NOT NULL DEFAULT 'definition'"},
        {"name": "term", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "definition", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "source_content_id", "type": "INTEGER", "constraint": "REFERENCES content_blocks(id)"},
        {"name": "source_book_id", "type": "INTEGER", "constraint": "REFERENCES library_books(id)"},
        {"name": "source_page", "type": "INTEGER", "constraint": ""},
        {"name": "concept_hash", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "created_at", "type": "TEXT", "constraint": "NOT NULL"},
    ],
    "cross_references": [
        {"name": "id", "type": "INTEGER", "constraint": "PRIMARY KEY AUTOINCREMENT"},
        {"name": "source_subtopic_id", "type": "INTEGER", "constraint": "NOT NULL REFERENCES subtopics(id)"},
        {"name": "target_subtopic_id", "type": "INTEGER", "constraint": "NOT NULL REFERENCES subtopics(id)"},
        {"name": "similarity_score", "type": "REAL", "constraint": "NOT NULL DEFAULT 0.0"},
        {"name": "relationship_type", "type": "TEXT", "constraint": "NOT NULL DEFAULT 'similar'"},
        {"name": "created_at", "type": "TEXT", "constraint": "NOT NULL"},
    ],
    "app_log": [
        {"name": "id", "type": "INTEGER", "constraint": "PRIMARY KEY AUTOINCREMENT"},
        {"name": "timestamp", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "level", "type": "TEXT", "constraint": "NOT NULL DEFAULT 'INFO'"},
        {"name": "module", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "function", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "message", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "details", "type": "TEXT", "constraint": "DEFAULT '{}'"},
    ],
    "diagnostics_results": [
        {"name": "id", "type": "INTEGER", "constraint": "PRIMARY KEY AUTOINCREMENT"},
        {"name": "run_at", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "check_name", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "status", "type": "TEXT", "constraint": "NOT NULL DEFAULT 'pass'"},
        {"name": "message", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "module", "type": "TEXT", "constraint": ""},
    ],
    "change_log": [
        {"name": "id", "type": "INTEGER", "constraint": "PRIMARY KEY AUTOINCREMENT"},
        {"name": "timestamp", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "change_type", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "summary", "type": "TEXT", "constraint": "NOT NULL"},
        {"name": "functions_affected", "type": "TEXT", "constraint": "NOT NULL DEFAULT '[]'"},
        {"name": "modules_affected", "type": "TEXT", "constraint": "NOT NULL DEFAULT '[]'"},
        {"name": "schema_changes", "type": "TEXT", "constraint": "DEFAULT ''"},
    ],
}


# ============================================================
# UNIQUE CONSTRAINTS (Beyond column-level)
# ============================================================
TABLE_UNIQUE_CONSTRAINTS = {
    "subtopics": "UNIQUE(topic_id, name)",
}


# ============================================================
# MODULE NAMES REGISTRY
# ============================================================
MODULE_NAMES = {
    "M01": "main",
    "M02": "settings_manager",
    "M03": "constants",
    "M04": "import_engine",
    "M05": "knowledge_manager",
    "M06": "question_manager",
    "M07": "exam_engine",
    "M08": "practice_engine",
    "M09": "learning_engine",
    "M10": "book_reader_engine",
    "M11": "flashcard_engine",
    "M12": "question_generator",
    "M13": "ai_question_generator",
    "M14": "summarizer",
    "M15": "analyzer",
    "M16": "search_engine",
    "M17": "concept_extractor",
    "M18": "study_planner",
    "M19": "cross_reference_engine",
    "M20": "db_manager",
    "M21": "schema",
    "M22": "backup_manager",
    "M23": "gui_app",
    "M24": "gui_pages",
    "M25": "gui_components",
    "M26": "gui_dialogs",
    "M27": "cli_app",
    "M28": "theme_manager",
    "M29": "diagnostics",
    "M30": "debugger",
    "M31": "reset",
    "M32": "logger",
    "M33": "question_cache",
}


# ============================================================
# QUESTION IMPORT CSV COLUMN MAPPING
# ============================================================
QUESTION_IMPORT_COLUMNS = {
    "required": ["question_type", "question_text", "correct_answer"],
    "optional": [
        "option_a", "option_b", "option_c", "option_d",
        "explanation", "hint", "difficulty", "topic", "subtopic",
    ],
    "mcq_required": ["option_a", "option_b"],
}


# ============================================================
# THEME COLOR TOKENS
# ============================================================
THEME_COLORS = {
    "light": {
        # Cursor-inspired light palette
        "bg_primary": "#f9fafb",        # window / main background
        "bg_secondary": "#e5e7eb",      # top/status bars
        "bg_card": "#ffffff",           # cards & panels
        "text_primary": "#0f172a",      # slate-900
        "text_secondary": "#4b5563",    # slate-600
        "accent_primary": "#16a34a",    # green-600
        "accent_success": "#16a34a",
        "accent_danger": "#dc2626",     # red-600
        "accent_warning": "#f59e0b",    # amber-500
        "border": "#d1d5db",            # gray-300
        "input_bg": "#ffffff",
        "input_border": "#d1d5db",
        "button_primary_bg": "#16a34a",
        "button_primary_text": "#ffffff",
        "scrollbar": "#d1d5db",
        "highlight": "#dcfce7",         # green-100
        "code_bg": "#f3f4f6",
        "sidebar_bg": "#e5e7eb",        # subtle light sidebar
    },
    "dark": {
        # Cursor-inspired dark palette
        "bg_primary": "#020617",        # slate-950
        "bg_secondary": "#0f172a",      # slate-900
        "bg_card": "#020617",
        "text_primary": "#e5e7eb",      # slate-200
        "text_secondary": "#9ca3af",    # slate-400
        "accent_primary": "#22c55e",    # green-500
        "accent_success": "#22c55e",
        "accent_danger": "#f97316",     # orange-500
        "accent_warning": "#facc15",    # yellow-400
        "border": "#1f2937",            # slate-800
        "input_bg": "#020617",
        "input_border": "#1f2937",
        "button_primary_bg": "#22c55e",
        "button_primary_text": "#020617",
        "scrollbar": "#1f2937",
        "highlight": "#064e3b",         # emerald-900
        "code_bg": "#020617",
        "sidebar_bg": "#020617",        # match window background
    },
}

THEME_FALLBACK_COLOR = "#FF00FF"  # Magenta - visible if token missing


# ============================================================
# WIZARD STEPS DEFINITION
# ============================================================
WIZARD_STEPS = [
    {
        "step": 1,
        "title": "Welcome to StudyPilot",
        "description": "Let's set up your study environment.",
        "type": "welcome",
    },
    {
        "step": 2,
        "title": "Display Preferences",
        "description": "Choose your theme and font size.",
        "type": "display",
        "settings": ["theme_mode", "font_size"],
    },
    {
        "step": 3,
        "title": "AI Configuration",
        "description": "Set up AI for question generation (optional).",
        "type": "ai",
        "settings": ["ai_provider", "ai_model", "ai_api_key_encrypted"],
    },
    {
        "step": 4,
        "title": "Study Preferences",
        "description": "Configure default study session settings.",
        "type": "study",
        "settings": ["default_timer_sec", "default_question_count"],
    },
    {
        "step": 5,
        "title": "Feature Toggles",
        "description": "Enable or disable intelligent features.",
        "type": "features",
        "settings": [k for k in DEFAULT_SETTINGS if k.startswith("feature_")],
    },
    {
        "step": 6,
        "title": "Import Settings",
        "description": "Configure file import behavior.",
        "type": "import",
        "settings": ["import_chunk_size", "import_auto_tag", "import_cache_files"],
    },
    {
        "step": 7,
        "title": "Summary & Confirm",
        "description": "Review your settings and initialize StudyPilot.",
        "type": "confirm",
    },
]


# ============================================================
# DASHBOARD COMPONENTS REGISTRY
# ============================================================
DASHBOARD_COMPONENTS = [
    "overall_score",
    "study_streak",
    "today_recommendation",
    "weak_areas",
    "knowledge_heatmap",
    "recent_activity",
    "reading_progress",
    "forgetting_alerts",
    "learning_velocity",
    "topic_mastery",
]


# ============================================================
# CLI COMMANDS REGISTRY
# ============================================================
CLI_COMMANDS = [
    "run", "import", "topics", "practice", "exam",
    "flashcard", "learn", "library", "settings",
    "diagnose", "debug", "reset", "backup", "restore",
    "export", "stats",
]


# ============================================================
# VALIDATION RULES
# ============================================================
VALIDATION_RULES = {
    "theme_mode": {"type": "enum", "values": ThemeModes.all_values()},
    "ai_provider": {"type": "enum", "values": AIProviders.all_values()},
    "ai_quality": {"type": "enum", "values": AIQuality.all_values()},
    "reader_scroll_mode": {"type": "enum", "values": ReaderScrollModes.all_values()},
    "log_level": {"type": "enum", "values": LogLevels.all_values()},
    "font_size": {"type": "range", "min": 8, "max": 32},
    "reader_font_size": {"type": "range", "min": 8, "max": 48},
    "default_timer_sec": {"type": "range", "min": 5, "max": 600},
    "default_question_count": {"type": "range", "min": 1, "max": 200},
    "import_chunk_size": {"type": "range", "min": 5, "max": 200},
    "backup_frequency_hrs": {"type": "range", "min": 1, "max": 168},
    "backup_max_count": {"type": "range", "min": 1, "max": 50},
    "window_width": {"type": "range", "min": 800, "max": 3840},
    "window_height": {"type": "range", "min": 600, "max": 2160},
}


# ============================================================
# ERROR CODES
# ============================================================
ERROR_CODES = {
    # General
    "UNKNOWN_ERROR": "An unexpected error occurred",
    "VALIDATION_ERROR": "Input validation failed",
    "NOT_FOUND": "Requested resource not found",
    "DUPLICATE": "Resource already exists",
    "PROTECTED": "Cannot modify protected resource",

    # Database
    "DB_CONNECTION_ERROR": "Failed to connect to database",
    "DB_QUERY_ERROR": "Database query failed",
    "DB_LOCKED": "Database is locked by another process",
    "DB_CORRUPT": "Database file is corrupted",
    "SCHEMA_ERROR": "Database schema mismatch",

    # Import
    "FILE_NOT_FOUND": "File not found at specified path",
    "FILE_UNREADABLE": "Cannot read file - permission denied",
    "UNSUPPORTED_FORMAT": "File format is not supported",
    "FILE_EMPTY": "File contains no extractable content",
    "FILE_CORRUPT": "File is corrupted or malformed",
    "FILE_TOO_LARGE": "File exceeds maximum size limit",
    "IMPORT_CANCELLED": "Import was cancelled by user",
    "DUPLICATE_FILE": "File has already been imported",

    # Questions
    "DUPLICATE_QUESTION": "Identical question already exists",
    "SIMILAR_QUESTION": "Similar question found in bank",
    "INVALID_QUESTION_TYPE": "Question type is not valid",
    "INSUFFICIENT_OPTIONS": "MCQ requires at least 2 options",
    "ANSWER_NOT_IN_OPTIONS": "Correct answer must match one option",

    # Sessions
    "INSUFFICIENT_QUESTIONS": "Not enough questions match filters",
    "SESSION_NOT_FOUND": "Session not found",
    "SESSION_COMPLETED": "Session has already been completed",
    "SESSION_ABANDONED": "Session was abandoned",
    "TIMER_EXPIRED": "Time limit has been reached",

    # AI
    "AI_PROVIDER_UNAVAILABLE": "AI provider is not available",
    "AI_CONNECTION_FAILED": "Cannot connect to AI provider",
    "AI_INVALID_KEY": "API key is invalid or expired",
    "AI_RATE_LIMITED": "API rate limit exceeded",
    "AI_INVALID_RESPONSE": "AI returned invalid response",
    "AI_DISABLED": "AI features are disabled",

    # System
    "BACKUP_FAILED": "Backup operation failed",
    "RESTORE_FAILED": "Restore operation failed",
    "BACKUP_CORRUPT": "Backup file is corrupted",
    "RESET_CANCELLED": "Reset was cancelled",
    "SPACY_NOT_LOADED": "spaCy NLP model not installed",
}


# ============================================================
# CONFIRMATION STRINGS
# ============================================================
RESET_CONFIRMATION = "RESET"
RESET_DATA_CONFIRMATION = "RESET_DATA"
RESTORE_CONFIRMATION = "RESTORE"


# ============================================================
# END OF CONSTANTS MODULE
# ============================================================