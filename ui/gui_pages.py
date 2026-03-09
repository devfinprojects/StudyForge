"""
StudyForge — UI: All Page Frames
Module ID: M24
Layer: Presentation (Level 7)
Responsibility: Individual page frames rendered inside the main window.
Dependencies: M23 (gui_app — parent reference), M25 (gui_components),
              M26 (gui_dialogs), M03 (constants)

Provides 13 page classes:
  1.  DashboardPage       — Analytics dashboard with widgets
  2.  ImportPage           — File import interface with progress
  3.  KnowledgePage        — Topic/subtopic/content browser + editor
  4.  QuestionBankPage     — Question list, create, edit, filter
  5.  LearningModePage     — Learning mode interface
  6.  BookReaderPage       — Library + reader interface
  7.  FlashcardModePage    — Flashcard session interface
  8.  PracticeModePage     — Practice session interface
  9.  ExamModePage         — Exam session interface
  10. SettingsPage         — Settings editor
  11. AnalyticsPage        — Detailed analytics + charts
  12. AIGeneratorPage      — AI question generation interface
  13. DiagnosticsPage      — System diagnostics view

Each page is a CTkFrame subclass that is shown/hidden by the main app
navigator.  Pages receive an ``app`` reference for accessing engines,
managers, and navigation.
"""

import os
import json
import time
import io
import threading
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

try:
    from PIL import Image, ImageTk
except ImportError:
    Image = None
    ImageTk = None

try:
    import tkinter as tk
except ImportError:
    tk = None

try:
    import customtkinter as ctk
except ImportError:
    ctk = None


try:
    from config.constants import (
        QUESTION_TYPES,
        DIFFICULTY_LEVELS,
        SUPPORTED_FORMATS,
        DEFAULT_SETTINGS,
    )
except ImportError:
    QUESTION_TYPES = {}
    DIFFICULTY_LEVELS = {}
    SUPPORTED_FORMATS = []
    DEFAULT_SETTINGS = {}

try:
    from ui.gui_components import (
        ThemedButton,
        ThemedCard,
        ThemedInput,
        ThemedDropdown,
        ThemedTable,
        ProgressBar,
        TimerDisplay,
        QuestionWidget,
        FlashcardWidget,
        HeatmapWidget,
        ChartWidget,
        NotificationToast,
        FilePickerButton,
        SearchBar,
        _color,
        apply_theme_recursive,
    )
except ImportError:
    from gui_components import (
        ThemedButton, ThemedCard, ThemedInput, ThemedDropdown,
        ThemedTable, ProgressBar, TimerDisplay, QuestionWidget,
        FlashcardWidget, HeatmapWidget, ChartWidget, NotificationToast,
        FilePickerButton, SearchBar, _color, apply_theme_recursive,
    )

try:
    from ui.gui_dialogs import (
        ImportPreviewDialog,
        QuestionPreviewDialog,
        ExamConfigDialog,
        FlashcardConfigDialog,
        ResetConfirmDialog,
        BookMetadataDialog,
        ExportDialog,
    )
except ImportError:
    from gui_dialogs import (
        ImportPreviewDialog, QuestionPreviewDialog, ExamConfigDialog,
        FlashcardConfigDialog, ResetConfirmDialog, BookMetadataDialog,
        ExportDialog,
    )

# ---------------------------------------------------------------------------
MODULE_NAME = "gui_pages"


# ---------------------------------------------------------------------------
# Base page class
# ---------------------------------------------------------------------------

class BasePage(ctk.CTkFrame if ctk else object):
    """
    Abstract base for all StudyForge pages.

    Every page receives an *app* reference that exposes:
      - ``app.navigate_to(page_name)``
      - ``app.show_notification(msg, type)``
      - ``app.get_engine(name)``   → returns core engine instances
      - ``app.get_manager(name)``  → returns domain manager instances
      - ``app.settings``           → SettingsManager
      - ``app.root``               → main CTk window

    Subclasses must override ``_build()`` and optionally ``on_show()``.
    """

    PAGE_NAME: str = "base"
    PAGE_TITLE: str = "Page"
    PAGE_ICON: str = ""

    def __init__(self, parent, controller=None, app=None, **kwargs):
        super().__init__(parent, fg_color=_color("bg_primary"), **kwargs)
        self.app = app
        self.controller = controller
        self._built = False

    def ensure_built(self):
        """Build the page UI lazily on first show."""
        if not self._built:
            self._build()
            self._built = True

    def _build(self):
        """Override to construct the page widgets."""
        pass

    def on_show(self):
        """Called every time the page becomes visible. Override to refresh."""
        self.ensure_built()

    def on_hide(self):
        """Called when the page is hidden. Override for cleanup."""
        pass

    def apply_theme(self):
        """Re-apply current theme colours."""
        self.configure(fg_color=_color("bg_primary"))
        apply_theme_recursive(self)

    # ---- helpers for subclasses ------------------------------------------

    def _header(self, title: str, subtitle: str = "") -> ctk.CTkFrame:
        """Create a standard page header bar and return its frame."""
        hdr = ctk.CTkFrame(self, fg_color="transparent")
        hdr.pack(fill="x", padx=24, pady=(18, 6))
        ctk.CTkLabel(
            hdr, text=f"{self.PAGE_ICON}  {title}" if self.PAGE_ICON else title,
            font=ctk.CTkFont(size=22, weight="bold"),
            text_color=_color("text_primary"),
        ).pack(side="left")
        if subtitle:
            ctk.CTkLabel(
                hdr, text=subtitle, font=ctk.CTkFont(size=13),
                text_color=_color("text_secondary"),
            ).pack(side="left", padx=(12, 0))
        return hdr

    def _section(self, parent, title: str) -> ctk.CTkFrame:
        """Create a titled section inside *parent* and return body frame."""
        ctk.CTkLabel(
            parent, text=title, font=ctk.CTkFont(size=15, weight="bold"),
            text_color=_color("text_primary"),
        ).pack(anchor="w", padx=4, pady=(14, 4))
        body = ctk.CTkFrame(parent, fg_color="transparent")
        body.pack(fill="x", padx=4)
        return body

    def _safe_call(self, func_name: str, *args, **kwargs):
        """
        Safely call an engine/manager method via the app context.
        Returns None on failure and shows a notification.
        """
        try:
            parts = func_name.split(".")
            obj = self.app.ctx if self.app else None
            for p in parts:
                if obj is None:
                    raise AttributeError(f"Cannot resolve '{func_name}' - context is None")
                obj = getattr(obj, p, None)
                if obj is None:
                    raise AttributeError(f"Cannot resolve '{func_name}' - missing attribute '{p}'")
            if callable(obj):
                return obj(*args, **kwargs)
            return obj
        except Exception as exc:
            if self.app:
                self.app.show_notification(f"Error: {exc}", "error")
            return None


# ============================================================================
# 1. DashboardPage
# ============================================================================

