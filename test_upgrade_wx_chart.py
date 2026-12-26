"""Stage 2 tests for weather_chart.py: day/night icons, 23:30 fix, and strict AQI honesty."""

from __future__ import annotations

from datetime import date, datetime, timezone
import math
import os
import tempfile
import unittest
from PIL import Image, ImageChops, ImageDraw

import weather_chart
from weather_client import DayForecast, HourlyPoint


PREVIEW_PATH = os.path.join(
    tempfile.gettempdir(), "desk-widget-test-previews", "wx_chart_v2_preview.png"
)
STYLES = ("aqua", "pixel", "xiaomi", "botanical", "serif", "sans")
ALL_8_METRICS = ("temp", "rain", "wind", "uv", "humidity", "visibility", "pressure", "aqi")


def _make_24h_day(
    *,
    day: date = date(2026, 6, 15),
    sunrise_h: int = 6,
    sunset_h: int = 18,
    us_aqi_seq: list[int | None] | None = None,
    pm25_seq: list[float | None] | None = None,
    force_day_icons: bool = False,
    clear_code: int = 0,
) -> DayForecast:
    pts: list[HourlyPoint] = []
    for h in range(24):
        is_day = True if force_day_icons else (sunrise_h <= h < sunset_h)
        if is_day:
            icon = "sun" if clear_code in (0, 1) else ("partly" if clear_code == 2 else "cloud")
            desc = "Quang đãng" if clear_code == 0 else ("Nắng nhẹ" if clear_code == 1 else "Ít mây")
        else:
            icon = "moon" if clear_code in (0, 1) else ("partly_night" if clear_code == 2 else "cloud")
            desc = "Quang đãng" if clear_code == 0 else "Ít mây"
        temp = 20.0 + 7.0 * math.sin((h - 5) * math.pi / 12.0)
        us_v = us_aqi_seq[h] if us_aqi_seq is not None else 60 + (h % 6) * 10
        pm_v = pm25_seq[h] if pm25_seq is not None else 18.0 + (h % 6) * 3.0
        pts.append(
            HourlyPoint(
                hour=h,
                time_label=f"{h:02d}:00",
                temp_c=round(temp, 1),
                feels_like_c=round(temp + 0.8, 1),
                weather_code=clear_code,
                icon=icon,
                desc=desc,
                rain_prob=10,
                rain_mm=0.0,
                wind_kmh=8.0 + (h % 4),
                wind_gust_kmh=13.0 + (h % 4),
                wind_dir_deg=90,
                humidity=72,
                uv_index=round(max(0.0, 7.5 * math.sin((h - 6) * math.pi / 12.0)), 1) if is_day else 0.0,
                dew_point_c=round(temp - 4.5, 1),
                visibility_km=12.0,
                pressure_hpa=1012.0 + math.sin(h * math.pi / 12.0),
                us_aqi=us_v,
                eu_aqi=None if us_v is None else max(0, int(us_v * 0.6)),
                pm2_5=pm_v,
                pm10=None if pm_v is None else round(pm_v * 1.4, 1),
                is_day=is_day,
            )
        )
    return DayForecast(
        date_obj=day,
        weekday="T2",
        temp_min=13,
        temp_max=27,
        rain_prob=10,
        icon="sun" if clear_code in (0, 1) else "partly",
        desc="Quang đãng",
        rain_sum_mm=0.0,
        wind_max_kmh=14,
        uv_max=7.5,
        weather_code=clear_code,
        hourly_24h=pts,
        has_aqi=any(p.us_aqi is not None for p in pts),
        aqi_max=max((int(p.us_aqi) for p in pts if p.us_aqi is not None), default=None),
        sunrise=f"{sunrise_h:02d}:00",
        sunset=f"{sunset_h:02d}:00",
        sunrise_dt=datetime(day.year, day.month, day.day, sunrise_h, 0, tzinfo=timezone.utc),
        sunset_dt=datetime(day.year, day.month, day.day, sunset_h, 0, tzinfo=timezone.utc),
    )


def _img_diff_sum(im1: Image.Image, im2: Image.Image) -> int:
    diff = ImageChops.difference(im1.convert("RGBA"), im2.convert("RGBA"))
    hist = diff.histogram()
    # Sum weighted non-zero channel differences across R,G,B,A
    total = 0
    for c in range(4):
        band = hist[c * 256 : (c + 1) * 256]
        total += sum(idx * cnt for idx, cnt in enumerate(band))
    return total


