"""Auto-discovery of installed Windows applications and Start Menu shortcuts."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Iterable

from .models import AppEntry, new_id

CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

_IGNORED_KEYWORDS = (
    "uninstall",
    "удалить",
    "деинсталл",
    "readme",
    "help",
    "manual",
    "documentation",
    "website",
    "license",
    "changelog",
    "support",
    "updater",
)


@dataclass(frozen=True)
class KnownAppTemplate:
    """Signature for a well-known Windows application."""

    name: str
    candidates: tuple[str, ...]
    args: str = ""
    color: str = "#5865F2"
    process_name: str = ""
    starter_bundle: bool = False


KNOWN_APPS: tuple[KnownAppTemplate, ...] = (
    KnownAppTemplate(
        name="Spotify",
        candidates=(
            r"%APPDATA%\Spotify\Spotify.exe",
            r"%LOCALAPPDATA%\Microsoft\WindowsApps\Spotify.exe",
        ),
        color="#1DB954",
        process_name="Spotify.exe",
        starter_bundle=True,
    ),
    KnownAppTemplate(
        name="Discord",
        candidates=(
            r"%LOCALAPPDATA%\Discord\Update.exe",
            r"%LOCALAPPDATA%\Discord\app-*\Discord.exe",
        ),
        args="--processStart Discord.exe",
        color="#5865F2",
        process_name="Discord.exe",
        starter_bundle=True,
    ),
    KnownAppTemplate(
        name="Telegram",
        candidates=(
            r"%APPDATA%\Telegram Desktop\Telegram.exe",
            r"%LOCALAPPDATA%\Telegram Desktop\Telegram.exe",
            r"%LOCALAPPDATA%\Microsoft\WindowsApps\Telegram.exe",
        ),
        color="#2AABEE",
        process_name="Telegram.exe",
        starter_bundle=True,
    ),
    KnownAppTemplate(
        name="Google Chrome",
        candidates=(
            r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
            r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
            r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe",
        ),
        color="#4285F4",
        process_name="chrome.exe",
    ),
    KnownAppTemplate(
        name="Firefox",
        candidates=(
            r"%ProgramFiles%\Mozilla Firefox\firefox.exe",
            r"%ProgramFiles(x86)%\Mozilla Firefox\firefox.exe",
        ),
        color="#FF7139",
        process_name="firefox.exe",
    ),
    KnownAppTemplate(
        name="Steam",
        candidates=(
            r"%ProgramFiles(x86)%\Steam\steam.exe",
            r"%ProgramFiles%\Steam\steam.exe",
        ),
        color="#1B2838",
        process_name="steam.exe",
    ),
    KnownAppTemplate(
        name="VS Code",
        candidates=(
            r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe",
            r"%ProgramFiles%\Microsoft VS Code\Code.exe",
        ),
        color="#007ACC",
        process_name="Code.exe",
    ),
    KnownAppTemplate(
        name="Obsidian",
        candidates=(
            r"%LOCALAPPDATA%\Programs\Obsidian\Obsidian.exe",
            r"%LOCALAPPDATA%\Obsidian\Obsidian.exe",
        ),
        color="#7C3AED",
        process_name="Obsidian.exe",
    ),
    KnownAppTemplate(
        name="Яндекс Музыка",
        candidates=(
            r"%LOCALAPPDATA%\Programs\YandexMusic\Яндекс Музыка.exe",
        ),
        color="#FFCC00",
        process_name="Яндекс Музыка.exe",
    ),
)

_DEFAULT_PALETTE = (
    "#5865F2",
    "#1DB954",
    "#2AABEE",
    "#EC4899",
    "#F59E0B",
    "#8B5CF6",
    "#10B981",
    "#EF4444",
)


def _expand_path(pattern: str) -> list[Path]:
    expanded = os.path.expandvars(pattern)
    if "*" in expanded:
        parent = Path(expanded).parent
        grandparent = parent.parent
        if grandparent.exists():
            return sorted(grandparent.glob(f"{parent.name}/{Path(expanded).name}"), reverse=True)
        return []
    path = Path(expanded)
    return [path] if path.exists() else []


def color_for_name(name: str) -> str:
    """Pick a deterministic accent color from a name."""
    lower = name.lower()
    if "spotify" in lower:
        return "#1DB954"
    if "discord" in lower:
        return "#5865F2"
    if "telegram" in lower:
        return "#2AABEE"
    if "steam" in lower:
        return "#2A475E"
    if "firefox" in lower:
        return "#FF7139"
    if "obsidian" in lower:
        return "#7C3AED"
    if "code" in lower:
        return "#007ACC"
    idx = sum(ord(c) for c in name) % len(_DEFAULT_PALETTE)
    return _DEFAULT_PALETTE[idx]


def discover_known_apps() -> list[AppEntry]:
    """Detect well-known applications installed in standard Windows paths."""
    found: list[AppEntry] = []
    for template in KNOWN_APPS:
        matched_path: Path | None = None
        for pattern in template.candidates:
            hits = _expand_path(pattern)
            if hits:
                matched_path = hits[0]
                break
        if matched_path is None:
            continue

        # Only pass Squirrel --processStart args when targeting Update.exe
        args = template.args if matched_path.name.lower() == "update.exe" else ""
        found.append(
            AppEntry(
                id=new_id(),
                name=template.name,
                path=str(matched_path),
                args=args,
                working_dir=str(matched_path.parent),
                color=template.color,
                process_name=template.process_name or matched_path.name,
            )
        )
    return found


def _default_start_menu_dirs() -> list[Path]:
    dirs: list[Path] = []
    for env_var in ("APPDATA", "ProgramData"):
        base = os.environ.get(env_var)
        if base:
            candidate = Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
            if candidate.exists():
                dirs.append(candidate)
    return dirs


def _resolve_lnk_batch(lnk_paths: list[Path]) -> dict[str, tuple[str, str, str]]:
    """Resolve Windows .lnk targets in a single headless PowerShell invocation."""
    if sys.platform != "win32" or not lnk_paths:
        return {}

    paths_json = json.dumps([str(p) for p in lnk_paths], ensure_ascii=False)
    ps_script = (
        "$ErrorActionPreference='SilentlyContinue';"
        "$shell = New-Object -ComObject WScript.Shell;"
        f"$items = ConvertFrom-Json -InputObject '{paths_json.replace(chr(39), chr(39)*2)}';"
        "$out = foreach ($p in $items) {"
        "  $s = $shell.CreateShortcut($p);"
        "  [PSCustomObject]@{ lnk=$p; target=$s.TargetPath; args=$s.Arguments; wd=$s.WorkingDirectory }"
        "};"
        "$out | ConvertTo-Json -Compress"
    )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=8,
            creationflags=CREATE_NO_WINDOW,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return {}
        raw = json.loads(proc.stdout)
        records = raw if isinstance(raw, list) else [raw]
        resolved: dict[str, tuple[str, str, str]] = {}
        for rec in records:
            if not isinstance(rec, dict):
                continue
            lnk = str(rec.get("lnk") or "")
            target = str(rec.get("target") or "")
            args = str(rec.get("args") or "")
            wd = str(rec.get("wd") or "")
            if lnk:
                resolved[lnk] = (target, args, wd)
        return resolved
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        return {}


def discover_start_menu_apps(menu_dirs: Iterable[Path] | None = None, resolve_shortcuts: bool = True) -> list[AppEntry]:
    """Scan Windows Start Menu shortcuts and return discovered app entries."""
    dirs = list(menu_dirs) if menu_dirs is not None else _default_start_menu_dirs()
    lnk_files: list[Path] = []
    for folder in dirs:
        if not folder.exists():
            continue
        for lnk in folder.rglob("*.lnk"):
            stem_lower = lnk.stem.lower()
            if any(word in stem_lower for word in _IGNORED_KEYWORDS):
                continue
            lnk_files.append(lnk)

    lnk_files = sorted(lnk_files, key=lambda p: p.stem.lower())[:150]
    resolved_map = _resolve_lnk_batch(lnk_files) if resolve_shortcuts else {}

    discovered: list[AppEntry] = []
    seen_names: set[str] = set()
    for lnk in lnk_files:
        name = lnk.stem.strip()
        key = name.lower()
        if not name or key in seen_names:
            continue

        target, args, wd = resolved_map.get(str(lnk), ("", "", ""))
        if target and Path(target).exists() and target.lower().endswith(".exe"):
            # Skip obvious system or helper binaries
            target_name = Path(target).name.lower()
            if "unins" in target_name or target_name in {"cmd.exe", "powershell.exe", "rundll32.exe"}:
                continue
            app_path = target
            process_name = Path(target).name
            working_dir = wd or str(Path(target).parent)
        else:
            # Keep the .lnk itself when target is empty (e.g. Store/AppModel shortcut)
            app_path = str(lnk)
            args = ""
            working_dir = ""
            process_name = ""

        seen_names.add(key)
        discovered.append(
            AppEntry(
                id=new_id(),
                name=name,
                path=app_path,
                args=args,
                working_dir=working_dir,
                color=color_for_name(name),
                process_name=process_name,
            )
        )
    return discovered


def discover_all_apps(include_start_menu: bool = True) -> list[AppEntry]:
    """Return deduplicated discovered applications, prioritizing known popular apps."""
    results: list[AppEntry] = []
    seen_names: set[str] = set()
    seen_paths: set[str] = set()

    for app in discover_known_apps():
        seen_names.add(app.name.lower())
        seen_paths.add(f"{app.path.lower()}|{app.args.lower()}")
        results.append(app)

    if include_start_menu:
        for app in discover_start_menu_apps():
            name_key = app.name.lower()
            path_key = f"{app.path.lower()}|{app.args.lower()}"
            if name_key in seen_names or path_key in seen_paths:
                continue
            seen_names.add(name_key)
            seen_paths.add(path_key)
            results.append(app)

    return results
