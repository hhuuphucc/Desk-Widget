"""Stage 2 Renderer verification tests & visual preview generator (mock/public data only)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import os
import statistics
import tempfile
import time
import unittest
from PIL import Image, ImageChops, ImageDraw

from calendar_client import (
    CalendarEvent,
    CalendarSummary,
    DEFAULT_CALENDAR_COLORS,
    LOCAL_CALENDAR_ID,
)
import icon_renderer
from lunar_vi import solar_to_lunar
import renderer
from renderer import (
    HitRegion,
    LUNAR_SPECIAL_DOT_COLOR,
    SCREEN_H,
    SCREEN_W,
    _ScaledDraw,
    _draw_net_arrow,
    _draw_section_glyph,
    _draw_weather_icon,
    _select_day_event_dots,
    _select_day_source_dots,
    _wrap_two_lines_split,
    export_esl_bitmap,
    patch_widget_system_stats,
    render_widget_cached,
    render_widget_image,
    render_widget_with_hits,
    resolve_theme,
)
from system_client import SystemStats
from weather_client import DayForecast, WeatherData, select_weather_alert_badge

STYLES = ("aqua", "pixel", "xiaomi", "botanical", "serif", "sans")
MODES = ("light", "dark")
LANGS = ("vi", "en")
SCALES = (0.85, 1.0, 1.25, 1.4)
ARTIFACT_DIR = os.path.join(tempfile.gettempdir(), "desk-widget-test-previews")
PREVIEW_PATH = os.path.join(ARTIFACT_DIR, "renderer_v2_preview.png")


def _find_hit(hits: list[HitRegion], x: int, y: int) -> HitRegion | None:
    """First-match hit lookup mirroring widget.py behavior."""
    for h in hits:
        if h.contains(x, y):
            return h
    return None


def _make_tz():
    return timezone(timedelta(hours=7))


def _make_weather(
    city: str = "Hà Nội",
    temp: int = 24,
    code: int = 1,
    icon: str = "sun",
    desc: str = "Nắng nhẹ",
    is_day: bool = True,
    us_aqi: int | None = 42,
    uv: float = 3.0,
    now_date: date = date(2026, 8, 15),
) -> WeatherData:
    weekly = [
        DayForecast(
            date_obj=now_date + timedelta(days=i),
            weekday=["T2", "T3", "T4", "T5", "T6", "T7", "CN"][(now_date + timedelta(days=i)).weekday()],
            temp_min=20 + (i % 3),
            temp_max=29 + (i % 4),
            rain_prob=10 * (i % 5),
            icon=("sun", "partly", "cloud", "rain", "storm")[i % 5],
            desc="Ít mây",
        )
        for i in range(7)
    ]
    return WeatherData(
        city=city,
        current_temp=temp,
        current_desc=desc,
        current_icon=icon,
        today_min=20,
        today_max=30,
        today_rain_prob=25,
        weekly=weekly,
        fetched_at=datetime(2026, 8, 15, 22, 0, tzinfo=_make_tz()),
        current_humidity=68,
        current_wind=12,
        timezone="Asia/Ho_Chi_Minh",
        current_code=code,
        current_uv=uv,
        current_us_aqi=us_aqi,
        current_is_day=is_day,
    )


def _make_calendar(
    today: date = date(2026, 8, 15),
    events_today: list[CalendarEvent] | None = None,
    events_by_date: dict[date, list[CalendarEvent]] | None = None,
) -> CalendarSummary:
    ev_today = events_today if events_today is not None else []
    by_date = dict(events_by_date) if events_by_date is not None else {}
    if ev_today and today not in by_date:
        by_date[today] = list(ev_today)
    return CalendarSummary(
        events_today=ev_today,
        upcoming_events=[],
        done_count=sum(1 for e in ev_today if e.is_done),
        has_urls=True,
        events_by_date=by_date,
        last_synced=datetime.combine(today, datetime.min.time(), tzinfo=_make_tz()),
    )


def _make_event(
    title: str,
    start: datetime,
    end: datetime,
    source_id: str,
    source_color: str,
    calendar_name: str = "Work",
    source_kind: str = "ics",
    is_all_day: bool = False,
    is_done: bool = False,
    is_ongoing: bool = False,
    is_recurring: bool = False,
) -> CalendarEvent:
    return CalendarEvent(
        title=title,
        start=start,
        end=end,
        is_all_day=is_all_day,
        is_done=is_done,
        is_ongoing=is_ongoing,
        calendar_name=calendar_name,
        source_id=source_id,
        source_color=source_color,
        source_kind=source_kind,
        is_recurring=is_recurring,
    )


def _make_stats(
    cpu_pct: int = 28,
    ram_pct: int = 54,
    ram_used_gb: float = 17.3,
    ram_total_gb: float = 32.0,
    gpu_pct: int | None = 19,
    gpu_name: str = "RTX 4070",
    gpu_vram_used_mb: int | None = 2400,
    gpu_vram_total_mb: int | None = 8192,
    cpu_temp_c: float | None = 58.0,
    gpu_temp_c: float | None = 49.0,
    down_bps: float | None = 2_450_000.0,
    up_bps: float | None = 420_000.0,
) -> SystemStats:
    return SystemStats(
        cpu_pct=cpu_pct,
        ram_pct=ram_pct,
        ram_used_gb=ram_used_gb,
        ram_total_gb=ram_total_gb,
        gpu_pct=gpu_pct,
        gpu_name=gpu_name,
        gpu_vram_used_mb=gpu_vram_used_mb,
        gpu_vram_total_mb=gpu_vram_total_mb,
        cpu_temp_c=cpu_temp_c,
        gpu_temp_c=gpu_temp_c,
        net_down_bytes_per_sec=down_bps,
        net_up_bytes_per_sec=up_bps,
    )


def _diff_pixel_count(a: Image.Image, b: Image.Image) -> int:
    diff = ImageChops.difference(a.convert("RGB"), b.convert("RGB"))
    hist = diff.histogram()
    # Count channels with non-zero differences across RGB
    nonzero = sum(hist[i] for i in range(len(hist)) if (i % 256) > 8)
    return nonzero


def _wcag_contrast(hex_a: str, hex_b: str) -> float:
    def _lum(hx: str) -> float:
        h = hx.lstrip("#")
        vals = [int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
        lin = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in vals]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    la, lb = _lum(hex_a), _lum(hex_b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


class TestRendererStage2(unittest.TestCase):
    def test_day_night_weather_icons_all_24_combos(self):
        """moon & partly_night render crisp distinct icons vs sun & partly in all 6 styles x Light/Dark x VI/EN."""
        for st in STYLES:
            for md in MODES:
                th = resolve_theme(md, style=st)
                bg = renderer._modern_card_spec(th)["bento_wx"] if renderer.is_modern_desktop_style(th) else th.paper
                rendered: dict[str, Image.Image] = {}
                for kind in ("sun", "moon", "partly", "partly_night", "cloud", "rain", "storm"):
                    im = Image.new("RGBA", (32, 32), bg)
                    d = _ScaledDraw(ImageDraw.Draw(im), scale=2.0, img=im)
                    _draw_weather_icon(d, 1, 1, kind, th)
                    rendered[kind] = im
                    # Must be non-empty relative to pure background
                    blank = Image.new("RGBA", (32, 32), bg)
                    self.assertGreater(_diff_pixel_count(im, blank), 12, f"{st}/{md}/{kind} looks blank")

                self.assertGreater(_diff_pixel_count(rendered["moon"], rendered["sun"]), 30, f"{st}/{md} moon vs sun")
                self.assertGreater(
                    _diff_pixel_count(rendered["partly_night"], rendered["partly"]),
                    25,
                    f"{st}/{md} partly_night vs partly",
                )
                self.assertGreater(
                    _diff_pixel_count(rendered["moon"], rendered["partly_night"]),
                    30,
                    f"{st}/{md} moon vs partly_night",
                )

        # Also check full widget render at night keeps daytime icons in weekly row
        now = datetime(2026, 8, 15, 22, 30, tzinfo=_make_tz())
        wx_night = _make_weather(code=1, icon="moon", desc="Ít mây", is_day=False, us_aqi=35, uv=0.0)
        wx_day = _make_weather(code=1, icon="sun", desc="Nắng nhẹ", is_day=True, us_aqi=35, uv=0.0)
        for st in STYLES:
            for md in MODES:
                for lang in LANGS:
                    img_n, hits_n, _, _ = render_widget_with_hits(
                        _make_calendar(now.date()), wx_night, _make_stats(),
                        theme_mode=md, style=st, lang=lang, now=now,
                    )
                    img_d, _, _, _ = render_widget_with_hits(
                        _make_calendar(now.date()), wx_day, _make_stats(),
                        theme_mode=md, style=st, lang=lang, now=now,
                    )
                    self.assertEqual(img_n.size, (SCREEN_W, SCREEN_H))
                    # Weather header icon region differs between night moon and day sun
                    crop_n = img_n.crop((8, 130, 28, 150))
                    crop_d = img_d.crop((8, 130, 28, 150))
                    self.assertGreater(_diff_pixel_count(crop_n, crop_d), 10, f"{st}/{md}/{lang} night header diff")
                    # Daily overview strip should keep daytime icons
                    weekly_hits = [h for h in hits_n if h.action == "select_weather_day"]
                    self.assertEqual(len(weekly_hits), 7)

    def test_badge_priority_contrast_and_hit_ordering(self):
        """At most 1 badge, open_weather_metric strictly BEFORE open_weather_today, WCAG contrast >= 4.5:1."""
        now = datetime(2026, 8, 15, 13, 15, tzinfo=_make_tz())
        cal = _make_calendar(now.date())
        stats = _make_stats()

        # Verify contrast ratios for every badge tier across light/dark
        for md in MODES:
            th = resolve_theme(md, style="aqua")
            for kind in ("aqi", "uv"):
                for score in (1, 2, 3, 4):
                    bg, fg = renderer._weather_badge_colors(kind, score, th)
                    self.assertGreaterEqual(
                        _wcag_contrast(bg, fg),
                        4.5,
                        f"Low badge contrast for {md}/{kind}/score={score}: {bg} vs {fg}",
                    )

        # Case 1: below threshold -> no open_weather_metric hit
        wx_ok = _make_weather(us_aqi=100, uv=5.9, now_date=now.date())
        self.assertIsNone(select_weather_alert_badge(wx_ok))
        _, hits_ok, _, _ = render_widget_with_hits(cal, wx_ok, stats, theme_mode="light", style="aqua", now=now)
        self.assertEqual(len([h for h in hits_ok if h.action == "open_weather_metric"]), 0)

        # Case 2: dual alerts (135, 8.2) -> UV wins
        wx_uv = _make_weather(
            city="Thành phố Hồ Chí Minh Metropolitan Area",
            temp=-18,
            us_aqi=135,
            uv=8.2,
            now_date=now.date(),
        )
        # Case 3: dual alerts (165, 8.2) -> AQI wins
        wx_aqi = _make_weather(
            city="Rio de Janeiro Metropolitan Area",
            temp=-18,
            us_aqi=165,
            uv=8.2,
            now_date=now.date(),
        )
        for wx, expected_kind in ((wx_uv, "uv"), (wx_aqi, "aqi")):
            for st in STYLES:
                for md in MODES:
                    for lang in LANGS:
                        img, hits, _, _ = render_widget_with_hits(
                            cal, wx, stats, theme_mode=md, style=st, lang=lang, now=now,
                        )
                        metric_hits = [(i, h) for i, h in enumerate(hits) if h.action == "open_weather_metric"]
                        today_hits = [(i, h) for i, h in enumerate(hits) if h.action == "open_weather_today"]
                        self.assertEqual(len(metric_hits), 1, f"Expected 1 badge for {st}/{md}/{lang}")
                        self.assertEqual(len(today_hits), 1)
                        m_idx, m_hit = metric_hits[0]
                        t_idx, t_hit = today_hits[0]
                        self.assertEqual(m_hit.payload, expected_kind)
                        self.assertLess(m_idx, t_idx, "open_weather_metric MUST precede open_weather_today!")
                        # Badge lies strictly inside the 182px weather column (lx=10..192)
                        self.assertGreaterEqual(m_hit.x1, 9)
                        self.assertLessEqual(m_hit.x2, 193)
                        self.assertGreaterEqual(m_hit.y1, 130)
                        self.assertLessEqual(m_hit.y2, 150)
                        # First-match hit lookup at badge center returns open_weather_metric
                        bx = (m_hit.x1 + m_hit.x2) // 2
                        by = (m_hit.y1 + m_hit.y2) // 2
                        hit = _find_hit(hits, bx, by)
                        self.assertIsNotNone(hit)
                        self.assertEqual(hit.action, "open_weather_metric")
                        self.assertEqual(hit.payload, expected_kind)
                        # Clicking Row 2 below badge triggers open_weather_today
                        hit2 = _find_hit(hits, 40, t_hit.y2 - 4)
                        self.assertIsNotNone(hit2)
                        self.assertEqual(hit2.action, "open_weather_today")
                        self.assertEqual(img.size, (SCREEN_W, SCREEN_H))

    def test_calendar_source_dots_ordering_duplicates_six_row_and_esl(self):
        """Max 3 distinct dots in config-then-local order, duplicate names distinguished, 6-row & today==selected & ESL."""
        tz = _make_tz()
        # August 2026 starts Saturday -> 6 calendar rows!
        today = date(2026, 8, 15)
        s0 = datetime(2026, 8, 15, 9, 0, tzinfo=tz)
        e0 = datetime(2026, 8, 15, 10, 0, tzinfo=tz)

        # 4 distinct sources, including TWO calendars both named "Work" with different IDs & colors,
        # plus multiple events from same source ("cal-a") and a local reminder.
        evs_day = [
            _make_event("Local Note", s0, e0, LOCAL_CALENDAR_ID, "", calendar_name="Nhắc riêng", source_kind="local"),
            _make_event("Work #2", s0, e0, "cal-b", "#DC2626", calendar_name="Work"),
            _make_event("Work #1a", s0, e0, "cal-a", "#2B6CB0", calendar_name="Work"),
            _make_event("Work #1b", s0 + timedelta(hours=1), e0 + timedelta(hours=1), "cal-a", "#2B6CB0", calendar_name="Work"),
            _make_event("Extra", s0, e0, "cal-c", "#16A34A", calendar_name="Study"),
        ]

        # Test dot selection order: config order [cal-b, cal-a, cal-c] then local -> max 3 = [cal-b, cal-a, cal-c]
        dots_3 = _select_day_source_dots(
            evs_day, source_order=["cal-b", "cal-a", "cal-c"], local_calendar_color="#9333EA", max_dots=3
        )
        self.assertEqual(dots_3, ["#DC2626", "#2B6CB0", "#16A34A"])

        # With only [cal-a, cal-b] (local comes after config order) -> [cal-a, cal-b, local_color]
        evs_with_local = [evs_day[0], evs_day[1], evs_day[2]]
        dots_local_last = _select_day_source_dots(
            evs_with_local, source_order=["cal-a", "cal-b"], local_calendar_color="#9333EA", max_dots=3
        )
        self.assertEqual(dots_local_last, ["#2B6CB0", "#DC2626", "#9333EA"])

        # Duplicate-named calendars with different source_id/source_color MUST both appear
        dup_evs = [evs_day[1], evs_day[2]]
        dots_dup = _select_day_source_dots(dup_evs, source_order=["cal-a", "cal-b"], max_dots=3)
        self.assertEqual(dots_dup, ["#2B6CB0", "#DC2626"])

        # Duplicate events from same source_id collapse to 1 dot
        same_src = [evs_day[2], evs_day[3]]
        self.assertEqual(len(_select_day_source_dots(same_src, source_order=["cal-a"])), 1)

        # Fallback to DEFAULT_CALENDAR_COLORS when source_color is missing
        no_col = [_make_event("X", s0, e0, "cal-x", "", calendar_name="X")]
        self.assertEqual(_select_day_source_dots(no_col), [DEFAULT_CALENDAR_COLORS[0]])

        # Full render with 6-row month, >2 events today (so month_top_y=92), recurring & overnight events, today==selected
        overnight_ev = _make_event(
            "Overnight Deploy",
            datetime(2026, 8, 14, 23, 0, tzinfo=tz),
            datetime(2026, 8, 15, 2, 0, tzinfo=tz),
            "cal-b", "#DC2626", calendar_name="Ops", is_ongoing=True,
        )
        rec_ev = _make_event(
            "Daily Sync",
            s0, e0, "cal-a", "#2B6CB0", calendar_name="Work", is_recurring=True,
        )
        by_date = {
            today: evs_day + [overnight_ev],
            date(2026, 8, 14): [overnight_ev],
            date(2026, 8, 30): [rec_ev],  # bottom (6th) row of August 2026!
            date(2026, 8, 31): dup_evs,   # very last cell of 6th row!
        }
        cal = _make_calendar(today, events_today=[overnight_ev, rec_ev, evs_day[0]], events_by_date=by_date)
        wx = _make_weather(now_date=today)
        stats = _make_stats()

        for st in STYLES:
            for md in MODES:
                img, hits, screen_1x, _ = render_widget_with_hits(
                    cal, wx, stats, theme_mode=md, style=st, lang="vi",
                    now=datetime(2026, 8, 15, 10, 0, tzinfo=tz),
                    view_year=2026, view_month=8, selected_date=today,
                    source_order=["cal-a", "cal-b"],
                    local_calendar_color="#9333EA",
                )
                self.assertEqual(img.size, (SCREEN_W, SCREEN_H))
                # Verify 6-row month bottom row fits strictly inside card/bento bottom (y <= 218)
                day_hits = [h for h in hits if h.action == "select_date" and isinstance(h.payload, date)]
                aug31_hits = [h for h in day_hits if h.payload == date(2026, 8, 31)]
                self.assertTrue(aug31_hits, f"Aug 31 missing in {st}/{md}")
                self.assertLessEqual(aug31_hits[0].y2, 218)
                # Ensure no adjacent calendar cell hit regions overlap vertically
                aug24_hits = [h for h in day_hits if h.payload == date(2026, 8, 24)]
                self.assertLess(aug24_hits[0].y2, aug31_hits[0].y1)

                # Compare rendered dot-strip inside cell with vs without events on Aug 31
                cal_empty = _make_calendar(today)
                img_e, _, _, _ = render_widget_with_hits(
                    cal_empty, wx, stats, theme_mode=md, style=st, lang="vi",
                    now=datetime(2026, 8, 15, 10, 0, tzinfo=tz),
                    view_year=2026, view_month=8, selected_date=today,
                )
                cell = aug31_hits[0]
                self.assertGreater(
                    _diff_pixel_count(
                        img.crop((cell.x1, cell.y2 - 5, cell.x2, cell.y2)),
                        img_e.crop((cell.x1, cell.y2 - 5, cell.x2, cell.y2)),
                    ),
                    3,
                    f"Dots missing on Aug 31 for {st}/{md}",
                )

                # 3-color ESL export check
                if st == "sans" and md == "light":
                    with tempfile.TemporaryDirectory() as tmp:
                        esl_path = os.path.join(tmp, "esl.png")
                        export_esl_bitmap(screen_1x, esl_path)
                        with Image.open(esl_path) as esl_im:
                            self.assertEqual(esl_im.size, (296, 128))
                            rgb_esl = esl_im.convert("RGB")
                            px_data = rgb_esl.get_flattened_data() if hasattr(rgb_esl, "get_flattened_data") else rgb_esl.getdata()
                            colors = set(px_data)
                            self.assertLessEqual(len(colors), 3)

    def test_four_row_system_hits_edge_cases_and_multi_patch_scales(self):
        """Exact 4 inspect_system hits (ram, cpu, gpu, net) + toggle_temp_unit before & after patching at 4 scales."""
        now = datetime(2026, 8, 15, 14, 0, tzinfo=_make_tz())
        cal = _make_calendar(now.date())
        wx = _make_weather(now_date=now.date())
        edge_cases = [
            _make_stats(cpu_pct=100, ram_pct=100, ram_used_gb=128.0, ram_total_gb=128.0,
                        gpu_pct=100, gpu_vram_used_mb=24576, gpu_vram_total_mb=24576,
                        down_bps=999_000_000.0, up_bps=888_000_000.0),
            _make_stats(cpu_pct=0, ram_pct=12, ram_used_gb=2.0, ram_total_gb=16.0,
                        gpu_pct=None, gpu_name="iGPU", gpu_vram_used_mb=None, gpu_vram_total_mb=None,
                        cpu_temp_c=45.0, gpu_temp_c=None, down_bps=None, up_bps=None),
            _make_stats(cpu_pct=42, ram_pct=65, ram_used_gb=20.8, ram_total_gb=32.0,
                        gpu_pct=55, down_bps=450.0, up_bps=1_250_000.0),
        ]

        for scale in SCALES:
            for st in STYLES:
                for md in MODES:
                    for lang in LANGS:
                        img, hits, screen_1x, _, cache = render_widget_cached(
                            cal, wx, edge_cases[0],
                            theme_mode=md, style=st, lang=lang, scale=scale, now=now,
                        )
                        exp_w = max(240, int(round(SCREEN_W * scale)))
                        exp_h = max(112, int(round(SCREEN_H * scale)))
                        self.assertEqual(img.size, (exp_w, exp_h))
                        self.assertEqual(screen_1x.size, (SCREEN_W, SCREEN_H))

                        def _check_sys_hits(hit_list: list[HitRegion], label: str) -> None:
                            sys_hits = [h for h in hit_list if h.action == "inspect_system"]
                            kinds = [h.payload for h in sys_hits]
                            self.assertEqual(kinds, ["ram", "cpu", "gpu", "net"], f"{label}: {kinds}")
                            t_hits = [h for h in hit_list if h.action == "toggle_temp_unit"]
                            self.assertEqual(len(t_hits), 1, f"{label}: missing toggle_temp_unit")
                            # Ensure vertical non-overlap across toggle_temp_unit + 4 system rows
                            ordered = [t_hits[0], *sys_hits]
                            for a, b in zip(ordered, ordered[1:]):
                                self.assertLess(a.y2, b.y1, f"{label}: {a.action}/{a.payload} overlaps {b.action}/{b.payload}")
                            # Verify first-match hit lookup at each row center
                            for sh in sys_hits:
                                cx = (sh.x1 + sh.x2) // 2
                                cy = (sh.y1 + sh.y2) // 2
                                found = _find_hit(hit_list, cx, cy)
                                self.assertIsNotNone(found)
                                self.assertEqual((found.action, found.payload), ("inspect_system", sh.payload))

                        _check_sys_hits(hits, f"before/{scale}/{st}/{md}/{lang}")

                        # Multiple consecutive patches cycling edge cases + unit toggle
                        for p_idx, st_data in enumerate(edge_cases):
                            unit = "F" if p_idx % 2 else "C"
                            _, p_hits, _ = patch_widget_system_stats(cache, st_data, temp_unit=unit, lang=lang)
                            _check_sys_hits(p_hits, f"after#{p_idx}/{scale}/{st}/{md}/{lang}")

        # Verify backward-compatible positional/kwarg calls to render_widget_image
        img_compat = render_widget_image(cal, wx, edge_cases[2], theme_mode="light", style="aqua", now=now)
        self.assertEqual(img_compat.size, (SCREEN_W, SCREEN_H))

    def test_patch_widget_system_stats_benchmark(self):
        """Benchmark patch_widget_system_stats (10 warmups + 100 runs x 24 combos) at scale=1.0 and 1.25."""
        now = datetime(2026, 8, 15, 14, 0, tzinfo=_make_tz())
        cal = _make_calendar(now.date())
        wx = _make_weather(now_date=now.date())
        samples = [
            _make_stats(
                cpu_pct=(15 + i * 7) % 101,
                ram_pct=(30 + i * 5) % 101,
                ram_used_gb=8.0 + (i % 16) * 0.8,
                ram_total_gb=32.0,
                gpu_pct=(10 + i * 9) % 101,
                cpu_temp_c=50.0 + (i % 20),
                gpu_temp_c=44.0 + (i % 18),
                down_bps=float((i * 125_000) % 12_500_000),
                up_bps=float((i * 42_000) % 3_500_000),
            )
            for i in range(110)
        ]

        print("\n=== patch_widget_system_stats Benchmark (10 warmup + 100 runs x 24 combos) ===")
        for scale in (1.0, 1.25):
            all_ms: list[float] = []
            per_style: dict[str, list[float]] = {st: [] for st in STYLES}
            for st in STYLES:
                for md in MODES:
                    for lang in LANGS:
                        _, _, _, _, cache = render_widget_cached(
                            cal, wx, samples[0],
                            theme_mode=md, style=st, lang=lang, scale=scale, now=now,
                        )
                        for i in range(10):
                            patch_widget_system_stats(cache, samples[i], temp_unit="C", lang=lang)
                        combo_ms: list[float] = []
                        for i in range(10, 110):
                            t0 = time.perf_counter()
                            patch_widget_system_stats(cache, samples[i], temp_unit="C", lang=lang)
                            combo_ms.append((time.perf_counter() - t0) * 1000.0)
                        all_ms.extend(combo_ms)
                        per_style[st].extend(combo_ms)

            all_ms.sort()
            med = statistics.median(all_ms)
            p95 = all_ms[int(len(all_ms) * 0.95) - 1]
            print(f"scale={scale:.2f} | OVERALL median={med:.2f} ms | p95={p95:.2f} ms | max={all_ms[-1]:.2f} ms")
            for st in STYLES:
                s_ms = sorted(per_style[st])
                s_med = statistics.median(s_ms)
                s_p95 = s_ms[int(len(s_ms) * 0.95) - 1]
                print(f"  {st:10s} | median={s_med:.2f} ms | p95={s_p95:.2f} ms")

            if abs(scale - 1.0) < 1e-6:
                self.assertLess(p95, 6.0, f"p95 {p95:.2f} ms exceeded 6.0 ms target at scale=1.0!")

    def test_header_has_no_clock_multiple_styles_and_times(self):
        """Top-left header must omit HH:MM clock across all 6 styles x Light/Dark x VI/EN."""
        cal = _make_calendar(date(2026, 12, 25))
        wx = _make_weather(now_date=date(2026, 12, 25), us_aqi=40, uv=2.0)
        stats = _make_stats()
        t1 = datetime(2026, 12, 25, 8, 15, tzinfo=_make_tz())
        t2 = datetime(2026, 12, 25, 22, 48, tzinfo=_make_tz())

        for st in STYLES:
            for md in MODES:
                for lang in LANGS:
                    im1, _, _, _ = render_widget_with_hits(
                        cal, wx, stats, owner_name="Desk Widget", owner_align="left",
                        theme_mode=md, style=st, lang=lang, now=t1,
                    )
                    im2, _, _, _ = render_widget_with_hits(
                        cal, wx, stats, owner_name="Desk Widget", owner_align="left",
                        theme_mode=md, style=st, lang=lang, now=t2,
                    )
                    hdr1 = im1.crop((0, 0, SCREEN_W, 25))
                    hdr2 = im2.crop((0, 0, SCREEN_W, 25))
                    self.assertEqual(
                        _diff_pixel_count(hdr1, hdr2),
                        0,
                        f"Header changed between 08:15 and 22:48 in {st}/{md}/{lang} — clock leak!",
                    )

    def test_today_redesign_single_vs_multi_bullet_wrap_ellipsis_and_6row(self):
        """1-event uses enlarged font; >=2 uses compact font; bullet dot; max 2 lines + '...'; 6-row fits."""
        tz = _make_tz()
        today = date(2026, 8, 15)
        now = datetime(2026, 8, 15, 9, 30, tzinfo=tz)
        wx = _make_weather(now_date=today)
        stats = _make_stats()

        # Font hierarchy check: enlarged single-event font strictly larger than compact multi-event font
        for st in STYLES:
            fonts = renderer.Fonts(style=st, scale=2.0)
            self.assertGreater(fonts.event_title_lg.size, fonts.event_title.size, st)
            self.assertGreater(fonts.event_time_lg.size, fonts.event_time.size, st)

        # _wrap_two_lines_split enforces max 2 lines + '...' ellipsis for long prose & unbroken tokens
        scratch = Image.new("RGBA", (400, 100), (0, 0, 0, 0))
        sd = _ScaledDraw(ImageDraw.Draw(scratch), scale=2.0, img=scratch)
        f_lg = renderer.Fonts("aqua", 2.0).event_title_lg
        long_prose = "Quarterly Architecture Review and Cross-Team Reliability Planning Session With External Stakeholders"
        wrapped = _wrap_two_lines_split(sd, long_prose, f_lg, 140, 220)
        self.assertEqual(len(wrapped), 2)
        self.assertTrue(wrapped[1].endswith("..."), f"Expected ellipsis: {wrapped}")
        unbroken = "SupercalifragilisticexpialidociousMeetingIdentifierWithoutAnySpacesWhatsoever2026"
        wrapped_u = _wrap_two_lines_split(sd, unbroken, f_lg, 140, 220)
        self.assertEqual(len(wrapped_u), 2)
        self.assertTrue(wrapped_u[1].endswith("..."), f"Expected ellipsis for unbroken word: {wrapped_u}")

        # Single event with meeting link + long title
        ev_long_1 = CalendarEvent(
            title=long_prose,
            start=datetime(2026, 8, 15, 10, 0, tzinfo=tz),
            end=datetime(2026, 8, 15, 11, 30, tzinfo=tz),
            is_all_day=False,
            is_done=False,
            is_ongoing=True,
            calendar_name="Eng",
            source_id="cal-a",
            source_color="#2B6CB0",
            location="https://meet.google.com/abc-defg-hij",
        )
        # Second long event + 3rd event (triggers +1 indicator + 2x2-line worst case!)
        ev_long_2 = _make_event(
            "Deep Dive Discussion on Distributed Caching, Latency Targets, and Release Rollout Checklist",
            datetime(2026, 8, 15, 14, 0, tzinfo=tz),
            datetime(2026, 8, 15, 15, 30, tzinfo=tz),
            "cal-b", "#DC2626", calendar_name="Ops",
        )
        ev_3 = _make_event(
            "Evening Standup",
            datetime(2026, 8, 15, 18, 0, tzinfo=tz),
            datetime(2026, 8, 15, 18, 30, tzinfo=tz),
            LOCAL_CALENDAR_ID, "#9333EA", calendar_name="Personal", source_kind="local",
        )

        cal_1 = _make_calendar(today, events_today=[ev_long_1])
        cal_2 = _make_calendar(today, events_today=[ev_long_1, ev_long_2])
        cal_3 = _make_calendar(today, events_today=[ev_long_1, ev_long_2, ev_3])

        for st in STYLES:
            for md in MODES:
                img1, hits1, _, _ = render_widget_with_hits(
                    cal_1, wx, stats, theme_mode=md, style=st, lang="en",
                    now=now, view_year=2026, view_month=8, selected_date=today,
                )
                img2, hits2, _, _ = render_widget_with_hits(
                    cal_2, wx, stats, theme_mode=md, style=st, lang="en",
                    now=now, view_year=2026, view_month=8, selected_date=today,
                )
                img3, hits3, _, _ = render_widget_with_hits(
                    cal_3, wx, stats, theme_mode=md, style=st, lang="en",
                    now=now, view_year=2026, view_month=8, selected_date=today,
                )

                # Single event enlarged region differs visibly from 2-event compact region
                self.assertGreater(
                    _diff_pixel_count(img1.crop((212, 42, 472, 92)), img2.crop((212, 42, 472, 92))),
                    80,
                    f"{st}/{md}: 1-event enlarged vs 2-event compact look too similar",
                )

                # Meeting pill hit preserved and does not overlap line 2 or calendar nav
                for label, hlist in (("1ev", hits1), ("2ev", hits2), ("3ev", hits3)):
                    url_hits = [h for h in hlist if h.action == "open_url"]
                    self.assertEqual(len(url_hits), 1, f"{st}/{md}/{label}: missing meeting pill")
                    pill = url_hits[0]
                    prev_btn = [h for h in hlist if h.action == "prev_month"][0]
                    next_btn = [h for h in hlist if h.action == "next_month"][0]
                    self.assertLess(pill.y2, prev_btn.y1, f"{st}/{md}/{label}: pill overlaps month nav")
                    # First-match hit lookup at pill center returns open_url
                    found = _find_hit(hlist, (pill.x1 + pill.x2) // 2, (pill.y1 + pill.y2) // 2)
                    self.assertEqual(found.action, "open_url")

                    # Check TODAY event hits never overlap month nav row
                    today_ev_hits = [h for h in hlist if h.action == "select_date" and h.y1 < prev_btn.y1]
                    for eh in today_ev_hits:
                        self.assertLessEqual(eh.y2, prev_btn.y1, f"{st}/{md}/{label}: event hit overlaps month nav")

                    # 6-row August 2026 bottom row stays strictly inside card bounds (<= SCREEN_H - 5)
                    aug31 = [h for h in hlist if h.action == "select_date" and h.payload == date(2026, 8, 31)][0]
                    aug24 = [h for h in hlist if h.action == "select_date" and h.payload == date(2026, 8, 24)][0]
                    self.assertLessEqual(aug31.y2, SCREEN_H - 5, f"{st}/{md}/{label}: Aug 31 clipped ({aug31.y2})")
                    self.assertLess(aug24.y2, aug31.y1, f"{st}/{md}/{label}: row 5 overlaps row 6")
                    # Ensure horizontal fit inside calendar column
                    self.assertLessEqual(next_btn.x2, SCREEN_W - 8)
                    self.assertEqual(img3.size, (SCREEN_W, SCREEN_H))

    def test_lunar_red_dot_mung1_ram_and_distinct_per_event_dots(self):
        """Mùng 1 & Rằm show #FF2D20 top-right dot (absent on ordinary day); same-cal events get distinct dots."""
        tz = _make_tz()
        # Dynamically identify real Mùng 1, Rằm, and an ordinary lunar day (day 10) in August 2026
        mung1_d = ram_d = ordinary_d = None
        for day_num in range(1, 32):
            d_obj = date(2026, 8, day_num)
            ld = solar_to_lunar(d_obj)
            if ld.supported and ld.day == 1 and mung1_d is None:
                mung1_d = d_obj
            elif ld.supported and ld.day == 15 and ram_d is None:
                ram_d = d_obj
            elif ld.supported and ld.day == 10 and ordinary_d is None:
                ordinary_d = d_obj
        self.assertIsNotNone(mung1_d)
        self.assertIsNotNone(ram_d)
        self.assertIsNotNone(ordinary_d)

        # Verify _select_day_event_dots: distinct per-event colors, real source colors preserved first, max 5
        s0 = datetime(2026, 8, 15, 9, 0, tzinfo=tz)
        e0 = datetime(2026, 8, 15, 10, 0, tzinfo=tz)
        same_cal_3 = [
            _make_event(f"Same {i}", s0 + timedelta(hours=i), e0 + timedelta(hours=i), "cal-a", "#2B6CB0", calendar_name="Work")
            for i in range(3)
        ]
        dots_same_3 = _select_day_event_dots(same_cal_3, source_order=["cal-a"], max_dots=5)
        self.assertEqual(len(dots_same_3), 3)
        self.assertEqual(len(set(dots_same_3)), 3, f"Same-calendar dots must be distinct: {dots_same_3}")
        self.assertEqual(dots_same_3[0], "#2B6CB0")

        # 2 events from cal-a (#2B6CB0) + 1 event from cal-b (#D97706) -> real source colors both preserved!
        mixed_3 = [
            same_cal_3[0],
            same_cal_3[1],
            _make_event("B", s0, e0, "cal-b", "#D97706", calendar_name="Home"),
        ]
        dots_mixed = _select_day_event_dots(mixed_3, source_order=["cal-a", "cal-b"], max_dots=5)
        self.assertEqual(len(dots_mixed), 3)
        self.assertEqual(len(set(dots_mixed)), 3)
        self.assertIn("#2B6CB0", dots_mixed)
        self.assertIn("#D97706", dots_mixed)
        self.assertEqual(dots_mixed[:2], ["#2B6CB0", "#D97706"])

        # 7 events on one day -> capped at 5 distinct dot colors
        many_7 = [
            _make_event(f"M{i}", s0 + timedelta(hours=i), e0 + timedelta(hours=i), "cal-a", "#2B6CB0")
            for i in range(7)
        ]
        dots_7 = _select_day_event_dots(many_7, source_order=["cal-a"], max_dots=5)
        self.assertEqual(len(dots_7), 5)
        self.assertEqual(len(set(dots_7)), 5)

        def _has_bright_red_dot(im: Image.Image, cell: HitRegion) -> bool:
            # Top-right corner inside the cell border (accepts vibrant red/crimson/coral auto shades)
            tr_crop = im.crop((cell.x2 - 8, cell.y1 + 1, cell.x2 - 1, cell.y1 + 8)).convert("RGB")
            pxs = tr_crop.get_flattened_data() if hasattr(tr_crop, "get_flattened_data") else list(tr_crop.getdata())
            red_hits = sum(1 for (r, g, b) in pxs if r >= 150 and g <= 115 and b <= 115)
            return red_hits >= 2

        by_date = {
            mung1_d: same_cal_3,
            ram_d: many_7[:5],
            date(2026, 8, 22): many_7[:5],
        }
        # Set today == mung1_d on half the styles to verify halo ring contrast on solid/today cells too!
        cal = _make_calendar(mung1_d, events_today=same_cal_3[:1], events_by_date=by_date)
        cal_empty = _make_calendar(mung1_d)
        wx = _make_weather(now_date=mung1_d)
        stats = _make_stats()

        for st in STYLES:
            for md in MODES:
                img, hits, _, _ = render_widget_with_hits(
                    cal, wx, stats, theme_mode=md, style=st, lang="vi",
                    now=datetime.combine(mung1_d, datetime.min.time(), tzinfo=tz) + timedelta(hours=10),
                    view_year=2026, view_month=8, selected_date=ram_d,
                )
                img_e, _, _, _ = render_widget_with_hits(
                    cal_empty, wx, stats, theme_mode=md, style=st, lang="vi",
                    now=datetime.combine(mung1_d, datetime.min.time(), tzinfo=tz) + timedelta(hours=10),
                    view_year=2026, view_month=8, selected_date=ram_d,
                )
                day_map = {
                    h.payload: h for h in hits
                    if h.action == "select_date" and isinstance(h.payload, date) and h.y1 >= 110
                }
                tr_m1 = img.crop((day_map[mung1_d].x2 - 8, day_map[mung1_d].y1 + 1, day_map[mung1_d].x2 - 1, day_map[mung1_d].y1 + 8)).convert("RGB")
                # On today==mung1_d, Aqua/Pixel solid today pills auto-shift lunar dot to high-contrast color
                # (aqua/dark #85CED1 -> crimson #B91C1C; aqua/light #147D86 -> #FFD60A; pixel -> #111827/#FFD60A);
                # Xiaomi (soft peach today_bg when unselected) and paper styles keep vibrant red/crimson.
                if st == "aqua" and md == "dark":
                    self.assertTrue(_has_bright_red_dot(img, day_map[mung1_d]), f"{st}/{md}: Mùng 1 ({mung1_d}) missing crimson lunar dot on #85CED1 today pill")
                elif st in ("aqua", "pixel"):
                    px_m1 = tr_m1.get_flattened_data() if hasattr(tr_m1, "get_flattened_data") else list(tr_m1.getdata())
                    self.assertTrue(
                        any((r <= 50 and g <= 60 and b <= 75) or (r >= 200 and g >= 180 and b <= 60) for (r, g, b) in px_m1),
                        f"{st}/{md}: Mùng 1 ({mung1_d}) missing high-contrast auto lunar dot on today pill",
                    )
                else:
                    self.assertTrue(_has_bright_red_dot(img, day_map[mung1_d]), f"{st}/{md}: Mùng 1 ({mung1_d}) missing red lunar dot")
                # On non-today Rằm cell, lunar dot stays vibrant red/crimson/coral across all 12 combos
                self.assertTrue(_has_bright_red_dot(img, day_map[ram_d]), f"{st}/{md}: Rằm ({ram_d}) missing red lunar dot")
                self.assertFalse(_has_bright_red_dot(img, day_map[ordinary_d]), f"{st}/{md}: ordinary day ({ordinary_d}) has false red dot!")

                # 5-event dot strip visibly differs from empty cell inside cell width
                c5 = day_map[date(2026, 8, 22)]
                self.assertGreater(
                    _diff_pixel_count(
                        img.crop((c5.x1 + 2, c5.y2 - 5, c5.x2 - 2, c5.y2 - 1)),
                        img_e.crop((c5.x1 + 2, c5.y2 - 5, c5.x2 - 2, c5.y2 - 1)),
                    ),
                    8,
                    f"{st}/{md}: 5-event dots missing on Aug 22",
                )

    def test_crisp_6x_icons_composited_everywhere(self):
        """Weather icons, section glyphs, and NET arrows composite cleanly via icon_renderer (incl. raw draw fallback)."""
        for st in STYLES:
            for md in MODES:
                th = resolve_theme(md, style=st)
                bg = renderer._modern_card_spec(th)["bento_wx"] if renderer.is_modern_desktop_style(th) else th.paper

                # 1. Weather icon matches icon_renderer output bit-for-bit on same RGBA canvas
                im_a = Image.new("RGBA", (32, 32), bg)
                d_a = _ScaledDraw(ImageDraw.Draw(im_a), scale=2.0, img=im_a)
                _draw_weather_icon(d_a, 2, 2, "partly_night", th)
                im_b = Image.new("RGBA", (32, 32), bg)
                icon_renderer.composite_icon(im_b, icon_renderer.render_weather_icon_rgba("partly_night", 28, style=st, is_dark=th.is_dark), 4, 4)
                self.assertEqual(_diff_pixel_count(im_a, im_b), 0, f"{st}/{md}: weather icon mismatch vs icon_renderer")

                # 2. Section glyph matches icon_renderer output
                g_a = Image.new("RGBA", (28, 28), bg)
                gd_a = _ScaledDraw(ImageDraw.Draw(g_a), scale=2.0, img=g_a)
                _draw_section_glyph(gd_a, 1, 1, th)
                g_b = Image.new("RGBA", (28, 28), bg)
                bar_cpu = renderer._modern_card_spec(th)["bar_cpu"] if renderer.is_modern_desktop_style(th) else th.accent
                icon_renderer.composite_icon(
                    g_b,
                    icon_renderer.render_section_glyph_rgba(24, st, th.is_dark, th.accent, th.warn, th.paper, th.event_bg, bar_cpu),
                    2, 2,
                )
                self.assertEqual(_diff_pixel_count(g_a, g_b), 0, f"{st}/{md}: section glyph mismatch vs icon_renderer")

                # 3. NET arrows (up vs down distinct and non-empty)
                a_dn = Image.new("RGBA", (20, 20), bg)
                ad_dn = _ScaledDraw(ImageDraw.Draw(a_dn), scale=2.0, img=a_dn)
                _draw_net_arrow(ad_dn, 5.0, 5.0, "down", th.accent)
                a_up = Image.new("RGBA", (20, 20), bg)
                ad_up = _ScaledDraw(ImageDraw.Draw(a_up), scale=2.0, img=a_up)
                _draw_net_arrow(ad_up, 5.0, 5.0, "up", th.accent)
                self.assertGreater(_diff_pixel_count(a_dn, a_up), 10, f"{st}/{md}: NET down/up identical")

        # 4. Graceful fallback when caller passes _ScaledDraw without img= or raw ImageDraw.Draw
        th_fb = resolve_theme("dark", style="aqua")
        raw_im = Image.new("RGBA", (32, 32), "#1C1C1E")
        _draw_weather_icon(ImageDraw.Draw(raw_im), 2, 2, "rain", th_fb)
        self.assertGreater(_diff_pixel_count(raw_im, Image.new("RGBA", (32, 32), "#1C1C1E")), 20)

    def test_generate_composite_preview_png(self):
        """Generate a clean mock-data composite preview showcasing all 4 Wave 2 upgrades + zoomed tightest cases."""
        os.makedirs(ARTIFACT_DIR, exist_ok=True)
        tz = _make_tz()
        today = date(2026, 8, 13)  # Mùng 1 âm lịch!
        ram_d = date(2026, 8, 27)  # Rằm âm lịch!
        now_night = datetime(2026, 8, 13, 22, 48, tzinfo=tz)
        now_day = datetime(2026, 8, 13, 13, 30, tzinfo=tz)

        s0 = datetime(2026, 8, 13, 9, 0, tzinfo=tz)
        e0 = datetime(2026, 8, 13, 10, 0, tzinfo=tz)
        ev_single_long = CalendarEvent(
            title="Quarterly Product Roadmap Review & Reliability Planning With Design",
            start=s0,
            end=e0,
            is_all_day=False,
            is_done=False,
            is_ongoing=True,
            calendar_name="Eng",
            source_id="cal-a",
            source_color="#2B6CB0",
            location="https://meet.google.com/abc-defg-hij",
        )
        ev_multi_2 = _make_event(
            "Deep Dive Discussion on Distributed Caching, Latency Targets, Incident Playbooks, and Release Rollout Checklist",
            s0 + timedelta(hours=3),
            e0 + timedelta(hours=3),
            "cal-b", "#DC2626", calendar_name="Ops",
        )
        ev_local = _make_event(
            "Pay utility bills",
            s0 + timedelta(hours=6),
            e0 + timedelta(hours=6),
            LOCAL_CALENDAR_ID, "#9333EA", calendar_name="Nhắc riêng", source_kind="local",
        )
        same_cal_5 = [
            _make_event(f"Sync #{i + 1}", s0 + timedelta(hours=i), e0 + timedelta(hours=i), "cal-a", "#2B6CB0", calendar_name="Work")
            for i in range(5)
        ]

        by_date = {
            today: [ev_single_long, ev_multi_2, ev_local],
            ram_d: same_cal_5[:4],
            date(2026, 8, 22): same_cal_5,
            date(2026, 8, 31): same_cal_5[:3],
        }
        cal_1 = _make_calendar(today, events_today=[ev_single_long], events_by_date=by_date)
        cal_3 = _make_calendar(today, events_today=[ev_single_long, ev_multi_2, ev_local], events_by_date=by_date)

        # Layout: 3 rows x 2 columns of full 480x224 widgets + zoomed tightest-case strip at bottom
        tile_w, tile_h = SCREEN_W, SCREEN_H
        pad = 14
        zoom_h = 260
        sheet_w = pad * 3 + tile_w * 2
        sheet_h = pad * 5 + tile_h * 3 + zoom_h
        sheet = Image.new("RGBA", (sheet_w, sheet_h), (24, 26, 30, 255))

        scenarios = [
            ("aqua", "dark", "en", now_night, cal_1, _make_weather(city="Tokyo", temp=21, code=1, icon="moon", desc="Mostly clear", is_day=False, us_aqi=42, uv=0.0, now_date=today), _make_stats(down_bps=12_400_000.0, up_bps=2_100_000.0), "1-event enlarged + meeting pill"),
            ("pixel", "light", "vi", now_day, cal_3, _make_weather(city="Hà Nội", temp=29, code=2, icon="partly", desc="Ít mây", is_day=True, us_aqi=135, uv=8.2, now_date=today), _make_stats(down_bps=4_200_000.0, up_bps=900_000.0), "2-ev wrap +1 & 6-row Aug"),
            ("xiaomi", "dark", "en", now_night, cal_3, _make_weather(city="Seattle", temp=12, code=2, icon="partly_night", desc="Partly cloudy", is_day=False, us_aqi=215, uv=0.0, now_date=today), _make_stats(down_bps=850_000.0, up_bps=120_000.0), "Partly night + AQI"),
            ("botanical", "light", "vi", now_day, cal_1, _make_weather(city="Huế", temp=27, code=0, icon="sun", desc="Quang đãng", is_day=True, us_aqi=60, uv=11.2, now_date=today), _make_stats(), "1-ev Botanical"),
            ("serif", "light", "vi", now_day, cal_3, _make_weather(city="Đà Nẵng", temp=31, code=61, icon="rain", desc="Mưa nhẹ", is_day=True, us_aqi=45, uv=4.0, now_date=today), _make_stats(), "Serif + Rain"),
            ("sans", "dark", "en", now_night, cal_1, _make_weather(city="Seoul", temp=-5, code=95, icon="storm", desc="Thunderstorm", is_day=False, us_aqi=88, uv=0.0, now_date=today), _make_stats(), "Sans + Storm"),
        ]

        rendered_tiles = []
        for idx, (st, md, lang, dt_now, cal_s, wx_s, stats_s, _lbl) in enumerate(scenarios):
            row = idx // 2
            col = idx % 2
            x = pad + col * (tile_w + pad)
            y = pad + row * (tile_h + pad)
            tile, _, _, _ = render_widget_with_hits(
                cal_s, wx_s, stats_s,
                owner_name=f"{st.upper()} · {md}",
                theme_mode=md, style=st, lang=lang, now=dt_now,
                view_year=2026, view_month=8, selected_date=ram_d,
                source_order=["cal-a", "cal-b"],
                local_calendar_color="#9333EA",
            )
            rendered_tiles.append(tile)
            sheet.alpha_composite(tile, (x, y))

        # Zoomed tightest cases strip at bottom
        zy = pad * 4 + tile_h * 3
        sd = ImageDraw.Draw(sheet)
        f_cap = renderer._load_font("segoeuib.ttf", 13)
        # Zoom 1: Aqua Splash dark 1-event enlarged + meeting pill
        z1 = rendered_tiles[0].crop((208, 28, 474, 128)).resize((460, 173), Image.Resampling.NEAREST)
        sheet.alpha_composite(z1, (pad, zy + 22))
        sd.text((pad, zy + 2), "ZOOM 1: 1-event enlarged • bullet + wrap + '...' + meeting pill (no clock)", font=f_cap, fill=(235, 235, 240, 255))

        # Zoom 2: Pixel light 2-event wrapped + '+1' + 6-row Aug (Mùng 1/Rằm red dots + 5 distinct dots!)
        z2 = rendered_tiles[1].crop((208, 28, 474, 220)).resize((460, 232), Image.Resampling.NEAREST)
        sheet.alpha_composite(z2, (pad * 2 + 460, zy + 22))
        sd.text((pad * 2 + 460, zy + 2), "ZOOM 2: 2-ev wrap • +1 + 6-row Aug + Mùng 1/Rằm #FF2D20 + 5 distinct dots", font=f_cap, fill=(235, 235, 240, 255))

        # Quick crisp header caption on right of sheet if space remains
        sheet.convert("RGB").save(PREVIEW_PATH, "PNG")
        self.assertTrue(os.path.exists(PREVIEW_PATH))
        self.assertGreater(os.path.getsize(PREVIEW_PATH), 10_000)
        print(f"Saved preview: {PREVIEW_PATH} ({os.path.getsize(PREVIEW_PATH)} bytes)")

    def test_auto_high_contrast_dots_day_night_and_custom_mode(self):
        """Auto mode guarantees WCAG >= 3.0:1 borderless dots across light/dark/red-today; custom preserves hex."""
        # 1. On vibrant red/orange Today pills where no red stands out, auto picks crisp high-contrast #111827 (>= 5:1)
        for hot_bg in ("#FF453A", "#FF3B30", "#FF6900"):
            picked = renderer.ensure_dot_contrast("", hot_bg, min_ratio=3.0, is_lunar=True)
            self.assertEqual(picked, "#111827")
            self.assertGreaterEqual(renderer.contrast_ratio(picked, hot_bg), 5.0)

        # 2. Lunar dot on normal light & dark backgrounds keeps vibrant red/coral with >= 3.0:1
        l_light = renderer.ensure_dot_contrast("", "#FFFFFF", min_ratio=3.0, is_lunar=True)
        l_pastel = renderer.ensure_dot_contrast("", "#CCE4FF", min_ratio=3.0, is_lunar=True)
        l_dark = renderer.ensure_dot_contrast("", "#1C1E24", min_ratio=3.0, is_lunar=True)
        self.assertEqual(l_light, "#FF2D20")
        self.assertEqual(l_pastel, "#D91E18")  # deeper crimson stays red AND high contrast on pastel blue!
        self.assertEqual(l_dark, "#FF5247")
        for c, bg in ((l_light, "#FFFFFF"), (l_pastel, "#CCE4FF"), (l_dark, "#1C1E24")):
            self.assertGreaterEqual(renderer.contrast_ratio(c, bg), 3.0)

        # 3. Event dots adapt automatically across all 6 styles x Light/Dark backgrounds
        ev_sample = [
            CalendarEvent("E1", datetime(2026, 8, 13, 9, 0), datetime(2026, 8, 13, 10, 0), False, False, False, source_id="c1", source_color="#1D4ED8"),
            CalendarEvent("E2", datetime(2026, 8, 13, 11, 0), datetime(2026, 8, 13, 12, 0), False, False, False, source_id="c1", source_color="#1D4ED8"),
            CalendarEvent("E3", datetime(2026, 8, 13, 13, 0), datetime(2026, 8, 13, 14, 0), False, False, False, source_id="c1", source_color="#1D4ED8"),
        ]
        for st in STYLES:
            for md in MODES:
                th = resolve_theme(md, style=st)
                bg = renderer._modern_card_spec(th)["bento_cal"] if renderer.is_modern_desktop_style(th) else th.paper
                cols = _select_day_event_dots(ev_sample, bg_hex=bg, auto_contrast=True)
                cols = [renderer.ensure_dot_contrast(c, bg, min_ratio=3.0, is_lunar=False) for c in cols]
                self.assertEqual(len(cols), 3)
                for c in cols:
                    self.assertGreaterEqual(renderer.contrast_ratio(c, bg), 3.0, f"{st}/{md}: low contrast {c} on {bg}")

        # 4. Light vs Dark auto palettes produce distinct colors
        cols_l = _select_day_event_dots(ev_sample, bg_hex="#FFFFFF", auto_contrast=True)
        cols_d = _select_day_event_dots(ev_sample, bg_hex="#181A20", auto_contrast=True)
        self.assertNotEqual(cols_l, cols_d)

        # 5. Custom mode preserves exact user lunar_dot_color (e.g. cyan #00E5FF)
        tz = timezone(timedelta(hours=7))
        mung1_d = date(2026, 8, 13)
        cal = _make_calendar(mung1_d)
        wx = _make_weather(now_date=mung1_d)
        stats = _make_stats()
        img_auto, hits, _, _ = render_widget_with_hits(
            cal, wx, stats, theme_mode="dark", style="aqua", lang="vi",
            now=datetime(2026, 8, 13, 10, 0, tzinfo=tz),
            view_year=2026, view_month=8, selected_date=date(2026, 8, 20),
            dot_color_mode="auto",
        )
        img_custom, _, _, _ = render_widget_with_hits(
            cal, wx, stats, theme_mode="dark", style="aqua", lang="vi",
            now=datetime(2026, 8, 13, 10, 0, tzinfo=tz),
            view_year=2026, view_month=8, selected_date=date(2026, 8, 20),
            dot_color_mode="custom", lunar_dot_color="#00E5FF",
        )
        day_map = {h.payload: h for h in hits if h.action == "select_date" and isinstance(h.payload, date) and h.y1 >= 110}
        c13 = day_map[mung1_d]
        tr_auto = img_auto.crop((c13.x2 - 8, c13.y1 + 1, c13.x2 - 1, c13.y1 + 8)).convert("RGB")
        tr_cust = img_custom.crop((c13.x2 - 8, c13.y1 + 1, c13.x2 - 1, c13.y1 + 8)).convert("RGB")
        px_auto = tr_auto.get_flattened_data() if hasattr(tr_auto, "get_flattened_data") else list(tr_auto.getdata())
        px_cust = tr_cust.get_flattened_data() if hasattr(tr_cust, "get_flattened_data") else list(tr_cust.getdata())
        # Auto on Aqua Splash dark Today pill (#85CED1) renders high-contrast crimson dot (#B91C1C)
        self.assertTrue(any(r >= 150 and g <= 70 and b <= 70 for (r, g, b) in px_auto), "Expected crimson auto lunar dot on #85CED1 today pill!")
        # Custom renders cyan (#00E5FF)
        self.assertTrue(any(r <= 60 and g >= 180 and b >= 200 for (r, g, b) in px_cust), "Expected custom cyan lunar dot!")

    def test_aqua_splash_palette_dots_all_states_and_caches(self):
        """Verify PANTONE 14-4812 TCX Aqua Splash (#85CED1), WCAG contrast across all 6x2x4 cells, custom bg dot sampling, and LRU bounds."""
        import tempfile

        # 1. Exact Aqua Splash primary hex (#85CED1) in Light & Dark
        th_l = resolve_theme("light", style="aqua")
        th_d = resolve_theme("dark", style="aqua")
        self.assertEqual(th_l.style, "aqua")
        self.assertEqual(th_d.style, "aqua")
        self.assertEqual(th_l.fill, "#85CED1")
        self.assertEqual(th_d.fill, "#85CED1")
        self.assertEqual(th_d.accent, "#85CED1")
        self.assertTrue(renderer.is_modern_desktop_style("aqua"))
        self.assertFalse(renderer.is_modern_desktop_style("legacy"))

        spec_l = renderer._modern_card_spec(th_l)
        spec_d = renderer._modern_card_spec(th_d)
        self.assertGreaterEqual(renderer.contrast_ratio("#FFFFFF", spec_l["today_fill"]), 4.5)
        self.assertGreaterEqual(renderer.contrast_ratio("#0B1B1E", spec_d["today_fill"]), 7.0)
        self.assertEqual(renderer.ensure_dot_contrast("", spec_d["today_fill"], min_ratio=3.0, is_lunar=True), "#B91C1C")
        self.assertGreaterEqual(renderer.contrast_ratio("#B91C1C", spec_d["today_fill"]), 3.0)

        # 2. All 6 styles x Light/Dark x Today/Selected/Event/Normal cells achieve >= 3.0:1 auto dot contrast
        ev_sample = [
            CalendarEvent("E1", datetime(2026, 8, 13, 9, 0), datetime(2026, 8, 13, 10, 0), False, False, False, source_id="c1", source_color="#85CED1"),
            CalendarEvent("E2", datetime(2026, 8, 13, 11, 0), datetime(2026, 8, 13, 12, 0), False, False, False, source_id="c2", source_color="#FDE68A"),
            CalendarEvent("E3", datetime(2026, 8, 13, 13, 0), datetime(2026, 8, 13, 14, 0), False, False, False, source_id="c3", source_color="#1E293B"),
        ]
        for st in STYLES:
            for md in MODES:
                th = resolve_theme(md, style=st)
                is_m = renderer.is_modern_desktop_style(th)
                normal_bg = renderer._modern_card_spec(th)["bento_cal"] if is_m else th.paper
                today_bg = renderer._modern_card_spec(th)["today_fill"] if (is_m and st != "xiaomi") else (th.today_bg if is_m else th.paper)
                cell_bgs = {
                    "normal": normal_bg,
                    "event": th.event_bg,
                    "selected": th.selected_bg,
                    "today": today_bg,
                }
                for state, bg in cell_bgs.items():
                    cols = _select_day_event_dots(ev_sample, bg_hex=bg, auto_contrast=True)
                    cols = [renderer.ensure_dot_contrast(c, bg, min_ratio=3.0, is_lunar=False) for c in cols]
                    for c in cols:
                        self.assertGreaterEqual(renderer.contrast_ratio(c, bg), 3.0, f"{st}/{md}/{state}: dot {c} on {bg}")
                    ld = renderer.ensure_dot_contrast("", bg, min_ratio=3.0, is_lunar=True)
                    self.assertGreaterEqual(renderer.contrast_ratio(ld, bg), 3.0, f"{st}/{md}/{state}: lunar {ld} on {bg}")

        # 3. Custom background image blended dot sampling + opaque fast-path + LRU cache caps
        with tempfile.TemporaryDirectory() as tmpd:
            dark_bg = os.path.join(tmpd, "dark_bg.png")
            light_bg = os.path.join(tmpd, "light_bg.png")
            Image.new("RGB", (640, 360), (10, 12, 18)).save(dark_bg, "PNG")
            Image.new("RGB", (640, 360), (245, 248, 250)).save(light_bg, "PNG")
            self.assertTrue(renderer._bg_is_opaque_photo(dark_bg))
            self.assertTrue(renderer._bg_is_opaque_photo(light_bg))

            tz = _make_tz()
            mung1_d = date(2026, 8, 13)
            cal = _make_calendar(mung1_d)
            wx = _make_weather(now_date=mung1_d)
            stats = _make_stats()
            # Render serif light with dark opaque bg at high opacity -> calendar cell becomes dark behind dot
            img_dark_bg, hits_dbg, _, _ = render_widget_with_hits(
                cal, wx, stats, theme_mode="light", style="serif", lang="vi",
                bg_path=dark_bg, bg_opacity=0.95,
                now=datetime(2026, 8, 13, 10, 0, tzinfo=tz),
                view_year=2026, view_month=8,
            )
            self.assertEqual(img_dark_bg.size, (SCREEN_W, SCREEN_H))
            self.assertTrue(any(h.action == "select_date" and h.payload == mung1_d for h in hits_dbg))

            # Render 4 distinct custom backgrounds -> _EMBLEM_CACHE stays <= 2, _CIRCLE_LOGO_CACHE <= 4, _PAPER_CACHE <= 2
            for idx in range(5):
                p = os.path.join(tmpd, f"bg_{idx}.png")
                Image.new("RGB", (512, 256), (idx * 40, 80, 120)).save(p, "PNG")
                render_widget_with_hits(cal, wx, stats, theme_mode="light", style="aqua", bg_path=p, logo_path=p, now=datetime(2026, 8, 13, 10, 0, tzinfo=tz))
            self.assertLessEqual(len(renderer._EMBLEM_CACHE), 2)
            self.assertLessEqual(len(renderer._CIRCLE_LOGO_CACHE), 4)
            self.assertLessEqual(len(renderer._PAPER_CACHE), 2)

        # 4. System stats partial patch p95 < 6 ms at scale=1.0
        import time
        cal = _make_calendar(date(2026, 8, 13))
        wx = _make_weather(now_date=date(2026, 8, 13))
        stats = _make_stats()
        _, _, _, _, cache = renderer.render_widget_cached(
            cal, wx, stats, theme_mode="dark", style="aqua", lang="vi",
            scale=1.0, now=datetime(2026, 8, 13, 10, 0, tzinfo=_make_tz()),
        )
        # Warm up static chrome once
        renderer.patch_widget_system_stats(cache, stats, "C", "vi")
        times_ms = []
        for i in range(40):
            s_i = _make_stats(ram_pct=(30 + i) % 99, cpu_pct=(20 + i * 2) % 99)
            t0 = time.perf_counter()
            renderer.patch_widget_system_stats(cache, s_i, "C", "vi")
            times_ms.append((time.perf_counter() - t0) * 1000.0)
        times_ms.sort()
        p95 = times_ms[int(len(times_ms) * 0.95) - 1]
        self.assertLess(p95, 6.0, f"patch_widget_system_stats p95 too slow: {p95:.2f} ms")


if __name__ == "__main__":
    unittest.main(verbosity=2)
