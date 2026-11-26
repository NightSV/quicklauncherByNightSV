"""Modal dialogs for adding/editing apps, profiles, and auto-discovery."""

from __future__ import annotations

from pathlib import Path
import threading
import tkinter as tk
from tkinter import filedialog, messagebox
from typing import Callable

from ..discovery import color_for_name, discover_all_apps
from ..models import AppEntry, Profile, new_id
from ..runner import launch_app
from .theme import ACCENT_SWATCHES, COLORS, FONTS, apply_dark_titlebar
from .widgets import FlatButton, ScrollableFrame


def _center_modal(win: tk.Toplevel, parent: tk.Misc, width: int, height: int) -> None:
    win.update_idletasks()
    final_w = min(max(width, win.winfo_reqwidth()), max(420, win.winfo_screenwidth() - 60))
    final_h = min(max(height, win.winfo_reqheight()), max(360, win.winfo_screenheight() - 80))
    px = parent.winfo_rootx() + (parent.winfo_width() - final_w) // 2
    py = parent.winfo_rooty() + (parent.winfo_height() - final_h) // 2
    win.geometry(f"{final_w}x{final_h}+{max(20, px)}+{max(20, py)}")


def _make_entry(parent: tk.Misc, variable: tk.StringVar, width: int = 44) -> tk.Entry:
    return tk.Entry(
        parent,
        textvariable=variable,
        bg=COLORS["input_bg"],
        fg=COLORS["text"],
        insertbackground=COLORS["text"],
        relief=tk.FLAT,
        highlightthickness=1,
        highlightbackground=COLORS["border"],
        highlightcolor=COLORS["accent"],
        font=FONTS["body"],
        width=width,
    )


