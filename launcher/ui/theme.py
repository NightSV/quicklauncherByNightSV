"""Dark theme colors, fonts, and Windows DWM helpers."""

from __future__ import annotations

import ctypes
import sys
import tkinter as tk

COLORS = {
    "bg": "#0F1117",
    "sidebar": "#131620",
    "surface": "#181C28",
    "surface_hover": "#212638",
    "surface_selected": "#252B41",
    "border": "#272D42",
    "input_bg": "#11141E",
    "text": "#F1F5F9",
    "text_muted": "#94A3B8",
    "text_dim": "#64748B",
    "accent": "#5865F2",
    "accent_hover": "#4752C4",
    "success": "#1DB954",
    "success_hover": "#179A45",
    "danger": "#EF4444",
    "danger_hover": "#DC2626",
    "warning": "#F59E0B",
    "badge_running_bg": "#133323",
    "badge_running_fg": "#4ADE80",
    "badge_idle_bg": "#1E2436",
    "badge_idle_fg": "#94A3B8",
}

FONT_FAMILY = "Segoe UI" if sys.platform == "win32" else "Helvetica"

FONTS = {
    "title": (FONT_FAMILY, 16, "bold"),
    "h1": (FONT_FAMILY, 18, "bold"),
    "h2": (FONT_FAMILY, 12, "bold"),
    "body": (FONT_FAMILY, 10),
    "body_bold": (FONT_FAMILY, 10, "bold"),
    "small": (FONT_FAMILY, 9),
    "small_bold": (FONT_FAMILY, 9, "bold"),
    "mono": ("Consolas" if sys.platform == "win32" else "Courier", 9),
}

ACCENT_SWATCHES = [
    "#1DB954",
    "#5865F2",
    "#2AABEE",
    "#EC4899",
    "#F59E0B",
    "#8B5CF6",
    "#10B981",
    "#EF4444",
]


def enable_dpi_awareness() -> None:
    """Enable crisp high-DPI rendering on Windows."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def apply_dark_titlebar(window: tk.Misc) -> None:
    """Ask Windows 10/11 DWM to draw a dark window caption bar."""
    if sys.platform != "win32":
        return
    try:
        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        if not hwnd:
            hwnd = window.winfo_id()
        value = ctypes.c_int(1)
        # 20 = DWMWA_USE_IMMERSIVE_DARK_MODE (Win11 / Win10 20H1+), 19 for older Win10
        for attr in (20, 19):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)
            )
    except Exception:
        pass


def enable_taskbar_for_borderless(window: tk.Misc) -> None:
    """Keep an overrideredirect window visible in the Windows taskbar and Alt+Tab."""
    if sys.platform != "win32":
        return
    try:
        window.update_idletasks()
        user32 = ctypes.windll.user32
        hwnd = user32.GetParent(window.winfo_id()) or window.winfo_id()
        GWL_EXSTYLE = -20
        WS_EX_APPWINDOW = 0x00040000
        WS_EX_TOOLWINDOW = 0x00000080
        SWP_FLAGS = 0x0001 | 0x0002 | 0x0004 | 0x0020  # NOSIZE | NOMOVE | NOZORDER | FRAMECHANGED
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        new_style = (style & ~WS_EX_TOOLWINDOW) | WS_EX_APPWINDOW
        if new_style != style:
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, new_style)
            user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, SWP_FLAGS)
    except Exception:
        pass


def contrast_text(hex_color: str) -> str:
    """Return black or white text color depending on background luminance."""
    cleaned = hex_color.lstrip("#")
    if len(cleaned) != 6:
        return "#FFFFFF"
    try:
        r, g, b = int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16)
    except ValueError:
        return "#FFFFFF"
    luminance = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
    return "#0F1117" if luminance > 0.65 else "#FFFFFF"