class DashboardPage(BasePage):
    PAGE_NAME = "dashboard"
    PAGE_TITLE = "Dashboard"
    PAGE_ICON = "📊"

    def _build(self):
        self._header("Dashboard", "Your study overview")

        scroll = ctk.CTkScrollableFrame(self, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=24, pady=(4, 16))

        # ---- top row: score, streak, recommendation ----
        top_row = ctk.CTkFrame(scroll, fg_color="transparent")
        top_row.pack(fill="x", pady=(0, 10))

        # Overall score card
        self._score_card = ThemedCard(top_row, controller=None, app=self.app, title="Overall Score")
        self._score_card.pack(side="left", fill="both", expand=True, padx=(0, 8))
        self._score_label = ctk.CTkLabel(
            self._score_card.body, text="—%",
            font=ctk.CTkFont(size=36, weight="bold"),
            text_color=_color("accent_primary"),
        )
        self._score_label.pack(expand=True)

        # Study streak card
        self._streak_card = ThemedCard(top_row, title="Study Streak")
        self._streak_card.pack(side="left", fill="both", expand=True, padx=(4, 8))
        self._streak_label = ctk.CTkLabel(
            self._streak_card.body, text="🔥 0 days",
            font=ctk.CTkFont(size=28, weight="bold"),
            text_color=_color("accent_warning"),
        )
        self._streak_label.pack(expand=True)

        # Recommendation card
        self._rec_card = ThemedCard(top_row, title="📋 Today's Recommendation")
        self._rec_card.pack(side="left", fill="both", expand=True, padx=(4, 0))
        self._rec_label = ctk.CTkLabel(
            self._rec_card.body, text="Loading…",
            font=ctk.CTkFont(size=12), text_color=_color("text_secondary"),
            wraplength=260, justify="left", anchor="nw",
        )
        self._rec_label.pack(fill="both", expand=True)

        # ---- second row: weak areas + heatmap ----
        mid_row = ctk.CTkFrame(scroll, fg_color="transparent")
        mid_row.pack(fill="x", pady=(0, 10))

        self._weak_card = ThemedCard(mid_row, title="⚠️ Weak Areas")
        self._weak_card.pack(side="left", fill="both", expand=True, padx=(0, 8))
        self._weak_list_frame = ctk.CTkFrame(self._weak_card.body, fg_color="transparent")
        self._weak_list_frame.pack(fill="both", expand=True)

        self._heatmap_widget = HeatmapWidget(mid_row)
        self._heatmap_widget.pack(side="left", fill="both", expand=True, padx=(4, 0))

        # ---- third row: recent activity + reading progress ----
        bot_row = ctk.CTkFrame(scroll, fg_color="transparent")
        bot_row.pack(fill="x", pady=(0, 10))

        self._activity_card = ThemedCard(bot_row, title="📅 Recent Activity")
        self._activity_card.pack(side="left", fill="both", expand=True, padx=(0, 8))
        self._activity_frame = ctk.CTkFrame(self._activity_card.body, fg_color="transparent")
        self._activity_frame.pack(fill="both", expand=True)

        self._reading_card = ThemedCard(bot_row, title="📖 Reading Progress")
        self._reading_card.pack(side="left", fill="both", expand=True, padx=(4, 0))
        self._reading_frame = ctk.CTkFrame(self._reading_card.body, fg_color="transparent")
        self._reading_frame.pack(fill="both", expand=True)

        # ---- bottom row: topic mastery chart ----
        self._mastery_chart = ChartWidget(scroll, width=700, height=260)
        self._mastery_chart.pack(fill="x", pady=(0, 10))

        # ---- quick action buttons ----
        actions_row = ctk.CTkFrame(scroll, fg_color="transparent")
        actions_row.pack(fill="x", pady=(0, 10))
        for label, icon, page in [
            ("Import", "📥", "import"), ("Learn", "📖", "learning"),
            ("Practice", "✏️", "practice"), ("Exam", "📝", "exam"),
            ("Flashcards", "🃏", "flashcard"), ("Library", "📚", "reader"),
        ]:
            ThemedButton(
                actions_row, text=label, icon=icon, variant="secondary",
                width=110, height=38,
                command=lambda p=page: self.app.navigate_to(p) if self.app else None,
            ).pack(side="left", padx=4)

    def on_show(self):
        super().on_show()
        self._refresh_data()

    def _refresh_data(self):
        """Pull fresh data from engines and update all dashboard widgets."""
        # Overall score
        try:
            analyzer = self.app.get_engine("analyzer") if self.app else None
            if analyzer:
                weak = analyzer.get_weak_areas(3)
                if hasattr(weak, "data") and weak.data:
                    self._populate_weak_areas(weak.data if hasattr(weak, "data") else [])
                heatmap_data = analyzer.get_knowledge_heatmap()
                if hasattr(heatmap_data, "data") and heatmap_data.data:
                    self._heatmap_widget.set_data(heatmap_data.data)
        except Exception:
            pass

        # Score from recent exams
        try:
            db = self.app.get_engine("db") if self.app else None
            if db:
                row = db.fetch_one(
                    "SELECT AVG(score) as avg_score FROM exam_sessions "
                    "WHERE status='completed' AND score IS NOT NULL", ()
                )
                if row and row.get("avg_score") is not None:
                    self._score_label.configure(text=f"{row['avg_score']:.0f}%")
                else:
                    self._score_label.configure(text="—%")
        except Exception:
            pass

        # Streak
        try:
            db = self.app.get_engine("db") if self.app else None
            if db:
                rows = db.fetch_all(
                    "SELECT date FROM study_streaks ORDER BY date DESC LIMIT 60", ()
                )
                streak = self._calc_streak(rows or [])
                self._streak_label.configure(text=f"🔥 {streak} days")
        except Exception:
            pass

        # Recommendation
        try:
            planner = self.app.get_engine("study_planner") if self.app else None
            if planner:
                plan = planner.generate_daily_plan()
                if hasattr(plan, "data") and plan.data:
                    self._rec_label.configure(text=str(plan.data)[:300])
                else:
                    self._rec_label.configure(text="Complete some sessions to get recommendations.")
        except Exception:
            self._rec_label.configure(text="Study planner unavailable.")

        # Reading progress
        try:
            db = self.app.get_engine("db") if self.app else None
            if db:
                books = db.fetch_all(
                    "SELECT title, reading_pct FROM library_books ORDER BY last_read_at DESC LIMIT 5", ()
                )
                self._populate_reading_progress(books or [])
        except Exception:
            pass

        # Recent activity
        try:
            db = self.app.get_engine("db") if self.app else None
            if db:
                sessions = db.fetch_all(
                    "SELECT mode, score, started_at FROM exam_sessions "
                    "ORDER BY started_at DESC LIMIT 5", ()
                )
                self._populate_activity(sessions or [])
        except Exception:
            pass

        # Mastery chart
        try:
            self._render_mastery_chart()
        except Exception:
            pass

    def _calc_streak(self, rows: list) -> int:
        if not rows:
            return 0
        from datetime import date, timedelta
        dates = set()
        for r in rows:
            try:
                dates.add(r["date"])
            except Exception:
                pass
        today = date.today()
        streak = 0
        for i in range(365):
            d = (today - timedelta(days=i)).isoformat()
            if d in dates:
                streak += 1
            else:
                break
        return streak

    def _populate_weak_areas(self, areas: list):
        for w in self._weak_list_frame.winfo_children():
            w.destroy()
        if not areas:
            ctk.CTkLabel(
                self._weak_list_frame, text="No weak areas detected yet.",
                font=ctk.CTkFont(size=12), text_color=_color("text_secondary"),
            ).pack(anchor="w")
            return
        for item in areas[:5]:
            name = item.get("subtopic", item.get("name", "Unknown"))
            score = item.get("score", 0)
            row = ctk.CTkFrame(self._weak_list_frame, fg_color="transparent")
            row.pack(fill="x", pady=2)
            ctk.CTkLabel(
                row, text=f"• {name}", font=ctk.CTkFont(size=12),
                text_color=_color("text_primary"), anchor="w",
            ).pack(side="left")
            ctk.CTkLabel(
                row, text=f"{score:.0f}%", font=ctk.CTkFont(size=12),
                text_color=_color("accent_danger"), anchor="e",
            ).pack(side="right")

    def _populate_reading_progress(self, books: list):
        for w in self._reading_frame.winfo_children():
            w.destroy()
        if not books:
            ctk.CTkLabel(
                self._reading_frame, text="No books in library.",
                font=ctk.CTkFont(size=12), text_color=_color("text_secondary"),
            ).pack(anchor="w")
            return
        for b in books:
            ProgressBar(
                self._reading_frame,
                label=b.get("title", "Untitled")[:30],
                value=(b.get("reading_pct", 0) or 0) / 100.0,
                color="accent_success",
            ).pack(fill="x", pady=2)

    def _populate_activity(self, sessions: list):
        for w in self._activity_frame.winfo_children():
            w.destroy()
        if not sessions:
            ctk.CTkLabel(
                self._activity_frame, text="No recent sessions.",
                font=ctk.CTkFont(size=12), text_color=_color("text_secondary"),
            ).pack(anchor="w")
            return
        for s in sessions:
            mode = s.get("mode", "?")
            score = s.get("score")
            started = s.get("started_at", "")[:10]
            score_text = f"{score:.0f}%" if score is not None else "—"
            ctk.CTkLabel(
                self._activity_frame,
                text=f"  {mode.capitalize()}  |  {score_text}  |  {started}",
                font=ctk.CTkFont(size=12), text_color=_color("text_primary"),
                anchor="w",
            ).pack(fill="x", pady=1)

    def _render_mastery_chart(self):
        db = self.app.get_engine("db") if self.app else None
        if not db:
            return
        rows = db.fetch_all(
            "SELECT t.name as topic, AVG(s.mastery_pct) as avg_mastery "
            "FROM subtopics s JOIN topics t ON s.topic_id = t.id "
            "GROUP BY t.name ORDER BY t.name", ()
        )
        if not rows:
            return
        fig, ax = self._mastery_chart.get_figure()
        if ax is None:
            return
        self._mastery_chart.clear()
        names = [r["topic"][:15] for r in rows]
        vals = [r["avg_mastery"] or 0 for r in rows]
        colors = [
            _color("accent_danger") if v < 40
            else _color("accent_warning") if v < 70
            else _color("accent_success")
            for v in vals
        ]
        ax.barh(names, vals, color=colors)
        ax.set_xlabel("Mastery %")
        ax.set_title("Topic Mastery Overview")
        ax.set_xlim(0, 100)
        self._mastery_chart.draw()


# ============================================================================
# 2. ImportPage
# ============================================================================

class ImportPage(BasePage):
    PAGE_NAME = "import"
    PAGE_TITLE = "Import"
    PAGE_ICON = "📥"

    def _build(self):
        self._header("Import Content", "Import documents into your knowledge base")

        body = ctk.CTkScrollableFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=24, pady=(4, 16))

        # File picker
        card = ThemedCard(body, title="Select File")
        card.pack(fill="x", pady=(0, 12))

        self._file_picker = FilePickerButton(
            card.body, label="Choose File",
            on_select=self._on_file_selected,
        )
        self._file_picker.pack(fill="x")

        self._file_info_label = ctk.CTkLabel(
            card.body, text="", font=ctk.CTkFont(size=12),
            text_color=_color("text_secondary"), anchor="w",
        )
        self._file_info_label.pack(fill="x", pady=(6, 0))

        # Import options
        opts_card = ThemedCard(body, title="Import Options")
        opts_card.pack(fill="x", pady=(0, 12))

        self._topic_dd = ThemedDropdown(
            opts_card.body, label="Assign to Topic",
            values=["General"], default="General",
            command=self._on_topic_change,
        )
        self._topic_dd.pack(fill="x", pady=(0, 6))

        self._subtopic_dd = ThemedDropdown(
            opts_card.body, label="Assign to Subtopic",
            values=["Uncategorized"], default="Uncategorized",
        )
        self._subtopic_dd.pack(fill="x", pady=(0, 6))

        self._auto_tag_var = tk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            opts_card.body, text="Auto-detect topics from headings",
            variable=self._auto_tag_var,
            font=ctk.CTkFont(size=13), text_color=_color("text_primary"),
            fg_color=_color("accent_primary"), border_color=_color("border"),
            checkmark_color="#FFFFFF",
        ).pack(anchor="w", pady=4)

        self._auto_qgen_var = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            opts_card.body, text="Auto-generate questions after import",
            variable=self._auto_qgen_var,
            font=ctk.CTkFont(size=13), text_color=_color("text_primary"),
            fg_color=_color("accent_primary"), border_color=_color("border"),
            checkmark_color="#FFFFFF",
        ).pack(anchor="w", pady=4)

        # Progress area
        self._progress_card = ThemedCard(body, title="Import Progress")
        self._progress_card.pack(fill="x", pady=(0, 12))
        self._progress_card.pack_forget()

        self._progress_bar = ProgressBar(
            self._progress_card.body, label="Processing…", value=0.0,
        )
        self._progress_bar.pack(fill="x")

        self._progress_status = ctk.CTkLabel(
            self._progress_card.body, text="",
            font=ctk.CTkFont(size=12), text_color=_color("text_secondary"),
        )
        self._progress_status.pack(anchor="w", pady=(4, 0))

        # Action buttons
        btn_row = ctk.CTkFrame(body, fg_color="transparent")
        btn_row.pack(fill="x", pady=(0, 8))

        self._import_btn = ThemedButton(
            btn_row, text="Import", icon="📥", variant="primary",
            width=140, height=38, command=self._do_import, enabled=False,
        )
        self._import_btn.pack(side="left")

        self._cancel_btn = ThemedButton(
            btn_row, text="Cancel", variant="danger",
            width=100, height=38, command=self._do_cancel,
        )
        self._cancel_btn.pack(side="left", padx=8)
        self._cancel_btn.pack_forget()

        # Import history table
        hist_card = ThemedCard(body, title="Import History")
        hist_card.pack(fill="x", pady=(0, 12))

        self._history_table = ThemedTable(
            hist_card.body,
            columns=[
                {"key": "file_name", "label": "File", "width": 200},
                {"key": "file_type", "label": "Type", "width": 60},
                {"key": "status", "label": "Status", "width": 90},
                {"key": "content_blocks_created", "label": "Blocks", "width": 60},
                {"key": "started_at", "label": "Date", "width": 140},
            ],
            data=[],
            max_height=200,
        )
        self._history_table.pack(fill="x")

        self._selected_path = ""
        self._import_thread = None
        self._cancel_flag = False

    def on_show(self):
        super().on_show()
        self._refresh_topics()
        self._refresh_history()

    def _refresh_topics(self):
        try:
            km = self.app.get_manager("knowledge") if self.app else None
            if km:
                topics = km.get_all_topics()
                if hasattr(topics, "__iter__"):
                    names = [t["name"] for t in topics if isinstance(t, dict)]
                    if names:
                        self._topic_dd.set_values(names, default=names[0])
                        self._on_topic_change(names[0])
        except Exception:
            pass

    def _on_topic_change(self, value: str):
        try:
            km = self.app.get_manager("knowledge") if self.app else None
            if not km:
                return
            topics = km.get_all_topics()
            tid = None
            for t in topics:
                if isinstance(t, dict) and t.get("name") == value:
                    tid = t["id"]
                    break
            if tid is not None:
                subs = km.get_subtopics(tid)
                if hasattr(subs, "__iter__"):
                    names = [s["name"] for s in subs if isinstance(s, dict)]
                    if names:
                        self._subtopic_dd.set_values(names, default=names[0])
                    else:
                        self._subtopic_dd.set_values(["(none)"], default="(none)")
        except Exception:
            pass

    def _refresh_history(self):
        try:
            db = self.app.get_manager("db") if self.app else None
            if db:
                rows = db.fetch_all(
                    "SELECT file_name, file_type, status, content_blocks_created, "
                    "started_at FROM import_history ORDER BY started_at DESC LIMIT 20", ()
                )
                self._history_table.set_data(rows or [])
        except Exception:
            pass

    def _on_file_selected(self, path: str):
        self._selected_path = path
        self._import_btn.set_enabled(True)
        try:
            size_mb = os.path.getsize(path) / (1024 * 1024)
            ext = os.path.splitext(path)[1].lower().lstrip(".")
            self._file_info_label.configure(
                text=f"Type: {ext.upper()} | Size: {size_mb:.1f} MB"
            )
        except Exception:
            self._file_info_label.configure(text="")

    def _do_import(self):
        if not self._selected_path:
            return
        self._import_btn.set_enabled(False)
        self._cancel_btn.pack(side="left", padx=8)
        self._progress_card.pack(fill="x", pady=(0, 12))
        self._cancel_flag = False

        # Get selected topic and subtopic IDs
        target_topic_id = None
        target_subtopic_id = None
        try:
            km = self.app.get_manager("knowledge")
            if km:
                t_name = self._topic_dd.get_value()
                s_name = self._subtopic_dd.get_value()

                topics = km.get_all_topics()
                for t in topics:
                    if t["name"] == t_name:
                        target_topic_id = t["id"]
                        break

                if target_topic_id is not None:
                    subs = km.get_subtopics(target_topic_id)
                    for s in subs:
                        if s["name"] == s_name:
                            target_subtopic_id = s["id"]
                            break
        except Exception:
            pass

        def run_import():
            try:
                engine = self.app.get_engine("import") if self.app else None
                if engine:
                    result = engine.import_file(
                        self._selected_path,
                        topic_id=target_topic_id,
                        subtopic_id=target_subtopic_id,
                        auto_tag=self._auto_tag_var.get(),
                        progress_cb=self._update_progress,
                    )
                    self.after(0, lambda: self._import_complete(result))
                else:
                    self.after(0, lambda: self._import_complete(None))
            except Exception as exc:
                self.after(0, lambda: self._import_error(str(exc)))

        self._import_thread = threading.Thread(target=run_import, daemon=True)
        self._import_thread.start()

    def _update_progress(self, current: int, total: int, message: str = ""):
        def update():
            pct = current / max(total, 1)
            self._progress_bar.set_value(pct)
            self._progress_status.configure(
                text=message or f"Processing {current}/{total}…"
            )
        self.after(0, update)

    def _import_complete(self, result):
        self._cancel_btn.pack_forget()
        self._import_btn.set_enabled(True)
        self._progress_bar.set_value(1.0)
        self._progress_status.configure(text="Import complete!")
        self._refresh_history()
        if self.app:
            self.app.show_notification("Import completed successfully", "success")

    def _import_error(self, error_msg: str):
        self._cancel_btn.pack_forget()
        self._import_btn.set_enabled(True)
        self._progress_status.configure(text=f"Error: {error_msg}")
        if self.app:
            self.app.show_notification(f"Import failed: {error_msg}", "error")

    def _do_cancel(self):
        self._cancel_flag = True
        self._cancel_btn.pack_forget()
        self._progress_status.configure(text="Cancelling…")


