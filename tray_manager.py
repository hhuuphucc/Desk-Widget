"""Windows multi-monitor work-area geometry helpers and Win32 System Tray manager.

Pure Python stdlib + ctypes on Windows.
Headless/CI import-safe: importing this module never opens a window,
never imports tkinter, and never raises when GUI frameworks are unavailable.

Part A — Multi-monitor work-area geometry helpers:
- ``list_monitor_work_areas()``
- ``get_work_area_for_rect(x, y, w, h, hwnd=None, monitors=None)``
- ``snap_rect_to_work_area(x, y, w, h, threshold=16, hwnd=None, monitors=None)``
- ``clamp_rect_to_visible_work_area(x, y, w, h, hwnd=None, monitors=None)``

Part B — Windows System Tray:
- ``build_menu_items(lang="vi", visible=True, locked=False)``
- ``TrayManager(on_event_queue, icon_path="", lang="vi", visible=True, locked=False)``

Events emitted into ``on_event_queue``:
  "toggle_visible", "refresh_now", "open_settings", "toggle_lock", "quit", "tray_lost"

Win32 threading & 64-bit safety notes:
- Uses private ``ctypes.WinDLL(..., use_last_error=True)`` handles so explicit
  ``argtypes``/``restype`` declarations never clash with other modules.
- Uses pointer-sized Win32 types (``HWND``, ``HICON``, ``HMENU``, ``HINSTANCE``,
  ``HANDLE``, ``WPARAM``, ``LPARAM``, ``LRESULT`` = ``c_ssize_t``, ``UINT_PTR`` =
  ``c_size_t``).
- Uses a hidden **top-level** window (``hWndParent=None``, NOT ``HWND_MESSAGE``)
  because ``TaskbarCreated`` broadcasts only reach top-level windows.
- Win32 callbacks never touch tkinter; they only push event strings onto
  ``on_event_queue`` and are guarded against emission during ``stop()``/destroy.
"""

from __future__ import annotations

import itertools
import os
import queue
import sys
import threading
import time
from typing import Any, Callable, Sequence

WorkArea = tuple[int, int, int, int]
MonitorSpec = WorkArea | dict[str, Any]

DEFAULT_SNAP_THRESHOLD = 16
DEFAULT_FALLBACK_WORK_AREA: WorkArea = (0, 0, 1920, 1080)
DEFAULT_TASKBAR_RETRIES = 3
DEFAULT_TASKBAR_RETRY_DELAY_S = 0.25

# Tray menu command IDs (Win32 WM_COMMAND / TrackPopupMenu TPM_RETURNCMD)
_CMD_TOGGLE_VISIBLE = 1001
_CMD_REFRESH_NOW = 1002
_CMD_OPEN_SETTINGS = 1003
_CMD_TOGGLE_LOCK = 1004
_CMD_QUIT = 1005

_EVENT_BY_CMD: dict[int, str] = {
    _CMD_TOGGLE_VISIBLE: "toggle_visible",
    _CMD_REFRESH_NOW: "refresh_now",
    _CMD_OPEN_SETTINGS: "open_settings",
    _CMD_TOGGLE_LOCK: "toggle_lock",
    _CMD_QUIT: "quit",
}

_CMD_BY_EVENT: dict[str, int] = {v: k for k, v in _EVENT_BY_CMD.items()}

_VALID_EVENTS = frozenset(
    {
        "toggle_visible",
        "refresh_now",
        "open_settings",
        "toggle_lock",
        "quit",
        "tray_lost",
    }
)

_CLASS_SEQ = itertools.count(1)


# ---------------------------------------------------------------------------
# Menu label helpers (shared by Win32 and unit tests)
# ---------------------------------------------------------------------------

def _normalize_lang(lang: str) -> str:
    if isinstance(lang, str) and lang.strip().lower().startswith("en"):
        return "en"
    return "vi"


def build_menu_items(
    lang: str = "vi",
    visible: bool = True,
    locked: bool = False,
) -> list[tuple[str, str, bool]]:
    """Return ordered tray menu entries as ``(action, label, checked)``.

    Separators are represented as ``("separator", "", False)``.
    """
    if _normalize_lang(lang) == "en":
        toggle_label = "Hide widget" if visible else "Show widget"
        return [
            ("toggle_visible", toggle_label, False),
            ("refresh_now", "Refresh now", False),
            ("open_settings", "Settings", False),
            ("toggle_lock", "Lock position", bool(locked)),
            ("separator", "", False),
            ("quit", "Quit", False),
        ]

    toggle_label = "Ẩn widget" if visible else "Hiện widget"
    return [
        ("toggle_visible", toggle_label, False),
        ("refresh_now", "Làm mới ngay", False),
        ("open_settings", "Cài đặt", False),
        ("toggle_lock", "Khóa vị trí", bool(locked)),
        ("separator", "", False),
        ("quit", "Thoát", False),
    ]


# ---------------------------------------------------------------------------
# Win32 ctypes bindings (loaded lazily; 64-bit safe)
# ---------------------------------------------------------------------------

_IS_WINDOWS = sys.platform == "win32"

