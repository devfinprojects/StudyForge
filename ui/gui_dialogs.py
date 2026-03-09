"""
StudyForge - GUI Dialogs Module (M26)

Purpose: Modal dialog windows for user interactions including the first-run
         initialization wizard, import preview, question preview, exam/practice
         configuration, flashcard configuration, reset confirmation, book
         metadata editing, and export configuration.

Dependencies:
    - M25 (gui_components) - Reusable themed widgets
    - M28 (theme_manager)  - Theme colors
    - M03 (constants)      - Enums, fixed values, defaults

Layer: Presentation (Level 7)

Dialogs:
    StartupWizardDialog, ImportPreviewDialog, QuestionPreviewDialog,
    ExamConfigDialog, FlashcardConfigDialog, ResetConfirmDialog,
    BookMetadataDialog, ExportDialog
"""

import json
import traceback
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple
from dataclasses import dataclass, field

try:
    import customtkinter as ctk
except ImportError:
    ctk = None

from config import constants as C
from ui.gui_components import (
    ThemedButton, ThemedCard, ThemedInput, ThemedDropdown,
    ProgressBar, ConfirmDialog, FilePickerButton, SearchBar,
    _color, set_theme_manager
)

MODULE_NAME = "gui_dialogs"


# =============================================================================
# BASE DIALOG CLASS
# =============================================================================

class BaseDialog:
    """
    Base class for all StudyForge modal dialogs.
    Provides common window setup, centering, and result handling.
    """

    def __init__(self, parent, title: str = "Dialog",
                 width: int = 520, height: int = 480,
                 resizable: bool = False):
        """
        Args:
            parent: Parent window or frame
            title: Dialog window title
            width: Dialog width in pixels
            height: Dialog height in pixels
            resizable: Allow window resizing
        """
        self._parent = parent
        self._result = None
        self._cancelled = True

        self._dialog = ctk.CTkToplevel(parent)
        self._dialog.title(title)
        self._dialog.geometry(f"{width}x{height}")
        self._dialog.resizable(resizable, resizable)
        self._dialog.configure(fg_color=_color('bg_primary'))

        if not resizable:
            self._dialog.minsize(width, height)
            self._dialog.maxsize(width + 200, height + 200)

        # Modal behavior
        self._dialog.transient(parent)
        self._dialog.grab_set()

        # Center on parent
        self._center_on_parent(width, height)

        # Close handler
        self._dialog.protocol("WM_DELETE_WINDOW", self._on_cancel)

    def _center_on_parent(self, width: int, height: int) -> None:
        """Center dialog window on parent window."""
        try:
            self._dialog.update_idletasks()
            px = self._parent.winfo_rootx()
            py = self._parent.winfo_rooty()
            pw = self._parent.winfo_width()
            ph = self._parent.winfo_height()
            x = px + (pw - width) // 2
            y = py + (ph - height) // 2
            x = max(0, x)
            y = max(0, y)
            self._dialog.geometry(f"{width}x{height}+{x}+{y}")
        except Exception:
            pass

    def _on_confirm(self) -> None:
        """Handle confirm/submit action."""
        self._cancelled = False
        self._dialog.destroy()

    def _on_cancel(self) -> None:
        """Handle cancel/close action."""
        self._cancelled = True
        self._dialog.destroy()

    def wait(self) -> None:
        """Block until dialog is closed."""
        self._dialog.wait_window()

    @property
    def result(self) -> Any:
        """Get dialog result data."""
        return self._result

    @property
    def cancelled(self) -> bool:
        """Check if dialog was cancelled."""
        return self._cancelled


# =============================================================================
# STARTUP WIZARD DIALOG (7 Steps)
# =============================================================================

