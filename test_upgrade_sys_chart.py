"""Unit, visual, and performance tests for system_chart.py."""

from __future__ import annotations

import math
import os
import subprocess
import sys
import tempfile
import time
import unittest

from PIL import Image, ImageDraw, ImageFont

from system_chart import (
    MIN_NET_CEILING_BPS,
    VALID_KINDS,
    VALID_STYLES,
    _get_theme,
    compute_sparkline_stats,
    render_system_sparkline,
)
from system_client import SystemSample, format_net_speed

PREVIEW_PATH = os.path.join(
    tempfile.gettempdir(), "desk-widget-test-previews", "system_chart_preview.png"
)


def _make_samples(
    n: int = 30,
    dt: float = 2.0,
    t0: float = 1000.0,
    *,
    ram_fn=None,
    cpu_fn=None,
    gpu_fn=None,
    down_fn=None,
    up_fn=None,
) -> list[SystemSample]:
    out: list[SystemSample] = []
    for i in range(n):
        t = t0 + i * dt
        ram = int(ram_fn(i)) if ram_fn else int(48 + 14 * math.sin(i * 0.25))
        cpu = int(cpu_fn(i)) if cpu_fn else int(26 + 30 * (0.5 + 0.5 * math.sin(i * 0.35)))
        gpu = gpu_fn(i) if gpu_fn else int(18 + 42 * (0.5 + 0.5 * math.cos(i * 0.22)))
        dn = down_fn(i) if down_fn else (420_000.0 + 980_000.0 * max(0.0, math.sin(i * 0.3)))
        up = up_fn(i) if up_fn else (85_000.0 + 210_000.0 * (0.5 + 0.5 * math.cos(i * 0.45)))
        out.append(
            SystemSample(
                ts_mono=t,
                ram_pct=ram,
                cpu_pct=cpu,
                gpu_pct=gpu,
                net_down_bps=dn,
                net_up_bps=up,
                is_gap=False,
            )
        )
    return out


