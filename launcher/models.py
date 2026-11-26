"""Data models for the application launcher."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any
import uuid


def new_id() -> str:
    """Generate a short unique identifier."""
    return uuid.uuid4().hex[:12]


@dataclass
class AppEntry:
    """Represents a single launchable program, shortcut, script, or URL."""

    id: str
    name: str
    path: str
    args: str = ""
    working_dir: str = ""
    color: str = "#5865F2"
    process_name: str = ""
    delay_after_sec: float = 0.0

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AppEntry":
        return cls(
            id=str(data.get("id") or new_id()),
            name=str(data.get("name") or "Без названия"),
            path=str(data.get("path") or ""),
            args=str(data.get("args") or ""),
            working_dir=str(data.get("working_dir") or ""),
            color=str(data.get("color") or "#5865F2"),
            process_name=str(data.get("process_name") or ""),
            delay_after_sec=float(data.get("delay_after_sec") or 0.0),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def monogram(self) -> str:
        """Return a 1-2 character badge label derived from the app name."""
        words = [w for w in self.name.strip().split() if w]
        if not words:
            return "?"
        if len(words) == 1:
            return words[0][:2].upper()
        return (words[0][0] + words[1][0]).upper()


@dataclass
class Profile:
    """Represents a named preset of applications launched together."""

    id: str
    name: str
    description: str = ""
    color: str = "#1DB954"
    app_ids: list[str] = field(default_factory=list)
    delay_between_sec: float = 0.4
    skip_if_running: bool = True

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Profile":
        raw_ids = data.get("app_ids") or []
        return cls(
            id=str(data.get("id") or new_id()),
            name=str(data.get("name") or "Новый набор"),
            description=str(data.get("description") or ""),
            color=str(data.get("color") or "#1DB954"),
            app_ids=[str(item) for item in raw_ids],
            delay_between_sec=float(data.get("delay_between_sec") if data.get("delay_between_sec") is not None else 0.4),
            skip_if_running=bool(data.get("skip_if_running", True)),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class LauncherConfig:
    """Root configuration persisted on disk."""

    apps: list[AppEntry] = field(default_factory=list)
    profiles: list[Profile] = field(default_factory=list)
    selected_profile_id: str | None = None
    minimize_on_launch: bool = True
    recent_profile_ids: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "LauncherConfig":
        apps = [AppEntry.from_dict(item) for item in (data.get("apps") or [])]
        valid_ids = {app.id for app in apps}
        profiles: list[Profile] = []
        for item in data.get("profiles") or []:
            profile = Profile.from_dict(item)
            profile.app_ids = [app_id for app_id in profile.app_ids if app_id in valid_ids]
            profiles.append(profile)
        valid_profile_ids = {p.id for p in profiles}
        selected = data.get("selected_profile_id")
        if selected is not None:
            selected = str(selected)
        recent = [
            str(pid)
            for pid in (data.get("recent_profile_ids") or [])
            if str(pid) in valid_profile_ids
        ][:5]
        return cls(
            apps=apps,
            profiles=profiles,
            selected_profile_id=selected,
            minimize_on_launch=bool(data.get("minimize_on_launch", True)),
            recent_profile_ids=recent,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "apps": [app.to_dict() for app in self.apps],
            "profiles": [profile.to_dict() for profile in self.profiles],
            "selected_profile_id": self.selected_profile_id,
            "minimize_on_launch": self.minimize_on_launch,
            "recent_profile_ids": list(self.recent_profile_ids),
        }

    def get_app(self, app_id: str) -> AppEntry | None:
        return next((app for app in self.apps if app.id == app_id), None)

    def get_profile(self, profile_id: str) -> Profile | None:
        return next((profile for profile in self.profiles if profile.id == profile_id), None)

    def record_recent_profile(self, profile_id: str, limit: int = 5) -> None:
        if self.get_profile(profile_id) is None:
            return
        updated = [profile_id] + [pid for pid in self.recent_profile_ids if pid != profile_id]
        self.recent_profile_ids = updated[:limit]

    def get_recent_profiles(self, limit: int = 5) -> list[Profile]:
        result: list[Profile] = []
        seen: set[str] = set()
        for pid in self.recent_profile_ids:
            prof = self.get_profile(pid)
            if prof is not None and prof.id not in seen:
                result.append(prof)
                seen.add(prof.id)
                if len(result) >= limit:
                    return result
        for prof in self.profiles:
            if prof.id not in seen:
                result.append(prof)
                seen.add(prof.id)
                if len(result) >= limit:
                    break
        return result

    def remove_app(self, app_id: str) -> None:
        self.apps = [app for app in self.apps if app.id != app_id]
        for profile in self.profiles:
            profile.app_ids = [item for item in profile.app_ids if item != app_id]

    def remove_profile(self, profile_id: str) -> None:
        self.profiles = [p for p in self.profiles if p.id != profile_id]
        self.recent_profile_ids = [pid for pid in self.recent_profile_ids if pid != profile_id]
        if self.selected_profile_id == profile_id:
            self.selected_profile_id = self.profiles[0].id if self.profiles else None