class StartupWizardDialog(BaseDialog):
    """
    First-run initialization wizard with 7 sequential steps.

    Steps:
        1. Welcome
        2. Display Preferences (theme, font size)
        3. AI Configuration (provider, model, API key)
        4. Study Preferences (timer, question count)
        5. Feature Toggles (all feature_* flags)
        6. Import Setup (chunk size, auto-tag)
        7. Summary & Confirm
    """

    TOTAL_STEPS = 7
    STEP_TITLES = [
        "Welcome to StudyForge",
        "Display Preferences",
        "AI Configuration",
        "Study Preferences",
        "Feature Toggles",
        "Import Setup",
        "Summary & Confirm",
    ]

    def __init__(self, parent, defaults: Dict = None):
        """
        Args:
            parent: Parent window
            defaults: Default settings dict from constants
        """
        super().__init__(parent, title="StudyForge Setup Wizard",
                         width=640, height=560, resizable=False)

        self._defaults = defaults or {}
        self._current_step = 0
        self._collected: Dict[str, Any] = {}
        self._step_frames: List[ctk.CTkFrame] = []
        self._feature_vars: Dict[str, ctk.BooleanVar] = {}

        self._build_layout()
        self._build_all_steps()
        self._show_step(0)
        self.wait()

    # -------------------------------------------------------------------------
    # LAYOUT
    # -------------------------------------------------------------------------

    def _build_layout(self) -> None:
        """Build the wizard shell: header, content area, navigation."""
        # Header
        self._header_frame = ctk.CTkFrame(
            self._dialog, fg_color=_color('bg_secondary'), height=70)
        self._header_frame.pack(fill="x")
        self._header_frame.pack_propagate(False)

        self._step_label = ctk.CTkLabel(
            self._header_frame, text="Step 1 of 7",
            font=ctk.CTkFont(size=12),
            text_color=_color('text_secondary'))
        self._step_label.pack(pady=(12, 0))

        self._title_label = ctk.CTkLabel(
            self._header_frame, text=self.STEP_TITLES[0],
            font=ctk.CTkFont(size=20, weight="bold"),
            text_color=_color('text_primary'))
        self._title_label.pack(pady=(2, 0))

        # Progress bar
        self._progress = ctk.CTkProgressBar(
            self._dialog, height=4,
            progress_color=_color('accent_primary'),
            fg_color=_color('bg_secondary'))
        self._progress.pack(fill="x")
        self._progress.set(1 / self.TOTAL_STEPS)

        # Content area (scrollable)
        self._content_frame = ctk.CTkScrollableFrame(
            self._dialog, fg_color="transparent")
        self._content_frame.pack(fill="both", expand=True, padx=24, pady=12)

        # Navigation footer
        nav_frame = ctk.CTkFrame(
            self._dialog, fg_color=_color('bg_secondary'), height=60)
        nav_frame.pack(fill="x", side="bottom")
        nav_frame.pack_propagate(False)

        self._cancel_btn = ThemedButton(
            nav_frame, text="Cancel", variant="ghost",
            command=self._on_cancel, width=100)
        self._cancel_btn.pack(side="left", padx=16, pady=12)

        self._next_btn = ThemedButton(
            nav_frame, text="Next →", variant="primary",
            command=self._on_next, width=120)
        self._next_btn.pack(side="right", padx=16, pady=12)

        self._back_btn = ThemedButton(
            nav_frame, text="← Back", variant="secondary",
            command=self._on_back, width=100)
        self._back_btn.pack(side="right", padx=(0, 8), pady=12)

    def _build_all_steps(self) -> None:
        """Pre-build all step frames."""
        builders = [
            self._build_step_welcome,
            self._build_step_display,
            self._build_step_ai,
            self._build_step_study,
            self._build_step_features,
            self._build_step_import,
            self._build_step_summary,
        ]
        for builder in builders:
            frame = ctk.CTkFrame(self._content_frame, fg_color="transparent")
            builder(frame)
            self._step_frames.append(frame)

    # -------------------------------------------------------------------------
    # STEP BUILDERS
    # -------------------------------------------------------------------------

    def _build_step_welcome(self, frame: ctk.CTkFrame) -> None:
        """Step 1: Welcome screen."""
        ctk.CTkLabel(
            frame, text="📚",
            font=ctk.CTkFont(size=48)).pack(pady=(20, 8))

        ctk.CTkLabel(
            frame, text="Welcome to StudyForge!",
            font=ctk.CTkFont(size=22, weight="bold"),
            text_color=_color('text_primary')).pack(pady=(0, 12))

        desc = (
            "StudyForge is your personal study companion. "
            "Import any document, organize knowledge, generate questions, "
            "and master your subjects with intelligent study modes.\n\n"
            "This wizard will help you configure your preferences. "
            "You can change any setting later from the Settings page."
        )
        ctk.CTkLabel(
            frame, text=desc, font=ctk.CTkFont(size=14),
            text_color=_color('text_secondary'),
            wraplength=540, justify="center").pack(pady=(0, 20))

        features = [
            "📄 Import PDF, XLSX, CSV, TXT, MD, JSON",
            "🧠 AI-powered question generation",
            "📝 5 study modes: Learn, Read, Flash, Practice, Exam",
            "📊 Intelligent analytics & weak area detection",
            "🔒 100% local — your data stays on your computer",
        ]
        for feat in features:
            ctk.CTkLabel(
                frame, text=feat, font=ctk.CTkFont(size=13),
                text_color=_color('text_primary'),
                anchor="w").pack(fill="x", padx=40, pady=2)

    def _build_step_display(self, frame: ctk.CTkFrame) -> None:
        """Step 2: Display preferences."""
        ctk.CTkLabel(
            frame, text="Choose your visual preferences",
            font=ctk.CTkFont(size=14),
            text_color=_color('text_secondary')).pack(pady=(8, 16))

        # Theme selection
        theme_card = ThemedCard(frame, title="Theme Mode")
        theme_card.pack(fill="x", pady=(0, 12))

        self._theme_var = ctk.StringVar(value="dark")
        for value, label, icon in [("dark", "Dark Mode", "🌙"),
                                    ("light", "Light Mode", "☀️")]:
            rb = ctk.CTkRadioButton(
                theme_card.content, text=f"  {icon}  {label}",
                variable=self._theme_var, value=value,
                font=ctk.CTkFont(size=14),
                text_color=_color('text_primary'),
                fg_color=_color('accent_primary'),
                border_color=_color('input_border'))
            rb.pack(fill="x", pady=4, padx=8)

        # Font size
        font_card = ThemedCard(frame, title="Font Size")
        font_card.pack(fill="x", pady=(0, 12))

        self._font_input = ThemedInput(
            font_card.content, label="Base font size (pixels)",
            input_type="number", placeholder="14",
            min_val=10, max_val=24, required=True)
        self._font_input.set("14")
        self._font_input.pack(fill="x", pady=4)

    def _build_step_ai(self, frame: ctk.CTkFrame) -> None:
        """Step 3: AI configuration."""
        ctk.CTkLabel(
            frame, text="Configure AI for question generation (optional)",
            font=ctk.CTkFont(size=14),
            text_color=_color('text_secondary')).pack(pady=(8, 16))

        ai_card = ThemedCard(frame, title="AI Provider")
        ai_card.pack(fill="x", pady=(0, 12))

        self._ai_provider_var = ctk.StringVar(value="off")
        providers = [
            ("off", "Off — Use rule-based NLP only"),
            ("local", "Local — Ollama (runs on your machine)"),
            ("openai", "OpenAI — GPT models (requires API key)"),
            ("claude", "Claude — Anthropic (requires API key)"),
            ("gemini", "Gemini — Google AI (requires API key)"),
        ]
        for val, label in providers:
            rb = ctk.CTkRadioButton(
                ai_card.content, text=f"  {label}",
                variable=self._ai_provider_var, value=val,
                font=ctk.CTkFont(size=13),
                text_color=_color('text_primary'),
                fg_color=_color('accent_primary'),
                border_color=_color('input_border'),
                command=self._on_ai_provider_change)
            rb.pack(fill="x", pady=3, padx=8)

        # Model and API key (shown conditionally)
        self._ai_detail_frame = ctk.CTkFrame(frame, fg_color="transparent")
        self._ai_detail_frame.pack(fill="x", pady=(0, 8))

        model_card = ThemedCard(self._ai_detail_frame, title="Model & API Key")
        model_card.pack(fill="x")

        self._ai_model_input = ThemedInput(
            model_card.content, label="Model name",
            placeholder="e.g., llama3, gpt-4, claude-3-sonnet")
        self._ai_model_input.pack(fill="x", pady=4)

        self._ai_key_input = ThemedInput(
            model_card.content, label="API Key (encrypted at rest)",
            placeholder="sk-...", input_type="password")
        self._ai_key_input.pack(fill="x", pady=4)

        # Quality selector
        self._ai_quality_dropdown = ThemedDropdown(
            model_card.content, label="Generation Quality",
            values=["fast", "balanced", "thorough"],
            default="balanced")
        self._ai_quality_dropdown.pack(fill="x", pady=4)

        # Initially hide details
        self._ai_detail_frame.pack_forget()

    def _on_ai_provider_change(self) -> None:
        """Show/hide AI detail fields based on provider selection."""
        provider = self._ai_provider_var.get()
        if provider == "off":
            self._ai_detail_frame.pack_forget()
        else:
            self._ai_detail_frame.pack(fill="x", pady=(0, 8))

    def _build_step_study(self, frame: ctk.CTkFrame) -> None:
        """Step 4: Study preferences."""
        ctk.CTkLabel(
            frame, text="Set your default study session preferences",
            font=ctk.CTkFont(size=14),
            text_color=_color('text_secondary')).pack(pady=(8, 16))

        timer_card = ThemedCard(frame, title="Default Timer")
        timer_card.pack(fill="x", pady=(0, 12))

        self._timer_input = ThemedInput(
            timer_card.content, label="Seconds per question",
            input_type="number", placeholder="60",
            min_val=10, max_val=600, required=True)
        self._timer_input.set("60")
        self._timer_input.pack(fill="x", pady=4)

        count_card = ThemedCard(frame, title="Default Question Count")
        count_card.pack(fill="x", pady=(0, 12))

        self._qcount_input = ThemedInput(
            count_card.content, label="Questions per session",
            input_type="number", placeholder="20",
            min_val=1, max_val=200, required=True)
        self._qcount_input.set("20")
        self._qcount_input.pack(fill="x", pady=4)

        exam_card = ThemedCard(frame, title="Exam Mode")
        exam_card.pack(fill="x", pady=(0, 12))

        self._strict_var = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            exam_card.content, text="  Strict mode (no going back)",
            variable=self._strict_var,
            font=ctk.CTkFont(size=13),
            text_color=_color('text_primary'),
            fg_color=_color('accent_primary'),
            border_color=_color('input_border')).pack(
            fill="x", pady=4, padx=8)

        self._hints_var = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            exam_card.content, text="  Show hints in practice mode",
            variable=self._hints_var,
            font=ctk.CTkFont(size=13),
            text_color=_color('text_primary'),
            fg_color=_color('accent_primary'),
            border_color=_color('input_border')).pack(
            fill="x", pady=4, padx=8)

    def _build_step_features(self, frame: ctk.CTkFrame) -> None:
        """Step 5: Feature toggles (I1-I30)."""
        ctk.CTkLabel(
            frame, text="Enable or disable intelligent features",
            font=ctk.CTkFont(size=14),
            text_color=_color('text_secondary')).pack(pady=(8, 12))

        feature_defs = [
            ("feature_auto_qgen", "Auto Question Generation (NLP)", True),
            ("feature_summarization", "Content Summarization", True),
            ("feature_weak_area", "Weak Area Predictor", True),
            ("feature_spaced_rep", "Spaced Repetition (Leitner)", True),
            ("feature_adaptive_diff", "Adaptive Difficulty", True),
            ("feature_heatmap", "Knowledge Gap Heatmap", True),
            ("feature_smart_flashcard", "Smart Flashcard Ordering", True),
            ("feature_auto_tag", "Auto-Tagging on Import", True),
            ("feature_read_time_est", "Reading Time Estimator", True),
            ("feature_confidence", "Confidence Scoring", True),
            ("feature_cross_link", "Cross-Topic Linking", True),
            ("feature_forgetting_curve", "Forgetting Curve Alerts", True),
            ("feature_session_recommend", "Session Recommender", True),
            ("feature_distractor_gen", "Distractor Generation", True),
            ("feature_annotation_memory", "PDF Annotation Memory", True),
            ("feature_ai_qgen", "AI Question Generation", False),
            ("feature_concept_extract", "Concept Extractor", True),
            ("feature_explanation_gen", "AI Explanation Generator", False),
            ("feature_multi_book_xref", "Multi-Book Cross-Reference", True),
            ("feature_prereq_map", "Prerequisite Mapper", True),
            ("feature_mistake_pattern", "Mistake Pattern Analyzer", True),
            ("feature_active_recall", "Active Recall Scheduler", True),
            ("feature_study_notes", "AI Study Notes", False),
            ("feature_diff_predictor", "Difficulty Predictor", True),
            ("feature_learn_velocity", "Learning Velocity Tracker", True),
        ]

        card = ThemedCard(frame, title="Intelligent Features")
        card.pack(fill="x")

        # Select all / deselect all
        btn_row = ctk.CTkFrame(card.content, fg_color="transparent")
        btn_row.pack(fill="x", pady=(0, 8))
        ThemedButton(btn_row, text="Select All", variant="ghost",
                     width=90, height=28,
                     command=lambda: self._toggle_all_features(True)).pack(
            side="left", padx=4)
        ThemedButton(btn_row, text="Deselect All", variant="ghost",
                     width=100, height=28,
                     command=lambda: self._toggle_all_features(False)).pack(
            side="left", padx=4)

        for key, label, default in feature_defs:
            var = ctk.BooleanVar(value=default)
            self._feature_vars[key] = var
            ctk.CTkCheckBox(
                card.content, text=f"  {label}",
                variable=var, font=ctk.CTkFont(size=12),
                text_color=_color('text_primary'),
                fg_color=_color('accent_primary'),
                border_color=_color('input_border')).pack(
                fill="x", pady=2, padx=8)

    def _toggle_all_features(self, state: bool) -> None:
        """Set all feature toggles to state."""
        for var in self._feature_vars.values():
            var.set(state)

    def _build_step_import(self, frame: ctk.CTkFrame) -> None:
        """Step 6: Import configuration."""
        ctk.CTkLabel(
            frame, text="Configure how files are imported",
            font=ctk.CTkFont(size=14),
            text_color=_color('text_secondary')).pack(pady=(8, 16))

        chunk_card = ThemedCard(frame, title="PDF Processing")
        chunk_card.pack(fill="x", pady=(0, 12))

        self._chunk_input = ThemedInput(
            chunk_card.content, label="Pages per processing chunk",
            input_type="number", placeholder="50",
            min_val=5, max_val=200, required=True)
        self._chunk_input.set("50")
        self._chunk_input.pack(fill="x", pady=4)

        tag_card = ThemedCard(frame, title="Auto-Detection")
        tag_card.pack(fill="x", pady=(0, 12))

        self._auto_tag_var = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            tag_card.content,
            text="  Auto-detect topics/subtopics from headings",
            variable=self._auto_tag_var,
            font=ctk.CTkFont(size=13),
            text_color=_color('text_primary'),
            fg_color=_color('accent_primary'),
            border_color=_color('input_border')).pack(
            fill="x", pady=4, padx=8)

        self._cache_var = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            tag_card.content,
            text="  Cache imported files locally",
            variable=self._cache_var,
            font=ctk.CTkFont(size=13),
            text_color=_color('text_primary'),
            fg_color=_color('accent_primary'),
            border_color=_color('input_border')).pack(
            fill="x", pady=4, padx=8)

        self._auto_gen_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            tag_card.content,
            text="  Auto-generate questions on import (AI)",
            variable=self._auto_gen_var,
            font=ctk.CTkFont(size=13),
            text_color=_color('text_primary'),
            fg_color=_color('accent_primary'),
            border_color=_color('input_border')).pack(
            fill="x", pady=4, padx=8)

    def _build_step_summary(self, frame: ctk.CTkFrame) -> None:
        """Step 7: Summary of all collected settings."""
        ctk.CTkLabel(
            frame, text="Review your settings before initializing",
            font=ctk.CTkFont(size=14),
            text_color=_color('text_secondary')).pack(pady=(8, 16))

        self._summary_card = ThemedCard(frame, title="Configuration Summary")
        self._summary_card.pack(fill="x")

        self._summary_text = ctk.CTkTextbox(
            self._summary_card.content,
            height=280, width=520,
            fg_color=_color('code_bg'),
            text_color=_color('text_primary'),
            font=ctk.CTkFont(family="Courier", size=12),
            state="disabled")
        self._summary_text.pack(fill="both", expand=True, pady=4)

    # -------------------------------------------------------------------------
    # NAVIGATION
    # -------------------------------------------------------------------------

    def _show_step(self, step: int) -> None:
        """Display the specified step, hide others."""
        for f in self._step_frames:
            f.pack_forget()

        self._step_frames[step].pack(fill="both", expand=True)

        self._current_step = step
        self._step_label.configure(
            text=f"Step {step + 1} of {self.TOTAL_STEPS}")
        self._title_label.configure(text=self.STEP_TITLES[step])
        self._progress.set((step + 1) / self.TOTAL_STEPS)

        # Button visibility
        self._back_btn.configure(
            state="normal" if step > 0 else "disabled")

        if step == self.TOTAL_STEPS - 1:
            self._next_btn.configure(text="✓ Initialize")
            self._populate_summary()
        else:
            self._next_btn.configure(text="Next →")

    def _on_next(self) -> None:
        """Advance to next step after validation."""
        if not self._validate_current_step():
            return

        self._collect_current_step()

        if self._current_step >= self.TOTAL_STEPS - 1:
            self._finalize()
            return

        self._show_step(self._current_step + 1)

    def _on_back(self) -> None:
        """Go back to previous step."""
        if self._current_step > 0:
            self._show_step(self._current_step - 1)

    # -------------------------------------------------------------------------
    # VALIDATION
    # -------------------------------------------------------------------------

    def _validate_current_step(self) -> bool:
        """Validate the current step's inputs."""
        step = self._current_step

        if step == 1:  # Display
            return self._font_input.validate()

        if step == 2:  # AI
            provider = self._ai_provider_var.get()
            if provider not in ("off", "local", "openai", "claude", "gemini"):
                return False
            if provider not in ("off",):
                model = self._ai_model_input.get()
                if not model:
                    self._ai_model_input.show_error("Model name required")
                    return False
            if provider in ("openai", "claude", "gemini"):
                key = self._ai_key_input.get()
                if not key:
                    self._ai_key_input.show_error("API key required")
                    return False
            return True

        if step == 3:  # Study
            return self._timer_input.validate() and self._qcount_input.validate()

        if step == 5:  # Import
            return self._chunk_input.validate()

        return True

    # -------------------------------------------------------------------------
    # COLLECTION
    # -------------------------------------------------------------------------

    def _collect_current_step(self) -> None:
        """Collect data from the current step into _collected."""
        step = self._current_step

        if step == 1:
            self._collected['theme_mode'] = self._theme_var.get()
            self._collected['font_size'] = self._font_input.get_typed() or 14

        elif step == 2:
            self._collected['ai_provider'] = self._ai_provider_var.get()
            self._collected['ai_model'] = self._ai_model_input.get()
            self._collected['ai_api_key'] = self._ai_key_input.get()
            self._collected['ai_quality'] = self._ai_quality_dropdown.get()

        elif step == 3:
            self._collected['default_timer_sec'] = (
                self._timer_input.get_typed() or 60)
            self._collected['default_question_count'] = (
                self._qcount_input.get_typed() or 20)
            self._collected['exam_strict_mode'] = self._strict_var.get()
            self._collected['practice_show_hints'] = self._hints_var.get()

        elif step == 4:
            for key, var in self._feature_vars.items():
                self._collected[key] = var.get()

        elif step == 5:
            self._collected['import_chunk_size'] = (
                self._chunk_input.get_typed() or 50)
            self._collected['import_auto_tag'] = self._auto_tag_var.get()
            self._collected['import_cache_files'] = self._cache_var.get()
            self._collected['ai_auto_generate_on_import'] = (
                self._auto_gen_var.get())

    def _populate_summary(self) -> None:
        """Fill summary text with all collected settings."""
        self._collect_current_step()  # Collect any unsaved step

        lines = ["═══ StudyForge Configuration Summary ═══\n"]

        lines.append(f"Theme:              {self._collected.get('theme_mode', 'dark')}")
        lines.append(f"Font Size:          {self._collected.get('font_size', 14)}px")
        lines.append("")

        provider = self._collected.get('ai_provider', 'off')
        lines.append(f"AI Provider:        {provider}")
        if provider != 'off':
            lines.append(f"AI Model:           {self._collected.get('ai_model', '')}")
            lines.append(f"AI Quality:         {self._collected.get('ai_quality', 'balanced')}")
            has_key = bool(self._collected.get('ai_api_key', ''))
            lines.append(f"API Key:            {'••••••••' if has_key else 'Not set'}")
        lines.append("")

        lines.append(f"Timer/Question:     {self._collected.get('default_timer_sec', 60)}s")
        lines.append(f"Questions/Session:  {self._collected.get('default_question_count', 20)}")
        lines.append(f"Strict Exam Mode:   {self._collected.get('exam_strict_mode', True)}")
        lines.append(f"Practice Hints:     {self._collected.get('practice_show_hints', True)}")
        lines.append("")

        enabled_count = sum(
            1 for k, v in self._collected.items()
            if k.startswith('feature_') and v)
        total_features = sum(
            1 for k in self._collected if k.startswith('feature_'))
        lines.append(f"Features Enabled:   {enabled_count}/{total_features}")
        lines.append("")

        lines.append(f"Import Chunk Size:  {self._collected.get('import_chunk_size', 50)} pages")
        lines.append(f"Auto-Tag Import:    {self._collected.get('import_auto_tag', True)}")
        lines.append(f"Cache Imports:      {self._collected.get('import_cache_files', True)}")
        lines.append(f"Auto-Gen on Import: {self._collected.get('ai_auto_generate_on_import', False)}")

        self._summary_text.configure(state="normal")
        self._summary_text.delete("1.0", "end")
        self._summary_text.insert("1.0", "\n".join(lines))
        self._summary_text.configure(state="disabled")

    def _finalize(self) -> None:
        """Complete the wizard and return collected data."""
        self._result = self._collected.copy()
        self._result['system_initialized'] = True
        self._result['first_run_date'] = datetime.now().isoformat()
        self._cancelled = False
        self._dialog.destroy()