if _IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    LRESULT = ctypes.c_ssize_t
    UINT_PTR = ctypes.c_size_t
    HWND = wintypes.HWND
    HICON = wintypes.HICON
    HMENU = wintypes.HMENU
    HINSTANCE = wintypes.HINSTANCE
    HBRUSH = wintypes.HBRUSH
    HCURSOR = wintypes.HCURSOR
    HANDLE = wintypes.HANDLE
    WPARAM = wintypes.WPARAM
    LPARAM = wintypes.LPARAM
    UINT = wintypes.UINT
    DWORD = wintypes.DWORD
    WORD = wintypes.WORD
    BOOL = wintypes.BOOL
    INT = ctypes.c_int
    LONG = wintypes.LONG
    LPCWSTR = wintypes.LPCWSTR
    LPVOID = wintypes.LPVOID

    # Win32 constants
    MONITOR_DEFAULTTONEAREST = 2
    MONITORINFOF_PRIMARY = 1

    WS_OVERLAPPEDWINDOW = 0x00CF0000
    WM_NULL = 0x0000
    WM_DESTROY = 0x0002
    WM_CLOSE = 0x0010
    WM_CONTEXTMENU = 0x007B
    WM_COMMAND = 0x0111
    WM_LBUTTONUP = 0x0202
    WM_RBUTTONUP = 0x0205
    WM_APP = 0x8000
    WM_TRAYICON = WM_APP + 101

    NIM_ADD = 0x00000000
    NIM_MODIFY = 0x00000001
    NIM_DELETE = 0x00000002

    NIF_MESSAGE = 0x00000001
    NIF_ICON = 0x00000002
    NIF_TIP = 0x00000004

    MF_STRING = 0x00000000
    MF_CHECKED = 0x00000008
    MF_SEPARATOR = 0x00000800

    TPM_LEFTALIGN = 0x0000
    TPM_RIGHTBUTTON = 0x0002
    TPM_BOTTOMALIGN = 0x0020
    TPM_RETURNCMD = 0x0100

    IMAGE_ICON = 1
    LR_LOADFROMFILE = 0x0010
    SM_CXSMICON = 49
    SM_CYSMICON = 50
    IDI_APPLICATION = 32512

    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, HWND, UINT, WPARAM, LPARAM)

    class RECT(ctypes.Structure):
        _fields_ = [
            ("left", LONG),
            ("top", LONG),
            ("right", LONG),
            ("bottom", LONG),
        ]

    class POINT(ctypes.Structure):
        _fields_ = [
            ("x", LONG),
            ("y", LONG),
        ]

    class MSG(ctypes.Structure):
        _fields_ = [
            ("hwnd", HWND),
            ("message", UINT),
            ("wParam", WPARAM),
            ("lParam", LPARAM),
            ("time", DWORD),
            ("pt", POINT),
        ]

    class MONITORINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", DWORD),
            ("rcMonitor", RECT),
            ("rcWork", RECT),
            ("dwFlags", DWORD),
        ]

    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", DWORD),
            ("Data2", WORD),
            ("Data3", WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    class _NOTIFYICONDATAW_TIMEOUT_OR_VERSION(ctypes.Union):
        _fields_ = [
            ("uTimeout", UINT),
            ("uVersion", UINT),
        ]

    class NOTIFYICONDATAW(ctypes.Structure):
        _anonymous_ = ("_timeout_or_version",)
        _fields_ = [
            ("cbSize", DWORD),
            ("hWnd", HWND),
            ("uID", UINT),
            ("uFlags", UINT),
            ("uCallbackMessage", UINT),
            ("hIcon", HICON),
            ("szTip", ctypes.c_wchar * 128),
            ("dwState", DWORD),
            ("dwStateMask", DWORD),
            ("szInfo", ctypes.c_wchar * 256),
            ("_timeout_or_version", _NOTIFYICONDATAW_TIMEOUT_OR_VERSION),
            ("szInfoTitle", ctypes.c_wchar * 64),
            ("dwInfoFlags", DWORD),
            ("guidItem", GUID),
            ("hBalloonIcon", HICON),
        ]

    class WNDCLASSEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", UINT),
            ("style", UINT),
            ("lpfnWndProc", WNDPROC),
            ("cbClsExtra", INT),
            ("cbWndExtra", INT),
            ("hInstance", HINSTANCE),
            ("hIcon", HICON),
            ("hCursor", HCURSOR),
            ("hbrBackground", HBRUSH),
            ("lpszMenuName", LPCWSTR),
            ("lpszClassName", LPCWSTR),
            ("hIconSm", HICON),
        ]

    MONITORENUMPROC = ctypes.WINFUNCTYPE(BOOL, HANDLE, HANDLE, ctypes.POINTER(RECT), LPARAM)

    _win32_lock = threading.Lock()
    _win32_apis: dict[str, Any] | None = None

    def _get_win32_apis() -> dict[str, Any]:
        """Return isolated WinDLL handles with explicit 64-bit argtypes/restype."""
        global _win32_apis
        if _win32_apis is not None:
            return _win32_apis
        with _win32_lock:
            if _win32_apis is not None:
                return _win32_apis
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            shell32 = ctypes.WinDLL("shell32", use_last_error=True)
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

            # Monitor / geometry APIs
            user32.MonitorFromRect.argtypes = [ctypes.POINTER(RECT), DWORD]
            user32.MonitorFromRect.restype = HANDLE

            user32.MonitorFromWindow.argtypes = [HWND, DWORD]
            user32.MonitorFromWindow.restype = HANDLE

            user32.GetMonitorInfoW.argtypes = [HANDLE, ctypes.POINTER(MONITORINFO)]
            user32.GetMonitorInfoW.restype = BOOL

            user32.EnumDisplayMonitors.argtypes = [
                HANDLE,
                ctypes.POINTER(RECT),
                MONITORENUMPROC,
                LPARAM,
            ]
            user32.EnumDisplayMonitors.restype = BOOL

            # Window class & message loop APIs
            user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
            user32.RegisterClassExW.restype = WORD

            user32.UnregisterClassW.argtypes = [LPCWSTR, HINSTANCE]
            user32.UnregisterClassW.restype = BOOL

            user32.CreateWindowExW.argtypes = [
                DWORD,
                LPCWSTR,
                LPCWSTR,
                DWORD,
                INT,
                INT,
                INT,
                INT,
                HWND,
                HMENU,
                HINSTANCE,
                LPVOID,
            ]
            user32.CreateWindowExW.restype = HWND

            user32.DestroyWindow.argtypes = [HWND]
            user32.DestroyWindow.restype = BOOL

            user32.DefWindowProcW.argtypes = [HWND, UINT, WPARAM, LPARAM]
            user32.DefWindowProcW.restype = LRESULT

            user32.GetMessageW.argtypes = [ctypes.POINTER(MSG), HWND, UINT, UINT]
            user32.GetMessageW.restype = INT

            user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
            user32.TranslateMessage.restype = BOOL

            user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
            user32.DispatchMessageW.restype = LRESULT

            user32.PostQuitMessage.argtypes = [INT]
            user32.PostQuitMessage.restype = None

            user32.PostMessageW.argtypes = [HWND, UINT, WPARAM, LPARAM]
            user32.PostMessageW.restype = BOOL

            user32.RegisterWindowMessageW.argtypes = [LPCWSTR]
            user32.RegisterWindowMessageW.restype = UINT

            # Menu & icon APIs
            user32.CreatePopupMenu.argtypes = []
            user32.CreatePopupMenu.restype = HMENU

            user32.AppendMenuW.argtypes = [HMENU, UINT, UINT_PTR, LPCWSTR]
            user32.AppendMenuW.restype = BOOL

            user32.TrackPopupMenu.argtypes = [
                HMENU,
                UINT,
                INT,
                INT,
                INT,
                HWND,
                ctypes.POINTER(RECT),
            ]
            user32.TrackPopupMenu.restype = UINT

            user32.DestroyMenu.argtypes = [HMENU]
            user32.DestroyMenu.restype = BOOL

            user32.SetForegroundWindow.argtypes = [HWND]
            user32.SetForegroundWindow.restype = BOOL

            user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
            user32.GetCursorPos.restype = BOOL

            user32.LoadImageW.argtypes = [HINSTANCE, LPCWSTR, UINT, INT, INT, UINT]
            user32.LoadImageW.restype = HANDLE

            user32.LoadIconW.argtypes = [HINSTANCE, LPCWSTR]
            user32.LoadIconW.restype = HICON

            user32.DestroyIcon.argtypes = [HICON]
            user32.DestroyIcon.restype = BOOL

            user32.GetSystemMetrics.argtypes = [INT]
            user32.GetSystemMetrics.restype = INT

            # Shell tray API
            shell32.Shell_NotifyIconW.argtypes = [DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
            shell32.Shell_NotifyIconW.restype = BOOL

            # Kernel32 API
            kernel32.GetModuleHandleW.argtypes = [LPCWSTR]
            kernel32.GetModuleHandleW.restype = HINSTANCE

            _win32_apis = {
                "user32": user32,
                "shell32": shell32,
                "kernel32": kernel32,
            }
            return _win32_apis

else:
    _win32_apis = None

    def _get_win32_apis() -> dict[str, Any]:
        raise RuntimeError("Win32 APIs are only available on Windows")


# ---------------------------------------------------------------------------
# Part A — Multi-monitor work-area geometry helpers
# ---------------------------------------------------------------------------

def _normalize_monitor_record(item: MonitorSpec) -> dict[str, Any] | None:
    """Normalize a 4-tuple work area or monitor dict into internal format."""
    if isinstance(item, dict):
        work = item.get("work_area") or item.get("rcWork")
        if work is None or len(work) != 4:
            return None
        wl, wt, wr, wb = (int(work[0]), int(work[1]), int(work[2]), int(work[3]))
        mon = item.get("monitor_area") or item.get("rcMonitor") or (wl, wt, wr, wb)
        ml, mt, mr, mb = (int(mon[0]), int(mon[1]), int(mon[2]), int(mon[3]))
        is_primary = bool(item.get("is_primary", False))
        return {
            "work_area": (wl, wt, wr, wb),
            "monitor_area": (ml, mt, mr, mb),
            "is_primary": is_primary,
        }
    if isinstance(item, (tuple, list)) and len(item) == 4:
        wl, wt, wr, wb = (int(item[0]), int(item[1]), int(item[2]), int(item[3]))
        return {
            "work_area": (wl, wt, wr, wb),
            "monitor_area": (wl, wt, wr, wb),
            "is_primary": False,
        }
    return None


def _normalize_monitors(monitors: Sequence[MonitorSpec] | None) -> list[dict[str, Any]]:
    if not monitors:
        return []
    out: list[dict[str, Any]] = []
    for item in monitors:
        rec = _normalize_monitor_record(item)
        if rec is None:
            continue
        wl, wt, wr, wb = rec["work_area"]
        if wr > wl and wb > wt:
            out.append(rec)
    return out


def _list_monitor_records_win32() -> list[dict[str, Any]]:
    apis = _get_win32_apis()
    user32 = apis["user32"]
    records: list[dict[str, Any]] = []

    def _cb(hmon: int, _hdc: int, _lprect: Any, _lparam: int) -> int:
        try:
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                work = (
                    int(mi.rcWork.left),
                    int(mi.rcWork.top),
                    int(mi.rcWork.right),
                    int(mi.rcWork.bottom),
                )
                mon = (
                    int(mi.rcMonitor.left),
                    int(mi.rcMonitor.top),
                    int(mi.rcMonitor.right),
                    int(mi.rcMonitor.bottom),
                )
                if work[2] > work[0] and work[3] > work[1]:
                    records.append(
                        {
                            "work_area": work,
                            "monitor_area": mon,
                            "is_primary": bool(mi.dwFlags & MONITORINFOF_PRIMARY),
                        }
                    )
        except Exception:
            pass
        return 1

    cb = MONITORENUMPROC(_cb)
    user32.EnumDisplayMonitors(None, None, cb, 0)
    # Keep primary monitor first for deterministic fallback ordering.
    records.sort(key=lambda r: (0 if r["is_primary"] else 1))
    return records


def _list_monitor_records(monitors: Sequence[MonitorSpec] | None = None) -> list[dict[str, Any]]:
    if monitors is not None:
        return _normalize_monitors(monitors)
    if _IS_WINDOWS:
        try:
            return _list_monitor_records_win32()
        except Exception:
            return []
    return []


def list_monitor_work_areas() -> list[WorkArea]:
    """Return ``(left, top, right, bottom)`` work areas for all displays.

    Primary monitor is placed first when identifiable. Coordinates match the
    process's current coordinate space (including negative coordinates for
    monitors positioned left of or above the primary display).
    """
    return [r["work_area"] for r in _list_monitor_records()]


def _rect_intersection_area(a: WorkArea, b: WorkArea) -> int:
    ix1 = max(a[0], b[0])
    iy1 = max(a[1], b[1])
    ix2 = min(a[2], b[2])
    iy2 = min(a[3], b[3])
    if ix2 <= ix1 or iy2 <= iy1:
        return 0
    return (ix2 - ix1) * (iy2 - iy1)


def _rect_distance_sq(a: WorkArea, b: WorkArea) -> int:
    dx = 0
    if a[2] < b[0]:
        dx = b[0] - a[2]
    elif b[2] < a[0]:
        dx = a[0] - b[2]
    dy = 0
    if a[3] < b[1]:
        dy = b[1] - a[3]
    elif b[3] < a[1]:
        dy = a[1] - b[3]
    return dx * dx + dy * dy


def _center_distance_sq(a: WorkArea, b: WorkArea) -> float:
    acx = (a[0] + a[2]) / 2.0
    acy = (a[1] + a[3]) / 2.0
    bcx = (b[0] + b[2]) / 2.0
    bcy = (b[1] + b[3]) / 2.0
    return (acx - bcx) ** 2 + (acy - bcy) ** 2


def _select_best_monitor_record(
    x: int,
    y: int,
    w: int,
    h: int,
    records: list[dict[str, Any]],
) -> dict[str, Any] | None:
    if not records:
        return None
    rw = max(1, int(w))
    rh = max(1, int(h))
    rect: WorkArea = (int(x), int(y), int(x) + rw, int(y) + rh)

    best_idx = 0
    best_overlap = -1
    best_center = float("inf")
    for idx, rec in enumerate(records):
        area = rec["monitor_area"]
        overlap = _rect_intersection_area(rect, area)
        cdist = _center_distance_sq(rect, area)
        if overlap > best_overlap or (overlap == best_overlap and cdist < best_center):
            best_overlap = overlap
            best_center = cdist
            best_idx = idx

    if best_overlap > 0:
        return records[best_idx]

    # No monitor intersects: choose nearest (MONITOR_DEFAULTTONEAREST).
    best_idx = 0
    best_dist = _rect_distance_sq(rect, records[0]["monitor_area"])
    best_center = _center_distance_sq(rect, records[0]["monitor_area"])
    for idx, rec in enumerate(records[1:], start=1):
        area = rec["monitor_area"]
        dist = _rect_distance_sq(rect, area)
        cdist = _center_distance_sq(rect, area)
        if dist < best_dist or (dist == best_dist and cdist < best_center):
            best_dist = dist
            best_center = cdist
            best_idx = idx
    return records[best_idx]


def get_work_area_for_rect(
    x: int,
    y: int,
    w: int,
    h: int,
    hwnd: int | None = None,
    monitors: Sequence[MonitorSpec] | None = None,
) -> WorkArea:
    """Return ``(left, top, right, bottom)`` of the best matching monitor's ``rcWork``.

    Supports negative coordinates, taskbar on any edge (left/top/right/bottom),
    and mixed-DPI layouts in the calling thread's coordinate space.

    When ``monitors`` is provided, performs pure deterministic selection without
    calling OS APIs (ideal for unit tests).
    """
    ix, iy = int(x), int(y)
    iw, ih = max(0, int(w)), max(0, int(h))

    if monitors is not None:
        records = _normalize_monitors(monitors)
        chosen = _select_best_monitor_record(ix, iy, iw, ih, records)
        return chosen["work_area"] if chosen is not None else DEFAULT_FALLBACK_WORK_AREA

    if _IS_WINDOWS:
        try:
            apis = _get_win32_apis()
            user32 = apis["user32"]
            hmon = None
            if hwnd:
                hmon = user32.MonitorFromWindow(int(hwnd), MONITOR_DEFAULTTONEAREST)
            if not hmon:
                rc = RECT(ix, iy, ix + max(1, iw), iy + max(1, ih))
                hmon = user32.MonitorFromRect(ctypes.byref(rc), MONITOR_DEFAULTTONEAREST)
            if hmon:
                mi = MONITORINFO()
                mi.cbSize = ctypes.sizeof(MONITORINFO)
                if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                    wl = int(mi.rcWork.left)
                    wt = int(mi.rcWork.top)
                    wr = int(mi.rcWork.right)
                    wb = int(mi.rcWork.bottom)
                    if wr > wl and wb > wt:
                        return (wl, wt, wr, wb)
        except Exception:
            pass

    records = _list_monitor_records(None)
    chosen = _select_best_monitor_record(ix, iy, iw, ih, records)
    return chosen["work_area"] if chosen is not None else DEFAULT_FALLBACK_WORK_AREA


def _spans_overlap(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    return min(a_end, b_end) > max(a_start, b_start)


def _is_interior_seam(
    edge_coord: int,
    side: str,
    span_start: int,
    span_end: int,
    target_work: WorkArea,
    all_records: list[dict[str, Any]],
    seam_tol: int = 2,
) -> bool:
    """Return True if ``edge_coord`` abuts another monitor cleanly along the drag span."""
    if len(all_records) < 2:
        return False
    for rec in all_records:
        other = rec["work_area"]
        if other == target_work:
            continue
        ol, ot, or_, ob = other
        if side == "left":
            if abs(or_ - edge_coord) <= seam_tol and _spans_overlap(span_start, span_end, ot, ob):
                return True
        elif side == "right":
            if abs(ol - edge_coord) <= seam_tol and _spans_overlap(span_start, span_end, ot, ob):
                return True
        elif side == "top":
            if abs(ob - edge_coord) <= seam_tol and _spans_overlap(span_start, span_end, ol, or_):
                return True
        elif side == "bottom":
            if abs(ot - edge_coord) <= seam_tol and _spans_overlap(span_start, span_end, ol, or_):
                return True
    return False


def snap_rect_to_work_area(
    x: int,
    y: int,
    w: int,
    h: int,
    threshold: int = DEFAULT_SNAP_THRESHOLD,
    hwnd: int | None = None,
    monitors: Sequence[MonitorSpec] | None = None,
) -> tuple[int, int]:
    """Snap a window's edges/corners to the target monitor's work area.

    Edges within ``<= threshold`` pixels (16 px default) snap flush to ``rcWork``.
    X and Y snap independently so corners snap cleanly in a single call.
    Interior seams where another monitor abuts cleanly are skipped so dragging
    smoothly across monitors is never trapped.
    """
    ix, iy = int(x), int(y)
    iw, ih = max(0, int(w)), max(0, int(h))
    thr = max(0, int(threshold))
    if thr == 0:
        return (ix, iy)

    all_records = _list_monitor_records(monitors)
    if monitors is not None:
        chosen = _select_best_monitor_record(ix, iy, iw, ih, all_records)
        work = chosen["work_area"] if chosen is not None else DEFAULT_FALLBACK_WORK_AREA
    else:
        work = get_work_area_for_rect(ix, iy, iw, ih, hwnd=hwnd, monitors=None)

    wl, wt, wr, wb = work
    nx, ny = ix, iy

    # Horizontal edges
    x_candidates: list[tuple[int, int, int]] = []  # (dist, priority, new_x)
    if not _is_interior_seam(wl, "left", iy, iy + max(1, ih), work, all_records):
        d_left = abs(ix - wl)
        if d_left <= thr:
            x_candidates.append((d_left, 0, wl))
    if not _is_interior_seam(wr, "right", iy, iy + max(1, ih), work, all_records):
        d_right = abs((ix + iw) - wr)
        if d_right <= thr:
            x_candidates.append((d_right, 1, wr - iw))
    if x_candidates:
        x_candidates.sort()
        nx = x_candidates[0][2]

    # Vertical edges
    y_candidates: list[tuple[int, int, int]] = []  # (dist, priority, new_y)
    if not _is_interior_seam(wt, "top", ix, ix + max(1, iw), work, all_records):
        d_top = abs(iy - wt)
        if d_top <= thr:
            y_candidates.append((d_top, 0, wt))
    if not _is_interior_seam(wb, "bottom", ix, ix + max(1, iw), work, all_records):
        d_bottom = abs((iy + ih) - wb)
        if d_bottom <= thr:
            y_candidates.append((d_bottom, 1, wb - ih))
    if y_candidates:
        y_candidates.sort()
        ny = y_candidates[0][2]

    return (nx, ny)


def clamp_rect_to_visible_work_area(
    x: int,
    y: int,
    w: int,
    h: int,
    hwnd: int | None = None,
    monitors: Sequence[MonitorSpec] | None = None,
) -> tuple[int, int]:
    """Clamp a window/popup fully inside the nearest visible monitor's work area.

    Intended for startup, resize, and monitor disconnect recovery.
    If the window is wider or taller than the work area, anchors the top-left
    corner inside ``(work_left, work_top)``.
    """
    ix, iy = int(x), int(y)
    iw, ih = max(0, int(w)), max(0, int(h))

    wl, wt, wr, wb = get_work_area_for_rect(ix, iy, iw, ih, hwnd=hwnd, monitors=monitors)
    work_w = max(0, wr - wl)
    work_h = max(0, wb - wt)

    if iw >= work_w:
        nx = wl
    else:
        nx = min(max(ix, wl), wr - iw)

    if ih >= work_h:
        ny = wt
    else:
        ny = min(max(iy, wt), wb - ih)

    return (nx, ny)


# ---------------------------------------------------------------------------
# Part B — Windows System Tray
# ---------------------------------------------------------------------------


class TrayManager:
    """Windows Win32 System Tray manager.

    All user actions are delivered strictly as strings onto ``on_event_queue``:
    ``"toggle_visible"``, ``"refresh_now"``, ``"open_settings"``,
    ``"toggle_lock"``, ``"quit"``, or ``"tray_lost"``.

    Never touches Tk from OS callbacks. Safe to import in headless/CI environments.
    """

    def __init__(
        self,
        on_event_queue: queue.Queue[str],
        icon_path: str = "",
        lang: str = "vi",
        visible: bool = True,
        locked: bool = False,
        tooltip: str = "Desk Widget",
    ) -> None:
        self._queue = on_event_queue
        self._icon_path = str(icon_path or "")
        self._tooltip = str(tooltip or "Desk Widget")[:127]

        self._state_lock = threading.Lock()
        self._lang = _normalize_lang(lang)
        self._visible = bool(visible)
        self._locked = bool(locked)

        self._stopping = False
        self._started = False
        self._tray_lost = False
        self._last_error = ""
        self._icon_added = False

        # Windows state
        self._thread: threading.Thread | None = None
        self._ready_event = threading.Event()
        self._startup_ok = False
        self._hwnd: int | None = None
        self._window_destroyed = False
        self._hicon: int | None = None
        self._owns_icon = False
        self._hinstance: int | None = None
        self._class_name = ""
        self._wndproc: Any = None
        self._taskbar_created_msg = 0
        self._nid_uid = 1
        self._taskbar_max_retries = DEFAULT_TASKBAR_RETRIES
        self._taskbar_retry_delay_s = DEFAULT_TASKBAR_RETRY_DELAY_S

        # Detect backend without opening any window
        if _IS_WINDOWS:
            self._backend_name = "win32"
        else:
            self._backend_name = "none"
            self._last_error = f"System tray backend not supported on {sys.platform}"

    # ------------------------------------------------------------------
    # Public properties
    # ------------------------------------------------------------------

    @property
    def backend_name(self) -> str:
        """One of ``"win32"`` or ``"none"``."""
        return self._backend_name

    @property
    def is_available(self) -> bool:
        """Whether a tray backend is available and not in a lost/failed state."""
        if self._backend_name == "none":
            return False
        if self._tray_lost:
            return False
        if self._started and not self._icon_added:
            return False
        return True

    @property
    def last_error(self) -> str:
        """Last non-sensitive backend error message, or empty string."""
        return self._last_error

    # ------------------------------------------------------------------
    # Queue & state helpers
    # ------------------------------------------------------------------

    def _emit_event(self, event_name: str, *, allow_when_stopping: bool = False) -> None:
        if event_name not in _VALID_EVENTS:
            return
        if self._stopping and not allow_when_stopping:
            return
        try:
            self._queue.put_nowait(event_name)
        except Exception:
            pass

    def _snapshot_state(self) -> tuple[str, bool, bool]:
        with self._state_lock:
            return (self._lang, self._visible, self._locked)

    def update_state(self, visible: bool, locked: bool, lang: str) -> None:
        """Update tray menu state (thread-safe)."""
        with self._state_lock:
            self._visible = bool(visible)
            self._locked = bool(locked)
            self._lang = _normalize_lang(lang)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self) -> bool:
        """Start the tray icon backend. Idempotent if already running."""
        if self._started and self._icon_added and not self._tray_lost:
            return True
        if self._backend_name == "none":
            return False

        self._stopping = False
        self._tray_lost = False
        self._last_error = ""

        if self._backend_name == "win32":
            return self._start_win32()
        return False

    def stop(self) -> None:
        """Stop the tray icon backend and release all owned resources."""
        if self._stopping and not self._started and self._thread is None:
            return
        self._stopping = True
        try:
            if self._backend_name == "win32":
                self._stop_win32()
        finally:
            self._started = False
            self._icon_added = False

    # ------------------------------------------------------------------
    # Taskbar recovery & safe simulation hooks
    # ------------------------------------------------------------------

    def _register_tray_icon(self) -> bool:
        """Register (or re-register) the tray icon with the active backend."""
        if self._backend_name == "win32":
            return self._win32_add_icon()
        return False

    def _handle_taskbar_created(
        self,
        *,
        max_retries: int | None = None,
        retry_delay_s: float | None = None,
        register_fn: Callable[[], bool] | None = None,
    ) -> bool:
        """Attempt bounded re-registration after ``TaskbarCreated``.

        If all retries fail, marks the tray as lost and emits ``"tray_lost"``
        so the host widget can restore its window automatically.
        """
        if self._stopping:
            return False

        retries = self._taskbar_max_retries if max_retries is None else max(1, int(max_retries))
        delay = self._taskbar_retry_delay_s if retry_delay_s is None else max(0.0, float(retry_delay_s))
        do_register = register_fn if register_fn is not None else self._register_tray_icon

        with self._state_lock:
            self._icon_added = False

        for attempt in range(retries):
            if self._stopping:
                return False
            try:
                ok = bool(do_register())
            except Exception as exc:
                self._last_error = f"Tray re-registration error: {type(exc).__name__}"
                ok = False
            if ok:
                with self._state_lock:
                    self._icon_added = True
                    self._tray_lost = False
                self._last_error = ""
                return True
            if attempt + 1 < retries and delay > 0.0:
                time.sleep(delay)

        with self._state_lock:
            self._icon_added = False
            self._tray_lost = True
        if not self._last_error:
            self._last_error = f"Failed to re-register tray icon after {retries} attempts"
        self._emit_event("tray_lost")
        return False

    def simulate_taskbar_created(self) -> bool:
        """Safely simulate Explorer's ``TaskbarCreated`` broadcast for tests."""
        return self._handle_taskbar_created()

    def simulate_tray_lost(self) -> None:
        """Safely simulate permanent tray loss for tests."""
        with self._state_lock:
            self._icon_added = False
            self._tray_lost = True
        self._last_error = "Tray icon lost (simulated)"
        self._emit_event("tray_lost")

    # ------------------------------------------------------------------
    # Win32 backend
    # ------------------------------------------------------------------

    def _win32_make_nid(self, hwnd: int, hicon: int | None = None) -> Any:
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = hwnd
        nid.uID = self._nid_uid
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAYICON
        nid.hIcon = hicon if hicon else 0
        nid.szTip = self._tooltip[:127]
        return nid

    def _win32_load_icon(self, apis: dict[str, Any]) -> tuple[int, bool]:
        user32 = apis["user32"]
        if self._icon_path and os.path.isfile(self._icon_path):
            cx = int(user32.GetSystemMetrics(SM_CXSMICON)) or 16
            cy = int(user32.GetSystemMetrics(SM_CYSMICON)) or 16
            hicon = user32.LoadImageW(
                None,
                self._icon_path,
                IMAGE_ICON,
                cx,
                cy,
                LR_LOADFROMFILE,
            )
            if hicon:
                return (int(hicon), True)
        # Shared system icon fallback — MUST NOT be destroyed with DestroyIcon.
        default_icon_res = ctypes.cast(ctypes.c_void_p(IDI_APPLICATION), LPCWSTR)
        hicon = user32.LoadIconW(None, default_icon_res)
        return (int(hicon) if hicon else 0, False)

    def _win32_add_icon(self) -> bool:
        if not self._hwnd:
            self._last_error = "Tray window handle is not available"
            return False
        try:
            apis = _get_win32_apis()
            shell32 = apis["shell32"]
            nid = self._win32_make_nid(self._hwnd, self._hicon)
            ok = bool(shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)))
            if not ok:
                # If an entry with the same hwnd/uID lingers, try NIM_MODIFY once.
                ok = bool(shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid)))
            if ok:
                with self._state_lock:
                    self._icon_added = True
                    self._tray_lost = False
                return True
            err = ctypes.get_last_error()
            self._last_error = f"Shell_NotifyIconW failed (error={err})"
            return False
        except Exception as exc:
            self._last_error = f"Shell_NotifyIconW exception: {type(exc).__name__}"
            return False

    def _win32_delete_icon(self) -> None:
        with self._state_lock:
            hwnd = self._hwnd
            added = self._icon_added
            self._icon_added = False
        if not hwnd or not added:
            return
        try:
            apis = _get_win32_apis()
            shell32 = apis["shell32"]
            nid = NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
            nid.hWnd = hwnd
            nid.uID = self._nid_uid
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
        except Exception:
            pass

    def _win32_show_context_menu(self, hwnd: int) -> None:
        if self._stopping:
            return
        apis = _get_win32_apis()
        user32 = apis["user32"]
        hmenu = user32.CreatePopupMenu()
        if not hmenu:
            return
        selected_cmd = 0
        try:
            lang, visible, locked = self._snapshot_state()
            for action, label, checked in build_menu_items(lang=lang, visible=visible, locked=locked):
                if action == "separator":
                    user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
                    continue
                cmd_id = _CMD_BY_EVENT.get(action, 0)
                if not cmd_id:
                    continue
                flags = MF_STRING | (MF_CHECKED if checked else 0)
                user32.AppendMenuW(hmenu, flags, cmd_id, label)

            pt = POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            # Microsoft requirement: SetForegroundWindow before TrackPopupMenu
            # and post WM_NULL afterwards so the menu dismisses properly.
            user32.SetForegroundWindow(hwnd)
            selected_cmd = int(
                user32.TrackPopupMenu(
                    hmenu,
                    TPM_LEFTALIGN | TPM_BOTTOMALIGN | TPM_RIGHTBUTTON | TPM_RETURNCMD,
                    pt.x,
                    pt.y,
                    0,
                    hwnd,
                    None,
                )
            )
            user32.PostMessageW(hwnd, WM_NULL, 0, 0)
        finally:
            user32.DestroyMenu(hmenu)

        if selected_cmd and not self._stopping:
            event_name = _EVENT_BY_CMD.get(selected_cmd)
            if event_name:
                self._emit_event(event_name)

    def _win32_wnd_proc(self, hwnd: int, msg: int, wparam: int, lparam: int) -> int:
        try:
            apis = _get_win32_apis()
            user32 = apis["user32"]

            if msg == WM_TRAYICON:
                if not self._stopping:
                    mouse_msg = int(lparam) & 0xFFFFFFFF
                    if mouse_msg == WM_LBUTTONUP:
                        self._emit_event("toggle_visible")
                    elif mouse_msg in (WM_RBUTTONUP, WM_CONTEXTMENU):
                        self._win32_show_context_menu(hwnd)
                return 0

            if msg == WM_COMMAND:
                if not self._stopping:
                    cmd_id = int(wparam) & 0xFFFF
                    event_name = _EVENT_BY_CMD.get(cmd_id)
                    if event_name:
                        self._emit_event(event_name)
                return 0

            if self._taskbar_created_msg and msg == self._taskbar_created_msg:
                if not self._stopping:
                    self._handle_taskbar_created()
                return 0

            if msg == WM_CLOSE:
                user32.DestroyWindow(hwnd)
                return 0

            if msg == WM_DESTROY:
                self._window_destroyed = True
                self._win32_delete_icon()
                user32.PostQuitMessage(0)
                return 0

            return int(user32.DefWindowProcW(hwnd, msg, wparam, lparam))
        except Exception:
            try:
                return int(_get_win32_apis()["user32"].DefWindowProcW(hwnd, msg, wparam, lparam))
            except Exception:
                return 0

    def _win32_thread_main(self) -> None:
        apis = _get_win32_apis()
        user32 = apis["user32"]
        kernel32 = apis["kernel32"]

        hinstance = kernel32.GetModuleHandleW(None)
        self._hinstance = int(hinstance) if hinstance else 0
        self._class_name = f"DeskWidgetTrayWnd_{os.getpid()}_{next(_CLASS_SEQ)}"
        self._wndproc = WNDPROC(self._win32_wnd_proc)
        self._taskbar_created_msg = int(user32.RegisterWindowMessageW("TaskbarCreated"))

        class_registered = False
        try:
            wc = WNDCLASSEXW()
            wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
            wc.style = 0
            wc.lpfnWndProc = self._wndproc
            wc.cbClsExtra = 0
            wc.cbWndExtra = 0
            wc.hInstance = self._hinstance
            wc.hIcon = None
            wc.hCursor = None
            wc.hbrBackground = None
            wc.lpszMenuName = None
            wc.lpszClassName = self._class_name
            wc.hIconSm = None

            atom = int(user32.RegisterClassExW(ctypes.byref(wc)))
            if not atom:
                err = ctypes.get_last_error()
                self._last_error = f"RegisterClassExW failed (error={err})"
                self._ready_event.set()
                return
            class_registered = True

            # Hidden TOP-LEVEL window (hWndParent=None, NOT HWND_MESSAGE)
            # so Windows broadcasts TaskbarCreated to this window.
            hwnd = user32.CreateWindowExW(
                0,
                self._class_name,
                "DeskWidgetTrayWindow",
                WS_OVERLAPPEDWINDOW,
                0,
                0,
                0,
                0,
                None,
                None,
                self._hinstance,
                None,
            )
            if not hwnd:
                err = ctypes.get_last_error()
                self._last_error = f"CreateWindowExW failed (error={err})"
                self._ready_event.set()
                return
            self._hwnd = int(hwnd)
            self._window_destroyed = False

            hicon, owns_icon = self._win32_load_icon(apis)
            self._hicon = hicon
            self._owns_icon = owns_icon

            added = self._win32_add_icon()
            self._startup_ok = added
            self._started = added
            self._ready_event.set()

            if not added:
                self._window_destroyed = True
                user32.DestroyWindow(hwnd)
                return

            msg = MSG()
            while True:
                ret = int(user32.GetMessageW(ctypes.byref(msg), None, 0, 0))
                if ret <= 0:
                    break
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception as exc:
            self._last_error = f"Tray thread error: {type(exc).__name__}"
            self._ready_event.set()
        finally:
            self._win32_delete_icon()
            hwnd_to_destroy = self._hwnd
            self._hwnd = None
            if hwnd_to_destroy and not self._window_destroyed:
                self._window_destroyed = True
                try:
                    user32.DestroyWindow(hwnd_to_destroy)
                except Exception:
                    pass
            if self._owns_icon and self._hicon:
                try:
                    user32.DestroyIcon(self._hicon)
                except Exception:
                    pass
            self._hicon = None
            self._owns_icon = False
            if class_registered and self._class_name:
                try:
                    user32.UnregisterClassW(self._class_name, self._hinstance)
                except Exception:
                    pass
            self._class_name = ""
            self._wndproc = None
            self._ready_event.set()

    def _start_win32(self) -> bool:
        self._ready_event.clear()
        self._startup_ok = False
        self._window_destroyed = False
        self._thread = threading.Thread(
            target=self._win32_thread_main,
            name="DeskWidgetTrayThread",
            daemon=True,
        )
        self._thread.start()
        if not self._ready_event.wait(timeout=3.0):
            self._last_error = "Tray thread startup timed out"
            self._stop_win32()
            return False
        if not self._startup_ok:
            self._stop_win32()
            return False
        return True

    def _stop_win32(self) -> None:
        self._win32_delete_icon()
        hwnd = self._hwnd
        if hwnd:
            try:
                apis = _get_win32_apis()
                apis["user32"].PostMessageW(hwnd, WM_CLOSE, 0, 0)
            except Exception:
                pass
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=3.0)
        if thread is None or not thread.is_alive():
            self._thread = None
        self._hwnd = None


__all__ = [
    "DEFAULT_FALLBACK_WORK_AREA",
    "DEFAULT_SNAP_THRESHOLD",
    "TrayManager",
    "build_menu_items",
    "clamp_rect_to_visible_work_area",
    "get_work_area_for_rect",
    "list_monitor_work_areas",
    "snap_rect_to_work_area",
]
