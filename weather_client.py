"""Open-Meteo daily & full-week (T2-CN) weather fetcher with IP geolocation and caching."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
import math
from typing import Any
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
) -> dict[str, Any]:
    """Return nearest CAMS grid spacing and realistic estimated accuracy for UI captions."""
    is_en = (lang or "vi").strip().lower() == "en"
    is_eu = (domain or "").strip().lower() == "cams_europe"
    res_km = 11 if is_eu else 40
    if is_eu:
        if day_offset <= 0:
            if distance_km is not None and distance_km <= 6.0:
                pct_range, lvl = ("~80–85%", "High" if is_en else "Khá cao")
            else:
                pct_range, lvl = ("~75–80%", "Good" if is_en else "Khá")
        else:
            pct_range, lvl = ("~65–75%", "Moderate–Good" if is_en else "TB–Khá")
    else:
        if day_offset <= 0:
            if distance_km is not None and distance_km <= 15.0:
                pct_range, lvl = ("~70–80%", "Moderate–Good" if is_en else "Khá")
            else:
                pct_range, lvl = ("~65–75%", "Reference" if is_en else "Tham khảo")
        else:
            pct_range, lvl = ("~60–70%", "Reference" if is_en else "Tham khảo")

    if distance_km is not None:
        caption = (
            f"Nearest CAMS ~{distance_km:.1f} km (~{res_km} km cell) · Accuracy {pct_range}"
            if is_en
            else f"Điểm lưới CAMS ~{distance_km:.1f} km (ô ~{res_km} km) · Chuẩn xác {pct_range}"
        )
    else:
        caption = (
            f"Open-Meteo CAMS (~{res_km} km cell) · Accuracy {pct_range}"
            if is_en
            else f"Nguồn Open-Meteo CAMS (ô ~{res_km} km) · Chuẩn xác {pct_range}"
        )

    return {
        "domain": "cams_europe" if is_eu else "cams_global",
        "resolution_km": res_km,
        "distance_km": distance_km,
        "pct_range": pct_range,
        "level": lvl,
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


def _map_wmo(code: int, lang: str = "vi") -> tuple[str, str]:
    is_en = (lang or "vi").strip().lower() == "en"
    table = WMO_ENGLISH if is_en else WMO_VIETNAMESE
    if code in table:
        return table[code]
    if 50 <= code <= 69 or 80 <= code <= 86:
        return ("Rain", "rain") if is_en else ("Có mưa", "rain")
    if code >= 90:
        return ("Thunderstorm", "storm") if is_en else ("Có dông", "storm")
    return ("Cloudy", "cloud") if is_en else ("Nhiều mây", "cloud")


def weather_desc_for_lang(code: int, fallback: str, lang: str = "vi") -> str:
    if code >= 0:
        return _map_wmo(code, lang=lang)[0]
    if (lang or "vi").strip().lower() == "en":
        for k, (vi_txt, _) in WMO_VIETNAMESE.items():
            if vi_txt == fallback:
                return WMO_ENGLISH.get(k, (fallback, ""))[0]
        if fallback == "Mưa":
            return "Rain"
    return fallback


def day_abbr_for_lang(d_obj: date, fallback: str = "", lang: str = "vi") -> str:
    if (lang or "vi").strip().lower() == "en":
        return EN_DAY_ABBR[d_obj.weekday()]
    return fallback or VN_DAY_ABBR[d_obj.weekday()]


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
            resp = requests.get(url, timeout=timeout, headers={"User-Agent": "Desk-Widget/1.0"})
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
        self._cache_key: tuple[float, float, str] | None = None
        self._loc_cache: tuple[str, float, float] | None = None
        self._loc_tz: str | None = None
        self._loc_checked_at: datetime | None = None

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
    ) -> WeatherData:
        now = datetime.now()
        key = (round(latitude, 4), round(longitude, 4), city)
        if (
            not force
            and self._cache is not None
            and self._cache_key == key
            and (now - self._cache.fetched_at) < timedelta(minutes=cache_minutes)
        ):
            return self._cache

        url = "https://api.open-meteo.com/v1/forecast"
        params = {
            "latitude": latitude,
            "longitude": longitude,
            "current": (
                "temperature_2m,apparent_temperature,relative_humidity_2m,dew_point_2m,"
                "weather_code,wind_speed_10m,wind_gusts_10m,wind_direction_10m,"
                "precipitation,pressure_msl,visibility,uv_index"
            ),
            "daily": (
                "weather_code,temperature_2m_max,temperature_2m_min,"
                "precipitation_probability_max,precipitation_sum,wind_speed_10m_max,uv_index_max"
            ),
            "hourly": (
                "temperature_2m,apparent_temperature,relative_humidity_2m,dew_point_2m,"
                "weather_code,precipitation_probability,precipitation,"
                "wind_speed_10m,wind_gusts_10m,wind_direction_10m,"
                "uv_index,visibility,pressure_msl"
            ),
            "timezone": "auto",
            "past_days": 6,
            "forecast_days": 7,
        }
        try:
            resp = requests.get(url, params=params, timeout=10)
            resp.raise_for_status()
            data = resp.json()

            cur = data["current"]
            cur_code = int(cur["weather_code"])
            cur_temp_raw = float(cur["temperature_2m"])
            cur_temp = round(cur_temp_raw)
            cur_feels_raw = float(cur.get("apparent_temperature") if cur.get("apparent_temperature") is not None else cur_temp_raw)
            cur_feels = round(cur_feels_raw)
            cur_desc, cur_icon = _map_wmo(cur_code)
            cur_hum = int(round(float(cur.get("relative_humidity_2m") or 0)))
            cur_wind = int(round(float(cur.get("wind_speed_10m") or 0)))
            cur_gust = int(round(float(cur.get("wind_gusts_10m") if cur.get("wind_gusts_10m") is not None else cur_wind)))
            cur_wdir = int(round(float(cur.get("wind_direction_10m") or 0))) % 360
            cur_precip = round(float(cur.get("precipitation") or 0.0), 1)
            cur_time_raw = str(cur.get("time") or "")
            cur_time_str = cur_time_raw.split("T", 1)[1][:5] if "T" in cur_time_raw else ""
            cur_uv = max(0.0, round(float(cur.get("uv_index") or 0.0), 1))
            cur_dew = round(float(cur["dew_point_2m"]), 1) if cur.get("dew_point_2m") is not None else None
            cur_vis_km = max(0.0, round(float(cur["visibility"]) / 1000.0, 1)) if cur.get("visibility") is not None else None
            cur_press = round(float(cur["pressure_msl"]), 1) if cur.get("pressure_msl") is not None else None

            def _at(seq, idx, default=0.0):
                if idx < len(seq) and seq[idx] is not None:
                    return seq[idx]
                return default

            # Parse both full 24h points per day and legacy 4 key hourly slots
            hourly = data.get("hourly") or {}
            h_times = hourly.get("time") or []
            h_temps = hourly.get("temperature_2m") or []
            h_feels = hourly.get("apparent_temperature") or []
            h_codes = hourly.get("weather_code") or []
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
                desc_h, icon_h = _map_wmo(hc)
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

            daily = data["daily"]
            times = daily["time"]
            tmaxs = daily["temperature_2m_max"]
            tmins = daily["temperature_2m_min"]
            codes = daily["weather_code"]
            rains = daily.get("precipitation_probability_max") or [0] * len(times)
            rain_sums = daily.get("precipitation_sum") or [0.0] * len(times)
            winds = daily.get("wind_speed_10m_max") or [0.0] * len(times)
            uvs = daily.get("uv_index_max") or [0.0] * len(times)

            tz_id = str(data.get("timezone") or "").strip()
            zone = tz.gettz(tz_id) if tz_id else None
            today_d = datetime.now(zone).date() if zone is not None else now.date()
            monday_d = today_d - timedelta(days=today_d.weekday())
            sunday_d = monday_d + timedelta(days=6)

            week_days: list[DayForecast] = []
            today_fc: DayForecast | None = None
            for idx, d_str in enumerate(times):
                d_obj = datetime.strptime(d_str, "%Y-%m-%d").date()
                wd = VN_DAY_ABBR[d_obj.weekday()]
                d_code = int(codes[idx])
                desc, icon = _map_wmo(d_code)
                fc = DayForecast(
                    date_obj=d_obj,
                    weekday=wd,
                    temp_min=round(float(tmins[idx])),
                    temp_max=round(float(tmaxs[idx])),
                    rain_prob=int(rains[idx] or 0),
                    icon=icon,
                    desc=desc,
                    rain_sum_mm=round(float(rain_sums[idx] or 0.0), 1),
                    wind_max_kmh=round(float(winds[idx] or 0.0)),
                    uv_max=round(float(uvs[idx] or 0.0), 1),
                    hourly_slots=hourly_by_day.get(d_str, []),
                    weather_code=d_code,
                    hourly_codes=hourly_codes_by_day.get(d_str, []),
                    hourly_24h=hourly_24h_by_day.get(d_str, []),
                )
                if d_obj == today_d:
                    today_fc = fc
                if monday_d <= d_obj <= sunday_d:
                    week_days.append(fc)

            week_days.sort(key=lambda d: d.date_obj)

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

            try:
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
                aq_resp = requests.get(aq_url, params=aq_params, timeout=6)
                aq_resp.raise_for_status()
                aq_data = aq_resp.json()
                if isinstance(aq_data, dict):
                    aq_cur = aq_data.get("current") or {}
                    aq_hourly = aq_data.get("hourly") or {}
                    if ("us_aqi" in aq_cur) or ("us_aqi" in aq_hourly):
                        def _opt_int(val: Any) -> int | None:
                            return max(0, int(round(float(val)))) if val is not None else None

                        def _opt_flt(val: Any) -> float | None:
                            return max(0.0, round(float(val), 1)) if val is not None else None

                        if aq_data.get("latitude") is not None and aq_data.get("longitude") is not None:
                            aqi_grid_lat = float(aq_data["latitude"])
                            aqi_grid_lon = float(aq_data["longitude"])
                            aqi_grid_distance_km = haversine_km(latitude, longitude, aqi_grid_lat, aqi_grid_lon)
                        cur_us_aqi = _opt_int(aq_cur.get("us_aqi"))
                        cur_eu_aqi = _opt_int(aq_cur.get("european_aqi"))
                        cur_pm2_5 = _opt_flt(aq_cur.get("pm2_5"))
                        cur_pm10 = _opt_flt(aq_cur.get("pm10"))
                        cur_no2 = _opt_flt(aq_cur.get("nitrogen_dioxide"))
                        cur_ozone = _opt_flt(aq_cur.get("ozone"))
                        cur_so2 = _opt_flt(aq_cur.get("sulphur_dioxide"))
                        cur_co = _opt_flt(aq_cur.get("carbon_monoxide"))
                        cur_us_aqi_pm2_5 = _opt_int(aq_cur.get("us_aqi_pm2_5"))
                        cur_us_aqi_pm10 = _opt_int(aq_cur.get("us_aqi_pm10"))
                        cur_us_aqi_no2 = _opt_int(aq_cur.get("us_aqi_nitrogen_dioxide"))
                        cur_us_aqi_ozone = _opt_int(aq_cur.get("us_aqi_ozone"))
                        cur_us_aqi_so2 = _opt_int(aq_cur.get("us_aqi_sulphur_dioxide"))
                        cur_us_aqi_co = _opt_int(aq_cur.get("us_aqi_carbon_monoxide"))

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
                                _opt_int(aq_us[j]) if j < len(aq_us) else None,
                                _opt_int(aq_eu[j]) if j < len(aq_eu) else None,
                                _opt_flt(aq_p25[j]) if j < len(aq_p25) else None,
                                _opt_flt(aq_p10[j]) if j < len(aq_p10) else None,
                                _opt_flt(aq_no2[j]) if j < len(aq_no2) else None,
                                _opt_flt(aq_o3[j]) if j < len(aq_o3) else None,
                                _opt_flt(aq_so2[j]) if j < len(aq_so2) else None,
                                _opt_flt(aq_co[j]) if j < len(aq_co) else None,
                                _opt_int(aq_u25[j]) if j < len(aq_u25) else None,
                                _opt_int(aq_u10[j]) if j < len(aq_u10) else None,
                                _opt_int(aq_uno2[j]) if j < len(aq_uno2) else None,
                                _opt_int(aq_uo3[j]) if j < len(aq_uo3) else None,
                                _opt_int(aq_uso2[j]) if j < len(aq_uso2) else None,
                                _opt_int(aq_uco[j]) if j < len(aq_uco) else None,
                            )

                        for fc_item in week_days:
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
                            else:
                                fc_item.has_aqi = False
                                fc_item.aqi_max = None
            except Exception:
                pass

            result = WeatherData(
                city=city,
                current_temp=cur_temp,
                current_desc=cur_desc,
                current_icon=cur_icon,
                today_min=today_fc.temp_min if today_fc else cur_temp,
                today_max=today_fc.temp_max if today_fc else cur_temp,
                today_rain_prob=today_fc.rain_prob if today_fc else 0,
                weekly=week_days,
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
            )
            self._cache = result
            self._cache_key = key
            return result
        except Exception as exc:
            if self._cache is not None:
                return self._cache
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
                error=str(exc),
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
            timeout=8,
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