# =============================================================================
# IMPORT PREVIEW DIALOG
# =============================================================================

class ImportPreviewDialog(BaseDialog):
    """
    Preview extracted content blocks before committing import.
    Allows topic/subtopic reassignment and block editing/removal.
    """

    def __init__(self, parent, content_blocks: List[Dict],
                 detected_topics: List[Dict] = None,
                 file_name: str = "", available_topics: List[Dict] = None):
        super().__init__(parent, title=f"Import Preview — {file_name}",
                         width=720, height=580, resizable=True)

        self._blocks = list(content_blocks)
        self._detected = detected_topics or []
        self._available_topics = available_topics or []
        self._approved_blocks: List[Dict] = []

        self._build_ui()
        self.wait()

    def _build_ui(self) -> None:
        # Stats bar
        stats = ctk.CTkFrame(self._dialog, fg_color=_color('bg_secondary'),
                              height=40)
        stats.pack(fill="x")
        stats.pack_propagate(False)
        self._stats_label = ctk.CTkLabel(
            stats, text=f"📄 {len(self._blocks)} content blocks extracted",
            font=ctk.CTkFont(size=13),
            text_color=_color('text_primary'))
        self._stats_label.pack(side="left", padx=16, pady=8)

        # Topic assignment
        assign_frame = ctk.CTkFrame(self._dialog, fg_color="transparent")
        assign_frame.pack(fill="x", padx=16, pady=(12, 4))

        topic_names = [t.get('name', '') for t in self._available_topics]
        topic_names = topic_names if topic_names else ["General"]
        self._topic_dropdown = ThemedDropdown(
            assign_frame, label="Assign to Topic:",
            values=topic_names, default=topic_names[0], width=250)
        self._topic_dropdown.pack(side="left", padx=(0, 16))

        self._new_topic_input = ThemedInput(
            assign_frame, label="Or create new topic:",
            placeholder="New topic name", width=220)
        self._new_topic_input.pack(side="left")

        # Content list (scrollable)
        list_frame = ctk.CTkScrollableFrame(
            self._dialog, fg_color="transparent")
        list_frame.pack(fill="both", expand=True, padx=16, pady=8)

        self._block_vars: List[ctk.BooleanVar] = []
        for i, block in enumerate(self._blocks):
            var = ctk.BooleanVar(value=True)
            self._block_vars.append(var)

            row = ctk.CTkFrame(list_frame, fg_color=_color('bg_card'),
                                corner_radius=6)
            row.pack(fill="x", pady=3)

            ctk.CTkCheckBox(
                row, text="", variable=var, width=24,
                fg_color=_color('accent_primary'),
                border_color=_color('input_border')).pack(
                side="left", padx=(8, 4), pady=6)

            page = block.get('page_number', '')
            page_str = f"[p.{page}] " if page else ""
            preview = block.get('content_text', '')[:120].replace('\n', ' ')
            ctk.CTkLabel(
                row, text=f"{page_str}{preview}",
                font=ctk.CTkFont(size=12),
                text_color=_color('text_primary'),
                anchor="w", wraplength=550).pack(
                side="left", fill="x", expand=True, padx=4, pady=6)

        # Buttons
        btn_frame = ctk.CTkFrame(self._dialog, fg_color=_color('bg_secondary'),
                                  height=56)
        btn_frame.pack(fill="x", side="bottom")
        btn_frame.pack_propagate(False)

        ThemedButton(btn_frame, text="Cancel", variant="ghost",
                     command=self._on_cancel, width=100).pack(
            side="left", padx=16, pady=10)

        self._select_label = ctk.CTkLabel(
            btn_frame, text=f"{len(self._blocks)} selected",
            font=ctk.CTkFont(size=12),
            text_color=_color('text_secondary'))
        self._select_label.pack(side="left", padx=8, pady=10)

        ThemedButton(btn_frame, text="✓ Import Selected", variant="success",
                     command=self._on_import, width=150).pack(
            side="right", padx=16, pady=10)

    def _on_import(self) -> None:
        self._approved_blocks = []
        for i, var in enumerate(self._block_vars):
            if var.get() and i < len(self._blocks):
                block = self._blocks[i].copy()
                new_topic = self._new_topic_input.get()
                if new_topic:
                    block['_assign_topic'] = new_topic
                else:
                    block['_assign_topic'] = self._topic_dropdown.get()
                self._approved_blocks.append(block)

        self._result = {
            'blocks': self._approved_blocks,
            'topic': (self._new_topic_input.get()
                      or self._topic_dropdown.get()),
            'total_selected': len(self._approved_blocks),
            'total_available': len(self._blocks),
        }
        self._on_confirm()


