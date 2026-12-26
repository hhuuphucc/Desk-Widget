"""HiDPI hourly weather chart renderer and spline scrubber helpers."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import math
import os
import sys
from typing import Any
from PIL import Image, ImageChops, ImageDraw, ImageFont

from icon_renderer import composite_icon, render_metric_icon_rgba, render_weather_icon_rgba
from weather_client import DayForecast, HourlyPoint, weather_desc_for_lang, wind_dir_label

MAX_SCRUB_HOUR = 23.0 + 59.0 / 60.0


def _c_to_f(val_c: float) -> float:
    return val_c * 9.0 / 5.0 + 32.0


def _load_chart_font(
    size_px: int, bold: bool = False, serif: bool = False, weight: str = ""
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    w_norm = (weight or ("bold" if bold else "regular")).strip().lower()
    is_bold = w_norm == "bold"
    is_semi = w_norm == "semibold"
    candidates: list[str] = []
    if sys.platform == "win32":
        win_fonts = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        if serif:
            if is_bold:
                names = ("palab.ttf", "georgiab.ttf", "segoeuib.ttf")
            elif is_semi:
                names = ("palab.ttf", "georgiab.ttf", "seguisb.ttf", "segoeuib.ttf")
            else:
                names = ("pala.ttf", "georgia.ttf", "segoeui.ttf")
        else:
            if is_bold:
                names = ("segoeuib.ttf", "arialbd.ttf")
            elif is_semi:
                names = ("seguisb.ttf", "segoeuib.ttf", "arialbd.ttf")
            else:
                names = ("segoeui.ttf", "arial.ttf")
        candidates.extend(os.path.join(win_fonts, nm) for nm in names)
    else:
        candidates.extend(
            [
                "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf" if (serif and (is_bold or is_semi)) else (
                    "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf" if serif else (
                        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if (is_bold or is_semi) else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
                    )
                )
            ]
        )
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, max(8, int(size_px)))
            except Exception:
                continue
    return ImageFont.load_default()


def _hex_to_rgb(hex_color: str, fallback: tuple[int, int, int] = (24, 26, 31)) -> tuple[int, int, int]:
    h = (hex_color or "").strip().lstrip("#")
    if len(h) == 6:
        try:
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
        except ValueError:
            pass
    return fallback


def _lerp_rgb(c1: tuple[int, int, int], c2: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, float(t)))
    return (
        int(round(c1[0] + (c2[0] - c1[0]) * t)),
        int(round(c1[1] + (c2[1] - c1[1]) * t)),
        int(round(c1[2] + (c2[2] - c1[2]) * t)),
    )


def _norm_style(style: str) -> str:
    st = (style or "aqua").strip().lower()
    if st in ("esl",):
        return "sans"
    return st if st in ("aqua", "pixel", "xiaomi", "botanical", "serif", "sans") else "aqua"


def _eval_stops(val: float, stops: tuple[tuple[float, tuple[int, int, int]], ...]) -> tuple[int, int, int]:
    if val <= stops[0][0]:
        return stops[0][1]
    for i in range(len(stops) - 1):
        t0, c0 = stops[i]
        t1, c1 = stops[i + 1]
        if val <= t1:
            return _lerp_rgb(c0, c1, (val - t0) / max(0.001, t1 - t0))
    return stops[-1][1]


def _temp_to_rgb(temp_c: float, style: str = "aqua", is_dark: bool = True) -> tuple[int, int, int]:
    """Style-harmonized temperature color ramp (°C -> vibrant RGB)."""
    st = _norm_style(style)
    if st == "sans":
        # Crisp E-Ink: cool charcoal/slate shifting into crimson accent
        stops = (
            (-5.0, (125, 132, 138) if is_dark else (88, 92, 96)),
            (14.0, (176, 178, 172) if is_dark else (58, 58, 56)),
            (22.0, (210, 108, 94) if is_dark else (175, 58, 48)),
            (32.0, (224, 78, 68) if is_dark else (189, 38, 30)),
        )
        return _eval_stops(temp_c, stops)
    if st == "serif":
        stops = (
            (-5.0, (78, 118, 152)),
            (10.0, (92, 136, 166)),
            (18.0, (196, 152, 74)),
            (26.0, (206, 122, 58)),
            (34.0, (168, 72, 42)),
        )
        return _eval_stops(temp_c, stops)
    if st == "botanical":
        stops = (
            (-5.0, (54, 128, 172)),
            (12.0, (68, 164, 168)),
            (20.0, (222, 176, 78)),
            (28.0, (224, 132, 62)),
            (35.0, (198, 76, 56)),
        )
        return _eval_stops(temp_c, stops)
    if st == "xiaomi":
        stops = (
            (-5.0, (58, 142, 246)),
            (12.0, (66, 186, 224)),
            (20.0, (250, 175, 52)),
            (27.0, (255, 105, 0)),
            (35.0, (238, 64, 48)),
        )
        return _eval_stops(temp_c, stops)
    if st == "pixel":
        stops = (
            (-5.0, (118, 128, 228)),
            (12.0, (108, 176, 224)),
            (20.0, (232, 188, 84)),
            (28.0, (228, 122, 102)),
            (35.0, (214, 78, 96)),
        )
        return _eval_stops(temp_c, stops)
    # aqua (PANTONE 14-4812 TCX Aqua Splash #85CED1) spectrum
    stops = (
        (-5.0, (59, 130, 196)),
        (8.0, (20, 125, 134)),
        (16.0, (133, 206, 209)),
        (22.0, (238, 208, 92)),
        (27.0, (245, 179, 53)),
        (32.0, (242, 112, 54)),
        (39.0, (217, 63, 53)),
    )
    return _eval_stops(temp_c, stops)


def _rain_to_rgb(val: float, sub_mode: str, style: str = "aqua", is_dark: bool = True) -> tuple[int, int, int]:
    st = _norm_style(style)
    t = max(0.0, min(1.0, (val / 100.0) if sub_mode == "prob" else (val / 6.0)))
    if st == "sans":
        lo_c = (150, 152, 146) if is_dark else (86, 86, 82)
        hi_c = (212, 78, 68) if is_dark else (189, 38, 30)
        return _lerp_rgb(lo_c, hi_c, t)
    if st == "serif":
        return _lerp_rgb((96, 134, 168), (58, 98, 138), t)
    if st == "botanical":
        return _lerp_rgb((66, 156, 198), (38, 108, 148), t)
    if st == "pixel":
        return _lerp_rgb((128, 152, 240), (92, 104, 212), t)
    if st == "xiaomi":
        return _lerp_rgb((64, 174, 250), (24, 118, 242), t)
    return _lerp_rgb((133, 206, 209), (20, 125, 134), t)


def _wind_to_rgb(val_kmh: float, style: str = "aqua", is_dark: bool = True) -> tuple[int, int, int]:
    st = _norm_style(style)
    t = max(0.0, min(1.0, val_kmh / 40.0))
    if st == "sans":
        lo_c = (146, 148, 142) if is_dark else (76, 76, 72)
        hi_c = (212, 78, 68) if is_dark else (189, 38, 30)
        return _lerp_rgb(lo_c, hi_c, t)
    if st == "serif":
        return _lerp_rgb((94, 142, 138), (64, 102, 126), t)
    if st == "botanical":
        return _lerp_rgb((72, 168, 164), (43, 118, 148), t)
    if st == "pixel":
        return _lerp_rgb((102, 192, 184), (118, 112, 214), t)
    if st == "xiaomi":
        return _lerp_rgb((56, 196, 178), (255, 118, 38), t)
    return _lerp_rgb((133, 206, 209), (59, 130, 196), t)


def _uv_to_rgb(uv_val: float, style: str = "aqua", is_dark: bool = True) -> tuple[int, int, int]:
    st = _norm_style(style)
    if st == "sans":
        stops = (
            (0.0, (148, 150, 144) if is_dark else (86, 86, 82)),
            (5.0, (200, 130, 68) if is_dark else (142, 74, 48)),
            (8.0, (220, 78, 66) if is_dark else (189, 38, 30)),
            (11.0, (186, 52, 82) if is_dark else (152, 24, 52)),
        )
        return _eval_stops(uv_val, stops)
    if st == "serif":
        stops = (
            (0.0, (98, 156, 108)),
            (3.0, (198, 168, 66)),
            (6.0, (214, 128, 56)),
            (8.0, (192, 68, 56)),
            (11.0, (158, 76, 164)),
        )
        return _eval_stops(uv_val, stops)
    if st == "botanical":
        stops = (
            (0.0, (74, 178, 118)),
            (3.0, (226, 192, 66)),
            (6.0, (236, 136, 52)),
            (8.0, (214, 68, 62)),
            (11.0, (168, 86, 188)),
        )
        return _eval_stops(uv_val, stops)
    stops = (
        (0.0, (72, 206, 114)),
        (3.0, (246, 206, 62)),
        (6.0, (248, 138, 44)),
        (8.0, (235, 68, 64)),
        (11.0, (182, 88, 224)),
    )
    return _eval_stops(uv_val, stops)


def _humidity_to_rgb(
    val: float, sub_mode: str, style: str = "aqua", is_dark: bool = True, unit: str = "C"
) -> tuple[int, int, int]:
    if sub_mode == "dew":
        tc = (val - 32.0) * 5.0 / 9.0 if unit == "F" else val
        return _temp_to_rgb(tc, style=style, is_dark=is_dark)
    st = _norm_style(style)
    t = max(0.0, min(1.0, val / 100.0))
    if st == "sans":
        return _lerp_rgb((148, 150, 144) if is_dark else (86, 86, 82), (212, 78, 68) if is_dark else (189, 38, 30), t)
    if st == "serif":
        return _lerp_rgb((108, 156, 168), (52, 102, 142), t)
    if st == "botanical":
        return _lerp_rgb((82, 178, 186), (43, 110, 148), t)
    if st == "pixel":
        return _lerp_rgb((118, 184, 240), (88, 108, 224), t)
    if st == "xiaomi":
        return _lerp_rgb((68, 192, 245), (28, 116, 240), t)
    return _lerp_rgb((82, 196, 246), (42, 126, 238), t)


def _visibility_to_rgb(km_val: float, style: str = "aqua", is_dark: bool = True) -> tuple[int, int, int]:
    st = _norm_style(style)
    t = max(0.0, min(1.0, km_val / 20.0))
    if st == "sans":
        return _lerp_rgb((204, 110, 88) if is_dark else (168, 64, 52), (168, 172, 168) if is_dark else (54, 56, 54), t)
    if st == "serif":
        return _lerp_rgb((176, 146, 98), (74, 142, 168), t)
    if st == "botanical":
        return _lerp_rgb((186, 148, 86), (48, 156, 172), t)
    return _lerp_rgb((218, 162, 82), (76, 188, 238), t)


def _pressure_to_rgb(val: float, sub_mode: str, style: str = "aqua", is_dark: bool = True) -> tuple[int, int, int]:
    hpa = val / 0.750062 if sub_mode == "mmhg" else (val / 0.02953 if sub_mode == "inhg" else val)
    st = _norm_style(style)
    if st == "sans":
        stops = (
            (995.0, (132, 138, 148) if is_dark else (76, 80, 86)),
            (1013.0, (176, 176, 170) if is_dark else (56, 56, 54)),
            (1028.0, (216, 78, 68) if is_dark else (189, 38, 30)),
        )
        return _eval_stops(hpa, stops)
    if st in ("serif", "botanical"):
        stops = (
            (996.0, (78, 128, 176)),
            (1013.0, (66, 152, 158)),
            (1028.0, (164, 102, 172)),
        )
        return _eval_stops(hpa, stops)
    stops = (
        (996.0, (82, 148, 242)),
        (1013.0, (84, 198, 212)),
        (1028.0, (176, 124, 248)),
    )
    return _eval_stops(hpa, stops)


def _pm25_to_eff_aqi(pm25: float) -> float:
    """Piecewise linear EPA PM2.5 (µg/m³) -> effective US AQI for smooth color ramps."""
    pts = (
        (0.0, 0.0),
        (12.0, 50.0),
        (35.5, 100.0),
        (55.5, 150.0),
        (150.5, 200.0),
        (250.5, 300.0),
        (500.0, 500.0),
    )
    v = max(0.0, float(pm25))
    if v >= pts[-1][0]:
        return pts[-1][1]
    for i in range(len(pts) - 1):
        x0, y0 = pts[i]
        x1, y1 = pts[i + 1]
        if v <= x1:
            return y0 + (v - x0) / max(0.001, x1 - x0) * (y1 - y0)
    return 500.0


def _aqi_to_rgb(val: float, sub_mode: str, style: str = "aqua", is_dark: bool = True) -> tuple[int, int, int]:
    aqi_v = _pm25_to_eff_aqi(val) if sub_mode == "pm25" else max(0.0, float(val))
    st = _norm_style(style)
    if st == "sans":
        stops = (
            (0.0, (148, 150, 144) if is_dark else (86, 86, 82)),
            (50.0, (156, 156, 146) if is_dark else (78, 82, 74)),
            (100.0, (206, 138, 66) if is_dark else (152, 82, 42)),
            (150.0, (220, 78, 66) if is_dark else (189, 38, 30)),
            (200.0, (192, 54, 92) if is_dark else (154, 24, 62)),
            (300.0, (158, 38, 68) if is_dark else (126, 20, 46)),
        )
        return _eval_stops(aqi_v, stops)
    if st == "serif":
        stops = (
            (0.0, (88, 154, 104)),
            (50.0, (124, 168, 92)),
            (100.0, (208, 164, 66)),
            (150.0, (206, 98, 56)),
            (200.0, (168, 72, 136)),
            (300.0, (132, 44, 62)),
        )
        return _eval_stops(aqi_v, stops)
    if st == "botanical":
        stops = (
            (0.0, (66, 174, 114)),
            (50.0, (118, 188, 88)),
            (100.0, (228, 184, 62)),
            (150.0, (224, 94, 58)),
            (200.0, (168, 76, 168)),
            (300.0, (142, 44, 68)),
        )
        return _eval_stops(aqi_v, stops)
    stops = (
        (0.0, (68, 202, 112)),
        (50.0, (174, 214, 72)),
        (100.0, (246, 198, 56)),
        (150.0, (244, 102, 54)),
        (200.0, (202, 74, 196)),
        (300.0, (168, 42, 78)),
    )
    return _eval_stops(aqi_v, stops)


@dataclass
class ChartMetrics:
    width: int
    height: int
    plot_x1: float
    plot_y1: float
    plot_x2: float
    plot_y2: float
    y_min: float
    y_max: float
    metric: str
    sub_mode: str
    unit: str
    points: list[HourlyPoint]
    values: list[float]
    now_hour: float | None = None
    aux_values: list[float] | None = None
    current_override: float | None = None
    curve_values: list[float] | None = None
    curve_mode: str = "auto"
    has_data: bool = True
    raw_values: list[float | None] | None = None
    next_hour_0: HourlyPoint | None = None

    def hour_to_x(self, hour_f: float) -> float:
        h = max(0.0, min(MAX_SCRUB_HOUR, float(hour_f)))
        return self.plot_x1 + (h / MAX_SCRUB_HOUR) * (self.plot_x2 - self.plot_x1)

    def x_to_hour(self, x: float) -> float:
        span = max(1.0, self.plot_x2 - self.plot_x1)
        frac = max(0.0, min(1.0, (float(x) - self.plot_x1) / span))
        return frac * MAX_SCRUB_HOUR

    def value_to_y(self, val: float) -> float:
        span = max(0.001, self.y_max - self.y_min)
        frac = (float(val) - self.y_min) / span
        frac = max(0.0, min(1.0, frac))
        return self.plot_y2 - frac * (self.plot_y2 - self.plot_y1)


def build_fallback_24h(fc: DayForecast) -> list[HourlyPoint]:
    """Ensure a complete 24-hour HourlyPoint series (0..23) even on cached/mock DayForecasts."""
    existing: dict[int, HourlyPoint] = {}
    for pt in getattr(fc, "hourly_24h", None) or []:
        if 0 <= int(pt.hour) <= 23:
            existing[int(pt.hour)] = pt

    if len(existing) >= 20:
        out: list[HourlyPoint] = []
        last_pt = existing[min(existing.keys())]
        for h in range(24):
            if h in existing:
                last_pt = existing[h]
                out.append(last_pt)
            else:
                out.append(
                    HourlyPoint(
                        hour=h,
                        time_label=f"{h:02d}:00",
                        temp_c=last_pt.temp_c,
                        feels_like_c=last_pt.feels_like_c,
                        weather_code=last_pt.weather_code,
                        icon=last_pt.icon,
                        desc=last_pt.desc,
                        rain_prob=last_pt.rain_prob,
                        rain_mm=last_pt.rain_mm,
                        wind_kmh=last_pt.wind_kmh,
                        wind_gust_kmh=last_pt.wind_gust_kmh,
                        wind_dir_deg=last_pt.wind_dir_deg,
                        humidity=last_pt.humidity,
                        uv_index=last_pt.uv_index,
                        dew_point_c=last_pt.dew_point_c,
                        visibility_km=last_pt.visibility_km,
                        pressure_hpa=last_pt.pressure_hpa,
                        us_aqi=last_pt.us_aqi,
                        eu_aqi=last_pt.eu_aqi,
                        pm2_5=last_pt.pm2_5,
                        pm10=last_pt.pm10,
                        no2=last_pt.no2,
                        ozone=last_pt.ozone,
                        so2=last_pt.so2,
                        co=last_pt.co,
                        us_aqi_pm2_5=last_pt.us_aqi_pm2_5,
                        us_aqi_pm10=last_pt.us_aqi_pm10,
                        us_aqi_no2=last_pt.us_aqi_no2,
                        us_aqi_ozone=last_pt.us_aqi_ozone,
                        us_aqi_so2=last_pt.us_aqi_so2,
                        us_aqi_co=last_pt.us_aqi_co,
                        is_day=bool(getattr(last_pt, "is_day", True)),
                    )
                )
        return out

    # Synthesize from key 4-slot anchors if available, otherwise diurnal cosine around min@05:00 & max@14:00
    t_min = float(fc.temp_min)
    t_max = float(fc.temp_max)
    anchors_t: list[tuple[int, float]] = []
    anchors_r: list[tuple[int, float]] = []
    for hr_s, t_val, _d, r_val in getattr(fc, "hourly_slots", None) or []:
        try:
            hh = int(str(hr_s).split(":", 1)[0])
        except Exception:
            continue
        anchors_t.append((hh, float(t_val)))
        anchors_r.append((hh, float(r_val)))

    def _interp_anchor(anchors: list[tuple[int, float]], hr: int, default: float) -> float:
        if not anchors:
            return default
        s_anc = sorted(anchors)
        if hr <= s_anc[0][0]:
            return s_anc[0][1]
        if hr >= s_anc[-1][0]:
            return s_anc[-1][1]
        for i in range(len(s_anc) - 1):
            h0, v0 = s_anc[i]
            h1, v1 = s_anc[i + 1]
            if h0 <= hr <= h1:
                u = (hr - h0) / max(1, h1 - h0)
                return v0 + (v1 - v0) * u
        return default

    avg_rain = float(fc.rain_sum_mm or 0.0) / 24.0
    base_wind = max(2.0, float(fc.wind_max_kmh or 8) * 0.65)
    uv_peak = max(0.0, float(getattr(fc, "uv_max", 0.0) or 4.0))

    # Determine sunrise/sunset hours for night icon/description synthesis when hourly_24h is missing.
    sr_h, ss_h = 6.0, 18.0
    sr_dt = getattr(fc, "sunrise_dt", None)
    ss_dt = getattr(fc, "sunset_dt", None)
    if sr_dt is not None and ss_dt is not None:
        sr_h = sr_dt.hour + sr_dt.minute / 60.0
        ss_h = ss_dt.hour + ss_dt.minute / 60.0
    else:
        for attr, default_h in (("sunrise", 6.0), ("sunset", 18.0)):
            raw_s = str(getattr(fc, attr, "") or "").strip()
            if ":" in raw_s:
                try:
                    hh_s, mm_s = raw_s.split(":", 1)
                    val_h = int(hh_s) + int(mm_s[:2]) / 60.0
                    if attr == "sunrise":
                        sr_h = val_h
                    else:
                        ss_h = val_h
                except ValueError:
                    if attr == "sunrise":
                        sr_h = default_h
                    else:
                        ss_h = default_h

    out = []
    for h in range(24):
        # Smooth diurnal temperature shape (coolest ~05:00, warmest ~14:00)
        phase = (h - 5.0) * math.pi / 9.0 if 5 <= h <= 14 else math.pi + (h - 14.0 if h > 14 else h + 10.0) * math.pi / 15.0
        diurnal = 0.5 * (1.0 - math.cos(phase))
        temp_c = t_min + (t_max - t_min) * diurnal
        if anchors_t:
            temp_c = 0.45 * temp_c + 0.55 * _interp_anchor(anchors_t, h, temp_c)
        r_prob = int(round(_interp_anchor(anchors_r, h, float(fc.rain_prob))))
        w_spd = round(base_wind * (0.75 + 0.45 * diurnal), 1)
        hum_v = max(40, min(95, int(round(82 - 22 * diurnal))))
        uv_curve = (math.sin((h - 6.0) * math.pi / 12.0) ** 1.35) if 6 <= h <= 18 else 0.0
        h_is_day = (sr_h <= float(h) < ss_h) if ss_h > sr_h else (float(h) >= sr_h or float(h) < ss_h)
        h_icon = fc.icon
        if not h_is_day:
            if fc.weather_code in (0, 1) or fc.icon == "sun":
                h_icon = "moon"
            elif fc.weather_code == 2 or fc.icon == "partly":
                h_icon = "partly_night"
        h_desc = weather_desc_for_lang(fc.weather_code, fc.desc, lang="vi", is_day=h_is_day)
        out.append(
            HourlyPoint(
                hour=h,
                time_label=f"{h:02d}:00",
                temp_c=round(temp_c, 1),
                feels_like_c=round(temp_c - 0.5, 1),
                weather_code=fc.weather_code,
                icon=h_icon,
                desc=h_desc,
                rain_prob=max(0, min(100, r_prob)),
                rain_mm=round(avg_rain * (1.5 if 12 <= h <= 19 else 0.7), 2),
                wind_kmh=w_spd,
                wind_gust_kmh=round(w_spd * 1.45, 1),
                wind_dir_deg=45,
                humidity=hum_v,
                uv_index=round(uv_peak * max(0.0, uv_curve), 1),
                dew_point_c=round(temp_c - (100.0 - hum_v) / 5.0, 1),
                visibility_km=7.5 if (fc.icon in ("rain", "storm") or r_prob >= 55) else 14.0,
                pressure_hpa=round(1014.0 + 1.6 * math.sin((h - 4.0) * math.pi / 12.0), 1),
                is_day=h_is_day,
            )
        )
    return out


def _smooth_temp_knots(values: list[float]) -> list[float]:
    """One-pass gentle interior smoothing ([0.18, 0.64, 0.18]) preserving endpoints and C/T extrema."""
    n = len(values)
    if n < 4:
        return [float(v) for v in values]
    min_idx = min(range(n), key=lambda i: values[i])
    max_idx = max(range(n), key=lambda i: values[i])
    keep = {0, n - 1, min_idx, max_idx}
    out = [float(v) for v in values]
    for i in range(1, n - 1):
        if i in keep:
            continue
        out[i] = 0.18 * float(values[i - 1]) + 0.64 * float(values[i]) + 0.18 * float(values[i + 1])
    return out


@lru_cache(maxsize=64)
def _natural_cubic_coeffs(vals: tuple[float, ...]) -> tuple[tuple[float, float, float, float], ...]:
    """C2-continuous natural cubic spline coefficients (a, b, c, d) on unit-spaced knots."""
    n = len(vals)
    if n < 2:
        return ()
    if n == 2:
        return ((vals[0], vals[1] - vals[0], 0.0, 0.0),)

    # Solve tridiagonal system for c_1 .. c_{n-2} with c_0 = c_{n-1} = 0 (h_i = 1)
    l_vec = [1.0] * n
    mu = [0.0] * n
    z = [0.0] * n
    for i in range(1, n - 1):
        alpha = 3.0 * (vals[i + 1] - 2.0 * vals[i] + vals[i - 1])
        l_i = 4.0 - mu[i - 1]
        l_vec[i] = l_i
        mu[i] = 1.0 / l_i
        z[i] = (alpha - z[i - 1]) / l_i

    c = [0.0] * n
    for j in range(n - 2, 0, -1):
        c[j] = z[j] - mu[j] * c[j + 1]

    coeffs: list[tuple[float, float, float, float]] = []
    for i in range(n - 1):
        a_i = vals[i]
        b_i = (vals[i + 1] - vals[i]) - (2.0 * c[i] + c[i + 1]) / 3.0
        d_i = (c[i + 1] - c[i]) / 3.0
        coeffs.append((a_i, b_i, c[i], d_i))
    return tuple(coeffs)


@lru_cache(maxsize=64)
def _pchip_coeffs(vals: tuple[float, ...]) -> tuple[tuple[float, float, float, float], ...]:
    """Fritsch-Carlson Monotone Cubic Hermite (PCHIP) spline on unit-spaced knots (zero overshoot)."""
    n = len(vals)
    if n < 2:
        return ()
    if n == 2:
        return ((vals[0], vals[1] - vals[0], 0.0, 0.0),)

    deltas = [vals[i + 1] - vals[i] for i in range(n - 1)]
    slopes = [0.0] * n
    for k in range(1, n - 1):
        d0, d1 = deltas[k - 1], deltas[k]
        if d0 * d1 > 0.0:
            slopes[k] = (2.0 * d0 * d1) / (d0 + d1)

    def _edge_slope(d0: float, d1: float) -> float:
        d = (3.0 * d0 - d1) * 0.5
        if d * d0 <= 0.0:
            return 0.0
        if (d0 * d1 <= 0.0) and (abs(d) > 3.0 * abs(d0)):
            return 3.0 * d0
        return d

    slopes[0] = _edge_slope(deltas[0], deltas[1])
    slopes[-1] = _edge_slope(deltas[-1], deltas[-2])

    coeffs: list[tuple[float, float, float, float]] = []
    for k in range(n - 1):
        y0, y1 = vals[k], vals[k + 1]
        m0, m1 = slopes[k], slopes[k + 1]
        c_k = 3.0 * (y1 - y0) - 2.0 * m0 - m1
        d_k = 2.0 * (y0 - y1) + m0 + m1
        coeffs.append((y0, m0, c_k, d_k))
    return tuple(coeffs)


def _metric_val_from_point(pt: HourlyPoint | None, metric: str, sub_mode: str, unit: str) -> float | None:
    """Extract the scalar metric value from an HourlyPoint without coercing None to 0."""
    if pt is None:
        return None
    if metric == "temp":
        raw = pt.feels_like_c if sub_mode == "feels" else pt.temp_c
        return None if raw is None else (_c_to_f(float(raw)) if unit == "F" else float(raw))
    if metric == "aqi":
        raw = pt.pm2_5 if sub_mode == "pm25" else pt.us_aqi
        return None if raw is None else max(0.0, float(raw))
    if metric == "uv":
        raw = pt.uv_index
        return None if raw is None else max(0.0, float(raw))
    if metric == "rain":
        raw = float(pt.rain_prob) if sub_mode == "prob" else pt.rain_mm
        return None if raw is None else max(0.0, float(raw))
    if metric == "wind":
        raw = pt.wind_gust_kmh if sub_mode == "gust" else pt.wind_kmh
        return None if raw is None else max(0.0, float(raw))
    if metric == "humidity":
        if sub_mode == "dew":
            raw = pt.dew_point_c
            return None if raw is None else (_c_to_f(float(raw)) if unit == "F" else float(raw))
        raw = pt.humidity
        return None if raw is None else max(0.0, min(100.0, float(raw)))
    if metric == "visibility":
        raw = pt.visibility_km
        return None if raw is None else max(0.0, float(raw))
    if metric == "pressure":
        raw = pt.pressure_hpa
        if raw is None:
            return None
        hp = float(raw)
        if sub_mode == "mmhg":
            return round(hp * 0.750062, 1)
        if sub_mode == "inhg":
            return round(hp * 0.02953, 2)
        return hp
    return None


def sample_series(
    values: list[float],
    hour_f: float,
    min_val: float | None = None,
    max_val: float | None = None,
    mode: str = "auto",
    next_val: float | None = None,
) -> float:
    """Smooth spline interpolation across 24 hourly points (optionally extended to hour 24)."""
    if next_val is not None and math.isfinite(float(next_val)):
        vals_t = tuple(float(v) for v in values) + (float(next_val),)
    else:
        vals_t = tuple(float(v) for v in values)
    n = len(vals_t)
    if n == 0:
        return 0.0
    if n == 1:
        return vals_t[0]

    x = max(0.0, min(float(n - 1), float(hour_f)))
    i = min(n - 2, int(math.floor(x)))
    t = x - i

    use_pchip = mode == "pchip" or (mode == "auto" and min_val is not None)
    coeffs = _pchip_coeffs(vals_t) if use_pchip else _natural_cubic_coeffs(vals_t)
    a, b, c, d = coeffs[i]
    v = a + t * (b + t * (c + t * d))

    if min_val is not None:
        v = max(min_val, v)
    if max_val is not None:
        v = min(max_val, v)
    return v


def _normalize_hour_for_label(hour_f: float) -> float:
    """Normalize fractional hour, wrapping >= 24.0 for midnight rollover while keeping 23:00..23:59 intact."""
    raw_h = float(hour_f)
    if not math.isfinite(raw_h):
        return 0.0
    if raw_h >= 24.0:
        return raw_h % 24.0
    return max(0.0, min(MAX_SCRUB_HOUR, raw_h))


def _format_hour_label(hour_f: float, exact_now_hour: float | None = None) -> str:
    h_norm = _normalize_hour_for_label(hour_f)
    if exact_now_hour is not None and math.isfinite(float(exact_now_hour)):
        now_norm = _normalize_hour_for_label(exact_now_hour)
        if abs(h_norm - now_norm) < 0.04:
            total_now_mins = int(round((now_norm % 24.0) * 60.0)) % 1440
            return f"{total_now_mins // 60:02d}:{total_now_mins % 60:02d}"
    total_mins = int(round(h_norm * 60.0)) % 1440
    return f"{total_mins // 60:02d}:{total_mins % 60:02d}"


def _sample_optional_series(
    pts: list[HourlyPoint],
    attr: str,
    h_interp: float,
    next_pt: HourlyPoint | None = None,
) -> float | None:
    """Interpolate an optional hourly attribute without ever coercing missing None values to 0.

    When `next_pt` provides a valid (non-None) value for `attr`, smoothly interpolates
    from hour 23 toward hour 24 (`next_pt`). When absent/None, holds steady at hour 23.
    """
    raw = [getattr(p, attr, None) for p in pts]
    if next_pt is not None:
        nv = getattr(next_pt, attr, None)
        if nv is not None:
            raw.append(nv)
    if all(v is None for v in raw):
        return None
    if all(v is not None for v in raw):
        seq = [float(v) for v in raw]
        return max(0.0, sample_series(seq, h_interp, min_val=0.0, mode="pchip"))
    n = len(raw)
    if n == 0:
        return None
    idx_f = max(0.0, min(float(n - 1), float(h_interp)))
    # Find nearest valid left and right samples; only interpolate across small gaps (<= 2 hours).
    lo_idx = int(math.floor(idx_f))
    hi_idx = int(math.ceil(idx_f))
    if raw[lo_idx] is not None and raw[hi_idx] is not None:
        if lo_idx == hi_idx:
            return max(0.0, float(raw[lo_idx]))
        t = idx_f - lo_idx
        return max(0.0, float(raw[lo_idx]) * (1.0 - t) + float(raw[hi_idx]) * t)
    left_i: int | None = None
    for i in range(lo_idx, -1, -1):
        if raw[i] is not None:
            left_i = i
            break
    right_i: int | None = None
    for i in range(hi_idx, n):
        if raw[i] is not None:
            right_i = i
            break
    if left_i is not None and right_i is not None and (right_i - left_i) <= 2:
        t = (idx_f - left_i) / float(right_i - left_i)
        return max(0.0, float(raw[left_i]) * (1.0 - t) + float(raw[right_i]) * t)
    if left_i is not None and (idx_f - left_i) <= 0.5:
        return max(0.0, float(raw[left_i]))
    if right_i is not None and (right_i - idx_f) <= 0.5:
        return max(0.0, float(raw[right_i]))
    return None


def sample_point_at_hour(metrics: ChartMetrics, hour_f: float, lang: str | None = None) -> dict[str, Any]:
    """Compute interpolated hero values and scrubber coordinates for any fractional hour (00:00..23:59)."""
    # Compare raw/normalized hour against now_hour across full [0.0, MAX_SCRUB_HOUR].
    h_label = _normalize_hour_for_label(hour_f)
    now_h = (
        _normalize_hour_for_label(metrics.now_hour)
        if (metrics.now_hour is not None and math.isfinite(float(metrics.now_hour)))
        else None
    )
    h = max(0.0, min(MAX_SCRUB_HOUR, h_label))
    pts = metrics.points
    next_pt = metrics.next_hour_0
    if next_pt is not None and h >= 23.5:
        nearest = next_pt
    else:
        nearest = pts[min(len(pts) - 1, max(0, int(round(h))))]

    def _next_num(attr: str) -> float | None:
        if next_pt is None:
            return None
        val = getattr(next_pt, attr, None)
        if val is None:
            return None
        fv = float(val)
        return fv if math.isfinite(fv) else None

    temps_c = [p.temp_c for p in pts]
    feels_c = [p.feels_like_c for p in pts]
    rains_mm = [p.rain_mm for p in pts]
    rains_prob = [float(p.rain_prob) for p in pts]
    winds = [p.wind_kmh for p in pts]
    gusts = [p.wind_gust_kmh for p in pts]
    hums = [float(p.humidity) for p in pts]
    uvs = [float(p.uv_index) for p in pts]
    dews_c = [float(p.dew_point_c) for p in pts]
    viss = [float(p.visibility_km) for p in pts]
    presss = [float(p.pressure_hpa) for p in pts]
    has_aqi = any(
        (getattr(p, "us_aqi", None) is not None or getattr(p, "pm2_5", None) is not None)
        for p in pts
    )

    val_floor = (
        0.0
        if (
            metrics.metric in ("rain", "wind", "uv", "visibility", "aqi")
            or (metrics.metric == "humidity" and metrics.sub_mode != "dew")
        )
        else None
    )
    val_ceil = (
        100.0
        if (
            (metrics.metric == "rain" and metrics.sub_mode == "prob")
            or (metrics.metric == "humidity" and metrics.sub_mode != "dew")
        )
        else None
    )
    is_at_now = now_h is not None and abs(h_label - now_h) < 0.04
    next_metric_v = _metric_val_from_point(next_pt, metrics.metric, metrics.sub_mode, metrics.unit)

    cur_val: float | None
    if is_at_now and metrics.current_override is not None:
        cur_val = float(metrics.current_override)
    elif not metrics.has_data:
        cur_val = None
    elif metrics.metric == "aqi" and metrics.raw_values is not None and any(v is None for v in metrics.raw_values):
        attr_m = "pm2_5" if metrics.sub_mode == "pm25" else "us_aqi"
        cur_val = _sample_optional_series(pts, attr_m, h, next_pt=next_pt)
    elif not metrics.values:
        cur_val = None
    else:
        cur_val = sample_series(
            metrics.values,
            h,
            min_val=val_floor,
            max_val=val_ceil,
            mode=metrics.curve_mode,
            next_val=next_metric_v,
        )

    c_vals = metrics.curve_values if metrics.curve_values is not None else metrics.values
    if metrics.has_data and metrics.metric == "aqi" and metrics.raw_values is not None and any(v is None for v in metrics.raw_values):
        scrubber_y = metrics.value_to_y(cur_val) if cur_val is not None else metrics.plot_y2
    elif metrics.has_data and c_vals:
        curve_val = sample_series(
            c_vals,
            h,
            min_val=val_floor,
            max_val=val_ceil,
            mode=metrics.curve_mode,
            next_val=next_metric_v,
        )
        scrubber_y = metrics.value_to_y(curve_val)
    else:
        scrubber_y = metrics.plot_y2

    t_c = sample_series(temps_c, h, mode="spline", next_val=_next_num("temp_c"))
    f_c = sample_series(feels_c, h, mode="spline", next_val=_next_num("feels_like_c"))
    d_c = sample_series(dews_c, h, mode="spline", next_val=_next_num("dew_point_c"))
    if metrics.unit == "F":
        t_disp = round(_c_to_f(t_c))
        f_disp = round(_c_to_f(f_c))
        d_disp = round(_c_to_f(d_c))
    else:
        t_disp = round(t_c)
        f_disp = round(f_c)
        d_disp = round(d_c)

    if is_at_now and metrics.current_override is not None:
        if metrics.metric == "temp":
            if metrics.sub_mode == "feels":
                f_disp = int(round(cur_val))
            else:
                t_disp = int(round(cur_val))
        elif metrics.metric == "humidity" and metrics.sub_mode == "dew":
            d_disp = int(round(cur_val))

    next_press = _next_num("pressure_hpa")
    press_hpa = round(sample_series(presss, h, mode="spline", next_val=next_press), 1)
    if h >= 1.5:
        press_ref = sample_series(presss, max(0.0, h - 3.0), mode="spline", next_val=next_press)
        press_delta = round(press_hpa - press_ref, 1)
    else:
        press_ref = sample_series(presss, min(MAX_SCRUB_HOUR, h + 3.0), mode="spline", next_val=next_press)
        press_delta = round(press_ref - press_hpa, 1)

    us_aqi_v: int | None = None
    eu_aqi_v: int | None = None
    pm25_v: float | None = None
    pm10_v: float | None = None
    no2_v: float | None = None
    ozone_v: float | None = None
    so2_v: float | None = None
    co_v: float | None = None
    us_aqi_pm25_v: int | None = None
    us_aqi_pm10_v: int | None = None
    us_aqi_no2_v: int | None = None
    us_aqi_ozone_v: int | None = None
    us_aqi_so2_v: int | None = None
    us_aqi_co_v: int | None = None
    if has_aqi:
        def _interp_opt_flt(attr: str) -> float | None:
            val = _sample_optional_series(pts, attr, h, next_pt=next_pt)
            return None if val is None else max(0.0, round(val, 1))

        def _interp_opt_int(attr: str) -> int | None:
            val = _sample_optional_series(pts, attr, h, next_pt=next_pt)
            return None if val is None else max(0, int(round(val)))

        us_aqi_v = _interp_opt_int("us_aqi")
        eu_aqi_v = _interp_opt_int("eu_aqi")
        pm25_v = _interp_opt_flt("pm2_5")
        pm10_v = _interp_opt_flt("pm10")
        no2_v = _interp_opt_flt("no2")
        ozone_v = _interp_opt_flt("ozone")
        so2_v = _interp_opt_flt("so2")
        co_v = _interp_opt_flt("co")
        us_aqi_pm25_v = _interp_opt_int("us_aqi_pm2_5")
        us_aqi_pm10_v = _interp_opt_int("us_aqi_pm10")
        us_aqi_no2_v = _interp_opt_int("us_aqi_no2")
        us_aqi_ozone_v = _interp_opt_int("us_aqi_ozone")
        us_aqi_so2_v = _interp_opt_int("us_aqi_so2")
        us_aqi_co_v = _interp_opt_int("us_aqi_co")

    pt_is_day = bool(getattr(nearest, "is_day", True)) and nearest.icon not in ("moon", "partly_night")
    if lang is not None:
        desc_out = weather_desc_for_lang(nearest.weather_code, nearest.desc, lang=lang, is_day=pt_is_day)
    elif (not pt_is_day) and (nearest.desc or "").strip() == "Nắng nhẹ":
        desc_out = weather_desc_for_lang(nearest.weather_code, nearest.desc, lang="vi", is_day=False)
    else:
        desc_out = nearest.desc

    return {
        "hour_f": h_label,
        "time_str": _format_hour_label(h_label, now_h),
        "is_now": is_at_now,
        "is_day": pt_is_day,
        "x": metrics.hour_to_x(h_label),
        "y": scrubber_y,
        "value": cur_val,
        "temp_display": t_disp,
        "feels_display": f_disp,
        "dew_point_display": d_disp,
        "rain_prob": int(round(sample_series(rains_prob, h, 0.0, 100.0, mode="pchip", next_val=_next_num("rain_prob")))),
        "rain_mm": round(sample_series(rains_mm, h, 0.0, mode="pchip", next_val=_next_num("rain_mm")), 1),
        "wind_kmh": int(round(sample_series(winds, h, 0.0, mode="pchip", next_val=_next_num("wind_kmh")))),
        "wind_gust_kmh": int(round(sample_series(gusts, h, 0.0, mode="pchip", next_val=_next_num("wind_gust_kmh")))),
        "wind_dir_deg": nearest.wind_dir_deg,
        "humidity": int(round(sample_series(hums, h, 0.0, 100.0, mode="pchip", next_val=_next_num("humidity")))),
        "uv_index": round(sample_series(uvs, h, 0.0, mode="pchip", next_val=_next_num("uv_index")), 1),
        "visibility_km": round(sample_series(viss, h, 0.0, mode="pchip", next_val=_next_num("visibility_km")), 1),
        "pressure_hpa": press_hpa,
        "pressure_mmhg": round(press_hpa * 0.750062, 1),
        "pressure_inhg": round(press_hpa * 0.02953, 2),
        "pressure_delta_3h": press_delta,
        "has_aqi": has_aqi,
        "us_aqi": us_aqi_v,
        "eu_aqi": eu_aqi_v,
        "pm2_5": pm25_v,
        "pm10": pm10_v,
        "no2": no2_v,
        "ozone": ozone_v,
        "so2": so2_v,
        "co": co_v,
        "us_aqi_pm2_5": us_aqi_pm25_v,
        "us_aqi_pm10": us_aqi_pm10_v,
        "us_aqi_no2": us_aqi_no2_v,
        "us_aqi_ozone": us_aqi_ozone_v,
        "us_aqi_so2": us_aqi_so2_v,
        "us_aqi_co": us_aqi_co_v,
        "icon": nearest.icon,
        "weather_code": nearest.weather_code,
        "desc": desc_out,
    }


def _compute_y_axis(values: list[float], metric: str, sub_mode: str, unit: str) -> tuple[float, float, list[float]]:
    lo = min(values) if values else 0.0
    hi = max(values) if values else 1.0

    if metric == "rain":
        if sub_mode == "prob":
            return 0.0, 100.0, [0.0, 25.0, 50.0, 75.0, 100.0]
        raw_hi = max(2.0, hi * 1.2)
        step = 0.5 if raw_hi <= 2.5 else (1.0 if raw_hi <= 6.0 else (2.0 if raw_hi <= 12.0 else (5.0 if raw_hi <= 25.0 else 10.0)))
        y_max = math.ceil(raw_hi / step) * step
        ticks = [round(i * step, 2) for i in range(int(round(y_max / step)) + 1)]
        if len(ticks) > 6:
            ticks = ticks[::2]
            if ticks[-1] < y_max:
                ticks.append(y_max)
        return 0.0, y_max, ticks

    if metric == "wind":
        raw_hi = max(16.0, hi * 1.22)
        step = 5.0 if raw_hi <= 25.0 else (10.0 if raw_hi <= 60.0 else 15.0)
        y_max = math.ceil(raw_hi / step) * step
        ticks = [i * step for i in range(int(round(y_max / step)) + 1)]
        return 0.0, y_max, ticks

    if metric == "aqi":
        if sub_mode == "pm25":
            raw_hi = max(50.0, hi * 1.18)
            step = 10.0 if raw_hi <= 60.0 else (20.0 if raw_hi <= 120.0 else (25.0 if raw_hi <= 160.0 else 50.0))
            y_max = math.ceil(raw_hi / step) * step
            ticks = [i * step for i in range(int(round(y_max / step)) + 1)]
            if len(ticks) > 6:
                ticks = ticks[::2]
                if ticks[-1] < y_max:
                    ticks.append(y_max)
            return 0.0, y_max, ticks
        raw_hi = max(150.0, hi * 1.15)
        step = 50.0 if raw_hi <= 350.0 else 100.0
        y_max = math.ceil(raw_hi / step) * step
        ticks = [i * step for i in range(int(round(y_max / step)) + 1)]
        return 0.0, y_max, ticks

    if metric == "uv":
        raw_hi = max(11.0, hi * 1.15)
        step = 3.0
        y_max = math.ceil(raw_hi / step) * step
        ticks = [i * step for i in range(int(round(y_max / step)) + 1)]
        return 0.0, y_max, ticks

    if metric == "humidity" and sub_mode != "dew":
        return 0.0, 100.0, [0.0, 25.0, 50.0, 75.0, 100.0]

    if metric == "visibility":
        raw_hi = max(10.0, hi * 1.15)
        step = 5.0 if raw_hi <= 25.0 else 10.0
        y_max = math.ceil(raw_hi / step) * step
        ticks = [i * step for i in range(int(round(y_max / step)) + 1)]
        return 0.0, y_max, ticks

    if metric == "pressure":
        if sub_mode == "inhg":
            step = 0.2
            pad = max(0.12, (hi - lo) * 0.35)
        elif sub_mode == "mmhg":
            step = 3.0
            pad = max(2.0, (hi - lo) * 0.35)
        else:
            step = 4.0
            pad = max(2.5, (hi - lo) * 0.35)
        y_min = math.floor((lo - pad) / step) * step
        y_max = math.ceil((hi + pad) / step) * step
        while int(round((y_max - y_min) / step)) < 4:
            y_min -= step
            y_max += step
        n_st = int(round((y_max - y_min) / step))
        if n_st > 7:
            step = step * 2.0
            y_min = math.floor((lo - pad) / step) * step
            y_max = math.ceil((hi + pad) / step) * step
            n_st = int(round((y_max - y_min) / step))
        ticks = [round(y_min + i * step, 2) for i in range(n_st + 1)]
        return y_min, y_max, ticks

    # Temperature: crisp 3° steps (°C) or 5°/10° steps (°F), including floor <= min
    step = 10.0 if unit == "F" else 3.0
    pad_lo = max(2.0 if unit == "C" else 4.0, (hi - lo) * 0.28)
    pad_hi = max(3.0 if unit == "C" else 6.0, (hi - lo) * 0.28)
    if unit == "C" and lo >= 0.0 and lo < 18.0:
        y_min = 0.0
    else:
        y_min = math.floor((lo - pad_lo) / step) * step
    y_max = math.ceil((hi + pad_hi) / step) * step
    if y_max <= y_min:
        y_max = y_min + step * 4
    n_steps = int(round((y_max - y_min) / step))
    if n_steps > 9:
        step = step * 2.0
        y_min = math.floor((lo - pad_lo) / step) * step
        y_max = math.ceil((hi + pad_hi) / step) * step
        n_steps = int(round((y_max - y_min) / step))
    ticks = [y_min + i * step for i in range(n_steps + 1)]
    return y_min, y_max, ticks


def uv_advice_for_value(uv: float, lang: str = "vi") -> tuple[str, str]:
    """Return (severity, advice) for a given UV index according to WHO sun-safety tiers."""
    is_en = (lang or "vi").strip().lower() == "en"
    v = float(uv)
    if v >= 11.0:
        return (
            "extreme",
            "Extreme UV! Avoid sun, stay shaded & wear SPF 50+."
            if is_en
            else "Tránh nắng trực tiếp, ở nơi râm mát & bôi SPF 50+.",
        )
    if v >= 8.0:
        return (
            "very_high",
            "Very high UV! Limit sun, use SPF 50+, hat & glasses."
            if is_en
            else "Bỏng nắng nhanh! Giảm nắng, dùng SPF 50+, mũ & kính.",
        )
    if v >= 6.0:
        return (
            "high",
            "Harmful to skin/eyes: seek shade & use SPF 30+."
            if is_en
            else "Hại da & mắt: che chắn, tìm bóng râm & bôi SPF 30+.",
        )
    if v >= 3.0:
        return (
            "caution",
            "Wear sunglasses & SPF 30+ sunscreen outdoors."
            if is_en
            else "Nên đeo kính râm & bôi SPF 30+ khi ra ngoài trời.",
        )
    return (
        "safe",
        "Low UV risk, safe for normal outdoor activities."
        if is_en
        else "Tia UV mức thấp, an toàn cho hoạt động ngoài trời.",
    )


def analyze_uv_harm_window(
    points: list[HourlyPoint],
    lang: str = "vi",
    *,
    next_hour_0: HourlyPoint | None = None,
) -> dict[str, Any]:
    """Detect daily peak UV and continuous time intervals where UV poses sun-damage risk (>=3 / >=6)."""
    if not points:
        sev, adv = uv_advice_for_value(0.0, lang=lang)
        return {
            "peak_uv": 0.0,
            "peak_hour": 12.0,
            "caution_range": None,
            "high_range": None,
            "harm_range": None,
            "severity": sev,
            "window_str": "",
            "caution_str": "",
            "advice": adv,
        }

    uv_vals = [max(0.0, float(getattr(p, "uv_index", 0.0) or 0.0)) for p in points]
    next_uv_raw = getattr(next_hour_0, "uv_index", None) if next_hour_0 is not None else None
    next_uv = max(0.0, float(next_uv_raw)) if next_uv_raw is not None else None
    peak_v = -1.0
    peak_h = 12.0
    caut_pts: list[float] = []
    high_pts: list[float] = []

    sample_hours = [k * 0.25 for k in range(96)] + [MAX_SCRUB_HOUR]
    for hf in sample_hours:
        v = sample_series(uv_vals, hf, min_val=0.0, mode="pchip", next_val=next_uv)
        if v > peak_v:
            peak_v = v
            peak_h = hf
        if v >= 3.0:
            caut_pts.append(hf)
        if v >= 6.0:
            high_pts.append(hf)

    def _span(hours_list: list[float]) -> tuple[float, float] | None:
        if not hours_list:
            return None
        s_h, e_h = hours_list[0], hours_list[-1]
        if e_h <= s_h:
            s_h = max(0.0, s_h - 0.25)
            e_h = min(MAX_SCRUB_HOUR, e_h + 0.25)
        return (s_h, e_h)

    caution_range = _span(caut_pts)
    high_range = _span(high_pts)
    peak_uv = round(max(0.0, peak_v), 1)
    harm_range = high_range if (peak_uv >= 6.0 and high_range is not None) else caution_range
    sev, advice = uv_advice_for_value(peak_uv, lang=lang)

    def _fmt_rng(rng: tuple[float, float] | None) -> str:
        if rng is None:
            return ""
        return f"{_format_hour_label(rng[0])}–{_format_hour_label(rng[1])}"

    return {
        "peak_uv": peak_uv,
        "peak_hour": peak_h,
        "caution_range": caution_range,
        "high_range": high_range,
        "harm_range": harm_range,
        "severity": sev,
        "window_str": _fmt_rng(harm_range),
        "caution_str": _fmt_rng(caution_range),
        "advice": advice,
    }


def analyze_aqi_harm_window(
    points: list[HourlyPoint],
    sub_mode: str = "us_aqi",
    lang: str = "vi",
    *,
    next_hour_0: HourlyPoint | None = None,
) -> dict[str, Any]:
    """Detect intervals where US AQI or PM2.5 poses health sensitivity risk.

    Missing None values are never coerced to 0; when no valid values exist, peak_val is None.
    """
    del lang  # reserved for future localization extensions
    if not points:
        return {
            "has_data": False,
            "peak_val": None,
            "caution_range": None,
            "high_range": None,
            "harm_range": None,
            "is_high": False,
            "window_str": "",
        }
    is_pm = sub_mode == "pm25"
    attr = "pm2_5" if is_pm else "us_aqi"
    raw_vals = [getattr(p, attr, None) for p in points]
    if all(v is None for v in raw_vals):
        return {
            "has_data": False,
            "peak_val": None,
            "caution_range": None,
            "high_range": None,
            "harm_range": None,
            "is_high": False,
            "window_str": "",
        }

    caut_thr = 35.5 if is_pm else 101.0
    high_thr = 55.5 if is_pm else 151.0

    next_raw = getattr(next_hour_0, attr, None) if next_hour_0 is not None else None
    next_v = max(0.0, float(next_raw)) if next_raw is not None else None

    all_present = all(v is not None for v in raw_vals)
    full_vals = [max(0.0, float(v)) for v in raw_vals] if all_present else []
    peak_v = -1.0
    caut_pts: list[float] = []
    high_pts: list[float] = []
    sample_hours = [k * 0.25 for k in range(96)] + [MAX_SCRUB_HOUR]
    for hf in sample_hours:
        if all_present:
            v = sample_series(full_vals, hf, min_val=0.0, mode="pchip", next_val=next_v)
        else:
            v_opt = _sample_optional_series(points, attr, hf, next_pt=next_hour_0)
            if v_opt is None:
                continue
            v = v_opt
        if v > peak_v:
            peak_v = v
        if v >= caut_thr:
            caut_pts.append(hf)
        if v >= high_thr:
            high_pts.append(hf)

    def _span(hs: list[float]) -> tuple[float, float] | None:
        if not hs:
            return None
        s_h, e_h = hs[0], hs[-1]
        if e_h <= s_h:
            s_h = max(0.0, s_h - 0.25)
            e_h = min(MAX_SCRUB_HOUR, e_h + 0.25)
        return (s_h, e_h)

    caution_range = _span(caut_pts)
    high_range = _span(high_pts)
    if peak_v < 0.0:
        return {
            "has_data": False,
            "peak_val": None,
            "caution_range": None,
            "high_range": None,
            "harm_range": None,
            "is_high": False,
            "window_str": "",
        }
    peak_out = round(max(0.0, peak_v), 1 if is_pm else 0)
    is_high = peak_v >= high_thr
    harm_range = high_range if (is_high and high_range is not None) else caution_range
    win_str = f"{_format_hour_label(harm_range[0])}–{_format_hour_label(harm_range[1])}" if harm_range else ""
    return {
        "has_data": True,
        "peak_val": peak_out,
        "caution_range": caution_range,
        "high_range": high_range,
        "harm_range": harm_range,
        "is_high": is_high,
        "window_str": win_str,
    }


def _interp_breakpoints(val: float, pts: tuple[tuple[float, float], ...]) -> float:
    v = max(0.0, float(val))
    if v >= pts[-1][0]:
        return pts[-1][1]
    for i in range(len(pts) - 1):
        x0, y0 = pts[i]
        x1, y1 = pts[i + 1]
        if v <= x1:
            return y0 + (v - x0) / max(0.001, x1 - x0) * (y1 - y0)
    return pts[-1][1]


_POLLUTANT_BPS: dict[str, tuple[tuple[float, float], ...]] = {
    "pm10": ((0.0, 0.0), (54.0, 50.0), (154.0, 100.0), (254.0, 150.0), (354.0, 200.0), (424.0, 300.0), (604.0, 500.0)),
    "o3": ((0.0, 0.0), (106.0, 50.0), (138.0, 100.0), (167.0, 150.0), (206.0, 200.0), (392.0, 300.0), (700.0, 500.0)),
    "no2": ((0.0, 0.0), (100.0, 50.0), (188.0, 100.0), (677.0, 150.0), (1220.0, 200.0), (2350.0, 300.0), (3850.0, 500.0)),
    "so2": ((0.0, 0.0), (92.0, 50.0), (196.0, 100.0), (485.0, 150.0), (796.0, 200.0), (1582.0, 300.0), (2630.0, 500.0)),
    "co": ((0.0, 0.0), (5038.0, 50.0), (10763.0, 100.0), (14198.0, 150.0), (17633.0, 200.0), (34808.0, 300.0), (57708.0, 500.0)),
}


_CANONICAL_POLLUTANT_KEYS: tuple[str, ...] = ("pm2_5", "pm10", "o3", "no2", "so2", "co")


def aqi_health_advisory(
    us_aqi: float | None,
    pollutants: dict[str, tuple[float | None, int | None]] | None,
    *,
    lang: str = "vi",
    is_dragging: bool = False,
    time_str: str = "",
    harm_window_str: str = "",
    aqi_source: str = "cams",
    pollutants_source: str | None = None,
) -> dict[str, Any]:
    """Build concise AQI health warning, Top 3 pollutants, and full 6-pollutant table.

    Strictly separates WAQI station AQI from CAMS pollutant concentrations: when
    aqi_source and pollutants_source differ, pollutants are never ranked or used to
    infer culprits for the AQI value (`top_pollutants` and `dominant_keys` are empty,
    while `all_pollutants` keeps all 6 entries tagged with `source` and `rank=None`).
    Missing None values are never coerced to 0.
    """
    is_en = (lang or "vi").strip().lower() == "en"
    src_aqi = (aqi_source or "cams").strip().lower()
    src_pol = (pollutants_source if pollutants_source is not None else src_aqi).strip().lower()

    names = {
        "pm2_5": ("Fine dust PM2.5", "PM2.5") if is_en else ("Bụi mịn PM2.5", "PM2.5"),
        "pm10": ("Coarse dust PM10", "PM10") if is_en else ("Bụi PM10", "PM10"),
        "o3": ("Ozone O₃", "O₃") if is_en else ("Khí O₃ (Ozone)", "O₃"),
        "no2": ("NO₂ gas", "NO₂") if is_en else ("Khí NO₂", "NO₂"),
        "so2": ("SO₂ gas", "SO₂") if is_en else ("Khí SO₂", "SO₂"),
        "co": ("CO gas", "CO") if is_en else ("Khí CO", "CO"),
    }

    def _unit_and_conc(key: str, val: float | None) -> tuple[float | None, str, str, str]:
        if val is None or isinstance(val, bool):
            return (None, "--", "--", "µg/m³")
        try:
            fv = float(val)
        except (TypeError, ValueError):
            return (None, "--", "--", "µg/m³")
        if not math.isfinite(fv) or fv < 0.0:
            return (None, "--", "--", "µg/m³")
        if key == "co" and fv >= 1000.0:
            num_s = f"{fv / 1000.0:.2f}"
            return (fv, f"{num_s} mg/m³", num_s, "mg/m³")
        if key == "co":
            num_s = f"{fv:.0f}"
            return (fv, f"{num_s} µg/m³", num_s, "µg/m³")
        num_s = f"{fv:.1f}" if fv < 100.0 else f"{fv:.0f}"
        return (fv, f"{num_s} µg/m³", num_s, "µg/m³")

    def _build_all_pollutants(rank_enabled: bool) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Build (ranked_available_entries, all_6_entries) without coercing None to 0."""
        entries: list[dict[str, Any]] = []
        for idx, key in enumerate(_CANONICAL_POLLUTANT_KEYS):
            raw_pair = pollutants.get(key, (None, None)) if pollutants else (None, None)
            raw_conc, raw_sub = raw_pair
            conc_val, conc_str, num_str, unit_s = _unit_and_conc(key, raw_conc)
            sub_val: int | None = None
            eff_sort: float | None = None
            if raw_sub is not None and not isinstance(raw_sub, bool):
                try:
                    sub_f = float(raw_sub)
                    if math.isfinite(sub_f) and sub_f >= 0.0:
                        eff_sort = sub_f
                        sub_val = int(round(sub_f))
                except (TypeError, ValueError):
                    sub_val = None
            if eff_sort is None and conc_val is not None:
                eff_est = _pm25_to_eff_aqi(conc_val) if key == "pm2_5" else _interp_breakpoints(conc_val, _POLLUTANT_BPS[key])
                eff_sort = max(0.0, float(eff_est))
                sub_val = int(round(eff_sort))
            full_n, short_n = names[key]
            entries.append(
                {
                    "key": key,
                    "full_name": full_n,
                    "short_name": short_n,
                    "conc_val": conc_val,
                    "conc_str": conc_str,
                    "_num_str": num_str,
                    "unit": unit_s,
                    "sub_aqi": sub_val,
                    "is_top3": False,
                    "rank": None,
                    "source": src_pol if (conc_val is not None or sub_val is not None) else "",
                    "_eff": eff_sort,
                    "_has_conc": conc_val is not None,
                    "_order": idx,
                }
            )
        if rank_enabled:
            available = [e for e in entries if e["_eff"] is not None]
            missing = [e for e in entries if e["_eff"] is None]
            available.sort(key=lambda e: (-float(e["_eff"]), not e["_has_conc"], e["_order"]))
            for r_i, item in enumerate(available, start=1):
                item["rank"] = r_i
                item["is_top3"] = r_i <= 3
            ordered = available + missing
        else:
            available = []
            ordered = entries

        clean_all = [
            {
                "key": e["key"],
                "full_name": e["full_name"],
                "short_name": e["short_name"],
                "conc_val": e["conc_val"],
                "conc_str": e["conc_str"],
                "unit": e["unit"],
                "sub_aqi": e["sub_aqi"],
                "is_top3": e["is_top3"],
                "rank": e["rank"],
                "source": e["source"],
            }
            for e in ordered
        ]
        return available, clean_all

    def _nodata_response() -> dict[str, Any]:
        _avail, all_p = _build_all_pollutants(rank_enabled=False)
        return {
            "severity": "nodata",
            "is_harmful": False,
            "banner_title": "ℹ No AQI data available" if is_en else "ℹ Chưa có dữ liệu AQI",
            "culprits_line": (
                "Pollutant breakdown unavailable"
                if is_en
                else "Chưa có dữ liệu chi tiết từng chất ô nhiễm"
            ),
            "dominant_keys": [],
            "top_pollutants": [],
            "all_pollutants": all_p,
            "sources_mixed": False,
        }

    if us_aqi is None or isinstance(us_aqi, bool):
        return _nodata_response()
    try:
        v = float(us_aqi)
    except (TypeError, ValueError):
        return _nodata_response()
    if not math.isfinite(v) or v < 0.0:
        return _nodata_response()

    sources_mixed = bool(pollutants) and src_aqi != src_pol
    ranked_entries, all_pollutants = _build_all_pollutants(rank_enabled=not sources_mixed)
    top_entries = ranked_entries[:3] if not sources_mixed else []
    top_pollutants: list[tuple[str, str, str, str, int]] = [
        (e["key"], e["full_name"], e["short_name"], e["conc_str"], int(e["sub_aqi"]))
        for e in top_entries
    ]
    dom_keys: list[str] = [e["key"] for e in top_entries]

    if v >= 301.0:
        sev = "hazardous"
        base_msg = (
            "⚠ Hazardous! Stay indoors, close windows & purify air"
            if is_en
            else "⚠ Nguy hại! Ở trong nhà, đóng cửa & bật lọc khí"
        )
    elif v >= 201.0:
        sev = "very_unhealthy"
        base_msg = (
            "⚠ Very unhealthy! Avoid outdoors & wear N95"
            if is_en
            else "⚠ Rất có hại! Tránh ra ngoài & đeo khẩu trang N95"
        )
    elif v >= 151.0:
        sev = "unhealthy"
        base_msg = (
            "⚠ Harmful to health! Limit outdoors & wear a mask"
            if is_en
            else "⚠ Gây hại sức khỏe! Hạn chế ra ngoài, đeo khẩu trang"
        )
    elif v >= 101.0:
        sev = "sensitive"
        base_msg = (
            "⚠ Risk to sensitive groups (kids, elderly, asthma)"
            if is_en
            else "⚠ Hại nhóm nhạy cảm (trẻ nhỏ, người già, hen suyễn)"
        )
    elif v >= 51.0:
        sev = "moderate"
        base_msg = (
            "ℹ Moderate · Sensitive groups limit exertion"
            if is_en
            else "ℹ Trung bình · Nhóm nhạy cảm hạn chế gắng sức"
        )
    else:
        sev = "good"
        base_msg = (
            "✓ Good air quality · Safe for all outdoor activities"
            if is_en
            else "✓ Không khí tốt · An toàn cho hoạt động ngoài trời"
        )

    if is_dragging and time_str:
        banner_title = f"{time_str} · {base_msg}"
    elif (not is_dragging) and v < 101.0 and harm_window_str:
        banner_title = (
            f"✓ Safe now · ⚠ Risk window: {harm_window_str}"
            if is_en
            else f"✓ Hiện tại an toàn · ⚠ Khung hại: {harm_window_str}"
        )
    else:
        banner_title = base_msg

    def _fmt_inline_top3(items: list[dict[str, Any]]) -> str:
        parts: list[str] = []
        base_unit: str | None = None
        for idx_t, it in enumerate(items):
            s_name = it["short_name"]
            c_str = it["conc_str"]
            n_str = it["_num_str"]
            u_str = it["unit"]
            if c_str == "--":
                val_part = f"AQI {it['sub_aqi']}" if it["sub_aqi"] is not None else "--"
            elif idx_t == 0:
                base_unit = u_str
                val_part = c_str
            elif base_unit is not None and u_str == base_unit:
                val_part = n_str
            else:
                val_part = c_str
            parts.append(f"{s_name} ({val_part})")
        return " · ".join(parts)

    is_harmful = v >= 101.0
    if sources_mixed:
        if src_aqi == "waqi" and src_pol == "cams":
            culprits_line = (
                "WAQI station AQI · CAMS pollutants kept separate"
                if is_en
                else "AQI trạm WAQI · không gộp tác nhân từ mô hình CAMS"
            )
        else:
            culprits_line = (
                "AQI and pollutant sources differ · kept separate"
                if is_en
                else "Nguồn AQI và tác nhân khác nhau · không gộp suy luận"
            )
    elif not top_entries:
        culprits_line = (
            "Pollutant breakdown not provided by WAQI"
            if (is_en and src_aqi == "waqi")
            else (
                "Không có chi tiết từng chất từ nguồn WAQI"
                if src_aqi == "waqi"
                else (
                    "Detailed pollutant breakdown unavailable"
                    if is_en
                    else "Chưa có chi tiết nồng độ từng chất ô nhiễm"
                )
            )
        )
    elif is_harmful:
        if len(top_entries) == 1:
            it0 = top_entries[0]
            culprits_line = (
                f"Main cause: {it0['full_name']} ({it0['conc_str']} · AQI {it0['sub_aqi']})"
                if is_en
                else f"Tác nhân chính: {it0['full_name']} ({it0['conc_str']} · AQI {it0['sub_aqi']})"
            )
        else:
            joined = _fmt_inline_top3(top_entries)
            culprits_line = (
                f"Main causes: {joined}"
                if is_en
                else f"Tác nhân chính: {joined}"
            )
    else:
        if len(top_entries) == 1:
            it0 = top_entries[0]
            culprits_line = (
                f"Top pollutant: {it0['full_name']} ({it0['conc_str']})"
                if is_en
                else f"Tác nhân trội nhất: {it0['full_name']} ({it0['conc_str']})"
            )
        else:
            joined = _fmt_inline_top3(top_entries)
            culprits_line = (
                f"Top {len(top_entries)} pollutants: {joined}"
                if is_en
                else f"Top {len(top_entries)} tác nhân: {joined}"
            )

    return {
        "severity": sev,
        "is_harmful": is_harmful,
        "banner_title": banner_title,
        "culprits_line": culprits_line,
        "dominant_keys": dom_keys,
        "top_pollutants": top_pollutants,
        "all_pollutants": all_pollutants,
        "sources_mixed": sources_mixed,
    }


