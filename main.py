"""Entry point for QuickLaunch."""

from __future__ import annotations

from pathlib import Path
import sys

from launcher.single_instance import SingleInstanceGuard
from launcher.ui.app_window import QuickLaunchApp
from launcher.ui.theme import enable_dpi_awareness


def main() -> int:
    enable_dpi_awareness()
    config_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent / "config.json"
    guard = SingleInstanceGuard(config_path)
    if not guard.acquire():
        return 0

    app: QuickLaunchApp | None = None
    try:
        app = QuickLaunchApp(config_path=config_path, instance_guard=guard)
        app.mainloop()
    finally:
        guard.release()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