# =============================================================================
# QUESTION PREVIEW DIALOG
# =============================================================================

class QuestionPreviewDialog(BaseDialog):
    """
    Preview AI-generated questions before adding to question bank.
    Allows approve/reject per question and editing.
    """

    def __init__(self, parent, questions: List[Dict],
                 source_info: str = ""):
        super().__init__(parent,
                         title=f"Generated Questions — {source_info}",
                         width=700, height=560, resizable=True)

        self._questions = questions
        self._approved: List[Dict] = []

        self._build_ui()
        self.wait()

    def _build_ui(self) -> None:
        stats_bar = ctk.CTkFrame(self._dialog,
                                  fg_color=_color('bg_secondary'), height=40)
        stats_bar.pack(fill="x")
        stats_bar.pack_propagate(False)
        ctk.CTkLabel(
            stats_bar,
            text=f"🧠 {len(self._questions)} questions generated",
            font=ctk.CTkFont(size=13),
            text_color=_color('text_primary')).pack(
            side="left", padx=16, pady=8)

        list_frame = ctk.CTkScrollableFrame(
            self._dialog, fg_color="transparent")
        list_frame.pack(fill="both", expand=True, padx=16, pady=8)

        self._q_vars: List[ctk.BooleanVar] = []
        for i, q in enumerate(self._questions):
            var = ctk.BooleanVar(value=True)
            self._q_vars.append(var)

            card = ctk.CTkFrame(list_frame, fg_color=_color('bg_card'),
                                 corner_radius=8, border_width=1,
                                 border_color=_color('border'))
            card.pack(fill="x", pady=4)

            header = ctk.CTkFrame(card, fg_color="transparent")
            header.pack(fill="x", padx=10, pady=(8, 2))

            ctk.CTkCheckBox(
                header, text="", variable=var, width=24,
                fg_color=_color('accent_success'),
                border_color=_color('input_border')).pack(
                side="left", padx=(0, 8))

            q_type = q.get('question_type', 'mcq').upper()
            diff = q.get('difficulty', 'medium')
            ctk.CTkLabel(
                header, text=f"[{q_type}] [{diff}]",
                font=ctk.CTkFont(size=11),
                text_color=_color('text_secondary')).pack(side="left")

            page = q.get('source_page', '')
            if page:
                ctk.CTkLabel(
                    header, text=f"Page {page}",
                    font=ctk.CTkFont(size=11),
                    text_color=_color('text_secondary')).pack(
                    side="right")

            q_text = q.get('question_text', '')[:200]
            ctk.CTkLabel(
                card, text=q_text,
                font=ctk.CTkFont(size=13),
                text_color=_color('text_primary'),
                anchor="w", wraplength=600, justify="left").pack(
                fill="x", padx=14, pady=(2, 4))

            answer = q.get('correct_answer', '')
            ctk.CTkLabel(
                card, text=f"Answer: {answer}",
                font=ctk.CTkFont(size=12),
                text_color=_color('accent_success'),
                anchor="w").pack(fill="x", padx=14, pady=(0, 8))

        # Footer
        btn_frame = ctk.CTkFrame(self._dialog,
                                  fg_color=_color('bg_secondary'), height=56)
        btn_frame.pack(fill="x", side="bottom")
        btn_frame.pack_propagate(False)

        ThemedButton(btn_frame, text="Cancel", variant="ghost",
                     command=self._on_cancel, width=100).pack(
            side="left", padx=16, pady=10)

        ThemedButton(btn_frame, text="Select All", variant="secondary",
                     command=lambda: self._set_all(True),
                     width=100).pack(side="left", padx=4, pady=10)
        ThemedButton(btn_frame, text="Deselect All", variant="secondary",
                     command=lambda: self._set_all(False),
                     width=110).pack(side="left", padx=4, pady=10)

        ThemedButton(btn_frame, text="✓ Import Approved",
                     variant="success",
                     command=self._on_import, width=160).pack(
            side="right", padx=16, pady=10)

    def _set_all(self, state: bool) -> None:
        for v in self._q_vars:
            v.set(state)

    def _on_import(self) -> None:
        self._approved = [
            self._questions[i]
            for i, v in enumerate(self._q_vars)
            if v.get() and i < len(self._questions)
        ]
        self._result = {
            'approved': self._approved,
            'approved_count': len(self._approved),
            'rejected_count': len(self._questions) - len(self._approved),
            'total': len(self._questions),
        }
        self._on_confirm()