def _arc_points_through(
    cx: float,
    cy: float,
    rad: float,
    a_start: float,
    a_end: float,
    through_ang: float,
    steps: int = 20,
) -> list[tuple[float, float]]:
    """Sample a circular arc from a_start to a_end passing through through_ang."""
    two_pi = 2.0 * math.pi
    s_ang = a_start % two_pi
    e_ang = a_end % two_pi
    m_ang = through_ang % two_pi
    ccw_span = (e_ang - s_ang) % two_pi
    m_ccw = (m_ang - s_ang) % two_pi
    if m_ccw <= ccw_span:
        return [
            (cx + math.cos(s_ang + ccw_span * i / steps) * rad, cy + math.sin(s_ang + ccw_span * i / steps) * rad)
            for i in range(steps + 1)
        ]
    cw_span = (s_ang - e_ang) % two_pi
    return [
        (cx + math.cos(s_ang - cw_span * i / steps) * rad, cy + math.sin(s_ang - cw_span * i / steps) * rad)
        for i in range(steps + 1)
    ]


def _crescent_polygon(mx: float, my: float, mr: float, alpha: float = -0.58) -> list[tuple[float, float]]:
    """Exact two-circle crescent polygon (safe on opaque backgrounds without alpha punching)."""
    r1 = float(mr)
    r2 = r1 * 0.85
    d = r1 * 0.56
    ux, uy = math.cos(alpha), math.sin(alpha)
    px, py = -uy, ux
    cx2, cy2 = mx + ux * d, my + uy * d
    a = (r1 * r1 - r2 * r2 + d * d) / (2.0 * d)
    h = math.sqrt(max(0.0, r1 * r1 - a * a))
    bx, by = mx + ux * a, my + uy * a
    p1x, p1y = bx + px * h, by + py * h
    p2x, p2y = bx - px * h, by - py * h

    t1 = math.atan2(p1y - my, p1x - mx)
    t2 = math.atan2(p2y - my, p2x - mx)
    q1 = math.atan2(p1y - cy2, p1x - cx2)
    q2 = math.atan2(p2y - cy2, p2x - cx2)
    far_dir = alpha + math.pi

    outer = _arc_points_through(mx, my, r1, t1, t2, far_dir, steps=22)
    inner = _arc_points_through(cx2, cy2, r2, q2, q1, far_dir, steps=18)
    return outer + inner[1:-1]