# ============================================================================
# 3. KnowledgePage
# ============================================================================

class KnowledgePage(BasePage):
    PAGE_NAME = "knowledge"
    PAGE_TITLE = "Knowledge Base"
    PAGE_ICON = "🧠"

    def _build(self):
        hdr = self._header("Knowledge Base", "Organize topics, subtopics and content")

        ThemedButton(
            hdr, text="+ Topic", icon="📂", variant="primary",
            width=120, height=32, command=self._create_topic,
        ).pack(side="right")

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=24, pady=(4, 16))

        # Left pane: topic/subtopic tree
        panes = ctk.CTkFrame(body, fg_color="transparent")
        panes.pack(fill="both", expand=True)

        left = ctk.CTkFrame(panes, fg_color=_color("bg_card"), corner_radius=12, width=260)
        left.pack(side="left", fill="y", padx=(0, 8))
        left.pack_propagate(False)

        ctk.CTkLabel(
            left, text="Topics & Subtopics",
            font=ctk.CTkFont(size=14, weight="bold"),
            text_color=_color("text_primary"),
        ).pack(padx=10, pady=(10, 6), anchor="w")

        self._tree_frame = ctk.CTkScrollableFrame(left, fg_color="transparent")
        self._tree_frame.pack(fill="both", expand=True, padx=4, pady=(0, 8))

        # Right pane: content blocks
        right = ctk.CTkFrame(panes, fg_color="transparent")
        right.pack(side="left", fill="both", expand=True)

        self._content_header_label = ctk.CTkLabel(
            right, text="Select a subtopic to view content",
            font=ctk.CTkFont(size=15, weight="bold"),
            text_color=_color("text_primary"),
        )
        self._content_header_label.pack(anchor="w", pady=(0, 6))

        self._content_scroll = ctk.CTkScrollableFrame(right, fg_color="transparent")
        self._content_scroll.pack(fill="both", expand=True)

        self._selected_subtopic_id = None

    def on_show(self):
        super().on_show()
        self._refresh_tree()

    def _refresh_tree(self):
        for w in self._tree_frame.winfo_children():
            w.destroy()
        try:
            km = self.app.get_manager("knowledge") if self.app else None
            if not km:
                return
            topics = km.get_all_topics()
            if not hasattr(topics, "__iter__"):
                return
            for t in topics:
                if not isinstance(t, dict):
                    continue
                tid = t.get("id")
                tname = t.get("name", "?")
                topic_btn = ThemedButton(
                    self._tree_frame, text=f"📂 {tname}", variant="ghost",
                    height=28, command=lambda ti=tid: self._toggle_topic(int(ti)) if ti is not None else None,
                )
                topic_btn.pack(fill="x", pady=1)

                subs = km.get_subtopics(tid)
                if hasattr(subs, "__iter__"):
                    for s in subs:
                        if not isinstance(s, dict):
                            continue
                        sid = s.get("id")
                        sname = s.get("name", "?")
                        mastery = s.get("mastery_pct", 0) or 0
                        sub_btn = ThemedButton(
                            self._tree_frame,
                            text=f"   └ {sname} ({mastery:.0f}%)",
                            variant="ghost", height=26,
                            command=lambda si=sid, sn=sname: self._select_subtopic(int(si), sn) if si is not None else None,
                        )
                        sub_btn.pack(fill="x", pady=0)
        except Exception:
            pass

    def _toggle_topic(self, topic_id: int):
        pass  # Could expand/collapse — for MVP just refreshes

    def _select_subtopic(self, subtopic_id: int, name: str):
        self._selected_subtopic_id = subtopic_id
        self._content_header_label.configure(text=f"Content: {name}")
        self._load_content(subtopic_id)

    def _load_content(self, subtopic_id: int):
        for w in self._content_scroll.winfo_children():
            w.destroy()
        try:
            km = self.app.get_engine("knowledge") if self.app else None
            if not km:
                return
            le = self.app.get_engine("learning") if self.app else None
            blocks = le.get_content_sequence(subtopic_id) if le else []
            if hasattr(blocks, "data"):
                blocks = blocks.data or []
            if not blocks:
                ctk.CTkLabel(
                    self._content_scroll, text="No content in this subtopic.",
                    font=ctk.CTkFont(size=12), text_color=_color("text_secondary"),
                ).pack(pady=10)
                return
            for block in blocks:
                if not isinstance(block, dict):
                    continue
                card = ThemedCard(self._content_scroll, show_border=True)
                card.pack(fill="x", pady=4)
                text = block.get("content_text", "")[:500]
                ctk.CTkLabel(
                    card.body, text=text, font=ctk.CTkFont(size=13),
                    text_color=_color("text_primary"), wraplength=600,
                    justify="left", anchor="nw",
                ).pack(fill="x")
        except Exception:
            pass

    def _create_topic(self):
        dialog = ctk.CTkInputDialog(
            text="Enter topic name:", title="New Topic",
        )
        name = dialog.get_input()
        if name and name.strip():
            try:
                km = self.app.get_manager("knowledge") if self.app else None
                if km:
                    km.create_topic(name.strip())
                    self._refresh_tree()
                    if self.app:
                        self.app.show_notification(f"Topic '{name.strip()}' created", "success")
            except Exception as exc:
                if self.app:
                    self.app.show_notification(f"Error: {exc}", "error")


# ============================================================================
# 4. QuestionBankPage
# ============================================================================

class QuestionBankPage(BasePage):
    PAGE_NAME = "questions"
    PAGE_TITLE = "Question Bank"
    PAGE_ICON = "❓"

    def _build(self):
        hdr = self._header("Question Bank", "Manage your questions")

        ThemedButton(
            hdr, text="+ Question", icon="➕", variant="primary",
            width=140, height=32, command=self._create_question,
        ).pack(side="right", padx=4)

        ThemedButton(
            hdr, text="Import", icon="📥", variant="secondary",
            width=100, height=32, command=self._import_questions,
        ).pack(side="right", padx=4)

        body = ctk.CTkScrollableFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=24, pady=(4, 16))

        # Filters
        filter_row = ctk.CTkFrame(body, fg_color="transparent")
        filter_row.pack(fill="x", pady=(0, 8))

        self._search = SearchBar(
            filter_row, placeholder="Search questions…",
            on_search=self._on_search,
        )
        self._search.pack(side="left", fill="x", expand=True, padx=(0, 8))

        self._diff_filter = ThemedDropdown(
            filter_row, values=["All", "Easy", "Medium", "Hard"],
            default="All", width=100,
        )
        self._diff_filter.pack(side="left", padx=4)

        self._type_filter = ThemedDropdown(
            filter_row, values=["All", "MCQ", "True/False", "Fill Blank", "Short Answer", "Match"],
            default="All", width=120,
        )
        self._type_filter.pack(side="left", padx=4)

        ThemedButton(
            filter_row, text="Filter", variant="secondary", width=80, height=32,
            command=self._apply_filter,
        ).pack(side="left", padx=4)

        # Table
        self._q_table = ThemedTable(
            body,
            columns=[
                {"key": "id", "label": "ID", "width": 50},
                {"key": "question_text", "label": "Question", "width": 350},
                {"key": "question_type", "label": "Type", "width": 80},
                {"key": "difficulty", "label": "Diff", "width": 70},
                {"key": "accuracy_rate", "label": "Accuracy", "width": 70},
                {"key": "times_asked", "label": "Asked", "width": 60},
            ],
            data=[],
            on_select=self._on_select_question,
            show_index=False,
            max_height=400,
        )
        self._q_table.pack(fill="x")

        # Stats bar
        self._stats_label = ctk.CTkLabel(
            body, text="0 questions", font=ctk.CTkFont(size=12),
            text_color=_color("text_secondary"),
        )
        self._stats_label.pack(anchor="w", pady=(6, 0))

    def on_show(self):
        super().on_show()
        self._load_questions()

    def _load_questions(self, filters: Optional[dict] = None):
        try:
            qm = self.app.get_engine("questions") if self.app else None
            if not qm:
                return
            questions = qm.get_questions(**(filters or {}))
            if hasattr(questions, "__iter__"):
                data = []
                for q in questions:
                    if isinstance(q, dict):
                        q_copy = dict(q)
                        q_copy["question_text"] = q_copy.get("question_text", "")[:80]
                        q_copy["accuracy_rate"] = f"{q_copy.get('accuracy_rate', 0):.0f}%"
                        data.append(q_copy)
                self._q_table.set_data(data)
                self._stats_label.configure(text=f"{len(data)} questions")
        except Exception:
            pass

    def _on_search(self, query: str):
        self._load_questions()

    def _apply_filter(self):
        self._load_questions()

    def _on_select_question(self, row: dict):
        pass  # Could open detail view

    def _create_question(self):
        if self.app:
            self.app.show_notification("Open question creation form", "info")

    def _import_questions(self):
        if self.app:
            self.app.navigate_to("import")