# =============================================================================
# EXAM/PRACTICE CONFIG DIALOG
# =============================================================================

class ExamConfigDialog(BaseDialog):
    """
    Pre-start configuration for Exam and Practice modes.
    Collects: topics, subtopics, question count, timer, difficulty, types.
    """

    def __init__(self, parent, mode: str = "exam",
                 topics: List[Dict] = None,
                 subtopics: List[Dict] = None,
                 available_count: int = 0,
                 defaults: Dict = None):
        """
        Args:
            mode: 'exam' or 'practice'
            topics: List of topic dicts {id, name}
            subtopics: List of subtopic dicts {id, name, topic_id}
            available_count: Total available questions
            defaults: Default settings
        """
        title = "Exam Configuration" if mode == "exam" else "Practice Configuration"
        super().__init__(parent, title=title, width=560, height=600,
                         resizable=False)

        self._mode = mode
        self._topics = topics or []
        self._subtopics = subtopics or []
        self._available = available_count
        self._defaults = defaults or {}
        self._topic_vars: Dict[int, ctk.BooleanVar] = {}
        self._type_vars: Dict[str, ctk.BooleanVar] = {}

        self._build_ui()
        self.wait()

    def _build_ui(self) -> None:
        content = ctk.CTkScrollableFrame(
            self._dialog, fg_color="transparent")
        content.pack(fill="both", expand=True, padx=20, pady=12)

        icon = "📝" if self._mode == "exam" else "🎯"
        ctk.CTkLabel(
            content, text=f"{icon} Configure your session",
            font=ctk.CTkFont(size=15),
            text_color=_color('text_secondary')).pack(pady=(0, 12))

        # Topic selection
        topic_card = ThemedCard(content, title="Select Topics")
        topic_card.pack(fill="x", pady=(0, 10))

        self._all_topics_var = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            topic_card.content, text="  All Topics",
            variable=self._all_topics_var,
            font=ctk.CTkFont(size=13),
            text_color=_color('text_primary'),
            fg_color=_color('accent_primary'),
            border_color=_color('input_border'),
            command=self._toggle_all_topics).pack(
            fill="x", pady=4, padx=8)

        self._topic_frame = ctk.CTkFrame(
            topic_card.content, fg_color="transparent")
        self._topic_frame.pack(fill="x", padx=16)

        for topic in self._topics:
            var = ctk.BooleanVar(value=True)
            self._topic_vars[topic.get('id', 0)] = var
            ctk.CTkCheckBox(
                self._topic_frame, text=f"  {topic.get('name', '')}",
                variable=var, font=ctk.CTkFont(size=12),
                text_color=_color('text_primary'),
                fg_color=_color('accent_primary'),
                border_color=_color('input_border')).pack(
                fill="x", pady=2, padx=4)

        # Question count
        count_card = ThemedCard(content, title="Questions")
        count_card.pack(fill="x", pady=(0, 10))

        default_count = self._defaults.get('default_question_count', 20)
        self._count_input = ThemedInput(
            count_card.content, label=f"Number of questions (available: {self._available})",
            input_type="number", placeholder=str(default_count),
            min_val=1, max_val=max(self._available, 1), required=True)
        self._count_input.set(str(min(default_count, max(self._available, 1))))
        self._count_input.pack(fill="x", pady=4)

        # Timer
        timer_card = ThemedCard(content, title="Timer")
        timer_card.pack(fill="x", pady=(0, 10))

        default_timer = self._defaults.get('default_timer_sec', 60)
        self._timer_input = ThemedInput(
            timer_card.content,
            label="Seconds per question (0 = no timer)",
            input_type="number", placeholder=str(default_timer),
            min_val=0, max_val=3600, required=True)
        self._timer_input.set(str(default_timer))
        self._timer_input.pack(fill="x", pady=4)

        if self._mode == "exam":
            self._total_timer_input = ThemedInput(
                timer_card.content,
                label="OR total exam time in seconds (0 = use per-question)",
                input_type="number", placeholder="0",
                min_val=0, max_val=36000)
            self._total_timer_input.set("0")
            self._total_timer_input.pack(fill="x", pady=4)

        # Difficulty
        diff_card = ThemedCard(content, title="Difficulty Filter")
        diff_card.pack(fill="x", pady=(0, 10))

        self._difficulty_dropdown = ThemedDropdown(
            diff_card.content, label="",
            values=["All", "Easy", "Medium", "Hard"],
            default="All", width=200)
        self._difficulty_dropdown.pack(anchor="w", pady=4)

        # Question types
        type_card = ThemedCard(content, title="Question Types")
        type_card.pack(fill="x", pady=(0, 10))

        q_types = [
            ("mcq", "Multiple Choice"),
            ("true_false", "True / False"),
            ("fill_blank", "Fill in the Blank"),
            ("short_answer", "Short Answer"),
            ("match", "Match the Following"),
        ]
        for code, label in q_types:
            var = ctk.BooleanVar(value=True)
            self._type_vars[code] = var
            ctk.CTkCheckBox(
                type_card.content, text=f"  {label}",
                variable=var, font=ctk.CTkFont(size=12),
                text_color=_color('text_primary'),
                fg_color=_color('accent_primary'),
                border_color=_color('input_border')).pack(
                fill="x", pady=2, padx=8)

        # Exam-specific: strict mode
        if self._mode == "exam":
            strict_card = ThemedCard(content, title="Exam Options")
            strict_card.pack(fill="x", pady=(0, 10))

            default_strict = self._defaults.get('exam_strict_mode', True)
            self._strict_var = ctk.BooleanVar(value=default_strict)
            ctk.CTkCheckBox(
                strict_card.content,
                text="  Strict mode (no going back, no answer changes)",
                variable=self._strict_var,
                font=ctk.CTkFont(size=13),
                text_color=_color('text_primary'),
                fg_color=_color('accent_primary'),
                border_color=_color('input_border')).pack(
                fill="x", pady=4, padx=8)

        # Footer buttons
        btn_frame = ctk.CTkFrame(self._dialog,
                                  fg_color=_color('bg_secondary'), height=56)
        btn_frame.pack(fill="x", side="bottom")
        btn_frame.pack_propagate(False)

        ThemedButton(btn_frame, text="Cancel", variant="ghost",
                     command=self._on_cancel, width=100).pack(
            side="left", padx=16, pady=10)

        start_text = "🚀 Start Exam" if self._mode == "exam" else "🎯 Start Practice"
        ThemedButton(btn_frame, text=start_text, variant="primary",
                     command=self._on_start, width=160).pack(
            side="right", padx=16, pady=10)

    def _toggle_all_topics(self) -> None:
        state = self._all_topics_var.get()
        for var in self._topic_vars.values():
            var.set(state)

    def _on_start(self) -> None:
        if not self._count_input.validate():
            return
        if not self._timer_input.validate():
            return

        selected_types = [k for k, v in self._type_vars.items() if v.get()]
        if not selected_types:
            return

        selected_topics = [
            tid for tid, v in self._topic_vars.items() if v.get()]
        if not selected_topics and not self._all_topics_var.get():
            return

        diff = self._difficulty_dropdown.get().lower()

        config = {
            'mode': self._mode,
            'topic_ids': selected_topics if not self._all_topics_var.get() else [],
            'all_topics': self._all_topics_var.get(),
            'total_questions': self._count_input.get_typed() or 20,
            'time_per_question': self._timer_input.get_typed() or 0,
            'difficulty_filter': diff if diff != 'all' else 'all',
            'type_filter': selected_types,
        }

        if self._mode == "exam":
            config['strict_mode'] = self._strict_var.get()
            total_t = (self._total_timer_input.get_typed()
                       if hasattr(self, '_total_timer_input') else 0)
            config['total_time_sec'] = total_t or 0

        self._result = config
        self._on_confirm()


