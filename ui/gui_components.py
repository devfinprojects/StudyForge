"""
StudyForge — UI: Reusable GUI Components
Module ID: M25
Layer: Presentation (Level 7)
Responsibility: All reusable GUI widgets used across pages and dialogs.
Dependencies: M28 (theme_manager), M03 (constants)

Provides 15 widget classes:
  - ThemedButton, ThemedCard, ThemedInput, ThemedDropdown, ThemedTable
  - ProgressBar, TimerDisplay, QuestionWidget, FlashcardWidget
  - HeatmapWidget, ChartWidget, NotificationToast, ConfirmDialog
  - FilePickerButton, SearchBar

Every widget reads its colours from the theme_manager — never hardcoded.
All widgets support live theme switching via apply_theme() method.
"""

import os
import time
import json
import threading
import traceback
try:
    import tkinter as tk
    from tkinter import filedialog as tk_filedialog
except ImportError:
    tk = None
    tk_filedialog = None

from datetime import datetime
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

try:
    import customtkinter as ctk
except ImportError:
    ctk = None  # Allows import-time checks without crashing

# If ctk is None, create dummy classes to prevent type errors
if ctk is None:
    class DummyCTkButton(tk.Button):
        def __init__(self, *args, **kwargs): super().__init__(*args, **kwargs)
        def configure(self, **kwargs): pass
        def set(self, value): pass
    class DummyCTkFrame(tk.Frame):
        def __init__(self, *args, **kwargs): super().__init__(*args, **kwargs)
        def configure(self, **kwargs): pass
        def pack_forget(self): pass
        def grid_propagate(self, *args): pass
    class DummyCTkLabel(tk.Label):
        def __init__(self, *args, **kwargs): super().__init__(*args, **kwargs)
        def configure(self, **kwargs): pass
    class DummyCTkEntry(tk.Entry):
        def __init__(self, *args, **kwargs): super().__init__(*args, **kwargs)
        def configure(self, **kwargs): pass
        def get(self): return ""
        def delete(self, *args): pass
        def insert(self, *args): pass
    class DummyCTkTextbox(tk.Text):
        def __init__(self, *args, **kwargs): super().__init__(*args, **kwargs)
        def configure(self, **kwargs): pass
        def get(self, *args): return ""
        def delete(self, *args): pass
        def insert(self, *args): pass
    class DummyCTkOptionMenu(tk.OptionMenu):
        def __init__(self, *args, **kwargs): super().__init__(*args, **kwargs)
        def configure(self, **kwargs): pass
        def set(self, value): pass
        def get(self): return ""
    class DummyCTkRadioButton(tk.Radiobutton):
        def __init__(self, *args, **kwargs): super().__init__(*args, **kwargs)
        def configure(self, **kwargs): pass
    class DummyCTkProgressBar(tk.Frame):
        def __init__(self, *args, **kwargs): super().__init__(*args, **kwargs)
        def configure(self, **kwargs): pass
        def set(self, value): pass
    class DummyCTkScrollableFrame(tk.Frame):
        def __init__(self, *args, **kwargs): super().__init__(*args, **kwargs)
        def configure(self, **kwargs): pass
    class DummyCTkToplevel(tk.Toplevel):
        def __init__(self, *args, **kwargs): super().__init__(*args, **kwargs)
        def configure(self, **kwargs): pass
        def title(self, *args): pass
        def geometry(self, *args): pass
        def resizable(self, *args): pass
        def transient(self, *args): pass
        def grab_set(self): pass
        def update_idletasks(self): pass
        def protocol(self, *args): pass
        def wait_window(self): pass
        def destroy(self): pass
        def lift(self): pass
        def place(self, *args, **kwargs): pass
    class DummyCTkFont:
        def __init__(self, *args, **kwargs): pass

    # Create a module-like object
    class DummyCTkModule:
        CTkButton = DummyCTkButton
        CTkFrame = DummyCTkFrame
        CTkLabel = DummyCTkLabel
        CTkEntry = DummyCTkEntry
        CTkTextbox = DummyCTkTextbox
        CTkOptionMenu = DummyCTkOptionMenu
        CTkRadioButton = DummyCTkRadioButton
        CTkProgressBar = DummyCTkProgressBar
        CTkScrollableFrame = DummyCTkScrollableFrame
        CTkToplevel = DummyCTkToplevel
        CTkFont = DummyCTkFont

    ctk = DummyCTkModule()

try:
    from config.constants import (
        QUESTION_TYPES,
        DIFFICULTY_LEVELS,
        SUPPORTED_FORMATS,
    )
except ImportError:
    QUESTION_TYPES = {}
    DIFFICULTY_LEVELS = {}
    SUPPORTED_FORMATS = []

# ---------------------------------------------------------------------------
# Module identity
# ---------------------------------------------------------------------------
MODULE_NAME = "gui_components"

# ---------------------------------------------------------------------------
# Theme access
# ---------------------------------------------------------------------------
from .theme_manager import get_theme_manager


# Fallback theme dict used only if ThemeManager is not yet available.
_FALLBACK_COLORS: Dict[str, str] = {
    "bg_primary": "#ffffff",
    "bg_secondary": "#f5f5f5",
    "bg_card": "#ffffff",
    "text_primary": "#000000",
    "text_secondary": "#333333",
    "accent_primary": "#22c55e",
    "accent_success": "#16a34a",
    "accent_danger": "#dc2626",
    "accent_warning": "#f59e0b",
    "border": "#e0e0e0",
    "input_bg": "#ffffff",
    "input_border": "#d0d0d0",
    "button_primary_bg": "#22c55e",
    "button_primary_text": "#ffffff",
    "scrollbar": "#d1d5db",
    "highlight": "#e5fbe6",
    "code_bg": "#f9fafb",
}


# -----------------------------------------------------------------
# Theme accessor — wired to global ThemeManager singleton
# -----------------------------------------------------------------
_theme_manager = None


def set_theme_manager(tm) -> None:
    """
    Register the theme_manager (M28) instance so every widget can query
    colours at construction and during live theme switches.

    Args:
        tm: An object exposing ``get_color(token) -> str``.
    """
    global _theme_manager
    _theme_manager = tm


def _color(token: str) -> str:
    """
    Return the hex colour for *token* from the active ThemeManager.
    Falls back to the built-in light palette if no theme manager is set.
    """
    global _theme_manager

    # Lazily bind to global ThemeManager if not explicitly injected
    if _theme_manager is None:
        try:
            _theme_manager = get_theme_manager()
        except Exception:
            _theme_manager = None

    if _theme_manager is not None:
        try:
            return _theme_manager.get_color(token)
        except Exception:
            # Fall through to hard-coded palette
            pass
    return _FALLBACK_COLORS.get(token, "#FF00FF")


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _iso_now() -> str:
    return datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S")


def _clamp(value, lo, hi):
    """Clamp *value* between *lo* and *hi*."""
    return max(lo, min(hi, value))


# ============================================================================
# 1.  ThemedButton
# ============================================================================