# ============================================================================
# 5. LearningModePage
# ============================================================================

class LearningModePage(BasePage):
    PAGE_NAME = "learning"
    PAGE_TITLE = "Learning Mode"
    PAGE_ICON = "📖"

    def _build(self):
        self._header("Learning Mode", "Read and absorb content sequentially")

        body = ctk.CTkScrollableFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=24, pady=(4, 16))

        # Topic/subtopic selection
        self._topic_card = ThemedCard(body, title="Select Topic & Subtopic")
        self._topic_card.pack(fill="x", pady=(0, 10))

        self._topic_dd = ThemedDropdown(
            self._topic_card.body, label="Topic", values=["General"],
            command=self._on_topic_change,
        )
        self._topic_dd.pack(fill="x", pady=(0, 6))

        self._subtopic_dd = ThemedDropdown(
            self._topic_card.body, label="Subtopic", values=["Uncategorized"],
        )
        self._subtopic_dd.pack(fill="x", pady=(0, 6))

        ThemedButton(
            self._topic_card.body, text="Start Learning", variant="primary",
            width=160, height=36, command=self._start_learning,
        ).pack(pady=(4, 0))

        # Content reading area (hidden until started)
        self._reading_card = ThemedCard(body, title="Content")
        self._reading_card.pack(fill="x", pady=(0, 10))
        self._reading_card.pack_forget()

        self._progress_bar = ProgressBar(
            self._reading_card.body, label="Progress", value=0.0,
        )
        self._progress_bar.pack(fill="x", pady=(0, 8))

        self._time_est_label = ctk.CTkLabel(
            self._reading_card.body, text="",
            font=ctk.CTkFont(size=12), text_color=_color("text_secondary"),
        )
        self._time_est_label.pack(anchor="w")

        self._content_label = ctk.CTkLabel(
            self._reading_card.body, text="",
            font=ctk.CTkFont(size=14), text_color=_color("text_primary"),
            wraplength=700, justify="left", anchor="nw",
        )
        self._content_label.pack(fill="both", expand=True, pady=(8, 8))

        nav_row = ctk.CTkFrame(self._reading_card.body, fg_color="transparent")
        nav_row.pack(fill="x")

        ThemedButton(
            nav_row, text="← Previous", variant="secondary", width=110, height=34,
            command=self._prev_block,
        ).pack(side="left")

        self._mark_read_btn = ThemedButton(
            nav_row, text="✓ Mark Read", variant="success", width=120, height=34,
            command=self._mark_read,
        )
        self._mark_read_btn.pack(side="left", padx=8)

        self._mark_understood_btn = ThemedButton(
            nav_row, text="💡 Understood", variant="primary", width=120, height=34,
            command=self._mark_understood,
        )
        self._mark_understood_btn.pack(side="left", padx=4)

        ThemedButton(
            nav_row, text="Next →", variant="secondary", width=110, height=34,
            command=self._next_block,
        ).pack(side="right")

        self._blocks: List[dict] = []
        self._current_idx = 0
        self._active_subtopic_id = None

    def on_show(self):
        super().on_show()
        self._refresh_topics()

    def _refresh_topics(self):
        try:
            km = self.app.get_engine("knowledge") if self.app else None
            if km:
                topics = km.get_all_topics()
                if hasattr(topics, "__iter__"):
                    names = [t["name"] for t in topics if isinstance(t, dict)]
                    if names:
                        self._topic_dd.set_values(names, default=names[0])
        except Exception:
            pass

    def _on_topic_change(self, value: str):
        try:
            km = self.app.get_engine("knowledge") if self.app else None
            if not km:
                return
            topics = km.get_all_topics()
            tid = None
            for t in topics:
                if isinstance(t, dict) and t.get("name") == value:
                    tid = t["id"]
                    break
            if tid:
                subs = km.get_subtopics(tid)
                if hasattr(subs, "__iter__"):
                    names = [s["name"] for s in subs if isinstance(s, dict)]
                    if names:
                        self._subtopic_dd.set_values(names, default=names[0])
        except Exception:
            pass

    def _start_learning(self):
        try:
            km = self.app.get_engine("knowledge") if self.app else None
            le = self.app.get_engine("learning") if self.app else None
            if not km or not le:
                return

            # Find subtopic ID
            topics = km.get_all_topics()
            tname = self._topic_dd.get_value()
            sname = self._subtopic_dd.get_value()
            tid = None
            for t in topics:
                if isinstance(t, dict) and t.get("name") == tname:
                    tid = t["id"]
                    break
            if not tid:
                return
            subs = km.get_subtopics(tid)
            sid = None
            for s in subs:
                if isinstance(s, dict) and s.get("name") == sname:
                    sid = s["id"]
                    break
            if not sid:
                return

            self._active_subtopic_id = sid
            blocks = le.get_content_sequence(sid)
            if hasattr(blocks, "data"):
                blocks = blocks.data or []
            if hasattr(blocks, "__iter__"):
                self._blocks = list(blocks)
            else:
                self._blocks = []

            if not self._blocks:
                if self.app:
                    self.app.show_notification("No content in this subtopic.", "warning")
                return

            self._current_idx = 0
            self._reading_card.pack(fill="x", pady=(0, 10))
            self._display_block()
        except Exception as exc:
            if self.app:
                self.app.show_notification(f"Error: {exc}", "error")

    def _display_block(self):
        if not self._blocks or self._current_idx >= len(self._blocks):
            return
        block = self._blocks[self._current_idx]
        text = block.get("content_text", "") if isinstance(block, dict) else str(block)
        self._content_label.configure(text=text)
        pct = (self._current_idx + 1) / len(self._blocks)
        self._progress_bar.set_value(pct)
        self._progress_bar.set_label(f"Block {self._current_idx + 1} / {len(self._blocks)}")

    def _next_block(self):
        if self._current_idx < len(self._blocks) - 1:
            self._current_idx += 1
            self._display_block()

    def _prev_block(self):
        if self._current_idx > 0:
            self._current_idx -= 1
            self._display_block()

    def _mark_read(self):
        if not self._blocks:
            return
        block = self._blocks[self._current_idx]
        bid = block.get("id") if isinstance(block, dict) else None
        if bid:
            try:
                le = self.app.get_engine("learning") if self.app else None
                if le:
                    le.mark_block_read(bid)
            except Exception:
                pass

    def _mark_understood(self):
        if not self._blocks:
            return
        block = self._blocks[self._current_idx]
        bid = block.get("id") if isinstance(block, dict) else None
        if bid:
            try:
                le = self.app.get_engine("learning") if self.app else None
                if le:
                    le.mark_block_understood(bid)
            except Exception:
                pass


# ============================================================================
# 6. BookReaderPage
# ============================================================================

class BookReaderPage(BasePage):
    PAGE_NAME = "reader"
    PAGE_TITLE = "Book Reader"
    PAGE_ICON = "📚"

    def _build(self):
        hdr = self._header("Book Reader", "Read and annotate your books")

        ThemedButton(
            hdr, text="+ Add Book", icon="📂", variant="primary",
            width=130, height=32, command=self._add_book,
        ).pack(side="right")

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=24, pady=(4, 16))

        # Library grid
        self._library_frame = ctk.CTkScrollableFrame(body, fg_color="transparent")
        self._library_frame.pack(fill="both", expand=True)

        # Reader panel (hidden until book opened)
        self._reader_frame = ctk.CTkFrame(body, fg_color="transparent")

        self._page_canvas = ctk.CTkLabel(
            self._reader_frame, text="📄 Select a book to start reading",
            font=ctk.CTkFont(size=16), text_color=_color("text_secondary"),
        )
        self._page_canvas.pack(expand=True)

        nav = ctk.CTkFrame(self._reader_frame, fg_color="transparent")
        nav.pack(fill="x", pady=(8, 0))

        ThemedButton(nav, text="← Prev", variant="secondary", width=80, height=32,
                     command=self._prev_page).pack(side="left")
        self._page_label = ctk.CTkLabel(
            nav, text="Page 0/0", font=ctk.CTkFont(size=13),
            text_color=_color("text_primary"),
        )
        self._page_label.pack(side="left", padx=12)
        ThemedButton(nav, text="Next →", variant="secondary", width=80, height=32,
                     command=self._next_page).pack(side="left")

        ctk.CTkCheckBox(
            nav, text="Marker Mode", variable=self._marker_mode,
            font=ctk.CTkFont(size=12), text_color=_color("text_primary"),
            fg_color=_color("accent_primary"), border_color=_color("border"),
        ).pack(side="left", padx=20)

        ThemedButton(nav, text="Back to Library", variant="ghost", width=130, height=32,
                     command=self._back_to_library).pack(side="right")

        # Marker bindings
        self._page_canvas.bind("<Button-1>", self._on_canvas_press)
        self._page_canvas.bind("<B1-Motion>", self._on_canvas_drag)
        self._page_canvas.bind("<ButtonRelease-1>", self._on_canvas_release)

        self._current_book_id = None
        self._current_page = 1
        self._total_pages = 0
        self._page_image = None
        self._zoom_factor = 1.0
        self._marker_mode = tk.BooleanVar(value=False)
        self._selection_start = None
        self._selection_rect = None

    def on_show(self):
        super().on_show()
        self._refresh_library()

    def _refresh_library(self):
        for w in self._library_frame.winfo_children():
            w.destroy()
        try:
            br = self.app.get_engine("book_reader") if self.app else None
            if not br:
                return
            books = br.get_library()
            if hasattr(books, "__iter__"):
                if not books:
                    ctk.CTkLabel(
                        self._library_frame,
                        text='No books yet. Click "+ Add Book" to get started.',
                        font=ctk.CTkFont(size=14), text_color=_color("text_secondary"),
                    ).pack(pady=30)
                    return
                for b in books:
                    if not isinstance(b, dict):
                        continue
                    self._build_book_card(b)
        except Exception:
            pass

    def _build_book_card(self, book: dict):
        card = ThemedCard(
            self._library_frame,
            title=book.get("title", "Untitled"),
            subtitle=book.get("author", "") or "Unknown Author",
        )
        card.pack(fill="x", pady=4)

        pct = book.get("reading_pct", 0) or 0
        ProgressBar(card.body, label=f"{pct:.0f}% read", value=pct / 100.0,
                    color="accent_success").pack(fill="x")

        btn_row = card.get_footer()
        ThemedButton(
            btn_row, text="Read", variant="primary", width=80, height=28,
            command=lambda bid=book["id"]: self._open_book(bid),
        ).pack(side="left", padx=4)
        ThemedButton(
            btn_row, text="Remove", variant="danger", width=80, height=28,
            command=lambda bid=book["id"]: self._remove_book(bid),
        ).pack(side="left", padx=4)

    def _add_book(self):
        path = tk.filedialog.askopenfilename(
            filetypes=[("PDF Files", "*.pdf"), ("All Files", "*.*")]
        )
        if path:
            try:
                br = self.app.get_engine("book_reader") if self.app else None
                if br:
                    result = br.add_book(path)
                    self._refresh_library()
                    if self.app:
                        self.app.show_notification("Book added to library", "success")
            except Exception as exc:
                if self.app:
                    self.app.show_notification(f"Error: {exc}", "error")

    def _remove_book(self, book_id: int):
        try:
            br = self.app.get_engine("book_reader") if self.app else None
            if br:
                br.remove_book(book_id)
                self._refresh_library()
        except Exception:
            pass

    def _open_book(self, book_id: int):
        try:
            br = self.app.get_engine("book_reader") if self.app else None
            if not br:
                return
            book = br.get_book(book_id)
            if not book or not isinstance(book, dict):
                return
            self._current_book_id = book_id
            self._current_page = book.get("current_page", 1) or 1
            self._total_pages = book.get("total_pages", 0) or 0

            self._library_frame.pack_forget()
            self._reader_frame.pack(fill="both", expand=True)
            self._render_page()
        except Exception as exc:
            if self.app:
                self.app.show_notification(f"Error opening book: {exc}", "error")

    def _on_canvas_press(self, event):
        if not self._marker_mode.get():
            return
        self._selection_start = (event.x, event.y)
        # Create a temporary rectangle if page_canvas was a Canvas,
        # but it's a Label. This is tricky.
        # Let's see if we can use a Canvas instead for the page rendering.

    def _on_canvas_drag(self, event):
        if not self._marker_mode.get() or not self._selection_start:
            return
        # Visual feedback would require a Canvas

    def _on_canvas_release(self, event):
        if not self._marker_mode.get() or not self._selection_start:
            return

        end_x, end_y = event.x, event.y
        start_x, start_y = self._selection_start

        # Simple highlight logic: send coordinates to backend
        try:
            br = self.app.get_engine("book_reader")
            if br and self._current_book_id:
                # Mock coordinates
                pos = {"x": min(start_x, end_x), "y": min(start_y, end_y),
                       "w": abs(end_x - start_x), "h": abs(end_y - start_y)}
                br.add_annotation(
                    self._current_book_id, self._current_page,
                    "highlight", content="User Highlight",
                    position=pos, color="#FFFF00"
                )
                self.app.show_notification("Highlight added", "success")
        except Exception as exc:
            self.app.show_notification(f"Highlight failed: {exc}", "error")

        self._selection_start = None

    def _render_page(self):
        self._page_label.configure(text=f"Page {self._current_page}/{self._total_pages}")
        try:
            br = self.app.get_engine("book_reader") if self.app else None
            if not br:
                return

            br.save_position(self._current_book_id, self._current_page)

            # Use open_book instead of get_page to get metadata and image
            # but since we already have book_id, let's use a more direct way if needed.
            # Actually, get_page returns bytes.
            img_bytes = br.get_page(self._current_book_id, self._current_page)

            if img_bytes and Image:
                img = Image.open(io.BytesIO(img_bytes))
                ctk_img = ctk.CTkImage(light_image=img, dark_image=img, size=(img.width, img.height))
                self._page_canvas.configure(image=ctk_img, text="")
                self._page_image = ctk_img # keep reference
            else:
                self._page_canvas.configure(
                    text=f"📄 Page {self._current_page}\n\n[Could not render PDF page]",
                    image=None
                )
        except Exception as exc:
            print(f"Error rendering page: {exc}")
            self._page_canvas.configure(text=f"Error: {exc}", image=None)

    def _next_page(self):
        if self._current_page < self._total_pages:
            self._current_page += 1
            self._render_page()

    def _prev_page(self):
        if self._current_page > 1:
            self._current_page -= 1
            self._render_page()

    def _back_to_library(self):
        self._reader_frame.pack_forget()
        self._library_frame.pack(fill="both", expand=True)
        self._refresh_library()