def _accent_colors_for_style(
    style: str,
    dimmed: bool,
    accent_rgb: tuple[int, int, int] | None,
) -> tuple[str, ...]:
    if dimmed or accent_rgb is None or _norm_style(style) != "sans":
        return ()
    hex_c = f"#{accent_rgb[0]:02X}{accent_rgb[1]:02X}{accent_rgb[2]:02X}"
    return (hex_c, "", hex_c, hex_c)


def _draw_mini_wx_icon(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    kind: str,
    dimmed: bool,
    is_dark: bool,
    s: int,
    style: str = "aqua",
    accent_rgb: tuple[int, int, int] | None = None,
    target: Image.Image | None = None,
) -> None:
    tgt = target if target is not None else getattr(draw, "_image", None)
    if tgt is None:
        return
    st = _norm_style(style)
    ic_px = max(8, int(round(16.0 * max(1, s))))
    colors = _accent_colors_for_style(st, dimmed, accent_rgb)
    ic = render_weather_icon_rgba(
        kind,
        size_px=ic_px,
        style=st,
        is_dark=is_dark,
        colors=colors,
        dimmed=dimmed,
    )
    ix = int(round(cx - ic_px * 0.5))
    iy = int(round(cy - ic_px * 0.5))
    composite_icon(tgt, ic, ix, iy)


