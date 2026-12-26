"""Unit tests for Stage 1 network speed measurement and 60s history in system_client.py."""

from __future__ import annotations

import math
import subprocess
import threading
import types
import unittest
from unittest import mock

import system_client
from system_client import (
    SystemMonitor,
    SystemSample,
    SystemStats,
    format_net_speed,
    quantize_net_bps,
)


def _make_io(bytes_recv: int, bytes_sent: int) -> types.SimpleNamespace:
    return types.SimpleNamespace(bytes_recv=bytes_recv, bytes_sent=bytes_sent)


def _make_vm(percent: float = 50.0, used: int = 8 * 1024**3, total: int = 16 * 1024**3) -> types.SimpleNamespace:
    return types.SimpleNamespace(percent=percent, used=used, total=total)


class _Clock:
    def __init__(self, start: float = 100.0) -> None:
        self.t = start

    def __call__(self) -> float:
        return self.t

    def advance(self, dt: float) -> float:
        self.t += dt
        return self.t


class TestNetFormattingAndQuantization(unittest.TestCase):
    def test_none_and_invalid_values(self) -> None:
        for bad in (None, float("nan"), float("inf"), float("-inf"), -1.0, -5000.0, True, False, "123"):
            self.assertEqual(quantize_net_bps(bad), -1)  # type: ignore[arg-type]
            self.assertEqual(format_net_speed(bad), "--")  # type: ignore[arg-type]
            self.assertEqual(format_net_speed(bad, lang="en"), "--")  # type: ignore[arg-type]

    def test_under_1kb_displays_zero_and_matches_quantize(self) -> None:
        for val in (0.0, 0.1, 499.9, 999.0, 999.999):
            self.assertEqual(quantize_net_bps(val), 0)
            self.assertEqual(format_net_speed(val, "vi"), "0 KB/s")
            self.assertEqual(format_net_speed(val, "en"), "0 KB/s")

    def test_decimal_kb_and_mb_units(self) -> None:
        # Decimal SI units: 1 KB/s = 1000 B/s, 1 MB/s = 1,000,000 B/s (NOT 1024!)
        self.assertEqual(quantize_net_bps(1000.0), 1)
        self.assertEqual(format_net_speed(1000.0), "1 KB/s")

        self.assertEqual(quantize_net_bps(1024.0), 1)
        self.assertEqual(format_net_speed(1024.0), "1 KB/s")

        self.assertEqual(quantize_net_bps(12_500.0), 12)
        self.assertEqual(format_net_speed(12_500.0), "12 KB/s")

        self.assertEqual(quantize_net_bps(999_999.9), 999)
        self.assertEqual(format_net_speed(999_999.9), "999 KB/s")

        self.assertEqual(quantize_net_bps(1_000_000.0), 1000)
        self.assertEqual(format_net_speed(1_000_000.0), "1.0 MB/s")

        self.assertEqual(quantize_net_bps(1_049_999.0), 1000)
        self.assertEqual(format_net_speed(1_049_999.0), "1.0 MB/s")

        self.assertEqual(quantize_net_bps(1_050_000.0), 1100)
        self.assertEqual(format_net_speed(1_050_000.0), "1.1 MB/s")

        self.assertEqual(quantize_net_bps(12_345_678.0), 12300)
        self.assertEqual(format_net_speed(12_345_678.0), "12.3 MB/s")

    def test_quantize_format_biconditional_consistency(self) -> None:
        samples = [
            None,
            0.0,
            512.0,
            999.9,
            1000.0,
            1999.0,
            2000.0,
            50_000.0,
            999_000.0,
            999_999.0,
            1_000_000.0,
            1_040_000.0,
            1_049_999.0,
            1_050_000.0,
            1_240_000.0,
            1_260_000.0,
            25_000_000.0,
        ]
        for a in samples:
            for b in samples:
                self.assertEqual(
                    quantize_net_bps(a) == quantize_net_bps(b),
                    format_net_speed(a) == format_net_speed(b),
                    f"Mismatch between quantize and format for {a!r} vs {b!r}",
                )

        # Monotonic across valid non-negative inputs
        non_none = [s for s in samples if s is not None]
        qs = [quantize_net_bps(x) for x in non_none]
        self.assertEqual(qs, sorted(qs))

    def test_system_stats_backward_compat_defaults(self) -> None:
        st = SystemStats(10, 40, 8.0, 16.0, 5, "GPU")
        self.assertIsNone(st.net_down_bytes_per_sec)
        self.assertIsNone(st.net_up_bytes_per_sec)


