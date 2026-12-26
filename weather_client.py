"""Open-Meteo daily & full-week (T2-CN) weather fetcher with optional WAQI, day/night, and caching."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, wait as futures_wait
import ctypes
from ctypes import wintypes
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone as dt_timezone
import hashlib
import math
import os
import sys
import threading
import time
from typing import Any, Callable
from dateutil import tz
import requests


WMO_VIETNAMESE = {
    0: ("Quang đãng", "sun"),
    1: ("Nắng nhẹ", "sun"),
    2: ("Ít mây", "partly"),
    3: ("Nhiều mây", "cloud"),
    45: ("Sương mù", "cloud"),
    48: ("Sương mù", "cloud"),
    51: ("Mưa phùn", "rain"),
    53: ("Mưa phùn", "rain"),
    55: ("Mưa phùn", "rain"),
    61: ("Mưa nhẹ", "rain"),
    63: ("Mưa vừa", "rain"),
    65: ("Mưa to", "rain"),
    80: ("Mưa rào", "rain"),
    81: ("Mưa rào", "rain"),
    82: ("Mưa lớn", "rain"),
    95: ("Có dông", "storm"),
    96: ("Dông", "storm"),
    99: ("Dông mạnh", "storm"),
}

WMO_ENGLISH = {
    0: ("Clear", "sun"),
    1: ("Mostly clear", "sun"),
    2: ("Partly cloudy", "partly"),
    3: ("Overcast", "cloud"),
    45: ("Fog", "cloud"),
    48: ("Fog", "cloud"),
    51: ("Drizzle", "rain"),
    53: ("Drizzle", "rain"),
    55: ("Dense drizzle", "rain"),
    61: ("Light rain", "rain"),
    63: ("Rain", "rain"),
    65: ("Heavy rain", "rain"),
    80: ("Showers", "rain"),
    81: ("Showers", "rain"),
    82: ("Heavy showers", "rain"),
    95: ("Thunderstorm", "storm"),
    96: ("Thunderstorm", "storm"),
    99: ("Severe storm", "storm"),
}

WMO_NIGHT_VIETNAMESE = {
    0: ("Quang đãng", "moon"),
    1: ("Ít mây", "moon"),
    2: ("Ít mây", "partly_night"),
}

WMO_NIGHT_ENGLISH = {
    0: ("Clear", "moon"),
    1: ("Mostly clear", "moon"),
    2: ("Partly cloudy", "partly_night"),
}

VN_DAY_ABBR = ["T2", "T3", "T4", "T5", "T6", "T7", "CN"]
EN_DAY_ABBR = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

CITY_VN_MAP = {
    "Hanoi": "Hà Nội",
    "Ha Noi": "Hà Nội",
    "Ho Chi Minh City": "TP.HCM",
    "Ho Chi Minh": "TP.HCM",
    "Da Nang": "Đà Nẵng",
    "Hai Phong": "Hải Phòng",
    "Can Tho": "Cần Thơ",
    "Nha Trang": "Nha Trang",
    "Hue": "Huế",
    "Da Lat": "Đà Lạt",
    "Vung Tau": "Vũng Tàu",
}

CITY_EN_MAP = {
    "Hà Nội": "Hanoi",
    "TP.HCM": "Ho Chi Minh",
    "Đà Nẵng": "Da Nang",
    "Hải Phòng": "Hai Phong",
    "Cần Thơ": "Can Tho",
    "Huế": "Hue",
    "Đà Lạt": "Da Lat",
    "Vũng Tàu": "Vung Tau",
}

# Request timeouts (seconds): separate connect, read, and overall wait deadline.
WEATHER_CONNECT_TIMEOUT = 4.0
WEATHER_READ_TIMEOUT = 8.0
AQ_READ_TIMEOUT = 6.0
WAQI_READ_TIMEOUT = 6.0
WEATHER_OVERALL_DEADLINE = 10.0

# WAQI station reading staleness threshold (documented contract):
# Ambient monitoring stations typically report hourly with 1-2h reporting lag.
# Readings strictly older than 3.0 hours (or >15 min in the future) are rejected as stale.
WAQI_MAX_AGE_HOURS = 3.0
WAQI_MAX_FUTURE_MINUTES = 15.0
WAQI_BASE_URL = "https://api.waqi.info/feed/geo:"

# Alert badge priority thresholds (aligned with US EPA AQI & WHO UV Index).
US_AQI_BADGE_THRESHOLDS = (101, 151, 201, 301)
UV_BADGE_THRESHOLDS = (6.0, 8.0, 11.0)

# In-memory session fallback for WAQI token when OS secret storage is unavailable.
_WAQI_SECRET_LOCK = threading.Lock()
_WAQI_SESSION_TOKEN = ""

# Module-level cache for fallback sun_times computations keyed by (date, lat, lon, tz_name).
_SUN_CACHE_LOCK = threading.Lock()
_SUN_TIMES_CACHE: dict[tuple[date, float, float, str], tuple[str, str, datetime | None, datetime | None]] = {}


def _opt_float(val: Any, min_val: float | None = None, round_digits: int | None = None) -> float | None:
    """Convert raw API value to float, distinguishing valid 0/0.0 from missing None/invalid."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, str) and not val.strip():
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num):
        return None
    if min_val is not None and num < min_val:
        num = min_val
    return round(num, round_digits) if round_digits is not None else num


def _opt_int(val: Any, min_val: int | None = None, max_val: int | None = None) -> int | None:
    """Convert raw API value to int, distinguishing valid 0 from missing None/invalid."""
    num = _opt_float(val)
    if num is None:
        return None
    iv = int(round(num))
    if min_val is not None and iv < min_val:
        iv = min_val
    if max_val is not None and iv > max_val:
        iv = max_val
    return iv


def _parse_is_day(raw: Any, fallback: bool = True) -> bool:
    """Parse Open-Meteo is_day flag, properly distinguishing 0 (night/False) from None (missing)."""
    if raw is None:
        return fallback
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        if not math.isfinite(float(raw)):
            return fallback
        return int(raw) != 0
    if isinstance(raw, str):
        s = raw.strip().lower()
        if s in ("0", "false", "no", "night"):
            return False
        if s in ("1", "true", "yes", "day"):
            return True
    return fallback


def _parse_sun_iso(raw: Any, zone: Any) -> tuple[str, datetime | None]:
    """Parse an ISO sunrise/sunset string in the forecast location timezone."""
    if not raw or not isinstance(raw, str):
        return ("", None)
    text = raw.strip()
    if not text:
        return ("", None)
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return ("", None)
    if dt.tzinfo is None and zone is not None:
        dt = dt.replace(tzinfo=zone)
    elif dt.tzinfo is not None and zone is not None:
        dt = dt.astimezone(zone)
    return (dt.strftime("%H:%M"), dt)