# =============================================================================
# FLASHCARD CONFIG DIALOG
# =============================================================================

class FlashcardConfigDialog(BaseDialog):
    """Pre-start configuration for Flashcard mode."""

    def __init__(self, parent, topics: List[Dict] = None,
                 available_count: int = 0, defaults: Dict = None):
        super().__init__(parent, title="Flashcard Configuration",
                         width=500, height=480, resizable=False)

        self._topics = topics or []
        self._available = available_count
        self._defaults = defaults or {}
        self._topic_vars: Dict[int, ctk.BooleanVar] = {}

        self._build_ui()
        self.wait()

    def _build_ui(self) -> None:
        content = ctk.CTkScrollableFrame(
            self._dialog, fg_color="transparent")
        content.pack(fill="both", expand=True, padx=20, pady=12)

        ctk.CTkLabel(
            content, text="🃏 Configure your flashcard session",
            font=ctk.CTkFont(size=15),
            text_color=_color('text_secondary')).pack(pady=(0, 12))

        # Topics
        topic_card = ThemedCard(content, title="Select Topics")
        topic_card.pack(fill="x", pady=(0, 10))

        self._all_var = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            topic_card.content, text="  All Topics",
            variable=self._all_var,
            font=ctk.CTkFont(size=13),
            text_color=_color('text_primary'),
            fg_color=_color('accent_primary'),
            border_color=_color('input_border')).pack(
            fill="x", pady=4, padx=8)

        for topic in self._topics:
            var = ctk.BooleanVar(value=True)
            self._topic_vars[topic.get('id', 0)] = var
            ctk.CTkCheckBox(
                topic_card.content,
                text=f"  {topic.get('name', '')}",
                variable=var, font=ctk.CTkFont(size=12),
                text_color=_color('text_primary'),
                fg_color=_color('accent_primary'),
                border_color=_color('input_border')).pack(
                fill="x", pady=2, padx=16)

        # Card count
        count_card = ThemedCard(content, title="Session Size")
        count_card.pack(fill="x", pady=(0, 10))

        self._count_input = ThemedInput(
            count_card.content,
            label=f"Number of cards (available: {self._available})",
            input_type="number", placeholder="20",
            min_val=1, max_val=max(self._available, 1), required=True)
        self._count_input.set(str(min(20, max(self._available, 1))))
        self._count_input.pack(fill="x", pady=4)

        # Timer
        timer_card = ThemedCard(content, title="Timer (Optional)")
        timer_card.pack(fill="x", pady=(0, 10))

        self._timer_enabled_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            timer_card.content, text="  Enable timer per card",
            variable=self._timer_enabled_var,
            font=ctk.CTkFont(size=13),
            text_color=_color('text_primary'),
            fg_color=_color('accent_primary'),
            border_color=_color('input_border')).pack(
            fill="x", pady=4, padx=8)

        self._timer_input = ThemedInput(
            timer_card.content, label="Seconds per card",
            input_type="number", placeholder="30",
            min_val=5, max_val=300)
        self._timer_input.set("30")
        self._timer_input.pack(fill="x", pady=4)

        # Ordering
        order_card = ThemedCard(content, title="Card Ordering")
        order_card.pack(fill="x", pady=(0, 10))

        self._order_var = ctk.StringVar(value="random")
        for val, label in [("random", "Random"),
                            ("smart", "Smart (weakest first)"),
                            ("spaced", "Spaced Repetition (due for review)")]:
            ctk.CTkRadioButton(
                order_card.content, text=f"  {label}",
                variable=self._order_var, value=val,
                font=ctk.CTkFont(size=13),
                text_color=_color('text_primary'),
                fg_color=_color('accent_primary'),
                border_color=_color('input_border')).pack(
                fill="x", pady=3, padx=8)

        # Footer
        btn_frame = ctk.CTkFrame(self._dialog,
                                  fg_color=_color('bg_secondary'), height=56)
        btn_frame.pack(fill="x", side="bottom")
        btn_frame.pack_propagate(False)

        ThemedButton(btn_frame, text="Cancel", variant="ghost",
                     command=self._on_cancel, width=100).pack(
            side="left", padx=16, pady=10)
        ThemedButton(btn_frame, text="🃏 Start Flashcards",
                     variant="primary",
                     command=self._on_start, width=160).pack(
            side="right", padx=16, pady=10)

    def _on_start(self) -> None:
        if not self._count_input.validate():
            return

        selected_topics = [
            tid for tid, v in self._topic_vars.items() if v.get()]

        self._result = {
            'topic_ids': selected_topics if not self._all_var.get() else [],
            'all_topics': self._all_var.get(),
            'total_cards': self._count_input.get_typed() or 20,
            'timer_enabled': self._timer_enabled_var.get(),
            'timer_seconds': (self._timer_input.get_typed() or 30
                              if self._timer_enabled_var.get() else None),
            'ordering': self._order_var.get(),
        }
        self._on_confirm()


