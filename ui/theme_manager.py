"""
StudyForge Theme Manager Module (M28)
=======================================
Light/dark theme engine for the GUI. Manages color tokens,
theme toggling, and recursive widget styling.

Dependencies: M03 (constants), M32 (logger)
              M02 (settings_manager) - partial, injected later
Layer: Foundation (Level 2)

Features:
- 18 color tokens for light and dark themes
- Toggle between themes via button or Ctrl+T
- Recursive application to all widgets
- Fallback magenta color for unknown tokens
- Loads theme from settings on startup
- Works without settings manager (defaults to dark)

Author: StudyForge Team
Version: 1.3.0
"""

# ============================================================
# STANDARD LIBRARY IMPORTS
# ============================================================
from typing import Any, Dict, List, Optional, Tuple


# ============================================================
# STUDYFORGE IMPORTS (Level 0-1)
# ============================================================
from config.constants import (
    MODULE_NAMES,
    THEME_COLORS,
    THEME_FALLBACK_COLOR,
    ThemeModes,
)
from tools.logger import get_logger, Result


# ============================================================
# MODULE IDENTITY
# ============================================================
MODULE_NAME = "theme_manager"
MODULE_ID = "M28"


# ============================================================
# FONT DEFINITIONS
# ============================================================

FONT_FAMILIES = {
    "primary": "Segoe UI",
    "secondary": "Arial",
    "monospace": "Consolas",
    "fallback": "Helvetica",
}

# Font size multipliers relative to base font size
FONT_SIZE_SCALES = {
    "h1": 2.0,
    "h2": 1.6,
    "h3": 1.3,
    "h4": 1.1,
    "body": 1.0,
    "small": 0.85,
    "tiny": 0.75,
    "code": 0.95,
}


# ============================================================
# ICON DEFINITIONS (Unicode characters for theme toggle)
# ============================================================

THEME_ICONS = {
    ThemeModes.LIGHT.value: "☀️",   # Sun for light mode
    ThemeModes.DARK.value: "🌙",    # Moon for dark mode
}


# ============================================================
# THEME MANAGER CLASS
# ============================================================