# ============================================================================
# 7. FlashcardModePage
# ============================================================================

class FlashcardModePage(BasePage):
    PAGE_NAME = "flashcard"
    PAGE_TITLE = "Flashcard Mode"
    PAGE_ICON = "🃏"

    def _build(self):
        self._header("Flashcard Mode", "Quick recall with flip cards")

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=24, pady=(4, 16))

        # Config panel (shown before start)
        self._config_frame = ctk.CTkFrame(body, fg_color="transparent")
        self._config_frame.pack(fill="both", expand=True)

        ctk.CTkLabel(
            self._config_frame,
            text="Configure your flashcard session, then press Start.",
            font=ctk.CTkFont(size=14), text_color=_color("text_secondary"),
        ).pack(pady=(20, 12))

        ThemedButton(
            self._config_frame, text="Configure & Start", icon="🃏",
            variant="primary", width=200, height=42,
            command=self._open_config,
        ).pack()

        # Session panel (shown during session)
        self._session_frame = ctk.CTkFrame(body, fg_color="transparent")

        self._card_progress = ProgressBar(
            self._session_frame, label="Card 0/0", value=0.0,
        )
        self._card_progress.pack(fill="x", pady=(0, 12))

        self._flashcard = FlashcardWidget(
            self._session_frame, front="", back="",
            on_rate=self._on_rate,
        )
        self._flashcard.pack(expand=True)

        # Summary panel
        self._summary_frame = ctk.CTkFrame(body, fg_color="transparent")
        self._summary_card = ThemedCard(self._summary_frame, title="Session Summary")
        self._summary_card.pack(fill="x")
        self._summary_content = ctk.CTkLabel(
            self._summary_card.body, text="", font=ctk.CTkFont(size=14),
            text_color=_color("text_primary"), justify="left", anchor="nw",
        )
        self._summary_content.pack(fill="x")

        self._cards: list = []
        self._card_idx = 0
        self._session_id = None
        self._know = 0
        self._dont_know = 0
        self._partial = 0

    def _open_config(self):
        topics = []
        max_cards = 0
        try:
            km = self.app.get_engine("knowledge") if self.app else None
            qm = self.app.get_engine("questions") if self.app else None
            if km:
                ts = km.get_all_topics()
                topics = [{"id": t["id"], "name": t["name"]} for t in ts if isinstance(t, dict)]
            if qm:
                max_cards = qm.get_question_count({})
                if hasattr(max_cards, "data"):
                    max_cards = max_cards.data or 0
                max_cards = max_cards if isinstance(max_cards, int) else 0
        except Exception:
            pass

        dialog = FlashcardConfigDialog(
            self.winfo_toplevel(), topics=topics, available_count=max(max_cards, 100),
        )
        if dialog.result:
            self._start_session(dialog.result)

    def _start_session(self, config: dict):
        try:
            fe = self.app.get_engine("flashcard") if self.app else None
            if not fe:
                return
            result = fe.create_flashcard_session(config)
            if hasattr(result, "success") and not result.success:
                if self.app:
                    self.app.show_notification(
                        getattr(result, "error", "Failed to create session"), "error"
                    )
                return
            self._session_id = result.data if hasattr(result, "data") else None
            self._card_idx = 0
            self._know = 0
            self._dont_know = 0
            self._partial = 0

            # Fetch first card
            card = fe.get_next_card(self._session_id)
            if hasattr(card, "data"):
                card = card.data
            if not card:
                if self.app:
                    self.app.show_notification("No cards available.", "warning")
                return

            total = config.get("card_count", 20)
            self._cards_total = total

            self._config_frame.pack_forget()
            self._summary_frame.pack_forget()
            self._session_frame.pack(fill="both", expand=True)

            self._show_card(card)
        except Exception as exc:
            if self.app:
                self.app.show_notification(f"Error: {exc}", "error")

    def _show_card(self, card: dict):
        front = card.get("question_text", card.get("front", ""))
        back = card.get("correct_answer", card.get("back", ""))
        if card.get("explanation"):
            back += f"\n\n{card['explanation']}"
        self._flashcard.set_card(front, back)
        self._card_progress.set_value((self._card_idx + 1) / max(self._cards_total, 1))
        self._card_progress.set_label(f"Card {self._card_idx + 1} / {self._cards_total}")
        self._current_card = card

    def _on_rate(self, rating: str):
        try:
            fe = self.app.get_engine("flashcard") if self.app else None
            if fe and self._session_id:
                qid = self._current_card.get("id", 0)
                fe.rate_card(self._session_id, qid, rating)
        except Exception:
            pass

        if rating == "know":
            self._know += 1
        elif rating == "dont_know":
            self._dont_know += 1
        else:
            self._partial += 1

        self._card_idx += 1

        # Load next card
        try:
            fe = self.app.get_engine("flashcard") if self.app else None
            if fe:
                card = fe.get_next_card(self._session_id)
                if hasattr(card, "data"):
                    card = card.data
                if card:
                    self._show_card(card)
                    return
        except Exception:
            pass

        # No more cards — show summary
        self._show_summary()

    def _show_summary(self):
        self._session_frame.pack_forget()
        self._summary_frame.pack(fill="both", expand=True)

        total = self._know + self._dont_know + self._partial
        total = max(total, 1)
        mastery = (self._know / total) * 100

        text = (
            f"Cards Reviewed: {total}\n\n"
            f"✓ Know: {self._know} ({self._know * 100 // total}%)\n"
            f"✗ Don't Know: {self._dont_know} ({self._dont_know * 100 // total}%)\n"
            f"~ Partial: {self._partial} ({self._partial * 100 // total}%)\n\n"
            f"Mastery: {mastery:.0f}%"
        )
        self._summary_content.configure(text=text)

        footer = self._summary_card.get_footer()
        for w in footer.winfo_children():
            w.destroy()
        ThemedButton(
            footer, text="New Session", variant="primary", width=130, height=34,
            command=self._reset_to_config,
        ).pack(side="left", padx=4)
        ThemedButton(
            footer, text="Dashboard", variant="secondary", width=100, height=34,
            command=lambda: self.app.navigate_to("dashboard") if self.app else None,
        ).pack(side="left", padx=4)

    def _reset_to_config(self):
        self._session_frame.pack_forget()
        self._summary_frame.pack_forget()
        self._config_frame.pack(fill="both", expand=True)


# ============================================================================
# 8. PracticeModePage
# ============================================================================