class TestWeatherChartUpgrade(unittest.TestCase):
    def test_day_night_hero_icons_all_styles_light_dark(self) -> None:
        for st in STYLES:
            for is_dark in (True, False):
                sun = weather_chart.render_hero_weather_icon("sun", size=34, is_dark=is_dark, style=st)
                moon = weather_chart.render_hero_weather_icon("moon", size=34, is_dark=is_dark, style=st)
                partly = weather_chart.render_hero_weather_icon("partly", size=34, is_dark=is_dark, style=st)
                partly_n = weather_chart.render_hero_weather_icon("partly_night", size=34, is_dark=is_dark, style=st)
                cloud = weather_chart.render_hero_weather_icon("cloud", size=34, is_dark=is_dark, style=st)
                for im in (sun, moon, partly, partly_n, cloud):
                    self.assertEqual(im.size, (34, 34))
                    self.assertGreater(im.getbbox()[2] if im.getbbox() else 0, 0)
                self.assertGreater(_img_diff_sum(moon, sun), 5000, f"{st}/{is_dark}: moon vs sun")
                self.assertGreater(_img_diff_sum(moon, cloud), 5000, f"{st}/{is_dark}: moon vs cloud")
                self.assertGreater(_img_diff_sum(partly_n, partly), 3000, f"{st}/{is_dark}: partly_night vs partly")
                self.assertGreater(_img_diff_sum(partly_n, cloud), 2000, f"{st}/{is_dark}: partly_night vs cloud")

    def test_mini_wx_icon_opaque_bg_no_alpha_punch(self) -> None:
        for st in STYLES:
            for is_dark in (True, False):
                bg = (28, 30, 36, 255) if is_dark else (244, 246, 249, 255)
                for kind in ("moon", "partly_night"):
                    canvas = Image.new("RGBA", (64, 64), bg)
                    d = ImageDraw.Draw(canvas)
                    weather_chart._draw_mini_wx_icon(d, 32.0, 32.0, kind, dimmed=False, is_dark=is_dark, s=2, style=st)
                    # Alpha must remain strictly 255 everywhere (no punched transparent cutout).
                    alpha_extrema = canvas.getchannel("A").getextrema()
                    self.assertEqual(alpha_extrema, (255, 255), f"{st}/{is_dark}/{kind} punched alpha hole")
                # Mini moon vs sun vs cloud must all differ visually.
                imgs = {}
                for kind in ("sun", "moon", "partly", "partly_night", "cloud"):
                    c = Image.new("RGBA", (64, 64), bg)
                    weather_chart._draw_mini_wx_icon(ImageDraw.Draw(c), 32.0, 32.0, kind, dimmed=False, is_dark=is_dark, s=2, style=st)
                    imgs[kind] = c
                self.assertGreater(_img_diff_sum(imgs["moon"], imgs["sun"]), 2000)
                self.assertGreater(_img_diff_sum(imgs["moon"], imgs["cloud"]), 2000)
                self.assertGreater(_img_diff_sum(imgs["partly_night"], imgs["partly"]), 1000)
                self.assertGreater(_img_diff_sum(imgs["partly_night"], imgs["cloud"]), 800)

    def test_24h_strip_renders_night_icons_not_forced_sun(self) -> None:
        fc_dn = _make_24h_day(sunrise_h=6, sunset_h=18, clear_code=0)
        fc_day_only = _make_24h_day(sunrise_h=6, sunset_h=18, force_day_icons=True, clear_code=0)
        im_dn, _ = weather_chart.render_weather_chart_base(fc_dn, metric="temp", now_hour=12.0, is_dark=True, style="aqua")
        im_day, _ = weather_chart.render_weather_chart_base(fc_day_only, metric="temp", now_hour=12.0, is_dark=True, style="aqua")
        # Crop strictly to the 24h icon strip band (y=3..28)
        strip_dn = im_dn.crop((14, 3, 390, 28))
        strip_day = im_day.crop((14, 3, 390, 28))
        self.assertGreater(_img_diff_sum(strip_dn, strip_day), 5000, "24h strip must render night icons at night")

        # Also test partly_night (WMO 2)
        fc_p_dn = _make_24h_day(sunrise_h=6, sunset_h=18, clear_code=2)
        fc_p_day = _make_24h_day(sunrise_h=6, sunset_h=18, force_day_icons=True, clear_code=2)
        im_p_dn, _ = weather_chart.render_weather_chart_base(fc_p_dn, metric="temp", now_hour=12.0, is_dark=False, style="botanical")
        im_p_day, _ = weather_chart.render_weather_chart_base(fc_p_day, metric="temp", now_hour=12.0, is_dark=False, style="botanical")
        self.assertGreater(
            _img_diff_sum(im_p_dn.crop((14, 3, 390, 28)), im_p_day.crop((14, 3, 390, 28))),
            3000,
            "24h strip must render partly_night icons for WMO 2 at night",
        )

    def test_build_fallback_24h_night_icons_and_no_nang_nhe(self) -> None:
        sparse = DayForecast(
            date.today(), "T3", 18, 28, 10, "sun", "Nắng nhẹ",
            weather_code=1, sunrise="06:00", sunset="18:00",
        )
        pts = weather_chart.build_fallback_24h(sparse)
        self.assertEqual(len(pts), 24)
        for h in (0, 2, 4, 19, 21, 23):
            self.assertFalse(pts[h].is_day)
            self.assertEqual(pts[h].icon, "moon")
            self.assertNotIn("Nắng nhẹ", pts[h].desc)
        for h in (6, 9, 12, 15, 17):
            self.assertTrue(pts[h].is_day)
            self.assertEqual(pts[h].icon, "sun")

        # Gap-fill path preserves is_day=False from previous point
        partial_pts = [
            HourlyPoint(
                h, f"{h:02d}:00", 20.0, 20.0, 1,
                "moon" if h < 6 or h >= 18 else "sun",
                "Ít mây" if h < 6 or h >= 18 else "Nắng nhẹ",
                0, 0.0, 5.0, is_day=(6 <= h < 18),
            )
            for h in range(24)
            if h != 22
        ]
        fc_gap = DayForecast(date.today(), "T3", 18, 28, 10, "sun", "Nắng nhẹ", weather_code=1, hourly_24h=partial_pts)
        filled = weather_chart.build_fallback_24h(fc_gap)
        self.assertEqual(len(filled), 24)
        self.assertFalse(filled[22].is_day)
        self.assertEqual(filled[22].icon, "moon")

    def test_2330_2359_midnight_rollover_and_drag(self) -> None:
        fc = _make_24h_day(sunrise_h=6, sunset_h=18, clear_code=1)
        # 23:30 with current_override=19.0 (distinct from hourly curve ~20°C)
        im_2330, metrics = weather_chart.render_weather_chart_base(
            fc, metric="temp", sub_mode="actual", unit="C", lang="vi",
            is_dark=True, now_hour=23.5, current_override=14.0,
        )
        self.assertEqual(im_2330.size, (430, 216))
        sp_now = weather_chart.sample_point_at_hour(metrics, 23.5)
        self.assertTrue(sp_now["is_now"])
        self.assertEqual(sp_now["time_str"], "23:30")
        self.assertEqual(sp_now["value"], 14.0)
        self.assertEqual(sp_now["temp_display"], 14)
        self.assertFalse(sp_now["is_day"])
        self.assertNotIn("Nắng nhẹ", sp_now["desc"])
        self.assertGreaterEqual(sp_now["x"], metrics.plot_x1)
        self.assertLessEqual(sp_now["x"], metrics.plot_x2)

        # Dragged away to 12:00 -> is_now=False, override NOT active
        sp_12 = weather_chart.sample_point_at_hour(metrics, 12.0)
        self.assertFalse(sp_12["is_now"])
        self.assertEqual(sp_12["time_str"], "12:00")
        self.assertNotEqual(sp_12["value"], 14.0)

        # At 23:00 while now_hour is 23:30 -> NOT falsely snapped to 23:30
        sp_23 = weather_chart.sample_point_at_hour(metrics, 23.0)
        self.assertFalse(sp_23["is_now"])
        self.assertEqual(sp_23["time_str"], "23:00")

        # Released back at 23:30 -> is_now=True, override active
        sp_rel = weather_chart.sample_point_at_hour(metrics, 23.5)
        self.assertTrue(sp_rel["is_now"])
        self.assertEqual(sp_rel["time_str"], "23:30")
        self.assertEqual(sp_rel["value"], 14.0)

        # 23:59 (now_hour = 23 + 59/60) stays 23:59; 24.0 rolls over to 00:00
        h_2359 = 23.0 + 59.0 / 60.0
        self.assertEqual(weather_chart._format_hour_label(h_2359, h_2359), "23:59")
        self.assertEqual(weather_chart._format_hour_label(h_2359, None), "23:59")
        self.assertEqual(weather_chart._format_hour_label(23.999, 23.999), "23:59")
        self.assertEqual(weather_chart._format_hour_label(24.0, 24.0), "00:00")
        _, m_2359 = weather_chart.render_weather_chart_base(
            fc, metric="temp", now_hour=h_2359, current_override=12.0,
        )
        sp_2359 = weather_chart.sample_point_at_hour(m_2359, h_2359)
        self.assertTrue(sp_2359["is_now"])
        self.assertEqual(sp_2359["time_str"], "23:59")
        self.assertEqual(sp_2359["value"], 12.0)
        self.assertLessEqual(sp_2359["x"], m_2359.plot_x2)

        # 00:00 midnight rollover (now_hour=0.0, sampled at 0.0 and 24.0)
        _, m_00 = weather_chart.render_weather_chart_base(
            fc, metric="temp", now_hour=0.0, current_override=11.0,
        )
        sp_00 = weather_chart.sample_point_at_hour(m_00, 0.0)
        sp_24 = weather_chart.sample_point_at_hour(m_00, 24.0)
        self.assertTrue(sp_00["is_now"])
        self.assertEqual(sp_00["time_str"], "00:00")
        self.assertEqual(sp_00["value"], 11.0)
        self.assertTrue(sp_24["is_now"])
        self.assertEqual(sp_24["time_str"], "00:00")
        self.assertEqual(sp_24["value"], 11.0)
        self.assertEqual(sp_00["x"], m_00.plot_x1)

        # End-of-day 23:59 when now_hour=0.0 is NOT falsely treated as now
        sp_end = weather_chart.sample_point_at_hour(m_00, h_2359)
        self.assertFalse(sp_end["is_now"])
        self.assertEqual(sp_end["time_str"], "23:59")

        # Drag sweep 00:00 -> 23:59 stays strictly inside plot bounds
        for step in range(0, 1440, 15):
            hf = step / 60.0
            sp = weather_chart.sample_point_at_hour(metrics, hf)
            self.assertGreaterEqual(sp["x"], metrics.plot_x1)
            self.assertLessEqual(sp["x"], metrics.plot_x2)
            self.assertGreaterEqual(sp["y"], metrics.plot_y1)
            self.assertLessEqual(sp["y"], metrics.plot_y2)

    def test_zero_fabricated_accuracy_and_strict_aqi_none_waqi_cams(self) -> None:
        # Static check on weather_chart.py text
        src_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "weather_chart.py")
        with open(src_path, "r", encoding="utf-8") as f:
            src_txt = f.read().lower()
        for forbidden in ("nearest station", "gần nhất", "độ chính xác", "accuracy %", "~70", "~80", "~60"):
            self.assertNotIn(forbidden, src_txt, f"Forbidden phrase found: {forbidden}")

        # Missing / empty AQI never coerces to 0
        self.assertFalse(weather_chart.analyze_aqi_harm_window([])["has_data"])
        self.assertIsNone(weather_chart.analyze_aqi_harm_window([])["peak_val"])

        fc_none = _make_24h_day(us_aqi_seq=[None] * 24, pm25_seq=[None] * 24)
        res_none = weather_chart.analyze_aqi_harm_window(fc_none.hourly_24h, sub_mode="us_aqi")
        self.assertFalse(res_none["has_data"])
        self.assertIsNone(res_none["peak_val"])
        self.assertIsNone(res_none["harm_range"])

        # Valid 0 is distinct from None
        fc_zero = _make_24h_day(us_aqi_seq=[0] * 24, pm25_seq=[0.0] * 24)
        res_zero = weather_chart.analyze_aqi_harm_window(fc_zero.hourly_24h, sub_mode="us_aqi")
        self.assertTrue(res_zero["has_data"])
        self.assertEqual(res_zero["peak_val"], 0.0)

        # Partial None AQI chart keeps missing gap honest (not coerced to 0)
        partial_seq: list[int | None] = [80 + i for i in range(6)] + [None] * 10 + [120 + i for i in range(8)]
        fc_part = _make_24h_day(us_aqi_seq=partial_seq, pm25_seq=[None] * 24)
        res_part = weather_chart.analyze_aqi_harm_window(fc_part.hourly_24h, sub_mode="us_aqi")
        self.assertTrue(res_part["has_data"])
        self.assertGreaterEqual(res_part["peak_val"], 120)
        im_part, m_part = weather_chart.render_weather_chart_base(fc_part, metric="aqi", sub_mode="us_aqi", is_dark=True)
        self.assertEqual(im_part.size, (430, 216))
        self.assertTrue(m_part.has_data)
        self.assertIsNone(weather_chart.sample_point_at_hour(m_part, 10.0)["value"])
        self.assertIsNotNone(weather_chart.sample_point_at_hour(m_part, 2.0)["value"])

        # All-None AQI chart renders empty state without drawing fake 0 curve
        im_empty, m_empty = weather_chart.render_weather_chart_base(fc_none, metric="aqi", sub_mode="us_aqi", lang="vi", is_dark=True)
        self.assertEqual(im_empty.size, (430, 216))
        self.assertFalse(m_empty.has_data)
        self.assertIsNone(weather_chart.sample_point_at_hour(m_empty, 12.0)["value"])

        # aqi_health_advisory None handling
        adv_none = weather_chart.aqi_health_advisory(None, {"pm2_5": (45.0, 125)}, lang="vi")
        self.assertEqual(adv_none["severity"], "nodata")
        self.assertFalse(adv_none["is_harmful"])
        self.assertEqual(adv_none["dominant_keys"], [])

        # Strict WAQI vs CAMS non-mixing
        cams_polls = {"pm2_5": (55.0, 149), "pm10": (80.0, 63)}
        adv_mixed_vi = weather_chart.aqi_health_advisory(
            162, cams_polls, lang="vi", aqi_source="waqi", pollutants_source="cams",
        )
        self.assertTrue(adv_mixed_vi["sources_mixed"])
        self.assertEqual(adv_mixed_vi["dominant_keys"], [])
        self.assertIn("WAQI", adv_mixed_vi["culprits_line"])
        self.assertNotIn("PM2.5", adv_mixed_vi["culprits_line"])

        adv_mixed_en = weather_chart.aqi_health_advisory(
            162, cams_polls, lang="en", aqi_source="waqi", pollutants_source="cams",
        )
        self.assertTrue(adv_mixed_en["sources_mixed"])
        self.assertEqual(adv_mixed_en["dominant_keys"], [])
        self.assertIn("WAQI", adv_mixed_en["culprits_line"])

        # WAQI without breakdown stays honest
        adv_waqi_only = weather_chart.aqi_health_advisory(162, None, lang="en", aqi_source="waqi")
        self.assertFalse(adv_waqi_only["sources_mixed"])
        self.assertEqual(adv_waqi_only["dominant_keys"], [])
        self.assertIn("WAQI", adv_waqi_only["culprits_line"])

    def test_full_2359_scrubbing_all_8_metrics_and_next_hour_0(self) -> None:
        h_2359 = weather_chart.MAX_SCRUB_HOUR
        self.assertAlmostEqual(h_2359, 23.0 + 59.0 / 60.0, places=9)

        # Build day with a distinct next_hour_0 so 23:30 & 23:59 interpolation is unmistakable.
        fc_no_next = _make_24h_day(sunrise_h=6, sunset_h=18, clear_code=1)
        fc_no_next.next_hour_0 = None
        h23 = fc_no_next.hourly_24h[23]

        next_pt = HourlyPoint(
            hour=0,
            time_label="00:00",
            temp_c=round(h23.temp_c - 6.0, 1),
            feels_like_c=round(h23.feels_like_c - 6.0, 1),
            weather_code=1,
            icon="moon",
            desc="Ít mây",
            rain_prob=min(100, h23.rain_prob + 40),
            rain_mm=round(h23.rain_mm + 4.0, 2),
            wind_kmh=round(h23.wind_kmh + 10.0, 1),
            wind_gust_kmh=round(h23.wind_gust_kmh + 12.0, 1),
            wind_dir_deg=180,
            humidity=min(100, h23.humidity + 16),
            uv_index=0.0,
            dew_point_c=round(h23.dew_point_c - 4.0, 1),
            visibility_km=max(1.0, h23.visibility_km - 6.0),
            pressure_hpa=round(h23.pressure_hpa + 4.0, 1),
            us_aqi=(h23.us_aqi or 60) + 48,
            eu_aqi=(h23.eu_aqi or 36) + 28,
            pm2_5=round((h23.pm2_5 or 18.0) + 20.0, 1),
            pm10=round((h23.pm10 or 25.0) + 24.0, 1),
            is_day=False,
        )
        fc_with_next = _make_24h_day(sunrise_h=6, sunset_h=18, clear_code=1)
        fc_with_next.next_hour_0 = next_pt

        # Verify ALL 8 metrics map [0, MAX_SCRUB_HOUR] <-> [plot_x1, plot_x2] identically
        for m_name in ALL_8_METRICS:
            sub = "prob" if m_name == "rain" else ("us_aqi" if m_name == "aqi" else ("actual" if m_name == "temp" else "auto"))
            _, m_with = weather_chart.render_weather_chart_base(fc_with_next, metric=m_name, sub_mode=sub, is_dark=True)
            _, m_none = weather_chart.render_weather_chart_base(fc_no_next, metric=m_name, sub_mode=sub, is_dark=True)
            self.assertIsNotNone(m_with.next_hour_0, f"{m_name} must preserve next_hour_0")
            self.assertIsNone(m_none.next_hour_0, f"{m_name} must preserve None next_hour_0")
            self.assertAlmostEqual(m_with.hour_to_x(0.0), m_with.plot_x1, places=6)
            self.assertAlmostEqual(m_with.hour_to_x(h_2359), m_with.plot_x2, places=6)
            self.assertAlmostEqual(m_with.x_to_hour(m_with.plot_x1), 0.0, places=6)
            self.assertAlmostEqual(m_with.x_to_hour(m_with.plot_x2), h_2359, places=6)

            sp_end_with = weather_chart.sample_point_at_hour(m_with, m_with.x_to_hour(m_with.plot_x2))
            sp_end_none = weather_chart.sample_point_at_hour(m_none, m_none.x_to_hour(m_none.plot_x2))
            self.assertEqual(sp_end_with["time_str"], "23:59", m_name)
            self.assertEqual(sp_end_none["time_str"], "23:59", m_name)
            self.assertAlmostEqual(sp_end_with["x"], m_with.plot_x2, places=6)
            self.assertAlmostEqual(sp_end_none["x"], m_none.plot_x2, places=6)
            self.assertIsNotNone(sp_end_with["value"], m_name)
            self.assertIsNotNone(sp_end_none["value"], m_name)

            # Without next_hour_0: 23:30 and 23:59 hold steady at hour 23 (zero crash/drop)
            sp_23_none = weather_chart.sample_point_at_hour(m_none, 23.0)
            sp_2330_none = weather_chart.sample_point_at_hour(m_none, 23.5)
            self.assertAlmostEqual(sp_2330_none["value"], sp_23_none["value"], places=4, msg=f"{m_name} hold 23:30")
            self.assertAlmostEqual(sp_end_none["value"], sp_23_none["value"], places=4, msg=f"{m_name} hold 23:59")

            # With next_hour_0: metrics that differ from hour 23 interpolate strictly toward next_hour_0
            if m_name != "uv":  # UV is 0.0 at night both at 23:00 and 00:00
                sp_23_with = weather_chart.sample_point_at_hour(m_with, 23.0)
                sp_2330_with = weather_chart.sample_point_at_hour(m_with, 23.5)
                self.assertNotAlmostEqual(
                    sp_end_with["value"], sp_23_with["value"], places=2,
                    msg=f"{m_name} should move toward next_hour_0 by 23:59",
                )
                lo_e = min(sp_23_with["value"], sp_end_with["value"]) - 1.5
                hi_e = max(sp_23_with["value"], sp_end_with["value"]) + 1.5
                self.assertGreaterEqual(sp_2330_with["value"], lo_e, m_name)
                self.assertLessEqual(sp_2330_with["value"], hi_e, m_name)

        # Missing optional pollutant on next_hour_0 holds steady at hour 23 instead of dropping to None
        next_no_aqi = HourlyPoint(
            hour=0, time_label="00:00", temp_c=14.0, feels_like_c=13.5,
            weather_code=0, icon="moon", desc="Quang đãng", rain_prob=0, rain_mm=0.0,
            wind_kmh=6.0, us_aqi=None, pm2_5=None, is_day=False,
        )
        fc_opt = _make_24h_day(sunrise_h=6, sunset_h=18)
        fc_opt.next_hour_0 = next_no_aqi
        _, m_opt = weather_chart.render_weather_chart_base(fc_opt, metric="aqi", sub_mode="us_aqi")
        sp_opt_23 = weather_chart.sample_point_at_hour(m_opt, 23.0)
        sp_opt_2359 = weather_chart.sample_point_at_hour(m_opt, h_2359)
        self.assertEqual(sp_opt_2359["us_aqi"], sp_opt_23["us_aqi"])
        self.assertEqual(sp_opt_2359["pm2_5"], sp_opt_23["pm2_5"])

        # Harm windows can span up to MAX_SCRUB_HOUR (no hard clip at 23.0)
        pts_late = _make_24h_day(us_aqi_seq=[50] * 22 + [130, 145]).hourly_24h
        aqi_win = weather_chart.analyze_aqi_harm_window(pts_late, sub_mode="us_aqi", next_hour_0=next_pt)
        self.assertTrue(aqi_win["has_data"])
        self.assertAlmostEqual(aqi_win["harm_range"][1], h_2359, places=6)
        self.assertTrue(aqi_win["window_str"].endswith("23:59"))

        pts_uv_late = _make_24h_day().hourly_24h
        pts_uv_late[23].uv_index = 4.5
        uv_next = HourlyPoint(
            hour=0, time_label="00:00", temp_c=18.0, feels_like_c=18.0,
            weather_code=0, icon="moon", desc="Quang đãng", rain_prob=0, rain_mm=0.0,
            wind_kmh=5.0, uv_index=4.0, is_day=False,
        )
        uv_win = weather_chart.analyze_uv_harm_window(pts_uv_late, lang="vi", next_hour_0=uv_next)
        self.assertAlmostEqual(uv_win["caution_range"][1], h_2359, places=6)
        self.assertTrue(uv_win["caution_str"].endswith("23:59"))

    def test_top3_pollutants_and_all6_contract(self) -> None:
        polls = {
            "pm2_5": (40.6, 114),
            "pm10": (68.2, 57),
            "o3": (118.0, 68),
            "no2": (42.0, 20),
            "so2": (18.5, 10),
            "co": (1450.0, 14),
        }
        adv_vi = weather_chart.aqi_health_advisory(114, polls, lang="vi")
        self.assertEqual(len(adv_vi["top_pollutants"]), 3)
        self.assertEqual(adv_vi["dominant_keys"], ["pm2_5", "o3", "pm10"])
        self.assertEqual([t[0] for t in adv_vi["top_pollutants"]], ["pm2_5", "o3", "pm10"])
        for nm in ("PM2.5", "O₃", "PM10"):
            self.assertIn(nm, adv_vi["culprits_line"])
        self.assertEqual(len(adv_vi["all_pollutants"]), 6)
        self.assertEqual([p["rank"] for p in adv_vi["all_pollutants"]], [1, 2, 3, 4, 5, 6])
        self.assertEqual([p["is_top3"] for p in adv_vi["all_pollutants"]], [True, True, True, False, False, False])
        co_row = next(p for p in adv_vi["all_pollutants"] if p["key"] == "co")
        self.assertEqual(co_row["unit"], "mg/m³")
        self.assertEqual(co_row["conc_str"], "1.45 mg/m³")

        # Moderate/good air still shows Top 3 (never just 1 when 3 are available)
        adv_en_mod = weather_chart.aqi_health_advisory(
            68,
            {"pm2_5": (18.4, 64), "pm10": (42.0, 39), "o3": (92.0, 43), "no2": (15.0, 7), "so2": (8.0, 4), "co": (500.0, 5)},
            lang="en",
        )
        self.assertEqual(len(adv_en_mod["top_pollutants"]), 3)
        self.assertEqual(adv_en_mod["dominant_keys"], ["pm2_5", "o3", "pm10"])
        self.assertIn("Top 3 pollutants:", adv_en_mod["culprits_line"])
        for nm in ("PM2.5", "O₃", "PM10"):
            self.assertIn(nm, adv_en_mod["culprits_line"])

        # Missing None pollutants stay None / "--" (never coerced to 0)
        partial_polls = {
            "pm2_5": (22.0, 72),
            "pm10": (None, None),
            "o3": (64.0, 30),
            "no2": (None, None),
            "so2": (0.0, 0),
            "co": (None, None),
        }
        adv_part = weather_chart.aqi_health_advisory(72, partial_polls, lang="vi")
        self.assertEqual(len(adv_part["top_pollutants"]), 3)
        self.assertEqual(adv_part["dominant_keys"], ["pm2_5", "o3", "so2"])
        self.assertEqual(len(adv_part["all_pollutants"]), 6)
        by_k = {p["key"]: p for p in adv_part["all_pollutants"]}
        self.assertEqual(by_k["so2"]["conc_val"], 0.0)
        self.assertEqual(by_k["so2"]["sub_aqi"], 0)
        for mk in ("pm10", "no2", "co"):
            self.assertIsNone(by_k[mk]["conc_val"])
            self.assertEqual(by_k[mk]["conc_str"], "--")
            self.assertIsNone(by_k[mk]["sub_aqi"])
            self.assertIsNone(by_k[mk]["rank"])
            self.assertFalse(by_k[mk]["is_top3"])

        # WAQI vs CAMS non-mixing preserved while all_pollutants remains tagged with source & unranked
        adv_mix = weather_chart.aqi_health_advisory(
            155, polls, lang="en", aqi_source="waqi", pollutants_source="cams",
        )
        self.assertTrue(adv_mix["sources_mixed"])
        self.assertEqual(adv_mix["top_pollutants"], [])
        self.assertEqual(adv_mix["dominant_keys"], [])
        self.assertEqual(len(adv_mix["all_pollutants"]), 6)
        self.assertTrue(all(p["rank"] is None and not p["is_top3"] for p in adv_mix["all_pollutants"]))
        self.assertTrue(all(p["source"] == "cams" for p in adv_mix["all_pollutants"]))

    def test_crisp_6x_icons_all_8_metrics_and_hero(self) -> None:
        import icon_renderer

        for mk in ALL_8_METRICS:
            ic_chart = weather_chart.render_metric_icon(mk, size=18, color_hex="#E8EEF5")
            ic_ref = icon_renderer.render_metric_icon_rgba(mk, 18, "#E8EEF5")
            self.assertEqual(ic_chart.size, (18, 18))
            self.assertEqual(_img_diff_sum(ic_chart, ic_ref), 0, f"metric icon {mk} must delegate to icon_renderer")
            # Ensure returned image is independent copy (mutating won't poison cache)
            self.assertIsNot(ic_chart, ic_ref)

        for st in STYLES:
            for is_dark in (True, False):
                h_chart = weather_chart.render_hero_weather_icon("partly_night", size=34, is_dark=is_dark, style=st)
                h_ref = icon_renderer.render_weather_icon_rgba("partly_night", 34, style=st, is_dark=is_dark)
                self.assertEqual(_img_diff_sum(h_chart, h_ref), 0, f"hero icon {st}/{is_dark} must delegate to icon_renderer")
                self.assertIsNot(h_chart, h_ref)

    def test_generate_preview_composite(self) -> None:
        os.makedirs(os.path.dirname(PREVIEW_PATH), exist_ok=True)
        W, H = 940, 740
        sheet = Image.new("RGBA", (W, H), (22, 24, 29, 255))
        d = ImageDraw.Draw(sheet)
        font = weather_chart._load_chart_font(13, bold=True)
        font_sm = weather_chart._load_chart_font(11, bold=False)

        d.text((20, 12), "weather_chart.py Wave 2 Preview (Mock Data Only) — 6x Icons + 00:00..23:59 + next_hour_0", font=font, fill=(240, 242, 246, 255))
        d.text((20, 32), "6 Styles x Light/Dark Hero Icons (6x SS): sun | partly | moon | partly_night | rain | storm", font=font_sm, fill=(170, 176, 188, 255))

        # Rows 1-2: 6 styles x Dark / Light hero icon strips
        for idx, st in enumerate(STYLES):
            x_base = 20 + idx * 150
            for r_i, is_dark in enumerate((True, False)):
                y_base = 54 + r_i * 54
                card_bg = (30, 34, 42, 255) if is_dark else (242, 245, 248, 255)
                lbl_c = (210, 214, 222, 255) if is_dark else (48, 54, 64, 255)
                d.rounded_rectangle((x_base, y_base, x_base + 144, y_base + 48), radius=8, fill=card_bg)
                d.text((x_base + 6, y_base + 2), f"{st} {'dark' if is_dark else 'light'}", font=font_sm, fill=lbl_c)
                for k_i, kind in enumerate(("sun", "partly", "moon", "partly_night", "rain", "storm")):
                    ic = weather_chart.render_hero_weather_icon(kind, size=22, is_dark=is_dark, style=st)
                    sheet.alpha_composite(ic, dest=(x_base + 4 + k_i * 23, y_base + 22))

        # Metric icons row (all 8 metrics via 6x icon_renderer)
        d.text((20, 170), "All 8 Metric Icons (6x AA via icon_renderer):", font=font_sm, fill=(195, 200, 210, 255))
        for mi, mk in enumerate(ALL_8_METRICS):
            bx = 290 + mi * 78
            d.rounded_rectangle((bx, 166, bx + 72, 190), radius=6, fill=(36, 40, 48, 255))
            mic = weather_chart.render_metric_icon(mk, size=18, color_hex="#E8EEF5")
            sheet.alpha_composite(mic, dest=(bx + 4, 169))
            d.text((bx + 25, 171), mk[:5], font=font_sm, fill=(210, 216, 224, 255))

        # Row 3: 24h temp chart with next_hour_0 + scrubber dot at exact 23:59 (right edge!)
        h_2359 = weather_chart.MAX_SCRUB_HOUR
        fc_demo = _make_24h_day(sunrise_h=6, sunset_h=18, clear_code=2)
        h23 = fc_demo.hourly_24h[23]
        fc_demo.next_hour_0 = HourlyPoint(
            hour=0, time_label="00:00", temp_c=round(h23.temp_c - 4.5, 1),
            feels_like_c=round(h23.feels_like_c - 4.5, 1), weather_code=0, icon="moon",
            desc="Quang đãng", rain_prob=5, rain_mm=0.0, wind_kmh=6.0, uv_index=0.0,
            dew_point_c=10.0, visibility_km=14.0, pressure_hpa=1014.0, us_aqi=128, pm2_5=46.0, is_day=False,
        )
        c_dark, m_dark = weather_chart.render_weather_chart_base(
            fc_demo, metric="temp", now_hour=h_2359, current_override=None, is_dark=True, style="aqua", lang="vi",
        )
        c_light, m_light = weather_chart.render_weather_chart_base(
            fc_demo, metric="temp", now_hour=h_2359, current_override=None, is_dark=False, style="botanical", lang="en",
        )
        # Overlay crisp scrubber knob at exact right edge (23:59)
        knob_d = weather_chart.render_scrubber_dot(21, outer_hex="#FFFFFF", ring_hex="#4EA8F0", core_hex="#FFFFFF", is_dark=True)
        knob_l = weather_chart.render_scrubber_dot(21, outer_hex="#FFFFFF", ring_hex="#2B6E90", core_hex="#FFFFFF", is_dark=False)
        sp_d = weather_chart.sample_point_at_hour(m_dark, h_2359)
        sp_l = weather_chart.sample_point_at_hour(m_light, h_2359)
        c_dark.alpha_composite(knob_d, dest=(int(round(sp_d["x"] - 10)), int(round(sp_d["y"] - 10))))
        c_light.alpha_composite(knob_l, dest=(int(round(sp_l["x"] - 10)), int(round(sp_l["y"] - 10))))

        d.text((20, 200), "23:59 Right-Edge Scrubber + Smooth next_hour_0 Tail + 6x Strip Icons — aqua dark (VI) & botanical light (EN)", font=font_sm, fill=(195, 200, 210, 255))
        sheet.alpha_composite(c_dark, dest=(20, 218))
        sheet.alpha_composite(c_light, dest=(490, 218))

        # Row 4: AQI Top 3 summary banner + Partial-None AQI gap chart with next_hour_0
        adv_demo = weather_chart.aqi_health_advisory(
            128,
            {"pm2_5": (40.6, 114), "pm10": (68.2, 57), "o3": (118.0, 68), "no2": (42.0, 20), "so2": (18.5, 10), "co": (1450.0, 14)},
            lang="vi",
        )
        d.rounded_rectangle((20, 448, 920, 492), radius=8, fill=(46, 36, 26, 255), outline=(218, 152, 56, 255))
        d.text((34, 453), adv_demo["banner_title"], font=font, fill=(252, 208, 112, 255))
        d.text((34, 472), adv_demo["culprits_line"], font=font_sm, fill=(240, 224, 196, 255))

        fc_none = _make_24h_day(us_aqi_seq=[None] * 24, pm25_seq=[None] * 24)
        c_empty, _ = weather_chart.render_weather_chart_base(
            fc_none, metric="aqi", sub_mode="us_aqi", is_dark=True, style="aqua", lang="vi",
        )
        part_seq: list[int | None] = [65, 72, 85, 92, 108, 122] + [None] * 8 + [142, 155, 162, 148, 130, 112, 96, 84, 76, 70]
        fc_part = _make_24h_day(us_aqi_seq=part_seq, pm25_seq=[None] * 24)
        fc_part.next_hour_0 = HourlyPoint(
            hour=0, time_label="00:00", temp_c=16.0, feels_like_c=16.0, weather_code=0,
            icon="moon", desc="Quang đãng", rain_prob=0, rain_mm=0.0, wind_kmh=5.0,
            us_aqi=115, pm2_5=None, is_day=False,
        )
        c_part, _ = weather_chart.render_weather_chart_base(
            fc_part, metric="aqi", sub_mode="us_aqi", now_hour=16.5, is_dark=False, style="serif", lang="en",
        )
        d.text((20, 498), "Honest Missing AQI (all None) & Partial AQI (gap preserved + smooth 23:00->23:59 next_hour_0 tail)", font=font_sm, fill=(195, 200, 210, 255))
        sheet.alpha_composite(c_empty, dest=(20, 514))
        sheet.alpha_composite(c_part, dest=(490, 514))

        sheet.convert("RGB").save(PREVIEW_PATH, "PNG")
        self.assertTrue(os.path.isfile(PREVIEW_PATH))
        self.assertGreater(os.path.getsize(PREVIEW_PATH), 10000)


if __name__ == "__main__":
    unittest.main()