class ThemedButton(ctk.CTkButton if ctk else object):
    """
    A push-button that automatically picks up the active theme colours.

    Supports three visual variants:
      - ``"primary"``   — accent background, white text
      - ``"success"``   — green background
      - ``"danger"``    — red background
      - ``"secondary"`` — muted / outline style
      - ``"ghost"``     — transparent background, accent text

    Args:
        master:   Parent widget.
        text:     Button label.
        command:  Callback on click.
        variant:  Visual style name.
        icon:     Optional emoji/unicode icon prepended to text.
        width:    Fixed pixel width (0 = auto).
        height:   Fixed pixel height.
        enabled:  Initial enabled state.
        tooltip:  Hover tooltip text.
        **kwargs: Forwarded to CTkButton.
    """

    _VARIANT_MAP = {
        "primary":   ("button_primary_bg", "button_primary_text"),
        "success":   ("accent_success",    "button_primary_text"),
        "danger":    ("accent_danger",     "button_primary_text"),
        "secondary": ("bg_secondary",      "text_primary"),
        "ghost":     ("bg_primary",        "accent_primary"),
    }

    def __init__(
        self,
        master,
        text: str = "",
        command: Optional[Callable] = None,
        variant: str = "primary",
        icon: str = "",
        width: int = 0,
        height: int = 36,
        enabled: bool = True,
        tooltip: str = "",
        **kwargs,
    ):
        self._variant = variant if variant in self._VARIANT_MAP else "primary"
        self._icon = icon
        self._raw_text = text
        self._tooltip_text = tooltip
        self._tooltip_win: Optional[tk.Toplevel] = None

        display_text = f"{icon}  {text}" if icon else text
        bg_token, fg_token = self._VARIANT_MAP[self._variant]

        super().__init__(
            master,
            text=display_text,
            command=command,
            width=width,
            height=height,
            fg_color=_color(bg_token),
            text_color=_color(fg_token),
            hover_color=self._hover_color(bg_token),
            corner_radius=8,
            font=ctk.CTkFont(size=14, weight="bold") if ctk else None,
            **kwargs,
        )

        if not enabled:
            self.configure(state="disabled")

        # Tooltip bindings
        if self._tooltip_text:
            self.bind("<Enter>", self._show_tooltip)
            self.bind("<Leave>", self._hide_tooltip)

    # ---- theme helpers ---------------------------------------------------

    @staticmethod
    def _hover_color(bg_token: str) -> str:
        """Derive a slightly lighter/darker hover colour."""
        base = _color(bg_token)
        try:
            r, g, b = int(base[1:3], 16), int(base[3:5], 16), int(base[5:7], 16)
            factor = 1.15
            r = min(255, int(r * factor))
            g = min(255, int(g * factor))
            b = min(255, int(b * factor))
            return f"#{r:02X}{g:02X}{b:02X}"
        except Exception:
            return base

    def apply_theme(self):
        """Re-apply current theme colours (called on live toggle)."""
        bg_token, fg_token = self._VARIANT_MAP.get(self._variant, ("button_primary_bg", "button_primary_text"))
        self.configure(
            fg_color=_color(bg_token),
            text_color=_color(fg_token),
            hover_color=self._hover_color(bg_token),
        )

    # ---- tooltip ---------------------------------------------------------

    def _show_tooltip(self, _event=None):
        if self._tooltip_win or not self._tooltip_text:
            return
        x = self.winfo_rootx() + 20
        y = self.winfo_rooty() + self.winfo_height() + 5
        self._tooltip_win = tw = tk.Toplevel(self)
        tw.wm_overrideredirect(True)
        tw.wm_geometry(f"+{x}+{y}")
        label = tk.Label(
            tw,
            text=self._tooltip_text,
            background=_color("bg_card"),
            foreground=_color("text_primary"),
            relief="solid",
            borderwidth=1,
            padx=8,
            pady=4,
            font=("Segoe UI", 11),
        )
        label.pack()

    def _hide_tooltip(self, _event=None):
        if self._tooltip_win:
            self._tooltip_win.destroy()
            self._tooltip_win = None

    # ---- public helpers --------------------------------------------------

    def set_enabled(self, enabled: bool):
        """Enable or disable the button."""
        self.configure(state="normal" if enabled else "disabled")

    def set_text(self, text: str):
        """Update the button label, preserving the icon prefix."""
        self._raw_text = text
        display = f"{self._icon}  {text}" if self._icon else text
        self.configure(text=display)


# ============================================================================
# 2.  ThemedCard
# ============================================================================

class ThemedCard(ctk.CTkFrame if ctk else object):
    """
    A rounded-corner container frame styled as a card.

    Provides ``header``, ``body``, and optional ``footer`` zones.

    Args:
        master:       Parent widget.
        title:        Card header text (empty = no header).
        subtitle:     Smaller text below title.
        padx/pady:    Internal padding.
        corner_radius: Rounding.
        show_border:  Whether to draw a visible border.
        **kwargs:     Forwarded to CTkFrame.
    """

    def __init__(
        self,
        master,
        title: str = "",
        subtitle: str = "",
        padx: int = 16,
        pady: int = 12,
        corner_radius: int = 12,
        show_border: bool = True,
        **kwargs,
    ):
        super().__init__(
            master,
            fg_color=_color("bg_card"),
            corner_radius=corner_radius,
            border_width=1 if show_border else 0,
            border_color=_color("border"),
            **kwargs,
        )

        self._title_text = title
        self._subtitle_text = subtitle
        self._padx = padx
        self._pady = pady

        # --- header zone ---
        self._header_frame: Optional[ctk.CTkFrame] = None
        self._title_label: Optional[ctk.CTkLabel] = None
        self._subtitle_label: Optional[ctk.CTkLabel] = None
        if title:
            self._build_header()

        # --- body zone (caller packs their widgets here) ---
        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.pack(fill="both", expand=True, padx=padx, pady=(0, pady))

        # --- footer zone (created on demand) ---
        self._footer_frame: Optional[ctk.CTkFrame] = None

    def _build_header(self):
        self._header_frame = ctk.CTkFrame(self, fg_color="transparent")
        self._header_frame.pack(fill="x", padx=self._padx, pady=(self._pady, 4))

        self._title_label = ctk.CTkLabel(
            self._header_frame,
            text=self._title_text,
            font=ctk.CTkFont(size=16, weight="bold"),
            text_color=_color("text_primary"),
            anchor="w",
        )
        self._title_label.pack(fill="x")

        if self._subtitle_text:
            self._subtitle_label = ctk.CTkLabel(
                self._header_frame,
                text=self._subtitle_text,
                font=ctk.CTkFont(size=12),
                text_color=_color("text_secondary"),
                anchor="w",
            )
            self._subtitle_label.pack(fill="x")

    def get_footer(self) -> ctk.CTkFrame:
        """Return (creating if needed) the footer frame at the bottom."""
        if self._footer_frame is None:
            self._footer_frame = ctk.CTkFrame(self, fg_color="transparent")
            self._footer_frame.pack(fill="x", padx=self._padx, pady=(0, self._pady))
        return self._footer_frame

    def set_title(self, text: str):
        if self._title_label:
            self._title_label.configure(text=text)

    def set_subtitle(self, text: str):
        if self._subtitle_label:
            self._subtitle_label.configure(text=text)

    def apply_theme(self):
        self.configure(fg_color=_color("bg_card"), border_color=_color("border"))
        if self._title_label:
            self._title_label.configure(text_color=_color("text_primary"))
        if self._subtitle_label:
            self._subtitle_label.configure(text_color=_color("text_secondary"))
        # Recursively apply to children that support it.
        for child in self.body.winfo_children():
            if hasattr(child, "apply_theme"):
                child.apply_theme()


# ============================================================================
# 3.  ThemedInput
# ============================================================================