class PracticeModePage(BasePage):
    PAGE_NAME = "practice"
    PAGE_TITLE = "Practice Mode"
    PAGE_ICON = "✏️"

    def _build(self):
        self._header("Practice Mode", "Test yourself with instant feedback")

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=24, pady=(4, 16))

        # Config
        self._config_frame = ctk.CTkFrame(body, fg_color="transparent")
        self._config_frame.pack(fill="both", expand=True)
        ctk.CTkLabel(
            self._config_frame, text="Configure practice session settings.",
            font=ctk.CTkFont(size=14), text_color=_color("text_secondary"),
        ).pack(pady=(30, 12))
        ThemedButton(
            self._config_frame, text="Configure & Start", icon="✏️",
            variant="primary", width=200, height=42,
            command=self._open_config,
        ).pack()

        # Session
        self._session_frame = ctk.CTkFrame(body, fg_color="transparent")

        top_bar = ctk.CTkFrame(self._session_frame, fg_color="transparent")
        top_bar.pack(fill="x", pady=(0, 8))
        self._q_progress = ProgressBar(top_bar, label="Q 0/0", value=0.0)
        self._q_progress.pack(side="left", fill="x", expand=True, padx=(0, 12))
        self._timer = TimerDisplay(top_bar, seconds=60)
        self._timer.pack(side="right")

        self._accuracy_label = ctk.CTkLabel(
            self._session_frame, text="Accuracy: —",
            font=ctk.CTkFont(size=13), text_color=_color("text_secondary"),
        )
        self._accuracy_label.pack(anchor="w")

        self._question_container = ctk.CTkFrame(self._session_frame, fg_color="transparent")
        self._question_container.pack(fill="both", expand=True, pady=(8, 8))

        # Summary
        self._summary_frame = ctk.CTkFrame(body, fg_color="transparent")
        self._summary_card = ThemedCard(self._summary_frame, title="Practice Results")
        self._summary_card.pack(fill="x")
        self._summary_label = ctk.CTkLabel(
            self._summary_card.body, text="", font=ctk.CTkFont(size=14),
            text_color=_color("text_primary"), justify="left", anchor="nw",
        )
        self._summary_label.pack(fill="x")

        self._session_id = None
        self._q_idx = 0
        self._q_total = 0
        self._correct_count = 0

    def _open_config(self):
        topics = []
        max_q = 0
        try:
            km = self.app.get_engine("knowledge") if self.app else None
            qm = self.app.get_engine("questions") if self.app else None
            if km:
                ts = km.get_all_topics()
                topics = [{"id": t["id"], "name": t["name"]} for t in ts if isinstance(t, dict)]
            if qm:
                max_q = qm.get_question_count({})
                if hasattr(max_q, "data"):
                    max_q = max_q.data or 0
                max_q = max_q if isinstance(max_q, int) else 0
        except Exception:
            pass

        dialog = ExamConfigDialog(
            self.winfo_toplevel(), mode="practice",
            topics=topics, available_count=max(max_q, 100),
        )
        if dialog.result:
            self._start_session(dialog.result)

    def _start_session(self, config: dict):
        try:
            pe = self.app.get_engine("practice") if self.app else None
            if not pe:
                return
            result = pe.create_practice_session(config)
            if hasattr(result, "success") and not result.success:
                if self.app:
                    self.app.show_notification(
                        getattr(result, "error", "Failed"), "error"
                    )
                return
            self._session_id = result.data if hasattr(result, "data") else None
            self._q_idx = 0
            self._q_total = config.get("question_count", 20)
            self._correct_count = 0
            self._timer_sec = config.get("time_per_question", 60)

            self._config_frame.pack_forget()
            self._summary_frame.pack_forget()
            self._session_frame.pack(fill="both", expand=True)

            self._load_next_question()
        except Exception as exc:
            if self.app:
                self.app.show_notification(f"Error: {exc}", "error")

    def _load_next_question(self):
        try:
            pe = self.app.get_engine("practice") if self.app else None
            if not pe:
                return
            q = pe.get_next_question(self._session_id)
            if hasattr(q, "data"):
                q = q.data
            if not q:
                self._show_results()
                return

            self._q_idx += 1
            self._q_progress.set_value(self._q_idx / max(self._q_total, 1))
            self._q_progress.set_label(f"Q {self._q_idx}/{self._q_total}")

            acc = (self._correct_count / max(self._q_idx - 1, 1)) * 100 if self._q_idx > 1 else 0
            self._accuracy_label.configure(text=f"Accuracy: {acc:.0f}%")

            for w in self._question_container.winfo_children():
                w.destroy()

            self._current_question = q
            self._question_widget = QuestionWidget(
                self._question_container,
                question_data=q,
                show_hint_btn=True,
                on_submit=self._on_answer_submit,
            )
            self._question_widget.pack(fill="x")

            if self._timer_sec > 0:
                self._timer.reset(self._timer_sec)
                self._timer.start()
        except Exception:
            pass

    def _on_answer_submit(self, answer: str):
        self._timer.pause()
        try:
            pe = self.app.get_engine("practice") if self.app else None
            if not pe:
                return
            result = pe.submit_answer(
                self._session_id,
                self._current_question.get("id", 0),
                answer,
                self._timer.get_elapsed() if self._timer_sec > 0 else 0,
                None,
            )
            if hasattr(result, "data") and isinstance(result.data, dict):
                is_correct = result.data.get("is_correct", False)
                correct_answer = result.data.get("correct_answer", "")
                explanation = result.data.get("explanation", "")
            else:
                is_correct = False
                correct_answer = self._current_question.get("correct_answer", "")
                explanation = self._current_question.get("explanation", "")

            if is_correct:
                self._correct_count += 1

            self._question_widget.show_feedback(is_correct, correct_answer, explanation)

            # Add "Next" button after feedback
            ThemedButton(
                self._question_container, text="Next Question →",
                variant="primary", width=160, height=36,
                command=self._load_next_question,
            ).pack(pady=(8, 0))
        except Exception:
            pass

    def _show_results(self):
        self._session_frame.pack_forget()
        self._summary_frame.pack(fill="both", expand=True)

        total = max(self._q_idx, 1)
        wrong = total - self._correct_count
        acc = (self._correct_count / total) * 100

        text = (
            f"Score: {self._correct_count}/{total} ({acc:.0f}%)\n\n"
            f"✓ Correct: {self._correct_count}\n"
            f"✗ Wrong: {wrong}\n"
        )
        self._summary_label.configure(text=text)

        footer = self._summary_card.get_footer()
        for w in footer.winfo_children():
            w.destroy()
        ThemedButton(
            footer, text="New Session", variant="primary", width=130, height=34,
            command=self._reset_to_config,
        ).pack(side="left", padx=4)
        ThemedButton(
            footer, text="Dashboard", variant="secondary", width=100, height=34,
            command=lambda: self.app.navigate_to("dashboard") if self.app else None,
        ).pack(side="left", padx=4)

    def _reset_to_config(self):
        self._session_frame.pack_forget()
        self._summary_frame.pack_forget()
        self._config_frame.pack(fill="both", expand=True)


# ============================================================================
# 9. ExamModePage
# ============================================================================

class ExamModePage(BasePage):
    PAGE_NAME = "exam"
    PAGE_TITLE = "Exam Mode"
    PAGE_ICON = "📝"

    def _build(self):
        self._header("Exam Mode", "Strict timed exam simulation")

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=24, pady=(4, 16))

        # Config
        self._config_frame = ctk.CTkFrame(body, fg_color="transparent")
        self._config_frame.pack(fill="both", expand=True)
        ctk.CTkLabel(
            self._config_frame, text="Set up your exam session.",
            font=ctk.CTkFont(size=14), text_color=_color("text_secondary"),
        ).pack(pady=(30, 12))
        ThemedButton(
            self._config_frame, text="Configure & Start", icon="📝",
            variant="primary", width=200, height=42,
            command=self._open_config,
        ).pack()

        # Session
        self._session_frame = ctk.CTkFrame(body, fg_color="transparent")

        top_bar = ctk.CTkFrame(self._session_frame, fg_color="transparent")
        top_bar.pack(fill="x", pady=(0, 8))
        self._q_progress = ProgressBar(top_bar, label="Q 0/0", value=0.0)
        self._q_progress.pack(side="left", fill="x", expand=True, padx=(0, 12))
        self._timer = TimerDisplay(top_bar, seconds=60, on_expire=self._on_timer_expire)
        self._timer.pack(side="right")

        self._question_container = ctk.CTkFrame(self._session_frame, fg_color="transparent")
        self._question_container.pack(fill="both", expand=True, pady=(8, 8))

        nav_row = ctk.CTkFrame(self._session_frame, fg_color="transparent")
        nav_row.pack(fill="x")
        self._next_btn = ThemedButton(
            nav_row, text="Next →", variant="primary", width=100, height=36,
            command=self._next_question,
        )
        self._next_btn.pack(side="left")
        self._submit_btn = ThemedButton(
            nav_row, text="Submit Exam", variant="danger", width=140, height=36,
            command=self._submit_exam,
        )
        self._submit_btn.pack(side="right")

        # Summary
        self._summary_frame = ctk.CTkFrame(body, fg_color="transparent")
        self._summary_card = ThemedCard(self._summary_frame, title="Exam Results")
        self._summary_card.pack(fill="x")
        self._summary_label = ctk.CTkLabel(
            self._summary_card.body, text="", font=ctk.CTkFont(size=14),
            text_color=_color("text_primary"), justify="left", anchor="nw",
        )
        self._summary_label.pack(fill="x")

        self._session_id = None
        self._q_idx = 0
        self._q_total = 0
        self._answers: Dict[int, str] = {}
        self._questions_list: list = []
        self._timer_sec = 60
        self._strict = True

    def _open_config(self):
        topics = []
        max_q = 0
        try:
            km = self.app.get_engine("knowledge") if self.app else None
            qm = self.app.get_engine("questions") if self.app else None
            if km:
                ts = km.get_all_topics()
                topics = [{"id": t["id"], "name": t["name"]} for t in ts if isinstance(t, dict)]
            if qm:
                max_q = qm.get_question_count({})
                if hasattr(max_q, "data"):
                    max_q = max_q.data or 0
                max_q = max_q if isinstance(max_q, int) else 0
        except Exception:
            pass

        dialog = ExamConfigDialog(
            self.winfo_toplevel(), mode="exam",
            topics=topics, max_questions=max(max_q, 100),
        )
        if dialog.result:
            self._start_session(dialog.result)

    def _start_session(self, config: dict):
        try:
            ee = self.app.get_engine("exam") if self.app else None
            if not ee:
                return
            result = ee.create_exam_session(config)
            if hasattr(result, "success") and not result.success:
                if self.app:
                    self.app.show_notification(
                        getattr(result, "error", "Failed"), "error"
                    )
                return
            self._session_id = result.data if hasattr(result, "data") else None
            self._q_idx = 0
            self._q_total = config.get("question_count", 20)
            self._timer_sec = config.get("time_per_question", 60)
            self._strict = config.get("strict_mode", True)
            self._answers = {}

            self._config_frame.pack_forget()
            self._summary_frame.pack_forget()
            self._session_frame.pack(fill="both", expand=True)

            self._load_question()
        except Exception as exc:
            if self.app:
                self.app.show_notification(f"Error: {exc}", "error")

    def _load_question(self):
        try:
            ee = self.app.get_engine("exam") if self.app else None
            if not ee:
                return
            q = ee.get_next_question(self._session_id)
            if hasattr(q, "data"):
                q = q.data
            if not q:
                self._submit_exam()
                return

            self._q_idx += 1
            self._q_progress.set_value(self._q_idx / max(self._q_total, 1))
            self._q_progress.set_label(f"Q {self._q_idx}/{self._q_total}")

            for w in self._question_container.winfo_children():
                w.destroy()

            self._current_question = q
            self._question_widget = QuestionWidget(
                self._question_container,
                question_data=q,
                show_hint_btn=False,
            )
            self._question_widget.pack(fill="x")

            if self._timer_sec > 0:
                self._timer.reset(self._timer_sec)
                self._timer.start()
        except Exception:
            pass

    def _next_question(self):
        self._timer.pause()
        answer = self._question_widget.get_answer() if hasattr(self, "_question_widget") else ""
        qid = self._current_question.get("id", 0) if hasattr(self, "_current_question") else 0
        self._answers[qid] = answer

        try:
            ee = self.app.get_engine("exam") if self.app else None
            if ee:
                ee.submit_answer(
                    self._session_id, qid, answer,
                    self._timer.get_elapsed() if self._timer_sec > 0 else 0, None,
                )
        except Exception:
            pass

        self._load_question()

    def _on_timer_expire(self):
        self._next_question()

    def _submit_exam(self):
        self._timer.pause()
        # Save current answer if any
        if hasattr(self, "_current_question") and hasattr(self, "_question_widget"):
            answer = self._question_widget.get_answer()
            qid = self._current_question.get("id", 0)
            if qid and qid not in self._answers:
                self._answers[qid] = answer
                try:
                    ee = self.app.get_engine("exam") if self.app else None
                    if ee:
                        ee.submit_answer(self._session_id, qid, answer, 0, None)
                except Exception:
                    pass

        # Finalize
        try:
            ee = self.app.get_engine("exam") if self.app else None
            if ee:
                result = ee.submit_exam(self._session_id)
                if hasattr(result, "data") and result.data:
                    self._show_results(result.data)
                else:
                    self._show_results({})
        except Exception:
            self._show_results({})

    def _show_results(self, exam_result):
        self._session_frame.pack_forget()
        self._summary_frame.pack(fill="both", expand=True)

        if isinstance(exam_result, dict):
            score = exam_result.get("score", 0)
            correct = exam_result.get("correct_count", 0)
            wrong = exam_result.get("wrong_count", 0)
            skipped = exam_result.get("skipped_count", 0)
        else:
            score = correct = wrong = skipped = 0

        text = (
            f"Score: {score:.0f}%\n\n"
            f"✓ Correct: {correct}\n"
            f"✗ Wrong: {wrong}\n"
            f"⏭ Skipped: {skipped}\n"
        )
        self._summary_label.configure(text=text)

        footer = self._summary_card.get_footer()
        for w in footer.winfo_children():
            w.destroy()
        ThemedButton(
            footer, text="New Exam", variant="primary", width=120, height=34,
            command=self._reset_to_config,
        ).pack(side="left", padx=4)
        ThemedButton(
            footer, text="Dashboard", variant="secondary", width=100, height=34,
            command=lambda: self.app.navigate_to("dashboard") if self.app else None,
        ).pack(side="left", padx=4)

    def _reset_to_config(self):
        self._session_frame.pack_forget()
        self._summary_frame.pack_forget()
        self._config_frame.pack(fill="both", expand=True)


