"""MultiV ttkbootstrap theme setup using a blue Material palette.

The desktop palette follows Material Design 3 blue roles: a strong blue
primary for actions and focus, pale blue containers for secondary surfaces,
and neutral surfaces that keep status values easy to scan.
"""

from __future__ import annotations


def _multiv_palette(mode: str) -> dict[str, str]:
    """Return MultiV's light or dark Material palette."""
    if mode == "dark":
        return {
            "background": "#131314",
            "foreground": "#e3e3e3",
            "mutedForeground": "#c4c7c5",
            "accent": "#a8c7fa",
            "selectionBackground": "#0842a0",
            "selectionForeground": "#ffffff",
            "outline": "#8e918f",
            "outlineVariant": "#5f6368",
        }
    if mode == "light":
        return {
            "background": "#f8fafd",
            "foreground": "#1f1f1f",
            "mutedForeground": "#444746",
            "accent": "#0b57d0",
            "selectionBackground": "#d3e3fd",
            "selectionForeground": "#041e49",
            "outline": "#747775",
            "outlineVariant": "#c4c7c5",
        }
    raise ValueError("Theme mode must be 'light' or 'dark'.")


def register_ttkbootstrap_themes():
    """Register the MultiV light/dark theme family using ttkbootstrap's 2.x API."""
    import ttkbootstrap as ttk

    theme = ttk.Theme(
        name="multiv",
        primary="#0b57d0",
        secondary="#d3e3fd",
        success="#146c2e",
        info="#1a73e8",
        warning="#f9ab00",
        danger="#b3261e",
        neutral="#747775",
        light={
            "background": "#f8fafd",
            "foreground": "#1f1f1f",
        },
        dark={
            "background": "#131314",
            "foreground": "#e3e3e3",
        },
    )
    return theme.register()


def apply_ttkbootstrap_theme(root, style, mode: str = "dark") -> dict[str, str]:
    """Apply a registered ttkbootstrap theme and return its matching Tk palette."""
    palette = _multiv_palette(mode)
    style.theme_use(f"multiv-{mode}")
    if root is not None:
        root.configure(background=palette["background"])
    return palette
