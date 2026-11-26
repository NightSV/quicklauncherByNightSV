"""JSON persistence and initial starter configuration."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Callable

from .discovery import KNOWN_APPS, discover_known_apps
from .models import AppEntry, LauncherConfig, Profile, new_id

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.json"


def create_default_config(
    discover_fn: Callable[[], list[AppEntry]] = discover_known_apps,
) -> LauncherConfig:
    """Build an initial configuration from installed popular applications."""
    apps = discover_fn()
    starter_names = {item.name.lower() for item in KNOWN_APPS if item.starter_bundle}
    starter_ids = [app.id for app in apps if app.name.lower() in starter_names]

    profiles: list[Profile] = []
    if starter_ids:
        profiles.append(
            Profile(
                id=new_id(),
                name="Старт дня",
                description="Spotify, Discord и Telegram в один клик",
                color="#1DB954",
                app_ids=starter_ids,
                delay_between_sec=0.5,
                skip_if_running=True,
            )
        )
    else:
        profiles.append(
            Profile(
                id=new_id(),
                name="Мой набор",
                description="Добавьте программы и запускайте их вместе",
                color="#5865F2",
                app_ids=[app.id for app in apps[:3]],
                delay_between_sec=0.5,
                skip_if_running=True,
            )
        )

    return LauncherConfig(
        apps=apps,
        profiles=profiles,
        selected_profile_id=profiles[0].id if profiles else None,
        minimize_on_launch=True,
    )


def load_config(config_path: Path | str = DEFAULT_CONFIG_PATH) -> LauncherConfig:
    """Load launcher config from disk, or generate and save defaults on first run."""
    path = Path(config_path)
    if not path.exists():
        cfg = create_default_config()
        save_config(cfg, path)
        return cfg

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("Invalid config root")
        cfg = LauncherConfig.from_dict(raw)
        if cfg.selected_profile_id and cfg.get_profile(cfg.selected_profile_id) is None:
            cfg.selected_profile_id = cfg.profiles[0].id if cfg.profiles else None
        return cfg
    except (OSError, ValueError, json.JSONDecodeError):
        cfg = create_default_config()
        save_config(cfg, path)
        return cfg


def save_config(config: LauncherConfig, config_path: Path | str = DEFAULT_CONFIG_PATH) -> None:
    """Persist launcher config atomically."""
    path = Path(config_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".tmp")
    payload = json.dumps(config.to_dict(), ensure_ascii=False, indent=2)
    tmp_path.write_text(payload, encoding="utf-8")
    os.replace(tmp_path, path)