# =============================================================================
# RESET CONFIRM DIALOG
# =============================================================================

class ResetConfirmDialog(BaseDialog):
    """
    Confirmation dialog for system reset operations.
    User must type an exact confirmation string to proceed.
    """

    def __init__(self, parent, reset_type: str = "full",
                 data_summary: Dict = None):
        """
        Args:
            reset_type: 'full' or 'data'
            data_summary: Current data counts to display
        """
        title = ("Full System Reset" if reset_type == "full"
                 else "Data Reset")
        super().__init__(parent, title=title, width=480, height=420,
                         resizable=False)

        self._reset_type = reset_type
        self._summary = data_summary or {}
        self._confirmation_text = ("RESET" if reset_type == "full"
                                    else "RESET_DATA")

        self._build_ui()
        self.wait()

    def _build_ui(self) -> None:
        # Warning icon and message
        ctk.CTkLabel(
            self._dialog, text="⚠️",
            font=ctk.CTkFont(size=48)).pack(pady=(24, 8))

        if self._reset_type == "full":
            msg = ("This will DELETE ALL DATA including settings, "
                   "questions, study progress, and imported content. "
                   "A backup will be created first.")
        else:
            msg = ("This will delete all study data (questions, progress, "
                   "imports) but KEEP your settings and preferences. "
                   "A backup will be created first.")

        ctk.CTkLabel(
            self._dialog, text=msg,
            font=ctk.CTkFont(size=13),
            text_color=_color('accent_danger'),
            wraplength=400, justify="center").pack(pady=(0, 12))

        # Data summary
        if self._summary:
            summary_card = ThemedCard(self._dialog, title="Data to be deleted")
            summary_card.pack(fill="x", padx=24, pady=(0, 12))

            display_keys = [
                ('total_topics', 'Topics'),
                ('total_subtopics', 'Subtopics'),
                ('total_content_blocks', 'Content Blocks'),
                ('total_questions', 'Questions'),
                ('total_books', 'Library Books'),
                ('total_exam_sessions', 'Exam Sessions'),
            ]
            for key, label in display_keys:
                val = self._summary.get(key, 0)
                if val and val > 0:
                    ctk.CTkLabel(
                        summary_card.content,
                        text=f"  {label}: {val}",
                        font=ctk.CTkFont(size=12),
                        text_color=_color('text_primary'),
                        anchor="w").pack(fill="x", padx=8, pady=1)

        # Confirmation input
        confirm_frame = ctk.CTkFrame(self._dialog, fg_color="transparent")
        confirm_frame.pack(fill="x", padx=24, pady=(4, 8))

        ctk.CTkLabel(
            confirm_frame,
            text=f'Type "{self._confirmation_text}" to confirm:',
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color=_color('text_primary')).pack(anchor="w", pady=(0, 4))

        self._confirm_entry = ctk.CTkEntry(
            confirm_frame, width=300, height=36,
            fg_color=_color('input_bg'),
            text_color=_color('text_primary'),
            border_color=_color('accent_danger'),
            border_width=2, corner_radius=6,
            placeholder_text=self._confirmation_text)
        self._confirm_entry.pack(anchor="w")
        self._confirm_entry.bind("<Return>", lambda e: self._on_reset())

        self._error_label = ctk.CTkLabel(
            confirm_frame, text="",
            font=ctk.CTkFont(size=11),
            text_color=_color('accent_danger'))
        self._error_label.pack(anchor="w", pady=(4, 0))

        # Buttons
        btn_frame = ctk.CTkFrame(self._dialog,
                                  fg_color=_color('bg_secondary'), height=56)
        btn_frame.pack(fill="x", side="bottom")
        btn_frame.pack_propagate(False)

        ThemedButton(btn_frame, text="Cancel", variant="secondary",
                     command=self._on_cancel, width=100).pack(
            side="left", padx=16, pady=10)
        ThemedButton(btn_frame, text="🗑 Reset", variant="danger",
                     command=self._on_reset, width=120).pack(
            side="right", padx=16, pady=10)

    def _on_reset(self) -> None:
        entered = self._confirm_entry.get().strip()
        if entered != self._confirmation_text:
            self._error_label.configure(
                text=f'Please type exactly "{self._confirmation_text}"')
            self._confirm_entry.configure(
                border_color=_color('accent_danger'))
            return

        self._result = {
            'confirmation': entered,
            'reset_type': self._reset_type,
        }
        self._on_confirm()