class TestSystemMonitorNetAndHistory(unittest.TestCase):
    def _make_monitor(self, clock: _Clock, **kwargs) -> SystemMonitor:
        with mock.patch("system_client.time.monotonic", side_effect=clock):
            mon = SystemMonitor(**kwargs)
        # Disable real GPU/temp subprocesses in unit tests
        mon._nvml = None
        mon._last_gpu_info = (15, "MockGPU", 512, 4096, 45.0)
        mon._gpu_checked_at = clock.t
        mon._cpu_temp_checked_at = clock.t
        return mon

    def test_first_sample_none_and_exact_delta_math(self) -> None:
        clock = _Clock(100.0)
        mon = self._make_monitor(clock)
        counters = [_make_io(10_000, 5_000), _make_io(20_000, 7_500)]

        with (
            mock.patch("system_client.time.monotonic", side_effect=clock),
            mock.patch("system_client.psutil.net_io_counters", side_effect=counters),
            mock.patch("system_client.psutil.virtual_memory", return_value=_make_vm()),
            mock.patch.object(mon, "_read_cpu_pct_safe", return_value=22),
        ):
            s1 = mon.sample_periodic(include_cpu_temp=False)
            self.assertIsNone(s1.net_down_bytes_per_sec)
            self.assertIsNone(s1.net_up_bytes_per_sec)
            self.assertIs(mon.latest(), s1)

            clock.advance(2.5)
            mon._gpu_checked_at = clock.t
            s2 = mon.sample_periodic(include_cpu_temp=False)
            self.assertAlmostEqual(s2.net_down_bytes_per_sec or 0.0, 4000.0, places=6)
            self.assertAlmostEqual(s2.net_up_bytes_per_sec or 0.0, 1000.0, places=6)
            self.assertEqual(format_net_speed(s2.net_down_bytes_per_sec), "4 KB/s")
            self.assertEqual(format_net_speed(s2.net_up_bytes_per_sec), "1 KB/s")
            self.assertIs(mon.latest(), s2)

    def test_counter_decrease_reset_and_recovery(self) -> None:
        clock = _Clock(100.0)
        mon = self._make_monitor(clock)
        counters = [
            _make_io(50_000, 20_000),
            _make_io(70_000, 30_000),
            _make_io(1_000, 500),     # counter reset/decrease
            _make_io(5_000, 2_500),   # next valid delta from reset baseline
        ]
        with (
            mock.patch("system_client.time.monotonic", side_effect=clock),
            mock.patch("system_client.psutil.net_io_counters", side_effect=counters),
            mock.patch("system_client.psutil.virtual_memory", return_value=_make_vm()),
            mock.patch.object(mon, "_read_cpu_pct_safe", return_value=10),
        ):
            mon.sample_periodic(include_cpu_temp=False)
            clock.advance(2.0)
            mon._gpu_checked_at = clock.t
            ok = mon.sample_periodic(include_cpu_temp=False)
            self.assertAlmostEqual(ok.net_down_bytes_per_sec or 0.0, 10_000.0)

            clock.advance(2.0)
            mon._gpu_checked_at = clock.t
            reset = mon.sample_periodic(include_cpu_temp=False)
            self.assertIsNone(reset.net_down_bytes_per_sec)
            self.assertIsNone(reset.net_up_bytes_per_sec)

            clock.advance(2.0)
            mon._gpu_checked_at = clock.t
            rec = mon.sample_periodic(include_cpu_temp=False)
            self.assertAlmostEqual(rec.net_down_bytes_per_sec or 0.0, 2000.0)
            self.assertAlmostEqual(rec.net_up_bytes_per_sec or 0.0, 1000.0)

            hist = mon.get_history(60.0)
            self.assertTrue(hist[2].is_gap)
            self.assertFalse(hist[3].is_gap)

    def test_missing_nic_none_and_exception(self) -> None:
        clock = _Clock(100.0)
        mon = self._make_monitor(clock)
        with (
            mock.patch("system_client.time.monotonic", side_effect=clock),
            mock.patch("system_client.psutil.virtual_memory", return_value=_make_vm()),
            mock.patch.object(mon, "_read_cpu_pct_safe", return_value=5),
        ):
            with mock.patch("system_client.psutil.net_io_counters", return_value=None):
                st = mon.sample_periodic(include_cpu_temp=False)
                self.assertIsNone(st.net_down_bytes_per_sec)
                self.assertIsNone(st.net_up_bytes_per_sec)

            clock.advance(2.0)
            mon._gpu_checked_at = clock.t
            with mock.patch("system_client.psutil.net_io_counters", side_effect=OSError("no NIC")):
                st2 = mon.sample_periodic(include_cpu_temp=False)
                self.assertIsNone(st2.net_down_bytes_per_sec)
                self.assertIsNone(st2.net_up_bytes_per_sec)

    def test_invalid_dt_zero_tiny_and_negative(self) -> None:
        clock = _Clock(200.0)
        mon = self._make_monitor(clock, min_net_dt_sec=0.05)
        with (
            mock.patch("system_client.time.monotonic", side_effect=clock),
            mock.patch("system_client.psutil.virtual_memory", return_value=_make_vm()),
            mock.patch.object(mon, "_read_cpu_pct_safe", return_value=12),
        ):
            with mock.patch("system_client.psutil.net_io_counters", return_value=_make_io(1000, 1000)):
                mon.sample_periodic(include_cpu_temp=False)

            # dt == 0.0 -> returns None, keeps original baseline
            with mock.patch("system_client.psutil.net_io_counters", return_value=_make_io(5000, 5000)):
                st_zero = mon.sample_periodic(include_cpu_temp=False)
                self.assertIsNone(st_zero.net_down_bytes_per_sec)

            # dt == 0.01 (< 0.05) -> returns None, keeps original baseline
            clock.advance(0.01)
            mon._gpu_checked_at = clock.t
            with mock.patch("system_client.psutil.net_io_counters", return_value=_make_io(5000, 5000)):
                st_tiny = mon.sample_periodic(include_cpu_temp=False)
                self.assertIsNone(st_tiny.net_down_bytes_per_sec)

            # Now total dt == 2.0 from original baseline at t=200.0
            clock.advance(1.99)
            mon._gpu_checked_at = clock.t
            with mock.patch("system_client.psutil.net_io_counters", return_value=_make_io(5000, 3000)):
                st_ok = mon.sample_periodic(include_cpu_temp=False)
                self.assertAlmostEqual(st_ok.net_down_bytes_per_sec or 0.0, 2000.0, places=5)
                self.assertAlmostEqual(st_ok.net_up_bytes_per_sec or 0.0, 1000.0, places=5)

            # Negative dt -> returns None, marks gap, resets baseline
            clock.advance(-5.0)
            mon._gpu_checked_at = clock.t
            with mock.patch("system_client.psutil.net_io_counters", return_value=_make_io(6000, 4000)):
                st_neg = mon.sample_periodic(include_cpu_temp=False)
                self.assertIsNone(st_neg.net_down_bytes_per_sec)
                self.assertTrue(mon._history[-1].is_gap)

    def test_sleep_wake_large_dt_gap(self) -> None:
        clock = _Clock(100.0)
        mon = self._make_monitor(clock, max_net_dt_sec=15.0)
        with (
            mock.patch("system_client.time.monotonic", side_effect=clock),
            mock.patch("system_client.psutil.virtual_memory", return_value=_make_vm()),
            mock.patch.object(mon, "_read_cpu_pct_safe", return_value=15),
        ):
            with mock.patch("system_client.psutil.net_io_counters", return_value=_make_io(0, 0)):
                mon.sample_periodic(include_cpu_temp=False)

            clock.advance(2.0)
            mon._gpu_checked_at = clock.t
            with mock.patch("system_client.psutil.net_io_counters", return_value=_make_io(20_000, 10_000)):
                ok = mon.sample_periodic(include_cpu_temp=False)
                self.assertAlmostEqual(ok.net_down_bytes_per_sec or 0.0, 10_000.0)

            # Simulate machine sleep for 30s (> 15s threshold)
            clock.advance(30.0)
            mon._gpu_checked_at = clock.t
            with mock.patch("system_client.psutil.net_io_counters", return_value=_make_io(500_000, 200_000)):
                gap = mon.sample_periodic(include_cpu_temp=False)
                self.assertIsNone(gap.net_down_bytes_per_sec)
                self.assertIsNone(gap.net_up_bytes_per_sec)
                self.assertTrue(mon.get_history(60.0)[-1].is_gap)

            # Next sample after wake computes clean delta from new baseline
            clock.advance(2.0)
            mon._gpu_checked_at = clock.t
            with mock.patch("system_client.psutil.net_io_counters", return_value=_make_io(504_000, 202_000)):
                post = mon.sample_periodic(include_cpu_temp=False)
                self.assertAlmostEqual(post.net_down_bytes_per_sec or 0.0, 2000.0)
                self.assertAlmostEqual(post.net_up_bytes_per_sec or 0.0, 1000.0)
                self.assertFalse(mon.get_history(60.0)[-1].is_gap)

    def test_unchanged_samples_retained_and_dynamic_60s_pruning(self) -> None:
        # Verify 1s, 2s, and 5s intervals prune strictly by monotonic 60s window (never hardcoded 30)
        for interval_sec, expected_count in ((1.0, 61), (2.0, 31), (5.0, 13)):
            clock = _Clock(1000.0)
            mon = self._make_monitor(clock, history_window_sec=60.0)
            total_steps = int(120.0 / interval_sec)
            recv = 0
            with (
                mock.patch("system_client.time.monotonic", side_effect=clock),
                mock.patch("system_client.psutil.virtual_memory", return_value=_make_vm(percent=42.0)),
                mock.patch.object(mon, "_read_cpu_pct_safe", return_value=20),
            ):
                for i in range(total_steps + 1):
                    mon._gpu_checked_at = clock.t
                    with mock.patch("system_client.psutil.net_io_counters", return_value=_make_io(recv, recv)):
                        mon.sample_periodic(include_cpu_temp=False)
                    # Intentionally keep RAM/CPU/GPU/net identical across all steps
                    if i < total_steps:
                        clock.advance(interval_sec)

                hist = mon.get_history(60.0)
                self.assertEqual(
                    len(hist),
                    expected_count,
                    f"interval={interval_sec}s expected {expected_count} samples in [t-60, t], got {len(hist)}",
                )
                self.assertTrue(all(isinstance(s, SystemSample) for s in hist))
                self.assertTrue(all(s.ram_pct == 42 and s.cpu_pct == 20 for s in hist))
                # Oldest sample is at t - 60.0
                self.assertAlmostEqual(clock.t - hist[0].ts_mono, 60.0, places=6)

    def test_read_default_does_not_perturb_periodic_baseline(self) -> None:
        clock = _Clock(100.0)
        mon = self._make_monitor(clock)
        with (
            mock.patch("system_client.time.monotonic", side_effect=clock),
            mock.patch("system_client.psutil.virtual_memory", return_value=_make_vm()),
            mock.patch.object(mon, "_read_cpu_pct_safe", return_value=30),
        ):
            with mock.patch("system_client.psutil.net_io_counters", return_value=_make_io(1000, 500)):
                mon.sample_periodic(include_cpu_temp=False)

            clock.advance(2.0)
            mon._gpu_checked_at = clock.t
            with mock.patch("system_client.psutil.net_io_counters", return_value=_make_io(5000, 2500)):
                p2 = mon.sample_periodic(include_cpu_temp=False)
                self.assertAlmostEqual(p2.net_down_bytes_per_sec or 0.0, 2000.0)

            # Ad-hoc read(record_history=False) must NOT touch net_io_counters, baseline, or history
            clock.advance(1.0)
            mon._gpu_checked_at = clock.t
            with mock.patch(
                "system_client.psutil.net_io_counters",
                side_effect=AssertionError("read(record_history=False) must not poll net_io_counters"),
            ):
                adhoc = mon.read(include_cpu_temp=False)
            self.assertAlmostEqual(adhoc.net_down_bytes_per_sec or 0.0, 2000.0)
            self.assertAlmostEqual(adhoc.net_up_bytes_per_sec or 0.0, 1000.0)
            self.assertEqual(len(mon.get_history(60.0)), 2)

            # Next periodic read computes delta across the full 2s since p2 (1s + 1s)
            clock.advance(1.0)
            mon._gpu_checked_at = clock.t
            with mock.patch("system_client.psutil.net_io_counters", return_value=_make_io(13_000, 6_500)):
                p3 = mon.sample_periodic(include_cpu_temp=False)
            self.assertAlmostEqual(p3.net_down_bytes_per_sec or 0.0, 4000.0)
            self.assertAlmostEqual(p3.net_up_bytes_per_sec or 0.0, 2000.0)
            self.assertEqual(len(mon.get_history(60.0)), 3)

    def test_reset_net_baseline_marks_gap(self) -> None:
        clock = _Clock(500.0)
        mon = self._make_monitor(clock)
        with (
            mock.patch("system_client.time.monotonic", side_effect=clock),
            mock.patch("system_client.psutil.virtual_memory", return_value=_make_vm()),
            mock.patch.object(mon, "_read_cpu_pct_safe", return_value=18),
        ):
            with mock.patch("system_client.psutil.net_io_counters", return_value=_make_io(0, 0)):
                mon.sample_periodic(include_cpu_temp=False)
            clock.advance(2.0)
            mon._gpu_checked_at = clock.t
            with mock.patch("system_client.psutil.net_io_counters", return_value=_make_io(20_000, 4_000)):
                ok = mon.sample_periodic(include_cpu_temp=False)
                self.assertAlmostEqual(ok.net_down_bytes_per_sec or 0.0, 10_000.0)

            # Widget hidden -> resumed 4s later
            clock.advance(4.0)
            mon.reset_net_baseline(mark_gap=True)
            hist_after_reset = mon.get_history(60.0)
            self.assertTrue(hist_after_reset[-1].is_gap)
            self.assertIsNone(hist_after_reset[-1].net_down_bps)
            self.assertIsNone(hist_after_reset[-1].net_up_bps)

            # First periodic sample after resume establishes a fresh baseline with no fake spike
            clock.advance(0.1)
            mon._gpu_checked_at = clock.t
            with mock.patch("system_client.psutil.net_io_counters", return_value=_make_io(999_999, 555_555)):
                resumed = mon.sample_periodic(include_cpu_temp=False)
                self.assertIsNone(resumed.net_down_bytes_per_sec)
                self.assertIsNone(resumed.net_up_bytes_per_sec)
                self.assertTrue(mon.get_history(60.0)[-1].is_gap)

            clock.advance(2.0)
            mon._gpu_checked_at = clock.t
            with mock.patch("system_client.psutil.net_io_counters", return_value=_make_io(1_003_999, 557_555)):
                steady = mon.sample_periodic(include_cpu_temp=False)
                self.assertAlmostEqual(steady.net_down_bytes_per_sec or 0.0, 2000.0)
                self.assertAlmostEqual(steady.net_up_bytes_per_sec or 0.0, 1000.0)
                self.assertFalse(mon.get_history(60.0)[-1].is_gap)

    def test_thread_safety_concurrent_reads_and_resets(self) -> None:
        mon = SystemMonitor(history_window_sec=60.0, history_maxlen=300)
        mon._nvml = None
        mon._last_gpu_info = (10, "MockGPU", 100, 1000, 40.0)
        mon._gpu_checked_at = 1e12
        mon._cpu_temp_checked_at = 1e12

        errors: list[BaseException] = []
        stop = threading.Event()
        counter_lock = threading.Lock()
        bytes_box = [0]

        def fake_io():
            with counter_lock:
                bytes_box[0] += 1000
                return _make_io(bytes_box[0], bytes_box[0] // 2)

        def sampler():
            try:
                while not stop.is_set():
                    mon.sample_periodic(include_cpu_temp=False)
            except BaseException as exc:  # pragma: no cover
                errors.append(exc)

        def reader():
            try:
                while not stop.is_set():
                    mon.read(include_cpu_temp=False)
                    mon.latest()
                    mon.get_history(60.0)
            except BaseException as exc:  # pragma: no cover
                errors.append(exc)

        def resetter():
            try:
                for _ in range(10):
                    mon.reset_net_baseline(mark_gap=True)
            except BaseException as exc:  # pragma: no cover
                errors.append(exc)

        with (
            mock.patch("system_client.psutil.net_io_counters", side_effect=fake_io),
            mock.patch("system_client.psutil.virtual_memory", return_value=_make_vm()),
            mock.patch.object(mon, "_read_cpu_pct_safe", return_value=25),
        ):
            threads = [
                threading.Thread(target=sampler),
                threading.Thread(target=sampler),
                threading.Thread(target=reader),
                threading.Thread(target=resetter),
            ]
            for t in threads:
                t.start()
            threads[-1].join(timeout=2.0)
            stop.set()
            for t in threads[:-1]:
                t.join(timeout=2.0)

        self.assertEqual(errors, [])

    def test_zero_subprocess_during_network_read(self) -> None:
        clock = _Clock(100.0)
        mon = self._make_monitor(clock)
        with (
            mock.patch("system_client.time.monotonic", side_effect=clock),
            mock.patch("system_client.psutil.virtual_memory", return_value=_make_vm()),
            mock.patch.object(mon, "_read_cpu_pct_safe", return_value=10),
            mock.patch.object(
                subprocess,
                "check_output",
                side_effect=AssertionError("No subprocess allowed for network read"),
            ),
            mock.patch.object(
                subprocess,
                "Popen",
                side_effect=AssertionError("No subprocess allowed for network read"),
            ),
            mock.patch.object(
                subprocess,
                "run",
                side_effect=AssertionError("No subprocess allowed for network read"),
            ),
        ):
            with mock.patch("system_client.psutil.net_io_counters", return_value=_make_io(100, 100)):
                s1 = mon.sample_periodic(include_cpu_temp=False)
            clock.advance(2.0)
            mon._gpu_checked_at = clock.t
            with mock.patch("system_client.psutil.net_io_counters", return_value=_make_io(2100, 1100)):
                s2 = mon.sample_periodic(include_cpu_temp=False)

        self.assertIsNone(s1.net_down_bytes_per_sec)
        self.assertAlmostEqual(s2.net_down_bytes_per_sec or 0.0, 1000.0)
        self.assertAlmostEqual(s2.net_up_bytes_per_sec or 0.0, 500.0)

    def test_live_psutil_net_io_counters_smoke(self) -> None:
        mon = SystemMonitor()
        s1 = mon.sample_periodic(include_cpu_temp=False)
        self.assertIsInstance(s1, SystemStats)
        self.assertIsNone(s1.net_down_bytes_per_sec)
        self.assertIsNone(s1.net_up_bytes_per_sec)
        self.assertGreaterEqual(len(mon.get_history(60.0)), 1)

    def test_cpu_temp_uses_pdh_with_zero_subprocess(self) -> None:
        with (
            mock.patch.object(system_client._PDH_THERMAL, "read", return_value=58.5),
            mock.patch.object(
                subprocess,
                "run",
                side_effect=AssertionError("typeperf subprocess must not run when PDH succeeds"),
            ),
            mock.patch.object(
                subprocess,
                "check_output",
                side_effect=AssertionError("typeperf subprocess must not run when PDH succeeds"),
            ),
        ):
            self.assertEqual(system_client._read_cpu_temp_c(), 58.5)

    def test_live_pdh_thermal_handle_stability(self) -> None:
        if not system_client.IS_WINDOWS:
            self.skipTest("Windows-only PDH check")
        import psutil

        proc = psutil.Process()
        reader = system_client._PdhThermalReader()
        try:
            first = reader.read()
            base_handles = proc.num_handles()
            for _ in range(5):
                val = reader.read()
                if val is not None:
                    self.assertGreaterEqual(val, 10.0)
                    self.assertLessEqual(val, 125.0)
            after_handles = proc.num_handles()
            # Handle count must stay flat across repeated in-process PDH reads
            self.assertLessEqual(after_handles - base_handles, 2)
            _ = first
        finally:
            reader.close()


class _FakeNvmlLib:
    def __init__(self, util_rcs: list[int], mem_rc: int = 0, temp_rc: int = 0) -> None:
        self._util_rcs = list(util_rcs)
        self._util_idx = 0
        self.mem_rc = mem_rc
        self.temp_rc = temp_rc
        self.shutdown_calls = 0
        self.util_gpu = 27
        self.mem_used = 134 * 1024 * 1024
        self.mem_total = 4096 * 1024 * 1024
        self.temp_val = 45

    def nvmlInit_v2(self) -> int:
        return 0

    def nvmlShutdown(self) -> int:
        self.shutdown_calls += 1
        return 0

    def nvmlDeviceGetHandleByIndex_v2(self, idx, out_handle) -> int:
        out_handle._obj.value = 0x12345678
        return 0

    def nvmlDeviceGetName(self, handle, buf, size) -> int:
        buf.value = b"NVIDIA GeForce RTX 3050 Ti Laptop GPU"
        return 0

    def nvmlDeviceGetUtilizationRates(self, handle, out_util) -> int:
        rc = self._util_rcs[min(self._util_idx, len(self._util_rcs) - 1)]
        self._util_idx += 1
        if rc == 0:
            out_util._obj.gpu = self.util_gpu
            out_util._obj.memory = 5
        return rc

    def nvmlDeviceGetMemoryInfo(self, handle, out_mem) -> int:
        if self.mem_rc == 0:
            out_mem._obj.used = self.mem_used
            out_mem._obj.total = self.mem_total
            out_mem._obj.free = self.mem_total - self.mem_used
        return self.mem_rc

    def nvmlDeviceGetTemperature(self, handle, sensor, out_temp) -> int:
        if self.temp_rc == 0:
            out_temp._obj.value = self.temp_val
        return self.temp_rc


class TestNvmlAndZeroSubprocess(unittest.TestCase):
    def _make_reader_with_fake(self, lib: _FakeNvmlLib) -> system_client._NvmlReader:
        reader = system_client._NvmlReader()
        reader._lib = lib
        reader._handle = mock.sentinel.handle
        reader._gpu_name = "RTX 3050 Ti"
        return reader

    def test_nvml_reader_optimus_unknown_util_no_subprocess(self) -> None:
        lib = _FakeNvmlLib(util_rcs=[999], mem_rc=0, temp_rc=0)
        reader = self._make_reader_with_fake(lib)
        with (
            mock.patch.object(system_client._PDH_THERMAL, "read", return_value=62.5),
            mock.patch.object(
                subprocess,
                "run",
                side_effect=AssertionError("nvidia-smi/typeperf subprocess must not run"),
            ),
        ):
            self.assertEqual(reader.read(), (0, "RTX 3050 Ti", 134, 4096, 45.0))
            mon = SystemMonitor()
            mon._nvml = reader
            st = mon.sample_periodic(include_cpu_temp=True)
            self.assertEqual(st.gpu_pct, 0)
            self.assertEqual(st.gpu_name, "RTX 3050 Ti")
            self.assertEqual(st.gpu_vram_used_mb, 134)
            self.assertEqual(st.gpu_vram_total_mb, 4096)
            self.assertEqual(st.gpu_temp_c, 45.0)
            self.assertEqual(st.cpu_temp_c, 62.5)
            mon.close()
        self.assertEqual(lib.shutdown_calls, 1)

    def test_zero_subprocess_across_20_periodic_samples_nvml_and_pdh(self) -> None:
        # Alternate active (0) and Optimus sleep (999) across 20 samples
        lib = _FakeNvmlLib(util_rcs=[0, 999] * 10, mem_rc=0, temp_rc=0)
        reader = self._make_reader_with_fake(lib)
        clock = _Clock(500.0)
        with (
            mock.patch("system_client.time.monotonic", side_effect=clock),
            mock.patch.object(system_client._PDH_THERMAL, "read", return_value=59.0),
            mock.patch("system_client.psutil.virtual_memory", return_value=_make_vm()),
            mock.patch("system_client.psutil.net_io_counters", return_value=_make_io(1000, 500)),
            mock.patch.object(
                subprocess,
                "run",
                side_effect=AssertionError("Zero subprocess.run calls allowed on normal NVML+PDH polls"),
            ),
            mock.patch.object(
                subprocess,
                "Popen",
                side_effect=AssertionError("Zero subprocess.Popen calls allowed on normal NVML+PDH polls"),
            ),
        ):
            mon = SystemMonitor()
            mon._nvml = reader
            for i in range(20):
                st = mon.sample_periodic(include_cpu_temp=True)
                self.assertEqual(st.gpu_pct, 27 if i % 2 == 0 else 0)
                self.assertEqual(st.gpu_vram_used_mb, 134)
                self.assertEqual(st.gpu_vram_total_mb, 4096)
                self.assertEqual(st.cpu_temp_c, 59.0)
                clock.advance(1.5)
            mon.close()
        self.assertEqual(lib.shutdown_calls, 1)

    def test_nvml_reader_close_idempotent_and_prevents_reopen(self) -> None:
        lib = _FakeNvmlLib(util_rcs=[0])
        reader = self._make_reader_with_fake(lib)
        reader.close()
        reader.close()
        self.assertEqual(lib.shutdown_calls, 1)
        self.assertIsNone(reader.read())

    def test_nvml_fatal_error_triggers_shutdown_and_fallback(self) -> None:
        lib = _FakeNvmlLib(util_rcs=[15], mem_rc=15, temp_rc=15)  # NVML_ERROR_GPU_IS_LOST
        reader = self._make_reader_with_fake(lib)
        self.assertIsNone(reader.read())
        self.assertEqual(lib.shutdown_calls, 1)
        self.assertTrue(reader._failed)

    def test_nvml_fallback_cooldown_60s(self) -> None:
        clock = _Clock(1000.0)
        with mock.patch("system_client.time.monotonic", side_effect=clock):
            mon = SystemMonitor()
        mon._nvml = None
        calls = 0

        def fake_smi():
            nonlocal calls
            calls += 1
            return (12, "RTX 3050 Ti", 256, 4096, 50.0)

        with (
            mock.patch("system_client.time.monotonic", side_effect=clock),
            mock.patch("system_client._read_nvidia_gpu", side_effect=fake_smi),
            mock.patch("system_client.psutil.virtual_memory", return_value=_make_vm()),
            mock.patch("system_client.psutil.net_io_counters", return_value=_make_io(0, 0)),
        ):
            mon.sample_periodic(include_cpu_temp=False)
            self.assertEqual(calls, 1)
            clock.advance(20.0)
            mon.sample_periodic(include_cpu_temp=False)
            self.assertEqual(calls, 1)  # must NOT retry at 20s (old 15s cooldown!)
            clock.advance(39.0)
            mon.sample_periodic(include_cpu_temp=False)
            self.assertEqual(calls, 1)  # still within 60s
            clock.advance(2.0)
            mon.sample_periodic(include_cpu_temp=False)
            self.assertEqual(calls, 2)  # retries after >= 60s
        mon.close()

    def test_live_20_samples_zero_subprocess(self) -> None:
        if not system_client.IS_WINDOWS:
            self.skipTest("Windows-only NVML+PDH check")
        probe = system_client._NvmlReader()
        if not probe._ensure_init():
            probe.close()
            self.skipTest("nvml.dll not available on this host")
        probe.close()

        mon = SystemMonitor()
        try:
            with (
                mock.patch.object(
                    subprocess,
                    "run",
                    side_effect=AssertionError("Live NVML+PDH sampling must not spawn subprocesses"),
                ),
                mock.patch.object(
                    subprocess,
                    "Popen",
                    side_effect=AssertionError("Live NVML+PDH sampling must not spawn subprocesses"),
                ),
            ):
                for _ in range(20):
                    st = mon.sample_periodic(include_cpu_temp=True)
                    self.assertIsNotNone(st.gpu_pct)
                    self.assertIsNotNone(st.gpu_vram_total_mb)
                    self.assertTrue(st.gpu_name and st.gpu_name != "GPU")
        finally:
            mon.close()


if __name__ == "__main__":
    unittest.main()
