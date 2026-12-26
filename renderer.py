"""Classic Paper Serif & Minimal E-Ink Sans Dashboard Renderer."""

from __future__ import annotations

import calendar as pycal
from collections import OrderedDict
import ctypes
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import math
import os
import random
import subprocess
import sys
from typing import Any
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from calendar_client import (
    DEFAULT_CALENDAR_COLORS,
    EN_WEEKDAYS,
    LOCAL_CALENDAR_ID,
    CalendarSummary,
    VN_WEEKDAYS,
    extract_meeting_links,
    format_event_time,
    normalize_color_hex,
)
from icon_renderer import (
    composite_icon,
    render_net_arrow_rgba,
    render_section_glyph_rgba,
    render_weather_icon_rgba,
)
from lunar_vi import solar_to_lunar
from system_client import SystemStats, format_net_speed
from weather_client import (
    WeatherData,
    day_abbr_for_lang,
    format_city_name,
    select_weather_alert_badge,
    weather_desc_for_lang,
)


RESOURCE_DIR = str(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))))
ASSETS_DIR = os.path.join(RESOURCE_DIR, "assets")


def convert_temp(temp_c: float | int, unit: str = "C") -> int:
    u = (unit or "C").strip().upper()
    if u == "F":
        return int(round(float(temp_c) * 9.0 / 5.0 + 32.0))
    return int(round(float(temp_c)))


def format_temp(temp_c: float | int, unit: str = "C", with_unit: bool = True) -> str:
    u = "F" if (unit or "C").strip().upper() == "F" else "C"
    val = convert_temp(temp_c, u)
    return f"{val}°{u}" if with_unit else f"{val}°"


@dataclass(frozen=True)
class ThemePalette:
    is_dark: bool
    style: str
    bezel: str
    bezel_border: str
    bezel_shadow: str
    paper: str
    ink: str
    muted: str
    out_month: str
    track: str
    fill: str
    accent: str
    accent_dark: str
    warn: str
    event_bg: str
    selected_bg: str
    today_bg: str
    btn_bg: str
    border_muted: str
    pill: str
    divider_soft: str
    card_border: str


MINIMAL_SANS_LIGHT = ThemePalette(
    is_dark=False,
    style="sans",
    bezel="#F5F5F2",
    bezel_border="#C8C8C2",
    bezel_shadow="#AEAEA8",
    paper="#E6E6E2",
    ink="#181818",
    muted="#555552",
    out_month="#9C9C96",
    track="#D0D0CA",
    fill="#3C3C38",
    accent="#BD261E",
    accent_dark="#8C1913",
    warn="#BD261E",
    event_bg="#ECC2BD",
    selected_bg="#D4D4CE",
    today_bg="#DDDCD6",
    btn_bg="#DEDED8",
    border_muted="#A8A8A2",
    pill="#DCDCD6",
    divider_soft="#B2B2AC",
    card_border="#B2B2AC",
)

MINIMAL_SANS_DARK = ThemePalette(
    is_dark=True,
    style="sans",
    bezel="#282926",
    bezel_border="#454742",
    bezel_shadow="#141513",
    paper="#1D1E1C",
    ink="#ECECE7",
    muted="#A2A29B",
    out_month="#5E6059",
    track="#2E302C",
    fill="#D2D2CA",
    accent="#E85B52",
    accent_dark="#FFD6D2",
    warn="#E85B52",
    event_bg="#592622",
    selected_bg="#343632",
    today_bg="#2B2D29",
    btn_bg="#2B2D29",
    border_muted="#4B4D47",
    pill="#353732",
    divider_soft="#3E403B",
    card_border="#3E403B",
)

PAPER_SERIF_LIGHT = ThemePalette(
    is_dark=False,
    style="serif",
    bezel="#EFEFE9",
    bezel_border="#CFD4D9",
    bezel_shadow="#B8BFC6",
    paper="#F7F7F5",
    ink="#181B20",
    muted="#4C5560",
    out_month="#9AA3AD",
    track="#E4E7EB",
    fill="#4E657A",
    accent="#4E657A",
    accent_dark="#22364A",
    warn="#A66A38",
    event_bg="#DCE4EC",
    selected_bg="#CFD9E3",
    today_bg="#EAECEF",
    btn_bg="#ECEFF2",
    border_muted="#B7C0C9",
    pill="#DCE4EC",
    divider_soft="#C6CDD4",
    card_border="#CFD5DC",
)

PAPER_SERIF_DARK = ThemePalette(
    is_dark=True,
    style="serif",
    bezel="#1E2125",
    bezel_border="#343940",
    bezel_shadow="#0E1012",
    paper="#15171A",
    ink="#ECEFF4",
    muted="#A8B2BE",
    out_month="#575F69",
    track="#24282E",
    fill="#7E9BB8",
    accent="#7E9BB8",
    accent_dark="#DCE7F3",
    warn="#C88D55",
    event_bg="#2A3846",
    selected_bg="#354657",
    today_bg="#22272D",
    btn_bg="#23272D",
    border_muted="#3E454E",
    pill="#2A3846",
    divider_soft="#353B43",
    card_border="#2E333A",
)

# Backwards-compatible aliases
LIGHT_ESL = MINIMAL_SANS_LIGHT
DARK_ESL = MINIMAL_SANS_DARK
BOTANICAL_LIGHT = ThemePalette(
    is_dark=False,
    style="botanical",
    bezel="#EDF3F7",
    bezel_border="#C0D3DF",
    bezel_shadow="#A8BDCB",
    paper="#F6FAFC",
    ink="#18242C",
    muted="#496170",
    out_month="#7A909E",
    track="#DCE7EE",
    fill="#2B6E90",
    accent="#2B6E90",
    accent_dark="#173E54",
    warn="#B5673B",
    event_bg="#D8EAF4",
    selected_bg="#C5DFEE",
    today_bg="#E4F0F7",
    btn_bg="#E8F1F6",
    border_muted="#B7CBD8",
    pill="#D8EAF4",
    divider_soft="#D2E0E9",
    card_border="#C2D4E0",
)
BOTANICAL_DARK = ThemePalette(
    is_dark=True,
    style="botanical",
    bezel="#141D24",
    bezel_border="#2B3B48",
    bezel_shadow="#070C10",
    paper="#0F171D",
    ink="#E8F1F6",
    muted="#9FB4C2",
    out_month="#657B8A",
    track="#1F2D37",
    fill="#69B3D6",
    accent="#69B3D6",
    accent_dark="#D8EAF4",
    warn="#D68F5E",
    event_bg="#1D3748",
    selected_bg="#27485D",
    today_bg="#1B2B36",
    btn_bg="#1C2832",
    border_muted="#354857",
    pill="#1D3748",
    divider_soft="#23313D",
    card_border="#2C3D4B",
)

# Modern Desktop Widget Presets (landscape Bento desktop cards for Windows)
# PANTONE 14-4812 TCX — Aqua Splash (#85CED1, RGB 133, 206, 209)
AQUA_LIGHT = ThemePalette(
    is_dark=False,
    style="aqua",
    bezel="#E8F5F6",
    bezel_border="#C2DFE2",
    bezel_shadow="#A3C7CB",
    paper="#F1FAFA",
    ink="#0E2A30",
    muted="#3B626B",
    out_month="#86A6AC",
    track="#D5EAEC",
    fill="#85CED1",
    accent="#147D86",
    accent_dark="#0B4F55",
    warn="#D93F35",
    event_bg="#D4F0F2",
    selected_bg="#BCE6E9",
    today_bg="#E2F4F5",
    btn_bg="#E3F2F3",
    border_muted="#B3D4D8",
    pill="#D4F0F2",
    divider_soft="#CBE3E6",
    card_border="#C0DCE0",
)

AQUA_DARK = ThemePalette(
    is_dark=True,
    style="aqua",
    bezel="#0D191C",
    bezel_border="#243E44",
    bezel_shadow="#050B0D",
    paper="#0D191C",
    ink="#ECF9FA",
    muted="#92B8BE",
    out_month="#547076",
    track="#1F3439",
    fill="#85CED1",
    accent="#85CED1",
    accent_dark="#D6F4F5",
    warn="#FF6257",
    event_bg="#183A40",
    selected_bg="#214E55",
    today_bg="#163338",
    btn_bg="#1A2F34",
    border_muted="#2E4E55",
    pill="#183A40",
    divider_soft="#20373C",
    card_border="#264147",
)

PIXEL_LIGHT = ThemePalette(
    is_dark=False,
    style="pixel",
    bezel="#F3EEF9",
    bezel_border="#D8CCE8",
    bezel_shadow="#B8AAD0",
    paper="#F3EEF9",
    ink="#1D1B20",
    muted="#49454F",
    out_month="#9C95A3",
    track="#D7CFE5",
    fill="#6750A4",
    accent="#6750A4",
    accent_dark="#21005D",
    warn="#B3261E",
    event_bg="#DFD2F6",
    selected_bg="#EADDFF",
    today_bg="#F3E5F5",
    btn_bg="#E4DCF2",
    border_muted="#C8BBE0",
    pill="#EADDFF",
    divider_soft="#D5CBE6",
    card_border="#CEC1E2",
)

PIXEL_DARK = ThemePalette(
    is_dark=True,
    style="pixel",
    bezel="#141218",
    bezel_border="#3B3842",
    bezel_shadow="#070609",
    paper="#141218",
    ink="#E6E0E9",
    muted="#CAC4D0",
    out_month="#686270",
    track="#322E3D",
    fill="#CBBFFF",
    accent="#CBBFFF",
    accent_dark="#EADDFF",
    warn="#F2B8B5",
    event_bg="#382C56",
    selected_bg="#4F378B",
    today_bg="#2B243C",
    btn_bg="#2B2930",
    border_muted="#49454F",
    pill="#4F378B",
    divider_soft="#363240",
    card_border="#3B3842",
)

XIAOMI_LIGHT = ThemePalette(
    is_dark=False,
    style="xiaomi",
    bezel="#F3F4F6",
    bezel_border="#DCE0E6",
    bezel_shadow="#B8BEC9",
    paper="#F3F4F6",
    ink="#191C22",
    muted="#505662",
    out_month="#9CA3B0",
    track="#E5E8EE",
    fill="#FF6900",
    accent="#FF6900",
    accent_dark="#9E3B00",
    warn="#FF3B30",
    event_bg="#FFE7D6",
    selected_bg="#FFD7BA",
    today_bg="#FFF1E6",
    btn_bg="#EEF0F4",
    border_muted="#D4D8E0",
    pill="#FFE8D6",
    divider_soft="#E2E5EB",
    card_border="#D4D9E2",
)

XIAOMI_DARK = ThemePalette(
    is_dark=True,
    style="xiaomi",
    bezel="#08090C",
    bezel_border="#282D3A",
    bezel_shadow="#020305",
    paper="#08090C",
    ink="#F4F6FA",
    muted="#A5AEBF",
    out_month="#5A6375",
    track="#222733",
    fill="#FF6900",
    accent="#FF6900",
    accent_dark="#FFD4B3",
    warn="#FF5A36",
    event_bg="#3D1F0D",
    selected_bg="#592D12",
    today_bg="#2A190E",
    btn_bg="#1F242E",
    border_muted="#323948",
    pill="#4A240A",
    divider_soft="#242936",
    card_border="#282D3A",
)


def _is_paper(th: ThemePalette) -> bool:
    return th.style in ("serif", "botanical")


def is_modern_desktop_style(style_or_theme: str | ThemePalette) -> bool:
    st = style_or_theme.style if isinstance(style_or_theme, ThemePalette) else str(style_or_theme or "")
    return st.strip().lower() in ("aqua", "pixel", "xiaomi")


def _modern_card_spec(th: ThemePalette) -> dict:
    """Visual geometry & distinct Bento module palettes per desktop style."""
    if th.style == "aqua":
        c = "#152529" if th.is_dark else "#FFFFFF"
        b = "#264147" if th.is_dark else "#C5E2E5"
        return {
            "outer_r": 18,
            "inner_r": 12,
            "bento_sys": c,
            "bento_wx": c,
            "bento_cal": c,
            "bento_border": b,
            "bar_ram": "#4CD4A8" if th.is_dark else "#2E9D76",
            "bar_cpu": "#85CED1" if th.is_dark else "#147D86",
            "bar_gpu": "#6BAEF0" if th.is_dark else "#3B82C4",
            "bar_high": "#FF6257" if th.is_dark else "#D93F35",
            "today_fill": "#85CED1" if th.is_dark else "#147D86",
        }
    if th.style == "xiaomi":
        c = "#151821" if th.is_dark else "#FFFFFF"
        b = "#262B38" if th.is_dark else "#E0E4EC"
        return {
            "outer_r": 16,
            "inner_r": 13,
            "bento_sys": c,
            "bento_wx": c,
            "bento_cal": c,
            "bento_border": b,
            "bar_ram": "#26C6DA" if th.is_dark else "#00A8E8",
            "bar_cpu": "#FF7A1A" if th.is_dark else "#FF6900",
            "bar_gpu": "#00D69F" if th.is_dark else "#00B578",
            "bar_high": "#FF5A36" if th.is_dark else "#E63B1E",
            "today_fill": "#FF6900",
        }
    # pixel (Material You expressive multi-pastel containers)
    return {
        "outer_r": 20,
        "inner_r": 15,
        "bento_sys": "#1B2821" if th.is_dark else "#E2F1E8",
        "bento_wx": "#2C2018" if th.is_dark else "#FCECE0",
        "bento_cal": "#211C30" if th.is_dark else "#EBE4F8",
        "bento_border": "#363242" if th.is_dark else "#D8CEE8",
        "bar_ram": "#76D8A4" if th.is_dark else "#1E7B55",
        "bar_cpu": "#CBBFFF" if th.is_dark else "#6750A4",
        "bar_gpu": "#FFB685" if th.is_dark else "#C2591A",
        "bar_high": "#F2B8B5" if th.is_dark else "#B3261E",
        "today_fill": "#6750A4" if not th.is_dark else "#8C6DE8",
    }

SCREEN_W = 480
SCREEN_H = 224

_EMBLEM_CACHE_MAX = 2
_CIRCLE_LOGO_CACHE_MAX = 4
_PAPER_CACHE_MAX = 2

_EMBLEM_CACHE: OrderedDict[tuple[str, int, int], Image.Image] = OrderedDict()
_CIRCLE_LOGO_CACHE: OrderedDict[tuple[str, int, int, str], Image.Image] = OrderedDict()
_PAPER_CACHE: OrderedDict[tuple[int, int, bool], Image.Image] = OrderedDict()


def _lru_cache_put(cache: OrderedDict, key: Any, value: Image.Image, maxsize: int) -> None:
    """Store an image in a bounded OrderedDict LRU cache, closing evicted buffers."""
    if key in cache:
        old = cache.pop(key)
        if old is not value and isinstance(old, Image.Image):
            try:
                old.close()
            except Exception:
                pass
    cache[key] = value
    cache.move_to_end(key)
    while len(cache) > maxsize:
        _, evicted = cache.popitem(last=False)
        if isinstance(evicted, Image.Image):
            try:
                evicted.close()
            except Exception:
                pass


def _load_image_capped(path: str, max_dim: int) -> Image.Image | None:
    """Load an image capped to <= max_dim before RGBA conversion/transpose to avoid 4K RAM spikes."""
    cap = max(32, int(max_dim))
    try:
        with Image.open(path) as raw:
            orient = 1
            try:
                exif = raw.getexif()
                if exif:
                    orient = int(exif.get(274, 1) or 1)
            except Exception:
                orient = 1

            # Fast DCT downscale during JPEG decode when no alpha channel exists
            if (raw.format or "").upper() == "JPEG" and raw.mode in ("RGB", "L", "YCbCr"):
                try:
                    raw.draft("RGB", (cap, cap))
                except Exception:
                    pass

            if raw.mode in ("P", "PA"):
                work = raw.convert("RGBA")
                if max(work.size) > cap:
                    work.thumbnail((cap, cap), Image.Resampling.LANCZOS, reducing_gap=2.0)
            else:
                if max(raw.size) > cap:
                    raw.thumbnail((cap, cap), Image.Resampling.LANCZOS, reducing_gap=2.0)
                else:
                    raw.load()
                work = raw.convert("RGBA") if raw.mode != "RGBA" else raw.copy()

            if orient not in (0, 1):
                # Orientation metadata was already read; apply only rotate/flip on the tiny capped image
                if orient == 2:
                    transposed = work.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
                elif orient == 3:
                    transposed = work.transpose(Image.Transpose.ROTATE_180)
                elif orient == 4:
                    transposed = work.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
                elif orient == 5:
                    transposed = work.transpose(Image.Transpose.FLIP_LEFT_RIGHT).transpose(Image.Transpose.ROTATE_90)
                elif orient == 6:
                    transposed = work.transpose(Image.Transpose.ROTATE_270)
                elif orient == 7:
                    transposed = work.transpose(Image.Transpose.FLIP_LEFT_RIGHT).transpose(Image.Transpose.ROTATE_270)
                elif orient == 8:
                    transposed = work.transpose(Image.Transpose.ROTATE_90)
                else:
                    transposed = work
                if transposed is not work:
                    work.close()
                    work = transposed
            return work
    except Exception:
        return None


def get_desktop_wallpaper_path() -> str:
    """Return current desktop wallpaper file path on Windows, or '' if unavailable."""
    if sys.platform == "win32":
        try:
            buf = ctypes.create_unicode_buffer(512)
            if ctypes.windll.user32.SystemParametersInfoW(0x0073, 512, buf, 0) and buf.value:
                if os.path.exists(buf.value):
                    return buf.value
        except Exception:
            pass
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop") as k:
                wp = str(winreg.QueryValueEx(k, "WallPaper")[0] or "").strip()
                if wp and os.path.exists(wp):
                    return wp
        except Exception:
            pass
    return ""