class ThemedInput(ctk.CTkFrame if ctk else object):
    """
    A labelled text entry with built-in validation feedback.

    Args:
        master:      Parent widget.
        label:       Label text above the entry.
        placeholder: Grey hint text when empty.
        value:       Initial value.
        input_type:  ``"text"`` | ``"number"`` | ``"password"`` | ``"multiline"``.
        validator:   Optional ``Callable[[str], bool]`` run on each keystroke.
        required:    If True shows a red asterisk and validates non-empty.
        width:       Entry width.
        height:      Entry height (only for multiline).
        **kwargs:    Forwarded to frame.
    """

    def __init__(
        self,
        master,
        label: str = "",
        placeholder: str = "",
        value: str = "",
        input_type: str = "text",
        validator: Optional[Callable] = None,
        required: bool = False,
        width: int = 300,
        height: int = 36,
        **kwargs,
    ):
        super().__init__(master, fg_color="transparent", **kwargs)
        self._label_text = label
        self._placeholder = placeholder
        self._input_type = input_type
        self._validator = validator
        self._required = required
        self._is_valid = True

        # --- label row ---
        if label:
            label_display = f"{label} *" if required else label
            self._label = ctk.CTkLabel(
                self,
                text=label_display,
                font=ctk.CTkFont(size=13),
                text_color=_color("text_primary"),
                anchor="w",
            )
            self._label.pack(fill="x", pady=(0, 4))
        else:
            self._label = None

        # --- entry / textbox ---
        show_char = "•" if input_type == "password" else ""

        if input_type == "multiline":
            self._entry = ctk.CTkTextbox(
                self,
                width=width,
                height=height,
                fg_color=_color("input_bg"),
                text_color=_color("text_primary"),
                border_color=_color("input_border"),
                border_width=1,
                corner_radius=8,
                font=ctk.CTkFont(size=14),
            )
            self._entry.pack(fill="x")
            if value:
                self._entry.insert("0.0", value)
        else:
            self._entry = ctk.CTkEntry(
                self,
                width=width,
                height=height,
                placeholder_text=placeholder,
                fg_color=_color("input_bg"),
                text_color=_color("text_primary"),
                border_color=_color("input_border"),
                border_width=1,
                corner_radius=8,
                show=show_char if show_char else None,
                font=ctk.CTkFont(size=14),
            )
            self._entry.pack(fill="x")
            if value:
                self._entry.insert(0, value)

        # --- error label ---
        self._error_label = ctk.CTkLabel(
            self,
            text="",
            font=ctk.CTkFont(size=11),
            text_color=_color("accent_danger"),
            anchor="w",
            height=16,
        )
        self._error_label.pack(fill="x")

        # --- validation binding ---
        if input_type != "multiline":
            self._entry.bind("<KeyRelease>", self._on_key)
        else:
            self._entry.bind("<KeyRelease>", self._on_key)

    # ---- public API ------------------------------------------------------

    def get_value(self) -> str:
        """Return the current text content."""
        if self._input_type == "multiline":
            return self._entry.get("0.0", "end").strip()
        return self._entry.get().strip()

    def set_value(self, text: str):
        """Replace the current content."""
        if self._input_type == "multiline":
            self._entry.delete("0.0", "end")
            self._entry.insert("0.0", text)
        else:
            self._entry.delete(0, "end")
            self._entry.insert(0, text)

    def set_error(self, message: str):
        """Show a red validation error below the input."""
        self._is_valid = False
        self._error_label.configure(text=message)
        self._entry.configure(border_color=_color("accent_danger"))

    def clear_error(self):
        """Remove the validation error."""
        self._is_valid = True
        self._error_label.configure(text="")
        self._entry.configure(border_color=_color("input_border"))

    def is_valid(self) -> bool:
        """Return True if the current value passes all validation."""
        self._run_validation()
        return self._is_valid

    def set_enabled(self, enabled: bool):
        state = "normal" if enabled else "disabled"
        self._entry.configure(state=state)

    def apply_theme(self):
        if self._label:
            self._label.configure(text_color=_color("text_primary"))
        self._entry.configure(
            fg_color=_color("input_bg"),
            text_color=_color("text_primary"),
            border_color=_color("input_border") if self._is_valid else _color("accent_danger"),
        )
        self._error_label.configure(text_color=_color("accent_danger"))

    # ---- internal --------------------------------------------------------

    def _on_key(self, _event=None):
        self._run_validation()

    def _run_validation(self):
        val = self.get_value()
        if self._required and not val:
            self.set_error("This field is required")
            return
        if self._input_type == "number":
            try:
                float(val) if val else None
            except ValueError:
                self.set_error("Must be a number")
                return
        if self._validator and val:
            if not self._validator(val):
                self.set_error("Invalid value")
                return
        self.clear_error()


# ============================================================================
# 4.  ThemedDropdown
# ============================================================================

class ThemedDropdown(ctk.CTkFrame if ctk else object):
    """
    A labelled dropdown selector.

    Args:
        master:   Parent widget.
        label:    Label above dropdown.
        values:   List of string options.
        default:  Pre-selected value.
        command:  Callback ``f(selected_value)`` on change.
        width:    Widget width.
        **kwargs: Forwarded to frame.
    """

    def __init__(
        self,
        master,
        label: str = "",
        values: Optional[List[str]] = None,
        default: str = "",
        command: Optional[Callable] = None,
        width: int = 300,
        **kwargs,
    ):
        super().__init__(master, fg_color="transparent", **kwargs)
        self._values = values or []
        self._command = command

        if label:
            self._label = ctk.CTkLabel(
                self,
                text=label,
                font=ctk.CTkFont(size=13),
                text_color=_color("text_primary"),
                anchor="w",
            )
            self._label.pack(fill="x", pady=(0, 4))
        else:
            self._label = None

        initial = default if default in self._values else (self._values[0] if self._values else "")

        self._dropdown = ctk.CTkOptionMenu(
            self,
            values=self._values if self._values else ["—"],
            command=self._on_change,
            width=width,
            height=36,
            fg_color=_color("input_bg"),
            text_color=_color("text_primary"),
            button_color=_color("accent_primary"),
            button_hover_color=self._hover_btn(),
            dropdown_fg_color=_color("bg_card"),
            dropdown_text_color=_color("text_primary"),
            dropdown_hover_color=_color("accent_primary"),
            corner_radius=8,
            font=ctk.CTkFont(size=14),
        )
        if initial:
            self._dropdown.set(initial)
        self._dropdown.pack(fill="x")

    @staticmethod
    def _hover_btn() -> str:
        base = _color("accent_primary")
        try:
            r, g, b = int(base[1:3], 16), int(base[3:5], 16), int(base[5:7], 16)
            return f"#{min(255,int(r*1.2)):02X}{min(255,int(g*1.2)):02X}{min(255,int(b*1.2)):02X}"
        except Exception:
            return base

    def _on_change(self, value: str):
        if self._command:
            self._command(value)

    def get_value(self) -> str:
        return self._dropdown.get()

    def set_value(self, value: str):
        if value in self._values:
            self._dropdown.set(value)

    def set_values(self, values: List[str], default: str = ""):
        self._values = values
        self._dropdown.configure(values=values if values else ["—"])
        if default and default in values:
            self._dropdown.set(default)
        elif values:
            self._dropdown.set(values[0])

    def apply_theme(self):
        if self._label:
            self._label.configure(text_color=_color("text_primary"))
        self._dropdown.configure(
            fg_color=_color("input_bg"),
            text_color=_color("text_primary"),
            button_color=_color("accent_primary"),
            dropdown_fg_color=_color("bg_card"),
            dropdown_text_color=_color("text_primary"),
            dropdown_hover_color=_color("accent_primary"),
        )


# ============================================================================
# 5.  ThemedTable
# ============================================================================