# ============================================================================
# 10. SettingsPage
# ============================================================================

class SettingsPage(BasePage):
    PAGE_NAME = "settings"
    PAGE_TITLE = "Settings"
    PAGE_ICON = "⚙️"

    def _build(self):
        hdr = self._header("Settings", "Configure your StudyForge preferences")

        ThemedButton(
            hdr, text="Reset Defaults", variant="danger", width=130, height=32,
            command=self._reset_defaults,
        ).pack(side="right")

        scroll = ctk.CTkScrollableFrame(self, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=24, pady=(4, 16))

        self._settings_widgets: Dict[str, Any] = {}

        categories = [
            ("display", "Display", [
                ("theme_mode", "Theme", "dropdown", ["light", "dark"]),
                ("font_size", "Font Size", "number", None),
            ]),
            ("ai", "AI Configuration", [
                ("ai_provider", "AI Provider", "dropdown", ["off", "local", "openai", "claude", "gemini"]),
                ("ai_model", "AI Model", "text", None),
                ("ai_quality", "AI Quality", "dropdown", ["fast", "balanced", "thorough"]),
            ]),
            ("modes", "Study Modes", [
                ("default_timer_sec", "Default Timer (seconds)", "number", None),
                ("default_question_count", "Default Questions/Session", "number", None),
                ("exam_strict_mode", "Exam Strict Mode", "toggle", None),
                ("practice_show_hints", "Show Hints in Practice", "toggle", None),
            ]),
            ("import", "Import", [
                ("import_chunk_size", "PDF Chunk Size (pages)", "number", None),
                ("import_auto_tag", "Auto-Tag on Import", "toggle", None),
            ]),
            ("system", "System", [
                ("backup_frequency_hrs", "Backup Frequency (hours)", "number", None),
                ("backup_max_count", "Max Backups", "number", None),
                ("log_level", "Log Level", "dropdown", ["DEBUG", "INFO", "WARNING", "ERROR"]),
            ]),
        ]

        for cat_key, cat_label, fields in categories:
            card = ThemedCard(scroll, title=cat_label)
            card.pack(fill="x", pady=(0, 10))

            for key, label, ftype, opts in fields:
                current = self._get_setting(key)
                if ftype == "dropdown":
                    w = ThemedDropdown(card.body, label=label, values=opts or [], default=str(current))
                    w.pack(fill="x", pady=2)
                elif ftype == "number":
                    w = ThemedInput(card.body, label=label, value=str(current), input_type="number")
                    w.pack(fill="x", pady=2)
                elif ftype == "text":
                    w = ThemedInput(card.body, label=label, value=str(current))
                    w.pack(fill="x", pady=2)
                elif ftype == "toggle":
                    var = tk.BooleanVar(value=str(current).lower() in ("true", "1", "yes"))
                    ctk.CTkCheckBox(
                        card.body, text=label, variable=var,
                        font=ctk.CTkFont(size=13), text_color=_color("text_primary"),
                        fg_color=_color("accent_primary"), border_color=_color("border"),
                        checkmark_color="#FFFFFF",
                    ).pack(anchor="w", pady=2)
                    w = var
                else:
                    w = None
                if w:
                    self._settings_widgets[key] = (ftype, w)

        # Save button
        ThemedButton(
            scroll, text="Save Settings", icon="💾", variant="primary",
            width=160, height=40, command=self._save_settings,
        ).pack(pady=(8, 16))

    def _get_setting(self, key: str):
        try:
            if self.app and self.app.settings:
                return self.app.settings.get_setting(key)
        except Exception:
            pass
        return DEFAULT_SETTINGS.get(key, {}).get("value", "") if isinstance(DEFAULT_SETTINGS.get(key), dict) else DEFAULT_SETTINGS.get(key, "")

    def _save_settings(self):
        try:
            sm = self.app.settings if self.app else None
            if not sm:
                return
            for key, (ftype, widget) in self._settings_widgets.items():
                if ftype == "dropdown":
                    val = widget.get_value()
                elif ftype in ("number", "text"):
                    val = widget.get_value()
                elif ftype == "toggle":
                    val = str(widget.get()).lower()
                else:
                    continue
                sm.set_setting(key, val)
            if self.app:
                self.app.show_notification("Settings saved", "success")
        except Exception as exc:
            if self.app:
                self.app.show_notification(f"Error: {exc}", "error")

    def _reset_defaults(self):
        dialog = ResetConfirmDialog(self.winfo_toplevel(), reset_mode="settings_only")
        if dialog.result:
            try:
                rm = self.app.get_engine("reset") if self.app else None
                if rm:
                    rm.reset_settings_only()
                    if self.app:
                        self.app.show_notification("Settings reset to defaults", "success")
                    self.on_show()
            except Exception as exc:
                if self.app:
                    self.app.show_notification(f"Error: {exc}", "error")


# ============================================================================
# 11. AnalyticsPage
# ============================================================================

class AnalyticsPage(BasePage):
    PAGE_NAME = "analytics"
    PAGE_TITLE = "Analytics"
    PAGE_ICON = "📈"

    def _build(self):
        hdr = self._header("Analytics", "Detailed performance analysis")

        ThemedButton(
            hdr, text="Export", icon="📤", variant="secondary",
            width=100, height=32, command=self._export,
        ).pack(side="right")

        scroll = ctk.CTkScrollableFrame(self, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=24, pady=(4, 16))

        # Accuracy over time chart
        self._accuracy_chart = ChartWidget(scroll, width=700, height=280)
        self._accuracy_chart.pack(fill="x", pady=(0, 12))

        # Per-topic breakdown table
        self._topic_table_card = ThemedCard(scroll, title="Per-Topic Accuracy")
        self._topic_table_card.pack(fill="x", pady=(0, 12))
        self._topic_table = ThemedTable(
            self._topic_table_card.body,
            columns=[
                {"key": "topic", "label": "Topic", "width": 200},
                {"key": "questions", "label": "Questions", "width": 80},
                {"key": "accuracy", "label": "Accuracy", "width": 80},
                {"key": "mastery", "label": "Mastery", "width": 80},
            ],
            data=[],
            max_height=250,
        )
        self._topic_table.pack(fill="x")

        # Confidence analysis card
        self._conf_card = ThemedCard(scroll, title="Confidence Analysis (I15)")
        self._conf_card.pack(fill="x", pady=(0, 12))
        self._conf_label = ctk.CTkLabel(
            self._conf_card.body, text="Complete exams with confidence rating enabled.",
            font=ctk.CTkFont(size=12), text_color=_color("text_secondary"),
        )
        self._conf_label.pack(fill="x")

        # Mistake patterns card
        self._mistake_card = ThemedCard(scroll, title="Mistake Patterns (I26)")
        self._mistake_card.pack(fill="x", pady=(0, 12))
        self._mistake_label = ctk.CTkLabel(
            self._mistake_card.body, text="Analyzing your mistakes…",
            font=ctk.CTkFont(size=12), text_color=_color("text_secondary"),
        )
        self._mistake_label.pack(fill="x")

        # Learning velocity
        self._velocity_card = ThemedCard(scroll, title="Learning Velocity (I30)")
        self._velocity_card.pack(fill="x", pady=(0, 12))
        self._velocity_label = ctk.CTkLabel(
            self._velocity_card.body, text="Track progress over time.",
            font=ctk.CTkFont(size=12), text_color=_color("text_secondary"),
        )
        self._velocity_label.pack(fill="x")

    def on_show(self):
        super().on_show()
        self._refresh()

    def _refresh(self):
        try:
            db = self.app.get_engine("db") if self.app else None
            if not db:
                return

            # Accuracy chart
            rows = db.fetch_all(
                "SELECT started_at, score FROM exam_sessions "
                "WHERE status='completed' AND score IS NOT NULL "
                "ORDER BY started_at LIMIT 30", ()
            )
            if rows:
                fig, ax = self._accuracy_chart.get_figure()
                if ax:
                    self._accuracy_chart.clear()
                    dates = [r["started_at"][:10] for r in rows]
                    scores = [r["score"] for r in rows]
                    ax.plot(range(len(scores)), scores, marker="o",
                            color=_color("accent_primary"), linewidth=2)
                    ax.set_ylabel("Score %")
                    ax.set_title("Score Over Time")
                    ax.set_ylim(0, 100)
                    self._accuracy_chart.draw()

            # Per-topic
            topic_rows = db.fetch_all(
                "SELECT t.name as topic, COUNT(q.id) as questions, "
                "AVG(q.accuracy_rate) as accuracy, AVG(s.mastery_pct) as mastery "
                "FROM topics t LEFT JOIN subtopics s ON s.topic_id = t.id "
                "LEFT JOIN questions q ON q.subtopic_id = s.id "
                "GROUP BY t.name", ()
            )
            if topic_rows:
                data = []
                for r in topic_rows:
                    data.append({
                        "topic": r["topic"],
                        "questions": r.get("questions", 0) or 0,
                        "accuracy": f"{(r.get('accuracy', 0) or 0):.0f}%",
                        "mastery": f"{(r.get('mastery', 0) or 0):.0f}%",
                    })
                self._topic_table.set_data(data)
        except Exception:
            pass

    def _export(self):
        topics = []
        try:
            km = self.app.get_engine("knowledge") if self.app else None
            if km:
                ts = km.get_all_topics()
                topics = [{"id": t["id"], "name": t["name"]} for t in ts if isinstance(t, dict)]
        except Exception:
            pass
        ExportDialog(self.winfo_toplevel(), topics=topics)


# ============================================================================
# 12. AIGeneratorPage
# ============================================================================

