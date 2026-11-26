"""Process launching and running-state detection."""

from __future__ import annotations

import csv
from dataclasses import dataclass
import io
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Callable

from .models import AppEntry, Profile

CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
DETACHED_PROCESS = 0x00000008 if sys.platform == "win32" else 0
CREATE_NEW_PROCESS_GROUP = 0x00000200 if sys.platform == "win32" else 0


@dataclass(frozen=True)
class LaunchResult:
    """Outcome of attempting to launch a single AppEntry."""

    app: AppEntry
    status: str  # "launched", "skipped_running", "error"
    message: str = ""


def parse_args(args: str) -> list[str]:
    """Split an argument string while preserving Windows backslashes and quoted segments."""
    text = args.strip()
    if not text:
        return []

    tokens: list[str] = []
    current: list[str] = []
    quote_char: str | None = None
    in_token = False

    for ch in text:
        if quote_char is not None:
            if ch == quote_char:
                quote_char = None
            else:
                current.append(ch)
            in_token = True
        elif ch in ('"', "'"):
            quote_char = ch
            in_token = True
        elif ch.isspace():
            if in_token:
                tokens.append("".join(current))
                current.clear()
                in_token = False
        else:
            current.append(ch)
            in_token = True

    if in_token:
        tokens.append("".join(current))
    return tokens


def get_running_processes() -> set[str]:
    """Return lowercase executable names of currently running Windows processes."""
    if sys.platform != "win32":
        return set()
    try:
        proc = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=4,
            creationflags=CREATE_NO_WINDOW,
        )
        if proc.returncode != 0:
            return set()
        running: set[str] = set()
        reader = csv.reader(io.StringIO(proc.stdout))
        for row in reader:
            if row and row[0].strip():
                running.add(row[0].strip().lower())
        return running
    except (OSError, subprocess.SubprocessError):
        return set()


def is_app_running(app: AppEntry, running_processes: set[str] | None = None) -> bool:
    """Check whether the given app appears to be running."""
    proc_set = running_processes if running_processes is not None else get_running_processes()
    if not proc_set:
        return False

    if app.process_name:
        return app.process_name.strip().lower() in proc_set

    path_lower = app.path.strip().lower()
    if path_lower.endswith(".exe"):
        exe_name = Path(app.path).name.lower()
        # Ignore Squirrel Update.exe unless explicitly requested
        if exe_name != "update.exe":
            return exe_name in proc_set
    return False


def _is_shell_target(target: str) -> bool:
    lower = target.lower()
    return (
        lower.startswith(("http://", "https://", "shell:", "ms-"))
        or lower.endswith((".lnk", ".url"))
    )


def launch_app(
    app: AppEntry,
    *,
    skip_if_running: bool = False,
    running_processes: set[str] | None = None,
) -> LaunchResult:
    """Launch a single application, shortcut, script, or URL."""
    target = os.path.expandvars(app.path.strip().strip('"'))
    if not target:
        return LaunchResult(app=app, status="error", message="Не указан путь к программе")

    if skip_if_running and is_app_running(app, running_processes):
        return LaunchResult(app=app, status="skipped_running", message="Уже запущено")

    try:
        if _is_shell_target(target):
            if target.lower().endswith((".lnk", ".url")) and not Path(target).exists():
                return LaunchResult(app=app, status="error", message=f"Файл не найден: {target}")
            if sys.platform == "win32":
                os.startfile(target)  # type: ignore[attr-defined]
            else:
                subprocess.Popen(["xdg-open", target])
            return LaunchResult(app=app, status="launched", message="Запущено")

        target_path = Path(target)
        # Allow bare commands on PATH (e.g. notepad.exe) or existing files
        if ("\\" in target or "/" in target) and not target_path.exists():
            return LaunchResult(app=app, status="error", message=f"Файл не найден: {target}")

        cmd = [target, *parse_args(app.args)]
        cwd: str | None = None
        if app.working_dir.strip():
            expanded_wd = os.path.expandvars(app.working_dir.strip())
            if Path(expanded_wd).is_dir():
                cwd = expanded_wd
        elif target_path.parent.is_dir():
            cwd = str(target_path.parent)

        kwargs: dict = {
            "cwd": cwd,
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
        }
        if sys.platform == "win32":
            kwargs["creationflags"] = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP

        subprocess.Popen(cmd, **kwargs)
        return LaunchResult(app=app, status="launched", message="Запущено")
    except OSError as exc:
        return LaunchResult(app=app, status="error", message=str(exc))


def launch_apps_batch(
    apps: list[AppEntry],
    *,
    delay_between_sec: float = 0.4,
    skip_if_running: bool = False,
    on_progress: Callable[[int, int, LaunchResult], None] | None = None,
) -> list[LaunchResult]:
    """Launch a sequence of applications with optional delays and progress callbacks."""
    results: list[LaunchResult] = []
    running = get_running_processes() if skip_if_running else set()
    total = len(apps)

    for index, app in enumerate(apps):
        result = launch_app(app, skip_if_running=skip_if_running, running_processes=running)
        results.append(result)
        if on_progress is not None:
            on_progress(index + 1, total, result)

        if index < total - 1 and result.status == "launched":
            wait_sec = max(0.0, app.delay_after_sec or delay_between_sec)
            if wait_sec > 0:
                time.sleep(wait_sec)

    return results


def launch_profile(
    profile: Profile,
    all_apps: list[AppEntry],
    on_progress: Callable[[int, int, LaunchResult], None] | None = None,
) -> list[LaunchResult]:
    """Resolve and launch all applications belonging to a profile."""
    apps_by_id = {app.id: app for app in all_apps}
    ordered_apps = [apps_by_id[app_id] for app_id in profile.app_ids if app_id in apps_by_id]
    return launch_apps_batch(
        ordered_apps,
        delay_between_sec=profile.delay_between_sec,
        skip_if_running=profile.skip_if_running,
        on_progress=on_progress,
    )