class ThemedTable(ctk.CTkFrame if ctk else object):
    """
    A data table widget with headers, rows, and optional sort/filter.

    Args:
        master:      Parent widget.
        columns:     List of ``{"key": str, "label": str, "width": int}`` dicts.
        data:        List of row dicts.
        on_select:   Callback ``f(row_dict)`` when a row is clicked.
        show_index:  Show row numbers.
        max_height:  Maximum pixel height before scrolling.
        **kwargs:    Forwarded to frame.
    """

    def __init__(
        self,
        master,
        columns: Optional[List[dict]] = None,
        data: Optional[List[dict]] = None,
        on_select: Optional[Callable] = None,
        show_index: bool = False,
        max_height: int = 400,
        **kwargs,
    ):
        super().__init__(master, fg_color=_color("bg_card"), corner_radius=8, **kwargs)
        self._columns = columns or []
        self._data = data or []
        self._on_select = on_select
        self._show_index = show_index
        self._sort_key: Optional[str] = None
        self._sort_asc = True
        self._row_frames: List[ctk.CTkFrame] = []
        self._selected_index: Optional[int] = None

        # --- header ---
        self._header_frame = ctk.CTkFrame(self, fg_color=_color("bg_secondary"), corner_radius=0)
        self._header_frame.pack(fill="x")
        self._build_header()

        # --- scrollable body ---
        self._scroll_frame = ctk.CTkScrollableFrame(
            self,
            fg_color="transparent",
            height=max_height,
            corner_radius=0,
        )
        self._scroll_frame.pack(fill="both", expand=True)

        self._render_rows()

    def _build_header(self):
        for widget in self._header_frame.winfo_children():
            widget.destroy()

        if self._show_index:
            lbl = ctk.CTkLabel(
                self._header_frame, text="#", width=40,
                font=ctk.CTkFont(size=12, weight="bold"),
                text_color=_color("text_secondary"), anchor="w",
            )
            lbl.pack(side="left", padx=(8, 4), pady=6)

        for col in self._columns:
            btn = ctk.CTkButton(
                self._header_frame,
                text=col.get("label", col.get("key", "")),
                width=col.get("width", 120),
                height=28,
                fg_color="transparent",
                text_color=_color("text_secondary"),
                hover_color=_color("bg_card"),
                font=ctk.CTkFont(size=12, weight="bold"),
                anchor="w",
                command=lambda k=col["key"]: self._sort_by(k),
            )
            btn.pack(side="left", padx=4, pady=6)

    def _render_rows(self):
        for frame in self._row_frames:
            frame.destroy()
        self._row_frames.clear()

        for idx, row in enumerate(self._data):
            bg = _color("bg_card") if idx % 2 == 0 else _color("bg_secondary")
            row_frame = ctk.CTkFrame(self._scroll_frame, fg_color=bg, corner_radius=0, height=36)
            row_frame.pack(fill="x", pady=1)
            row_frame.bind("<Button-1>", lambda e, i=idx: self._select_row(i))

            if self._show_index:
                lbl = ctk.CTkLabel(
                    row_frame, text=str(idx + 1), width=40,
                    font=ctk.CTkFont(size=13), text_color=_color("text_secondary"), anchor="w",
                )
                lbl.pack(side="left", padx=(8, 4), pady=4)
                lbl.bind("<Button-1>", lambda e, i=idx: self._select_row(i))

            for col in self._columns:
                cell_val = str(row.get(col["key"], ""))
                lbl = ctk.CTkLabel(
                    row_frame, text=cell_val, width=col.get("width", 120),
                    font=ctk.CTkFont(size=13), text_color=_color("text_primary"), anchor="w",
                )
                lbl.pack(side="left", padx=4, pady=4)
                lbl.bind("<Button-1>", lambda e, i=idx: self._select_row(i))

            self._row_frames.append(row_frame)

    def _select_row(self, index: int):
        # De-highlight previous
        if self._selected_index is not None and self._selected_index < len(self._row_frames):
            prev_bg = _color("bg_card") if self._selected_index % 2 == 0 else _color("bg_secondary")
            self._row_frames[self._selected_index].configure(fg_color=prev_bg)
        # Highlight new
        self._selected_index = index
        self._row_frames[index].configure(fg_color=_color("accent_primary"))
        if self._on_select and index < len(self._data):
            self._on_select(self._data[index])

    def _sort_by(self, key: str):
        if self._sort_key == key:
            self._sort_asc = not self._sort_asc
        else:
            self._sort_key = key
            self._sort_asc = True
        self._data.sort(key=lambda r: str(r.get(key, "")), reverse=not self._sort_asc)
        self._render_rows()

    def set_data(self, data: List[dict]):
        """Replace all rows and re-render."""
        self._data = data
        self._selected_index = None
        self._render_rows()

    def get_selected(self) -> Optional[dict]:
        if self._selected_index is not None and self._selected_index < len(self._data):
            return self._data[self._selected_index]
        return None

    def apply_theme(self):
        self.configure(fg_color=_color("bg_card"))
        self._header_frame.configure(fg_color=_color("bg_secondary"))
        self._render_rows()


# ============================================================================
# 6.  ProgressBar
# ============================================================================

class ProgressBar(ctk.CTkFrame if ctk else object):
    """
    Horizontal progress bar with label and percentage text.

    Args:
        master:    Parent widget.
        label:     Left-side label.
        value:     Initial value 0.0–1.0.
        color:     Bar fill colour token.
        height:    Bar height.
        show_pct:  Show percentage text on right.
        **kwargs:  Forwarded to frame.
    """

    def __init__(
        self,
        master,
        label: str = "",
        value: float = 0.0,
        color: str = "accent_primary",
        height: int = 18,
        show_pct: bool = True,
        **kwargs,
    ):
        super().__init__(master, fg_color="transparent", **kwargs)
        self._color_token = color
        self._show_pct = show_pct

        top_row = ctk.CTkFrame(self, fg_color="transparent")
        top_row.pack(fill="x")

        self._label = ctk.CTkLabel(
            top_row, text=label, font=ctk.CTkFont(size=12),
            text_color=_color("text_secondary"), anchor="w",
        )
        self._label.pack(side="left")

        self._pct_label = ctk.CTkLabel(
            top_row, text="0%", font=ctk.CTkFont(size=12),
            text_color=_color("text_secondary"), anchor="e",
        )
        if show_pct:
            self._pct_label.pack(side="right")

        self._bar = ctk.CTkProgressBar(
            self,
            height=height,
            progress_color=_color(color),
            fg_color=_color("bg_secondary"),
            corner_radius=height // 2,
        )
        self._bar.pack(fill="x", pady=(4, 0))
        self.set_value(value)

    def set_value(self, value: float):
        """Set progress between 0.0 and 1.0."""
        value = _clamp(value, 0.0, 1.0)
        self._bar.set(value)
        if self._show_pct:
            self._pct_label.configure(text=f"{int(value * 100)}%")

    def set_label(self, text: str):
        self._label.configure(text=text)

    def set_color(self, token: str):
        self._color_token = token
        self._bar.configure(progress_color=_color(token))

    def apply_theme(self):
        self._label.configure(text_color=_color("text_secondary"))
        self._pct_label.configure(text_color=_color("text_secondary"))
        self._bar.configure(
            progress_color=_color(self._color_token),
            fg_color=_color("bg_secondary"),
        )


# ============================================================================
# 7.  TimerDisplay
# ============================================================================