class TestSystemChart(unittest.TestCase):
    def test_no_tkinter_imported(self) -> None:
        out = subprocess.check_output(
            [
                sys.executable,
                "-c",
                "import sys, system_chart; "
                "assert 'tkinter' not in sys.modules and 'matplotlib' not in sys.modules; "
                "print('OK')",
            ],
            cwd=os.path.dirname(os.path.abspath(__file__)),
            text=True,
        )
        self.assertEqual(out.strip(), "OK")

    def test_all_kinds_styles_themes_langs_exact_size(self) -> None:
        samples = _make_samples(n=31, dt=2.0)
        for kind in VALID_KINDS:
            for style in VALID_STYLES:
                for is_dark in (True, False):
                    for lang in ("vi", "en"):
                        img = render_system_sparkline(
                            kind, samples, 420, 148, style=style, is_dark=is_dark, lang=lang
                        )
                        self.assertIsInstance(img, Image.Image)
                        self.assertEqual(img.size, (420, 148))
                        self.assertEqual(img.mode, "RGB")

    def test_compact_and_large_sizes(self) -> None:
        samples = _make_samples(n=20, dt=3.0)
        for w, h in ((160, 72), (240, 88), (440, 150), (680, 220)):
            for kind in VALID_KINDS:
                img = render_system_sparkline(kind, samples, w, h, style="aqua", is_dark=True, lang="vi")
                self.assertEqual(img.size, (w, h))

    def test_gap_markers_excluded_from_stats_and_break_line(self) -> None:
        # First segment: 1000..1016 (CPU 80%), gap at 1020..1040 (copied 99% with is_gap=True!),
        # second segment: 1044..1060 (CPU 80%).
        samples: list[SystemSample] = []
        for i in range(9):
            t = 1000.0 + i * 2.0
            samples.append(SystemSample(t, 50, 80, 40, 200_000.0, 50_000.0, is_gap=False))
        # Gap markers deliberately copy bogus extreme values (99) to verify exclusion
        for t in (1022.0, 1030.0, 1038.0):
            samples.append(SystemSample(t, 99, 99, 99, 9_999_999.0, 9_999_999.0, is_gap=True))
        for i in range(9):
            t = 1044.0 + i * 2.0
            samples.append(SystemSample(t, 50, 80, 40, 200_000.0, 50_000.0, is_gap=False))

        st_cpu = compute_sparkline_stats("cpu", samples)
        self.assertEqual(st_cpu["state"], "ok")
        self.assertEqual(st_cpu["valid_count"], 18)
        self.assertTrue(st_cpu["has_gaps"])
        self.assertEqual(st_cpu["now"], 80.0)
        self.assertEqual(st_cpu["avg"], 80.0)
        self.assertEqual(st_cpu["peak"], 80.0)
        self.assertEqual(st_cpu["min"], 80.0)

        st_net = compute_sparkline_stats("net", samples)
        self.assertEqual(st_net["state"], "ok")
        self.assertEqual(st_net["down"]["peak"], 200_000.0)
        self.assertEqual(st_net["up"]["peak"], 50_000.0)

        # Render with gap vs continuous (same constant 80% CPU) and prove middle of gap has NO stroke!
        cont_samples = [
            SystemSample(1000.0 + i * 2.0, 50, 80, 40, 200_000.0, 50_000.0, is_gap=False)
            for i in range(31)
        ]
        img_gap = render_system_sparkline("cpu", samples, 440, 150, style="aqua", is_dark=True, lang="vi")
        img_cont = render_system_sparkline("cpu", cont_samples, 440, 150, style="aqua", is_dark=True, lang="vi")
        theme = _get_theme("aqua", True)
        accent = theme.accent_cpu

        def _accent_px_in_center_band(img: Image.Image) -> int:
            cnt = 0
            # Center horizontal band corresponds roughly to t=1025..1035
            for x in range(215, 270):
                for y in range(38, 128):
                    r, g, b = img.getpixel((x, y))
                    dist = abs(r - accent[0]) + abs(g - accent[1]) + abs(b - accent[2])
                    if dist < 95:
                        cnt += 1
            return cnt

        gap_hits = _accent_px_in_center_band(img_gap)
        cont_hits = _accent_px_in_center_band(img_cont)
        self.assertGreater(cont_hits, 40, f"Expected continuous line pixels, got {cont_hits}")
        self.assertEqual(gap_hits, 0, f"Expected blank gap break (0 accent px), got {gap_hits}")

    def test_large_dt_gap_without_gap_marker_breaks_line(self) -> None:
        # Adjacent samples separated by 24s (> 15s threshold) with NO is_gap flag
        samples = [
            SystemSample(1000.0 + i * 2.0, 50, 75, 40, 100_000.0, 20_000.0) for i in range(6)
        ] + [
            SystemSample(1036.0 + i * 2.0, 50, 75, 40, 100_000.0, 20_000.0) for i in range(13)
        ]
        st = compute_sparkline_stats("cpu", samples)
        self.assertTrue(st["has_gaps"])
        self.assertEqual(st["gap_count"], 1)
        self.assertEqual(st["valid_count"], 19)

        img = render_system_sparkline("cpu", samples, 440, 150, style="aqua", is_dark=True, lang="en")
        accent = _get_theme("aqua", True).accent_cpu
        # Gap spans t=1010..1036 (middle ~1023, roughly x=170..205 for plot starting ~45..428)
        hits = sum(
            1
            for x in range(160, 205)
            for y in range(42, 125)
            if (lambda c: abs(c[0] - accent[0]) + abs(c[1] - accent[1]) + abs(c[2] - accent[2]) < 95)(img.getpixel((x, y)))
        )
        self.assertEqual(hits, 0, f"Expected blank break for dt>15s, got {hits} accent pixels")

    def test_gpu_unavailable_and_all_none_gpu(self) -> None:
        samples_with_gpu = _make_samples(n=10, dt=2.0)
        st_unavail = compute_sparkline_stats("gpu", samples_with_gpu, gpu_available=False)
        self.assertEqual(st_unavail["state"], "gpu_unavailable")
        self.assertIsNone(st_unavail["now"])
        self.assertIsNone(st_unavail["avg"])
        self.assertIsNone(st_unavail["peak"])
        self.assertEqual(st_unavail["valid_count"], 0)

        samples_none_gpu = _make_samples(n=10, dt=2.0, gpu_fn=lambda _i: None)
        st_none = compute_sparkline_stats("gpu", samples_none_gpu, gpu_available=True)
        self.assertEqual(st_none["state"], "gpu_unavailable")
        self.assertIsNone(st_none["now"])
        self.assertEqual(st_none["valid_count"], 0)

        img_vi = render_system_sparkline("gpu", samples_none_gpu, 440, 150, style="aqua", is_dark=True, lang="vi", gpu_available=False)
        img_en = render_system_sparkline("gpu", samples_none_gpu, 440, 150, style="aqua", is_dark=False, lang="en", gpu_available=True)
        self.assertEqual(img_vi.size, (440, 150))
        self.assertEqual(img_en.size, (440, 150))

    def test_empty_all_gap_and_first_net_tick(self) -> None:
        for kind in ("ram", "cpu", "net"):
            st = compute_sparkline_stats(kind, [])
            self.assertEqual(st["state"], "empty")
            self.assertIsNone(st["now"])
            self.assertIsNone(st["avg"])
            self.assertIsNone(st["peak"])
            self.assertEqual(st["valid_count"], 0)
            img = render_system_sparkline(kind, [], 420, 140, style="serif", is_dark=False, lang="vi")
            self.assertEqual(img.size, (420, 140))

        # Only gap markers
        only_gaps = [SystemSample(1000.0 + i * 2.0, 55, 66, 77, 1000.0, 500.0, is_gap=True) for i in range(5)]
        st_g = compute_sparkline_stats("ram", only_gaps)
        self.assertEqual(st_g["state"], "empty")
        self.assertIsNone(st_g["now"])

        # First tick of net: RAM/CPU valid, net None
        first_tick = [SystemSample(1000.0, 44, 15, 10, None, None, is_gap=False)]
        st_n = compute_sparkline_stats("net", first_tick)
        self.assertEqual(st_n["state"], "empty")
        self.assertIsNone(st_n["now"])
        self.assertIsNone(st_n["down"]["now"])
        self.assertIsNone(st_n["up"]["now"])
        img_n = render_system_sparkline("net", first_tick, 420, 140)
        self.assertEqual(img_n.size, (420, 140))

    def test_single_sample_and_constant_zero_variance(self) -> None:
        single = [SystemSample(1060.0, 62, 33, 12, 125_000.0, 32_000.0)]
        for kind in VALID_KINDS:
            st = compute_sparkline_stats(kind, single)
            self.assertEqual(st["state"], "ok")
            self.assertEqual(st["valid_count"], 1)
            img = render_system_sparkline(kind, single, 420, 140, style="botanical", is_dark=True, lang="en")
            self.assertEqual(img.size, (420, 140))

        # Constant 0% / 0 B/s (zero variance, no division by zero)
        const_zero = _make_samples(
            n=25, dt=2.0,
            ram_fn=lambda _i: 0, cpu_fn=lambda _i: 0, gpu_fn=lambda _i: 0,
            down_fn=lambda _i: 500.0, up_fn=lambda _i: 0.0,
        )
        st_z = compute_sparkline_stats("net", const_zero)
        self.assertEqual(st_z["down"]["now"], 500.0)
        self.assertEqual(format_net_speed(st_z["down"]["now"]), "0 KB/s")
        self.assertEqual(format_net_speed(st_z["up"]["now"]), "0 KB/s")
        self.assertGreaterEqual(MIN_NET_CEILING_BPS, 10_000.0)
        for kind in VALID_KINDS:
            img = render_system_sparkline(kind, const_zero, 420, 140, style="sans", is_dark=False, lang="vi")
            self.assertEqual(img.size, (420, 140))

        # Constant 100%
        const_max = _make_samples(n=20, dt=2.0, ram_fn=lambda _i: 100, cpu_fn=lambda _i: 100, gpu_fn=lambda _i: 100)
        for kind in ("ram", "cpu", "gpu"):
            img = render_system_sparkline(kind, const_max, 420, 140, style="pixel", is_dark=True, lang="vi")
            self.assertEqual(img.size, (420, 140))

    def test_varying_intervals_12x5s_vs_60x1s(self) -> None:
        s_5s = _make_samples(n=12, dt=5.0, t0=1000.0)
        s_1s = _make_samples(n=60, dt=1.0, t0=1000.0)
        st_5s = compute_sparkline_stats("cpu", s_5s)
        st_1s = compute_sparkline_stats("cpu", s_1s)
        self.assertEqual(st_5s["valid_count"], 12)
        self.assertEqual(st_1s["valid_count"], 60)
        img_5s = render_system_sparkline("cpu", s_5s, 440, 148)
        img_1s = render_system_sparkline("cpu", s_1s, 440, 148)
        self.assertEqual(img_5s.size, (440, 148))
        self.assertEqual(img_1s.size, (440, 148))

    def test_net_dual_series_distinct_colors_and_decimal_units(self) -> None:
        for style in VALID_STYLES:
            for is_dark in (True, False):
                t = _get_theme(style, is_dark)
                dist = sum(abs(a - b) for a, b in zip(t.net_down, t.net_up))
                self.assertGreater(dist, 120, f"Colors too close for {style} dark={is_dark}: {t.net_down} vs {t.net_up}")

        # Verify decimal SI formatting with <1 KB/s -> 0 KB/s, KB/s = 1000, MB/s = 1_000_000
        self.assertEqual(format_net_speed(999.0), "0 KB/s")
        self.assertEqual(format_net_speed(1000.0), "1 KB/s")
        self.assertEqual(format_net_speed(1_500_000.0), "1.5 MB/s")

        samples = _make_samples(
            n=31,
            dt=2.0,
            down_fn=lambda _i: 2_400_000.0,
            up_fn=lambda _i: 450_000.0,
        )
        img = render_system_sparkline("net", samples, 440, 150, style="xiaomi", is_dark=True, lang="vi")
        theme = _get_theme("xiaomi", True)

        def _count_color(rgb: tuple[int, int, int]) -> int:
            return sum(
                1
                for x in range(60, 420)
                for y in range(40, 130)
                if (lambda c: abs(c[0] - rgb[0]) + abs(c[1] - rgb[1]) + abs(c[2] - rgb[2]) < 75)(img.getpixel((x, y)))
            )

        self.assertGreater(_count_color(theme.net_down), 150)
        self.assertGreater(_count_color(theme.net_up), 150)

    def test_render_timing_under_50ms(self) -> None:
        samples = _make_samples(n=31, dt=2.0)
        # Warm font cache once
        render_system_sparkline("cpu", samples, 440, 150, style="aqua", is_dark=True, lang="vi")
        timings: dict[str, float] = {}
        for kind in VALID_KINDS:
            t0 = time.perf_counter()
            runs = 10
            for _ in range(runs):
                render_system_sparkline(kind, samples, 440, 150, style="aqua", is_dark=True, lang="vi")
            avg_ms = (time.perf_counter() - t0) * 1000.0 / runs
            timings[kind] = avg_ms
            self.assertLess(avg_ms, 50.0, f"{kind} render too slow: {avg_ms:.2f} ms")
        print(
            "  Render timings (440x150 @2xSS): "
            + ", ".join(f"{k}={v:.2f}ms" for k, v in timings.items())
        )

    def test_generate_composite_preview_png(self) -> None:
        samples_ok = _make_samples(n=31, dt=2.0, t0=1000.0)
        samples_gap: list[SystemSample] = []
        for i in range(11):
            t = 1000.0 + i * 2.0
            samples_gap.append(SystemSample(t, 52, 34 + (i % 5) * 6, 22, 620_000.0, 120_000.0))
        samples_gap.append(SystemSample(1028.0, 99, 99, 99, 9e6, 9e6, is_gap=True))
        for i in range(11):
            t = 1040.0 + i * 2.0
            samples_gap.append(SystemSample(t, 58, 48 + (i % 4) * 5, 36, 1_150_000.0, 240_000.0))
        samples_no_gpu = _make_samples(n=20, dt=3.0, gpu_fn=lambda _i: None)

        cw, ch = 430, 146
        pad = 16
        header = 34
        tiles = [
            ("RAM · aqua dark (VI)", render_system_sparkline("ram", samples_ok, cw, ch, "aqua", True, "vi")),
            ("CPU · xiaomi light (EN)", render_system_sparkline("cpu", samples_ok, cw, ch, "xiaomi", False, "en")),
            ("GPU · botanical dark (VI)", render_system_sparkline("gpu", samples_ok, cw, ch, "botanical", True, "vi")),
            ("NET ↓↑ · aqua dark (VI)", render_system_sparkline("net", samples_ok, cw, ch, "aqua", True, "vi")),
            ("CPU GAP · serif light (EN)", render_system_sparkline("cpu", samples_gap, cw, ch, "serif", False, "en")),
            ("GPU MISSING · pixel dark (VI)", render_system_sparkline("gpu", samples_no_gpu, cw, ch, "pixel", True, "vi", gpu_available=False)),
            ("NET ↓↑ · sans light (EN)", render_system_sparkline("net", samples_ok, cw, ch, "sans", False, "en")),
            ("NET EMPTY · aqua dark (VI)", render_system_sparkline("net", [], cw, ch, "aqua", True, "vi")),
        ]
        cols = 2
        rows = (len(tiles) + 1) // 2
        total_w = pad + cols * (cw + pad)
        total_h = header + pad + rows * (ch + 20 + pad)
        sheet = Image.new("RGB", (total_w, total_h), (24, 26, 31))
        d = ImageDraw.Draw(sheet)
        try:
            font = ImageFont.truetype(os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "segoeuib.ttf"), 14)
            f_sub = ImageFont.truetype(os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "segoeui.ttf"), 11)
        except Exception:
            font = ImageFont.load_default()
            f_sub = font
        d.text((pad, 10), "system_chart.py — 60s Sparkline Composite Preview (2× SS, mock data)", font=font, fill=(238, 241, 246))

        for idx, (label, im) in enumerate(tiles):
            r = idx // cols
            c = idx % cols
            x = pad + c * (cw + pad)
            y = header + pad + r * (ch + 20 + pad)
            d.text((x + 2, y), label, font=f_sub, fill=(176, 184, 196))
            sheet.paste(im, (x, y + 18))

        os.makedirs(os.path.dirname(PREVIEW_PATH), exist_ok=True)
        sheet.save(PREVIEW_PATH, format="PNG")
        self.assertTrue(os.path.exists(PREVIEW_PATH))
        self.assertGreater(os.path.getsize(PREVIEW_PATH), 10_000)


if __name__ == "__main__":
    unittest.main()
