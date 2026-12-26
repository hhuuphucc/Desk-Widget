"""Comprehensive tests, dark-fringe checks, benchmarks & preview sheet for icon_renderer.py."""

from __future__ import annotations

import os
import statistics
import tempfile
import time
import unittest

from PIL import Image, ImageDraw, ImageFont

import icon_renderer as ir

PREVIEW_PATH = os.path.join(
    tempfile.gettempdir(), "desk-widget-test-previews", "icon_engine_preview.png"
)

SIZES = (12, 14, 16, 20, 28, 48)
WEATHER_KINDS = ir.SUPPORTED_WEATHER_KINDS
STYLES = ir.SUPPORTED_STYLES
METRICS = ir.SUPPORTED_METRICS

STYLE_PALETTE_SAMPLES = {
    "aqua": {
        True: ("#85CED1", "#FF6257", "#0D191C", "#183A40", "#85CED1"),
        False: ("#147D86", "#D93F35", "#F1FAFA", "#D4F0F2", "#147D86"),
    },
    "pixel": {
        True: ("#CBBFFF", "#F2B8B5", "#141218", "#382C56", "#CBBFFF"),
        False: ("#6750A4", "#B3261E", "#F3EEF9", "#DFD2F6", "#6750A4"),
    },
    "xiaomi": {
        True: ("#FF6900", "#FF5A36", "#08090C", "#3D1F0D", "#FF7A1A"),
        False: ("#FF6900", "#FF3B30", "#F3F4F6", "#FFE7D6", "#FF6900"),
    },
    "botanical": {
        True: ("#69B3D6", "#D68F5E", "#0F171D", "#1D3748", "#69B3D6"),
        False: ("#2B6E90", "#B5673B", "#F6FAFC", "#D8EAF4", "#2B6E90"),
    },
    "serif": {
        True: ("#7E9BB8", "#C88D55", "#15171A", "#2A3846", "#7E9BB8"),
        False: ("#4E657A", "#A66A38", "#F7F7F5", "#DCE4EC", "#4E657A"),
    },
    "sans": {
        True: ("#E85B52", "#E85B52", "#1D1E1C", "#592622", "#D2D2CA"),
        False: ("#BD261E", "#BD261E", "#E6E6E2", "#ECC2BD", "#3C3C38"),
    },
}


def _get_data(im: Image.Image):
    return im.get_flattened_data() if hasattr(im, "get_flattened_data") else im.getdata()


def _intermediate_alpha_count(im: Image.Image) -> int:
    return sum(1 for a in _get_data(im.getchannel("A")) if 0 < a < 255)


def _nonzero_alpha_count(im: Image.Image) -> int:
    return sum(1 for a in _get_data(im.getchannel("A")) if a > 0)


def _load_label_font(size: int) -> ImageFont.ImageFont:
    for path in (
        r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\arial.ttf",
    ):
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _load_bold_font(size: int) -> ImageFont.ImageFont:
    for path in (
        r"C:\Windows\Fonts\segoeuib.ttf",
        r"C:\Windows\Fonts\arialbd.ttf",
    ):
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
    return _load_label_font(size)