class TimerDisplay(ctk.CTkFrame if ctk else object):
    """
    Countdown timer widget showing MM:SS, with start/pause/reset controls.

    Args:
        master:     Parent widget.
        seconds:    Initial countdown seconds.
        on_expire:  Callback when timer reaches 0.
        auto_start: Start immediately on construction.
        show_controls: Show start/pause/reset buttons.
        **kwargs:   Forwarded to frame.
    """

    def __init__(
        self,
        master,
        seconds: int = 60,
        on_expire: Optional[Callable] = None,
        auto_start: bool = False,
        show_controls: bool = False,
        **kwargs,
    ):
        super().__init__(master, fg_color="transparent", **kwargs)
        self._total = seconds
        self._remaining = seconds
        self._on_expire = on_expire
        self._running = False
        self._timer_id: Optional[str] = None

        # display
        self._time_label = ctk.CTkLabel(
            self,
            text=self._format(seconds),
            font=ctk.CTkFont(size=28, weight="bold"),
            text_color=_color("text_primary"),
        )
        self._time_label.pack()

        if show_controls:
            ctrl = ctk.CTkFrame(self, fg_color="transparent")
            ctrl.pack(pady=(4, 0))
            ThemedButton(ctrl, text="▶", command=self.start, variant="success", width=40, height=28).pack(side="left", padx=2)
            ThemedButton(ctrl, text="⏸", command=self.pause, variant="secondary", width=40, height=28).pack(side="left", padx=2)
            ThemedButton(ctrl, text="↺", command=self.reset, variant="secondary", width=40, height=28).pack(side="left", padx=2)

        if auto_start:
            self.start()

    @staticmethod
    def _format(seconds: int) -> str:
        s = max(0, seconds)
        return f"{s // 60:02d}:{s % 60:02d}"

    def start(self):
        if not self._running:
            self._running = True
            self._tick()

    def pause(self):
        self._running = False
        if self._timer_id:
            self.after_cancel(self._timer_id)
            self._timer_id = None

    def reset(self, seconds: Optional[int] = None):
        self.pause()
        self._remaining = seconds if seconds is not None else self._total
        self._update_display()

    def get_remaining(self) -> int:
        return self._remaining

    def get_elapsed(self) -> int:
        return self._total - self._remaining

    def _tick(self):
        if not self._running:
            return
        self._remaining -= 1
        self._update_display()
        if self._remaining <= 0:
            self._running = False
            if self._on_expire:
                self._on_expire()
            return
        self._timer_id = self.after(1000, self._tick)

    def _update_display(self):
        self._time_label.configure(text=self._format(self._remaining))
        # Colour warning when < 25% time remaining
        if self._remaining <= self._total * 0.25:
            self._time_label.configure(text_color=_color("accent_danger"))
        elif self._remaining <= self._total * 0.5:
            self._time_label.configure(text_color=_color("accent_warning"))
        else:
            self._time_label.configure(text_color=_color("text_primary"))

    def apply_theme(self):
        self._update_display()


# ============================================================================
# 8.  QuestionWidget
# ============================================================================

class QuestionWidget(ctk.CTkFrame if ctk else object):
    """
    Renders any question type with appropriate input controls.

    Supports: mcq, true_false, fill_blank, short_answer, match.

    Args:
        master:        Parent widget.
        question_data: Dict with keys: question_type, question_text,
                       options (JSON list), hint, difficulty.
        show_hint_btn: Whether to show a "Hint" button.
        on_submit:     Callback ``f(user_answer: str)``.
        read_only:     If True, inputs are disabled (for review screens).
        **kwargs:      Forwarded to frame.
    """

    def __init__(
        self,
        master,
        question_data: Optional[dict] = None,
        show_hint_btn: bool = False,
        on_submit: Optional[Callable] = None,
        read_only: bool = False,
        **kwargs,
    ):
        super().__init__(master, fg_color=_color("bg_card"), corner_radius=12, **kwargs)
        self._data = question_data or {}
        self._on_submit = on_submit
        self._read_only = read_only
        self._selected_answer: Optional[str] = None
        self._radio_var = tk.StringVar(value="")
        self._match_vars: List[tk.StringVar] = []
        self._hint_shown = False

        self._build_ui(show_hint_btn)

    def _build_ui(self, show_hint_btn: bool):
        q_type = self._data.get("question_type", "mcq")
        q_text = self._data.get("question_text", "No question loaded.")
        difficulty = self._data.get("difficulty", "medium")
        options = self._data.get("options", [])
        if isinstance(options, str):
            try:
                options = json.loads(options)
            except (json.JSONDecodeError, TypeError):
                options = []

        # --- difficulty badge ---
        diff_colors = {"easy": "accent_success", "medium": "accent_warning", "hard": "accent_danger"}
        badge_frame = ctk.CTkFrame(self, fg_color="transparent")
        badge_frame.pack(fill="x", padx=16, pady=(12, 0))
        ctk.CTkLabel(
            badge_frame,
            text=f"  {difficulty.upper()}  ",
            font=ctk.CTkFont(size=11, weight="bold"),
            fg_color=_color(diff_colors.get(difficulty, "accent_primary")),
            corner_radius=4,
            text_color="#FFFFFF",
        ).pack(side="left")

        type_labels = {"mcq": "Multiple Choice", "true_false": "True / False",
                       "fill_blank": "Fill in the Blank", "short_answer": "Short Answer",
                       "match": "Match the Following"}
        ctk.CTkLabel(
            badge_frame, text=type_labels.get(q_type, q_type),
            font=ctk.CTkFont(size=11), text_color=_color("text_secondary"),
        ).pack(side="left", padx=8)

        # --- question text ---
        ctk.CTkLabel(
            self, text=q_text, font=ctk.CTkFont(size=15),
            text_color=_color("text_primary"), wraplength=700, anchor="w", justify="left",
        ).pack(fill="x", padx=16, pady=(12, 8))

        # --- answer area ---
        self._answer_frame = ctk.CTkFrame(self, fg_color="transparent")
        self._answer_frame.pack(fill="x", padx=16, pady=(0, 8))

        if q_type == "mcq":
            self._build_mcq(options)
        elif q_type == "true_false":
            self._build_true_false()
        elif q_type == "fill_blank":
            self._build_fill_blank()
        elif q_type == "short_answer":
            self._build_short_answer()
        elif q_type == "match":
            self._build_match(options)

        # --- bottom bar (hint + submit) ---
        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.pack(fill="x", padx=16, pady=(0, 12))

        if show_hint_btn and self._data.get("hint"):
            self._hint_label = ctk.CTkLabel(
                bottom, text="", font=ctk.CTkFont(size=12),
                text_color=_color("accent_warning"), anchor="w", wraplength=500,
            )
            self._hint_label.pack(side="left", fill="x", expand=True)
            ThemedButton(
                bottom, text="💡 Hint", variant="secondary", width=80, height=30,
                command=self._show_hint,
            ).pack(side="left", padx=(8, 0))
        else:
            self._hint_label = None

        if self._on_submit and not self._read_only:
            ThemedButton(
                bottom, text="Submit", variant="primary", width=100, height=34,
                command=self._submit,
            ).pack(side="right")

    # ---- builders per question type --------------------------------------

    def _build_mcq(self, options: list):
        self._radio_var.set("")
        for opt in options:
            opt_text = opt if isinstance(opt, str) else str(opt)
            rb = ctk.CTkRadioButton(
                self._answer_frame,
                text=opt_text,
                variable=self._radio_var,
                value=opt_text,
                font=ctk.CTkFont(size=14),
                text_color=_color("text_primary"),
                fg_color=_color("accent_primary"),
                hover_color=_color("accent_primary"),
                border_color=_color("border"),
            )
            rb.pack(fill="x", pady=4)
            if self._read_only:
                rb.configure(state="disabled")

    def _build_true_false(self):
        self._radio_var.set("")
        for val in ("True", "False"):
            rb = ctk.CTkRadioButton(
                self._answer_frame,
                text=val,
                variable=self._radio_var,
                value=val,
                font=ctk.CTkFont(size=14),
                text_color=_color("text_primary"),
                fg_color=_color("accent_primary"),
                hover_color=_color("accent_primary"),
                border_color=_color("border"),
            )
            rb.pack(fill="x", pady=4)
            if self._read_only:
                rb.configure(state="disabled")

    def _build_fill_blank(self):
        self._fill_entry = ctk.CTkEntry(
            self._answer_frame,
            placeholder_text="Type your answer…",
            height=36, font=ctk.CTkFont(size=14),
            fg_color=_color("input_bg"),
            text_color=_color("text_primary"),
            border_color=_color("input_border"),
        )
        self._fill_entry.pack(fill="x", pady=4)
        if self._read_only:
            self._fill_entry.configure(state="disabled")

    def _build_short_answer(self):
        self._short_textbox = ctk.CTkTextbox(
            self._answer_frame,
            height=80, font=ctk.CTkFont(size=14),
            fg_color=_color("input_bg"),
            text_color=_color("text_primary"),
            border_color=_color("input_border"),
            border_width=1, corner_radius=8,
        )
        self._short_textbox.pack(fill="x", pady=4)
        if self._read_only:
            self._short_textbox.configure(state="disabled")

    def _build_match(self, options: list):
        """Build matching pairs using dropdowns."""
        pairs_data = {}
        if isinstance(options, dict):
            pairs_data = options
        elif isinstance(options, str):
            try:
                pairs_data = json.loads(options)
            except Exception:
                pairs_data = {}

        left_items = pairs_data.get("left_items", [])
        right_items = pairs_data.get("right_items", [])

        self._match_vars.clear()
        for left in left_items:
            row = ctk.CTkFrame(self._answer_frame, fg_color="transparent")
            row.pack(fill="x", pady=2)
            ctk.CTkLabel(
                row, text=str(left), font=ctk.CTkFont(size=14),
                text_color=_color("text_primary"), width=200, anchor="w",
            ).pack(side="left")
            var = tk.StringVar(value="")
            self._match_vars.append(var)
            ctk.CTkOptionMenu(
                row, values=right_items if right_items else ["—"],
                variable=var, width=200,
                fg_color=_color("input_bg"),
                text_color=_color("text_primary"),
                button_color=_color("accent_primary"),
            ).pack(side="left", padx=8)

    # ---- actions ---------------------------------------------------------

    def _show_hint(self):
        if self._hint_label and not self._hint_shown:
            self._hint_shown = True
            self._hint_label.configure(text=f"💡 {self._data.get('hint', '')}")

    def _submit(self):
        answer = self.get_answer()
        if self._on_submit:
            self._on_submit(answer)

    # ---- public API ------------------------------------------------------

    def get_answer(self) -> str:
        """Return the user's current answer as a string."""
        q_type = self._data.get("question_type", "mcq")
        if q_type in ("mcq", "true_false"):
            return self._radio_var.get()
        elif q_type == "fill_blank":
            return getattr(self, "_fill_entry", ctk.CTkEntry(self)).get().strip()
        elif q_type == "short_answer":
            tb = getattr(self, "_short_textbox", None)
            return tb.get("0.0", "end").strip() if tb else ""
        elif q_type == "match":
            pairs = [v.get() for v in self._match_vars]
            return json.dumps(pairs)
        return ""

    def show_feedback(self, is_correct: bool, correct_answer: str, explanation: str = ""):
        """
        Display visual feedback after submission.

        Args:
            is_correct:     Whether the user's answer was right.
            correct_answer: The correct answer text.
            explanation:    Explanation text.
        """
        fb_frame = ctk.CTkFrame(self, fg_color="transparent")
        fb_frame.pack(fill="x", padx=16, pady=(0, 12))

        icon = "✓ Correct!" if is_correct else "✗ Wrong"
        color = "accent_success" if is_correct else "accent_danger"

        ctk.CTkLabel(
            fb_frame, text=icon, font=ctk.CTkFont(size=16, weight="bold"),
            text_color=_color(color),
        ).pack(anchor="w")

        if not is_correct:
            ctk.CTkLabel(
                fb_frame, text=f"Correct answer: {correct_answer}",
                font=ctk.CTkFont(size=13), text_color=_color("text_primary"),
                wraplength=700, anchor="w", justify="left",
            ).pack(fill="x", pady=(4, 0))

        if explanation:
            ctk.CTkLabel(
                fb_frame, text=f"Explanation: {explanation}",
                font=ctk.CTkFont(size=12), text_color=_color("text_secondary"),
                wraplength=700, anchor="w", justify="left",
            ).pack(fill="x", pady=(4, 0))

    def apply_theme(self):
        self.configure(fg_color=_color("bg_card"))