def render_hero_weather_icon(
    icon_kind: str,
    size: int = 34,
    is_dark: bool = True,
    style: str = "aqua",
    accent_hex: str | None = None,
) -> Image.Image:
    """Render crisp 6x anti-aliased hero icon via unified icon_renderer."""
    st = _norm_style(style)
    sz = max(1, int(size))
    acc_rgb = _hex_to_rgb(accent_hex) if accent_hex else None
    colors = _accent_colors_for_style(st, False, acc_rgb)
    return render_weather_icon_rgba(
        icon_kind,
        size_px=sz,
        style=st,
        is_dark=is_dark,
        colors=colors,
        dimmed=False,
    ).copy()


def render_scrubber_dot(
    size: int = 25,
    *,
    outer_hex: str = "#FFFFFF",
    ring_hex: str = "#2B6E90",
    core_hex: str = "#FFFFFF",
    is_dark: bool = True,
    scale: int = 4,
) -> Image.Image:
    """Render a 4x-supersampled, mathematically centered circular scrubber knob."""
    s = max(2, int(scale))
    out_sz = max(13, int(size) | 1)
    w = out_sz * s
    im = Image.new("RGBA", (w, w), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)

    outer_rgb = _hex_to_rgb(outer_hex, fallback=(255, 255, 255))
    ring_rgb = _hex_to_rgb(ring_hex, fallback=(43, 110, 144))
    core_rgb = _hex_to_rgb(core_hex, fallback=(255, 255, 255))
    halo_a = 52 if is_dark else 34
    center = (w - 1) / 2.0

    def _sym_circle(r_logical: float, fill_rgba: tuple[int, int, int, int]) -> None:
        x0 = max(0, int(round(center - r_logical * s)))
        x1 = w - 1 - x0
        if x1 > x0:
            d.ellipse((x0, x0, x1, x1), fill=fill_rgba)

    _sym_circle(8.4, (0, 0, 0, halo_a))
    _sym_circle(6.4, (*outer_rgb, 255))
    _sym_circle(4.9, (*ring_rgb, 255))
    _sym_circle(1.9, (*core_rgb, 255))
    return im.resize((out_sz, out_sz), Image.Resampling.LANCZOS)