class AIGeneratorPage(BasePage):
    PAGE_NAME = "ai_generator"
    PAGE_TITLE = "AI Generator"
    PAGE_ICON = "🤖"

    def _build(self):
        self._header("AI Question Generator", "Generate questions using AI")

        scroll = ctk.CTkScrollableFrame(self, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=24, pady=(4, 16))

        # Source selection
        src_card = ThemedCard(scroll, title="Source")
        src_card.pack(fill="x", pady=(0, 10))

        self._source_dd = ThemedDropdown(
            src_card.body, label="Generate from",
            values=["Book in Library", "Knowledge Base Content", "Highlighted Text"],
            default="Book in Library",
        )
        self._source_dd.pack(fill="x", pady=(0, 6))

        self._book_dd = ThemedDropdown(
            src_card.body, label="Select Book", values=["(none)"],
        )
        self._book_dd.pack(fill="x", pady=(0, 6))

        # Config
        cfg_card = ThemedCard(scroll, title="Generation Settings")
        cfg_card.pack(fill="x", pady=(0, 10))

        type_frame = ctk.CTkFrame(cfg_card.body, fg_color="transparent")
        type_frame.pack(fill="x", pady=(0, 6))
        self._mcq_var = tk.BooleanVar(value=True)
        self._tf_var = tk.BooleanVar(value=True)
        self._fb_var = tk.BooleanVar(value=True)
        self._sa_var = tk.BooleanVar(value=False)

        for text, var in [("MCQ", self._mcq_var), ("True/False", self._tf_var),
                          ("Fill Blank", self._fb_var), ("Short Answer", self._sa_var)]:
            ctk.CTkCheckBox(
                type_frame, text=text, variable=var,
                font=ctk.CTkFont(size=13), text_color=_color("text_primary"),
                fg_color=_color("accent_primary"), border_color=_color("border"),
                checkmark_color="#FFFFFF",
            ).pack(side="left", padx=6)

        self._count_input = ThemedInput(
            cfg_card.body, label="Number of Questions", value="10", input_type="number",
        )
        self._count_input.pack(fill="x", pady=(0, 6))

        self._diff_dd = ThemedDropdown(
            cfg_card.body, label="Difficulty", values=["easy", "medium", "hard"],
            default="medium",
        )
        self._diff_dd.pack(fill="x", pady=(0, 6))

        # Generate button
        ThemedButton(
            scroll, text="Generate Questions", icon="🤖", variant="primary",
            width=200, height=42, command=self._generate,
        ).pack(pady=(8, 12))

        # Status / progress
        self._status_label = ctk.CTkLabel(
            scroll, text="", font=ctk.CTkFont(size=13),
            text_color=_color("text_secondary"),
        )
        self._status_label.pack(anchor="w")

    def on_show(self):
        super().on_show()
        self._refresh_books()

    def _refresh_books(self):
        try:
            br = self.app.get_engine("book_reader") if self.app else None
            if br:
                books = br.get_library()
                if hasattr(books, "__iter__"):
                    titles = [b["title"] for b in books if isinstance(b, dict)]
                    if titles:
                        self._book_dd.set_values(titles, default=titles[0])
        except Exception:
            pass

    def _generate(self):
        self._status_label.configure(text="Generating questions… Please wait.")

        def run():
            try:
                ai = self.app.get_engine("ai_generator") if self.app else None
                if not ai:
                    self.after(0, lambda: self._status_label.configure(
                        text="AI engine not available. Check settings."
                    ))
                    return

                types = []
                if self._mcq_var.get():
                    types.append("mcq")
                if self._tf_var.get():
                    types.append("true_false")
                if self._fb_var.get():
                    types.append("fill_blank")
                if self._sa_var.get():
                    types.append("short_answer")

                try:
                    count = int(self._count_input.get_value())
                except (ValueError, TypeError):
                    count = 10

                config = {
                    "types": types,
                    "count": count,
                    "difficulty": self._diff_dd.get_value(),
                    "quality": "balanced",
                }

                result = ai.generate_from_book(0, config)

                def show_preview():
                    if hasattr(result, "data") and result.data:
                        dialog = QuestionPreviewDialog(
                            self.winfo_toplevel(), questions=result.data,
                        )
                        if dialog.result:
                            self._status_label.configure(
                                text=f"{len(dialog.result)} questions imported."
                            )
                            if self.app:
                                self.app.show_notification(
                                    f"Imported {len(dialog.result)} questions", "success"
                                )
                        else:
                            self._status_label.configure(text="Generation cancelled.")
                    else:
                        error = getattr(result, "error", "Unknown error")
                        self._status_label.configure(text=f"Generation failed: {error}")

                self.after(0, show_preview)
            except Exception as exc:
                self.after(0, lambda: self._status_label.configure(
                    text=f"Error: {exc}"
                ))

        threading.Thread(target=run, daemon=True).start()


# ============================================================================
# 13. DiagnosticsPage
# ============================================================================

class DiagnosticsPage(BasePage):
    PAGE_NAME = "diagnostics"
    PAGE_TITLE = "Diagnostics"
    PAGE_ICON = "🔧"

    def _build(self):
        hdr = self._header("System Diagnostics", "Check system health")

        ThemedButton(
            hdr, text="Run Diagnostics", icon="🔍", variant="primary",
            width=160, height=32, command=self._run_diagnostics,
        ).pack(side="right", padx=4)

        ThemedButton(
            hdr, text="Run Debug", icon="🐛", variant="secondary",
            width=120, height=32, command=self._run_debug,
        ).pack(side="right", padx=4)

        scroll = ctk.CTkScrollableFrame(self, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=24, pady=(4, 16))

        self._results_frame = ctk.CTkFrame(scroll, fg_color="transparent")
        self._results_frame.pack(fill="both", expand=True)

        ctk.CTkLabel(
            self._results_frame,
            text="Click 'Run Diagnostics' to check system health.",
            font=ctk.CTkFont(size=14), text_color=_color("text_secondary"),
        ).pack(pady=30)

        # System info card
        self._info_card = ThemedCard(scroll, title="System Information")
        self._info_card.pack(fill="x", pady=(10, 10))
        self._info_label = ctk.CTkLabel(
            self._info_card.body, text="", font=ctk.CTkFont(size=12),
            text_color=_color("text_primary"), justify="left", anchor="nw",
        )
        self._info_label.pack(fill="x")

        # Tools buttons
        tools_row = ctk.CTkFrame(scroll, fg_color="transparent")
        tools_row.pack(fill="x", pady=(0, 10))

        ThemedButton(
            tools_row, text="Create Backup", icon="💾", variant="secondary",
            width=150, height=34, command=self._create_backup,
        ).pack(side="left", padx=4)

        ThemedButton(
            tools_row, text="Full Reset", icon="🗑️", variant="danger",
            width=120, height=34, command=self._full_reset,
        ).pack(side="left", padx=4)

        ThemedButton(
            tools_row, text="Data Reset", icon="🔄", variant="danger",
            width=120, height=34, command=self._data_reset,
        ).pack(side="left", padx=4)

    def _run_diagnostics(self):
        for w in self._results_frame.winfo_children():
            w.destroy()

        ctk.CTkLabel(
            self._results_frame, text="Running diagnostics…",
            font=ctk.CTkFont(size=14), text_color=_color("text_secondary"),
        ).pack(pady=10)

        def run():
            try:
                diag = self.app.get_engine("diagnostics") if self.app else None
                if not diag:
                    self.after(0, lambda: self._show_diag_error("Diagnostics engine not available"))
                    return
                result = diag.run_full_diagnostic()
                data = result.data if hasattr(result, "data") else []
                self.after(0, lambda: self._display_results(data or []))
            except Exception as exc:
                self.after(0, lambda: self._show_diag_error(str(exc)))

        threading.Thread(target=run, daemon=True).start()

    def _display_results(self, results: list):
        for w in self._results_frame.winfo_children():
            w.destroy()

        status_icons = {"pass": "✅", "fail": "❌", "warning": "⚠️"}
        status_colors = {
            "pass": "accent_success",
            "fail": "accent_danger",
            "warning": "accent_warning",
        }

        for r in results:
            if isinstance(r, dict):
                status = r.get("status", "pass")
                icon = status_icons.get(status, "❓")
                color = status_colors.get(status, "text_primary")
                msg = r.get("message", "")
                check = r.get("check_name", "")

                row = ctk.CTkFrame(self._results_frame, fg_color="transparent")
                row.pack(fill="x", pady=2)
                ctk.CTkLabel(
                    row, text=f"{icon} [{status.upper()}] {check}: {msg}",
                    font=ctk.CTkFont(size=12),
                    text_color=_color(color), anchor="w",
                ).pack(fill="x")

        if not results:
            ctk.CTkLabel(
                self._results_frame, text="No results returned.",
                font=ctk.CTkFont(size=13), text_color=_color("text_secondary"),
            ).pack(pady=10)

    def _show_diag_error(self, msg: str):
        for w in self._results_frame.winfo_children():
            w.destroy()
        ctk.CTkLabel(
            self._results_frame, text=f"Error: {msg}",
            font=ctk.CTkFont(size=13), text_color=_color("accent_danger"),
        ).pack(pady=10)

    def _run_debug(self):
        if self.app:
            self.app.show_notification("Running debug suite…", "info")
        try:
            debugger = self.app.get_engine("debugger") if self.app else None
            if debugger:
                result = debugger.run_debug_suite()
                if self.app:
                    self.app.show_notification("Debug suite complete", "success")
        except Exception as exc:
            if self.app:
                self.app.show_notification(f"Debug error: {exc}", "error")

    def _create_backup(self):
        try:
            bm = self.app.get_engine("backup") if self.app else None
            if bm:
                result = bm.create_backup("manual")
                if self.app:
                    self.app.show_notification("Backup created successfully", "success")
        except Exception as exc:
            if self.app:
                self.app.show_notification(f"Backup failed: {exc}", "error")

    def _full_reset(self):
        dialog = ResetConfirmDialog(self.winfo_toplevel(), reset_mode="full")
        if dialog.result:
            try:
                rm = self.app.get_engine("reset") if self.app else None
                if rm:
                    rm.full_reset(dialog.result)
                    if self.app:
                        self.app.show_notification("Full reset complete", "success")
            except Exception as exc:
                if self.app:
                    self.app.show_notification(f"Reset error: {exc}", "error")

    def _data_reset(self):
        dialog = ResetConfirmDialog(self.winfo_toplevel(), reset_mode="data_only")
        if dialog.result:
            try:
                rm = self.app.get_engine("reset") if self.app else None
                if rm:
                    rm.reset_data_only(dialog.result)
                    if self.app:
                        self.app.show_notification("Data reset complete", "success")
            except Exception as exc:
                if self.app:
                    self.app.show_notification(f"Reset error: {exc}", "error")


# ============================================================================
# PAGE REGISTRY
# ============================================================================

PAGE_CLASSES = [
    DashboardPage,
    ImportPage,
    KnowledgePage,
    QuestionBankPage,
    LearningModePage,
    BookReaderPage,
    FlashcardModePage,
    PracticeModePage,
    ExamModePage,
    SettingsPage,
    AnalyticsPage,
    AIGeneratorPage,
    DiagnosticsPage,
]

PAGE_MAP: Dict[str, type] = {cls.PAGE_NAME: cls for cls in PAGE_CLASSES}


def get_page_class(name: str):
    """Return the page class for the given page name, or None."""
    return PAGE_MAP.get(name)


def get_all_page_names() -> List[str]:
    """Return ordered list of all page names."""
    return [cls.PAGE_NAME for cls in PAGE_CLASSES]


def get_nav_items() -> List[Dict[str, str]]:
    """Return list of {name, title, icon} for building navigation menus."""
    return [
        {"name": cls.PAGE_NAME, "title": cls.PAGE_TITLE, "icon": cls.PAGE_ICON}
        for cls in PAGE_CLASSES
    ]


# ============================================================================
# END OF MODULE M24 — ui/gui_pages.py
# ============================================================================