# ============================================================================
# 9.  FlashcardWidget
# ============================================================================

class FlashcardWidget(ctk.CTkFrame if ctk else object):
    """
    A flip-card widget showing front (question) and back (answer).

    Click or press Space to flip. Three rating buttons on the back.

    Args:
        master:    Parent widget.
        front:     Front-side text.
        back:      Back-side text.
        on_rate:   Callback ``f(rating: str)`` with "know"/"dont_know"/"partial".
        **kwargs:  Forwarded to frame.
    """

    def __init__(
        self,
        master,
        front: str = "",
        back: str = "",
        on_rate: Optional[Callable] = None,
        **kwargs,
    ):
        super().__init__(
            master, fg_color=_color("bg_card"), corner_radius=16,
            width=500, height=320, **kwargs,
        )
        self.pack_propagate(False)
        self._front_text = front
        self._back_text = back
        self._on_rate = on_rate
        self._flipped = False

        # --- front face ---
        self._front_frame = ctk.CTkFrame(self, fg_color="transparent")
        self._front_label = ctk.CTkLabel(
            self._front_frame, text=front, font=ctk.CTkFont(size=18),
            text_color=_color("text_primary"), wraplength=460,
            justify="center",
        )
        self._front_label.pack(expand=True)
        ctk.CTkLabel(
            self._front_frame, text="Click or press Space to flip",
            font=ctk.CTkFont(size=11), text_color=_color("text_secondary"),
        ).pack(side="bottom", pady=8)
        self._front_frame.pack(fill="both", expand=True)

        # --- back face (hidden initially) ---
        self._back_frame = ctk.CTkFrame(self, fg_color="transparent")
        self._back_label = ctk.CTkLabel(
            self._back_frame, text=back, font=ctk.CTkFont(size=18),
            text_color=_color("accent_primary"), wraplength=460,
            justify="center",
        )
        self._back_label.pack(expand=True)

        # rating buttons
        rate_row = ctk.CTkFrame(self._back_frame, fg_color="transparent")
        rate_row.pack(side="bottom", pady=12)
        ThemedButton(rate_row, text="✓ Know", variant="success", width=100, height=34,
                     command=lambda: self._rate("know")).pack(side="left", padx=6)
        ThemedButton(rate_row, text="~ Partial", variant="secondary", width=100, height=34,
                     command=lambda: self._rate("partial")).pack(side="left", padx=6)
        ThemedButton(rate_row, text="✗ Don't Know", variant="danger", width=100, height=34,
                     command=lambda: self._rate("dont_know")).pack(side="left", padx=6)

        # bindings
        self.bind("<Button-1>", lambda e: self.flip())
        self._front_label.bind("<Button-1>", lambda e: self.flip())
        self.bind("<space>", lambda e: self.flip())
        self.focus_set()

    def flip(self):
        """Toggle between front and back faces."""
        if self._flipped:
            self._back_frame.pack_forget()
            self._front_frame.pack(fill="both", expand=True)
        else:
            self._front_frame.pack_forget()
            self._back_frame.pack(fill="both", expand=True)
        self._flipped = not self._flipped

    def set_card(self, front: str, back: str):
        """Load new card content and reset to front face."""
        self._front_text = front
        self._back_text = back
        self._front_label.configure(text=front)
        self._back_label.configure(text=back)
        if self._flipped:
            self.flip()
        self.focus_set()

    def _rate(self, rating: str):
        if self._on_rate:
            self._on_rate(rating)

    def apply_theme(self):
        self.configure(fg_color=_color("bg_card"))
        self._front_label.configure(text_color=_color("text_primary"))
        self._back_label.configure(text_color=_color("accent_primary"))


# ============================================================================
# 10. HeatmapWidget
# ============================================================================