class AppEditorDialog(tk.Toplevel):
    """Dialog to create or edit an AppEntry."""

    def __init__(
        self,
        parent: tk.Misc,
        app: AppEntry | None = None,
        on_save: Callable[[AppEntry], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.title("Редактировать программу" if app else "Добавить программу")
        self.configure(bg=COLORS["bg"])
        self.resizable(True, True)
        self.minsize(480, 480)
        self.transient(parent)
        self.grab_set()
        apply_dark_titlebar(self)

        self._existing = app
        self._on_save = on_save
        self.result: AppEntry | None = None

        self.name_var = tk.StringVar(value=app.name if app else "")
        self.path_var = tk.StringVar(value=app.path if app else "")
        self.args_var = tk.StringVar(value=app.args if app else "")
        self.wd_var = tk.StringVar(value=app.working_dir if app else "")
        self.proc_var = tk.StringVar(value=app.process_name if app else "")
        self.color_var = tk.StringVar(value=app.color if app else ACCENT_SWATCHES[0])

        self._build_ui()
        _center_modal(self, parent, 560, 495)
        self.bind("<Escape>", lambda _e: self.destroy())

    def _build_ui(self) -> None:
        container = tk.Frame(self, bg=COLORS["bg"], padx=22, pady=18)
        container.pack(fill=tk.BOTH, expand=True)

        tk.Label(
            container,
            text="Настройка программы",
            bg=COLORS["bg"],
            fg=COLORS["text"],
            font=FONTS["h2"],
        ).pack(anchor="w", pady=(0, 12))

        # Name
        tk.Label(container, text="Название", bg=COLORS["bg"], fg=COLORS["text_muted"], font=FONTS["small_bold"]).pack(anchor="w")
        name_entry = _make_entry(container, self.name_var)
        name_entry.pack(fill=tk.X, pady=(4, 10), ipady=6)
        name_entry.focus_set()

        # Path + Browse
        tk.Label(
            container,
            text="Путь (.exe, .lnk, .bat) или URL",
            bg=COLORS["bg"],
            fg=COLORS["text_muted"],
            font=FONTS["small_bold"],
        ).pack(anchor="w")
        path_row = tk.Frame(container, bg=COLORS["bg"])
        path_row.pack(fill=tk.X, pady=(4, 10))
        path_entry = _make_entry(path_row, self.path_var, width=36)
        path_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=6)
        FlatButton(
            path_row,
            text="Обзор...",
            command=self._browse_file,
            padx=10,
            pady=5,
        ).pack(side=tk.LEFT, padx=(8, 0))

        # Args
        tk.Label(
            container,
            text="Аргументы запуска (необязательно)",
            bg=COLORS["bg"],
            fg=COLORS["text_muted"],
            font=FONTS["small_bold"],
        ).pack(anchor="w")
        _make_entry(container, self.args_var).pack(fill=tk.X, pady=(4, 10), ipady=6)

        # Working dir
        tk.Label(
            container,
            text="Рабочая папка (необязательно)",
            bg=COLORS["bg"],
            fg=COLORS["text_muted"],
            font=FONTS["small_bold"],
        ).pack(anchor="w")
        wd_row = tk.Frame(container, bg=COLORS["bg"])
        wd_row.pack(fill=tk.X, pady=(4, 10))
        _make_entry(wd_row, self.wd_var, width=36).pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=6)
        FlatButton(
            wd_row,
            text="Папка...",
            command=self._browse_dir,
            padx=10,
            pady=5,
        ).pack(side=tk.LEFT, padx=(8, 0))

        # Process name for status detection
        tk.Label(
            container,
            text="Имя процесса для проверки статуса (напр. Discord.exe)",
            bg=COLORS["bg"],
            fg=COLORS["text_muted"],
            font=FONTS["small_bold"],
        ).pack(anchor="w")
        _make_entry(container, self.proc_var).pack(fill=tk.X, pady=(4, 12), ipady=6)

        # Accent swatches
        tk.Label(
            container,
            text="Цвет иконки",
            bg=COLORS["bg"],
            fg=COLORS["text_muted"],
            font=FONTS["small_bold"],
        ).pack(anchor="w")
        swatch_row = tk.Frame(container, bg=COLORS["bg"])
        swatch_row.pack(anchor="w", pady=(6, 16))
        self._swatch_buttons: list[tuple[str, tk.Button]] = []
        for swatch in ACCENT_SWATCHES:
            btn = tk.Button(
                swatch_row,
                text="✓" if swatch == self.color_var.get() else "",
                bg=swatch,
                fg="#FFFFFF",
                activebackground=swatch,
                relief=tk.FLAT,
                bd=0,
                width=3,
                cursor="hand2",
                font=FONTS["small_bold"],
                command=lambda c=swatch: self._select_color(c),
            )
            btn.pack(side=tk.LEFT, padx=(0, 6))
            self._swatch_buttons.append((swatch, btn))

        # Footer buttons
        footer = tk.Frame(container, bg=COLORS["bg"])
        footer.pack(side=tk.BOTTOM, fill=tk.X, pady=(8, 0))
        FlatButton(
            footer,
            text="▶ Тест запуска",
            command=self._test_launch,
            bg=COLORS["surface"],
            hover_bg=COLORS["surface_hover"],
        ).pack(side=tk.LEFT)

        self.save_btn = FlatButton(
            footer,
            text="Сохранить",
            command=self._save,
            bg=COLORS["accent"],
            hover_bg=COLORS["accent_hover"],
        )
        self.save_btn.pack(side=tk.RIGHT)
        FlatButton(
            footer,
            text="Отмена",
            command=self.destroy,
            bg=COLORS["surface"],
            hover_bg=COLORS["surface_hover"],
        ).pack(side=tk.RIGHT, padx=(0, 8))

    def _select_color(self, color: str) -> None:
        self.color_var.set(color)
        for swatch, btn in self._swatch_buttons:
            btn.configure(text="✓" if swatch == color else "")

    def _browse_file(self) -> None:
        selected = filedialog.askopenfilename(
            parent=self,
            title="Выберите программу или ярлык",
            filetypes=[
                ("Программы и ярлыки", "*.exe;*.lnk;*.bat;*.cmd;*.url"),
                ("Все файлы", "*.*"),
            ],
        )
        if not selected:
            return
        self.path_var.set(selected)
        p = Path(selected)
        if not self.name_var.get().strip():
            self.name_var.set(p.stem)
            self._select_color(color_for_name(p.stem))
        if not self.wd_var.get().strip() and p.parent.is_dir():
            self.wd_var.set(str(p.parent))
        if not self.proc_var.get().strip() and p.suffix.lower() == ".exe":
            self.proc_var.set(p.name)

    def _browse_dir(self) -> None:
        selected = filedialog.askdirectory(parent=self, title="Выберите рабочую папку")
        if selected:
            self.wd_var.set(selected)

    def _build_entry(self) -> AppEntry | None:
        name = self.name_var.get().strip()
        path = self.path_var.get().strip()
        if not name:
            messagebox.showwarning("Проверка", "Введите название программы.", parent=self)
            return None
        if not path:
            messagebox.showwarning("Проверка", "Укажите путь или команду запуска.", parent=self)
            return None

        return AppEntry(
            id=self._existing.id if self._existing else new_id(),
            name=name,
            path=path,
            args=self.args_var.get().strip(),
            working_dir=self.wd_var.get().strip(),
            color=self.color_var.get() or color_for_name(name),
            process_name=self.proc_var.get().strip(),
            delay_after_sec=self._existing.delay_after_sec if self._existing else 0.0,
        )

    def _test_launch(self) -> None:
        entry = self._build_entry()
        if entry is None:
            return
        res = launch_app(entry)
        if res.status == "error":
            messagebox.showerror("Ошибка запуска", res.message, parent=self)

    def _save(self) -> None:
        entry = self._build_entry()
        if entry is None:
            return
        self.result = entry
        if self._on_save is not None:
            self._on_save(entry)
        self.destroy()


