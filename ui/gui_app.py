"""
StudyForge - GUI Application Main Window (M23)

Purpose: Main application window with sidebar navigation, page frame management,
         notification system, theme toggle, and application lifecycle management.
         Serves as the root container for all GUI pages and the primary entry
         point for the graphical user interface.

Dependencies: M28 (theme_manager), M02 (settings_manager), M03 (constants)
Layer: Presentation (Level 7)
"""

try:
    import customtkinter as ctk
    import tkinter as tk
except ImportError:
    ctk = None
    tk = None

from typing import Dict, Optional, Any, List, Callable, Tuple
from datetime import datetime
import threading
import os
import sys
import traceback

# Module identification
MODULE_NAME = "gui_app"
MODULE_ID = "M23"


# ---------------------------------------------------------------------------
# Navigation category definitions for sidebar
# ---------------------------------------------------------------------------
NAV_CATEGORIES = {
    "main": {
        "label": "MAIN",
        "items": [
            ("dashboard", "📊", "Dashboard"),
            ("import", "📥", "Import"),
            ("knowledge", "📚", "Knowledge Base"),
            ("question_bank", "❓", "Question Bank"),
        ]
    },
    "study_modes": {
        "label": "STUDY MODES",
        "items": [
            ("learning", "📖", "Learning"),
            ("book_reader", "📕", "Book Reader"),
            ("flashcard", "🃏", "Flashcards"),
            ("practice", "🎯", "Practice"),
            ("exam", "📝", "Exam"),
        ]
    },
    "tools": {
        "label": "TOOLS & SETTINGS",
        "items": [
            ("analytics", "📈", "Analytics"),
            ("ai_generator", "🤖", "AI Generator"),
            ("settings", "⚙️", "Settings"),
            ("diagnostics", "🔧", "Diagnostics"),
        ]
    }
}

# Dimension constants
MIN_WIDTH = 800
MIN_HEIGHT = 600
SIDEBAR_WIDTH = 220
SIDEBAR_COLLAPSED_WIDTH = 60
NOTIFICATION_DURATION_MS = 4000
STATUS_UPDATE_INTERVAL_MS = 30000


# ============================================================================
# AppContext — Dependency container
# ============================================================================

class AppContext:
    """
    Dependency container that bundles every manager and engine instance so
    GUI pages and dialogs can reach any subsystem through a single reference
    instead of long parameter lists.

    Attributes:
        settings_manager:        M02 – settings CRUD operations
        theme_manager:           M28 – theme colours and toggle
        logger:                  M32 – centralised logging
        db_manager:              M20 – database connection / queries
        schema:                  M21 – table definitions
        backup_manager:          M22 – backup and restore
        knowledge_manager:       M05 – topic / subtopic / content CRUD
        question_manager:        M06 – question bank operations
        question_cache:          M33 – question pre-fetching
        import_engine:           M04 – file parsing and import
        learning_engine:         M09 – learning mode logic
        book_reader_engine:      M10 – PDF reader
        flashcard_engine:        M11 – flashcard sessions
        practice_engine:         M08 – practice mode logic
        exam_engine:             M07 – exam mode logic
        question_generator:      M12 – NLP question generation
        ai_question_generator:   M13 – AI question generation
        summarizer:              M14 – content summarisation
        analyzer:                M15 – analytics and patterns
        search_engine:           M16 – TF-IDF search
        concept_extractor:       M17 – concept extraction
        study_planner:           M18 – study plans and scheduling
        cross_reference_engine:  M19 – cross-topic linking
        diagnostics:             M29 – system diagnostics
        debugger:                M30 – debug suite
        reset_tool:              M31 – system reset
    """

    def __init__(self):
        """Initialise all slots to None. Caller populates them before use."""
        self.settings_manager = None
        self.theme_manager = None
        self.logger = None
        self.db_manager = None
        self.schema = None
        self.backup_manager = None
        self.knowledge_manager = None
        self.question_manager = None
        self.question_cache = None
        self.import_engine = None
        self.learning_engine = None
        self.book_reader_engine = None
        self.flashcard_engine = None
        self.practice_engine = None
        self.exam_engine = None
        self.question_generator = None
        self.ai_question_generator = None
        self.summarizer = None
        self.analyzer = None
        self.search_engine = None
        self.concept_extractor = None
        self.study_planner = None
        self.cross_reference_engine = None
        self.diagnostics = None
        self.debugger = None
        self.reset_tool = None

    # ------------------------------------------------------------------

    def validate(self) -> Tuple[bool, List[str]]:
        """
        Check that every *required* dependency has been set.

        Returns:
            (is_valid, list_of_missing_attribute_names)
        """
        required_attrs = [
            "settings_manager", "theme_manager", "logger", "db_manager",
            "schema", "backup_manager", "knowledge_manager",
            "question_manager", "question_cache", "import_engine",
            "learning_engine", "book_reader_engine", "flashcard_engine",
            "practice_engine", "exam_engine", "analyzer", "study_planner",
        ]
        missing = [a for a in required_attrs if getattr(self, a, None) is None]
        return (len(missing) == 0, missing)


# ============================================================================
# StudyForgeApp — Main window
# ============================================================================