class HeatmapWidget(ctk.CTkFrame if ctk else object):
    """
    A colour-coded grid showing mastery per topic / subtopic.

    Data format: ``{topic_name: {subtopic_name: mastery_pct_0_100, ...}, ...}``

    Colour mapping:
      - red   : < 40 %
      - yellow : 40–70 %
      - green  : > 70 %

    Args:
        master:  Parent widget.
        data:    Nested dict of topic→subtopic→pct.
        **kwargs: Forwarded to frame.
    """

    def __init__(self, master, data: Optional[dict] = None, **kwargs):
        super().__init__(master, fg_color=_color("bg_card"), corner_radius=12, **kwargs)
        self._data = data or {}
        self._build()

    def _build(self):
        for w in self.winfo_children():
            w.destroy()

        ctk.CTkLabel(
            self, text="Knowledge Heatmap", font=ctk.CTkFont(size=15, weight="bold"),
            text_color=_color("text_primary"),
        ).pack(anchor="w", padx=12, pady=(10, 6))

        if not self._data:
            ctk.CTkLabel(
                self, text="No data yet. Complete some study sessions.",
                font=ctk.CTkFont(size=12), text_color=_color("text_secondary"),
            ).pack(padx=12, pady=8)
            return

        grid = ctk.CTkFrame(self, fg_color="transparent")
        grid.pack(fill="both", expand=True, padx=12, pady=(0, 10))

        row_idx = 0
        for topic, subtopics in self._data.items():
            ctk.CTkLabel(
                grid, text=topic, font=ctk.CTkFont(size=12, weight="bold"),
                text_color=_color("text_primary"), anchor="w",
            ).grid(row=row_idx, column=0, sticky="w", padx=(0, 8), pady=2)

            col_idx = 1
            for sub, pct in subtopics.items():
                color = self._pct_color(pct)
                cell = ctk.CTkFrame(grid, fg_color=color, width=60, height=28, corner_radius=4)
                cell.grid(row=row_idx, column=col_idx, padx=2, pady=2)
                cell.grid_propagate(False)
                ctk.CTkLabel(
                    cell, text=f"{int(pct)}%", font=ctk.CTkFont(size=10),
                    text_color="#FFFFFF",
                ).place(relx=0.5, rely=0.5, anchor="center")
                col_idx += 1
            row_idx += 1

    @staticmethod
    def _pct_color(pct: float) -> str:
        if pct < 40:
            return "#E74C3C"
        elif pct < 70:
            return "#F39C12"
        return "#27AE60"

    def set_data(self, data: dict):
        self._data = data
        self._build()

    def apply_theme(self):
        self.configure(fg_color=_color("bg_card"))
        self._build()


# ============================================================================
# 11. ChartWidget
# ============================================================================

class ChartWidget(ctk.CTkFrame if ctk else object):
    """
    Embeds a matplotlib chart inside a CTk frame.

    Usage:
        cw = ChartWidget(parent, width=500, height=300)
        fig, ax = cw.get_figure()
        ax.bar([...], [...])
        cw.draw()

    Args:
        master:  Parent widget.
        width:   Pixel width.
        height:  Pixel height.
        **kwargs: Forwarded to frame.
    """

    def __init__(self, master, width: int = 500, height: int = 300, **kwargs):
        super().__init__(master, fg_color=_color("bg_card"), corner_radius=12, **kwargs)
        self._width = width
        self._height = height
        self._fig = None
        self._ax = None
        self._canvas = None
        self._init_matplotlib()

    def _init_matplotlib(self):
        try:
            import matplotlib
            matplotlib.use("Agg")
            from matplotlib.figure import Figure
            from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

            dpi = 100
            self._fig = Figure(figsize=(self._width / dpi, self._height / dpi), dpi=dpi)
            self._fig.patch.set_facecolor(_color("bg_card"))
            self._ax = self._fig.add_subplot(111)
            self._style_axes()

            self._canvas = FigureCanvasTkAgg(self._fig, master=self)
            self._canvas.get_tk_widget().pack(fill="both", expand=True, padx=4, pady=4)
        except ImportError:
            ctk.CTkLabel(
                self, text="matplotlib not available",
                font=ctk.CTkFont(size=12), text_color=_color("text_secondary"),
            ).pack(expand=True)

    def _style_axes(self):
        if self._ax is None:
            return
        bg = _color("bg_card")
        fg = _color("text_primary")
        self._ax.set_facecolor(bg)
        self._ax.tick_params(colors=fg, which="both")
        self._ax.xaxis.label.set_color(fg)
        self._ax.yaxis.label.set_color(fg)
        self._ax.title.set_color(fg)
        for spine in self._ax.spines.values():
            spine.set_color(_color("border"))

    def get_figure(self):
        """Return (fig, ax) tuple for caller to draw on."""
        return self._fig, self._ax

    def draw(self):
        """Refresh the canvas after modifying fig/ax."""
        if self._canvas:
            self._fig.tight_layout()
            self._canvas.draw()

    def clear(self):
        """Clear the axes for a fresh plot."""
        if self._ax:
            self._ax.clear()
            self._style_axes()

    def apply_theme(self):
        self.configure(fg_color=_color("bg_card"))
        if self._fig:
            self._fig.patch.set_facecolor(_color("bg_card"))
            self._style_axes()
            # Only draw if canvas exists and is valid
            if self._canvas and hasattr(self._canvas, 'draw'):
                try:
                    self._canvas.draw()
                except Exception:
                    pass


# ============================================================================
# 12. NotificationToast
# ============================================================================

class NotificationToast:
    """
    Shows a temporary overlay notification that auto-dismisses.

    Args:
        master:    Root window.
        message:   Notification text.
        msg_type:  ``"info"`` | ``"success"`` | ``"warning"`` | ``"error"``.
        duration:  Milliseconds before auto-dismiss.
    """

    _TYPE_TOKENS = {
        "info":    "accent_primary",
        "success": "accent_success",
        "warning": "accent_warning",
        "error":   "accent_danger",
    }

    _TYPE_ICONS = {
        "info": "ℹ️",
        "success": "✅",
        "warning": "⚠️",
        "error": "❌",
    }

    def __init__(
        self,
        master,
        message: str = "",
        msg_type: str = "info",
        duration: int = 3000,
    ):
        self._master = master
        self._message = message
        self._type = msg_type
        self._duration = duration
        self._frame: Optional[ctk.CTkFrame] = None
        self._show()

    def _show(self):
        color_token = self._TYPE_TOKENS.get(self._type, "accent_primary")
        icon = self._TYPE_ICONS.get(self._type, "")

        self._frame = ctk.CTkFrame(
            self._master,
            fg_color=_color(color_token),
            corner_radius=10,
            height=44,
        )
        self._frame.place(relx=0.5, rely=0.0, anchor="n", y=10)
        self._frame.lift()

        ctk.CTkLabel(
            self._frame,
            text=f" {icon}  {self._message} ",
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color="#FFFFFF",
        ).pack(padx=16, pady=8)

        # auto-dismiss
        self._frame.after(self._duration, self._dismiss)

    def _dismiss(self):
        if self._frame and self._frame.winfo_exists():
            self._frame.destroy()
            self._frame = None

    def dismiss(self):
        """Manually dismiss the toast."""
        self._dismiss()


# ============================================================================
# 13. ConfirmDialog
# ============================================================================