def _waqi_secret_path() -> str:
    """Return path for Windows DPAPI-encrypted WAQI token blob (outside git & public build)."""
    base = os.environ.get("LOCALAPPDATA") or ""
    if base:
        return os.path.join(base, "desk-widget", ".waqi_secret.bin")
    return os.path.join(os.path.expanduser("~"), ".desk-widget", ".waqi_secret.bin")


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi_protect(raw_bytes: bytes) -> bytes:
    """Encrypt bytes for the current Windows user via DPAPI (crypt32.dll)."""
    if sys.platform != "win32":
        raise OSError("DPAPI is only available on Windows")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        wintypes.LPCWSTR,
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    buf = ctypes.create_string_buffer(raw_bytes, len(raw_bytes))
    in_blob = _DATA_BLOB(len(raw_bytes), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out_blob = _DATA_BLOB()
    # CRYPTPROTECT_UI_FORBIDDEN = 0x1
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "desk-widget-waqi",
        None,
        None,
        None,
        0x1,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError("CryptProtectData failed")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(enc_bytes: bytes) -> bytes:
    """Decrypt bytes for the current Windows user via DPAPI (crypt32.dll)."""
    if sys.platform != "win32":
        raise OSError("DPAPI is only available on Windows")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    buf = ctypes.create_string_buffer(enc_bytes, len(enc_bytes))
    in_blob = _DATA_BLOB(len(enc_bytes), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out_blob = _DATA_BLOB()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        0x1,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError("CryptUnprotectData failed")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(out_blob.pbData)


def save_waqi_token(token: str) -> str:
    """Save optional WAQI token using Windows DPAPI, falling back to session memory.

    Returns storage kind: 'dpapi' | 'session' | 'none'.
    Never writes plaintext token to config.json.
    """
    global _WAQI_SESSION_TOKEN
    clean = (token or "").strip()
    if not clean:
        clear_waqi_token()
        return "none"

    with _WAQI_SECRET_LOCK:
        if sys.platform == "win32":
            try:
                enc = _dpapi_protect(clean.encode("utf-8"))
                path = _waqi_secret_path()
                os.makedirs(os.path.dirname(path), exist_ok=True)
                tmp_path = path + ".tmp"
                with open(tmp_path, "wb") as f:
                    f.write(enc)
                os.replace(tmp_path, path)
                _WAQI_SESSION_TOKEN = ""
                return "dpapi"
            except Exception:
                _WAQI_SESSION_TOKEN = clean
                return "session"

        _WAQI_SESSION_TOKEN = clean
        return "session"


def load_waqi_token() -> tuple[str, str]:
    """Load optional WAQI token. Returns (token, storage_kind) with kind in dpapi|session|none."""
    with _WAQI_SECRET_LOCK:
        if sys.platform == "win32":
            path = _waqi_secret_path()
            if os.path.isfile(path):
                try:
                    with open(path, "rb") as f:
                        enc = f.read()
                    if enc:
                        tok = _dpapi_unprotect(enc).decode("utf-8").strip()
                        if tok:
                            return (tok, "dpapi")
                except Exception:
                    pass

        if _WAQI_SESSION_TOKEN:
            return (_WAQI_SESSION_TOKEN, "session")
        return ("", "none")


def clear_waqi_token() -> None:
    """Remove stored WAQI token from Windows DPAPI file and in-memory session storage."""
    global _WAQI_SESSION_TOKEN
    with _WAQI_SECRET_LOCK:
        _WAQI_SESSION_TOKEN = ""
        if sys.platform == "win32":
            path = _waqi_secret_path()
            try:
                if os.path.exists(path):
                    os.remove(path)
            except Exception:
                pass


def _token_fingerprint(token: str) -> str:
    """Non-reversible short digest for cache-key differentiation (never stores plaintext token)."""
    clean = (token or "").strip()
    if not clean:
        return ""
    return hashlib.sha256(clean.encode("utf-8")).hexdigest()[:16]


def format_city_name(city: str, lang: str = "vi") -> str:
    clean = (city or "").strip()
    if (lang or "vi").lower() == "en":
        return CITY_EN_MAP.get(clean, clean or "Current location")
    return CITY_VN_MAP.get(clean, clean or "Vị trí hiện tại")


@dataclass
class HourlyPoint:
    hour: int
    time_label: str
    temp_c: float
    feels_like_c: float
    weather_code: int
    icon: str
    desc: str
    rain_prob: int
    rain_mm: float
    wind_kmh: float
    wind_gust_kmh: float = 0.0
    wind_dir_deg: int = 0
    humidity: int = 0
    uv_index: float = 0.0
    dew_point_c: float = 0.0
    visibility_km: float = 10.0
    pressure_hpa: float = 1013.0
    us_aqi: int | None = None
    eu_aqi: int | None = None
    pm2_5: float | None = None
    pm10: float | None = None
    no2: float | None = None
    ozone: float | None = None
    so2: float | None = None
    co: float | None = None
    us_aqi_pm2_5: int | None = None
    us_aqi_pm10: int | None = None
    us_aqi_no2: int | None = None
    us_aqi_ozone: int | None = None
    us_aqi_so2: int | None = None
    us_aqi_co: int | None = None
    is_day: bool = True


def wind_dir_label(deg: int | float, lang: str = "vi") -> str:
    dirs_vi = ("B", "ĐB", "Đ", "ĐN", "N", "TN", "T", "TB")
    dirs_en = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
    idx = int(round((float(deg) % 360.0) / 45.0)) % 8
    return dirs_en[idx] if (lang or "vi").strip().lower() == "en" else dirs_vi[idx]


def uv_level_label(uv: float, lang: str = "vi") -> str:
    is_en = (lang or "vi").strip().lower() == "en"
    v = float(uv)
    if v < 3.0:
        return "Low" if is_en else "Thấp"
    if v < 6.0:
        return "Moderate" if is_en else "Trung bình"
    if v < 8.0:
        return "High" if is_en else "Cao"
    if v < 11.0:
        return "Very High" if is_en else "Rất cao"
    return "Extreme" if is_en else "Cực cao"


def visibility_level_label(km: float, lang: str = "vi") -> str:
    is_en = (lang or "vi").strip().lower() == "en"
    v = float(km)
    if v < 1.0:
        return "Very poor" if is_en else "Rất hạn chế"
    if v < 4.0:
        return "Poor" if is_en else "Hạn chế"
    if v < 10.0:
        return "Moderate" if is_en else "Trung bình"
    if v < 20.0:
        return "Good" if is_en else "Tốt"
    return "Excellent" if is_en else "Rất rõ"


def pressure_trend_label(delta_hpa: float, lang: str = "vi") -> str:
    is_en = (lang or "vi").strip().lower() == "en"
    d = float(delta_hpa)
    if d >= 1.0:
        return "Rising" if is_en else "Đang tăng"
    if d <= -1.0:
        return "Falling" if is_en else "Đang giảm"
    return "Steady" if is_en else "Ổn định"


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in kilometers between two WGS84 coordinates."""
    r_km = 6371.0
    phi1, phi2 = math.radians(float(lat1)), math.radians(float(lat2))
    dphi = math.radians(float(lat2) - float(lat1))
    dlam = math.radians(float(lon2) - float(lon1))
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * (math.sin(dlam / 2.0) ** 2)
    return round(2.0 * r_km * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a))), 1)


def detect_cams_domain(latitude: float, longitude: float) -> tuple[str, int]:
    """Identify Open-Meteo CAMS domain ('cams_europe' ~11 km vs 'cams_global' ~40 km)."""
    if 30.0 <= float(latitude) <= 72.0 and -25.0 <= float(longitude) <= 45.0:
        return ("cams_europe", 11)
    return ("cams_global", 40)


def us_aqi_level_label(aqi: float, lang: str = "vi") -> str:
    is_en = (lang or "vi").strip().lower() == "en"
    v = float(aqi)
    if v < 51.0:
        return "Good" if is_en else "Tốt"
    if v < 101.0:
        return "Moderate" if is_en else "Trung bình"
    if v < 151.0:
        return "Unhealthy (Sens.)" if is_en else "Kém (nhạy cảm)"
    if v < 201.0:
        return "Unhealthy" if is_en else "Có hại"
    if v < 301.0:
        return "Very Unhealthy" if is_en else "Rất có hại"
    return "Hazardous" if is_en else "Nguy hại"


def aqi_accuracy_info(
    domain: str,
    distance_km: float | None,
    day_offset: int = 0,
    lang: str = "vi",
    *,
    source: str = "cams",
    station_name: str = "",
    station_time: str = "",
    station_distance_km: float | None = None,
    attributions: list[str] | None = None,
    stale: bool = False,
) -> dict[str, Any]:
    """Return factual source attribution metadata with zero fabricated accuracy percentages."""
    is_en = (lang or "vi").strip().lower() == "en"
    src = (source or "cams").strip().lower()
    is_eu = (domain or "").strip().lower() == "cams_europe"
    res_km = 11 if is_eu else 40
    dom_name = "cams_europe" if is_eu else "cams_global"
    attrs = [str(a).strip() for a in (attributions or []) if str(a).strip()]

    if src == "none":
        caption = (
            "No air quality data available"
            if is_en
            else "Chưa có dữ liệu chất lượng không khí"
        )
        return {
            "domain": dom_name,
            "resolution_km": res_km,
            "distance_km": distance_km,
            "source": "none",
            "station_name": "",
            "station_time": "",
            "attributions": [],
            "stale": False,
            "pct_range": "",
            "level": "Unavailable" if is_en else "Thiếu dữ liệu",
            "caption_line": caption,
        }

    if src == "waqi":
        parts = ["WAQI"]
        if attrs:
            parts.append(", ".join(attrs))
        if station_name.strip():
            parts.append(station_name.strip())
        if station_time.strip():
            parts.append(station_time.strip())
        dist = station_distance_km if station_distance_km is not None else distance_km
        if dist is not None:
            parts.append(f"~{float(dist):.1f} km")
        if stale:
            parts.append("stale" if is_en else "dữ liệu cũ")
        return {
            "domain": dom_name,
            "resolution_km": res_km,
            "distance_km": dist,
            "source": "waqi",
            "station_name": station_name.strip(),
            "station_time": station_time.strip(),
            "attributions": attrs,
            "stale": bool(stale),
            "pct_range": "",
            "level": "Station (WAQI)" if is_en else "Trạm đo (WAQI)",
            "caption_line": " · ".join(parts),
        }

    # Default: factual Open-Meteo CAMS grid attribution only.
    if distance_km is not None:
        caption = (
            f"Open-Meteo CAMS (~{res_km} km grid) · ~{float(distance_km):.1f} km"
            if is_en
            else f"Nguồn Open-Meteo CAMS (lưới ~{res_km} km) · ~{float(distance_km):.1f} km"
        )
    else:
        caption = (
            f"Open-Meteo CAMS (~{res_km} km grid)"
            if is_en
            else f"Nguồn Open-Meteo CAMS (lưới ~{res_km} km)"
        )
    if day_offset > 0:
        caption += " · Forecast" if is_en else " · Dự báo"

    return {
        "domain": dom_name,
        "resolution_km": res_km,
        "distance_km": distance_km,
        "source": "cams",
        "station_name": "",
        "station_time": "",
        "attributions": attrs or ["Open-Meteo", "CAMS"],
        "stale": False,
        "pct_range": "",
        "level": "Model (CAMS)" if is_en else "Mô hình (CAMS)",
        "caption_line": caption,
    }


@dataclass
class DayForecast:
    date_obj: date
    weekday: str
    temp_min: int
    temp_max: int
    rain_prob: int
    icon: str
    desc: str
    rain_sum_mm: float = 0.0
    wind_max_kmh: int = 0
    uv_max: float = 0.0
    hourly_slots: list[tuple[str, int, str, int]] = field(default_factory=list)
    weather_code: int = -1
    hourly_codes: list[int] = field(default_factory=list)
    hourly_24h: list[HourlyPoint] = field(default_factory=list)
    aqi_max: int | None = None
    has_aqi: bool = False
    sunrise: str = ""
    sunset: str = ""
    sunrise_dt: datetime | None = None
    sunset_dt: datetime | None = None
    next_hour_0: HourlyPoint | None = None


@dataclass
class WeatherData:
    city: str
    current_temp: int
    current_desc: str
    current_icon: str
    today_min: int
    today_max: int
    today_rain_prob: int
    weekly: list[DayForecast]
    fetched_at: datetime
    current_humidity: int = 0
    current_wind: int = 0
    timezone: str = ""
    current_code: int = -1
    error: str | None = None
    current_temp_exact: float | None = None
    current_feels_like: int = 0
    current_feels_like_exact: float | None = None
    current_wind_gust: int = 0
    current_wind_dir: int = 0
    current_precip_mm: float = 0.0
    current_time_str: str = ""
    current_uv: float = 0.0
    current_dew_point: float | None = None
    current_visibility_km: float | None = None
    current_pressure_hpa: float | None = None
    current_us_aqi: int | None = None
    current_eu_aqi: int | None = None
    current_pm2_5: float | None = None
    current_pm10: float | None = None
    current_no2: float | None = None
    current_ozone: float | None = None
    current_so2: float | None = None
    current_co: float | None = None
    current_us_aqi_pm2_5: int | None = None
    current_us_aqi_pm10: int | None = None
    current_us_aqi_no2: int | None = None
    current_us_aqi_ozone: int | None = None
    current_us_aqi_so2: int | None = None
    current_us_aqi_co: int | None = None
    aqi_grid_lat: float | None = None
    aqi_grid_lon: float | None = None
    aqi_grid_distance_km: float | None = None
    aqi_domain: str = ""
    aqi_resolution_km: int = 40
    current_is_day: bool = True
    aqi_source: str = "cams"
    aqi_station_name: str = ""
    aqi_station_time: str = ""
    aqi_station_distance_km: float | None = None
    aqi_attributions: list[str] = field(default_factory=list)
    aqi_stale: bool = False
    waqi_status: str = ""
    location_lat: float | None = None
    location_lon: float | None = None
    next_weekly: list[DayForecast] = field(default_factory=list)


def _map_wmo(code: int, lang: str = "vi", is_day: bool = True) -> tuple[str, str]:
    is_en = (lang or "vi").strip().lower() == "en"
    if not is_day:
        night_table = WMO_NIGHT_ENGLISH if is_en else WMO_NIGHT_VIETNAMESE
        if code in night_table:
            return night_table[code]
    table = WMO_ENGLISH if is_en else WMO_VIETNAMESE
    if code in table:
        return table[code]
    if 50 <= code <= 69 or 80 <= code <= 86:
        return ("Rain", "rain") if is_en else ("Có mưa", "rain")
    if code >= 90:
        return ("Thunderstorm", "storm") if is_en else ("Có dông", "storm")
    return ("Cloudy", "cloud") if is_en else ("Nhiều mây", "cloud")


def weather_desc_for_lang(code: int, fallback: str, lang: str = "vi", is_day: bool = True) -> str:
    is_en = (lang or "vi").strip().lower() == "en"
    if code >= 0:
        return _map_wmo(code, lang=lang, is_day=is_day)[0]
    if not is_day and fallback == "Nắng nhẹ":
        return "Mostly clear" if is_en else "Ít mây"
    if is_en:
        for k, (vi_txt, _) in WMO_VIETNAMESE.items():
            if vi_txt == fallback:
                if not is_day and k in WMO_NIGHT_ENGLISH:
                    return WMO_NIGHT_ENGLISH[k][0]
                return WMO_ENGLISH.get(k, (fallback, ""))[0]
        if fallback == "Mưa":
            return "Rain"
    return fallback


def day_abbr_for_lang(d_obj: date, fallback: str = "", lang: str = "vi") -> str:
    if (lang or "vi").strip().lower() == "en":
        return EN_DAY_ABBR[d_obj.weekday()]
    return fallback or VN_DAY_ABBR[d_obj.weekday()]


def format_sunrise_sunset(
    fc: DayForecast,
    lat: float | None = None,
    lon: float | None = None,
    tz_name: str = "",
    lang: str = "vi",
) -> str:
    """Format daily sunrise/sunset in forecast location timezone.

    Falls back to lazy-imported renderer.sun_times if API fields are missing and caches the result.
    Handles polar/no sunrise-sunset gracefully.
    """
    is_en = (lang or "vi").strip().lower() == "en"
    rise_s = (fc.sunrise or "").strip()
    set_s = (fc.sunset or "").strip()
    if not rise_s and fc.sunrise_dt is not None:
        rise_s = fc.sunrise_dt.strftime("%H:%M")
        fc.sunrise = rise_s
    if not set_s and fc.sunset_dt is not None:
        set_s = fc.sunset_dt.strftime("%H:%M")
        fc.sunset = set_s

    if not rise_s and not set_s and not getattr(fc, "_sun_computed", False):
        if lat is not None and lon is not None and _opt_float(lat) is not None and _opt_float(lon) is not None:
            lat_f = float(lat)
            lon_f = float(lon)
            tz_key = (tz_name or "").strip()
            cache_key = (fc.date_obj, round(lat_f, 3), round(lon_f, 3), tz_key)
            cached = None
            with _SUN_CACHE_LOCK:
                cached = _SUN_TIMES_CACHE.get(cache_key)
            if cached is None:
                zone = tz.gettz(tz_key) if tz_key else None
                if zone is None:
                    zone = dt_timezone.utc
                try:
                    # Lazy import to avoid circular dependency with renderer.py.
                    from renderer import sun_times

                    r_dt, s_dt = sun_times(fc.date_obj, lat_f, lon_f, zone)
                except Exception:
                    r_dt, s_dt = (None, None)
                r_txt = r_dt.strftime("%H:%M") if r_dt is not None else ""
                s_txt = s_dt.strftime("%H:%M") if s_dt is not None else ""
                cached = (r_txt, s_txt, r_dt, s_dt)
                with _SUN_CACHE_LOCK:
                    _SUN_TIMES_CACHE[cache_key] = cached
            rise_s, set_s, r_dt, s_dt = cached
            fc.sunrise = rise_s
            fc.sunset = set_s
            fc.sunrise_dt = r_dt
            fc.sunset_dt = s_dt
            try:
                setattr(fc, "_sun_computed", True)
            except Exception:
                pass

    rise_disp = rise_s or "—"
    set_disp = set_s or "—"
    if is_en:
        return f"Rise {rise_disp} · Set {set_disp}"
    return f"Mọc {rise_disp} · Lặn {set_disp}"


def select_weather_alert_badge(weather_data: WeatherData | None, lang: str = "vi") -> dict[str, Any] | None:
    """Select at most one alert badge based on crossed US AQI and UV thresholds.

    Show badge only if current valid US AQI >= 101 or UV >= 6.0.
    Score equals the number of thresholds crossed:
      - US AQI: (101, 151, 201, 301)
      - UV:     (6.0, 8.0, 11.0)
    Higher score wins; ties choose 'aqi'.
    """
    del lang  # Labels ('AQI 165', 'UV 8.2') are compact and language-neutral.
    if weather_data is None or getattr(weather_data, "error", None):
        return None

    aqi_val = _opt_int(getattr(weather_data, "current_us_aqi", None), min_val=0)
    uv_val = _opt_float(getattr(weather_data, "current_uv", None), min_val=0.0)

    aqi_score = 0
    if aqi_val is not None:
        aqi_score = sum(1 for thr in US_AQI_BADGE_THRESHOLDS if aqi_val >= thr)

    uv_score = 0
    if uv_val is not None:
        uv_score = sum(1 for thr in UV_BADGE_THRESHOLDS if uv_val >= thr)

    if aqi_score == 0 and uv_score == 0:
        return None

    if aqi_score >= uv_score and aqi_val is not None:
        return {
            "kind": "aqi",
            "value": int(aqi_val),
            "score": aqi_score,
            "label": f"AQI {int(aqi_val)}",
        }

    assert uv_val is not None
    uv_rounded = round(float(uv_val), 1)
    uv_txt = f"{int(uv_rounded)}" if uv_rounded == int(uv_rounded) else f"{uv_rounded:.1f}"
    return {
        "kind": "uv",
        "value": uv_rounded,
        "score": uv_score,
        "label": f"UV {uv_txt}",
    }


def _parse_waqi_timestamp(time_obj: Any) -> tuple[str, datetime | None]:
    """Parse WAQI measurement timestamp into (display_str, aware_utc_datetime)."""
    if not isinstance(time_obj, dict):
        return ("", None)
    raw_iso = time_obj.get("iso")
    raw_s = str(time_obj.get("s") or "").strip()
    raw_tz = str(time_obj.get("tz") or "").strip()
    raw_v = time_obj.get("v")

    dt_utc: datetime | None = None
    disp = ""
    if isinstance(raw_iso, str) and raw_iso.strip():
        try:
            dt = datetime.fromisoformat(raw_iso.strip().replace("Z", "+00:00"))
            if dt.tzinfo is not None:
                dt_utc = dt.astimezone(dt_timezone.utc)
                disp = dt.strftime("%Y-%m-%d %H:%M")
        except ValueError:
            pass
    if dt_utc is None and raw_v is not None and not isinstance(raw_v, bool):
        try:
            ts = float(raw_v)
            if math.isfinite(ts) and ts > 0:
                dt_utc = datetime.fromtimestamp(ts, tz=dt_timezone.utc)
                disp = raw_s[:16] if raw_s else dt_utc.strftime("%Y-%m-%d %H:%M UTC")
        except (TypeError, ValueError, OSError):
            pass
    if dt_utc is None and raw_s:
        try:
            naive = datetime.fromisoformat(raw_s.replace(" ", "T"))
            if raw_tz:
                tz_iso = raw_tz if ":" in raw_tz else (f"{raw_tz[:3]}:{raw_tz[3:]}" if len(raw_tz) == 5 else "")
                if tz_iso:
                    dt = datetime.fromisoformat(f"{naive.isoformat()}{tz_iso}")
                    if dt.tzinfo is not None:
                        dt_utc = dt.astimezone(dt_timezone.utc)
                        disp = dt.strftime("%Y-%m-%d %H:%M")
        except ValueError:
            pass
    if not disp and raw_s:
        disp = raw_s[:16]
    return (disp, dt_utc)


def _is_incompatible_waqi_scale(data: dict[str, Any]) -> bool:
    """Detect explicit non-US AQI scale metadata in a WAQI response."""
    incompatible_tokens = ("daqi", "eaqi", "eu_aqi", "european", "cai", "naqi", "atmo", "indeks")
    for key in ("scale", "aqi_scale", "index_scale"):
        val = str(data.get(key) or "").strip().lower()
        if val and any(tok in val for tok in incompatible_tokens):
            return True
        if val and val not in ("us", "us_aqi", "usa", "epa", "us_epa", "aqi"):
            return True
    return False


def _parse_waqi_response(
    payload: Any,
    latitude: float,
    longitude: float,
    *,
    reference_now: datetime | None = None,
    max_age_hours: float = WAQI_MAX_AGE_HOURS,
) -> dict[str, Any]:
    """Validate WAQI station payload strictly separately from CAMS.

    Returns dict with keys: ok, status, stale, aqi, station_name, station_time,
    station_distance_km, attributions.
    """
    out: dict[str, Any] = {
        "ok": False,
        "status": "invalid_payload",
        "stale": False,
        "aqi": None,
        "station_name": "",
        "station_time": "",
        "station_distance_km": None,
        "attributions": [],
    }
    if not isinstance(payload, dict):
        return out

    api_status = str(payload.get("status") or "").strip().lower()
    data = payload.get("data")
    if api_status != "ok":
        msg = str(data or "").strip().lower()
        if "invalid key" in msg or "invalid token" in msg or "over quota" in msg:
            out["status"] = "invalid_token" if "invalid" in msg else "rate_limited"
        else:
            out["status"] = "api_error"
        return out

    if not isinstance(data, dict):
        return out

    if _is_incompatible_waqi_scale(data):
        out["status"] = "incompatible_scale"
        return out

    aqi_val = _opt_int(data.get("aqi"))
    if aqi_val is None or aqi_val < 0 or aqi_val > 999:
        out["status"] = "invalid_aqi"
        return out

    disp_time, dt_utc = _parse_waqi_timestamp(data.get("time"))
    if dt_utc is None:
        out["status"] = "invalid_time"
        return out

    now_utc = (
        reference_now.astimezone(dt_timezone.utc)
        if (reference_now is not None and reference_now.tzinfo is not None)
        else (
            reference_now.replace(tzinfo=dt_timezone.utc)
            if reference_now is not None
            else datetime.now(dt_timezone.utc)
        )
    )
    age_seconds = (now_utc - dt_utc).total_seconds()
    if age_seconds > float(max_age_hours) * 3600.0 or age_seconds < -(WAQI_MAX_FUTURE_MINUTES * 60.0):
        out["status"] = "stale"
        out["stale"] = True
        out["station_time"] = disp_time
        return out

    city_obj = data.get("city") if isinstance(data.get("city"), dict) else {}
    station_name = str(city_obj.get("name") or "").strip()
    station_dist: float | None = None
    geo = city_obj.get("geo")
    if isinstance(geo, (list, tuple)) and len(geo) >= 2:
        s_lat = _opt_float(geo[0])
        s_lon = _opt_float(geo[1])
        if s_lat is not None and s_lon is not None and -90.0 <= s_lat <= 90.0 and -180.0 <= s_lon <= 180.0:
            station_dist = haversine_km(latitude, longitude, s_lat, s_lon)

    attributions: list[str] = []
    raw_attrs = data.get("attributions")
    if isinstance(raw_attrs, list):
        for item in raw_attrs:
            if isinstance(item, dict):
                nm = str(item.get("name") or "").strip()
                if nm and nm not in attributions:
                    attributions.append(nm)

    out.update(
        {
            "ok": True,
            "status": "ok",
            "stale": False,
            "aqi": aqi_val,
            "station_name": station_name,
            "station_time": disp_time,
            "station_distance_km": station_dist,
            "attributions": attributions,
        }
    )
    return out


def _fetch_waqi_station(
    latitude: float,
    longitude: float,
    token: str,
    *,
    reference_now: datetime | None = None,
) -> dict[str, Any]:
    """Fetch WAQI station feed over HTTPS only without ever leaking token URLs or raw exceptions."""
    clean_tok = (token or "").strip()
    if not clean_tok:
        return {"ok": False, "status": "disabled", "stale": False}

    url = f"{WAQI_BASE_URL}{float(latitude):.4f};{float(longitude):.4f}/"
    if not url.startswith("https://api.waqi.info/"):
        return {"ok": False, "status": "insecure_url", "stale": False}

    try:
        resp = requests.get(
            url,
            params={"token": clean_tok},
            timeout=(WEATHER_CONNECT_TIMEOUT, WAQI_READ_TIMEOUT),
        )
        if resp.status_code in (401, 403):
            return {"ok": False, "status": "invalid_token", "stale": False}
        if resp.status_code != 200:
            return {"ok": False, "status": "http_error", "stale": False}
        payload = resp.json()
    except requests.exceptions.Timeout:
        return {"ok": False, "status": "timeout", "stale": False}
    except requests.exceptions.RequestException:
        return {"ok": False, "status": "network_error", "stale": False}
    except ValueError:
        return {"ok": False, "status": "invalid_payload", "stale": False}
    except Exception:
        return {"ok": False, "status": "error", "stale": False}

    return _parse_waqi_response(payload, latitude, longitude, reference_now=reference_now)


def _normalize_city(name: str) -> str:
    clean = name.strip()
    return CITY_VN_MAP.get(clean, clean or "Vị trí hiện tại")


def detect_location_with_tz(timeout: int = 6) -> tuple[str, float, float, str | None] | None:
    """Auto-detect current (city, latitude, longitude, iana_timezone) from public IP geolocation."""
    providers = [
        (
            "https://ipwho.is/",
            lambda d: d.get("success") is True,
            "city",
            "region",
            "latitude",
            "longitude",
            lambda d: (d.get("timezone") or {}).get("id") if isinstance(d.get("timezone"), dict) else None,
        ),
        (
            "http://ip-api.com/json/?fields=status,city,regionName,lat,lon,timezone",
            lambda d: d.get("status") == "success",
            "city",
            "regionName",
            "lat",
            "lon",
            lambda d: d.get("timezone"),
        ),
    ]
    for url, ok_fn, c_key, r_key, lat_key, lon_key, tz_fn in providers:
        try:
            resp = requests.get(
                url,
                timeout=(min(WEATHER_CONNECT_TIMEOUT, float(timeout)), float(timeout)),
                headers={"User-Agent": "Desk-Widget/1.0"},
            )
            resp.raise_for_status()
            data = resp.json()
            if not ok_fn(data):
                continue
            raw_city = data.get(c_key) or data.get(r_key) or ""
            lat = float(data[lat_key])
            lon = float(data[lon_key])
            raw_tz = str(tz_fn(data) or "").strip()
            tz_id = raw_tz if (raw_tz and tz.gettz(raw_tz) is not None) else None
            return (_normalize_city(str(raw_city)), lat, lon, tz_id)
        except Exception:
            continue
    return None


def detect_location(timeout: int = 6) -> tuple[str, float, float] | None:
    """Auto-detect current (city, latitude, longitude) from public IP geolocation."""
    res = detect_location_with_tz(timeout=timeout)
    if res is None:
        return None
    city, lat, lon, _ = res
    return (city, lat, lon)


class WeatherClient:
    def __init__(self) -> None:
        self._cache: WeatherData | None = None
        self._cache_key: tuple[float, float, str, bool, str] | None = None
        self._loc_cache: tuple[str, float, float] | None = None
        self._loc_tz: str | None = None
        self._loc_checked_at: datetime | None = None
        self._gen_lock = threading.Lock()
        self._request_gen: int = 0

    def next_request_gen(self) -> int:
        """Advance and return a monotonic generation token to guard against stale async results."""
        with self._gen_lock:
            self._request_gen += 1
            return self._request_gen

    def is_gen_stale(self, gen: int) -> bool:
        with self._gen_lock:
            return gen != self._request_gen

    def invalidate_cache(self) -> None:
        self._cache = None
        self._cache_key = None

    def get_detected_timezone(self) -> str | None:
        if self._cache is not None and self._cache.timezone:
            if tz.gettz(self._cache.timezone) is not None:
                return self._cache.timezone
        return self._loc_tz

    def resolve_location(self, weather_cfg: dict, force: bool = False) -> tuple[str, float, float]:
        fallback_city = str(weather_cfg.get("city") or "Hà Nội")
        fallback_lat = float(weather_cfg.get("latitude", 21.0285))
        fallback_lon = float(weather_cfg.get("longitude", 105.8542))

        if not weather_cfg.get("auto_location", True):
            return (fallback_city, fallback_lat, fallback_lon)

        now = datetime.now()
        cache_mins = max(5, int(weather_cfg.get("cache_minutes", 15)))
        if (
            not force
            and self._loc_cache is not None
            and self._loc_checked_at is not None
            and (now - self._loc_checked_at) < timedelta(minutes=cache_mins)
        ):
            return self._loc_cache

        detected = detect_location_with_tz()
        self._loc_checked_at = now
        if detected is not None:
            city, lat, lon, tz_id = detected
            self._loc_cache = (city, lat, lon)
            if tz_id:
                self._loc_tz = tz_id
            return (city, lat, lon)

        return self._loc_cache or (fallback_city, fallback_lat, fallback_lon)

    def get_weather(
        self,
        city: str,
        latitude: float,
        longitude: float,
        cache_minutes: int = 5,
        force: bool = False,
        *,
        use_waqi: bool = True,
        waqi_token: str | None = None,
        is_stale_fn: Callable[[], bool] | None = None,
        request_gen: int | None = None,
        overall_timeout: float | None = None,
    ) -> WeatherData:
        now = datetime.now()
        active_token = ""
        if use_waqi:
            active_token = (waqi_token if waqi_token is not None else load_waqi_token()[0]).strip()
        tok_fp = _token_fingerprint(active_token)
        key = (round(latitude, 4), round(longitude, 4), city, bool(active_token), tok_fp)

        def _check_stale() -> bool:
            if request_gen is not None and self.is_gen_stale(request_gen):
                return True
            if is_stale_fn is not None:
                try:
                    return bool(is_stale_fn())
                except Exception:
                    return False
            return False

        if _check_stale():
            return WeatherData(
                city=city,
                current_temp=0,
                current_desc="Chờ mạng",
                current_icon="cloud",
                today_min=0,
                today_max=0,
                today_rain_prob=0,
                weekly=[],
                fetched_at=now,
                error="stale",
                aqi_source="none",
                location_lat=latitude,
                location_lon=longitude,
            )

        if (
            not force
            and self._cache is not None
            and self._cache_key == key
            and (now - self._cache.fetched_at) < timedelta(minutes=cache_minutes)
        ):
            return self._cache

        fc_url = "https://api.open-meteo.com/v1/forecast"
        fc_params = {
            "latitude": latitude,
            "longitude": longitude,
            "current": (
                "temperature_2m,apparent_temperature,relative_humidity_2m,dew_point_2m,"
                "weather_code,is_day,wind_speed_10m,wind_gusts_10m,wind_direction_10m,"
                "precipitation,pressure_msl,visibility,uv_index"
            ),
            "daily": (
                "weather_code,temperature_2m_max,temperature_2m_min,"
                "precipitation_probability_max,precipitation_sum,wind_speed_10m_max,uv_index_max,"
                "sunrise,sunset"
            ),
            "hourly": (
                "temperature_2m,apparent_temperature,relative_humidity_2m,dew_point_2m,"
                "weather_code,is_day,precipitation_probability,precipitation,"
                "wind_speed_10m,wind_gusts_10m,wind_direction_10m,"
                "uv_index,visibility,pressure_msl"
            ),
            "timezone": "auto",
            "past_days": 6,
            "forecast_days": 16,
        }

        aq_url = "https://air-quality-api.open-meteo.com/v1/air-quality"
        aq_vars = (
            "us_aqi,european_aqi,pm2_5,pm10,nitrogen_dioxide,ozone,"
            "sulphur_dioxide,carbon_monoxide,"
            "us_aqi_pm2_5,us_aqi_pm10,us_aqi_nitrogen_dioxide,"
            "us_aqi_ozone,us_aqi_sulphur_dioxide,us_aqi_carbon_monoxide"
        )
        aq_params = {
            "latitude": latitude,
            "longitude": longitude,
            "current": aq_vars,
            "hourly": aq_vars,
            "timezone": "auto",
            "past_days": 6,
            "forecast_days": 5,
        }

        def _fetch_forecast() -> dict[str, Any]:
            resp = requests.get(
                fc_url,
                params=fc_params,
                timeout=(WEATHER_CONNECT_TIMEOUT, WEATHER_READ_TIMEOUT),
            )
            resp.raise_for_status()
            return resp.json()

        def _fetch_aq() -> dict[str, Any] | None:
            resp = requests.get(
                aq_url,
                params=aq_params,
                timeout=(WEATHER_CONNECT_TIMEOUT, AQ_READ_TIMEOUT),
            )
            resp.raise_for_status()
            return resp.json()

        deadline_sec = WEATHER_OVERALL_DEADLINE if overall_timeout is None else max(0.05, float(overall_timeout))
        deadline = time.monotonic() + deadline_sec

        # Parallel fetch: Forecast + Air Quality (2 default requests) + optional WAQI (<= 1 request).
        # Never use `with ThreadPoolExecutor(...)` because __exit__ waits indefinitely for slow futures.
        executor = ThreadPoolExecutor(max_workers=3)
        fc_data: dict[str, Any] | None = None
        fc_err: Exception | None = None
        aq_data: dict[str, Any] | None = None
        waqi_res: dict[str, Any] = {"ok": False, "status": "", "stale": False}
        try:
            f_fc = executor.submit(_fetch_forecast)
            f_aq = executor.submit(_fetch_aq)
            f_waqi = (
                executor.submit(_fetch_waqi_station, latitude, longitude, active_token)
                if active_token
                else None
            )
            pending = [f_fc, f_aq] + ([f_waqi] if f_waqi is not None else [])
            remaining = max(0.0, deadline - time.monotonic())
            futures_wait(pending, timeout=remaining)

            if f_fc.done():
                try:
                    fc_data = f_fc.result()
                except Exception as exc:
                    fc_err = exc
            else:
                fc_err = TimeoutError("Forecast request timed out")

            if f_aq.done():
                try:
                    raw_aq = f_aq.result()
                    if isinstance(raw_aq, dict):
                        aq_data = raw_aq
                except Exception:
                    aq_data = None

            if f_waqi is not None:
                if f_waqi.done():
                    try:
                        waqi_res = f_waqi.result()
                    except Exception:
                        waqi_res = {"ok": False, "status": "error", "stale": False}
                else:
                    waqi_res = {"ok": False, "status": "timeout", "stale": False}
        finally:
            executor.shutdown(wait=False, cancel_futures=True)

        if _check_stale():
            return WeatherData(
                city=city,
                current_temp=0,
                current_desc="Chờ mạng",
                current_icon="cloud",
                today_min=0,
                today_max=0,
                today_rain_prob=0,
                weekly=[],
                fetched_at=now,
                error="stale",
                aqi_source="none",
                location_lat=latitude,
                location_lon=longitude,
            )

        if fc_data is None:
            if self._cache is not None:
                return self._cache
            err_msg = "Forecast timeout" if isinstance(fc_err, TimeoutError) else (str(fc_err) if fc_err else "Forecast unavailable")
            # Never let a secret leak in error text.
            if active_token and active_token in err_msg:
                err_msg = "Weather fetch error"
            return WeatherData(
                city=city,
                current_temp=0,
                current_desc="Chờ mạng",
                current_icon="cloud",
                today_min=0,
                today_max=0,
                today_rain_prob=0,
                weekly=[],
                fetched_at=now,
                error=err_msg,
                aqi_source="none",
                location_lat=latitude,
                location_lon=longitude,
            )

        try:
            data = fc_data
            tz_id = str(data.get("timezone") or "").strip()
            zone = tz.gettz(tz_id) if tz_id else None
            today_d = datetime.now(zone).date() if zone is not None else now.date()

            def _at(seq: Any, idx: int, default: Any = 0.0) -> Any:
                if idx < len(seq) and seq[idx] is not None:
                    return seq[idx]
                return default

            # Parse daily forecast first so sunrise/sunset is available for day/night fallback.
            daily = data["daily"]
            times = daily["time"]
            tmaxs = daily["temperature_2m_max"]
            tmins = daily["temperature_2m_min"]
            codes = daily["weather_code"]
            rains = daily.get("precipitation_probability_max") or [0] * len(times)
            rain_sums = daily.get("precipitation_sum") or [0.0] * len(times)
            winds = daily.get("wind_speed_10m_max") or [0.0] * len(times)
            uvs = daily.get("uv_index_max") or [0.0] * len(times)
            sunrises = daily.get("sunrise") or []
            sunsets = daily.get("sunset") or []

            # Parse both full 24h points per day and legacy 4 key hourly slots.
            hourly = data.get("hourly") or {}
            h_times = hourly.get("time") or []
            h_temps = hourly.get("temperature_2m") or []
            h_feels = hourly.get("apparent_temperature") or []
            h_codes = hourly.get("weather_code") or []
            h_is_days = hourly.get("is_day") or []
            h_rains = hourly.get("precipitation_probability") or []
            h_rain_mms = hourly.get("precipitation") or []
            h_winds = hourly.get("wind_speed_10m") or []
            h_gusts = hourly.get("wind_gusts_10m") or []
            h_wdirs = hourly.get("wind_direction_10m") or []
            h_hums = hourly.get("relative_humidity_2m") or []
            h_dews = hourly.get("dew_point_2m") or []
            h_uvs = hourly.get("uv_index") or []
            h_vis = hourly.get("visibility") or []
            h_press = hourly.get("pressure_msl") or []

            hourly_by_day: dict[str, list[tuple[str, int, str, int]]] = {}
            hourly_codes_by_day: dict[str, list[int]] = {}
            hourly_24h_by_day: dict[str, list[HourlyPoint]] = {}
            target_hours = {"06:00", "12:00", "18:00", "21:00"}
            for i, ts in enumerate(h_times):
                if "T" not in ts:
                    continue
                d_part, t_part = ts.split("T", 1)
                t_hhmm = t_part[:5]
                try:
                    hr_int = int(t_hhmm.split(":", 1)[0])
                except Exception:
                    continue
                hc = int(_at(h_codes, i, 0))
                raw_h_day = h_is_days[i] if i < len(h_is_days) else None
                h_is_day = _parse_is_day(raw_h_day, fallback=True)
                desc_h, icon_h = _map_wmo(hc, is_day=h_is_day)
                t_val = float(_at(h_temps, i, 0.0))
                f_val = float(_at(h_feels, i, t_val))
                rp_val = int(round(float(_at(h_rains, i, 0))))
                rmm_val = max(0.0, round(float(_at(h_rain_mms, i, 0.0)), 2))
                w_val = max(0.0, round(float(_at(h_winds, i, 0.0)), 1))
                wg_val = max(w_val, round(float(_at(h_gusts, i, w_val)), 1))
                wd_val = int(round(float(_at(h_wdirs, i, 0)))) % 360
                hum_val = max(0, min(100, int(round(float(_at(h_hums, i, 0))))))
                uv_val = max(0.0, round(float(_at(h_uvs, i, 0.0)), 1))
                raw_dew = h_dews[i] if (i < len(h_dews) and h_dews[i] is not None) else None
                dew_val = round(float(raw_dew), 1) if raw_dew is not None else round(t_val - (100.0 - hum_val) / 5.0, 1)
                raw_vis = h_vis[i] if (i < len(h_vis) and h_vis[i] is not None) else None
                vis_val = max(0.0, round(float(raw_vis) / 1000.0, 1)) if raw_vis is not None else 10.0
                raw_press = h_press[i] if (i < len(h_press) and h_press[i] is not None) else None
                press_val = round(float(raw_press), 1) if raw_press is not None else 1013.0

                hourly_24h_by_day.setdefault(d_part, []).append(
                    HourlyPoint(
                        hour=hr_int,
                        time_label=t_hhmm,
                        temp_c=t_val,
                        feels_like_c=f_val,
                        weather_code=hc,
                        icon=icon_h,
                        desc=desc_h,
                        rain_prob=rp_val,
                        rain_mm=rmm_val,
                        wind_kmh=w_val,
                        wind_gust_kmh=wg_val,
                        wind_dir_deg=wd_val,
                        humidity=hum_val,
                        uv_index=uv_val,
                        dew_point_c=dew_val,
                        visibility_km=vis_val,
                        pressure_hpa=press_val,
                        is_day=h_is_day,
                    )
                )
                if t_hhmm in target_hours:
                    hourly_by_day.setdefault(d_part, []).append(
                        (
                            t_hhmm,
                            round(t_val),
                            desc_h,
                            rp_val,
                        )
                    )
                    hourly_codes_by_day.setdefault(d_part, []).append(hc)

            for d_key, pts in hourly_24h_by_day.items():
                pts.sort(key=lambda pt: pt.hour)

            monday_d = today_d - timedelta(days=today_d.weekday())
            sunday_d = monday_d + timedelta(days=6)
            next_monday_d = monday_d + timedelta(days=7)
            next_sunday_d = next_monday_d + timedelta(days=6)

            week_days: list[DayForecast] = []
            next_week_days: list[DayForecast] = []
            today_fc: DayForecast | None = None
            for idx, d_str in enumerate(times):
                d_obj = datetime.strptime(d_str, "%Y-%m-%d").date()
                wd = VN_DAY_ABBR[d_obj.weekday()]
                d_code = int(codes[idx])
                # Daily overview ALWAYS uses daytime icons.
                desc, icon = _map_wmo(d_code, is_day=True)
                sr_str, sr_dt = _parse_sun_iso(sunrises[idx] if idx < len(sunrises) else None, zone)
                ss_str, ss_dt = _parse_sun_iso(sunsets[idx] if idx < len(sunsets) else None, zone)
                rp_raw = rains[idx] if idx < len(rains) else None
                rs_raw = rain_sums[idx] if idx < len(rain_sums) else None
                wi_raw = winds[idx] if idx < len(winds) else None
                uv_raw = uvs[idx] if idx < len(uvs) else None
                fc = DayForecast(
                    date_obj=d_obj,
                    weekday=wd,
                    temp_min=round(float(tmins[idx])),
                    temp_max=round(float(tmaxs[idx])),
                    rain_prob=_opt_int(rp_raw, min_val=0) if rp_raw is not None else 0,
                    icon=icon,
                    desc=desc,
                    rain_sum_mm=_opt_float(rs_raw, min_val=0.0, round_digits=1) if rs_raw is not None else 0.0,
                    wind_max_kmh=_opt_int(wi_raw, min_val=0) if wi_raw is not None else 0,
                    uv_max=_opt_float(uv_raw, min_val=0.0, round_digits=1) if uv_raw is not None else 0.0,
                    hourly_slots=hourly_by_day.get(d_str, []),
                    weather_code=d_code,
                    hourly_codes=hourly_codes_by_day.get(d_str, []),
                    hourly_24h=hourly_24h_by_day.get(d_str, []),
                    sunrise=sr_str,
                    sunset=ss_str,
                    sunrise_dt=sr_dt,
                    sunset_dt=ss_dt,
                )
                if d_obj == today_d:
                    today_fc = fc
                if monday_d <= d_obj <= sunday_d:
                    week_days.append(fc)
                elif next_monday_d <= d_obj <= next_sunday_d:
                    next_week_days.append(fc)

            week_days.sort(key=lambda d: d.date_obj)
            next_week_days.sort(key=lambda d: d.date_obj)
            all_week_days = week_days + next_week_days

            cur = data["current"]
            cur_code = int(cur["weather_code"])
            cur_time_raw = str(cur.get("time") or "")
            cur_time_str = cur_time_raw.split("T", 1)[1][:5] if "T" in cur_time_raw else ""

            # Determine current is_day from API (0 vs None distinguished); fallback to sunrise/sunset.
            cur_is_day_fallback = True
            if (
                cur.get("is_day") is None
                and today_fc is not None
                and today_fc.sunrise_dt is not None
                and today_fc.sunset_dt is not None
                and cur_time_raw
            ):
                try:
                    c_dt = datetime.fromisoformat(cur_time_raw)
                    if c_dt.tzinfo is None and zone is not None:
                        c_dt = c_dt.replace(tzinfo=zone)
                    cur_is_day_fallback = today_fc.sunrise_dt <= c_dt < today_fc.sunset_dt
                except ValueError:
                    pass
            cur_is_day = _parse_is_day(cur.get("is_day"), fallback=cur_is_day_fallback)

            cur_temp_raw = float(cur["temperature_2m"])
            cur_temp = round(cur_temp_raw)
            cur_feels_raw = float(cur["apparent_temperature"]) if cur.get("apparent_temperature") is not None else cur_temp_raw
            cur_feels = round(cur_feels_raw)
            cur_desc, cur_icon = _map_wmo(cur_code, is_day=cur_is_day)
            cur_hum = _opt_int(cur.get("relative_humidity_2m"), min_val=0, max_val=100)
            cur_hum = 0 if cur_hum is None else cur_hum
            cur_wind = _opt_int(cur.get("wind_speed_10m"), min_val=0)
            cur_wind = 0 if cur_wind is None else cur_wind
            cur_gust = _opt_int(cur.get("wind_gusts_10m"), min_val=0)
            cur_gust = cur_wind if cur_gust is None else cur_gust
            cur_wdir_raw = _opt_int(cur.get("wind_direction_10m"))
            cur_wdir = (0 if cur_wdir_raw is None else cur_wdir_raw) % 360
            cur_precip_opt = _opt_float(cur.get("precipitation"), min_val=0.0, round_digits=1)
            cur_precip = 0.0 if cur_precip_opt is None else cur_precip_opt
            cur_uv_opt = _opt_float(cur.get("uv_index"), min_val=0.0, round_digits=1)
            cur_uv = 0.0 if cur_uv_opt is None else cur_uv_opt
            cur_dew = _opt_float(cur.get("dew_point_2m"), round_digits=1)
            vis_raw = _opt_float(cur.get("visibility"), min_val=0.0)
            cur_vis_km = round(vis_raw / 1000.0, 1) if vis_raw is not None else None
            cur_press = _opt_float(cur.get("pressure_msl"), round_digits=1)

            # Parse CAMS Air Quality data strictly separately from WAQI.
            cur_us_aqi: int | None = None
            cur_eu_aqi: int | None = None
            cur_pm2_5: float | None = None
            cur_pm10: float | None = None
            cur_no2: float | None = None
            cur_ozone: float | None = None
            cur_so2: float | None = None
            cur_co: float | None = None
            cur_us_aqi_pm2_5: int | None = None
            cur_us_aqi_pm10: int | None = None
            cur_us_aqi_no2: int | None = None
            cur_us_aqi_ozone: int | None = None
            cur_us_aqi_so2: int | None = None
            cur_us_aqi_co: int | None = None
            aqi_grid_lat: float | None = None
            aqi_grid_lon: float | None = None
            aqi_grid_distance_km: float | None = None
            aqi_domain, aqi_resolution_km = detect_cams_domain(latitude, longitude)
            cams_available = False

            if isinstance(aq_data, dict):
                aq_cur = aq_data.get("current") or {}
                aq_hourly = aq_data.get("hourly") or {}
                if ("us_aqi" in aq_cur) or ("us_aqi" in aq_hourly):
                    if aq_data.get("latitude") is not None and aq_data.get("longitude") is not None:
                        aqi_grid_lat = _opt_float(aq_data["latitude"])
                        aqi_grid_lon = _opt_float(aq_data["longitude"])
                        if aqi_grid_lat is not None and aqi_grid_lon is not None:
                            aqi_grid_distance_km = haversine_km(latitude, longitude, aqi_grid_lat, aqi_grid_lon)
                    cur_us_aqi = _opt_int(aq_cur.get("us_aqi"), min_val=0)
                    cur_eu_aqi = _opt_int(aq_cur.get("european_aqi"), min_val=0)
                    cur_pm2_5 = _opt_float(aq_cur.get("pm2_5"), min_val=0.0, round_digits=1)
                    cur_pm10 = _opt_float(aq_cur.get("pm10"), min_val=0.0, round_digits=1)
                    cur_no2 = _opt_float(aq_cur.get("nitrogen_dioxide"), min_val=0.0, round_digits=1)
                    cur_ozone = _opt_float(aq_cur.get("ozone"), min_val=0.0, round_digits=1)
                    cur_so2 = _opt_float(aq_cur.get("sulphur_dioxide"), min_val=0.0, round_digits=1)
                    cur_co = _opt_float(aq_cur.get("carbon_monoxide"), min_val=0.0, round_digits=1)
                    cur_us_aqi_pm2_5 = _opt_int(aq_cur.get("us_aqi_pm2_5"), min_val=0)
                    cur_us_aqi_pm10 = _opt_int(aq_cur.get("us_aqi_pm10"), min_val=0)
                    cur_us_aqi_no2 = _opt_int(aq_cur.get("us_aqi_nitrogen_dioxide"), min_val=0)
                    cur_us_aqi_ozone = _opt_int(aq_cur.get("us_aqi_ozone"), min_val=0)
                    cur_us_aqi_so2 = _opt_int(aq_cur.get("us_aqi_sulphur_dioxide"), min_val=0)
                    cur_us_aqi_co = _opt_int(aq_cur.get("us_aqi_carbon_monoxide"), min_val=0)
                    if cur_us_aqi is not None or cur_eu_aqi is not None:
                        cams_available = True

                    aq_times = aq_hourly.get("time") or []
                    aq_us = aq_hourly.get("us_aqi") or []
                    aq_eu = aq_hourly.get("european_aqi") or []
                    aq_p25 = aq_hourly.get("pm2_5") or []
                    aq_p10 = aq_hourly.get("pm10") or []
                    aq_no2 = aq_hourly.get("nitrogen_dioxide") or []
                    aq_o3 = aq_hourly.get("ozone") or []
                    aq_so2 = aq_hourly.get("sulphur_dioxide") or []
                    aq_co = aq_hourly.get("carbon_monoxide") or []
                    aq_u25 = aq_hourly.get("us_aqi_pm2_5") or []
                    aq_u10 = aq_hourly.get("us_aqi_pm10") or []
                    aq_uno2 = aq_hourly.get("us_aqi_nitrogen_dioxide") or []
                    aq_uo3 = aq_hourly.get("us_aqi_ozone") or []
                    aq_uso2 = aq_hourly.get("us_aqi_sulphur_dioxide") or []
                    aq_uco = aq_hourly.get("us_aqi_carbon_monoxide") or []

                    aq_map: dict[tuple[str, int], tuple[Any, ...]] = {}
                    for j, ts_a in enumerate(aq_times):
                        if not isinstance(ts_a, str) or "T" not in ts_a:
                            continue
                        dp_a, tp_a = ts_a.split("T", 1)
                        try:
                            hr_a = int(tp_a[:2])
                        except Exception:
                            continue
                        aq_map[(dp_a, hr_a)] = (
                            _opt_int(aq_us[j], min_val=0) if j < len(aq_us) else None,
                            _opt_int(aq_eu[j], min_val=0) if j < len(aq_eu) else None,
                            _opt_float(aq_p25[j], min_val=0.0, round_digits=1) if j < len(aq_p25) else None,
                            _opt_float(aq_p10[j], min_val=0.0, round_digits=1) if j < len(aq_p10) else None,
                            _opt_float(aq_no2[j], min_val=0.0, round_digits=1) if j < len(aq_no2) else None,
                            _opt_float(aq_o3[j], min_val=0.0, round_digits=1) if j < len(aq_o3) else None,
                            _opt_float(aq_so2[j], min_val=0.0, round_digits=1) if j < len(aq_so2) else None,
                            _opt_float(aq_co[j], min_val=0.0, round_digits=1) if j < len(aq_co) else None,
                            _opt_int(aq_u25[j], min_val=0) if j < len(aq_u25) else None,
                            _opt_int(aq_u10[j], min_val=0) if j < len(aq_u10) else None,
                            _opt_int(aq_uno2[j], min_val=0) if j < len(aq_uno2) else None,
                            _opt_int(aq_uo3[j], min_val=0) if j < len(aq_uo3) else None,
                            _opt_int(aq_uso2[j], min_val=0) if j < len(aq_uso2) else None,
                            _opt_int(aq_uco[j], min_val=0) if j < len(aq_uco) else None,
                        )

                    for fc_item in all_week_days:
                        d_iso = fc_item.date_obj.isoformat()
                        for pt in fc_item.hourly_24h:
                            rec = aq_map.get((d_iso, pt.hour))
                            if rec is not None:
                                (
                                    pt.us_aqi, pt.eu_aqi, pt.pm2_5, pt.pm10,
                                    pt.no2, pt.ozone, pt.so2, pt.co,
                                    pt.us_aqi_pm2_5, pt.us_aqi_pm10, pt.us_aqi_no2,
                                    pt.us_aqi_ozone, pt.us_aqi_so2, pt.us_aqi_co,
                                ) = rec
                        valid_pts = [pt for pt in fc_item.hourly_24h if pt.us_aqi is not None]
                        if len(valid_pts) >= 12:
                            for attr in (
                                "us_aqi", "eu_aqi", "pm2_5", "pm10",
                                "no2", "ozone", "so2", "co",
                                "us_aqi_pm2_5", "us_aqi_pm10", "us_aqi_no2",
                                "us_aqi_ozone", "us_aqi_so2", "us_aqi_co",
                            ):
                                avail = [vp for vp in fc_item.hourly_24h if getattr(vp, attr) is not None]
                                if avail:
                                    for pt in fc_item.hourly_24h:
                                        if getattr(pt, attr) is None:
                                            near = min(avail, key=lambda vp: abs(vp.hour - pt.hour))
                                            setattr(pt, attr, getattr(near, attr))
                            fc_item.has_aqi = True
                            fc_item.aqi_max = max(int(pt.us_aqi) for pt in fc_item.hourly_24h if pt.us_aqi is not None)
                            cams_available = True
                        else:
                            fc_item.has_aqi = False
                            fc_item.aqi_max = None

            # Populate next_hour_0 (00:00 of d_obj + 1 day) for smooth 23:00 -> 23:59 curve continuity.
            for fc_item in all_week_days:
                next_iso = (fc_item.date_obj + timedelta(days=1)).isoformat()
                next_pts = hourly_24h_by_day.get(next_iso) or []
                fc_item.next_hour_0 = next((pt for pt in next_pts if pt.hour == 0), None)

            # Select active AQI source WITHOUT mixing WAQI station AQI into CAMS pollutant series.
            aqi_source = "none"
            aqi_station_name = ""
            aqi_station_time = ""
            aqi_station_distance_km: float | None = None
            aqi_attributions: list[str] = []
            aqi_stale = False
            waqi_status = str(waqi_res.get("status") or "")

            if waqi_res.get("ok") and waqi_res.get("aqi") is not None:
                cur_us_aqi = int(waqi_res["aqi"])
                aqi_source = "waqi"
                aqi_station_name = str(waqi_res.get("station_name") or "")
                aqi_station_time = str(waqi_res.get("station_time") or "")
                aqi_station_distance_km = waqi_res.get("station_distance_km")
                aqi_attributions = list(waqi_res.get("attributions") or [])
                aqi_stale = False
            else:
                aqi_stale = bool(waqi_res.get("stale", False))
                if cams_available or cur_us_aqi is not None:
                    aqi_source = "cams"
                    aqi_attributions = ["Open-Meteo", "CAMS"]
                else:
                    aqi_source = "none"
                    aqi_attributions = []

            if _check_stale():
                return WeatherData(
                    city=city,
                    current_temp=0,
                    current_desc="Chờ mạng",
                    current_icon="cloud",
                    today_min=0,
                    today_max=0,
                    today_rain_prob=0,
                    weekly=[],
                    fetched_at=now,
                    error="stale",
                    aqi_source="none",
                    location_lat=latitude,
                    location_lon=longitude,
                )

            result = WeatherData(
                city=city,
                current_temp=cur_temp,
                current_desc=cur_desc,
                current_icon=cur_icon,
                today_min=today_fc.temp_min if today_fc else cur_temp,
                today_max=today_fc.temp_max if today_fc else cur_temp,
                today_rain_prob=today_fc.rain_prob if today_fc else 0,
                weekly=week_days,
                next_weekly=next_week_days,
                fetched_at=now,
                current_humidity=cur_hum,
                current_wind=cur_wind,
                timezone=tz_id if zone is not None else (self._loc_tz or ""),
                current_code=cur_code,
                current_temp_exact=round(cur_temp_raw, 1),
                current_feels_like=cur_feels,
                current_feels_like_exact=round(cur_feels_raw, 1),
                current_wind_gust=cur_gust,
                current_wind_dir=cur_wdir,
                current_precip_mm=cur_precip,
                current_time_str=cur_time_str,
                current_uv=cur_uv,
                current_dew_point=cur_dew,
                current_visibility_km=cur_vis_km,
                current_pressure_hpa=cur_press,
                current_us_aqi=cur_us_aqi,
                current_eu_aqi=cur_eu_aqi,
                current_pm2_5=cur_pm2_5,
                current_pm10=cur_pm10,
                current_no2=cur_no2,
                current_ozone=cur_ozone,
                current_so2=cur_so2,
                current_co=cur_co,
                current_us_aqi_pm2_5=cur_us_aqi_pm2_5,
                current_us_aqi_pm10=cur_us_aqi_pm10,
                current_us_aqi_no2=cur_us_aqi_no2,
                current_us_aqi_ozone=cur_us_aqi_ozone,
                current_us_aqi_so2=cur_us_aqi_so2,
                current_us_aqi_co=cur_us_aqi_co,
                aqi_grid_lat=aqi_grid_lat,
                aqi_grid_lon=aqi_grid_lon,
                aqi_grid_distance_km=aqi_grid_distance_km,
                aqi_domain=aqi_domain,
                aqi_resolution_km=aqi_resolution_km,
                current_is_day=cur_is_day,
                aqi_source=aqi_source,
                aqi_station_name=aqi_station_name,
                aqi_station_time=aqi_station_time,
                aqi_station_distance_km=aqi_station_distance_km,
                aqi_attributions=aqi_attributions,
                aqi_stale=aqi_stale,
                waqi_status=waqi_status,
                location_lat=latitude,
                location_lon=longitude,
            )
            self._cache = result
            self._cache_key = key
            return result
        except Exception as exc:
            if self._cache is not None:
                return self._cache
            err_msg = str(exc)
            if active_token and active_token in err_msg:
                err_msg = "Weather parse error"
            return WeatherData(
                city=city,
                current_temp=0,
                current_desc="Chờ mạng",
                current_icon="cloud",
                today_min=0,
                today_max=0,
                today_rain_prob=0,
                weekly=[],
                fetched_at=now,
                error=err_msg,
                aqi_source="none",
                location_lat=latitude,
                location_lon=longitude,
            )


WORLD_TIMEZONES: list[tuple[str, str]] = [
    ("Pacific/Midway", "(UTC-11:00) Midway / Pago Pago"),
    ("Pacific/Honolulu", "(UTC-10:00) Honolulu (Hawaii)"),
    ("America/Anchorage", "(UTC-09:00) Anchorage (Alaska)"),
    ("America/Los_Angeles", "(UTC-08:00) Los Angeles / San Francisco"),
    ("America/Denver", "(UTC-07:00) Denver / Phoenix"),
    ("America/Chicago", "(UTC-06:00) Chicago / Mexico City"),
    ("America/New_York", "(UTC-05:00) New York / Toronto"),
    ("America/Santiago", "(UTC-04:00) Santiago / Halifax"),
    ("America/St_Johns", "(UTC-03:30) St. John's (Newfoundland)"),
    ("America/Sao_Paulo", "(UTC-03:00) São Paulo / Buenos Aires"),
    ("Atlantic/South_Georgia", "(UTC-02:00) South Georgia"),
    ("Atlantic/Azores", "(UTC-01:00) Azores / Cape Verde"),
    ("Europe/London", "(UTC+00:00) London / Dublin / Lisbon"),
    ("Europe/Paris", "(UTC+01:00) Paris / Berlin / Rome / Madrid"),
    ("Europe/Athens", "(UTC+02:00) Athens / Cairo / Kyiv / Helsinki"),
    ("Europe/Moscow", "(UTC+03:00) Moscow / Istanbul / Riyadh"),
    ("Asia/Tehran", "(UTC+03:30) Tehran"),
    ("Asia/Dubai", "(UTC+04:00) Dubai / Baku"),
    ("Asia/Kabul", "(UTC+04:30) Kabul"),
    ("Asia/Karachi", "(UTC+05:00) Karachi / Tashkent"),
    ("Asia/Kolkata", "(UTC+05:30) Mumbai / New Delhi"),
    ("Asia/Kathmandu", "(UTC+05:45) Kathmandu"),
    ("Asia/Dhaka", "(UTC+06:00) Dhaka / Almaty"),
    ("Asia/Yangon", "(UTC+06:30) Yangon"),
    ("Asia/Ho_Chi_Minh", "(UTC+07:00) Hà Nội / TP.HCM (Việt Nam)"),
    ("Asia/Bangkok", "(UTC+07:00) Bangkok / Jakarta"),
    ("Asia/Singapore", "(UTC+08:00) Singapore / Taipei / Beijing / Hong Kong"),
    ("Asia/Tokyo", "(UTC+09:00) Tokyo / Seoul"),
    ("Australia/Adelaide", "(UTC+09:30) Adelaide / Darwin"),
    ("Australia/Sydney", "(UTC+10:00) Sydney / Melbourne"),
    ("Pacific/Noumea", "(UTC+11:00) Noumea / Solomon Islands"),
    ("Pacific/Auckland", "(UTC+12:00) Auckland / Fiji"),
    ("Pacific/Tongatapu", "(UTC+13:00) Tonga / Samoa"),
    ("Pacific/Kiritimati", "(UTC+14:00) Kiritimati (Line Islands)"),
]


def geocode_city_with_tz(query: str) -> tuple[str, float, float, str | None] | None:
    """Resolve a city name to (display_name, lat, lon, iana_timezone) using Open-Meteo Geocoding."""
    q = query.strip()
    if not q:
        return None
    try:
        resp = requests.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": q, "count": 1, "language": "vi", "format": "json"},
            timeout=(WEATHER_CONNECT_TIMEOUT, WEATHER_READ_TIMEOUT),
        )
        resp.raise_for_status()
        results = resp.json().get("results") or []
        if not results:
            return None
        top = results[0]
        raw_tz = str(top.get("timezone") or "").strip()
        tz_id = raw_tz if (raw_tz and tz.gettz(raw_tz) is not None) else None
        return (top.get("name") or q, float(top["latitude"]), float(top["longitude"]), tz_id)
    except Exception:
        return None


def geocode_city(query: str) -> tuple[str, float, float] | None:
    """Resolve a city name to (display_name, lat, lon) using Open-Meteo Geocoding."""
    res = geocode_city_with_tz(query)
    if res is None:
        return None
    name, lat, lon, _ = res
    return (name, lat, lon)
