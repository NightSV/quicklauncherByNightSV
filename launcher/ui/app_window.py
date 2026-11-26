"""Main application window for QuickLaunch."""

from __future__ import annotations

from pathlib import Path
import threading
import tkinter as tk
from tkinter import messagebox

from ..autostart import disable_autostart, enable_autostart, is_autostart_enabled
from ..models import AppEntry, LauncherConfig, Profile
from ..single_instance import SingleInstanceGuard
from ..runner import (
    LaunchResult,
    get_running_processes,
    is_app_running,
    launch_app,
    launch_apps_batch,
)
from ..storage import DEFAULT_CONFIG_PATH, load_config, save_config
from .dialogs import AppEditorDialog, DiscoveryDialog, ProfileEditorDialog
from .theme import COLORS, FONTS, apply_dark_titlebar, contrast_text, enable_taskbar_for_borderless
from .tray import SystemTrayIcon, ensure_app_icon
from .widgets import FlatButton, MonogramBadge, ScrollableFrame

ALL_APPS_VIEW = "__ALL_APPS__"


class QuickLaunchApp(tk.Tk):
    """Main desktop launcher window."""

    def __init__(
        self,
        config_path: Path | str = DEFAULT_CONFIG_PATH,
        borderless_fullscreen: bool = True,
        instance_guard: SingleInstanceGuard | None = None,
    ) -> None:
        super().__init__()
        self.config_path = Path(config_path)
        self._instance_guard = instance_guard
        self.cfg: LauncherConfig = load_config(self.config_path)

        self.title("QuickLaunch — Лаунчер программ")
        self.minsize(840, 540)
        self.configure(bg=COLORS["bg"])
        try:
            ico_path = ensure_app_icon()
            self.iconbitmap(default=str(ico_path))
        except tk.TclError:
            ico_path = ensure_app_icon()

        self._borderless_fullscreen: bool = borderless_fullscreen
        self._restore_borderless_on_map: bool = False
        self.tray = SystemTrayIcon(
            icon_path=ico_path,
            get_recent_profiles=lambda: self.cfg.get_recent_profiles(limit=5),
            on_launch_profile=lambda profile: self.after(0, lambda p=profile: self._launch_profile_object(p)),
            on_show_app=lambda: self.after(0, self.restore_from_tray),
            on_exit_app=lambda: self.after(0, self.exit_application),
        )

        self._active_view: str = (
            self.cfg.selected_profile_id
            if self.cfg.selected_profile_id and self.cfg.get_profile(self.cfg.selected_profile_id)
            else (self.cfg.profiles[0].id if self.cfg.profiles else ALL_APPS_VIEW)
        )
        self._running_procs: set[str] = set()
        self._launching: bool = False
        self._search_var = tk.StringVar()
        self._search_var.trace_add("write", lambda *_: self._render_apps())
        self._minimize_var = tk.BooleanVar(value=self.cfg.minimize_on_launch)
        self._autostart_var = tk.BooleanVar(value=is_autostart_enabled())

        # Tracks checked app IDs for batch launching in the active view
        self._checked_vars: dict[str, tk.BooleanVar] = {}
        self._sync_checked_defaults()

        self._build_layout()
        self._apply_window_mode()
        self._render_all()
        self.bind("<F11>", lambda _e: self._toggle_fullscreen())
        self.bind("<Map>", self._on_window_map)
        self.protocol("WM_DELETE_WINDOW", self.hide_to_tray)
        if self._instance_guard is not None:
            self._instance_guard.set_on_activate(lambda: self.after(0, self.restore_from_tray))
        self.after(150, self.refresh_running_statuses)

    def _sync_checked_defaults(self) -> None:
        self._checked_vars.clear()
        if self._active_view == ALL_APPS_VIEW:
            for app in self.cfg.apps:
                self._checked_vars[app.id] = tk.BooleanVar(value=False)
        else:
            profile = self.cfg.get_profile(self._active_view)
            if profile:
                for app_id in profile.app_ids:
                    self._checked_vars[app_id] = tk.BooleanVar(value=True)

    def _apply_window_mode(self) -> None:
        if self._borderless_fullscreen:
            sw = self.winfo_screenwidth()
            sh = self.winfo_screenheight()
            self.overrideredirect(True)
            self.geometry(f"{sw}x{sh}+0+0")
            self.fullscreen_btn.configure(text="❐")
            self.after(20, lambda: enable_taskbar_for_borderless(self))
        else:
            self.overrideredirect(False)
            self.geometry("1120x720+100+60")
            self.fullscreen_btn.configure(text="⛶")
            apply_dark_titlebar(self)

    def _toggle_fullscreen(self) -> None:
        self._borderless_fullscreen = not self._borderless_fullscreen
        self._restore_borderless_on_map = False
        self._apply_window_mode()

    def _minimize_window(self) -> None:
        if self._borderless_fullscreen:
            self._restore_borderless_on_map = True
            self.overrideredirect(False)
        self.iconify()

    def _on_window_map(self, event: tk.Event) -> None:
        if (
            event.widget is self
            and self._restore_borderless_on_map
            and self._borderless_fullscreen
            and self.state() == "normal"
        ):
            self._restore_borderless_on_map = False
            self._apply_window_mode()

    def hide_to_tray(self) -> None:
        """Hide the main window and show the system tray icon."""
        self.withdraw()
        self.tray.show()

    def restore_from_tray(self) -> None:
        """Restore the full launcher window and remove the tray icon."""
        self.tray.hide()
        self.deiconify()
        self._restore_borderless_on_map = False
        self._apply_window_mode()
        self.attributes("-topmost", True)
        self.lift()
        self.focus_force()
        self.after(80, lambda: self.attributes("-topmost", False) if self.winfo_exists() else None)
        self.refresh_running_statuses()

    def exit_application(self) -> None:
        """Remove tray icon and terminate the application."""
        self.tray.hide()
        self.destroy()

    def destroy(self) -> None:
        if hasattr(self, "tray"):
            self.tray.hide()
        if getattr(self, "_instance_guard", None) is not None:
            self._instance_guard.release()
            self._instance_guard = None
        super().destroy()

    def _save(self) -> None:
        self.cfg.selected_profile_id = (
            None if self._active_view == ALL_APPS_VIEW else self._active_view
        )
        self.cfg.minimize_on_launch = self._minimize_var.get()
        save_config(self.cfg, self.config_path)

    def _toggle_autostart(self) -> None:
        try:
            if self._autostart_var.get():
                enable_autostart()
                self.status_label.configure(text="Автозапуск при старте Windows включён")
            else:
                disable_autostart()
                self.status_label.configure(text="Автозапуск при старте Windows отключён")
        except OSError as exc:
            self._autostart_var.set(is_autostart_enabled())
            messagebox.showerror("Автозапуск", str(exc), parent=self)

    def _build_layout(self) -> None:
        # Left sidebar
        self.sidebar = tk.Frame(self, bg=COLORS["sidebar"], width=275)
        self.sidebar.pack(side=tk.LEFT, fill=tk.Y)
        self.sidebar.pack_propagate(False)

        brand = tk.Frame(self.sidebar, bg=COLORS["sidebar"], padx=18, pady=18)
        brand.pack(fill=tk.X)
        tk.Label(
            brand,
            text="⚡ QuickLaunch",
            bg=COLORS["sidebar"],
            fg=COLORS["text"],
            font=FONTS["title"],
        ).pack(anchor="w")
        tk.Label(
            brand,
            text="Запуск наборов программ в 1 клик",
            bg=COLORS["sidebar"],
            fg=COLORS["text_muted"],
            font=FONTS["small"],
        ).pack(anchor="w", pady=(2, 0))

        # Section header: Profiles
        prof_hdr = tk.Frame(self.sidebar, bg=COLORS["sidebar"], padx=18, pady=6)
        prof_hdr.pack(fill=tk.X)
        tk.Label(
            prof_hdr,
            text="НАБОРЫ (ПРОФИЛИ)",
            bg=COLORS["sidebar"],
            fg=COLORS["text_dim"],
            font=FONTS["small_bold"],
        ).pack(side=tk.LEFT)
        FlatButton(
            prof_hdr,
            text="+ Новый",
            command=self._new_profile,
            bg=COLORS["surface"],
            hover_bg=COLORS["surface_hover"],
            font=FONTS["small_bold"],
            padx=8,
            pady=3,
        ).pack(side=tk.RIGHT)

        self.profiles_scroll = ScrollableFrame(self.sidebar, bg=COLORS["sidebar"])
        self.profiles_scroll.pack(fill=tk.BOTH, expand=True, padx=10, pady=(4, 8))

        # Divider + All Programs button
        tk.Frame(self.sidebar, bg=COLORS["border"], height=1).pack(fill=tk.X, padx=14, pady=6)

        self.all_apps_btn = FlatButton(
            self.sidebar,
            text="📦  Все программы",
            command=lambda: self._select_view(ALL_APPS_VIEW),
            bg=COLORS["sidebar"],
            hover_bg=COLORS["surface_hover"],
            font=FONTS["body_bold"],
            anchor="w",
            padx=14,
            pady=10,
        )
        self.all_apps_btn.pack(fill=tk.X, padx=10, pady=(2, 8))

        # Sidebar footer options
        footer = tk.Frame(self.sidebar, bg=COLORS["sidebar"], padx=16, pady=12)
        footer.pack(fill=tk.X, side=tk.BOTTOM)
        tk.Checkbutton(
            footer,
            text="Запускать вместе с Windows",
            variable=self._autostart_var,
            command=self._toggle_autostart,
            bg=COLORS["sidebar"],
            fg=COLORS["text_muted"],
            selectcolor=COLORS["input_bg"],
            activebackground=COLORS["sidebar"],
            activeforeground=COLORS["text"],
            font=FONTS["small"],
            highlightthickness=0,
        ).pack(anchor="w", pady=(0, 4))
        tk.Checkbutton(
            footer,
            text="Сворачивать в трей после запуска",
            variable=self._minimize_var,
            command=self._save,
            bg=COLORS["sidebar"],
            fg=COLORS["text_muted"],
            selectcolor=COLORS["input_bg"],
            activebackground=COLORS["sidebar"],
            activeforeground=COLORS["text"],
            font=FONTS["small"],
            highlightthickness=0,
        ).pack(anchor="w")

        # Main workspace
        self.main = tk.Frame(self, bg=COLORS["bg"])
        self.main.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        # Borderless window controls bar
        win_bar = tk.Frame(self.main, bg=COLORS["bg"], padx=14, pady=6)
        win_bar.pack(fill=tk.X)
        tk.Label(
            win_bar,
            text="F11 — окно / полный экран  •  ✕ — свернуть в трей",
            bg=COLORS["bg"],
            fg=COLORS["text_dim"],
            font=FONTS["small"],
        ).pack(side=tk.LEFT, padx=(10, 0))
        FlatButton(
            win_bar,
            text="✕",
            command=self.hide_to_tray,
            bg=COLORS["bg"],
            hover_bg=COLORS["danger"],
            font=FONTS["body_bold"],
            padx=12,
            pady=4,
        ).pack(side=tk.RIGHT)
        self.fullscreen_btn = FlatButton(
            win_bar,
            text="❐",
            command=self._toggle_fullscreen,
            bg=COLORS["bg"],
            hover_bg=COLORS["surface_hover"],
            font=FONTS["body_bold"],
            padx=12,
            pady=4,
        )
        self.fullscreen_btn.pack(side=tk.RIGHT, padx=(0, 4))
        FlatButton(
            win_bar,
            text="—",
            command=self._minimize_window,
            bg=COLORS["bg"],
            hover_bg=COLORS["surface_hover"],
            font=FONTS["body_bold"],
            padx=12,
            pady=4,
        ).pack(side=tk.RIGHT, padx=(0, 4))

        # Header
        self.header = tk.Frame(self.main, bg=COLORS["bg"], padx=24, pady=12)
        self.header.pack(fill=tk.X)

        header_left = tk.Frame(self.header, bg=COLORS["bg"])
        header_left.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.view_title_label = tk.Label(
            header_left,
            text="",
            bg=COLORS["bg"],
            fg=COLORS["text"],
            font=FONTS["h1"],
            anchor="w",
        )
        self.view_title_label.pack(anchor="w")
        self.view_desc_label = tk.Label(
            header_left,
            text="",
            bg=COLORS["bg"],
            fg=COLORS["text_muted"],
            font=FONTS["body"],
            anchor="w",
        )
        self.view_desc_label.pack(anchor="w", pady=(2, 0))

        header_actions = tk.Frame(self.header, bg=COLORS["bg"])
        header_actions.pack(side=tk.RIGHT)

        self.edit_profile_btn = FlatButton(
            header_actions,
            text="✎ Настроить",
            command=self._edit_current_profile,
            bg=COLORS["surface"],
            hover_bg=COLORS["surface_hover"],
        )
        self.delete_profile_btn = FlatButton(
            header_actions,
            text="🗑 Удалить",
            command=self._delete_current_profile,
            bg=COLORS["surface"],
            hover_bg=COLORS["danger"],
        )
        self.launch_primary_btn = FlatButton(
            header_actions,
            text="▶  Запустить набор",
            command=self._launch_current_selection,
            bg=COLORS["success"],
            hover_bg=COLORS["success_hover"],
            padx=18,
            pady=10,
        )
        self.launch_primary_btn.pack(side=tk.RIGHT)
        self.delete_profile_btn.pack(side=tk.RIGHT, padx=(0, 8))
        self.edit_profile_btn.pack(side=tk.RIGHT, padx=(0, 8))

        # Toolbar
        toolbar = tk.Frame(self.main, bg=COLORS["bg"], padx=24, pady=4)
        toolbar.pack(fill=tk.X)

        search_wrap = tk.Frame(
            toolbar,
            bg=COLORS["input_bg"],
            highlightthickness=1,
            highlightbackground=COLORS["border"],
        )
        search_wrap.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 10))
        tk.Label(
            search_wrap,
            text="🔍",
            bg=COLORS["input_bg"],
            fg=COLORS["text_dim"],
            font=FONTS["body"],
            padx=8,
        ).pack(side=tk.LEFT)
        tk.Entry(
            search_wrap,
            textvariable=self._search_var,
            bg=COLORS["input_bg"],
            fg=COLORS["text"],
            insertbackground=COLORS["text"],
            relief=tk.FLAT,
            font=FONTS["body"],
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=6, padx=(0, 8))

        FlatButton(
            toolbar,
            text="+ Добавить программу",
            command=self._add_app,
            bg=COLORS["accent"],
            hover_bg=COLORS["accent_hover"],
        ).pack(side=tk.LEFT, padx=(0, 8))
        FlatButton(
            toolbar,
            text="🔎 Найти установленные",
            command=self._open_discovery,
            bg=COLORS["surface"],
            hover_bg=COLORS["surface_hover"],
        ).pack(side=tk.LEFT, padx=(0, 8))
        FlatButton(
            toolbar,
            text="↻ Статус",
            command=self.refresh_running_statuses,
            bg=COLORS["surface"],
            hover_bg=COLORS["surface_hover"],
        ).pack(side=tk.LEFT)

        # App list area
        self.apps_scroll = ScrollableFrame(self.main, bg=COLORS["bg"])
        self.apps_scroll.pack(fill=tk.BOTH, expand=True, padx=24, pady=(12, 10))

        # Status bar
        status_bar = tk.Frame(self.main, bg=COLORS["sidebar"], padx=20, pady=8)
        status_bar.pack(fill=tk.X, side=tk.BOTTOM)
        self.status_label = tk.Label(
            status_bar,
            text="Готово к запуску",
            bg=COLORS["sidebar"],
            fg=COLORS["text_muted"],
            font=FONTS["small"],
            anchor="w",
        )
        self.status_label.pack(side=tk.LEFT, fill=tk.X, expand=True)

    def _render_all(self) -> None:
        self._render_sidebar()
        self._render_header()
        self._render_apps()

    def _render_sidebar(self) -> None:
        for child in self.profiles_scroll.inner.winfo_children():
            child.destroy()

        if not self.cfg.profiles:
            tk.Label(
                self.profiles_scroll.inner,
                text="Наборов пока нет.\nНажмите «+ Новый».",
                bg=COLORS["sidebar"],
                fg=COLORS["text_dim"],
                font=FONTS["small"],
                pady=12,
                justify=tk.LEFT,
            ).pack(anchor="w", padx=8)

        for profile in self.cfg.profiles:
            is_selected = self._active_view == profile.id
            card_bg = COLORS["surface_selected"] if is_selected else COLORS["sidebar"]
            card = tk.Frame(
                self.profiles_scroll.inner,
                bg=card_bg,
                padx=10,
                pady=8,
                cursor="hand2",
            )
            card.pack(fill=tk.X, pady=2)

            dot = tk.Canvas(card, width=10, height=10, bg=card_bg, highlightthickness=0, bd=0)
            dot.create_oval(1, 1, 9, 9, fill=profile.color, outline="")
            dot.pack(side=tk.LEFT, padx=(0, 8))

            info = tk.Frame(card, bg=card_bg)
            info.pack(side=tk.LEFT, fill=tk.X, expand=True)
            name_lbl = tk.Label(
                info,
                text=profile.name,
                bg=card_bg,
                fg=COLORS["text"],
                font=FONTS["body_bold"],
                anchor="w",
            )
            name_lbl.pack(fill=tk.X)
            valid_count = sum(1 for aid in profile.app_ids if self.cfg.get_app(aid) is not None)
            count_lbl = tk.Label(
                info,
                text=f"Программ: {valid_count}",
                bg=card_bg,
                fg=COLORS["text_dim"],
                font=FONTS["small"],
                anchor="w",
            )
            count_lbl.pack(fill=tk.X)

            quick_play = FlatButton(
                card,
                text="▶",
                command=lambda p=profile: self._launch_profile_object(p),
                bg=COLORS["surface"],
                hover_bg=COLORS["success"],
                font=FONTS["small_bold"],
                padx=7,
                pady=3,
            )
            quick_play.pack(side=tk.RIGHT)

            for widget in (card, dot, info, name_lbl, count_lbl):
                widget.bind("<Button-1>", lambda _e, pid=profile.id: self._select_view(pid))

        if self._active_view == ALL_APPS_VIEW:
            self.all_apps_btn.set_colors(COLORS["surface_selected"], COLORS["surface_selected"])
        else:
            self.all_apps_btn.set_colors(COLORS["sidebar"], COLORS["surface_hover"])

    def _render_header(self) -> None:
        if self._active_view == ALL_APPS_VIEW:
            self.view_title_label.configure(text="Все программы")
            self.view_desc_label.configure(
                text=f"Библиотека: {len(self.cfg.apps)} прогр. Отметьте нужные и запустите разом."
            )
            self.edit_profile_btn.pack_forget()
            self.delete_profile_btn.pack_forget()
            self._update_primary_button_label()
            return

        profile = self.cfg.get_profile(self._active_view)
        if profile is None:
            self._active_view = ALL_APPS_VIEW
            self._render_header()
            return

        self.view_title_label.configure(text=profile.name)
        desc = profile.description.strip() or "Нажмите «Запустить набор», чтобы открыть программы одновременно"
        self.view_desc_label.configure(text=desc)

        if not self.delete_profile_btn.winfo_ismapped():
            self.delete_profile_btn.pack(side=tk.RIGHT, padx=(0, 8))
        if not self.edit_profile_btn.winfo_ismapped():
            self.edit_profile_btn.pack(side=tk.RIGHT, padx=(0, 8))
        self._update_primary_button_label()

    def _update_primary_button_label(self) -> None:
        checked_count = sum(1 for var in self._checked_vars.values() if var.get())
        if self._active_view == ALL_APPS_VIEW:
            label = f"▶  Запустить выбранные ({checked_count})" if checked_count else "▶  Выберите программы"
            self.launch_primary_btn.configure(text=label)
            self.launch_primary_btn.set_colors(COLORS["accent"], COLORS["accent_hover"])
        else:
            profile = self.cfg.get_profile(self._active_view)
            accent = profile.color if profile else COLORS["success"]
            text_color = contrast_text(accent)
            self.launch_primary_btn.configure(text=f"🚀  Запустить набор ({checked_count})")
            self.launch_primary_btn.set_colors(accent, COLORS["success_hover"], fg=text_color)

    def _visible_apps(self) -> list[AppEntry]:
        query = self._search_var.get().strip().lower()
        if self._active_view == ALL_APPS_VIEW:
            base = list(self.cfg.apps)
        else:
            profile = self.cfg.get_profile(self._active_view)
            if not profile:
                base = []
            else:
                base = [
                    app
                    for aid in profile.app_ids
                    if (app := self.cfg.get_app(aid)) is not None
                ]
        if not query:
            return base
        return [
            app
            for app in base
            if query in app.name.lower() or query in app.path.lower()
        ]

    def _render_apps(self) -> None:
        for child in self.apps_scroll.inner.winfo_children():
            child.destroy()

        apps = self._visible_apps()
        if not apps:
            empty_msg = (
                "В этом наборе пока нет программ.\nНажмите «✎ Настроить», чтобы добавить программы в набор."
                if self._active_view != ALL_APPS_VIEW
                else "Список пуст. Нажмите «+ Добавить программу» или «🔎 Найти установленные»."
            )
            tk.Label(
                self.apps_scroll.inner,
                text=empty_msg,
                bg=COLORS["bg"],
                fg=COLORS["text_dim"],
                font=FONTS["body"],
                pady=40,
                justify=tk.CENTER,
            ).pack(fill=tk.X)
            self._update_primary_button_label()
            return

        for app in apps:
            self._create_app_card(app)
        self._update_primary_button_label()

    def _create_app_card(self, app: AppEntry) -> None:
        card = tk.Frame(
            self.apps_scroll.inner,
            bg=COLORS["surface"],
            padx=14,
            pady=10,
            highlightthickness=1,
            highlightbackground=COLORS["border"],
        )
        card.pack(fill=tk.X, pady=4)

        var = self._checked_vars.get(app.id)
        if var is None:
            var = tk.BooleanVar(value=(self._active_view != ALL_APPS_VIEW))
            self._checked_vars[app.id] = var

        chk = tk.Checkbutton(
            card,
            variable=var,
            command=self._update_primary_button_label,
            bg=COLORS["surface"],
            selectcolor=COLORS["input_bg"],
            activebackground=COLORS["surface"],
            highlightthickness=0,
            cursor="hand2",
        )
        chk.pack(side=tk.LEFT, padx=(0, 8))

        badge = MonogramBadge(card, app.monogram(), app.color, size=38, bg=COLORS["surface"])
        badge.pack(side=tk.LEFT, padx=(0, 12))

        info = tk.Frame(card, bg=COLORS["surface"])
        info.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Label(
            info,
            text=app.name,
            bg=COLORS["surface"],
            fg=COLORS["text"],
            font=FONTS["body_bold"],
            anchor="w",
        ).pack(fill=tk.X)

        subtitle = app.path if not app.args else f"{app.path}  {app.args}"
        if len(subtitle) > 78:
            subtitle = subtitle[:75] + "..."
        tk.Label(
            info,
            text=subtitle,
            bg=COLORS["surface"],
            fg=COLORS["text_dim"],
            font=FONTS["mono"],
            anchor="w",
        ).pack(fill=tk.X)

        # Running state pill
        running = is_app_running(app, self._running_procs)
        pill_bg = COLORS["badge_running_bg"] if running else COLORS["badge_idle_bg"]
        pill_fg = COLORS["badge_running_fg"] if running else COLORS["badge_idle_fg"]
        pill_text = "● Работает" if running else "○ Закрыто"
        tk.Label(
            card,
            text=pill_text,
            bg=pill_bg,
            fg=pill_fg,
            font=FONTS["small_bold"],
            padx=9,
            pady=4,
        ).pack(side=tk.LEFT, padx=(8, 12))

        # Action buttons
        remove_tooltip = "✕"
        FlatButton(
            card,
            text=remove_tooltip,
            command=lambda a=app: self._remove_app(a),
            bg=COLORS["surface_hover"],
            hover_bg=COLORS["danger"],
            font=FONTS["small_bold"],
            padx=8,
            pady=5,
        ).pack(side=tk.RIGHT)
        FlatButton(
            card,
            text="✎",
            command=lambda a=app: self._edit_app(a),
            bg=COLORS["surface_hover"],
            hover_bg=COLORS["surface_selected"],
            font=FONTS["small_bold"],
            padx=9,
            pady=5,
        ).pack(side=tk.RIGHT, padx=(0, 6))
        FlatButton(
            card,
            text="▶",
            command=lambda a=app: self._launch_single_app(a),
            bg=COLORS["accent"],
            hover_bg=COLORS["accent_hover"],
            font=FONTS["small_bold"],
            padx=11,
            pady=5,
        ).pack(side=tk.RIGHT, padx=(0, 6))

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def _select_view(self, view_id: str) -> None:
        self._active_view = view_id
        self._sync_checked_defaults()
        self._save()
        self._render_all()

    def _new_profile(self) -> None:
        def on_save(profile: Profile) -> None:
            self.cfg.profiles.append(profile)
            self._active_view = profile.id
            self._sync_checked_defaults()
            self._save()
            self._render_all()

        ProfileEditorDialog(self, self.cfg.apps, on_save=on_save)

    def _edit_current_profile(self) -> None:
        profile = self.cfg.get_profile(self._active_view)
        if not profile:
            return

        def on_save(updated: Profile) -> None:
            idx = next((i for i, p in enumerate(self.cfg.profiles) if p.id == updated.id), None)
            if idx is not None:
                self.cfg.profiles[idx] = updated
            self._sync_checked_defaults()
            self._save()
            self._render_all()

        ProfileEditorDialog(self, self.cfg.apps, profile=profile, on_save=on_save)

    def _delete_current_profile(self) -> None:
        profile = self.cfg.get_profile(self._active_view)
        if not profile:
            return
        if not messagebox.askyesno(
            "Удалить набор",
            f"Удалить набор «{profile.name}»? Сами программы останутся в библиотеке.",
            parent=self,
        ):
            return
        self.cfg.remove_profile(profile.id)
        self._active_view = self.cfg.profiles[0].id if self.cfg.profiles else ALL_APPS_VIEW
        self._sync_checked_defaults()
        self._save()
        self._render_all()

    def _add_app(self) -> None:
        def on_save(entry: AppEntry) -> None:
            self.cfg.apps.append(entry)
            if self._active_view != ALL_APPS_VIEW:
                profile = self.cfg.get_profile(self._active_view)
                if profile and entry.id not in profile.app_ids:
                    profile.app_ids.append(entry.id)
            self._checked_vars[entry.id] = tk.BooleanVar(value=(self._active_view != ALL_APPS_VIEW))
            self._save()
            self._render_all()
            self.refresh_running_statuses()

        AppEditorDialog(self, on_save=on_save)

    def _edit_app(self, app: AppEntry) -> None:
        def on_save(updated: AppEntry) -> None:
            idx = next((i for i, a in enumerate(self.cfg.apps) if a.id == updated.id), None)
            if idx is not None:
                self.cfg.apps[idx] = updated
            self._save()
            self._render_all()
            self.refresh_running_statuses()

        AppEditorDialog(self, app=app, on_save=on_save)

    def _remove_app(self, app: AppEntry) -> None:
        if self._active_view != ALL_APPS_VIEW:
            profile = self.cfg.get_profile(self._active_view)
            if profile and app.id in profile.app_ids:
                profile.app_ids = [aid for aid in profile.app_ids if aid != app.id]
                self._checked_vars.pop(app.id, None)
                self._save()
                self._render_all()
                return

        if not messagebox.askyesno(
            "Удалить программу",
            f"Удалить «{app.name}» из библиотеки и всех наборов?",
            parent=self,
        ):
            return
        self.cfg.remove_app(app.id)
        self._checked_vars.pop(app.id, None)
        self._save()
        self._render_all()

    def _open_discovery(self) -> None:
        def on_import(new_apps: list[AppEntry]) -> None:
            existing_keys = {f"{a.name.lower()}|{a.path.lower()}" for a in self.cfg.apps}
            added = 0
            profile = self.cfg.get_profile(self._active_view) if self._active_view != ALL_APPS_VIEW else None
            for app in new_apps:
                key = f"{app.name.lower()}|{app.path.lower()}"
                if key in existing_keys:
                    continue
                existing_keys.add(key)
                self.cfg.apps.append(app)
                if profile is not None:
                    profile.app_ids.append(app.id)
                    self._checked_vars[app.id] = tk.BooleanVar(value=True)
                added += 1
            self._save()
            self._render_all()
            self.refresh_running_statuses()
            self.status_label.configure(text=f"Импортировано программ: {added}")

        DiscoveryDialog(self, self.cfg.apps, on_import=on_import)

    def _launch_single_app(self, app: AppEntry) -> None:
        self.status_label.configure(text=f"Запуск {app.name}...")

        def worker() -> None:
            res = launch_app(app, skip_if_running=False)
            self.after(0, lambda: self._on_single_launch_done(res))

        threading.Thread(target=worker, daemon=True).start()

    def _on_single_launch_done(self, res: LaunchResult) -> None:
        if res.status == "error":
            self.status_label.configure(text=f"Ошибка запуска {res.app.name}: {res.message}")
            messagebox.showerror("Ошибка запуска", f"{res.app.name}: {res.message}", parent=self)
        else:
            self.status_label.configure(text=f"Запущено: {res.app.name}")
            if self._minimize_var.get() and self.state() != "withdrawn":
                self.hide_to_tray()
            self.after(1400, self.refresh_running_statuses)

    def _launch_current_selection(self) -> None:
        if self._launching:
            return

        if self._active_view == ALL_APPS_VIEW:
            apps = [a for a in self.cfg.apps if self._checked_vars.get(a.id) and self._checked_vars[a.id].get()]
            delay = 0.4
            skip_running = False
            label = "выбранных программ"
        else:
            profile = self.cfg.get_profile(self._active_view)
            if not profile:
                return
            apps = [
                app
                for aid in profile.app_ids
                if (app := self.cfg.get_app(aid)) is not None
                and (self._checked_vars.get(aid) is None or self._checked_vars[aid].get())
            ]
            delay = profile.delay_between_sec
            skip_running = profile.skip_if_running
            label = f"набора «{profile.name}»"

        if not apps:
            messagebox.showinfo("Запуск", "Нет выбранных программ для запуска.", parent=self)
            return

        if self._active_view != ALL_APPS_VIEW:
            self.cfg.record_recent_profile(self._active_view, limit=5)
            self._save()

        self._run_batch(apps, delay=delay, skip_running=skip_running, label=label)

    def _launch_profile_object(self, profile: Profile) -> None:
        if self._launching:
            return
        apps = [
            app
            for aid in profile.app_ids
            if (app := self.cfg.get_app(aid)) is not None
        ]
        if not apps:
            messagebox.showinfo("Запуск", f"Набор «{profile.name}» пуст.", parent=self)
            return
        self.cfg.record_recent_profile(profile.id, limit=5)
        self._save()
        self._run_batch(
            apps,
            delay=profile.delay_between_sec,
            skip_running=profile.skip_if_running,
            label=f"набора «{profile.name}»",
        )

    def _run_batch(self, apps: list[AppEntry], *, delay: float, skip_running: bool, label: str) -> None:
        self._launching = True
        self.launch_primary_btn.configure(state=tk.DISABLED)
        self.status_label.configure(text=f"Запуск {label} (0/{len(apps)})...")

        def on_progress(idx: int, total: int, result: LaunchResult) -> None:
            if self.winfo_exists():
                self.after(
                    0,
                    lambda: self.status_label.configure(
                        text=f"Запуск {label}: {result.app.name} ({idx}/{total}) — {result.message}"
                    ),
                )

        def worker() -> None:
            results = launch_apps_batch(
                apps,
                delay_between_sec=delay,
                skip_if_running=skip_running,
                on_progress=on_progress,
            )
            if self.winfo_exists():
                self.after(0, lambda: self._on_batch_done(results, label))

        threading.Thread(target=worker, daemon=True).start()

    def _on_batch_done(self, results: list[LaunchResult], label: str) -> None:
        self._launching = False
        self.launch_primary_btn.configure(state=tk.NORMAL)

        launched = sum(1 for r in results if r.status == "launched")
        skipped = sum(1 for r in results if r.status == "skipped_running")
        errors = [r for r in results if r.status == "error"]

        parts = [f"Запущено: {launched}"]
        if skipped:
            parts.append(f"уже работали: {skipped}")
        if errors:
            parts.append(f"ошибок: {len(errors)}")
        self.status_label.configure(text=f"Готово ({label}): " + ", ".join(parts))

        if errors:
            err_lines = "\n".join(f"• {r.app.name}: {r.message}" for r in errors)
            messagebox.showwarning("Не всё удалось запустить", err_lines, parent=self)
        elif self._minimize_var.get() and self.state() != "withdrawn":
            self.hide_to_tray()

        self.after(1600, self.refresh_running_statuses)

    def refresh_running_statuses(self) -> None:
        """Query running Windows processes asynchronously and refresh status pills."""
        def worker() -> None:
            procs = get_running_processes()
            if self.winfo_exists():
                self.after(0, lambda: self._apply_running_statuses(procs))

        threading.Thread(target=worker, daemon=True).start()

    def _apply_running_statuses(self, procs: set[str]) -> None:
        if procs != self._running_procs:
            self._running_procs = procs
            self._render_apps()