class ConfirmDialog:
    """
    A modal Yes/No confirmation dialog.

    Args:
        master:  Parent window.
        title:   Dialog title.
        message: Confirmation question.
        confirm_text: Text on confirm button.
        cancel_text:  Text on cancel button.
        confirm_variant: Button variant for confirm.
        require_input:   If set, user must type this string to enable confirm.

    Usage:
        result = ConfirmDialog(root, "Delete?", "Are you sure?").result
        # result is True (confirmed) or False (cancelled)
    """

    def __init__(
        self,
        master,
        title: str = "Confirm",
        message: str = "Are you sure?",
        confirm_text: str = "Yes",
        cancel_text: str = "Cancel",
        confirm_variant: str = "danger",
        require_input: str = "",
    ):
        self.result: bool = False
        self._require = require_input

        self._dialog = ctk.CTkToplevel(master)
        self._dialog.title(title)
        self._dialog.geometry("420x260")
        self._dialog.resizable(False, False)
        self._dialog.configure(fg_color=_color("bg_primary"))
        self._dialog.transient(master)
        self._dialog.grab_set()

        # centre on parent
        self._dialog.update_idletasks()
        px = master.winfo_rootx() + (master.winfo_width() // 2) - 210
        py = master.winfo_rooty() + (master.winfo_height() // 2) - 130
        self._dialog.geometry(f"+{px}+{py}")

        # message
        ctk.CTkLabel(
            self._dialog, text=message, font=ctk.CTkFont(size=14),
            text_color=_color("text_primary"), wraplength=380, justify="center",
        ).pack(pady=(24, 12), padx=20)

        # optional typed confirmation
        self._confirm_btn_ref = None
        if require_input:
            ctk.CTkLabel(
                self._dialog,
                text=f'Type "{require_input}" to confirm:',
                font=ctk.CTkFont(size=12),
                text_color=_color("text_secondary"),
            ).pack(pady=(4, 4))
            self._input_var = tk.StringVar()
            entry = ctk.CTkEntry(
                self._dialog, textvariable=self._input_var, width=200,
                fg_color=_color("input_bg"), text_color=_color("text_primary"),
                border_color=_color("input_border"),
            )
            entry.pack(pady=(0, 12))
            self._input_var.trace_add("write", self._check_input)

        # buttons
        btn_frame = ctk.CTkFrame(self._dialog, fg_color="transparent")
        btn_frame.pack(pady=(8, 16))

        ThemedButton(
            btn_frame, text=cancel_text, variant="secondary", width=100, height=36,
            command=self._cancel,
        ).pack(side="left", padx=8)

        self._confirm_btn_ref = ThemedButton(
            btn_frame, text=confirm_text, variant=confirm_variant, width=100, height=36,
            command=self._confirm,
            enabled=not bool(require_input),
        )
        self._confirm_btn_ref.pack(side="left", padx=8)

        self._dialog.protocol("WM_DELETE_WINDOW", self._cancel)
        self._dialog.wait_window()

    def _check_input(self, *_args):
        if self._confirm_btn_ref:
            match = self._input_var.get() == self._require
            self._confirm_btn_ref.set_enabled(match)

    def _confirm(self):
        if self._require:
            if hasattr(self, "_input_var") and self._input_var.get() != self._require:
                return
        self.result = True
        self._dialog.destroy()

    def _cancel(self):
        self.result = False
        self._dialog.destroy()


# ============================================================================
# 14. FilePickerButton
# ============================================================================

class FilePickerButton(ctk.CTkFrame if ctk else object):
    """
    A button that opens a file-picker dialog and displays the selected path.

    Args:
        master:       Parent widget.
        label:        Button label.
        filetypes:    List of (label, pattern) tuples for filter.
        on_select:    Callback ``f(file_path: str)``.
        multiple:     Allow selecting multiple files.
        select_dir:   Select a directory instead of file.
        **kwargs:     Forwarded to frame.
    """

    def __init__(
        self,
        master,
        label: str = "Select File",
        filetypes: Optional[List[tuple]] = None,
        on_select: Optional[Callable] = None,
        multiple: bool = False,
        select_dir: bool = False,
        **kwargs,
    ):
        super().__init__(master, fg_color="transparent", **kwargs)
        self._on_select = on_select
        self._multiple = multiple
        self._select_dir = select_dir
        self._selected_path: str = ""

        if filetypes is None:
            filetypes = [
                ("All Supported", " ".join(f"*.{f}" for f in SUPPORTED_FORMATS) if SUPPORTED_FORMATS else "*.*"),
                ("PDF Files", "*.pdf"),
                ("Excel Files", "*.xlsx *.xls"),
                ("CSV Files", "*.csv"),
                ("Text Files", "*.txt"),
                ("Markdown", "*.md"),
                ("JSON", "*.json"),
                ("All Files", "*.*"),
            ]
        self._filetypes = filetypes

        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x")

        ThemedButton(
            row, text=f"📂  {label}", variant="secondary", width=140, height=34,
            command=self._pick,
        ).pack(side="left")

        self._path_label = ctk.CTkLabel(
            row, text="No file selected", font=ctk.CTkFont(size=12),
            text_color=_color("text_secondary"), anchor="w",
        )
        self._path_label.pack(side="left", padx=12, fill="x", expand=True)

    def _pick(self):
        if self._select_dir:
            path = tk_filedialog.askdirectory()
        elif self._multiple:
            paths = tk_filedialog.askopenfilenames(filetypes=self._filetypes)
            path = ";".join(paths) if paths else ""
        else:
            path = tk_filedialog.askopenfilename(filetypes=self._filetypes)

        if path:
            self._selected_path = path
            display = os.path.basename(path) if not self._multiple else path[:80]
            self._path_label.configure(text=display, text_color=_color("text_primary"))
            if self._on_select:
                self._on_select(path)

    def get_path(self) -> str:
        return self._selected_path

    def apply_theme(self):
        token = "text_primary" if self._selected_path else "text_secondary"
        self._path_label.configure(text_color=_color(token))


# ============================================================================
# 15. SearchBar
# ============================================================================

class SearchBar(ctk.CTkFrame if ctk else object):
    """
    A search input with debounced callback and clear button.

    Args:
        master:        Parent widget.
        placeholder:   Placeholder hint.
        on_search:     Callback ``f(query: str)`` fired after debounce.
        debounce_ms:   Milliseconds to wait after last keystroke.
        width:         Input width.
        **kwargs:      Forwarded to frame.
    """

    def __init__(
        self,
        master,
        placeholder: str = "Search…",
        on_search: Optional[Callable] = None,
        debounce_ms: int = 300,
        width: int = 300,
        **kwargs,
    ):
        super().__init__(master, fg_color="transparent", **kwargs)
        self._on_search = on_search
        self._debounce_ms = debounce_ms
        self._timer_id: Optional[str] = None

        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x")

        ctk.CTkLabel(
            row, text="🔍", font=ctk.CTkFont(size=16),
            text_color=_color("text_secondary"),
        ).pack(side="left", padx=(0, 4))

        self._entry = ctk.CTkEntry(
            row, width=width, height=36,
            placeholder_text=placeholder,
            fg_color=_color("input_bg"),
            text_color=_color("text_primary"),
            border_color=_color("input_border"),
            border_width=1, corner_radius=8,
            font=ctk.CTkFont(size=14),
        )
        self._entry.pack(side="left", fill="x", expand=True)
        self._entry.bind("<KeyRelease>", self._on_key)

        self._clear_btn = ThemedButton(
            row, text="✕", variant="ghost", width=32, height=32,
            command=self.clear,
        )
        self._clear_btn.pack(side="left", padx=(4, 0))

    def _on_key(self, _event=None):
        if self._timer_id:
            self.after_cancel(self._timer_id)
        self._timer_id = self.after(self._debounce_ms, self._fire_search)

    def _fire_search(self):
        query = self._entry.get().strip()
        if self._on_search:
            self._on_search(query)

    def get_query(self) -> str:
        return self._entry.get().strip()

    def clear(self):
        self._entry.delete(0, "end")
        if self._on_search:
            self._on_search("")

    def set_query(self, text: str):
        self._entry.delete(0, "end")
        self._entry.insert(0, text)

    def apply_theme(self):
        self._entry.configure(
            fg_color=_color("input_bg"),
            text_color=_color("text_primary"),
            border_color=_color("input_border"),
        )


# ============================================================================
# Module-level apply_theme_all helper
# ============================================================================

def apply_theme_recursive(widget):
    """
    Recursively apply the current theme to *widget* and all its descendants.

    Any widget with an ``apply_theme()`` method will have it called.
    """
    if hasattr(widget, "apply_theme"):
        try:
            widget.apply_theme()
        except Exception:
            pass
    try:
        for child in widget.winfo_children():
            apply_theme_recursive(child)
    except Exception:
        pass


# ============================================================================
# END OF MODULE M25 — ui/gui_components.py
# ============================================================================