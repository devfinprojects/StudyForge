"""
StudyForge Theme System
Centralized theme configuration and management for the entire UI.

This module provides a centralized theme system that replaces the scattered
theme references in gui_components.py and ensures consistent theming across
all widgets and pages.
"""

from typing import Dict, Any, Optional
from dataclasses import dataclass, field

# Centralized theme definitions
LIGHT_THEME = {
    "background": "#ffffff",
    "sidebar_background": "#f5f5f5",
    "primary": "#2f80ed",
    "text_primary": "#000000",
    "text_secondary": "#333333",
    "border": "#e0e0e0",
    "hover": "#e8f0fe",
    "card_background": "#ffffff",
    "input_background": "#ffffff",
    "input_border": "#d0d0d0",
    "button_primary": "#2f80ed",
    "button_primary_text": "#ffffff",
    "button_secondary": "#f0f0f0",
    "button_secondary_text": "#000000",
    "success": "#27ae60",
    "danger": "#e74c3c",
    "warning": "#f39c12",
    "accent": "#3498db",
}

DARK_THEME = {
    "background": "#1a1a2e",
    "sidebar_background": "#16213e",
    "primary": "#4a90d9",
    "text_primary": "#e4e4e4",
    "text_secondary": "#a0a0b0",
    "border": "#2a2a4a",
    "hover": "#2a3a5a",
    "card_background": "#0f3460",
    "input_background": "#1a1a3e",
    "input_border": "#3a3a5a",
    "button_primary": "#4a90d9",
    "button_primary_text": "#ffffff",
    "button_secondary": "#16213e",
    "button_secondary_text": "#e4e4e4",
    "success": "#2ecc71",
    "danger": "#e74c3c",
    "warning": "#f1c40f",
    "accent": "#4a90d9",
}

# Legacy token mapping for backward compatibility
LEGACY_TOKEN_MAPPING = {
    "bg_primary": "background",
    "bg_secondary": "sidebar_background",
    "bg_card": "card_background",
    "text_primary": "text_primary",
    "text_secondary": "text_secondary",
    "accent_primary": "primary",
    "accent_success": "success",
    "accent_danger": "danger",
    "accent_warning": "warning",
    "border": "border",
    "input_bg": "input_background",
    "input_border": "input_border",
    "button_primary_bg": "button_primary",
    "button_primary_text": "button_primary_text",
    "scrollbar": "border",
    "highlight": "hover",
    "code_bg": "card_background",
}


@dataclass
class ThemeManager:
    """Central theme manager for the entire application."""
    current_theme: str = "light"
    themes: Dict[str, Dict[str, str]] = field(default_factory=lambda: {
        "light": LIGHT_THEME,
        "dark": DARK_THEME
    })

    def get_color(self, token: str) -> str:
        """Get color for a legacy token or new theme key."""
        theme = self.themes.get(self.current_theme, LIGHT_THEME)

        # Try direct key first
        if token in theme:
            return theme[token]

        # Try legacy mapping
        if token in LEGACY_TOKEN_MAPPING:
            mapped_key = LEGACY_TOKEN_MAPPING[token]
            return theme.get(mapped_key, "#ffffff")

        # Fallback to white
        return "#ffffff"

    def set_theme(self, theme_name: str):
        """Set the current theme."""
        if theme_name in self.themes:
            self.current_theme = theme_name

    def get_current_theme(self) -> str:
        """Get current theme name."""
        return self.current_theme

    def get_theme_dict(self) -> Dict[str, str]:
        """Get current theme as dictionary."""
        return self.themes.get(self.current_theme, LIGHT_THEME).copy()


# Global theme manager instance
_theme_manager = ThemeManager()


def get_theme_manager() -> ThemeManager:
    """Get the global theme manager instance."""
    return _theme_manager


def set_theme(theme_name: str):
    """Set the application theme."""
    _theme_manager.set_theme(theme_name)


def get_color(token: str) -> str:
    """Get color for a token using the global theme manager."""
    return _theme_manager.get_color(token)


def get_current_theme() -> str:
    """Get current theme name."""
    return _theme_manager.get_current_theme()


def get_theme_dict() -> Dict[str, str]:
    """Get current theme as dictionary."""
    return _theme_manager.get_theme_dict()