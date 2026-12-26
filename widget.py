"""Lightweight floating E-Ink ESL desktop widget (Windows)."""

from __future__ import annotations

import atexit
from datetime import date, datetime, timedelta
import copy
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, ttk
from typing import Any
from urllib.parse import quote
import uuid
import weakref
import webbrowser
from PIL import Image, ImageDraw, ImageOps, ImageTk
from dateutil import tz
import psutil

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes
    import winsound

    HWND_TOPMOST = wintypes.HWND(-1)
    HWND_NOTOPMOST = wintypes.HWND(-2)
    HWND_BOTTOM = wintypes.HWND(1)
    SWP_NOSIZE = 0x0001
    SWP_NOMOVE = 0x0002
    SWP_NOACTIVATE = 0x0010
    GA_ROOT = 2

    _USER32 = ctypes.WinDLL("user32", use_last_error=True)
    _USER32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    _USER32.GetAncestor.restype = wintypes.HWND
    _USER32.SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    _USER32.SetWindowPos.restype = wintypes.BOOL
    _USER32.GetForegroundWindow.argtypes = []
    _USER32.GetForegroundWindow.restype = wintypes.HWND
    _USER32.LoadImageW.argtypes = [
        wintypes.HINSTANCE,
        wintypes.LPCWSTR,
        wintypes.UINT,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    _USER32.LoadImageW.restype = wintypes.HANDLE
    _USER32.DestroyIcon.argtypes = [wintypes.HANDLE]
    _USER32.DestroyIcon.restype = wintypes.BOOL
    _USER32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _USER32.SendMessageW.restype = ctypes.c_ssize_t
    _USER32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _USER32.PostMessageW.restype = wintypes.BOOL
    _USER32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _USER32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    _USER32.EnumWindows.argtypes = [_WNDENUMPROC, wintypes.LPARAM]
    _USER32.EnumWindows.restype = wintypes.BOOL
else:
    _USER32 = None  # type: ignore[assignment]

from calendar_client import (
    DEFAULT_CALENDAR_COLORS,
    EN_WEEKDAYS,
    LOCAL_CALENDAR_ID,
    CalendarClient,
    CalendarEvent,
    CalendarSummary,
    VN_WEEKDAYS,
    _get_tz,
    build_rrule_from_preset,
    clean_event_description,
    describe_repeat_options,
    extract_meeting_links,
    find_due_local_reminders,
    find_due_reminders,
    format_event_time,
    local_events_to_ics,
    normalize_calendar_configs,
    normalize_color_hex,
    parse_clock_time,
    parse_ics_for_date,
)
from icon_renderer import render_info_icon_rgba
from lunar_vi import get_lunar_almanac, solar_to_lunar
from modern_ui import (
    ACCENT as MUI_ACCENT,
    ACCENT_HOVER as MUI_ACCENT_HOVER,
    BG_CARD as MUI_CARD,
    BG_FIELD as MUI_FIELD,
    BG_FIELD_HOVER as MUI_FIELD_HOVER,
    BG_SHELL as MUI_SHELL,
    BORDER_SUBTLE as MUI_BORDER,
    DANGER_BG as MUI_DANGER_BG,
    DANGER_FG as MUI_DANGER_FG,
    DANGER_HOVER as MUI_DANGER_HOVER,
    DialogPalette,
    INK as MUI_INK,
    MUTED as MUI_MUTED,
    SUBTLE as MUI_SUBTLE,
    TONAL_BG as MUI_TONAL_BG,
    TONAL_FG as MUI_TONAL_FG,
    TONAL_HOVER as MUI_TONAL_HOVER,
    apply_modern_ttk_style,
    attach_placeholder,
    attach_popup_resize,
    format_pretty_date,
    get_dialog_theme,
    make_info_button,
    make_modern_checkbox,
    make_pill_button,
    make_pill_dropdown,
    make_rounded_entry,
    make_rounded_rect_photo,
    mousewheel_units,
    open_date_picker,
    open_dot_color_picker,
    read_entry_clean,
    retheme_dialog_tree,
)
from renderer import (
    PAPER_SERIF_LIGHT,
    HitRegion,
    SystemPatchCache,
    ThemePalette,
    auto_is_dark,
    compose_bg_layer,
    format_temp,
    is_modern_desktop_style,
    is_system_dark_mode,
    patch_widget_system_stats,
    render_widget_cached,
    render_widget_with_hits,
    resolve_theme,
    set_sun_location,
)
from system_chart import compute_sparkline_stats, render_system_sparkline
from system_client import (
    SystemMonitor,
    SystemStats,
    format_net_speed,
    quantize_net_bps,
    top_cpu_processes,
    top_gpu_processes,
    top_ram_processes,
)
from tray_manager import (
    TrayManager,
    clamp_rect_to_visible_work_area,
    get_work_area_for_rect,
    snap_rect_to_work_area,
)
from updater import (
    APP_AUTHOR,
    APP_COPYRIGHT,
    APP_EMAIL,
    APP_LICENSE,
    APP_VERSION,
    GITHUB_PROFILE_URL,
    GITHUB_REPO,
    REPO_URL,
    UpdateCheckResult,
    check_for_update,
)

__copyright__ = APP_COPYRIGHT
__license__ = APP_LICENSE
from weather_chart import (
    MAX_SCRUB_HOUR,
    analyze_aqi_harm_window,
    analyze_uv_harm_window,
    aqi_health_advisory,
    render_hero_weather_icon,
    render_metric_icon,
    render_metric_selector_pill,
    render_rounded_pill,
    render_scrubber_dot,
    render_weather_chart_base,
    sample_point_at_hour,
    uv_advice_for_value,
)
from weather_client import (
    WORLD_TIMEZONES,
    DayForecast,
    WeatherClient,
    WeatherData,
    aqi_accuracy_info,
    clear_waqi_token,
    day_abbr_for_lang,
    format_city_name,
    format_sunrise_sunset,
    geocode_city,
    geocode_city_with_tz,
    load_waqi_token,
    pressure_trend_label,
    save_waqi_token,
    us_aqi_level_label,
    uv_level_label,
    visibility_level_label,
    weather_desc_for_lang,
    wind_dir_label,
)


IS_FROZEN = bool(getattr(sys, "frozen", False))
RESOURCE_DIR = str(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))))


def _get_user_data_dir() -> str:
    """Store user config & custom assets locally in source mode, or in OS app-data when frozen (.exe)."""
    if not IS_FROZEN:
        return os.path.dirname(os.path.abspath(__file__))
    if IS_WINDOWS:
        root = os.environ.get("APPDATA") or os.path.expanduser("~")
        return os.path.join(root, "desk-widget")
    return os.path.join(os.path.expanduser("~"), ".config", "desk-widget")


BASE_DIR = _get_user_data_dir()
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
PID_PATH = os.path.join(BASE_DIR, "widget.pid")
ICON_PATH = os.path.join(RESOURCE_DIR, "app_icon.ico")
TRANSPARENT_KEY = "#010101"

DEFAULT_CONFIG = {
    "owner_name": "Desk Widget",
    "owner_align": "center",
    "bg_mode": "default",
    "bg_image": "",
    "bg_pos": "cover",
    "bg_tone": "original",
    "bg_zoom": 1.0,
    "bg_offset_x": 0.0,
    "bg_offset_y": 0.0,
    "bg_opacity": 0.55,
    "logo_mode": "widget_bg",
    "logo_path": "",
    "logo_pos": "before_title",
    "last_media_dir": "",
    "calendars": [],
    "local_calendar_color": DEFAULT_CALENDAR_COLORS[0],
    "dot_color_mode": "auto",
    "lunar_dot_color": "",
    "refresh_seconds": 60,
    "sys_refresh_seconds": 2.0,
    "timezone": "Asia/Ho_Chi_Minh",
    "style": "serif",
    "theme": "auto",
    "temp_unit": "C",
    "language": "vi",
    "auto_start": True,
    "icon_path": ICON_PATH,
    "always_on_top": False,
    "lock_position": False,
    "edge_snap": True,
    "scale": 1.0,
    "window_x": None,
    "window_y": None,
    "local_events": [],
    "reminder": {
        "enabled": True,
        "minutes_before": 15,
        "sound": True,
    },
    "weather": {
        "auto_location": True,
        "city": "Hà Nội",
        "latitude": 21.0184,
        "longitude": 105.8461,
        "cache_minutes": 5,
        "use_waqi": False,
    },
}


def _startup_shortcut_path() -> str:
    appdata = os.environ.get("APPDATA", "")
    return os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs", "Startup", "desk-widget.lnk")


def is_autostart_enabled() -> bool:
    if IS_WINDOWS:
        lnk = _startup_shortcut_path()
        return bool(lnk and os.path.exists(lnk))
    return False


def _active_icon_path(cfg: dict) -> str:
    p = str(cfg.get("icon_path") or "").strip()
    if p and os.path.exists(p):
        return p
    if os.path.exists(ICON_PATH):
        return ICON_PATH
    return ""


def _update_shortcuts_icon(ico_path: str) -> None:
    """Update Desktop and Startup shortcut icons (Windows only)."""
    if not IS_WINDOWS:
        return
    if IS_FROZEN:
        target_path = sys.executable
        arg_str = ""
        work_dir = os.path.dirname(os.path.abspath(sys.executable))
    else:
        vbs_path = os.path.join(RESOURCE_DIR, "start_widget.vbs")
        target_path = "wscript.exe"
        arg_str = f'"{vbs_path}"'
        work_dir = BASE_DIR
    ps_cmd = (
        "$wsh = New-Object -ComObject WScript.Shell; "
        "$dirs = @([Environment]::GetFolderPath('Desktop'), (Join-Path $env:APPDATA 'Microsoft\\Windows\\Start Menu\\Programs\\Startup')); "
        "foreach ($d in $dirs) { "
        "  $oldLnk = Join-Path $d 'ESL Desk Widget.lnk'; "
        "  if (Test-Path $oldLnk) { Remove-Item $oldLnk -Force } "
        "  $lnk = Join-Path $d 'desk-widget.lnk'; "
        "  $sc = $wsh.CreateShortcut($lnk); "
        f"  $sc.TargetPath = '{target_path}'; "
        f"  $sc.Arguments = '{arg_str}'; "
        f"  $sc.WorkingDirectory = '{work_dir}'; "
        f"  $sc.IconLocation = '{ico_path},0'; "
        "  $sc.Description = 'desk-widget'; "
        "  $sc.Save() "
        "}"
    )
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], creationflags=flags, check=False)
    subprocess.run(["ie4uinit.exe", "-show"], creationflags=flags, check=False)


def _convert_image_to_ico(src_path: str, dst_ico: str) -> None:
    """Convert PNG/JPG/ICO to a crisp squircle-masked multi-size Windows .ico."""
    if src_path.lower().endswith(".ico"):
        import shutil
        shutil.copy2(src_path, dst_ico)
        return
    im = Image.open(src_path).convert("RGBA")
    side = min(im.width, im.height)
    left = (im.width - side) // 2
    top = (im.height - side) // 2
    im = im.crop((left, top, left + side, top + side)).resize((512, 512), Image.Resampling.LANCZOS)

    mask = Image.new("L", (1024, 1024), 0)
    md = ImageDraw.Draw(mask)
    md.rounded_rectangle((8, 8, 1015, 1015), radius=220, fill=255)
    mask = mask.resize((512, 512), Image.Resampling.LANCZOS)
    im.putalpha(mask)

    canvas = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    inner = im.resize((236, 236), Image.Resampling.LANCZOS)
    canvas.paste(inner, (10, 10), inner)
    canvas.save(dst_ico, format="ICO", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])


def set_autostart(enabled: bool, ico_path: str = "") -> None:
    """Create or remove auto-start entry (Windows Startup shortcut)."""
    if not IS_WINDOWS:
        return

    lnk = _startup_shortcut_path()
    if not lnk:
        return
    if not enabled:
        if os.path.exists(lnk):
            try:
                os.remove(lnk)
            except Exception:
                pass
        return

    os.makedirs(os.path.dirname(lnk), exist_ok=True)
    use_ico = ico_path if (ico_path and os.path.exists(ico_path)) else ICON_PATH
    if IS_FROZEN:
        target_path = sys.executable
        arg_str = ""
        work_dir = os.path.dirname(os.path.abspath(sys.executable))
    else:
        vbs_path = os.path.join(RESOURCE_DIR, "start_widget.vbs")
        target_path = "wscript.exe"
        arg_str = f'"{vbs_path}"'
        work_dir = BASE_DIR
    ps_cmd = (
        "$wsh = New-Object -ComObject WScript.Shell; "
        f"$sc = $wsh.CreateShortcut('{lnk}'); "
        f"$sc.TargetPath = '{target_path}'; "
        f"$sc.Arguments = '{arg_str}'; "
        f"$sc.WorkingDirectory = '{work_dir}'; "
        f"$sc.IconLocation = '{use_ico},0'; "
        "$sc.Description = 'desk-widget'; "
        "$sc.Save()"
    )
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], creationflags=flags, check=False)


def _upgrade_info_button_icon(
    btn: tk.Label,
    parent: tk.Misc,
    size: int,
    palette: DialogPalette,
    parent_bg: str | None = None,
) -> tk.Label:
    """Replace a make_info_button label's raster images with crisp 6x icon_renderer (i) icons."""
    sz = max(18, int(size))
    pbg = parent_bg or palette.card

    def _make_pair(pal: DialogPalette) -> tuple[ImageTk.PhotoImage, ImageTk.PhotoImage]:
        idle_rgba = render_info_icon_rgba(sz, fg_color=pal.accent, bg_color=pal.field, hover=False)
        hover_rgba = render_info_icon_rgba(sz, fg_color=pal.tonal_fg, bg_color=pal.tonal_bg, hover=True)
        return (
            ImageTk.PhotoImage(idle_rgba, master=parent),
            ImageTk.PhotoImage(hover_rgba, master=parent),
        )

    im_idle, im_hover = _make_pair(palette)
    btn._imgs = (im_idle, im_hover)  # type: ignore[attr-defined]
    btn._p = palette  # type: ignore[attr-defined]
    btn._pbg = pbg  # type: ignore[attr-defined]
    btn.configure(image=im_idle, bg=pbg)

    def _retheme_crisp(_old_p: DialogPalette, new_p: DialogPalette, cmap: dict[str, str]) -> None:
        btn._p = new_p  # type: ignore[attr-defined]
        btn._pbg = cmap.get(str(btn._pbg).lower(), new_p.card)  # type: ignore[attr-defined]
        ni, nh = _make_pair(new_p)
        btn._imgs = (ni, nh)  # type: ignore[attr-defined]
        btn.configure(image=ni, bg=btn._pbg)  # type: ignore[attr-defined]

    btn._retheme_fn = _retheme_crisp  # type: ignore[attr-defined]
    return btn


def _make_crisp_info_button(
    parent: tk.Misc,
    title: str,
    message: str,
    palette: DialogPalette | None = None,
    parent_bg: str | None = None,
    size: int = 24,
    ok_text: str = "Đã hiểu",
) -> tk.Label:
    p = palette or get_dialog_theme("pixel", False)
    btn = make_info_button(
        parent,
        title=title,
        message=message,
        palette=p,
        parent_bg=parent_bg,
        size=size,
        ok_text=ok_text,
    )
    return _upgrade_info_button_icon(btn, parent, size=size, palette=p, parent_bg=parent_bg)


def _enable_dpi_awareness() -> None:
    if not IS_WINDOWS:
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("deskwidget.app")
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


_ICON_PHOTO_CACHE: weakref.WeakKeyDictionary[tk.Misc, dict[str, ImageTk.PhotoImage]] = weakref.WeakKeyDictionary()
_WIN32_HICON_CACHE: dict[tuple[str, int], int] = {}


def _destroy_cached_hicons() -> None:
    if not IS_WINDOWS or _USER32 is None:
        _WIN32_HICON_CACHE.clear()
        return
    for _key, hicon in list(_WIN32_HICON_CACHE.items()):
        if hicon:
            try:
                _USER32.DestroyIcon(hicon)
            except Exception:
                pass
    _WIN32_HICON_CACHE.clear()


atexit.register(_destroy_cached_hicons)


def _get_cached_hicon(ico_path: str, size: int) -> int:
    if not IS_WINDOWS or _USER32 is None or not ico_path:
        return 0
    norm_p = os.path.normcase(os.path.abspath(ico_path))
    cache_key = (norm_p, int(size))
    hicon = _WIN32_HICON_CACHE.get(cache_key)
    if hicon:
        return hicon
    hicon = _USER32.LoadImageW(None, ico_path, 1, int(size), int(size), 0x00000010)
    if hicon:
        _WIN32_HICON_CACHE[cache_key] = int(hicon)
        return int(hicon)
    return 0


def _apply_win32_icons(win: tk.Tk | tk.Toplevel, ico_path: str) -> None:
    if not IS_WINDOWS or _USER32 is None:
        return
    try:
        if not win.winfo_exists():
            return
        hwnd = _USER32.GetAncestor(win.winfo_id(), GA_ROOT) or wintypes.HWND(win.winfo_id())
        for icon_type, size in ((0, 16), (1, 48)):
            hicon = _get_cached_hicon(ico_path, size)
            if hicon:
                _USER32.SendMessageW(hwnd, 0x0080, icon_type, hicon)
    except Exception:
        pass


def _load_preview_rgba(path: str, max_dim: int = 1280) -> Image.Image:
    """Decode an image capped to max_dim before RGBA conversion/transpose (keeps original file untouched)."""
    limit = max(32, int(max_dim))
    with Image.open(path) as raw_im:
        try:
            exif_orient = raw_im.getexif().get(274, 1)
        except Exception:
            exif_orient = 1
        if raw_im.format == "JPEG" and raw_im.mode in ("RGB", "L", "CMYK"):
            try:
                raw_im.draft("RGB", (limit, limit))
            except Exception:
                pass
        if raw_im.width > limit or raw_im.height > limit:
            im = raw_im.copy()
            im.thumbnail((limit, limit), Image.Resampling.LANCZOS, reducing_gap=2.0)
        else:
            im = raw_im.copy()
    try:
        if exif_orient in (2, 3, 4, 5, 6, 7, 8):
            ops = {
                2: Image.Transpose.FLIP_LEFT_RIGHT,
                3: Image.Transpose.ROTATE_180,
                4: Image.Transpose.FLIP_TOP_BOTTOM,
                5: Image.Transpose.TRANSPOSE,
                6: Image.Transpose.ROTATE_270,
                7: Image.Transpose.TRANSVERSE,
                8: Image.Transpose.ROTATE_90,
            }
            transposed = im.transpose(ops[exif_orient])
            im.close()
            im = transposed
        if im.mode != "RGBA":
            rgba = im.convert("RGBA")
            im.close()
            im = rgba
        return im
    except Exception:
        im.close()
        raise


def _build_maps_url(loc_text: str) -> str:
    """Resolve event location text to a Google Maps URL (homepage when blank, or direct URL/search)."""
    raw = (loc_text or "").strip()
    if not raw:
        return "https://www.google.com/maps"
    low = raw.lower()
    if low.startswith(("https://", "http://")):
        return raw
    return f"https://www.google.com/maps/search/?api=1&query={quote(raw)}"


def _set_window_icon(win: tk.Tk | tk.Toplevel, ico_path: str) -> None:
    """Apply window icon cleanly on Windows (.ico + AppUserModelID + cached iconphoto)."""
    if not ico_path or not os.path.exists(ico_path):
        return
    if IS_WINDOWS:
        try:
            if isinstance(win, tk.Tk):
                win.iconbitmap(default=ico_path)
            else:
                win.iconbitmap(ico_path)
        except Exception:
            pass
    try:
        root_win = win if isinstance(win, tk.Tk) else win._root()  # type: ignore[attr-defined]
        norm_p = os.path.normcase(os.path.abspath(ico_path))
        bucket = _ICON_PHOTO_CACHE.get(root_win)
        if bucket is None:
            bucket = {}
            _ICON_PHOTO_CACHE[root_win] = bucket
        photo = bucket.get(norm_p)
        if photo is None:
            with Image.open(ico_path) as raw_im:
                img = raw_im.convert("RGBA").resize((128, 128), Image.Resampling.LANCZOS)
            photo = ImageTk.PhotoImage(img, master=root_win)
            img.close()
            bucket[norm_p] = photo
        win.iconphoto(isinstance(win, tk.Tk), photo)
        win._desk_icon_ref = photo  # type: ignore[attr-defined]
    except Exception:
        pass
    if IS_WINDOWS:
        try:
            old_aid = getattr(win, "_win32_icon_after_id", None)
            if old_aid:
                try:
                    win.after_cancel(old_aid)
                except Exception:
                    pass
            aid = win.after(60, lambda: _apply_win32_icons(win, ico_path))
            win._win32_icon_after_id = aid  # type: ignore[attr-defined]
            if not getattr(win, "_win32_icon_destroy_bound", False):
                win._win32_icon_destroy_bound = True  # type: ignore[attr-defined]

                def _cleanup_icon_refs(ev: tk.Event) -> None:
                    if ev.widget is not win:
                        return
                    cur_aid = getattr(win, "_win32_icon_after_id", None)
                    if cur_aid:
                        win._win32_icon_after_id = None  # type: ignore[attr-defined]
                        try:
                            win.after_cancel(cur_aid)
                        except Exception:
                            pass
                    if hasattr(win, "_desk_icon_ref"):
                        win._desk_icon_ref = None  # type: ignore[attr-defined]

                win.bind("<Destroy>", _cleanup_icon_refs, add="+")
        except Exception:
            pass


_CONFIG_SAVE_LOCK = threading.Lock()
_WM_CLOSE = 0x0010


def _norm_abs_path(path: str) -> str:
    if not path:
        return ""
    try:
        return os.path.normcase(os.path.realpath(os.path.abspath(path)))
    except Exception:
        return os.path.normcase(os.path.abspath(path))


def _current_instance_identity() -> tuple[str, str]:
    """Return (mode, normalized_target_path) for this running instance."""
    if IS_FROZEN:
        return ("frozen", _norm_abs_path(sys.executable))
    return ("source", _norm_abs_path(__file__))


def _pid_stop_sentinel_path(pid: int, pid_path: str | None = None) -> str:
    base = os.path.dirname(pid_path or PID_PATH) or BASE_DIR
    return os.path.join(base, f"widget.stop.{int(pid)}")


def _read_pid_record(pid_path: str | None = None) -> dict[str, Any] | None:
    """Read PID record from widget.pid (supports JSON record and legacy plain int PID)."""
    target = pid_path or PID_PATH
    if not os.path.exists(target):
        return None
    try:
        with open(target, "r", encoding="utf-8") as f:
            raw = f.read().strip()
        if not raw:
            return None
        if raw.startswith("{"):
            data = json.loads(raw)
            if not isinstance(data, dict):
                return None
            pid = int(data.get("pid", 0))
            if pid <= 0:
                return None
            ct_raw = data.get("create_time")
            return {
                "pid": pid,
                "create_time": float(ct_raw) if ct_raw is not None else None,
                "mode": str(data.get("mode") or ""),
                "path": _norm_abs_path(str(data.get("path") or "")),
            }
        pid = int(raw)
        if pid <= 0:
            return None
        return {"pid": pid, "create_time": None, "mode": "", "path": ""}
    except Exception:
        return None


def _write_pid_record(pid_path: str | None = None) -> None:
    target = pid_path or PID_PATH
    my_pid = os.getpid()
    mode, my_path = _current_instance_identity()
    create_time: float | None = None
    try:
        create_time = float(psutil.Process(my_pid).create_time())
    except Exception:
        pass
    payload = {
        "pid": my_pid,
        "create_time": create_time,
        "mode": mode,
        "path": my_path,
    }
    try:
        parent = os.path.dirname(target) or BASE_DIR
        os.makedirs(parent, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(prefix=".pid_", suffix=".tmp", dir=parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(payload, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, target)
        except Exception:
            try:
                os.remove(tmp_path)
            except Exception:
                pass
            raise
    except Exception:
        pass


def _is_verified_instance_process(
    proc: psutil.Process,
    expected_mode: str,
    expected_path: str,
    expected_create_time: float | None = None,
) -> bool:
    """Strictly verify a process matches exact script/EXE path (and create_time if known).

    Never matches broad substrings like 'widget.py' or 'desk-widget'.
    """
    norm_expected = _norm_abs_path(expected_path)
    if not norm_expected:
        return False
    try:
        if expected_create_time is not None:
            actual_ct = float(proc.create_time())
            if abs(actual_ct - float(expected_create_time)) > 2.0:
                return False
        if expected_mode == "frozen":
            proc_exe = proc.exe()
            return bool(proc_exe) and _norm_abs_path(proc_exe) == norm_expected
        # Source mode: must be Python executable AND have an exact script argument match
        name = (proc.name() or "").lower()
        exe_l = (proc.exe() or "").lower()
        if "python" not in name and "python" not in os.path.basename(exe_l):
            return False
        cmdline = proc.cmdline() or []
        if len(cmdline) < 2:
            return False
        proc_cwd = ""
        try:
            proc_cwd = proc.cwd() or ""
        except Exception:
            pass
        for arg in cmdline[1:]:
            if not arg or arg.startswith("-"):
                continue
            cand = arg
            if not os.path.isabs(cand) and proc_cwd:
                cand = os.path.join(proc_cwd, cand)
            if _norm_abs_path(cand) == norm_expected:
                return True
        return False
    except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError, ValueError):
        return False


def _send_wm_close_to_pid(pid: int) -> None:
    """Best-effort graceful WM_CLOSE to top-level window(s) belonging to pid on Windows."""
    if not IS_WINDOWS or _USER32 is None:
        return
    try:
        EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        target_pid = int(pid)

        def _cb(hwnd: wintypes.HWND, _lp: wintypes.LPARAM) -> bool:
            w_pid = wintypes.DWORD(0)
            _USER32.GetWindowThreadProcessId(hwnd, ctypes.byref(w_pid))
            if int(w_pid.value) == target_pid:
                try:
                    _USER32.PostMessageW(hwnd, _WM_CLOSE, 0, 0)
                except Exception:
                    pass
            return True

        cb_fn = EnumWindowsProc(_cb)
        _USER32.EnumWindows(cb_fn, 0)
    except Exception:
        pass


def _replace_existing_instance(
    *,
    pid_path: str | None = None,
    expected_mode: str | None = None,
    expected_path: str | None = None,
    grace_timeout: float = 1.5,
    terminate_timeout: float = 2.0,
    write_pid: bool = True,
) -> list[int]:
    """Safely request an exact-match prior desk-widget instance to exit before replacing PID.

    Returns the list of verified PIDs that were asked to stop/terminated.
    Unverifiable processes (mismatching path, test_widget.py, other_widget.py, etc.) are left untouched.
    """
    target_pid_path = pid_path or PID_PATH
    cur_mode, cur_path = _current_instance_identity()
    mode = expected_mode or cur_mode
    target_path = _norm_abs_path(expected_path or cur_path)

    my_pid = os.getpid()
    skip_pids = {my_pid, os.getppid()}
    try:
        skip_pids.add(psutil.Process(os.getppid()).ppid())
    except Exception:
        pass

    acted: list[int] = []
    rec = _read_pid_record(target_pid_path)
    if rec is not None:
        old_pid = int(rec["pid"])
        if old_pid not in skip_pids and psutil.pid_exists(old_pid):
            rec_mode = rec.get("mode") or mode
            rec_path = rec.get("path") or target_path
            if rec_mode == mode and _norm_abs_path(rec_path) == target_path:
                try:
                    proc = psutil.Process(old_pid)
                    if _is_verified_instance_process(proc, mode, target_path, rec.get("create_time")):
                        sentinel = _pid_stop_sentinel_path(old_pid, target_pid_path)
                        try:
                            with open(sentinel, "w", encoding="utf-8") as sf:
                                sf.write(str(my_pid))
                        except Exception:
                            pass
                        _send_wm_close_to_pid(old_pid)
                        try:
                            proc.wait(timeout=max(0.05, float(grace_timeout)))
                        except psutil.TimeoutExpired:
                            try:
                                if _is_verified_instance_process(proc, mode, target_path, rec.get("create_time")):
                                    proc.terminate()
                                    proc.wait(timeout=max(0.1, float(terminate_timeout)))
                            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.TimeoutExpired):
                                pass
                        finally:
                            try:
                                if os.path.exists(sentinel):
                                    os.remove(sentinel)
                            except Exception:
                                pass
                        acted.append(old_pid)
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                    pass

    if write_pid:
        _write_pid_record(target_pid_path)
    return acted


def _sanitize_config_for_disk(cfg: dict) -> dict:
    """Return a deep copy safe for JSON persistence (never persists plaintext WAQI token)."""
    clean = copy.deepcopy(cfg)
    w = clean.get("weather")
    if isinstance(w, dict):
        w.pop("waqi_token", None)
    return clean


def _normalize_cfg_calendars(cfg: dict, legacy_ical_urls: Any = None) -> list[dict]:
    local_col = normalize_color_hex(cfg.get("local_calendar_color"), DEFAULT_CALENDAR_COLORS[0])
    cfg["local_calendar_color"] = local_col
    norm = normalize_calendar_configs(
        cfg.get("calendars", []),
        legacy_ical_urls=legacy_ical_urls,
        local_color=local_col,
    )
    cfg["calendars"] = norm
    return norm


def load_config() -> dict:
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    legacy_ical_urls = None
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                user_cfg = json.load(f)
            if isinstance(user_cfg, dict):
                legacy_ical_urls = user_cfg.get("ical_urls")
                for k, v in user_cfg.items():
                    if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                        cfg[k].update(v)
                    elif k in cfg:
                        cfg[k] = v
                if isinstance(cfg.get("weather"), dict):
                    cfg["weather"].pop("waqi_token", None)
        except Exception:
            pass
    if "lock_position" not in cfg:
        cfg["lock_position"] = False
    if "edge_snap" not in cfg:
        cfg["edge_snap"] = True
    _normalize_cfg_calendars(cfg, legacy_ical_urls=legacy_ical_urls if not cfg.get("calendars") else None)
    return cfg


def save_config(cfg: dict) -> None:
    """Single centralized atomic, thread-safe config save (never writes plaintext waqi_token)."""
    clean = _sanitize_config_for_disk(cfg)
    parent = os.path.dirname(CONFIG_PATH) or BASE_DIR
    with _CONFIG_SAVE_LOCK:
        os.makedirs(parent, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(prefix=".cfg_", suffix=".tmp", dir=parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(clean, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, CONFIG_PATH)
        except Exception:
            try:
                os.remove(tmp_path)
            except Exception:
                pass
            raise


def _prepare_for_tk(rgba_img: Image.Image, with_transparency: bool = True) -> Image.Image:
    """Flatten RGBA cleanly; preserve anti-aliasing when opaque, key-mask when beveled."""
    if not with_transparency:
        return rgba_img.convert("RGB")
    bg = Image.new("RGB", rgba_img.size, (1, 1, 1))
    alpha = rgba_img.getchannel("A")
    mask = alpha.point(lambda p: 255 if p >= 128 else 0)
    rgb = rgba_img.convert("RGB")
    bg.paste(rgb, (0, 0), mask)
    return bg


class ESLDeskWidget:
    def __init__(self) -> None:
        _enable_dpi_awareness()
        self._config_lock = threading.Lock()
        self._config_gen = 0
        self.cfg = load_config()
        try:
            self._waqi_token, self._waqi_storage = load_waqi_token()
        except Exception:
            self._waqi_token, self._waqi_storage = "", "none"
        self.calendar_client = CalendarClient()
        self.weather_client = WeatherClient()
        self.sys_monitor = SystemMonitor()

        today = date.today()
        self.view_year: int = today.year
        self.view_month: int = today.month
        self.selected_date: date | None = None
        self.selected_weather_date: date | None = None

        self._last_cal: CalendarSummary | None = None
        self._last_weather: WeatherData | None = None
        self._last_stats: SystemStats | None = None
        self._sys_cache: SystemPatchCache | None = None
        self._last_sys_sig: tuple | None = None
        self._active_theme: ThemePalette = PAPER_SERIF_LIGHT
        self._hit_map: list[HitRegion] = []
        self.last_screen: Image.Image | None = None
        self._photo: ImageTk.PhotoImage | None = None
        self._detail_win: tk.Toplevel | None = None
        self._aqi_detail_win: tk.Toplevel | None = None
        self._detail_key: tuple[str, object] | None = None
        self._settings_win: tk.Toplevel | None = None
        self._settings_logo_sync = None
        self._settings_lock_sync = None
        self._preview_style: str | None = None
        self._preview_theme: str | None = None
        self._preview_scale: float | None = None
        self._preview_align: str | None = None
        self._preview_logo_mode: str | None = None
        self._preview_logo_pos: str | None = None
        self._preview_bg_mode: str | None = None
        self._preview_bg_pos: str | None = None
        self._preview_bg_tone: str | None = None
        self._preview_bg_zoom: float | None = None
        self._preview_bg_offset_x: float | None = None
        self._preview_bg_offset_y: float | None = None
        self._preview_bg_opacity: float | None = None
        self._reminders_win: tk.Toplevel | None = None
        self._event_editor_win: tk.Toplevel | None = None
        self._reminder_win: tk.Toplevel | None = None
        self._notified_reminders: set[str] = set()
        self._snooze_reminders: dict[str, tuple[datetime, CalendarEvent]] = {}
        self._last_fg: int | None = None
        self._suppress_z_order_until: float = 0.0

        self._is_visible: bool = True
        self._widget_repaint_count: int = 0
        self._needs_redraw_on_show: bool = False
        self._sys_paused_while_hidden: bool = False
        self._sys_chart_after_id: str | None = None
        self._sys_info_after_id: str | None = None
        self._sys_chart_expanded: bool = False
        self._last_face_sig: tuple | None = None
        self._last_rendered_date: date | None = None
        self._after_lock = threading.Lock()
        self._after_ids: set[str] = set()
        self._closing: bool = False

        self._tray_queue: queue.Queue[str] = queue.Queue()
        self._tray: TrayManager | None = None
        self._tray_available: bool = False
        self._tray_error: str = ""
        self._tray_poll_after_id: str | None = None

        self._refresh_lock = threading.Lock()
        self._sys_lock = threading.Lock()
        self._drag_x = 0
        self._drag_y = 0
        self._moved = False
        self._exiting = False

        self.root = tk.Tk()
        self.root.title("desk-widget")
        self.root.protocol("WM_DELETE_WINDOW", self.quit)
        _set_window_icon(self.root, _active_icon_path(self.cfg))
        self.root.overrideredirect(True)
        self.root.configure(bg=TRANSPARENT_KEY)
        try:
            self.root.wm_attributes("-transparentcolor", TRANSPARENT_KEY)
        except tk.TclError:
            pass
        self.root.wm_attributes("-topmost", bool(self.cfg.get("always_on_top", False)))

        self.var_lock_position = tk.BooleanVar(value=bool(self.cfg.get("lock_position", False)))
        self.var_topmost = tk.BooleanVar(value=bool(self.cfg.get("always_on_top", False)))

        lbl_bg = TRANSPARENT_KEY
        default_cur = "arrow" if self._is_position_locked() else "fleur"
        self.label = tk.Label(self.root, bg=lbl_bg, bd=0, highlightthickness=0, cursor=default_cur)
        self.label.pack()

        self.label.bind("<ButtonPress-1>", self._on_drag_start)
        self.label.bind("<B1-Motion>", self._on_drag_motion)
        self.label.bind("<ButtonRelease-1>", self._on_drag_end)
        self.label.bind("<Motion>", self._on_hover)
        self.label.bind("<Double-Button-1>", self._on_double_click)
        self.label.bind("<Button-3>", self._show_menu)
        self.root.bind("<FocusOut>", lambda _e: self._after(40, self._apply_z_order))
        self.root.bind("<Leave>", lambda _e: self._after(150, self._apply_z_order))

        self._init_tray()
        self._build_menu()
        try:
            _w0 = self.cfg.get("weather") or {}
            set_sun_location(_w0.get("latitude"), _w0.get("longitude"))
        except Exception:
            pass
        if bool(self.cfg.get("auto_start", True)) and not is_autostart_enabled():
            set_autostart(True, _active_icon_path(self.cfg))
        self._render_initial_placeholder()
        self._position_window()
        if (
            self._is_position_locked()
            and self.cfg.get("window_x") is not None
            and self.cfg.get("window_y") is not None
        ):
            self._after(150, self._reassert_locked_position)
        self._after(120, self._apply_z_order)
        self._after(500, self._z_order_watchdog)

        self.trigger_refresh(force_weather=True)
        self._schedule_next_refresh()
        self._schedule_sys_refresh()
        self._schedule_reminder_check()
        self._last_observed_dark: bool | None = None
        self._after(3000, self._theme_watchdog)
        self._notified_update_ver: str | None = None
        self._after(5000, lambda: self._check_updates_async(silent=True))

    def _after(self, delay_ms: int, callback) -> str | None:
        if self._closing or self._exiting:
            return None
        aid_holder: list[str] = []
        done_flag = [False]

        def _wrapped() -> None:
            with self._after_lock:
                done_flag[0] = True
                if aid_holder:
                    self._after_ids.discard(aid_holder[0])
            if self._closing or self._exiting:
                return
            callback()

        try:
            aid = self.root.after(int(delay_ms), _wrapped)
        except Exception:
            return None
        with self._after_lock:
            aid_holder.append(aid)
            if not done_flag[0]:
                self._after_ids.add(aid)
        return aid

    def _cancel_after(self, aid: str | None) -> None:
        if not aid:
            return
        with self._after_lock:
            self._after_ids.discard(aid)
        try:
            self.root.after_cancel(aid)
        except Exception:
            pass

    def _cancel_all_after(self) -> None:
        with self._after_lock:
            pending = list(self._after_ids)
            self._after_ids.clear()
        for aid in pending:
            try:
                self.root.after_cancel(aid)
            except Exception:
                pass
        self._cancel_sys_chart_timer()
        self._cancel_sys_info_timer()
        self._cancel_after(self._tray_poll_after_id)
        self._tray_poll_after_id = None

    def _snapshot_config(self) -> dict:
        with self._config_lock:
            return copy.deepcopy(self.cfg)

    def _update_config(self, mutator=None, *, persist: bool = True, bump_gen: bool = False) -> dict:
        """Single centralized thread-safe config update & atomic persist entrypoint."""
        with self._config_lock:
            if mutator is not None:
                mutator(self.cfg)
            if bump_gen:
                self._config_gen += 1
            snap = copy.deepcopy(self.cfg)
        if persist:
            save_config(snap)
        return snap

    def _get_config_gen(self) -> int:
        with self._config_lock:
            return self._config_gen

    def _calendar_render_meta(self, cfg_snap: dict | None = None) -> tuple[list[str], str]:
        c = cfg_snap if cfg_snap is not None else self.cfg
        local_col = normalize_color_hex(c.get("local_calendar_color"), DEFAULT_CALENDAR_COLORS[0])
        cals = c.get("calendars", [])
        source_order = [
            str(item.get("id") or "")
            for item in cals
            if isinstance(item, dict) and item.get("enabled", True) and str(item.get("id") or "")
        ]
        return (source_order, local_col)

    def _is_position_locked(self) -> bool:
        return bool(self.cfg.get("lock_position", False))

    def _set_lock_position(self, locked: bool, *, source: str = "widget") -> None:
        """Apply & save lock_position immediately (capturing live coords when locking) and sync tray, menu, and open Settings."""
        val = bool(locked)
        nx: int | None = None
        ny: int | None = None
        if val:
            try:
                self.root.update_idletasks()
                x = int(self.root.winfo_x())
                y = int(self.root.winfo_y())
                w = max(1, int(self.root.winfo_width() or self.root.winfo_reqwidth()))
                h = max(1, int(self.root.winfo_height() or self.root.winfo_reqheight()))
                nx, ny = clamp_rect_to_visible_work_area(x, y, w, h, hwnd=self._window_hwnd(self.root))
            except Exception:
                nx, ny = None, None

        def _mut(c: dict) -> None:
            c["lock_position"] = val
            if val and nx is not None and ny is not None:
                c["window_x"] = nx
                c["window_y"] = ny

        self._update_config(_mut, persist=True)
        if hasattr(self, "var_lock_position"):
            try:
                if bool(self.var_lock_position.get()) != val:
                    self.var_lock_position.set(val)
            except Exception:
                pass
        if self._settings_lock_sync is not None:
            try:
                self._settings_lock_sync(val)
            except Exception:
                pass
        try:
            self.label.configure(cursor="arrow" if val else "fleur")
        except Exception:
            pass
        self._sync_tray_state()

    def _reassert_locked_position(self) -> None:
        """Re-apply saved (window_x, window_y) clamped to rcWork after initial DPI layout settles."""
        if self._closing or self._exiting or not self._is_position_locked():
            return
        sx = self.cfg.get("window_x")
        sy = self.cfg.get("window_y")
        if sx is None or sy is None:
            return
        try:
            self.root.update_idletasks()
            w = max(1, int(self.root.winfo_width() or self.root.winfo_reqwidth()))
            h = max(1, int(self.root.winfo_height() or self.root.winfo_reqheight()))
            nx, ny = clamp_rect_to_visible_work_area(int(sx), int(sy), w, h, hwnd=self._window_hwnd(self.root))
            self.root.geometry(f"+{nx}+{ny}")
        except Exception:
            pass

    def _toggle_lock_position(self) -> None:
        self._set_lock_position(not self._is_position_locked(), source="toggle")

    def _window_hwnd(self, win: tk.Misc | None = None) -> int | None:
        if not IS_WINDOWS or _USER32 is None:
            return None
        target = win or self.root
        try:
            hwnd = _USER32.GetAncestor(target.winfo_id(), GA_ROOT) or target.winfo_id()
            return int(hwnd) if hwnd else None
        except Exception:
            return None

    def _clamp_widget_to_visible(self) -> None:
        """Ensure widget remains inside visible monitor work area even if locked or snap is off."""
        try:
            self.root.update_idletasks()
            x = int(self.root.winfo_x())
            y = int(self.root.winfo_y())
            w = max(1, int(self.root.winfo_width() or self.root.winfo_reqwidth()))
            h = max(1, int(self.root.winfo_height() or self.root.winfo_reqheight()))
            nx, ny = clamp_rect_to_visible_work_area(x, y, w, h, hwnd=self._window_hwnd(self.root))
            if (nx, ny) != (x, y):
                self.root.geometry(f"+{nx}+{ny}")
                self._update_config(
                    lambda c: (c.__setitem__("window_x", nx), c.__setitem__("window_y", ny)),
                    persist=True,
                )
        except Exception:
            pass

    def _init_tray(self) -> None:
        try:
            self._tray = TrayManager(
                on_event_queue=self._tray_queue,
                icon_path=_active_icon_path(self.cfg),
                lang=self._lang(),
                visible=self._is_visible,
                locked=self._is_position_locked(),
            )
            ok = bool(self._tray.start())
            self._tray_available = ok and bool(self._tray.is_available)
            self._tray_error = str(getattr(self._tray, "last_error", "") or "")
        except Exception as exc:
            self._tray = None
            self._tray_available = False
            self._tray_error = str(exc)
        self._schedule_tray_poll()

    def _sync_tray_state(self) -> None:
        if self._tray is None:
            return
        try:
            self._tray.update_state(
                visible=self._is_visible,
                locked=self._is_position_locked(),
                lang=self._lang(),
            )
        except Exception:
            pass

    def _schedule_tray_poll(self) -> None:
        self._cancel_after(self._tray_poll_after_id)
        if self._closing or self._exiting:
            return
        try:
            self._tray_poll_after_id = self._after(120, self._drain_tray_queue)
        except Exception:
            self._tray_poll_after_id = None

    def _drain_tray_queue(self) -> None:
        if self._closing or self._exiting:
            return
        while True:
            try:
                ev = self._tray_queue.get_nowait()
            except queue.Empty:
                break
            self._handle_tray_event(str(ev))
        self._schedule_tray_poll()

    def _handle_tray_event(self, event_name: str) -> None:
        if self._closing or self._exiting:
            return
        if event_name == "toggle_visible":
            if self._is_visible:
                self._hide_widget()
            else:
                self._show_widget()
        elif event_name == "refresh_now":
            self.trigger_refresh(force_weather=True)
        elif event_name == "open_settings":
            self.open_settings()
        elif event_name == "toggle_lock":
            self._toggle_lock_position()
        elif event_name == "quit":
            self.quit()
        elif event_name == "tray_lost":
            self._tray_available = False
            self._tray_error = "tray_lost"
            self._build_menu()
            if not self._is_visible:
                self._show_widget()

    def _hide_widget(self) -> None:
        """Hide widget cleanly (distinct from send-to-back); requires available tray backend."""
        if not self._tray_available:
            return
        if not self._is_visible:
            return
        self._is_visible = False
        self._sys_paused_while_hidden = True
        self._cancel_sys_chart_timer()
        self._cancel_sys_info_timer()
        try:
            self.root.withdraw()
        except Exception:
            pass
        self._sync_tray_state()
        self._build_menu()

    def _show_widget(self) -> None:
        """Restore widget and lift cleanly WITHOUT mutating always_on_top or fighting z-order."""
        was_hidden = not self._is_visible
        self._is_visible = True
        self._suppress_z_order_until = time.monotonic() + 1.5
        if was_hidden and self._sys_paused_while_hidden:
            self._sys_paused_while_hidden = False
            try:
                self.sys_monitor.reset_net_baseline(mark_gap=True)
            except Exception:
                pass
        try:
            self.root.deiconify()
            self._clamp_widget_to_visible()
            self.root.lift()
            if IS_WINDOWS and _USER32 is not None:
                hwnd = self._window_hwnd(self.root)
                if hwnd:
                    flags = SWP_NOMOVE | SWP_NOSIZE
                    target_z = HWND_TOPMOST if bool(self.cfg.get("always_on_top", False)) else HWND_NOTOPMOST
                    _USER32.SetWindowPos(hwnd, target_z, 0, 0, 0, 0, flags)
                    _USER32.SetWindowPos(hwnd, wintypes.HWND(0), 0, 0, 0, 0, flags)
        except Exception:
            pass
        if was_hidden or self._needs_redraw_on_show:
            self._needs_redraw_on_show = False
            latest_s = self.sys_monitor.latest()
            if latest_s is not None:
                self._last_stats = latest_s
            self._redraw_from_state()
        self._sync_tray_state()
        self._build_menu()

    def _lang(self) -> str:
        return "en" if str(self.cfg.get("language", "vi")).strip().lower() == "en" else "vi"

    def _build_menu(self) -> None:
        is_en = self._lang() == "en"
        if hasattr(self, "var_lock_position"):
            try:
                self.var_lock_position.set(self._is_position_locked())
            except Exception:
                pass
        old_menu = getattr(self, "menu", None)
        if old_menu is not None:
            try:
                if old_menu.winfo_exists():
                    old_menu.destroy()
            except Exception:
                pass
        self.menu = tk.Menu(self.root, tearoff=0)

        if self._is_visible:
            hide_lbl = "Hide widget" if is_en else "Ẩn widget"
            if not self._tray_available:
                hide_lbl += " (tray unavailable)" if is_en else " (khay không khả dụng)"
            self.menu.add_command(
                label=hide_lbl,
                command=self._hide_widget,
                state="normal" if self._tray_available else "disabled",
            )
        else:
            self.menu.add_command(
                label="Show widget" if is_en else "Hiện widget",
                command=self._show_widget,
            )

        self.menu.add_checkbutton(
            label="Lock position" if is_en else "Khóa vị trí",
            variable=self.var_lock_position,
            command=lambda: self._set_lock_position(bool(self.var_lock_position.get()), source="menu"),
        )
        self.menu.add_separator()
        self.menu.add_command(
            label="Refresh now" if is_en else "Làm mới ngay",
            command=lambda: self.trigger_refresh(force_weather=True),
        )
        self.menu.add_command(
            label="Settings..." if is_en else "Cài đặt...",
            command=self.open_settings,
        )
        upd_lbl = f"Check for updates (v{APP_VERSION})..." if is_en else f"Kiểm tra cập nhật (v{APP_VERSION})..."
        self.menu.add_command(
            label=upd_lbl,
            command=lambda: self._check_updates_async(silent=False),
        )
        self.menu.add_separator()
        self.menu.add_command(label="Quit" if is_en else "Thoát", command=self.quit)

    def _active_now(self) -> datetime:
        tz_name = str(self.cfg.get("timezone", "Asia/Ho_Chi_Minh"))
        return datetime.now(_get_tz(tz_name))

    def _effective_bg_mode(self) -> str:
        raw = getattr(self, "_preview_bg_mode", None) or self.cfg.get("bg_mode")
        if raw:
            m = str(raw).strip().lower()
            if m == "custom":
                bp = str(self.cfg.get("bg_image") or "").strip()
                return "custom" if (bp and os.path.exists(bp)) else "default"
            if m in ("default", "none"):
                return "default"
        bp = str(self.cfg.get("bg_image") or "").strip()
        return "custom" if (bp and os.path.exists(bp)) else "default"

    def _resolve_widget_bg_path(self) -> str | None:
        if self._effective_bg_mode() != "custom":
            return "__none__"
        bp = str(self.cfg.get("bg_image") or "").strip()
        return bp if (bp and os.path.exists(bp)) else "__none__"

    def _resolve_header_logo_path(self) -> str | None:
        mode = str(getattr(self, "_preview_logo_mode", None) or self.cfg.get("logo_mode", "widget_bg")).strip().lower()
        if mode == "none":
            return None
        if mode == "custom":
            lp = str(self.cfg.get("logo_path") or "").strip()
            return lp if (lp and os.path.exists(lp)) else None
        return "__widget_bg__"

    def _clear_live_preview(self) -> None:
        self._preview_style = None
        self._preview_theme = None
        self._preview_scale = None
        self._preview_align = None
        self._preview_logo_mode = None
        self._preview_logo_pos = None
        self._preview_bg_mode = None
        self._preview_bg_pos = None
        self._preview_bg_tone = None
        self._preview_bg_zoom = None
        self._preview_bg_offset_x = None
        self._preview_bg_offset_y = None
        self._preview_bg_opacity = None

    def _render_initial_placeholder(self) -> None:
        now = self._active_now()
        tz_name = str(self.cfg.get("timezone", "Asia/Ho_Chi_Minh"))
        local_col = normalize_color_hex(self.cfg.get("local_calendar_color"), DEFAULT_CALENDAR_COLORS[0])
        local_ics = local_events_to_ics(
            list(self.cfg.get("local_events", [])),
            tz_name=tz_name,
            source_id=LOCAL_CALENDAR_ID,
            source_color=local_col,
        )
        has_cals = any(c.get("enabled", True) and str(c.get("url", "")).strip() for c in self.cfg.get("calendars", []))
        if local_ics:
            cal = parse_ics_for_date(
                [
                    {
                        "name": "Personal" if self._lang() == "en" else "Nhắc riêng",
                        "text": local_ics,
                        "source_id": LOCAL_CALENDAR_ID,
                        "source_color": local_col,
                        "source_kind": "local",
                    }
                ],
                now=now,
                tz_name=tz_name,
                view_year=self.view_year,
                view_month=self.view_month,
            )
        else:
            cal = CalendarSummary(events_today=[], upcoming_events=[], done_count=0, has_urls=has_cals)
        w_cfg = self.cfg["weather"]
        weather = WeatherData(
            city=w_cfg["city"],
            current_temp=0,
            current_desc="Loading..." if self._lang() == "en" else "Đang tải...",
            current_icon="cloud",
            today_min=0,
            today_max=0,
            today_rain_prob=0,
            weekly=[],
            fetched_at=now,
        )
        self._last_cal = cal
        self._last_weather = weather
        self._last_stats = self.sys_monitor.latest() or self.sys_monitor.read(include_cpu_temp=False, record_history=False)
        self._redraw_from_state(now=now)

    def _redraw_from_state(self, now: datetime | None = None) -> None:
        if self._closing or self._exiting:
            return
        if not self._is_visible:
            self._needs_redraw_on_show = True
            return
        if self._last_cal is None or self._last_weather is None or self._last_stats is None:
            return
        if now is None:
            now = self._active_now()
        effective_theme = str(getattr(self, "_preview_theme", None) or self.cfg.get("theme", "auto"))
        eff_style = str(getattr(self, "_preview_style", None) or self.cfg.get("style", "serif"))
        eff_scale = getattr(self, "_preview_scale", None)
        if eff_scale is None:
            eff_scale = float(self.cfg.get("scale", 1.0))
        eff_align = str(getattr(self, "_preview_align", None) or self.cfg.get("owner_align", "center"))
        eff_logo_pos = str(getattr(self, "_preview_logo_pos", None) or self.cfg.get("logo_pos", "before_title"))
        eff_bg_pos = str(getattr(self, "_preview_bg_pos", None) or self.cfg.get("bg_pos", "cover"))
        eff_bg_tone = str(getattr(self, "_preview_bg_tone", None) or self.cfg.get("bg_tone", "original"))
        eff_bg_zoom = float(getattr(self, "_preview_bg_zoom", None) if getattr(self, "_preview_bg_zoom", None) is not None else self.cfg.get("bg_zoom", 1.0))
        eff_bg_ox = float(getattr(self, "_preview_bg_offset_x", None) if getattr(self, "_preview_bg_offset_x", None) is not None else self.cfg.get("bg_offset_x", 0.0))
        eff_bg_oy = float(getattr(self, "_preview_bg_offset_y", None) if getattr(self, "_preview_bg_offset_y", None) is not None else self.cfg.get("bg_offset_y", 0.0))
        eff_bg_op = float(getattr(self, "_preview_bg_opacity", None) if getattr(self, "_preview_bg_opacity", None) is not None else self.cfg.get("bg_opacity", 0.55))
        source_order, local_col = self._calendar_render_meta()
        lang_cur = self._lang()
        img, hits, screen, th, sys_cache = render_widget_cached(
            self._last_cal,
            self._last_weather,
            self._last_stats,
            owner_name=str(self.cfg.get("owner_name", "Desk Widget")),
            owner_align=eff_align,
            theme_mode=effective_theme,
            style=eff_style,
            temp_unit=str(self.cfg.get("temp_unit", "C")),
            lang=lang_cur,
            logo_path=self._resolve_header_logo_path(),
            bg_path=self._resolve_widget_bg_path(),
            show_esl_frame=False,
            scale=float(eff_scale),
            now=now,
            view_year=self.view_year,
            view_month=self.view_month,
            selected_date=self.selected_date,
            selected_weather_date=self.selected_weather_date,
            logo_pos=eff_logo_pos,
            bg_pos=eff_bg_pos,
            bg_tone=eff_bg_tone,
            bg_zoom=eff_bg_zoom,
            bg_offset_x=eff_bg_ox,
            bg_offset_y=eff_bg_oy,
            bg_opacity=eff_bg_op,
            source_order=source_order,
            local_calendar_color=local_col,
            dot_color_mode=str(self.cfg.get("dot_color_mode", "auto")),
            lunar_dot_color=str(self.cfg.get("lunar_dot_color", "")),
        )
        prev_scale = getattr(self, "_last_rendered_scale", None)
        self._last_rendered_scale = float(eff_scale)
        self._sys_cache = sys_cache
        self._last_sys_sig = self._stats_sig(self._last_stats)
        self._active_theme = th
        self._last_observed_dark = th.is_dark
        self._last_rendered_date = now.date()
        self._last_face_sig = self._face_state_sig(now, resolved_theme=th)
        self._hit_map = hits
        self.last_screen = screen
        self._apply_image(img)
        if prev_scale is not None and abs(float(eff_scale) - float(prev_scale)) > 1e-4:
            self._after(20, self._clamp_widget_to_visible)
        if not self.cfg.get("always_on_top", False) and time.monotonic() >= self._suppress_z_order_until:
            self._after(20, self._apply_z_order)
        self._sync_open_detail_popup_theme_lang(th, lang_cur)

    def _sync_open_detail_popup_theme_lang(self, th: ThemePalette, lang_cur: str) -> None:
        if self._detail_win is None or self._detail_key is None:
            return
        try:
            if not self._detail_win.winfo_exists():
                return
        except Exception:
            return
        want_key = (th.style, th.is_dark, lang_cur)
        cur_key = getattr(self._detail_win, "_popup_style_key", None)
        if cur_key == want_key:
            return
        kind, payload = self._detail_key
        if kind == "weather" and self._last_weather is not None:
            fc_match = self._find_weather_day(self._last_weather, payload)
            if fc_match is not None:
                self._after(10, lambda df=fc_match: self._open_weather_detail_popup(df))
        elif kind == "cal" and isinstance(payload, date):
            self._after(10, lambda td=payload: self._open_day_detail_popup(td))
        elif kind == "sys" and isinstance(payload, str):
            keep_chart = bool(self._sys_chart_expanded)
            self._after(10, lambda k=payload, ch=keep_chart: self._open_system_detail_popup(k, expand_chart=ch))

    @staticmethod
    def _find_weather_day(weather: WeatherData | None, target_d: object) -> DayForecast | None:
        if weather is None:
            return None
        for d in list(getattr(weather, "weekly", []) or []):
            if d.date_obj == target_d:
                return d
        for d in list(getattr(weather, "next_weekly", []) or []):
            if d.date_obj == target_d:
                return d
        return None

    def _face_state_sig(self, now: datetime, resolved_theme: ThemePalette | None = None) -> tuple:
        """Signature of visible widget face content (excludes clock HH:MM so ticks skip redraws)."""
        eff_style = str(getattr(self, "_preview_style", None) or self.cfg.get("style", "serif"))
        eff_theme = str(getattr(self, "_preview_theme", None) or self.cfg.get("theme", "auto"))
        if resolved_theme is None:
            resolved_theme = resolve_theme(eff_theme, now=now, style=eff_style)
        eff_scale = getattr(self, "_preview_scale", None)
        if eff_scale is None:
            eff_scale = float(self.cfg.get("scale", 1.0))
        eff_align = str(getattr(self, "_preview_align", None) or self.cfg.get("owner_align", "center"))
        eff_logo_pos = str(getattr(self, "_preview_logo_pos", None) or self.cfg.get("logo_pos", "before_title"))
        eff_bg_pos = str(getattr(self, "_preview_bg_pos", None) or self.cfg.get("bg_pos", "cover"))
        eff_bg_tone = str(getattr(self, "_preview_bg_tone", None) or self.cfg.get("bg_tone", "original"))
        eff_bg_zoom = getattr(self, "_preview_bg_zoom", None)
        if eff_bg_zoom is None:
            eff_bg_zoom = float(self.cfg.get("bg_zoom", 1.0))
        eff_bg_ox = getattr(self, "_preview_bg_offset_x", None)
        if eff_bg_ox is None:
            eff_bg_ox = float(self.cfg.get("bg_offset_x", 0.0))
        eff_bg_oy = getattr(self, "_preview_bg_offset_y", None)
        if eff_bg_oy is None:
            eff_bg_oy = float(self.cfg.get("bg_offset_y", 0.0))
        eff_bg_op = getattr(self, "_preview_bg_opacity", None)
        if eff_bg_op is None:
            eff_bg_op = float(self.cfg.get("bg_opacity", 0.55))

        cal = self._last_cal
        cal_sig: tuple = ()
        if cal is not None:
            ev_t = tuple(
                (
                    ev.title,
                    ev.start,
                    ev.end,
                    ev.is_all_day,
                    ev.is_done,
                    ev.is_ongoing,
                    ev.calendar_name,
                    ev.source_id,
                    ev.source_color,
                    ev.conference_url,
                )
                for ev in (cal.events_today or [])
            )
            ev_u = tuple(
                (ev.title, ev.start, ev.end, ev.is_all_day, ev.calendar_name, ev.source_id, ev.source_color)
                for ev in (cal.upcoming_events or [])
            )
            by_day = tuple(
                sorted(
                    (d_k, tuple((e.title, e.source_id, e.source_color) for e in ev_list))
                    for d_k, ev_list in (getattr(cal, "events_by_date", None) or {}).items()
                )
            )
            cal_sig = (ev_t, ev_u, cal.done_count, cal.has_urls, by_day)

        wx = self._last_weather
        wx_sig: tuple = ()
        if wx is not None:
            wk_sig = tuple(
                (d.date_obj, d.weekday, d.temp_min, d.temp_max, d.rain_prob, d.icon, d.desc, d.aqi_max, d.has_aqi)
                for d in (wx.weekly[:7] if wx.weekly else [])
            )
            wx_sig = (
                wx.city,
                wx.current_temp,
                wx.current_icon,
                wx.current_desc,
                bool(getattr(wx, "current_is_day", True)),
                wx.today_min,
                wx.today_max,
                wx.today_rain_prob,
                wx.current_us_aqi,
                round(float(wx.current_uv or 0.0), 1),
                wx.error,
                wk_sig,
            )

        return (
            now.date(),
            resolved_theme.style,
            resolved_theme.is_dark,
            self._lang(),
            str(self.cfg.get("temp_unit", "C")).upper(),
            str(self.cfg.get("owner_name", "Desk Widget")),
            eff_align,
            round(float(eff_scale), 3),
            self._resolve_header_logo_path(),
            self._resolve_widget_bg_path(),
            eff_logo_pos,
            eff_bg_pos,
            eff_bg_tone,
            round(float(eff_bg_zoom), 3),
            round(float(eff_bg_ox), 3),
            round(float(eff_bg_oy), 3),
            round(float(eff_bg_op), 3),
            self.view_year,
            self.view_month,
            self.selected_date,
            self.selected_weather_date,
            tuple(self._calendar_render_meta()[0]),
            self._calendar_render_meta()[1],
            str(self.cfg.get("dot_color_mode", "auto")),
            str(self.cfg.get("lunar_dot_color", "")),
            cal_sig,
            wx_sig,
        )

    def _maybe_redraw_for_tick(self, now: datetime | None = None) -> bool:
        """Skip full widget face redraw on ordinary minute changes; redraw on date rollover or data/theme change."""
        if self._closing or self._exiting:
            return False
        if not self._is_visible:
            self._needs_redraw_on_show = True
            return False
        if self._last_cal is None or self._last_weather is None or self._last_stats is None:
            return False
        if now is None:
            now = self._active_now()
        if self._last_face_sig is not None and self._face_state_sig(now) == self._last_face_sig:
            return False
        self._redraw_from_state(now=now)
        return True

    @staticmethod
    def _stats_sig(stats: SystemStats | None) -> tuple | None:
        if stats is None:
            return None
        return (
            stats.cpu_pct,
            stats.ram_pct,
            round(stats.ram_used_gb, 1),
            stats.gpu_pct,
            round((stats.gpu_vram_used_mb or 0) / 1024.0, 1) if stats.gpu_vram_used_mb is not None else None,
            stats.cpu_temp_c,
            stats.gpu_temp_c,
            quantize_net_bps(getattr(stats, "net_down_bytes_per_sec", None)),
            quantize_net_bps(getattr(stats, "net_up_bytes_per_sec", None)),
        )

    def _theme_watchdog(self) -> None:
        if self._closing or self._exiting:
            return
        try:
            mode = str(self.cfg.get("theme", "auto")).strip().lower()
            if mode in ("system", "os", "auto") and self._last_cal is not None:
                now = self._active_now()
                cur_dark = is_system_dark_mode() if mode in ("system", "os") else auto_is_dark(now)
                if self._last_observed_dark is not None and cur_dark != self._last_observed_dark:
                    self._last_observed_dark = cur_dark
                    if self._is_visible:
                        self._redraw_from_state(now=now)
                    else:
                        self._needs_redraw_on_show = True
                else:
                    self._last_observed_dark = cur_dark
        except Exception:
            pass
        self._after(3000, self._theme_watchdog)

    def _position_window(self) -> None:
        self.root.update_idletasks()
        w = max(1, self.root.winfo_reqwidth())
        h = max(1, self.root.winfo_reqheight())
        x = self.cfg.get("window_x")
        y = self.cfg.get("window_y")
        if x is None or y is None:
            wa_l, wa_t, wa_r, wa_b = get_work_area_for_rect(0, 0, w, h, hwnd=self._window_hwnd(self.root))
            x = max(wa_l + 10, wa_r - w - 24)
            y = max(wa_t + 10, wa_b - h - 24)
        else:
            x, y = clamp_rect_to_visible_work_area(int(x), int(y), w, h, hwnd=self._window_hwnd(self.root))
        self.root.geometry(f"+{int(x)}+{int(y)}")

    def _apply_image(self, rgba_img: Image.Image) -> None:
        if self._closing or self._exiting or not self._is_visible:
            self._needs_redraw_on_show = True
            return
        use_alpha = is_modern_desktop_style(getattr(self, "_active_theme", PAPER_SERIF_LIGHT))
        img_for_tk = _prepare_for_tk(rgba_img, with_transparency=use_alpha)
        sig = (img_for_tk.mode, img_for_tk.size)
        cur_photo = getattr(self, "_photo", None)
        cur_sig = getattr(self, "_photo_sig", None)
        if cur_photo is not None and cur_sig == sig:
            try:
                cur_photo.paste(img_for_tk)
                self._widget_repaint_count += 1
                return
            except Exception:
                pass
        new_photo = ImageTk.PhotoImage(img_for_tk, master=self.root)
        self.label.configure(image=new_photo)
        self._photo = new_photo
        self._photo_sig = sig
        self._widget_repaint_count += 1

    def _find_hit(self, x: int, y: int) -> HitRegion | None:
        for h in self._hit_map:
            if h.contains(x, y):
                return h
        return None

    def _on_hover(self, event: tk.Event) -> None:
        hit = self._find_hit(event.x, event.y)
        if hit is not None:
            cur = "hand2"
        elif self._is_position_locked():
            cur = "arrow"
        else:
            cur = "fleur"
        self.label.configure(cursor=cur)

    def _on_drag_start(self, event: tk.Event) -> None:
        self._drag_x = event.x
        self._drag_y = event.y
        self._moved = False

    def _on_drag_motion(self, event: tk.Event) -> None:
        dx = event.x - self._drag_x
        dy = event.y - self._drag_y
        if abs(dx) > 3 or abs(dy) > 3:
            self._moved = True
        if self._is_position_locked():
            return
        nx = self.root.winfo_x() + dx
        ny = self.root.winfo_y() + dy
        self.root.geometry(f"+{nx}+{ny}")

    def _on_drag_end(self, event: tk.Event) -> None:
        if self._moved:
            self._moved = False
            if self._is_position_locked():
                return
            x = int(self.root.winfo_x())
            y = int(self.root.winfo_y())
            w = max(1, int(self.root.winfo_width() or self.root.winfo_reqwidth()))
            h = max(1, int(self.root.winfo_height() or self.root.winfo_reqheight()))
            hwnd = self._window_hwnd(self.root)
            if bool(self.cfg.get("edge_snap", True)):
                sx, sy = snap_rect_to_work_area(x, y, w, h, threshold=16, hwnd=hwnd)
            else:
                sx, sy = x, y
            sx, sy = clamp_rect_to_visible_work_area(sx, sy, w, h, hwnd=hwnd)
            if (sx, sy) != (x, y):
                self.root.geometry(f"+{sx}+{sy}")
            self._update_config(
                lambda c: (c.__setitem__("window_x", sx), c.__setitem__("window_y", sy)),
                persist=True,
            )
            return

        hit = self._find_hit(event.x, event.y)
        if hit is not None:
            self._handle_hit(hit)

    def _on_double_click(self, event: tk.Event) -> None:
        hit = self._find_hit(event.x, event.y)
        if hit is not None:
            return
        self.open_settings()

    def _today_forecast(self) -> DayForecast | None:
        if self._last_weather is None:
            return None
        today_d = self._active_now().date()
        w = self._last_weather
        fc_today = next((d for d in w.weekly if d.date_obj == today_d), None)
        if fc_today is None and w.weekly:
            fc_today = w.weekly[0]
        if fc_today is None:
            fc_today = DayForecast(
                date_obj=today_d,
                weekday="",
                temp_min=w.today_min,
                temp_max=w.today_max,
                rain_prob=w.today_rain_prob,
                icon=w.current_icon,
                desc=w.current_desc,
                wind_max_kmh=w.current_wind,
                weather_code=w.current_code,
            )
        return fc_today

    def _handle_hit(self, hit: HitRegion) -> None:
        tz_name = self.cfg.get("timezone", "Asia/Ho_Chi_Minh")
        if hit.action == "select_date" and isinstance(hit.payload, date):
            clicked: date = hit.payload
            if (
                self._detail_win is not None
                and self._detail_win.winfo_exists()
                and self._detail_key == ("cal", clicked)
            ):
                self._close_detail_popup()
                self.selected_date = None
                self._redraw_from_state()
                return

            self.selected_weather_date = None
            self.selected_date = clicked
            if clicked.year != self.view_year or clicked.month != self.view_month:
                self.view_year = clicked.year
                self.view_month = clicked.month
                self._last_cal = self.calendar_client.render_month_from_cache(
                    tz_name, self.view_year, self.view_month
                )
            self._redraw_from_state()
            self._open_day_detail_popup(clicked)
        elif hit.action == "open_weather_metric" and self._last_weather is not None:
            fc_today = self._today_forecast()
            if fc_today is None:
                return
            metric_kind = str(hit.payload or "aqi").strip().lower()
            self.selected_date = None
            self.selected_weather_date = fc_today.date_obj
            self._redraw_from_state()
            self._open_weather_detail_popup(fc_today, initial_metric=metric_kind)
        elif hit.action == "open_weather_today" and self._last_weather is not None:
            fc_today = self._today_forecast()
            if fc_today is None:
                return
            if (
                self._detail_win is not None
                and self._detail_win.winfo_exists()
                and self._detail_key == ("weather", fc_today.date_obj)
            ):
                self._close_detail_popup()
                self.selected_weather_date = None
                self._redraw_from_state()
                return
            self.selected_date = None
            self.selected_weather_date = fc_today.date_obj
            self._redraw_from_state()
            self._open_weather_detail_popup(fc_today)
        elif hit.action == "select_weather_day" and isinstance(hit.payload, DayForecast):
            fc: DayForecast = hit.payload
            if (
                self._detail_win is not None
                and self._detail_win.winfo_exists()
                and self._detail_key == ("weather", fc.date_obj)
            ):
                self._close_detail_popup()
                self.selected_weather_date = None
                self._redraw_from_state()
                return

            self.selected_date = None
            self.selected_weather_date = fc.date_obj
            self._redraw_from_state()
            self._open_weather_detail_popup(fc)
        elif hit.action == "inspect_system" and isinstance(hit.payload, str):
            kind = hit.payload
            if (
                self._detail_win is not None
                and self._detail_win.winfo_exists()
                and self._detail_key == ("sys", kind)
            ):
                self._close_detail_popup()
                return
            self.selected_date = None
            self.selected_weather_date = None
            self._redraw_from_state()
            self._open_system_detail_popup(kind)
        elif hit.action == "prev_month":
            if self.view_month == 1:
                self.view_month = 12
                self.view_year -= 1
            else:
                self.view_month -= 1
            self._last_cal = self.calendar_client.render_month_from_cache(tz_name, self.view_year, self.view_month)
            self._redraw_from_state()
        elif hit.action == "next_month":
            if self.view_month == 12:
                self.view_month = 1
                self.view_year += 1
            else:
                self.view_month += 1
            self._last_cal = self.calendar_client.render_month_from_cache(tz_name, self.view_year, self.view_month)
            self._redraw_from_state()
        elif hit.action == "toggle_temp_unit":
            cur_u = str(self.cfg.get("temp_unit", "C")).upper()
            new_u = "F" if cur_u == "C" else "C"
            self._update_config(lambda c: c.__setitem__("temp_unit", new_u), persist=True)
            if hasattr(self, "var_temp_unit"):
                self.var_temp_unit.set(new_u)
            self._redraw_from_state()
            if (
                self._detail_win is not None
                and self._detail_win.winfo_exists()
                and self._detail_key is not None
                and self._detail_key[0] == "weather"
                and self._last_weather is not None
            ):
                target_d = self._detail_key[1]
                fc_match = self._find_weather_day(self._last_weather, target_d)
                if fc_match is not None:
                    self._open_weather_detail_popup(fc_match)
        elif hit.action == "open_url" and isinstance(hit.payload, str):
            webbrowser.open(hit.payload)
        elif hit.action == "goto_today":
            today = self._active_now().date()
            self.view_year = today.year
            self.view_month = today.month
            self.selected_date = today
            self.selected_weather_date = None
            self._close_detail_popup()
            self._last_cal = self.calendar_client.render_month_from_cache(tz_name, self.view_year, self.view_month)
            self._redraw_from_state()

    def _cancel_sys_chart_timer(self) -> None:
        if self._sys_chart_after_id is not None:
            self._cancel_after(self._sys_chart_after_id)
            self._sys_chart_after_id = None

    def _cancel_sys_info_timer(self) -> None:
        if self._sys_info_after_id is not None:
            self._cancel_after(self._sys_info_after_id)
            self._sys_info_after_id = None

    def _close_aqi_detail_popup(self) -> None:
        aw = getattr(self, "_aqi_detail_win", None)
        self._aqi_detail_win = None
        if aw is not None:
            try:
                if aw.winfo_exists():
                    aw.destroy()
            except Exception:
                pass

    def _close_detail_popup(self) -> None:
        self._cancel_sys_chart_timer()
        self._cancel_sys_info_timer()
        self._close_aqi_detail_popup()
        self._sys_chart_expanded = False
        if self._detail_win is not None:
            try:
                if self._detail_win.winfo_exists():
                    self._detail_win.destroy()
            except Exception:
                pass
        self._detail_win = None
        self._detail_key = None

    def _create_popup_window(
        self,
        title: str,
        pop_w: int = 360,
        pop_h: int = 270,
        *,
        resizable: bool = True,
        min_w: int | None = None,
        min_h: int | None = None,
    ) -> tk.Toplevel:
        self._close_detail_popup()
        th = self._active_theme
        p = self._dialog_palette(style_override=th.style, theme_override="dark" if th.is_dark else "light")
        win = tk.Toplevel(self.root)
        win.withdraw()
        self._detail_win = win
        win.title(title)
        win.configure(bg=p.shell, highlightbackground=p.border, highlightthickness=1)
        win.resizable(bool(resizable), bool(resizable))
        win.minsize(
            int(min_w if min_w is not None else min(pop_w, 340)),
            int(min_h if min_h is not None else min(pop_h, 240)),
        )

        wx, wy = self.root.winfo_x(), self.root.winfo_y()
        ww, wh = self.root.winfo_width(), self.root.winfo_height()
        hwnd = self._window_hwnd(self.root)
        wa_l, wa_t, wa_r, wa_b = get_work_area_for_rect(wx, wy, max(1, ww), max(1, wh), hwnd=hwnd)
        px = wx + ww - pop_w
        py = wy + wh + 6
        if py + pop_h > wa_b - 6:
            py = wy - pop_h - 6
        px, py = clamp_rect_to_visible_work_area(px, py, pop_w, pop_h, hwnd=hwnd)
        win.geometry(f"{pop_w}x{pop_h}+{px}+{py}")
        _set_window_icon(win, _active_icon_path(self.cfg))
        apply_modern_ttk_style(win, p)
        if resizable:
            eff_min_w = int(min_w if min_w is not None else min(pop_w, 340))
            eff_min_h = int(min_h if min_h is not None else min(pop_h, 240))
            attach_popup_resize(win, min_w=eff_min_w, min_h=eff_min_h, border_bg=p.shell)
        win.bind("<Escape>", lambda _e: self._close_detail_popup())
        return win

    @staticmethod
    def _reveal_popup_window(win: tk.Toplevel) -> None:
        if not win.winfo_exists():
            return
        win.update_idletasks()
        win.deiconify()
        win.lift()

    def _open_day_detail_popup(self, target_date: date) -> None:
        th = self._active_theme
        p = self._dialog_palette(style_override=th.style, theme_override="dark" if th.is_dark else "light")
        lang = self._lang()
        is_en = lang == "en"
        wd = (EN_WEEKDAYS if is_en else VN_WEEKDAYS)[target_date.weekday()]
        title_pfx = "Events" if is_en else "Chi tiết lịch"
        win = self._create_popup_window(
            f"{title_pfx} — {wd} {target_date.strftime('%d/%m/%Y')}",
            460,
            520,
            resizable=True,
            min_w=400,
            min_h=360,
        )
        self._detail_key = ("cal", target_date)
        win._popup_style_key = (th.style, th.is_dark, lang)  # type: ignore[attr-defined]
        local_col = normalize_color_hex(self.cfg.get("local_calendar_color"), DEFAULT_CALENDAR_COLORS[0])

        shell = tk.Frame(win, bg=p.shell, padx=10, pady=10)
        shell.pack(fill="both", expand=True)
        card = tk.Frame(shell, bg=p.card, highlightbackground=p.border, highlightthickness=1)
        card.pack(fill="both", expand=True)

        header = tk.Frame(card, bg=p.card, padx=14, pady=10)
        header.pack(fill="x")
        title_col = tk.Frame(header, bg=p.card)
        title_col.pack(side="left", fill="x", expand=True)
        tk.Label(
            title_col,
            text=f"{wd}, {target_date.strftime('%d/%m/%Y')}",
            font=("Segoe UI", 12, "bold"),
            fg=p.accent,
            bg=p.card,
            anchor="w",
        ).pack(anchor="w")

        almanac = get_lunar_almanac(target_date)
        if almanac.supported:
            leap_badge = (" (Leap)" if is_en else " (Nhuận)") if almanac.is_leap else ""
            size_tag = f" ({almanac.month_size_code})" if almanac.month_size_code else ""
            if is_en:
                lunar_hdr = f"Lunar: {almanac.day} {almanac.month_name_vi}{size_tag}{leap_badge} · Year {almanac.can_chi_year}"
            else:
                lunar_hdr = f"{almanac.day} {almanac.month_name_vi}{size_tag}{leap_badge} · Năm {almanac.can_chi_year}"
            tk.Label(
                title_col,
                text=lunar_hdr,
                font=("Segoe UI", 9, "bold"),
                fg=p.ink,
                bg=p.card,
                anchor="w",
                wraplength=275,
                justify="left",
            ).pack(anchor="w", pady=(2, 0))
            hol = almanac.holiday_en if is_en else almanac.holiday_vi
            if hol:
                hol_badge = tk.Label(
                    title_col,
                    text=f"★ {hol}",
                    font=("Segoe UI", 8, "bold"),
                    fg=p.tonal_fg,
                    bg=p.tonal_bg,
                    padx=6,
                    pady=2,
                    anchor="w",
                )
                hol_badge.pack(anchor="w", pady=(3, 0))

        events = (self._last_cal.events_by_date.get(target_date, []) if self._last_cal else [])
        hdr_right = tk.Frame(header, bg=p.card)
        hdr_right.pack(side="right", anchor="n")
        hdr_btn_row = tk.Frame(hdr_right, bg=p.card)
        hdr_btn_row.pack(side="top", anchor="e")

        def _open_dot_colors(selected_tid: str = "__lunar__") -> None:
            cur_mode = str(self.cfg.get("dot_color_mode", "auto"))
            cur_lunar = str(self.cfg.get("lunar_dot_color", "") or "#FF2D20")
            cur_local = normalize_color_hex(self.cfg.get("local_calendar_color"), DEFAULT_CALENDAR_COLORS[0])
            opts: list[dict[str, str]] = [
                {
                    "id": "__lunar__",
                    "label": "Lunar (1st & 15th)" if is_en else "Chấm âm lịch (Mùng 1/Rằm)",
                    "color": normalize_color_hex(cur_lunar, "#FF2D20"),
                },
                {
                    "id": LOCAL_CALENDAR_ID,
                    "label": "Personal Reminders" if is_en else "Nhắc riêng",
                    "color": cur_local,
                },
            ]
            for c_item in normalize_calendar_configs(self.cfg.get("calendars", []), local_color=cur_local):
                cid = str(c_item.get("id") or "")
                cname = str(c_item.get("name") or cid)
                ccol = normalize_color_hex(c_item.get("color"), DEFAULT_CALENDAR_COLORS[0])
                opts.append({"id": cid, "label": cname, "color": ccol})

            def _apply_dot_color(tid: str, hex_col: str, chosen_mode: str) -> None:
                norm_c = normalize_color_hex(hex_col, "#FF2D20")
                eff_m = "custom" if chosen_mode == "custom" else "auto"

                def _mutate(cfg_d: dict) -> None:
                    cfg_d["dot_color_mode"] = eff_m
                    if tid == "__lunar__":
                        cfg_d["lunar_dot_color"] = norm_c if eff_m == "custom" else ""
                    elif tid == LOCAL_CALENDAR_ID:
                        cfg_d["local_calendar_color"] = norm_c
                    else:
                        cals = list(cfg_d.get("calendars", []))
                        for ci in cals:
                            if str(ci.get("id") or "") == tid:
                                ci["color"] = norm_c
                                break
                        cfg_d["calendars"] = cals

                self._update_config(_mutate, persist=True)
                if tid == LOCAL_CALENDAR_ID:
                    self._reload_local_calendar_now()
                elif tid != "__lunar__" and self._last_cal is not None:
                    for ev_list in (self._last_cal.events_by_date or {}).values():
                        for ev_obj in ev_list:
                            if str(getattr(ev_obj, "source_id", "") or "") == tid:
                                ev_obj.source_color = norm_c
                    for ev_obj in list(self._last_cal.events_today or []) + list(self._last_cal.upcoming_events or []):
                        if str(getattr(ev_obj, "source_id", "") or "") == tid:
                            ev_obj.source_color = norm_c
                self._redraw_from_state()
                if win.winfo_exists():
                    self._open_day_detail_popup(target_date)

            def _reset_dot_auto(_tid: str) -> None:
                self._update_config(
                    lambda cfg_d: (
                        cfg_d.__setitem__("dot_color_mode", "auto"),
                        cfg_d.__setitem__("lunar_dot_color", ""),
                    ),
                    persist=True,
                )
                self._redraw_from_state()
                if win.winfo_exists():
                    self._open_day_detail_popup(target_date)

            now_ref = self._active_now()
            light_th = resolve_theme("light", now=now_ref, style=th.style)
            dark_th = resolve_theme("dark", now=now_ref, style=th.style)
            preview_bgs = (light_th.paper, dark_th.paper, th.today_bg)

            picker_win = open_dot_color_picker(
                win,
                palette=p,
                initial_hex=cur_lunar,
                mode=cur_mode,
                target_options=opts,
                selected_target_id=selected_tid,
                lang=lang,
                preview_bgs=preview_bgs,
                on_apply=_apply_dot_color,
                on_reset_auto=_reset_dot_auto,
            )
            win._dot_picker_win = picker_win  # type: ignore[attr-defined]

        btn_dot_colors = make_pill_button(
            hdr_btn_row,
            "Dot colors" if is_en else "Màu chấm",
            lambda: _open_dot_colors("__lunar__"),
            bg=p.tonal_bg,
            fg=p.tonal_fg,
            hover_bg=p.tonal_hover,
            parent_bg=p.card,
            pad_x=9,
            height=26,
            radius=8,
            font=("Segoe UI", 8, "bold"),
        )
        btn_dot_colors.pack(side="left", padx=(0, 6))
        win._open_dot_colors_fn = _open_dot_colors  # type: ignore[attr-defined]
        win._dot_colors_btn = btn_dot_colors  # type: ignore[attr-defined]

        make_pill_button(
            hdr_btn_row,
            "+ Add reminder" if is_en else "+ Thêm nhắc",
            lambda d=target_date: self._open_event_editor(default_date=d),
            bg=p.accent,
            fg=p.accent_fg,
            hover_bg=p.accent_hover,
            parent_bg=p.card,
            pad_x=11,
            height=26,
            radius=8,
            font=("Segoe UI", 8, "bold"),
        ).pack(side="left")
        ev_cnt_txt = f"{len(events)} event(s)" if is_en else f"{len(events)} sự kiện"
        tk.Label(
            hdr_right,
            text=ev_cnt_txt,
            font=("Segoe UI", 8),
            fg=p.muted,
            bg=p.card,
        ).pack(side="top", anchor="e", pady=(3, 0))

        tk.Frame(card, bg=p.divider, height=1).pack(fill="x", padx=14)

        # Scrollable container for Lunar Almanac card + Events so nothing clips at 125% DPI
        scroll_wrap = tk.Frame(card, bg=p.card)
        scroll_wrap.pack(fill="both", expand=True)
        sc_canvas = tk.Canvas(scroll_wrap, bg=p.card, highlightthickness=0, bd=0)
        sc_bar = ttk.Scrollbar(scroll_wrap, orient="vertical", command=sc_canvas.yview)
        sc_canvas.configure(yscrollcommand=sc_bar.set)
        sc_canvas.pack(side="left", fill="both", expand=True)
        sc_inner = tk.Frame(sc_canvas, bg=p.card, padx=14, pady=10)
        sc_win_id = sc_canvas.create_window((0, 0), window=sc_inner, anchor="nw")

        def _sync_day_scroll(_e=None) -> None:
            try:
                if not sc_canvas.winfo_exists():
                    return
                sc_canvas.configure(scrollregion=sc_canvas.bbox("all"))
                need_sb = sc_inner.winfo_reqheight() > max(1, sc_canvas.winfo_height())
                if need_sb:
                    if not sc_bar.winfo_manager():
                        sc_bar.pack(side="right", fill="y")
                else:
                    if sc_bar.winfo_manager():
                        sc_bar.pack_forget()
            except Exception:
                pass

        wrap_specs: list[tuple[tk.Label, tk.Misc, Any]] = []

        def _register_wrap(lbl: tk.Label, host: tk.Misc, sub_fn) -> None:
            wrap_specs.append((lbl, host, sub_fn))

            def _apply_one(_e=None) -> None:
                try:
                    if lbl.winfo_exists() and host.winfo_exists():
                        hw = int(host.winfo_width())
                        if hw <= 10:
                            return
                        avail = max(120, hw - int(sub_fn()) - 4)
                        cur_wl = int(lbl.cget("wraplength") or 0)
                        if abs(cur_wl - avail) >= 2:
                            lbl.configure(wraplength=avail)
                except Exception:
                    pass

            host.bind("<Configure>", _apply_one, add="+")

        def _on_sc_configure(e: tk.Event) -> None:
            cw = max(280, int(e.width))
            sc_canvas.itemconfigure(sc_win_id, width=cw)
            _sync_day_scroll()

        sc_inner.bind("<Configure>", _sync_day_scroll)
        sc_canvas.bind("<Configure>", _on_sc_configure)

        def _on_day_mousewheel(e: tk.Event) -> None:
            try:
                if sc_inner.winfo_reqheight() > sc_canvas.winfo_height():
                    sc_canvas.yview_scroll(mousewheel_units(getattr(e, "delta", 0)), "units")
            except Exception:
                pass

        sc_canvas.bind("<Enter>", lambda _e: sc_canvas.bind_all("<MouseWheel>", _on_day_mousewheel))
        sc_canvas.bind("<Leave>", lambda _e: sc_canvas.unbind_all("<MouseWheel>"))

        if almanac.supported:
            alm_card = tk.Frame(
                sc_inner,
                bg=p.field,
                highlightbackground=p.border,
                highlightthickness=1,
                padx=11,
                pady=9,
            )
            alm_card.pack(fill="x", pady=(0, 10))
            win._almanac_frame = alm_card  # type: ignore[attr-defined]

            is_hoang = "hoàng" in (almanac.day_zodiac_status or "").lower()
            if is_hoang:
                zod_fg = "#34D399" if p.is_dark else "#0F766E"
            else:
                zod_fg = "#FBBF24" if p.is_dark else "#9A3412"

            # Row 1: Four Pillars Can Chi + Zodiac status badge
            top_alm = tk.Frame(alm_card, bg=p.field)
            top_alm.pack(fill="x", pady=(0, 4))
            pillars_txt = (
                f"Month {almanac.can_chi_month} · Day {almanac.can_chi_day} · Hour {almanac.can_chi_hour_ty}"
                if is_en
                else f"Tháng {almanac.can_chi_month} · Ngày {almanac.can_chi_day} · Giờ {almanac.can_chi_hour_ty}"
            )
            lbl_pil = tk.Label(
                top_alm,
                text=pillars_txt,
                font=("Segoe UI", 9, "bold"),
                fg=p.ink,
                bg=p.field,
                anchor="w",
                justify="left",
                wraplength=390,
            )
            lbl_pil.pack(anchor="w")
            _register_wrap(lbl_pil, top_alm, lambda: 4)

            zod_txt = (
                f"Ngày {almanac.day_zodiac_status} ({almanac.day_zodiac_deity})"
                if almanac.day_zodiac_deity
                else f"Ngày {almanac.day_zodiac_status}"
            )
            tk.Label(
                top_alm,
                text=zod_txt,
                font=("Segoe UI", 9, "bold"),
                fg=zod_fg,
                bg=p.field,
                anchor="w",
            ).pack(anchor="w", pady=(2, 0))

            tk.Frame(alm_card, bg=p.divider, height=1).pack(fill="x", pady=5)

            def _alm_row(label_txt: str, val_txt: str, val_fg: str | None = None) -> None:
                rf = tk.Frame(alm_card, bg=p.field)
                rf.pack(fill="x", pady=(0, 3))
                kl = tk.Label(
                    rf,
                    text=label_txt,
                    font=("Segoe UI", 8, "bold"),
                    fg=p.muted,
                    bg=p.field,
                    anchor="nw",
                    width=16,
                )
                kl.pack(side="left", anchor="n", padx=(0, 8))
                vl = tk.Label(
                    rf,
                    text=val_txt,
                    font=("Segoe UI", 8),
                    fg=val_fg or p.ink,
                    bg=p.field,
                    anchor="w",
                    justify="left",
                    wraplength=260,
                )
                vl.pack(side="left", fill="x", expand=True)
                _register_wrap(vl, rf, lambda k=kl: int(k.winfo_reqwidth()) + 12)

            _alm_row(
                "Element:" if is_en else "Hành / Nạp âm:",
                f"Hành: {almanac.hanh_vi} ({almanac.nap_am_vi})",
            )
            sao_disp = f"{almanac.sao_name} ({almanac.sao_type})" if almanac.sao_type else almanac.sao_name
            _alm_row(
                "Trực / Star:" if is_en else "Trực · Sao 28 Tú:",
                f"Trực: {almanac.truc_name} · Sao: {sao_disp}",
            )
            hrs_txt = " · ".join(almanac.auspicious_hours) if almanac.auspicious_hours else "—"
            _alm_row(
                "Good hours:" if is_en else "Giờ Hoàng Đạo:",
                hrs_txt,
                val_fg=p.accent,
            )
            _alm_row(
                "Directions:" if is_en else "Xuất hành:",
                f"Hỷ Thần: {almanac.huong_xuat_hanh_hy} · Tài Thần: {almanac.huong_xuat_hanh_tai}",
            )
            _alm_row(
                "Clashing ages:" if is_en else "Tuổi xung:",
                almanac.tuoi_xung_vi,
            )
            if almanac.solar_term_current is not None:
                _alm_row(
                    "Solar term:" if is_en else "Tiết khí:",
                    almanac.solar_term_current.formatted_vi,
                )
            if almanac.solar_terms_in_month:
                terms_lines = "\n".join(t.formatted_vi for t in almanac.solar_terms_in_month)
                _alm_row(
                    f"Terms {target_date.month}/{target_date.year}:" if is_en else f"Giao tiết T{target_date.month}/{target_date.year}:",
                    terms_lines,
                )

        # Events section
        ev_hdr_lbl = "Events" if is_en else "Sự kiện trong ngày"
        tk.Label(
            sc_inner,
            text=ev_hdr_lbl,
            font=("Segoe UI", 9, "bold"),
            fg=p.accent,
            bg=p.card,
            anchor="w",
        ).pack(anchor="w", pady=(0, 4))

        if not events:
            tk.Label(
                sc_inner,
                text="No events on this day." if is_en else "Không có sự kiện nào trong ngày này.",
                font=("Segoe UI", 9),
                fg=p.muted,
                bg=p.card,
                anchor="w",
            ).pack(anchor="w", pady=(2, 4))
        else:
            for idx, ev in enumerate(events):
                if idx > 0:
                    tk.Frame(sc_inner, bg=p.divider, height=1).pack(fill="x", pady=6)
                is_local = (ev.source_kind == "local" or ev.source_id == LOCAL_CALENDAR_ID)
                dot_hex = normalize_color_hex(
                    getattr(ev, "source_color", "") or (local_col if is_local else ""),
                    local_col if is_local else DEFAULT_CALENDAR_COLORS[idx % len(DEFAULT_CALENDAR_COLORS)],
                )
                ev_row = tk.Frame(sc_inner, bg=p.card)
                ev_row.pack(fill="x", pady=(1, 1))
                dot_cv = tk.Canvas(ev_row, width=10, height=10, bg=p.card, highlightthickness=0, bd=0, cursor="hand2")
                dot_cv.create_oval(1, 1, 9, 9, fill=dot_hex, outline="")
                ev_tid = LOCAL_CALENDAR_ID if is_local else str(getattr(ev, "source_id", "") or "__lunar__")
                dot_cv.bind("<Button-1>", lambda _e, tid=ev_tid: _open_dot_colors(tid))
                dot_cv.pack(side="left", anchor="n", padx=(0, 6), pady=5)

                ev_col = tk.Frame(ev_row, bg=p.card)
                ev_col.pack(side="left", fill="x", expand=True)
                cal_tag = f"[{ev.calendar_name}] " if ev.calendar_name else ""
                hdr_ev_txt = f"{format_event_time(ev, lang, with_range=True)}  {cal_tag}{ev.title}"
                ev_title_lbl = tk.Label(
                    ev_col,
                    text=hdr_ev_txt,
                    font=("Segoe UI", 9, "bold"),
                    fg=p.ink,
                    bg=p.card,
                    anchor="w",
                    justify="left",
                    wraplength=370,
                )
                ev_title_lbl.pack(anchor="w")
                _register_wrap(ev_title_lbl, ev_col, lambda: 4)

                links = extract_meeting_links(ev, include_maps_for_address=True, lang=lang)
                if links:
                    for row_i in range(0, len(links), 3):
                        btn_bar = tk.Frame(ev_col, bg=p.card, pady=3)
                        btn_bar.pack(anchor="w")
                        for lbl, url in links[row_i:row_i + 3]:
                            make_pill_button(
                                btn_bar,
                                lbl,
                                lambda u=url: webbrowser.open(u),
                                bg=p.tonal_bg,
                                fg=p.tonal_fg,
                                hover_bg=p.tonal_hover,
                                parent_bg=p.card,
                                pad_x=10,
                                height=24,
                                radius=7,
                                font=("Segoe UI", 8, "bold"),
                            ).pack(side="left", padx=(0, 6))
                if ev.location:
                    loc_lbl = "Location:" if is_en else "Địa điểm:"
                    ll = tk.Label(
                        ev_col,
                        text=f"{loc_lbl} {ev.location}",
                        font=("Segoe UI", 8),
                        fg=p.muted,
                        bg=p.card,
                        anchor="w",
                        justify="left",
                        wraplength=370,
                    )
                    ll.pack(anchor="w")
                    _register_wrap(ll, ev_col, lambda: 4)
                clean_desc = clean_event_description(ev.description)
                if clean_desc:
                    dl = tk.Label(
                        ev_col,
                        text=clean_desc,
                        font=("Segoe UI", 8),
                        fg=p.muted,
                        bg=p.card,
                        anchor="w",
                        justify="left",
                        wraplength=370,
                    )
                    dl.pack(anchor="w", pady=(1, 0))
                    _register_wrap(dl, ev_col, lambda: 4)

        def _cleanup_day_popup(e: tk.Event) -> None:
            if e.widget is not win:
                return
            try:
                sc_canvas.unbind_all("<MouseWheel>")
            except Exception:
                pass
            wrap_specs.clear()
            for attr in ("_dot_picker_win", "_open_dot_colors_fn", "_dot_colors_btn", "_almanac_frame"):
                if hasattr(win, attr):
                    setattr(win, attr, None)

        win.bind("<Destroy>", _cleanup_day_popup, add="+")
        win.update_idletasks()
        hwnd = self._window_hwnd(self.root)
        pw = max(510, min(590, win.winfo_reqwidth() + 16))
        want_h = header.winfo_reqheight() + sc_inner.winfo_reqheight() + 46
        ph = max(460, min(680, want_h))
        px, py = clamp_rect_to_visible_work_area(win.winfo_x(), win.winfo_y(), pw, ph, hwnd=hwnd)
        win.geometry(f"{pw}x{ph}+{px}+{py}")
        self._reveal_popup_window(win)

    def _open_aqi_detail_popup(
        self,
        parent_win: tk.Misc | None,
        w_ref: WeatherData | None,
        adv: dict[str, Any],
        acc_info: dict[str, Any],
        day_fc: DayForecast | None,
        lang: str,
        *,
        us_aqi: int | None = None,
    ) -> tk.Toplevel:
        """Open single-instance AQI & Pollutant Details dialog with 6-level scale and 6-pollutant table."""
        self._close_aqi_detail_popup()
        th = self._active_theme
        p = self._dialog_palette(style_override=th.style, theme_override="dark" if th.is_dark else "light")
        is_en = (lang or "vi").strip().lower().startswith("en")
        st = "sans" if th.style in ("esl", "sans") else th.style
        hdr_font_fam = "Palatino Linotype" if st in ("serif", "botanical") else "Segoe UI"

        owner = parent_win if (parent_win is not None and parent_win.winfo_exists()) else self.root
        win = tk.Toplevel(owner)
        win.withdraw()
        self._aqi_detail_win = win
        win.title("AQI & Pollutant Details" if is_en else "Chi tiết AQI & Chất ô nhiễm")
        win.configure(bg=p.shell, highlightbackground=p.border, highlightthickness=1)
        win.resizable(True, True)
        win.minsize(420, 280)
        attach_popup_resize(win, min_w=420, min_h=280, border_bg=p.shell)
        _set_window_icon(win, _active_icon_path(self.cfg))
        win.bind("<Escape>", lambda _e: self._close_aqi_detail_popup())
        win.protocol("WM_DELETE_WINDOW", self._close_aqi_detail_popup)

        def _tier_palette(aqi_val: float | None) -> tuple[str, str, str]:
            if aqi_val is None:
                return (p.field, p.border, p.muted)
            v = float(aqi_val)
            if v >= 301.0:
                return ("#7E0023", "#A42646", "#FFFFFF")
            if v >= 201.0:
                return ("#8F3F97", "#B166BA", "#FFFFFF")
            if v >= 151.0:
                return ("#D9382C", "#E5534B", "#FFFFFF")
            if v >= 101.0:
                return ("#E87A14", "#F2994A", "#FFFFFF")
            if v >= 51.0:
                return ("#EAB308", "#D4A004", "#1F1B08")
            return ("#2E9E53", "#3EB866", "#FFFFFF")

        shell = tk.Frame(win, bg=p.shell, padx=10, pady=10)
        shell.pack(fill="both", expand=True)
        card = tk.Frame(shell, bg=p.card, highlightbackground=p.border, highlightthickness=1)
        card.pack(fill="both", expand=True)
        outer = tk.Frame(card, bg=p.card, padx=14, pady=12)
        outer.pack(fill="both", expand=True)

        # Header row
        hdr = tk.Frame(outer, bg=p.card)
        hdr.pack(fill="x", pady=(0, 8))
        tk.Label(
            hdr,
            text="AQI & Pollutant Details" if is_en else "Chi tiết AQI & Chất ô nhiễm",
            font=(hdr_font_fam, 11, "bold"),
            fg=p.accent,
            bg=p.card,
            anchor="w",
        ).pack(side="left", fill="x", expand=True)
        if day_fc is not None:
            wd_s = day_abbr_for_lang(day_fc.date_obj, day_fc.weekday, lang)
            tk.Label(
                hdr,
                text=f"{wd_s} {day_fc.date_obj.strftime('%d/%m')}",
                font=("Segoe UI", 9),
                fg=p.muted,
                bg=p.card,
            ).pack(side="right")

        tk.Frame(outer, bg=p.divider, height=1).pack(fill="x", pady=(0, 8))

        # Hero AQI + tier badge + factual source attribution
        t_bg, t_bd, t_fg = _tier_palette(us_aqi)
        hero = tk.Frame(outer, bg=p.card)
        hero.pack(fill="x", pady=(0, 8))
        aqi_disp = f"{int(round(us_aqi))}" if us_aqi is not None else "--"
        tk.Label(
            hero,
            text=f"{aqi_disp} AQI",
            font=(hdr_font_fam, 18, "bold"),
            fg=p.ink,
            bg=p.card,
        ).pack(side="left")
        tier_txt = us_aqi_level_label(us_aqi, lang) if us_aqi is not None else ("No data" if is_en else "Thiếu dữ liệu")
        badge = tk.Label(
            hero,
            text=f"  {tier_txt}  ",
            font=("Segoe UI", 9, "bold"),
            bg=t_bg,
            fg=t_fg,
            highlightbackground=t_bd,
            highlightthickness=1,
            pady=2,
        )
        badge.pack(side="left", padx=(10, 0))

        cap_line = str((acc_info or {}).get("caption_line") or "")
        if cap_line:
            tk.Label(
                outer,
                text=cap_line,
                font=("Segoe UI", 8),
                fg=p.muted,
                bg=p.card,
                anchor="w",
                justify="left",
                wraplength=420,
            ).pack(fill="x", pady=(0, 8))

        # 6-level US AQI color scale
        tk.Label(
            outer,
            text="US AQI Scale (EPA)" if is_en else "Thang đo US AQI (EPA)",
            font=("Segoe UI", 8, "bold"),
            fg=p.muted,
            bg=p.card,
            anchor="w",
        ).pack(fill="x", pady=(0, 4))

        scale_row = tk.Frame(outer, bg=p.card)
        scale_row.pack(fill="x", pady=(0, 10))
        levels = (
            (0, 50, "#2E9E53", "#FFFFFF", "Good" if is_en else "Tốt"),
            (51, 100, "#EAB308", "#1F1B08", "Mod." if is_en else "TB"),
            (101, 150, "#E87A14", "#FFFFFF", "Sens." if is_en else "Kém"),
            (151, 200, "#D9382C", "#FFFFFF", "Unhel." if is_en else "Có hại"),
            (201, 300, "#8F3F97", "#FFFFFF", "V.Unh." if is_en else "Rất hại"),
            (301, 999, "#7E0023", "#FFFFFF", "Haz." if is_en else "Nguy hại"),
        )
        for ci, (lo_v, hi_v, col_bg, col_fg, lbl_s) in enumerate(levels):
            scale_row.columnconfigure(ci, weight=1, uniform="aqiscale")
            is_active = us_aqi is not None and lo_v <= float(us_aqi) <= hi_v
            rng_txt = "301+" if hi_v >= 999 else f"{lo_v}–{hi_v}"
            bd_col = p.ink if is_active else p.card
            cell = tk.Frame(
                scale_row,
                bg=col_bg,
                highlightbackground=bd_col,
                highlightthickness=2 if is_active else 1,
                padx=3,
                pady=4,
            )
            cell.grid(row=0, column=ci, sticky="ew", padx=1)
            tk.Label(
                cell,
                text=rng_txt,
                font=("Segoe UI", 7, "bold"),
                bg=col_bg,
                fg=col_fg,
            ).pack()
            tk.Label(
                cell,
                text=("▸ " + lbl_s) if is_active else lbl_s,
                font=("Segoe UI", 7, "bold" if is_active else "normal"),
                bg=col_bg,
                fg=col_fg,
            ).pack()

        # Separation notice when WAQI station AQI and CAMS pollutants are mixed
        sources_mixed = bool(adv.get("sources_mixed", False))
        if sources_mixed:
            sep_bg = "#382C18" if p.is_dark else "#FFF6E5"
            sep_bd = "#E6A23C" if p.is_dark else "#D98A26"
            sep_fg = "#FFE6B3" if p.is_dark else "#8C520B"
            sep_box = tk.Frame(outer, bg=sep_bg, highlightbackground=sep_bd, highlightthickness=1, padx=8, pady=6)
            sep_box.pack(fill="x", pady=(0, 8))
            sep_txt = (
                "Note: Headline AQI is from the WAQI station. Pollutant rows below come from the Open-Meteo CAMS model and are NOT attributed as culprits of the WAQI station AQI."
                if is_en
                else "Lưu ý: Chỉ số AQI phía trên lấy từ trạm đo WAQI. Bảng các chất ô nhiễm bên dưới là dữ liệu mô hình Open-Meteo CAMS, KHÔNG dùng để quy kết tác nhân của trạm WAQI."
            )
            tk.Label(
                sep_box,
                text=sep_txt,
                font=("Segoe UI", 8, "bold"),
                fg=sep_fg,
                bg=sep_bg,
                anchor="w",
                justify="left",
                wraplength=404,
            ).pack(fill="x")

        # Full 6-pollutant table
        tbl_hdr = tk.Label(
            outer,
            text=(
                ("Pollutant breakdown (CAMS model)" if sources_mixed else "All 6 pollutants & Top 3 contributors")
                if is_en
                else ("Bảng 6 chất ô nhiễm (mô hình CAMS)" if sources_mixed else "Bảng 6 chất ô nhiễm & Top 3 tác nhân")
            ),
            font=("Segoe UI", 9, "bold"),
            fg=p.ink,
            bg=p.card,
            anchor="w",
        )
        tbl_hdr.pack(fill="x", pady=(0, 4))

        tbl = tk.Frame(outer, bg=p.field, highlightbackground=p.border, highlightthickness=1)
        tbl.pack(fill="x", pady=(0, 10))
        tbl.columnconfigure(0, weight=0, minsize=62)
        tbl.columnconfigure(1, weight=1, minsize=150)
        tbl.columnconfigure(2, weight=0, minsize=98)
        tbl.columnconfigure(3, weight=0, minsize=72)

        headers = (
            ("Rank" if is_en else "Hạng"),
            ("Pollutant" if is_en else "Chất ô nhiễm"),
            ("Conc." if is_en else "Nồng độ"),
            ("Sub-AQI"),
        )
        for ci, htxt in enumerate(headers):
            anc = "e" if ci >= 2 else ("center" if ci == 0 else "w")
            tk.Label(
                tbl,
                text=htxt,
                font=("Segoe UI", 8, "bold"),
                fg=p.muted,
                bg=p.field,
                anchor=anc,
                padx=8,
                pady=5,
            ).grid(row=0, column=ci, sticky="ew")

        tk.Frame(tbl, bg=p.divider, height=1).grid(row=1, column=0, columnspan=4, sticky="ew")

        all_p = list(adv.get("all_pollutants") or [])
        for r_idx, row_item in enumerate(all_p, start=2):
            row_bg = p.card if (r_idx % 2 == 0) else p.field
            is_top3 = bool(row_item.get("is_top3", False)) and not sources_mixed
            rank_v = row_item.get("rank")
            src_tag = str(row_item.get("source") or "").upper()
            if is_top3 and rank_v is not None:
                badge_txt = f"Top {rank_v}"
                b_bg = p.accent if rank_v == 1 else p.tonal_bg
                b_fg = p.accent_fg if rank_v == 1 else p.tonal_fg
                tag_cell = tk.Frame(tbl, bg=row_bg, padx=6, pady=4)
                tag_cell.grid(row=r_idx, column=0, sticky="nsew")
                tk.Label(tag_cell, text=badge_txt, font=("Segoe UI", 7, "bold"), bg=b_bg, fg=b_fg, padx=6, pady=1).pack()
            elif sources_mixed and src_tag:
                tag_cell = tk.Frame(tbl, bg=row_bg, padx=6, pady=4)
                tag_cell.grid(row=r_idx, column=0, sticky="nsew")
                tk.Label(tag_cell, text=src_tag, font=("Segoe UI", 7, "bold"), bg=p.tonal_bg, fg=p.tonal_fg, padx=5, pady=1).pack()
            else:
                tk.Label(tbl, text="—", font=("Segoe UI", 8), fg=p.subtle, bg=row_bg, anchor="center", padx=6, pady=5).grid(
                    row=r_idx, column=0, sticky="nsew"
                )

            p_name = str(row_item.get("full_name") or row_item.get("short_name") or "")
            if sources_mixed and src_tag:
                p_name = f"{p_name} ({src_tag})"
            tk.Label(
                tbl,
                text=p_name,
                font=("Segoe UI", 8, "bold" if is_top3 else "normal"),
                fg=p.ink,
                bg=row_bg,
                anchor="w",
                padx=8,
                pady=5,
            ).grid(row=r_idx, column=1, sticky="nsew")

            conc_s = str(row_item.get("conc_str") or "--")
            tk.Label(
                tbl,
                text=conc_s,
                font=("Consolas", 8, "bold" if is_top3 else "normal"),
                fg=p.ink if conc_s != "--" else p.subtle,
                bg=row_bg,
                anchor="e",
                padx=8,
                pady=5,
            ).grid(row=r_idx, column=2, sticky="nsew")

            sub_v = row_item.get("sub_aqi")
            sub_s = str(int(sub_v)) if sub_v is not None else "--"
            tk.Label(
                tbl,
                text=sub_s,
                font=("Consolas", 8, "bold" if is_top3 else "normal"),
                fg=p.accent if (is_top3 and sub_s != "--") else (p.ink if sub_s != "--" else p.subtle),
                bg=row_bg,
                anchor="e",
                padx=8,
                pady=5,
            ).grid(row=r_idx, column=3, sticky="nsew")

        # Tailored health advice
        if us_aqi is None:
            advice_txt = (
                "Air quality data is unavailable for this day/hour (Open-Meteo CAMS forecast covers up to 4–5 days ahead)."
                if is_en
                else "Chưa có dữ liệu chất lượng không khí cho thời điểm này (Open-Meteo CAMS dự báo tối đa 4–5 ngày tới)."
            )
        elif us_aqi >= 301:
            advice_txt = (
                "Hazardous: Avoid all outdoor activity, keep windows closed, and run an air purifier indoors."
                if is_en
                else "Nguy hại: Tránh hoàn toàn hoạt động ngoài trời, đóng kín cửa sổ và bật máy lọc không khí."
            )
        elif us_aqi >= 201:
            advice_txt = (
                "Very unhealthy: Everyone should minimize outdoor exposure; wear an N95/KF94 mask if going out."
                if is_en
                else "Rất có hại: Mọi người nên hạn chế tối đa ra ngoài; đeo khẩu trang lọc bụi mịn N95/KF94 nếu cần di chuyển."
            )
        elif us_aqi >= 151:
            advice_txt = (
                "Unhealthy: Reduce prolonged or heavy outdoor exertion; sensitive groups should stay indoors and wear masks outdoors."
                if is_en
                else "Có hại: Giảm vận động mạnh ngoài trời; nhóm nhạy cảm nên ở trong nhà và đeo khẩu trang khi ra ngoài."
            )
        elif us_aqi >= 101:
            advice_txt = (
                "Unhealthy for sensitive groups: Children, older adults, and people with asthma should limit prolonged outdoor activity."
                if is_en
                else "Kém (nhóm nhạy cảm): Trẻ nhỏ, người cao tuổi và người bị hen suyễn nên hạn chế ở ngoài trời lâu."
            )
        elif us_aqi >= 51:
            advice_txt = (
                "Moderate: Air quality is acceptable; unusually sensitive individuals may limit strenuous outdoor exertion."
                if is_en
                else "Trung bình: Chất lượng không khí chấp nhận được; người quá nhạy cảm nên hạn chế gắng sức ngoài trời."
            )
        else:
            advice_txt = (
                "Good: Air quality is clean and safe for all outdoor activities."
                if is_en
                else "Tốt: Không khí sạch, an toàn cho mọi hoạt động ngoài trời."
            )

        adv_box = tk.Frame(outer, bg=p.field, highlightbackground=p.border, highlightthickness=1, padx=10, pady=7)
        adv_box.pack(fill="x", pady=(0, 10))
        tk.Label(
            adv_box,
            text=advice_txt,
            font=("Segoe UI", 8),
            fg=p.ink,
            bg=p.field,
            anchor="w",
            justify="left",
            wraplength=400,
        ).pack(fill="x")

        # Footer Close button
        foot = tk.Frame(outer, bg=p.card)
        foot.pack(fill="x")
        make_pill_button(
            foot,
            "Close" if is_en else "Đóng",
            self._close_aqi_detail_popup,
            bg=p.tonal_bg,
            fg=p.tonal_fg,
            hover_bg=p.tonal_hover,
            parent_bg=p.card,
            pad_x=16,
            height=26,
            radius=8,
            font=("Segoe UI", 9, "bold"),
        ).pack(side="right")

        win._aqi_state = {  # type: ignore[attr-defined]
            "us_aqi": us_aqi,
            "sources_mixed": sources_mixed,
            "all_pollutants": all_p,
            "advice": advice_txt,
            "caption_line": cap_line,
        }

        win.update_idletasks()
        hwnd = self._window_hwnd(self.root)
        pw = max(448, win.winfo_reqwidth() + 2)
        ph = max(280, win.winfo_reqheight() + 2)
        try:
            px_base = owner.winfo_rootx() + 14
            py_base = owner.winfo_rooty() + 28
        except Exception:
            px_base, py_base = self.root.winfo_x() + 20, self.root.winfo_y() + 20
        px, py = clamp_rect_to_visible_work_area(px_base, py_base, pw, ph, hwnd=hwnd)
        win.geometry(f"{pw}x{ph}+{px}+{py}")
        self._reveal_popup_window(win)
        return win

    def _open_weather_detail_popup(self, fc: DayForecast, initial_metric: str | None = None) -> None:
        self._close_detail_popup()
        th = self._active_theme
        p = self._dialog_palette(style_override=th.style, theme_override="dark" if th.is_dark else "light")
        st = "sans" if th.style in ("esl", "sans") else th.style
        lang = self._lang()
        is_en = lang == "en"
        unit = "F" if str(self.cfg.get("temp_unit", "C")).strip().upper() == "F" else "C"
        city = format_city_name(self._last_weather.city if self._last_weather else "", lang)
        wd_disp = day_abbr_for_lang(fc.date_obj, fc.weekday, lang)
        w_title_pfx = "Weather" if is_en else "Thời tiết"

        style_radii = {
            "pixel": (12, 10, 12),
            "xiaomi": (10, 9, 10),
            "aqua": (8, 7, 9),
            "botanical": (7, 6, 7),
            "serif": (5, 4, 5),
            "sans": (3, 2, 3),
        }
        pill_r, day_r, seg_r = style_radii.get(st, (8, 7, 8))
        hdr_font_fam = "Palatino Linotype" if st in ("serif", "botanical") else "Segoe UI"

        win = tk.Toplevel(self.root)
        win.withdraw()
        self._detail_win = win
        self._detail_key = ("weather", fc.date_obj)
        win.title(f"{w_title_pfx} {city} — {wd_disp} {fc.date_obj.strftime('%d/%m/%Y')}")
        win.configure(bg=p.shell, highlightbackground=p.border, highlightthickness=1)
        win.resizable(True, True)
        win.minsize(460, 560)
        attach_popup_resize(win, min_w=460, min_h=560, border_bg=p.shell)
        _set_window_icon(win, _active_icon_path(self.cfg))
        win.bind("<Escape>", lambda _e: self._close_detail_popup())
        win._is_dragging = False  # type: ignore[attr-defined]
        win._popup_style_key = (th.style, th.is_dark, lang)  # type: ignore[attr-defined]

        def _now_hour_for(day_fc: DayForecast) -> float | None:
            now_dt = self._active_now()
            if day_fc.date_obj != now_dt.date():
                return None
            return now_dt.hour + now_dt.minute / 60.0

        def _default_hour_for(day_fc: DayForecast) -> float:
            nh = _now_hour_for(day_fc)
            return nh if nh is not None else 12.0

        valid_metrics = ("temp", "aqi", "uv", "wind", "rain", "humidity", "visibility", "pressure")
        default_subs = {
            "temp": "actual",
            "aqi": "us_aqi",
            "uv": "uv",
            "wind": "speed",
            "rain": "mm",
            "humidity": "rh",
            "visibility": "km",
            "pressure": "hpa",
        }
        prev_prefs = getattr(self, "_weather_popup_prefs", None) or {}
        saved_subs = dict(default_subs)
        saved_subs.update(dict(prev_prefs.get("sub_by_metric") or {}))
        init_m = str(prev_prefs.get("metric") or "temp")
        if initial_metric is not None:
            im_norm = str(initial_metric).strip().lower()
            if im_norm in ("aqi", "us_aqi"):
                init_m = "aqi"
                saved_subs["aqi"] = "us_aqi"
            elif im_norm == "pm25":
                init_m = "aqi"
                saved_subs["aqi"] = "pm25"
            elif im_norm == "uv":
                init_m = "uv"
                saved_subs["uv"] = "uv"
            elif im_norm in valid_metrics:
                init_m = im_norm
        state: dict[str, Any] = {
            "fc": fc,
            "metric": init_m,
            "sub_by_metric": saved_subs,
            "hour_f": _default_hour_for(fc),
            "metrics_obj": None,
            "hero_icon_key": None,
            "chart_w": 480,
            "chart_h": 236,
            "resize_after_id": None,
            "tick_after_id": None,
            "user_resized": False,
        }
        if state["metric"] not in valid_metrics:
            state["metric"] = "temp"

        def _save_popup_prefs() -> None:
            self._weather_popup_prefs = {
                "metric": state["metric"],
                "sub_by_metric": dict(state["sub_by_metric"]),
            }

        win._weather_state = state  # type: ignore[attr-defined]
        if initial_metric is not None:
            _save_popup_prefs()

        shell_pad = tk.Frame(win, bg=p.shell)
        shell_pad.pack(fill="both", expand=True, padx=10, pady=10)
        card = tk.Frame(
            shell_pad,
            bg=p.card,
            highlightbackground=p.border,
            highlightthickness=1,
        )
        card.pack(fill="both", expand=True)
        outer = tk.Frame(card, bg=p.card)
        outer.pack(fill="both", expand=True, padx=14, pady=12)

        # 1. Header row (City + Date | Refresh ↻ & °C/°F pills)
        hdr = tk.Frame(outer, bg=p.card)
        hdr.pack(fill="x", pady=(0, 8))
        lbl_hdr_title = tk.Label(
            hdr,
            text="",
            font=(hdr_font_fam, 11, "bold"),
            fg=p.accent,
            bg=p.card,
            anchor="w",
        )
        lbl_hdr_title.pack(side="left", fill="x", expand=True)

        hdr_btns = tk.Frame(hdr, bg=p.card)
        hdr_btns.pack(side="right")

        def _toggle_unit_inplace() -> None:
            cur_u = "F" if str(self.cfg.get("temp_unit", "C")).strip().upper() == "F" else "C"
            new_u = "C" if cur_u == "F" else "F"
            self._update_config(lambda c: c.__setitem__("temp_unit", new_u), persist=True)
            if hasattr(self, "var_temp_unit"):
                self.var_temp_unit.set(new_u)
            self._redraw_from_state()
            _rebuild_chart_and_controls()

        def _force_refresh_weather() -> None:
            btn_ref.configure(text="...")
            self.trigger_refresh(force_weather=True)

        btn_unit = make_pill_button(
            hdr_btns,
            f"°{unit}",
            _toggle_unit_inplace,
            bg=p.field,
            fg=p.ink,
            hover_bg=p.field_hover,
            parent_bg=p.card,
            pad_x=10,
            height=28,
            radius=pill_r,
            font=("Segoe UI", 9, "bold"),
        )
        btn_unit.configure(padx=0, pady=0)
        btn_unit.pack(side="right")

        btn_h_px = int(btn_unit._pill_refs[0].height())  # type: ignore[attr-defined]
        btn_m_w_px = max(50, btn_h_px + 22)
        state["btn_m_w_px"] = btn_m_w_px
        state["btn_m_h_px"] = btn_h_px

        btn_metric_menu = tk.Label(
            hdr_btns,
            text="",
            bg=p.card,
            bd=0,
            padx=0,
            pady=0,
            highlightthickness=0,
            cursor="hand2",
        )
        btn_metric_menu.pack(side="right", padx=(0, 6))

        btn_ref = make_pill_button(
            hdr_btns,
            "↻",
            _force_refresh_weather,
            bg=p.field,
            fg=p.ink,
            hover_bg=p.field_hover,
            parent_bg=p.card,
            pad_x=10,
            height=28,
            radius=pill_r,
            font=("Segoe UI", 9, "bold"),
        )
        btn_ref.configure(padx=0, pady=0)
        btn_ref.pack(side="right", padx=(0, 6))

        metric_menu_ref: list[tk.Toplevel | None] = [None]
        last_menu_closed_at = [0.0]

        def _close_metric_menu(from_focus_out: bool = False) -> None:
            mw_cur = metric_menu_ref[0]
            if mw_cur is not None:
                metric_menu_ref[0] = None
                if from_focus_out:
                    last_menu_closed_at[0] = time.monotonic()
                try:
                    if mw_cur.winfo_exists():
                        mw_cur.destroy()
                except Exception:
                    pass

        win.bind(
            "<Destroy>",
            lambda e: (_close_metric_menu(), self._close_aqi_detail_popup()) if e.widget is win else None,
            add="+",
        )

        def _refresh_metric_btn_images() -> None:
            mk = state["metric"]
            mw_px = state["btn_m_w_px"]
            mh_px = state["btn_m_h_px"]
            im_i = ImageTk.PhotoImage(
                render_metric_selector_pill(
                    mk, width=mw_px, height=mh_px, radius=pill_r, bg_hex=p.field, fg_hex=p.ink, scale=4
                ),
                master=win,
            )
            im_h = ImageTk.PhotoImage(
                render_metric_selector_pill(
                    mk, width=mw_px, height=mh_px, radius=pill_r, bg_hex=p.field_hover, fg_hex=p.ink, scale=4
                ),
                master=win,
            )
            btn_metric_menu._pill_refs = (im_i, im_h)  # type: ignore[attr-defined]
            btn_metric_menu.configure(image=im_i)

        def _open_metric_menu(_e=None) -> None:
            if metric_menu_ref[0] is not None and metric_menu_ref[0].winfo_exists():
                _close_metric_menu()
                return
            if (time.monotonic() - last_menu_closed_at[0]) < 0.22:
                return

            menu_defs = (
                ("temp", "Weather Conditions" if is_en else "Điều kiện thời tiết", "Temperature · Feels Like" if is_en else "Nhiệt độ · Cảm nhận"),
                ("aqi", "Air Quality" if is_en else "Chất lượng không khí", ""),
                ("uv", "UV Index" if is_en else "Chỉ số UV", ""),
                ("wind", "Wind" if is_en else "Gió", ""),
                ("rain", "Precipitation" if is_en else "Lượng mưa", ""),
                ("humidity", "Humidity" if is_en else "Độ ẩm", ""),
                ("visibility", "Visibility" if is_en else "Tầm nhìn", ""),
                ("pressure", "Pressure" if is_en else "Áp suất", ""),
            )

            pop = tk.Toplevel(win)
            pop.withdraw()
            pop.overrideredirect(True)
            pop.configure(bg=p.border, padx=1, pady=1)
            metric_menu_ref[0] = pop

            box = tk.Frame(pop, bg=p.card, pady=5)
            box.pack(fill="both", expand=True)
            pop._icon_refs = []  # type: ignore[attr-defined]

            def _pick_metric_from_menu(mk_sel: str) -> None:
                _close_metric_menu()
                _switch_metric(mk_sel)

            for idx_m, (mk_item, m_title, m_sub) in enumerate(menu_defs):
                is_sel_m = mk_item == state["metric"]
                r_bg = p.tonal_bg if is_sel_m else p.card
                r_fg = p.tonal_fg if is_sel_m else p.ink
                row_f = tk.Frame(box, bg=r_bg, padx=10, pady=6, cursor="hand2")
                row_f.pack(fill="x")

                chk_l = tk.Label(
                    row_f,
                    text="✓" if is_sel_m else "",
                    width=2,
                    font=("Segoe UI", 10, "bold"),
                    fg=p.accent if not is_sel_m else p.tonal_fg,
                    bg=r_bg,
                    anchor="center",
                    cursor="hand2",
                )
                chk_l.pack(side="left", padx=(0, 4))

                ic_im = render_metric_icon(mk_item, size=18, color_hex=r_fg, scale=4)
                ic_tk = ImageTk.PhotoImage(ic_im, master=pop)
                pop._icon_refs.append(ic_tk)  # type: ignore[attr-defined]
                ic_l = tk.Label(row_f, image=ic_tk, bg=r_bg, bd=0, cursor="hand2")
                ic_l.pack(side="left", padx=(0, 10))

                txt_f = tk.Frame(row_f, bg=r_bg, cursor="hand2")
                txt_f.pack(side="left", fill="x", expand=True)
                t_l = tk.Label(
                    txt_f,
                    text=m_title,
                    font=("Segoe UI", 10, "bold" if is_sel_m else "normal"),
                    fg=r_fg,
                    bg=r_bg,
                    anchor="w",
                    cursor="hand2",
                )
                t_l.pack(anchor="w")
                sub_l: tk.Label | None = None
                if m_sub:
                    sub_l = tk.Label(
                        txt_f,
                        text=m_sub,
                        font=("Segoe UI", 8),
                        fg=p.tonal_fg if is_sel_m else p.muted,
                        bg=r_bg,
                        anchor="w",
                        cursor="hand2",
                    )
                    sub_l.pack(anchor="w")

                row_parts = [row_f, chk_l, ic_l, txt_f, t_l] + ([sub_l] if sub_l is not None else [])
                for wp in row_parts:
                    wp.bind("<Button-1>", lambda _ev, mk_s=mk_item: _pick_metric_from_menu(mk_s))
                    if not is_sel_m:
                        wp.bind(
                            "<Enter>",
                            lambda _ev, parts=row_parts, hb=p.field: [x.configure(bg=hb) for x in parts],
                        )
                        wp.bind(
                            "<Leave>",
                            lambda _ev, parts=row_parts, ib=r_bg: [x.configure(bg=ib) for x in parts],
                        )

                if idx_m == 0:
                    tk.Frame(box, bg=p.divider, height=1).pack(fill="x", padx=10, pady=4)

            pop.update_idletasks()
            mw = max(218, pop.winfo_reqwidth())
            mh = pop.winfo_reqheight()
            sw_s, sh_s = pop.winfo_screenwidth(), pop.winfo_screenheight()
            bx_right = btn_metric_menu.winfo_rootx() + btn_metric_menu.winfo_width()
            px = max(8, min(sw_s - mw - 8, bx_right - mw))
            py = btn_metric_menu.winfo_rooty() + btn_metric_menu.winfo_height() + 4
            if py + mh > sh_s - 12:
                py = max(8, btn_metric_menu.winfo_rooty() - mh - 4)
            pop.geometry(f"{mw}x{mh}+{px}+{py}")
            pop.bind("<Escape>", lambda _ev: _close_metric_menu())

            def _check_focus(_ev=None) -> None:
                def _do_close() -> None:
                    pop._focus_after_id = None  # type: ignore[attr-defined]
                    try:
                        if not pop.winfo_exists():
                            return
                        foc = pop.focus_get()
                        if foc is not None and foc.winfo_toplevel() is pop:
                            return
                    except Exception:
                        pass
                    _close_metric_menu(from_focus_out=True)

                old_fa = getattr(pop, "_focus_after_id", None)
                if old_fa:
                    try:
                        pop.after_cancel(old_fa)
                    except Exception:
                        pass
                pop._focus_after_id = pop.after(60, _do_close)  # type: ignore[attr-defined]

            def _cleanup_menu_pop(ev: tk.Event) -> None:
                if ev.widget is not pop:
                    return
                fa = getattr(pop, "_focus_after_id", None)
                if fa:
                    pop._focus_after_id = None  # type: ignore[attr-defined]
                    try:
                        pop.after_cancel(fa)
                    except Exception:
                        pass
                if hasattr(pop, "_icon_refs"):
                    pop._icon_refs = None  # type: ignore[attr-defined]

            pop.bind("<Destroy>", _cleanup_menu_pop, add="+")
            pop.bind("<FocusOut>", _check_focus)
            pop.deiconify()
            pop.lift()
            pop.focus_set()

        btn_metric_menu.bind(
            "<Enter>",
            lambda _ev: btn_metric_menu.configure(image=btn_metric_menu._pill_refs[1]) if hasattr(btn_metric_menu, "_pill_refs") else None,
        )
        btn_metric_menu.bind(
            "<Leave>",
            lambda _ev: btn_metric_menu.configure(image=btn_metric_menu._pill_refs[0]) if hasattr(btn_metric_menu, "_pill_refs") else None,
        )
        btn_metric_menu.bind("<Button-1>", _open_metric_menu)
        _refresh_metric_btn_images()

        # 2. Compact 2-week switcher (when next_weekly exists) + 7-day strip
        day_pills: list[tuple[date, tk.Label]] = []
        this_week = list(self._last_weather.weekly[:7]) if (self._last_weather and self._last_weather.weekly) else []
        next_week = (
            list(getattr(self._last_weather, "next_weekly", []) or [])[:7]
            if self._last_weather is not None
            else []
        )
        week_lists: list[list[DayForecast]] = [this_week] + ([next_week] if next_week else [])
        init_week_idx = 0
        if next_week and any(d.date_obj == fc.date_obj for d in next_week) and not any(d.date_obj == fc.date_obj for d in this_week):
            init_week_idx = 1
        state["week_idx"] = init_week_idx
        state["day_dates"] = [d.date_obj for d in week_lists[init_week_idx]] if week_lists[init_week_idx] else []
        week_switch_pills: list[tuple[int, tk.Label]] = []
        day_bar: tk.Frame | None = None

        if next_week:
            wk_bar = tk.Frame(outer, bg=p.card)
            wk_bar.pack(fill="x", pady=(0, 5))
            wk_labels = (
                ("This week", "Next week") if is_en else ("Tuần này", "Tuần sau")
            )
            for wi, w_txt in enumerate(wk_labels):
                is_sel_w = wi == state["week_idx"]
                w_lbl = make_pill_button(
                    wk_bar,
                    w_txt,
                    lambda idx_w=wi: _switch_week(idx_w),
                    bg=p.accent if is_sel_w else p.field,
                    fg=p.accent_fg if is_sel_w else p.ink,
                    hover_bg=p.accent_hover if is_sel_w else p.field_hover,
                    parent_bg=p.card,
                    pad_x=10,
                    height=22,
                    radius=day_r,
                    font=("Segoe UI", 8, "bold"),
                )
                w_lbl.pack(side="left", padx=(0, 5))
                week_switch_pills.append((wi, w_lbl))

        if this_week or next_week:
            day_bar = tk.Frame(outer, bg=p.card)
            day_bar.pack(fill="x", pady=(0, 8))

        def _populate_day_strip() -> None:
            if day_bar is None:
                return
            for ch in list(day_bar.winfo_children()):
                ch.destroy()
            day_pills.clear()
            cur_list = week_lists[state["week_idx"]] if state["week_idx"] < len(week_lists) else this_week
            state["day_dates"] = [d.date_obj for d in cur_list]
            for d_item in cur_list:
                d_wd = day_abbr_for_lang(d_item.date_obj, d_item.weekday, lang)
                d_txt = f"{d_wd} {d_item.date_obj.day}"
                is_sel_d = d_item.date_obj == state["fc"].date_obj
                p_lbl = make_pill_button(
                    day_bar,
                    d_txt,
                    lambda df=d_item: _select_day(df),
                    bg=p.accent if is_sel_d else p.field,
                    fg=p.accent_fg if is_sel_d else p.ink,
                    hover_bg=p.accent_hover if is_sel_d else p.field_hover,
                    parent_bg=p.card,
                    pad_x=8,
                    height=24,
                    radius=day_r,
                    font=("Segoe UI", 8, "bold"),
                )
                p_lbl.pack(side="left", padx=(0, 4))
                day_pills.append((d_item.date_obj, p_lbl))

        _populate_day_strip()

        tk.Frame(outer, bg=p.divider, height=1).pack(fill="x", pady=(0, 8))

        # 4. Hero reading block (updates dynamically while dragging chart scrubber)
        hero_row = tk.Frame(outer, bg=p.card)
        hero_row.pack(fill="x")
        hero_top = tk.Frame(hero_row, bg=p.card)
        hero_top.pack(fill="x")

        hero_val_row = tk.Frame(hero_top, bg=p.card)
        hero_val_row.pack(side="left", anchor="w")
        lbl_hero_val = tk.Label(
            hero_val_row,
            text="--",
            font=(hdr_font_fam, 24, "bold"),
            fg=p.ink,
            bg=p.card,
        )
        lbl_hero_val.pack(side="left")
        lbl_hero_icon = tk.Label(hero_val_row, bg=p.card, bd=0)
        lbl_hero_icon.pack(side="left", padx=(8, 0))

        hero_right = tk.Frame(hero_top, bg=p.card)
        hero_right.pack(side="right", anchor="n")
        lbl_time_status = tk.Label(
            hero_right,
            text="",
            font=("Segoe UI", 9, "bold"),
            fg=p.accent,
            bg=p.card,
            anchor="e",
        )
        lbl_time_status.pack(anchor="e")

        reset_wrap = tk.Frame(hero_right, bg=p.card)
        reset_wrap.pack(anchor="e", pady=(4, 0))
        btn_reset_now = make_pill_button(
            reset_wrap,
            "Now" if is_en else "Về hiện tại",
            lambda: _snap_to_default(),
            bg=p.tonal_bg,
            fg=p.tonal_fg,
            hover_bg=p.tonal_hover,
            parent_bg=p.card,
            pad_x=10,
            height=22,
            radius=day_r,
            font=("Segoe UI", 8, "bold"),
        )

        lbl_hero_sub = tk.Label(
            hero_row,
            text="",
            font=("Segoe UI", 9),
            fg=p.muted,
            bg=p.card,
            anchor="w",
            justify="left",
            wraplength=426,
        )
        lbl_hero_sub.pack(anchor="w", fill="x", pady=(1, 0))

        lbl_sun_row = tk.Label(
            hero_row,
            text="",
            font=("Segoe UI", 8),
            fg=p.muted,
            bg=p.card,
            anchor="w",
            justify="left",
        )
        lbl_sun_row.pack(anchor="w", fill="x", pady=(1, 0))

        # 5. Interactive Style-Harmonized Canvas Chart (resizable container, starts 480x236 logical px)
        chart_w, chart_h = int(state["chart_w"]), int(state["chart_h"])
        chart_wrap = tk.Frame(outer, bg=p.card)
        chart_wrap.pack(fill="both", expand=True, pady=(6, 8))
        chart_canvas = tk.Canvas(
            chart_wrap,
            width=chart_w,
            height=chart_h,
            bg=p.card,
            highlightthickness=0,
            bd=0,
            cursor="sb_h_double_arrow",
        )
        chart_canvas.pack(fill="both", expand=True)
        win._chart_wrap = chart_wrap  # type: ignore[attr-defined]
        win._chart_canvas = chart_canvas  # type: ignore[attr-defined]

        # 6. Bottom Segmented Pill Toggle harmonized per style & light/dark mode
        seg_track_bg = p.field
        if st in ("sans", "xiaomi"):
            seg_active_bg, seg_active_fg = p.accent, p.accent_fg
        elif p.is_dark:
            seg_active_bg, seg_active_fg = p.tonal_bg, p.tonal_fg
        else:
            seg_active_bg, seg_active_fg = p.card, p.ink
        seg_idle_fg = p.muted

        seg_holder = tk.Frame(outer, bg=p.card)
        seg_holder.pack(fill="x", pady=(0, 4))
        seg_box = tk.Frame(
            seg_holder,
            bg=seg_track_bg,
            highlightbackground=p.border if st in ("sans", "serif") else seg_track_bg,
            highlightthickness=1,
        )
        seg_box.pack(fill="x", ipadx=3, ipady=3)
        seg_box.columnconfigure(0, weight=1, uniform="seg")
        seg_box.columnconfigure(1, weight=1, uniform="seg")

        seg_lbls: list[tk.Label] = []
        for col_i in (0, 1):
            sl = tk.Label(
                seg_box,
                text="",
                font=("Segoe UI", 9, "bold"),
                bg=seg_track_bg,
                fg=seg_idle_fg,
                pady=5,
                cursor="hand2",
                anchor="center",
            )
            sl.grid(row=0, column=col_i, sticky="ew", padx=2)
            seg_lbls.append(sl)
        seg_lbls[0].update_idletasks()
        seg_box.grid_rowconfigure(0, minsize=max(28, int(seg_lbls[0].winfo_reqheight())))

        aqi_alert_holder = tk.Frame(outer, bg=p.card)
        aqi_alert_box = tk.Frame(
            aqi_alert_holder,
            bg=p.field,
            highlightbackground=p.border,
            highlightthickness=1,
            cursor="hand2",
        )
        aqi_alert_box.pack(fill="x")
        aqi_hdr_row = tk.Frame(aqi_alert_box, bg=p.field, cursor="hand2")
        aqi_hdr_row.pack(fill="x", padx=8, pady=(4, 1))
        btn_aqi_info = tk.Label(
            aqi_hdr_row,
            bg=p.field,
            bd=0,
            highlightthickness=0,
            cursor="hand2",
        )
        btn_aqi_info.pack(side="left", padx=(0, 6))
        lbl_aqi_warn = tk.Label(
            aqi_hdr_row,
            text="",
            font=("Segoe UI", 8, "bold"),
            fg=p.ink,
            bg=p.field,
            anchor="w",
            justify="left",
            wraplength=386,
            cursor="hand2",
        )
        lbl_aqi_warn.pack(side="left", fill="x", expand=True)
        lbl_aqi_culprit = tk.Label(
            aqi_alert_box,
            text="",
            font=("Segoe UI", 8),
            fg=p.muted,
            bg=p.field,
            anchor="w",
            justify="left",
            wraplength=412,
            cursor="hand2",
        )
        lbl_aqi_culprit.pack(fill="x", padx=8, pady=(0, 4))

        def _refresh_aqi_info_icon(fg_hex: str, bg_hex: str) -> None:
            im_i = ImageTk.PhotoImage(
                render_info_icon_rgba(16, fg_color=fg_hex, bg_color="", hover=False),
                master=win,
            )
            im_h = ImageTk.PhotoImage(
                render_info_icon_rgba(16, fg_color=fg_hex, bg_color="", hover=True),
                master=win,
            )
            btn_aqi_info._icon_refs = (im_i, im_h)  # type: ignore[attr-defined]
            btn_aqi_info.configure(image=im_i, bg=bg_hex)

        def _open_current_aqi_details(_e=None) -> None:
            ctx = state.get("last_aqi_ctx")
            if ctx is None:
                return
            w_ctx, adv_ctx, acc_ctx, df_ctx, aqi_ctx = ctx
            self._open_aqi_detail_popup(
                win,
                w_ctx,
                adv_ctx,
                acc_ctx,
                df_ctx,
                lang,
                us_aqi=aqi_ctx,
            )

        btn_aqi_info.bind(
            "<Enter>",
            lambda _e: btn_aqi_info.configure(image=btn_aqi_info._icon_refs[1]) if hasattr(btn_aqi_info, "_icon_refs") else None,
        )
        btn_aqi_info.bind(
            "<Leave>",
            lambda _e: btn_aqi_info.configure(image=btn_aqi_info._icon_refs[0]) if hasattr(btn_aqi_info, "_icon_refs") else None,
        )
        for _aq_w in (aqi_alert_box, aqi_hdr_row, btn_aqi_info, lbl_aqi_warn, lbl_aqi_culprit):
            _aq_w.bind("<Button-1>", _open_current_aqi_details)
        _refresh_aqi_info_icon(p.accent, p.field)
        win._aqi_info_btn = btn_aqi_info  # type: ignore[attr-defined]
        win._open_aqi_details_fn = _open_current_aqi_details  # type: ignore[attr-defined]

        lbl_caption = tk.Label(
            outer,
            text="",
            font=("Segoe UI", 9),
            fg=p.muted,
            bg=p.card,
            anchor="w",
            justify="left",
            wraplength=426,
        )
        lbl_caption.pack(fill="x", pady=(4, 0))

        # Helpers to update pills, canvas scrubber, hero reading, and segmented toggle cleanly
        def _style_pill_widget(lbl_w: tk.Label, active: bool, w_pad: int = 8, h_px: int = 24, rad: int = 7) -> None:
            txt_s = str(lbl_w.cget("text"))
            f_spec = lbl_w.cget("font")
            from tkinter import font as _tkf

            f_o = _tkf.Font(root=win, font=f_spec)
            pw = max(h_px, f_o.measure(txt_s) + w_pad * 2)
            bg_c = p.accent if active else p.field
            hv_c = p.accent_hover if active else p.field_hover
            fg_c = p.accent_fg if active else p.ink
            im_i = make_rounded_rect_photo(lbl_w.master, pw, h_px, rad, bg_c)
            im_h = make_rounded_rect_photo(lbl_w.master, pw, h_px, rad, hv_c)
            lbl_w._pill_refs = (im_i, im_h)  # type: ignore[attr-defined]
            lbl_w.configure(image=im_i, fg=fg_c)

        def _update_scrubber_and_hero(hour_f: float) -> None:
            metrics = state.get("metrics_obj")
            if metrics is None:
                return
            day_fc: DayForecast = state["fc"]
            m_cur = state["metric"]
            sub_cur = state["sub_by_metric"][m_cur]
            u_cur = "F" if str(self.cfg.get("temp_unit", "C")).strip().upper() == "F" else "C"
            sp = sample_point_at_hour(metrics, hour_f, lang=lang)

            sx, sy = sp["x"], sp["y"]
            ix, iy = round(sx), round(sy)
            chart_canvas.coords("scrub_line", ix, metrics.plot_y1, ix, metrics.plot_y2)
            chart_canvas.coords("scrub_dot", ix, iy)

            tag_txt = ("Hiện tại" if not is_en else "Now") if sp["is_now"] else sp["time_str"]
            chip_w = state.get("chip_w_now", 60) if sp["is_now"] else state.get("chip_w_time", 46)
            cx_chip = round(max(metrics.plot_x1 + chip_w * 0.5, min(metrics.plot_x2 - chip_w * 0.5, sx)))
            cy_chip = int(round(max(12.0, (metrics.plot_y1 - 2.0) * 0.46)))
            chart_canvas.coords("scrub_chip", cx_chip, cy_chip)
            c_img = state.get("chip_now_tk") if sp["is_now"] else state.get("chip_time_tk")
            if c_img is not None:
                chart_canvas.itemconfigure("scrub_chip", image=c_img)
            chart_canvas.coords("scrub_txt", cx_chip, cy_chip)
            chart_canvas.itemconfigure("scrub_txt", text=tag_txt)

            # Update Hero Icon (weather condition icon for temp, crisp metric icon otherwise)
            ic_kind = sp["icon"]
            if sp["is_now"] and self._last_weather:
                ic_kind = self._last_weather.current_icon
            icon_key = ("wx", ic_kind) if m_cur == "temp" else ("metric", m_cur)
            if icon_key != state.get("hero_icon_key"):
                state["hero_icon_key"] = icon_key
                if m_cur == "temp":
                    hi_im = render_hero_weather_icon(ic_kind, size=32, is_dark=p.is_dark, style=st, accent_hex=p.accent)
                else:
                    hi_im = render_metric_icon(m_cur, size=26, color_hex=p.accent, scale=4)
                hi_tk = ImageTk.PhotoImage(hi_im, master=win)
                lbl_hero_icon._icon_ref = hi_tk  # type: ignore[attr-defined]
                lbl_hero_icon.configure(image=hi_tk)

            # Update Hero Value, Subline & Live/Time Status
            w_ref = self._last_weather
            desc_show = (
                weather_desc_for_lang(
                    w_ref.current_code,
                    w_ref.current_desc,
                    lang,
                    is_day=bool(getattr(w_ref, "current_is_day", True)),
                )
                if (sp["is_now"] and w_ref)
                else weather_desc_for_lang(
                    sp["weather_code"],
                    sp["desc"],
                    lang,
                    is_day=bool(sp.get("is_day", True)),
                )
            )
            lbl_time_status.configure(text=desc_show, fg=p.accent)
            btn_reset_now.pack_forget()

            def _build_aqi_acc_info(day_offset_val: int) -> dict[str, Any]:
                if w_ref is None:
                    return aqi_accuracy_info("cams_global", None, day_offset=day_offset_val, lang=lang)
                return aqi_accuracy_info(
                    w_ref.aqi_domain,
                    w_ref.aqi_grid_distance_km,
                    day_offset=day_offset_val,
                    lang=lang,
                    source=str(getattr(w_ref, "aqi_source", "cams") or "cams"),
                    station_name=str(getattr(w_ref, "aqi_station_name", "") or ""),
                    station_time=str(getattr(w_ref, "aqi_station_time", "") or ""),
                    station_distance_km=getattr(w_ref, "aqi_station_distance_km", None),
                    attributions=list(getattr(w_ref, "aqi_attributions", []) or []),
                    stale=bool(getattr(w_ref, "aqi_stale", False)),
                )

            w_lat = getattr(w_ref, "location_lat", None) if w_ref else None
            w_lon = getattr(w_ref, "location_lon", None) if w_ref else None
            if w_lat is None or w_lon is None:
                _wc = self.cfg.get("weather") or {}
                w_lat = _wc.get("latitude")
                w_lon = _wc.get("longitude")
            w_tz = (getattr(w_ref, "timezone", "") if w_ref else "") or str(self.cfg.get("timezone", "Asia/Ho_Chi_Minh"))
            lbl_sun_row.configure(text=format_sunrise_sunset(day_fc, lat=w_lat, lon=w_lon, tz_name=w_tz, lang=lang))

            if m_cur == "temp":
                show_v = sp["feels_display"] if sub_cur == "feels" else sp["temp_display"]
                lbl_hero_val.configure(text=f"{int(round(show_v))}°")
                hi_d = round(day_fc.temp_max * 9.0 / 5.0 + 32.0) if u_cur == "F" else day_fc.temp_max
                lo_d = round(day_fc.temp_min * 9.0 / 5.0 + 32.0) if u_cur == "F" else day_fc.temp_min
                hl_str = f"H:{hi_d}°  L:{lo_d}°" if is_en else f"C:{hi_d}°  T:{lo_d}°"
                hum_v = w_ref.current_humidity if (sp["is_now"] and w_ref and w_ref.current_humidity) else sp["humidity"]
                alt_lbl = (
                    (f"Actual {sp['temp_display']}°" if sub_cur == "feels" else f"Feels {sp['feels_display']}°")
                    if is_en
                    else (f"Thực tế {sp['temp_display']}°" if sub_cur == "feels" else f"Cảm nhận {sp['feels_display']}°")
                )
                hum_lbl = f"Humidity {hum_v}%" if is_en else f"Ẩm {hum_v}%"
                lbl_hero_sub.configure(text=f"{hl_str} · {alt_lbl} · {hum_lbl} · UV {day_fc.uv_max}")
            elif m_cur == "aqi":
                day_offset = (day_fc.date_obj - self._active_now().date()).days
                acc_info = _build_aqi_acc_info(day_offset)
                has_aqi_pt = bool(sp.get("has_aqi")) or bool(sp["is_now"] and w_ref and w_ref.current_us_aqi is not None)
                if not has_aqi_pt:
                    lbl_hero_val.configure(text="--")
                    lbl_time_status.configure(
                        text=("No AQI data" if is_en else "Chưa có dữ liệu AQI"),
                        fg=p.muted,
                    )
                    lbl_hero_sub.configure(
                        text=(
                            "Open-Meteo CAMS AQI forecast covers up to 4–5 days ahead."
                            if is_en
                            else "Open-Meteo CAMS chỉ dự báo chất lượng không khí tối đa 4–5 ngày tới."
                        )
                    )
                    ab_bg, ab_bd, ab_fg = _aqi_banner_colors("nodata")
                    aqi_alert_box.configure(bg=ab_bg, highlightbackground=ab_bd)
                    aqi_hdr_row.configure(bg=ab_bg)
                    _refresh_aqi_info_icon(ab_fg, ab_bg)
                    lbl_aqi_warn.configure(
                        text=("No AQI health alert for this day" if is_en else "Chưa có cảnh báo AQI cho ngày này"),
                        bg=ab_bg,
                        fg=ab_fg,
                    )
                    lbl_aqi_culprit.configure(
                        text=(
                            "Pollutant breakdown is available up to 4–5 days ahead"
                            if is_en
                            else "Dữ liệu tác nhân ô nhiễm chỉ có trong 4–5 ngày tới"
                        ),
                        bg=ab_bg,
                        fg=p.muted,
                    )
                    nodata_adv = aqi_health_advisory(None, None, lang=lang)
                    state["last_aqi_ctx"] = (w_ref, nodata_adv, acc_info, day_fc, None)
                else:
                    def _aq_pick(cur_attr: str, sp_key: str) -> Any:
                        if sp["is_now"] and w_ref is not None:
                            cv = getattr(w_ref, cur_attr, None)
                            if cv is not None:
                                return cv
                        return sp.get(sp_key)

                    raw_aqi = _aq_pick("current_us_aqi", "us_aqi")
                    raw_pm25 = _aq_pick("current_pm2_5", "pm2_5")
                    raw_pm10 = _aq_pick("current_pm10", "pm10")
                    raw_eu = _aq_pick("current_eu_aqi", "eu_aqi")

                    aqi_v: int | None = int(raw_aqi) if raw_aqi is not None else None
                    pm25_v: float | None = float(raw_pm25) if raw_pm25 is not None else None
                    pm10_v: float | None = float(raw_pm10) if raw_pm10 is not None else None
                    eu_v: int | None = int(raw_eu) if raw_eu is not None else None

                    aqi_info = state.get("aqi_info") or analyze_aqi_harm_window(metrics.points, sub_mode="us_aqi", lang=lang)
                    raw_peak = aqi_info.get("peak_val")
                    peak_aqi: int | None = (
                        int(day_fc.aqi_max)
                        if day_fc.aqi_max is not None
                        else (int(round(raw_peak)) if raw_peak is not None else None)
                    )
                    aqi_src = (
                        str(getattr(w_ref, "aqi_source", "cams") or "cams")
                        if (sp["is_now"] and w_ref is not None)
                        else "cams"
                    )

                    if sub_cur == "pm25":
                        lbl_hero_val.configure(text=f"{pm25_v:.1f} µg/m³" if pm25_v is not None else "-- µg/m³")
                    else:
                        lbl_hero_val.configure(text=f"{aqi_v} AQI" if aqi_v is not None else "--")

                    if aqi_v is not None:
                        aqi_lbl = us_aqi_level_label(aqi_v, lang)
                        st_txt = f"⚠ {aqi_lbl}" if aqi_v >= 101 else aqi_lbl
                        if aqi_v >= 151:
                            st_fg = "#E5534B" if p.is_dark else "#C92A2A"
                        elif aqi_v >= 101:
                            st_fg = "#E6A23C" if p.is_dark else "#B86B00"
                        elif aqi_v <= 50:
                            st_fg = p.accent if st == "sans" else ("#4DC474" if p.is_dark else "#1E7E3E")
                        else:
                            st_fg = p.accent
                    else:
                        st_txt = "No AQI data" if is_en else "Chưa có dữ liệu AQI"
                        st_fg = p.muted
                    lbl_time_status.configure(text=st_txt, fg=st_fg)

                    pm25_s = f"{pm25_v:.1f}" if pm25_v is not None else "--"
                    pm10_s = f"{pm10_v:.1f}" if pm10_v is not None else "--"
                    eu_s = str(eu_v) if eu_v is not None else "--"
                    peak_s = str(peak_aqi) if peak_aqi is not None else "--"
                    src_pfx = "CAMS " if aqi_src == "waqi" else ""
                    if is_en:
                        lbl_hero_sub.configure(
                            text=f"{src_pfx}PM2.5: {pm25_s} · PM10: {pm10_s} µg/m³  |  EU AQI: {eu_s} · Peak: {peak_s}"
                        )
                    else:
                        lbl_hero_sub.configure(
                            text=f"{src_pfx}PM2.5: {pm25_s} · PM10: {pm10_s} µg/m³  |  EU AQI: {eu_s} · Đỉnh: {peak_s}"
                        )
                    poll_map = {
                        "pm2_5": (_aq_pick("current_pm2_5", "pm2_5"), _aq_pick("current_us_aqi_pm2_5", "us_aqi_pm2_5")),
                        "pm10": (_aq_pick("current_pm10", "pm10"), _aq_pick("current_us_aqi_pm10", "us_aqi_pm10")),
                        "no2": (_aq_pick("current_no2", "no2"), _aq_pick("current_us_aqi_no2", "us_aqi_no2")),
                        "o3": (_aq_pick("current_ozone", "ozone"), _aq_pick("current_us_aqi_ozone", "us_aqi_ozone")),
                        "so2": (_aq_pick("current_so2", "so2"), _aq_pick("current_us_aqi_so2", "us_aqi_so2")),
                        "co": (_aq_pick("current_co", "co"), _aq_pick("current_us_aqi_co", "us_aqi_co")),
                    }
                    adv = aqi_health_advisory(
                        aqi_v,
                        poll_map,
                        lang=lang,
                        is_dragging=bool(getattr(win, "_is_dragging", False)),
                        time_str=sp["time_str"],
                        harm_window_str=str(aqi_info.get("window_str") or ""),
                        aqi_source=aqi_src,
                        pollutants_source="cams",
                    )
                    ab_bg, ab_bd, ab_fg = _aqi_banner_colors(str(adv["severity"]))
                    cul_fg = p.muted if adv["severity"] == "moderate" else ab_fg
                    banner_txt = str(adv["banner_title"])
                    if banner_txt.startswith("ℹ "):
                        banner_txt = banner_txt[2:]
                    aqi_alert_box.configure(bg=ab_bg, highlightbackground=ab_bd)
                    aqi_hdr_row.configure(bg=ab_bg)
                    _refresh_aqi_info_icon(ab_fg, ab_bg)
                    lbl_aqi_warn.configure(text=banner_txt, bg=ab_bg, fg=ab_fg)
                    lbl_aqi_culprit.configure(text=str(adv["culprits_line"]), bg=ab_bg, fg=cul_fg)
                    state["last_aqi_ctx"] = (w_ref, adv, acc_info, day_fc, aqi_v)
                lbl_caption.configure(text=acc_info["caption_line"])
            elif m_cur == "uv":
                uv_v = w_ref.current_uv if (sp["is_now"] and w_ref and w_ref.current_uv > 0) else sp["uv_index"]
                uv_txt = f"{uv_v:.0f}" if abs(uv_v - round(uv_v)) < 0.05 else f"{uv_v:.1f}"
                lbl_hero_val.configure(text=uv_txt)
                lvl_s = uv_level_label(uv_v, lang)
                pk_lvl = uv_level_label(day_fc.uv_max, lang)
                if is_en:
                    lbl_hero_sub.configure(text=f"{lvl_s}   |   Daily peak: UV {day_fc.uv_max} ({pk_lvl})")
                else:
                    lbl_hero_sub.configure(text=f"{lvl_s}   |   Cao nhất ngày: UV {day_fc.uv_max} ({pk_lvl})")

                uv_info = state.get("uv_info") or analyze_uv_harm_window(metrics.points, lang=lang)
                w_str = str(uv_info.get("window_str") or "")
                is_drag = bool(getattr(win, "_is_dragging", False))

                if is_drag:
                    active_sev, active_adv = uv_advice_for_value(uv_v, lang)
                    if uv_v >= 6.0:
                        banner_txt = (
                            f"⚠ {sp['time_str']} · {lvl_s} UV ({uv_txt}) — Skin & eye risk!"
                            if is_en
                            else f"⚠ {sp['time_str']} · UV {lvl_s} ({uv_txt}) — Gây hại da & mắt!"
                        )
                    elif uv_v >= 3.0:
                        banner_txt = (
                            f"⚠ {sp['time_str']} · {lvl_s} UV ({uv_txt}) — Sun protection"
                            if is_en
                            else f"⚠ {sp['time_str']} · UV {lvl_s} ({uv_txt}) — Cần chống nắng"
                        )
                    else:
                        sfx = (f" · Risk: {w_str}" if is_en else f" · Hại: {w_str}") if w_str else ""
                        banner_txt = (
                            f"✓ {sp['time_str']} · Safe UV ({uv_txt}){sfx}"
                            if is_en
                            else f"✓ {sp['time_str']} · UV an toàn ({uv_txt}){sfx}"
                        )
                elif sp["is_now"] and uv_v >= 6.0:
                    active_sev, active_adv = uv_advice_for_value(uv_v, lang)
                    sfx = f" · {w_str}" if w_str else ""
                    banner_txt = (
                        f"⚠ Harmful UV now ({uv_txt}){sfx}"
                        if is_en
                        else f"⚠ Đang ở giờ UV gây hại ({uv_txt}){sfx}"
                    )
                elif sp["is_now"] and uv_v >= 3.0:
                    active_sev, active_adv = uv_advice_for_value(uv_v, lang)
                    sfx = f" · {w_str}" if w_str else ""
                    banner_txt = (
                        f"⚠ Protection needed now (UV {uv_txt}){sfx}"
                        if is_en
                        else f"⚠ Đang ở giờ cần chống nắng (UV {uv_txt}){sfx}"
                    )
                elif w_str:
                    active_sev = str(uv_info.get("severity") or "caution")
                    active_adv = str(uv_info.get("advice") or "")
                    pk_v = float(uv_info.get("peak_uv") or day_fc.uv_max)
                    if pk_v >= 6.0:
                        banner_txt = (
                            f"⚠ Harmful UV: {w_str} (Peak {pk_v:g})"
                            if is_en
                            else f"⚠ Cảnh báo UV gây hại: {w_str} (Đỉnh {pk_v:g})"
                        )
                    else:
                        banner_txt = (
                            f"⚠ Caution UV: {w_str} (Peak {pk_v:g})"
                            if is_en
                            else f"⚠ Khung UV cần chống nắng: {w_str} (Đỉnh {pk_v:g})"
                        )
                else:
                    active_sev = "safe"
                    active_adv = str(uv_info.get("advice") or "")
                    banner_txt = (
                        "✓ Safe UV all day (< 3.0) · No hazard"
                        if is_en
                        else "✓ UV an toàn cả ngày (< 3.0) · Không gây hại"
                    )

                b_bg, b_bd, b_fg = _uv_banner_colors(active_sev)
                seg_box.configure(bg=b_bg, highlightbackground=b_bd)
                seg_lbls[1].grid_remove()
                seg_lbls[0].grid(row=0, column=0, columnspan=2, sticky="ew", padx=2)
                seg_lbls[0].configure(
                    text=banner_txt,
                    font=("Segoe UI", 8, "bold"),
                    pady=4,
                    wraplength=416,
                    bg=b_bg,
                    fg=b_fg,
                    cursor="arrow",
                )
                lbl_caption.configure(text=active_adv)
            elif m_cur == "rain":
                if sub_cur == "prob":
                    lbl_hero_val.configure(text=f"{sp['rain_prob']}%")
                else:
                    rm_v = w_ref.current_precip_mm if (sp["is_now"] and w_ref) else sp["rain_mm"]
                    lbl_hero_val.configure(text=f"{rm_v:.1f} mm")
                if is_en:
                    lbl_hero_sub.configure(
                        text=f"Chance {sp['rain_prob']}% · Hour {sp['rain_mm']:.1f} mm   |   Daily total: {day_fc.rain_sum_mm} mm"
                    )
                else:
                    lbl_hero_sub.configure(
                        text=f"Khả năng mưa {sp['rain_prob']}% ({sp['rain_mm']:.1f} mm)   |   Tổng ngày: {day_fc.rain_sum_mm} mm"
                    )
            elif m_cur == "humidity":
                hum_v = w_ref.current_humidity if (sp["is_now"] and w_ref and w_ref.current_humidity) else sp["humidity"]
                dew_raw = w_ref.current_dew_point if (sp["is_now"] and w_ref and w_ref.current_dew_point is not None) else None
                dew_d = (round(dew_raw * 9.0 / 5.0 + 32.0) if u_cur == "F" else round(dew_raw)) if dew_raw is not None else sp["dew_point_display"]
                if sub_cur == "dew":
                    lbl_hero_val.configure(text=f"{dew_d}°")
                    lbl_hero_sub.configure(
                        text=(f"Dew point · Humidity {hum_v}% · Temp {sp['temp_display']}°" if is_en else f"Điểm sương · Độ ẩm {hum_v}% · Nhiệt độ {sp['temp_display']}°")
                    )
                else:
                    lbl_hero_val.configure(text=f"{hum_v}%")
                    lbl_hero_sub.configure(
                        text=(f"Dew point is {dew_d}°   |   Temp {sp['temp_display']}°" if is_en else f"Điểm sương ở mức {dew_d}°   |   Nhiệt độ {sp['temp_display']}°")
                    )
            elif m_cur == "visibility":
                vis_v = w_ref.current_visibility_km if (sp["is_now"] and w_ref and w_ref.current_visibility_km is not None) else sp["visibility_km"]
                lbl_hero_val.configure(text=f"{vis_v:.0f} km" if vis_v >= 10 else f"{vis_v:.1f} km")
                v_lvl = visibility_level_label(vis_v, lang)
                lbl_hero_sub.configure(
                    text=(f"{v_lvl}   |   Humidity {sp['humidity']}% · {desc_show}" if is_en else f"{v_lvl}   |   Độ ẩm {sp['humidity']}% · {desc_show}")
                )
            elif m_cur == "pressure":
                p_hpa = w_ref.current_pressure_hpa if (sp["is_now"] and w_ref and w_ref.current_pressure_hpa is not None) else sp["pressure_hpa"]
                p_mmhg = round(p_hpa * 0.750062, 1)
                p_inhg = round(p_hpa * 0.02953, 2)
                if sub_cur == "inhg":
                    lbl_hero_val.configure(text=f"{p_inhg:.2f} inHg")
                elif sub_cur == "mmhg":
                    lbl_hero_val.configure(text=f"{p_mmhg:.1f} mmHg")
                else:
                    lbl_hero_val.configure(text=f"{int(round(p_hpa))} hPa")
                trend_s = pressure_trend_label(sp["pressure_delta_3h"], lang)
                lbl_hero_sub.configure(text=f"{trend_s}   |   {int(round(p_hpa))} hPa · {p_mmhg:.1f} mmHg · {p_inhg:.2f} inHg")
            else:  # wind
                w_v = w_ref.current_wind if (sp["is_now"] and w_ref) else sp["wind_kmh"]
                g_v = w_ref.current_wind_gust if (sp["is_now"] and w_ref and w_ref.current_wind_gust) else sp["wind_gust_kmh"]
                d_v = w_ref.current_wind_dir if (sp["is_now"] and w_ref) else sp["wind_dir_deg"]
                disp_w = g_v if sub_cur == "gust" else w_v
                lbl_hero_val.configure(text=f"{int(round(disp_w))} km/h")
                dir_s = wind_dir_label(d_v, lang)
                if is_en:
                    lbl_hero_sub.configure(
                        text=f"Speed {w_v} · Gusts {g_v} km/h · Dir {dir_s} · Max {day_fc.wind_max_kmh} km/h"
                    )
                else:
                    lbl_hero_sub.configure(
                        text=f"Gió {w_v} · Giật {g_v} km/h · Hướng {dir_s} · Tối đa {day_fc.wind_max_kmh} km/h"
                    )

        def _uv_banner_colors(severity: str) -> tuple[str, str, str]:
            if severity in ("extreme", "very_high", "high"):
                if st == "sans":
                    return ("#3E1D1B", "#C93B32", "#FDECEC") if p.is_dark else ("#FCECEC", "#BD261E", "#8F1D17")
                return ("#3D1E20", "#E5534B", "#FFDAD6") if p.is_dark else ("#FDECEC", "#D9382C", "#9E1F17")
            if severity == "caution":
                if st == "sans":
                    return ("#2C2721", "#B0895A", "#F3E8D8") if p.is_dark else ("#F6F1EA", "#8D6846", "#5D422B")
                return ("#382C18", "#E6A23C", "#FFE6B3") if p.is_dark else ("#FFF6E5", "#D98A26", "#8C520B")
            if st == "sans":
                return (p.field, p.border, p.ink)
            return ("#183322", "#3E9D5C", "#BCECC9") if p.is_dark else ("#EAF7EE", "#3E9D5C", "#1E6636")

        def _aqi_banner_colors(severity: str) -> tuple[str, str, str]:
            if severity in ("hazardous", "very_unhealthy", "unhealthy"):
                return _uv_banner_colors("high")
            if severity == "sensitive":
                return _uv_banner_colors("caution")
            if severity == "good":
                return _uv_banner_colors("safe")
            return (p.field, p.border, p.ink)

        def _fit_popup_geometry(reposition: bool = False) -> None:
            try:
                if not win.winfo_exists():
                    return
            except tk.TclError:
                return
            win.update_idletasks()
            wx, wy = self.root.winfo_x(), self.root.winfo_y()
            ww, wh = self.root.winfo_width(), self.root.winfo_height()
            hwnd = self._window_hwnd(self.root)
            wa_l, wa_t, wa_r, wa_b = get_work_area_for_rect(wx, wy, max(1, ww), max(1, wh), hwnd=hwnd)
            max_w = max(320, (wa_r - wa_l) - 20)
            max_h = max(280, (wa_b - wa_t) - 20)
            pop_w = min(max(462, win.winfo_reqwidth() + 2), max_w)
            pop_h = min(max(360, win.winfo_reqheight() + 18), max_h)
            if reposition:
                px = wx + max(0, (ww - pop_w) // 2) if ww > 50 else wx
                py = wy + wh + 6
                if py + pop_h > wa_b - 6:
                    py = wy - pop_h - 6
            else:
                px = win.winfo_x()
                py = win.winfo_y()
            px, py = clamp_rect_to_visible_work_area(px, py, pop_w, pop_h, hwnd=hwnd)
            win.geometry(f"{pop_w}x{pop_h}+{px}+{py}")

        def _refresh_segmented_ui() -> None:
            m_cur = state["metric"]
            sub_cur = state["sub_by_metric"][m_cur]
            opts: list[tuple[str, str]] | None = None
            info_bar = ""

            if m_cur == "aqi":
                aqi_alert_holder.pack(fill="x", pady=(2, 2), before=lbl_caption)
            else:
                aqi_alert_holder.pack_forget()

            if m_cur != "uv":
                seg_box.configure(
                    bg=seg_track_bg,
                    highlightbackground=p.border if st in ("sans", "serif") else seg_track_bg,
                )

            if m_cur == "temp":
                opts = [("actual", "Actual" if is_en else "Thực tế"), ("feels", "Feels Like" if is_en else "Cảm nhận")]
                cap_txt = (
                    ("Actual temperature." if sub_cur == "actual" else "Feels like (apparent temperature).")
                    if is_en
                    else ("Nhiệt độ thực tế." if sub_cur == "actual" else "Nhiệt độ cảm nhận.")
                )
            elif m_cur == "aqi":
                w_ref = self._last_weather
                day_fc_cur: DayForecast = state["fc"]
                day_off = (day_fc_cur.date_obj - self._active_now().date()).days
                opts = [("us_aqi", "US AQI"), ("pm25", "PM2.5 (µg/m³)")]
                if w_ref is not None:
                    cap_txt = aqi_accuracy_info(
                        w_ref.aqi_domain,
                        w_ref.aqi_grid_distance_km,
                        day_offset=day_off,
                        lang=lang,
                        source=str(getattr(w_ref, "aqi_source", "cams") or "cams"),
                        station_name=str(getattr(w_ref, "aqi_station_name", "") or ""),
                        station_time=str(getattr(w_ref, "aqi_station_time", "") or ""),
                        station_distance_km=getattr(w_ref, "aqi_station_distance_km", None),
                        attributions=list(getattr(w_ref, "aqi_attributions", []) or []),
                        stale=bool(getattr(w_ref, "aqi_stale", False)),
                    )["caption_line"]
                else:
                    cap_txt = aqi_accuracy_info("cams_global", None, day_offset=day_off, lang=lang)["caption_line"]
            elif m_cur == "uv":
                cap_txt = "Hourly ultraviolet index." if is_en else "Chỉ số tia cực tím (UV) theo giờ."
                info_bar = "0–2 Low · 3–5 Mod · 6–7 High · 8–10 V.High · 11+ Ext" if is_en else "0–2 Thấp · 3–5 TB · 6–7 Cao · 8–10 Rất cao · 11+ Cực cao"
            elif m_cur == "rain":
                opts = [("mm", "Rainfall (mm)" if is_en else "Lượng mưa (mm)"), ("prob", "Chance (%)" if is_en else "Khả năng (%)")]
                cap_txt = (
                    ("Hourly rainfall volume (mm)." if sub_cur == "mm" else "Hourly probability of precipitation (%).")
                    if is_en
                    else ("Lượng mưa theo từng giờ (mm)." if sub_cur == "mm" else "Xác suất xảy ra mưa theo giờ (%).")
                )
            elif m_cur == "humidity":
                opts = [("rh", "Humidity (%)" if is_en else "Độ ẩm (%)"), ("dew", "Dew Point" if is_en else "Điểm sương")]
                cap_txt = (
                    ("Relative humidity (%)." if sub_cur == "rh" else "Dew point temperature.")
                    if is_en
                    else ("Độ ẩm không khí tương đối (%)." if sub_cur == "rh" else "Nhiệt độ điểm sương theo giờ.")
                )
            elif m_cur == "visibility":
                cap_txt = "Estimated visibility distance (km)." if is_en else "Khoảng cách tầm nhìn ước tính theo giờ (km)."
                info_bar = "<4 km Poor · 4–10 km Mod · 10–20 km Good · >20 km Clear" if is_en else "<4 km Hạn chế · 4–10 km TB · 10–20 km Tốt · >20 km Rất rõ"
            elif m_cur == "pressure":
                opts = [("hpa", "hPa"), ("inhg", "inHg")] if is_en else [("hpa", "hPa"), ("mmhg", "mmHg")]
                cap_txt = (
                    "Mean sea-level atmospheric pressure."
                    if is_en
                    else "Áp suất khí quyển theo mực nước biển."
                )
            else:  # wind
                opts = [("speed", "Wind Speed" if is_en else "Tốc độ gió"), ("gust", "Gusts" if is_en else "Gió giật")]
                cap_txt = (
                    ("Sustained wind speed (dashed line: gusts)." if sub_cur == "speed" else "Peak hourly wind gusts (km/h).")
                    if is_en
                    else ("Tốc độ gió trung bình (nét đứt mảnh là gió giật)." if sub_cur == "speed" else "Tốc độ gió giật tối đa theo giờ (km/h).")
                )

            lbl_caption.configure(text=cap_txt)

            if opts is not None:
                seg_lbls[0].grid(row=0, column=0, columnspan=1, sticky="ew", padx=2)
                seg_lbls[1].grid(row=0, column=1, sticky="ew", padx=2)
                for idx_s, (key_s, text_s) in enumerate(opts):
                    sl = seg_lbls[idx_s]
                    is_act = sub_cur == key_s
                    sl.configure(
                        text=text_s,
                        font=("Segoe UI", 9, "bold"),
                        pady=5,
                        wraplength=0,
                        bg=seg_active_bg if is_act else seg_track_bg,
                        fg=seg_active_fg if is_act else seg_idle_fg,
                        cursor="hand2",
                    )
                    sl.bind("<Button-1>", lambda _e, sk=key_s: _switch_sub_mode(sk))
            else:
                seg_lbls[1].grid_remove()
                seg_lbls[0].grid(row=0, column=0, columnspan=2, sticky="ew", padx=2)
                seg_lbls[0].configure(
                    text=info_bar,
                    font=("Segoe UI", 8),
                    pady=4,
                    wraplength=416,
                    bg=seg_track_bg,
                    fg=p.muted,
                    cursor="arrow",
                )
                seg_lbls[0].unbind("<Button-1>")

        def _rebuild_chart_and_controls(allow_fit: bool = True) -> None:
            day_fc: DayForecast = state["fc"]
            if not getattr(win, "_is_dragging", False):
                state["hour_f"] = _default_hour_for(day_fc)
            now_dt_cur = self._active_now()
            state["last_now_min"] = (now_dt_cur.date(), now_dt_cur.hour, now_dt_cur.minute)
            m_cur = state["metric"]
            sub_cur = state["sub_by_metric"][m_cur]
            u_cur = "F" if str(self.cfg.get("temp_unit", "C")).strip().upper() == "F" else "C"
            btn_unit.configure(text=f"°{u_cur}")
            btn_ref.configure(text="↻")
            _refresh_metric_btn_images()
            d_wd = day_abbr_for_lang(day_fc.date_obj, day_fc.weekday, lang)
            city_cur = format_city_name(self._last_weather.city if self._last_weather else "", lang)
            lbl_hdr_title.configure(text=f"{city_cur} · {d_wd} {day_fc.date_obj.strftime('%d/%m/%Y')}")
            win.title(f"{w_title_pfx} {city_cur} — {d_wd} {day_fc.date_obj.strftime('%d/%m/%Y')}")

            nh = _now_hour_for(day_fc)
            cur_ovr: float | None = None
            w_ref = self._last_weather
            if nh is not None and w_ref is not None:
                if m_cur == "temp":
                    raw_t = (w_ref.current_feels_like_exact if sub_cur == "feels" else w_ref.current_temp_exact)
                    if raw_t is None:
                        raw_t = float(w_ref.current_feels_like if sub_cur == "feels" else w_ref.current_temp)
                    cur_ovr = (raw_t * 9.0 / 5.0 + 32.0) if u_cur == "F" else raw_t
                elif m_cur == "aqi":
                    if sub_cur == "pm25":
                        if w_ref.current_pm2_5 is not None:
                            cur_ovr = float(w_ref.current_pm2_5)
                    elif w_ref.current_us_aqi is not None:
                        cur_ovr = float(w_ref.current_us_aqi)
                elif m_cur == "uv":
                    if w_ref.current_uv > 0:
                        cur_ovr = float(w_ref.current_uv)
                elif m_cur == "rain":
                    cur_ovr = float(w_ref.today_rain_prob if sub_cur == "prob" else w_ref.current_precip_mm)
                elif m_cur == "humidity":
                    if sub_cur == "dew":
                        if w_ref.current_dew_point is not None:
                            cur_ovr = (w_ref.current_dew_point * 9.0 / 5.0 + 32.0) if u_cur == "F" else float(w_ref.current_dew_point)
                    else:
                        cur_ovr = float(w_ref.current_humidity)
                elif m_cur == "visibility":
                    if w_ref.current_visibility_km is not None:
                        cur_ovr = float(w_ref.current_visibility_km)
                elif m_cur == "pressure":
                    if w_ref.current_pressure_hpa is not None:
                        p_h = float(w_ref.current_pressure_hpa)
                        cur_ovr = round(p_h * 0.750062, 1) if sub_cur == "mmhg" else (round(p_h * 0.02953, 2) if sub_cur == "inhg" else p_h)
                else:
                    cur_ovr = float(w_ref.current_wind_gust if sub_cur == "gust" else w_ref.current_wind)

            chart_im, metrics = render_weather_chart_base(
                day_fc,
                metric=m_cur,
                sub_mode=sub_cur,
                unit=u_cur,
                lang=lang,
                is_dark=p.is_dark,
                now_hour=nh,
                current_override=cur_ovr,
                width=int(state["chart_w"]),
                height=int(state["chart_h"]),
                scale=4,
                bg_hex=p.card,
                style=st,
                accent_hex=p.accent,
                ink_hex=p.ink,
                muted_hex=p.muted,
            )
            state["metrics_obj"] = metrics
            next_pt0 = getattr(day_fc, "next_hour_0", None)
            state["uv_info"] = (
                analyze_uv_harm_window(metrics.points, lang=lang, next_hour_0=next_pt0)
                if m_cur == "uv"
                else None
            )
            state["aqi_info"] = (
                analyze_aqi_harm_window(metrics.points, sub_mode="us_aqi", lang=lang, next_hour_0=next_pt0)
                if m_cur == "aqi"
                else None
            )
            tk_chart = ImageTk.PhotoImage(chart_im, master=win)

            dot_outer = p.card if p.is_dark else "#FFFFFF"
            dot_ring = "#FFFFFF" if p.is_dark else (p.ink if st == "sans" else p.accent)
            dot_core = (p.card if st == "sans" else p.accent) if p.is_dark else "#FFFFFF"
            scrub_dot_im = render_scrubber_dot(
                size=25,
                outer_hex=dot_outer,
                ring_hex=dot_ring,
                core_hex=dot_core,
                is_dark=p.is_dark,
                scale=4,
            )
            scrub_dot_tk = ImageTk.PhotoImage(scrub_dot_im, master=win)

            from tkinter import font as _tkf

            chip_font = ("Segoe UI", 8, "bold")
            chip_f_obj = _tkf.Font(root=win, font=chip_font)
            now_chip_lbl = "Now" if is_en else "Hiện tại"
            chip_w_time = max(48, chip_f_obj.measure("23:59") + 16)
            chip_w_now = max(62, chip_f_obj.measure(now_chip_lbl) + 16)
            chip_h = max(18, min(22, chip_f_obj.metrics("linespace") + 3))
            chip_r = max(2, min(chip_h // 2, pill_r))
            chip_time_tk = ImageTk.PhotoImage(
                render_rounded_pill(chip_w_time, chip_h, chip_r, p.accent, scale=4), master=win
            )
            chip_now_tk = ImageTk.PhotoImage(
                render_rounded_pill(chip_w_now, chip_h, chip_r, p.accent, scale=4), master=win
            )
            state["chip_w_time"] = chip_w_time
            state["chip_w_now"] = chip_w_now
            state["chip_time_tk"] = chip_time_tk
            state["chip_now_tk"] = chip_now_tk

            chart_canvas.delete("all")
            chart_canvas._chart_img_ref = tk_chart  # type: ignore[attr-defined]
            chart_canvas._scrub_refs = (scrub_dot_tk, chip_time_tk, chip_now_tk)  # type: ignore[attr-defined]
            chart_canvas.create_image(0, 0, anchor="nw", image=tk_chart)

            guide_c = p.muted
            chip_fg = p.accent_fg
            chart_canvas.create_line(0, 0, 0, 0, fill=guide_c, width=1, tags="scrub_line")
            chart_canvas.create_image(0, 0, image=scrub_dot_tk, anchor="center", tags="scrub_dot")
            chart_canvas.create_image(0, 0, image=chip_time_tk, anchor="center", tags="scrub_chip")
            chart_canvas.create_text(0, 0, text="", fill=chip_fg, font=chip_font, tags="scrub_txt")

            _refresh_segmented_ui()
            _update_scrubber_and_hero(state["hour_f"])
            if allow_fit and state.get("popup_ready") and not state.get("user_resized"):
                _fit_popup_geometry(reposition=False)

        def _cancel_wx_resize_timer() -> None:
            aid = state.get("resize_after_id")
            if aid is not None:
                state["resize_after_id"] = None
                try:
                    win.after_cancel(aid)
                except Exception:
                    pass

        def _on_wx_chart_resize(event: tk.Event) -> None:
            if not state.get("popup_ready") or self._closing or self._exiting:
                return
            nw = int(getattr(event, "width", 0))
            nh = int(getattr(event, "height", 0))
            if nw < 320 or nh < 150:
                return
            if abs(nw - int(state["chart_w"])) < 6 and abs(nh - int(state["chart_h"])) < 6:
                return
            state["user_resized"] = True
            _cancel_wx_resize_timer()

            def _apply_wx_resize(target_w: int = nw, target_h: int = nh) -> None:
                state["resize_after_id"] = None
                if self._closing or self._exiting:
                    return
                try:
                    if not win.winfo_exists():
                        return
                except tk.TclError:
                    return
                # Read latest live container size to stay strictly inside bounds (no feedback loop)
                cur_w = max(320, int(chart_wrap.winfo_width() or target_w))
                cur_h = max(150, int(chart_wrap.winfo_height() or target_h))
                if abs(cur_w - int(state["chart_w"])) < 6 and abs(cur_h - int(state["chart_h"])) < 6:
                    return
                state["chart_w"] = cur_w
                state["chart_h"] = cur_h
                chart_canvas.configure(width=cur_w, height=cur_h)
                _rebuild_chart_and_controls(allow_fit=False)

            state["resize_after_id"] = win.after(70, _apply_wx_resize)

        chart_wrap.bind("<Configure>", _on_wx_chart_resize)
        def _cancel_wx_timers() -> None:
            for k_aid in ("resize_after_id", "tick_after_id"):
                aid = state.get(k_aid)
                if aid is not None:
                    state[k_aid] = None
                    try:
                        win.after_cancel(aid)
                    except Exception:
                        pass

        def _cleanup_wx_popup(e: tk.Event) -> None:
            if e.widget is not win:
                return
            _cancel_wx_timers()
            for w_ref in (btn_metric_menu, btn_aqi_info, lbl_hero_icon, chart_canvas):
                for r_attr in ("_pill_refs", "_icon_refs", "_icon_ref", "_chart_img_ref", "_scrub_refs"):
                    if hasattr(w_ref, r_attr):
                        setattr(w_ref, r_attr, None)
            for _d_obj, p_lbl in day_pills:
                if hasattr(p_lbl, "_pill_refs"):
                    p_lbl._pill_refs = None  # type: ignore[attr-defined]
            day_pills.clear()
            for _w_idx, w_lbl in week_switch_pills:
                if hasattr(w_lbl, "_pill_refs"):
                    w_lbl._pill_refs = None  # type: ignore[attr-defined]
            week_switch_pills.clear()
            state["chip_time_tk"] = None
            state["chip_now_tk"] = None
            state["metrics_obj"] = None
            state["last_aqi_ctx"] = None
            for attr in (
                "_weather_state",
                "_cancel_resize_timer_fn",
                "_rebuild_chart_fn",
                "_switch_week_fn",
                "_week_switch_pills",
                "_refresh_live_fn",
                "_open_aqi_details_fn",
                "_aqi_info_btn",
                "_chart_wrap",
                "_chart_canvas",
            ):
                if hasattr(win, attr):
                    setattr(win, attr, None)

        win.bind("<Destroy>", _cleanup_wx_popup, add="+")
        win._cancel_resize_timer_fn = _cancel_wx_resize_timer  # type: ignore[attr-defined]
        win._rebuild_chart_fn = _rebuild_chart_and_controls  # type: ignore[attr-defined]

        def _switch_metric(mk: str) -> None:
            _close_metric_menu()
            if state["metric"] == mk:
                return
            state["metric"] = mk
            _save_popup_prefs()
            _rebuild_chart_and_controls()

        def _switch_sub_mode(sk: str) -> None:
            mk = state["metric"]
            if state["sub_by_metric"].get(mk) == sk:
                return
            state["sub_by_metric"][mk] = sk
            _save_popup_prefs()
            _rebuild_chart_and_controls()

        def _switch_week(wi: int) -> None:
            if not (0 <= wi < len(week_lists)):
                return
            if state["week_idx"] == wi:
                return
            state["week_idx"] = wi
            for idx_w, w_lbl in week_switch_pills:
                _style_pill_widget(w_lbl, idx_w == wi, w_pad=10, h_px=22, rad=day_r)
            cur_list = week_lists[wi]
            if cur_list and not any(d.date_obj == state["fc"].date_obj for d in cur_list):
                target_df = cur_list[0]
                state["fc"] = target_df
                state["hour_f"] = _default_hour_for(target_df)
                self._detail_key = ("weather", target_df.date_obj)
                self.selected_weather_date = target_df.date_obj
                self._redraw_from_state()
            _populate_day_strip()
            _rebuild_chart_and_controls()

        win._switch_week_fn = _switch_week  # type: ignore[attr-defined]
        win._week_switch_pills = week_switch_pills  # type: ignore[attr-defined]

        def _select_day(df: DayForecast) -> None:
            state["fc"] = df
            state["hour_f"] = _default_hour_for(df)
            self._detail_key = ("weather", df.date_obj)
            self.selected_weather_date = df.date_obj
            for d_obj, p_lbl in day_pills:
                _style_pill_widget(p_lbl, d_obj == df.date_obj, w_pad=8, h_px=24, rad=day_r)
            self._redraw_from_state()
            _rebuild_chart_and_controls()

        def _snap_to_default() -> None:
            df = state["fc"]
            state["hour_f"] = _default_hour_for(df)
            _update_scrubber_and_hero(state["hour_f"])

        def _on_scrub_event(event: tk.Event, dragging: bool = True) -> None:
            metrics = state.get("metrics_obj")
            if metrics is None:
                return
            win._is_dragging = dragging  # type: ignore[attr-defined]
            raw_h = metrics.x_to_hour(event.x)
            if metrics.now_hour is not None and abs(raw_h - metrics.now_hour) < 0.25:
                hf = metrics.now_hour
            else:
                hf = round(raw_h * 60.0) / 60.0
            state["hour_f"] = max(0.0, min(MAX_SCRUB_HOUR, hf))
            _update_scrubber_and_hero(state["hour_f"])

        def _on_scrub_release(_event: tk.Event | None = None) -> None:
            win._is_dragging = False  # type: ignore[attr-defined]
            _snap_to_default()

        chart_canvas.bind("<ButtonPress-1>", lambda e: _on_scrub_event(e, True))
        chart_canvas.bind("<B1-Motion>", lambda e: _on_scrub_event(e, True))
        chart_canvas.bind("<ButtonRelease-1>", _on_scrub_release)
        win.bind("<FocusOut>", lambda _e: _on_scrub_release() if getattr(win, "_is_dragging", False) else None)

        def _refresh_from_worker(new_fc: DayForecast) -> None:
            state["fc"] = new_fc
            if not getattr(win, "_is_dragging", False):
                state["hour_f"] = _default_hour_for(new_fc)
            _rebuild_chart_and_controls()

        win._refresh_live_fn = _refresh_from_worker  # type: ignore[attr-defined]

        _rebuild_chart_and_controls()

        def _tick_live_now() -> None:
            state["tick_after_id"] = None
            try:
                if not win.winfo_exists():
                    return
            except tk.TclError:
                return
            day_fc: DayForecast = state["fc"]
            now_dt = self._active_now()
            if day_fc.date_obj == now_dt.date() and not getattr(win, "_is_dragging", False):
                cur_key = (now_dt.date(), now_dt.hour, now_dt.minute)
                if cur_key != state.get("last_now_min"):
                    state["hour_f"] = _default_hour_for(day_fc)
                    _rebuild_chart_and_controls()
            state["tick_after_id"] = win.after(30_000, _tick_live_now)

        state["tick_after_id"] = win.after(30_000, _tick_live_now)

        _fit_popup_geometry(reposition=True)
        state["popup_ready"] = True
        self._reveal_popup_window(win)

    def _open_system_detail_popup(self, kind: str, expand_chart: bool = False) -> None:
        from tkinter import font as _tkf

        self._cancel_sys_chart_timer()
        self._cancel_sys_info_timer()
        th = self._active_theme
        p = self._dialog_palette(style_override=th.style, theme_override="dark" if th.is_dark else "light")
        st = "sans" if th.style in ("esl", "sans") else th.style
        lang = self._lang()
        is_en = lang == "en"
        titles = (
            {
                "ram": "Top RAM Usage",
                "cpu": "Top CPU Usage",
                "gpu": "GPU & Graphics Usage",
                "net": "Network Speed (Total)",
            }
            if is_en
            else {
                "ram": "Ứng dụng đang dùng RAM",
                "cpu": "Ứng dụng đang dùng CPU",
                "gpu": "Ứng dụng đang dùng GPU",
                "net": "Tốc độ mạng (Toàn máy)",
            }
        )
        title_txt = titles.get(kind, "System" if is_en else "Tiến trình hệ thống")
        chart_lbl_show = "60s Chart" if is_en else "Biểu đồ 60s"
        chart_lbl_hide = "Show Info" if is_en else "Xem thông tin"
        refresh_lbl = "Refresh" if is_en else "Làm mới"
        info_cadence_ms = {"net": 1500, "ram": 2500, "cpu": 3000, "gpu": 4000}.get(kind, 3000)

        win = self._create_popup_window(title_txt, 540, 380, resizable=True, min_w=460, min_h=320)
        self._detail_key = ("sys", kind)
        self._sys_chart_expanded = bool(expand_chart)
        win._popup_style_key = (th.style, th.is_dark, lang)  # type: ignore[attr-defined]
        win._sys_chart_expanded = self._sys_chart_expanded  # type: ignore[attr-defined]
        win._sys_chart_tick_count = 0  # type: ignore[attr-defined]
        win._sys_info_tick_count = 0  # type: ignore[attr-defined]
        win._proc_scan_count = 0  # type: ignore[attr-defined]
        win._sys_user_resized = False  # type: ignore[attr-defined]
        win._sys_resize_after_id = None  # type: ignore[attr-defined]
        win._sys_last_chart_size = (0, 0)  # type: ignore[attr-defined]
        scan_in_flight = [False]
        win._scan_in_flight_ref = scan_in_flight  # type: ignore[attr-defined]

        # Measure real font widths at current DPI / tk scaling so nothing ever clips
        f_title = _tkf.Font(root=win, font=("Segoe UI", 11, "bold"))
        f_btn = _tkf.Font(root=win, font=("Segoe UI", 8, "bold"))
        btn_chart_w = max(f_btn.measure(chart_lbl_show), f_btn.measure(chart_lbl_hide)) + 26
        btn_ref_w = f_btn.measure(refresh_lbl) + 24
        title_w = f_title.measure(title_txt) + 12
        single_row_need = title_w + btn_chart_w + btn_ref_w + 56
        pop_w = max(540, min(660, single_row_need))
        wrap_buttons = single_row_need > 660

        shell = tk.Frame(win, bg=p.shell, padx=10, pady=10)
        shell.pack(fill="both", expand=True)
        card = tk.Frame(shell, bg=p.card, highlightbackground=p.border, highlightthickness=1)
        card.pack(fill="both", expand=True)

        header = tk.Frame(card, bg=p.card, padx=14, pady=10)
        header.pack(fill="x")
        lbl_title = tk.Label(
            header,
            text=title_txt,
            font=("Segoe UI", 11, "bold"),
            fg=p.accent,
            bg=p.card,
            anchor="w",
        )
        if wrap_buttons:
            lbl_title.pack(side="top", fill="x", anchor="w", pady=(0, 6))
            btn_bar = tk.Frame(header, bg=p.card)
            btn_bar.pack(side="top", fill="x")
        else:
            lbl_title.pack(side="left", fill="x", expand=True)
            btn_bar = tk.Frame(header, bg=p.card)
            btn_bar.pack(side="right")

        btn_refresh_ref: list[tk.Label] = []
        btn_chart_ref: list[tk.Label] = []

        def _fit_sys_popup() -> None:
            try:
                if not win.winfo_exists():
                    return
            except tk.TclError:
                return
            if getattr(win, "_sys_user_resized", False):
                return
            win.update_idletasks()
            hwnd = self._window_hwnd(self.root)
            req_w = max(pop_w, win.winfo_reqwidth() + 4)
            req_h = max(380, win.winfo_reqheight() + 24)
            wx, wy = self.root.winfo_x(), self.root.winfo_y()
            ww, wh = self.root.winfo_width(), self.root.winfo_height()
            wa_l, wa_t, wa_r, wa_b = get_work_area_for_rect(wx, wy, max(1, ww), max(1, wh), hwnd=hwnd)
            pw = min(req_w, max(460, wa_r - wa_l - 20))
            ph = min(req_h, max(320, wa_b - wa_t - 20))
            px, py = clamp_rect_to_visible_work_area(win.winfo_x(), win.winfo_y(), pw, ph, hwnd=hwnd)
            win.geometry(f"{pw}x{ph}+{px}+{py}")

        tk.Frame(card, bg=p.divider, height=1).pack(fill="x", padx=14)

        # Full-height 60s sparkline container (replaces Info view completely when expanded)
        chart_frame = tk.Frame(card, bg=p.card, padx=14, pady=10)
        chart_lbl = tk.Label(chart_frame, bg=p.card, bd=0, highlightthickness=0)
        chart_lbl.pack(fill="both", expand=True)

        body_wrap = tk.Frame(card, bg=p.card)
        body_wrap.pack(fill="both", expand=True)
        body = tk.Text(
            body_wrap,
            wrap="word",
            bg=p.card,
            fg=p.ink,
            font=("Consolas", 9),
            bd=0,
            padx=14,
            pady=10,
            height=11 if kind != "net" else 10,
            highlightthickness=0,
        )
        body.pack(fill="both", expand=True)
        body.tag_configure("hdr", font=("Segoe UI", 9, "bold"), foreground=p.accent)
        body.tag_configure("note", font=("Segoe UI", 9), foreground=p.muted)
        body.tag_configure("big", font=("Segoe UI", 13, "bold"), foreground=p.ink)
        body.tag_configure("down", font=("Segoe UI", 12, "bold"), foreground="#2563EB" if not p.is_dark else "#60A5FA")
        body.tag_configure("up", font=("Segoe UI", 12, "bold"), foreground="#059669" if not p.is_dark else "#34D399")
        body.tag_configure("stat_lbl", font=("Segoe UI", 9), foreground=p.muted)
        body.tag_configure("stat_val", font=("Consolas", 9, "bold"), foreground=p.ink)
        body.tag_configure("err", font=("Segoe UI", 9), foreground=p.danger_fg)
        win._body_wrap = body_wrap  # type: ignore[attr-defined]
        win._chart_frame = chart_frame  # type: ignore[attr-defined]
        win._body_text = body  # type: ignore[attr-defined]

        def _cancel_sys_resize_timer() -> None:
            aid = getattr(win, "_sys_resize_after_id", None)
            if aid is not None:
                win._sys_resize_after_id = None  # type: ignore[attr-defined]
                try:
                    win.after_cancel(aid)
                except Exception:
                    pass

        def _render_chart_only(force_size: tuple[int, int] | None = None) -> None:
            if self._closing or self._exiting or not self._sys_chart_expanded:
                return
            try:
                if not win.winfo_exists():
                    self._cancel_sys_chart_timer()
                    return
            except tk.TclError:
                self._cancel_sys_chart_timer()
                return
            samples = self.sys_monitor.get_history(window_sec=60.0)
            latest_s = self.sys_monitor.latest() or self._last_stats
            gpu_avail = bool(latest_s is not None and latest_s.gpu_pct is not None)
            if force_size is not None:
                cw, ch = force_size
            else:
                fw = int(chart_frame.winfo_width()) if chart_frame.winfo_ismapped() else 0
                fh = int(chart_frame.winfo_height()) if chart_frame.winfo_ismapped() else 0
                cw = max(360, fw - 30) if fw >= 100 else max(460, pop_w - 50)
                ch = max(190, fh - 22) if fh >= 100 else 255
            win._sys_last_chart_size = (cw, ch)  # type: ignore[attr-defined]
            img = render_system_sparkline(
                kind,
                samples,
                width=cw,
                height=ch,
                style=st,
                is_dark=p.is_dark,
                lang=lang,
                gpu_available=gpu_avail,
            )
            tk_img = ImageTk.PhotoImage(img, master=win)
            chart_lbl._chart_ref = tk_img  # type: ignore[attr-defined]
            chart_lbl.configure(image=tk_img)
            win._sys_chart_tick_count = int(getattr(win, "_sys_chart_tick_count", 0)) + 1  # type: ignore[attr-defined]

        def _on_sys_chart_configure(event: tk.Event) -> None:
            if self._closing or self._exiting or not self._sys_chart_expanded:
                return
            fw = int(getattr(event, "width", 0))
            fh = int(getattr(event, "height", 0))
            if fw < 100 or fh < 100:
                return
            target_w = max(360, fw - 30)
            target_h = max(190, fh - 22)
            last_w, last_h = getattr(win, "_sys_last_chart_size", (0, 0))
            if abs(target_w - last_w) < 6 and abs(target_h - last_h) < 6:
                return
            if last_w > 0:
                win._sys_user_resized = True  # type: ignore[attr-defined]
            _cancel_sys_resize_timer()

            def _apply_sys_resize() -> None:
                win._sys_resize_after_id = None  # type: ignore[attr-defined]
                if self._closing or self._exiting or not self._sys_chart_expanded or self._detail_win is not win:
                    return
                try:
                    if not win.winfo_exists():
                        return
                except tk.TclError:
                    return
                cw_now = max(360, int(chart_frame.winfo_width()) - 30)
                ch_now = max(190, int(chart_frame.winfo_height()) - 22)
                lw_now, lh_now = getattr(win, "_sys_last_chart_size", (0, 0))
                if abs(cw_now - lw_now) < 6 and abs(ch_now - lh_now) < 6:
                    return
                _render_chart_only(force_size=(cw_now, ch_now))

            win._sys_resize_after_id = win.after(60, _apply_sys_resize)  # type: ignore[attr-defined]

        chart_frame.bind("<Configure>", _on_sys_chart_configure)
        win._cancel_sys_resize_timer_fn = _cancel_sys_resize_timer  # type: ignore[attr-defined]
        win._render_chart_fn = _render_chart_only  # type: ignore[attr-defined]

        def _schedule_chart_tick() -> None:
            self._cancel_sys_chart_timer()
            if self._closing or self._exiting or not self._sys_chart_expanded:
                return
            try:
                if not win.winfo_exists():
                    return
            except tk.TclError:
                return

            def _tick() -> None:
                self._sys_chart_after_id = None
                if (
                    self._closing
                    or self._exiting
                    or not self._is_visible
                    or not self._sys_chart_expanded
                    or self._detail_win is not win
                ):
                    return
                try:
                    if not win.winfo_exists():
                        return
                except tk.TclError:
                    return
                _render_chart_only()
                _schedule_chart_tick()

            self._sys_chart_after_id = self._after(2000, _tick)

        def _schedule_info_tick() -> None:
            self._cancel_sys_info_timer()
            if self._closing or self._exiting or self._sys_chart_expanded:
                return
            try:
                if not win.winfo_exists():
                    return
            except tk.TclError:
                return

            def _info_tick() -> None:
                self._sys_info_after_id = None
                if (
                    self._closing
                    or self._exiting
                    or not self._is_visible
                    or self._sys_chart_expanded
                    or self._detail_win is not win
                ):
                    return
                try:
                    if not win.winfo_exists():
                        return
                except tk.TclError:
                    return
                _load(silent=True)
                _schedule_info_tick()

            self._sys_info_after_id = self._after(info_cadence_ms, _info_tick)

        def _set_chart_expanded(expanded: bool) -> None:
            self._sys_chart_expanded = bool(expanded)
            win._sys_chart_expanded = self._sys_chart_expanded  # type: ignore[attr-defined]
            if btn_chart_ref:
                btn_chart_ref[0].configure(text=chart_lbl_hide if self._sys_chart_expanded else chart_lbl_show)
            if self._sys_chart_expanded:
                self._cancel_sys_info_timer()
                body_wrap.pack_forget()
                chart_frame.pack(fill="both", expand=True)
                _render_chart_only()
                _schedule_chart_tick()
            else:
                self._cancel_sys_chart_timer()
                _cancel_sys_resize_timer()
                chart_frame.pack_forget()
                body_wrap.pack(fill="both", expand=True)
                _load(silent=True)
                _schedule_info_tick()
            _fit_sys_popup()

        def _toggle_chart() -> None:
            _set_chart_expanded(not self._sys_chart_expanded)

        def _render_net_summary() -> None:
            try:
                y_prev = float(body.yview()[0])
            except Exception:
                y_prev = 0.0
            stats = self.sys_monitor.latest() or self._last_stats
            down_bps = getattr(stats, "net_down_bytes_per_sec", None) if stats is not None else None
            up_bps = getattr(stats, "net_up_bytes_per_sec", None) if stats is not None else None
            down_s = format_net_speed(down_bps, lang=lang)
            up_s = format_net_speed(up_bps, lang=lang)

            net_hist = self.sys_monitor.get_history(window_sec=60.0)
            net_st = compute_sparkline_stats("net", net_hist)
            d_info = net_st.get("down") or {}
            u_info = net_st.get("up") or {}
            d_avg_s = format_net_speed(d_info.get("avg"), lang=lang) if d_info.get("avg") is not None else "--"
            d_pk_s = format_net_speed(d_info.get("peak"), lang=lang) if d_info.get("peak") is not None else "--"
            u_avg_s = format_net_speed(u_info.get("avg"), lang=lang) if u_info.get("avg") is not None else "--"
            u_pk_s = format_net_speed(u_info.get("peak"), lang=lang) if u_info.get("peak") is not None else "--"
            lbl_avg = "60s Avg" if is_en else "TB 60s"
            lbl_peak = "60s Peak" if is_en else "Đỉnh 60s"

            body.configure(state="normal")
            body.delete("1.0", "end")
            body.insert(
                "end",
                ("Total machine traffic (all interfaces)\n\n" if is_en else "Tổng lưu lượng toàn máy (tất cả giao diện mạng)\n\n"),
                "hdr",
            )
            body.insert("end", f"↓  {'Download' if is_en else 'Tải xuống'}:  ", "note")
            body.insert("end", f"{down_s}\n", "down")
            body.insert("end", f"    {lbl_avg}: ", "stat_lbl")
            body.insert("end", f"{d_avg_s}   ", "stat_val")
            body.insert("end", f"{lbl_peak}: ", "stat_lbl")
            body.insert("end", f"{d_pk_s}\n\n", "stat_val")

            body.insert("end", f"↑  {'Upload' if is_en else 'Tải lên'}:      ", "note")
            body.insert("end", f"{up_s}\n", "up")
            body.insert("end", f"    {lbl_avg}: ", "stat_lbl")
            body.insert("end", f"{u_avg_s}   ", "stat_val")
            body.insert("end", f"{lbl_peak}: ", "stat_lbl")
            body.insert("end", f"{u_pk_s}\n\n", "stat_val")

            if down_bps is None and up_bps is None:
                body.insert(
                    "end",
                    (
                        "Waiting for the next network sample or no active network interface.\n"
                        if is_en
                        else "Đang chờ mẫu đo tiếp theo hoặc chưa phát hiện giao diện mạng hoạt động.\n"
                    ),
                    "note",
                )
            else:
                body.insert(
                    "end",
                    (
                        "Units use decimal SI (1 KB/s = 1,000 B/s). Per-app network breakdown is not estimated.\n"
                        if is_en
                        else "Đơn vị theo hệ thập phân SI (1 KB/s = 1.000 B/s). Không ước lượng lưu lượng theo từng ứng dụng.\n"
                    ),
                    "note",
                )
            body.configure(state="disabled")
            try:
                body.yview_moveto(y_prev)
            except Exception:
                pass
            win._sys_info_tick_count = int(getattr(win, "_sys_info_tick_count", 0)) + 1  # type: ignore[attr-defined]

        def _load(silent: bool = False) -> None:
            if kind == "net":
                _render_net_summary()
                if self._sys_chart_expanded:
                    _render_chart_only()
                return

            if scan_in_flight[0]:
                return
            scan_in_flight[0] = True

            if not silent:
                body.configure(state="normal")
                body.delete("1.0", "end")
                body.insert(
                    "end",
                    "Scanning running applications...\n" if is_en else "Đang quét các ứng dụng đang chạy...\n",
                    "note",
                )
                body.configure(state="disabled")
                if btn_refresh_ref:
                    btn_refresh_ref[0]._enabled = False  # type: ignore[attr-defined]
                    btn_refresh_ref[0].configure(fg=p.subtle, cursor="arrow")

            result_q: queue.SimpleQueue[tuple[str, list, object]] = queue.SimpleQueue()

            def _worker() -> None:
                win._proc_scan_count = int(getattr(win, "_proc_scan_count", 0)) + 1  # type: ignore[attr-defined]
                err_msg = ""
                rows = []
                extra = None
                try:
                    if kind == "ram":
                        rows = top_ram_processes(12)
                    elif kind == "cpu":
                        rows = top_cpu_processes(1.0, 12)
                    else:
                        nv_apps, win_apps = top_gpu_processes(12)
                        rows = nv_apps
                        extra = win_apps
                except Exception as exc:
                    err_msg = str(exc)
                result_q.put((err_msg, rows, extra))

            def _render_rows(err_msg: str, rows: list, extra: object) -> None:
                scan_in_flight[0] = False
                if self._closing or self._exiting or self._detail_win is not win:
                    return
                try:
                    if not win.winfo_exists():
                        return
                except tk.TclError:
                    return
                if btn_refresh_ref:
                    btn_refresh_ref[0]._enabled = True  # type: ignore[attr-defined]
                    btn_refresh_ref[0].configure(fg=p.ink, cursor="hand2")
                if self._sys_chart_expanded:
                    return

                try:
                    y_prev = float(body.yview()[0])
                except Exception:
                    y_prev = 0.0

                body.configure(state="normal")
                body.delete("1.0", "end")

                if err_msg:
                    body.insert(
                        "end",
                        ("Could not read process list.\n" if is_en else "Không đọc được danh sách tiến trình.\n"),
                        "err",
                    )
                    body.configure(state="disabled")
                    return

                if kind == "ram":
                    col_app = "Application" if is_en else "Ứng dụng"
                    body.insert("end", f"{col_app:<24} {'RAM':>9}  {'%':>5}\n", "hdr")
                    if not rows:
                        body.insert("end", "No data available.\n" if is_en else "Chưa có dữ liệu.\n", "note")
                    for r in rows:
                        cnt = f" ({r['count']})" if r["count"] > 1 else ""
                        name = (r["name"][:20] + cnt)[:24]
                        val = f"{r['mb']/1024:.2f} GB" if r["mb"] >= 1024 else f"{r['mb']:.0f} MB"
                        body.insert("end", f"{name:<24} {val:>9}  {r['pct']:>4.1f}%\n")
                elif kind == "cpu":
                    col_app = "Application" if is_en else "Ứng dụng"
                    body.insert("end", f"{col_app:<26} {'CPU %':>8}\n", "hdr")
                    if not rows:
                        body.insert(
                            "end",
                            "All processes are idle (< 0.1%).\n" if is_en else "Các tiến trình đều đang nhàn (< 0.1%).\n",
                            "note",
                        )
                    for r in rows:
                        cnt = f" ({r['count']})" if r["count"] > 1 else ""
                        name = (r["name"][:22] + cnt)[:26]
                        body.insert("end", f"{name:<26} {r['pct']:>7.1f}%\n")
                else:
                    latest_s = self.sys_monitor.latest() or self._last_stats
                    gpu_nm = latest_s.gpu_name if latest_s else "GPU"
                    if IS_WINDOWS:
                        hdr1 = f"1) Discrete GPU ({gpu_nm}):\n" if is_en else f"1) Card rời ({gpu_nm}):\n"
                        body.insert("end", hdr1, "hdr")
                        if not rows:
                            body.insert(
                                "end",
                                "  Idle (0 apps using discrete GPU).\n" if is_en else "  Đang nghỉ (0 ứng dụng dùng GPU rời).\n",
                                "note",
                            )
                        else:
                            for r in rows:
                                body.insert(
                                    "end",
                                    f"  {r['name'][:20]:<20} {r['pct']:>3}%  {r['vram_mb']:>4} MB ({r['type']})\n",
                                )
                        hdr2 = "\n2) All Windows GPUs (incl. integrated):\n" if is_en else "\n2) Toàn bộ GPU Windows (gồm onboard):\n"
                        body.insert("end", hdr2, "hdr")
                        if not extra:
                            body.insert(
                                "end",
                                "  No significant GPU activity.\n" if is_en else "  Không ghi nhận ứng dụng dùng GPU đáng kể.\n",
                                "note",
                            )
                        else:
                            for r in extra:
                                body.insert("end", f"  {r['name'][:26]:<26} {r['pct']:>5.1f}%\n")
                    else:
                        gpu_u = latest_s.gpu_pct if latest_s else None
                        u_str = f"{gpu_u}%" if gpu_u is not None else "N/A"
                        hdr1 = f"1) Windows Graphics ({gpu_nm}): {u_str}\n" if is_en else f"1) Chip đồ họa ({gpu_nm}): {u_str}\n"
                        body.insert("end", hdr1, "hdr")
                        hdr2 = "\n2) Top CPU/graphics processes:\n" if is_en else "\n2) Tiến trình tiêu thụ CPU/đồ họa cao:\n"
                        body.insert("end", hdr2, "hdr")
                        if not extra:
                            body.insert(
                                "end",
                                "  All processes are idle (< 0.1%).\n" if is_en else "  Các tiến trình đang nhàn (< 0.1%).\n",
                                "note",
                            )
                        else:
                            for r in extra:
                                body.insert("end", f"  {r['name'][:26]:<26} {r['pct']:>5.1f}%\n")

                body.configure(state="disabled")
                try:
                    body.yview_moveto(y_prev)
                except Exception:
                    pass
                win._sys_info_tick_count = int(getattr(win, "_sys_info_tick_count", 0)) + 1  # type: ignore[attr-defined]

            def _poll_scan() -> None:
                if self._closing or self._exiting or self._detail_win is not win:
                    scan_in_flight[0] = False
                    return
                try:
                    if not win.winfo_exists():
                        scan_in_flight[0] = False
                        return
                except tk.TclError:
                    scan_in_flight[0] = False
                    return
                try:
                    err_m, r_list, ex_obj = result_q.get_nowait()
                except queue.Empty:
                    self._after(25, _poll_scan)
                    return
                _render_rows(err_m, r_list, ex_obj)

            threading.Thread(target=_worker, daemon=True).start()
            self._after(25, _poll_scan)

        btn_ref = make_pill_button(
            btn_bar,
            refresh_lbl,
            lambda: _load(silent=False),
            bg=p.field,
            fg=p.ink,
            hover_bg=p.field_hover,
            parent_bg=p.card,
            pad_x=11,
            height=26,
            radius=8,
            font=("Segoe UI", 8, "bold"),
        )
        btn_ref.pack(side="right")
        btn_refresh_ref.append(btn_ref)

        btn_chart = make_pill_button(
            btn_bar,
            chart_lbl_hide if self._sys_chart_expanded else chart_lbl_show,
            _toggle_chart,
            bg=p.tonal_bg,
            fg=p.tonal_fg,
            hover_bg=p.tonal_hover,
            parent_bg=p.card,
            pad_x=11,
            height=26,
            radius=8,
            font=("Segoe UI", 8, "bold"),
        )
        chart_pill_h = int(btn_chart._pill_refs[0].height())  # type: ignore[attr-defined]
        chart_pill_w = max(
            int(btn_chart._pill_refs[0].width()),  # type: ignore[attr-defined]
            max(f_btn.measure(chart_lbl_show), f_btn.measure(chart_lbl_hide)) + 26,
        )
        chart_im_idle = make_rounded_rect_photo(btn_bar, chart_pill_w, chart_pill_h, 8, p.tonal_bg)
        chart_im_hover = make_rounded_rect_photo(btn_bar, chart_pill_w, chart_pill_h, 8, p.tonal_hover)
        btn_chart._pill_refs = (chart_im_idle, chart_im_hover)  # type: ignore[attr-defined]
        btn_chart.configure(image=chart_im_idle)
        btn_chart.pack(side="right", padx=(0, 6))
        btn_chart_ref.append(btn_chart)

        def _cleanup_sys_popup(e: tk.Event) -> None:
            if e.widget is not win:
                return
            _cancel_sys_resize_timer()
            if self._detail_win is win:
                self._cancel_sys_chart_timer()
                self._cancel_sys_info_timer()
            if hasattr(chart_lbl, "_chart_ref"):
                chart_lbl._chart_ref = None  # type: ignore[attr-defined]
            if hasattr(btn_chart, "_pill_refs"):
                btn_chart._pill_refs = None  # type: ignore[attr-defined]
            for attr in (
                "_toggle_chart_fn",
                "_chart_btn",
                "_refresh_btn",
                "_render_chart_fn",
                "_cancel_sys_resize_timer_fn",
                "_body_wrap",
                "_chart_frame",
                "_body_text",
                "_scan_in_flight_ref",
            ):
                if hasattr(win, attr):
                    setattr(win, attr, None)

        win.bind("<Destroy>", _cleanup_sys_popup, add="+")
        win._toggle_chart_fn = _toggle_chart  # type: ignore[attr-defined]
        win._chart_btn = btn_chart  # type: ignore[attr-defined]
        win._refresh_btn = btn_ref  # type: ignore[attr-defined]

        if self._sys_chart_expanded:
            _set_chart_expanded(True)
        else:
            _load(silent=False)
            _schedule_info_tick()
            _fit_sys_popup()
        self._reveal_popup_window(win)

    def _show_menu(self, event: tk.Event) -> None:
        try:
            self.menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.menu.grab_release()

    def _apply_z_order(self) -> None:
        """Keep widget behind open windows when always_on_top is False."""
        if not self._is_visible or self._closing or self._exiting:
            return
        if time.monotonic() < self._suppress_z_order_until:
            return
        topmost = bool(self.cfg.get("always_on_top", False))
        try:
            self.root.wm_attributes("-topmost", topmost)
        except Exception:
            pass
        if not IS_WINDOWS or _USER32 is None:
            if not topmost:
                has_popup = (
                    (self._detail_win is not None and self._detail_win.winfo_exists())
                    or (self._settings_win is not None and self._settings_win.winfo_exists())
                )
                if not has_popup:
                    try:
                        self.root.lower()
                    except Exception:
                        pass
            return
        try:
            hwnd = _USER32.GetAncestor(self.root.winfo_id(), GA_ROOT) or wintypes.HWND(self.root.winfo_id())
            flags = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
            if topmost:
                _USER32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags)
            else:
                _USER32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, flags)
                fg = _USER32.GetForegroundWindow()
                detail_hwnd = (
                    _USER32.GetAncestor(self._detail_win.winfo_id(), GA_ROOT)
                    if (self._detail_win is not None and self._detail_win.winfo_exists())
                    else None
                )
                settings_hwnd = (
                    _USER32.GetAncestor(self._settings_win.winfo_id(), GA_ROOT)
                    if (self._settings_win is not None and self._settings_win.winfo_exists())
                    else None
                )
                if fg != hwnd and fg != detail_hwnd and fg != settings_hwnd:
                    _USER32.SetWindowPos(hwnd, HWND_BOTTOM, 0, 0, 0, 0, flags)
        except Exception:
            pass

    def _z_order_watchdog(self) -> None:
        """Push widget behind other apps whenever foreground focus changes away."""
        if self._closing or self._exiting:
            return
        if not IS_WINDOWS or _USER32 is None:
            return
        try:
            if self._is_visible and time.monotonic() >= self._suppress_z_order_until and not self.cfg.get("always_on_top", False):
                fg = _USER32.GetForegroundWindow()
                if fg != self._last_fg:
                    self._last_fg = fg
                    self._apply_z_order()
        except Exception:
            pass
        self._after(800, self._z_order_watchdog)

    def _toggle_topmost(self) -> None:
        val = bool(self.var_topmost.get())
        self._update_config(lambda c: c.__setitem__("always_on_top", val), persist=True)
        self._apply_z_order()

    def _send_to_back(self) -> None:
        self._update_config(lambda c: c.__setitem__("always_on_top", False), persist=True)
        if hasattr(self, "var_topmost"):
            self.var_topmost.set(False)
        if not IS_WINDOWS or _USER32 is None:
            try:
                self.root.wm_attributes("-topmost", False)
            except Exception:
                pass
            self.root.lower()
            return
        try:
            hwnd = _USER32.GetAncestor(self.root.winfo_id(), GA_ROOT) or wintypes.HWND(self.root.winfo_id())
            flags = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
            self.root.wm_attributes("-topmost", False)
            _USER32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, flags)
            _USER32.SetWindowPos(hwnd, HWND_BOTTOM, 0, 0, 0, 0, flags)
        except Exception:
            self.root.lower()

    def _on_style_change(self) -> None:
        val = self.var_style.get()
        self._update_config(lambda c: c.__setitem__("style", val), persist=True)
        self._redraw_from_state()

    def _on_theme_change(self) -> None:
        val = self.var_theme.get()
        self._update_config(lambda c: c.__setitem__("theme", val), persist=True)
        self._redraw_from_state()

    def _on_align_change(self) -> None:
        val = self.var_align.get()
        self._update_config(lambda c: c.__setitem__("owner_align", val), persist=True)
        self._redraw_from_state()

    def _on_temp_unit_change(self) -> None:
        val = str(self.var_temp_unit.get() or "C").upper()
        self._update_config(lambda c: c.__setitem__("temp_unit", val), persist=True)
        self._redraw_from_state()
        if (
            self._detail_win is not None
            and self._detail_win.winfo_exists()
            and self._detail_key is not None
            and self._detail_key[0] == "weather"
            and self._last_weather is not None
        ):
            target_d = self._detail_key[1]
            fc_match = self._find_weather_day(self._last_weather, target_d)
            if fc_match is not None:
                self._open_weather_detail_popup(fc_match)

    def _on_language_change(self) -> None:
        val = "en" if str(self.var_lang.get()).lower() == "en" else "vi"
        self._update_config(lambda c: c.__setitem__("language", val), persist=True)
        self._sync_tray_state()
        self._build_menu()
        self._redraw_from_state()

    def _dialog_parent(self) -> tk.Tk | tk.Toplevel:
        if self._settings_win is not None and self._settings_win.winfo_exists():
            return self._settings_win
        return self.root

    def _dialog_palette(self, style_override: str | None = None, theme_override: str | None = None) -> DialogPalette:
        st = style_override or str(getattr(self, "_preview_style", None) or self.cfg.get("style", "serif"))
        tm = theme_override or str(getattr(self, "_preview_theme", None) or self.cfg.get("theme", "auto"))
        resolved = resolve_theme(tm, now=self._active_now(), style=st)
        return get_dialog_theme(st, is_dark=resolved.is_dark)

    def _default_media_dir(self) -> str:
        saved = str(self.cfg.get("last_media_dir") or "").strip()
        if saved and os.path.isdir(saved):
            return saved
        for cand in (
            os.path.expanduser("~/Pictures"),
            os.path.expanduser("~/Desktop"),
            os.path.expanduser("~/Downloads"),
            os.path.expanduser("~"),
        ):
            if os.path.isdir(cand):
                return cand
        return BASE_DIR

    def _open_image_picker_dialog(self, kind: str = "bg") -> None:
        is_en = self._lang() == "en"
        is_bg = kind == "bg"
        parent_w = self._dialog_parent()
        p = self._dialog_palette()

        win = tk.Toplevel(parent_w)
        win.withdraw()
        win.title(
            ("Widget Background, Framing & Tone" if is_en else "Nền Widget, Căn chỉnh & Âm bản")
            if is_bg
            else ("Header Logo & Position" if is_en else "Đổi logo & Vị trí")
        )
        win.configure(bg=p.shell)
        win.resizable(False, False)
        _set_window_icon(win, _active_icon_path(self.cfg))
        apply_modern_ttk_style(win, p)
        win.bind("<Escape>", lambda _e: win.destroy())

        outer = tk.Frame(win, bg=p.shell, padx=16, pady=14)
        outer.pack(fill="both", expand=True)

        card = tk.Frame(outer, bg=p.card, highlightbackground=p.border, highlightthickness=1, padx=14, pady=12)
        card.pack(fill="both", expand=True, pady=(0, 12))

        mode_map = (
            (
                {"default": "Default (Per style)", "custom": "Custom background"}
                if is_en
                else {"default": "Mặc định theo Style", "custom": "Cá nhân hóa ảnh nền"}
            )
            if is_bg
            else (
                {"widget_bg": "Default", "custom": "Custom circle", "none": "Hidden"}
                if is_en
                else {"widget_bg": "Mặc định", "custom": "Ảnh riêng", "none": "Ẩn icon"}
            )
        )
        mode_rev = {v: k for k, v in mode_map.items()}
        if is_bg:
            cur_mode_key = str(getattr(self, "_preview_bg_mode", None) or self._effective_bg_mode()).lower()
            if cur_mode_key not in mode_map:
                cur_mode_key = "default"
        else:
            cur_mode_key = str(getattr(self, "_preview_logo_mode", None) or self.cfg.get("logo_mode", "widget_bg")).lower()
            if cur_mode_key == "wallpaper" or cur_mode_key not in mode_map:
                cur_mode_key = "widget_bg"
        var_mode = tk.StringVar(value=mode_map[cur_mode_key])

        pos_map = (
            {
                "cover": "Fill center" if is_en else "Phủ giữa",
                "top": "Top focus" if is_en else "Canh trên",
                "bottom": "Bottom focus" if is_en else "Canh dưới",
                "left": "Left panel" if is_en else "Cột trái",
                "right": "Right panel" if is_en else "Cột phải",
                "bottom_right": "Bottom-right" if is_en else "Góc phải dưới",
            }
            if is_bg
            else {
                "before_title": "Left of title" if is_en else "Cạnh tên (Bên trái)",
                "after_title": "Right of title" if is_en else "Cạnh tên (Bên phải)",
                "far_left": "Top-left corner" if is_en else "Góc trái trên thanh tiêu đề",
                "far_right": "Top-right corner" if is_en else "Góc phải trên thanh tiêu đề",
            }
        )
        pos_rev = {v: k for k, v in pos_map.items()}
        if is_bg:
            cur_pos_key = str(getattr(self, "_preview_bg_pos", None) or self.cfg.get("bg_pos", "cover")).lower()
        else:
            cur_pos_key = str(getattr(self, "_preview_logo_pos", None) or self.cfg.get("logo_pos", "before_title")).lower()
        var_pos = tk.StringVar(value=pos_map.get(cur_pos_key, next(iter(pos_map.values()))))

        tone_map = {"original": "Original" if is_en else "Ảnh gốc", "negative": "Negative" if is_en else "Âm bản"}
        tone_rev = {v: k for k, v in tone_map.items()}
        cur_tone_key = str(getattr(self, "_preview_bg_tone", None) or self.cfg.get("bg_tone", "original")).lower()
        if cur_tone_key not in tone_map:
            cur_tone_key = "original"
        var_tone = tk.StringVar(value=tone_map[cur_tone_key])

        cur_zoom = float(
            getattr(self, "_preview_bg_zoom", None)
            if getattr(self, "_preview_bg_zoom", None) is not None
            else self.cfg.get("bg_zoom", 1.0)
        )
        cur_ox = float(
            getattr(self, "_preview_bg_offset_x", None)
            if getattr(self, "_preview_bg_offset_x", None) is not None
            else self.cfg.get("bg_offset_x", 0.0)
        )
        cur_oy = float(
            getattr(self, "_preview_bg_offset_y", None)
            if getattr(self, "_preview_bg_offset_y", None) is not None
            else self.cfg.get("bg_offset_y", 0.0)
        )
        cur_op = float(
            getattr(self, "_preview_bg_opacity", None)
            if getattr(self, "_preview_bg_opacity", None) is not None
            else self.cfg.get("bg_opacity", 0.55)
        )
        cur_op = max(0.15, min(1.0, cur_op))
        bg_frame_state = {"zoom": cur_zoom, "ox": cur_ox, "oy": cur_oy, "opacity": cur_op, "src_path": "", "src_img": None}

        cur_img_path = str(self.cfg.get("bg_image" if is_bg else "logo_path") or "").strip()
        var_path = tk.StringVar(value=cur_img_path)
        var_dir = tk.StringVar(value=self._default_media_dir())
        var_hide_logo = tk.BooleanVar(value=(not is_bg and cur_mode_key == "none"))

        tk.Label(
            card,
            text=(
                ("1. Background mode, tone & preset:" if is_en else "1. Chế độ nền, tông ảnh & vị trí:")
                if is_bg
                else ("1. Placement & icon visibility:" if is_en else "1. Vị trí & hiển thị icon trên thanh tiêu đề:")
            ),
            bg=p.card,
            fg=p.accent,
            font=("Segoe UI", 10, "bold"),
        ).pack(anchor="w", pady=(0, 6))
        top_row = tk.Frame(card, bg=p.card)
        top_row.pack(fill="x", pady=(0, 10))
        if is_bg:
            make_pill_dropdown(
                top_row,
                var_mode,
                values=list(mode_map.values()),
                palette=p,
                parent_bg=p.card,
                width_px=200,
                height=32,
            ).pack(side="left", padx=(0, 6))

        dd_tone = None
        if is_bg:
            dd_tone = make_pill_dropdown(
                top_row,
                var_tone,
                values=list(tone_map.values()),
                palette=p,
                parent_bg=p.card,
                width_px=106,
                height=32,
            )
            dd_tone.pack(side="left", padx=(0, 6))

        def _on_pos_preset(_opt=None) -> None:
            if is_bg:
                bg_frame_state["zoom"] = 1.0
                bg_frame_state["ox"] = 0.0
                bg_frame_state["oy"] = 0.0
                _update_preview()

        dd_pos = make_pill_dropdown(
            top_row,
            var_pos,
            values=list(pos_map.values()),
            palette=p,
            parent_bg=p.card,
            width_px=132 if is_bg else 250,
            height=32,
            command=_on_pos_preset if is_bg else None,
        )
        dd_pos.pack(side="left")

        if is_bg:
            info_title = "Quick background placement" if is_en else "Chức năng Vị trí ảnh nền"
            info_msg = (
                "• Best for transparent PNG stickers/emblems: quickly pins the graphic to Left panel, Right panel, Top, Bottom, or Bottom-right.\n\n"
                "• For full rectangular wallpapers: sets the initial edge anchor before cropping; you can simply drag on the canvas and use −/+ Zoom to frame freely."
                if is_en
                else "• Hữu ích nhất với ảnh PNG nền trong suốt (hoa văn, sticker): đặt nhanh hình sang Cột trái, Cột phải, Canh trên/dưới hoặc thu gọn ở Góc phải dưới.\n\n"
                "• Với ảnh nền chụp kín khung thông thường: chỉ chỉnh điểm neo mép ban đầu; bạn có thể kéo trực tiếp trên khung ảnh và bấm −/+ Zoom để căn tự do."
            )
            _make_crisp_info_button(
                top_row,
                title=info_title,
                message=info_msg,
                palette=p,
                parent_bg=p.card,
                size=24,
                ok_text="Got it" if is_en else "Đã hiểu",
            ).pack(side="left", padx=(6, 0))

        if not is_bg:
            make_modern_checkbox(
                top_row,
                text="Hide icon" if is_en else "Ẩn icon",
                variable=var_hide_logo,
                palette=p,
                parent_bg=p.card,
            ).pack(side="left", padx=(14, 0))
            _make_crisp_info_button(
                top_row,
                title="Header Logo" if is_en else "Logo trên thanh tiêu đề",
                message=(
                    "• Custom logo images are automatically cropped into a clean circle matching the header bar.\n\n"
                    "• Choose placement beside the widget title or in a corner, or check 'Hide icon' to remove it."
                    if is_en
                    else "• Ảnh logo riêng được tự động cắt gọn thành hình tròn vừa vặn trên thanh tiêu đề.\n\n"
                    "• Có thể đặt cạnh tên widget hoặc góc trái/phải; chọn 'Ẩn icon' nếu muốn giấu hoàn toàn biểu tượng."
                ),
                palette=p,
                parent_bg=p.card,
                size=24,
                ok_text="Got it" if is_en else "Đã hiểu",
            ).pack(side="left", padx=(8, 0))

        crop_canvas: tk.Canvas | None = None
        var_zoom_lbl = tk.StringVar()
        var_op_lbl = tk.StringVar()
        prev_lbl: tk.Label | None = None

        if is_bg:
            tk.Label(
                card,
                text=("2. Frame & align on widget canvas (drag to pan, scroll or -/+ to zoom):" if is_en else "2. Căn chỉnh vừa khung Widget (kéo ảnh để di chuyển, +/- để thu phóng):"),
                bg=p.card,
                fg=p.accent,
                font=("Segoe UI", 10, "bold"),
            ).pack(anchor="w", pady=(0, 6))

            cw_prev, ch_prev = 384, 179
            crop_wrap = tk.Frame(card, bg=p.card)
            crop_wrap.pack(fill="x", pady=(0, 8))
            crop_canvas = tk.Canvas(
                crop_wrap,
                width=cw_prev,
                height=ch_prev,
                bg=p.shell,
                highlightbackground=p.border,
                highlightthickness=1,
                bd=0,
                cursor="fleur",
            )
            crop_canvas.pack(side="left")

            ctrl_col = tk.Frame(crop_wrap, bg=p.card, padx=10)
            ctrl_col.pack(side="left", fill="y")

            tk.Label(
                ctrl_col,
                textvariable=var_zoom_lbl,
                bg=p.card,
                fg=p.ink,
                font=("Segoe UI", 10, "bold"),
                anchor="w",
            ).pack(anchor="w", pady=(2, 6))

            zoom_btns = tk.Frame(ctrl_col, bg=p.card)
            zoom_btns.pack(anchor="w", pady=(0, 8))

            def _nudge_zoom(delta: float) -> None:
                if mode_rev.get(var_mode.get(), "default") != "custom":
                    return
                bg_frame_state["zoom"] = max(0.4, min(3.0, round(float(bg_frame_state["zoom"]) + delta, 2)))
                _update_preview()

            def _nudge_opacity(delta: float) -> None:
                if mode_rev.get(var_mode.get(), "default") != "custom":
                    return
                bg_frame_state["opacity"] = max(0.15, min(1.0, round(float(bg_frame_state["opacity"]) + delta, 2)))
                _update_preview()

            def _reset_framing() -> None:
                bg_frame_state["zoom"] = 1.0
                bg_frame_state["ox"] = 0.0
                bg_frame_state["oy"] = 0.0
                bg_frame_state["opacity"] = 0.55
                var_pos.set(pos_map["cover"])
                _update_preview()

            for b_t, b_fn in (("−", lambda: _nudge_zoom(-0.1)), ("+", lambda: _nudge_zoom(0.1))):
                make_pill_button(
                    zoom_btns,
                    b_t,
                    b_fn,
                    bg=p.field,
                    fg=p.ink,
                    hover_bg=p.field_hover,
                    parent_bg=p.card,
                    pad_x=11,
                    height=26,
                    radius=8,
                    font=("Segoe UI", 11, "bold"),
                ).pack(side="left", padx=(0, 6))

            tk.Label(
                ctrl_col,
                textvariable=var_op_lbl,
                bg=p.card,
                fg=p.ink,
                font=("Segoe UI", 9, "bold"),
                anchor="w",
            ).pack(anchor="w", pady=(0, 4))

            op_btns = tk.Frame(ctrl_col, bg=p.card)
            op_btns.pack(anchor="w", pady=(0, 8))
            for b_t, b_fn in (("−", lambda: _nudge_opacity(-0.10)), ("+", lambda: _nudge_opacity(0.10))):
                make_pill_button(
                    op_btns,
                    b_t,
                    b_fn,
                    bg=p.field,
                    fg=p.ink,
                    hover_bg=p.field_hover,
                    parent_bg=p.card,
                    pad_x=11,
                    height=26,
                    radius=8,
                    font=("Segoe UI", 11, "bold"),
                ).pack(side="left", padx=(0, 6))

            make_pill_button(
                ctrl_col,
                "Reset" if is_en else "Đặt lại",
                _reset_framing,
                bg=p.tonal_bg,
                fg=p.tonal_fg,
                hover_bg=p.tonal_hover,
                parent_bg=p.card,
                pad_x=12,
                height=26,
                radius=8,
                font=("Segoe UI", 9, "bold"),
            ).pack(anchor="w")

            drag_origin = {"x": 0, "y": 0, "ox": 0.0, "oy": 0.0}

            def _drag_start(ev: tk.Event) -> None:
                if mode_rev.get(var_mode.get(), "default") != "custom":
                    return
                drag_origin["x"] = ev.x
                drag_origin["y"] = ev.y
                drag_origin["ox"] = float(bg_frame_state["ox"])
                drag_origin["oy"] = float(bg_frame_state["oy"])

            def _drag_move(ev: tk.Event) -> None:
                if mode_rev.get(var_mode.get(), "default") != "custom":
                    return
                dx_n = (ev.x - drag_origin["x"]) / (cw_prev * 0.5)
                dy_n = (ev.y - drag_origin["y"]) / (ch_prev * 0.5)
                bg_frame_state["ox"] = max(-1.5, min(1.5, drag_origin["ox"] + dx_n))
                bg_frame_state["oy"] = max(-1.5, min(1.5, drag_origin["oy"] + dy_n))
                _update_preview()

            def _wheel_zoom(ev: tk.Event) -> None:
                if mode_rev.get(var_mode.get(), "default") != "custom" or not getattr(ev, "delta", 0):
                    return
                _nudge_zoom(0.1 if ev.delta > 0 else -0.1)

            crop_canvas.bind("<ButtonPress-1>", _drag_start)
            crop_canvas.bind("<B1-Motion>", _drag_move)
            crop_canvas.bind("<MouseWheel>", _wheel_zoom)

        tk.Label(
            card,
            text=(
                ("3. Custom background image:" if is_en else "3. Chọn ảnh nền cá nhân:")
                if is_bg
                else ("2. Custom logo image:" if is_en else "2. Chọn ảnh logo riêng:")
            ),
            bg=p.card,
            fg=p.accent,
            font=("Segoe UI", 10, "bold"),
        ).pack(anchor="w", pady=(0, 6))

        def _browse_from(init_dir: str | None = None) -> None:
            start_d = (init_dir or var_dir.get() or self._default_media_dir()).strip()
            if not os.path.isdir(start_d):
                start_d = self._default_media_dir()
            picked = filedialog.askopenfilename(
                parent=win,
                initialdir=start_d,
                title=("Choose image" if is_en else "Chọn file ảnh"),
                filetypes=[("Images", "*.png *.jpg *.jpeg *.webp *.bmp"), ("All files", "*.*")],
            )
            if picked:
                var_path.set(picked)
                var_mode.set(mode_map["custom"])
                if not is_bg:
                    var_hide_logo.set(False)
                if is_bg:
                    bg_frame_state["zoom"] = 1.0
                    bg_frame_state["ox"] = 0.0
                    bg_frame_state["oy"] = 0.0
                parent_d = os.path.dirname(picked)
                if parent_d and os.path.isdir(parent_d):
                    var_dir.set(parent_d)
                    self.cfg["last_media_dir"] = parent_d
                _update_preview()

        path_row = tk.Frame(card, bg=p.card)
        path_row.pack(fill="x", pady=(0, 4))
        p_shell, ent_path = make_rounded_entry(
            path_row,
            var_path,
            width_px=346 if is_bg else 264,
            height=32,
            radius=8,
            fill=p.field,
            parent_bg=p.card,
            fg=p.ink,
            insert_bg=p.accent,
            font=("Consolas", 9),
        )
        p_shell.pack(side="left", padx=(0, 8))
        make_pill_button(
            path_row,
            "Choose folder..." if is_en else "Chọn thư mục...",
            lambda: _browse_from(None),
            bg=p.tonal_bg,
            fg=p.tonal_fg,
            hover_bg=p.tonal_hover,
            parent_bg=p.card,
            pad_x=12,
            height=32,
            radius=8,
            font=("Segoe UI", 9, "bold"),
        ).pack(side="left", padx=(0, 8 if not is_bg else 0))
        if not is_bg:
            prev_lbl = tk.Label(path_row, bg=p.field, width=36, height=34)
            prev_lbl.configure(width=0, height=0)
            prev_lbl.pack(side="left")

        def _update_preview(*_a) -> None:
            if is_bg and crop_canvas is not None:
                z_pct = int(round(float(bg_frame_state["zoom"]) * 100))
                op_val = max(0.15, min(1.0, float(bg_frame_state["opacity"])))
                op_pct = int(round(op_val * 100))
                var_zoom_lbl.set(f"Zoom: {z_pct}%")
                var_op_lbl.set((f"Strength: {op_pct}%" if is_en else f"Độ rõ nền: {op_pct}%"))
                cw_p, ch_p = 384, 179
                th_prev = resolve_theme(
                    str(getattr(self, "_preview_theme", None) or self.cfg.get("theme", "auto")),
                    now=self._active_now(),
                    style=str(getattr(self, "_preview_style", None) or self.cfg.get("style", "serif")),
                )
                base_img = Image.new("RGBA", (cw_p, ch_p), th_prev.paper)
                mk = mode_rev.get(var_mode.get(), "default")
                fp = var_path.get().strip()
                if mk == "custom" and fp and os.path.exists(fp):
                    try:
                        if bg_frame_state["src_path"] != fp or bg_frame_state["src_img"] is None:
                            old_src = bg_frame_state.get("src_img")
                            if old_src is not None:
                                try:
                                    old_src.close()
                                except Exception:
                                    pass
                            bg_frame_state["src_img"] = _load_preview_rgba(fp, max_dim=1280)
                            bg_frame_state["src_path"] = fp
                        src_rgba = bg_frame_state["src_img"]
                        pos_k = pos_rev.get(var_pos.get(), "cover")
                        tone_k = tone_rev.get(var_tone.get(), "original")
                        fg_layer = compose_bg_layer(
                            src_rgba,
                            cw_p,
                            ch_p,
                            pos=pos_k,
                            zoom=float(bg_frame_state["zoom"]),
                            offset_x=float(bg_frame_state["ox"]),
                            offset_y=float(bg_frame_state["oy"]),
                            tone=tone_k,
                            div_x_px=int(round(cw_p * 202 / 480.0)),
                            center_y_px=int(round(ch_p * 127 / 224.0)),
                            emblem_size=int(round(ch_p * 154 / 224.0)),
                            alpha_scale=op_val,
                        )
                        base_img.alpha_composite(fg_layer, (0, 0))
                        # Show the same protective frosted readability layer as the real widget
                        if src_rgba.getchannel("A").getextrema()[0] >= 245 and op_val > 0.25:
                            s_a = max(0, min(162, int(round((op_val - 0.18) * 190))))
                            if s_a > 0:
                                sc_im = Image.new("RGBA", (cw_p, ch_p), (0, 0, 0, 0))
                                sc_d = ImageDraw.Draw(sc_im)
                                pr = tuple(int(th_prev.paper.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
                                sc_c = (*pr, s_a)
                                dx_p = int(round(cw_p * 202 / 480.0))
                                sc_d.rounded_rectangle((5, 2, cw_p - 6, int(round(ch_p * 23 / 224.0))), radius=5, fill=sc_c)
                                sc_d.rounded_rectangle((5, int(round(ch_p * 28 / 224.0)), dx_p - 4, ch_p - 4), radius=6, fill=sc_c)
                                sc_d.rounded_rectangle((dx_p + 4, int(round(ch_p * 28 / 224.0)), cw_p - 6, ch_p - 4), radius=6, fill=sc_c)
                                base_img.alpha_composite(sc_im, (0, 0))
                    except Exception:
                        pass
                ph = ImageTk.PhotoImage(base_img.convert("RGB"), master=win)
                crop_canvas._prev_ph = ph  # type: ignore[attr-defined]
                crop_canvas.delete("all")
                crop_canvas.create_image(0, 0, anchor="nw", image=ph)
                # Subtle guide lines & sample widget labels to verify contrast live
                hdr_y = int(round(ch_p * 25 / 224.0))
                div_x_c = int(round(cw_p * 202 / 480.0))
                wx_y = int(round(ch_p * 127 / 224.0))
                g_col = p.accent if mk == "custom" else p.subtle
                crop_canvas.create_line(4, hdr_y, cw_p - 4, hdr_y, fill=g_col, dash=(3, 3))
                crop_canvas.create_line(div_x_c, hdr_y, div_x_c, ch_p - 4, fill=g_col, dash=(3, 3))
                crop_canvas.create_line(4, wx_y, div_x_c, wx_y, fill=g_col, dash=(3, 3))
                if mk == "custom" and fp and os.path.exists(fp):
                    crop_canvas.create_text(14, hdr_y + 12, text="SYSTEM  54%", anchor="w", fill=th_prev.accent, font=("Segoe UI", 8, "bold"))
                    crop_canvas.create_text(div_x_c + 12, hdr_y + 12, text="TODAY · CALENDAR", anchor="w", fill=th_prev.ink, font=("Segoe UI", 8, "bold"))
                if mk != "custom":
                    msg_c = "Using default Style background" if is_en else "Đang dùng nền mặc định theo Style"
                    crop_canvas.create_rectangle(cw_p // 2 - 125, ch_p // 2 - 15, cw_p // 2 + 125, ch_p // 2 + 15, fill=p.card, outline=p.border)
                    crop_canvas.create_text(cw_p // 2, ch_p // 2, text=msg_c, fill=p.muted, font=("Segoe UI", 9, "bold"))
                return

            if prev_lbl is None:
                return
            fp = var_path.get().strip()
            if fp and os.path.exists(fp):
                try:
                    im = _load_preview_rgba(fp, max_dim=128)
                    im_fit = ImageOps.contain(im, (34, 34), Image.Resampling.LANCZOS)
                    im.close()
                    ph = ImageTk.PhotoImage(im_fit, master=win)
                    im_fit.close()
                    prev_lbl._img_ref = ph  # type: ignore[attr-defined]
                    prev_lbl.configure(image=ph, bg=p.card)
                    return
                except Exception:
                    pass
            prev_lbl.configure(image="", bg=p.card)

        def _sync_mode_ui(*_a) -> None:
            if is_bg:
                mk = mode_rev.get(var_mode.get(), "default")
                st_custom = "normal" if mk == "custom" else "disabled"
                dd_pos.configure(state=st_custom)
                if dd_tone is not None:
                    dd_tone.configure(state=st_custom)
                ent_path.configure(state=st_custom)
            else:
                hidden = bool(var_hide_logo.get())
                dd_pos.configure(state="disabled" if hidden else "normal")
                ent_path.configure(state="disabled" if hidden else "normal")
            _update_preview()

        var_mode.trace_add("write", _sync_mode_ui)
        var_hide_logo.trace_add("write", _sync_mode_ui)
        if is_bg:
            var_tone.trace_add("write", lambda *_a: _update_preview())
        _sync_mode_ui()

        def _apply() -> None:
            if is_bg:
                chosen_mode = mode_rev.get(var_mode.get(), "default")
            else:
                chosen_mode = "none" if var_hide_logo.get() else ("custom" if var_path.get().strip() else cur_mode_key)
                if chosen_mode == "none" and not var_hide_logo.get():
                    chosen_mode = "custom"
            chosen_pos = pos_rev.get(var_pos.get(), "cover" if is_bg else "before_title")
            chosen_tone = tone_rev.get(var_tone.get(), "original") if is_bg else "original"
            chosen_p = var_path.get().strip()
            if chosen_mode == "custom":
                if not chosen_p:
                    messagebox.showwarning(
                        "No image selected" if is_en else "Chưa chọn ảnh",
                        (
                            "Please choose an image file or switch mode to Default."
                            if is_bg
                            else "Please choose a logo image or check 'Hide icon'."
                        )
                        if is_en
                        else (
                            "Hãy chọn file ảnh hoặc chuyển chế độ về Mặc định."
                            if is_bg
                            else "Hãy chọn file ảnh logo hoặc tích chọn 'Ẩn icon'."
                        ),
                        parent=win,
                    )
                    return
                if not os.path.exists(chosen_p):
                    messagebox.showwarning(
                        "File not found" if is_en else "Không tìm thấy file",
                        "Selected image file does not exist." if is_en else "Đường dẫn ảnh không tồn tại.",
                        parent=win,
                    )
                    return
            try:
                if chosen_mode == "custom" and chosen_p and chosen_p != cur_img_path:
                    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                    dst_name = f"custom_bg_{stamp}.png" if is_bg else f"custom_logo_{stamp}.png"
                    dst_path = os.path.join(BASE_DIR, dst_name)
                    os.makedirs(BASE_DIR, exist_ok=True)
                    with Image.open(chosen_p) as _src_copy:
                        _src_copy.convert("RGBA").save(dst_path, format="PNG")
                    parent_d = os.path.dirname(chosen_p)
                    if parent_d and os.path.isdir(parent_d):
                        self.cfg["last_media_dir"] = parent_d
                    if is_bg:
                        self.cfg["bg_image"] = dst_path
                    else:
                        self.cfg["logo_path"] = dst_path
                if is_bg:
                    z_save = round(float(bg_frame_state["zoom"]), 3)
                    ox_save = round(float(bg_frame_state["ox"]), 4)
                    oy_save = round(float(bg_frame_state["oy"]), 4)
                    op_save = round(float(bg_frame_state["opacity"]), 2)
                    self.cfg["bg_mode"] = chosen_mode
                    self.cfg["bg_pos"] = chosen_pos
                    self.cfg["bg_tone"] = chosen_tone
                    self.cfg["bg_zoom"] = z_save
                    self.cfg["bg_offset_x"] = ox_save
                    self.cfg["bg_offset_y"] = oy_save
                    self.cfg["bg_opacity"] = op_save
                    if chosen_mode == "default":
                        self.cfg["bg_image"] = ""
                    if getattr(self, "_preview_bg_mode", None) is not None or self._settings_win is not None:
                        self._preview_bg_mode = chosen_mode
                        self._preview_bg_pos = chosen_pos
                        self._preview_bg_tone = chosen_tone
                        self._preview_bg_zoom = z_save
                        self._preview_bg_offset_x = ox_save
                        self._preview_bg_offset_y = oy_save
                        self._preview_bg_opacity = op_save
                    if self._settings_logo_sync is not None:
                        self._settings_logo_sync(
                            None,
                            bg_pos=chosen_pos,
                            bg_mode=chosen_mode,
                            bg_tone=chosen_tone,
                            bg_zoom=z_save,
                            bg_offset_x=ox_save,
                            bg_offset_y=oy_save,
                            bg_opacity=op_save,
                        )
                else:
                    self.cfg["logo_mode"] = chosen_mode
                    self.cfg["logo_pos"] = chosen_pos
                    if hasattr(self, "var_logo_mode"):
                        self.var_logo_mode.set(chosen_mode)
                    if getattr(self, "_preview_logo_mode", None) is not None or self._settings_win is not None:
                        self._preview_logo_mode = chosen_mode
                        self._preview_logo_pos = chosen_pos
                    if self._settings_logo_sync is not None:
                        self._settings_logo_sync(chosen_mode, logo_pos=chosen_pos)
                self._update_config(persist=True)
                win.destroy()
                self._redraw_from_state()
            except Exception as exc:
                messagebox.showerror(
                    "Image error" if is_en else "Lỗi xử lý ảnh",
                    f"{exc}",
                    parent=win,
                )

        btn_bar = tk.Frame(outer, bg=p.shell)
        btn_bar.pack(fill="x")
        make_pill_button(
            btn_bar,
            "Cancel" if is_en else "Hủy",
            win.destroy,
            bg=p.field,
            fg=p.ink,
            hover_bg=p.field_hover,
            parent_bg=p.shell,
            pad_x=16,
            height=32,
            font=("Segoe UI", 10),
        ).pack(side="right", padx=(8, 0))
        make_pill_button(
            btn_bar,
            "Apply" if is_en else "Áp dụng",
            _apply,
            bg=p.accent,
            fg=p.accent_fg,
            hover_bg=p.accent_hover,
            parent_bg=p.shell,
            pad_x=18,
            height=32,
            font=("Segoe UI", 10, "bold"),
        ).pack(side="right")

        win._bg_frame_state = bg_frame_state  # type: ignore[attr-defined]

        def _cleanup_picker(e: tk.Event) -> None:
            if e.widget is not win:
                return
            src_cur = bg_frame_state.get("src_img")
            bg_frame_state["src_img"] = None
            bg_frame_state["src_path"] = ""
            if src_cur is not None:
                try:
                    src_cur.close()
                except Exception:
                    pass
            if crop_canvas is not None and hasattr(crop_canvas, "_prev_ph"):
                crop_canvas._prev_ph = None  # type: ignore[attr-defined]
            if prev_lbl is not None and hasattr(prev_lbl, "_img_ref"):
                prev_lbl._img_ref = None  # type: ignore[attr-defined]
            if hasattr(win, "_bg_frame_state"):
                win._bg_frame_state = None  # type: ignore[attr-defined]

        win.bind("<Destroy>", _cleanup_picker, add="+")
        self._reveal_popup_window(win)

    def _choose_widget_bg(self) -> None:
        self._open_image_picker_dialog(kind="bg")

    def _choose_custom_logo(self) -> None:
        self._open_image_picker_dialog(kind="logo")

    def _toggle_autostart(self) -> None:
        val = bool(self.var_autostart.get())
        self._update_config(lambda c: c.__setitem__("auto_start", val), persist=True)
        set_autostart(val, _active_icon_path(self.cfg))

    def _change_icon(self) -> None:
        parent_w = self._dialog_parent()
        path = filedialog.askopenfilename(
            parent=parent_w,
            title="Chọn ảnh logo / icon mới",
            filetypes=[("Image / Icon", "*.png *.jpg *.jpeg *.webp *.ico"), ("All files", "*.*")],
        )
        if not path:
            return
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        dst_ico = os.path.join(BASE_DIR, f"custom_icon_{stamp}.ico")
        try:
            os.makedirs(BASE_DIR, exist_ok=True)
            _convert_image_to_ico(path, dst_ico)
            _destroy_cached_hicons()
            self._update_config(lambda c: c.__setitem__("icon_path", dst_ico), persist=True)
            _set_window_icon(self.root, dst_ico)
            if self._settings_win is not None and self._settings_win.winfo_exists():
                _set_window_icon(self._settings_win, dst_ico)
            _update_shortcuts_icon(dst_ico)
            messagebox.showinfo(
                "Đã đổi icon",
                "Đã cập nhật icon mới cho widget!" if not IS_WINDOWS else "Đã cập nhật icon mới cho widget và shortcut Desktop!\n(Nếu Desktop chưa đổi ngay, bấm F5 ngoài Desktop.)",
                parent=parent_w,
            )
        except Exception as exc:
            messagebox.showerror("Lỗi đổi icon", f"Không chuyển được ảnh thành icon:\n{exc}", parent=parent_w)

    def _check_updates_async(self, silent: bool = False) -> None:
        repo = str(self.cfg.get("update_repo") or GITHUB_REPO or "").strip()
        if silent and not repo:
            return

        def _worker() -> None:
            res = check_for_update(repo=repo, current_version=APP_VERSION)
            self._after(0, lambda: self._handle_update_result(res, silent=silent))

        threading.Thread(target=_worker, daemon=True).start()

    def _handle_update_result(self, res: UpdateCheckResult, silent: bool = False) -> None:
        is_en = self._lang() == "en"
        if res.status == "update_available":
            if silent and self._notified_update_ver == res.latest_version:
                return
            self._notified_update_ver = res.latest_version
            file_line = f"\nFile: {res.asset_name}" if res.asset_name else ""
            notes_line = f"\n\n{res.notes}" if res.notes else ""
            title = "Update Available" if is_en else "Có phiên bản mới"
            msg = (
                f"desk-widget v{res.latest_version} is available (current: v{res.current_version}).{file_line}{notes_line}\n\nOpen browser to download?"
                if is_en
                else f"Đã có desk-widget v{res.latest_version} (đang dùng: v{res.current_version}).{file_line}{notes_line}\n\nMở trình duyệt để tải bản mới?"
            )
            if messagebox.askyesno(title, msg, parent=self.root):
                webbrowser.open(res.download_url or res.release_url)
            return

        if silent:
            return

        if res.status == "not_configured":
            messagebox.showinfo(
                "Check for updates" if is_en else "Kiểm tra cập nhật",
                (
                    f"Current version: v{res.current_version}\n\n"
                    "Set GITHUB_REPO = \"<username>/desk-widget\" in updater.py before publishing releases."
                )
                if is_en
                else (
                    f"Phiên bản hiện tại: v{res.current_version}\n\n"
                    "Chưa cấu hình địa chỉ GitHub Releases (hãy điền GITHUB_REPO = \"<ten-ban>/desk-widget\" trong updater.py khi phát hành)."
                ),
                parent=self.root,
            )
        elif res.status == "up_to_date":
            messagebox.showinfo(
                "Up to date" if is_en else "Đã là bản mới nhất",
                f"You are running the latest version (v{res.current_version})."
                if is_en
                else f"Bạn đang dùng phiên bản mới nhất (v{res.current_version}).",
                parent=self.root,
            )
        else:
            messagebox.showwarning(
                "Update check failed" if is_en else "Không kiểm tra được cập nhật",
                f"Could not connect to GitHub Releases:\n{res.error}"
                if is_en
                else f"Không kết nối được GitHub Releases:\n{res.error}",
                parent=self.root,
            )

    def trigger_refresh(self, force_weather: bool = False) -> None:
        if self._closing or self._exiting:
            return
        threading.Thread(target=self._refresh_worker, args=(force_weather,), daemon=True).start()

    def _refresh_worker(self, force_weather: bool) -> None:
        if self._closing or self._exiting:
            return
        if not self._refresh_lock.acquire(blocking=False):
            return
        try:
            cfg_snap = self._snapshot_config()
            cfg_gen = self._get_config_gen()
            w_cfg = dict(cfg_snap.get("weather") or {})
            use_waqi = bool(w_cfg.get("use_waqi", False))
            waqi_tok = str(getattr(self, "_waqi_token", "") or "") if use_waqi else ""
            req_gen = self.weather_client.next_request_gen()
            is_stale = lambda: (
                self._closing
                or self._exiting
                or self._get_config_gen() != cfg_gen
                or self.weather_client.is_gen_stale(req_gen)
            )
            city, lat, lon = self.weather_client.resolve_location(w_cfg, force=force_weather)
            if is_stale():
                return
            set_sun_location(lat, lon)
            weather = self.weather_client.get_weather(
                city=city,
                latitude=lat,
                longitude=lon,
                cache_minutes=int(w_cfg.get("cache_minutes", 5)),
                force=force_weather,
                use_waqi=use_waqi,
                waqi_token=waqi_tok,
                is_stale_fn=is_stale,
                request_gen=req_gen,
            )
            if is_stale() or getattr(weather, "error", None) == "stale":
                return

            if w_cfg.get("auto_location", True):
                det_tz = weather.timezone or self.weather_client.get_detected_timezone()
                new_lat = round(float(lat), 4)
                new_lon = round(float(lon), 4)

                def _apply_auto_loc(c: dict) -> bool:
                    dirty = False
                    wc = c.setdefault("weather", {})
                    if (
                        wc.get("city") != city
                        or round(float(wc.get("latitude", 0)), 4) != new_lat
                        or round(float(wc.get("longitude", 0)), 4) != new_lon
                    ):
                        wc["city"] = city
                        wc["latitude"] = new_lat
                        wc["longitude"] = new_lon
                        dirty = True
                    if det_tz and tz.gettz(det_tz) is not None and c.get("timezone") != det_tz:
                        c["timezone"] = det_tz
                        dirty = True
                    return dirty

                with self._config_lock:
                    loc_changed = _apply_auto_loc(self.cfg)
                    if loc_changed:
                        cfg_snap = copy.deepcopy(self.cfg)
                if loc_changed:
                    save_config(cfg_snap)

            effective_tz = str(cfg_snap.get("timezone", "Asia/Ho_Chi_Minh"))
            now_wx = datetime.now(_get_tz(effective_tz))
            latest_stats = self.sys_monitor.latest() or self.sys_monitor.read(include_cpu_temp=False, record_history=False)

            # Display ready weather immediately without waiting for calendar fetch
            def _update_weather_ui() -> None:
                if is_stale():
                    return
                self._last_weather = weather
                if latest_stats is not None:
                    self._last_stats = latest_stats
                if self._last_cal is not None:
                    self._maybe_redraw_for_tick(now=now_wx)
                if (
                    self._detail_win is not None
                    and self._detail_win.winfo_exists()
                    and self._detail_key is not None
                    and self._detail_key[0] == "weather"
                    and not getattr(self._detail_win, "_is_dragging", False)
                ):
                    ref_fn = getattr(self._detail_win, "_refresh_live_fn", None)
                    target_d = self._detail_key[1]
                    fc_match = self._find_weather_day(weather, target_d)
                    if callable(ref_fn) and fc_match is not None:
                        ref_fn(fc_match)

            self._after(0, _update_weather_ui)

            local_col = normalize_color_hex(cfg_snap.get("local_calendar_color"), DEFAULT_CALENDAR_COLORS[0])
            cal = self.calendar_client.fetch(
                copy.deepcopy(list(cfg_snap.get("calendars", []))),
                tz_name=effective_tz,
                view_year=self.view_year,
                view_month=self.view_month,
                local_events=copy.deepcopy(list(cfg_snap.get("local_events", []))),
                local_label="Personal" if self._lang() == "en" else "Nhắc riêng",
                local_color=local_col,
            )
            if self._closing or self._exiting or self._get_config_gen() != cfg_gen:
                return
            now_cal = datetime.now(_get_tz(effective_tz))

            def _update_cal_ui() -> None:
                if self._closing or self._exiting or self._get_config_gen() != cfg_gen:
                    return
                self._last_cal = cal
                self._last_weather = weather
                cur_stats = self.sys_monitor.latest()
                if cur_stats is not None:
                    self._last_stats = cur_stats
                self._maybe_redraw_for_tick(now=now_cal)
                self._check_due_reminders()

            self._after(0, _update_cal_ui)
        finally:
            self._refresh_lock.release()

    def _schedule_next_refresh(self) -> None:
        interval_ms = max(15, int(self.cfg.get("refresh_seconds", 60))) * 1000
        self._after(interval_ms, self._on_timer)

    def _on_timer(self) -> None:
        if self._closing or self._exiting:
            return
        self.trigger_refresh(force_weather=False)
        self._schedule_next_refresh()

    def _schedule_sys_refresh(self) -> None:
        interval_ms = max(1000, int(round(float(self.cfg.get("sys_refresh_seconds", 2.0)) * 1000)))
        self._after(interval_ms, self._on_sys_timer)

    def _on_sys_timer(self) -> None:
        if self._closing or self._exiting:
            return
        if self._is_visible:
            threading.Thread(target=self._sys_worker, daemon=True).start()
        else:
            self._sys_paused_while_hidden = True
        self._schedule_sys_refresh()

    def _sys_worker(self) -> None:
        """Single periodic system sampler updating stats, network delta, and 60s history."""
        if self._closing or self._exiting or not self._is_visible:
            return
        if not self._sys_lock.acquire(blocking=False):
            return
        try:
            stats = self.sys_monitor.sample_periodic(include_cpu_temp=True)
            sig = self._stats_sig(stats)
            if sig == self._last_sys_sig:
                self._last_stats = stats
                return
            if self._sys_cache is None:
                self._last_stats = stats
                self._last_sys_sig = sig
                return

            def _patch_ui() -> None:
                if self._closing or self._exiting:
                    return
                if not self._is_visible:
                    self._needs_redraw_on_show = True
                    return
                if self._sys_cache is None:
                    return
                self._last_stats = stats
                self._last_sys_sig = sig
                img, hits, screen = patch_widget_system_stats(
                    self._sys_cache,
                    stats,
                    temp_unit=str(self.cfg.get("temp_unit", "C")),
                    lang=self._lang(),
                )
                self._hit_map = hits
                self.last_screen = screen
                self._apply_image(img)

            self._after(0, _patch_ui)
        except Exception:
            pass
        finally:
            self._sys_lock.release()

    def _check_stop_sentinel(self) -> bool:
        try:
            sp = _pid_stop_sentinel_path(os.getpid())
            if os.path.exists(sp):
                try:
                    os.remove(sp)
                except Exception:
                    pass
                self.quit()
                return True
        except Exception:
            pass
        return False

    def _schedule_reminder_check(self) -> None:
        if not (self._closing or self._exiting):
            self._after(15_000, self._on_reminder_timer)

    def _on_reminder_timer(self) -> None:
        if self._closing or self._exiting:
            return
        if self._check_stop_sentinel():
            return
        try:
            now_cur = self._active_now()
            if self._last_rendered_date is not None and now_cur.date() != self._last_rendered_date:
                self._maybe_redraw_for_tick(now=now_cur)
        except Exception:
            pass
        self._check_due_reminders()
        self._schedule_reminder_check()

    def _play_reminder_sound(self) -> None:
        rem_cfg = self.cfg.get("reminder") if isinstance(self.cfg.get("reminder"), dict) else {}
        if not bool((rem_cfg or {}).get("sound", True)):
            return
        try:
            if IS_WINDOWS:
                winsound.MessageBeep(winsound.MB_ICONASTERISK)
                return
            self.root.bell()
        except Exception:
            try:
                self.root.bell()
            except Exception:
                pass

    def _close_reminder_popup(self) -> None:
        if self._reminder_win is not None and self._reminder_win.winfo_exists():
            self._reminder_win.destroy()
        self._reminder_win = None

    @staticmethod
    def _format_reminder_countdown(ev: CalendarEvent, mins_left: int, now: datetime, is_en: bool) -> str:
        days_gap = (ev.start.date() - now.date()).days
        if days_gap == 1:
            return f"Tomorrow · {ev.start.strftime('%b %d')}" if is_en else f"Ngày mai · {ev.start.strftime('%d/%m')}"
        if days_gap > 1:
            return f"In {days_gap} days · {ev.start.strftime('%b %d')}" if is_en else f"Còn {days_gap} ngày · {ev.start.strftime('%d/%m')}"
        if mins_left <= 0:
            return "Starting now" if is_en else "Đang bắt đầu ngay"
        if mins_left == 1:
            return "Starting in 1 min" if is_en else "Sắp diễn ra (còn 1 phút)"
        if mins_left < 60:
            return f"Starting in {mins_left} min" if is_en else f"Sắp diễn ra (còn {mins_left} phút)"
        hh, mm = mins_left // 60, mins_left % 60
        return f"In {hh}h {mm:02d}m" if is_en else f"Sắp diễn ra (còn {hh}g{mm:02d}p)"

    def _check_due_reminders(self) -> None:
        now = self._active_now()
        tz_name = str(self.cfg.get("timezone", "Asia/Ho_Chi_Minh"))

        # Re-show any snoozed reminder once its snooze timestamp arrives
        for snooze_key in list(self._snooze_reminders):
            due_at, snoozed_ev = self._snooze_reminders[snooze_key]
            if now >= due_at:
                del self._snooze_reminders[snooze_key]
                secs_left = (snoozed_ev.start - now).total_seconds()
                mins_left = max(0, int((secs_left + 30.0) // 60)) if secs_left > 0 else 0
                self._play_reminder_sound()
                self._open_reminder_popup(snooze_key, snoozed_ev, mins_left)
                return

        # 1) Custom personal / local reminders (any date, yearly/custom RRULE, all-day or timed)
        local_events = list(self.cfg.get("local_events", []))
        local_col = normalize_color_hex(self.cfg.get("local_calendar_color"), DEFAULT_CALENDAR_COLORS[0])
        due_local = find_due_local_reminders(
            local_events,
            now=now,
            tz_name=tz_name,
            notified_keys=self._notified_reminders,
            local_color=local_col,
        )
        if due_local:
            occ_key, ev, mins_left = due_local[0]
            self._notified_reminders.add(occ_key)
            self._play_reminder_sound()
            self._open_reminder_popup(occ_key, ev, mins_left)
            return

        # 2) Global reminder for external (.ics) timed events today
        # Strictly exclude local-source events so disabled/already-notified local events never double-fire.
        rem_cfg = self.cfg.get("reminder") if isinstance(self.cfg.get("reminder"), dict) else {}
        if not bool((rem_cfg or {}).get("enabled", True)):
            return
        if self._last_cal is None or not self._last_cal.events_today:
            return
        try:
            lead_mins = int((rem_cfg or {}).get("minutes_before", 15))
        except Exception:
            lead_mins = 15

        external_today = [
            ev
            for ev in self._last_cal.events_today
            if getattr(ev, "source_kind", "ics") != "local" and getattr(ev, "source_id", "") != LOCAL_CALENDAR_ID
        ]
        due_items = find_due_reminders(
            external_today,
            now=now,
            minutes_before=lead_mins,
            notified_keys=self._notified_reminders,
        )
        if not due_items:
            return
        occ_key, ev, mins_left = due_items[0]
        self._notified_reminders.add(occ_key)
        self._play_reminder_sound()
        self._open_reminder_popup(occ_key, ev, mins_left)

    def _open_reminder_popup(self, occ_key: str, ev: CalendarEvent, mins_left: int) -> None:
        self._close_reminder_popup()
        th = self._active_theme
        lang = self._lang()
        is_en = lang == "en"

        win = tk.Toplevel(self.root)
        win.withdraw()
        self._reminder_win = win
        win.title("Event Reminder" if is_en else "Nhắc nhở sự kiện")
        win.configure(bg=th.paper, highlightbackground=th.accent, highlightthickness=2)
        win.resizable(False, False)
        win.wm_attributes("-topmost", True)
        _set_window_icon(win, _active_icon_path(self.cfg))
        win.bind("<Escape>", lambda _e: self._close_reminder_popup())

        header = tk.Frame(win, bg=th.paper, padx=14, pady=10)
        header.pack(fill="x", side="top")
        rem_txt = self._format_reminder_countdown(ev, mins_left, self._active_now(), is_en)
        rec_tag = (" · ↻ Recurring" if is_en else " · ↻ Lặp lại") if ev.is_recurring else ""
        tk.Label(
            header,
            text=f"{rem_txt}{rec_tag}",
            font=("Segoe UI", 10, "bold"),
            fg=th.accent,
            bg=th.paper,
        ).pack(side="left")
        if ev.calendar_name:
            tk.Label(
                header,
                text=f"[{ev.calendar_name}]",
                font=("Segoe UI", 9),
                fg=th.muted,
                bg=th.paper,
            ).pack(side="right")

        tk.Frame(win, bg=th.divider_soft, height=1).pack(fill="x", padx=14, side="top")

        # Pack button bar before expanding body so DPI scaling or long titles never clip action buttons
        btn_bar = tk.Frame(win, bg=th.paper)
        btn_bar.pack(fill="x", side="bottom", padx=14, pady=(6, 12))

        def _snooze_5m() -> None:
            self._snooze_reminders[occ_key] = (self._active_now() + timedelta(minutes=5), ev)
            self._close_reminder_popup()

        make_pill_button(
            btn_bar,
            "Dismiss" if is_en else "Đã hiểu",
            self._close_reminder_popup,
            bg=th.accent,
            fg="#FFFFFF",
            hover_bg=th.accent_dark,
            parent_bg=th.paper,
            pad_x=16,
            height=32,
            radius=8,
            font=("Segoe UI", 9, "bold"),
        ).pack(side="right", padx=(8, 0))
        make_pill_button(
            btn_bar,
            "Snooze 5m" if is_en else "Nhắc lại sau 5 phút",
            _snooze_5m,
            bg=th.btn_bg,
            fg=th.ink,
            hover_bg=th.pill,
            parent_bg=th.paper,
            pad_x=14,
            height=32,
            radius=8,
            font=("Segoe UI", 9),
        ).pack(side="right")

        body = tk.Frame(win, bg=th.paper, padx=14, pady=10)
        body.pack(fill="both", expand=True, side="top")
        date_pfx = f"{ev.start.strftime('%d/%m/%Y')} · "
        tk.Label(
            body,
            text=f"{date_pfx}{format_event_time(ev, lang, with_range=True)}",
            font=("Segoe UI", 10, "bold"),
            fg=th.ink,
            bg=th.paper,
            anchor="w",
        ).pack(fill="x")
        tk.Label(
            body,
            text=ev.title,
            font=("Segoe UI", 11, "bold"),
            fg=th.ink,
            bg=th.paper,
            anchor="w",
            justify="left",
            wraplength=360,
        ).pack(fill="x", pady=(3, 4))
        if ev.location:
            tk.Label(
                body,
                text=ev.location,
                font=("Segoe UI", 9),
                fg=th.muted,
                bg=th.paper,
                anchor="w",
                justify="left",
                wraplength=360,
            ).pack(fill="x")

        links = extract_meeting_links(ev, include_maps_for_address=True, lang=lang)
        if links:
            link_bar = tk.Frame(body, bg=th.paper, pady=6)
            link_bar.pack(fill="x")
            for lbl, url in links[:3]:
                make_pill_button(
                    link_bar,
                    lbl,
                    lambda u=url: webbrowser.open(u),
                    bg=th.accent,
                    fg="#FFFFFF",
                    hover_bg=th.accent_dark,
                    parent_bg=th.paper,
                    pad_x=12,
                    height=28,
                    radius=7,
                    font=("Segoe UI", 9, "bold"),
                ).pack(side="left", padx=(0, 6))

        win.update_idletasks()
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        pop_w = min(max(390, win.winfo_reqwidth() + 4), sw - 24)
        pop_h = min(max(210, win.winfo_reqheight() + 4), sh - 80)
        px = max(12, sw - pop_w - 18)
        py = max(12, sh - pop_h - 62)
        win.geometry(f"{pop_w}x{pop_h}+{px}+{py}")

        self._reveal_popup_window(win)

    def _reload_local_calendar_now(self) -> None:
        tz_name = str(self.cfg.get("timezone", "Asia/Ho_Chi_Minh"))
        local_events = list(self.cfg.get("local_events", []))
        local_label = "Personal" if self._lang() == "en" else "Nhắc riêng"
        local_col = normalize_color_hex(self.cfg.get("local_calendar_color"), DEFAULT_CALENDAR_COLORS[0])
        local_ics = local_events_to_ics(
            local_events,
            tz_name=tz_name,
            source_id=LOCAL_CALENDAR_ID,
            source_color=local_col,
        )
        self.calendar_client._local_color = local_col
        self.calendar_client._local_payload = (
            {
                "name": local_label,
                "text": local_ics,
                "source_id": LOCAL_CALENDAR_ID,
                "source_color": local_col,
                "source_kind": "local",
            }
            if local_ics
            else None
        )
        self._last_cal = self.calendar_client.render_month_from_cache(tz_name, self.view_year, self.view_month)
        self._redraw_from_state()
        if (
            self._detail_win is not None
            and self._detail_win.winfo_exists()
            and self._detail_key is not None
            and self._detail_key[0] == "cal"
            and isinstance(self._detail_key[1], date)
        ):
            self._open_day_detail_popup(self._detail_key[1])
        self._check_due_reminders()

    def _open_reminders_manager(self) -> None:
        is_en = self._lang() == "en"
        if self._reminders_win is not None and self._reminders_win.winfo_exists():
            self._reminders_win.lift()
            return
        p = self._dialog_palette()
        win = tk.Toplevel(self.root)
        win.withdraw()
        self._reminders_win = win
        win.title("Reminders & Custom Events" if is_en else "Nhắc lịch & Sự kiện cá nhân")
        win.configure(bg=p.shell)
        win.resizable(True, True)
        win.minsize(420, 320)
        attach_popup_resize(win, min_w=420, min_h=320, border_bg=p.shell)
        _set_window_icon(win, _active_icon_path(self.cfg))
        apply_modern_ttk_style(win, p)
        win.bind("<Escape>", lambda _e: win.destroy())

        outer = tk.Frame(win, bg=p.shell, padx=18, pady=16)
        outer.pack(fill="both", expand=True)

        hdr = tk.Frame(outer, bg=p.shell)
        hdr.pack(fill="x", pady=(0, 12))
        hdr_left = tk.Frame(hdr, bg=p.shell)
        hdr_left.pack(side="left", fill="x", expand=True)
        tk.Label(
            hdr_left,
            text="Reminders & Custom Events" if is_en else "Nhắc lịch & Sự kiện cá nhân",
            bg=p.shell,
            fg=p.ink,
            font=("Segoe UI", 13, "bold"),
            anchor="w",
        ).pack(anchor="w")
        tk.Label(
            hdr_left,
            text="Works on any date, even without Google Calendar — supports yearly/monthly repeat"
            if is_en
            else "Đặt nhắc cho mọi ngày (lặp theo năm/tháng/tuần hoặc một lần), kèm vị trí Maps",
            bg=p.shell,
            fg=p.muted,
            font=("Segoe UI", 9),
            anchor="w",
        ).pack(anchor="w", pady=(2, 0))

        card = tk.Frame(
            outer,
            bg=p.card,
            highlightbackground=p.border,
            highlightthickness=1,
            padx=8,
            pady=8,
        )
        card.pack(fill="both", expand=True, pady=(0, 12))

        cols = ("title", "date", "repeat", "location", "notify")
        tree = ttk.Treeview(card, columns=cols, show="headings", height=9, style="Modern.Treeview")
        headers = (
            ("Title", "Date / Time", "Repeat", "Location", "Notify")
            if is_en
            else ("Tiêu đề", "Ngày / Giờ", "Lặp lại", "Vị trí", "Thông báo")
        )
        widths = (180, 145, 175, 130, 155)
        for c_id, h_txt, w_px in zip(cols, headers, widths):
            tree.heading(c_id, text=h_txt)
            tree.column(c_id, width=w_px, anchor="w")
        sb = ttk.Scrollbar(card, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y", padx=(6, 0))

        unit_lbls = (
            {"minutes": "min", "hours": "hr", "days": "day(s)", "weeks": "wk(s)"}
            if is_en
            else {"minutes": "phút", "hours": "giờ", "days": "ngày", "weeks": "tuần"}
        )

        def _format_notify_summary(item: dict) -> str:
            rules = item.get("notifications")
            if isinstance(rules, list) and rules:
                parts: list[str] = []
                for r in rules[:2]:
                    if not isinstance(r, dict):
                        continue
                    u_k = str(r.get("unit") or "days")
                    u_v = int(r.get("value", 1))
                    u_s = unit_lbls.get(u_k, u_k)
                    if bool(item.get("all_day", True)) or u_k in ("days", "weeks"):
                        parts.append(f"-{u_v} {u_s} @ {r.get('at') or '09:00'}")
                    else:
                        parts.append(f"-{u_v} {u_s}")
                extra = f" (+{len(rules) - 2})" if len(rules) > 2 else ""
                return ", ".join(parts) + extra if parts else ("Off" if is_en else "Tắt")
            if bool(item.get("notify_enabled", True)):
                u_k = str(item.get("notify_unit") or "days")
                u_v = int(item.get("notify_value", 1))
                u_s = unit_lbls.get(u_k, u_k)
                if bool(item.get("all_day", True)) or u_k in ("days", "weeks"):
                    at_s = str(item.get("notify_at") or "09:00")
                    return f"-{u_v} {u_s} @ {at_s}"
                return f"-{u_v} {u_s}"
            return "Off" if is_en else "Tắt"

        def _refresh_list() -> None:
            for iid in tree.get_children():
                tree.delete(iid)
            items = list(self.cfg.get("local_events", []))
            for idx, item in enumerate(items):
                if not isinstance(item, dict):
                    continue
                prefix = "" if bool(item.get("enabled", True)) else ("[Off] " if is_en else "[Tắt] ")
                title = f"{prefix}{item.get('title', '')}"
                sd_s = str(item.get("start_date") or "")
                try:
                    sd_obj = date.fromisoformat(sd_s)
                    rep_map = dict(describe_repeat_options(sd_obj, self._lang()))
                    rep_txt = rep_map.get(str(item.get("repeat") or "none"), str(item.get("rrule") or ""))
                    pretty_sd = format_pretty_date(sd_obj, self._lang())
                except Exception:
                    rep_txt = str(item.get("repeat") or "none")
                    pretty_sd = sd_s
                if bool(item.get("all_day", True)):
                    dt_txt = f"{pretty_sd} · " + ("All day" if is_en else "Cả ngày")
                else:
                    dt_txt = f"{pretty_sd} · {item.get('start_time', '09:00')}"
                loc = str(item.get("location") or "")
                not_txt = _format_notify_summary(item)
                tree.insert("", "end", iid=str(idx), values=(title, dt_txt, rep_txt, loc, not_txt))

        def _selected_idx() -> int | None:
            sel = tree.selection()
            if not sel:
                return None
            try:
                return int(sel[0])
            except Exception:
                return None

        def _add_new() -> None:
            self._open_event_editor(default_date=self.selected_date or self._active_now().date(), on_saved=_refresh_list)

        def _edit_sel() -> None:
            idx = _selected_idx()
            if idx is None:
                return
            self._open_event_editor(existing_idx=idx, on_saved=_refresh_list)

        def _toggle_sel() -> None:
            idx = _selected_idx()
            items = list(self.cfg.get("local_events", []))
            if idx is None or not (0 <= idx < len(items)):
                return
            items[idx]["enabled"] = not bool(items[idx].get("enabled", True))
            self._update_config(lambda c, it=items: c.__setitem__("local_events", it), persist=True)
            self._reload_local_calendar_now()
            _refresh_list()

        def _del_sel() -> None:
            idx = _selected_idx()
            items = list(self.cfg.get("local_events", []))
            if idx is None or not (0 <= idx < len(items)):
                return
            items.pop(idx)
            self._update_config(lambda c, it=items: c.__setitem__("local_events", it), persist=True)
            self._reload_local_calendar_now()
            _refresh_list()

        tree.bind("<Double-1>", lambda _e: _edit_sel())

        make_pill_button(
            hdr,
            "+ Add event" if is_en else "+ Tạo nhắc lịch",
            _add_new,
            bg=p.accent,
            fg=p.accent_fg,
            hover_bg=p.accent_hover,
            parent_bg=p.shell,
            pad_x=16,
            height=34,
        ).pack(side="right", padx=(12, 0))

        btn_bar = tk.Frame(outer, bg=p.shell)
        btn_bar.pack(fill="x")
        make_pill_button(
            btn_bar,
            "Edit" if is_en else "Sửa",
            _edit_sel,
            bg=p.tonal_bg,
            fg=p.tonal_fg,
            hover_bg=p.tonal_hover,
            parent_bg=p.shell,
            pad_x=16,
            height=32,
            font=("Segoe UI", 9, "bold"),
        ).pack(side="left", padx=(0, 8))
        make_pill_button(
            btn_bar,
            "Enable / Disable" if is_en else "Bật / Tắt",
            _toggle_sel,
            bg=p.field,
            fg=p.ink,
            hover_bg=p.field_hover,
            parent_bg=p.shell,
            pad_x=14,
            height=32,
            font=("Segoe UI", 9),
        ).pack(side="left", padx=(0, 8))
        make_pill_button(
            btn_bar,
            "Delete" if is_en else "Xóa",
            _del_sel,
            bg=p.danger_bg,
            fg=p.danger_fg,
            hover_bg=p.danger_hover,
            parent_bg=p.shell,
            pad_x=14,
            height=32,
            font=("Segoe UI", 9),
        ).pack(side="left")
        make_pill_button(
            btn_bar,
            "Close" if is_en else "Đóng",
            win.destroy,
            bg=p.field,
            fg=p.ink,
            hover_bg=p.field_hover,
            parent_bg=p.shell,
            pad_x=18,
            height=32,
            font=("Segoe UI", 9),
        ).pack(side="right")

        _refresh_list()
        self._reveal_popup_window(win)

    def _open_event_editor(
        self,
        existing_idx: int | None = None,
        default_date: date | None = None,
        on_saved=None,
    ) -> None:
        is_en = self._lang() == "en"
        if self._event_editor_win is not None and self._event_editor_win.winfo_exists():
            self._event_editor_win.destroy()

        items = list(self.cfg.get("local_events", []))
        cur: dict = {}
        if existing_idx is not None and 0 <= existing_idx < len(items) and isinstance(items[existing_idx], dict):
            cur = dict(items[existing_idx])

        p = self._dialog_palette()
        win = tk.Toplevel(self.root)
        win.withdraw()
        self._event_editor_win = win
        win.title(
            ("Edit Reminder / Event" if existing_idx is not None else "New Reminder / Event")
            if is_en
            else ("Sửa nhắc lịch" if existing_idx is not None else "Tạo sự kiện & nhắc lịch")
        )
        win.configure(bg=p.shell)
        win.resizable(False, False)
        _set_window_icon(win, _active_icon_path(self.cfg))
        apply_modern_ttk_style(win, p)
        win.bind("<Escape>", lambda _e: win.destroy())

        outer = tk.Frame(win, bg=p.shell, padx=18, pady=16)
        outer.pack(fill="both", expand=True)

        init_d = default_date or self._active_now().date()
        try:
            init_sd = date.fromisoformat(str(cur.get("start_date") or init_d.isoformat()))
        except Exception:
            init_sd = init_d
        try:
            init_ed = date.fromisoformat(str(cur.get("end_date") or init_sd.isoformat()))
        except Exception:
            init_ed = init_sd
        if init_ed < init_sd:
            init_ed = init_sd

        var_title = tk.StringVar(value=str(cur.get("title") or ""))
        var_start_d = tk.StringVar(value=init_sd.isoformat())
        var_end_d = tk.StringVar(value=init_ed.isoformat())
        var_all_day = tk.BooleanVar(value=bool(cur.get("all_day", True)))
        var_start_t = tk.StringVar(value=str(cur.get("start_time") or "09:00"))
        var_end_t = tk.StringVar(value=str(cur.get("end_time") or "10:00"))
        var_loc = tk.StringVar(value=str(cur.get("location") or ""))

        # Top Bar: [✕] [Title input w/ underline] [Save pill]
        top_bar = tk.Frame(outer, bg=p.shell)
        top_bar.pack(fill="x", pady=(0, 12))

        btn_close = tk.Label(
            top_bar,
            text="✕",
            bg=p.shell,
            fg=p.muted,
            font=("Segoe UI", 13),
            width=3,
            cursor="hand2",
        )
        btn_close.pack(side="left", padx=(0, 6))
        btn_close.bind("<Enter>", lambda _e: btn_close.configure(fg=p.ink))
        btn_close.bind("<Leave>", lambda _e: btn_close.configure(fg=p.muted))
        btn_close.bind("<Button-1>", lambda _e: win.destroy())

        title_wrap = tk.Frame(top_bar, bg=p.shell)
        title_wrap.pack(side="left", fill="x", expand=True, padx=(0, 16))
        ent_title = tk.Entry(
            title_wrap,
            textvariable=var_title,
            bg=p.shell,
            fg=p.ink,
            insertbackground=p.accent,
            font=("Segoe UI", 16),
            bd=0,
            relief="flat",
            highlightthickness=0,
            width=30,
        )
        ent_title.pack(fill="x", ipady=2)
        title_rule = tk.Frame(title_wrap, bg=p.subtle, height=1)
        title_rule.pack(fill="x", pady=(2, 0))
        ent_title.bind("<FocusIn>", lambda _e: title_rule.configure(bg=p.accent, height=2))
        ent_title.bind("<FocusOut>", lambda _e: title_rule.configure(bg=p.subtle, height=1))
        attach_placeholder(
            ent_title,
            var_title,
            "Add title" if is_en else "Thêm tiêu đề",
            fg=p.ink,
            ph_fg=p.subtle,
        )

        # Save action holder populated below after validators exist
        save_action = [lambda: None]
        make_pill_button(
            top_bar,
            "Save" if is_en else "Lưu",
            lambda: save_action[0](),
            bg=p.accent,
            fg=p.accent_fg,
            hover_bg=p.accent_hover,
            parent_bg=p.shell,
            pad_x=22,
            height=34,
            font=("Segoe UI", 10, "bold"),
        ).pack(side="right")

        # Date / Time / Recurrence strip (indented cleanly to match title)
        sched_box = tk.Frame(outer, bg=p.shell)
        sched_box.pack(fill="x", padx=(38, 0), pady=(0, 14))

        dt_strip = tk.Frame(sched_box, bg=p.shell)
        dt_strip.pack(fill="x", pady=(0, 8))

        def _make_date_chip(parent_w: tk.Misc, target_var: tk.StringVar, on_picked) -> tk.Label:
            lbl = tk.Label(
                parent_w,
                bg=p.shell,
                fg=p.ink,
                font=("Segoe UI", 10),
                compound="center",
                bd=0,
                highlightthickness=0,
                cursor="hand2",
            )

            def _sync_chip() -> None:
                try:
                    d_o = date.fromisoformat(target_var.get().strip())
                except Exception:
                    d_o = init_d
                txt = format_pretty_date(d_o, self._lang())
                f_o = lbl.cget("font")
                import tkinter.font as _tkf

                w_px = max(92, _tkf.Font(root=win, font=f_o).measure(txt) + 24)
                img_i = make_rounded_rect_photo(lbl, w_px, 34, 8, p.field)
                img_h = make_rounded_rect_photo(lbl, w_px, 34, 8, p.field_hover)
                lbl._chip_imgs = (img_i, img_h)  # type: ignore[attr-defined]
                lbl.configure(text=txt, image=img_i)

            lbl._sync_chip = _sync_chip  # type: ignore[attr-defined]
            lbl.bind("<Enter>", lambda _e: lbl.configure(image=lbl._chip_imgs[1]))
            lbl.bind("<Leave>", lambda _e: lbl.configure(image=lbl._chip_imgs[0]))

            def _open_cal(_e) -> None:
                try:
                    cur_d = date.fromisoformat(target_var.get().strip())
                except Exception:
                    cur_d = init_d
                open_date_picker(win, lbl, cur_d, self._lang(), on_picked, palette=p)

            lbl.bind("<Button-1>", _open_cal)
            _sync_chip()
            return lbl

        chip_sd_holder: list[tk.Label] = []
        chip_ed_holder: list[tk.Label] = []

        def _on_pick_sd(picked: date) -> None:
            var_start_d.set(picked.isoformat())
            try:
                ed_cur = date.fromisoformat(var_end_d.get().strip())
            except Exception:
                ed_cur = picked
            if ed_cur < picked:
                var_end_d.set(picked.isoformat())
                if chip_ed_holder:
                    chip_ed_holder[0]._sync_chip()  # type: ignore[attr-defined]
            if chip_sd_holder:
                chip_sd_holder[0]._sync_chip()  # type: ignore[attr-defined]
            _refresh_rep_options()

        def _on_pick_ed(picked: date) -> None:
            try:
                sd_cur = date.fromisoformat(var_start_d.get().strip())
            except Exception:
                sd_cur = picked
            if picked < sd_cur:
                picked = sd_cur
            var_end_d.set(picked.isoformat())
            if chip_ed_holder:
                chip_ed_holder[0]._sync_chip()  # type: ignore[attr-defined]

        chip_sd = _make_date_chip(dt_strip, var_start_d, _on_pick_sd)
        chip_sd.pack(side="left")
        chip_sd_holder.append(chip_sd)

        tk.Label(
            dt_strip,
            text="to" if is_en else "tới",
            bg=p.shell,
            fg=p.muted,
            font=("Segoe UI", 10),
        ).pack(side="left", padx=8)

        chip_ed = _make_date_chip(dt_strip, var_end_d, _on_pick_ed)
        chip_ed.pack(side="left")
        chip_ed_holder.append(chip_ed)

        tm_wrap = tk.Frame(dt_strip, bg=p.shell)
        _, ent_st = make_rounded_entry(
            tm_wrap, var_start_t, width_px=72, height=34, radius=8, fill=p.field, parent_bg=p.shell, fg=p.ink, insert_bg=p.accent, ph_fg=p.subtle, disabled_fg=p.subtle
        )
        ent_st.master.pack(side="left", padx=(10, 4))
        tk.Label(tm_wrap, text="–", bg=p.shell, fg=p.muted, font=("Segoe UI", 10)).pack(side="left", padx=2)
        _, ent_et = make_rounded_entry(
            tm_wrap, var_end_t, width_px=72, height=34, radius=8, fill=p.field, parent_bg=p.shell, fg=p.ink, insert_bg=p.accent, ph_fg=p.subtle, disabled_fg=p.subtle
        )
        ent_et.master.pack(side="left", padx=(4, 0))

        rep_strip = tk.Frame(sched_box, bg=p.shell)
        rep_strip.pack(fill="x")
        make_modern_checkbox(
            rep_strip,
            text="All day" if is_en else "Cả ngày",
            variable=var_all_day,
            palette=p,
            parent_bg=p.shell,
        ).pack(side="left", padx=(0, 12))

        var_rep_lbl = tk.StringVar()
        cb_rep = make_pill_dropdown(
            rep_strip,
            var_rep_lbl,
            values=[],
            palette=p,
            parent_bg=p.shell,
            width_px=275,
            height=32,
        )
        cb_rep.pack(side="left")
        rep_lbl_to_key: dict[str, str] = {}
        rep_key_to_lbl: dict[str, str] = {}
        current_rep_key = [str(cur.get("repeat") or ("yearly" if existing_idx is None else "none"))]

        def _refresh_rep_options(*_a) -> None:
            try:
                d_val = date.fromisoformat(var_start_d.get().strip())
            except Exception:
                d_val = init_d
            opts = describe_repeat_options(d_val, self._lang())
            rep_lbl_to_key.clear()
            rep_key_to_lbl.clear()
            for k, lbl in opts:
                rep_lbl_to_key[lbl] = k
                rep_key_to_lbl[k] = lbl
            cb_rep.configure(values=[lbl for _, lbl in opts])
            var_rep_lbl.set(rep_key_to_lbl.get(current_rep_key[0], opts[0][1]))

        custom_row = tk.Frame(sched_box, bg=p.shell)
        var_c_int = tk.StringVar(value=str(int(cur.get("custom_interval", 1) or 1)))
        cfreq_pairs = (
            [("DAILY", "day(s)"), ("WEEKLY", "week(s)"), ("MONTHLY", "month(s)"), ("YEARLY", "year(s)")]
            if is_en
            else [("DAILY", "ngày"), ("WEEKLY", "tuần"), ("MONTHLY", "tháng"), ("YEARLY", "năm")]
        )
        cfreq_k2l = dict(cfreq_pairs)
        cfreq_l2k = {v: k for k, v in cfreq_pairs}
        var_c_freq = tk.StringVar(value=cfreq_k2l.get(str(cur.get("custom_freq") or "YEARLY").upper(), cfreq_pairs[3][1]))
        c_wd_vars = [tk.BooleanVar(value=(i in (cur.get("custom_weekdays") or []))) for i in range(7)]

        tk.Label(custom_row, text="Every" if is_en else "Mỗi", bg=p.shell, fg=p.muted, font=("Segoe UI", 10)).pack(
            side="left", padx=(0, 6)
        )
        _, ent_cint = make_rounded_entry(
            custom_row, var_c_int, width_px=48, height=30, radius=8, fill=p.field, parent_bg=p.shell, fg=p.ink, insert_bg=p.accent, ph_fg=p.subtle, disabled_fg=p.subtle
        )
        ent_cint.master.pack(side="left", padx=(0, 6))
        cb_cfreq = make_pill_dropdown(
            custom_row,
            var_c_freq,
            values=[v for _, v in cfreq_pairs],
            palette=p,
            parent_bg=p.shell,
            width_px=96,
            height=30,
        )
        cb_cfreq.pack(side="left", padx=(0, 10))
        wd_frame = tk.Frame(custom_row, bg=p.shell)
        wd_lbls = EN_WEEKDAYS if is_en else VN_WEEKDAYS
        for wi, wlbl in enumerate(wd_lbls):
            make_modern_checkbox(wd_frame, text=wlbl, variable=c_wd_vars[wi], palette=p, parent_bg=p.shell).pack(
                side="left", padx=3
            )

        def _sync_rep_ui(*_a) -> None:
            sel_k = rep_lbl_to_key.get(var_rep_lbl.get(), current_rep_key[0])
            current_rep_key[0] = sel_k
            if sel_k == "custom":
                custom_row.pack(fill="x", pady=(8, 0))
                if cfreq_l2k.get(var_c_freq.get()) == "WEEKLY":
                    wd_frame.pack(side="left")
                else:
                    wd_frame.pack_forget()
            else:
                custom_row.pack_forget()

        cb_rep.bind("<<ComboboxSelected>>", _sync_rep_ui)
        cb_cfreq.bind("<<ComboboxSelected>>", _sync_rep_ui)
        _refresh_rep_options()
        _sync_rep_ui()

        # Elevated card ("Chi tiết sự kiện")
        card = tk.Frame(
            outer,
            bg=p.card,
            highlightbackground=p.border,
            highlightthickness=1,
            padx=18,
            pady=14,
        )
        card.pack(fill="both", expand=True)

        tab_bar = tk.Frame(card, bg=p.card)
        tab_bar.pack(fill="x")
        tab_lbl_wrap = tk.Frame(tab_bar, bg=p.card)
        tab_lbl_wrap.pack(side="left")
        tk.Label(
            tab_lbl_wrap,
            text="Event details" if is_en else "Chi tiết sự kiện",
            bg=p.card,
            fg=p.accent,
            font=("Segoe UI", 10, "bold"),
        ).pack(padx=4, pady=(0, 5))
        tk.Frame(tab_lbl_wrap, bg=p.accent, height=2).pack(fill="x")
        tk.Frame(card, bg=p.divider, height=1).pack(fill="x", pady=(0, 14))

        # Location row (no Google Meet row per user request)
        loc_row = tk.Frame(card, bg=p.card)
        loc_row.pack(fill="x", pady=(0, 12))
        tk.Label(loc_row, text="📍", bg=p.card, fg=p.muted, font=("Segoe UI", 12), width=3, anchor="w").pack(
            side="left"
        )
        _, ent_loc = make_rounded_entry(
            loc_row,
            var_loc,
            width_px=316,
            height=36,
            radius=8,
            fill=p.field,
            parent_bg=p.card,
            fg=p.ink,
            insert_bg=p.accent,
            ph_fg=p.subtle,
            disabled_fg=p.subtle,
            placeholder="Add location" if is_en else "Thêm vị trí",
        )
        ent_loc.master.pack(side="left", padx=(4, 8))
        make_pill_button(
            loc_row,
            "Maps",
            lambda: webbrowser.open(_build_maps_url(read_entry_clean(ent_loc, var_loc))),
            bg=p.tonal_bg,
            fg=p.tonal_fg,
            hover_bg=p.tonal_hover,
            parent_bg=p.card,
            pad_x=14,
            height=34,
            radius=8,
            font=("Segoe UI", 9, "bold"),
        ).pack(side="left")
        _make_crisp_info_button(
            loc_row,
            title="Event Location & Maps" if is_en else "Vị trí & Google Maps",
            message=(
                "• Leave empty & click 'Maps': opens Google Maps so you can look up a place and copy its address or link back here.\n\n"
                "• Type an address/place or paste a Google Maps link: click 'Maps' to preview it directly."
                if is_en
                else "• Khi ô vị trí đang trống: bấm 'Maps' sẽ mở thẳng Google Maps để bạn tìm địa điểm rồi copy địa chỉ hoặc link dán lại vào đây.\n\n"
                "• Khi đã nhập tên địa điểm, địa chỉ hoặc dán link Google Maps: bấm 'Maps' sẽ mở trực tiếp địa điểm đó."
            ),
            palette=p,
            parent_bg=p.card,
            size=22,
            ok_text="Got it" if is_en else "Đã hiểu",
        ).pack(side="left", padx=(6, 0))

        # Multi-notification rows + "+ Thêm thông báo"
        unit_pairs = (
            [("minutes", "minutes"), ("hours", "hours"), ("days", "days"), ("weeks", "weeks")]
            if is_en
            else [("minutes", "phút"), ("hours", "giờ"), ("days", "ngày"), ("weeks", "tuần")]
        )
        unit_key_to_lbl = dict(unit_pairs)
        unit_lbl_to_key = {v: k for k, v in unit_pairs}

        not_outer = tk.Frame(card, bg=p.card)
        not_outer.pack(fill="x", pady=(0, 12))
        tk.Label(not_outer, text="🔔", bg=p.card, fg=p.muted, font=("Segoe UI", 12), width=3, anchor="nw").pack(
            side="left", pady=(4, 0)
        )
        not_col = tk.Frame(not_outer, bg=p.card)
        not_col.pack(side="left", fill="x", expand=True, padx=(4, 0))
        not_rows_wrap = tk.Frame(not_col, bg=p.card)
        not_rows_wrap.pack(fill="x")

        notif_entries: list[dict] = []

        def _refresh_notif_visibility() -> None:
            is_ad = bool(var_all_day.get())
            for r in notif_entries:
                u_k = unit_lbl_to_key.get(r["unit_var"].get(), "days")
                need_at = is_ad or u_k in ("days", "weeks")
                if need_at:
                    r["at_lbl"].pack(side="left", padx=(6, 4))
                    r["at_shell"].pack(side="left")
                else:
                    r["at_lbl"].pack_forget()
                    r["at_shell"].pack_forget()
            if not notif_entries:
                lbl_no_notif.pack(anchor="w", pady=(4, 4))
            else:
                lbl_no_notif.pack_forget()

        def _add_notif_row(val_init: int = 1, unit_init: str = "days", at_init: str = "5:00PM") -> None:
            rf = tk.Frame(not_rows_wrap, bg=p.card)
            rf.pack(fill="x", pady=(0, 6))

            badge_img = make_rounded_rect_photo(rf, 96, 32, 8, p.field)
            badge = tk.Label(
                rf,
                text="Notify" if is_en else "Thông báo",
                image=badge_img,
                compound="center",
                bg=p.card,
                fg=p.ink,
                font=("Segoe UI", 10),
            )
            badge._pill_refs = (badge_img,)  # type: ignore[attr-defined]
            badge.pack(side="left")

            tk.Label(
                rf,
                text="before" if is_en else "trước",
                bg=p.card,
                fg=p.muted,
                font=("Segoe UI", 10),
            ).pack(side="left", padx=(8, 6))

            v_val = tk.StringVar(value=str(val_init))
            v_unit = tk.StringVar(value=unit_key_to_lbl.get(unit_init, unit_pairs[2][1]))
            v_at = tk.StringVar(value=at_init)

            val_shell, _ = make_rounded_entry(
                rf, v_val, width_px=48, height=32, radius=8, fill=p.field, parent_bg=p.card, fg=p.ink, insert_bg=p.accent, ph_fg=p.subtle, disabled_fg=p.subtle
            )
            val_shell.pack(side="left", padx=(0, 6))

            cb_u = make_pill_dropdown(
                rf,
                v_unit,
                values=[v for _, v in unit_pairs],
                palette=p,
                parent_bg=p.card,
                width_px=86,
                height=32,
            )
            cb_u.pack(side="left")
            cb_u.bind("<<ComboboxSelected>>", lambda _e: _refresh_notif_visibility())

            at_lbl = tk.Label(rf, text="at" if is_en else "lúc", bg=p.card, fg=p.muted, font=("Segoe UI", 10))
            at_shell, _ = make_rounded_entry(
                rf, v_at, width_px=82, height=32, radius=8, fill=p.field, parent_bg=p.card, fg=p.ink, insert_bg=p.accent, ph_fg=p.subtle, disabled_fg=p.subtle
            )

            row_rec = {
                "frame": rf,
                "val_var": v_val,
                "unit_var": v_unit,
                "at_var": v_at,
                "at_lbl": at_lbl,
                "at_shell": at_shell,
            }
            notif_entries.append(row_rec)

            def _rm_row(_e=None) -> None:
                if row_rec in notif_entries:
                    notif_entries.remove(row_rec)
                rf.destroy()
                _refresh_notif_visibility()

            btn_rm = tk.Label(
                rf,
                text="✕",
                bg=p.card,
                fg=p.muted,
                font=("Segoe UI", 10),
                padx=6,
                cursor="hand2",
            )
            btn_rm.pack(side="right")
            btn_rm.bind("<Enter>", lambda _e: btn_rm.configure(fg=p.danger_fg))
            btn_rm.bind("<Leave>", lambda _e: btn_rm.configure(fg=p.muted))
            btn_rm.bind("<Button-1>", _rm_row)
            _refresh_notif_visibility()

        lbl_no_notif = tk.Label(
            not_col,
            text="No notifications" if is_en else "Không có thông báo",
            bg=p.card,
            fg=p.subtle,
            font=("Segoe UI", 10),
        )

        init_rules = cur.get("notifications")
        if isinstance(init_rules, list):
            for nr in init_rules:
                if isinstance(nr, dict):
                    _add_notif_row(
                        int(nr.get("value", 1)),
                        str(nr.get("unit") or "days"),
                        str(nr.get("at") or "5:00PM"),
                    )
        elif bool(cur.get("notify_enabled", True)):
            def_u = str(cur.get("notify_unit") or ("days" if var_all_day.get() else "minutes"))
            def_v = int(cur.get("notify_value", 1 if var_all_day.get() else 15))
            def_at = str(cur.get("notify_at") or "5:00PM")
            _add_notif_row(def_v, def_u, def_at)
        else:
            _refresh_notif_visibility()

        btn_add_notif = tk.Label(
            not_col,
            text="+ Add notification" if is_en else "+ Thêm thông báo",
            bg=p.card,
            fg=p.accent,
            font=("Segoe UI", 10, "bold"),
            cursor="hand2",
        )
        btn_add_notif.pack(anchor="w", pady=(2, 0))
        btn_add_notif.bind(
            "<Button-1>",
            lambda _e: _add_notif_row(1 if var_all_day.get() else 15, "days" if var_all_day.get() else "minutes", "5:00PM"),
        )

        # Description / Notes multi-line soft field
        desc_row = tk.Frame(card, bg=p.card)
        desc_row.pack(fill="both", expand=True)
        tk.Label(desc_row, text="≡", bg=p.card, fg=p.muted, font=("Segoe UI", 13), width=3, anchor="nw").pack(
            side="left", pady=(4, 0)
        )
        notes_wrap = tk.Frame(desc_row, bg=p.field, padx=10, pady=8)
        notes_wrap.pack(side="left", fill="both", expand=True, padx=(4, 0))
        txt_notes = tk.Text(
            notes_wrap,
            height=4,
            width=44,
            bg=p.field,
            fg=p.ink,
            insertbackground=p.accent,
            font=("Segoe UI", 10),
            bd=0,
            relief="flat",
            highlightthickness=0,
            wrap="word",
        )
        txt_notes.pack(fill="both", expand=True)
        notes_ph = "Add description" if is_en else "Thêm nội dung mô tả"
        init_notes = str(cur.get("notes") or "")
        notes_ph_active = [False]
        if init_notes:
            txt_notes.insert("1.0", init_notes)
        else:
            notes_ph_active[0] = True
            txt_notes.insert("1.0", notes_ph)
            txt_notes.configure(fg=p.subtle)

        def _notes_focus_in(_e=None) -> None:
            if notes_ph_active[0]:
                notes_ph_active[0] = False
                txt_notes.delete("1.0", "end")
                txt_notes.configure(fg=p.ink)

        def _notes_focus_out(_e=None) -> None:
            if not txt_notes.get("1.0", "end-1c").strip():
                notes_ph_active[0] = True
                txt_notes.delete("1.0", "end")
                txt_notes.insert("1.0", notes_ph)
                txt_notes.configure(fg=p.subtle)

        txt_notes.bind("<FocusIn>", _notes_focus_in)
        txt_notes.bind("<FocusOut>", _notes_focus_out)

        def _sync_states(*_a) -> None:
            is_ad = bool(var_all_day.get())
            if is_ad:
                tm_wrap.pack_forget()
            else:
                tm_wrap.pack(side="left")
            _refresh_notif_visibility()

        var_all_day.trace_add("write", _sync_states)
        _sync_states()

        def _save_event() -> None:
            title_v = read_entry_clean(ent_title, var_title)
            if not title_v:
                messagebox.showwarning(
                    "Missing title" if is_en else "Thiếu tiêu đề",
                    "Please enter a title for the reminder/event." if is_en else "Vui lòng nhập tiêu đề sự kiện / nhắc nhở.",
                    parent=win,
                )
                return
            try:
                sd = date.fromisoformat(var_start_d.get().strip())
                ed = date.fromisoformat((var_end_d.get().strip() or sd.isoformat()))
            except ValueError:
                messagebox.showwarning(
                    "Invalid date" if is_en else "Sai định dạng ngày",
                    "Dates must be YYYY-MM-DD (e.g. 2026-12-02)." if is_en else "Ngày phải theo định dạng YYYY-MM-DD (ví dụ 2026-12-02).",
                    parent=win,
                )
                return
            if ed < sd:
                ed = sd

            all_day_v = bool(var_all_day.get())
            sh, sm = parse_clock_time(var_start_t.get(), (9, 0))
            eh, em = parse_clock_time(var_end_t.get(), ((sh + 1) % 24, sm))

            parsed_rules: list[dict] = []
            for r in notif_entries:
                try:
                    nv = max(0, min(999, int(r["val_var"].get().strip() or "0")))
                except ValueError:
                    messagebox.showwarning(
                        "Invalid number" if is_en else "Số thông báo sai",
                        "Notification lead value must be an integer." if is_en else "Giá trị nhắc trước phải là số nguyên.",
                        parent=win,
                    )
                    return
                rh, rm = parse_clock_time(r["at_var"].get(), (17, 0))
                parsed_rules.append(
                    {
                        "type": "notification",
                        "value": nv,
                        "unit": unit_lbl_to_key.get(r["unit_var"].get(), "days"),
                        "at": f"{rh:02d}:{rm:02d}",
                    }
                )

            first_rule = parsed_rules[0] if parsed_rules else {"value": 1, "unit": "days", "at": "17:00"}

            rep_k = rep_lbl_to_key.get(var_rep_lbl.get(), current_rep_key[0])
            try:
                c_int = max(1, min(999, int(var_c_int.get().strip() or "1")))
            except ValueError:
                c_int = 1
            c_freq = cfreq_l2k.get(var_c_freq.get(), "YEARLY")
            c_wds = [i for i, v in enumerate(c_wd_vars) if v.get()]
            rrule_str = build_rrule_from_preset(rep_k, sd, c_int, c_freq, c_wds)
            notes_val = "" if notes_ph_active[0] else txt_notes.get("1.0", "end-1c").strip()

            ev_dict = {
                "id": str(cur.get("id") or f"local-{uuid.uuid4().hex[:10]}"),
                "enabled": bool(cur.get("enabled", True)),
                "title": title_v,
                "start_date": sd.isoformat(),
                "end_date": ed.isoformat(),
                "all_day": all_day_v,
                "start_time": f"{sh:02d}:{sm:02d}",
                "end_time": f"{eh:02d}:{em:02d}",
                "repeat": rep_k,
                "custom_interval": c_int,
                "custom_freq": c_freq,
                "custom_weekdays": c_wds,
                "rrule": rrule_str,
                "location": read_entry_clean(ent_loc, var_loc),
                "notes": notes_val,
                "notifications": parsed_rules,
                "notify_enabled": bool(parsed_rules),
                "notify_value": int(first_rule["value"]),
                "notify_unit": str(first_rule["unit"]),
                "notify_at": str(first_rule["at"]),
            }

            updated = list(self.cfg.get("local_events", []))
            if existing_idx is not None and 0 <= existing_idx < len(updated):
                updated[existing_idx] = ev_dict
            else:
                updated.append(ev_dict)
            self._update_config(lambda c, up=updated: c.__setitem__("local_events", up), persist=True)
            self._notified_reminders = {k for k in self._notified_reminders if ev_dict["id"] not in k}
            win.destroy()
            self._reload_local_calendar_now()
            if on_saved is not None:
                on_saved()

        save_action[0] = _save_event
        ent_title.focus_set()
        self._reveal_popup_window(win)

    def open_settings(
        self,
        draft: dict | None = None,
        restore_pos: tuple[int, int] | None = None,
    ) -> None:
        is_en = self._lang() == "en"
        if draft is None and self._settings_win is not None and self._settings_win.winfo_exists():
            self._settings_win.lift()
            return
        if self._settings_win is not None and self._settings_win.winfo_exists():
            try:
                self._settings_win.destroy()
            except Exception:
                pass

        d_src = draft or {}
        style_labels = {
            "aqua": "Aqua Splash",
            "pixel": "Pixel (Material 3)",
            "xiaomi": "Xiaomi HyperOS",
            "botanical": "Ocean Calm",
            "serif": "Paper Serif",
            "sans": "Sans (E-Ink)",
        }
        style_swatches = {
            "aqua": ("#85CED1", "#147D86", "#0D191C"),
            "pixel": ("#6B5B95", "#D7F0E0", "#FDE5D7"),
            "xiaomi": ("#FF6900", "#1498D5", "#1F2430"),
            "botanical": ("#2B6E90", "#D8EAF4", "#5AA5CC"),
            "serif": ("#2B4C7E", "#EFE7D6", "#9E3B2B"),
            "sans": ("#1A1A1A", "#E8E8E4", "#C82829"),
        }
        style_sub_labels = {
            "aqua": ("Aqua Splash", "Aqua Splash"),
            "pixel": ("Pastel Bento", "Bento đa sắc nhẹ"),
            "xiaomi": ("Hyper Glass", "Sắc nét HyperOS"),
            "botanical": ("Mist Blue", "Xanh dương dịu mắt"),
            "serif": ("Editorial Ink", "Báo giấy cổ điển"),
            "sans": ("Crisp E-Ink", "Tối giản tương phản"),
        }
        style_rev = {v: k for k, v in style_labels.items()}
        s_init = str(d_src.get("style", self.cfg.get("style", "serif"))).lower()
        if s_init == "esl":
            s_init = "sans"
        elif s_init not in style_labels:
            s_init = "serif"
        t_init = str(d_src.get("theme", self.cfg.get("theme", "auto"))).lower()
        if t_init not in ("auto", "system", "light", "dark"):
            t_init = "auto"

        active_tab_key = str(d_src.get("active_tab", "appearance"))
        if active_tab_key not in ("appearance", "personalize", "calendars", "weather", "system", "about"):
            active_tab_key = "appearance"

        p = self._dialog_palette(style_override=s_init, theme_override=t_init)
        cur_p = [p]

        win = tk.Toplevel(self.root)
        win.withdraw()
        self._settings_win = win
        win.title(f"Desk Widget Settings (v{APP_VERSION})" if is_en else f"Cài đặt Desk Widget (v{APP_VERSION})")
        win.configure(bg=p.shell)
        win.resizable(True, True)
        win.minsize(560, 480)
        attach_popup_resize(win, min_w=560, min_h=480, border_bg=p.shell)
        _set_window_icon(win, _active_icon_path(self.cfg))
        apply_modern_ttk_style(win, p)

        outer = tk.Frame(win, bg=p.shell, padx=18, pady=14)
        outer.pack(fill="both", expand=True)

        # Header Bar
        style_hdr = tk.Frame(outer, bg=p.shell)
        style_hdr.pack(fill="x", pady=(0, 12))
        lbl_hdr_title = tk.Label(
            style_hdr,
            text=("Settings" if is_en else "Cài đặt") + f" · {style_labels[s_init]}",
            bg=p.shell,
            fg=p.ink,
            font=("Segoe UI", 12, "bold"),
        )
        lbl_hdr_title.pack(side="left")
        badge_img = make_rounded_rect_photo(style_hdr, 84, 24, 12, p.tonal_bg)
        b_lbl = tk.Label(
            style_hdr,
            text="Dark" if p.is_dark else "Light",
            image=badge_img,
            compound="center",
            bg=p.shell,
            fg=p.tonal_fg,
            font=("Segoe UI", 9, "bold"),
        )
        b_lbl._pill_refs = (badge_img,)  # type: ignore[attr-defined]

        def _retheme_badge(_op, np: DialogPalette, _cm) -> None:
            nb = make_rounded_rect_photo(style_hdr, 84, 24, 12, np.tonal_bg)
            b_lbl._pill_refs = (nb,)  # type: ignore[attr-defined]
            b_lbl.configure(image=nb, bg=np.shell, fg=np.tonal_fg, text="Dark" if np.is_dark else "Light")

        b_lbl._retheme_fn = _retheme_badge  # type: ignore[attr-defined]
        b_lbl.pack(side="right")

        # Main Split: Left Sidebar + Right Content Card
        main_split = tk.Frame(outer, bg=p.shell)
        main_split.pack(fill="both", expand=True)

        sidebar = tk.Frame(main_split, bg=p.shell)
        sidebar.pack(side="left", fill="y", padx=(0, 14))

        content_card = tk.Frame(
            main_split,
            bg=p.card,
            highlightbackground=p.border,
            highlightthickness=1,
            width=588,
            height=406,
        )
        content_card.pack(side="left", fill="both", expand=True)

        # Declare all persistent settings state vars across all 4 tabs
        var_owner = tk.StringVar(value=str(d_src.get("owner_name", self.cfg.get("owner_name", "Desk Widget"))))
        align_labels = {"left": "Left", "center": "Center", "right": "Right"} if is_en else {"left": "Trái", "center": "Giữa", "right": "Phải"}
        align_rev = {v: k for k, v in align_labels.items()}
        var_align_set = tk.StringVar(
            value=align_labels.get(str(d_src.get("owner_align", self.cfg.get("owner_align", "center"))), align_labels["center"])
        )

        var_scale = tk.DoubleVar(value=float(d_src.get("scale", self.cfg.get("scale", 1.0))))
        var_style_set = tk.StringVar(value=style_labels[s_init])
        var_theme_set = tk.StringVar(value=t_init)
        var_temp_set = tk.StringVar(value=str(d_src.get("temp_unit", self.cfg.get("temp_unit", "C"))).upper())
        lang_labels = {"vi": "Tiếng Việt", "en": "English"}
        lang_rev = {v: k for k, v in lang_labels.items()}
        var_lang_set = tk.StringVar(value=lang_labels.get(str(d_src.get("language", self._lang())), "Tiếng Việt"))
        var_autostart_set = tk.BooleanVar(value=bool(d_src.get("auto_start", is_autostart_enabled())))
        var_topmost_set = tk.BooleanVar(value=bool(d_src.get("always_on_top", self.cfg.get("always_on_top", False))))
        var_lock_set = tk.BooleanVar(value=self._is_position_locked())
        var_snap_set = tk.BooleanVar(value=bool(d_src.get("edge_snap", self.cfg.get("edge_snap", True))))
        var_local_color = tk.StringVar(
            value=normalize_color_hex(
                d_src.get("local_calendar_color", self.cfg.get("local_calendar_color")),
                DEFAULT_CALENDAR_COLORS[0],
            )
        )
        _lock_sync_guard = [False]

        def _on_lock_var_sync(locked: bool) -> None:
            _lock_sync_guard[0] = True
            try:
                var_lock_set.set(bool(locked))
            finally:
                _lock_sync_guard[0] = False

        self._settings_lock_sync = _on_lock_var_sync
        win.bind(
            "<Destroy>",
            lambda e: setattr(self, "_settings_lock_sync", None) if e.widget is win else None,
            add="+",
        )

        raw_logo_mode = str(d_src.get("logo_mode", self.cfg.get("logo_mode", "widget_bg"))).lower()
        if raw_logo_mode == "wallpaper":
            raw_logo_mode = "widget_bg"
        logo_labels = (
            {"widget_bg": "Default", "custom": "Custom circle", "none": "Hidden"}
            if is_en
            else {"widget_bg": "Mặc định", "custom": "Ảnh riêng", "none": "Ẩn icon"}
        )
        logo_rev = {v: k for k, v in logo_labels.items()}
        var_logo_set = tk.StringVar(value=logo_labels.get(raw_logo_mode, logo_labels["widget_bg"]))

        logo_pos_labels = (
            {
                "before_title": "Left of title",
                "after_title": "Right of title",
                "far_left": "Top-left",
                "far_right": "Top-right",
            }
            if is_en
            else {
                "before_title": "Trái chữ",
                "after_title": "Phải chữ",
                "far_left": "Góc trái",
                "far_right": "Góc phải",
            }
        )
        logo_pos_rev = {v: k for k, v in logo_pos_labels.items()}
        raw_logo_pos = str(d_src.get("logo_pos", self.cfg.get("logo_pos", "before_title"))).lower()
        var_logo_pos = tk.StringVar(value=logo_pos_labels.get(raw_logo_pos, logo_pos_labels["before_title"]))

        rem_cfg = self.cfg.get("reminder") if isinstance(self.cfg.get("reminder"), dict) else {}
        var_rem_enabled = tk.BooleanVar(value=bool(d_src.get("rem_enabled", (rem_cfg or {}).get("enabled", True))))
        var_rem_mins = tk.StringVar(value=str(d_src.get("rem_mins", int((rem_cfg or {}).get("minutes_before", 15)))))
        var_rem_sound = tk.BooleanVar(value=bool(d_src.get("rem_sound", (rem_cfg or {}).get("sound", True))))

        w_cfg = self.cfg["weather"]
        var_auto_loc = tk.BooleanVar(value=bool(d_src.get("auto_location", w_cfg.get("auto_location", True))))
        var_city = tk.StringVar(value=str(d_src.get("city", w_cfg.get("city", "Hà Nội"))))
        var_lat = tk.StringVar(value=str(d_src.get("latitude", w_cfg.get("latitude", 21.0184))))
        var_lon = tk.StringVar(value=str(d_src.get("longitude", w_cfg.get("longitude", 105.8461))))
        var_use_waqi = tk.BooleanVar(value=bool(d_src.get("use_waqi", w_cfg.get("use_waqi", False))))
        var_waqi_token = tk.StringVar(value=str(getattr(self, "_waqi_token", "") or ""))
        var_tz = tk.StringVar(value=str(d_src.get("timezone", self.cfg.get("timezone", "Asia/Ho_Chi_Minh"))))
        tz_labels: dict[str, str] = {iana: lbl for iana, lbl in WORLD_TIMEZONES}
        cur_tz_id = var_tz.get().strip() or "Asia/Ho_Chi_Minh"
        if cur_tz_id not in tz_labels:
            tz_labels[cur_tz_id] = cur_tz_id
        tz_rev: dict[str, str] = {lbl: iana for iana, lbl in tz_labels.items()}
        var_tz_disp = tk.StringVar(value=tz_labels.get(cur_tz_id, cur_tz_id))

        cal_rows: list[dict] = []

        bg_mode_labels = (
            {"default": "Default (Per style)", "custom": "Custom background"}
            if is_en
            else {"default": "Mặc định theo Style", "custom": "Cá nhân hóa ảnh nền"}
        )
        bg_mode_rev = {v: k for k, v in bg_mode_labels.items()}
        raw_bg_mode = str(d_src.get("bg_mode", self._effective_bg_mode())).lower()
        var_bg_mode = tk.StringVar(value=bg_mode_labels.get(raw_bg_mode, bg_mode_labels["default"]))

        bg_pos_labels = (
            {
                "cover": "Fill center",
                "top": "Top",
                "bottom": "Bottom",
                "left": "Left panel",
                "right": "Right panel",
                "bottom_right": "Bottom-right",
            }
            if is_en
            else {
                "cover": "Phủ giữa",
                "top": "Canh trên",
                "bottom": "Canh dưới",
                "left": "Cột trái",
                "right": "Cột phải",
                "bottom_right": "Góc phải dưới",
            }
        )
        bg_pos_rev = {v: k for k, v in bg_pos_labels.items()}
        raw_bg_pos = str(d_src.get("bg_pos", self.cfg.get("bg_pos", "cover"))).lower()
        var_bg_pos = tk.StringVar(value=bg_pos_labels.get(raw_bg_pos, bg_pos_labels["cover"]))
        var_bg_tone = tk.StringVar(value=str(d_src.get("bg_tone", self.cfg.get("bg_tone", "original"))).lower())
        var_bg_zoom = tk.DoubleVar(value=float(d_src.get("bg_zoom", self.cfg.get("bg_zoom", 1.0))))
        var_bg_ox = tk.DoubleVar(value=float(d_src.get("bg_offset_x", self.cfg.get("bg_offset_x", 0.0))))
        var_bg_oy = tk.DoubleVar(value=float(d_src.get("bg_offset_y", self.cfg.get("bg_offset_y", 0.0))))
        var_bg_op = tk.DoubleVar(value=float(d_src.get("bg_opacity", self.cfg.get("bg_opacity", 0.55))))

        def _sync_media_fields(
            m=None,
            logo_pos=None,
            bg_pos=None,
            bg_mode=None,
            bg_tone=None,
            bg_zoom=None,
            bg_offset_x=None,
            bg_offset_y=None,
            bg_opacity=None,
        ) -> None:
            if m is not None and m in logo_labels:
                var_logo_set.set(logo_labels[m])
            if logo_pos is not None and logo_pos in logo_pos_labels:
                var_logo_pos.set(logo_pos_labels[logo_pos])
            if bg_pos is not None and bg_pos in bg_pos_labels:
                var_bg_pos.set(bg_pos_labels[bg_pos])
            if bg_tone is not None:
                var_bg_tone.set(str(bg_tone).lower())
            if bg_zoom is not None:
                var_bg_zoom.set(float(bg_zoom))
            if bg_offset_x is not None:
                var_bg_ox.set(float(bg_offset_x))
            if bg_offset_y is not None:
                var_bg_oy.set(float(bg_offset_y))
            if bg_opacity is not None:
                var_bg_op.set(float(bg_opacity))
            if bg_mode is not None and bg_mode in bg_mode_labels:
                var_bg_mode.set(bg_mode_labels[bg_mode])

        self._settings_logo_sync = _sync_media_fields
        win.bind("<Destroy>", lambda e: setattr(self, "_settings_logo_sync", None) if e.widget is win else None, add="+")

        def _sync_live_widget_preview(_e=None) -> None:
            self._preview_style = style_rev.get(var_style_set.get(), s_init)
            self._preview_theme = var_theme_set.get()
            try:
                self._preview_scale = float(var_scale.get())
            except Exception:
                self._preview_scale = None
            self._preview_align = align_rev.get(var_align_set.get(), "center")
            self._preview_logo_mode = logo_rev.get(var_logo_set.get(), "widget_bg")
            self._preview_logo_pos = logo_pos_rev.get(var_logo_pos.get(), "before_title")
            self._preview_bg_mode = bg_mode_rev.get(var_bg_mode.get(), "default")
            self._preview_bg_pos = bg_pos_rev.get(var_bg_pos.get(), "cover")
            self._preview_bg_tone = var_bg_tone.get()
            self._preview_bg_zoom = float(var_bg_zoom.get())
            self._preview_bg_offset_x = float(var_bg_ox.get())
            self._preview_bg_offset_y = float(var_bg_oy.get())
            self._preview_bg_opacity = float(var_bg_op.get())
            self._redraw_from_state()

        style_tile_refs: dict[str, dict] = {}

        def _refresh_appearance_badges() -> None:
            ap = cur_p[0]
            new_style = style_rev.get(var_style_set.get(), s_init)
            new_theme = var_theme_set.get()
            lbl_hdr_title.configure(text=("Settings" if is_en else "Cài đặt") + f" · {style_labels.get(new_style, new_style)}")
            prev_p = self._dialog_palette(style_override=new_style, theme_override=new_theme)
            b_lbl.configure(text="Dark" if prev_p.is_dark else "Light")
            cards_grid.configure(bg=ap.card)
            for sk, tref in style_tile_refs.items():
                is_sel = sk == new_style
                t_bg = ap.tonal_bg if is_sel else ap.field
                t_bd = ap.accent if is_sel else ap.border
                t_fg = ap.tonal_fg if is_sel else ap.ink
                s_fg = ap.tonal_fg if is_sel else ap.muted
                tref["tile"].configure(bg=t_bg, highlightbackground=t_bd, highlightthickness=2 if is_sel else 1)
                tref["sw_row"].configure(bg=t_bg)
                for sw_l in tref["sw_lbls"]:
                    sw_l.configure(bg=t_bg)
                tref["chk"].configure(text="✓" if is_sel else "", bg=t_bg, fg=ap.accent)
                tref["t_lbl"].configure(bg=t_bg, fg=t_fg)
                tref["s_lbl"].configure(bg=t_bg, fg=s_fg)

        def _live_switch_palette(_e=None) -> None:
            new_style = style_rev.get(var_style_set.get(), s_init)
            new_theme = var_theme_set.get()
            new_p = self._dialog_palette(style_override=new_style, theme_override=new_theme)
            old_p = cur_p[0]
            if new_p != old_p:
                retheme_dialog_tree(win, old_p, new_p)
                cur_p[0] = new_p
                sidebar.configure(bg=new_p.shell)
                nav_colors_changed = (
                    new_p.shell != old_p.shell
                    or new_p.field != old_p.field
                    or new_p.accent != old_p.accent
                )
                for ni in nav_items.values():
                    cv = ni["canvas"]
                    cv.configure(bg=new_p.shell)
                    if nav_colors_changed:
                        nw_i = int(cv.cget("width"))
                        nh_i = int(cv.cget("height"))
                        n_idle = make_rounded_rect_photo(sidebar, nw_i, nh_i, 10, new_p.shell)
                        n_hover = make_rounded_rect_photo(sidebar, nw_i, nh_i, 10, new_p.field)
                        n_act = make_rounded_rect_photo(sidebar, nw_i, nh_i, 10, new_p.accent)
                        cv._nav_refs = (n_idle, n_hover, n_act)  # type: ignore[attr-defined]
                        ni["img_idle"] = n_idle
                        ni["img_hover"] = n_hover
                        ni["img_active"] = n_act
                _select_tab(active_tab_key)
            _refresh_appearance_badges()
            _sync_live_widget_preview()

        def _cancel_settings(_e=None) -> None:
            self._clear_live_preview()
            try:
                win.destroy()
            except Exception:
                pass
            self._redraw_from_state()

        win.bind("<Escape>", _cancel_settings)
        win.protocol("WM_DELETE_WINDOW", _cancel_settings)

        # ── Tab Pages & Sidebar Navigation (6 Tabs) ──────────────────────────────
        tab_specs = (
            ("appearance", "Appearance" if is_en else "Giao diện"),
            ("personalize", "Title, Logo & Background" if is_en else "Tiêu đề, Logo & Nền"),
            ("calendars", "Calendars & Reminders" if is_en else "Lịch & Nhắc nhở"),
            ("weather", "Weather & Timezone" if is_en else "Thời tiết & Múi giờ"),
            ("system", "System & Window" if is_en else "Hệ thống & Cửa sổ"),
            ("about", "About" if is_en else "Giới thiệu"),
        )
        tab_pages: dict[str, tk.Frame] = {}
        nav_items: dict[str, dict] = {}
        copy_mail_after_id: list[str | None] = [None]

        for key, _lbl in tab_specs:
            pg = tk.Frame(content_card, bg=p.card, padx=18, pady=15)
            tab_pages[key] = pg

        sidebar._skip_retheme = True  # type: ignore[attr-defined]

        def _select_tab(key: str) -> None:
            nonlocal active_tab_key
            active_tab_key = key
            ap = cur_p[0]
            for k_it, pg_it in tab_pages.items():
                if k_it == key:
                    pg_it.pack(fill="both", expand=True)
                else:
                    pg_it.pack_forget()
            for k_it, ni in nav_items.items():
                is_act = k_it == key
                cv = ni["canvas"]
                cv.itemconfigure(ni["bg_id"], image=ni["img_active"] if is_act else ni["img_idle"])
                cv.itemconfigure(
                    ni["txt_id"],
                    fill=ap.accent_fg if is_act else ap.muted,
                    font=("Segoe UI", 10, "bold" if is_act else "normal"),
                )

        for key, nav_txt in tab_specs:
            nav_w, nav_h = 196, 38
            img_idle = make_rounded_rect_photo(sidebar, nav_w, nav_h, 10, p.shell)
            img_hover = make_rounded_rect_photo(sidebar, nav_w, nav_h, 10, p.field)
            img_active = make_rounded_rect_photo(sidebar, nav_w, nav_h, 10, p.accent)
            cv = tk.Canvas(
                sidebar,
                width=nav_w,
                height=nav_h,
                bg=p.shell,
                highlightthickness=0,
                bd=0,
                cursor="hand2",
            )
            bg_id = cv.create_image(0, 0, anchor="nw", image=img_idle)
            txt_id = cv.create_text(
                14,
                nav_h // 2,
                anchor="w",
                text=nav_txt,
                fill=p.muted,
                font=("Segoe UI", 10),
            )
            cv._nav_refs = (img_idle, img_hover, img_active)  # type: ignore[attr-defined]
            cv.pack(fill="x", pady=(0, 5))
            nav_items[key] = {
                "canvas": cv,
                "bg_id": bg_id,
                "txt_id": txt_id,
                "img_idle": img_idle,
                "img_hover": img_hover,
                "img_active": img_active,
            }
            cv.bind("<Button-1>", lambda _ev, k=key: _select_tab(k))
            cv.bind(
                "<Enter>",
                lambda _ev, k=key: nav_items[k]["canvas"].itemconfigure(nav_items[k]["bg_id"], image=nav_items[k]["img_hover"])
                if active_tab_key != k
                else None,
            )
            cv.bind(
                "<Leave>",
                lambda _ev, k=key: nav_items[k]["canvas"].itemconfigure(nav_items[k]["bg_id"], image=nav_items[k]["img_idle"])
                if active_tab_key != k
                else None,
            )

        # ── TAB 1: Appearance (6 Visual Style Cards + Dropdowns) ─────────────────
        pg_app = tab_pages["appearance"]
        tk.Label(
            pg_app,
            text="Widget & Settings Style" if is_en else "Phong cách Widget & Cài đặt",
            bg=p.card,
            fg=p.accent,
            font=("Segoe UI", 10, "bold"),
            anchor="w",
        ).pack(anchor="w", pady=(0, 10))

        cards_grid = tk.Frame(pg_app, bg=p.card)
        cards_grid._skip_retheme = True  # type: ignore[attr-defined]
        cards_grid.pack(fill="x", pady=(0, 10))
        for col_idx in range(3):
            cards_grid.columnconfigure(col_idx, weight=1)

        def _pick_style_card(s_key: str) -> None:
            var_style_set.set(style_labels[s_key])
            _live_switch_palette()

        for idx, (s_key, s_title) in enumerate(style_labels.items()):
            r_i, c_i = divmod(idx, 3)
            is_cur = s_key == s_init
            tile_bg = p.tonal_bg if is_cur else p.field
            tile_bd = p.accent if is_cur else p.border
            tile_fg = p.tonal_fg if is_cur else p.ink
            sub_fg = p.tonal_fg if is_cur else p.muted
            sub_txt = style_sub_labels[s_key][0 if is_en else 1]

            tile = tk.Frame(
                cards_grid,
                bg=tile_bg,
                highlightbackground=tile_bd,
                highlightthickness=2 if is_cur else 1,
                padx=10,
                pady=6,
                cursor="hand2",
            )
            tile.grid(row=r_i, column=c_i, sticky="ew", padx=(0 if c_i == 0 else 6, 0 if c_i == 2 else 6), pady=(0, 6))

            sw_row = tk.Frame(tile, bg=tile_bg, cursor="hand2")
            sw_row.pack(fill="x", pady=(0, 4))
            sw_lbls: list[tk.Label] = []
            for sc in style_swatches[s_key]:
                sw_img = make_rounded_rect_photo(sw_row, 14, 14, 7, sc)
                sw_lbl = tk.Label(sw_row, image=sw_img, bg=tile_bg, bd=0, cursor="hand2")
                sw_lbl._pill_refs = (sw_img,)  # type: ignore[attr-defined]
                sw_lbl.pack(side="left", padx=(0, 4))
                sw_lbl.bind("<Button-1>", lambda _ev, k=s_key: _pick_style_card(k))
                sw_lbls.append(sw_lbl)
            chk_lbl = tk.Label(
                sw_row,
                text="✓" if is_cur else "",
                bg=tile_bg,
                fg=p.accent,
                font=("Segoe UI", 10, "bold"),
                cursor="hand2",
            )
            chk_lbl.pack(side="right")

            t_lbl = tk.Label(tile, text=s_title, bg=tile_bg, fg=tile_fg, font=("Segoe UI", 9, "bold"), anchor="w", cursor="hand2")
            t_lbl.pack(anchor="w")
            s_lbl = tk.Label(tile, text=sub_txt, bg=tile_bg, fg=sub_fg, font=("Segoe UI", 8), anchor="w", cursor="hand2")
            s_lbl.pack(anchor="w")

            style_tile_refs[s_key] = {
                "tile": tile,
                "sw_row": sw_row,
                "sw_lbls": sw_lbls,
                "chk": chk_lbl,
                "t_lbl": t_lbl,
                "s_lbl": s_lbl,
            }

            for w_part in (tile, sw_row, chk_lbl, t_lbl, s_lbl):
                w_part.bind("<Button-1>", lambda _ev, k=s_key: _pick_style_card(k))

        tk.Frame(pg_app, bg=p.divider, height=1).pack(fill="x", pady=(2, 14))

        tk.Label(
            pg_app,
            text="Display Options" if is_en else "Tùy chọn hiển thị",
            bg=p.card,
            fg=p.accent,
            font=("Segoe UI", 10, "bold"),
            anchor="w",
        ).pack(anchor="w", pady=(0, 10))

        app_opts = tk.Frame(pg_app, bg=p.card)
        app_opts.pack(fill="x")
        app_opts.columnconfigure(1, weight=1)
        app_opts.columnconfigure(3, weight=1)

        tk.Label(app_opts, text="Theme:" if is_en else "Chế độ sáng/tối:", bg=p.card, fg=p.ink, font=("Segoe UI", 10)).grid(
            row=0, column=0, sticky="w", padx=(0, 8), pady=(0, 10)
        )
        theme_cell = tk.Frame(app_opts, bg=p.card)
        theme_cell.grid(row=0, column=1, sticky="w", padx=(0, 14), pady=(0, 10))
        make_pill_dropdown(
            theme_cell,
            var_theme_set,
            values=["auto", "system", "light", "dark"],
            palette=p,
            parent_bg=p.card,
            width_px=130,
            height=32,
            command=lambda _v: _live_switch_palette(),
        ).pack(side="left")
        _make_crisp_info_button(
            theme_cell,
            title="Light/Dark mode" if is_en else "Chế độ sáng/tối",
            message=(
                "• auto: follows sunrise and sunset at the widget's location (the same location & timezone used for weather). "
                "Light after sunrise, dark after sunset — it shifts automatically with the seasons.\n\n"
                "• system: follows the Windows light/dark setting.\n\n"
                "• light / dark: always light or always dark."
                if is_en
                else "• auto: theo giờ mặt trời mọc và lặn tại vị trí của widget (cùng vị trí & múi giờ dùng cho thời tiết). "
                "Sáng sau khi mặt trời mọc, tối sau khi mặt trời lặn — tự thay đổi theo mùa.\n\n"
                "• system: theo chế độ sáng/tối của Windows.\n\n"
                "• light / dark: luôn sáng hoặc luôn tối."
            ),
            palette=p,
            parent_bg=p.card,
            size=22,
            ok_text="Got it" if is_en else "Đã hiểu",
        ).pack(side="left", padx=(6, 0))

        tk.Label(app_opts, text="Scale:" if is_en else "Cỡ widget:", bg=p.card, fg=p.ink, font=("Segoe UI", 10)).grid(
            row=0, column=2, sticky="w", padx=(0, 8), pady=(0, 10)
        )
        make_pill_dropdown(
            app_opts,
            var_scale,
            values=["0.85", "1.0", "1.2", "1.25", "1.4"],
            palette=p,
            parent_bg=p.card,
            width_px=116,
            height=32,
            command=lambda _v: _sync_live_widget_preview(),
        ).grid(row=0, column=3, sticky="w", pady=(0, 10))

        tk.Label(app_opts, text="Temp:" if is_en else "Đơn vị nhiệt:", bg=p.card, fg=p.ink, font=("Segoe UI", 10)).grid(
            row=1, column=0, sticky="w", padx=(0, 8)
        )
        make_pill_dropdown(
            app_opts,
            var_temp_set,
            values=["C", "F"],
            palette=p,
            parent_bg=p.card,
            width_px=130,
            height=32,
        ).grid(row=1, column=1, sticky="w", padx=(0, 14))

        tk.Label(app_opts, text="Language:" if is_en else "Ngôn ngữ:", bg=p.card, fg=p.ink, font=("Segoe UI", 10)).grid(
            row=1, column=2, sticky="w", padx=(0, 8)
        )
        make_pill_dropdown(
            app_opts,
            var_lang_set,
            values=["Tiếng Việt", "English"],
            palette=p,
            parent_bg=p.card,
            width_px=116,
            height=32,
        ).grid(row=1, column=3, sticky="w")

        # ── TAB 2: Personalize (Header Title, Logo & Background) ─────────────────
        pg_per = tab_pages["personalize"]
        tk.Label(
            pg_per,
            text="Widget Header" if is_en else "Tiêu đề Widget",
            bg=p.card,
            fg=p.accent,
            font=("Segoe UI", 10, "bold"),
            anchor="w",
        ).pack(anchor="w", pady=(0, 8))

        owner_row = tk.Frame(pg_per, bg=p.card)
        owner_row.pack(fill="x", pady=(0, 12))
        tk.Label(owner_row, text="Title:" if is_en else "Tên:", bg=p.card, fg=p.ink, font=("Segoe UI", 10)).pack(side="left")
        owner_shell, _ = make_rounded_entry(
            owner_row,
            var_owner,
            width_px=250,
            height=32,
            radius=8,
            fill=p.field,
            parent_bg=p.card,
            fg=p.ink,
            insert_bg=p.accent,
            ph_fg=p.subtle,
            disabled_fg=p.subtle,
        )
        owner_shell.pack(side="left", padx=(8, 12))
        tk.Label(owner_row, text="Align:" if is_en else "Căn lề:", bg=p.card, fg=p.muted, font=("Segoe UI", 10)).pack(
            side="left", padx=(0, 6)
        )
        make_pill_dropdown(
            owner_row,
            var_align_set,
            values=list(align_labels.values()),
            palette=p,
            parent_bg=p.card,
            width_px=112,
            height=32,
            command=lambda _v: _sync_live_widget_preview(),
        ).pack(side="left")

        tk.Frame(pg_per, bg=p.divider, height=1).pack(fill="x", pady=(2, 14))

        tk.Label(
            pg_per,
            text="Header Logo" if is_en else "Biểu tượng / Logo",
            bg=p.card,
            fg=p.accent,
            font=("Segoe UI", 10, "bold"),
            anchor="w",
        ).pack(anchor="w", pady=(0, 8))

        logo_row = tk.Frame(pg_per, bg=p.card)
        logo_row.pack(fill="x", pady=(0, 14))
        var_logo_summary = tk.StringVar()
        tk.Label(
            logo_row,
            textvariable=var_logo_summary,
            bg=p.card,
            fg=p.ink,
            font=("Segoe UI", 10),
            anchor="w",
        ).pack(side="left")
        make_pill_button(
            logo_row,
            "Change logo & placement..." if is_en else "Đổi logo & vị trí...",
            self._choose_custom_logo,
            bg=p.tonal_bg,
            fg=p.tonal_fg,
            hover_bg=p.tonal_hover,
            parent_bg=p.card,
            pad_x=14,
            height=30,
            radius=8,
            font=("Segoe UI", 9, "bold"),
        ).pack(side="right")

        tk.Frame(pg_per, bg=p.divider, height=1).pack(fill="x", pady=(2, 14))

        tk.Label(
            pg_per,
            text="Widget Background" if is_en else "Nền Widget",
            bg=p.card,
            fg=p.accent,
            font=("Segoe UI", 10, "bold"),
            anchor="w",
        ).pack(anchor="w", pady=(0, 8))

        bg_row = tk.Frame(pg_per, bg=p.card)
        bg_row.pack(fill="x", pady=(0, 8))
        var_bg_summary = tk.StringVar()
        tk.Label(
            bg_row,
            textvariable=var_bg_summary,
            bg=p.card,
            fg=p.ink,
            font=("Segoe UI", 10),
            anchor="w",
        ).pack(side="left")
        make_pill_button(
            bg_row,
            "Change background & placement..." if is_en else "Đổi nền & vị trí...",
            self._choose_widget_bg,
            bg=p.tonal_bg,
            fg=p.tonal_fg,
            hover_bg=p.tonal_hover,
            parent_bg=p.card,
            pad_x=14,
            height=30,
            radius=8,
            font=("Segoe UI", 9, "bold"),
        ).pack(side="right")

        def _refresh_media_summaries(*_a) -> None:
            lm_txt = var_logo_set.get()
            if logo_rev.get(lm_txt, "widget_bg") == "none":
                var_logo_summary.set(lm_txt)
            else:
                var_logo_summary.set(f"{lm_txt} · {var_logo_pos.get()}")
            bm_txt = var_bg_mode.get()
            if bg_mode_rev.get(bm_txt, "default") == "default":
                var_bg_summary.set(bm_txt)
            else:
                t_lbl = ("Negative" if is_en else "Âm bản") if var_bg_tone.get() == "negative" else ("Original" if is_en else "Ảnh gốc")
                op_p = int(round(float(var_bg_op.get()) * 100))
                var_bg_summary.set(f"{bm_txt} · {t_lbl} · {op_p}%")

        for _mv in (var_logo_set, var_logo_pos, var_bg_mode, var_bg_pos, var_bg_tone, var_bg_zoom, var_bg_op):
            _mv.trace_add("write", _refresh_media_summaries)
        _refresh_media_summaries()

        # ── TAB 3: Calendars & Reminders ─────────────────────────────────────────
        pg_cal = tab_pages["calendars"]
        hdr_cal = tk.Frame(pg_cal, bg=p.card)
        hdr_cal.pack(fill="x", pady=(0, 4))
        tk.Label(
            hdr_cal,
            text="Calendars (.ics links)" if is_en else "Danh sách lịch (.ics)",
            bg=p.card,
            fg=p.accent,
            font=("Segoe UI", 10, "bold"),
        ).pack(side="left")
        _make_crisp_info_button(
            hdr_cal,
            title="How to get an .ics link" if is_en else "Cách lấy link lịch (.ics)",
            message=(
                "• Google Calendar (web): Settings → select a calendar on the left → Integrate calendar → copy 'Secret address in iCal format' (.ics).\n\n"
                "• Outlook / Apple Calendar: copy the published iCal/ICS link, or paste a local .ics file path directly."
                if is_en
                else "• Google Calendar (máy tính): Cài đặt → chọn lịch bên trái → Tích hợp lịch → sao chép 'Địa chỉ bí mật ở định dạng iCal' (.ics).\n\n"
                "• Outlook / Apple Calendar: sao chép link chia sẻ iCal/ICS, hoặc dán đường dẫn file .ics lưu trên máy."
            ),
            palette=p,
            parent_bg=p.card,
            size=22,
            ok_text="Got it" if is_en else "Đã hiểu",
        ).pack(side="left", padx=(6, 0))

        tk.Label(
            pg_cal,
            text=(
                "Secret/public .ics URLs, Google Calendar embed URLs, or local .ics files"
                if is_en
                else "Hỗ trợ link .ics bí mật, công khai, Google embed URL hoặc file .ics trên máy"
            ),
            bg=p.card,
            fg=p.muted,
            font=("Segoe UI", 9),
            anchor="w",
        ).pack(anchor="w", pady=(0, 6))

        col_hdr = tk.Frame(pg_cal, bg=p.card)
        col_hdr.pack(fill="x", pady=(0, 2))
        tk.Label(col_hdr, text="On" if is_en else "Bật", width=3, bg=p.card, fg=p.subtle, font=("Segoe UI", 9), anchor="w").pack(
            side="left"
        )
        tk.Label(col_hdr, text="Color" if is_en else "Màu", width=4, bg=p.card, fg=p.subtle, font=("Segoe UI", 9), anchor="w").pack(
            side="left", padx=(2, 2)
        )
        tk.Label(col_hdr, text="Name" if is_en else "Tên lịch", width=14, bg=p.card, fg=p.subtle, font=("Segoe UI", 9), anchor="w").pack(
            side="left", padx=(4, 4)
        )
        tk.Label(col_hdr, text="Calendar URL / .ics path" if is_en else "Link URL / .ics", bg=p.card, fg=p.subtle, font=("Segoe UI", 9), anchor="w").pack(
            side="left"
        )

        cal_scroll_wrap = tk.Frame(pg_cal, bg=p.card, height=138)
        cal_scroll_wrap.pack(fill="x", pady=(0, 6))
        cal_scroll_wrap.pack_propagate(False)
        cal_canvas = tk.Canvas(cal_scroll_wrap, bg=p.card, highlightthickness=0, bd=0)
        cal_canvas.pack(side="left", fill="both", expand=True)
        cal_list_frame = tk.Frame(cal_canvas, bg=p.card)
        cal_win_id = cal_canvas.create_window((0, 0), window=cal_list_frame, anchor="nw")
        cal_list_frame.bind("<Configure>", lambda _e: cal_canvas.configure(scrollregion=cal_canvas.bbox("all")))
        cal_canvas.bind("<Configure>", lambda e: cal_canvas.itemconfigure(cal_win_id, width=e.width))

        def _on_cal_wheel(ev: tk.Event) -> None:
            units = mousewheel_units(int(getattr(ev, "delta", 0) or 0))
            if units:
                cal_canvas.yview_scroll(units, "units")

        cal_canvas.bind("<MouseWheel>", _on_cal_wheel)
        cal_list_frame.bind("<MouseWheel>", _on_cal_wheel)

        def _pick_hex_color(var_c: tk.StringVar, swatch_cv: tk.Canvas, title_txt: str) -> None:
            cur_hex = normalize_color_hex(var_c.get(), DEFAULT_CALENDAR_COLORS[0])
            res = colorchooser.askcolor(color=cur_hex, title=title_txt, parent=win)
            if res and res[1]:
                chosen = normalize_color_hex(res[1], cur_hex)
                var_c.set(chosen)
                swatch_cv.delete("all")
                swatch_cv.create_oval(2, 2, 18, 18, fill=chosen, outline=p.border, width=1)

        def _make_color_swatch(parent_w: tk.Misc, var_c: tk.StringVar, title_txt: str) -> tk.Canvas:
            c_hex = normalize_color_hex(var_c.get(), DEFAULT_CALENDAR_COLORS[0])
            cv = tk.Canvas(parent_w, width=20, height=20, bg=p.card, highlightthickness=0, bd=0, cursor="hand2")
            cv.create_oval(2, 2, 18, 18, fill=c_hex, outline=p.border, width=1)
            cv.bind("<Button-1>", lambda _e, vc=var_c, c_w=cv, tt=title_txt: _pick_hex_color(vc, c_w, tt))
            return cv

        def _add_cal_row(
            name_val: str = "",
            url_val: str = "",
            enabled_val: bool = True,
            cal_id: str = "",
            color_val: str = "",
        ) -> None:
            row_f = tk.Frame(cal_list_frame, bg=p.card)
            row_f.pack(fill="x", pady=3)
            row_f.bind("<MouseWheel>", _on_cal_wheel)
            v_en = tk.BooleanVar(value=enabled_val)
            v_name = tk.StringVar(value=name_val)
            v_url = tk.StringVar(value=url_val)
            fallback_col = DEFAULT_CALENDAR_COLORS[len(cal_rows) % len(DEFAULT_CALENDAR_COLORS)]
            v_color = tk.StringVar(value=normalize_color_hex(color_val, fallback_col))
            stable_id = str(cal_id or "").strip()

            make_modern_checkbox(row_f, text="", variable=v_en, palette=p, parent_bg=p.card).pack(side="left", padx=(0, 4))
            sw_cv = _make_color_swatch(row_f, v_color, "Calendar color" if is_en else "Chọn màu lịch")
            sw_cv.pack(side="left", padx=(0, 6))
            n_shell, _ = make_rounded_entry(
                row_f,
                v_name,
                width_px=112,
                height=30,
                radius=8,
                fill=p.field,
                parent_bg=p.card,
                fg=p.ink,
                insert_bg=p.accent,
                ph_fg=p.subtle,
                disabled_fg=p.subtle,
            )
            n_shell.pack(side="left", padx=(0, 6))
            u_shell, _ = make_rounded_entry(
                row_f,
                v_url,
                width_px=284,
                height=30,
                radius=8,
                fill=p.field,
                parent_bg=p.card,
                fg=p.ink,
                insert_bg=p.accent,
                ph_fg=p.subtle,
                disabled_fg=p.subtle,
                font=("Consolas", 9),
            )
            u_shell.pack(side="left", padx=(0, 6))

            def _remove() -> None:
                cal_rows.remove(entry)
                row_f.destroy()

            make_pill_button(
                row_f,
                "Del" if is_en else "Xóa",
                _remove,
                bg=p.danger_bg,
                fg=p.danger_fg,
                hover_bg=p.danger_hover,
                parent_bg=p.card,
                pad_x=11,
                height=28,
                radius=8,
                font=("Segoe UI", 9, "bold"),
            ).pack(side="left")
            entry = {
                "frame": row_f,
                "id": stable_id,
                "color": v_color,
                "enabled": v_en,
                "name": v_name,
                "url": v_url,
            }
            cal_rows.append(entry)

        existing_cals = d_src["calendars"] if "calendars" in d_src else self.cfg.get("calendars", [])
        if existing_cals:
            for c in existing_cals:
                _add_cal_row(
                    name_val=str(c.get("name") or ""),
                    url_val=str(c.get("url") or ""),
                    enabled_val=bool(c.get("enabled", True)),
                    cal_id=str(c.get("id") or ""),
                    color_val=str(c.get("color") or ""),
                )
        else:
            _add_cal_row(name_val="Personal" if is_en else "Cá nhân", url_val="", enabled_val=True)

        # Personal / Local reminders color picker row
        local_col_row = tk.Frame(pg_cal, bg=p.card)
        local_col_row.pack(fill="x", pady=(0, 4))
        _make_color_swatch(
            local_col_row,
            var_local_color,
            "Personal reminders color" if is_en else "Chọn màu Nhắc riêng",
        ).pack(side="left", padx=(0, 6))
        tk.Label(
            local_col_row,
            text=("Personal reminders color" if is_en else "Màu lịch Nhắc riêng"),
            bg=p.card,
            fg=p.muted,
            font=("Segoe UI", 9),
        ).pack(side="left")

        make_pill_button(
            hdr_cal,
            "+ Add calendar" if is_en else "+ Thêm link lịch",
            lambda: _add_cal_row(name_val=f"Cal {len(cal_rows) + 1}" if is_en else f"Lịch {len(cal_rows) + 1}", url_val="", enabled_val=True),
            bg=p.tonal_bg,
            fg=p.tonal_fg,
            hover_bg=p.tonal_hover,
            parent_bg=p.card,
            pad_x=12,
            height=28,
            radius=8,
            font=("Segoe UI", 9, "bold"),
        ).pack(side="right")

        tk.Frame(pg_cal, bg=p.divider, height=1).pack(fill="x", pady=(2, 10))

        tk.Label(
            pg_cal,
            text="Reminders" if is_en else "Nhắc nhở sự kiện",
            bg=p.card,
            fg=p.accent,
            font=("Segoe UI", 10, "bold"),
            anchor="w",
        ).pack(anchor="w", pady=(0, 6))

        rem_row = tk.Frame(pg_cal, bg=p.card)
        rem_row.pack(fill="x", pady=(0, 8))
        make_modern_checkbox(
            rem_row,
            text="Remind before:" if is_en else "Nhắc trước:",
            variable=var_rem_enabled,
            palette=p,
            parent_bg=p.card,
        ).pack(side="left")
        cb_rem_mins = make_pill_dropdown(
            rem_row,
            var_rem_mins,
            values=["0", "5", "10", "15", "20", "30", "45", "60"],
            palette=p,
            parent_bg=p.card,
            width_px=74,
            height=30,
        )
        cb_rem_mins.pack(side="left", padx=(8, 6))
        tk.Label(rem_row, text="min" if is_en else "phút", bg=p.card, fg=p.muted, font=("Segoe UI", 10)).pack(
            side="left", padx=(0, 14)
        )
        chk_rem_sound = make_modern_checkbox(
            rem_row,
            text="Sound" if is_en else "Âm báo",
            variable=var_rem_sound,
            palette=p,
            parent_bg=p.card,
        )
        chk_rem_sound.pack(side="left")

        rem_btn_row = tk.Frame(pg_cal, bg=p.card)
        rem_btn_row.pack(fill="x")
        make_pill_button(
            rem_btn_row,
            "Custom Reminders..." if is_en else "Quản lý nhắc lịch cá nhân...",
            self._open_reminders_manager,
            bg=p.tonal_bg,
            fg=p.tonal_fg,
            hover_bg=p.tonal_hover,
            parent_bg=p.card,
            pad_x=14,
            height=30,
            radius=8,
            font=("Segoe UI", 9, "bold"),
        ).pack(side="left")

        def _sync_rem_state(*_args) -> None:
            st = "normal" if var_rem_enabled.get() else "disabled"
            cb_rem_mins.configure(state=st)
            chk_rem_sound.configure(state=st)

        var_rem_enabled.trace_add("write", _sync_rem_state)
        _sync_rem_state()

        # ── TAB 4: Weather & Timezone ────────────────────────────────────────────
        pg_wx = tab_pages["weather"]
        tk.Label(
            pg_wx,
            text="Weather & Timezone (Open-Meteo)" if is_en else "Thời tiết & Múi giờ (Open-Meteo)",
            bg=p.card,
            fg=p.accent,
            font=("Segoe UI", 10, "bold"),
            anchor="w",
        ).pack(anchor="w", pady=(0, 8))

        auto_loc_row = tk.Frame(pg_wx, bg=p.card)
        auto_loc_row.pack(fill="x", pady=(0, 10))
        make_modern_checkbox(
            auto_loc_row,
            text=(
                "Auto-detect location & timezone via IP (uncheck to edit manually)"
                if is_en
                else "Tự động lấy vị trí & múi giờ theo IP (bỏ chọn để tự sửa)"
            ),
            variable=var_auto_loc,
            palette=p,
            parent_bg=p.card,
        ).pack(side="left")
        _make_crisp_info_button(
            auto_loc_row,
            title="IP Location & City Lookup" if is_en else "Định vị IP & Tìm tọa độ",
            message=(
                "• IP auto-detection estimates your city from your internet provider, which can sometimes point to a nearby province or ISP hub.\n\n"
                "• For exact local weather: uncheck this option, type your city name (e.g. Hanoi, Tokyo), then click 'Find coordinates' or press Enter to update lat/lon and timezone."
                if is_en
                else "• Định vị theo IP lấy vị trí ước lượng theo nhà mạng (đôi khi bị lệch sang tỉnh lân cận hoặc điểm đặt máy chủ).\n\n"
                "• Để thời tiết chính xác đúng khu vực: bỏ chọn ô này, nhập tên thành phố rồi bấm 'Tìm tọa độ' (hoặc nhấn Enter) để tự cập nhật vĩ độ, kinh độ và múi giờ."
            ),
            palette=p,
            parent_bg=p.card,
            size=22,
            ok_text="Got it" if is_en else "Đã hiểu",
        ).pack(side="left", padx=(6, 0))

        city_row = tk.Frame(pg_wx, bg=p.card)
        city_row.pack(fill="x", pady=(0, 10))
        tk.Label(city_row, text="City:" if is_en else "Thành phố:", bg=p.card, fg=p.ink, font=("Segoe UI", 10)).pack(
            side="left"
        )
        city_shell, ent_city = make_rounded_entry(
            city_row,
            var_city,
            width_px=235,
            height=32,
            radius=8,
            fill=p.field,
            parent_bg=p.card,
            fg=p.ink,
            insert_bg=p.accent,
            ph_fg=p.subtle,
            disabled_fg=p.subtle,
        )
        city_shell.pack(side="left", padx=(8, 10))
        ent_city.bind("<Return>", lambda _e: _lookup_city())

        def _set_tz_selection(tz_id: str) -> None:
            clean_id = (tz_id or "").strip()
            if not clean_id:
                return
            if clean_id not in tz_labels:
                tz_labels[clean_id] = clean_id
                tz_rev[clean_id] = clean_id
                cb_tz.configure(values=list(tz_labels.values()))
            var_tz.set(clean_id)
            var_tz_disp.set(tz_labels[clean_id])

        def _lookup_city() -> None:
            if bool(var_auto_loc.get()):
                return
            res = geocode_city_with_tz(var_city.get())
            if res:
                name, lat, lon, tz_id = res
                var_city.set(name)
                var_lat.set(f"{lat:.4f}")
                var_lon.set(f"{lon:.4f}")
                if tz_id:
                    _set_tz_selection(tz_id)
            else:
                messagebox.showwarning(
                    "Not found" if is_en else "Không tìm thấy",
                    "Could not resolve coordinates for this city." if is_en else "Không tìm thấy tọa độ thành phố này.",
                    parent=win,
                )

        btn_lookup = make_pill_button(
            city_row,
            "Find coordinates" if is_en else "Tìm tọa độ",
            _lookup_city,
            bg=p.tonal_bg,
            fg=p.tonal_fg,
            hover_bg=p.tonal_hover,
            parent_bg=p.card,
            pad_x=14,
            height=30,
            radius=8,
            font=("Segoe UI", 9, "bold"),
        )
        btn_lookup.pack(side="left")

        coord_row = tk.Frame(pg_wx, bg=p.card)
        coord_row.pack(fill="x", pady=(0, 8))
        tk.Label(coord_row, text="Lat:" if is_en else "Vĩ độ:", bg=p.card, fg=p.muted, font=("Segoe UI", 10)).pack(side="left")
        lat_shell, ent_lat = make_rounded_entry(
            coord_row,
            var_lat,
            width_px=116,
            height=32,
            radius=8,
            fill=p.field,
            parent_bg=p.card,
            fg=p.ink,
            insert_bg=p.accent,
            ph_fg=p.subtle,
            disabled_fg=p.subtle,
        )
        lat_shell.pack(side="left", padx=(8, 16))
        tk.Label(coord_row, text="Lon:" if is_en else "Kinh độ:", bg=p.card, fg=p.muted, font=("Segoe UI", 10)).pack(side="left")
        lon_shell, ent_lon = make_rounded_entry(
            coord_row,
            var_lon,
            width_px=116,
            height=32,
            radius=8,
            fill=p.field,
            parent_bg=p.card,
            fg=p.ink,
            insert_bg=p.accent,
            ph_fg=p.subtle,
            disabled_fg=p.subtle,
        )
        lon_shell.pack(side="left", padx=(8, 0))

        tz_row = tk.Frame(pg_wx, bg=p.card)
        tz_row.pack(fill="x", pady=(0, 8))
        tk.Label(tz_row, text="Timezone:" if is_en else "Múi giờ:", bg=p.card, fg=p.muted, font=("Segoe UI", 10)).pack(side="left")
        cb_tz = make_pill_dropdown(
            tz_row,
            var_tz_disp,
            values=list(tz_labels.values()),
            palette=p,
            parent_bg=p.card,
            width_px=420,
            height=32,
            max_visible_items=10,
            menu_width=420,
            command=lambda chosen_lbl: var_tz.set(tz_rev.get(chosen_lbl, var_tz.get())),
        )
        cb_tz.pack(side="left", padx=(8, 0))

        # Optional WAQI station AQI token (masked, never stored plaintext in config.json)
        waqi_hdr = tk.Frame(pg_wx, bg=p.card)
        waqi_hdr.pack(fill="x", pady=(2, 4))
        make_modern_checkbox(
            waqi_hdr,
            text="Use WAQI station AQI (optional)" if is_en else "Dùng trạm AQI WAQI (tùy chọn)",
            variable=var_use_waqi,
            palette=p,
            parent_bg=p.card,
        ).pack(side="left")
        _storage_labels = {
            "dpapi": ("Windows DPAPI (encrypted)" if is_en else "Windows DPAPI (đã mã hóa)"),
            "session": ("Session memory only" if is_en else "Chỉ lưu trong phiên hiện tại"),
            "none": ("Not saved" if is_en else "Chưa lưu"),
        }
        _make_crisp_info_button(
            waqi_hdr,
            title="WAQI Station Token" if is_en else "Token WAQI (tùy chọn)",
            message=(
                "• Default AQI source is Open-Meteo CAMS (no token needed).\n\n"
                "• If you provide a WAQI token, it is sent only over HTTPS to api.waqi.info to read current station AQI. Pollutant series stay CAMS and are never mixed.\n\n"
                "• Token is NEVER written in plaintext to config.json. Preferred storage: Windows DPAPI; if unavailable, kept in memory for this session only.\n\n"
                f"• Current storage: {_storage_labels.get(str(getattr(self, '_waqi_storage', 'none')), 'none')}"
                if is_en
                else "• Mặc định dùng Open-Meteo CAMS (không cần token).\n\n"
                "• Khi bật và nhập token WAQI, ứng dụng chỉ gửi qua HTTPS tới api.waqi.info để đọc AQI trạm hiện tại. Chuỗi chất ô nhiễm giữ nguyên CAMS, không trộn nguồn.\n\n"
                "• Token KHÔNG bao giờ ghi rõ vào config.json. Ưu tiên kho bí mật Windows DPAPI; nếu chưa có thì chỉ lưu trong phiên chạy.\n\n"
                f"• Lưu trữ hiện tại: {_storage_labels.get(str(getattr(self, '_waqi_storage', 'none')), 'none')}"
            ),
            palette=p,
            parent_bg=p.card,
            size=22,
            ok_text="Got it" if is_en else "Đã hiểu",
        ).pack(side="left", padx=(6, 0))

        waqi_row = tk.Frame(pg_wx, bg=p.card)
        waqi_row.pack(fill="x", pady=(0, 8))
        tk.Label(waqi_row, text="WAQI token:", bg=p.card, fg=p.muted, font=("Segoe UI", 9)).pack(side="left")
        waqi_shell, ent_waqi = make_rounded_entry(
            waqi_row,
            var_waqi_token,
            width_px=250,
            height=30,
            radius=8,
            fill=p.field,
            parent_bg=p.card,
            fg=p.ink,
            insert_bg=p.accent,
            ph_fg=p.subtle,
            disabled_fg=p.subtle,
            font=("Consolas", 9),
        )
        ent_waqi.configure(show="•")
        waqi_shell.pack(side="left", padx=(8, 8))

        lbl_waqi_store = tk.Label(
            pg_wx,
            text=(
                f"Storage: {_storage_labels.get(str(getattr(self, '_waqi_storage', 'none')), 'none')}"
                if is_en
                else f"Lưu trữ: {_storage_labels.get(str(getattr(self, '_waqi_storage', 'none')), 'none')}"
            ),
            bg=p.card,
            fg=p.subtle,
            font=("Segoe UI", 8),
            anchor="w",
        )

        def _clear_waqi_now() -> None:
            clear_waqi_token()
            self._waqi_token = ""
            self._waqi_storage = "none"
            var_waqi_token.set("")
            lbl_waqi_store.configure(
                text=(
                    f"Storage: {_storage_labels['none']}"
                    if is_en
                    else f"Lưu trữ: {_storage_labels['none']}"
                )
            )
            self._update_config(
                lambda c: c.setdefault("weather", {}).__setitem__("use_waqi", False),
                persist=True,
                bump_gen=True,
            )
            var_use_waqi.set(False)
            self.weather_client.invalidate_cache()
            self.trigger_refresh(force_weather=True)

        make_pill_button(
            waqi_row,
            "Clear token" if is_en else "Xóa token",
            _clear_waqi_now,
            bg=p.danger_bg,
            fg=p.danger_fg,
            hover_bg=p.danger_hover,
            parent_bg=p.card,
            pad_x=11,
            height=28,
            radius=8,
            font=("Segoe UI", 8, "bold"),
        ).pack(side="left")
        lbl_waqi_store.pack(anchor="w", pady=(0, 6))

        def _sync_loc_state(*_args) -> None:
            disabled = bool(var_auto_loc.get())
            state = "disabled" if disabled else "normal"
            for w_item in (ent_city, ent_lat, ent_lon, cb_tz):
                w_item.configure(state=state)
            btn_lookup._enabled = not disabled  # type: ignore[attr-defined]
            btn_lookup.configure(
                fg=p.subtle if disabled else p.tonal_fg,
                cursor="arrow" if disabled else "hand2",
            )

        var_auto_loc.trace_add("write", _sync_loc_state)
        _sync_loc_state()

        # ── TAB 5: System & Window ───────────────────────────────────────────────
        pg_sys = tab_pages["system"]
        tk.Label(
            pg_sys,
            text="System & Window" if is_en else "Hệ thống & Cửa sổ",
            bg=p.card,
            fg=p.accent,
            font=("Segoe UI", 10, "bold"),
            anchor="w",
        ).pack(anchor="w", pady=(0, 8))

        sys_chk_row = tk.Frame(pg_sys, bg=p.card)
        sys_chk_row.pack(fill="x", pady=(0, 6))
        autostart_set_lbl = "Auto-start on Windows login" if is_en else "Tự mở cùng Windows"
        make_modern_checkbox(sys_chk_row, text=autostart_set_lbl, variable=var_autostart_set, palette=p, parent_bg=p.card).pack(
            side="left", padx=(0, 20)
        )
        make_modern_checkbox(
            sys_chk_row,
            text="Always on top" if is_en else "Luôn nổi trên cùng",
            variable=var_topmost_set,
            palette=p,
            parent_bg=p.card,
        ).pack(side="left")

        sys_chk_row2 = tk.Frame(pg_sys, bg=p.card)
        sys_chk_row2.pack(fill="x", pady=(0, 4))

        def _on_lock_chk_clicked() -> None:
            if _lock_sync_guard[0]:
                return
            self._set_lock_position(bool(var_lock_set.get()), source="settings")

        make_modern_checkbox(
            sys_chk_row2,
            text="Lock position (saves immediately)" if is_en else "Khóa vị trí (áp dụng & lưu ngay)",
            variable=var_lock_set,
            palette=p,
            parent_bg=p.card,
            command=_on_lock_chk_clicked,
        ).pack(side="left", padx=(0, 18))
        make_modern_checkbox(
            sys_chk_row2,
            text="Edge snap (16 px)" if is_en else "Bám cạnh (16 px)",
            variable=var_snap_set,
            palette=p,
            parent_bg=p.card,
        ).pack(side="left")

        tk.Label(
            pg_sys,
            text=(
                "Note: Lock position takes effect immediately; Cancel will not revert it. Edge snap applies on Save."
                if is_en
                else "Lưu ý: Khóa vị trí có hiệu lực ngay, bấm Hủy các chỉnh sửa khác không đảo khóa. Bám cạnh áp dụng khi bấm Lưu."
            ),
            bg=p.card,
            fg=p.subtle,
            font=("Segoe UI", 8),
            anchor="w",
            wraplength=540,
            justify="left",
        ).pack(anchor="w", pady=(0, 8))

        sys_btn_row = tk.Frame(pg_sys, bg=p.card)
        sys_btn_row.pack(fill="x")
        make_pill_button(
            sys_btn_row,
            "Send behind" if is_en else "Ẩn ra sau ngay",
            lambda: (var_topmost_set.set(False), self._send_to_back()),
            bg=p.field,
            fg=p.ink,
            hover_bg=p.field_hover,
            parent_bg=p.card,
            pad_x=14,
            height=30,
            radius=8,
            font=("Segoe UI", 9),
        ).pack(side="left", padx=(0, 10))
        make_pill_button(
            sys_btn_row,
            "Change App Icon..." if is_en else "Đổi icon app...",
            self._change_icon,
            bg=p.field,
            fg=p.ink,
            hover_bg=p.field_hover,
            parent_bg=p.card,
            pad_x=14,
            height=30,
            radius=8,
            font=("Segoe UI", 9),
        ).pack(side="left")

        # ── TAB 6: About & Author ────────────────────────────────────────────────
        pg_about = tab_pages["about"]
        about_top = tk.Frame(pg_about, bg=p.card)
        about_top.pack(fill="x", pady=(0, 8))
        tk.Label(
            about_top,
            text=f"Desk Widget  v{APP_VERSION}",
            bg=p.card,
            fg=p.accent,
            font=("Segoe UI", 13, "bold"),
        ).pack(side="left")
        lic_img = make_rounded_rect_photo(about_top, 92, 24, 12, p.tonal_bg)
        lic_lbl = tk.Label(
            about_top,
            text=APP_LICENSE,
            image=lic_img,
            compound="center",
            bg=p.card,
            fg=p.tonal_fg,
            font=("Segoe UI", 8, "bold"),
        )
        lic_lbl._pill_refs = (lic_img,)  # type: ignore[attr-defined]

        def _retheme_lic(_op, np: DialogPalette, _cm) -> None:
            nl = make_rounded_rect_photo(about_top, 92, 24, 12, np.tonal_bg)
            lic_lbl._pill_refs = (nl,)  # type: ignore[attr-defined]
            lic_lbl.configure(image=nl, bg=np.card, fg=np.tonal_fg)

        lic_lbl._retheme_fn = _retheme_lic  # type: ignore[attr-defined]
        lic_lbl.pack(side="left", padx=(10, 0))

        tk.Label(
            pg_about,
            text=(
                "Lightweight Windows desktop widget that brings Google/ICS calendars, smart local reminders, 7-day weather forecasts, and live RAM/CPU/GPU stats directly onto your desktop in 6 Light/Dark styles."
                if is_en
                else "Widget desktop gọn nhẹ cho Windows, hiển thị trực quan lịch Google/ICS, nhắc lịch cá nhân thông minh, dự báo thời tiết 7 ngày và giám sát hiệu năng RAM/CPU/GPU với 6 phong cách Light/Dark đồng bộ."
            ),
            bg=p.card,
            fg=p.ink,
            font=("Segoe UI", 9),
            anchor="w",
            wraplength=520,
            justify="left",
        ).pack(anchor="w", pady=(0, 6))

        tk.Label(
            pg_about,
            text=(
                '"A small, open-source passion project built for fun and non-commercial use."'
                if is_en
                else '"Một dự án cá nhân nhỏ được làm vì sở thích, mã nguồn mở và không vì mục đích thương mại."'
            ),
            bg=p.card,
            fg=p.muted,
            font=("Segoe UI", 9, "italic"),
            anchor="w",
            wraplength=520,
            justify="left",
        ).pack(anchor="w", pady=(0, 12))

        tk.Frame(pg_about, bg=p.divider, height=1).pack(fill="x", pady=(0, 14))

        tk.Label(
            pg_about,
            text="Author & Links" if is_en else "Tác giả & Liên hệ",
            bg=p.card,
            fg=p.accent,
            font=("Segoe UI", 10, "bold"),
            anchor="w",
        ).pack(anchor="w", pady=(0, 8))

        auth_row = tk.Frame(pg_about, bg=p.card)
        auth_row.pack(fill="x", pady=(0, 8))
        tk.Label(auth_row, text="Author:" if is_en else "Tác giả:", width=9, bg=p.card, fg=p.muted, font=("Segoe UI", 10), anchor="w").pack(
            side="left"
        )
        tk.Label(
            auth_row,
            text=f"Phúc Trần ({APP_AUTHOR})",
            bg=p.card,
            fg=p.ink,
            font=("Segoe UI", 10, "bold"),
        ).pack(side="left")

        gh_row = tk.Frame(pg_about, bg=p.card)
        gh_row.pack(fill="x", pady=(0, 8))
        tk.Label(gh_row, text="GitHub:", width=9, bg=p.card, fg=p.muted, font=("Segoe UI", 10), anchor="w").pack(side="left")
        gh_link = tk.Label(
            gh_row,
            text=GITHUB_PROFILE_URL,
            bg=p.card,
            fg=p.accent,
            font=("Segoe UI", 10, "underline"),
            cursor="hand2",
        )
        gh_link.pack(side="left")
        gh_link.bind("<Button-1>", lambda _e: webbrowser.open(GITHUB_PROFILE_URL))
        make_pill_button(
            gh_row,
            "Open GitHub" if is_en else "Mở GitHub",
            lambda: webbrowser.open(GITHUB_PROFILE_URL),
            bg=p.tonal_bg,
            fg=p.tonal_fg,
            hover_bg=p.tonal_hover,
            parent_bg=p.card,
            pad_x=12,
            height=28,
            radius=8,
            font=("Segoe UI", 9, "bold"),
        ).pack(side="right")

        mail_row = tk.Frame(pg_about, bg=p.card)
        mail_row.pack(fill="x", pady=(0, 14))
        tk.Label(mail_row, text="Email:", width=9, bg=p.card, fg=p.muted, font=("Segoe UI", 10), anchor="w").pack(side="left")
        mail_link = tk.Label(
            mail_row,
            text=APP_EMAIL,
            bg=p.card,
            fg=p.accent,
            font=("Segoe UI", 10, "underline"),
            cursor="hand2",
        )
        mail_link.pack(side="left")
        mail_link.bind("<Button-1>", lambda _e: webbrowser.open(f"mailto:{APP_EMAIL}"))

        def _copy_email() -> None:
            try:
                win.clipboard_clear()
                win.clipboard_append(APP_EMAIL)
                win.update()
                btn_copy_mail.configure(text="✓ OK")
                if copy_mail_after_id[0]:
                    try:
                        win.after_cancel(copy_mail_after_id[0])
                    except Exception:
                        pass
                copy_mail_after_id[0] = win.after(
                    1600,
                    lambda: btn_copy_mail.configure(text="Copy" if is_en else "Sao chép") if win.winfo_exists() else None,
                )
            except Exception:
                pass

        btn_copy_mail = make_pill_button(
            mail_row,
            "Copy" if is_en else "Sao chép",
            _copy_email,
            bg=p.field,
            fg=p.ink,
            hover_bg=p.field_hover,
            parent_bg=p.card,
            pad_x=12,
            height=28,
            radius=8,
            font=("Segoe UI", 9),
        )
        btn_copy_mail.pack(side="right", padx=(6, 0))
        make_pill_button(
            mail_row,
            "Send Email" if is_en else "Gửi Mail",
            lambda: webbrowser.open(f"mailto:{APP_EMAIL}"),
            bg=p.tonal_bg,
            fg=p.tonal_fg,
            hover_bg=p.tonal_hover,
            parent_bg=p.card,
            pad_x=12,
            height=28,
            radius=8,
            font=("Segoe UI", 9, "bold"),
        ).pack(side="right")

        tk.Frame(pg_about, bg=p.divider, height=1).pack(fill="x", pady=(0, 14))

        upd_about_row = tk.Frame(pg_about, bg=p.card)
        upd_about_row.pack(fill="x")
        make_pill_button(
            upd_about_row,
            f"Check for updates (v{APP_VERSION})..." if is_en else f"Kiểm tra cập nhật (v{APP_VERSION})...",
            lambda: self._check_updates_async(silent=False),
            bg=p.tonal_bg,
            fg=p.tonal_fg,
            hover_bg=p.tonal_hover,
            parent_bg=p.card,
            pad_x=16,
            height=30,
            radius=8,
            font=("Segoe UI", 9, "bold"),
        ).pack(side="left")

        win.update_idletasks()
        max_tab_w = max((pg.winfo_reqwidth() for pg in tab_pages.values()), default=588)
        max_tab_h = max((pg.winfo_reqheight() for pg in tab_pages.values()), default=406)
        content_card.configure(width=max(588, max_tab_w + 16), height=max(418, max_tab_h + 18))
        content_card.pack_propagate(False)

        _select_tab(active_tab_key)

        # Footer Bar
        btn_row = tk.Frame(outer, bg=p.shell)
        btn_row.pack(fill="x", pady=(12, 0))
        lbl_copy = tk.Label(
            btn_row,
            text=f"Desk Widget v{APP_VERSION} · {APP_COPYRIGHT} ({APP_LICENSE})",
            bg=p.shell,
            fg=p.subtle,
            font=("Segoe UI", 9),
            cursor="hand2",
        )
        lbl_copy.pack(side="left")
        lbl_copy.bind("<Button-1>", lambda _e: webbrowser.open(REPO_URL))

        def _save() -> None:
            new_cals_raw: list[dict] = []
            for idx, r in enumerate(cal_rows):
                u = r["url"].get().strip()
                nm = r["name"].get().strip() or (f"Cal {idx + 1}" if is_en else f"Lịch {idx + 1}")
                en = bool(r["enabled"].get())
                cid = str(r.get("id") or "").strip()
                ccol = normalize_color_hex(r["color"].get(), DEFAULT_CALENDAR_COLORS[idx % len(DEFAULT_CALENDAR_COLORS)])
                if not u:
                    continue
                if "•" in u:
                    _select_tab("calendars")
                    messagebox.showwarning(
                        "Link .ics bị che",
                        f"Link của [{nm}] đang chứa dấu che (••••).\n\n"
                        "Trên Google Calendar, hãy bấm nút Con mắt (Hiện) hoặc nút Sao chép bên phải ô link iCal.",
                        parent=win,
                    )
                    return
                if not (u.lower().startswith(("http://", "https://", "webcal://")) or os.path.exists(u)):
                    _select_tab("calendars")
                    messagebox.showwarning(
                        "Link không hợp lệ",
                        f"Link của [{nm}] phải bắt đầu bằng https://, webcal:// hoặc là đường dẫn file .ics tồn tại trên máy.",
                        parent=win,
                    )
                    return
                item_d: dict[str, Any] = {"name": nm, "url": u, "enabled": en, "color": ccol}
                if cid:
                    item_d["id"] = cid
                new_cals_raw.append(item_d)

            local_col_new = normalize_color_hex(var_local_color.get(), DEFAULT_CALENDAR_COLORS[0])
            new_cals = normalize_calendar_configs(new_cals_raw, local_color=local_col_new)

            try:
                rem_mins = int(var_rem_mins.get().strip())
                if not (0 <= rem_mins <= 240):
                    raise ValueError
            except ValueError:
                _select_tab("calendars")
                messagebox.showerror(
                    "Invalid reminder" if is_en else "Thời gian nhắc không hợp lệ",
                    "Reminder lead time must be an integer from 0 to 240 minutes."
                    if is_en
                    else "Số phút nhắc trước phải là số nguyên từ 0 đến 240.",
                    parent=win,
                )
                return

            try:
                new_lat = float(var_lat.get())
                new_lon = float(var_lon.get())
            except ValueError:
                _select_tab("weather")
                messagebox.showerror("Lỗi", "Latitude/Longitude phải là số hợp lệ.", parent=win)
                return

            tz_val = tz_rev.get(var_tz_disp.get(), var_tz.get()).strip()
            if not var_auto_loc.get():
                if not tz_val or tz.gettz(tz_val) is None:
                    _select_tab("weather")
                    messagebox.showerror(
                        "Lỗi",
                        "Múi giờ không hợp lệ (hãy chọn từ danh sách múi giờ).",
                        parent=win,
                    )
                    return

            # Persist WAQI token outside config.json (OS secret store or session memory only)
            raw_tok = var_waqi_token.get().strip()
            prev_tok = str(getattr(self, "_waqi_token", "") or "")
            tok_changed = raw_tok != prev_tok
            if tok_changed:
                if raw_tok:
                    self._waqi_storage = save_waqi_token(raw_tok)
                    self._waqi_token = raw_tok
                else:
                    clear_waqi_token()
                    self._waqi_token = ""
                    self._waqi_storage = "none"

            prev_rem = self.cfg.get("reminder") if isinstance(self.cfg.get("reminder"), dict) else {}
            new_rem = {
                "enabled": bool(var_rem_enabled.get()),
                "minutes_before": rem_mins,
                "sound": bool(var_rem_sound.get()),
            }
            new_use_waqi = bool(var_use_waqi.get()) and bool(self._waqi_token)
            new_auto_loc = bool(var_auto_loc.get())
            new_city = var_city.get().strip() or "Hà Nội"
            prev_w = self.cfg.get("weather") or {}
            weather_changed = (
                tok_changed
                or bool(prev_w.get("use_waqi", False)) != new_use_waqi
                or bool(prev_w.get("auto_location", True)) != new_auto_loc
                or str(prev_w.get("city", "")) != new_city
                or round(float(prev_w.get("latitude", 0)), 4) != round(new_lat, 4)
                or round(float(prev_w.get("longitude", 0)), 4) != round(new_lon, 4)
            )

            auto_val = bool(var_autostart_set.get())
            new_scale = float(var_scale.get())
            new_style = style_rev.get(var_style_set.get(), "serif")
            new_theme = var_theme_set.get()
            new_temp = str(var_temp_set.get() or "C").upper()
            new_lang = lang_rev.get(var_lang_set.get(), "vi")
            new_align = align_rev.get(var_align_set.get(), "center")
            new_topmost = bool(var_topmost_set.get())
            new_snap = bool(var_snap_set.get())
            new_bg_mode = bg_mode_rev.get(var_bg_mode.get(), "default")

            def _apply_all(c: dict) -> None:
                c["owner_name"] = var_owner.get().strip() or "Desk Widget"
                c["owner_align"] = new_align
                c["calendars"] = new_cals
                c["local_calendar_color"] = local_col_new
                c["reminder"] = new_rem
                wc = c.setdefault("weather", {})
                wc["auto_location"] = new_auto_loc
                wc["city"] = new_city
                wc["latitude"] = new_lat
                wc["longitude"] = new_lon
                wc["use_waqi"] = new_use_waqi
                wc.pop("waqi_token", None)
                if not new_auto_loc:
                    c["timezone"] = tz_val
                c["scale"] = new_scale
                c["style"] = new_style
                c["theme"] = new_theme
                c["temp_unit"] = new_temp
                c["language"] = new_lang
                c["always_on_top"] = new_topmost
                c["edge_snap"] = new_snap
                c["logo_mode"] = logo_rev.get(var_logo_set.get(), "widget_bg")
                c["logo_pos"] = logo_pos_rev.get(var_logo_pos.get(), "before_title")
                c["bg_mode"] = new_bg_mode
                c["bg_pos"] = bg_pos_rev.get(var_bg_pos.get(), "cover")
                c["bg_tone"] = "negative" if var_bg_tone.get() == "negative" else "original"
                c["bg_zoom"] = float(var_bg_zoom.get())
                c["bg_offset_x"] = float(var_bg_ox.get())
                c["bg_offset_y"] = float(var_bg_oy.get())
                c["bg_opacity"] = float(var_bg_op.get())
                if new_bg_mode == "default":
                    c["bg_image"] = ""
                c["auto_start"] = auto_val

            self._update_config(_apply_all, persist=True, bump_gen=True)
            if weather_changed:
                self.weather_client.invalidate_cache()
            if (
                bool((prev_rem or {}).get("enabled", True)) != new_rem["enabled"]
                or int((prev_rem or {}).get("minutes_before", 15)) != rem_mins
            ):
                self._notified_reminders.clear()
                self._snooze_reminders.clear()
            if hasattr(self, "var_align"):
                self.var_align.set(new_align)
            if hasattr(self, "var_style"):
                self.var_style.set(new_style)
            if hasattr(self, "var_theme"):
                self.var_theme.set(new_theme)
            if hasattr(self, "var_temp_unit"):
                self.var_temp_unit.set(new_temp)
            if hasattr(self, "var_lang"):
                self.var_lang.set(new_lang)
            if hasattr(self, "var_topmost"):
                self.var_topmost.set(new_topmost)
            if hasattr(self, "var_autostart"):
                self.var_autostart.set(auto_val)
            set_autostart(auto_val, _active_icon_path(self.cfg))
            self._clear_live_preview()
            self._sync_tray_state()
            self._apply_z_order()
            self._build_menu()
            try:
                _w0 = self.cfg.get("weather") or {}
                set_sun_location(_w0.get("latitude"), _w0.get("longitude"))
            except Exception:
                pass
            win.destroy()
            self._redraw_from_state()
            self._clamp_widget_to_visible()
            self.trigger_refresh(force_weather=True)

        make_pill_button(
            btn_row,
            "Cancel" if is_en else "Hủy",
            _cancel_settings,
            bg=p.field,
            fg=p.ink,
            hover_bg=p.field_hover,
            parent_bg=p.shell,
            pad_x=18,
            height=34,
            font=("Segoe UI", 10),
        ).pack(side="right", padx=(8, 0))
        make_pill_button(
            btn_row,
            "Save & Refresh" if is_en else "Lưu & Cập nhật",
            _save,
            bg=p.accent,
            fg=p.accent_fg,
            hover_bg=p.accent_hover,
            parent_bg=p.shell,
            pad_x=20,
            height=34,
            font=("Segoe UI", 10, "bold"),
        ).pack(side="right")

        win._settings_tabs = tab_pages  # type: ignore[attr-defined]
        win._settings_nav_items = nav_items  # type: ignore[attr-defined]
        win._select_tab_fn = _select_tab  # type: ignore[attr-defined]

        def _cleanup_settings_refs(e: tk.Event) -> None:
            if e.widget is not win:
                return
            if copy_mail_after_id[0]:
                aid_cm = copy_mail_after_id[0]
                copy_mail_after_id[0] = None
                try:
                    win.after_cancel(aid_cm)
                except Exception:
                    pass
            self._settings_logo_sync = None
            self._settings_lock_sync = None
            for ni in nav_items.values():
                cv_n = ni.get("canvas")
                if cv_n is not None and hasattr(cv_n, "_nav_refs"):
                    cv_n._nav_refs = None  # type: ignore[attr-defined]
                ni["img_idle"] = None
                ni["img_hover"] = None
                ni["img_active"] = None
            nav_items.clear()
            style_tile_refs.clear()
            for lbl_r in (b_lbl, lic_lbl):
                if hasattr(lbl_r, "_pill_refs"):
                    lbl_r._pill_refs = None  # type: ignore[attr-defined]
                if hasattr(lbl_r, "_retheme_fn"):
                    lbl_r._retheme_fn = None  # type: ignore[attr-defined]
            for attr in ("_settings_tabs", "_settings_nav_items", "_select_tab_fn"):
                if hasattr(win, attr):
                    setattr(win, attr, None)

        win.bind("<Destroy>", _cleanup_settings_refs, add="+")
        if restore_pos is not None:
            win.update_idletasks()
            ww = max(1, win.winfo_reqwidth())
            wh = max(1, win.winfo_reqheight())
            px, py = clamp_rect_to_visible_work_area(restore_pos[0], restore_pos[1], ww, wh, hwnd=self._window_hwnd(self.root))
            win.geometry(f"+{px}+{py}")
            win.deiconify()
            win.lift()
        else:
            win.update_idletasks()
            ww = max(1, win.winfo_reqwidth())
            wh = max(1, win.winfo_reqheight())
            hwnd = self._window_hwnd(self.root)
            wa_l, wa_t, wa_r, wa_b = get_work_area_for_rect(
                self.root.winfo_x(), self.root.winfo_y(), max(1, self.root.winfo_width()), max(1, self.root.winfo_height()), hwnd=hwnd
            )
            px = wa_l + max(0, ((wa_r - wa_l) - ww) // 2)
            py = wa_t + max(0, ((wa_b - wa_t) - wh) // 2)
            px, py = clamp_rect_to_visible_work_area(px, py, ww, wh, hwnd=hwnd)
            win.geometry(f"+{px}+{py}")
            self._reveal_popup_window(win)

    @staticmethod
    def _cleanup_pid_file(pid_path: str | None = None, expected_pid: int | None = None) -> None:
        target = pid_path or PID_PATH
        my_pid = int(expected_pid if expected_pid is not None else os.getpid())
        try:
            sp = _pid_stop_sentinel_path(my_pid, target)
            if os.path.exists(sp):
                os.remove(sp)
        except Exception:
            pass
        try:
            rec = _read_pid_record(target)
            if rec is not None and int(rec["pid"]) == my_pid and os.path.exists(target):
                os.remove(target)
        except Exception:
            pass

    def quit(self) -> None:
        if self._closing or self._exiting:
            return
        self._closing = True
        self._exiting = True
        self._cancel_all_after()
        if self._tray is not None:
            try:
                self._tray.stop()
            except Exception:
                pass
            self._tray = None
        self._close_detail_popup()
        self._close_reminder_popup()
        self._cleanup_pid_file()
        try:
            self.sys_monitor.close()
        except Exception:
            pass
        for win_attr in ("_settings_win", "_reminders_win", "_event_editor_win"):
            w = getattr(self, win_attr, None)
            if w is not None:
                try:
                    if w.winfo_exists():
                        w.destroy()
                except Exception:
                    pass
                setattr(self, win_attr, None)
        self._photo = None
        self._photo_sig = None
        for _vattr in ("var_lock_position", "var_topmost", "var_align", "var_style", "var_theme", "var_temp_unit", "var_lang", "var_autostart", "var_logo_mode"):
            if hasattr(self, _vattr):
                setattr(self, _vattr, None)
        try:
            self.root.quit()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass
        _destroy_cached_hicons()

    def run(self) -> None:
        try:
            self.root.mainloop()
        finally:
            self._cleanup_pid_file()


if __name__ == "__main__":
    _replace_existing_instance()
    app = ESLDeskWidget()
    app.run()
    sys.exit(0)
