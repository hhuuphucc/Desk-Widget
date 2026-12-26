"""Stage 1 Weather & Air Quality upgrade tests (weather_client.py)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone as dt_timezone
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import weather_client as wc


def _make_forecast_payload(
    target_date: str,
    *,
    tz_name: str = "Asia/Ho_Chi_Minh",
    cur_code: int = 1,
    cur_is_day: int | None = 0,
    hourly_codes: list[int] | None = None,
    hourly_is_day: list[int | None] | None = None,
    include_sun: bool = True,
    sunrise_val: str | None = "06:15",
    sunset_val: str | None = "17:32",
    cur_uv: float = 0.0,
    cur_vis: float | None = 10000.0,
    cur_press: float | None = 1015.0,
    cur_dew: float | None = 0.0,
) -> dict:
    h_times = [f"{target_date}T{h:02d}:00" for h in range(24)]
    codes = hourly_codes if hourly_codes is not None else [cur_code] * 24
    is_days = hourly_is_day if hourly_is_day is not None else ([0 if (h < 6 or h >= 18) else 1 for h in range(24)])
    cur: dict = {
        "time": f"{target_date}T21:00",
        "temperature_2m": 20.4,
        "apparent_temperature": 19.6,
        "weather_code": cur_code,
        "relative_humidity_2m": 70,
        "wind_speed_10m": 8.0,
        "wind_gusts_10m": 14.0,
        "wind_direction_10m": 90,
        "precipitation": 0.0,
        "uv_index": cur_uv,
    }
    if cur_is_day is not None:
        cur["is_day"] = cur_is_day
    if cur_vis is not None:
        cur["visibility"] = cur_vis
    if cur_press is not None:
        cur["pressure_msl"] = cur_press
    if cur_dew is not None:
        cur["dew_point_2m"] = cur_dew

    daily: dict = {
        "time": [target_date],
        "temperature_2m_max": [25.0],
        "temperature_2m_min": [16.0],
        "weather_code": [1],
        "precipitation_probability_max": [0],
        "precipitation_sum": [0.0],
        "wind_speed_10m_max": [12.0],
        "uv_index_max": [5.0],
    }
    if include_sun:
        daily["sunrise"] = [f"{target_date}T{sunrise_val}" if sunrise_val else None]
        daily["sunset"] = [f"{target_date}T{sunset_val}" if sunset_val else None]

    return {
        "timezone": tz_name,
        "current": cur,
        "hourly": {
            "time": h_times,
            "temperature_2m": [20.0] * 24,
            "apparent_temperature": [19.5] * 24,
            "weather_code": codes,
            "is_day": is_days,
            "precipitation_probability": [0] * 24,
            "precipitation": [0.0] * 24,
            "wind_speed_10m": [6.0] * 24,
            "wind_gusts_10m": [10.0] * 24,
            "wind_direction_10m": [45] * 24,
            "relative_humidity_2m": [70] * 24,
            "uv_index": [0.0] * 24,
            "dew_point_2m": [12.0] * 24,
            "visibility": [10000.0] * 24,
            "pressure_msl": [1013.0] * 24,
        },
        "daily": daily,
    }


def _make_cams_payload(target_date: str, *, cur_aqi: int | None = 88, cur_pm25: float | None = 29.4) -> dict:
    h_times = [f"{target_date}T{h:02d}:00" for h in range(24)]
    return {
        "latitude": 21.0,
        "longitude": 105.9,
        "current": {
            "time": f"{target_date}T21:00",
            "us_aqi": cur_aqi,
            "european_aqi": 40,
            "pm2_5": cur_pm25,
            "pm10": 41.2,
            "nitrogen_dioxide": 18.0,
            "ozone": 52.0,
            "sulphur_dioxide": 12.0,
            "carbon_monoxide": 500.0,
            "us_aqi_pm2_5": cur_aqi,
            "us_aqi_pm10": 38,
            "us_aqi_nitrogen_dioxide": 9,
            "us_aqi_ozone": 12,
            "us_aqi_sulphur_dioxide": 6,
            "us_aqi_carbon_monoxide": 4,
        },
        "hourly": {
            "time": h_times,
            "us_aqi": [80 + (h % 10) for h in range(24)],
            "european_aqi": [35 + (h % 5) for h in range(24)],
            "pm2_5": [25.0 + (h % 6) for h in range(24)],
            "pm10": [35.0 + (h % 6) for h in range(24)],
            "nitrogen_dioxide": [15.0] * 24,
            "ozone": [45.0] * 24,
            "sulphur_dioxide": [10.0] * 24,
            "carbon_monoxide": [480.0] * 24,
            "us_aqi_pm2_5": [80 + (h % 10) for h in range(24)],
            "us_aqi_pm10": [32] * 24,
            "us_aqi_nitrogen_dioxide": [8] * 24,
            "us_aqi_ozone": [10] * 24,
            "us_aqi_sulphur_dioxide": [5] * 24,
            "us_aqi_carbon_monoxide": [4] * 24,
        },
    }


def _make_waqi_payload(
    *,
    aqi: int | str | None = 142,
    obs_dt: datetime | None = None,
    station_name: str = "Hanoi Public Station",
    geo: list[float] | None = None,
    status: str = "ok",
    extra: dict | None = None,
) -> dict:
    if status != "ok":
        return {"status": status, "data": "Invalid key"}
    ts = obs_dt if obs_dt is not None else datetime.now(dt_timezone.utc) - timedelta(minutes=30)
    data: dict = {
        "aqi": aqi,
        "idx": 12345,
        "city": {
            "name": station_name,
            "geo": geo if geo is not None else [21.0333, 105.8500],
        },
        "attributions": [
            {"name": "Vietnam Environment Administration"},
            {"name": "AQICN"},
        ],
        "time": {
            "iso": ts.isoformat(),
            "s": ts.strftime("%Y-%m-%d %H:%M:%S"),
            "tz": "+00:00",
            "v": int(ts.timestamp()),
        },
        "iaqi": {
            "pm25": {"v": 999},  # Must NEVER overwrite CAMS µg/m³!
            "pm10": {"v": 888},
        },
    }
    if extra:
        data.update(extra)
    return {"status": "ok", "data": data}


class TestDayNightAndSunriseSunset(unittest.TestCase):
    def test_night_icons_and_descriptions_vi_en(self) -> None:
        self.assertEqual(wc._map_wmo(0, "vi", is_day=False)[1], "moon")
        self.assertEqual(wc._map_wmo(1, "vi", is_day=False)[1], "moon")
        self.assertEqual(wc._map_wmo(2, "vi", is_day=False)[1], "partly_night")
        self.assertEqual(wc._map_wmo(3, "vi", is_day=False)[1], "cloud")
        self.assertEqual(wc._map_wmo(61, "vi", is_day=False)[1], "rain")
        self.assertEqual(wc._map_wmo(95, "vi", is_day=False)[1], "storm")

        # Never say "Nắng nhẹ" at night!
        desc_vi = wc.weather_desc_for_lang(1, "Nắng nhẹ", "vi", is_day=False)
        self.assertNotIn("Nắng", desc_vi)
        self.assertEqual(wc.weather_desc_for_lang(-1, "Nắng nhẹ", "vi", is_day=False), "Ít mây")
        self.assertEqual(wc.weather_desc_for_lang(1, "Nắng nhẹ", "en", is_day=False), "Mostly clear")
        self.assertEqual(wc.weather_desc_for_lang(2, "Ít mây", "en", is_day=False), "Partly cloudy")

        # Daytime unchanged
        self.assertEqual(wc._map_wmo(0, "vi", is_day=True)[1], "sun")
        self.assertEqual(wc._map_wmo(1, "vi", is_day=True)[0], "Nắng nhẹ")
        self.assertEqual(wc._map_wmo(2, "vi", is_day=True)[1], "partly")

    def test_get_weather_requests_is_day_and_sunrise_sunset_and_daily_stays_day(self) -> None:
        today_s = date.today().isoformat()
        captured_params: dict = {}

        def _mock_get(url, params=None, timeout=None, **kwargs):
            m = MagicMock()
            m.status_code = 200
            if "api.open-meteo.com/v1/forecast" in url:
                captured_params.update(params or {})
                m.json.return_value = _make_forecast_payload(
                    today_s,
                    cur_code=1,
                    cur_is_day=0,
                    hourly_codes=[0, 1, 2, 3, 61, 95] + [1] * 18,
                    hourly_is_day=[0, 0, 0, 0, 0, 0] + [1] * 18,
                    sunrise_val="06:15",
                    sunset_val="17:32",
                )
            else:
                m.json.return_value = _make_cams_payload(today_s)
            return m

        with patch("weather_client.requests.get", side_effect=_mock_get):
            wd = wc.WeatherClient().get_weather("Hà Nội", 21.0285, 105.8542, force=True, use_waqi=False)

        self.assertIn("is_day", captured_params["current"])
        self.assertIn("is_day", captured_params["hourly"])
        self.assertIn("sunrise", captured_params["daily"])
        self.assertIn("sunset", captured_params["daily"])

        self.assertFalse(wd.current_is_day)
        self.assertEqual(wd.current_icon, "moon")
        self.assertNotIn("Nắng", wd.current_desc)
        self.assertEqual(wd.location_lat, 21.0285)
        self.assertEqual(wd.location_lon, 105.8542)

        fc = wd.weekly[0]
        # Daily overview keeps daytime icon even when current hour is night!
        self.assertEqual(fc.icon, "sun")
        self.assertEqual(fc.sunrise, "06:15")
        self.assertEqual(fc.sunset, "17:32")
        self.assertIsNotNone(fc.sunrise_dt)
        self.assertIsNotNone(fc.sunset_dt)
        self.assertEqual(fc.hourly_24h[0].icon, "moon")
        self.assertFalse(fc.hourly_24h[0].is_day)
        self.assertEqual(fc.hourly_24h[1].icon, "moon")
        self.assertEqual(fc.hourly_24h[2].icon, "partly_night")
        self.assertEqual(fc.hourly_24h[3].icon, "cloud")
        self.assertEqual(fc.hourly_24h[4].icon, "rain")
        self.assertEqual(fc.hourly_24h[5].icon, "storm")
        self.assertTrue(fc.hourly_24h[12].is_day)
        self.assertEqual(fc.hourly_24h[12].icon, "sun")

        self.assertEqual(wc.format_sunrise_sunset(fc, 21.0285, 105.8542, "Asia/Ho_Chi_Minh", "vi"), "Mọc 06:15 · Lặn 17:32")
        self.assertEqual(wc.format_sunrise_sunset(fc, 21.0285, 105.8542, "Asia/Ho_Chi_Minh", "en"), "Rise 06:15 · Set 17:32")

    def test_distinguish_valid_zero_from_none(self) -> None:
        self.assertEqual(wc._opt_int(0), 0)
        self.assertIsNone(wc._opt_int(None))
        self.assertIsNone(wc._opt_int(False))
        self.assertEqual(wc._opt_float(0.0), 0.0)
        self.assertIsNone(wc._opt_float(None))
        self.assertIsNone(wc._opt_float(float("nan")))
        self.assertFalse(wc._parse_is_day(0, fallback=True))
        self.assertTrue(wc._parse_is_day(1, fallback=False))
        self.assertTrue(wc._parse_is_day(None, fallback=True))
        self.assertFalse(wc._parse_is_day(None, fallback=False))

        today_s = date.today().isoformat()

        def _mock_get(url, **kwargs):
            m = MagicMock()
            m.status_code = 200
            if "forecast" in url:
                m.json.return_value = _make_forecast_payload(
                    today_s, cur_is_day=0, cur_uv=0.0, cur_vis=0.0, cur_dew=0.0, cur_press=None
                )
            else:
                m.json.return_value = _make_cams_payload(today_s, cur_aqi=0, cur_pm25=0.0)
            return m

        with patch("weather_client.requests.get", side_effect=_mock_get):
            wd = wc.WeatherClient().get_weather("Hà Nội", 21.0285, 105.8542, force=True, use_waqi=False)

        self.assertEqual(wd.current_us_aqi, 0)
        self.assertEqual(wd.current_pm2_5, 0.0)
        self.assertEqual(wd.current_visibility_km, 0.0)
        self.assertEqual(wd.current_dew_point, 0.0)
        self.assertIsNone(wd.current_pressure_hpa)
        self.assertEqual(wd.aqi_source, "cams")

    def test_sunrise_sunset_fallback_cache_and_polar(self) -> None:
        fc = wc.DayForecast(date(2026, 3, 21), "T7", 15, 22, 0, "sun", "Quang đãng")
        call_count = 0

        def _fake_sun_times(d, lat, lon, tzinfo):
            nonlocal call_count
            call_count += 1
            return (
                datetime(d.year, d.month, d.day, 6, 3, tzinfo=tzinfo),
                datetime(d.year, d.month, d.day, 18, 9, tzinfo=tzinfo),
            )

        wc._SUN_TIMES_CACHE.clear()
        with patch("renderer.sun_times", side_effect=_fake_sun_times):
            s1 = wc.format_sunrise_sunset(fc, 21.0285, 105.8542, "Asia/Ho_Chi_Minh", "vi")
            s2 = wc.format_sunrise_sunset(fc, 21.0285, 105.8542, "Asia/Ho_Chi_Minh", "en")
        self.assertEqual(s1, "Mọc 06:03 · Lặn 18:09")
        self.assertEqual(s2, "Rise 06:03 · Set 18:09")
        self.assertEqual(call_count, 1)  # Cached on DayForecast + module cache

        # Polar case: sun never sets/rises (None, None) must also cache and render gracefully
        fc_polar = wc.DayForecast(date(2026, 6, 21), "CN", 5, 12, 10, "partly", "Ít mây")
        polar_calls = 0

        def _fake_polar(d, lat, lon, tzinfo):
            nonlocal polar_calls
            polar_calls += 1
            return (None, None)

        with patch("renderer.sun_times", side_effect=_fake_polar):
            p1 = wc.format_sunrise_sunset(fc_polar, 69.6492, 18.9553, "Europe/Oslo", "vi")
            p2 = wc.format_sunrise_sunset(fc_polar, 69.6492, 18.9553, "Europe/Oslo", "en")
        self.assertEqual(p1, "Mọc — · Lặn —")
        self.assertEqual(p2, "Rise — · Set —")
        self.assertEqual(polar_calls, 1)


class TestParallelFetchAndStaleGuard(unittest.TestCase):
    def test_parallel_request_count_and_slow_source_does_not_drop_valid_data(self) -> None:
        today_s = date.today().isoformat()
        calls: list[str] = []
        lock = threading.Lock()
        timeouts_seen: list = []

        def _mock_get(url, timeout=None, **kwargs):
            with lock:
                calls.append(url)
                timeouts_seen.append(timeout)
            m = MagicMock()
            m.status_code = 200
            if "forecast" in url:
                m.json.return_value = _make_forecast_payload(today_s)
                return m
            if "air-quality" in url:
                # Slow source exceeding overall deadline
                time.sleep(1.2)
                m.json.return_value = _make_cams_payload(today_s)
                return m
            m.json.return_value = _make_waqi_payload(aqi=120)
            return m

        t0 = time.monotonic()
        with patch("weather_client.requests.get", side_effect=_mock_get):
            wd = wc.WeatherClient().get_weather(
                "Hà Nội", 21.0285, 105.8542, force=True, use_waqi=False, overall_timeout=0.35
            )
        elapsed = time.monotonic() - t0

        self.assertEqual(len(calls), 2)  # Exactly 2 default requests (Forecast + AQ)
        self.assertLess(elapsed, 0.9)  # Overall deadline stopped waiting for hung AQ
        self.assertTrue(all(isinstance(t, tuple) and len(t) == 2 for t in timeouts_seen))  # (connect, read)
        self.assertIsNone(wd.error)
        self.assertEqual(wd.current_temp, 20)
        self.assertIsNone(wd.current_us_aqi)
        self.assertEqual(wd.aqi_source, "none")

    def test_stale_result_rejected_via_generation_and_callback(self) -> None:
        today_s = date.today().isoformat()
        client = wc.WeatherClient()
        gen_old = client.next_request_gen()

        def _mock_get(url, **kwargs):
            # Simulate user changing location/token while fetch is in flight
            client.next_request_gen()
            m = MagicMock()
            m.status_code = 200
            m.json.return_value = _make_forecast_payload(today_s) if "forecast" in url else _make_cams_payload(today_s)
            return m

        with patch("weather_client.requests.get", side_effect=_mock_get):
            wd_stale = client.get_weather("Cũ", 21.0285, 105.8542, force=True, use_waqi=False, request_gen=gen_old)

        self.assertEqual(wd_stale.error, "stale")
        self.assertIsNone(client._cache)

        # Callback-based stale guard
        wd_cb = client.get_weather("Cũ", 21.0285, 105.8542, force=True, use_waqi=False, is_stale_fn=lambda: True)
        self.assertEqual(wd_cb.error, "stale")


class TestWAQISecretStorageAndSeparation(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._secret_file = os.path.join(self._tmp.name, ".waqi_secret.bin")
        self._orig_secret_path = wc._waqi_secret_path
        wc._waqi_secret_path = lambda: self._secret_file
        wc.clear_waqi_token()

    def tearDown(self) -> None:
        wc.clear_waqi_token()
        wc._waqi_secret_path = self._orig_secret_path
        self._tmp.cleanup()

    def test_dpapi_and_clear_on_windows_or_session_fallback(self) -> None:
        kind = wc.save_waqi_token("demo_fake_token_12345")
        if sys.platform == "win32":
            self.assertEqual(kind, "dpapi")
            self.assertTrue(os.path.isfile(self._secret_file))
            # Encrypted blob must NOT contain plaintext token!
            with open(self._secret_file, "rb") as f:
                blob = f.read()
            self.assertNotIn(b"demo_fake_token_12345", blob)
        else:
            self.assertEqual(kind, "session")

        tok, load_kind = wc.load_waqi_token()
        self.assertEqual(tok, "demo_fake_token_12345")
        self.assertEqual(load_kind, kind)

        wc.clear_waqi_token()
        self.assertEqual(wc.load_waqi_token(), ("", "none"))
        self.assertFalse(os.path.exists(self._secret_file))

    def test_session_fallback_when_dpapi_unavailable(self) -> None:
        with patch.object(wc, "_dpapi_protect", side_effect=OSError("dpapi disabled")):
            kind = wc.save_waqi_token("session_only_tok")
        self.assertEqual(kind, "session")
        self.assertEqual(wc.load_waqi_token(), ("session_only_tok", "session"))
        wc.clear_waqi_token()
        self.assertEqual(wc.load_waqi_token(), ("", "none"))

    def test_waqi_https_only_and_no_secret_leak_on_exception(self) -> None:
        secret = "ULTRA_SECRET_WAQI_TOKEN_999"
        seen_urls: list[str] = []

        def _fail_get(url, params=None, **kwargs):
            seen_urls.append(url)
            raise wc.requests.exceptions.ConnectionError(f"Failed: {url}?token={secret}")

        with patch("weather_client.requests.get", side_effect=_fail_get):
            res = wc._fetch_waqi_station(21.0285, 105.8542, secret)

        self.assertTrue(seen_urls[0].startswith("https://api.waqi.info/"))
        self.assertFalse(res["ok"])
        self.assertEqual(res["status"], "network_error")
        self.assertNotIn(secret, str(res))
        self.assertNotIn("token=", str(res))

    def test_waqi_staleness_boundary_and_validation(self) -> None:
        now = datetime(2026, 12, 25, 12, 0, tzinfo=dt_timezone.utc)
        # Exactly 3.0 hours old -> VALID
        ok_res = wc._parse_waqi_response(
            _make_waqi_payload(aqi=150, obs_dt=now - timedelta(hours=3)),
            21.0285,
            105.8542,
            reference_now=now,
        )
        self.assertTrue(ok_res["ok"])
        self.assertEqual(ok_res["aqi"], 150)

        # 3.0 hours + 1 second old -> STALE
        stale_res = wc._parse_waqi_response(
            _make_waqi_payload(aqi=150, obs_dt=now - timedelta(hours=3, seconds=1)),
            21.0285,
            105.8542,
            reference_now=now,
        )
        self.assertFalse(stale_res["ok"])
        self.assertTrue(stale_res["stale"])
        self.assertEqual(stale_res["status"], "stale")

        # Incompatible scale rejected
        scale_res = wc._parse_waqi_response(
            _make_waqi_payload(aqi=4, obs_dt=now, extra={"scale": "daqi"}),
            21.0285,
            105.8542,
            reference_now=now,
        )
        self.assertFalse(scale_res["ok"])
        self.assertEqual(scale_res["status"], "incompatible_scale")

        # Invalid AQI values rejected (never turned into 0)
        for bad_aqi in ("-", "", None, -5, 1500, False):
            bad_res = wc._parse_waqi_response(
                _make_waqi_payload(aqi=bad_aqi, obs_dt=now),
                21.0285,
                105.8542,
                reference_now=now,
            )
            self.assertFalse(bad_res["ok"])

        # Valid AQI 0 accepted
        zero_res = wc._parse_waqi_response(
            _make_waqi_payload(aqi=0, obs_dt=now),
            21.0285,
            105.8542,
            reference_now=now,
        )
        self.assertTrue(zero_res["ok"])
        self.assertEqual(zero_res["aqi"], 0)

    def test_waqi_never_mixes_with_cams_pollutants_and_clears_immediately(self) -> None:
        today_s = date.today().isoformat()
        fake_tok = "fake_waqi_tok_abc"
        wc.save_waqi_token(fake_tok)
        waqi_calls = 0

        def _mock_get(url, **kwargs):
            nonlocal waqi_calls
            m = MagicMock()
            m.status_code = 200
            if "forecast" in url:
                m.json.return_value = _make_forecast_payload(today_s)
            elif "air-quality" in url:
                m.json.return_value = _make_cams_payload(today_s, cur_aqi=88, cur_pm25=29.4)
            elif "api.waqi.info" in url:
                waqi_calls += 1
                m.json.return_value = _make_waqi_payload(aqi=162, station_name="Demo Station", geo=[21.0333, 105.8500])
            return m

        client = wc.WeatherClient()
        with patch("weather_client.requests.get", side_effect=_mock_get):
            wd_waqi = client.get_weather("Hà Nội", 21.0285, 105.8542)

        self.assertEqual(waqi_calls, 1)
        self.assertEqual(wd_waqi.aqi_source, "waqi")
        self.assertEqual(wd_waqi.current_us_aqi, 162)
        self.assertEqual(wd_waqi.aqi_station_name, "Demo Station")
        self.assertIsNotNone(wd_waqi.aqi_station_distance_km)
        self.assertIn("Vietnam Environment Administration", wd_waqi.aqi_attributions)
        # CAMS µg/m³ pollutant concentrations and hourly series MUST remain untouched!
        self.assertEqual(wd_waqi.current_pm2_5, 29.4)
        self.assertEqual(wd_waqi.current_us_aqi_pm2_5, 88)
        self.assertTrue(wd_waqi.weekly[0].has_aqi)
        self.assertEqual(wd_waqi.weekly[0].hourly_24h[0].us_aqi, 80)

        # Clearing token immediately stops using WAQI even within cache window!
        wc.clear_waqi_token()
        with patch("weather_client.requests.get", side_effect=_mock_get):
            wd_cams = client.get_weather("Hà Nội", 21.0285, 105.8542)

        self.assertEqual(waqi_calls, 1)  # No additional WAQI call
        self.assertEqual(wd_cams.aqi_source, "cams")
        self.assertEqual(wd_cams.current_us_aqi, 88)
        self.assertEqual(wd_cams.aqi_station_name, "")

    def test_waqi_fallback_to_cams_when_stale_or_invalid_token(self) -> None:
        today_s = date.today().isoformat()
        stale_dt = datetime.now(dt_timezone.utc) - timedelta(hours=5)

        def _mock_stale(url, **kwargs):
            m = MagicMock()
            m.status_code = 200
            if "forecast" in url:
                m.json.return_value = _make_forecast_payload(today_s)
            elif "air-quality" in url:
                m.json.return_value = _make_cams_payload(today_s, cur_aqi=77)
            else:
                m.json.return_value = _make_waqi_payload(aqi=210, obs_dt=stale_dt)
            return m

        with patch("weather_client.requests.get", side_effect=_mock_stale):
            wd = wc.WeatherClient().get_weather("Hà Nội", 21.0285, 105.8542, force=True, waqi_token="tok_stale")

        self.assertEqual(wd.aqi_source, "cams")
        self.assertEqual(wd.current_us_aqi, 77)
        self.assertTrue(wd.aqi_stale)
        self.assertEqual(wd.waqi_status, "stale")


class TestFactualAttributionAndBadgePriority(unittest.TestCase):
    def test_aqi_accuracy_info_has_zero_fabricated_percent_or_nearest_claim(self) -> None:
        for lang in ("vi", "en"):
            cams_info = wc.aqi_accuracy_info("cams_global", 5.7, day_offset=0, lang=lang)
            self.assertNotIn("%", cams_info["caption_line"])
            self.assertNotIn("%", cams_info["pct_range"])
            self.assertNotIn("nearest", cams_info["caption_line"].lower())
            self.assertNotIn("gần nhất", cams_info["caption_line"].lower())
            self.assertIn("Open-Meteo", cams_info["caption_line"])
            self.assertIn("CAMS", cams_info["caption_line"])

            waqi_info = wc.aqi_accuracy_info(
                "cams_global",
                None,
                lang=lang,
                source="waqi",
                station_name="Public Station A",
                station_time="2026-12-25 11:00",
                station_distance_km=2.4,
                attributions=["Agency X"],
            )
            self.assertNotIn("%", waqi_info["caption_line"])
            self.assertNotIn("nearest", waqi_info["caption_line"].lower())
            self.assertNotIn("gần nhất", waqi_info["caption_line"].lower())
            self.assertIn("WAQI", waqi_info["caption_line"])
            self.assertIn("Agency X", waqi_info["caption_line"])
            self.assertIn("Public Station A", waqi_info["caption_line"])
            self.assertIn("2.4 km", waqi_info["caption_line"])

            none_info = wc.aqi_accuracy_info("cams_global", None, lang=lang, source="none")
            self.assertNotIn("%", none_info["caption_line"])

    def test_badge_priority_thresholds_examples_and_ties(self) -> None:
        def _wd(aqi: int | None, uv: float) -> wc.WeatherData:
            return wc.WeatherData(
                "Hà Nội", 28, "Quang đãng", "sun", 22, 32, 0, [], datetime.now(),
                current_us_aqi=aqi, current_uv=uv,
            )

        # Below thresholds -> None
        self.assertIsNone(wc.select_weather_alert_badge(_wd(100, 5.9)))
        self.assertIsNone(wc.select_weather_alert_badge(_wd(None, 0.0)))
        self.assertIsNone(wc.select_weather_alert_badge(_wd(0, 0.0)))

        # Required spec examples
        ex1 = wc.select_weather_alert_badge(_wd(135, 8.2))
        self.assertIsNotNone(ex1)
        self.assertEqual(ex1["kind"], "uv")
        self.assertEqual(ex1["score"], 2)
        self.assertEqual(ex1["label"], "UV 8.2")

        ex2 = wc.select_weather_alert_badge(_wd(165, 8.2))
        self.assertIsNotNone(ex2)
        self.assertEqual(ex2["kind"], "aqi")
        self.assertEqual(ex2["score"], 2)
        self.assertEqual(ex2["label"], "AQI 165")

        # Tie at score 1 -> AQI wins
        tie1 = wc.select_weather_alert_badge(_wd(101, 6.0))
        self.assertEqual(tie1["kind"], "aqi")
        self.assertEqual(tie1["score"], 1)

        # Tie at score 3 -> AQI wins
        tie3 = wc.select_weather_alert_badge(_wd(250, 11.5))
        self.assertEqual(tie3["kind"], "aqi")
        self.assertEqual(tie3["score"], 3)

        # Only UV above threshold
        uv_only = wc.select_weather_alert_badge(_wd(None, 6.0))
        self.assertEqual(uv_only["kind"], "uv")
        self.assertEqual(uv_only["label"], "UV 6")

        # Highest AQI tier (score 4) beats UV extreme (score 3)
        haz = wc.select_weather_alert_badge(_wd(301, 12.0))
        self.assertEqual(haz["kind"], "aqi")
        self.assertEqual(haz["score"], 4)


class TestTwoWeekForecastAndNextHour0(unittest.TestCase):
    @staticmethod
    def _make_multiday_forecast(days: list[date], *, tz_name: str = "Asia/Ho_Chi_Minh") -> dict:
        h_times: list[str] = []
        h_temps: list[float] = []
        h_feels: list[float] = []
        h_codes: list[int] = []
        h_is_days: list[int] = []
        h_zeros: list[int] = []
        h_zeros_f: list[float] = []
        h_vis: list[float] = []
        h_press: list[float] = []
        d_times: list[str] = []
        d_maxs: list[float] = []
        d_mins: list[float] = []
        d_codes: list[int] = []
        d_sr: list[str] = []
        d_ss: list[str] = []

        for idx, d in enumerate(days):
            ds = d.isoformat()
            d_times.append(ds)
            d_maxs.append(25.0 + idx)
            d_mins.append(16.0 + idx)
            d_codes.append(1)
            d_sr.append(f"{ds}T06:15")
            d_ss.append(f"{ds}T17:32")
            for h in range(24):
                h_times.append(f"{ds}T{h:02d}:00")
                # Encode day index + hour into temperature so next_hour_0 linkage is unambiguous.
                t = float(idx * 10 + h * 0.1)
                h_temps.append(round(t, 1))
                h_feels.append(round(t - 0.5, 1))
                h_codes.append(1)
                h_is_days.append(0 if (h < 6 or h >= 18) else 1)
                h_zeros.append(0)
                h_zeros_f.append(0.0)
                h_vis.append(10000.0)
                h_press.append(1013.0)

        cur_day = days[0].isoformat()
        return {
            "timezone": tz_name,
            "current": {
                "time": f"{cur_day}T12:00",
                "temperature_2m": 22.0,
                "apparent_temperature": 21.5,
                "weather_code": 1,
                "is_day": 1,
                "relative_humidity_2m": 70,
                "wind_speed_10m": 8.0,
                "wind_gusts_10m": 12.0,
                "wind_direction_10m": 90,
                "precipitation": 0.0,
                "uv_index": 3.0,
                "dew_point_2m": 16.0,
                "visibility": 10000.0,
                "pressure_msl": 1013.0,
            },
            "hourly": {
                "time": h_times,
                "temperature_2m": h_temps,
                "apparent_temperature": h_feels,
                "weather_code": h_codes,
                "is_day": h_is_days,
                "precipitation_probability": h_zeros,
                "precipitation": h_zeros_f,
                "wind_speed_10m": [6.0] * len(h_times),
                "wind_gusts_10m": [10.0] * len(h_times),
                "wind_direction_10m": [45] * len(h_times),
                "relative_humidity_2m": [70] * len(h_times),
                "uv_index": h_zeros_f,
                "dew_point_2m": [12.0] * len(h_times),
                "visibility": h_vis,
                "pressure_msl": h_press,
            },
            "daily": {
                "time": d_times,
                "temperature_2m_max": d_maxs,
                "temperature_2m_min": d_mins,
                "weather_code": d_codes,
                "precipitation_probability_max": [0] * len(days),
                "precipitation_sum": [0.0] * len(days),
                "wind_speed_10m_max": [12.0] * len(days),
                "uv_index_max": [5.0] * len(days),
                "sunrise": d_sr,
                "sunset": d_ss,
            },
        }

    @staticmethod
    def _make_multiday_cams(days: list[date]) -> dict:
        h_times: list[str] = []
        for d in days:
            ds = d.isoformat()
            for h in range(24):
                h_times.append(f"{ds}T{h:02d}:00")
        n = len(h_times)
        return {
            "latitude": 21.0,
            "longitude": 105.9,
            "current": {
                "time": h_times[0] if h_times else "",
                "us_aqi": 72,
                "european_aqi": 30,
                "pm2_5": 20.0,
                "pm10": 32.0,
                "nitrogen_dioxide": 14.0,
                "ozone": 44.0,
                "sulphur_dioxide": 8.0,
                "carbon_monoxide": 420.0,
                "us_aqi_pm2_5": 72,
                "us_aqi_pm10": 30,
                "us_aqi_nitrogen_dioxide": 7,
                "us_aqi_ozone": 10,
                "us_aqi_sulphur_dioxide": 4,
                "us_aqi_carbon_monoxide": 3,
            },
            "hourly": {
                "time": h_times,
                "us_aqi": [65 + (i % 15) for i in range(n)],
                "european_aqi": [30] * n,
                "pm2_5": [18.0] * n,
                "pm10": [28.0] * n,
                "nitrogen_dioxide": [12.0] * n,
                "ozone": [40.0] * n,
                "sulphur_dioxide": [7.0] * n,
                "carbon_monoxide": [400.0] * n,
                "us_aqi_pm2_5": [65 + (i % 15) for i in range(n)],
                "us_aqi_pm10": [28] * n,
                "us_aqi_nitrogen_dioxide": [6] * n,
                "us_aqi_ozone": [9] * n,
                "us_aqi_sulphur_dioxide": [4] * n,
                "us_aqi_carbon_monoxide": [3] * n,
            },
        }

    def test_forecast_days_16_week_split_next_hour_0_and_missing_aq(self) -> None:
        from dateutil import tz as dateutil_tz

        zone = dateutil_tz.gettz("Asia/Ho_Chi_Minh")
        today_d = datetime.now(zone).date()
        monday_d = today_d - timedelta(days=today_d.weekday())
        next_monday_d = monday_d + timedelta(days=7)
        # Provide exactly 14 days (current Mon–Sun + next Mon–Sun); NO day+1 after next Sunday.
        all_14_days = [monday_d + timedelta(days=i) for i in range(14)]
        # AQ only covers current week (first 7 days) so next_weekly has zero AQ data.
        aq_days = all_14_days[:7]

        calls: list[tuple[str, dict]] = []

        def _mock_get(url, params=None, **kwargs):
            calls.append((url, dict(params or {})))
            m = MagicMock()
            m.status_code = 200
            if "forecast" in url:
                m.json.return_value = self._make_multiday_forecast(all_14_days)
            else:
                m.json.return_value = self._make_multiday_cams(aq_days)
            return m

        client = wc.WeatherClient()
        with patch("weather_client.requests.get", side_effect=_mock_get):
            wd = client.get_weather("Hà Nội", 21.0285, 105.8542, force=True, use_waqi=False)

        # Strictly 2 default HTTP calls: Forecast + Air Quality.
        self.assertEqual(len(calls), 2)
        fc_calls = [p for u, p in calls if "api.open-meteo.com/v1/forecast" in u]
        self.assertEqual(len(fc_calls), 1)
        self.assertEqual(fc_calls[0]["forecast_days"], 16)

        # Current week strictly Mon–Sun (7 days) and next week strictly next Mon–Sun (7 days), zero overlap.
        self.assertEqual(len(wd.weekly), 7)
        self.assertEqual(len(wd.next_weekly), 7)
        cur_dates = [fc.date_obj for fc in wd.weekly]
        nxt_dates = [fc.date_obj for fc in wd.next_weekly]
        self.assertEqual(cur_dates, [monday_d + timedelta(days=i) for i in range(7)])
        self.assertEqual(nxt_dates, [next_monday_d + timedelta(days=i) for i in range(7)])
        self.assertEqual(set(cur_dates) & set(nxt_dates), set())
        self.assertEqual(wd.weekly[0].date_obj.weekday(), 0)
        self.assertEqual(wd.weekly[6].date_obj.weekday(), 6)
        self.assertEqual(wd.next_weekly[0].date_obj.weekday(), 0)
        self.assertEqual(wd.next_weekly[6].date_obj.weekday(), 6)

        # next_hour_0 links each day to day+1 00:00, including current Sunday -> next Monday 00:00!
        for i in range(6):
            pt = wd.weekly[i].next_hour_0
            self.assertIsNotNone(pt)
            self.assertEqual(pt.hour, 0)
            self.assertEqual(pt.temp_c, wd.weekly[i + 1].hourly_24h[0].temp_c)
            self.assertEqual(pt.temp_c, float((i + 1) * 10))

        # Sunday of current week links smoothly to next week's Monday 00:00.
        sun_next = wd.weekly[6].next_hour_0
        self.assertIsNotNone(sun_next)
        self.assertEqual(sun_next.hour, 0)
        self.assertEqual(sun_next.temp_c, wd.next_weekly[0].hourly_24h[0].temp_c)
        self.assertEqual(sun_next.temp_c, 70.0)
        self.assertIsNone(sun_next.us_aqi)

        # Next week days 0..5 link to next day's 00:00; final day (no day+1 in payload) is None.
        for i in range(6):
            pt = wd.next_weekly[i].next_hour_0
            self.assertIsNotNone(pt)
            self.assertEqual(pt.hour, 0)
            self.assertEqual(pt.temp_c, wd.next_weekly[i + 1].hourly_24h[0].temp_c)
        self.assertIsNone(wd.next_weekly[6].next_hour_0)

        # Next-week days with missing AQ MUST keep has_aqi=False, aqi_max=None, all hourly AQI/pollutants None (never 0!).
        for fc in wd.weekly:
            self.assertTrue(fc.has_aqi)
            self.assertIsNotNone(fc.aqi_max)
        for fc in wd.next_weekly:
            self.assertFalse(fc.has_aqi)
            self.assertIsNone(fc.aqi_max)
            for pt in fc.hourly_24h:
                self.assertIsNone(pt.us_aqi)
                self.assertIsNone(pt.eu_aqi)
                self.assertIsNone(pt.pm2_5)
                self.assertIsNone(pt.pm10)
                self.assertIsNone(pt.no2)
                self.assertIsNone(pt.ozone)
                self.assertIsNone(pt.so2)
                self.assertIsNone(pt.co)
                self.assertIsNone(pt.us_aqi_pm2_5)

        # Cache hit preserves next_weekly and next_hour_0 without extra HTTP calls.
        with patch("weather_client.requests.get", side_effect=AssertionError("should hit cache")):
            wd_cached = client.get_weather("Hà Nội", 21.0285, 105.8542, use_waqi=False)
        self.assertEqual(len(wd_cached.next_weekly), 7)
        self.assertIsNotNone(wd_cached.weekly[6].next_hour_0)
        self.assertEqual(wd_cached.weekly[6].next_hour_0.temp_c, 70.0)

    def test_next_weekly_partial_and_final_day_next_hour_0_when_present(self) -> None:
        from dateutil import tz as dateutil_tz

        zone = dateutil_tz.gettz("Asia/Ho_Chi_Minh")
        today_d = datetime.now(zone).date()
        monday_d = today_d - timedelta(days=today_d.weekday())
        # 15 days -> full current week + full next week + day+1 after next Sunday!
        all_15_days = [monday_d + timedelta(days=i) for i in range(15)]

        def _mock_get(url, **kwargs):
            m = MagicMock()
            m.status_code = 200
            if "forecast" in url:
                m.json.return_value = self._make_multiday_forecast(all_15_days)
            else:
                m.json.return_value = self._make_multiday_cams(all_15_days[:5])
            return m

        with patch("weather_client.requests.get", side_effect=_mock_get):
            wd = wc.WeatherClient().get_weather("Hà Nội", 21.0285, 105.8542, force=True, use_waqi=False)

        self.assertEqual(len(wd.weekly), 7)
        self.assertEqual(len(wd.next_weekly), 7)
        # Day+1 after next Sunday IS present in the 15-day response -> next_hour_0 populated!
        last_next = wd.next_weekly[6].next_hour_0
        self.assertIsNotNone(last_next)
        self.assertEqual(last_next.hour, 0)
        self.assertEqual(last_next.temp_c, 140.0)

        # Partial next week (only 3 days of next week available): next_weekly has 3 days, no overlap.
        partial_10_days = [monday_d + timedelta(days=i) for i in range(10)]

        def _mock_partial(url, **kwargs):
            m = MagicMock()
            m.status_code = 200
            if "forecast" in url:
                m.json.return_value = self._make_multiday_forecast(partial_10_days)
            else:
                m.json.return_value = self._make_multiday_cams(partial_10_days[:5])
            return m

        with patch("weather_client.requests.get", side_effect=_mock_partial):
            wd_part = wc.WeatherClient().get_weather("Hà Nội", 21.0285, 105.8542, force=True, use_waqi=False)

        self.assertEqual(len(wd_part.weekly), 7)
        self.assertEqual(len(wd_part.next_weekly), 3)
        self.assertIsNotNone(wd_part.weekly[6].next_hour_0)
        self.assertIsNone(wd_part.next_weekly[2].next_hour_0)

    def test_waqi_plus_16day_uses_at_most_3_calls(self) -> None:
        from dateutil import tz as dateutil_tz

        zone = dateutil_tz.gettz("Asia/Ho_Chi_Minh")
        today_d = datetime.now(zone).date()
        monday_d = today_d - timedelta(days=today_d.weekday())
        days = [monday_d + timedelta(days=i) for i in range(14)]
        calls: list[str] = []

        def _mock_get(url, **kwargs):
            calls.append(url)
            m = MagicMock()
            m.status_code = 200
            if "forecast" in url:
                m.json.return_value = self._make_multiday_forecast(days)
            elif "air-quality" in url:
                m.json.return_value = self._make_multiday_cams(days[:7])
            else:
                m.json.return_value = _make_waqi_payload(aqi=115)
            return m

        with patch("weather_client.requests.get", side_effect=_mock_get):
            wd = wc.WeatherClient().get_weather("Hà Nội", 21.0285, 105.8542, force=True, waqi_token="tok_demo")

        self.assertEqual(len(calls), 3)
        self.assertEqual(len(wd.weekly), 7)
        self.assertEqual(len(wd.next_weekly), 7)
        self.assertEqual(wd.aqi_source, "waqi")
        self.assertEqual(wd.current_us_aqi, 115)
        self.assertFalse(wd.next_weekly[6].has_aqi)
        self.assertIsNone(wd.next_weekly[6].aqi_max)

    def test_backward_compat_defaults(self) -> None:
        fc = wc.DayForecast(date(2026, 12, 25), "T6", 15, 22, 0, "sun", "Quang đãng")
        self.assertIsNone(fc.next_hour_0)
        wd = wc.WeatherData("Hà Nội", 20, "Quang đãng", "sun", 15, 22, 0, [fc], datetime.now())
        self.assertEqual(wd.next_weekly, [])


class TestLiveOpenMeteoPublic(unittest.TestCase):
    def test_real_open_meteo_hanoi_public_coords(self) -> None:
        # Public coordinates for Hanoi (NOT user personal location)
        wd = wc.WeatherClient().get_weather("Hà Nội", 21.0285, 105.8542, force=True, use_waqi=False)
        self.assertIsNone(wd.error)
        self.assertEqual(len(wd.weekly), 7)
        self.assertEqual(len(wd.next_weekly), 7)
        self.assertEqual(wd.weekly[0].date_obj.weekday(), 0)
        self.assertEqual(wd.weekly[6].date_obj.weekday(), 6)
        self.assertEqual(wd.next_weekly[0].date_obj.weekday(), 0)
        self.assertEqual(wd.next_weekly[6].date_obj.weekday(), 6)
        self.assertEqual(
            {fc.date_obj for fc in wd.weekly} & {fc.date_obj for fc in wd.next_weekly},
            set(),
        )
        self.assertIsNotNone(wd.weekly[6].next_hour_0)
        self.assertEqual(wd.weekly[6].next_hour_0.hour, 0)
        self.assertIsInstance(wd.current_is_day, bool)
        self.assertTrue(wd.timezone)
        today_fc = wd.weekly[0]
        self.assertTrue(today_fc.sunrise)
        self.assertTrue(today_fc.sunset)
        self.assertIn("·", wc.format_sunrise_sunset(today_fc, 21.0285, 105.8542, wd.timezone, "vi"))
        self.assertIn(wd.aqi_source, ("cams", "none"))


if __name__ == "__main__":
    unittest.main()
