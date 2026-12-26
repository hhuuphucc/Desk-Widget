"""Isolated integration tests for Wave 3 (widget.py 3A/3B/3C).

NEVER touches live config.json, widget.pid, user data, or the running desktop widget.
All tests use temporary directories, fake/mock data, and clean Tk teardown.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
import json
import os
import queue
import tempfile
import threading
import tkinter as tk
import unittest
from unittest import mock

import psutil

import widget as W
from calendar_client import (
    DEFAULT_CALENDAR_COLORS,
    LOCAL_CALENDAR_ID,
    CalendarEvent,
    CalendarSummary,
    local_events_to_ics,
    parse_ics_for_date,
)
from renderer import HitRegion
from system_client import SystemSample, SystemStats, quantize_net_bps
from weather_client import DayForecast, HourlyPoint, WeatherData


def _make_sample_weather(today_d: date, *, aqi_source: str = "cams", us_aqi: int = 165, uv: float = 8.2) -> WeatherData:
    pts = []
    for h in range(24):
        pts.append(
            HourlyPoint(
                hour=h,
                time_label=f"{h:02d}:00",
                temp_c=float(24 + (h % 6)),
                feels_like_c=float(25 + (h % 6)),
                weather_code=0,
                icon="moon" if (h < 6 or h >= 18) else "sun",
                desc="Trời quang" if (h < 6 or h >= 18) else "Nắng nhẹ",
                rain_prob=10,
                rain_mm=0.0,
                wind_kmh=10.0,
                wind_gust_kmh=16.0,
                wind_dir_deg=180,
                humidity=65,
                uv_index=uv if 10 <= h <= 14 else 0.0,
                dew_point_c=18.0,
                visibility_km=12.0,
                pressure_hpa=1012.0,
                us_aqi=us_aqi,
                eu_aqi=55,
                pm2_5=48.0,
                pm10=70.0,
                is_day=(6 <= h < 18),
            )
        )
    fc_today = DayForecast(
        date_obj=today_d,
        weekday="T6",
        temp_min=20,
        temp_max=30,
        rain_prob=10,
        icon="sun",
        desc="Trời đẹp",
        wind_max_kmh=18,
        weather_code=0,
        uv_max=uv,
        aqi_max=us_aqi,
        has_aqi=True,
        sunrise=f"{today_d.isoformat()}T06:15",
        sunset=f"{today_d.isoformat()}T17:32",
        hourly_24h=pts,
    )
    return WeatherData(
        city="Hà Nội",
        current_temp=26,
        current_desc="Trời quang",
        current_icon="moon",
        today_min=20,
        today_max=30,
        today_rain_prob=10,
        weekly=[fc_today],
        fetched_at=datetime(today_d.year, today_d.month, today_d.day, 23, 30),
        timezone="Asia/Ho_Chi_Minh",
        current_is_day=False,
        current_us_aqi=us_aqi,
        current_pm2_5=48.0,
        current_pm10=70.0,
        current_uv=uv,
        current_humidity=65,
        current_wind=10,
        current_wind_gust=16,
        aqi_source=aqi_source,
        aqi_station_name="Public Test Station" if aqi_source == "waqi" else "",
        aqi_station_time="2026-12-25 22:00" if aqi_source == "waqi" else "",
        aqi_station_distance_km=2.4 if aqi_source == "waqi" else None,
        aqi_attributions=["Example Agency"] if aqi_source == "waqi" else [],
        aqi_stale=False,
        location_lat=21.0285,
        location_lon=105.8542,
    )


def _make_stats(ram: int = 50, cpu: int = 20, gpu: int | None = 10, down: float | None = 5000.0, up: float | None = 1200.0) -> SystemStats:
    return SystemStats(
        ram_pct=ram,
        ram_used_gb=8.0,
        ram_total_gb=16.0,
        cpu_pct=cpu,
        cpu_temp_c=52,
        gpu_pct=gpu,
        gpu_name="TestGPU",
        gpu_temp_c=45,
        gpu_vram_used_mb=512,
        gpu_vram_total_mb=4096,
        net_down_bytes_per_sec=down,
        net_up_bytes_per_sec=up,
    )


class _IsolatedWidgetTestCase(unittest.TestCase):
    """Redirect CONFIG_PATH/PID_PATH/BASE_DIR to a temp directory and mock network/tray."""

    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory(prefix="dw_int_")
        self.tmp_dir = self._td.name
        self.cfg_path = os.path.join(self.tmp_dir, "config.json")
        self.pid_path = os.path.join(self.tmp_dir, "widget.pid")

        self._patches = [
            mock.patch.object(W, "BASE_DIR", self.tmp_dir),
            mock.patch.object(W, "CONFIG_PATH", self.cfg_path),
            mock.patch.object(W, "PID_PATH", self.pid_path),
            mock.patch.object(W, "is_autostart_enabled", return_value=True),
            mock.patch.object(W, "set_autostart", return_value=None),
            mock.patch.object(W, "load_waqi_token", return_value=("", "none")),
            mock.patch.object(W, "save_waqi_token", return_value="session"),
            mock.patch.object(W, "clear_waqi_token", return_value=None),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self) -> None:
        for p in reversed(self._patches):
            p.stop()
        self._td.cleanup()

    def _create_app(self, initial_cfg: dict | None = None, *, tray_available: bool = True) -> tuple[W.ESLDeskWidget, mock.MagicMock]:
        if initial_cfg is not None:
            with open(self.cfg_path, "w", encoding="utf-8") as f:
                json.dump(initial_cfg, f, ensure_ascii=False, indent=2)

        fake_tray = mock.MagicMock()
        fake_tray.is_available = tray_available
        fake_tray.backend_name = "win32" if tray_available else "none"
        fake_tray.last_error = "" if tray_available else "no backend"
        fake_tray.start.return_value = tray_available
        fake_tray.simulate_taskbar_created.return_value = True

        with (
            mock.patch.object(W, "TrayManager", return_value=fake_tray),
            mock.patch.object(W.ESLDeskWidget, "trigger_refresh", return_value=None),
            mock.patch.object(W.ESLDeskWidget, "_check_updates_async", return_value=None),
        ):
            app = W.ESLDeskWidget()
        app.root.update_idletasks()
        self.addCleanup(self._safe_quit, app)
        return app, fake_tray

    @staticmethod
    def _safe_quit(app: W.ESLDeskWidget) -> None:
        import gc
        try:
            app.quit()
        except Exception:
            pass
        gc.collect()


class TestInstanceAndConfig(_IsolatedWidgetTestCase):
    def test_replace_existing_instance_exact_match_only(self) -> None:
        target_script = os.path.join(self.tmp_dir, "widget.py")
        other_script = os.path.join(self.tmp_dir, "other_widget.py")
        test_script = os.path.join(self.tmp_dir, "test_widget.py")
        for sp in (target_script, other_script, test_script):
            with open(sp, "w", encoding="utf-8") as f:
                f.write("# dummy\n")

        # 1) Legacy/JSON pointing to test_widget.py -> MUST NOT touch!
        with open(self.pid_path, "w", encoding="utf-8") as f:
            json.dump({"pid": 999001, "create_time": 1234.0, "mode": "source", "path": test_script}, f)
        mock_proc_test = mock.MagicMock(spec=psutil.Process)
        mock_proc_test.name.return_value = "python.exe"
        mock_proc_test.exe.return_value = r"C:\Python\python.exe"
        mock_proc_test.cmdline.return_value = [r"C:\Python\python.exe", test_script]
        mock_proc_test.create_time.return_value = 1234.0
        with (
            mock.patch.object(W.psutil, "pid_exists", return_value=True),
            mock.patch.object(W.psutil, "Process", return_value=mock_proc_test),
        ):
            acted = W._replace_existing_instance(
                pid_path=self.pid_path,
                expected_mode="source",
                expected_path=target_script,
                write_pid=False,
            )
        self.assertEqual(acted, [])
        mock_proc_test.terminate.assert_not_called()

        # 2) Exact path match check rejects other_widget.py even if substring contains widget.py
        mock_proc_other = mock.MagicMock(spec=psutil.Process)
        mock_proc_other.name.return_value = "python.exe"
        mock_proc_other.exe.return_value = r"C:\Python\python.exe"
        mock_proc_other.cmdline.return_value = [r"C:\Python\python.exe", other_script]
        mock_proc_other.create_time.return_value = 1234.0
        self.assertFalse(W._is_verified_instance_process(mock_proc_other, "source", target_script, 1234.0))

        # 3) Exact path + create_time match succeeds and asks gracefully first
        with open(self.pid_path, "w", encoding="utf-8") as f:
            json.dump({"pid": 999002, "create_time": 5555.0, "mode": "source", "path": target_script}, f)
        mock_proc_real = mock.MagicMock(spec=psutil.Process)
        mock_proc_real.name.return_value = "python.exe"
        mock_proc_real.exe.return_value = r"C:\Python\python.exe"
        mock_proc_real.cmdline.return_value = [r"C:\Python\python.exe", target_script]
        mock_proc_real.create_time.return_value = 5555.0
        mock_proc_real.wait.return_value = 0  # exits gracefully without terminate
        with (
            mock.patch.object(W.psutil, "pid_exists", return_value=True),
            mock.patch.object(W.psutil, "Process", return_value=mock_proc_real),
            mock.patch.object(W, "_send_wm_close_to_pid") as mock_wm,
        ):
            acted2 = W._replace_existing_instance(
                pid_path=self.pid_path,
                expected_mode="source",
                expected_path=target_script,
                grace_timeout=0.1,
                write_pid=True,
            )
        self.assertEqual(acted2, [999002])
        mock_wm.assert_called_once_with(999002)
        mock_proc_real.terminate.assert_not_called()

        # Verify JSON PID written and cleanup deletes ONLY own PID
        rec = W._read_pid_record(self.pid_path)
        self.assertIsNotNone(rec)
        self.assertEqual(rec["pid"], os.getpid())
        W.ESLDeskWidget._cleanup_pid_file(self.pid_path, expected_pid=os.getpid() + 12345)
        self.assertTrue(os.path.exists(self.pid_path))
        W.ESLDeskWidget._cleanup_pid_file(self.pid_path, expected_pid=os.getpid())
        self.assertFalse(os.path.exists(self.pid_path))

    def test_atomic_save_strips_waqi_token_and_concurrent_writes(self) -> None:
        secret = "SUPER_SECRET_FAKE_TOKEN_XYZ"
        errs: list[Exception] = []

        def _writer(i: int) -> None:
            try:
                cfg = W.DEFAULT_CONFIG.copy()
                cfg["weather"] = {"city": f"City-{i}", "latitude": 21.0, "longitude": 105.8, "waqi_token": secret}
                cfg["scale"] = 1.0 + (i % 3) * 0.1
                W.save_config(cfg)
            except Exception as exc:
                errs.append(exc)

        threads = [threading.Thread(target=_writer, args=(i,)) for i in range(12)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(errs, [])
        with open(self.cfg_path, "r", encoding="utf-8") as f:
            raw_text = f.read()
        self.assertNotIn(secret, raw_text)
        self.assertNotIn("waqi_token", raw_text)
        loaded = json.loads(raw_text)
        self.assertIn("lock_position", loaded)
        self.assertIn("edge_snap", loaded)

    def test_legacy_config_migration_and_defaults(self) -> None:
        with open(self.cfg_path, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "ical_urls": ["https://example.com/a.ics", "https://example.com/b.ics"],
                    "weather": {"city": "Hanoi", "latitude": 21.0, "longitude": 105.8, "waqi_token": "LEGACY_TOK"},
                },
                f,
            )
        cfg = W.load_config()
        self.assertFalse(cfg["lock_position"])
        self.assertTrue(cfg["edge_snap"])
        self.assertEqual(len(cfg["calendars"]), 2)
        self.assertTrue(all(c.get("id") and c.get("color", "").startswith("#") for c in cfg["calendars"]))
        self.assertNotIn("waqi_token", cfg["weather"])


class TestRemindersAndSampler(_IsolatedWidgetTestCase):
    def test_duplicate_local_reminder_suppressed(self) -> None:
        now = datetime(2026, 12, 25, 9, 55)
        app, _ = self._create_app(
            {
                "timezone": "UTC",
                "reminder": {"enabled": True, "minutes_before": 15, "sound": False},
                "local_events": [
                    {
                        "id": "loc-disabled-1",
                        "enabled": True,
                        "title": "Disabled Local Meeting",
                        "start_date": "2026-12-25",
                        "end_date": "2026-12-25",
                        "all_day": False,
                        "start_time": "10:00",
                        "end_time": "10:30",
                        "notify_enabled": False,
                        "notifications": [],
                    }
                ],
            }
        )
        local_ics = local_events_to_ics(
            app.cfg["local_events"], tz_name="UTC", source_id=LOCAL_CALENDAR_ID, source_color="#2B6CB0"
        )
        app._last_cal = parse_ics_for_date(
            [{"name": "Nhắc riêng", "text": local_ics, "source_id": LOCAL_CALENDAR_ID, "source_color": "#2B6CB0", "source_kind": "local"}],
            now=now,
            tz_name="UTC",
            view_year=2026,
            view_month=12,
        )
        self.assertEqual(len(app._last_cal.events_today), 1)
        with (
            mock.patch.object(app, "_active_now", return_value=now),
            mock.patch.object(app, "_open_reminder_popup") as mock_pop,
            mock.patch.object(app, "_play_reminder_sound"),
        ):
            app._check_due_reminders()
        mock_pop.assert_not_called()

        # External ICS event DOES fire even while widget is hidden
        app._hide_widget()
        ext_ics = (
            "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\n"
            "UID:ext-1@example.com\r\nSUMMARY:External Sync\r\n"
            "DTSTART:20261225T100000Z\r\nDTEND:20261225T103000Z\r\n"
            "END:VEVENT\r\nEND:VCALENDAR\r\n"
        )
        app._last_cal = parse_ics_for_date(
            [{"name": "Work", "text": ext_ics, "source_id": "work-1", "source_color": "#D97706", "source_kind": "ics"}],
            now=now,
            tz_name="UTC",
            view_year=2026,
            view_month=12,
        )
        with (
            mock.patch.object(app, "_active_now", return_value=now),
            mock.patch.object(app, "_open_reminder_popup") as mock_pop2,
            mock.patch.object(app, "_play_reminder_sound"),
        ):
            app._check_due_reminders()
        mock_pop2.assert_called_once()

    def test_stats_sig_net_quantization_and_single_sampler(self) -> None:
        s0 = _make_stats(down=0.0, up=500.0)
        s1 = _make_stats(down=999.0, up=10.0)
        s2 = _make_stats(down=1000.0, up=10.0)
        sn = _make_stats(down=None, up=None)
        self.assertEqual(W.ESLDeskWidget._stats_sig(s0), W.ESLDeskWidget._stats_sig(s1))
        self.assertNotEqual(W.ESLDeskWidget._stats_sig(s1), W.ESLDeskWidget._stats_sig(s2))
        self.assertNotEqual(W.ESLDeskWidget._stats_sig(s0), W.ESLDeskWidget._stats_sig(sn))
        self.assertEqual(quantize_net_bps(999.0), 0)
        self.assertEqual(quantize_net_bps(1000.0), 1)
        self.assertEqual(quantize_net_bps(None), -1)

        app, _ = self._create_app()
        with (
            mock.patch.object(app.weather_client, "resolve_location", return_value=("Hà Nội", 21.0285, 105.8542)),
            mock.patch.object(app.weather_client, "get_weather", return_value=_make_sample_weather(date(2026, 12, 25))),
            mock.patch.object(app.calendar_client, "fetch", return_value=CalendarSummary([], [], 0, False)),
            mock.patch.object(app.sys_monitor, "sample_periodic", side_effect=AssertionError("refresh must not call sample_periodic")),
            mock.patch.object(app.sys_monitor, "latest", return_value=s2),
        ):
            app._refresh_worker(force_weather=False)

    def test_stale_weather_result_discarded(self) -> None:
        app, _ = self._create_app()
        today_d = date(2026, 12, 25)
        fresh = _make_sample_weather(today_d, us_aqi=42)
        app._last_weather = fresh

        def _slow_weather(**kwargs):
            # Simulate user changing config mid-flight
            app._update_config(lambda c: c["weather"].__setitem__("city", "Tokyo"), persist=False, bump_gen=True)
            return _make_sample_weather(today_d, us_aqi=250)

        with (
            mock.patch.object(app.weather_client, "resolve_location", return_value=("Hà Nội", 21.0285, 105.8542)),
            mock.patch.object(app.weather_client, "get_weather", side_effect=_slow_weather),
            mock.patch.object(app.calendar_client, "fetch", return_value=CalendarSummary([], [], 0, False)),
        ):
            app._refresh_worker(force_weather=True)
            app.root.update()
        self.assertEqual(app._last_weather.current_us_aqi, 42)


class TestPopupsAndSettings(_IsolatedWidgetTestCase):
    def test_day_detail_popup_lunar_and_out_of_range(self) -> None:
        app, _ = self._create_app()
        d_tet = date(2026, 2, 17)
        ev = CalendarEvent(
            title="Họp đầu năm",
            start=datetime(2026, 2, 17, 9, 0),
            end=datetime(2026, 2, 17, 10, 0),
            is_all_day=False,
            is_done=False,
            is_ongoing=False,
            location="https://meet.google.com/abc-defg-hij",
            calendar_name="Công việc",
            source_id="work-1",
            source_color="#D97706",
            source_kind="ics",
        )
        app._last_cal = CalendarSummary(
            events_today=[], upcoming_events=[], done_count=0, has_urls=True, events_by_date={d_tet: [ev]}
        )
        app._open_day_detail_popup(d_tet)
        self.assertIsNotNone(app._detail_win)
        self.assertEqual(app._detail_key, ("cal", d_tet))

        # Out-of-range date gracefully falls back to Solar-only
        app._open_day_detail_popup(date(1799, 1, 1))
        self.assertIsNotNone(app._detail_win)
        self.assertEqual(app._detail_key, ("cal", date(1799, 1, 1)))
        app._close_detail_popup()

    def test_weather_metric_hit_and_waqi_cams_separation(self) -> None:
        app, _ = self._create_app()
        today_d = app._active_now().date()
        w_waqi = _make_sample_weather(today_d, aqi_source="waqi", us_aqi=165, uv=8.2)
        app._last_weather = w_waqi

        # First open on pm25
        app._open_weather_detail_popup(w_waqi.weekly[0], initial_metric="pm25")
        self.assertEqual(app._detail_win._weather_state["metric"], "aqi")
        self.assertEqual(app._detail_win._weather_state["sub_by_metric"]["aqi"], "pm25")

        # Click open_weather_metric("aqi") while popup already open -> switches to aqi / us_aqi!
        with mock.patch.object(W, "aqi_health_advisory", wraps=W.aqi_health_advisory) as spy_adv:
            app._handle_hit(HitRegion(0, 0, 10, 10, "open_weather_metric", "aqi"))
            self.assertEqual(app._detail_win._weather_state["metric"], "aqi")
            self.assertEqual(app._detail_win._weather_state["sub_by_metric"]["aqi"], "us_aqi")
            self.assertTrue(spy_adv.called)
            call_kw = spy_adv.call_args.kwargs
            self.assertEqual(call_kw.get("aqi_source"), "waqi")
            self.assertEqual(call_kw.get("pollutants_source"), "cams")

        # Click open_weather_metric("uv") -> switches to uv
        app._handle_hit(HitRegion(0, 0, 10, 10, "open_weather_metric", "uv"))
        self.assertEqual(app._detail_win._weather_state["metric"], "uv")

        # Verify no fabricated % in AQI attribution caption
        app._handle_hit(HitRegion(0, 0, 10, 10, "open_weather_metric", "aqi"))
        all_labels = []

        def _collect_text(widget: tk.Misc) -> None:
            for ch in widget.winfo_children():
                if isinstance(ch, tk.Label):
                    all_labels.append(str(ch.cget("text")))
                _collect_text(ch)

        _collect_text(app._detail_win)
        joined = "\n".join(all_labels)
        self.assertTrue(("Mọc" in joined and "Lặn" in joined) or ("Rise" in joined and "Set" in joined))
        self.assertNotIn("% chính xác", joined)
        self.assertNotIn("~70", joined)
        app._close_detail_popup()

    def test_system_popup_net_and_chart_timer_cleanup(self) -> None:
        app, _ = self._create_app()
        import time as _time
        now_m = _time.monotonic() - 12.0
        app.sys_monitor._latest_stats = _make_stats(down=2_500_000.0, up=450_000.0)
        app.sys_monitor._history.extend(
            [
                SystemSample(now_m - 10, 50, 20, 10, 1_000_000.0, 200_000.0, False),
                SystemSample(now_m - 5, 55, 25, 12, 2_500_000.0, 450_000.0, False),
            ]
        )

        # NET popup opens with chart collapsed by default and shows ↓ / ↑ speeds
        app._open_system_detail_popup("net")
        self.assertFalse(app._sys_chart_expanded)
        self.assertIsNone(app._sys_chart_after_id)
        txt_widget = next(
            w for w in app._detail_win.winfo_children()[0].winfo_children()[0].winfo_children()
            if isinstance(w, tk.Frame)
        )
        # Expand chart -> timer starts
        app._detail_win._toggle_chart_fn()
        self.assertTrue(app._sys_chart_expanded)
        self.assertIsNotNone(app._sys_chart_after_id)
        first_aid = app._sys_chart_after_id
        self.assertEqual(app._detail_win._sys_chart_tick_count, 1)

        # Collapse chart -> timer cancelled
        app._detail_win._toggle_chart_fn()
        self.assertFalse(app._sys_chart_expanded)
        self.assertIsNone(app._sys_chart_after_id)
        self.assertNotIn(first_aid, app._after_ids)

        # Re-expand then switch kind -> old timer cancelled
        app._detail_win._toggle_chart_fn()
        self.assertIsNotNone(app._sys_chart_after_id)
        with mock.patch.object(W, "top_ram_processes", return_value=[]):
            app._open_system_detail_popup("ram")
        self.assertFalse(app._sys_chart_expanded)
        self.assertIsNone(app._sys_chart_after_id)

        # Expand then hide -> timer cancelled
        app._detail_win._toggle_chart_fn()
        self.assertIsNotNone(app._sys_chart_after_id)
        app._hide_widget()
        self.assertIsNone(app._sys_chart_after_id)
        app._show_widget()

        # Close -> timer cancelled
        app._open_system_detail_popup("cpu", expand_chart=True)
        self.assertIsNotNone(app._sys_chart_after_id)
        app._close_detail_popup()
        self.assertIsNone(app._sys_chart_after_id)

    def test_waqi_only_without_cams_no_crash_and_no_zero_coercion(self) -> None:
        app, _ = self._create_app()
        now_dt = datetime(2026, 12, 25, 14, 0)
        today_d = now_dt.date()
        pts_no_cams = [
            HourlyPoint(
                hour=h,
                time_label=f"{h:02d}:00",
                temp_c=25.0,
                feels_like_c=26.0,
                weather_code=0,
                icon="sun",
                desc="Trời quang",
                rain_prob=0,
                rain_mm=0.0,
                wind_kmh=8.0,
                wind_gust_kmh=12.0,
                wind_dir_deg=90,
                humidity=60,
                uv_index=2.0,
                dew_point_c=16.0,
                visibility_km=15.0,
                pressure_hpa=1014.0,
                us_aqi=None,
                eu_aqi=None,
                pm2_5=None,
                pm10=None,
                is_day=(6 <= h < 18),
            )
            for h in range(24)
        ]
        fc = DayForecast(
            date_obj=today_d,
            weekday="T6",
            temp_min=20,
            temp_max=29,
            rain_prob=0,
            icon="sun",
            desc="Trời quang",
            wind_max_kmh=12,
            weather_code=0,
            uv_max=4.0,
            aqi_max=None,
            has_aqi=False,
            sunrise=f"{today_d.isoformat()}T06:15",
            sunset=f"{today_d.isoformat()}T17:32",
            hourly_24h=pts_no_cams,
        )
        w_waqi_only = WeatherData(
            city="Hà Nội",
            current_temp=27,
            current_desc="Trời quang",
            current_icon="sun",
            today_min=20,
            today_max=29,
            today_rain_prob=0,
            weekly=[fc],
            fetched_at=now_dt,
            timezone="Asia/Ho_Chi_Minh",
            current_is_day=True,
            current_us_aqi=145,
            current_eu_aqi=None,
            current_pm2_5=None,
            current_pm10=None,
            current_uv=3.0,
            aqi_source="waqi",
            aqi_station_name="Public Station",
            aqi_station_time="2026-12-25 13:00",
            aqi_station_distance_km=1.8,
            aqi_attributions=["Example Agency"],
            location_lat=21.0285,
            location_lon=105.8542,
        )
        app._last_weather = w_waqi_only
        with mock.patch.object(app, "_active_now", return_value=now_dt):
            app._open_weather_detail_popup(fc, initial_metric="aqi")
            labels = []

            def _walk(w: tk.Misc) -> None:
                for ch in w.winfo_children():
                    if isinstance(ch, tk.Label):
                        labels.append(str(ch.cget("text")))
                    _walk(ch)

            _walk(app._detail_win)
            text_all = "\n".join(labels)
            self.assertIn("145 AQI", text_all)
            self.assertIn("CAMS PM2.5: --", text_all)
            self.assertIn("PM10: --", text_all)
            self.assertIn("EU AQI: --", text_all)
            self.assertIn("Đỉnh: --", text_all)

            # Switch to PM2.5 sub-mode: must show "-- µg/m³", NOT "0.0 µg/m³"
            app._open_weather_detail_popup(fc, initial_metric="pm25")
            labels.clear()
            _walk(app._detail_win)
            text_pm = "\n".join(labels)
            self.assertIn("-- µg/m³", text_pm)
            self.assertNotIn("0.0 µg/m³", text_pm)
            app._close_detail_popup()

    def test_weather_popup_2330_now_label(self) -> None:
        app, _ = self._create_app()
        dt_2330 = datetime(2026, 12, 25, 23, 30)
        w = _make_sample_weather(dt_2330.date(), aqi_source="cams", us_aqi=80, uv=0.0)
        app._last_weather = w
        with mock.patch.object(app, "_active_now", return_value=dt_2330):
            app._open_weather_detail_popup(w.weekly[0], initial_metric="temp")
            sp = W.sample_point_at_hour(app._detail_win._weather_state["metrics_obj"], 23.5, lang="vi")
            self.assertTrue(sp["is_now"])
            self.assertEqual(sp["time_str"], "23:30")
            app._close_detail_popup()

    def test_settings_preserves_calendar_id_color_and_local_color(self) -> None:
        init_cals = [
            {"id": "stable-work-1", "name": "Work", "url": "https://example.com/work.ics", "enabled": True, "color": "#9333EA"}
        ]
        app, _ = self._create_app({"calendars": init_cals, "local_calendar_color": "#0F766E"})
        app.open_settings()
        sw = app._settings_win
        self.assertIsNotNone(sw)
        # Rename calendar entry in the live UI & verify save preserves id & color
        entries = []

        def _find_entries(w: tk.Misc) -> None:
            for ch in w.winfo_children():
                if isinstance(ch, tk.Entry):
                    entries.append(ch)
                _find_entries(ch)

        _find_entries(sw)
        for ent in entries:
            if ent.get() == "Work":
                ent.delete(0, "end")
                ent.insert(0, "Renamed Work")
                break
        # Click "Lưu & Cập nhật" / "Save & Refresh"
        save_btn = None

        def _find_save(w: tk.Misc) -> None:
            nonlocal save_btn
            for ch in w.winfo_children():
                if isinstance(ch, tk.Label) and str(ch.cget("text")) in ("Lưu & Cập nhật", "Save & Refresh"):
                    save_btn = ch
                _find_save(ch)

        _find_save(sw)
        self.assertIsNotNone(save_btn)
        sw.update()
        with mock.patch.object(app, "trigger_refresh"):
            save_btn.event_generate("<Button-1>", x=10, y=10)
            app.root.update()
            if sw.winfo_exists():
                # Fallback for headless Tk window managers dropping synthetic events on unmapped coords
                cmd_name = save_btn.bind("<Button-1>")
                if cmd_name:
                    save_btn.tk.eval(cmd_name.replace("%#", "0").replace("%x", "10").replace("%y", "10"))
                    app.root.update()
        self.assertFalse(sw.winfo_exists())
        self.assertEqual(app.cfg["calendars"][0]["id"], "stable-work-1")
        self.assertEqual(app.cfg["calendars"][0]["color"], "#9333EA")
        self.assertEqual(app.cfg["calendars"][0]["name"], "Renamed Work")
        self.assertEqual(app.cfg["local_calendar_color"], "#0F766E")
        # Language/theme switch with open popups + open/close cycles
        app._open_day_detail_popup(date(2026, 12, 25))
        app.var_lang = tk.StringVar(value="en")
        app._on_language_change()
        app.root.update()
        app.var_lang.set("vi")
        app._on_language_change()
        app.root.update()
        app._close_detail_popup()


class TestLockSnapAndTrayHidden(_IsolatedWidgetTestCase):
    def test_lock_sync_cursor_and_drag_threshold(self) -> None:
        app, fake_tray = self._create_app({"lock_position": False, "edge_snap": True})
        app.open_settings()
        self.assertIsNotNone(app._settings_lock_sync)

        # Toggle lock immediately from menu/tray -> syncs Settings + tray + disk
        app._set_lock_position(True, source="tray")
        self.assertTrue(app.cfg["lock_position"])
        self.assertTrue(app.var_lock_position.get())
        with open(self.cfg_path, "r", encoding="utf-8") as f:
            self.assertTrue(json.load(f)["lock_position"])
        fake_tray.update_state.assert_called()

        # Cancel Settings MUST NOT revert lock_position
        app._clear_live_preview()
        app._settings_win.destroy()
        self.assertTrue(app.cfg["lock_position"])

        # Cursor: arrow on empty locked area, hand2 on hit region
        app._hit_map = [HitRegion(10, 10, 40, 40, "goto_today", None)]
        ev_empty = mock.MagicMock(x=200, y=100)
        ev_hit = mock.MagicMock(x=20, y=20)
        app._on_hover(ev_empty)
        self.assertEqual(app.label.cget("cursor"), "arrow")
        app._on_hover(ev_hit)
        self.assertEqual(app.label.cget("cursor"), "hand2")

        # Drag past threshold while locked does NOT trigger click or save coords
        with mock.patch.object(app, "_handle_hit") as mock_hit:
            app._on_drag_start(mock.MagicMock(x=20, y=20))
            app._on_drag_motion(mock.MagicMock(x=35, y=20))
            app._on_drag_end(mock.MagicMock(x=35, y=20))
        mock_hit.assert_not_called()

        # Unlock -> cursor fleur, drag snaps via snap_rect_to_work_area
        app._set_lock_position(False, source="widget")
        app._on_hover(ev_empty)
        self.assertEqual(app.label.cget("cursor"), "fleur")
        with (
            mock.patch.object(W, "snap_rect_to_work_area", return_value=(0, 0)) as spy_snap,
            mock.patch.object(W, "clamp_rect_to_visible_work_area", return_value=(0, 0)),
        ):
            app._on_drag_start(mock.MagicMock(x=20, y=20))
            app._on_drag_motion(mock.MagicMock(x=40, y=40))
            app._on_drag_end(mock.MagicMock(x=40, y=40))
        spy_snap.assert_called_once()

    def test_clamp_even_when_locked_and_snap_disabled(self) -> None:
        app, _ = self._create_app({"lock_position": True, "edge_snap": False, "window_x": 99999, "window_y": 99999})
        with mock.patch.object(W, "clamp_rect_to_visible_work_area", return_value=(100, 120)) as spy_clamp:
            app._clamp_widget_to_visible()
        spy_clamp.assert_called()
        self.assertEqual(app.cfg["window_x"], 100)
        self.assertEqual(app.cfg["window_y"], 120)

    def test_hidden_mode_zero_repaints_show_lift_and_tray_lost(self) -> None:
        app, fake_tray = self._create_app({"always_on_top": False})
        app._hide_widget()
        self.assertFalse(app._is_visible)
        count_before = app._widget_repaint_count

        # Exercise redraw, theme flip, sys patch, queued callbacks while hidden -> 0 repaints!
        app._redraw_from_state()
        app._last_observed_dark = not app._active_theme.is_dark
        with mock.patch.object(W, "auto_is_dark", return_value=app._active_theme.is_dark):
            app._theme_watchdog()
        app._apply_image(app.last_screen)
        app._sys_worker()
        app.root.update()
        self.assertEqual(app._widget_repaint_count, count_before)

        # Show lifts WITHOUT mutating always_on_top, resets net baseline with gap, triggers 1 redraw
        with mock.patch.object(app.sys_monitor, "reset_net_baseline") as spy_reset:
            app._show_widget()
        self.assertTrue(app._is_visible)
        self.assertFalse(app.cfg["always_on_top"])
        spy_reset.assert_called_once_with(mark_gap=True)
        self.assertEqual(app._widget_repaint_count, count_before + 1)

        # Hide again then simulate tray_lost -> widget auto-restores!
        app._hide_widget()
        self.assertFalse(app._is_visible)
        app._tray_queue.put("tray_lost")
        app._drain_tray_queue()
        self.assertTrue(app._is_visible)
        self.assertFalse(app._tray_available)

        # Simulated TaskbarCreated check
        self.assertTrue(fake_tray.simulate_taskbar_created())

    def test_tray_unavailable_disables_hide(self) -> None:
        app, _ = self._create_app(tray_available=False)
        self.assertFalse(app._tray_available)
        app._hide_widget()
        self.assertTrue(app._is_visible)  # Must stay accessible


def _make_two_week_weather(today_d: date) -> W.WeatherData:
    monday_d = today_d - timedelta(days=today_d.weekday())
    next_monday_d = monday_d + timedelta(days=7)

    def _build_day(d_obj: date, *, has_aqi: bool, us_aqi: int | None, next_h0: HourlyPoint | None = None) -> DayForecast:
        pts = [
            HourlyPoint(
                hour=h,
                time_label=f"{h:02d}:00",
                temp_c=float(18 + (h % 8)),
                feels_like_c=float(18 + (h % 8)),
                weather_code=0,
                icon="moon" if (h < 6 or h >= 18) else "sun",
                desc="Quang đãng" if (h < 6 or h >= 18) else "Nắng nhẹ",
                rain_prob=15,
                rain_mm=0.2 if h == 15 else 0.0,
                wind_kmh=9.0,
                wind_gust_kmh=14.0,
                wind_dir_deg=120,
                humidity=62,
                uv_index=6.0 if 11 <= h <= 13 else 0.0,
                dew_point_c=14.0,
                visibility_km=12.0,
                pressure_hpa=1015.0,
                us_aqi=us_aqi if has_aqi else None,
                eu_aqi=52 if has_aqi else None,
                pm2_5=42.5 if has_aqi else None,
                pm10=68.0 if has_aqi else None,
                no2=28.0 if has_aqi else None,
                ozone=96.0 if has_aqi else None,
                so2=12.0 if has_aqi else None,
                co=640.0 if has_aqi else None,
                us_aqi_pm2_5=118 if has_aqi else None,
                us_aqi_pm10=57 if has_aqi else None,
                us_aqi_no2=14 if has_aqi else None,
                us_aqi_ozone=45 if has_aqi else None,
                us_aqi_so2=7 if has_aqi else None,
                us_aqi_co=6 if has_aqi else None,
                is_day=(6 <= h < 18),
            )
            for h in range(24)
        ]
        return DayForecast(
            date_obj=d_obj,
            weekday=W.VN_DAY_ABBR[d_obj.weekday()] if hasattr(W, "VN_DAY_ABBR") else ["T2", "T3", "T4", "T5", "T6", "T7", "CN"][d_obj.weekday()],
            temp_min=18,
            temp_max=28,
            rain_prob=15,
            icon="sun",
            desc="Nắng nhẹ",
            wind_max_kmh=15,
            weather_code=0,
            uv_max=6.0,
            aqi_max=us_aqi if has_aqi else None,
            has_aqi=has_aqi,
            sunrise=f"{d_obj.isoformat()}T06:15",
            sunset=f"{d_obj.isoformat()}T17:32",
            hourly_24h=pts,
            next_hour_0=next_h0,
        )

    next_week = [_build_day(next_monday_d + timedelta(days=i), has_aqi=False, us_aqi=None) for i in range(7)]
    this_week = [
        _build_day(
            monday_d + timedelta(days=i),
            has_aqi=True,
            us_aqi=118 + i,
            next_h0=(next_week[0].hourly_24h[0] if i == 6 else None),
        )
        for i in range(7)
    ]
    for i in range(6):
        this_week[i].next_hour_0 = this_week[i + 1].hourly_24h[0]

    return WeatherData(
        city="Hà Nội",
        current_temp=24,
        current_desc="Quang đãng",
        current_icon="sun",
        today_min=18,
        today_max=28,
        today_rain_prob=15,
        weekly=this_week,
        next_weekly=next_week,
        fetched_at=datetime(today_d.year, today_d.month, today_d.day, 12, 0),
        timezone="Asia/Ho_Chi_Minh",
        current_is_day=True,
        current_us_aqi=124,
        current_pm2_5=42.5,
        current_pm10=68.0,
        current_no2=28.0,
        current_ozone=96.0,
        current_so2=12.0,
        current_co=640.0,
        current_us_aqi_pm2_5=118,
        current_us_aqi_pm10=57,
        current_us_aqi_no2=14,
        current_us_aqi_ozone=45,
        current_us_aqi_so2=7,
        current_us_aqi_co=6,
        current_uv=5.5,
        current_humidity=62,
        current_wind=9,
        current_wind_gust=14,
        aqi_source="cams",
        location_lat=21.0285,
        location_lon=105.8542,
    )


def _collect_widget_texts(root: tk.Misc) -> list[str]:
    out: list[str] = []

    def _walk(w: tk.Misc) -> None:
        for ch in w.winfo_children():
            if isinstance(ch, tk.Label):
                t = str(ch.cget("text") or "")
                if t:
                    out.append(t)
            _walk(ch)

    _walk(root)
    return out


class TestWave3Integration(_IsolatedWidgetTestCase):
    def test_system_popup_full_chart_toggle_hides_body_and_restores(self) -> None:
        app, _ = self._create_app({"language": "vi"})
        import time as _time
        now_m = _time.monotonic() - 12.0
        app.sys_monitor._history.clear()
        for i in range(6):
            app.sys_monitor._history.append(
                SystemSample(
                    ts_mono=now_m + i * 2.0,
                    ram_pct=50.0,
                    cpu_pct=20.0 + i * 5.0,
                    gpu_pct=15.0,
                    net_down_bps=None,
                    net_up_bps=None,
                )
            )
        with mock.patch.object(W, "top_cpu_processes", return_value=[{"name": "python.exe", "pct": 12.3, "count": 1}]):
            app._open_system_detail_popup("cpu", expand_chart=False)
            win = app._detail_win
            self.assertIsNotNone(win)
            self.assertEqual(win._body_wrap.winfo_manager(), "pack")
            self.assertEqual(win._chart_frame.winfo_manager(), "")
            self.assertEqual(str(win._chart_btn.cget("text")), "Biểu đồ 60s")
            self.assertIsNotNone(app._sys_info_after_id)
            self.assertIsNone(app._sys_chart_after_id)

            # Toggle to Full-Chart mode: body_wrap completely hidden, chart expanded
            from tkinter import font as _tkf
            f_btn = _tkf.Font(root=win, font=("Segoe UI", 8, "bold"))
            win._toggle_chart_fn()
            app.root.update_idletasks()
            self.assertEqual(win._body_wrap.winfo_manager(), "")
            self.assertEqual(win._chart_frame.winfo_manager(), "pack")
            self.assertEqual(str(win._chart_btn.cget("text")), "Xem thông tin")
            # Pill background image must comfortably fit the wider "Xem thông tin" text with zero clipping
            self.assertGreaterEqual(
                win._chart_btn._pill_refs[0].width(),
                f_btn.measure("Xem thông tin") + 22,
            )
            self.assertIsNone(app._sys_info_after_id)
            self.assertIsNotNone(app._sys_chart_after_id)
            chart_lbl = win._chart_frame.winfo_children()[0]
            self.assertGreaterEqual(chart_lbl._chart_ref.height(), 220)

            # Toggle back to Info mode: chart hidden, body restored, Info timer resumed
            win._toggle_chart_fn()
            app.root.update_idletasks()
            self.assertEqual(win._chart_frame.winfo_manager(), "")
            self.assertEqual(win._body_wrap.winfo_manager(), "pack")
            self.assertEqual(str(win._chart_btn.cget("text")), "Biểu đồ 60s")
            self.assertIsNone(app._sys_chart_after_id)
            self.assertIsNotNone(app._sys_info_after_id)
            app._close_detail_popup()

    def test_system_popup_live_info_refresh_pause_and_cleanup(self) -> None:
        app, _ = self._create_app({"language": "vi"})
        # Capture scheduled delays/callbacks cleanly without waiting seconds
        scheduled: list[tuple[int, object, str]] = []
        orig_after = app._after

        def _spy_after(delay_ms: int, cb):
            aid = orig_after(delay_ms, cb)
            if aid:
                scheduled.append((delay_ms, cb, aid))
            return aid

        with mock.patch.object(app, "_after", side_effect=_spy_after):
            # 1) NET live refresh (1500 ms, Avg & Peak in text, updates without closing)
            import time as _time
            now_m = _time.monotonic()
            app.sys_monitor._history.clear()
            app.sys_monitor._history.append(
                SystemSample(ts_mono=now_m - 4.0, ram_pct=50.0, cpu_pct=20.0, gpu_pct=10.0, net_down_bps=2000.0, net_up_bps=500.0)
            )
            app.sys_monitor._history.append(
                SystemSample(ts_mono=now_m - 2.0, ram_pct=50.0, cpu_pct=20.0, gpu_pct=10.0, net_down_bps=8000.0, net_up_bps=1500.0)
            )
            app.sys_monitor._latest_stats = _make_stats(down=8000.0, up=1500.0)
            app._open_system_detail_popup("net", expand_chart=False)
            win_net = app._detail_win
            txt1 = win_net._body_text.get("1.0", "end")
            self.assertIn("TB 60s", txt1)
            self.assertIn("Đỉnh 60s", txt1)
            self.assertIn("5 KB/s", txt1)  # avg of 2k & 8k
            self.assertIn("8 KB/s", txt1)  # peak
            net_info_cbs = [(d, cb) for d, cb, aid in scheduled if aid == app._sys_info_after_id]
            self.assertEqual(net_info_cbs[0][0], 1500)
            # Simulate live speed change and invoke scheduled Info tick directly
            app.sys_monitor._latest_stats = _make_stats(down=12000.0, up=3000.0)
            app.sys_monitor._history.append(
                SystemSample(ts_mono=now_m - 0.5, ram_pct=50.0, cpu_pct=20.0, gpu_pct=10.0, net_down_bps=12000.0, net_up_bps=3000.0)
            )
            net_info_cbs[0][1]()
            txt2 = win_net._body_text.get("1.0", "end")
            self.assertIn("12 KB/s", txt2)
            self.assertTrue(win_net.winfo_exists())

            # 2) Switch to RAM (2500 ms) -> previous timer cancelled, scroll position preserved
            ram_rows = [{"name": f"app{i}.exe", "mb": 512.0 + i * 10, "pct": 3.0, "count": 1} for i in range(18)]
            with mock.patch.object(W, "top_ram_processes", return_value=ram_rows):
                app._open_system_detail_popup("ram", expand_chart=False)
                win_ram = app._detail_win
                # Pump thread result into Tk
                for _ in range(80):
                    app.root.update()
                    if win_ram._sys_info_tick_count >= 1:
                        break
                    threading.Event().wait(0.01)
                self.assertEqual(win_ram._sys_info_tick_count, 1)
                win_ram._body_text.yview_moveto(0.4)
                app.root.update_idletasks()
                y_before = float(win_ram._body_text.yview()[0])
                self.assertGreater(y_before, 0.05)
                ram_info_cbs = [(d, cb) for d, cb, aid in scheduled if aid == app._sys_info_after_id]
                self.assertEqual(ram_info_cbs[0][0], 2500)
                ram_info_cbs[0][1]()
                for _ in range(80):
                    app.root.update()
                    if win_ram._sys_info_tick_count >= 2:
                        break
                    threading.Event().wait(0.01)
                self.assertEqual(win_ram._sys_info_tick_count, 2)
                self.assertAlmostEqual(float(win_ram._body_text.yview()[0]), y_before, delta=0.08)

            # 3) CPU uses 3000 ms cadence and sample_sec=1.0
            with mock.patch.object(W, "top_cpu_processes", return_value=[]) as spy_cpu:
                app._open_system_detail_popup("cpu", expand_chart=False)
                cpu_info_cbs = [(d, cb) for d, cb, aid in scheduled if aid == app._sys_info_after_id]
                self.assertEqual(cpu_info_cbs[0][0], 3000)
                for _ in range(30):
                    app.root.update()
                    if spy_cpu.called:
                        break
                    threading.Event().wait(0.01)
                spy_cpu.assert_called_with(1.0, 12)

            # 4) GPU uses 4000 ms cadence; hiding cancels ALL timers
            with mock.patch.object(W, "top_gpu_processes", return_value=([], [])):
                app._open_system_detail_popup("gpu", expand_chart=False)
                gpu_info_cbs = [(d, cb) for d, cb, aid in scheduled if aid == app._sys_info_after_id]
                self.assertEqual(gpu_info_cbs[0][0], 4000)
                app._hide_widget()
                self.assertIsNone(app._sys_info_after_id)
                self.assertIsNone(app._sys_chart_after_id)
                app._close_detail_popup()
                self.assertIsNone(app._sys_info_after_id)
                self.assertIsNone(app._sys_chart_after_id)

    def test_weather_popup_two_week_switcher_and_honest_next_week_aqi(self) -> None:
        app, _ = self._create_app({"language": "vi"})
        today_d = date(2026, 12, 25)
        w2 = _make_two_week_weather(today_d)
        app._last_weather = w2
        with mock.patch.object(app, "_active_now", return_value=datetime(2026, 12, 25, 12, 0)):
            app._open_weather_detail_popup(w2.weekly[4], initial_metric="aqi")
            win = app._detail_win
            self.assertEqual(len(win._week_switch_pills), 2)
            pill_texts = [str(lbl.cget("text")) for _i, lbl in win._week_switch_pills]
            self.assertEqual(pill_texts, ["Tuần này", "Tuần sau"])
            self.assertEqual(win._weather_state["day_dates"], [d.date_obj for d in w2.weekly])

            # Switch to next week -> honest empty AQI (not 0), metric preserved
            win._switch_week_fn(1)
            self.assertEqual(win._weather_state["metric"], "aqi")
            self.assertEqual(win._weather_state["day_dates"], [d.date_obj for d in w2.next_weekly])
            self.assertEqual(win._weather_state["fc"].date_obj, w2.next_weekly[0].date_obj)
            all_txt = "\n".join(_collect_widget_texts(win))
            self.assertIn("Chưa có dữ liệu AQI", all_txt)
            self.assertNotIn("0 AQI", all_txt)

            # Switch back to current week
            win._switch_week_fn(0)
            self.assertEqual(win._weather_state["day_dates"], [d.date_obj for d in w2.weekly])
            # Main widget face strictly uses weekly[:7]
            self.assertEqual(len(w2.weekly[:7]), 7)
            app._close_detail_popup()

    def test_weather_popup_scrub_2359_all_8_metrics(self) -> None:
        app, _ = self._create_app({"language": "vi"})
        today_d = date(2026, 12, 25)
        w2 = _make_two_week_weather(today_d)
        app._last_weather = w2
        metrics_list = ("temp", "aqi", "uv", "wind", "rain", "humidity", "visibility", "pressure")
        with mock.patch.object(app, "_active_now", return_value=datetime(2026, 12, 25, 12, 0)):
            app._open_weather_detail_popup(w2.weekly[4], initial_metric="temp")
            win = app._detail_win
            # Find chart canvas
            canvas = None

            def _find_canvas(w: tk.Misc) -> None:
                nonlocal canvas
                for ch in w.winfo_children():
                    if isinstance(ch, tk.Canvas):
                        canvas = ch
                        return
                    _find_canvas(ch)

            _find_canvas(win)
            self.assertIsNotNone(canvas)

            for mk in metrics_list:
                app._open_weather_detail_popup(w2.weekly[4], initial_metric=mk)
                win = app._detail_win
                canvas = None
                _find_canvas(win)
                m_obj = win._weather_state["metrics_obj"]
                right_x = int(round(m_obj.plot_x2))
                press_cmd = canvas.bind("<ButtonPress-1>")
                self.assertTrue(press_cmd)
                canvas.tk.eval(press_cmd.replace("%#", "0").replace("%x", str(right_x)).replace("%y", "80"))
                app.root.update_idletasks()
                self.assertAlmostEqual(win._weather_state["hour_f"], W.MAX_SCRUB_HOUR, places=4, msg=f"metric={mk}")
                scrub_lbl = canvas.itemcget("scrub_txt", "text")
                self.assertEqual(scrub_lbl, "23:59", msg=f"metric={mk}")
                app._close_detail_popup()

    def test_aqi_info_button_opens_details_popup_scale_top3_and_mixed_note(self) -> None:
        app, _ = self._create_app({"language": "vi"})
        today_d = date(2026, 12, 25)
        w2 = _make_two_week_weather(today_d)
        app._last_weather = w2
        with mock.patch.object(app, "_active_now", return_value=datetime(2026, 12, 25, 12, 0)):
            app._open_weather_detail_popup(w2.weekly[4], initial_metric="aqi")
            w_win = app._detail_win
            self.assertTrue(hasattr(w_win, "_aqi_info_btn"))
            self.assertEqual(len(w_win._aqi_info_btn._icon_refs), 2)

            # Open AQI details via interactive (i) button callback (CAMS same-source)
            w_win._open_aqi_details_fn()
            aqi_win = app._aqi_detail_win
            self.assertIsNotNone(aqi_win)
            txts = "\n".join(_collect_widget_texts(aqi_win))
            for rng in ("0–50", "51–100", "101–150", "151–200", "201–300", "301+"):
                self.assertIn(rng, txts)
            for pol in ("PM2.5", "PM10", "O₃", "NO₂", "SO₂", "CO"):
                self.assertIn(pol, txts)
            self.assertIn("Top 1", txts)
            self.assertIn("Top 2", txts)
            self.assertIn("Top 3", txts)
            self.assertNotIn("%", txts)  # Zero fabricated accuracy percentages

            # Re-opening keeps single instance
            first_win = aqi_win
            w_win._open_aqi_details_fn()
            self.assertFalse(first_win.winfo_exists())
            self.assertTrue(app._aqi_detail_win.winfo_exists())
            app._close_aqi_detail_popup()
            self.assertIsNone(app._aqi_detail_win)

            # WAQI + CAMS mixed mode -> explicit separation note, NO Top 1/2/3 badges blaming CAMS
            w_mixed = _make_two_week_weather(today_d)
            w_mixed.aqi_source = "waqi"
            w_mixed.aqi_station_name = "Public Test Station"
            w_mixed.current_us_aqi = 152
            app._last_weather = w_mixed
            app._open_weather_detail_popup(w_mixed.weekly[4], initial_metric="aqi")
            app._detail_win._open_aqi_details_fn()
            mix_txts = "\n".join(_collect_widget_texts(app._aqi_detail_win))
            self.assertIn("WAQI", mix_txts)
            self.assertIn("CAMS", mix_txts)
            self.assertNotIn("Top 1", mix_txts)
            self.assertNotIn("Top 2", mix_txts)
            self.assertNotIn("Top 3", mix_txts)
            app._close_detail_popup()
            self.assertIsNone(app._aqi_detail_win)

        # Settings (i) buttons use crisp icon_renderer images
        app.open_settings()
        sw = app._settings_win
        crisp_btns = []

        def _find_info_btns(node: tk.Misc) -> None:
            for ch in node.winfo_children():
                if isinstance(ch, tk.Label) and hasattr(ch, "_imgs") and hasattr(ch, "_retheme_fn"):
                    crisp_btns.append(ch)
                _find_info_btns(ch)

        _find_info_btns(sw)
        self.assertGreaterEqual(len(crisp_btns), 3)
        for b in crisp_btns:
            self.assertEqual(len(b._imgs), 2)
            self.assertGreaterEqual(b._imgs[0].width(), 18)
        sw.destroy()

    def test_lock_position_saves_live_coords_and_reasserts_on_startup(self) -> None:
        app, _ = self._create_app({"lock_position": False, "window_x": 10, "window_y": 20})
        with (
            mock.patch.object(app.root, "winfo_x", return_value=321),
            mock.patch.object(app.root, "winfo_y", return_value=456),
            mock.patch.object(W, "clamp_rect_to_visible_work_area", return_value=(321, 456)),
            mock.patch.object(W, "save_config", wraps=W.save_config) as spy_save,
        ):
            app._set_lock_position(True, source="menu")
        self.assertEqual(spy_save.call_count, 1)
        self.assertTrue(app.cfg["lock_position"])
        self.assertEqual(app.cfg["window_x"], 321)
        self.assertEqual(app.cfg["window_y"], 456)
        with open(self.cfg_path, "r", encoding="utf-8") as f:
            disk = json.load(f)
        self.assertTrue(disk["lock_position"])
        self.assertEqual(disk["window_x"], 321)
        self.assertEqual(disk["window_y"], 456)

        # Reassert on startup applies saved coords clamped to rcWork
        with (
            mock.patch.object(W, "clamp_rect_to_visible_work_area", return_value=(321, 456)) as spy_clamp,
            mock.patch.object(app.root, "geometry") as spy_geom,
        ):
            app._reassert_locked_position()
        spy_clamp.assert_called()
        spy_geom.assert_called_with("+321+456")

    def test_clock_minute_tick_skips_redundant_redraw_but_rolls_over_midnight(self) -> None:
        app, _ = self._create_app({"theme": "light", "style": "aqua"})
        dt_2358 = datetime(2026, 12, 25, 23, 58)
        dt_2359 = datetime(2026, 12, 25, 23, 59)
        dt_0000 = datetime(2026, 12, 26, 0, 0)
        app._last_weather = _make_two_week_weather(dt_2358.date())
        app._redraw_from_state(now=dt_2358)
        c0 = app._widget_repaint_count

        # Ordinary minute change (23:58 -> 23:59): MUST skip full widget redraw!
        self.assertFalse(app._maybe_redraw_for_tick(now=dt_2359))
        self.assertEqual(app._widget_repaint_count, c0)

        # Midnight rollover (2026-12-25 -> 2026-12-26): MUST redraw!
        self.assertTrue(app._maybe_redraw_for_tick(now=dt_0000))
        self.assertEqual(app._widget_repaint_count, c0 + 1)
        self.assertEqual(app._last_rendered_date, dt_0000.date())

        # Reminder timer also detects midnight date rollover to a new day
        dt_next = datetime(2026, 12, 27, 0, 0)
        with (
            mock.patch.object(app, "_active_now", return_value=dt_next),
            mock.patch.object(app, "_check_due_reminders"),
            mock.patch.object(app, "_schedule_reminder_check"),
        ):
            app._on_reminder_timer()
        self.assertEqual(app._widget_repaint_count, c0 + 2)
        self.assertEqual(app._last_rendered_date, dt_next.date())

    def test_popups_resizable_and_dynamic_chart_reflow(self) -> None:
        app, _ = self._create_app({"language": "vi", "style": "aqua", "theme": "dark"})
        import time as _time
        now_m = _time.monotonic() - 16.0
        app.sys_monitor._history.clear()
        for i in range(8):
            app.sys_monitor._history.append(
                SystemSample(
                    ts_mono=now_m + i * 2.0,
                    ram_pct=48.0 + (i % 3),
                    cpu_pct=25.0 + i * 3.0,
                    gpu_pct=10.0,
                    net_down_bps=50_000.0,
                    net_up_bps=12_000.0,
                )
            )

        # 1. System popup resizable + chart expands cleanly with window size + preserves resized size on toggle
        app._open_system_detail_popup("ram", expand_chart=True)
        sys_win = app._detail_win
        self.assertIsNotNone(sys_win)
        self.assertEqual(sys_win.resizable(), (True, True))
        self.assertGreaterEqual(sys_win.minsize()[0], 400)
        chart_lbl = sys_win._chart_frame.winfo_children()[0]
        sys_win.geometry("720x480+80+80")
        app.root.update()
        # Trigger render directly with updated geometry to verify full reflow deterministically
        sys_win._render_chart_fn()
        self.assertGreaterEqual(chart_lbl._chart_ref.width(), 620)
        self.assertGreaterEqual(chart_lbl._chart_ref.height(), 320)
        sys_win._sys_user_resized = True
        sys_win._toggle_chart_fn()  # Info -> cancels resize timer
        self.assertIsNone(sys_win._sys_resize_after_id)
        sys_win._toggle_chart_fn()  # Back to Chart
        app._close_detail_popup()
        self.assertIsNone(sys_win._sys_resize_after_id)

        # 2. Weather popup resizable + chart reflows to larger canvas and updates metrics.width
        wx = _make_two_week_weather(date(2026, 12, 25))
        app._last_weather = wx
        app._open_weather_detail_popup(wx.weekly[4], initial_metric="temp")
        wx_win = app._detail_win
        self.assertIsNotNone(wx_win)
        self.assertEqual(wx_win.resizable(), (True, True))
        self.assertGreaterEqual(wx_win.minsize()[0], 420)
        st_wx = wx_win._weather_state
        init_w = st_wx["chart_w"]
        self.assertGreaterEqual(init_w, 460)
        st_wx["chart_w"] = 660
        st_wx["chart_h"] = 300
        wx_win._chart_canvas.configure(width=660, height=300)
        wx_win._rebuild_chart_fn(allow_fit=False)
        self.assertEqual(st_wx["metrics_obj"].width, 660)
        self.assertEqual(st_wx["metrics_obj"].height, 300)
        self.assertAlmostEqual(st_wx["metrics_obj"].x_to_hour(st_wx["metrics_obj"].plot_x2), 23.0 + 59.0 / 60.0, places=3)
        wx_win._cancel_resize_timer_fn()
        app._close_detail_popup()

        # 3. Day detail popup resizable
        app._open_day_detail_popup(date(2026, 12, 25))
        self.assertEqual(app._detail_win.resizable(), (True, True))
        app._close_detail_popup()

    def test_day_popup_dot_color_picker_two_modes_apply_and_reset_auto(self) -> None:
        app, _ = self._create_app({"language": "vi", "style": "aqua", "theme": "dark"})
        app._open_day_detail_popup(date(2026, 8, 13))
        day_win = app._detail_win
        self.assertIsNotNone(day_win)
        self.assertTrue(hasattr(day_win, "_dot_colors_btn"))
        self.assertEqual(str(day_win._dot_colors_btn.cget("text")), "Màu chấm")

        # Open 2-mode color picker for Lunar dot
        day_win._open_dot_colors_fn("__lunar__")
        picker = day_win._dot_picker_win
        self.assertIsNotNone(picker)
        self.assertTrue(picker.winfo_exists())
        self.assertEqual(picker._cp_state["tab"], "sliders")

        # Switch to Color Grid tab, pick cyan #00E5FF (or blue #38BDF8 from grid), and apply
        picker._cp_set_tab("grid")
        self.assertEqual(picker._cp_state["tab"], "grid")
        picker._cp_pick_grid("#38BDF8")
        self.assertEqual(picker._cp_state["mode"], "custom")
        self.assertEqual(picker._cp_state["hex"], "#38BDF8")
        picker._cp_apply()

        self.assertEqual(app.cfg["dot_color_mode"], "custom")
        self.assertEqual(app.cfg["lunar_dot_color"], "#38BDF8")
        with open(self.cfg_path, "r", encoding="utf-8") as fh:
            saved = json.loads(fh.read())
        self.assertEqual(saved["dot_color_mode"], "custom")
        self.assertEqual(saved["lunar_dot_color"], "#38BDF8")

        # Re-open picker and click Reset Auto -> restores auto mode
        app._detail_win._open_dot_colors_fn("__lunar__")
        picker2 = app._detail_win._dot_picker_win
        picker2._cp_reset_auto()
        self.assertEqual(app.cfg["dot_color_mode"], "auto")
        self.assertEqual(app.cfg["lunar_dot_color"], "")
        app._close_detail_popup()

    def test_settings_six_tabs_aqua_resize_and_windows_only(self) -> None:
        def _collect_texts(w) -> list[str]:
            out = []
            try:
                if w.winfo_class() == "Label":
                    out.append(str(w.cget("text")))
            except Exception:
                pass
            for ch in w.winfo_children():
                out.extend(_collect_texts(ch))
            return out

        for lang, expected_nav in (
            ("vi", ("Giao diện", "Tiêu đề, Logo & Nền", "Lịch & Nhắc nhở", "Thời tiết & Múi giờ", "Hệ thống & Cửa sổ", "Giới thiệu")),
            ("en", ("Appearance", "Title, Logo & Background", "Calendars & Reminders", "Weather & Timezone", "System & Window", "About")),
        ):
            app, _ = self._create_app({"language": lang, "style": "aqua", "theme": "dark"})
            app.open_settings()
            sw = app._settings_win
            self.assertIsNotNone(sw)
            tabs = sw._settings_tabs
            nav = sw._settings_nav_items
            self.assertEqual(
                list(tabs.keys()),
                ["appearance", "personalize", "calendars", "weather", "system", "about"],
            )
            self.assertEqual(len(nav), 6)
            nav_texts = [
                str(nav[k]["canvas"].itemcget(nav[k]["txt_id"], "text"))
                for k in ("appearance", "personalize", "calendars", "weather", "system", "about")
            ]
            self.assertEqual(tuple(nav_texts), expected_nav)
            # 8 resize handles attached
            self.assertEqual(len(getattr(sw, "_resize_handles", {})), 8)
            # Weather tab contains WAQI/city; System tab contains autostart/lock/icon
            wx_txt = " ".join(_collect_texts(tabs["weather"]))
            sys_txt = " ".join(_collect_texts(tabs["system"]))
            about_txt = " ".join(_collect_texts(tabs["about"]))
            all_txt = " ".join(_collect_texts(sw))
            self.assertIn("WAQI", wx_txt)
            self.assertIn("Windows", sys_txt)
            self.assertIn("Windows", about_txt)
            self.assertIn("Aqua Splash", all_txt)
            self.assertNotIn("mac" + "OS", all_txt)
            self.assertNotIn("darwin", all_txt.lower())
            # Switching tabs cleanly works
            sw._select_tab_fn("weather")
            sw._select_tab_fn("system")
            sw.destroy()
            app.root.update_idletasks()
            self.assertIsNone(app._settings_logo_sync)
            self.assertIsNone(app._settings_lock_sync)
            app.quit()

    def test_day_detail_lunar_almanac_2025_02_21_resize_and_preview_bgs(self) -> None:
        from calendar_client import CalendarSummary, CalendarEvent
        from renderer import resolve_theme

        def _collect_texts(w) -> list[str]:
            out = []
            try:
                if w.winfo_class() == "Label":
                    out.append(str(w.cget("text")))
            except Exception:
                pass
            for ch in w.winfo_children():
                out.extend(_collect_texts(ch))
            return out

        target = date(2025, 2, 21)
        app, _ = self._create_app({"language": "vi", "style": "aqua", "theme": "dark"})
        ev = CalendarEvent(
            title="Ngày kỷ niệm test",
            start=datetime(2025, 2, 21, 9, 0),
            end=datetime(2025, 2, 21, 10, 0),
            is_all_day=False,
            is_done=False,
            is_ongoing=False,
            calendar_name="Ngày lễ VN",
            description="Ghi chú thật của người dùng.\nĐể ẩn các ngày lễ kỷ niệm, hãy chuyển đến phần Cài đặt Lịch Google > Ngày lễ ở Việt Nam.",
        )
        app._last_cal = CalendarSummary(
            events_today=[],
            upcoming_events=[],
            done_count=0,
            has_urls=True,
            events_by_date={target: [ev]},
        )
        app._open_day_detail_popup(target)
        dw = app._detail_win
        self.assertIsNotNone(dw)
        # 8 resize handles attached
        self.assertEqual(len(getattr(dw, "_resize_handles", {})), 8)
        all_txt = "\n".join(_collect_texts(dw))
        for expected in (
            "Tháng Giêng (Đ)",
            "Mậu Dần",
            "Tân Dậu",
            "Mậu Tý",
            "Thạch Lựu Mộc",
            "Nguy",
            "Lập xuân",
            "Vũ thủy",
            "Ghi chú thật của người dùng.",
        ):
            self.assertIn(expected, all_txt, f"Missing '{expected}' in Day Detail popup")
        self.assertNotIn("Cài đặt Lịch Google", all_txt)

        # Verify open_dot_color_picker receives active style preview_bgs
        l_th = resolve_theme("light", now=app._active_now(), style="aqua")
        d_th = resolve_theme("dark", now=app._active_now(), style="aqua")
        a_th = resolve_theme("dark", now=app._active_now(), style="aqua")
        with mock.patch.object(W, "open_dot_color_picker", wraps=W.open_dot_color_picker) as spy_cp:
            dw._open_dot_colors_fn("__lunar__")
            spy_cp.assert_called_once()
            self.assertEqual(spy_cp.call_args.kwargs.get("preview_bgs"), (l_th.paper, d_th.paper, a_th.today_bg))
        app._close_detail_popup()

    def test_all_popups_attach_resize_and_cleanup_leaks(self) -> None:
        from PIL import Image
        import tempfile

        app, _ = self._create_app({"language": "vi", "style": "aqua", "theme": "dark"})

        # 1. _build_menu destroys previous Menu (0 widget leak across 10x calls)
        w0 = len(app.root.winfo_children())
        old_menus = []
        for _ in range(10):
            app._build_menu()
            old_menus.append(app.menu)
        self.assertEqual(len(app.root.winfo_children()), w0)
        for m in old_menus[:-1]:
            self.assertFalse(m.winfo_exists())
        self.assertTrue(old_menus[-1].winfo_exists())

        # 2. _apply_image reuses self._photo via paste() when mode/size match
        im1 = Image.new("RGBA", (120, 60), (20, 40, 60, 255))
        im2 = Image.new("RGBA", (120, 60), (80, 100, 120, 255))
        app._is_visible = True
        app._apply_image(im1)
        p1 = app._photo
        self.assertIsNotNone(p1)
        app._apply_image(im2)
        self.assertIs(app._photo, p1)

        # 3. Resize handles attached to Weather, AQI (i), System, Reminders popups
        wx = _make_two_week_weather(date(2026, 12, 25))
        app._last_weather = wx
        app._open_weather_detail_popup(wx.weekly[4], initial_metric="temp")
        wx_win = app._detail_win
        self.assertEqual(len(getattr(wx_win, "_resize_handles", {})), 8)
        self.assertIsNotNone(wx_win._weather_state.get("tick_after_id"))
        app._close_detail_popup()
        self.assertFalse(wx_win.winfo_exists())

        aqi_w = app._open_aqi_detail_popup(
            None,
            wx,
            {"severity": "good", "banner_title": "Good", "culprits_line": "", "top_contributors": [], "pollutants": []},
            {"caption_line": ""},
            wx.weekly[4],
            "vi",
            us_aqi=35,
        )
        self.assertEqual(len(getattr(aqi_w, "_resize_handles", {})), 8)
        app._close_aqi_detail_popup()

        app._open_system_detail_popup("ram", expand_chart=False)
        sys_w = app._detail_win
        self.assertEqual(len(getattr(sys_w, "_resize_handles", {})), 8)
        app._close_detail_popup()

        app._open_reminders_manager()
        rem_w = app._reminders_win
        self.assertEqual(len(getattr(rem_w, "_resize_handles", {})), 8)
        rem_w.destroy()

        # 4. bg_frame_state["src_img"] capped <= 1280 and closed/cleared on picker destroy
        with tempfile.TemporaryDirectory() as td:
            big_p = os.path.join(td, "big_test.png")
            Image.new("RGB", (2000, 1200), (10, 90, 140)).save(big_p)
            app.cfg["bg_mode"] = "custom"
            app.cfg["bg_image"] = big_p
            app._open_image_picker_dialog(kind="bg")
            # Grab the latest Toplevel picker
            picker = [ch for ch in app.root.winfo_children() if ch.winfo_class() == "Toplevel"][-1]
            st_bg = picker._bg_frame_state
            self.assertIsNotNone(st_bg["src_img"])
            self.assertLessEqual(max(st_bg["src_img"].size), 1280)
            picker.destroy()
            app.root.update_idletasks()
            self.assertIsNone(st_bg["src_img"])

        # 5. _ICON_PHOTO_CACHE uses WeakKeyDictionary, _after(0) leaves 0 stale IDs, & quit calls sys_monitor.close()
        self.assertIsInstance(W._ICON_PHOTO_CACHE, __import__("weakref").WeakKeyDictionary)
        fired = [0]
        for _ in range(5):
            app._after(0, lambda: fired.__setitem__(0, fired[0] + 1))
        app.root.update()
        self.assertEqual(fired[0], 5)
        # No 0ms timer IDs left stale inside _after_ids
        live_afters = set(app.root.tk.call("after", "info"))
        self.assertTrue(app._after_ids.issubset(live_afters))
        with mock.patch.object(app.sys_monitor, "close") as spy_close:
            app.quit()
            spy_close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