class ProfileEditorDialog(tk.Toplevel):
    """Dialog to create or edit a Profile preset."""

    def __init__(
        self,
        parent: tk.Misc,
        apps: list[AppEntry],
        profile: Profile | None = None,
        on_save: Callable[[Profile], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.title("Редактировать набор" if profile else "Новый набор программ")
        self.configure(bg=COLORS["bg"])
        self.resizable(True, True)
        self.minsize(480, 520)
        self.transient(parent)
        self.grab_set()
        apply_dark_titlebar(self)

        self._apps = apps
        self._existing = profile
        self._on_save = on_save
        self.result: Profile | None = None

        self.name_var = tk.StringVar(value=profile.name if profile else "")
        self.desc_var = tk.StringVar(value=profile.description if profile else "")
        self.delay_var = tk.StringVar(value=str(profile.delay_between_sec if profile else 0.5))
        self.skip_var = tk.BooleanVar(value=profile.skip_if_running if profile else True)
        self.color_var = tk.StringVar(value=profile.color if profile else ACCENT_SWATCHES[0])

        selected_ids = set(profile.app_ids) if profile else set()
        self._app_vars: dict[str, tk.BooleanVar] = {
            app.id: tk.BooleanVar(value=(app.id in selected_ids)) for app in apps
        }

        self._build_ui()
        _center_modal(self, parent, 540, 560)
        self.bind("<Escape>", lambda _e: self.destroy())

    def _build_ui(self) -> None:
        container = tk.Frame(self, bg=COLORS["bg"], padx=22, pady=18)
        container.pack(fill=tk.BOTH, expand=True)

        tk.Label(
            container,
            text="Настройки набора",
            bg=COLORS["bg"],
            fg=COLORS["text"],
            font=FONTS["h2"],
        ).pack(anchor="w", pady=(0, 12))

        tk.Label(container, text="Название набора", bg=COLORS["bg"], fg=COLORS["text_muted"], font=FONTS["small_bold"]).pack(anchor="w")
        name_entry = _make_entry(container, self.name_var)
        name_entry.pack(fill=tk.X, pady=(4, 10), ipady=6)
        name_entry.focus_set()

        tk.Label(container, text="Описание (необязательно)", bg=COLORS["bg"], fg=COLORS["text_muted"], font=FONTS["small_bold"]).pack(anchor="w")
        _make_entry(container, self.desc_var).pack(fill=tk.X, pady=(4, 10), ipady=6)

        options_row = tk.Frame(container, bg=COLORS["bg"])
        options_row.pack(fill=tk.X, pady=(0, 10))
        tk.Label(
            options_row,
            text="Пауза между запусками (сек):",
            bg=COLORS["bg"],
            fg=COLORS["text_muted"],
            font=FONTS["small_bold"],
        ).pack(side=tk.LEFT)
        delay_entry = _make_entry(options_row, self.delay_var, width=8)
        delay_entry.pack(side=tk.LEFT, padx=(8, 16), ipady=4)

        tk.Checkbutton(
            container,
            text="Пропускать программы, которые уже запущены",
            variable=self.skip_var,
            bg=COLORS["bg"],
            fg=COLORS["text"],
            selectcolor=COLORS["input_bg"],
            activebackground=COLORS["bg"],
            activeforeground=COLORS["text"],
            font=FONTS["body"],
            highlightthickness=0,
        ).pack(anchor="w", pady=(0, 10))

        # Color swatches
        swatch_row = tk.Frame(container, bg=COLORS["bg"])
        swatch_row.pack(fill=tk.X, pady=(0, 12))
        tk.Label(swatch_row, text="Цвет:", bg=COLORS["bg"], fg=COLORS["text_muted"], font=FONTS["small_bold"]).pack(side=tk.LEFT, padx=(0, 8))
        self._swatch_buttons: list[tuple[str, tk.Button]] = []
        for swatch in ACCENT_SWATCHES:
            btn = tk.Button(
                swatch_row,
                text="✓" if swatch == self.color_var.get() else "",
                bg=swatch,
                fg="#FFFFFF",
                activebackground=swatch,
                relief=tk.FLAT,
                bd=0,
                width=3,
                cursor="hand2",
                font=FONTS["small_bold"],
                command=lambda c=swatch: self._select_color(c),
            )
            btn.pack(side=tk.LEFT, padx=(0, 5))
            self._swatch_buttons.append((swatch, btn))

        # Apps checklist header
        apps_hdr = tk.Frame(container, bg=COLORS["bg"])
        apps_hdr.pack(fill=tk.X, pady=(2, 6))
        tk.Label(
            apps_hdr,
            text="Программы в наборе:",
            bg=COLORS["bg"],
            fg=COLORS["text_muted"],
            font=FONTS["small_bold"],
        ).pack(side=tk.LEFT)
        FlatButton(
            apps_hdr,
            text="Снять всё",
            command=lambda: self._set_all(False),
            bg=COLORS["surface"],
            hover_bg=COLORS["surface_hover"],
            font=FONTS["small"],
            padx=8,
            pady=2,
        ).pack(side=tk.RIGHT)
        FlatButton(
            apps_hdr,
            text="Выбрать все",
            command=lambda: self._set_all(True),
            bg=COLORS["surface"],
            hover_bg=COLORS["surface_hover"],
            font=FONTS["small"],
            padx=8,
            pady=2,
        ).pack(side=tk.RIGHT, padx=(0, 6))

        footer = tk.Frame(container, bg=COLORS["bg"])
        footer.pack(side=tk.BOTTOM, fill=tk.X)
        self.save_btn = FlatButton(
            footer,
            text="Сохранить набор",
            command=self._save,
            bg=COLORS["accent"],
            hover_bg=COLORS["accent_hover"],
        )
        self.save_btn.pack(side=tk.RIGHT)
        FlatButton(
            footer,
            text="Отмена",
            command=self.destroy,
            bg=COLORS["surface"],
            hover_bg=COLORS["surface_hover"],
        ).pack(side=tk.RIGHT, padx=(0, 8))

        list_frame = tk.Frame(container, bg=COLORS["surface"], highlightthickness=1, highlightbackground=COLORS["border"])
        list_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 14))

        scroll = ScrollableFrame(list_frame, bg=COLORS["surface"], height=160)
        scroll.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)

        if not self._apps:
            tk.Label(
                scroll.inner,
                text="В библиотеке пока нет программ. Сначала добавьте их.",
                bg=COLORS["surface"],
                fg=COLORS["text_dim"],
                font=FONTS["body"],
                pady=20,
            ).pack()
        else:
            for app in self._apps:
                row = tk.Frame(scroll.inner, bg=COLORS["surface"], pady=4, padx=6)
                row.pack(fill=tk.X)
                tk.Checkbutton(
                    row,
                    text=app.name,
                    variable=self._app_vars[app.id],
                    bg=COLORS["surface"],
                    fg=COLORS["text"],
                    selectcolor=COLORS["input_bg"],
                    activebackground=COLORS["surface"],
                    activeforeground=COLORS["text"],
                    font=FONTS["body_bold"],
                    highlightthickness=0,
                ).pack(side=tk.LEFT)
                tk.Label(
                    row,
                    text=Path(app.path).name if app.path else "",
                    bg=COLORS["surface"],
                    fg=COLORS["text_dim"],
                    font=FONTS["small"],
                ).pack(side=tk.RIGHT)

    def _select_color(self, color: str) -> None:
        self.color_var.set(color)
        for swatch, btn in self._swatch_buttons:
            btn.configure(text="✓" if swatch == color else "")

    def _set_all(self, value: bool) -> None:
        for var in self._app_vars.values():
            var.set(value)

    def _save(self) -> None:
        name = self.name_var.get().strip()
        if not name:
            messagebox.showwarning("Проверка", "Введите название набора.", parent=self)
            return
        try:
            delay = max(0.0, float(self.delay_var.get().replace(",", ".").strip() or "0"))
        except ValueError:
            messagebox.showwarning("Проверка", "Пауза должна быть числом (например, 0.5).", parent=self)
            return

        selected_ids = [app.id for app in self._apps if self._app_vars[app.id].get()]
        profile = Profile(
            id=self._existing.id if self._existing else new_id(),
            name=name,
            description=self.desc_var.get().strip(),
            color=self.color_var.get() or ACCENT_SWATCHES[0],
            app_ids=selected_ids,
            delay_between_sec=delay,
            skip_if_running=self.skip_var.get(),
        )
        self.result = profile
        if self._on_save is not None:
            self._on_save(profile)
        self.destroy()