def render_rounded_pill(
    width: int,
    height: int,
    radius: int,
    bg_hex: str,
    border_hex: str | None = None,
    scale: int = 4,
) -> Image.Image:
    """Render a crisp 4x-supersampled anti-aliased rounded pill badge."""
    s = max(2, int(scale))
    lw, lh = max(4, int(width)), max(4, int(height))
    cw, ch = lw * s, lh * s
    im = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    bg_rgb = _hex_to_rgb(bg_hex, fallback=(43, 110, 144))
    rad = max(0, min(int(round(radius * s)), min(cw, ch) // 2))
    bd_col = (*_hex_to_rgb(border_hex), 255) if border_hex else None
    d.rounded_rectangle(
        (0, 0, cw - 1, ch - 1),
        radius=rad,
        fill=(*bg_rgb, 255),
        outline=bd_col,
        width=s if bd_col else 0,
    )
    return im.resize((lw, lh), Image.Resampling.LANCZOS)


def render_metric_icon(
    metric: str,
    size: int = 18,
    *,
    color_hex: str = "#FFFFFF",
    scale: int = 4,
) -> Image.Image:
    """Render crisp 6x anti-aliased metric icon via unified icon_renderer for all 8 metrics."""
    del scale  # icon_renderer always supersamples at >= 6x with pre-multiplied alpha
    out_sz = max(12, int(size))
    return render_metric_icon_rgba(metric, size_px=out_sz, fg_color=color_hex).copy()


def render_metric_selector_pill(
    metric: str,
    *,
    width: int = 50,
    height: int = 26,
    radius: int = 8,
    bg_hex: str = "#E2EAF0",
    fg_hex: str = "#1E293B",
    scale: int = 4,
) -> Image.Image:
    """Render header dropdown pill containing the active metric vector icon + crisp chevron."""
    s = max(2, int(scale))
    lw, lh = max(36, int(width)), max(20, int(height))
    cw, ch = lw * s, lh * s
    base = render_rounded_pill(lw, lh, radius, bg_hex, scale=s).resize((cw, ch), Image.Resampling.NEAREST)
    icon_sz = max(14, min(20, int(round(lh * 0.66))))
    ic_full = render_metric_icon(metric, size=icon_sz * s, color_hex=fg_hex, scale=2)
    ix = int(round(cw * 0.34 - (icon_sz * s) * 0.5))
    iy = int(round((ch - icon_sz * s) * 0.5))
    base.alpha_composite(ic_full, dest=(ix, iy))

    d = ImageDraw.Draw(base)
    fg_rgb = _hex_to_rgb(fg_hex, fallback=(30, 41, 59))
    cx = cw * 0.75
    cy = ch * 0.51
    dx = 3.1 * s
    dy = 2.0 * s
    sw = max(2, int(round(1.65 * s)))
    d.line([(cx - dx, cy - dy * 0.6), (cx, cy + dy * 0.8), (cx + dx, cy - dy * 0.6)], fill=(*fg_rgb, 255), width=sw, joint="curve")
    return base.resize((lw, lh), Image.Resampling.LANCZOS)


def render_weather_chart_base(
    fc: DayForecast,
    *,
    metric: str = "temp",
    sub_mode: str = "actual",
    unit: str = "C",
    lang: str = "vi",
    is_dark: bool = True,
    now_hour: float | None = None,
    current_override: float | None = None,
    width: int = 430,
    height: int = 216,
    scale: int = 4,
    bg_hex: str | None = None,
    style: str = "aqua",
    accent_hex: str | None = None,
    ink_hex: str | None = None,
    muted_hex: str | None = None,
) -> tuple[Image.Image, ChartMetrics]:
    """Render style-harmonized gradient curve chart without the live draggable scrubber."""
    st = _norm_style(style)
    s = max(1, int(scale))
    cw, ch = width * s, height * s
    bg_rgb = _hex_to_rgb(bg_hex or ("#1C1E24" if is_dark else "#F4F6F9"))
    acc_rgb = _hex_to_rgb(accent_hex, fallback=(78, 168, 240)) if accent_hex else None
    ink_rgb = _hex_to_rgb(ink_hex, fallback=(240, 242, 246) if is_dark else (24, 28, 36)) if ink_hex else ((240, 242, 246) if is_dark else (24, 28, 36))
    muted_rgb = _hex_to_rgb(muted_hex, fallback=(158, 164, 176) if is_dark else (92, 102, 118)) if muted_hex else ((158, 164, 176) if is_dark else (92, 102, 118))
    img = Image.new("RGBA", (cw, ch), (*bg_rgb, 255))
    draw = ImageDraw.Draw(img)

    valid_metrics = ("temp", "aqi", "uv", "wind", "rain", "humidity", "visibility", "pressure")
    m_norm = metric if metric in valid_metrics else "temp"
    u_norm = "F" if (unit or "C").strip().upper() == "F" else "C"
    is_en = (lang or "vi").strip().lower() == "en"

    pts = build_fallback_24h(fc)
    next_hour_0: HourlyPoint | None = getattr(fc, "next_hour_0", None)
    aux_values: list[float] | None = None
    has_data = True
    has_partial_missing = False
    raw_values: list[float | None] | None = None
    norm_now_hour = (
        _normalize_hour_for_label(now_hour)
        if (now_hour is not None and math.isfinite(float(now_hour)))
        else None
    )
    if m_norm == "temp":
        sub = "feels" if sub_mode == "feels" else "actual"
        raw_vals = [p.feels_like_c if sub == "feels" else p.temp_c for p in pts]
        values = [_c_to_f(v) if u_norm == "F" else v for v in raw_vals]
    elif m_norm == "aqi":
        sub = "pm25" if sub_mode == "pm25" else "us_aqi"
        raw_values = [p.pm2_5 if sub == "pm25" else p.us_aqi for p in pts]
        valid_vals = [max(0.0, float(v)) for v in raw_values if v is not None]
        if not valid_vals:
            has_data = False
            values = []
        elif len(valid_vals) == len(raw_values):
            values = [max(0.0, float(v)) for v in raw_values]  # type: ignore[arg-type]
        else:
            has_partial_missing = True
            values = valid_vals
    elif m_norm == "uv":
        sub = "uv"
        values = [float(p.uv_index) for p in pts]
    elif m_norm == "rain":
        sub = "prob" if sub_mode == "prob" else "mm"
        values = [float(p.rain_prob) if sub == "prob" else p.rain_mm for p in pts]
    elif m_norm == "wind":
        sub = "gust" if sub_mode == "gust" else "speed"
        values = [p.wind_gust_kmh if sub == "gust" else p.wind_kmh for p in pts]
        aux_values = [p.wind_kmh if sub == "gust" else p.wind_gust_kmh for p in pts]
    elif m_norm == "humidity":
        sub = "dew" if sub_mode == "dew" else "rh"
        if sub == "dew":
            values = [_c_to_f(p.dew_point_c) if u_norm == "F" else p.dew_point_c for p in pts]
        else:
            values = [float(p.humidity) for p in pts]
    elif m_norm == "visibility":
        sub = "km"
        values = [float(p.visibility_km) for p in pts]
    else:  # pressure
        sub = sub_mode if sub_mode in ("mmhg", "inhg") else "hpa"
        if sub == "mmhg":
            values = [round(p.pressure_hpa * 0.750062, 1) for p in pts]
        elif sub == "inhg":
            values = [round(p.pressure_hpa * 0.02953, 2) for p in pts]
        else:
            values = [float(p.pressure_hpa) for p in pts]

    next_curve_val = _metric_val_from_point(next_hour_0, m_norm, sub, u_norm)
    next_aux_val = (
        _metric_val_from_point(next_hour_0, "wind", "speed" if sub == "gust" else "gust", u_norm)
        if m_norm == "wind"
        else None
    )
    y_pool = list(values)
    if aux_values is not None:
        y_pool.extend(aux_values)
    if next_curve_val is not None:
        y_pool.append(next_curve_val)
    if next_aux_val is not None:
        y_pool.append(next_aux_val)
    y_min, y_max, y_ticks = _compute_y_axis(y_pool, m_norm, sub, u_norm)
    use_smooth_spline = m_norm in ("temp", "pressure") or (m_norm == "humidity" and sub == "dew")
    curve_values = _smooth_temp_knots(values) if use_smooth_spline else list(values)
    curve_mode = "spline" if use_smooth_spline else "pchip"

    # Dynamic typography scaling & measured Y-axis right_pad (bolder, clearer labels at any size)
    ui_s = max(1.0, min(1.45, min(width / 430.0, height / 215.0)))
    use_serif = st in ("serif", "botanical")
    f_axis = _load_chart_font(int(round(11.0 * ui_s * s)), serif=False, weight="semibold")
    f_badge = _load_chart_font(int(round(11.0 * ui_s * s)), bold=True, serif=use_serif)

    def _fmt_y_tick(ti_idx: int, tv_val: float) -> str:
        if m_norm == "temp" or (m_norm == "humidity" and sub == "dew"):
            return f"{int(round(tv_val))}°"
        if m_norm == "aqi":
            return f"{int(round(tv_val))} µg/m³" if (sub == "pm25" and ti_idx == len(y_ticks) - 1) else f"{int(round(tv_val))}"
        if m_norm == "uv":
            return f"{int(round(tv_val))}"
        if m_norm == "rain":
            return f"{int(round(tv_val))}%" if sub == "prob" else f"{tv_val:g}mm"
        if m_norm == "humidity":
            return f"{int(round(tv_val))}%"
        if m_norm == "visibility":
            return f"{int(round(tv_val))} km" if ti_idx == len(y_ticks) - 1 else f"{int(round(tv_val))}"
        if m_norm == "pressure":
            if sub == "inhg":
                return f"{tv_val:.1f} inHg" if ti_idx == len(y_ticks) - 1 else f"{tv_val:.1f}"
            if sub == "mmhg":
                return f"{int(round(tv_val))} mmHg" if ti_idx == len(y_ticks) - 1 else f"{int(round(tv_val))}"
            return f"{int(round(tv_val))} hPa" if ti_idx == len(y_ticks) - 1 else f"{int(round(tv_val))}"
        return f"{int(round(tv_val))} km/h" if ti_idx == len(y_ticks) - 1 else f"{int(round(tv_val))}"

    y_tick_labels = [_fmt_y_tick(ti, tv) for ti, tv in enumerate(y_ticks)]
    max_tick_w_logical = max(
        ((draw.textbbox((0, 0), lb, font=f_axis)[2] - draw.textbbox((0, 0), lb, font=f_axis)[0]) / float(s))
        for lb in y_tick_labels
    ) if y_tick_labels else 28.0

    # Plot coordinates (in logical pixels, scaled cleanly by `s`)
    base_right_pad = (
        64
        if (m_norm == "pressure" and sub == "mmhg")
        else (
            62
            if (m_norm == "aqi" and sub == "pm25")
            else (
                58
                if m_norm == "pressure"
                else (
                    54
                    if m_norm in ("wind", "visibility")
                    else (
                        48
                        if (m_norm == "rain" or (m_norm == "humidity" and sub != "dew"))
                        else (42 if m_norm == "aqi" else 38)
                    )
                )
            )
        )
    )
    right_pad = int(round(max(base_right_pad * ui_s, max_tick_w_logical + 14.0)))
    plot_x1 = 14.0
    plot_x2 = float(width - right_pad)
    ic_sz = int(round(15.0 * ui_s))
    icon_band_y = float(round(14.0 * ui_s))
    plot_y1 = float(round(30.0 * ui_s))
    plot_y2 = float(height - int(round(27.0 * ui_s)))

    metrics = ChartMetrics(
        width=width,
        height=height,
        plot_x1=plot_x1,
        plot_y1=plot_y1,
        plot_x2=plot_x2,
        plot_y2=plot_y2,
        y_min=y_min,
        y_max=y_max,
        metric=m_norm,
        sub_mode=sub,
        unit=u_norm,
        points=pts,
        values=values,
        now_hour=norm_now_hour,
        aux_values=aux_values,
        current_override=current_override,
        curve_values=curve_values,
        curve_mode=curve_mode,
        has_data=has_data,
        raw_values=raw_values,
        next_hour_0=next_hour_0,
    )

    grid_a = 40 if st == "sans" else 28
    grid_col = (*ink_rgb, grid_a) if not is_dark else (*ink_rgb, 28)
    dash_col = (*ink_rgb, 56 if st == "sans" else 38) if not is_dark else (*ink_rgb, 44)
    axis_txt_col = (*_lerp_rgb(muted_rgb, ink_rgb, 0.35), 255)
    dim_txt_col = (*_lerp_rgb(muted_rgb, bg_rgb, 0.25), 235)

    # Top horizontal boundary line above icon strip (plot_y1 already has top horizontal gridline)
    draw.line((plot_x1 * s, 2 * s, plot_x2 * s, 2 * s), fill=grid_col, width=s)

    # Horizontal gridlines + right Y-axis tick labels
    for tv, lbl in zip(y_ticks, y_tick_labels):
        yp = metrics.value_to_y(tv) * s
        draw.line((plot_x1 * s, yp, plot_x2 * s, yp), fill=grid_col, width=s)
        tb = draw.textbbox((0, 0), lbl, font=f_axis)
        th_px = tb[3] - tb[1]
        draw.text(((plot_x2 + 6) * s, yp - th_px / 2.0 - tb[1]), lbl, font=f_axis, fill=axis_txt_col)

    # Vertical dotted hour gridlines (00, 06, 12, 18, and right boundary 23:59)
    for hr_mark in (0, 6, 12, 18):
        xm = metrics.hour_to_x(float(hr_mark)) * s
        yy = plot_y1 * s
        y_end = (plot_y2 + 12) * s
        while yy < y_end:
            draw.line((xm, yy, xm, min(y_end, yy + 2 * s)), fill=dash_col, width=s)
            yy += 5 * s
        is_past_lbl = norm_now_hour is not None and hr_mark < norm_now_hour
        if is_en:
            h_lbl = "12AM" if hr_mark == 0 else ("6AM" if hr_mark == 6 else ("12PM" if hr_mark == 12 else "6PM"))
        else:
            h_lbl = f"{hr_mark:02d} giờ"
        draw.text((xm + 3 * s, (plot_y2 + 5) * s), h_lbl, font=f_axis, fill=dim_txt_col if is_past_lbl else axis_txt_col)
    draw.line((plot_x2 * s, 2 * s, plot_x2 * s, plot_y2 * s), fill=grid_col, width=s)

    def _composite_strip_icons(canvas: Image.Image) -> None:
        # 12 mini hourly weather icons evenly positioned cleanly inside [plot_x1, plot_x2]
        half_ic = ic_sz * 0.5 + 1.0
        for hr_i in range(0, 24, 2):
            pt = pts[min(23, hr_i)]
            raw_ix = metrics.hour_to_x(float(hr_i) + 1.0)
            clamped_ix = max(plot_x1 + half_ic, min(plot_x2 - half_ic, raw_ix))
            is_dim = norm_now_hour is not None and (hr_i + 0.8) < norm_now_hour
            ic_colors = _accent_colors_for_style(st, is_dim, acc_rgb)
            ic_rgba = render_weather_icon_rgba(
                pt.icon,
                size_px=ic_sz,
                style=st,
                is_dark=is_dark,
                colors=ic_colors,
                dimmed=is_dim,
            )
            composite_icon(
                canvas,
                ic_rgba,
                int(round(clamped_ix - ic_sz * 0.5)),
                int(round(icon_band_y - ic_sz * 0.5)),
            )

    if not has_data:
        if norm_now_hour is not None:
            nx = metrics.hour_to_x(norm_now_hour) * s
            draw.line((nx, 2 * s, nx, (plot_y2 + 4) * s), fill=(*ink_rgb, 48), width=s)
        empty_msg = (
            ("No AQI data" if is_en else "Chưa có dữ liệu AQI")
            if m_norm == "aqi"
            else ("No data" if is_en else "Chưa có dữ liệu")
        )
        f_empty = _load_chart_font(12 * s, bold=False, serif=use_serif)
        eb = draw.textbbox((0, 0), empty_msg, font=f_empty)
        ew, eh = eb[2] - eb[0], eb[3] - eb[1]
        ex = ((plot_x1 + plot_x2) * 0.5) * s - ew * 0.5 - eb[0]
        ey = ((plot_y1 + plot_y2) * 0.5) * s - eh * 0.5 - eb[1]
        draw.text((ex, ey), empty_msg, font=f_empty, fill=axis_txt_col)
        out_img = img.resize((width, height), Image.Resampling.LANCZOS) if s > 1 else img
        _composite_strip_icons(out_img)
        return out_img, metrics

    if has_partial_missing and raw_values is not None:
        # Honest rendering for partial AQI series: draw only valid contiguous segments, never fill gaps with 0.
        stroke_w = max(2, int(round(2.7 * s)))
        segs: list[list[tuple[float, float, float]]] = []
        cur_seg: list[tuple[float, float, float]] = []
        for idx_r, rv in enumerate(raw_values):
            if rv is None:
                if cur_seg:
                    segs.append(cur_seg)
                    cur_seg = []
                continue
            val_r = max(0.0, float(rv))
            cur_seg.append((float(idx_r), metrics.hour_to_x(float(idx_r)) * s, val_r))
        if cur_seg:
            if len(raw_values) == 24 and raw_values[23] is not None:
                end_v = (
                    float(raw_values[23]) * (1.0 - 59.0 / 60.0) + float(next_curve_val) * (59.0 / 60.0)
                    if next_curve_val is not None
                    else float(raw_values[23])
                )
                cur_seg.append((MAX_SCRUB_HOUR, metrics.hour_to_x(MAX_SCRUB_HOUR) * s, max(0.0, end_v)))
            segs.append(cur_seg)
        for seg in segs:
            if len(seg) == 1:
                _hr, px_s, val_s = seg[0]
                py_s = metrics.value_to_y(val_s) * s
                c_s = _aqi_to_rgb(val_s, sub, style=st, is_dark=is_dark)
                r_pt = 3.2 * s
                draw.ellipse((px_s - r_pt, py_s - r_pt, px_s + r_pt, py_s + r_pt), fill=(*c_s, 255))
            else:
                r_cap_p = max(1.0, (stroke_w - 1) * 0.5)
                for k_s in range(len(seg) - 1):
                    _h0, x0_s, v0_s = seg[k_s]
                    _h1, x1_s, v1_s = seg[k_s + 1]
                    y0_s = metrics.value_to_y(v0_s) * s
                    y1_s = metrics.value_to_y(v1_s) * s
                    c_seg = _aqi_to_rgb((v0_s + v1_s) * 0.5, sub, style=st, is_dark=is_dark)
                    draw.line((x0_s, y0_s, x1_s, y1_s), fill=(*c_seg, 255), width=stroke_w, joint="curve")
                    draw.ellipse((x0_s - r_cap_p, y0_s - r_cap_p, x0_s + r_cap_p, y0_s + r_cap_p), fill=(*c_seg, 255))
                    draw.ellipse((x1_s - r_cap_p, y1_s - r_cap_p, x1_s + r_cap_p, y1_s + r_cap_p), fill=(*c_seg, 255))
        if norm_now_hour is not None:
            nx = metrics.hour_to_x(norm_now_hour) * s
            draw.line((nx, 2 * s, nx, (plot_y2 + 4) * s), fill=(*ink_rgb, 48), width=s)
        valid_pairs = [(i, max(0.0, float(v))) for i, v in enumerate(raw_values) if v is not None]
        if valid_pairs:
            max_idx_p, max_val_p = max(valid_pairs, key=lambda kv: kv[1])
            if max_val_p > 0:
                px_e = metrics.hour_to_x(float(max_idx_p)) * s
                py_e = metrics.value_to_y(max_val_p) * s
                col_e = _aqi_to_rgb(max_val_p, sub, style=st, is_dark=is_dark)
                r_out, r_in = 4.1 * s, 2.0 * s
                draw.ellipse((px_e - r_out, py_e - r_out, px_e + r_out, py_e + r_out), fill=(*col_e, 255))
                draw.ellipse((px_e - r_in, py_e - r_in, px_e + r_in, py_e + r_in), fill=(*bg_rgb, 255))
                tag = "H" if is_en else "C"
                tb = draw.textbbox((0, 0), tag, font=f_badge)
                tw, th_t = tb[2] - tb[0], tb[3] - tb[1]
                tx = max(plot_x1 * s + 2 * s, min(plot_x2 * s - tw - 2 * s, px_e - tw / 2.0 - tb[0]))
                ty = py_e - r_out - th_t - 4 * s
                if ty < plot_y1 * s + 1 * s:
                    ty = py_e + r_out + 3 * s
                draw.text((tx, ty - tb[1]), tag, font=f_badge, fill=(*ink_rgb, 235))
        out_img = img.resize((width, height), Image.Resampling.LANCZOS) if s > 1 else img
        _composite_strip_icons(out_img)
        return out_img, metrics

    # Smooth gradient fill & anti-aliased spline curves at 4x scale
    val_floor = (
        0.0
        if (
            m_norm in ("rain", "wind", "uv", "visibility", "aqi")
            or (m_norm == "humidity" and sub != "dew")
        )
        else None
    )
    val_ceil = (
        100.0
        if (
            (m_norm == "rain" and sub == "prob")
            or (m_norm == "humidity" and sub != "dew")
        )
        else None
    )
    x_start = int(round(plot_x1 * s))
    x_end = int(round(plot_x2 * s))
    y_bot = int(round(plot_y2 * s))
    y_top_lim = int(round(plot_y1 * s))
    now_hour = norm_now_hour
    now_x = metrics.hour_to_x(now_hour) * s if now_hour is not None else -1.0

    # Shaded harmful-AQI window & dashed threshold hairline behind curve
    if m_norm == "aqi":
        aqi_info = analyze_aqi_harm_window(pts, sub_mode=sub, lang=lang, next_hour_0=next_hour_0)
        harm_rng_a = aqi_info["harm_range"]
        if harm_rng_a is not None:
            hx1_a = max(plot_x1 * s, metrics.hour_to_x(harm_rng_a[0]) * s)
            hx2_a = min(plot_x2 * s, metrics.hour_to_x(harm_rng_a[1]) * s)
            is_hi_a = bool(aqi_info["is_high"])
            if st == "sans":
                zone_rgb_a = (201, 59, 50) if is_dark else (189, 38, 30)
                zone_a_a = 28 if is_hi_a else 18
            elif is_hi_a:
                zone_rgb_a = (238, 86, 72) if is_dark else (222, 68, 56)
                zone_a_a = 30 if is_dark else 22
            else:
                zone_rgb_a = (242, 174, 58) if is_dark else (218, 136, 32)
                zone_a_a = 24 if is_dark else 18
            zone_layer_a = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
            zd_a = ImageDraw.Draw(zone_layer_a)
            if hx2_a > hx1_a:
                zd_a.rectangle((hx1_a, plot_y1 * s, hx2_a, plot_y2 * s), fill=(*zone_rgb_a, zone_a_a))
            thresh_a = (55.5 if is_hi_a else 35.5) if sub == "pm25" else (151.0 if is_hi_a else 101.0)
            ty_a = metrics.value_to_y(thresh_a) * s
            th_c_a = (*zone_rgb_a, 118 if is_dark else 132)
            xx_ta = plot_x1 * s
            x_end_ta = plot_x2 * s
            while xx_ta < x_end_ta:
                zd_a.line((xx_ta, ty_a, min(x_end_ta, xx_ta + 4 * s), ty_a), fill=th_c_a, width=s)
                xx_ta += 8 * s
            img.alpha_composite(zone_layer_a)

    # Shaded harmful-UV time window & dashed threshold hairline behind curve
    if m_norm == "uv":
        uv_info = analyze_uv_harm_window(pts, lang=lang, next_hour_0=next_hour_0)
        harm_rng = uv_info["harm_range"]
        if harm_rng is not None:
            hx1 = max(plot_x1 * s, metrics.hour_to_x(harm_rng[0]) * s)
            hx2 = min(plot_x2 * s, metrics.hour_to_x(harm_rng[1]) * s)
            is_hi_uv = uv_info["peak_uv"] >= 6.0
            if st == "sans":
                zone_rgb = (201, 59, 50) if is_dark else (189, 38, 30)
                zone_a = 28 if is_hi_uv else 18
            elif is_hi_uv:
                zone_rgb = (238, 86, 72) if is_dark else (222, 68, 56)
                zone_a = 30 if is_dark else 24
            else:
                zone_rgb = (242, 174, 58) if is_dark else (218, 136, 32)
                zone_a = 24 if is_dark else 20
            zone_layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
            zd = ImageDraw.Draw(zone_layer)
            if hx2 > hx1:
                zd.rectangle((hx1, plot_y1 * s, hx2, plot_y2 * s), fill=(*zone_rgb, zone_a))
            thresh_uv = 6.0 if is_hi_uv else 3.0
            ty_uv = metrics.value_to_y(thresh_uv) * s
            th_c = (*zone_rgb, 118 if is_dark else 132)
            xx_t = plot_x1 * s
            x_end_t = plot_x2 * s
            while xx_t < x_end_t:
                zd.line((xx_t, ty_uv, min(x_end_t, xx_t + 4 * s), ty_uv), fill=th_c, width=s)
                xx_t += 8 * s
            img.alpha_composite(zone_layer)

    # For rainfall mm, draw subtle crisp hourly precipitation bars behind curve
    if m_norm == "rain" and sub == "mm":
        bar_layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        bd = ImageDraw.Draw(bar_layer)
        slot_w = ((plot_x2 - plot_x1) / MAX_SCRUB_HOUR) * 0.52 * s
        y_bot_f = plot_y2 * s
        bar_rad = max(1, int(round((1 if st in ("sans", "serif") else 2) * s)))
        for p in pts:
            if p.rain_mm <= 0.0:
                continue
            cx_p = metrics.hour_to_x(float(p.hour)) * s
            top_p = metrics.value_to_y(p.rain_mm) * s
            past_b = now_hour is not None and p.hour < now_hour
            ba = 75 if past_b else 145
            bx1 = max(plot_x1 * s, cx_p - slot_w * 0.5)
            bx2 = min(plot_x2 * s, cx_p + slot_w * 0.5)
            b_col = _rain_to_rgb(p.rain_mm, "mm", style=st, is_dark=is_dark)
            bd.rounded_rectangle(
                (bx1, top_p, bx2, y_bot_f),
                radius=bar_rad,
                fill=(*b_col, ba),
            )
        img.alpha_composite(bar_layer)

    def _val_color(v: float) -> tuple[int, int, int]:
        if m_norm == "temp":
            tc = (v - 32.0) * 5.0 / 9.0 if u_norm == "F" else v
            return _temp_to_rgb(tc, style=st, is_dark=is_dark)
        if m_norm == "uv":
            return _uv_to_rgb(v, style=st, is_dark=is_dark)
        if m_norm == "aqi":
            return _aqi_to_rgb(v, sub, style=st, is_dark=is_dark)
        if m_norm == "rain":
            return _rain_to_rgb(v, sub, style=st, is_dark=is_dark)
        if m_norm == "humidity":
            return _humidity_to_rgb(v, sub, style=st, is_dark=is_dark, unit=u_norm)
        if m_norm == "visibility":
            return _visibility_to_rgb(v, style=st, is_dark=is_dark)
        if m_norm == "pressure":
            return _pressure_to_rgb(v, sub, style=st, is_dark=is_dark)
        return _wind_to_rgb(v, style=st, is_dark=is_dark)

    # Compute 1x color strip & vertical translucent gradient masks (C-speed)
    x1_log = int(round(plot_x1))
    x2_log = int(round(plot_x2))
    y1_log = int(round(plot_y1))
    y2_log = int(round(plot_y2))
    wp_1x = max(2, x2_log - x1_log + 1)
    hp_1x = max(2, y2_log - y1_log + 1)
    w_plot = max(2, x_end - x_start + 1)
    h_plot = max(2, y_bot - y_top_lim + 1)

    past_tint = bg_rgb
    past_blend = 0.45 if is_dark else 0.38
    fut_cols_1x: list[tuple[int, int, int]] = []
    past_cols_1x: list[tuple[int, int, int]] = []

    top_a_fut, bot_a_fut = (138, 42) if is_dark else (110, 26)
    top_a_past, bot_a_past = (62, 18) if is_dark else (52, 12)
    ramp_fut = Image.new("L", (1, 256))
    ramp_fut.putdata([int(round(top_a_fut + (bot_a_fut - top_a_fut) * (j / 255.0))) for j in range(256)])
    ramp_past = Image.new("L", (1, 256))
    ramp_past.putdata([int(round(top_a_past + (bot_a_past - top_a_past) * (j / 255.0))) for j in range(256)])

    alpha_fut_1x = Image.new("L", (wp_1x, hp_1x), 0)
    alpha_fut_d = ImageDraw.Draw(alpha_fut_1x)
    alpha_past_1x = Image.new("L", (wp_1x, hp_1x), 0) if now_hour is not None else None
    alpha_past_d = ImageDraw.Draw(alpha_past_1x) if alpha_past_1x is not None else None

    for cx in range(wp_1x):
        hf = (cx / max(1, wp_1x - 1)) * MAX_SCRUB_HOUR
        cv_val = sample_series(
            curve_values,
            hf,
            min_val=val_floor,
            max_val=val_ceil,
            mode=curve_mode,
            next_val=next_curve_val,
        )
        col = _val_color(cv_val)
        fut_cols_1x.append(col)
        past_cols_1x.append(_lerp_rgb(col, past_tint, past_blend))

        yi_top_1x = max(0, min(hp_1x - 1, int(round(metrics.value_to_y(cv_val) - y1_log))))
        col_h_1x = max(1, hp_1x - yi_top_1x)
        if now_hour is None or hf >= now_hour - 0.5:
            if yi_top_1x > 0:
                alpha_fut_d.line((cx, max(0, yi_top_1x - 3), cx, yi_top_1x), fill=top_a_fut)
            alpha_fut_1x.paste(ramp_fut.resize((1, col_h_1x), Image.Resampling.BILINEAR), (cx, yi_top_1x))
        if alpha_past_1x is not None and alpha_past_d is not None and hf <= now_hour + 0.5:  # type: ignore[operator]
            if yi_top_1x > 0:
                alpha_past_d.line((cx, max(0, yi_top_1x - 3), cx, yi_top_1x), fill=top_a_past)
            alpha_past_1x.paste(ramp_past.resize((1, col_h_1x), Image.Resampling.BILINEAR), (cx, yi_top_1x))

    # Sample smooth high-resolution curve polyline in 4x coordinates
    step_px = max(1, s // 2)
    sample_xs: list[float] = [float(px) for px in range(x_start, x_end, step_px)]
    sample_xs.append(float(x_end))
    past_xy: list[tuple[float, float]] = []
    future_xy: list[tuple[float, float]] = []

    def _y_at_px(px_f: float) -> float:
        hf_s = ((px_f - x_start) / max(1, x_end - x_start)) * MAX_SCRUB_HOUR
        sv = sample_series(
            curve_values,
            hf_s,
            min_val=val_floor,
            max_val=val_ceil,
            mode=curve_mode,
            next_val=next_curve_val,
        )
        return metrics.value_to_y(sv) * s

    if now_hour is None:
        future_xy = [(px_f, _y_at_px(px_f)) for px_f in sample_xs]
    else:
        split_pt: tuple[float, float] | None = None
        if x_start < now_x < x_end:
            split_pt = (now_x, _y_at_px(now_x))
        for px_f in sample_xs:
            pt_xy = (px_f, _y_at_px(px_f))
            if px_f < now_x:
                past_xy.append(pt_xy)
            elif px_f > now_x:
                if split_pt is not None and not future_xy:
                    past_xy.append(split_pt)
                    future_xy.append(split_pt)
                future_xy.append(pt_xy)
            else:
                past_xy.append(pt_xy)
                future_xy.append(pt_xy)
        if not future_xy and split_pt is not None:
            past_xy.append(split_pt)
            future_xy.append(split_pt)

    # Composite clipped gradient fill layers inside plot_x1..plot_x2
    def _build_cw_strip(cols_1x: list[tuple[int, int, int]], out_h: int) -> Image.Image:
        full_1x = [cols_1x[0]] * x1_log + cols_1x + [cols_1x[-1]] * max(0, width - x1_log - len(cols_1x))
        full_1x = full_1x[:width]
        if len(full_1x) < width:
            full_1x.extend([cols_1x[-1]] * (width - len(full_1x)))
        row_im = Image.new("RGB", (width, 1))
        try:
            row_im.putdata(full_1x)
            row_cw = row_im.resize((cw, 1), Image.Resampling.BILINEAR)
            try:
                return row_cw.resize((cw, out_h), Image.Resampling.NEAREST)
            finally:
                row_cw.close()
        finally:
            row_im.close()

    if len(past_xy) >= 2 and alpha_past_1x is not None:
        clip_past = Image.new("L", (w_plot, h_plot), 0)
        poly_past = (
            [(past_xy[0][0] - x_start, float(h_plot - 1))]
            + [(px_p - x_start, max(0.0, min(float(h_plot - 1), py_p - y_top_lim))) for px_p, py_p in past_xy]
            + [(past_xy[-1][0] - x_start, float(h_plot - 1))]
        )
        ImageDraw.Draw(clip_past).polygon(poly_past, fill=255)
        ap_rs = alpha_past_1x.resize((w_plot, h_plot), Image.Resampling.BILINEAR)
        alpha_past_4x = ImageChops.darker(ap_rs, clip_past)
        ap_rs.close()
        clip_past.close()
        strip_past_plot = Image.new("RGB", (wp_1x, 1))
        strip_past_plot.putdata(past_cols_1x)
        sp_rs = strip_past_plot.resize((w_plot, h_plot), Image.Resampling.BILINEAR)
        strip_past_plot.close()
        fill_past = sp_rs.convert("RGBA")
        sp_rs.close()
        fill_past.putalpha(alpha_past_4x)
        alpha_past_4x.close()
        img.alpha_composite(fill_past, dest=(x_start, y_top_lim))
        fill_past.close()

    if len(future_xy) >= 2:
        clip_fut = Image.new("L", (w_plot, h_plot), 0)
        poly_fut = (
            [(future_xy[0][0] - x_start, float(h_plot - 1))]
            + [(px_f - x_start, max(0.0, min(float(h_plot - 1), py_f - y_top_lim))) for px_f, py_f in future_xy]
            + [(future_xy[-1][0] - x_start, float(h_plot - 1))]
        )
        ImageDraw.Draw(clip_fut).polygon(poly_fut, fill=255)
        af_rs = alpha_fut_1x.resize((w_plot, h_plot), Image.Resampling.BILINEAR)
        alpha_fut_4x = ImageChops.darker(af_rs, clip_fut)
        af_rs.close()
        clip_fut.close()
        strip_fut_plot = Image.new("RGB", (wp_1x, 1))
        strip_fut_plot.putdata(fut_cols_1x)
        sf_rs = strip_fut_plot.resize((w_plot, h_plot), Image.Resampling.BILINEAR)
        strip_fut_plot.close()
        fill_fut = sf_rs.convert("RGBA")
        sf_rs.close()
        fill_fut.putalpha(alpha_fut_4x)
        alpha_fut_4x.close()
        img.alpha_composite(fill_fut, dest=(x_start, y_top_lim))
        fill_fut.close()

    # Optional secondary wind gust / wind speed comparison dotted line
    if m_norm == "wind" and aux_values:
        aux_col = (185, 224, 245, 115) if is_dark else (60, 125, 168, 115)
        aux_pts: list[tuple[float, float]] = []
        for px in range(x_start, x_end + 1, 2 * s):
            hf = ((px - x_start) / max(1, x_end - x_start)) * MAX_SCRUB_HOUR
            av = sample_series(aux_values, hf, min_val=0.0, mode="pchip", next_val=next_aux_val)
            aux_pts.append((float(px), metrics.value_to_y(av) * s))
        for i in range(0, len(aux_pts) - 1, 2):
            draw.line((aux_pts[i][0], aux_pts[i][1], aux_pts[i + 1][0], aux_pts[i + 1][1]), fill=aux_col, width=max(1, s))

    # Draw smooth anti-aliased spline curves on 4x masks with circular joints & round caps
    stroke_w = max(2, int(round(2.7 * s)))
    r_cap = max(1.0, (stroke_w - 1) * 0.5)
    y_st_top = max(0, y_top_lim - stroke_w - 2)
    y_st_bot = min(ch, y_bot + stroke_w + 2)
    st_h = max(4, y_st_bot - y_st_top)

    def _cap(d_mask: ImageDraw.ImageDraw, cx_c: float, cy_c: float, alpha_v: int) -> None:
        cy_loc = cy_c - y_st_top
        d_mask.ellipse((cx_c - r_cap, cy_loc - r_cap, cx_c + r_cap, cy_loc + r_cap), fill=alpha_v)

    if len(past_xy) >= 2:
        mask_past = Image.new("L", (cw, st_h), 0)
        mp_d = ImageDraw.Draw(mask_past)
        dash_len = 8.0 * s
        gap_len = 6.0 * s
        in_dash = True
        rem_state = dash_len
        cur_dash: list[tuple[float, float]] = [past_xy[0]]

        def _flush_dash(pts_d: list[tuple[float, float]]) -> None:
            if len(pts_d) < 2:
                return
            seg_d = [(p[0], p[1] - y_st_top) for p in pts_d]
            mp_d.line(seg_d, fill=220, width=stroke_w, joint="curve")
            _cap(mp_d, pts_d[0][0], pts_d[0][1], 220)
            _cap(mp_d, pts_d[-1][0], pts_d[-1][1], 220)

        for k in range(len(past_xy) - 1):
            x0_p, y0_p = past_xy[k]
            x1_p, y1_p = past_xy[k + 1]
            seg_len = math.hypot(x1_p - x0_p, y1_p - y0_p)
            if seg_len <= 1e-6:
                continue
            pos = 0.0
            while pos < seg_len - 1e-6:
                take = min(seg_len - pos, rem_state)
                u0 = pos / seg_len
                u1 = (pos + take) / seg_len
                if in_dash:
                    if not cur_dash:
                        cur_dash.append((x0_p + (x1_p - x0_p) * u0, y0_p + (y1_p - y0_p) * u0))
                    cur_dash.append((x0_p + (x1_p - x0_p) * u1, y0_p + (y1_p - y0_p) * u1))
                pos += take
                rem_state -= take
                if rem_state <= 1e-5:
                    if in_dash:
                        _flush_dash(cur_dash)
                        cur_dash = []
                        in_dash = False
                        rem_state = gap_len
                    else:
                        in_dash = True
                        rem_state = dash_len
        if len(cur_dash) >= 2:
            last_len = math.hypot(cur_dash[-1][0] - cur_dash[0][0], cur_dash[-1][1] - cur_dash[0][1])
            if last_len >= 2.0 * s:
                _flush_dash(cur_dash)

        sp_rgb = _build_cw_strip(past_cols_1x, st_h)
        stroke_past = sp_rgb.convert("RGBA")
        sp_rgb.close()
        stroke_past.putalpha(mask_past)
        mask_past.close()
        img.alpha_composite(stroke_past, dest=(0, y_st_top))
        stroke_past.close()

    if len(future_xy) >= 2:
        mask_fut = Image.new("L", (cw, st_h), 0)
        mf_d = ImageDraw.Draw(mask_fut)
        fut_loc = [(p[0], p[1] - y_st_top) for p in future_xy]
        mf_d.line(fut_loc, fill=255, width=stroke_w, joint="curve")
        _cap(mf_d, future_xy[0][0], future_xy[0][1], 255)
        _cap(mf_d, future_xy[-1][0], future_xy[-1][1], 255)
        sf_rgb = _build_cw_strip(fut_cols_1x, st_h)
        stroke_fut = sf_rgb.convert("RGBA")
        sf_rgb.close()
        stroke_fut.putalpha(mask_fut)
        mask_fut.close()
        img.alpha_composite(stroke_fut, dest=(0, y_st_top))
        stroke_fut.close()

    # Subtle vertical "now" marker hairline behind scrubber
    if now_hour is not None:
        nx = metrics.hour_to_x(now_hour) * s
        now_line_c = (*ink_rgb, 48)
        draw.line((nx, 2 * s, nx, (plot_y2 + 4) * s), fill=now_line_c, width=s)

    # Min / Max (T / C or L / H) annotation circles on the curve
    def _draw_extrema(idx: int, tag: str) -> None:
        px_e = metrics.hour_to_x(float(idx)) * s
        val_e = curve_values[idx]
        py_e = metrics.value_to_y(val_e) * s
        col_e = _val_color(val_e)
        is_p = now_hour is not None and idx < now_hour
        if is_p:
            col_e = _lerp_rgb(col_e, bg_rgb, 0.35)
        r_out = 4.1 * s
        r_in = 2.0 * s
        draw.ellipse((px_e - r_out, py_e - r_out, px_e + r_out, py_e + r_out), fill=(*col_e, 255))
        draw.ellipse((px_e - r_in, py_e - r_in, px_e + r_in, py_e + r_in), fill=(*bg_rgb, 255))
        tb = draw.textbbox((0, 0), tag, font=f_badge)
        tw, th_t = tb[2] - tb[0], tb[3] - tb[1]
        tx = max(plot_x1 * s + 2 * s, min(plot_x2 * s - tw - 2 * s, px_e - tw / 2.0 - tb[0]))
        ty = py_e - r_out - th_t - 4 * s
        if ty < plot_y1 * s + 1 * s:
            ty = py_e + r_out + 3 * s
        lbl_c = (*ink_rgb, 235)
        draw.text((tx, ty - tb[1]), tag, font=f_badge, fill=lbl_c)

    if values:
        max_idx = max(range(len(values)), key=lambda i: values[i])
        min_idx = min(range(len(values)), key=lambda i: values[i])
        hi_tag = "H" if is_en else "C"
        lo_tag = "L" if is_en else "T"
        if m_norm in ("temp", "humidity", "visibility", "pressure"):
            _draw_extrema(min_idx, lo_tag)
            if max_idx != min_idx:
                _draw_extrema(max_idx, hi_tag)
        elif values[max_idx] > 0:
            _draw_extrema(max_idx, hi_tag)

    if s > 1:
        out_img = img.resize((width, height), Image.Resampling.LANCZOS)
        img.close()
    else:
        out_img = img
    _composite_strip_icons(out_img)
    return out_img, metrics
