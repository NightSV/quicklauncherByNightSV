"""Unit and smoke tests for QuickLaunch."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from launcher.autostart import disable_autostart, enable_autostart, is_autostart_enabled
from launcher.discovery import color_for_name, discover_start_menu_apps
from launcher.models import AppEntry, LauncherConfig, Profile
from launcher.runner import is_app_running, launch_app, launch_profile, parse_args
from launcher.single_instance import SingleInstanceGuard
from launcher.storage import create_default_config, load_config, save_config
from launcher.ui.app_window import QuickLaunchApp
from launcher.ui.dialogs import AppEditorDialog, ProfileEditorDialog
from launcher.ui.tray import ensure_app_icon


class ModelsTest(unittest.TestCase):
    def test_config_roundtrip_and_cleanup(self) -> None:
        spotify = AppEntry(id="a1", name="Spotify", path=r"C:\Apps\Spotify.exe", process_name="Spotify.exe")
        discord = AppEntry(id="a2", name="Discord", path=r"C:\Apps\Update.exe", args="--processStart Discord.exe")
        profile = Profile(id="p1", name="Старт дня", app_ids=["a1", "a2", "missing_id"])

        raw = LauncherConfig(apps=[spotify, discord], profiles=[profile], selected_profile_id="p1").to_dict()
        loaded = LauncherConfig.from_dict(raw)

        self.assertEqual(len(loaded.apps), 2)
        self.assertEqual(loaded.profiles[0].app_ids, ["a1", "a2"])

        loaded.remove_app("a1")
        self.assertEqual(loaded.profiles[0].app_ids, ["a2"])
        loaded.remove_profile("p1")
        self.assertIsNone(loaded.selected_profile_id)

    def test_monogram(self) -> None:
        self.assertEqual(AppEntry(id="1", name="Spotify", path="x").monogram(), "SP")
        self.assertEqual(AppEntry(id="2", name="Telegram Desktop", path="x").monogram(), "TD")

    def test_recent_profiles_limit_and_order(self) -> None:
        profiles = [Profile(id=f"p{i}", name=f"Set {i}") for i in range(7)]
        cfg = LauncherConfig(profiles=profiles)
        for pid in ("p0", "p2", "p4", "p1", "p6", "p2"):
            cfg.record_recent_profile(pid, limit=5)

        recent_ids = [p.id for p in cfg.get_recent_profiles(limit=5)]
        self.assertEqual(recent_ids, ["p2", "p6", "p1", "p4", "p0"])

        cfg.remove_profile("p6")
        recent_after_delete = [p.id for p in cfg.get_recent_profiles(limit=5)]
        self.assertEqual(len(recent_after_delete), 5)
        self.assertEqual(recent_after_delete[:4], ["p2", "p1", "p4", "p0"])


class StorageTest(unittest.TestCase):
    def test_save_load_and_recover_corrupt_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg = create_default_config()
            self.assertEqual(cfg.apps, [])
            self.assertEqual(cfg.profiles, [])
            self.assertIsNone(cfg.selected_profile_id)
            self.assertTrue(cfg.minimize_on_launch)

            cfg.apps.append(AppEntry(id="s1", name="Spotify", path="C:\\Spotify.exe"))
            cfg.profiles.append(Profile(id="p1", name="Мой набор", app_ids=["s1"]))
            cfg.selected_profile_id = "p1"

            save_config(cfg, cfg_path)
            reloaded = load_config(cfg_path)
            self.assertEqual(len(reloaded.apps), 1)
            self.assertEqual(reloaded.profiles[0].app_ids, ["s1"])

            cfg_path.write_text("{broken json", encoding="utf-8")
            recovered = load_config(cfg_path)
            self.assertIsInstance(recovered, LauncherConfig)
            self.assertEqual(recovered.profiles, [])


class DiscoveryTest(unittest.TestCase):
    def test_start_menu_filters_uninstallers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            menu = Path(tmp)
            (menu / "Spotify.lnk").write_bytes(b"")
            (menu / "Uninstall Spotify.lnk").write_bytes(b"")
            (menu / "Discord.lnk").write_bytes(b"")
            (menu / "ReadMe.lnk").write_bytes(b"")

            found = discover_start_menu_apps(menu_dirs=[menu], resolve_shortcuts=False)
            names = [app.name for app in found]
            self.assertEqual(names, ["Discord", "Spotify"])

    def test_brand_colors(self) -> None:
        self.assertEqual(color_for_name("Spotify"), "#1DB954")
        self.assertEqual(color_for_name("Discord"), "#5865F2")
        self.assertEqual(color_for_name("Telegram Desktop"), "#2AABEE")


class RunnerTest(unittest.TestCase):
    def test_parse_args_preserves_windows_paths(self) -> None:
        parsed = parse_args(r'--processStart Discord.exe --user-data="C:\My Data\Discord"')
        self.assertEqual(parsed, ["--processStart", "Discord.exe", "--user-data=C:\\My Data\\Discord"])

    def test_is_app_running(self) -> None:
        app = AppEntry(id="1", name="Discord", path=r"C:\Discord\Update.exe", process_name="Discord.exe")
        self.assertTrue(is_app_running(app, {"discord.exe", "explorer.exe"}))
        self.assertFalse(is_app_running(app, {"explorer.exe"}))

    def test_launch_app_skips_when_running_and_handles_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_exe = Path(tmp) / "MyApp.exe"
            fake_exe.write_bytes(b"")

            app = AppEntry(id="1", name="MyApp", path=str(fake_exe), process_name="MyApp.exe")
            skipped = launch_app(app, skip_if_running=True, running_processes={"myapp.exe"})
            self.assertEqual(skipped.status, "skipped_running")

            missing = AppEntry(id="2", name="Missing", path=str(Path(tmp) / "nope.exe"))
            err = launch_app(missing)
            self.assertEqual(err.status, "error")

            with patch("launcher.runner.subprocess.Popen") as mock_popen:
                res = launch_app(app, skip_if_running=False)
                self.assertEqual(res.status, "launched")
                mock_popen.assert_called_once()

    def test_launch_profile_sequence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            apps = []
            for name in ("Spotify", "Discord", "Telegram"):
                exe = Path(tmp) / f"{name}.exe"
                exe.write_bytes(b"")
                apps.append(AppEntry(id=name.lower(), name=name, path=str(exe), process_name=f"{name}.exe"))

            profile = Profile(
                id="p1",
                name="Старт",
                app_ids=["spotify", "discord", "telegram"],
                delay_between_sec=0.0,
                skip_if_running=True,
            )
            progress_events: list[tuple[int, int, str]] = []
            with (
                patch("launcher.runner.get_running_processes", return_value={"telegram.exe"}),
                patch("launcher.runner.subprocess.Popen") as mock_popen,
            ):
                results = launch_profile(
                    profile,
                    apps,
                    on_progress=lambda i, t, r: progress_events.append((i, t, r.status)),
                )

            self.assertEqual([r.status for r in results], ["launched", "launched", "skipped_running"])
            self.assertEqual(progress_events, [(1, 3, "launched"), (2, 3, "launched"), (3, 3, "skipped_running")])
            self.assertEqual(mock_popen.call_count, 2)


class AutostartTest(unittest.TestCase):
    def test_enable_and_disable_startup_shortcut(self) -> None:
        if os.name != "nt":
            self.skipTest("Windows only")

        with tempfile.TemporaryDirectory() as tmp:
            bat = Path(tmp) / "run_launcher.bat"
            bat.write_text("@echo off\n", encoding="utf-8")
            lnk = Path(tmp) / "Startup" / "QuickLaunch.lnk"

            self.assertFalse(is_autostart_enabled(lnk))
            created = enable_autostart(target_bat=bat, shortcut_path=lnk)
            self.assertEqual(created, lnk)
            self.assertTrue(is_autostart_enabled(lnk))
            self.assertTrue(disable_autostart(lnk))
            self.assertFalse(is_autostart_enabled(lnk))


class SingleInstanceTest(unittest.TestCase):
    def test_second_instance_notifies_first_and_exits(self) -> None:
        import threading

        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            activated = threading.Event()

            g1 = SingleInstanceGuard(cfg_path)
            self.assertTrue(g1.acquire(on_activate=activated.set))
            try:
                g2 = SingleInstanceGuard(cfg_path)
                self.assertFalse(g2.acquire())
                self.assertTrue(activated.wait(timeout=1.5))
            finally:
                g1.release()

            g3 = SingleInstanceGuard(cfg_path)
            self.assertTrue(g3.acquire())
            g3.release()


class UISmokeTest(unittest.TestCase):
    def test_window_initializes_and_renders(self) -> None:
        if os.name != "nt" and not os.environ.get("DISPLAY"):
            self.skipTest("No display available")

        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            app = QuickLaunchApp(config_path=cfg_path)
            app.attributes("-alpha", 0.0)
            app.update()
            self.assertTrue(bool(app.overrideredirect()))
            self.assertEqual(app.winfo_width(), app.winfo_screenwidth())
            self.assertEqual(app.winfo_height(), app.winfo_screenheight())
            app._toggle_fullscreen()
            app.update()
            self.assertFalse(bool(app.overrideredirect()))
            self.assertTrue(cfg_path.exists())
            self.assertEqual(len(app.cfg.profiles), 0)
            self.assertEqual(len(app.cfg.apps), 0)

            profile_dlg = ProfileEditorDialog(app, app.cfg.apps)
            profile_dlg.attributes("-alpha", 0.0)
            profile_dlg.update()
            self.assertTrue(bool(profile_dlg.save_btn.winfo_ismapped()))
            self.assertGreater(profile_dlg.save_btn.winfo_height(), 10)
            self.assertLessEqual(
                profile_dlg.save_btn.winfo_rooty() + profile_dlg.save_btn.winfo_height(),
                profile_dlg.winfo_rooty() + profile_dlg.winfo_height(),
            )
            profile_dlg.destroy()

            app_dlg = AppEditorDialog(app)
            app_dlg.attributes("-alpha", 0.0)
            app_dlg.update()
            self.assertTrue(bool(app_dlg.save_btn.winfo_ismapped()))
            self.assertGreater(app_dlg.save_btn.winfo_height(), 10)
            self.assertLessEqual(
                app_dlg.save_btn.winfo_rooty() + app_dlg.save_btn.winfo_height(),
                app_dlg.winfo_rooty() + app_dlg.winfo_height(),
            )
            app_dlg.destroy()

            ico = ensure_app_icon(Path(tmp) / "icon.ico")
            self.assertTrue(ico.exists())
            self.assertGreater(ico.stat().st_size, 100)

            app.hide_to_tray()
            app.update()
            self.assertEqual(app.state(), "withdrawn")
            if os.name == "nt":
                self.assertTrue(app.tray.is_visible)

            app.restore_from_tray()
            app.update()
            self.assertFalse(app.tray.is_visible)
            self.assertEqual(app.state(), "normal")

            from launcher.runner import LaunchResult
            dummy_app = AppEntry(id="t1", name="TestApp", path="C:\\TestApp.exe")
            dummy_res = LaunchResult(app=dummy_app, status="launched", message="Запущено")
            app._on_batch_done([dummy_res], "тестового набора")
            app.update()
            self.assertEqual(app.state(), "withdrawn")
            if os.name == "nt":
                self.assertTrue(app.tray.is_visible)

            app.destroy()


if __name__ == "__main__":
    unittest.main()