def _load_circle_logo(
    image_path: str | None,
    size: int,
    border_color: str,
    fill_bg: str | None = None,
) -> Image.Image | None:
    """Load an image/emblem/wallpaper, crop square cleanly, and mask into an anti-aliased circle."""
    p = (image_path or "").strip()
    if not p or not os.path.exists(p):
        return None
    try:
        mtime_ns = os.stat(p).st_mtime_ns
    except Exception:
        return None

    key = (p, mtime_ns, size, f"{border_color}|{fill_bg or ''}")
    if key in _CIRCLE_LOGO_CACHE:
        _CIRCLE_LOGO_CACHE.move_to_end(key)
        return _CIRCLE_LOGO_CACHE[key]

    im = _load_image_capped(p, max(128, min(512, size * 4)))
    if im is None:
        return None
    try:
        alpha_ext = im.getchannel("A").getextrema()
        has_alpha = alpha_ext[0] < 245

        if has_alpha:
            bbox = im.getbbox()
            if bbox:
                cropped = im.crop(bbox)
                im.close()
                im = cropped
            w, h = im.size
            side = max(w, h)
            pad = max(2, int(round(side * 0.08)))
            sq_sz = side + pad * 2
            bg_rgba = (*_hex_to_rgb(fill_bg), 255) if fill_bg else (0, 0, 0, 0)
            sq = Image.new("RGBA", (sq_sz, sq_sz), bg_rgba)
            sq.alpha_composite(im, ((sq_sz - w) // 2, (sq_sz - h) // 2))
            im.close()
            im = sq.resize((size, size), Image.Resampling.LANCZOS)
            sq.close()
        else:
            w, h = im.size
            side = min(w, h)
            if side <= 0:
                im.close()
                return None
            left = (w - side) // 2
            top = (h - side) // 2
            cropped = im.crop((left, top, left + side, top + side))
            im.close()
            im = cropped.resize((size, size), Image.Resampling.LANCZOS)
            cropped.close()

        # 4x supersampled circle mask for razor-sharp smooth circular rim
        mask_hi = Image.new("L", (size * 4, size * 4), 0)
        md = ImageDraw.Draw(mask_hi)
        md.ellipse((2, 2, size * 4 - 3, size * 4 - 3), fill=255)
        mask = mask_hi.resize((size, size), Image.Resampling.LANCZOS)
        mask_hi.close()

        out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        out.paste(im, (0, 0), mask)
        im.close()
        mask.close()
        rim = ImageDraw.Draw(out)
        rim.ellipse((0, 0, size - 1, size - 1), outline=border_color, width=max(1, size // 18))

        _lru_cache_put(_CIRCLE_LOGO_CACHE, key, out, _CIRCLE_LOGO_CACHE_MAX)
        return out
    except Exception:
        try:
            im.close()
        except Exception:
            pass
        return None


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _get_paper_texture(w: int, h: int, th: ThemePalette) -> Image.Image:
    """Build and cache a tactile cold-pressed rough drawing paper background."""
    key = (w, h, th.is_dark)
    if key in _PAPER_CACHE:
        _PAPER_CACHE.move_to_end(key)
        return _PAPER_CACHE[key]

    br, bg_c, bb = _hex_to_rgb(th.paper)
    rng = random.Random(20261123)

    # Create coarse paper tooth at half-res and blend with fine grain for authentic paper fibers
    half_w, half_h = w // 2, h // 2
    coarse = Image.new("L", (half_w, half_h), 128)
    c_px = coarse.load()
    for y in range(half_h):
        for x in range(half_w):
            c_px[x, y] = max(0, min(255, 128 + rng.randint(-34, 34)))
    coarse = coarse.resize((w, h), Image.Resampling.BICUBIC).filter(ImageFilter.GaussianBlur(0.8))

    fine = Image.new("L", (w, h), 128)
    f_px = fine.load()
    for y in range(h):
        row_bias = rng.randint(-4, 4)
        for x in range(w):
            # Subtle horizontal laid-paper fiber + tooth
            speck = rng.randint(-18, 18) + row_bias
            f_px[x, y] = max(0, min(255, 128 + speck))

    out = Image.new("RGBA", (w, h), (br, bg_c, bb, 255))
    o_px = out.load()
    c2_px = coarse.load()
    f2_px = fine.load()
    amp = 0.30 if not th.is_dark else 0.22

    for y in range(h):
        ny = abs((y / (h - 1)) * 2.0 - 1.0)
        for x in range(w):
            nx = abs((x / (w - 1)) * 2.0 - 1.0)
            # Gentle warm vignette along outer paper edges
            edge = max(0.0, (nx * nx + ny * ny) - 0.85) * (6.0 if not th.is_dark else 3.5)
            tooth = ((c2_px[x, y] - 128) * 0.62 + (f2_px[x, y] - 128) * 0.38) * amp
            delta = tooth - edge
            r = max(0, min(255, int(round(br + delta + (1.2 if not th.is_dark and delta > 0 else 0)))))
            g = max(0, min(255, int(round(bg_c + delta))))
            b = max(0, min(255, int(round(bb + delta - (1.4 if not th.is_dark and delta < 0 else 0)))))
            o_px[x, y] = (r, g, b, 255)

    _lru_cache_put(_PAPER_CACHE, key, out, _PAPER_CACHE_MAX)
    return out


def _default_emblem_path(is_dark: bool) -> str:
    fname = "emblem_dark.png" if is_dark else "emblem_light.png"
    path = os.path.join(ASSETS_DIR, fname)
    return path if os.path.exists(path) else ""


def _bg_is_opaque_photo(bg_path: str | None) -> bool:
    p = (bg_path or "").strip()
    if not p or not os.path.exists(p):
        return False
    try:
        with Image.open(p) as raw:
            mode = raw.mode
            if mode in ("RGB", "L", "CMYK", "YCbCr", "1"):
                return True
            if mode == "P":
                return "transparency" not in raw.info
            if "A" in mode:
                # Inspect alpha on a small thumbnail when huge to avoid full 4K decode spikes
                if max(raw.size) > 512:
                    raw.thumbnail((512, 512), Image.Resampling.NEAREST)
                return raw.getchannel("A").getextrema()[0] >= 245
            return True
    except Exception:
        return False


def apply_bg_tone(im: Image.Image, tone: str = "original") -> Image.Image:
    """Return RGBA image in either 'original' colors or RGB-inverted 'negative' preserving alpha."""
    rgba = im.convert("RGBA") if im.mode != "RGBA" else im
    if (tone or "original").strip().lower() != "negative":
        return rgba if rgba is not im else im.copy()
    r, g, b, a = rgba.split()
    rgb = Image.merge("RGB", (r, g, b))
    inv_rgb = ImageOps.invert(rgb)
    rgb.close()
    ir, ig, ib = inv_rgb.split()
    out = Image.merge("RGBA", (ir, ig, ib, a))
    inv_rgb.close()
    if rgba is not im:
        rgba.close()
    return out


def compose_bg_layer(
    im: Image.Image,
    cw: int,
    ch: int,
    pos: str = "cover",
    zoom: float = 1.0,
    offset_x: float = 0.0,
    offset_y: float = 0.0,
    tone: str = "original",
    div_x_px: int | None = None,
    center_y_px: int | None = None,
    emblem_size: int | None = None,
    alpha_scale: float = 1.0,
) -> Image.Image:
    """Compose a scaled, panned, tone-adjusted RGBA background layer at exact widget ratio (cw x ch)."""
    # Shrink any oversized source BEFORE converting/inverting so 4K bitmaps never spawn multiple RGBA copies
    src = im
    owns_src = False
    max_work = max(128, min(1280, max(cw, ch) * 2))
    if max(im.size) > max_work:
        src = im.copy()
        owns_src = True
        src.thumbnail((max_work, max_work), Image.Resampling.LANCZOS, reducing_gap=2.0)

    try:
        if src.mode != "RGBA":
            rgba_src = src.convert("RGBA")
            if owns_src:
                src.close()
            src = rgba_src
            owns_src = True
        has_alpha = src.getchannel("A").getextrema()[0] < 245
        z = max(0.35, min(3.0, float(zoom)))
        ox = max(-1.5, min(1.5, float(offset_x)))
        oy = max(-1.5, min(1.5, float(offset_y)))
        p_norm = (pos or "cover").strip().lower()
        t_norm = "negative" if (tone or "original").strip().lower() == "negative" else "original"
        layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))

        if has_alpha:
            base_em = emblem_size if emblem_size is not None else int(round(ch * 0.68))
            target_sz = max(8, int(round((base_em * 0.72 if p_norm == "bottom_right" else base_em) * z)))
            emblem = ImageOps.contain(src, (target_sz, target_sz), Image.Resampling.LANCZOS)
            if t_norm == "negative":
                toned = apply_bg_tone(emblem, tone=t_norm)
                emblem.close()
                emblem = toned
            dx_base = (div_x_px if div_x_px is not None else cw // 2)
            cy_base = (center_y_px if center_y_px is not None else ch // 2)
            if p_norm == "left":
                ex = max(6, dx_base // 2 - emblem.width // 2)
                ey = cy_base - emblem.height // 2
            elif p_norm == "right":
                ex = dx_base + max(8, (cw - dx_base - emblem.width) // 2)
                ey = cy_base - emblem.height // 2
            elif p_norm == "top":
                ex = dx_base - emblem.width // 2
                ey = max(8, int(round(ch * 0.14)))
            elif p_norm == "bottom":
                ex = dx_base - emblem.width // 2
                ey = max(8, ch - emblem.height - int(round(ch * 0.06)))
            elif p_norm == "bottom_right":
                ex = max(8, cw - emblem.width - int(round(cw * 0.03)))
                ey = max(8, ch - emblem.height - int(round(ch * 0.04)))
            else:
                ex = dx_base - emblem.width // 2
                ey = cy_base - emblem.height // 2
            ex = int(round(ex + ox * (cw * 0.5)))
            ey = int(round(ey + oy * (ch * 0.5)))
            if alpha_scale < 0.999:
                a_ch = emblem.getchannel("A").point(lambda a: int(round(a * alpha_scale)))
                emblem.putalpha(a_ch)
                a_ch.close()
            layer.paste(emblem, (ex, ey), emblem)
            emblem.close()
            return layer

        if p_norm == "bottom_right" and abs(z - 1.0) < 0.01 and abs(ox) < 0.01 and abs(oy) < 0.01:
            box_w = max(40, int(round(cw * 0.28)))
            box_h = max(30, int(round(ch * 0.44)))
            fitted = ImageOps.fit(src, (box_w, box_h), Image.Resampling.LANCZOS, centering=(0.5, 0.5))
            if t_norm == "negative":
                toned = apply_bg_tone(fitted, tone=t_norm)
                fitted.close()
                fitted = toned
            if alpha_scale < 0.999:
                a_ch = fitted.getchannel("A").point(lambda a: int(round(a * alpha_scale)))
                fitted.putalpha(a_ch)
                a_ch.close()
            px = max(6, cw - box_w - int(round(cw * 0.02)))
            py = max(6, ch - box_h - int(round(ch * 0.03)))
            layer.paste(fitted, (px, py))
            fitted.close()
            return layer

        w, h = src.size
        base_scale = max(cw / max(1, w), ch / max(1, h))
        nw = max(1, int(round(w * base_scale * z)))
        nh = max(1, int(round(h * base_scale * z)))
        fitted = src.resize((nw, nh), Image.Resampling.LANCZOS)
        if t_norm == "negative":
            toned = apply_bg_tone(fitted, tone=t_norm)
            fitted.close()
            fitted = toned
        if alpha_scale < 0.999:
            a_ch = fitted.getchannel("A").point(lambda a: int(round(a * alpha_scale)))
            fitted.putalpha(a_ch)
            a_ch.close()
        fx = 0.0 if p_norm == "left" else (1.0 if p_norm == "right" else 0.5)
        fy = 0.0 if p_norm == "top" else (1.0 if p_norm == "bottom" else 0.5)
        dx = int(round((cw - nw) * fx + ox * (cw * 0.5)))
        dy = int(round((ch - nh) * fy + oy * (ch * 0.5)))
        layer.paste(fitted, (dx, dy))
        fitted.close()
        return layer
    finally:
        if owns_src:
            try:
                src.close()
            except Exception:
                pass


def _apply_widget_background(
    canvas: Image.Image,
    bg_path: str | None,
    div_x_px: int,
    center_y_px: int,
    emblem_size: int,
    is_dark: bool,
    bg_pos: str = "cover",
    outer_mask: Image.Image | None = None,
    photo_alpha: float | None = None,
    emblem_alpha: float | None = None,
    bg_tone: str = "original",
    bg_zoom: float = 1.0,
    bg_offset_x: float = 0.0,
    bg_offset_y: float = 0.0,
) -> str:
    """Composite custom or local theme background onto widget card with selectable placement, crop & tone."""
    chosen = (bg_path or "").strip()
    path = chosen if (chosen and os.path.exists(chosen)) else _default_emblem_path(is_dark)
    if not path:
        return ""
    pos = (bg_pos or "cover").strip().lower()
    if pos not in ("cover", "center", "top", "bottom", "left", "right", "bottom_right"):
        pos = "cover"
    t_norm = "negative" if (bg_tone or "original").strip().lower() == "negative" else "original"
    z_clamped = max(0.35, min(3.0, float(bg_zoom)))
    ox_clamped = max(-1.5, min(1.5, float(bg_offset_x)))
    oy_clamped = max(-1.5, min(1.5, float(bg_offset_y)))
    try:
        mtime_ns = os.stat(path).st_mtime_ns
        cw, ch = canvas.size
        pa_tag = "auto" if photo_alpha is None else f"{float(photo_alpha):.2f}"
        ea_tag = "auto" if emblem_alpha is None else f"{float(emblem_alpha):.2f}"
        key = (
            f"bg:{path}:{mtime_ns}:{pos}:{t_norm}:{z_clamped:.3f}:{ox_clamped:.3f}:{oy_clamped:.3f}:{pa_tag}:{ea_tag}:{cw}x{ch}",
            emblem_size,
            int(is_dark),
        )
        if key in _EMBLEM_CACHE:
            _EMBLEM_CACHE.move_to_end(key)
            layer = _EMBLEM_CACHE[key].copy()
        else:
            im = _load_image_capped(path, min(1280, max(cw, ch) * 2))
            if im is None:
                return ""
            try:
                has_alpha = im.getchannel("A").getextrema()[0] < 245
                if has_alpha:
                    alpha_scale = (0.56 if not is_dark else 0.58) if emblem_alpha is None else float(emblem_alpha)
                elif pos == "bottom_right" and abs(z_clamped - 1.0) < 0.01 and abs(ox_clamped) < 0.01 and abs(oy_clamped) < 0.01:
                    alpha_scale = (0.28 if not is_dark else 0.24) if photo_alpha is None else float(photo_alpha)
                else:
                    alpha_scale = (0.20 if not is_dark else 0.18) if photo_alpha is None else float(photo_alpha)
                layer = compose_bg_layer(
                    im,
                    cw,
                    ch,
                    pos=pos,
                    zoom=z_clamped,
                    offset_x=ox_clamped,
                    offset_y=oy_clamped,
                    tone=t_norm,
                    div_x_px=div_x_px,
                    center_y_px=center_y_px,
                    emblem_size=emblem_size,
                    alpha_scale=alpha_scale,
                )
            finally:
                im.close()
            _lru_cache_put(_EMBLEM_CACHE, key, layer.copy(), _EMBLEM_CACHE_MAX)
        if outer_mask is not None:
            zero_l = Image.new("L", (cw, ch), 0)
            a_ch = layer.getchannel("A")
            comp_a = Image.composite(a_ch, zero_l, outer_mask)
            layer.putalpha(comp_a)
            zero_l.close()
            a_ch.close()
            comp_a.close()
        canvas.alpha_composite(layer, (0, 0))
        layer.close()
        return path
    except Exception:
        return ""


def is_system_dark_mode() -> bool:
    """Detect the current OS Light/Dark mode on Windows desktops."""
    if sys.platform == "win32":
        try:
            import winreg

            key_path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
                for val_name in ("AppsUseLightTheme", "SystemUsesLightTheme"):
                    try:
                        val, _ = winreg.QueryValueEx(key, val_name)
                        return int(val) == 0
                    except OSError:
                        continue
        except Exception:
            return False
        return False

    if sys.platform.startswith("linux"):
        try:
            res = subprocess.run(
                ["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"],
                capture_output=True,
                text=True,
                timeout=1.5,
            )
            if res.returncode == 0 and "prefer-dark" in (res.stdout or "").lower():
                return True
        except Exception:
            pass
    return False


_SUN_LOCATION: tuple[float, float] | None = None
# Sun centre this many degrees below the horizon = official sunrise/sunset (refraction + solar radius)
SUN_HORIZON_DEG = -0.833


def set_sun_location(latitude: float | None, longitude: float | None) -> None:
    """Remember the installed location so 'auto' theme follows local sunrise/sunset."""
    global _SUN_LOCATION
    try:
        lat = float(latitude)  # type: ignore[arg-type]
        lon = float(longitude)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        _SUN_LOCATION = None
        return
    if -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
        _SUN_LOCATION = (lat, lon)
    else:
        _SUN_LOCATION = None


def get_sun_location() -> tuple[float, float] | None:
    return _SUN_LOCATION


def _as_utc(when: datetime) -> datetime:
    if when.tzinfo is None:
        when = when.astimezone()  # naive -> treat as this computer's local time
    return when.astimezone(timezone.utc)


def solar_elevation_deg(when: datetime, latitude: float, longitude: float) -> float:
    """Solar elevation angle (degrees) at an instant for a location (NOAA solar position algorithm)."""
    t = _as_utc(when)
    jd = t.timestamp() / 86400.0 + 2440587.5
    jc = (jd - 2451545.0) / 36525.0
    l0 = (280.46646 + jc * (36000.76983 + jc * 0.0003032)) % 360.0
    m = 357.52911 + jc * (35999.05029 - 0.0001537 * jc)
    e = 0.016708634 - jc * (0.000042037 + 0.0000001267 * jc)
    mr = math.radians(m)
    c = (
        math.sin(mr) * (1.914602 - jc * (0.004817 + 0.000014 * jc))
        + math.sin(2 * mr) * (0.019993 - 0.000101 * jc)
        + math.sin(3 * mr) * 0.000289
    )
    omega = math.radians(125.04 - 1934.136 * jc)
    app_long = math.radians(l0 + c - 0.00569 - 0.00478 * math.sin(omega))
    eps0 = 23.0 + (26.0 + (21.448 - jc * (46.815 + jc * (0.00059 - jc * 0.001813))) / 60.0) / 60.0
    eps = math.radians(eps0 + 0.00256 * math.cos(omega))
    decl = math.asin(math.sin(eps) * math.sin(app_long))
    y = math.tan(eps / 2.0) ** 2
    l0r = math.radians(l0)
    eq_time = 4.0 * math.degrees(
        y * math.sin(2 * l0r)
        - 2 * e * math.sin(mr)
        + 4 * e * y * math.sin(mr) * math.cos(2 * l0r)
        - 0.5 * y * y * math.sin(4 * l0r)
        - 1.25 * e * e * math.sin(2 * mr)
    )
    minutes_utc = t.hour * 60.0 + t.minute + t.second / 60.0
    true_solar = (minutes_utc + eq_time + 4.0 * longitude) % 1440.0
    hour_angle = math.radians(true_solar / 4.0 - 180.0)
    lat_r = math.radians(latitude)
    cos_zen = math.sin(lat_r) * math.sin(decl) + math.cos(lat_r) * math.cos(decl) * math.cos(hour_angle)
    zenith = math.degrees(math.acos(max(-1.0, min(1.0, cos_zen))))
    return 90.0 - zenith


def is_sun_up(when: datetime, latitude: float, longitude: float) -> bool:
    return solar_elevation_deg(when, latitude, longitude) > SUN_HORIZON_DEG


def sun_times(day: date, latitude: float, longitude: float, tzinfo) -> tuple[datetime | None, datetime | None]:
    """Local (sunrise, sunset) for a calendar day in tzinfo; None when the sun never rises/sets that day."""
    start = datetime(day.year, day.month, day.day, tzinfo=tzinfo)
    prev_up = is_sun_up(start, latitude, longitude)
    rise = sset = None
    for minute in range(1, 24 * 60 + 1):
        cur = start + timedelta(minutes=minute)
        up = is_sun_up(cur, latitude, longitude)
        if up and not prev_up and rise is None:
            rise = cur
        elif prev_up and not up and sset is None:
            sset = cur
        prev_up = up
    return rise, sset


def auto_is_dark(
    now: datetime | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
) -> bool:
    """'auto' theme: dark between local sunset and sunrise at the app location (06:00–18:00 fallback)."""
    if now is None:
        now = datetime.now().astimezone()
    loc = (latitude, longitude) if (latitude is not None and longitude is not None) else _SUN_LOCATION
    if loc is not None:
        try:
            return not is_sun_up(now, float(loc[0]), float(loc[1]))
        except Exception:
            pass
    # Fallback when no location is known yet: light 06:00–17:59
    return now.hour >= 18 or now.hour < 6


def resolve_theme(
    theme_mode: str = "auto",
    now: datetime | None = None,
    style: str = "serif",
    system_is_dark: bool | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
) -> ThemePalette:
    mode = (theme_mode or "auto").strip().lower()
    st = (style or "serif").strip().lower()
    if mode == "dark":
        is_dark = True
    elif mode == "light":
        is_dark = False
    elif mode in ("system", "os"):
        is_dark = is_system_dark_mode() if system_is_dark is None else bool(system_is_dark)
    else:
        is_dark = auto_is_dark(now, latitude, longitude)

    if st in ("sans", "esl"):
        return MINIMAL_SANS_DARK if is_dark else MINIMAL_SANS_LIGHT
    if st == "botanical":
        return BOTANICAL_DARK if is_dark else BOTANICAL_LIGHT
    if st == "aqua":
        return AQUA_DARK if is_dark else AQUA_LIGHT
    if st == "pixel":
        return PIXEL_DARK if is_dark else PIXEL_LIGHT
    if st == "xiaomi":
        return XIAOMI_DARK if is_dark else XIAOMI_LIGHT
    return PAPER_SERIF_DARK if is_dark else PAPER_SERIF_LIGHT


@dataclass
class HitRegion:
    x1: int
    y1: int
    x2: int
    y2: int
    action: str
    payload: Any = None

    def contains(self, x: int, y: int) -> bool:
        return self.x1 <= x <= self.x2 and self.y1 <= y <= self.y2


def _load_font(filename: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    # 1. Local assets/fonts (if user drops custom TTFs)
    local_font = os.path.join(ASSETS_DIR, "fonts", filename)
    if os.path.exists(local_font):
        return ImageFont.truetype(local_font, size)

    # 2. Windows system fonts
    win_fonts = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", filename)
    if os.path.exists(win_fonts):
        return ImageFont.truetype(win_fonts, size)

    # 3. Generic cross-platform fallbacks
    for generic in (
        os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "segoeui.ttf"),
        os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "arial.ttf"),
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if os.path.exists(generic):
            try:
                return ImageFont.truetype(generic, size)
            except Exception:
                continue
    return ImageFont.load_default()


class _ScaledDraw:
    """Proxy over Pillow ImageDraw that scales vector geometry cleanly for HiDPI supersampling."""

    def __init__(
        self,
        raw_draw: ImageDraw.ImageDraw,
        scale: float = 1.0,
        ox: float = 0.0,
        oy: float = 0.0,
        img: Image.Image | None = None,
    ) -> None:
        self._d = raw_draw
        self.scale = float(scale)
        self.ox = float(ox)
        self.oy = float(oy)
        self.target_img = img

    def _x(self, x: float) -> float:
        return (x - self.ox) * self.scale

    def _y(self, y: float) -> float:
        return (y - self.oy) * self.scale

    def _pts(self, xy):
        if isinstance(xy, (list, tuple)) and xy and isinstance(xy[0], (list, tuple)):
            return [(self._x(p[0]), self._y(p[1])) for p in xy]
        return [self._x(xy[0]), self._y(xy[1]), self._x(xy[2]), self._y(xy[3])] if len(xy) == 4 else [
            self._x(v) if i % 2 == 0 else self._y(v) for i, v in enumerate(xy)
        ]

    def _w(self, width: int) -> int:
        return max(1, int(round(width * self.scale)))

    def text(self, xy, text: str, font=None, fill=None) -> None:
        self._d.text((self._x(xy[0]), self._y(xy[1])), text, font=font, fill=fill)

    def textbbox(self, xy, text: str, font=None):
        return self._d.textbbox((self._x(xy[0]), self._y(xy[1])), text, font=font)

    def line(self, xy, fill=None, width: int = 1) -> None:
        self._d.line(self._pts(xy), fill=fill, width=self._w(width))

    def rectangle(self, xy, fill=None, outline=None, width: int = 1) -> None:
        w = self._w(width) if outline is not None else 0
        self._d.rectangle(self._pts(xy), fill=fill, outline=outline, width=w)

    def rounded_rectangle(self, xy, radius: float = 0, fill=None, outline=None, width: int = 1) -> None:
        w = self._w(width) if outline is not None else 0
        r = max(1, int(round(radius * self.scale)))
        self._d.rounded_rectangle(self._pts(xy), radius=r, fill=fill, outline=outline, width=w)

    def ellipse(self, xy, fill=None, outline=None, width: int = 1) -> None:
        w = self._w(width) if outline is not None else 0
        self._d.ellipse(self._pts(xy), fill=fill, outline=outline, width=w)

    def polygon(self, xy, fill=None, outline=None) -> None:
        self._d.polygon(self._pts(xy), fill=fill, outline=outline)

    def point(self, xy, fill=None) -> None:
        x, y = self._x(xy[0]), self._y(xy[1])
        sz = max(1.0, self.scale)
        self._d.rectangle((x, y, x + sz - 1, y + sz - 1), fill=fill)


class Fonts:
    def __init__(self, style: str = "sans", scale: float = 1.0) -> None:
        def _pt(sz: float) -> int:
            return max(8, int(round(sz * scale)))

        if style == "botanical":
            # Botanical Typography: Palatino Linotype Bold + Candara (rendered crisp via 2x/3x HiDPI SSAA)
            self.header_date = _load_font("palab.ttf", _pt(14))
            self.header_sub = _load_font("Candara.ttf", _pt(11))
            self.section = _load_font("palab.ttf", _pt(12))
            self.label = _load_font("Candara.ttf", _pt(11))
            self.pct = _load_font("Candarab.ttf", _pt(11))
            self.small = _load_font("Candara.ttf", _pt(10.5))
            self.small_bold = _load_font("Candarab.ttf", _pt(10.5))
            self.tiny = _load_font("Candara.ttf", _pt(9.5))
            self.tiny_bold = _load_font("Candarab.ttf", _pt(9.5))
            self.event_time = _load_font("Candarab.ttf", _pt(11))
            self.event_title = _load_font("Candara.ttf", _pt(11))
            self.event_time_lg = _load_font("Candarab.ttf", _pt(12.5))
            self.event_title_lg = _load_font("Candara.ttf", _pt(12.5))
            self.cal_title = _load_font("palab.ttf", _pt(12))
            # Palatino has lining (equal-height) digits; Candara's old-style digits jump up/down inside cells
            self.cal_day = _load_font("pala.ttf", _pt(10.5))
            self.cal_day_bold = _load_font("palab.ttf", _pt(10.5))
        elif style == "serif":
            # Classic Paper Serif: Palatino Linotype Bold cho tiêu đề + Segoe UI rõ nét cho nội dung & số
            self.header_date = _load_font("palab.ttf", _pt(14))
            self.header_sub = _load_font("segoeui.ttf", _pt(10.5))
            self.section = _load_font("palab.ttf", _pt(12))
            self.label = _load_font("segoeui.ttf", _pt(10.5))
            self.pct = _load_font("segoeuib.ttf", _pt(10.5))
            self.small = _load_font("segoeui.ttf", _pt(10))
            self.small_bold = _load_font("segoeuib.ttf", _pt(10))
            self.tiny = _load_font("segoeui.ttf", _pt(9.5))
            self.tiny_bold = _load_font("segoeuib.ttf", _pt(9.5))
            self.event_time = _load_font("segoeuib.ttf", _pt(10.5))
            self.event_title = _load_font("segoeui.ttf", _pt(10.5))
            self.event_time_lg = _load_font("segoeuib.ttf", _pt(12))
            self.event_title_lg = _load_font("segoeui.ttf", _pt(12))
            self.cal_title = _load_font("palab.ttf", _pt(12))
            self.cal_day = _load_font("segoeui.ttf", _pt(10))
            self.cal_day_bold = _load_font("segoeuib.ttf", _pt(10))
        else:
            self.header_date = _load_font("segoeuib.ttf", _pt(14))
            self.header_sub = _load_font("segoeui.ttf", _pt(10.5))
            self.section = _load_font("segoeuib.ttf", _pt(12))
            self.label = _load_font("segoeui.ttf", _pt(10.5))
            self.pct = _load_font("segoeuib.ttf", _pt(10.5))
            self.small = _load_font("segoeui.ttf", _pt(10))
            self.small_bold = _load_font("segoeuib.ttf", _pt(10))
            self.tiny = _load_font("segoeui.ttf", _pt(9.5))
            self.tiny_bold = _load_font("segoeuib.ttf", _pt(9.5))
            self.event_time = _load_font("segoeuib.ttf", _pt(10.5))
            self.event_title = _load_font("segoeui.ttf", _pt(10.5))
            self.event_time_lg = _load_font("segoeuib.ttf", _pt(12))
            self.event_title_lg = _load_font("segoeui.ttf", _pt(12))
            self.cal_title = _load_font("segoeuib.ttf", _pt(11))
            self.cal_day = _load_font("segoeui.ttf", _pt(10))
            self.cal_day_bold = _load_font("segoeuib.ttf", _pt(10))


def _text_width(draw, text: str, font) -> int:
    s = float(getattr(draw, "scale", 1.0))
    box = draw.textbbox((0, 0), text, font=font)
    return int(math.ceil((box[2] - box[0]) / s))


def _text_width_fast(draw, text: str, font) -> int:
    """Fast FreeType advance width in logical px (avoids full glyph bbox rasterization)."""
    s = float(getattr(draw, "scale", 1.0)) or 1.0
    gl = getattr(font, "getlength", None)
    if gl is not None:
        return int(math.ceil(gl(text) / s))
    return _text_width(draw, text, font)


def _draw_text_centered(draw, box, text: str, font, fill, v_sample: str | None = None) -> None:
    """Draw text optically centred inside box=(x1, y1, x2, y2) in logical px.

    Horizontal centring uses the real ink extent of `text`; vertical centring uses the ink extent of
    `v_sample` (default: the text itself) so a row of labels shares one baseline.
    """
    s = float(getattr(draw, "scale", 1.0)) or 1.0
    raw = getattr(draw, "_d", draw)
    hb = raw.textbbox((0, 0), text, font=font)
    vb = raw.textbbox((0, 0), v_sample, font=font) if v_sample else hb
    x1, y1, x2, y2 = box
    tx = (x1 + x2) / 2.0 - (hb[0] + hb[2]) / (2.0 * s)
    ty = (y1 + y2) / 2.0 - (vb[1] + vb[3]) / (2.0 * s)
    # Snap to the device pixel grid so glyphs stay crisp
    tx = round(tx * s) / s
    ty = round(ty * s) / s
    draw.text((tx, ty), text, font=font, fill=fill)


def _truncate_text(draw: ImageDraw.ImageDraw, text: str, font, max_w: int) -> str:
    if max_w <= 6:
        return ""
    if _text_width(draw, text, font) <= max_w:
        return text
    ell = "..."
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if _text_width(draw, text[:mid] + ell, font) <= max_w:
            lo = mid
        else:
            hi = mid - 1
    return (text[:lo].rstrip() + ell) if lo > 0 else ell


def _wrap_lines(draw: ImageDraw.ImageDraw, text: str, font, max_w: int, max_lines: int = 2) -> list[str]:
    words = text.split()
    if not words:
        return [""]
    lines: list[str] = []
    cur = words[0]
    for w in words[1:]:
        cand = f"{cur} {w}"
        if _text_width(draw, cand, font) <= max_w:
            cur = cand
        else:
            lines.append(cur)
            cur = w
            if len(lines) >= max_lines:
                break
    if len(lines) < max_lines:
        lines.append(cur)
    elif len(lines) == max_lines:
        used_words = sum(len(l.split()) for l in lines)
        if used_words < len(words):
            tail = " ".join(words[used_words - len(lines[-1].split()):])
            lines[-1] = _truncate_text(draw, tail, font, max_w)
    if lines:
        lines[-1] = _truncate_text(draw, lines[-1], font, max_w)
    return lines


def _draw_fineline_rule(
    draw: ImageDraw.ImageDraw,
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    color: str,
    dot_color: str,
    with_dots: bool = True,
) -> None:
    draw.line((x1, y1, x2, y2), fill=color, width=1)
    if with_dots:
        draw.ellipse((x1 - 1, y1 - 1, x1 + 1, y1 + 1), fill=dot_color)
        draw.ellipse((x2 - 1, y2 - 1, x2 + 1, y2 + 1), fill=dot_color)


def _font_metrics_logical(draw, font, sample: str = "H0") -> tuple[float, float]:
    """Return (top_offset, cap_height) in logical px for consistent cross-font baseline alignment."""
    s = float(getattr(draw, "scale", 1.0)) or 1.0
    raw = getattr(draw, "_d", draw)
    b = raw.textbbox((0, 0), sample, font=font)
    return b[1] / s, max(1.0, (b[3] - b[1]) / s)


def _wrap_two_lines_split(
    draw: ImageDraw.ImageDraw,
    text: str,
    font,
    max_w1: int,
    max_w2: int,
) -> list[str]:
    """Wrap `text` into at most 2 lines with independent widths, truncating line 2 with '...'.

    Handles long unbroken tokens cleanly by splitting at character boundaries when needed.
    """
    clean = " ".join((text or "").split())
    if not clean:
        return []

    def _fit_prefix_chars(s: str, max_w: int) -> int:
        if max_w <= 4 or not s:
            return 0
        if _text_width(draw, s, font) <= max_w:
            return len(s)
        lo, hi = 0, len(s)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if _text_width(draw, s[:mid], font) <= max_w:
                lo = mid
            else:
                hi = mid - 1
        return lo

    if _text_width(draw, clean, font) <= max_w1:
        return [clean]

    words = clean.split(" ")
    if max_w1 <= 6:
        return ["", _truncate_text(draw, clean, font, max_w2)]

    # Greedy word fit for line 1
    line1_words: list[str] = []
    idx = 0
    while idx < len(words):
        cand = " ".join(line1_words + [words[idx]])
        if _text_width(draw, cand, font) <= max_w1:
            line1_words.append(words[idx])
            idx += 1
        else:
            break

    if not line1_words:
        # Either the first word is huge and doesn't fit even on line 1, or line 1 is very narrow next to a pill.
        first_w = words[0]
        if _text_width(draw, first_w, font) > max_w2:
            cut = _fit_prefix_chars(first_w, max_w1)
            if cut > 0:
                line1 = first_w[:cut]
                rem = (first_w[cut:] + " " + " ".join(words[1:])).strip()
                line2 = _truncate_text(draw, rem, font, max_w2)
                return [line1, line2] if line2 else [line1]
        # Otherwise move whole title to line 2 so words stay intact.
        return ["", _truncate_text(draw, clean, font, max_w2)]

    line1 = " ".join(line1_words)
    rem = " ".join(words[idx:]).strip()
    if not rem:
        return [line1]
    line2 = _truncate_text(draw, rem, font, max_w2)
    return [line1, line2] if line2 else [line1]


def _get_target_image(draw) -> tuple[Image.Image | None, float, float, float]:
    """Return (backing_image, scale, ox, oy) for _ScaledDraw or raw Pillow ImageDraw."""
    if isinstance(draw, _ScaledDraw):
        img = draw.target_img
        if img is None:
            cand = getattr(draw._d, "_image", None)
            if isinstance(cand, Image.Image):
                img = cand
        return img, draw.scale, draw.ox, draw.oy
    cand = getattr(draw, "_image", None)
    return (cand if isinstance(cand, Image.Image) else None), 1.0, 0.0, 0.0


def _draw_section_glyph(draw: ImageDraw.ImageDraw, x: int, y: int, th: ThemePalette) -> None:
    """Header glyph for the system column rendered via 6x anti-aliased icon engine."""
    target, scale, ox, oy = _get_target_image(draw)
    if target is None:
        return
    size_px = max(1, int(round(12 * scale)))
    bar_cpu = _modern_card_spec(th)["bar_cpu"] if is_modern_desktop_style(th) else th.accent
    icon = render_section_glyph_rgba(
        size_px=size_px,
        style=th.style,
        is_dark=th.is_dark,
        accent=th.accent,
        warn=th.warn,
        paper=th.paper,
        event_bg=th.event_bg,
        bar_cpu=bar_cpu,
    )
    composite_icon(target, icon, int(round((x - ox) * scale)), int(round((y - oy) * scale)))


def _draw_diamond(draw: ImageDraw.ImageDraw, cx: int, cy: int, r: int, color: str) -> None:
    draw.polygon([(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)], fill=color)


def _crescent_polygon(
    cx: float,
    cy: float,
    r_outer: float,
    ix: float,
    iy: float,
    r_inner: float,
    steps: int = 16,
) -> list[tuple[float, float]]:
    """Compute true anti-aliased crescent moon polygon without stamping an opaque background cutout."""
    dx = ix - cx
    dy = iy - cy
    d = math.hypot(dx, dy)
    if d <= 1e-6 or d >= r_outer + r_inner or d <= abs(r_outer - r_inner):
        return [
            (cx + r_outer * math.cos(2.0 * math.pi * i / steps), cy + r_outer * math.sin(2.0 * math.pi * i / steps))
            for i in range(steps)
        ]
    base_ang = math.atan2(dy, dx)
    cos_a = max(-1.0, min(1.0, (r_outer * r_outer + d * d - r_inner * r_inner) / (2.0 * r_outer * d)))
    alpha = math.acos(cos_a)
    # Outer arc: go around the lit side away from the cutout circle center
    outer_start = base_ang + alpha
    outer_end = base_ang + 2.0 * math.pi - alpha
    pts: list[tuple[float, float]] = []
    for i in range(steps + 1):
        a = outer_start + (outer_end - outer_start) * (i / steps)
        pts.append((cx + r_outer * math.cos(a), cy + r_outer * math.sin(a)))
    # Inner arc: return from second intersection back to first along inner circle
    p_end = pts[-1]
    p_start = pts[0]
    in_start = math.atan2(p_end[1] - iy, p_end[0] - ix)
    in_end = math.atan2(p_start[1] - iy, p_start[0] - ix)
    diff = in_end - in_start
    while diff > math.pi:
        diff -= 2.0 * math.pi
    while diff < -math.pi:
        diff += 2.0 * math.pi
    for i in range(1, steps):
        a = in_start + diff * (i / steps)
        pts.append((ix + r_inner * math.cos(a), iy + r_inner * math.sin(a)))
    return pts


def _draw_four_point_star(draw, cx: float, cy: float, r: float, color: str) -> None:
    inner = r * 0.34
    pts = [
        (cx, cy - r),
        (cx + inner, cy - inner),
        (cx + r, cy),
        (cx + inner, cy + inner),
        (cx, cy + r),
        (cx - inner, cy + inner),
        (cx - r, cy),
        (cx - inner, cy - inner),
    ]
    draw.polygon(pts, fill=color)


def _moon_colors(th: ThemePalette) -> tuple[str, str]:
    """Return high-contrast (moon_fill, star_fill) matching all 6 styles x Light/Dark."""
    if th.style == "aqua":
        return ("#D6F4F5", "#85CED1") if th.is_dark else ("#147D86", "#4DAEB5")
    if th.style == "pixel":
        return ("#F2CE82", "#E8D2FF") if th.is_dark else ("#6750A4", "#9A82DB")
    if th.style == "xiaomi":
        return ("#FFD27D", "#FFE8B0") if th.is_dark else ("#3D5270", "#FF6900")
    if th.style == "botanical":
        return ("#A9D6EE", "#E6F4FA") if th.is_dark else ("#2B6E90", "#5C98B8")
    if th.style == "serif":
        return ("#D6E2EE", "#F0F5FA") if th.is_dark else ("#3A546D", "#6C89A6")
    # sans
    return ("#F2D27A", "#ECECE7") if th.is_dark else ("#2B303A", "#5A6270")


def _draw_weather_icon(draw: ImageDraw.ImageDraw, x: int, y: int, kind: str, th: ThemePalette, size: int = 14) -> None:
    """Draw a crisp 6x anti-aliased weather icon using `icon_renderer`."""
    target, scale, ox, oy = _get_target_image(draw)
    if target is None:
        return
    size_px = max(1, int(round(size * scale)))
    icon = render_weather_icon_rgba(kind, size_px, style=th.style, is_dark=th.is_dark)
    composite_icon(target, icon, int(round((x - ox) * scale)), int(round((y - oy) * scale)))


def _weather_badge_colors(kind: str, score: int, th: ThemePalette) -> tuple[str, str]:
    """Return high-contrast (bg, fg) colors (>= 5:1 WCAG contrast) for AQI/UV alert badges."""
    k = (kind or "").strip().lower()
    if k == "uv":
        if score >= 3:
            return ("#D8B4FE", "#1A1A1A") if th.is_dark else ("#7E22CE", "#FFFFFF")
        if score == 2:
            return ("#FB923C", "#1A1A1A") if th.is_dark else ("#C2410C", "#FFFFFF")
        return ("#F59E0B", "#1A1A1A") if th.is_dark else ("#B45309", "#FFFFFF")
    # AQI
    if score >= 3:
        return ("#FCA5A5", "#1A1A1A") if th.is_dark else ("#991B1B", "#FFFFFF")
    if score == 2:
        return ("#F87171", "#1A1A1A") if th.is_dark else ("#B91C1C", "#FFFFFF")
    return ("#F59E0B", "#1A1A1A") if th.is_dark else ("#B45309", "#FFFFFF")


def _draw_net_arrow(draw, cx: float, cy: float, direction: str, color: str) -> None:
    """Draw a crisp 6x anti-aliased vector down/up arrow centered around (cx, cy)."""
    target, scale, ox, oy = _get_target_image(draw)
    if target is None:
        return
    logical_sz = 7.5
    size_px = max(1, int(round(logical_sz * scale)))
    icon = render_net_arrow_rgba(direction, size_px, color)
    px = int(round((cx - ox) * scale - size_px * 0.5))
    py = int(round((cy - oy) * scale - size_px * 0.5))
    composite_icon(target, icon, px, py)


LUNAR_SPECIAL_DOT_COLOR = "#FF2D20"
LUNAR_SPECIAL_DOT_DARK_COLOR = "#FF5247"
LUNAR_SPECIAL_DOT_ALT_COLOR = "#FFD60A"

_EVENT_DOT_LIGHT_PALETTE = (
    "#1D4ED8",
    "#C2410C",
    "#047857",
    "#7E22CE",
    "#B91C1C",
    "#0369A1",
    "#A16207",
    "#BE185D",
)

_EVENT_DOT_DARK_PALETTE = (
    "#38BDF8",
    "#FBBF24",
    "#34D399",
    "#C084FC",
    "#FB7185",
    "#60A5FA",
    "#A3E635",
    "#F472B6",
)

_EVENT_DOT_EXTRA_COLORS = (
    "#0EA5E9",
    "#F59E0B",
    "#10B981",
    "#A855F7",
    "#F43F5E",
    "#6366F1",
    "#14B8A6",
    "#EA580C",
)


def _wcag_luminance(hex_color: str) -> float:
    """Compute WCAG 2.1 relative luminance in [0.0, 1.0]."""
    r, g, b = _hex_to_rgb(hex_color)
    vals: list[float] = []
    for c in (r, g, b):
        s = c / 255.0
        vals.append(s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4)
    return 0.2126 * vals[0] + 0.7152 * vals[1] + 0.0722 * vals[2]


def contrast_ratio(hex_a: str, hex_b: str) -> float:
    """Compute WCAG 2.1 contrast ratio (>= 1.0) between two #RRGGBB colors."""
    la = _wcag_luminance(hex_a)
    lb = _wcag_luminance(hex_b)
    hi, lo = (la, lb) if la >= lb else (lb, la)
    return (hi + 0.05) / (lo + 0.05)


def ensure_dot_contrast(
    dot_hex: str,
    bg_hex: str,
    *,
    min_ratio: float = 3.0,
    is_lunar: bool = False,
) -> str:
    """Return a borderless dot #RRGGBB color guaranteed to stand out strongly against bg_hex."""
    import colorsys

    bg_norm = normalize_color_hex(bg_hex, "#FFFFFF")
    bg_lum = _wcag_luminance(bg_norm)
    is_dark_bg = bg_lum < 0.35

    if is_lunar:
        # Keep the lunar marker unmistakably red/crimson across light & dark cards;
        # on vibrant red/orange Today pills where no red stands out, switch to #FFD60A or #111827/#FFFFFF.
        explicit = normalize_color_hex(dot_hex, "") if str(dot_hex or "").strip() else ""
        if is_dark_bg:
            candidates = (
                (explicit,) if explicit else ()
            ) + (LUNAR_SPECIAL_DOT_DARK_COLOR, "#FF6E63", "#FF8A80", LUNAR_SPECIAL_DOT_ALT_COLOR)
        else:
            candidates = (
                (explicit,) if explicit else ()
            ) + (LUNAR_SPECIAL_DOT_COLOR, "#D91E18", "#B91C1C", "#991B1B", LUNAR_SPECIAL_DOT_ALT_COLOR)
        for cand in candidates:
            if contrast_ratio(cand, bg_norm) >= min_ratio:
                return cand
        w_r = contrast_ratio("#FFFFFF", bg_norm)
        d_r = contrast_ratio("#111827", bg_norm)
        return "#FFFFFF" if w_r >= d_r else "#111827"

    base = normalize_color_hex(dot_hex, "#38BDF8" if is_dark_bg else "#1D4ED8")
    if contrast_ratio(base, bg_norm) >= min_ratio:
        return base

    r, g, b = _hex_to_rgb(base)
    h, l_val, s_val = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
    s_adj = (max(s_val, 0.72) if is_dark_bg else max(s_val, 0.68)) if s_val > 0.08 else s_val
    direction = 1.0 if is_dark_bg else -1.0
    cand_best = base
    best_ratio = contrast_ratio(base, bg_norm)
    for step in range(1, 20):
        l_try = max(0.06, min(0.96, l_val + direction * step * 0.05))
        nr, ng, nb = colorsys.hls_to_rgb(h, l_try, s_adj)
        cand = f"#{int(round(nr * 255)):02X}{int(round(ng * 255)):02X}{int(round(nb * 255)):02X}"
        cr = contrast_ratio(cand, bg_norm)
        if cr > best_ratio:
            best_ratio = cr
            cand_best = cand
        if cr >= min_ratio:
            return cand
    for step in range(1, 20):
        l_try = max(0.06, min(0.96, l_val - direction * step * 0.05))
        nr, ng, nb = colorsys.hls_to_rgb(h, l_try, s_adj)
        cand = f"#{int(round(nr * 255)):02X}{int(round(ng * 255)):02X}{int(round(nb * 255)):02X}"
        cr = contrast_ratio(cand, bg_norm)
        if cr > best_ratio:
            best_ratio = cr
            cand_best = cand
        if cr >= min_ratio:
            return cand
    if best_ratio >= min_ratio:
        return cand_best
    return "#FFFFFF" if contrast_ratio("#FFFFFF", bg_norm) >= contrast_ratio("#111827", bg_norm) else "#111827"


def _select_day_event_dots(
    day_events: list[Any],
    source_order: list[str] | None = None,
    local_calendar_color: str | None = None,
    max_dots: int = 5,
    *,
    bg_hex: str | None = None,
    auto_contrast: bool = False,
) -> list[str]:
    """Select up to `max_dots` distinct colored dots — one per event on that day.

    Preserves distinct calendar source colors first (ordered by `source_order`,
    then other ICS, then `LOCAL_CALENDAR_ID`). When multiple events share the
    same calendar or color, rotates through harmonious palette colors so every
    dot rendered for that day has a unique color.
    """
    if not day_events or max_dots <= 0:
        return []

    order_idx: dict[str, int] = {}
    if source_order:
        for i, raw_sid in enumerate(source_order):
            sid = str(raw_sid or "").strip()
            if sid and sid not in order_idx:
                order_idx[sid] = i

    norm_local = (
        normalize_color_hex(local_calendar_color, "")
        if str(local_calendar_color or "").strip()
        else ""
    )

    full_palette: list[str] = []
    if auto_contrast and bg_hex:
        is_dark_cell = _wcag_luminance(normalize_color_hex(bg_hex, "#FFFFFF")) < 0.35
        base_seq = _EVENT_DOT_DARK_PALETTE if is_dark_cell else _EVENT_DOT_LIGHT_PALETTE
    else:
        base_seq = (*DEFAULT_CALENDAR_COLORS, *_EVENT_DOT_EXTRA_COLORS)
    for raw_p in base_seq:
        np = normalize_color_hex(raw_p, "")
        if np and np not in full_palette:
            full_palette.append(np)

    items: list[tuple[tuple[int, int], str, bool, str]] = []
    for first_idx, ev in enumerate(day_events):
        raw_sid = str(getattr(ev, "source_id", "") or "").strip()
        s_kind = str(getattr(ev, "source_kind", "ics") or "ics").strip().lower()
        is_local = (raw_sid == LOCAL_CALENDAR_ID) or (s_kind == "local")
        if is_local:
            src_key = LOCAL_CALENDAR_ID
        elif raw_sid:
            src_key = raw_sid
        else:
            cal_name = str(getattr(ev, "calendar_name", "") or "").strip()
            src_key = f"name:{cal_name}" if cal_name else f"anon:{first_idx}"

        if src_key in order_idx:
            rank = (0, order_idx[src_key])
        elif is_local:
            rank = (2, 0)
        else:
            rank = (1, first_idx)

        raw_col = str(getattr(ev, "source_color", "") or "").strip()
        items.append((rank, src_key, is_local, raw_col))

    # Order stably by source rank (config order -> other -> local), preserving event order within each source
    items.sort(key=lambda it: it[0])

    # Pass 1: pick first event of each distinct source first so real source colors are never stolen
    seen_sources: set[str] = set()
    primary: list[tuple[tuple[int, int], str, bool, str]] = []
    secondary: list[tuple[tuple[int, int], str, bool, str]] = []
    for it in items:
        src_key = it[1]
        if src_key not in seen_sources:
            seen_sources.add(src_key)
            primary.append(it)
        else:
            secondary.append(it)

    selected = (primary + secondary)[:max_dots]
    assigned: list[str | None] = [None] * len(selected)
    used_colors: set[str] = set()

    # Pass 1a: assign unique explicit/local source colors for distinct primary sources
    for i, (_rank, _src_key, is_local, raw_col) in enumerate(selected):
        if i >= len(primary):
            break
        pref = ""
        if raw_col:
            pref = normalize_color_hex(raw_col, "")
        elif is_local and norm_local:
            pref = norm_local
        if pref and pref not in used_colors:
            assigned[i] = pref
            used_colors.add(pref)

    # Pass 1b & 2: fill any remaining primary (missing/colliding color) and all secondary events
    # with distinct harmonious colors rotated through DEFAULT_CALENDAR_COLORS + extras
    p_cursor = 0
    for i in range(len(selected)):
        if assigned[i] is not None:
            continue
        chosen = ""
        for _ in range(len(full_palette)):
            cand = full_palette[p_cursor % len(full_palette)]
            p_cursor += 1
            if cand not in used_colors:
                chosen = cand
                break
        if not chosen:
            chosen = full_palette[i % len(full_palette)]
        assigned[i] = chosen
        used_colors.add(chosen)

    return [c for c in assigned if c is not None]


def _select_day_source_dots(
    day_events: list[Any],
    source_order: list[str] | None = None,
    local_calendar_color: str | None = None,
    max_dots: int = 3,
) -> list[str]:
    """Select up to `max_dots` distinct enabled source dot colors for a calendar day.

    Ordered by `source_order` (config order) followed by `LOCAL_CALENDAR_ID` ('local').
    """
    if not day_events or max_dots <= 0:
        return []

    order_idx: dict[str, int] = {}
    if source_order:
        for i, raw_sid in enumerate(source_order):
            sid = str(raw_sid or "").strip()
            if sid and sid not in order_idx:
                order_idx[sid] = i

    norm_local = (
        normalize_color_hex(local_calendar_color, "")
        if str(local_calendar_color or "").strip()
        else ""
    )

    # Deduplicate by distinct source identity while preserving first-seen event for fallback color.
    seen: dict[str, tuple[tuple[int, int], Any, str]] = {}
    for first_idx, ev in enumerate(day_events):
        raw_sid = str(getattr(ev, "source_id", "") or "").strip()
        s_kind = str(getattr(ev, "source_kind", "ics") or "ics").strip().lower()
        is_local = (raw_sid == LOCAL_CALENDAR_ID) or (s_kind == "local")
        if is_local:
            key = LOCAL_CALENDAR_ID
        elif raw_sid:
            key = raw_sid
        else:
            cal_name = str(getattr(ev, "calendar_name", "") or "").strip()
            key = f"name:{cal_name}" if cal_name else f"anon:{first_idx}"

        if key in seen:
            continue

        if key in order_idx:
            rank = (0, order_idx[key])
        elif is_local:
            rank = (2, 0)
        else:
            rank = (1, first_idx)

        raw_col = str(getattr(ev, "source_color", "") or "").strip()
        seen[key] = (rank, ev, raw_col)

    ordered = sorted(seen.items(), key=lambda item: item[1][0])[:max_dots]
    dots: list[str] = []
    for slot_idx, (key, (_, _ev, raw_col)) in enumerate(ordered):
        if raw_col:
            color = normalize_color_hex(raw_col, DEFAULT_CALENDAR_COLORS[slot_idx % len(DEFAULT_CALENDAR_COLORS)])
        elif key == LOCAL_CALENDAR_ID and norm_local:
            color = norm_local
        else:
            color = DEFAULT_CALENDAR_COLORS[slot_idx % len(DEFAULT_CALENDAR_COLORS)]
        dots.append(color)
    return dots


def _hex_luminance(hex_color: str) -> float:
    r, g, b = _hex_to_rgb(hex_color)
    return (0.299 * r + 0.587 * g + 0.114 * b) / 255.0


def _draw_progress_bar(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    w: int,
    h: int,
    pct: int,
    th: ThemePalette,
    role: str = "cpu",
    compact: bool = False,
) -> None:
    if is_modern_desktop_style(th):
        spec = _modern_card_spec(th)
        bar_y = y + (0 if compact else 1)
        if compact:
            bar_h = 5 if th.style in ("pixel", "xiaomi") else 4
        else:
            bar_h = 7 if th.style in ("pixel", "xiaomi") else 5
        rad = bar_h / 2.0
        draw.rounded_rectangle((x, bar_y, x + w, bar_y + bar_h), radius=rad, fill=th.track)
        fill_w = max(0, int(w * (pct / 100.0)))
        if fill_w > 0:
            role_key = f"bar_{role}" if f"bar_{role}" in spec else "bar_cpu"
            bar_color = spec["bar_high"] if pct >= 85 else spec[role_key]
            draw.rounded_rectangle((x, bar_y, max(x + bar_h, x + fill_w), bar_y + bar_h), radius=rad, fill=bar_color)
        return

    if _is_paper(th):
        bar_y = y + (0 if compact else 1)
        bar_h = 4
        draw.rectangle((x, bar_y, x + w, bar_y + bar_h), fill=th.track)
        fill_w = max(0, int(w * (pct / 100.0)))
        if fill_w > 0:
            bar_color = th.warn if pct >= 85 else (th.warn if not th.is_dark else th.accent)
            draw.rectangle((x, bar_y, x + fill_w, bar_y + bar_h), fill=bar_color)
            draw.ellipse((x + fill_w - 2, bar_y - 1, x + fill_w + 2, bar_y + bar_h + 1), fill=bar_color)
        return

    bar_h_eff = 5 if compact else h
    draw.rectangle((x, y, x + w, y + bar_h_eff), fill=th.track, outline=th.ink, width=1)
    fill_w = max(0, int((w - 2) * (pct / 100.0)))
    if fill_w > 0:
        bar_color = th.accent if pct >= 80 else th.fill
        draw.rectangle((x + 1, y + 1, x + 1 + fill_w, y + bar_h_eff - 1), fill=bar_color)


def _sample_region_hex(
    draw: ImageDraw.ImageDraw,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    fallback_hex: str,
) -> str:
    """Sample average #RRGGBB color behind a calendar cell region (handles blended custom backgrounds)."""
    target, scale, ox, oy = _get_target_image(draw)
    if target is None:
        return fallback_hex
    px1 = max(0, min(target.width - 1, int(round((x1 - ox) * scale))))
    py1 = max(0, min(target.height - 1, int(round((y1 - oy) * scale))))
    px2 = max(px1 + 1, min(target.width, int(round((x2 - ox) * scale))))
    py2 = max(py1 + 1, min(target.height, int(round((y2 - oy) * scale))))
    crop = target.crop((px1, py1, px2, py2))
    try:
        tiny = crop.resize((1, 1), Image.Resampling.BOX)
        try:
            px = tiny.getpixel((0, 0))
        finally:
            tiny.close()
    finally:
        crop.close()
    if isinstance(px, tuple) and len(px) >= 3:
        return f"#{int(px[0]):02X}{int(px[1]):02X}{int(px[2]):02X}"
    return fallback_hex


def _draw_inline_month_grid(
    draw,
    f: Fonts,
    th: ThemePalette,
    calendar_data: CalendarSummary,
    today: date,
    view_year: int,
    view_month: int,
    selected_date: date | None,
    rx: int,
    rw: int,
    top_y: int,
    hits: list[HitRegion],
    lang: str = "vi",
    source_order: list[str] | None = None,
    local_calendar_color: str | None = None,
    dot_color_mode: str = "auto",
    lunar_dot_color: str = "",
    has_custom_bg: bool = False,
) -> None:
    is_en = (lang or "vi").strip().lower() == "en"
    is_modern = is_modern_desktop_style(th)
    if is_modern:
        draw.line((rx, top_y, rx + rw, top_y), fill=th.divider_soft, width=1)
    else:
        _draw_fineline_rule(draw, rx, top_y, rx + rw, top_y, th.divider_soft, th.accent, with_dots=_is_paper(th))

    wy = top_y + 17
    col_w = rw // 7
    grid_x = rx + (rw - col_w * 7) // 2
    gx1 = grid_x + 1
    gx2 = grid_x + col_w * 7 - 2

    nav_y = top_y + 2
    nav_h = 14
    btn_w = 18
    if is_modern:
        draw.rounded_rectangle((gx1, nav_y, gx1 + btn_w, nav_y + nav_h), radius=5, fill=th.btn_bg)
        _draw_text_centered(draw, (gx1, nav_y, gx1 + btn_w, nav_y + nav_h), "<", f.small_bold, th.ink)
        hits.append(HitRegion(gx1, nav_y, gx1 + btn_w, nav_y + nav_h, "prev_month"))

        nx = gx2 - btn_w
        draw.rounded_rectangle((nx, nav_y, gx2, nav_y + nav_h), radius=5, fill=th.btn_bg)
        _draw_text_centered(draw, (nx, nav_y, gx2, nav_y + nav_h), ">", f.small_bold, th.ink)
        hits.append(HitRegion(nx, nav_y, gx2, nav_y + nav_h, "next_month"))

        if view_year != today.year or view_month != today.month:
            btn_lbl = "Today" if is_en else "Hôm nay"
            btn_tw = _text_width(draw, btn_lbl, f.small_bold) + 10
            tx = nx - btn_tw - 4
            draw.rounded_rectangle((tx, nav_y, tx + btn_tw, nav_y + nav_h), radius=6, fill=th.pill, outline=th.accent, width=1)
            _draw_text_centered(draw, (tx, nav_y, tx + btn_tw, nav_y + nav_h), btn_lbl, f.small_bold, th.accent)
            hits.append(HitRegion(tx, nav_y, tx + btn_tw, nav_y + nav_h, "goto_today"))
            title_end_x = tx - 4
        else:
            title_end_x = nx - 4
    else:
        draw.rectangle((gx1, nav_y, gx1 + btn_w, nav_y + nav_h), fill=th.paper, outline=th.border_muted, width=1)
        _draw_text_centered(draw, (gx1, nav_y, gx1 + btn_w, nav_y + nav_h), "<", f.small_bold, th.ink)
        hits.append(HitRegion(gx1, nav_y, gx1 + btn_w, nav_y + nav_h, "prev_month"))

        nx = gx2 - btn_w
        draw.rectangle((nx, nav_y, gx2, nav_y + nav_h), fill=th.paper, outline=th.border_muted, width=1)
        _draw_text_centered(draw, (nx, nav_y, gx2, nav_y + nav_h), ">", f.small_bold, th.ink)
        hits.append(HitRegion(nx, nav_y, gx2, nav_y + nav_h, "next_month"))

        if view_year != today.year or view_month != today.month:
            btn_lbl = "Today" if is_en else "Hôm nay"
            btn_tw = _text_width(draw, btn_lbl, f.small_bold) + 10
            tx = nx - btn_tw - 4
            draw.rectangle((tx, nav_y, tx + btn_tw, nav_y + nav_h), fill=th.event_bg, outline=th.accent, width=1)
            _draw_text_centered(draw, (tx, nav_y, tx + btn_tw, nav_y + nav_h), btn_lbl, f.small_bold, th.accent_dark)
            hits.append(HitRegion(tx, nav_y, tx + btn_tw, nav_y + nav_h, "goto_today"))
            title_end_x = tx - 4
        else:
            title_end_x = nx - 4

    month_title = f"{pycal.month_name[view_month]} {view_year}" if is_en else f"Tháng {view_month:02d}/{view_year}"
    _draw_text_centered(
        draw,
        (gx1 + btn_w + 4, nav_y, title_end_x, nav_y + nav_h),
        month_title,
        f.cal_title,
        th.ink,
        v_sample="T0123456789/",
    )

    weekdays = EN_WEEKDAYS if is_en else VN_WEEKDAYS
    wd_sample = "".join(weekdays)
    for idx, wd in enumerate(weekdays):
        cx = grid_x + idx * col_w
        color = (th.warn if th.style == "xiaomi" else th.accent) if idx >= 5 else th.muted
        _draw_text_centered(draw, (cx + 1, wy, cx + col_w - 2, wy + 11), wd, f.cal_day_bold, color, v_sample=wd_sample)

    cal_matrix = pycal.Calendar(firstweekday=0).monthdatescalendar(view_year, view_month)
    n_rows = min(6, len(cal_matrix))
    grid_y = wy + 11
    avail_grid_h = (SCREEN_H - 6) - grid_y
    if n_rows > 0 and n_rows * 16 - 1 > avail_grid_h:
        row_h = max(13, min(16, (avail_grid_h + 1) // n_rows))
        cell_h = max(12, row_h - 1)
    else:
        row_h = 16
        cell_h = 15

    for r_idx, week in enumerate(cal_matrix[:6]):
        cy = grid_y + r_idx * row_h
        for c_idx, d_obj in enumerate(week):
            cx = grid_x + c_idx * col_w
            x1, y1, x2, y2 = cx + 1, cy, cx + col_w - 2, cy + cell_h
            in_month = d_obj.month == view_month
            day_events = calendar_data.events_by_date.get(d_obj, [])
            has_events = bool(day_events)
            is_today = d_obj == today
            is_selected = selected_date is not None and d_obj == selected_date
            is_lunar_special = False
            if in_month:
                lunar = solar_to_lunar(d_obj)
                is_lunar_special = bool(lunar.supported and lunar.day in (1, 15))

            fill_c = None
            outline_c = None
            outline_w = 1
            txt_c = th.ink if in_month else th.out_month
            font_use = f.cal_day

            if in_month and has_events:
                fill_c = th.event_bg
                txt_c = th.accent_dark
                font_use = f.cal_day_bold
            elif is_selected:
                fill_c = th.selected_bg

            if is_today:
                if is_modern:
                    spec_m = _modern_card_spec(th)
                    if th.style == "aqua":
                        fill_c = spec_m["today_fill"]
                        outline_c = th.ink if is_selected else spec_m["today_fill"]
                        outline_w = 2 if is_selected else 1
                        txt_c = "#0B1B1E" if _wcag_luminance(fill_c) >= 0.35 else "#FFFFFF"
                    elif th.style == "xiaomi":
                        fill_c = spec_m["today_fill"] if is_selected else th.today_bg
                        outline_c = th.ink if is_selected else spec_m["today_fill"]
                        outline_w = 2 if is_selected else 1
                        if is_selected:
                            txt_c = "#0B1B1E" if _wcag_luminance(fill_c) >= 0.35 else "#FFFFFF"
                    else:
                        fill_c = spec_m["today_fill"]
                        outline_c = th.ink if is_selected else spec_m["today_fill"]
                        outline_w = 2 if is_selected else 1
                        txt_c = "#0B1B1E" if _wcag_luminance(fill_c) >= 0.35 else "#FFFFFF"
                else:
                    outline_c = th.ink
                    outline_w = 1
                font_use = f.cal_day_bold

            if is_selected and not (is_modern and is_today):
                outline_c = th.accent
                outline_w = 2
                font_use = f.cal_day_bold

            if fill_c or outline_c:
                if is_modern:
                    rad_d = 6 if th.style in ("pixel", "aqua") else 4
                    draw.rounded_rectangle((x1, y1, x2, y2), radius=rad_d, fill=fill_c, outline=outline_c, width=outline_w)
                else:
                    draw.rectangle((x1, y1, x2, y2), fill=fill_c, outline=outline_c, width=outline_w)

            base_bg = fill_c if fill_c else (_modern_card_spec(th)["bento_cal"] if is_modern else th.paper)
            if has_custom_bg and not fill_c:
                eff_bg = _sample_region_hex(draw, x1 + 2.0, y2 - 5.0, x2 - 2.0, y2 - 1.0, base_bg)
                eff_lunar_bg = _sample_region_hex(draw, x2 - 6.0, y1 + 1.0, x2 - 2.0, y1 + 5.5, base_bg)
            else:
                eff_bg = base_bg
                eff_lunar_bg = base_bg
            eff_mode = "custom" if str(dot_color_mode or "auto").strip().lower() == "custom" else "auto"
            auto_mode = eff_mode == "auto"

            dot_colors = (
                _select_day_event_dots(
                    day_events,
                    source_order=source_order,
                    local_calendar_color=local_calendar_color,
                    max_dots=5,
                    bg_hex=eff_bg,
                    auto_contrast=auto_mode,
                )
                if in_month
                else []
            )
            if auto_mode and dot_colors:
                dot_colors = [
                    ensure_dot_contrast(dc, eff_bg, min_ratio=3.0, is_lunar=False)
                    for dc in dot_colors
                ]

            d_txt = str(d_obj.day)
            # Solar-only day number: use compact lining font & lift upward so dots never touch numerals or border
            if dot_colors:
                lift = 4.5 if cell_h >= 15 else 3.8
                _draw_text_centered(draw, (x1, y1 + 0.5, x2, y2 - lift), d_txt, f.tiny_bold, txt_c, v_sample="0123456789")
                mid_x = (x1 + x2) / 2.0
                dot_cy = y2 - (2.8 if cell_h >= 15 else 2.3)
                dot_r = 1.15
                n_dots = len(dot_colors)
                spacing = 4.6 if n_dots <= 4 else 4.3
                start_dx = mid_x - ((n_dots - 1) * spacing) / 2.0
                for i_dot, dc in enumerate(dot_colors):
                    dx = start_dx + i_dot * spacing
                    draw.ellipse((dx - dot_r, dot_cy - dot_r, dx + dot_r, dot_cy + dot_r), fill=dc)
            else:
                _draw_text_centered(draw, (x1, y1, x2, y2), d_txt, font_use, txt_c, v_sample="0123456789")

            # Lunar marker dot at top-right corner for Mùng 1 & Rằm (borderless, auto high-contrast by default)
            if is_lunar_special:
                ld_r = 1.4 if cell_h < 15 else 1.5
                ld_cx = x2 - 4.0
                ld_cy = y1 + (3.6 if cell_h >= 14 else 3.2)
                custom_lunar = normalize_color_hex(lunar_dot_color, "") if str(lunar_dot_color or "").strip() else ""
                if eff_mode == "custom" and custom_lunar:
                    ld_col = custom_lunar
                else:
                    ld_col = ensure_dot_contrast("", eff_lunar_bg, min_ratio=3.0, is_lunar=True)
                draw.ellipse((ld_cx - ld_r, ld_cy - ld_r, ld_cx + ld_r, ld_cy + ld_r), fill=ld_col)

            hits.append(HitRegion(x1, y1, x2, y2, "select_date", d_obj))


SYS_BOX_X1 = 8
SYS_BOX_Y1 = 27
SYS_BOX_Y2 = 125


@dataclass
class SystemPatchCache:
    """Cached background crop & layout metadata for 2s real-time SYSTEM repaints without full-card redraws."""

    clean_sys_hires: Image.Image
    display_img: Image.Image
    screen_1x: Image.Image
    fonts: Fonts
    theme: ThemePalette
    ss: int
    scale: float
    factor: float
    bezel_ox: int
    bezel_oy: int
    div_x: int
    non_sys_hits: list[HitRegion]
    static_sys_hires: Image.Image | None = None
    static_sys_lang: str = ""
    hdr_end_x: int = 0
    net_lbl_w: int = 0


def _draw_system_static_chrome(
    draw: _ScaledDraw,
    f: Fonts,
    th: ThemePalette,
    lx: int,
    lw: int,
    lang: str,
) -> tuple[int, int]:
    """Draw immutable SYSTEM labels/glyph/separator and return (hdr_end_x, net_lbl_w)."""
    is_en = (lang or "vi").strip().lower() == "en"
    is_mod = is_modern_desktop_style(th)
    hdr_y = 28 if is_mod else (29 if _is_paper(th) else 28)
    glyph_y = 31 if _is_paper(th) else 30
    _draw_section_glyph(draw, lx, glyph_y, th)
    sys_hdr = "SYSTEM" if is_en else "HỆ THỐNG"
    draw.text((lx + 16, hdr_y), sys_hdr, font=f.section, fill=th.accent)
    hdr_end = lx + 16 + _text_width_fast(draw, sys_hdr, f.section) + 6

    draw.text((lx, 64), "CPU", font=f.label, fill=th.ink)
    draw.line((lx, 104, lx + lw, 104), fill=th.divider_soft, width=1)
    draw.text((lx, 107), "NET", font=f.label, fill=th.ink)
    net_lbl_w = _text_width_fast(draw, "NET", f.label)
    return hdr_end, net_lbl_w


def _draw_system_section(
    draw: _ScaledDraw,
    f: Fonts,
    th: ThemePalette,
    lx: int,
    lw: int,
    system_stats: SystemStats,
    temp_unit: str,
    lang: str,
    hits: list[HitRegion],
    static_chrome: tuple[int, int] | None = None,
) -> None:
    is_mod = is_modern_desktop_style(th)
    if static_chrome is None:
        hdr_end, net_lbl_w = _draw_system_static_chrome(draw, f, th, lx, lw, lang)
    else:
        hdr_end, net_lbl_w = static_chrome

    meta_y = 30
    unit_norm = "F" if (temp_unit or "C").strip().upper() == "F" else "C"
    sys_temp_txt = ""
    if system_stats.cpu_temp_c is not None and system_stats.gpu_temp_c is not None:
        sys_temp_txt = (
            f"{format_temp(system_stats.cpu_temp_c, unit_norm, with_unit=True)}"
            f" · GPU {format_temp(system_stats.gpu_temp_c, unit_norm, with_unit=False)}"
        )
    elif system_stats.cpu_temp_c is not None:
        sys_temp_txt = format_temp(system_stats.cpu_temp_c, unit_norm, with_unit=True)
    elif system_stats.gpu_temp_c is not None:
        sys_temp_txt = f"GPU {format_temp(system_stats.gpu_temp_c, unit_norm, with_unit=True)}"

    if sys_temp_txt:
        max_tw = max(24, (lx + lw) - hdr_end)
        tw = _text_width_fast(draw, sys_temp_txt, f.small)
        if tw > max_tw:
            if system_stats.cpu_temp_c is not None and system_stats.gpu_temp_c is not None:
                sys_temp_txt = (
                    f"{convert_temp(system_stats.cpu_temp_c, unit_norm)}°/"
                    f"{format_temp(system_stats.gpu_temp_c, unit_norm, with_unit=True)}"
                )
            sys_temp_txt = _truncate_text(draw, sys_temp_txt, f.small, max_tw)
            tw = _text_width_fast(draw, sys_temp_txt, f.small)
        tx = lx + lw - tw
        draw.text((tx, meta_y), sys_temp_txt, font=f.small, fill=th.muted)
        hits.append(HitRegion(tx - 2, 27, lx + lw, 42, "toggle_temp_unit", None))

    # Row 1: RAM (y = 44..62)
    y_ram = 44
    ram_pct_txt = f"{system_stats.ram_pct}%"
    ram_pct_w = _text_width_fast(draw, ram_pct_txt, f.pct)
    ram_lbl = f"RAM {system_stats.ram_used_gb:.1f}/{system_stats.ram_total_gb:.1f}G"
    ram_lbl_max = max(28, lw - ram_pct_w - 6)
    if _text_width_fast(draw, ram_lbl, f.label) > ram_lbl_max:
        ram_lbl = _truncate_text(draw, ram_lbl, f.label, ram_lbl_max)
    draw.text((lx, y_ram), ram_lbl, font=f.label, fill=th.ink)
    draw.text((lx + lw - ram_pct_w, y_ram), ram_pct_txt, font=f.pct, fill=th.ink)
    _draw_progress_bar(draw, lx, y_ram + 13, lw, 5, system_stats.ram_pct, th, role="ram", compact=True)
    hits.append(HitRegion(lx, 44, lx + lw, 62, "inspect_system", "ram"))

    # Row 2: CPU (y = 64..82)
    y_cpu = 64
    cpu_pct_txt = f"{system_stats.cpu_pct}%"
    cpu_pct_w = _text_width_fast(draw, cpu_pct_txt, f.pct)
    draw.text((lx + lw - cpu_pct_w, y_cpu), cpu_pct_txt, font=f.pct, fill=th.ink)
    _draw_progress_bar(draw, lx, y_cpu + 13, lw, 5, system_stats.cpu_pct, th, role="cpu", compact=True)
    hits.append(HitRegion(lx, 64, lx + lw, 82, "inspect_system", "cpu"))

    # Row 3: GPU (y = 84..102)
    y_gpu = 84
    if system_stats.gpu_pct is not None:
        if system_stats.gpu_vram_used_mb is not None and system_stats.gpu_vram_total_mb:
            vram_u = system_stats.gpu_vram_used_mb / 1024.0
            vram_t = system_stats.gpu_vram_total_mb / 1024.0
            gpu_lbl = f"GPU {vram_u:.1f}/{vram_t:.1f}G"
        else:
            gpu_lbl = "GPU"
        gpu_pct_txt = f"{system_stats.gpu_pct}%"
        gpu_val = system_stats.gpu_pct
    else:
        gpu_lbl = "GPU"
        gpu_pct_txt = "N/A"
        gpu_val = 0
    gpu_pct_w = _text_width_fast(draw, gpu_pct_txt, f.pct)
    if gpu_lbl != "GPU":
        gpu_lbl_max = max(28, lw - gpu_pct_w - 6)
        if _text_width_fast(draw, gpu_lbl, f.label) > gpu_lbl_max:
            gpu_lbl = _truncate_text(draw, gpu_lbl, f.label, gpu_lbl_max)
    draw.text((lx, y_gpu), gpu_lbl, font=f.label, fill=th.ink)
    draw.text((lx + lw - gpu_pct_w, y_gpu), gpu_pct_txt, font=f.pct, fill=th.ink)
    _draw_progress_bar(draw, lx, y_gpu + 13, lw, 5, gpu_val, th, role="gpu", compact=True)
    hits.append(HitRegion(lx, 84, lx + lw, 102, "inspect_system", "gpu"))

    # Row 4: NET (y = 104..123)
    y_net = 107
    down_bps = getattr(system_stats, "net_down_bytes_per_sec", None)
    up_bps = getattr(system_stats, "net_up_bytes_per_sec", None)
    down_txt = format_net_speed(down_bps, lang=lang)
    up_txt = format_net_speed(up_bps, lang=lang)

    if is_mod:
        spec = _modern_card_spec(th)
        down_arrow_c = spec["bar_ram"]
        up_arrow_c = spec["bar_cpu"]
    else:
        down_arrow_c = th.accent
        up_arrow_c = th.warn if not th.is_dark else th.fill

    net_font = f.small_bold
    arrow_w = 7
    gap_pair = 7
    max_net_w = max(40, lw - net_lbl_w - 6)
    down_w = _text_width_fast(draw, down_txt, net_font)
    up_w = _text_width_fast(draw, up_txt, net_font)
    total_net_w = arrow_w + down_w + gap_pair + arrow_w + up_w
    if total_net_w > max_net_w:
        net_font = f.tiny_bold
        gap_pair = 5
        down_w = _text_width_fast(draw, down_txt, net_font)
        up_w = _text_width_fast(draw, up_txt, net_font)
        total_net_w = arrow_w + down_w + gap_pair + arrow_w + up_w
    if total_net_w > max_net_w:
        half_w = max(14, (max_net_w - arrow_w * 2 - gap_pair) // 2)
        down_txt = _truncate_text(draw, down_txt, net_font, half_w)
        up_txt = _truncate_text(draw, up_txt, net_font, half_w)
        down_w = _text_width_fast(draw, down_txt, net_font)
        up_w = _text_width_fast(draw, up_txt, net_font)
        total_net_w = arrow_w + down_w + gap_pair + arrow_w + up_w

    nx_cur = lx + lw - total_net_w
    arrow_cy = y_net + 7.0
    down_fg = th.muted if down_txt == "--" else th.ink
    up_fg = th.muted if up_txt == "--" else th.ink
    _draw_net_arrow(draw, nx_cur + 2.5, arrow_cy, "down", down_arrow_c)
    draw.text((nx_cur + arrow_w, y_net + 1), down_txt, font=net_font, fill=down_fg)
    nx_cur += arrow_w + down_w + gap_pair
    _draw_net_arrow(draw, nx_cur + 2.5, arrow_cy, "up", up_arrow_c)
    draw.text((nx_cur + arrow_w, y_net + 1), up_txt, font=net_font, fill=up_fg)
    hits.append(HitRegion(lx, 104, lx + lw, 123, "inspect_system", "net"))


def _draw_meeting_pill(
    draw: ImageDraw.ImageDraw,
    f: Fonts,
    th: ThemePalette,
    label: str,
    url: str,
    right_x: int,
    y: int,
    hits: list[HitRegion],
) -> int:
    txt_w = _text_width(draw, label, f.tiny_bold)
    btn_w = txt_w + 10
    x1 = right_x - btn_w
    y1 = y
    x2 = right_x
    y2 = y + 14
    if is_modern_desktop_style(th):
        draw.rounded_rectangle((x1, y1, x2, y2), radius=5, fill=th.accent)
    else:
        draw.rectangle((x1, y1, x2, y2), fill=th.accent, outline=th.accent_dark, width=1)
    _draw_text_centered(draw, (x1, y1, x2, y2), label, f.tiny_bold, "#FFFFFF")
    hits.append(HitRegion(x1, y1, x2, y2, "open_url", url))
    return btn_w + 5


def _render_screen_hires(
    calendar_data: CalendarSummary,
    weather_data: WeatherData,
    system_stats: SystemStats,
    owner_name: str = "Desk Widget",
    owner_align: str = "center",
    theme_mode: str = "auto",
    style: str = "serif",
    temp_unit: str = "C",
    lang: str = "vi",
    logo_path: str | None = None,
    bg_path: str | None = None,
    ss: int = 2,
    now: datetime | None = None,
    view_year: int | None = None,
    view_month: int | None = None,
    selected_date: date | None = None,
    selected_weather_date: date | None = None,
    logo_pos: str = "before_title",
    bg_pos: str = "cover",
    bg_tone: str = "original",
    bg_zoom: float = 1.0,
    bg_offset_x: float = 0.0,
    bg_offset_y: float = 0.0,
    bg_opacity: float | None = None,
    source_order: list[str] | None = None,
    local_calendar_color: str | None = None,
    dot_color_mode: str = "auto",
    lunar_dot_color: str = "",
) -> tuple[Image.Image, list[HitRegion], ThemePalette, Image.Image, Fonts, int]:
    """Render screen internally at `ss`x supersampled resolution (logical 480x224 coords)."""
    if now is None:
        now = datetime.now()

    is_en = (lang or "vi").strip().lower() == "en"
    th = resolve_theme(theme_mode, now=now, style=style)
    today = now.date()
    vy = view_year or today.year
    vm = view_month or today.month
    div_x = 202
    s = max(1, int(ss))
    cw, ch = SCREEN_W * s, SCREEN_H * s
    is_modern = is_modern_desktop_style(th)

    active_bg_path = ""
    outer_mask: Image.Image | None = None
    no_bg = str(bg_path or "").strip().lower() == "__none__"
    eff_bg_path = None if no_bg else bg_path
    is_opaque_bg = (not no_bg) and _bg_is_opaque_photo(eff_bg_path)
    opaque_user_bg = is_modern and is_opaque_bg
    eff_op = max(0.10, min(1.0, float(bg_opacity))) if bg_opacity is not None else None
    if is_modern:
        spec = _modern_card_spec(th)
        outer_r = int(round(spec["outer_r"] * s))
        outer_mask = Image.new("L", (cw, ch), 0)
        ImageDraw.Draw(outer_mask).rounded_rectangle((0, 0, cw - 1, ch - 1), radius=outer_r, fill=255)
        img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        shell_layer = Image.new("RGBA", (cw, ch), (*_hex_to_rgb(th.paper), 255))
        img.paste(shell_layer, (0, 0), outer_mask)
        if opaque_user_bg:
            active_bg_path = _apply_widget_background(
                img,
                eff_bg_path,
                div_x * s,
                127 * s,
                154 * s,
                th.is_dark,
                bg_pos=bg_pos,
                outer_mask=outer_mask,
                photo_alpha=(eff_op if eff_op is not None else 0.80),
                bg_tone=bg_tone,
                bg_zoom=bg_zoom,
                bg_offset_x=bg_offset_x,
                bg_offset_y=bg_offset_y,
            )
    elif _is_paper(th):
        img = _get_paper_texture(cw, ch, th).copy()
        if not no_bg:
            active_bg_path = _apply_widget_background(
                img,
                eff_bg_path,
                div_x * s,
                127 * s,
                154 * s,
                th.is_dark,
                bg_pos=bg_pos,
                photo_alpha=eff_op,
                emblem_alpha=eff_op,
                bg_tone=bg_tone,
                bg_zoom=bg_zoom,
                bg_offset_x=bg_offset_x,
                bg_offset_y=bg_offset_y,
            )
    else:
        img = Image.new("RGBA", (cw, ch), th.paper)
        if not no_bg:
            active_bg_path = _apply_widget_background(
                img,
                eff_bg_path,
                div_x * s,
                127 * s,
                154 * s,
                th.is_dark,
                bg_pos=bg_pos,
                photo_alpha=eff_op,
                emblem_alpha=eff_op,
                bg_tone=bg_tone,
                bg_zoom=bg_zoom,
                bg_offset_x=bg_offset_x,
                bg_offset_y=bg_offset_y,
            )

    if (not is_modern) and is_opaque_bg and eff_op is not None and eff_op > 0.25:
        # Frosted readability scrim behind text zones so vivid wallpapers never hurt legibility
        scrim_a = max(0, min(162, int(round((eff_op - 0.18) * 190))))
        if scrim_a > 0:
            s_layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
            s_draw = _ScaledDraw(ImageDraw.Draw(s_layer), scale=float(s), img=s_layer)
            s_fill = (*_hex_to_rgb(th.paper), scrim_a)
            s_draw.rounded_rectangle((6, 2, SCREEN_W - 7, 23), radius=6, fill=s_fill)
            s_draw.rounded_rectangle((5, 27, div_x - 4, SCREEN_H - 5), radius=6, fill=s_fill)
            s_draw.rounded_rectangle((div_x + 4, 27, SCREEN_W - 6, SCREEN_H - 5), radius=6, fill=s_fill)
            img.alpha_composite(s_layer, (0, 0))

    draw = _ScaledDraw(ImageDraw.Draw(img), scale=float(s), img=img)
    f = Fonts(style=th.style, scale=float(s))
    hits: list[HitRegion] = []

    if is_modern:
        spec = _modern_card_spec(th)
        if opaque_user_bg:
            b_alpha = max(132, min(202, int(round(124 + 74 * (eff_op if eff_op is not None else 0.80)))))
        else:
            b_alpha = 255
        b_out = (*_hex_to_rgb(spec["bento_border"]), 255)
        b_layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        b_draw = _ScaledDraw(ImageDraw.Draw(b_layer), scale=float(s), img=b_layer)
        if opaque_user_bg:
            hdr_fill = (*_hex_to_rgb(th.paper), max(138, min(206, b_alpha)))
            b_draw.rounded_rectangle((4, 2, SCREEN_W - 5, 24), radius=9, fill=hdr_fill)
        for (bx1, by1, bx2, by2), b_key in (
            ((5, 27, 199, 125), "bento_sys"),
            ((5, 129, 199, 219), "bento_wx"),
            ((204, 27, 475, 219), "bento_cal"),
        ):
            b_fill = (*_hex_to_rgb(spec[b_key]), b_alpha)
            b_draw.rounded_rectangle((bx1, by1, bx2, by2), radius=spec["inner_r"], fill=b_fill, outline=b_out, width=1)
        img.alpha_composite(b_layer, (0, 0))
        if not opaque_user_bg and not no_bg:
            # Render transparent PNG custom background or default watermark smoothly above Bento surface
            def_em_a = 0.52 if (eff_bg_path and os.path.exists(str(eff_bg_path))) else 0.36
            active_bg_path = _apply_widget_background(
                img,
                eff_bg_path,
                div_x * s,
                127 * s,
                154 * s,
                th.is_dark,
                bg_pos=bg_pos,
                outer_mask=outer_mask,
                emblem_alpha=(eff_op if (eff_op is not None and eff_bg_path and os.path.exists(str(eff_bg_path))) else def_em_a),
                bg_tone=bg_tone,
                bg_zoom=bg_zoom,
                bg_offset_x=bg_offset_x,
                bg_offset_y=bg_offset_y,
            )
        draw.rounded_rectangle((0, 0, SCREEN_W - 1, SCREEN_H - 1), radius=spec["outer_r"], outline=th.card_border, width=1)
    elif _is_paper(th):
        draw.rectangle((0, 0, SCREEN_W - 1, SCREEN_H - 1), outline=th.card_border, width=1)
        for cx, cy in ((4, 4), (SCREEN_W - 5, 4), (4, SCREEN_H - 5), (SCREEN_W - 5, SCREEN_H - 5)):
            draw.point((cx, cy), fill=th.accent)

    # 1. Top Header Bar (align all items along exact visual centerline y = 12.5)
    bar_mid_y = 12.5

    def _y_for_mid(sample: str, font) -> float:
        box = draw.textbbox((0, 0), sample, font=font)
        return bar_mid_y - ((box[1] + box[3]) / (2.0 * s))

    badge_d = 17
    badge_gap = 5
    resolved_badge_path = (active_bg_path or _default_emblem_path(th.is_dark)) if logo_path == "__widget_bg__" else logo_path
    badge = _load_circle_logo(resolved_badge_path, size=badge_d * s, border_color=th.border_muted, fill_bg=th.paper)
    l_pos = (logo_pos or "before_title").strip().lower()
    if l_pos not in ("before_title", "after_title", "far_left", "far_right"):
        l_pos = "before_title"

    left_x0 = 10
    if badge is not None and l_pos == "far_left":
        by = int(round((bar_mid_y - badge_d / 2.0) * s))
        img.alpha_composite(badge, (int(round(left_x0 * s)), by))
        left_x0 += badge_d + badge_gap

    weekdays = EN_WEEKDAYS if is_en else VN_WEEKDAYS
    wd = weekdays[now.weekday()]
    date_str = f"{wd} {now.strftime('%d/%m')}"
    draw.text((left_x0, _y_for_mid("H0", f.header_date)), date_str, font=f.header_date, fill=th.ink)
    date_w = _text_width(draw, date_str, f.header_date)
    left_end = left_x0 + date_w

    hdr_right = system_stats.gpu_name
    hdr_w = _text_width(draw, hdr_right, f.header_sub)
    right_edge = SCREEN_W - 10
    if badge is not None and l_pos == "far_right":
        bx_far = right_edge - badge_d
        by = int(round((bar_mid_y - badge_d / 2.0) * s))
        img.alpha_composite(badge, (int(round(bx_far * s)), by))
        right_edge = bx_far - badge_gap
    right_start = right_edge - hdr_w
    draw.text((right_start, _y_for_mid("RTX", f.header_sub)), hdr_right, font=f.header_sub, fill=th.muted)

    owner_clean = owner_name.strip()
    if owner_clean:
        avail_left = left_end + 10
        avail_right = right_start - 10
        avail_w = max(40, avail_right - avail_left)

        inline_badge = badge if l_pos in ("before_title", "after_title") else None
        badge_w = (badge_d + badge_gap) if inline_badge is not None else 0

        owner_font = f.header_date
        text_w = _text_width(draw, owner_clean, owner_font)
        if badge_w + text_w > avail_w:
            font_file = "palab.ttf" if _is_paper(th) else "segoeuib.ttf"
            for sz in (13, 12, 11, 10):
                cand_font = _load_font(font_file, int(round(sz * s)))
                cand_w = _text_width(draw, owner_clean, cand_font)
                owner_font = cand_font
                text_w = cand_w
                if badge_w + text_w <= avail_w:
                    break

        total_w = badge_w + text_w
        align = (owner_align or "center").strip().lower()
        if align == "left":
            ox = avail_left
        elif align == "right":
            ox = max(avail_left, avail_right - total_w)
        else:
            ideal_center = (SCREEN_W - total_w) // 2
            ox = max(avail_left, min(ideal_center, avail_right - total_w))

        by = int(round((bar_mid_y - badge_d / 2.0) * s))
        if inline_badge is not None and l_pos == "before_title":
            img.alpha_composite(inline_badge, (int(round(ox * s)), by))
            ox += badge_w
        text_avail = (avail_right - ox - (badge_w if l_pos == "after_title" and inline_badge is not None else 0))
        owner_trunc = _truncate_text(draw, owner_clean, owner_font, max(20, text_avail))
        draw.text((ox, _y_for_mid("Hp", owner_font)), owner_trunc, font=owner_font, fill=th.accent)
        if inline_badge is not None and l_pos == "after_title":
            tw_drawn = _text_width(draw, owner_trunc, owner_font)
            img.alpha_composite(inline_badge, (int(round((ox + tw_drawn + badge_gap) * s)), by))
    elif badge is not None and l_pos in ("before_title", "after_title"):
        by = int(round((bar_mid_y - badge_d / 2.0) * s))
        img.alpha_composite(badge, (int(round(((SCREEN_W - badge_d) // 2) * s)), by))

    if not is_modern:
        if not _is_paper(th):
            _draw_fineline_rule(draw, div_x, 30, div_x, SCREEN_H - 8, th.ink, th.accent, with_dots=False)

    # 2. Left Column: RAM / CPU / GPU + 7-day Weather
    lx = 10
    lw = div_x - lx - 10
    sys_x2 = div_x - 4
    clean_sys_hires = img.crop((SYS_BOX_X1 * s, SYS_BOX_Y1 * s, sys_x2 * s, SYS_BOX_Y2 * s))
    unit_norm = "F" if (temp_unit or "C").strip().upper() == "F" else "C"
    _draw_system_section(draw, f, th, lx, lw, system_stats, unit_norm, lang, hits)

    if not is_modern:
        _draw_fineline_rule(draw, lx, 127, lx + lw, 127, th.divider_soft, th.accent, with_dots=_is_paper(th))

    # Weather (Today + interactive 7-day strip)
    wy = 132 if is_modern else 131
    city_disp = format_city_name(weather_data.city, lang)
    if weather_data.error:
        draw.text((lx, wy), f"{city_disp}: {weather_data.error[:22]}", font=f.small, fill=th.accent)
    else:
        _draw_weather_icon(draw, lx, wy + 1, weather_data.current_icon, th)
        temp_txt = format_temp(weather_data.current_temp, unit_norm, with_unit=True)
        temp_w = _text_width(draw, temp_txt, f.small_bold)
        cur_is_day = bool(getattr(weather_data, "current_is_day", True))
        cur_desc_disp = weather_desc_for_lang(
            weather_data.current_code,
            weather_data.current_desc,
            lang,
            is_day=cur_is_day,
        )
        badge = select_weather_alert_badge(weather_data, lang=lang)
        city_x = lx + 17
        right_edge_wx = lx + lw

        if badge is not None:
            b_lbl = str(badge.get("label") or "").strip()
            b_kind = str(badge.get("kind") or "").strip().lower()
            b_score = int(badge.get("score") or 1)
            b_bg, b_fg = _weather_badge_colors(b_kind, b_score, th)
            b_w = _text_width(draw, b_lbl, f.tiny_bold) + 8
            bx2 = right_edge_wx
            bx1 = max(city_x + temp_w + 8, bx2 - b_w)
            by1 = wy
            by2 = wy + 13
            b_rad = 5 if is_modern else 3
            draw.rounded_rectangle((bx1, by1, bx2, by2), radius=b_rad, fill=b_bg)
            _draw_text_centered(draw, (bx1, by1, bx2, by2), b_lbl, f.tiny_bold, b_fg, v_sample="AQIV0123456789.")
            # CRITICAL: register open_weather_metric BEFORE open_weather_today so _find_hit hits badge first!
            hits.append(HitRegion(bx1 - 1, by1 - 1, bx2 + 1, by2 + 1, "open_weather_metric", b_kind))
            left_limit = bx1 - 4
        else:
            left_limit = right_edge_wx

        avail_row1 = max(temp_w, left_limit - city_x)
        # Reserve horizontal space for temperature (and badge above) FIRST, then city & description.
        space_w = _text_width(draw, " ", f.small_bold)
        raw_city_w = _text_width(draw, city_disp, f.small_bold)
        raw_desc_w = _text_width(draw, cur_desc_disp, f.small) if cur_desc_disp else 0

        if badge is not None:
            city_budget = max(0, avail_row1 - temp_w - space_w)
            city_drawn = _truncate_text(draw, city_disp, f.small_bold, city_budget) if city_budget >= 16 else ""
            city_temp = f"{city_drawn} {temp_txt}" if city_drawn else temp_txt
            draw.text((city_x, wy), city_temp, font=f.small_bold, fill=th.ink)
            ct_w = _text_width(draw, city_temp, f.small_bold)
            rem_desc = left_limit - (city_x + ct_w + 5)
            # Only draw description between city_temp and badge when city wasn't truncated and room is generous
            if cur_desc_disp and city_drawn == city_disp and rem_desc >= 48:
                desc_txt = _truncate_text(draw, cur_desc_disp, f.small, rem_desc)
                draw.text((left_limit - _text_width(draw, desc_txt, f.small), wy + 1), desc_txt, font=f.small, fill=th.muted)
        else:
            # Reserve at least up to min(raw_desc_w, 48) for description if city is very long
            desc_reserve = min(raw_desc_w + 6, 54) if raw_desc_w > 0 else 0
            city_budget = max(0, avail_row1 - temp_w - space_w - desc_reserve)
            if raw_city_w <= avail_row1 - temp_w - space_w - 6:
                city_drawn = city_disp
            else:
                city_drawn = _truncate_text(draw, city_disp, f.small_bold, max(city_budget, avail_row1 - temp_w - space_w - min(raw_desc_w + 5, 36)))
            city_temp = f"{city_drawn} {temp_txt}" if city_drawn else temp_txt
            if _text_width(draw, city_temp, f.small_bold) > avail_row1:
                city_temp = temp_txt
            draw.text((city_x, wy), city_temp, font=f.small_bold, fill=th.ink)
            ct_w = _text_width(draw, city_temp, f.small_bold)
            rem_desc = right_edge_wx - (city_x + ct_w + 5)
            if cur_desc_disp and rem_desc >= 20:
                desc_txt = _truncate_text(draw, cur_desc_disp, f.small, rem_desc)
                draw.text((right_edge_wx - _text_width(draw, desc_txt, f.small), wy + 1), desc_txt, font=f.small, fill=th.muted)

        hi_s = format_temp(weather_data.today_max, unit_norm, with_unit=False)
        lo_s = format_temp(weather_data.today_min, unit_norm, with_unit=False)
        hi_lo = f"H:{hi_s} L:{lo_s}" if is_en else f"C:{hi_s} T:{lo_s}"
        rain_lbl = "Rain" if is_en else "Mưa"
        today_base = f"{hi_lo} · {rain_lbl} {weather_data.today_rain_prob}%"
        if weather_data.current_wind > 0:
            with_wind = f"{today_base} · {weather_data.current_wind}km/h"
            today_line = with_wind if _text_width(draw, with_wind, f.small) <= lw else today_base
        else:
            today_line = today_base
        draw.text((lx, wy + 16), _truncate_text(draw, today_line, f.small, lw), font=f.small, fill=th.ink)
        hits.append(HitRegion(lx, wy, lx + lw, wy + 31, "open_weather_today", None))

        if weather_data.weekly:
            days_7 = weather_data.weekly[:7]
            col_w = lw // max(1, len(days_7))
            fy = wy + 33
            box_h = 52
            for idx, day in enumerate(days_7):
                cx = lx + idx * col_w
                x1, y1, x2, y2 = cx, fy, cx + col_w - 2, fy + box_h
                is_today_w = day.date_obj == today
                is_sel_w = selected_weather_date is not None and day.date_obj == selected_weather_date

                fill_w = th.event_bg if is_sel_w else (th.today_bg if is_today_w else None)
                out_w = th.accent if is_sel_w else (th.border_muted if is_today_w else None)
                out_thick = 2 if is_sel_w else 1
                if fill_w or out_w:
                    if is_modern:
                        draw.rounded_rectangle((x1, y1, x2, y2), radius=7, fill=fill_w, outline=out_w, width=out_thick)
                    else:
                        draw.rectangle((x1, y1, x2, y2), fill=fill_w, outline=out_w, width=out_thick)

                wd_disp = day_abbr_for_lang(day.date_obj, day.weekday, lang)
                wd_c = (th.warn if th.style == "xiaomi" else th.accent) if day.date_obj.weekday() >= 5 else th.ink
                _draw_text_centered(draw, (x1, y1 + 1, x2, y1 + 13), wd_disp, f.tiny_bold, wd_c, v_sample="T2CN")

                _draw_weather_icon(draw, x1 + (x2 - x1 - 14) // 2, y1 + 14, day.icon, th)

                hi_txt = format_temp(day.temp_max, unit_norm, with_unit=False)
                lo_txt = format_temp(day.temp_min, unit_norm, with_unit=False)
                _draw_text_centered(draw, (x1, y1 + 29, x2, y1 + 39), hi_txt, f.tiny_bold, th.ink, v_sample="0123456789")
                _draw_text_centered(draw, (x1, y1 + 39, x2, y1 + 49), lo_txt, f.tiny, th.muted, v_sample="0123456789")

                hits.append(HitRegion(x1, y1, x2, y2, "select_weather_day", day))

    # 3. Right Column (Calendar): HÔM NAY / TODAY + 1-click app buttons + 1-Month Calendar
    rx = div_x + 12
    rw = SCREEN_W - rx - 10
    cal_hdr_y = 28 if is_modern else (29 if _is_paper(th) else 29)
    cal_meta_y = 29 if is_modern else (30 if _is_paper(th) else 30)
    draw.text((rx, cal_hdr_y), "TODAY" if is_en else "HÔM NAY", font=f.section, fill=th.accent)
    done_txt = f"done {calendar_data.done_count}" if is_en else f"đã xong {calendar_data.done_count}"
    draw.text((rx + rw - _text_width(draw, done_txt, f.small), cal_meta_y), done_txt, font=f.small, fill=th.muted)

    ey = 45
    month_top_y = 88

    def _draw_today_event_item(
        ev: Any,
        top_cap_y: float,
        time_font,
        title_font,
        line_step: float,
        bullet_r: float,
        indent_x: float,
        gap_time_title: int,
    ) -> float:
        """Render a single bulleted event item (max 2 lines, '...' truncation, pill-safe). Returns bottom cap Y."""
        t_color = th.muted if ev.is_done else (th.accent if ev.is_ongoing else th.ink)
        title_color = th.muted if ev.is_done else th.ink
        bullet_color = th.muted if ev.is_done else th.accent

        t_off_time, cap_h_time = _font_metrics_logical(draw, time_font, "0123456789H")
        t_off_title, cap_h_title = _font_metrics_logical(draw, title_font, "H0g")
        ref_cap_h = max(cap_h_time, cap_h_title)

        # Crisp circular bullet dot '•' aligned optically to line 1 midline
        b_cx = rx + bullet_r + 0.5
        b_cy = top_cap_y + ref_cap_h * 0.5
        draw.ellipse((b_cx - bullet_r, b_cy - bullet_r, b_cx + bullet_r, b_cy + bullet_r), fill=bullet_color)

        btn_w = 0
        links = extract_meeting_links(ev, lang=lang) if not ev.is_done else []
        pill_y = max(43, int(round(top_cap_y + (ref_cap_h - 14.0) * 0.5)))
        if links:
            btn_lbl, btn_url = links[0]
            btn_w = _draw_meeting_pill(draw, f, th, btn_lbl, btn_url, rx + rw, pill_y, hits)

        t_str = format_event_time(ev, lang)
        t_w = _text_width(draw, t_str, time_font)
        tx = rx + indent_x
        y_time = top_cap_y - t_off_time
        draw.text((tx, y_time), t_str, font=time_font, fill=t_color)
        if ev.is_done:
            strike_y = top_cap_y + ref_cap_h * 0.52
            draw.line((tx, strike_y, tx + t_w, strike_y), fill=th.muted, width=1)

        label_title = f"[{ev.calendar_name}] {ev.title}" if ev.calendar_name else ev.title
        line1_x = tx + t_w + gap_time_title
        max_w1 = int(round((rx + rw - btn_w) - line1_x))
        max_w2 = int(round((rx + rw) - tx))
        wrapped = _wrap_two_lines_split(draw, label_title, title_font, max_w1, max_w2)

        y_line1 = top_cap_y - t_off_title
        bottom_cap_y = top_cap_y + ref_cap_h
        if wrapped:
            l1 = wrapped[0]
            if l1:
                draw.text((line1_x, y_line1), l1, font=title_font, fill=title_color)
                if ev.is_done:
                    l1_w = _text_width(draw, l1, title_font)
                    sy1 = top_cap_y + ref_cap_h * 0.52
                    draw.line((line1_x, sy1, line1_x + l1_w, sy1), fill=th.muted, width=1)
            if len(wrapped) >= 2 and wrapped[1]:
                l2 = wrapped[1]
                l2_cap_y = top_cap_y + line_step
                # Ensure line 2 never collides with pill bottom (pill height 14)
                if btn_w > 0:
                    pill_bottom = pill_y + 14
                    if l2_cap_y < pill_bottom + 1.0:
                        l2_cap_y = float(pill_bottom + 1.0)
                draw.text((tx, l2_cap_y - t_off_title), l2, font=title_font, fill=title_color)
                if ev.is_done:
                    l2_w = _text_width(draw, l2, title_font)
                    sy2 = l2_cap_y + cap_h_title * 0.52
                    draw.line((tx, sy2, tx + l2_w, sy2), fill=th.muted, width=1)
                bottom_cap_y = l2_cap_y + cap_h_title

        hits.append(HitRegion(rx, int(round(top_cap_y - 1)), int(round(rx + rw - btn_w)), int(round(top_cap_y + ref_cap_h + 1)), "select_date", today))
        if bottom_cap_y > top_cap_y + ref_cap_h + 1:
            hits.append(HitRegion(rx, int(round(top_cap_y + ref_cap_h + 1)), rx + rw, int(round(bottom_cap_y + 1)), "select_date", today))
        return bottom_cap_y

    if not calendar_data.has_urls:
        msg1 = "No Google Calendar .ics link" if is_en else "Chưa có link .ics Google Calendar"
        msg2 = "Right-click → Settings to add link." if is_en else "Chuột phải → Cài đặt để dán link."
        draw.text((rx, ey), msg1, font=f.event_time, fill=th.ink)
        draw.text((rx, ey + 16), msg2, font=f.small, fill=th.muted)
    elif calendar_data.error and not calendar_data.events_today and not calendar_data.upcoming_events:
        err_prefix = "Calendar error:" if is_en else "Lỗi lịch:"
        err_lines = _wrap_lines(draw, f"{err_prefix} {calendar_data.error}", f.small, rw, max_lines=2)
        for i, line in enumerate(err_lines):
            draw.text((rx, ey + i * 14), line, font=f.small, fill=th.accent)
    elif len(calendar_data.events_today) == 1:
        # Single event today: enlarged font, bullet '•', max 2 lines with '...' truncation
        ev0 = calendar_data.events_today[0]
        bottom_y = _draw_today_event_item(
            ev0,
            top_cap_y=float(ey + 2),
            time_font=f.event_time_lg,
            title_font=f.event_title_lg,
            line_step=14.0,
            bullet_r=2.1,
            indent_x=10.0,
            gap_time_title=5,
        )
        month_top_y = max(88, int(math.ceil(bottom_y + 5)))
    elif len(calendar_data.events_today) >= 2:
        # Multiple events today: compact font, bullet '•' on EACH item, max 2 lines per event + '...' truncation
        has_more = len(calendar_data.events_today) > 2
        cur_y = 43.0 if has_more else float(ey)
        for ev_idx, ev in enumerate(calendar_data.events_today[:2]):
            bottom_y = _draw_today_event_item(
                ev,
                top_cap_y=cur_y,
                time_font=f.event_time,
                title_font=f.event_title,
                line_step=10.0 if has_more else 10.5,
                bullet_r=1.65,
                indent_x=8.5,
                gap_time_title=4,
            )
            cur_y = bottom_y + (3.0 if ev_idx == 0 else 2.5)
        if has_more:
            n_more = len(calendar_data.events_today) - 2
            more_txt = (
                f"+{n_more} more events (click to view)"
                if is_en
                else f"+{n_more} sự kiện khác (bấm để xem)"
            )
            t_off_m, cap_h_m = _font_metrics_logical(draw, f.tiny, "H0")
            draw.text((rx + 8.5, cur_y - t_off_m), _truncate_text(draw, more_txt, f.tiny, rw - 9), font=f.tiny, fill=th.accent)
            hits.append(HitRegion(rx, int(round(cur_y - 1)), rx + rw, int(round(cur_y + cap_h_m + 1)), "select_date", today))
            cur_y += cap_h_m + 2.5
        # Keep inline month grid cleanly inside card bounds even for 6-row months (e.g. Aug 2026)
        month_top_y = max(88, min(102, int(math.ceil(cur_y + 2.5))))
    else:
        no_ev_txt = "No events today" if is_en else "Không có sự kiện hôm nay"
        draw.text((rx, ey), no_ev_txt, font=f.event_title, fill=th.muted)
        if calendar_data.upcoming_events:
            ev0 = calendar_data.upcoming_events[0]
            btn_w = 0
            links = extract_meeting_links(ev0, lang=lang)
            if links:
                btn_lbl, btn_url = links[0]
                btn_w = _draw_meeting_pill(draw, f, th, btn_lbl, btn_url, rx + rw, ey + 16, hits)
            d_str = ev0.start.strftime("%d/%m")
            t_str = format_event_time(ev0, lang)
            prefix = f"[{ev0.calendar_name}] " if ev0.calendar_name else ""
            up_lbl = "Upcoming" if is_en else "Sắp tới"
            next_txt = _truncate_text(draw, f"{up_lbl}: {d_str} · {t_str} · {prefix}{ev0.title}", f.small, rw - btn_w)
            draw.text((rx, ey + 17), next_txt, font=f.small, fill=th.ink)
            hits.append(HitRegion(rx, ey + 15, rx + rw - btn_w, ey + 31, "select_date", ev0.start.date()))

    _draw_inline_month_grid(
        draw,
        f,
        th,
        calendar_data,
        today,
        vy,
        vm,
        selected_date,
        rx,
        rw,
        month_top_y,
        hits,
        lang=lang,
        source_order=source_order,
        local_calendar_color=local_calendar_color,
        dot_color_mode=dot_color_mode,
        lunar_dot_color=lunar_dot_color,
        has_custom_bg=bool(active_bg_path),
    )

    out_screen = img if is_modern else img.convert("RGB")
    return out_screen, hits, th, clean_sys_hires, f, div_x


def render_screen(
    calendar_data: CalendarSummary,
    weather_data: WeatherData,
    system_stats: SystemStats,
    owner_name: str = "Desk Widget",
    owner_align: str = "center",
    theme_mode: str = "auto",
    style: str = "serif",
    temp_unit: str = "C",
    lang: str = "vi",
    logo_path: str | None = None,
    bg_path: str | None = None,
    now: datetime | None = None,
    view_year: int | None = None,
    view_month: int | None = None,
    selected_date: date | None = None,
    selected_weather_date: date | None = None,
    logo_pos: str = "before_title",
    bg_pos: str = "cover",
    bg_tone: str = "original",
    bg_zoom: float = 1.0,
    bg_offset_x: float = 0.0,
    bg_offset_y: float = 0.0,
    bg_opacity: float | None = None,
    source_order: list[str] | None = None,
    local_calendar_color: str | None = None,
    dot_color_mode: str = "auto",
    lunar_dot_color: str = "",
) -> tuple[Image.Image, list[HitRegion], ThemePalette]:
    """Render crisp 480x224 screen image (2x supersampled), hit regions, and active theme."""
    hires, hits, th, _, _, _ = _render_screen_hires(
        calendar_data,
        weather_data,
        system_stats,
        owner_name=owner_name,
        owner_align=owner_align,
        theme_mode=theme_mode,
        style=style,
        temp_unit=temp_unit,
        lang=lang,
        logo_path=logo_path,
        bg_path=bg_path,
        ss=2,
        now=now,
        view_year=view_year,
        view_month=view_month,
        selected_date=selected_date,
        selected_weather_date=selected_weather_date,
        logo_pos=logo_pos,
        bg_pos=bg_pos,
        bg_tone=bg_tone,
        bg_zoom=bg_zoom,
        bg_offset_x=bg_offset_x,
        bg_offset_y=bg_offset_y,
        bg_opacity=bg_opacity,
        source_order=source_order,
        local_calendar_color=local_calendar_color,
        dot_color_mode=dot_color_mode,
        lunar_dot_color=lunar_dot_color,
    )
    return hires.resize((SCREEN_W, SCREEN_H), Image.Resampling.LANCZOS), hits, th


def wrap_esl_bezel(
    screen_img: Image.Image, th: ThemePalette, bezel_scale: float = 1.0
) -> tuple[Image.Image, tuple[int, int]]:
    s = float(bezel_scale)
    pad_left = int(round(44 * s))
    pad_right = int(round(34 * s))
    pad_top = int(round(16 * s))
    pad_bottom = int(round(20 * s))
    w = pad_left + screen_img.width + pad_right
    h = pad_top + screen_img.height + pad_bottom

    frame = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = _ScaledDraw(ImageDraw.Draw(frame), scale=s, img=frame)
    lw = w / s
    lh = h / s

    draw.rounded_rectangle((0, 0, lw - 1, lh - 1), radius=14, fill=th.bezel, outline=th.bezel_border, width=2)
    sx, sy = pad_left, pad_top
    draw.rectangle(
        (44 - 2, 16 - 2, 44 + (screen_img.width / s) + 1, 16 + (screen_img.height / s) + 1),
        outline=th.bezel_shadow,
        width=2,
    )
    frame.paste(screen_img, (sx, sy))

    bx = 12
    by1, by2 = 24, lh - 24
    strip_bg = "#383935" if th.is_dark else "#FFFFFF"
    bar_fg = "#DCDCD6" if th.is_dark else "#222222"
    draw.rectangle((bx - 2, by1 - 2, bx + 18, by2 + 2), fill=strip_bg, outline=th.border_muted, width=1)
    y_cur = by1 + 2
    pattern = [2, 1, 3, 1, 1, 2, 1, 2, 3, 1, 1, 2, 2, 1, 3, 1, 2, 1, 1, 2, 3, 1, 2]
    idx = 0
    while y_cur < by2 - 4:
        bar_h = pattern[idx % len(pattern)]
        if idx % 2 == 0:
            draw.rectangle((bx, y_cur, bx + 14, min(y_cur + bar_h, by2 - 2)), fill=bar_fg)
        y_cur += bar_h + 1
        idx += 1

    px = 44 + (screen_img.width / s) + 10
    py = lh / 2 - 28
    draw.rounded_rectangle((px, py, px + 14, py + 56), radius=7, fill=th.pill, outline=th.border_muted, width=1)
    draw.text((px - 1, lh - 28), "ESL", font=_load_font("segoeuib.ttf", max(8, int(round(9 * s)))), fill="#5B9BD5")

    return frame, (pad_left, pad_top)


def render_widget_cached(
    calendar_data: CalendarSummary,
    weather_data: WeatherData,
    system_stats: SystemStats,
    owner_name: str = "Desk Widget",
    owner_align: str = "center",
    theme_mode: str = "auto",
    style: str = "serif",
    temp_unit: str = "C",
    lang: str = "vi",
    logo_path: str | None = None,
    bg_path: str | None = None,
    show_esl_frame: bool = False,
    scale: float = 1.0,
    now: datetime | None = None,
    view_year: int | None = None,
    view_month: int | None = None,
    selected_date: date | None = None,
    selected_weather_date: date | None = None,
    logo_pos: str = "before_title",
    bg_pos: str = "cover",
    bg_tone: str = "original",
    bg_zoom: float = 1.0,
    bg_offset_x: float = 0.0,
    bg_offset_y: float = 0.0,
    bg_opacity: float | None = None,
    source_order: list[str] | None = None,
    local_calendar_color: str | None = None,
    dot_color_mode: str = "auto",
    lunar_dot_color: str = "",
) -> tuple[Image.Image, list[HitRegion], Image.Image, ThemePalette, SystemPatchCache]:
    ss = max(2, int(math.ceil(float(scale) * 2.0)))
    hires, raw_hits, th, clean_sys_hires, f, div_x = _render_screen_hires(
        calendar_data,
        weather_data,
        system_stats,
        owner_name=owner_name,
        owner_align=owner_align,
        theme_mode=theme_mode,
        style=style,
        temp_unit=temp_unit,
        lang=lang,
        logo_path=logo_path,
        bg_path=bg_path,
        ss=ss,
        now=now,
        view_year=view_year,
        view_month=view_month,
        selected_date=selected_date,
        selected_weather_date=selected_weather_date,
        logo_pos=logo_pos,
        bg_pos=bg_pos,
        bg_tone=bg_tone,
        bg_zoom=bg_zoom,
        bg_offset_x=bg_offset_x,
        bg_offset_y=bg_offset_y,
        bg_opacity=bg_opacity,
        source_order=source_order,
        local_calendar_color=local_calendar_color,
        dot_color_mode=dot_color_mode,
        lunar_dot_color=lunar_dot_color,
    )
    screen_1x = hires.resize((SCREEN_W, SCREEN_H), Image.Resampling.LANCZOS)
    if abs(scale - 1.0) > 0.02:
        target_w = max(240, int(round(SCREEN_W * scale)))
        target_h = max(112, int(round(SCREEN_H * scale)))
        screen_scaled = hires.resize((target_w, target_h), Image.Resampling.LANCZOS)
        factor = target_w / SCREEN_W
    else:
        screen_scaled = screen_1x
        factor = 1.0

    if show_esl_frame:
        out, (ox, oy) = wrap_esl_bezel(screen_scaled, th, bezel_scale=factor)
    else:
        out, (ox, oy) = screen_scaled.convert("RGBA"), (0, 0)

    scaled_hits = [
        HitRegion(
            x1=int(round(h.x1 * factor + ox)),
            y1=int(round(h.y1 * factor + oy)),
            x2=int(round(h.x2 * factor + ox)),
            y2=int(round(h.y2 * factor + oy)),
            action=h.action,
            payload=h.payload,
        )
        for h in raw_hits
    ]
    non_sys_hits = [h for h in scaled_hits if h.action not in ("toggle_temp_unit", "inspect_system")]
    cache = SystemPatchCache(
        clean_sys_hires=clean_sys_hires,
        display_img=out,
        screen_1x=screen_1x,
        fonts=f,
        theme=th,
        ss=ss,
        scale=float(scale),
        factor=float(factor),
        bezel_ox=int(ox),
        bezel_oy=int(oy),
        div_x=int(div_x),
        non_sys_hits=non_sys_hits,
    )
    return out, scaled_hits, screen_1x, th, cache


def patch_widget_system_stats(
    cache: SystemPatchCache,
    system_stats: SystemStats,
    temp_unit: str = "C",
    lang: str = "vi",
) -> tuple[Image.Image, list[HitRegion], Image.Image]:
    """Fast partial redraw of ONLY the SYSTEM (RAM/CPU/GPU/NET) quadrant (<6ms p95 at scale=1.0)."""
    sys_x2 = cache.div_x - 4
    lx = 10
    lw = cache.div_x - lx - 10
    lang_norm = (lang or "vi").strip().lower()

    # Reuse cached static SYSTEM labels/glyph/divider layer when language is unchanged
    if cache.static_sys_hires is None or cache.static_sys_lang != lang_norm:
        static_img = cache.clean_sys_hires.copy()
        s_draw = _ScaledDraw(ImageDraw.Draw(static_img), scale=float(cache.ss), ox=float(SYS_BOX_X1), oy=float(SYS_BOX_Y1), img=static_img)
        hdr_end_x, net_lbl_w = _draw_system_static_chrome(s_draw, cache.fonts, cache.theme, lx, lw, lang_norm)
        cache.static_sys_hires = static_img
        cache.static_sys_lang = lang_norm
        cache.hdr_end_x = hdr_end_x
        cache.net_lbl_w = net_lbl_w

    patch_hires = cache.static_sys_hires.copy()
    draw = _ScaledDraw(ImageDraw.Draw(patch_hires), scale=float(cache.ss), ox=float(SYS_BOX_X1), oy=float(SYS_BOX_Y1), img=patch_hires)
    sys_hits: list[HitRegion] = []
    _draw_system_section(
        draw,
        cache.fonts,
        cache.theme,
        lx,
        lw,
        system_stats,
        temp_unit,
        lang_norm,
        sys_hits,
        static_chrome=(cache.hdr_end_x, cache.net_lbl_w),
    )

    pw_1x = sys_x2 - SYS_BOX_X1
    ph_1x = SYS_BOX_Y2 - SYS_BOX_Y1
    # BOX is exact 2x2 area-averaging for 2x integer supersampling (~3x faster than LANCZOS, crisp text);
    # BILINEAR is fast and smooth for non-integer scales (e.g. 1.25 / 1.4).
    resample_1x = Image.Resampling.BOX if (patch_hires.width == pw_1x * 2 and patch_hires.height == ph_1x * 2) else Image.Resampling.BILINEAR
    patch_1x = patch_hires.resize((pw_1x, ph_1x), resample_1x)
    s1x = cache.screen_1x
    s1x.paste(patch_1x if patch_1x.mode == s1x.mode else patch_1x.convert(s1x.mode), (SYS_BOX_X1, SYS_BOX_Y1))

    factor = cache.factor
    ox = cache.bezel_ox
    oy = cache.bezel_oy
    dx1 = int(round(SYS_BOX_X1 * factor + ox))
    dy1 = int(round(SYS_BOX_Y1 * factor + oy))
    dx2 = int(round(sys_x2 * factor + ox))
    dy2 = int(round(SYS_BOX_Y2 * factor + oy))
    pw_d, ph_d = max(1, dx2 - dx1), max(1, dy2 - dy1)
    if pw_d == pw_1x and ph_d == ph_1x:
        patch_scaled = patch_1x
    else:
        resample_d = Image.Resampling.BOX if (patch_hires.width == pw_d * 2 and patch_hires.height == ph_d * 2) else Image.Resampling.BILINEAR
        patch_scaled = patch_hires.resize((pw_d, ph_d), resample_d)
    disp = cache.display_img
    disp.paste(patch_scaled if patch_scaled.mode == disp.mode else patch_scaled.convert(disp.mode), (dx1, dy1))

    scaled_sys_hits = [
        HitRegion(
            x1=int(round(h.x1 * factor + ox)),
            y1=int(round(h.y1 * factor + oy)),
            x2=int(round(h.x2 * factor + ox)),
            y2=int(round(h.y2 * factor + oy)),
            action=h.action,
            payload=h.payload,
        )
        for h in sys_hits
    ]
    return disp, [*cache.non_sys_hits, *scaled_sys_hits], s1x


def render_widget_with_hits(
    calendar_data: CalendarSummary,
    weather_data: WeatherData,
    system_stats: SystemStats,
    owner_name: str = "Desk Widget",
    owner_align: str = "center",
    theme_mode: str = "auto",
    style: str = "serif",
    temp_unit: str = "C",
    lang: str = "vi",
    logo_path: str | None = None,
    bg_path: str | None = None,
    show_esl_frame: bool = False,
    scale: float = 1.0,
    now: datetime | None = None,
    view_year: int | None = None,
    view_month: int | None = None,
    selected_date: date | None = None,
    selected_weather_date: date | None = None,
    logo_pos: str = "before_title",
    bg_pos: str = "cover",
    bg_tone: str = "original",
    bg_zoom: float = 1.0,
    bg_offset_x: float = 0.0,
    bg_offset_y: float = 0.0,
    bg_opacity: float | None = None,
    source_order: list[str] | None = None,
    local_calendar_color: str | None = None,
    dot_color_mode: str = "auto",
    lunar_dot_color: str = "",
) -> tuple[Image.Image, list[HitRegion], Image.Image, ThemePalette]:
    out, hits, screen_1x, th, _ = render_widget_cached(
        calendar_data,
        weather_data,
        system_stats,
        owner_name=owner_name,
        owner_align=owner_align,
        theme_mode=theme_mode,
        style=style,
        temp_unit=temp_unit,
        lang=lang,
        logo_path=logo_path,
        bg_path=bg_path,
        show_esl_frame=show_esl_frame,
        scale=scale,
        now=now,
        view_year=view_year,
        view_month=view_month,
        selected_date=selected_date,
        selected_weather_date=selected_weather_date,
        logo_pos=logo_pos,
        bg_pos=bg_pos,
        bg_tone=bg_tone,
        bg_zoom=bg_zoom,
        bg_offset_x=bg_offset_x,
        bg_offset_y=bg_offset_y,
        bg_opacity=bg_opacity,
        source_order=source_order,
        local_calendar_color=local_calendar_color,
        dot_color_mode=dot_color_mode,
        lunar_dot_color=lunar_dot_color,
    )
    return out, hits, screen_1x, th


def render_widget_image(
    calendar_data: CalendarSummary,
    weather_data: WeatherData,
    system_stats: SystemStats,
    owner_name: str = "Desk Widget",
    owner_align: str = "center",
    theme_mode: str = "auto",
    style: str = "serif",
    temp_unit: str = "C",
    lang: str = "vi",
    logo_path: str | None = None,
    bg_path: str | None = None,
    show_esl_frame: bool = False,
    scale: float = 1.0,
    now: datetime | None = None,
    view_year: int | None = None,
    view_month: int | None = None,
    selected_date: date | None = None,
    selected_weather_date: date | None = None,
    logo_pos: str = "before_title",
    bg_pos: str = "cover",
    bg_tone: str = "original",
    bg_zoom: float = 1.0,
    bg_offset_x: float = 0.0,
    bg_offset_y: float = 0.0,
    bg_opacity: float | None = None,
    source_order: list[str] | None = None,
    local_calendar_color: str | None = None,
    dot_color_mode: str = "auto",
    lunar_dot_color: str = "",
) -> Image.Image:
    out, _, _, _ = render_widget_with_hits(
        calendar_data,
        weather_data,
        system_stats,
        owner_name=owner_name,
        owner_align=owner_align,
        theme_mode=theme_mode,
        style=style,
        temp_unit=temp_unit,
        lang=lang,
        logo_path=logo_path,
        bg_path=bg_path,
        show_esl_frame=show_esl_frame,
        scale=scale,
        now=now,
        view_year=view_year,
        view_month=view_month,
        selected_date=selected_date,
        selected_weather_date=selected_weather_date,
        logo_pos=logo_pos,
        bg_pos=bg_pos,
        bg_tone=bg_tone,
        bg_zoom=bg_zoom,
        bg_offset_x=bg_offset_x,
        bg_offset_y=bg_offset_y,
        bg_opacity=bg_opacity,
        source_order=source_order,
        local_calendar_color=local_calendar_color,
        dot_color_mode=dot_color_mode,
        lunar_dot_color=lunar_dot_color,
    )
    return out


def export_esl_bitmap(screen_img: Image.Image, path: str, target_size: tuple[int, int] = (296, 128)) -> None:
    resized = screen_img.convert("RGB").resize(target_size, Image.Resampling.LANCZOS)
    pal_img = Image.new("P", (1, 1))
    pal_img.putpalette([255, 255, 255, 0, 0, 0, 200, 30, 25] + [0] * (256 - 3) * 3)
    quantized = resized.quantize(palette=pal_img, dither=Image.Dither.FLOYDSTEINBERG)
    quantized.save(path)
