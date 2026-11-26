"""JSON persistence and initial starter configuration."""

from __future__ import annotations

import json
import os
from pathlib import Path

from .models import LauncherConfig

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.json"


def create_default_config() -> LauncherConfig:
    """Build a clean, empty initial configuration with no preset profiles."""
    return LauncherConfig(
        apps=[],
        profiles=[],
        selected_profile_id=None,
        minimize_on_launch=True,
        recent_profile_ids=[],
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
