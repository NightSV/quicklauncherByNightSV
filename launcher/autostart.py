"""Windows Startup folder shortcut management for QuickLaunch."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
DEFAULT_BAT_PATH = Path(__file__).resolve().parent.parent / "run_launcher.bat"


def get_startup_shortcut_path(name: str = "QuickLaunch.lnk") -> Path:
    """Return the path to the shortcut inside the user's Windows Startup folder."""
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / name


def is_autostart_enabled(shortcut_path: Path | None = None) -> bool:
    """Check whether the Startup shortcut currently exists."""
    path = shortcut_path or get_startup_shortcut_path()
    return path.exists()


def enable_autostart(
    target_bat: Path = DEFAULT_BAT_PATH,
    shortcut_path: Path | None = None,
) -> Path:
    """Create a Startup .lnk shortcut pointing to run_launcher.bat (minimized window)."""
    if sys.platform != "win32":
        raise OSError("Автозапуск поддерживается только в Windows")

    bat = Path(target_bat).resolve()
    if not bat.exists():
        raise FileNotFoundError(f"Файл не найден: {bat}")

    lnk = shortcut_path or get_startup_shortcut_path()
    lnk.parent.mkdir(parents=True, exist_ok=True)

    def _ps_quote(value: str) -> str:
        return "'" + value.replace("'", "''") + "'"

    ps_script = (
        "$ws = New-Object -ComObject WScript.Shell;"
        f"$s = $ws.CreateShortcut({_ps_quote(str(lnk))});"
        f"$s.TargetPath = {_ps_quote(str(bat))};"
        f"$s.WorkingDirectory = {_ps_quote(str(bat.parent))};"
        "$s.WindowStyle = 7;"
        "$s.Description = 'QuickLaunch — автозапуск лаунчера программ';"
        "$s.Save()"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=8,
        creationflags=CREATE_NO_WINDOW,
    )
    if proc.returncode != 0 or not lnk.exists():
        raise OSError(proc.stderr.strip() or "Не удалось создать ярлык в автозагрузке")
    return lnk


def disable_autostart(shortcut_path: Path | None = None) -> bool:
    """Remove the Startup .lnk shortcut if present."""
    lnk = shortcut_path or get_startup_shortcut_path()
    if lnk.exists():
        lnk.unlink()
        return True
    return False
