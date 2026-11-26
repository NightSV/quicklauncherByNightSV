"""Native Windows system tray icon and context menu using pure ctypes + stdlib."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from pathlib import Path
import struct
import sys
import threading
from typing import Callable

from ..models import Profile

DEFAULT_ICON_PATH = Path(__file__).resolve().parent.parent.parent / "assets" / "quicklaunch.ico"


def ensure_app_icon(icon_path: Path = DEFAULT_ICON_PATH) -> Path:
    """Create a crisp 32x32 RGBA .ico file if it does not already exist."""
    if icon_path.exists():
        return icon_path

    icon_path.parent.mkdir(parents=True, exist_ok=True)
    size = 32
    pixels = bytearray(size * size * 4)

    # Rounded square (#5865F2) with a lightning bolt silhouette (#FFFFFF / #4ADE80)
    bg_r, bg_g, bg_b = 0x58, 0x65, 0xF2
    bolt_pts = [
        (17, 5),
        (9, 17),
        (15, 17),
        (13, 27),
        (23, 14),
        (17, 14),
    ]

    def _point_in_poly(px: float, py: float, poly: list[tuple[int, int]]) -> bool:
        inside = False
        j = len(poly) - 1
        for i in range(len(poly)):
            xi, yi = poly[i]
            xj, yj = poly[j]
            if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / (yj - yi + 1e-9) + xi):
                inside = not inside
            j = i
        return inside

    for y in range(size):
        # BMP inside ICO is bottom-up
        img_y = size - 1 - y
        for x in range(size):
            # Rounded corners radius 7
            dx = max(0, 6 - x, x - (size - 7))
            dy = max(0, 6 - img_y, img_y - (size - 7))
            dist2 = dx * dx + dy * dy
            if dist2 > 42:
                r, g, b, a = 0, 0, 0, 0
            else:
                if _point_in_poly(x + 0.5, img_y + 0.5, bolt_pts):
                    r, g, b, a = 0x4A, 0xDE, 0x80, 0xFF
                else:
                    r, g, b, a = bg_r, bg_g, bg_b, 0xFF
            offset = (y * size + x) * 4
            pixels[offset : offset + 4] = bytes((b, g, r, a))

    and_mask = b"\x00" * (size * (size // 8))
    bih = struct.pack(
        "<IiiHHIIiiII",
        40,
        size,
        size * 2,
        1,
        32,
        0,
        len(pixels) + len(and_mask),
        0,
        0,
        0,
        0,
    )
    image_data = bih + bytes(pixels) + and_mask
    icondir = struct.pack("<HHH", 0, 1, 1)
    icondirentry = struct.pack(
        "<BBBBHHII",
        size,
        size,
        0,
        0,
        1,
        32,
        len(image_data),
        6 + 16,
    )
    icon_path.write_bytes(icondir + icondirentry + image_data)
    return icon_path


if sys.platform == "win32":
    LRESULT = ctypes.c_ssize_t
    WPARAM = ctypes.c_size_t
    LPARAM = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, WPARAM, LPARAM)

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    shell32 = ctypes.windll.shell32

    # Ensure 64-bit pointer safety on Win64
    user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
    user32.DefWindowProcW.restype = LRESULT
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HWND,
        wintypes.HMENU,
        wintypes.HINSTANCE,
        wintypes.LPVOID,
    ]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.DestroyWindow.restype = wintypes.BOOL
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
    user32.PostMessageW.restype = wintypes.BOOL
    user32.LoadImageW.argtypes = [
        wintypes.HINSTANCE,
        wintypes.LPCWSTR,
        wintypes.UINT,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    user32.LoadImageW.restype = wintypes.HANDLE
    user32.DestroyIcon.argtypes = [wintypes.HICON]
    user32.DestroyIcon.restype = wintypes.BOOL
    user32.CreatePopupMenu.restype = wintypes.HMENU
    user32.DestroyMenu.argtypes = [wintypes.HMENU]
    user32.DestroyMenu.restype = wintypes.BOOL
    user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
    user32.AppendMenuW.restype = wintypes.BOOL
    user32.SetMenuDefaultItem.argtypes = [wintypes.HMENU, wintypes.UINT, wintypes.UINT]
    user32.SetMenuDefaultItem.restype = wintypes.BOOL
    user32.TrackPopupMenu.argtypes = [
        wintypes.HMENU,
        wintypes.UINT,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HWND,
        ctypes.c_void_p,
    ]
    user32.TrackPopupMenu.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    user32.GetCursorPos.restype = wintypes.BOOL

    class WNDCLASSEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.UINT),
            ("style", wintypes.UINT),
            ("lpfnWndProc", WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HANDLE),
            ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
            ("hIconSm", wintypes.HICON),
        ]

    class NOTIFYICONDATAW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("hWnd", wintypes.HWND),
            ("uID", wintypes.UINT),
            ("uFlags", wintypes.UINT),
            ("uCallbackMessage", wintypes.UINT),
            ("hIcon", wintypes.HICON),
            ("szTip", wintypes.WCHAR * 128),
            ("dwState", wintypes.DWORD),
            ("dwStateMask", wintypes.DWORD),
            ("szInfo", wintypes.WCHAR * 256),
            ("uTimeoutOrVersion", wintypes.UINT),
            ("szInfoTitle", wintypes.WCHAR * 64),
            ("dwInfoFlags", wintypes.DWORD),
            ("guidItem", ctypes.c_byte * 16),
            ("hBalloonIcon", wintypes.HICON),
        ]

    shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
    shell32.Shell_NotifyIconW.restype = wintypes.BOOL

    WM_NULL = 0x0000
    WM_DESTROY = 0x0002
    WM_CLOSE = 0x0010
    WM_USER = 0x0400
    WM_TRAYICON = WM_USER + 20
    WM_LBUTTONUP = 0x0202
    WM_LBUTTONDBLCLK = 0x0203
    WM_RBUTTONUP = 0x0205
    WM_CONTEXTMENU = 0x007B

    NIM_ADD = 0x00000000
    NIM_DELETE = 0x00000002
    NIF_MESSAGE = 0x00000001
    NIF_ICON = 0x00000002
    NIF_TIP = 0x00000004

    IMAGE_ICON = 1
    LR_LOADFROMFILE = 0x0010
    LR_DEFAULTSIZE = 0x0040

    MF_STRING = 0x0000
    MF_GRAYED = 0x0001
    MF_SEPARATOR = 0x0800
    TPM_RIGHTBUTTON = 0x0002
    TPM_NONOTIFY = 0x0080
    TPM_RETURNCMD = 0x0100

    CMD_SHOW = 1001
    CMD_EXIT = 1002
    CMD_PROFILE_BASE = 2000


class SystemTrayIcon:
    """Manages a Windows system tray icon and its right-click context menu."""

    _class_counter = 0

    def __init__(
        self,
        *,
        tooltip: str = "QuickLaunch — Лаунчер программ",
        icon_path: Path = DEFAULT_ICON_PATH,
        get_recent_profiles: Callable[[], list[Profile]],
        on_launch_profile: Callable[[Profile], None],
        on_show_app: Callable[[], None],
        on_exit_app: Callable[[], None],
    ) -> None:
        self._tooltip = tooltip[:127]
        self._icon_path = icon_path
        self._get_recent_profiles = get_recent_profiles
        self._on_launch_profile = on_launch_profile
        self._on_show_app = on_show_app
        self._on_exit_app = on_exit_app

        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._hwnd: int = 0
        self._hicon: int = 0
        self._ready_event = threading.Event()
        self._visible = False
        self._wndproc_ref = None
        self._class_name: str = ""

    @property
    def is_visible(self) -> bool:
        with self._lock:
            return self._visible

    def show(self) -> None:
        """Display the tray icon (no-op if already visible)."""
        if sys.platform != "win32":
            return
        with self._lock:
            if self._visible:
                return
            self._ready_event.clear()
            self._visible = True
            self._thread = threading.Thread(target=self._run_loop, daemon=True)
            self._thread.start()
        self._ready_event.wait(timeout=2.0)

    def hide(self) -> None:
        """Remove the tray icon and stop the helper message loop."""
        if sys.platform != "win32":
            return
        with self._lock:
            if not self._visible:
                return
            hwnd = self._hwnd
            self._visible = False
            thread = self._thread
        if hwnd:
            user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        if thread and thread.is_alive() and threading.current_thread() is not thread:
            thread.join(timeout=1.5)
        with self._lock:
            self._thread = None
            self._hwnd = 0

    def _run_loop(self) -> None:
        SystemTrayIcon._class_counter += 1
        self._class_name = f"QuickLaunchTrayWnd_{SystemTrayIcon._class_counter}"
        hinst = kernel32.GetModuleHandleW(None)

        def wnd_proc(hwnd: int, msg: int, wparam: int, lparam: int) -> int:
            if msg == WM_TRAYICON:
                event = lparam & 0xFFFF
                if event in (WM_RBUTTONUP, WM_CONTEXTMENU):
                    self._show_context_menu(hwnd)
                    return 0
                if event in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                    self._on_show_app()
                    return 0
            elif msg == WM_CLOSE:
                self._remove_nid(hwnd)
                user32.DestroyWindow(hwnd)
                return 0
            elif msg == WM_DESTROY:
                self._remove_nid(hwnd)
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._wndproc_ref = WNDPROC(wnd_proc)
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = hinst
        wc.lpszClassName = self._class_name

        atom = user32.RegisterClassExW(ctypes.byref(wc))
        if not atom:
            self._ready_event.set()
            return

        hwnd = user32.CreateWindowExW(
            0, self._class_name, self._class_name, 0, 0, 0, 0, 0, 0, 0, hinst, None
        )
        if not hwnd:
            user32.UnregisterClassW(self._class_name, hinst)
            self._ready_event.set()
            return

        self._hwnd = hwnd
        ico_file = ensure_app_icon(self._icon_path)
        self._hicon = user32.LoadImageW(
            None, str(ico_file), IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE
        )
        if not self._hicon:
            self._hicon = user32.LoadIconW(0, 32512)  # IDI_APPLICATION

        nid = self._make_nid(hwnd)
        shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))
        self._ready_event.set()

        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), 0, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        if self._hicon:
            user32.DestroyIcon(self._hicon)
            self._hicon = 0
        user32.UnregisterClassW(self._class_name, hinst)

    def _make_nid(self, hwnd: int) -> NOTIFYICONDATAW:
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAYICON
        nid.hIcon = self._hicon
        nid.szTip = self._tooltip
        return nid

    def _remove_nid(self, hwnd: int) -> None:
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = hwnd
        nid.uID = 1
        shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))

    def _show_context_menu(self, hwnd: int) -> None:
        profiles = self._get_recent_profiles()[:5]
        hmenu = user32.CreatePopupMenu()
        if not hmenu:
            return

        try:
            user32.AppendMenuW(hmenu, MF_STRING | MF_GRAYED, 0, "Последние наборы:")
            if profiles:
                for idx, profile in enumerate(profiles):
                    user32.AppendMenuW(
                        hmenu,
                        MF_STRING,
                        CMD_PROFILE_BASE + idx,
                        f"▶  {profile.name}",
                    )
            else:
                user32.AppendMenuW(hmenu, MF_STRING | MF_GRAYED, 0, "  (Наборов пока нет)")

            user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
            user32.AppendMenuW(hmenu, MF_STRING, CMD_SHOW, "Показать QuickLaunch")
            user32.AppendMenuW(hmenu, MF_STRING, CMD_EXIT, "Выход")
            user32.SetMenuDefaultItem(hmenu, CMD_SHOW, 0)

            pt = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            user32.SetForegroundWindow(hwnd)
            cmd = user32.TrackPopupMenu(
                hmenu,
                TPM_RIGHTBUTTON | TPM_NONOTIFY | TPM_RETURNCMD,
                pt.x,
                pt.y,
                0,
                hwnd,
                None,
            )
            user32.PostMessageW(hwnd, WM_NULL, 0, 0)

            if cmd == CMD_SHOW:
                self._on_show_app()
            elif cmd == CMD_EXIT:
                self._on_exit_app()
            elif CMD_PROFILE_BASE <= cmd < CMD_PROFILE_BASE + len(profiles):
                chosen = profiles[cmd - CMD_PROFILE_BASE]
                self._on_launch_profile(chosen)
        finally:
            user32.DestroyMenu(hmenu)