class ThemeManager:
    """
    Manages the visual theme (light/dark) for the StudyForge GUI.

    Provides color tokens that all UI components read from instead
    of hardcoding colors. Supports toggling between light and dark
    themes with instant application to all visible widgets.

    The theme manager can operate without a settings manager
    (defaults to dark theme). When a settings manager is injected,
    it reads/writes the theme preference to persistent storage.

    Usage:
        theme = ThemeManager()
        theme.load_theme("dark")

        bg_color = theme.get_color("bg_primary")
        text_color = theme.get_color("text_primary")

        theme.toggle_theme()  # Switches to opposite theme
    """

    def __init__(self) -> None:
        """
        Initialize ThemeManager with dark theme as default.

        Settings manager is injected later via init_settings()
        once it becomes available during startup.
        """
        self._logger = get_logger()
        self._logger.debug(MODULE_NAME, "__init__", "Initializing Theme Manager")

        # Current theme mode
        self._current_mode: str = ThemeModes.DARK.value

        # Current color palette (cached for performance)
        self._current_colors: Dict[str, str] = dict(THEME_COLORS[self._current_mode])

        # Settings manager reference (injected later)
        self._settings_manager = None

        # Base font size
        self._base_font_size: int = 14

        # List of registered widgets for theme updates
        self._registered_widgets: List[Any] = []

        # Callback functions to invoke on theme change
        self._on_change_callbacks: List[callable] = []

        self._logger.debug(
            MODULE_NAME,
            "__init__",
            f"Theme Manager initialized with default: {self._current_mode}"
        )

    # --------------------------------------------------------
    # INITIALIZATION
    # --------------------------------------------------------

    def init_settings(self, settings_manager) -> None:
        """
        Inject the settings manager for persistent theme storage.

        Called during startup after settings manager is available.
        Reads the saved theme preference and applies it.

        Args:
            settings_manager: Instance of SettingsManager (M02).
        """
        self._logger.debug(
            MODULE_NAME,
            "init_settings",
            "Injecting settings manager"
        )

        self._settings_manager = settings_manager

        # Load saved theme preference
        try:
            saved_theme = settings_manager.get_setting("theme_mode")
            if saved_theme and saved_theme in ThemeModes.all_values():
                self.load_theme(saved_theme)
            else:
                self._logger.warning(
                    MODULE_NAME,
                    "init_settings",
                    f"Invalid saved theme '{saved_theme}', using default"
                )

            # Load saved font size
            saved_font = settings_manager.get_setting("font_size")
            if saved_font is not None:
                try:
                    self._base_font_size = int(saved_font)
                except (ValueError, TypeError):
                    self._logger.warning(
                        MODULE_NAME,
                        "init_settings",
                        f"Invalid font size '{saved_font}', using default 14"
                    )

        except Exception as e:
            self._logger.log_exception(
                MODULE_NAME,
                "init_settings",
                "Error loading theme from settings",
                e
            )

    def load_theme(self, mode: str) -> Result:
        """
        Load a specific theme mode.

        Updates the cached color palette to the specified mode.
        Does NOT apply to widgets (call apply_to_all for that).

        Args:
            mode: Theme mode string - "light" or "dark".

        Returns:
            Result: success=True if theme loaded.
        """
        self._logger.debug(
            MODULE_NAME,
            "load_theme",
            f"Loading theme: {mode}"
        )

        # Validate mode
        if mode not in ThemeModes.all_values():
            self._logger.warning(
                MODULE_NAME,
                "load_theme",
                f"Invalid theme mode: '{mode}'. Defaulting to dark."
            )
            mode = ThemeModes.DARK.value

        # Verify color definitions exist for this mode
        if mode not in THEME_COLORS:
            self._logger.error(
                MODULE_NAME,
                "load_theme",
                f"No color definitions for mode: {mode}"
            )
            return Result(
                success=False,
                error=f"No color definitions for mode: {mode}",
                error_code="VALIDATION_ERROR"
            )

        # Update current state
        old_mode = self._current_mode
        self._current_mode = mode
        self._current_colors = dict(THEME_COLORS[mode])

        self._logger.info(
            MODULE_NAME,
            "load_theme",
            f"Theme loaded: {old_mode} → {mode}"
        )

        return Result(
            success=True,
            data={
                "mode": mode,
                "previous": old_mode,
                "token_count": len(self._current_colors),
            }
        )

    # --------------------------------------------------------
    # THEME TOGGLE
    # --------------------------------------------------------

    def toggle_theme(self) -> Result:
        """
        Switch between light and dark themes.

        Process:
        1. Determine opposite theme
        2. Load the new theme colors
        3. Save preference to settings (if settings manager available)
        4. Invoke all registered change callbacks
        5. Return result with new mode

        Returns:
            Result: success=True with data containing new mode.

        Side Effects:
            - Updates cached colors
            - Writes to settings database (if settings manager available)
            - Invokes on_change callbacks
        """
        self._logger.debug(MODULE_NAME, "toggle_theme", "Toggling theme")

        # Determine new mode
        if self._current_mode == ThemeModes.DARK.value:
            new_mode = ThemeModes.LIGHT.value
        else:
            new_mode = ThemeModes.DARK.value

        # Load new theme
        load_result = self.load_theme(new_mode)
        if not load_result.success:
            return load_result

        # Save to settings if available
        if self._settings_manager is not None:
            try:
                self._settings_manager.set_setting("theme_mode", new_mode)
                self._logger.debug(
                    MODULE_NAME,
                    "toggle_theme",
                    f"Theme preference saved: {new_mode}"
                )
            except Exception as e:
                self._logger.warning(
                    MODULE_NAME,
                    "toggle_theme",
                    f"Failed to save theme preference: {str(e)}"
                )

        # Invoke change callbacks
        self._invoke_callbacks(new_mode)

        self._logger.info(
            MODULE_NAME,
            "toggle_theme",
            f"Theme toggled to: {new_mode}"
        )

        return Result(
            success=True,
            data={
                "mode": new_mode,
                "previous": load_result.data["previous"],
            }
        )

    # --------------------------------------------------------
    # COLOR ACCESS
    # --------------------------------------------------------

    def get_color(self, token: str) -> str:
        """
        Get the current color value for a theme token.

        If the token is not found, returns the fallback color
        (magenta #FF00FF) for high visibility during development.

        Args:
            token: Color token name (e.g., "bg_primary", "text_primary").

        Returns:
            Hex color string (e.g., "#1A1A2E").
        """
        color = self._current_colors.get(token)

        if color is None:
            self._logger.warning(
                MODULE_NAME,
                "get_color",
                f"Unknown theme token: '{token}'. Using fallback color."
            )
            return THEME_FALLBACK_COLOR

        return color

    def get_colors(self, *tokens: str) -> Dict[str, str]:
        """
        Get multiple color values at once.

        Args:
            *tokens: Variable number of token name strings.

        Returns:
            Dict mapping token names to hex color strings.
        """
        return {token: self.get_color(token) for token in tokens}

    def get_theme_dict(self) -> Dict[str, str]:
        """
        Get all current theme colors as a dictionary.

        Returns:
            Dict mapping all token names to hex color strings.
        """
        return dict(self._current_colors)

    def get_all_tokens(self) -> List[str]:
        """
        Get list of all available color token names.

        Returns:
            List of token name strings.
        """
        return list(self._current_colors.keys())

    # --------------------------------------------------------
    # FONT ACCESS
    # --------------------------------------------------------

    def get_font(
        self,
        scale: str = "body",
        bold: bool = False,
        family: str = "primary"
    ) -> Tuple[str, int, str]:
        """
        Get a font tuple for CustomTkinter widgets.

        Args:
            scale: Font scale name from FONT_SIZE_SCALES.
                  Options: h1, h2, h3, h4, body, small, tiny, code.
            bold: Whether to use bold weight.
            family: Font family name from FONT_FAMILIES.
                   Options: primary, secondary, monospace, fallback.

        Returns:
            Tuple of (family_name, size, weight) for CTk font parameter.
            Example: ("Segoe UI", 14, "bold")
        """
        # Get font family
        font_family = FONT_FAMILIES.get(family, FONT_FAMILIES["fallback"])

        # Calculate size from scale
        multiplier = FONT_SIZE_SCALES.get(scale, 1.0)
        font_size = int(self._base_font_size * multiplier)

        # Weight
        weight = "bold" if bold else "normal"

        return (font_family, font_size, weight)

    def get_font_size(self, scale: str = "body") -> int:
        """
        Get calculated font size for a given scale.

        Args:
            scale: Font scale name from FONT_SIZE_SCALES.

        Returns:
            Integer font size in pixels.
        """
        multiplier = FONT_SIZE_SCALES.get(scale, 1.0)
        return int(self._base_font_size * multiplier)

    def set_base_font_size(self, size: int) -> None:
        """
        Set the base font size.

        All scaled fonts are recalculated from this base.

        Args:
            size: Base font size in pixels (8-32 range).
        """
        if 8 <= size <= 32:
            self._base_font_size = size
            self._logger.debug(
                MODULE_NAME,
                "set_base_font_size",
                f"Base font size set to: {size}"
            )
        else:
            self._logger.warning(
                MODULE_NAME,
                "set_base_font_size",
                f"Font size {size} out of range (8-32). Ignored."
            )

    # --------------------------------------------------------
    # WIDGET STYLING
    # --------------------------------------------------------

    def apply_to_widget(self, widget, widget_type: str = "frame") -> None:
        """
        Apply current theme colors to a single widget.

        Detects widget type and applies appropriate color tokens.
        Handles cases where widget doesn't support certain configure options.

        Args:
            widget: CustomTkinter widget instance.
            widget_type: Type hint for styling.
                        Options: frame, button, label, entry, textbox,
                                card, sidebar, header.
        """
        try:
            style_map = self._get_widget_style(widget_type)

            for prop, color_token in style_map.items():
                try:
                    color_value = self.get_color(color_token)
                    widget.configure(**{prop: color_value})
                except Exception:
                    # Widget may not support this property - skip silently
                    pass

        except Exception as e:
            self._logger.debug(
                MODULE_NAME,
                "apply_to_widget",
                f"Could not style widget: {str(e)}"
            )

    def apply_to_all(self, root) -> None:
        """
        Recursively apply theme to all widgets in the window.

        Walks the widget tree starting from root and applies
        appropriate styling to each widget based on its type.

        Args:
            root: Root CTk window or frame to start from.
        """
        self._logger.debug(
            MODULE_NAME,
            "apply_to_all",
            "Applying theme to all widgets"
        )

        try:
            self._recursive_apply(root)
            self._logger.debug(
                MODULE_NAME,
                "apply_to_all",
                "Theme applied to all widgets"
            )
        except Exception as e:
            self._logger.log_exception(
                MODULE_NAME,
                "apply_to_all",
                "Error applying theme recursively",
                e
            )

    def _recursive_apply(self, widget) -> None:
        """
        Recursively walk widget tree and apply theme.

        Args:
            widget: Current widget to style.
        """
        # Determine widget type from class name
        widget_class = type(widget).__name__.lower()
        widget_type = self._detect_widget_type(widget_class)

        # Apply style to this widget
        self.apply_to_widget(widget, widget_type)

        # Process children
        try:
            children = widget.winfo_children()
            for child in children:
                self._recursive_apply(child)
        except Exception:
            # Widget may not support winfo_children
            pass

    def _detect_widget_type(self, class_name: str) -> str:
        """
        Detect the styling category from a widget's class name.

        Args:
            class_name: Lowercase class name of the widget.

        Returns:
            Widget type string for styling lookup.
        """
        if "button" in class_name:
            return "button"
        elif "label" in class_name:
            return "label"
        elif "entry" in class_name:
            return "entry"
        elif "textbox" in class_name or "text" in class_name:
            return "textbox"
        elif "frame" in class_name:
            return "frame"
        elif "scrollbar" in class_name:
            return "scrollbar"
        elif "optionmenu" in class_name or "dropdown" in class_name:
            return "dropdown"
        elif "checkbox" in class_name or "check" in class_name:
            return "checkbox"
        elif "switch" in class_name:
            return "switch"
        elif "slider" in class_name or "scale" in class_name:
            return "slider"
        elif "progressbar" in class_name or "progress" in class_name:
            return "progressbar"
        elif "tabview" in class_name or "tab" in class_name:
            return "tab"
        elif "scrollableframe" in class_name:
            return "scrollable_frame"
        else:
            return "frame"

    def _get_widget_style(self, widget_type: str) -> Dict[str, str]:
        """
        Get the color property mapping for a widget type.

        Maps widget configure properties to theme token names.

        Args:
            widget_type: Widget type string.

        Returns:
            Dict mapping configure property names to theme token names.
        """
        styles = {
            "frame": {
                "fg_color": "bg_primary",
            },
            "card": {
                "fg_color": "bg_card",
                "border_color": "border",
            },
            "sidebar": {
                "fg_color": "sidebar_bg",
            },
            "header": {
                "fg_color": "bg_secondary",
            },
            "button": {
                "fg_color": "button_primary_bg",
                "text_color": "button_primary_text",
                "hover_color": "accent_primary",
            },
            "label": {
                "text_color": "text_primary",
                "fg_color": "transparent",
            },
            "entry": {
                "fg_color": "input_bg",
                "text_color": "text_primary",
                "border_color": "input_border",
                "placeholder_text_color": "text_secondary",
            },
            "textbox": {
                "fg_color": "input_bg",
                "text_color": "text_primary",
                "border_color": "input_border",
                "scrollbar_button_color": "scrollbar",
            },
            "dropdown": {
                "fg_color": "input_bg",
                "text_color": "text_primary",
                "button_color": "accent_primary",
                "dropdown_fg_color": "bg_card",
                "dropdown_text_color": "text_primary",
                "dropdown_hover_color": "accent_primary",
            },
            "checkbox": {
                "fg_color": "accent_primary",
                "text_color": "text_primary",
                "border_color": "border",
                "hover_color": "accent_primary",
            },
            "switch": {
                "progress_color": "accent_primary",
                "text_color": "text_primary",
                "button_color": "text_primary",
            },
            "slider": {
                "fg_color": "bg_secondary",
                "progress_color": "accent_primary",
                "button_color": "accent_primary",
            },
            "progressbar": {
                "fg_color": "bg_secondary",
                "progress_color": "accent_primary",
            },
            "scrollbar": {
                "fg_color": "bg_primary",
                "button_color": "scrollbar",
            },
            "scrollable_frame": {
                "fg_color": "bg_primary",
                "scrollbar_button_color": "scrollbar",
            },
            "tab": {
                "fg_color": "bg_primary",
                "segmented_button_selected_color": "accent_primary",
                "segmented_button_unselected_color": "bg_secondary",
            },
        }

        return styles.get(widget_type, styles["frame"])

    # --------------------------------------------------------
    # CALLBACK MANAGEMENT
    # --------------------------------------------------------

    def on_theme_change(self, callback: callable) -> None:
        """
        Register a callback to be invoked when theme changes.

        Callbacks receive the new theme mode string as argument.

        Args:
            callback: Function accepting one str argument (new mode).
        """
        if callback not in self._on_change_callbacks:
            self._on_change_callbacks.append(callback)
            self._logger.debug(
                MODULE_NAME,
                "on_theme_change",
                f"Registered theme change callback: {callback.__name__}"
            )

    def remove_callback(self, callback: callable) -> None:
        """
        Remove a previously registered theme change callback.

        Args:
            callback: The callback function to remove.
        """
        if callback in self._on_change_callbacks:
            self._on_change_callbacks.remove(callback)
            self._logger.debug(
                MODULE_NAME,
                "remove_callback",
                f"Removed theme change callback: {callback.__name__}"
            )

    def _invoke_callbacks(self, new_mode: str) -> None:
        """
        Invoke all registered theme change callbacks.

        Args:
            new_mode: The new theme mode string.
        """
        for callback in self._on_change_callbacks:
            try:
                callback(new_mode)
            except Exception as e:
                self._logger.warning(
                    MODULE_NAME,
                    "_invoke_callbacks",
                    f"Theme change callback error: {str(e)}",
                    {"callback": callback.__name__}
                )

    # --------------------------------------------------------
    # UTILITY METHODS
    # --------------------------------------------------------

    def get_status_colors(self) -> Dict[str, str]:
        """
        Get semantic status colors for the current theme.

        Returns:
            Dict with success, danger, warning color values.
        """
        return {
            "success": self.get_color("accent_success"),
            "danger": self.get_color("accent_danger"),
            "warning": self.get_color("accent_warning"),
            "info": self.get_color("accent_primary"),
        }

    def get_heatmap_colors(self) -> Dict[str, str]:
        """
        Get colors for the knowledge heatmap visualization.

        Returns:
            Dict mapping mastery level to color.
        """
        return {
            "low": self.get_color("accent_danger"),       # < 40%
            "medium": self.get_color("accent_warning"),    # 40-70%
            "high": self.get_color("accent_success"),      # > 70%
            "none": self.get_color("bg_secondary"),         # No data
        }

    def get_difficulty_colors(self) -> Dict[str, str]:
        """
        Get colors for difficulty level indicators.

        Returns:
            Dict mapping difficulty to color.
        """
        return {
            "easy": self.get_color("accent_success"),
            "medium": self.get_color("accent_warning"),
            "hard": self.get_color("accent_danger"),
        }

    def get_flashcard_colors(self) -> Dict[str, str]:
        """
        Get colors for flashcard rating buttons.

        Returns:
            Dict mapping rating to color.
        """
        return {
            "know": self.get_color("accent_success"),
            "dont_know": self.get_color("accent_danger"),
            "partial": self.get_color("accent_warning"),
        }

    def get_theme_icon(self) -> str:
        """
        Get the icon for the current theme toggle button.

        Shows the OPPOSITE icon (what clicking will switch to).

        Returns:
            Unicode icon string (sun for dark mode, moon for light mode).
        """
        # Show opposite icon (what user will switch TO)
        if self._current_mode == ThemeModes.DARK.value:
            return THEME_ICONS[ThemeModes.LIGHT.value]
        else:
            return THEME_ICONS[ThemeModes.DARK.value]

    def get_transparent(self) -> str:
        """
        Get the transparent color keyword for CustomTkinter.

        Returns:
            String "transparent" for CTk widgets.
        """
        return "transparent"

    # --------------------------------------------------------
    # STATUS & PROPERTIES
    # --------------------------------------------------------

    @property
    def current_mode(self) -> str:
        """Get current theme mode string."""
        return self._current_mode

    @property
    def is_dark(self) -> bool:
        """Check if current theme is dark mode."""
        return self._current_mode == ThemeModes.DARK.value

    @property
    def is_light(self) -> bool:
        """Check if current theme is light mode."""
        return self._current_mode == ThemeModes.LIGHT.value

    @property
    def base_font_size(self) -> int:
        """Get current base font size."""
        return self._base_font_size

    @property
    def has_settings(self) -> bool:
        """Check if settings manager is available."""
        return self._settings_manager is not None

    def get_status(self) -> Dict:
        """
        Get theme manager status information.

        Returns:
            Dict with theme state information.
        """
        return {
            "current_mode": self._current_mode,
            "is_dark": self.is_dark,
            "base_font_size": self._base_font_size,
            "token_count": len(self._current_colors),
            "has_settings": self.has_settings,
            "callback_count": len(self._on_change_callbacks),
            "icon": self.get_theme_icon(),
        }

    def __str__(self) -> str:
        """Human-readable string representation."""
        return f"ThemeManager(mode={self._current_mode})"

    def __repr__(self) -> str:
        """Detailed representation for debugging."""
        return (
            f"ThemeManager(mode={self._current_mode}, "
            f"font_size={self._base_font_size}, "
            f"tokens={len(self._current_colors)}, "
            f"has_settings={self.has_settings})"
        )


# ============================================================
# GLOBAL THEME MANAGER INSTANCE
# ============================================================
# Single instance used across the entire application.
# Created at import time with dark theme default.
# Configured with settings manager during startup.

_global_theme_manager: Optional[ThemeManager] = None


def get_theme_manager() -> ThemeManager:
    """
    Get the global ThemeManager instance.

    Creates the instance on first call (singleton pattern).
    All UI modules should use this to get the theme manager:

        from ui.theme_manager import get_theme_manager
        theme = get_theme_manager()
        bg = theme.get_color("bg_primary")

    Returns:
        The global ThemeManager instance.
    """
    global _global_theme_manager
    if _global_theme_manager is None:
        _global_theme_manager = ThemeManager()
    return _global_theme_manager


def reset_theme_manager() -> None:
    """
    Reset the global theme manager instance.

    Used during testing and system reset.
    Creates a fresh theme manager with dark theme default.
    """
    global _global_theme_manager
    _global_theme_manager = ThemeManager()


# ============================================================
# END OF THEME MANAGER MODULE
# ============================================================