class StudyForgeApp(ctk.CTk):
    """
    Root window for the StudyForge desktop application.

    Responsibilities:
        • Window creation, sizing, and centering
        • Sidebar navigation with categorised buttons
        • Page-frame stacking (one page visible at a time)
        • Toast-notification system
        • Theme toggle integration
        • Status bar with clock and DB size
        • Keyboard shortcuts
        • Graceful shutdown orchestration
    """

    # Page-name constants --------------------------------------------------
    PAGE_DASHBOARD = "dashboard"
    PAGE_IMPORT = "import"
    PAGE_KNOWLEDGE = "knowledge"
    PAGE_QUESTION_BANK = "question_bank"
    PAGE_LEARNING = "learning"
    PAGE_BOOK_READER = "book_reader"
    PAGE_FLASHCARD = "flashcard"
    PAGE_PRACTICE = "practice"
    PAGE_EXAM = "exam"
    PAGE_SETTINGS = "settings"
    PAGE_ANALYTICS = "analytics"
    PAGE_AI_GENERATOR = "ai_generator"
    PAGE_DIAGNOSTICS = "diagnostics"

    ALL_PAGES = [
        PAGE_DASHBOARD, PAGE_IMPORT, PAGE_KNOWLEDGE, PAGE_QUESTION_BANK,
        PAGE_LEARNING, PAGE_BOOK_READER, PAGE_FLASHCARD, PAGE_PRACTICE,
        PAGE_EXAM, PAGE_SETTINGS, PAGE_ANALYTICS, PAGE_AI_GENERATOR,
        PAGE_DIAGNOSTICS,
    ]

    # Display-name lookup --------------------------------------------------
    _DISPLAY_NAMES = {
        "dashboard": "Dashboard",
        "import": "Import",
        "knowledge": "Knowledge Base",
        "question_bank": "Question Bank",
        "learning": "Learning Mode",
        "book_reader": "Book Reader",
        "flashcard": "Flashcard Mode",
        "practice": "Practice Mode",
        "exam": "Exam Mode",
        "settings": "Settings",
        "analytics": "Analytics",
        "ai_generator": "AI Question Generator",
        "diagnostics": "Diagnostics",
    }

    # ======================================================================
    # Construction
    # ======================================================================

    def __init__(self, ctx: AppContext,
                 shutdown_callback: Optional[Callable] = None):
        """
        Build the main window, layout, sidebar, pages, and bindings.

        Args:
            ctx:               Populated AppContext with all dependencies.
            shutdown_callback:  Optional callable invoked during on_close()
                               *before* the window is destroyed.
        """
        self.ctx = ctx
        self._shutdown_callback = shutdown_callback

        # --- internal state ---
        self._pages: Dict[str, Any] = {}
        self._nav_buttons: Dict[str, ctk.CTkButton] = {}
        self._current_page: str = ""
        self._sidebar_collapsed: bool = False
        self._active_notifications: List[ctk.CTkFrame] = []
        self._loading_frame: Optional[ctk.CTkFrame] = None
        self._status_update_job: Optional[str] = None

        self._log_debug("__init__", "Initialising main application window")

        # Tk init
        super().__init__()

        # Build UI
        self._setup_window()
        self._create_layout()
        self._setup_topbar()
        self.setup_navigation()          # public as per PRD
        self._setup_content_area()
        self._setup_statusbar()
        self._create_pages()
        self._bind_shortcuts()
        self._apply_theme()

        # Window-close protocol
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        # Start on dashboard
        self.navigate_to(self.PAGE_DASHBOARD)

        # Periodic status updates
        self._start_status_updates()

        self._log_info("__init__",
                       "Main application window initialised successfully")

    # ======================================================================
    # Logging helpers (safe before logger exists)
    # ======================================================================

    def _log_debug(self, fn: str, msg: str, det: dict = None):
        if self.ctx and self.ctx.logger:
            self.ctx.logger.debug(MODULE_NAME, fn, msg, det)

    def _log_info(self, fn: str, msg: str, det: dict = None):
        if self.ctx and self.ctx.logger:
            self.ctx.logger.info(MODULE_NAME, fn, msg, det)

    def _log_warning(self, fn: str, msg: str, det: dict = None):
        if self.ctx and self.ctx.logger:
            self.ctx.logger.warning(MODULE_NAME, fn, msg, det)

    def _log_error(self, fn: str, msg: str, det: dict = None):
        if self.ctx and self.ctx.logger:
            self.ctx.logger.error(MODULE_NAME, fn, msg, det)

    # ======================================================================
    # Window setup
    # ======================================================================

    def _setup_window(self):
        """Configure title, geometry, min size, and CTk appearance mode."""
        self._log_debug("_setup_window", "Configuring window properties")

        self.title("StudyForge — Study & Knowledge Management")

        # Read dimensions from settings
        width, height = 1200, 800
        if self.ctx and self.ctx.settings_manager:
            try:
                width = int(
                    self.ctx.settings_manager.get_setting("window_width")
                    or 1200)
                height = int(
                    self.ctx.settings_manager.get_setting("window_height")
                    or 800)
            except (ValueError, TypeError):
                width, height = 1200, 800

        width = max(width, MIN_WIDTH)
        height = max(height, MIN_HEIGHT)
        self.minsize(MIN_WIDTH, MIN_HEIGHT)

        # Centre on screen
        sx = self.winfo_screenwidth()
        sy = self.winfo_screenheight()
        x = max(0, (sx - width) // 2)
        y = max(0, (sy - height) // 2)
        self.geometry(f"{width}x{height}+{x}+{y}")

        # Appearance mode
        theme = "dark"
        if self.ctx and self.ctx.settings_manager:
            theme = (self.ctx.settings_manager.get_setting("theme_mode")
                     or "dark")
        ctk.set_appearance_mode(theme)
        ctk.set_default_color_theme("blue")

        self._log_debug("_setup_window",
                        f"Window: {width}x{height}+{x}+{y}, theme={theme}")

    # ======================================================================
    # Main layout skeleton
    # ======================================================================

    def _create_layout(self):
        """
        Build four top-level frames: topbar, sidebar, content, statusbar.

        ┌──────────────────────────────────────┐
        │  Top Bar                              │
        ├───────────┬──────────────────────────┤
        │  Sidebar  │  Content Area             │
        ├───────────┴──────────────────────────┤
        │  Status Bar                           │
        └──────────────────────────────────────┘
        """
        self._log_debug("_create_layout", "Building layout skeleton")

        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(1, weight=1)

        self._topbar_frame = ctk.CTkFrame(self, height=50, corner_radius=0)
        self._topbar_frame.grid(row=0, column=0, columnspan=2, sticky="ew")
        self._topbar_frame.grid_propagate(False)

        self._sidebar_frame = ctk.CTkFrame(
            self, width=SIDEBAR_WIDTH, corner_radius=0)
        self._sidebar_frame.grid(row=1, column=0, sticky="ns")
        self._sidebar_frame.grid_propagate(False)

        self._content_frame = ctk.CTkFrame(self, corner_radius=0)
        self._content_frame.grid(row=1, column=1, sticky="nsew")
        self._content_frame.grid_rowconfigure(0, weight=1)
        self._content_frame.grid_columnconfigure(0, weight=1)

        self._statusbar_frame = ctk.CTkFrame(self, height=30,
                                             corner_radius=0)
        self._statusbar_frame.grid(row=2, column=0, columnspan=2,
                                   sticky="ew")
        self._statusbar_frame.grid_propagate(False)

    # ======================================================================
    # Top bar
    # ======================================================================

    def _setup_topbar(self):
        """Logo, sidebar-toggle, search bar, theme toggle, notification bell."""
        self._log_debug("_setup_topbar", "Building top bar")

        self._topbar_frame.grid_columnconfigure(2, weight=1)

        # Logo / title
        ctk.CTkLabel(
            self._topbar_frame, text="📚 StudyForge",
            font=ctk.CTkFont(size=18, weight="bold"),
        ).grid(row=0, column=0, padx=(15, 5), pady=10, sticky="w")

        # Sidebar collapse toggle
        self._sidebar_toggle_btn = ctk.CTkButton(
            self._topbar_frame, text="☰", width=35, height=35,
            font=ctk.CTkFont(size=16), command=self._toggle_sidebar,
        )
        self._sidebar_toggle_btn.grid(row=0, column=1, padx=5, pady=10,
                                      sticky="w")

        # Search entry (centre-ish)
        self._search_var = ctk.StringVar()
        self._search_entry = ctk.CTkEntry(
            self._topbar_frame, width=350, height=35,
            placeholder_text="🔍 Search content, questions, books...",
            textvariable=self._search_var,
        )
        self._search_entry.grid(row=0, column=2, padx=20, pady=10)
        self._search_entry.bind("<Return>", self._on_search)

        # Right-side button group
        right = ctk.CTkFrame(self._topbar_frame, fg_color="transparent")
        right.grid(row=0, column=3, padx=(10, 15), pady=10, sticky="e")

        self._theme_btn = ctk.CTkButton(
            right, text="🌙", width=35, height=35,
            font=ctk.CTkFont(size=16), command=self._toggle_theme,
        )
        self._theme_btn.grid(row=0, column=0, padx=5)

        self._notification_btn = ctk.CTkButton(
            right, text="🔔", width=35, height=35,
            font=ctk.CTkFont(size=16),
            command=self._show_notifications_panel,
        )
        self._notification_btn.grid(row=0, column=1, padx=5)

        self._update_theme_button_icon()

    # ======================================================================
    # Sidebar navigation  (public: setup_navigation)
    # ======================================================================

    def setup_navigation(self):
        """
        Create sidebar navigation with categorised buttons.

        Public method as required by PRD §22 (M23 function list).
        Called once during __init__; may be called again after a full
        theme change to rebuild sidebar widgets.
        """
        self._log_debug("setup_navigation", "Building sidebar navigation")

        # Clear previous widgets if rebuilding
        for child in self._sidebar_frame.winfo_children():
            child.destroy()
        self._nav_buttons.clear()

        # Scrollable inner frame
        self._sidebar_scroll = ctk.CTkScrollableFrame(
            self._sidebar_frame,
            width=SIDEBAR_WIDTH - 20,
            corner_radius=0,
        )
        self._sidebar_scroll.pack(fill="both", expand=True)

        hover_colour = self._get_theme_color("bg_card")

        for _cat_key, cat_data in NAV_CATEGORIES.items():
            # Category header
            ctk.CTkLabel(
                self._sidebar_scroll, text=cat_data["label"],
                font=ctk.CTkFont(size=11, weight="bold"), anchor="w",
            ).pack(fill="x", padx=15, pady=(15, 3))

            ctk.CTkFrame(
                self._sidebar_scroll, height=1,
            ).pack(fill="x", padx=15, pady=(0, 5))

            for page_name, icon, label in cat_data["items"]:
                display = (f"  {icon}  {label}"
                           if not self._sidebar_collapsed else f" {icon} ")
                btn = ctk.CTkButton(
                    self._sidebar_scroll, text=display, anchor="w",
                    height=38, corner_radius=8,
                    font=ctk.CTkFont(size=13),
                    fg_color="transparent",
                    hover_color=hover_colour,
                    command=lambda pn=page_name: self.navigate_to(pn),
                )
                btn.pack(fill="x", padx=8, pady=2)
                self._nav_buttons[page_name] = btn

        # Version stamp at bottom
        ctk.CTkLabel(
            self._sidebar_scroll, text="v1.3.0",
            font=ctk.CTkFont(size=10), text_color="gray",
        ).pack(side="bottom", pady=10)

        self._log_debug("setup_navigation",
                        f"Sidebar built with {len(self._nav_buttons)} buttons")

    # ======================================================================
    # Content area
    # ======================================================================

    def _setup_content_area(self):
        """Content frame is already created in _create_layout. No-op placeholder."""
        self._log_debug("_setup_content_area", "Content area ready")

    # ======================================================================
    # Status bar
    # ======================================================================

    def _setup_statusbar(self):
        """Status message (left), DB size (right), clock (far right)."""
        self._log_debug("_setup_statusbar", "Building status bar")

        self._statusbar_frame.grid_columnconfigure(1, weight=1)

        self._status_label = ctk.CTkLabel(
            self._statusbar_frame, text="Ready",
            font=ctk.CTkFont(size=11), anchor="w",
        )
        self._status_label.grid(row=0, column=0, padx=(15, 10),
                                pady=5, sticky="w")

        ctk.CTkLabel(self._statusbar_frame, text="").grid(
            row=0, column=1, sticky="ew")

        self._db_status_label = ctk.CTkLabel(
            self._statusbar_frame, text="DB: Connected",
            font=ctk.CTkFont(size=11), anchor="e",
        )
        self._db_status_label.grid(row=0, column=2, padx=10,
                                   pady=5, sticky="e")

        self._time_label = ctk.CTkLabel(
            self._statusbar_frame, text="",
            font=ctk.CTkFont(size=11), anchor="e",
        )
        self._time_label.grid(row=0, column=3, padx=(10, 15),
                              pady=5, sticky="e")

    # ======================================================================
    # Page creation
    # ======================================================================

    def _create_pages(self):
        """
        Import and instantiate every page class from gui_pages (M24).

        Each page is placed into the content frame with grid and then
        immediately hidden via ``grid_remove()``.  If a page class fails
        to load a fallback placeholder is created instead.
        """
        self._log_debug("_create_pages", "Creating all page frames")

        try:
            from ui.gui_pages import (
                DashboardPage, ImportPage, KnowledgePage,
                QuestionBankPage, LearningModePage, BookReaderPage,
                FlashcardModePage, PracticeModePage, ExamModePage,
                SettingsPage, AnalyticsPage, AIGeneratorPage,
                DiagnosticsPage,
            )

            page_map = {
                self.PAGE_DASHBOARD:     DashboardPage,
                self.PAGE_IMPORT:        ImportPage,
                self.PAGE_KNOWLEDGE:     KnowledgePage,
                self.PAGE_QUESTION_BANK: QuestionBankPage,
                self.PAGE_LEARNING:      LearningModePage,
                self.PAGE_BOOK_READER:   BookReaderPage,
                self.PAGE_FLASHCARD:     FlashcardModePage,
                self.PAGE_PRACTICE:      PracticeModePage,
                self.PAGE_EXAM:          ExamModePage,
                self.PAGE_SETTINGS:      SettingsPage,
                self.PAGE_ANALYTICS:     AnalyticsPage,
                self.PAGE_AI_GENERATOR:  AIGeneratorPage,
                self.PAGE_DIAGNOSTICS:   DiagnosticsPage,
            }

            for name, cls in page_map.items():
                try:
                    page = cls(self._content_frame, self.ctx, self)
                    page.grid(row=0, column=0, sticky="nsew")
                    page.grid_remove()
                    self._pages[name] = page
                    self._log_debug("_create_pages", f"Created page: {name}")
                except Exception as exc:
                    self._log_error("_create_pages",
                                    f"Page {name} failed: {exc}",
                                    {"traceback": traceback.format_exc()})
                    fb = self._create_fallback_page(name, str(exc))
                    fb.grid(row=0, column=0, sticky="nsew")
                    fb.grid_remove()
                    self._pages[name] = fb

        except ImportError as exc:
            self._log_error("_create_pages",
                            f"gui_pages import failed: {exc}",
                            {"traceback": traceback.format_exc()})
            for name in self.ALL_PAGES:
                fb = self._create_fallback_page(name, str(exc))
                fb.grid(row=0, column=0, sticky="nsew")
                fb.grid_remove()
                self._pages[name] = fb

        self._log_info("_create_pages",
                       f"{len(self._pages)} pages registered")

    def _create_fallback_page(self, page_name: str,
                              error_msg: str) -> ctk.CTkFrame:
        """Return a placeholder frame shown when a real page fails to load."""
        frame = ctk.CTkFrame(self._content_frame)

        ctk.CTkLabel(
            frame, text=f"⚠️  Page '{page_name}' failed to load",
            font=ctk.CTkFont(size=18, weight="bold"),
        ).pack(pady=(120, 10))

        ctk.CTkLabel(
            frame, text=f"Error: {error_msg}",
            font=ctk.CTkFont(size=12), text_color="gray",
            wraplength=500,
        ).pack(pady=5)

        ctk.CTkButton(
            frame, text="Return to Dashboard",
            command=lambda: self.navigate_to(self.PAGE_DASHBOARD),
        ).pack(pady=20)

        return frame

    # ======================================================================
    # Keyboard shortcuts
    # ======================================================================

    def _bind_shortcuts(self):
        """
        Register keyboard shortcuts.

        Ctrl+T  → toggle theme          Ctrl+I → import page
        Ctrl+F  → focus search          Ctrl+D → dashboard
        Ctrl+S  → settings page         Ctrl+B → manual backup
        F5      → refresh current page  F11    → fullscreen
        Escape  → context-dependent back / dashboard
        """
        self._log_debug("_bind_shortcuts", "Binding keyboard shortcuts")

        bindings = {
            "<Control-t>": lambda e: self._toggle_theme(),
            "<Control-T>": lambda e: self._toggle_theme(),
            "<Control-i>": lambda e: self.navigate_to(self.PAGE_IMPORT),
            "<Control-I>": lambda e: self.navigate_to(self.PAGE_IMPORT),
            "<Control-f>": lambda e: self._focus_search(),
            "<Control-F>": lambda e: self._focus_search(),
            "<Control-d>": lambda e: self.navigate_to(self.PAGE_DASHBOARD),
            "<Control-D>": lambda e: self.navigate_to(self.PAGE_DASHBOARD),
            "<Control-s>": lambda e: self.navigate_to(self.PAGE_SETTINGS),
            "<Control-S>": lambda e: self.navigate_to(self.PAGE_SETTINGS),
            "<Control-b>": lambda e: self._trigger_backup(),
            "<Control-B>": lambda e: self._trigger_backup(),
            "<F5>":        lambda e: self.refresh_current_page(),
            "<F11>":       lambda e: self._toggle_fullscreen(),
            "<Escape>":    lambda e: self._on_escape(),
        }
        for seq, handler in bindings.items():
            self.bind(seq, handler)

    # ======================================================================
    # NAVIGATION  (public)
    # ======================================================================

    def navigate_to(self, page_name: str):
        """
        Switch the visible page.

        Calls ``on_leave()`` on the outgoing page, hides every page,
        shows the target page, calls ``on_enter()`` on it, updates
        sidebar highlighting and the status bar.

        Args:
            page_name: One of the PAGE_* class constants.
        """
        self._log_debug("navigate_to", f"→ {page_name}")

        if page_name not in self._pages:
            self._log_warning("navigate_to", f"Unknown page: {page_name}")
            self.show_notification(f"Page '{page_name}' not found", "error")
            return

        # Lifecycle: leave old page (prefer new on_hide(), fall back to on_leave())
        if self._current_page and self._current_page in self._pages:
            old = self._pages[self._current_page]
            handler = None
            if hasattr(old, "on_hide"):
                handler = getattr(old, "on_hide")
            elif hasattr(old, "on_leave"):
                handler = getattr(old, "on_leave")
            if callable(handler):
                try:
                    handler()
                except Exception as exc:
                    self._log_error(
                        "navigate_to",
                        f"page leave error ({self._current_page}): {exc}",
                    )

        # Hide all
        for pg in self._pages.values():
            pg.grid_remove()

        # Show target
        target = self._pages[page_name]
        target.grid(row=0, column=0, sticky="nsew")

        # Lifecycle: enter new page (prefer on_show(), fall back to on_enter())
        enter_handler = None
        if hasattr(target, "on_show"):
            enter_handler = getattr(target, "on_show")
        elif hasattr(target, "on_enter"):
            enter_handler = getattr(target, "on_enter")

        if callable(enter_handler):
            try:
                enter_handler()
            except Exception as exc:
                self._log_error(
                    "navigate_to",
                    f"page enter error ({page_name}): {exc}",
                )

        self._current_page = page_name
        self._update_sidebar_active(page_name)
        display = self._DISPLAY_NAMES.get(page_name,
                                          page_name.replace("_", " ").title())
        self._update_status(f"Viewing: {display}")
        self._log_info("navigate_to", f"Navigated to {page_name}")

    # ======================================================================
    # NOTIFICATION SYSTEM  (public)
    # ======================================================================

    def show_notification(self, message: str, notif_type: str = "info"):
        """
        Display a temporary toast notification near the top-right corner.

        Args:
            message:    Text to display.
            notif_type: ``'info'`` | ``'success'`` | ``'warning'`` | ``'error'``
        """
        self._log_debug("show_notification",
                        f"[{notif_type}] {message}")

        palette = {
            "info":    ("#2196F3", "ℹ️",  "#FFFFFF"),
            "success": ("#4CAF50", "✅", "#FFFFFF"),
            "warning": ("#FF9800", "⚠️",  "#000000"),
            "error":   ("#F44336", "❌", "#FFFFFF"),
        }
        bg, icon, fg = palette.get(notif_type, palette["info"])

        toast = ctk.CTkFrame(self, fg_color=bg, corner_radius=10, height=45)
        y_offset = 60 + len(self._active_notifications) * 55
        toast.place(relx=0.99, y=y_offset, anchor="ne")

        inner = ctk.CTkFrame(toast, fg_color="transparent")
        inner.pack(fill="both", expand=True, padx=10, pady=8)

        ctk.CTkLabel(inner, text=icon, font=ctk.CTkFont(size=14),
                     text_color=fg).pack(side="left", padx=(0, 8))
        ctk.CTkLabel(inner, text=message, font=ctk.CTkFont(size=12),
                     text_color=fg, anchor="w",
                     ).pack(side="left", fill="x", expand=True)
        ctk.CTkButton(
            inner, text="✕", width=25, height=25,
            fg_color="transparent", hover_color=bg,
            text_color=fg, font=ctk.CTkFont(size=12),
            command=lambda: self._dismiss_notification(toast),
        ).pack(side="right", padx=(8, 0))

        self._active_notifications.append(toast)
        self.after(NOTIFICATION_DURATION_MS,
                   lambda: self._dismiss_notification(toast))

    # ------------------------------------------------------------------
    # Notification helpers
    # ------------------------------------------------------------------

    def _dismiss_notification(self, toast: ctk.CTkFrame):
        """Remove a toast and reposition remaining ones."""
        try:
            if toast in self._active_notifications:
                self._active_notifications.remove(toast)
            toast.place_forget()
            toast.destroy()
        except Exception:
            pass
        self._reposition_notifications()

    def _reposition_notifications(self):
        for idx, t in enumerate(self._active_notifications):
            try:
                t.place(relx=0.99, y=60 + idx * 55, anchor="ne")
            except Exception:
                pass

    def _show_notifications_panel(self):
        """Fetch forgetting-curve alerts and display as toasts."""
        self._log_debug("_show_notifications_panel",
                        "Checking for alerts")
        if self.ctx and self.ctx.study_planner:
            try:
                result = self.ctx.study_planner.get_forgetting_alerts()
                items = (result.data if hasattr(result, "data")
                         and result.data else [])
                if items:
                    for a in items[:3]:
                        name = a.get("subtopic_name", "Unknown")
                        urg = a.get("urgency", "low")
                        self.show_notification(
                            f"Review needed: {name} ({urg} urgency)",
                            "warning")
                else:
                    self.show_notification("No pending alerts", "info")
            except Exception as exc:
                self._log_error("_show_notifications_panel", str(exc))
                self.show_notification("No pending alerts", "info")
        else:
            self.show_notification("No pending alerts", "info")

    # ======================================================================
    # Sidebar helpers
    # ======================================================================

    def _update_sidebar_active(self, active: str):
        """Highlight the sidebar button for *active* page."""
        accent = self._get_theme_color("accent_primary")
        txt = self._get_theme_color("text_primary")
        for name, btn in self._nav_buttons.items():
            if name == active:
                btn.configure(fg_color=accent, text_color="#FFFFFF")
            else:
                btn.configure(fg_color="transparent", text_color=txt)

    def _toggle_sidebar(self):
        """
        Collapse ↔ expand the sidebar.

        Collapsed state fully hides the sidebar frame so that the
        content area uses the full window width (no leftover grey
        margin). Expanded state restores the sidebar with full labels.
        """
        self._sidebar_collapsed = not self._sidebar_collapsed

        if self._sidebar_collapsed:
            # Hide sidebar column completely
            try:
                self._sidebar_frame.grid_remove()
            except Exception:
                pass
        else:
            # Show sidebar again
            try:
                self._sidebar_frame.grid(row=1, column=0, sticky="ns")
            except Exception:
                pass

            # Ensure button labels show icons + text when expanded
            for _ck, cd in NAV_CATEGORIES.items():
                for pn, icon, lbl in cd["items"]:
                    if pn in self._nav_buttons:
                        self._nav_buttons[pn].configure(text=f"  {icon}  {lbl}")

        # Force layout update so content frame resizes immediately
        self.update_idletasks()

    # ======================================================================
    # Theme
    # ======================================================================

    def _toggle_theme(self):
        """Switch light ↔ dark, persist, and re-apply."""
        self._log_debug("_toggle_theme", "Toggling theme")

        if self.ctx and self.ctx.theme_manager:
            result = self.ctx.theme_manager.toggle_theme()
            ok = getattr(result, "success", False) if result else False
            if ok:
                cur = (self.ctx.settings_manager.get_setting("theme_mode")
                       or "dark")
                ctk.set_appearance_mode(cur)
                self._apply_theme()
                self._update_theme_button_icon()
                self.show_notification(
                    f"Theme switched to {cur.title()}", "info")
                self._log_info("_toggle_theme", f"Theme → {cur}")
            else:
                self._log_error("_toggle_theme", "toggle_theme() failed")
        else:
            cur = ctk.get_appearance_mode()
            new = "Light" if cur == "Dark" else "Dark"
            ctk.set_appearance_mode(new)
            self._update_theme_button_icon()

    def _update_theme_button_icon(self):
        cur = "dark"
        if self.ctx and self.ctx.settings_manager:
            cur = self.ctx.settings_manager.get_setting("theme_mode") or "dark"
        if hasattr(self, "_theme_btn"):
            self._theme_btn.configure(text="☀️" if cur == "dark" else "🌙")

    def _apply_theme(self):
        """Push current theme colours into the four layout frames and pages."""
        self._log_debug("_apply_theme", "Applying theme")
        if not (self.ctx and self.ctx.theme_manager):
            return
        try:
            window_bg = self._get_theme_color("bg_primary")
            top_bg = self._get_theme_color("bg_secondary")
            sidebar_bg = self._get_theme_color("sidebar_bg")

            # Root window background
            self.configure(fg_color=window_bg)

            # Top and status bars
            if hasattr(self, "_topbar_frame") and self._topbar_frame:
                self._topbar_frame.configure(fg_color=top_bg)
            if hasattr(self, "_statusbar_frame") and self._statusbar_frame:
                self._statusbar_frame.configure(fg_color=top_bg)

            # Sidebar uses dedicated sidebar_bg token for better contrast
            if hasattr(self, "_sidebar_frame") and self._sidebar_frame:
                self._sidebar_frame.configure(fg_color=sidebar_bg)

            # Main content background
            if hasattr(self, "_content_frame") and self._content_frame:
                self._content_frame.configure(fg_color=window_bg)

            if self._current_page:
                self._update_sidebar_active(self._current_page)
            for pn, pg in self._pages.items():
                if hasattr(pg, "apply_theme"):
                    try:
                        pg.apply_theme()
                    except Exception as exc:
                        self._log_warning("_apply_theme",
                                          f"{pn}: {exc}")

            # Force update all widgets to ensure theme is applied
            self.update_idletasks()
        except Exception as exc:
            self._log_error("_apply_theme", str(exc))

    def _get_theme_color(self, token: str) -> str:
        """Return hex colour for *token*, with hardcoded fallbacks."""
        if self.ctx and self.ctx.theme_manager:
            return self.ctx.theme_manager.get_color(token)
        _fb = {
            "bg_primary": "#1A1A2E", "bg_secondary": "#16213E",
            "bg_card": "#0F3460", "text_primary": "#E4E4E4",
            "text_secondary": "#A0A0B0", "accent_primary": "#4A90D9",
            "accent_success": "#2ECC71", "accent_danger": "#E74C3C",
            "accent_warning": "#F1C40F", "border": "#2A2A4A",
        }
        return _fb.get(token, "#FFFFFF")

    # ======================================================================
    # Search
    # ======================================================================

    def _focus_search(self):
        if hasattr(self, "_search_entry"):
            self._search_entry.focus_set()
            self._search_entry.select_range(0, "end")

    def _on_search(self, _event=None):
        query = self._search_var.get().strip()
        if not query:
            return
        self._log_info("_on_search", f"Query: {query}")
        if self.PAGE_KNOWLEDGE in self._pages:
            self.navigate_to(self.PAGE_KNOWLEDGE)
            pg = self._pages[self.PAGE_KNOWLEDGE]
            if hasattr(pg, "perform_search"):
                pg.perform_search(query)

    # ======================================================================
    # Status bar periodic update
    # ======================================================================

    def _start_status_updates(self):
        self._tick_status_bar()

    def _tick_status_bar(self):
        try:
            now_str = datetime.now().strftime("%H:%M:%S")
            if hasattr(self, "_time_label"):
                self._time_label.configure(text=now_str)
            db_path = os.path.join("data_store", "studyforge.db")
            if os.path.exists(db_path):
                sz = os.path.getsize(db_path) / (1024 * 1024)
                if hasattr(self, "_db_status_label"):
                    self._db_status_label.configure(text=f"DB: {sz:.1f} MB")
        except Exception:
            pass
        self._status_update_job = self.after(
            STATUS_UPDATE_INTERVAL_MS, self._tick_status_bar)

    def _update_status(self, message: str):
        if hasattr(self, "_status_label"):
            try:
                self._status_label.configure(text=message)
            except Exception:
                pass

    # ======================================================================
    # Misc shortcut handlers
    # ======================================================================

    def _trigger_backup(self):
        self._log_info("_trigger_backup", "Manual backup via shortcut")
        if self.ctx and self.ctx.backup_manager:
            try:
                r = self.ctx.backup_manager.create_backup("manual_shortcut")
                if getattr(r, "success", False):
                    self.show_notification("Backup created", "success")
                else:
                    self.show_notification(
                        f"Backup failed: {getattr(r, 'error', '?')}",
                        "error")
            except Exception as exc:
                self.show_notification(f"Backup error: {exc}", "error")
        else:
            self.show_notification("Backup manager unavailable", "warning")

    def _toggle_fullscreen(self):
        try:
            fs = self.attributes("-fullscreen")
            self.attributes("-fullscreen", not fs)
        except Exception:
            pass

    def _on_escape(self):
        mode_pages = {self.PAGE_EXAM, self.PAGE_PRACTICE,
                      self.PAGE_FLASHCARD, self.PAGE_LEARNING}
        if self._current_page in mode_pages:
            pg = self._pages.get(self._current_page)
            if pg and hasattr(pg, "on_escape"):
                pg.on_escape()
            else:
                self.navigate_to(self.PAGE_DASHBOARD)
        elif self._current_page != self.PAGE_DASHBOARD:
            self.navigate_to(self.PAGE_DASHBOARD)

    # ======================================================================
    # Public page helpers
    # ======================================================================

    def refresh_current_page(self):
        """Call ``refresh()`` on the active page and show a toast."""
        self._log_debug("refresh_current_page", self._current_page)
        if self._current_page in self._pages:
            pg = self._pages[self._current_page]
            if hasattr(pg, "refresh"):
                try:
                    self._update_status("Refreshing…")
                    pg.refresh()
                    dn = self._DISPLAY_NAMES.get(self._current_page,
                                                 self._current_page)
                    self._update_status(f"Viewing: {dn}")
                    self.show_notification("Page refreshed", "success")
                except Exception as exc:
                    self._log_error("refresh_current_page", str(exc))
                    self.show_notification(f"Refresh failed: {exc}", "error")

    def get_current_page(self) -> str:
        """Return the name constant of the visible page."""
        return self._current_page

    def get_page(self, page_name: str) -> Optional[Any]:
        """Return the page-frame instance for *page_name*, or ``None``."""
        return self._pages.get(page_name)

    def update_page_data(self, page_name: str, data: dict):
        """Push arbitrary *data* into a page's ``set_data()`` method."""
        pg = self._pages.get(page_name)
        if pg and hasattr(pg, "set_data"):
            pg.set_data(data)

    def get_ctx(self) -> AppContext:
        """Return the application-wide dependency context."""
        return self.ctx

    def get_engine(self, name: str) -> Any:
        """
        Return the core engine instance for *name*.
        Proxies to AppContext.
        """
        mapping = {
            "db": self.ctx.db_manager,
            "import": self.ctx.import_engine,
            "knowledge": self.ctx.knowledge_manager,
            "learning": self.ctx.learning_engine,
            "book_reader": self.ctx.book_reader_engine,
            "flashcard": self.ctx.flashcard_engine,
            "practice": self.ctx.practice_engine,
            "exam": self.ctx.exam_engine,
            "ai_generator": self.ctx.ai_question_generator,
            "diagnostics": self.ctx.diagnostics,
            "debugger": self.ctx.debugger,
            "backup": self.ctx.backup_manager,
            "reset": self.ctx.reset_tool,
            "analyzer": self.ctx.analyzer,
            "questions": self.ctx.question_manager,
            "question_cache": self.ctx.question_cache,
            "summarizer": self.ctx.summarizer,
            "search": self.ctx.search_engine,
            "study_planner": self.ctx.study_planner,
        }
        return mapping.get(name)

    def get_manager(self, name: str) -> Any:
        """
        Return the domain manager instance for *name*.
        Proxies to AppContext.
        """
        mapping = {
            "knowledge": self.ctx.knowledge_manager,
            "questions": self.ctx.question_manager,
            "settings": self.ctx.settings_manager,
            "theme": self.ctx.theme_manager,
            "logger": self.ctx.logger,
            "db": self.ctx.db_manager,
            "backup": self.ctx.backup_manager,
            "schema": self.ctx.schema,
        }
        return mapping.get(name)

    # ======================================================================
    # Loading overlay
    # ======================================================================

    def show_loading(self, message: str = "Loading…"):
        """Cover the content area with a loading indicator."""
        self._loading_frame = ctk.CTkFrame(
            self._content_frame,
            fg_color=self._get_theme_color("bg_primary"))
        self._loading_frame.grid(row=0, column=0, sticky="nsew")
        self._loading_frame.lift()

        ctk.CTkLabel(self._loading_frame, text="⏳",
                     font=ctk.CTkFont(size=48)).pack(pady=(150, 10))
        ctk.CTkLabel(self._loading_frame, text=message,
                     font=ctk.CTkFont(size=16)).pack(pady=10)
        self.update_idletasks()

    def hide_loading(self):
        """Remove the loading overlay."""
        if self._loading_frame:
            try:
                self._loading_frame.grid_remove()
                self._loading_frame.destroy()
            except Exception:
                pass
            self._loading_frame = None

    # ======================================================================
    # Background task runner
    # ======================================================================

    def run_in_background(self, func: Callable,
                          callback: Callable = None,
                          loading_msg: str = "Processing…"):
        """
        Execute *func* on a daemon thread, showing a loading overlay.

        When *func* returns, *callback(result)* is scheduled on the main
        thread.  On exception the overlay is removed and an error toast
        is shown.

        Args:
            func:        Zero-argument callable.
            callback:    Receives the return value of *func*.
            loading_msg: Message shown on the overlay.
        """
        self.show_loading(loading_msg)

        def _worker():
            try:
                result = func()
                if callback:
                    self.after(0, lambda r=result: self._bg_done(r, callback))
                else:
                    self.after(0, self.hide_loading)
            except Exception as exc:
                self._log_error("run_in_background", str(exc),
                                {"traceback": traceback.format_exc()})
                self.after(0, lambda e=str(exc): self._bg_error(e))

        threading.Thread(target=_worker, daemon=True).start()

    def _bg_done(self, result, callback):
        self.hide_loading()
        try:
            callback(result)
        except Exception as exc:
            self._log_error("_bg_done", str(exc))
            self.show_notification(f"Operation error: {exc}", "error")

    def _bg_error(self, msg: str):
        self.hide_loading()
        self.show_notification(f"Error: {msg}", "error")

    # ======================================================================
    # Confirmation dialog
    # ======================================================================

    def confirm_dialog(self, title: str, message: str,
                       on_confirm: Callable = None,
                       on_cancel: Callable = None):
        """
        Modal yes / no dialog centred on this window.

        Args:
            title:      Window title.
            message:    Body text (auto-wrapped).
            on_confirm: Called when user clicks Confirm.
            on_cancel:  Called when user clicks Cancel or presses Escape.
        """
        dlg = ctk.CTkToplevel(self)
        dlg.title(title)
        dlg.geometry("420x200")
        dlg.resizable(False, False)
        dlg.transient(self)
        dlg.grab_set()

        # Centre
        dlg.update_idletasks()
        cx = self.winfo_x() + (self.winfo_width() - 420) // 2
        cy = self.winfo_y() + (self.winfo_height() - 200) // 2
        dlg.geometry(f"+{cx}+{cy}")

        ctk.CTkLabel(dlg, text=message, font=ctk.CTkFont(size=14),
                     wraplength=370).pack(pady=(30, 20), padx=25)

        bf = ctk.CTkFrame(dlg, fg_color="transparent")
        bf.pack(pady=15)

        def _yes():
            dlg.destroy()
            if on_confirm:
                on_confirm()

        def _no():
            dlg.destroy()
            if on_cancel:
                on_cancel()

        ctk.CTkButton(bf, text="Cancel", fg_color="gray", width=100,
                      command=_no).pack(side="left", padx=10)
        ctk.CTkButton(bf, text="Confirm",
                      fg_color=self._get_theme_color("accent_primary"),
                      width=100, command=_yes).pack(side="left", padx=10)
        dlg.bind("<Escape>", lambda e: _no())
        dlg.bind("<Return>", lambda e: _yes())

    # ======================================================================
    # First-run wizard launcher
    # ======================================================================

    def launch_wizard(self):
        """
        Open the first-run StartupWizardDialog (from M26).

        Called by main.py when ``system_initialized`` is ``false``.
        On completion the wizard writes settings and this method navigates
        to the dashboard.
        """
        self._log_info("launch_wizard", "Launching first-run wizard")
        try:
            from ui.gui_dialogs import StartupWizardDialog
            wizard = StartupWizardDialog(self, self.ctx)
            self.wait_window(wizard)
            self._log_info("launch_wizard", "Wizard completed")
            self.navigate_to(self.PAGE_DASHBOARD)
        except ImportError as exc:
            self._log_error("launch_wizard",
                            f"Could not import wizard: {exc}")
            self.show_notification(
                "Setup wizard unavailable – using defaults", "warning")
        except Exception as exc:
            self._log_error("launch_wizard", f"Wizard error: {exc}")
            self.show_notification(
                f"Wizard error: {exc}", "error")

    # ======================================================================
    # Lifecycle  (public)
    # ======================================================================

    def on_close(self):
        """
        Graceful shutdown sequence:

        1. Cancel the periodic status-bar timer.
        2. Notify the active page (``on_close``).
        3. Persist window dimensions to settings.
        4. Invoke the shutdown_callback supplied by main.py.
        5. Destroy the Tk root.
        """
        self._log_info("on_close", "Application window closing")

        try:
            # 1. Cancel timer
            if self._status_update_job:
                self.after_cancel(self._status_update_job)
                self._status_update_job = None

            # 2. Notify current page
            if self._current_page in self._pages:
                pg = self._pages[self._current_page]
                if hasattr(pg, "on_close"):
                    try:
                        pg.on_close()
                    except Exception as exc:
                        self._log_error("on_close",
                                        f"Page on_close: {exc}")

            # 3. Save window geometry
            if self.ctx and self.ctx.settings_manager:
                try:
                    geo = self.geometry()           # "WxH+X+Y"
                    if geo:
                        size = geo.split("+")[0]
                        w, h = size.split("x")
                        self.ctx.settings_manager.set_setting("window_width", w)
                        self.ctx.settings_manager.set_setting("window_height", h)
                except Exception:
                    pass

            # 4. Shutdown callback (backup, DB close, streak update…)
            if self._shutdown_callback:
                try:
                    self._shutdown_callback()
                except Exception as exc:
                    self._log_error("on_close",
                                    f"Shutdown callback: {exc}")

            self._log_info("on_close", "Cleanup completed")

        except Exception as exc:
            self._log_error("on_close", f"Close error: {exc}")

        finally:
            try:
                self.destroy()
            except Exception:
                pass

    def run(self):
        """
        Enter the Tk main-event loop.  Blocks until the window is closed
        (via on_close) or a KeyboardInterrupt is received.
        """
        self._log_info("run", "Entering main event loop")
        try:
            self.mainloop()
        except KeyboardInterrupt:
            self._log_info("run", "KeyboardInterrupt received")
            self.on_close()
        except Exception as exc:
            self._log_error("run", f"Main-loop exception: {exc}",
                            {"traceback": traceback.format_exc()})
            self.on_close()