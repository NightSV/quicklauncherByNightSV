"""Reusable styled Tkinter widgets for QuickLaunch."""

from __future__ import annotations

import tkinter as tk
from typing import Callable

from .theme import COLORS, FONTS, contrast_text


class FlatButton(tk.Button):
    """Flat button with hover color transition."""

    def __init__(
        self,
        master: tk.Misc,
        text: str = "",
        command: Callable[[], None] | None = None,
        *,
        bg: str = COLORS["surface_hover"],
        hover_bg: str = COLORS["surface_selected"],
        fg: str = COLORS["text"],
        font: tuple = FONTS["body_bold"],
        padx: int = 12,
        pady: int = 6,
        **kwargs,
    ) -> None:
        self._base_bg = bg
        self._hover_bg = hover_bg
        super().__init__(
            master,
            text=text,
            command=command,
            bg=bg,
            fg=fg,
            activebackground=hover_bg,
            activeforeground=fg,
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            cursor="hand2",
            font=font,
            padx=padx,
            pady=pady,
            **kwargs,
        )
        self.bind("<Enter>", self._on_enter, add="+")
        self.bind("<Leave>", self._on_leave, add="+")

    def set_colors(self, bg: str, hover_bg: str, fg: str | None = None) -> None:
        self._base_bg = bg
        self._hover_bg = hover_bg
        cfg: dict = {"bg": bg, "activebackground": hover_bg}
        if fg is not None:
            cfg["fg"] = fg
            cfg["activeforeground"] = fg
        self.configure(**cfg)

    def _on_enter(self, _event: tk.Event) -> None:
        if str(self["state"]) != tk.DISABLED:
            self.configure(bg=self._hover_bg)

    def _on_leave(self, _event: tk.Event) -> None:
        self.configure(bg=self._base_bg)


class ScrollableFrame(tk.Frame):
    """Vertically scrollable container with mouse-wheel support."""

    def __init__(self, master: tk.Misc, bg: str = COLORS["bg"], height: int = 160) -> None:
        super().__init__(master, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, height=height, highlightthickness=0, bd=0)
        self.scrollbar = tk.Scrollbar(self, orient=tk.VERTICAL, command=self.canvas.yview)
        self.inner = tk.Frame(self.canvas, bg=bg)

        self._window_id = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.scrollbar.set)

        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        self.inner.bind("<Configure>", self._on_inner_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind("<Enter>", self._bind_wheel)
        self.canvas.bind("<Leave>", self._unbind_wheel)
        self.inner.bind("<Enter>", self._bind_wheel)
        self.inner.bind("<Leave>", self._unbind_wheel)

    def _on_inner_configure(self, _event: tk.Event) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event: tk.Event) -> None:
        self.canvas.itemconfigure(self._window_id, width=event.width)

    def _bind_wheel(self, _event: tk.Event) -> None:
        self.canvas.bind_all("<MouseWheel>", self._on_mousewheel)

    def _unbind_wheel(self, _event: tk.Event) -> None:
        self.canvas.unbind_all("<MouseWheel>")

    def _on_mousewheel(self, event: tk.Event) -> None:
        try:
            if not self.canvas.winfo_exists():
                return
            delta = -1 if event.delta > 0 else 1
            self.canvas.yview_scroll(delta, "units")
        except tk.TclError:
            pass


class MonogramBadge(tk.Canvas):
    """Circular colored badge displaying an application's monogram."""

    def __init__(
        self,
        master: tk.Misc,
        text: str,
        color: str,
        size: int = 38,
        bg: str = COLORS["surface"],
    ) -> None:
        super().__init__(
            master,
            width=size,
            height=size,
            bg=bg,
            highlightthickness=0,
            bd=0,
        )
        pad = 2
        self._oval = self.create_oval(
            pad, pad, size - pad, size - pad, fill=color, outline=""
        )
        self._label = self.create_text(
            size // 2,
            size // 2,
            text=text[:2].upper(),
            fill=contrast_text(color),
            font=(FONTS["body_bold"][0], max(9, size // 3), "bold"),
        )

    def set_bg(self, bg: str) -> None:
        self.configure(bg=bg)