class DiscoveryDialog(tk.Toplevel):
    """Modal that scans Start Menu & common paths so user can bulk-import apps."""

    def __init__(
        self,
        parent: tk.Misc,
        existing_apps: list[AppEntry],
        on_import: Callable[[list[AppEntry]], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.title("Поиск установленных программ")
        self.configure(bg=COLORS["bg"])
        self.resizable(True, True)
        self.minsize(520, 440)
        self.transient(parent)
        self.grab_set()
        apply_dark_titlebar(self)

        self._existing_keys = {
            f"{a.name.strip().lower()}|{a.path.strip().lower()}" for a in existing_apps
        }
        self._existing_names = {a.name.strip().lower() for a in existing_apps}
        self._on_import = on_import
        self._discovered: list[AppEntry] = []
        self._vars: dict[str, tk.BooleanVar] = {}
        self.filter_var = tk.StringVar()
        self.filter_var.trace_add("write", lambda *_: self._render_list())

        self._build_ui()
        _center_modal(self, parent, 620, 540)
        self.bind("<Escape>", lambda _e: self.destroy())
        self._start_scan()

    def _build_ui(self) -> None:
        container = tk.Frame(self, bg=COLORS["bg"], padx=20, pady=18)
        container.pack(fill=tk.BOTH, expand=True)

        tk.Label(
            container,
            text="Найденные программы на ПК",
            bg=COLORS["bg"],
            fg=COLORS["text"],
            font=FONTS["h2"],
        ).pack(anchor="w")

        self.status_label = tk.Label(
            container,
            text="Сканирую меню «Пуск» и стандартные папки...",
            bg=COLORS["bg"],
            fg=COLORS["text_muted"],
            font=FONTS["small"],
        )
        self.status_label.pack(anchor="w", pady=(2, 10))

        search_row = tk.Frame(container, bg=COLORS["bg"])
        search_row.pack(fill=tk.X, pady=(0, 10))
        tk.Label(search_row, text="Фильтр:", bg=COLORS["bg"], fg=COLORS["text_muted"], font=FONTS["small_bold"]).pack(side=tk.LEFT, padx=(0, 8))
        _make_entry(search_row, self.filter_var).pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=5)

        footer = tk.Frame(container, bg=COLORS["bg"])
        footer.pack(side=tk.BOTTOM, fill=tk.X)
        self.import_btn = FlatButton(
            footer,
            text="Добавить выбранные",
            command=self._import_selected,
            bg=COLORS["success"],
            hover_bg=COLORS["success_hover"],
        )
        self.import_btn.pack(side=tk.RIGHT)
        FlatButton(
            footer,
            text="Закрыть",
            command=self.destroy,
            bg=COLORS["surface"],
            hover_bg=COLORS["surface_hover"],
        ).pack(side=tk.RIGHT, padx=(0, 8))

        list_frame = tk.Frame(container, bg=COLORS["surface"], highlightthickness=1, highlightbackground=COLORS["border"])
        list_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 12))
        self.scroll = ScrollableFrame(list_frame, bg=COLORS["surface"], height=200)
        self.scroll.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)

    def _start_scan(self) -> None:
        def worker() -> None:
            apps = discover_all_apps(include_start_menu=True)
            if self.winfo_exists():
                self.after(0, lambda: self._on_scan_complete(apps))

        threading.Thread(target=worker, daemon=True).start()

    def _on_scan_complete(self, apps: list[AppEntry]) -> None:
        if not self.winfo_exists():
            return
        self._discovered = apps
        self._vars = {app.id: tk.BooleanVar(value=False) for app in apps}
        new_count = sum(1 for a in apps if a.name.strip().lower() not in self._existing_names)
        self.status_label.configure(
            text=f"Найдено программ: {len(apps)} (новых: {new_count}). Отметьте нужные для импорта."
        )
        self._render_list()

    def _render_list(self) -> None:
        for child in self.scroll.inner.winfo_children():
            child.destroy()

        query = self.filter_var.get().strip().lower()
        items = [
            app
            for app in self._discovered
            if not query or query in app.name.lower() or query in app.path.lower()
        ]
        if not items:
            tk.Label(
                self.scroll.inner,
                text="Ничего не найдено." if self._discovered else "Идёт поиск...",
                bg=COLORS["surface"],
                fg=COLORS["text_dim"],
                font=FONTS["body"],
                pady=24,
            ).pack()
            return

        for app in items:
            already = (
                app.name.strip().lower() in self._existing_names
                or f"{app.name.strip().lower()}|{app.path.strip().lower()}" in self._existing_keys
            )
            row = tk.Frame(self.scroll.inner, bg=COLORS["surface"], padx=8, pady=4)
            row.pack(fill=tk.X)
            chk = tk.Checkbutton(
                row,
                text=app.name,
                variable=self._vars[app.id],
                bg=COLORS["surface"],
                fg=COLORS["text_dim"] if already else COLORS["text"],
                selectcolor=COLORS["input_bg"],
                activebackground=COLORS["surface"],
                activeforeground=COLORS["text"],
                font=FONTS["body_bold"],
                highlightthickness=0,
            )
            chk.pack(side=tk.LEFT)

            right_text = "Уже добавлено" if already else Path(app.path).name
            tk.Label(
                row,
                text=right_text,
                bg=COLORS["surface"],
                fg=COLORS["success"] if already else COLORS["text_dim"],
                font=FONTS["small"],
            ).pack(side=tk.RIGHT)

    def _import_selected(self) -> None:
        chosen = [app for app in self._discovered if self._vars.get(app.id) and self._vars[app.id].get()]
        if not chosen:
            messagebox.showinfo("Импорт", "Отметьте хотя бы одну программу.", parent=self)
            return
        if self._on_import is not None:
            self._on_import(chosen)
        self.destroy()