def _generate_preview_sheet(out_path: str) -> str:
    """Render a crisp Light & Dark comparison sheet: 14px native + 6x zoomed."""
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    zoom = 6
    native_sz = 14
    zoom_sz = native_sz * zoom  # 84 px

    f_title = _load_bold_font(18)
    f_sec = _load_bold_font(13)
    f_lbl = _load_label_font(11)

    pad = 22
    col_w = 104
    cols = max(len(WEATHER_KINDS), len(METRICS))  # 8
    panel_w = pad * 2 + 120 + cols * col_w
    section_row_h = 122

    # 2 themes stacked vertically (Dark top, Light bottom)
    # Each theme has 3 rows: Weather icons (aqua), Metric icons, Glyphs/Arrows/Info
    # Plus 1 bonus row showing all 6 styles for moon/partly_night/sun
    per_theme_h = 40 + section_row_h * 4 + 14
    total_w = panel_w + pad * 2
    total_h = 66 + per_theme_h * 2 + pad * 2

    canvas = Image.new("RGB", (total_w, total_h), "#E8ECF1")
    draw = ImageDraw.Draw(canvas)
    draw.text(
        (pad, 16),
        "icon_renderer.py — 6x Supersampled Pre-multiplied RGBa LANCZOS Preview (14px native + 6x zoom)",
        font=f_title,
        fill="#18202B",
    )
    draw.text(
        (pad, 40),
        "Zero opaque cutouts • True crescent polygons • Round end-caps • Pixel-snapped orthogonal strokes • Zero dark halos",
        font=f_lbl,
        fill="#4D5A6B",
    )

    def _draw_checker_tile(px: int, py: int, sz: int, c_a: str, c_b: str) -> None:
        step = max(6, sz // 12)
        for yy in range(0, sz, step):
            for xx in range(0, sz, step):
                fill = c_a if ((xx // step) + (yy // step)) % 2 == 0 else c_b
                draw.rectangle((px + xx, py + yy, min(px + sz, px + xx + step), min(py + sz, py + yy + step)), fill=fill)

    def _stamp_cell(cx0: int, ry0: int, label: str, icon_im: Image.Image, tile_bg: str, fg_txt: str, sub_bg: str) -> None:
        # Label
        draw.text((cx0 + 6, ry0), label, font=f_lbl, fill=fg_txt)
        # Zoomed box
        zx, zy = cx0 + 4, ry0 + 17
        draw.rounded_rectangle((zx - 2, zy - 2, zx + zoom_sz + 2, zy + zoom_sz + 2), radius=8, fill=tile_bg, outline=sub_bg, width=1)
        big = icon_im.resize((zoom_sz, zoom_sz), Image.Resampling.NEAREST)
        ir.composite_icon(canvas, big, zx, zy)
        # 14px native preview badge to the bottom-right corner
        nx, ny = zx + zoom_sz - native_sz - 1, zy + zoom_sz - native_sz - 1
        draw.rectangle((nx - 2, ny - 2, nx + native_sz + 2, ny + native_sz + 2), fill=tile_bg, outline=sub_bg, width=1)
        ir.composite_icon(canvas, icon_im, nx, ny)
        # Tiny native copy below label row on right edge of tile
        draw.text((cx0 + 6, zy + zoom_sz + 4), "14px ↑", font=f_lbl, fill=fg_txt)

    y_cur = 66
    for is_dark in (True, False):
        panel_bg = "#14161A" if is_dark else "#F6F8FB"
        tile_bg = "#1E2228" if is_dark else "#FFFFFF"
        border_c = "#2D333E" if is_dark else "#CBD5E1"
        sub_bg = "#353C48" if is_dark else "#DCE4EE"
        fg_txt = "#E8EEF5" if is_dark else "#1E293B"
        muted_txt = "#9AA6B8" if is_dark else "#556478"
        icon_fg = "#EDF2F7" if is_dark else "#243242"

        draw.rounded_rectangle((pad, y_cur, pad + panel_w, y_cur + per_theme_h), radius=14, fill=panel_bg, outline=border_c, width=1)
        mode_lbl = "DARK THEME" if is_dark else "LIGHT THEME"
        draw.text((pad + 18, y_cur + 12), f"{mode_lbl} — Native 14px (corner inset) + 6x Nearest Zoom", font=f_sec, fill=fg_txt)

        ry = y_cur + 38
        # Row 1: Weather icons (aqua)
        draw.text((pad + 18, ry + 48), "Weather\n(aqua)", font=f_sec, fill=muted_txt)
        for i, k in enumerate(WEATHER_KINDS):
            im = ir.render_weather_icon_rgba(k, native_sz, style="aqua", is_dark=is_dark)
            _stamp_cell(pad + 124 + i * col_w, ry, k, im, tile_bg, fg_txt, sub_bg)

        # Row 2: Weather icons across all 6 styles (alternating sun / moon / partly_night / storm)
        ry += section_row_h
        draw.text((pad + 18, ry + 44), "6 Styles\n(moon /\npartly_nt)", font=f_sec, fill=muted_txt)
        for i, st in enumerate(STYLES):
            kind = "moon" if i < 6 else "sun"
            im = ir.render_weather_icon_rgba(kind, native_sz, style=st, is_dark=is_dark)
            _stamp_cell(pad + 124 + i * col_w, ry, f"{st}", im, tile_bg, fg_txt, sub_bg)
        # 7th & 8th slots: bright white icon on white & dimmed aqua rain
        im_dim = ir.render_weather_icon_rgba("rain", native_sz, style="aqua", is_dark=is_dark, dimmed=True)
        _stamp_cell(pad + 124 + 6 * col_w, ry, "rain dim", im_dim, tile_bg, fg_txt, sub_bg)
        im_wh = ir.render_weather_icon_rgba("cloud", native_sz, style="aqua", is_dark=True, colors=("#FFFFFF", "#FFFFFF", "#FFFFFF", "#FFFFFF"))
        _stamp_cell(pad + 124 + 7 * col_w, ry, "wht/wht", im_wh, "#FFFFFF", fg_txt, "#CBD5E1")

        # Row 3: Section glyphs + Net arrows + Info icons
        ry += section_row_h
        draw.text((pad + 18, ry + 42), "Glyphs,\nArrows\n& Info", font=f_sec, fill=muted_txt)
        col_i = 0
        for st in ("aqua", "xiaomi", "pixel", "sans"):
            acc, warn, paper, ev_bg, b_cpu = STYLE_PALETTE_SAMPLES[st][is_dark]
            im = ir.render_section_glyph_rgba(native_sz, st, is_dark, acc, warn, paper, ev_bg, b_cpu)
            _stamp_cell(pad + 124 + col_i * col_w, ry, f"glyph:{st}", im, tile_bg, fg_txt, sub_bg)
            col_i += 1
        acc, warn, paper, ev_bg, b_cpu = STYLE_PALETTE_SAMPLES["serif"][is_dark]
        im = ir.render_section_glyph_rgba(native_sz, "serif", is_dark, acc, warn, paper, ev_bg, b_cpu)
        _stamp_cell(pad + 124 + col_i * col_w, ry, "glyph:serif", im, tile_bg, fg_txt, sub_bg)
        col_i += 1
        im_dn = ir.render_net_arrow_rgba("down", native_sz, "#30D158" if is_dark else "#15803D")
        _stamp_cell(pad + 124 + col_i * col_w, ry, "net:down", im_dn, tile_bg, fg_txt, sub_bg)
        col_i += 1
        im_up = ir.render_net_arrow_rgba("up", native_sz, "#0A84FF" if is_dark else "#0066CC")
        _stamp_cell(pad + 124 + col_i * col_w, ry, "net:up", im_up, tile_bg, fg_txt, sub_bg)
        col_i += 1
        im_info = ir.render_info_icon_rgba(native_sz, icon_fg, hover=True)
        _stamp_cell(pad + 124 + col_i * col_w, ry, "info:hover", im_info, tile_bg, fg_txt, sub_bg)

        # Row 4: All 8 Metric icons
        ry += section_row_h
        draw.text((pad + 18, ry + 48), "Metrics\n(8 icons)", font=f_sec, fill=muted_txt)
        for i, m in enumerate(METRICS):
            im = ir.render_metric_icon_rgba(m, native_sz, icon_fg)
            _stamp_cell(pad + 124 + i * col_w, ry, m, im, tile_bg, fg_txt, sub_bg)

        y_cur += per_theme_h + pad

    canvas.save(out_path, format="PNG")
    return out_path


class TestIconRenderer(unittest.TestCase):
    def setUp(self) -> None:
        ir.clear_icon_cache()

    def test_supersample_min_canvas_64(self) -> None:
        for sz in (1, 6, 8, 10, 12, 14, 16, 20, 28, 48):
            ss, canvas_px = ir._effective_scale(sz)
            self.assertGreaterEqual(ss, 6, f"size={sz} ss={ss} < 6")
            self.assertGreaterEqual(canvas_px, 64, f"size={sz} canvas={canvas_px} < 64")
            self.assertEqual(canvas_px, sz * ss)

    def test_weather_icons_all_combos_and_antialiasing(self) -> None:
        checked = 0
        for style in STYLES:
            for is_dark in (True, False):
                for kind in WEATHER_KINDS:
                    for sz in SIZES:
                        im = ir.render_weather_icon_rgba(kind, sz, style=style, is_dark=is_dark)
                        self.assertEqual(im.mode, "RGBA")
                        self.assertEqual(im.size, (sz, sz))
                        mid = _intermediate_alpha_count(im)
                        nz = _nonzero_alpha_count(im)
                        self.assertGreater(nz, 0, f"Empty icon: {kind} {sz} {style} {is_dark}")
                        self.assertGreater(
                            mid,
                            0,
                            f"Binary alpha detected (no AA): {kind} {sz} {style} {is_dark}",
                        )
                        checked += 1
        self.assertEqual(checked, len(STYLES) * 2 * len(WEATHER_KINDS) * len(SIZES))

    def test_weather_icon_dimmed_and_color_override(self) -> None:
        base = ir.render_weather_icon_rgba("rain", 20, style="aqua", is_dark=True, dimmed=False)
        dim = ir.render_weather_icon_rgba("rain", 20, style="aqua", is_dark=True, dimmed=True)
        self.assertNotEqual(base.tobytes(), dim.tobytes())

        ov = ir.render_weather_icon_rgba(
            "sun",
            24,
            style="aqua",
            is_dark=True,
            colors=("#FF00AA", "#FFFFFF", "#00FFFF", "#0088FF"),
        )
        # Center pixel must reflect override color (#FF00AA)
        r, g, b, a = ov.getpixel((12, 12))
        self.assertGreater(a, 240)
        self.assertGreater(r, 230)
        self.assertLess(g, 25)
        self.assertGreater(b, 150)

    def test_zero_dark_fringing_white_and_yellow_on_white(self) -> None:
        # Bright pure white icon composited over pure white RGB background must NEVER dip dark!
        for kind in ("sun", "moon", "partly", "partly_night", "cloud", "rain", "storm"):
            for sz in (12, 14, 20, 48):
                bg = Image.new("RGB", (sz + 8, sz + 8), (255, 255, 255))
                white_ic = ir.render_weather_icon_rgba(
                    kind,
                    sz,
                    style="aqua",
                    is_dark=True,
                    colors=("#FFFFFF", "#FFFFFF", "#FFFFFF", "#FFFFFF"),
                )
                ir.composite_icon(bg, white_ic, 4, 4)
                min_rgb = min(min(px) for px in _get_data(bg))
                self.assertGreaterEqual(
                    min_rgb,
                    250,
                    f"Dark fringe detected for white {kind}@{sz} on white bg: min_rgb={min_rgb}",
                )

                # Bright yellow (#FFE042) over pure white (#FFFFFF):
                # valid convex blend stays R>=250, G>=219, B>=61 everywhere
                bg_y = Image.new("RGB", (sz + 8, sz + 8), (255, 255, 255))
                yel_ic = ir.render_weather_icon_rgba(
                    kind,
                    sz,
                    style="aqua",
                    is_dark=True,
                    colors=("#FFE042", "#FFE042", "#FFE042", "#FFE042"),
                )
                ir.composite_icon(bg_y, yel_ic, 4, 4)
                rs, gs, bs = zip(*_get_data(bg_y))
                self.assertGreaterEqual(min(rs), 250, f"Yellow R fringe {kind}@{sz}: min_r={min(rs)}")
                self.assertGreaterEqual(min(gs), 219, f"Yellow G fringe {kind}@{sz}: min_g={min(gs)}")
                self.assertGreaterEqual(min(bs), 61, f"Yellow B fringe {kind}@{sz}: min_b={min(bs)}")

        # Also check white info / metric / arrow icons over white RGB background
        for im in (
            ir.render_info_icon_rgba(16, "#FFFFFF", hover=False),
            ir.render_net_arrow_rgba("up", 14, "#FFFFFF"),
            ir.render_net_arrow_rgba("down", 14, "#FFFFFF"),
            *[ir.render_metric_icon_rgba(m, 18, "#FFFFFF") for m in METRICS],
        ):
            bg = Image.new("RGB", (im.width + 6, im.height + 6), (255, 255, 255))
            ir.composite_icon(bg, im, 3, 3)
            min_rgb = min(min(px) for px in _get_data(bg))
            self.assertGreaterEqual(min_rgb, 250, f"Dark fringe on non-weather white icon: min_rgb={min_rgb}")

    def test_section_glyphs_all_styles(self) -> None:
        for style in STYLES:
            for is_dark in (True, False):
                acc, warn, paper, ev_bg, b_cpu = STYLE_PALETTE_SAMPLES[style][is_dark]
                for sz in (12, 14, 20, 28):
                    im = ir.render_section_glyph_rgba(sz, style, is_dark, acc, warn, paper, ev_bg, b_cpu)
                    self.assertEqual(im.mode, "RGBA")
                    self.assertEqual(im.size, (sz, sz))
                    self.assertGreater(_intermediate_alpha_count(im), 0, f"Binary glyph {style} {is_dark} {sz}")
                    # Verify sans chip hollow center is truly transparent (not opaque paper stamp!)
                    if style == "sans":
                        cx, cy = sz // 2, sz // 2
                        self.assertLess(im.getpixel((cx, cy))[3], 40, "sans chip center should be transparent")
                    # Verify serif/botanical dark crescent moon cutout is truly carved out (not a filled oval!)
                    if style in ("serif", "botanical") and is_dark and sz >= 20:
                        self.assertLess(
                            im.getpixel((int(round(sz * 0.60)), int(round(sz * 0.42))))[3],
                            40,
                            f"{style} dark crescent cutout must be transparent at {sz}px",
                        )

    def test_net_arrows_up_vs_down(self) -> None:
        for sz in (10, 12, 14, 20):
            up = ir.render_net_arrow_rgba("up", sz, "#0A84FF")
            dn = ir.render_net_arrow_rgba("down", sz, "#30D158")
            self.assertEqual(up.size, (sz, sz))
            self.assertEqual(dn.size, (sz, sz))
            self.assertEqual(up.mode, "RGBA")
            self.assertEqual(dn.mode, "RGBA")
            self.assertNotEqual(up.tobytes(), dn.tobytes())
            # Up arrow must have more coverage in top half; down arrow in bottom half
            mid = sz // 2
            up_top = sum(_get_data(up.crop((0, 0, sz, mid)).getchannel("A")))
            up_bot = sum(_get_data(up.crop((0, sz - mid, sz, sz)).getchannel("A")))
            dn_top = sum(_get_data(dn.crop((0, 0, sz, mid)).getchannel("A")))
            dn_bot = sum(_get_data(dn.crop((0, sz - mid, sz, sz)).getchannel("A")))
            self.assertGreater(up_top, up_bot, f"up arrow not pointing up at {sz}px")
            self.assertGreater(dn_bot, dn_top, f"down arrow not pointing down at {sz}px")
            self.assertGreater(_intermediate_alpha_count(up), 0)
            self.assertGreater(_intermediate_alpha_count(dn), 0)

    def test_info_icon_hover_and_bg(self) -> None:
        idle = ir.render_info_icon_rgba(16, "#FFFFFF", hover=False)
        hov = ir.render_info_icon_rgba(16, "#FFFFFF", hover=True)
        tinted = ir.render_info_icon_rgba(16, "#1E293B", bg_color="#DCEEFF", hover=False)
        for im in (idle, hov, tinted):
            self.assertEqual(im.mode, "RGBA")
            self.assertEqual(im.size, (16, 16))
            self.assertGreater(_intermediate_alpha_count(im), 0)
        # Hover must add subtle interior fill -> strictly more total alpha
        self.assertGreater(
            sum(_get_data(hov.getchannel("A"))),
            sum(_get_data(idle.getchannel("A"))),
        )
        self.assertGreater(
            sum(_get_data(tinted.getchannel("A"))),
            sum(_get_data(idle.getchannel("A"))),
        )

    def test_metric_icons_all_8(self) -> None:
        seen_hashes = set()
        for metric in METRICS:
            for sz in (12, 14, 18, 28):
                im = ir.render_metric_icon_rgba(metric, sz, "#E8EEF5")
                self.assertEqual(im.mode, "RGBA")
                self.assertEqual(im.size, (sz, sz))
                self.assertGreater(_intermediate_alpha_count(im), 0, f"Binary metric {metric}@{sz}")
            seen_hashes.add(ir.render_metric_icon_rgba(metric, 18, "#E8EEF5").tobytes())
        # All 8 metric icons must be visually distinct
        self.assertEqual(len(seen_hashes), len(METRICS))

    def test_composite_icon_modes_and_bounds(self) -> None:
        ic = ir.render_weather_icon_rgba("sun", 16, style="aqua", is_dark=True)

        # 1. RGBA target
        t_rgba = Image.new("RGBA", (32, 32), (20, 30, 40, 255))
        ir.composite_icon(t_rgba, ic, 8, 8)
        self.assertNotEqual(t_rgba.getpixel((16, 16)), (20, 30, 40, 255))

        # 2. RGB target
        t_rgb = Image.new("RGB", (32, 32), (20, 30, 40))
        ir.composite_icon(t_rgb, ic, 8, 8)
        self.assertNotEqual(t_rgb.getpixel((16, 16)), (20, 30, 40))

        # 3. Partial out-of-bounds (all 4 corners) — must never raise and must leave visible part
        before = t_rgba.copy()
        for cx, cy in ((-8, -8), (24, -8), (-8, 24), (24, 24)):
            t_edge = Image.new("RGBA", (32, 32), (0, 0, 0, 255))
            ir.composite_icon(t_edge, ic, cx, cy)
            self.assertNotEqual(t_edge.tobytes(), Image.new("RGBA", (32, 32), (0, 0, 0, 255)).tobytes())
        # Confirm cached icon wasn't mutated
        self.assertIs(ic, ir.render_weather_icon_rgba("sun", 16, style="aqua", is_dark=True))

        # 4. Completely out-of-bounds — no-op, never raises
        t_oob = before.copy()
        ir.composite_icon(t_oob, ic, -100, -100)
        ir.composite_icon(t_oob, ic, 500, 500)
        ir.composite_icon(t_oob, ic, 0, 500)
        self.assertEqual(t_oob.tobytes(), before.tobytes())

    def test_cache_identity_and_benchmark(self) -> None:
        # Uncached timing across 12 distinct weather icons
        ir.clear_icon_cache()
        uncached_ms = []
        for kind in WEATHER_KINDS:
            for sz in (14, 20):
                t0 = time.perf_counter()
                ir.render_weather_icon_rgba(kind, sz, style="aqua", is_dark=True)
                uncached_ms.append((time.perf_counter() - t0) * 1000.0)

        # Cache identity check
        a = ir.render_weather_icon_rgba("moon", 14, style="aqua", is_dark=True)
        b = ir.render_weather_icon_rgba("moon", 14, style="aqua", is_dark=True)
        self.assertIs(a, b)

        # Cached timing (500 iterations)
        cached_ms = []
        for _ in range(500):
            t0 = time.perf_counter()
            ir.render_weather_icon_rgba("moon", 14, style="aqua", is_dark=True)
            cached_ms.append((time.perf_counter() - t0) * 1000.0)

        med_uncached = statistics.median(uncached_ms)
        p95_uncached = sorted(uncached_ms)[int(len(uncached_ms) * 0.95)]
        med_cached = statistics.median(cached_ms)
        p95_cached = sorted(cached_ms)[int(len(cached_ms) * 0.95)]
        print(
            f"\n[BENCH] icon_renderer weather 14/20px: "
            f"uncached median={med_uncached:.3f} ms (p95={p95_uncached:.3f} ms) | "
            f"cached median={med_cached:.5f} ms (p95={p95_cached:.5f} ms)"
        )
        self.assertLess(med_cached, 0.05, f"Cached median {med_cached:.5f} ms >= 0.05 ms")

        # Also measure composite_icon cost on RGB target
        tgt = Image.new("RGB", (64, 64), (24, 28, 34))
        comp_ms = []
        for _ in range(500):
            t0 = time.perf_counter()
            ir.composite_icon(tgt, a, 12, 12)
            comp_ms.append((time.perf_counter() - t0) * 1000.0)
        med_comp = statistics.median(comp_ms)
        print(f"[BENCH] composite_icon RGB 14px: median={med_comp:.5f} ms")

    def test_generate_preview_screenshot(self) -> None:
        path = _generate_preview_sheet(PREVIEW_PATH)
        self.assertTrue(os.path.exists(path))
        with Image.open(path) as im:
            self.assertGreater(im.width, 800)
            self.assertGreater(im.height, 900)
        print(f"\nScreenshot: {path} | 14px native + 6x zoom grid (weather, 6 styles, glyphs, arrows, info, 8 metrics, Light & Dark)")


if __name__ == "__main__":
    unittest.main()