# =============================================================================
# BOOK METADATA DIALOG
# =============================================================================

class BookMetadataDialog(BaseDialog):
    """Edit book title, author, and topic assignment."""

    def __init__(self, parent, book_data: Dict = None,
                 topics: List[Dict] = None):
        super().__init__(parent, title="Edit Book Details",
                         width=460, height=360, resizable=False)

        self._book = book_data or {}
        self._topics = topics or []

        self._build_ui()
        self.wait()

    def _build_ui(self) -> None:
        content = ctk.CTkFrame(self._dialog, fg_color="transparent")
        content.pack(fill="both", expand=True, padx=24, pady=16)

        card = ThemedCard(content, title="Book Information")
        card.pack(fill="x")

        self._title_input = ThemedInput(
            card.content, label="Title", required=True,
            placeholder="Book title")
        self._title_input.set(self._book.get('title', ''))
        self._title_input.pack(fill="x", pady=6)

        self._author_input = ThemedInput(
            card.content, label="Author",
            placeholder="Author name")
        self._author_input.set(self._book.get('author', ''))
        self._author_input.pack(fill="x", pady=6)

        topic_names = [t.get('name', '') for t in self._topics]
        topic_names.insert(0, "None")
        current_topic = "None"
        book_topic_id = self._book.get('topic_id')
        if book_topic_id:
            for t in self._topics:
                if t.get('id') == book_topic_id:
                    current_topic = t.get('name', 'None')
                    break

        self._topic_dropdown = ThemedDropdown(
            card.content, label="Associated Topic",
            values=topic_names, default=current_topic, width=300)
        self._topic_dropdown.pack(fill="x", pady=6)

        # Footer
        btn_frame = ctk.CTkFrame(self._dialog,
                                  fg_color=_color('bg_secondary'), height=56)
        btn_frame.pack(fill="x", side="bottom")
        btn_frame.pack_propagate(False)

        ThemedButton(btn_frame, text="Cancel", variant="ghost",
                     command=self._on_cancel, width=100).pack(
            side="left", padx=16, pady=10)
        ThemedButton(btn_frame, text="💾 Save", variant="primary",
                     command=self._on_save, width=100).pack(
            side="right", padx=16, pady=10)

    def _on_save(self) -> None:
        if not self._title_input.validate():
            return

        topic_name = self._topic_dropdown.get()
        topic_id = None
        if topic_name != "None":
            for t in self._topics:
                if t.get('name') == topic_name:
                    topic_id = t.get('id')
                    break

        self._result = {
            'book_id': self._book.get('id'),
            'title': self._title_input.get(),
            'author': self._author_input.get(),
            'topic_id': topic_id,
        }
        self._on_confirm()


# =============================================================================
# EXPORT DIALOG
# =============================================================================

class ExportDialog(BaseDialog):
    """Configure data export format, type, and filters."""

    def __init__(self, parent, topics: List[Dict] = None):
        super().__init__(parent, title="Export Data",
                         width=500, height=460, resizable=False)

        self._topics = topics or []

        self._build_ui()
        self.wait()

    def _build_ui(self) -> None:
        content = ctk.CTkScrollableFrame(
            self._dialog, fg_color="transparent")
        content.pack(fill="both", expand=True, padx=20, pady=12)

        ctk.CTkLabel(
            content, text="📤 Configure your export",
            font=ctk.CTkFont(size=15),
            text_color=_color('text_secondary')).pack(pady=(0, 12))

        # Export type
        type_card = ThemedCard(content, title="Export Type")
        type_card.pack(fill="x", pady=(0, 10))

        self._export_type_var = ctk.StringVar(value="question_bank")
        for val, label in [
            ("question_bank", "📝 Question Bank"),
            ("knowledge_base", "📚 Knowledge Base"),
            ("analytics", "📊 Analytics Report"),
            ("settings", "⚙️ Settings"),
        ]:
            ctk.CTkRadioButton(
                type_card.content, text=f"  {label}",
                variable=self._export_type_var, value=val,
                font=ctk.CTkFont(size=13),
                text_color=_color('text_primary'),
                fg_color=_color('accent_primary'),
                border_color=_color('input_border')).pack(
                fill="x", pady=3, padx=8)

        # Format
        format_card = ThemedCard(content, title="Export Format")
        format_card.pack(fill="x", pady=(0, 10))

        self._format_dropdown = ThemedDropdown(
            format_card.content, label="",
            values=["CSV", "XLSX", "JSON", "PDF"],
            default="CSV", width=200)
        self._format_dropdown.pack(anchor="w", pady=4)

        # Topic filter
        filter_card = ThemedCard(content, title="Filter (Optional)")
        filter_card.pack(fill="x", pady=(0, 10))

        topic_names = ["All Topics"] + [
            t.get('name', '') for t in self._topics]
        self._filter_topic = ThemedDropdown(
            filter_card.content, label="Topic",
            values=topic_names, default="All Topics", width=250)
        self._filter_topic.pack(anchor="w", pady=4)

        self._include_archived_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            filter_card.content,
            text="  Include archived questions",
            variable=self._include_archived_var,
            font=ctk.CTkFont(size=12),
            text_color=_color('text_primary'),
            fg_color=_color('accent_primary'),
            border_color=_color('input_border')).pack(
            fill="x", pady=4, padx=8)

        # Footer
        btn_frame = ctk.CTkFrame(self._dialog,
                                  fg_color=_color('bg_secondary'), height=56)
        btn_frame.pack(fill="x", side="bottom")
        btn_frame.pack_propagate(False)

        ThemedButton(btn_frame, text="Cancel", variant="ghost",
                     command=self._on_cancel, width=100).pack(
            side="left", padx=16, pady=10)
        ThemedButton(btn_frame, text="📤 Export", variant="primary",
                     command=self._on_export, width=120).pack(
            side="right", padx=16, pady=10)

    def _on_export(self) -> None:
        topic_name = self._filter_topic.get()
        topic_id = None
        if topic_name != "All Topics":
            for t in self._topics:
                if t.get('name') == topic_name:
                    topic_id = t.get('id')
                    break

        self._result = {
            'export_type': self._export_type_var.get(),
            'format': self._format_dropdown.get().lower(),
            'topic_id': topic_id,
            'include_archived': self._include_archived_var.get(),
        }
        self._on_confirm()