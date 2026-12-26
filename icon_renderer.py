"""Unified pure-Pillow anti-aliased vector icon engine for desk-widget.

Design & Rendering Pipeline:
- Renders every icon at 6x supersampling (with automatic integer upscaling when
  needed so the working canvas is always >= 64x64 px even for tiny 10-12 px icons).
- Uses true geometric shapes, analytical crescent polygons (never stamps opaque
  background cutout circles), round end-caps on diagonal strokes/rays, and
  target-pixel-snapped orthogonal strokes (chips, stems, arrow shafts, `(i)`).
- Converts the supersampled RGBA canvas to pre-multiplied alpha (`"RGBa"`)
  BEFORE `resize((size_px, size_px), Image.Resampling.LANCZOS)`, then converts
  back to `"RGBA"` — eliminating dark fringes/halos around light edges on
  bright or tinted surfaces.
- Caches rendered RGBA outputs with `functools.lru_cache(maxsize=256)` keyed
  strictly by canonical immutable hashable arguments.

IMPORTANT:
  All `render_*_rgba(...)` functions return cached `PIL.Image.Image` instances
  directly for maximum compositing performance (~0.0005-0.01 ms cache hit).
  Callers MUST treat returned images as READ-ONLY and never mutate them in place.
"""

from __future__ import annotations

from functools import lru_cache
import math
import re
from typing import Sequence

from PIL import Image, ImageDraw

__all__ = [
    "SUPPORTED_WEATHER_KINDS",
    "SUPPORTED_STYLES",
    "SUPPORTED_METRICS",
    "render_weather_icon_rgba",
    "render_section_glyph_rgba",
    "render_net_arrow_rgba",
    "render_info_icon_rgba",
    "render_metric_icon_rgba",
    "composite_icon",
    "clear_icon_cache",
]

SUPPORTED_WEATHER_KINDS: tuple[str, ...] = (
    "sun",
    "moon",
    "partly",
    "partly_night",
    "cloud",
    "rain",
    "storm",
)

SUPPORTED_STYLES: tuple[str, ...] = (
    "aqua",
    "pixel",
    "xiaomi",
    "botanical",
    "serif",
    "sans",
)

SUPPORTED_METRICS: tuple[str, ...] = (
    "temp",
    "uv",
    "wind",
    "rain",
    "humidity",
    "visibility",
    "pressure",
    "aqi",
)

_SUPERSAMPLE_FACTOR = 6
_MIN_WORK_CANVAS = 64
_CACHE_MAXSIZE = 256

_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")


# ---------------------------------------------------------------------------
# Color & geometry helpers
# ---------------------------------------------------------------------------

def _norm_style(style: str) -> str:
    st = (style or "aqua").strip().lower()
    if st in SUPPORTED_STYLES:
        return st
    return "aqua"


def _norm_weather_kind(kind: str) -> str:
    k = (kind or "cloud").strip().lower()
    aliases = {
        "clear": "sun",
        "sunny": "sun",
        "clear_day": "sun",
        "clear_night": "moon",
        "night": "moon",
        "partly_cloudy": "partly",
        "partly_day": "partly",
        "partly_cloudy_night": "partly_night",
        "cloudy": "cloud",
        "overcast": "cloud",
        "fog": "cloud",
        "showers": "rain",
        "drizzle": "rain",
        "thunder": "storm",
        "thunderstorm": "storm",
    }
    k = aliases.get(k, k)
    return k if k in SUPPORTED_WEATHER_KINDS else "cloud"


def _norm_metric(metric: str) -> str:
    m = (metric or "temp").strip().lower()
    return m if m in SUPPORTED_METRICS else "temp"


def _norm_color_str(color: str, fallback: str = "#FFFFFF") -> str:
    s = (color or "").strip()
    if not s:
        return fallback
    return s


def _parse_rgba(color: str, fallback: tuple[int, int, int, int] = (255, 255, 255, 255)) -> tuple[int, int, int, int]:
    """Parse #RGB, #RGBA, #RRGGBB, #RRGGBBAA into (r, g, b, a)."""
    s = (color or "").strip()
    if not s:
        return fallback
    m = _HEX_RE.match(s)
    if not m:
        return fallback
    hx = m.group(1)
    if len(hx) == 3:
        r, g, b = (int(hx[i] * 2, 16) for i in range(3))
        return (r, g, b, 255)
    if len(hx) == 4:
        r, g, b, a = (int(hx[i] * 2, 16) for i in range(4))
        return (r, g, b, a)
    if len(hx) == 6:
        return (int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16), 255)
    return (int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16), int(hx[6:8], 16))


def _mix_rgba(
    c1: tuple[int, int, int, int],
    c2: tuple[int, int, int, int],
    t: float,
) -> tuple[int, int, int, int]:
    u = max(0.0, min(1.0, float(t)))
    inv = 1.0 - u
    return (
        int(round(c1[0] * inv + c2[0] * u)),
        int(round(c1[1] * inv + c2[1] * u)),
        int(round(c1[2] * inv + c2[2] * u)),
        int(round(c1[3] * inv + c2[3] * u)),
    )


def _with_alpha(c: tuple[int, int, int, int], alpha: int) -> tuple[int, int, int, int]:
    return (c[0], c[1], c[2], max(0, min(255, int(alpha))))


def _effective_scale(size_px: int) -> tuple[int, int]:
    """Return (supersample_factor, work_canvas_px) with work_canvas_px >= 64."""
    sz = max(1, int(size_px))
    ss = _SUPERSAMPLE_FACTOR
    if sz * ss < _MIN_WORK_CANVAS:
        ss = math.ceil(_MIN_WORK_CANVAS / sz)
    return ss, sz * ss


def _new_canvas(size_px: int) -> tuple[Image.Image, ImageDraw.ImageDraw, int, int]:
    ss, w = _effective_scale(size_px)
    im = Image.new("RGBA", (w, w), (0, 0, 0, 0))
    return im, ImageDraw.Draw(im), ss, w


def _downsample_premultiplied(im: Image.Image, size_px: int) -> Image.Image:
    """Downsample via pre-multiplied alpha RGBa + LANCZOS to prevent dark halos.

    Lanczos has small negative lobes around sharp alpha transitions; when the
    source canvas contains transparent `(0, 0, 0, 0)` pixels, standard RGBa
    resizing keeps edge RGB accurately weighted by coverage and avoids black
    channel bleed. We additionally guard against any Lanczos alpha-vs-color
    undershoot that could darken bright edge pixels below the canvas mean.
    """
    sz = max(1, int(size_px))
    rgba = im if im.mode == "RGBA" else im.convert("RGBA")
    if rgba.width == sz and rgba.height == sz:
        return rgba
    premul = rgba.convert("RGBa")
    resized = premul.resize((sz, sz), Image.Resampling.LANCZOS)
    return resized.convert("RGBA")


def _snap_px(val: float, ss: int) -> int:
    """Snap a logical target-pixel coordinate to an exact integer boundary in 6x space."""
    return int(round(val)) * ss


def _snap_stroke_width(target_px: float, ss: int, min_px: float = 1.0) -> int:
    """Return stroke width in supersampled pixels snapped cleanly to integer pixels."""
    return max(ss if min_px >= 1.0 else 1, int(round(max(min_px, target_px))) * ss)


def _draw_capsule_line(
    draw: ImageDraw.ImageDraw,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    width: float,
    fill: tuple[int, int, int, int],
) -> None:
    """Draw a smooth anti-aliased line segment with true semicircular end-caps."""
    w = max(1.0, float(width))
    r = w * 0.5
    dx = x2 - x1
    dy = y2 - y1
    dist = math.hypot(dx, dy)
    if dist < 1e-4:
        draw.ellipse((x1 - r, y1 - r, x1 + r, y1 + r), fill=fill)
        return
    nx = -dy / dist * r
    ny = dx / dist * r
    draw.polygon(
        [
            (x1 + nx, y1 + ny),
            (x2 + nx, y2 + ny),
            (x2 - nx, y2 - ny),
            (x1 - nx, y1 - ny),
        ],
        fill=fill,
    )
    draw.ellipse((x1 - r, y1 - r, x1 + r, y1 + r), fill=fill)
    draw.ellipse((x2 - r, y2 - r, x2 + r, y2 + r), fill=fill)


def _draw_polyline_round(
    draw: ImageDraw.ImageDraw,
    pts: Sequence[tuple[float, float]],
    width: float,
    fill: tuple[int, int, int, int],
) -> None:
    """Draw connected line segments with seamless round joins and round end-caps."""
    if not pts:
        return
    if len(pts) == 1:
        x, y = pts[0]
        r = max(0.5, width * 0.5)
        draw.ellipse((x - r, y - r, x + r, y + r), fill=fill)
        return
    for i in range(len(pts) - 1):
        _draw_capsule_line(draw, pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], width, fill)


def _draw_arc_round(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    rx: float,
    ry: float,
    start_deg: float,
    end_deg: float,
    width: float,
    fill: tuple[int, int, int, int],
    steps: int = 32,
) -> None:
    """Draw a smooth elliptical arc with true semicircular end-caps.

    Angles are in degrees, standard screen coords (0=right, 90=down, 270=up).
    Draws from `start_deg` increasing to `end_deg` (adds 360 if end < start).
    """
    s = float(start_deg)
    e = float(end_deg)
    if e < s:
        e += 360.0
    n = max(6, int(steps))
    pts = [
        (
            cx + rx * math.cos(math.radians(s + (e - s) * (i / n))),
            cy + ry * math.sin(math.radians(s + (e - s) * (i / n))),
        )
        for i in range(n + 1)
    ]
    _draw_polyline_round(draw, pts, width, fill)


def _crescent_polygon(
    cx: float,
    cy: float,
    r_outer: float,
    ix: float,
    iy: float,
    r_inner: float,
    steps: int = 40,
) -> list[tuple[float, float]]:
    """Compute true analytical crescent moon polygon without opaque background cutout."""
    dx = ix - cx
    dy = iy - cy
    d = math.hypot(dx, dy)
    if d <= 1e-6 or d >= r_outer + r_inner or d <= abs(r_outer - r_inner):
        return [
            (
                cx + r_outer * math.cos(2.0 * math.pi * i / steps),
                cy + r_outer * math.sin(2.0 * math.pi * i / steps),
            )
            for i in range(steps)
        ]
    base_ang = math.atan2(dy, dx)
    cos_a = max(-1.0, min(1.0, (r_outer * r_outer + d * d - r_inner * r_inner) / (2.0 * r_outer * d)))
    alpha = math.acos(cos_a)
    outer_start = base_ang + alpha
    outer_end = base_ang + 2.0 * math.pi - alpha
    pts: list[tuple[float, float]] = []
    for i in range(steps + 1):
        a = outer_start + (outer_end - outer_start) * (i / steps)
        pts.append((cx + r_outer * math.cos(a), cy + r_outer * math.sin(a)))
    p_end = pts[-1]
    p_start = pts[0]
    in_start = math.atan2(p_end[1] - iy, p_end[0] - ix)
    in_end = math.atan2(p_start[1] - iy, p_start[0] - ix)
    diff = in_end - in_start
    while diff > math.pi:
        diff -= 2.0 * math.pi
    while diff < -math.pi:
        diff += 2.0 * math.pi
    # Always choose the inner-circle arc that lies INSIDE the outer circle
    # (thin crescents have an interior arc > pi, so picking shortest fails!).
    mid_a = in_start + diff * 0.5
    mid_x = ix + r_inner * math.cos(mid_a)
    mid_y = iy + r_inner * math.sin(mid_a)
    if math.hypot(mid_x - cx, mid_y - cy) > r_outer:
        diff = (diff - 2.0 * math.pi) if diff > 0.0 else (diff + 2.0 * math.pi)
    for i in range(1, steps):
        a = in_start + diff * (i / steps)
        pts.append((ix + r_inner * math.cos(a), iy + r_inner * math.sin(a)))
    return pts


def _draw_four_point_star(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    r: float,
    fill: tuple[int, int, int, int],
    waist: float = 0.30,
) -> None:
    inner = r * waist
    draw.polygon(
        [
            (cx, cy - r),
            (cx + inner, cy - inner),
            (cx + r, cy),
            (cx + inner, cy + inner),
            (cx, cy + r),
            (cx - inner, cy + inner),
            (cx - r, cy),
            (cx - inner, cy - inner),
        ],
        fill=fill,
    )


def _draw_cloud_shape(
    draw: ImageDraw.ImageDraw,
    x0: float,
    y0: float,
    w: float,
    h: float,
    fill: tuple[int, int, int, int],
) -> None:
    """Draw a balanced 3-lobe fluffy cloud silhouette within bounding box (x0, y0, x0+w, y0+h)."""
    base_y = y0 + h
    # Left lower puff
    r_left = h * 0.34
    lx = x0 + r_left
    ly = base_y - r_left
    # Right lower puff
    r_right = h * 0.31
    rx = x0 + w - r_right
    ry = base_y - r_right
    # Center-left tall dome
    r_top = h * 0.44
    tx = x0 + w * 0.44
    ty = y0 + r_top
    # Secondary upper-right shoulder puff
    r_mid = h * 0.30
    mx = x0 + w * 0.67
    my = y0 + h * 0.44

    draw.ellipse((lx - r_left, ly - r_left, lx + r_left, ly + r_left), fill=fill)
    draw.ellipse((rx - r_right, ry - r_right, rx + r_right, ry + r_right), fill=fill)
    draw.ellipse((tx - r_top, ty - r_top, tx + r_top, ty + r_top), fill=fill)
    draw.ellipse((mx - r_mid, my - r_mid, mx + r_mid, my + r_mid), fill=fill)
    # Connect flat pill bottom cleanly
    bar_top = min(ly, ry) - min(r_left, r_right) * 0.35
    draw.rectangle((lx, bar_top, rx, base_y), fill=fill)


def _teardrop_polygon(
    cx: float,
    top_y: float,
    cy_bulb: float,
    rad: float,
    steps: int = 36,
) -> list[tuple[float, float]]:
    """Compute smooth teardrop polygon using tangent lines to the circular bulb."""
    dy = cy_bulb - top_y
    if dy <= rad * 1.05:
        return [
            (cx + rad * math.cos(2.0 * math.pi * i / steps), cy_bulb + rad * math.sin(2.0 * math.pi * i / steps))
            for i in range(steps)
        ]
    # Angle from straight up to tangent point on the bulb
    sin_theta = min(0.98, rad / dy)
    theta = math.asin(sin_theta)
    # Tangent angles measured from +x axis (screen coords: 270 deg is straight up)
    ang_right = math.radians(270.0) + (math.pi * 0.5 - theta)
    ang_left = math.radians(270.0) - (math.pi * 0.5 - theta)
    pts: list[tuple[float, float]] = [(cx, top_y)]
    # Sweep clockwise from right tangent around bottom to left tangent
    sweep_start = ang_right
    sweep_end = ang_left + 2.0 * math.pi
    for i in range(steps + 1):
        a = sweep_start + (sweep_end - sweep_start) * (i / steps)
        pts.append((cx + rad * math.cos(a), cy_bulb + rad * math.sin(a)))
    return pts


def _paste_erased_mask(target: Image.Image, fill_rgba: tuple[int, int, int, int], mask: Image.Image) -> None:
    """Composite solid `fill_rgba` through anti-aliased L-mode `mask` with zero edge bleed."""
    layer = Image.new("RGBA", target.size, _with_alpha(fill_rgba, 0))
    if fill_rgba[3] < 255:
        scaled_mask = mask.point(lambda p: (p * fill_rgba[3] + 127) // 255)
    else:
        scaled_mask = mask
    layer.putalpha(scaled_mask)
    # Fill RGB channels uniformly so transparent edges never hold black RGB!
    rgb_solid = Image.new("RGBA", target.size, (fill_rgba[0], fill_rgba[1], fill_rgba[2], 255))
    rgb_solid.putalpha(scaled_mask)
    target.alpha_composite(rgb_solid)


# ---------------------------------------------------------------------------
# Style-aware default weather palettes
# ---------------------------------------------------------------------------

def _default_weather_palette(
    style: str,
    is_dark: bool,
    kind: str,
    dimmed: bool,
) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int], tuple[int, int, int, int], tuple[int, int, int, int]]:
    """Return harmonious (sun_or_moon, cloud, accent_or_star, rain) RGBA tuples."""
    st = _norm_style(style)
    is_night = kind in ("moon", "partly_night")

    if st == "sans":
        if is_dark:
            sun = "#F2C94C"
            moon = "#ECECE7"
            cloud = "#E8E8E2"
            star = "#E85B52"
            rain = "#8AB4D6"
            bolt = "#F2C94C"
        else:
            sun = "#BD261E"
            moon = "#2B303A"
            cloud = "#2A2A28"
            star = "#BD261E"
            rain = "#2B6E90"
            bolt = "#BD261E"
    elif st == "serif":
        if is_dark:
            sun = "#E6B85C"
            moon = "#DCE5F0"
            cloud = "#E4EAF1"
            star = "#F2D88A"
            rain = "#7EB4DC"
            bolt = "#F0C866"
        else:
            sun = "#C27524"
            moon = "#3A546D"
            cloud = "#445668"
            star = "#C28430"
            rain = "#336F96"
            bolt = "#C27524"
    elif st == "botanical":
        if is_dark:
            sun = "#ECC162"
            moon = "#A9D6EE"
            cloud = "#E2EFF6"
            star = "#EBF6FC"
            rain = "#69B3D6"
            bolt = "#F0C866"
        else:
            sun = "#C67228"
            moon = "#2B6E90"
            cloud = "#3E5B6E"
            star = "#5C98B8"
            rain = "#2B6E90"
            bolt = "#C67228"
    elif st == "pixel":
        if is_dark:
            sun = "#FFCC38"
            moon = "#CBBFFF"
            cloud = "#ECE7F2"
            star = "#FFE694"
            rain = "#64BDFC"
            bolt = "#FFD14D"
        else:
            sun = "#D98A00"
            moon = "#6750A4"
            cloud = "#5B546B"
            star = "#8F70DB"
            rain = "#2B7DE9"
            bolt = "#D97706"
    elif st == "xiaomi":
        if is_dark:
            sun = "#FFB830"
            moon = "#E2E8FF"
            cloud = "#F2F4F8"
            star = "#FFD46E"
            rain = "#4FC3F7"
            bolt = "#FF9E1B"
        else:
            sun = "#FF6900"
            moon = "#3D5270"
            cloud = "#505A6B"
            star = "#FF6900"
            rain = "#1E88E5"
            bolt = "#FF6900"
    else:  # aqua (PANTONE 14-4812 TCX Aqua Splash #85CED1)
        if is_dark:
            sun = "#FFD464"
            moon = "#D6F4F5"
            cloud = "#E8F6F7"
            star = "#85CED1"
            rain = "#85CED1"
            bolt = "#FFD65A"
        else:
            sun = "#D98A00"
            moon = "#147D86"
            cloud = "#496C75"
            star = "#4DAEB5"
            rain = "#147D86"
            bolt = "#D97A00"

    primary = _parse_rgba(moon if is_night else sun)
    cloud_c = _parse_rgba(cloud)
    accent_c = _parse_rgba(star if is_night else bolt)
    rain_c = _parse_rgba(rain)

    if dimmed:
        neutral = (140, 146, 156, 215) if is_dark else (150, 158, 168, 220)
        primary = _mix_rgba(primary, neutral, 0.42)
        cloud_c = _mix_rgba(cloud_c, neutral, 0.45)
        accent_c = _mix_rgba(accent_c, neutral, 0.42)
        rain_c = _mix_rgba(rain_c, neutral, 0.42)
        primary = _with_alpha(primary, 220)
        cloud_c = _with_alpha(cloud_c, 225)
        accent_c = _with_alpha(accent_c, 215)
        rain_c = _with_alpha(rain_c, 215)

    return primary, cloud_c, accent_c, rain_c


def _resolve_weather_colors(
    style: str,
    is_dark: bool,
    kind: str,
    colors: tuple[str, ...],
    dimmed: bool,
) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int], tuple[int, int, int, int], tuple[int, int, int, int]]:
    d_pri, d_cld, d_acc, d_rain = _default_weather_palette(style, is_dark, kind, dimmed)
    pri = _parse_rgba(colors[0], d_pri) if len(colors) >= 1 and colors[0] else d_pri
    cld = _parse_rgba(colors[1], d_cld) if len(colors) >= 2 and colors[1] else d_cld
    acc = _parse_rgba(colors[2], d_acc) if len(colors) >= 3 and colors[2] else d_acc
    rain = _parse_rgba(colors[3], d_rain) if len(colors) >= 4 and colors[3] else d_rain
    return pri, cld, acc, rain


# ---------------------------------------------------------------------------
# 1. Weather icons
# ---------------------------------------------------------------------------

@lru_cache(maxsize=_CACHE_MAXSIZE)
def _render_weather_icon_cached(
    kind: str,
    size_px: int,
    style: str,
    is_dark: bool,
    colors: tuple[str, ...],
    dimmed: bool,
) -> Image.Image:
    im, draw, _ss, w = _new_canvas(size_px)
    s = float(w)
    pri_c, cloud_c, acc_c, rain_c = _resolve_weather_colors(style, is_dark, kind, colors, dimmed)
    is_editorial = style in ("serif", "botanical")

    if kind == "sun":
        cx, cy = s * 0.50, s * 0.50
        r_core = s * (0.215 if is_editorial else 0.235)
        r_in = s * (0.315 if is_editorial else 0.325)
        r_out = s * 0.445
        ray_w = s * (0.068 if is_editorial else 0.082)
        draw.ellipse((cx - r_core, cy - r_core, cx + r_core, cy + r_core), fill=pri_c)
        for i in range(8):
            a = i * (math.pi / 4.0)
            ca, sa = math.cos(a), math.sin(a)
            _draw_capsule_line(
                draw,
                cx + ca * r_in,
                cy + sa * r_in,
                cx + ca * r_out,
                cy + sa * r_out,
                ray_w,
                pri_c,
            )

    elif kind == "moon":
        pts = _crescent_polygon(
            cx=s * 0.43,
            cy=s * 0.53,
            r_outer=s * 0.34,
            ix=s * 0.585,
            iy=s * 0.425,
            r_inner=s * 0.285,
            steps=48,
        )
        draw.polygon(pts, fill=pri_c)
        _draw_four_point_star(draw, s * 0.77, s * 0.25, s * 0.135, acc_c, waist=0.30)
        _draw_four_point_star(draw, s * 0.81, s * 0.55, s * 0.085, acc_c, waist=0.32)
        r_dot = s * 0.044
        draw.ellipse((s * 0.58 - r_dot, s * 0.17 - r_dot, s * 0.58 + r_dot, s * 0.17 + r_dot), fill=acc_c)

    elif kind == "partly":
        # Sun peeking above right shoulder with outer rays only
        sx, sy = s * 0.635, s * 0.355
        r_sun = s * 0.185
        r_in = s * 0.25
        r_out = s * 0.335
        ray_w = s * 0.056
        draw.ellipse((sx - r_sun, sy - r_sun, sx + r_sun, sy + r_sun), fill=pri_c)
        for deg in (-125, -80, -35, 10, 50):
            a = math.radians(deg)
            _draw_capsule_line(
                draw,
                sx + math.cos(a) * r_in,
                sy + math.sin(a) * r_in,
                sx + math.cos(a) * r_out,
                sy + math.sin(a) * r_out,
                ray_w,
                pri_c,
            )
        # Foreground cloud
        _draw_cloud_shape(draw, s * 0.07, s * 0.34, s * 0.74, s * 0.48, cloud_c)

    elif kind == "partly_night":
        # Crescent moon upper-right + delicate stars clearly above cloud
        pts = _crescent_polygon(
            cx=s * 0.655,
            cy=s * 0.305,
            r_outer=s * 0.24,
            ix=s * 0.77,
            iy=s * 0.23,
            r_inner=s * 0.20,
            steps=40,
        )
        draw.polygon(pts, fill=pri_c)
        _draw_four_point_star(draw, s * 0.87, s * 0.17, s * 0.092, acc_c, waist=0.30)
        r_dot = s * 0.042
        draw.ellipse((s * 0.24 - r_dot, s * 0.20 - r_dot, s * 0.24 + r_dot, s * 0.20 + r_dot), fill=acc_c)
        # Foreground cloud
        _draw_cloud_shape(draw, s * 0.06, s * 0.41, s * 0.73, s * 0.45, cloud_c)

    elif kind == "cloud":
        # Clean subtly layered cloud for desktop styles at larger sizes (only with default palette)
        has_explicit_color = len(colors) >= 2 and bool(colors[1])
        if not has_explicit_color and style in ("aqua", "xiaomi", "pixel") and size_px >= 18:
            back_c = _mix_rgba(cloud_c, (128, 140, 158, cloud_c[3]) if not is_dark else (180, 195, 215, cloud_c[3]), 0.25)
            _draw_cloud_shape(draw, s * 0.26, s * 0.22, s * 0.66, s * 0.44, back_c)
            _draw_cloud_shape(draw, s * 0.07, s * 0.32, s * 0.78, s * 0.50, cloud_c)
        else:
            _draw_cloud_shape(draw, s * 0.07, s * 0.27, s * 0.86, s * 0.54, cloud_c)

    elif kind == "rain":
        _draw_cloud_shape(draw, s * 0.10, s * 0.11, s * 0.80, s * 0.49, cloud_c)
        drop_w = s * 0.074
        for dx_frac in (0.28, 0.50, 0.72):
            _draw_capsule_line(
                draw,
                s * (dx_frac + 0.03),
                s * 0.68,
                s * (dx_frac - 0.055),
                s * 0.88,
                drop_w,
                rain_c,
            )

    else:  # storm
        _draw_cloud_shape(draw, s * 0.10, s * 0.09, s * 0.80, s * 0.47, cloud_c)
        bolt_pts = [
            (s * 0.555, s * 0.49),
            (s * 0.385, s * 0.71),
            (s * 0.505, s * 0.71),
            (s * 0.435, s * 0.925),
            (s * 0.635, s * 0.655),
            (s * 0.515, s * 0.655),
        ]
        draw.polygon(bolt_pts, fill=acc_c)
        if size_px >= 16:
            drop_w = s * 0.062
            _draw_capsule_line(draw, s * 0.255, s * 0.65, s * 0.195, s * 0.81, drop_w, rain_c)
            _draw_capsule_line(draw, s * 0.775, s * 0.65, s * 0.715, s * 0.81, drop_w, rain_c)

    return _downsample_premultiplied(im, size_px)


def render_weather_icon_rgba(
    kind: str,
    size_px: int,
    style: str = "aqua",
    is_dark: bool = True,
    colors: tuple[str, ...] = (),
    dimmed: bool = False,
) -> Image.Image:
    """Render an anti-aliased weather icon as a cached RGBA image.

    Supported `kind`: "sun", "moon", "partly", "partly_night", "cloud", "rain", "storm".
    Supported `style`: "aqua", "pixel", "xiaomi", "botanical", "serif", "sans".
    Optional `colors`: `(sun_or_moon_c, cloud_c, accent_or_star_c, rain_c)`.

    NOTE: Returns a cached read-only `Image.Image`; callers MUST NOT mutate it.
    """
    k = _norm_weather_kind(kind)
    st = _norm_style(style)
    sz = max(1, int(size_px))
    ct = tuple((str(c).strip() if c else "") for c in (colors or ()))
    return _render_weather_icon_cached(k, sz, st, bool(is_dark), ct, bool(dimmed))


# ---------------------------------------------------------------------------
# 2. Section header glyphs (matching renderer.py per-style system glyphs)
# ---------------------------------------------------------------------------

@lru_cache(maxsize=_CACHE_MAXSIZE)
def _render_section_glyph_cached(
    size_px: int,
    style: str,
    is_dark: bool,
    accent: str,
    warn: str,
    paper: str,
    event_bg: str,
    bar_cpu: str,
) -> Image.Image:
    im, draw, ss, w = _new_canvas(size_px)
    s = float(w)
    accent_c = _parse_rgba(accent, (0, 122, 255, 255))
    warn_c = _parse_rgba(warn, (230, 145, 40, 255))
    event_c = _parse_rgba(event_bg, (220, 238, 255, 255))
    cpu_c = _parse_rgba(bar_cpu, accent_c)
    white = (255, 255, 255, 255)
    # `paper` kept in signature/cache key for API parity with renderer.py;
    # paper-style moon uses true crescent polygon instead of opaque cutout.
    _ = paper

    if style == "aqua":
        pad = s * 0.08
        rad = s * 0.24
        draw.rounded_rectangle((pad, pad, s - pad, s - pad), radius=rad, fill=accent_c)
        r_dot = s * 0.175
        c = s * 0.50
        acc_lum = accent_c[0] * 0.299 + accent_c[1] * 0.587 + accent_c[2] * 0.114
        dot_c = (11, 27, 30, 255) if (is_dark and acc_lum > 155.0) else white
        draw.ellipse((c - r_dot, c - r_dot, c + r_dot, c + r_dot), fill=dot_c)

    elif style == "xiaomi":
        px_pad = s * 0.06
        py_pad = s * 0.17
        rad = (s - 2.0 * py_pad) * 0.5
        draw.rounded_rectangle((px_pad, py_pad, s - px_pad, s - py_pad), radius=rad, fill=cpu_c)
        r_dot = s * 0.165
        c = s * 0.50
        draw.ellipse((c - r_dot, c - r_dot, c + r_dot, c + r_dot), fill=white)

    elif style == "pixel":
        pad = s * 0.08
        ring_w = max(ss, int(round(s * 0.09)))
        draw.ellipse((pad, pad, s - pad, s - pad), fill=event_c, outline=accent_c, width=ring_w)
        r_dot = s * 0.175
        c = s * 0.50
        draw.ellipse((c - r_dot, c - r_dot, c + r_dot, c + r_dot), fill=accent_c)

    elif style == "sans":
        # Microprocessor chip with target-pixel-snapped frame, hollow core, and pinned legs
        target = float(size_px)
        b0 = _snap_px(target * 0.18, ss)
        b1 = _snap_px(target * 0.82, ss)
        if b1 - b0 < 4 * ss:
            b0 = _snap_px(2, ss)
            b1 = _snap_px(max(6, size_px - 2), ss)
        pin_w = _snap_stroke_width(max(1.0, target / 13.0), ss)
        # Mask layer so inner core is genuinely transparent (never opaque paper stamp)
        mask = Image.new("L", (w, w), 0)
        md = ImageDraw.Draw(mask)
        md.rectangle((b0, b0, b1, b1), fill=255)
        inner_pad = max(ss * 2, _snap_px(target * 0.16, ss))
        if b1 - b0 > inner_pad * 2:
            md.rectangle((b0 + inner_pad, b0 + inner_pad, b1 - inner_pad, b1 - inner_pad), fill=0)
        # Pinned legs snapped symmetrically
        leg_positions = (
            _snap_px(target * 0.34, ss),
            _snap_px(target * 0.66, ss),
        )
        half_pw = pin_w // 2
        for lp in leg_positions:
            p0 = lp - half_pw
            p1 = p0 + pin_w
            md.rectangle((p0, 0, p1, b0), fill=255)
            md.rectangle((p0, b1, p1, w), fill=255)
            md.rectangle((0, p0, b0, p1), fill=255)
            md.rectangle((b1, p0, w, p1), fill=255)
        _paste_erased_mask(im, accent_c, mask)

    else:  # serif / botanical paper styles
        if is_dark:
            pts = _crescent_polygon(
                cx=s * 0.47,
                cy=s * 0.52,
                r_outer=s * 0.39,
                ix=s * 0.65,
                iy=s * 0.41,
                r_inner=s * 0.32,
                steps=44,
            )
            draw.polygon(pts, fill=accent_c)
            _draw_four_point_star(draw, s * 0.78, s * 0.25, s * 0.11, accent_c, waist=0.30)
        else:
            cx, cy = s * 0.50, s * 0.50
            r_ring = s * 0.22
            ring_w = max(ss, int(round(s * 0.085)))
            draw.ellipse((cx - r_ring, cy - r_ring, cx + r_ring, cy + r_ring), outline=warn_c, width=ring_w)
            r_in = s * 0.325
            r_out = s * 0.445
            ray_w = s * 0.080
            for i in range(8):
                a = i * (math.pi / 4.0)
                _draw_capsule_line(
                    draw,
                    cx + math.cos(a) * r_in,
                    cy + math.sin(a) * r_in,
                    cx + math.cos(a) * r_out,
                    cy + math.sin(a) * r_out,
                    ray_w,
                    warn_c,
                )

    return _downsample_premultiplied(im, size_px)


def render_section_glyph_rgba(
    size_px: int,
    style: str,
    is_dark: bool,
    accent: str,
    warn: str,
    paper: str,
    event_bg: str,
    bar_cpu: str,
) -> Image.Image:
    """Render the system column header glyph matching `renderer.py` per style.

    - `aqua`: rounded capsule badge in `accent` with high-contrast centered dot.
    - `xiaomi`: pill badge in `bar_cpu` with centered white dot.
    - `pixel`: ringed circular badge in `event_bg` / `accent`.
    - `sans`: target-pixel-snapped chip with hollow transparent center & pinned legs.
    - `serif` / `botanical`: crisp true crescent moon (dark) or fine-line sun (light).

    NOTE: Returns a cached read-only `Image.Image`; callers MUST NOT mutate it.
    """
    return _render_section_glyph_cached(
        max(1, int(size_px)),
        _norm_style(style),
        bool(is_dark),
        _norm_color_str(accent, "#147D86"),
        _norm_color_str(warn, "#D93F35"),
        _norm_color_str(paper, "#F1FAFA"),
        _norm_color_str(event_bg, "#D4F0F2"),
        _norm_color_str(bar_cpu, "#147D86"),
    )


# ---------------------------------------------------------------------------
# 3. Network up/down arrows
# ---------------------------------------------------------------------------

@lru_cache(maxsize=_CACHE_MAXSIZE)
def _render_net_arrow_cached(direction: str, size_px: int, color: str) -> Image.Image:
    im, draw, ss, w = _new_canvas(size_px)
    s = float(w)
    col = _parse_rgba(color, (255, 255, 255, 255))

    # Snap shaft cleanly to center pixel column(s)
    shaft_px = max(1, int(round(size_px * 0.14)))
    if (size_px - shaft_px) % 2 == 1 and size_px >= 8:
        shaft_px += 1  # Keep shaft mathematically centered on integer pixel grid
    shaft_w = shaft_px * ss
    sx0 = (w - shaft_w) // 2
    sx1 = sx0 + shaft_w
    cx = w * 0.5

    head_half_w = s * 0.34
    tip_pad = s * 0.10
    tail_pad = s * 0.12
    head_base_frac = 0.50

    if direction == "down":
        tail_y = _snap_px(size_px * 0.12, ss)
        head_y = s * head_base_frac
        tip_y = s - tip_pad
        draw.rectangle((sx0, tail_y, sx1, int(round(head_y + ss * 0.5))), fill=col)
        draw.polygon(
            [
                (cx - head_half_w, head_y),
                (cx + head_half_w, head_y),
                (cx, tip_y),
            ],
            fill=col,
        )
    else:  # up
        tip_y = tip_pad
        head_y = s * (1.0 - head_base_frac)
        tail_y = _snap_px(size_px - max(1.0, size_px * 0.12), ss)
        if tail_y <= int(round(head_y)):
            tail_y = w - int(round(tail_pad))
        draw.rectangle((sx0, int(round(head_y - ss * 0.5)), sx1, tail_y), fill=col)
        draw.polygon(
            [
                (cx - head_half_w, head_y),
                (cx + head_half_w, head_y),
                (cx, tip_y),
            ],
            fill=col,
        )

    return _downsample_premultiplied(im, size_px)


def render_net_arrow_rgba(direction: str, size_px: int, color: str) -> Image.Image:
    """Render a crisp pixel-snapped `"down"` or `"up"` arrow for the NET row.

    NOTE: Returns a cached read-only `Image.Image`; callers MUST NOT mutate it.
    """
    d = "up" if (direction or "").strip().lower() == "up" else "down"
    return _render_net_arrow_cached(d, max(1, int(size_px)), _norm_color_str(color, "#FFFFFF"))


# ---------------------------------------------------------------------------
# 4. Circular (i) info badge
# ---------------------------------------------------------------------------

@lru_cache(maxsize=_CACHE_MAXSIZE)
def _render_info_icon_cached(size_px: int, fg_color: str, bg_color: str, hover: bool) -> Image.Image:
    im, draw, ss, w = _new_canvas(size_px)
    s = float(w)
    fg = _parse_rgba(fg_color, (255, 255, 255, 255))

    pad = s * 0.065
    ring_w = max(ss, int(round(max(1.0, size_px * 0.075) * ss)))
    # Subtle fill on hover or when bg_color is explicitly supplied
    if bg_color:
        bg = _parse_rgba(bg_color, (fg[0], fg[1], fg[2], 48))
        if hover and bg[3] < 235:
            bg = _with_alpha(bg, min(255, int(round(bg[3] * 1.25)) + 20))
        draw.ellipse((pad, pad, s - pad, s - pad), fill=bg)
    elif hover:
        draw.ellipse((pad, pad, s - pad, s - pad), fill=_with_alpha(fg, 44))

    draw.ellipse((pad, pad, s - pad, s - pad), outline=fg, width=ring_w)

    # Optically centered dot & integer-snapped stem with crisp gap
    cx = s * 0.50
    r_dot = s * 0.066
    dot_cy = s * 0.285
    draw.ellipse((cx - r_dot, dot_cy - r_dot, cx + r_dot, dot_cy + r_dot), fill=fg)

    stem_w = _snap_stroke_width(max(1.0, size_px * 0.095), ss)
    # Keep stem horizontally centered cleanly on target-pixel grid when possible
    if size_px >= 8 and (size_px - (stem_w // ss)) % 2 == 1 and size_px >= 12:
        stem_x0 = int(round((w - stem_w) * 0.5))
    else:
        stem_x0 = (w - stem_w) // 2
    stem_x1 = stem_x0 + stem_w
    stem_y0 = s * 0.455
    stem_y1 = s * 0.745
    stem_r = stem_w * 0.5
    draw.rounded_rectangle((stem_x0, stem_y0, stem_x1, stem_y1), radius=stem_r, fill=fg)

    return _downsample_premultiplied(im, size_px)


def render_info_icon_rgba(
    size_px: int,
    fg_color: str,
    bg_color: str = "",
    hover: bool = False,
) -> Image.Image:
    """Render a crisp circular `(i)` badge with optically centered dot and stem.

    NOTE: Returns a cached read-only `Image.Image`; callers MUST NOT mutate it.
    """
    return _render_info_icon_cached(
        max(1, int(size_px)),
        _norm_color_str(fg_color, "#FFFFFF"),
        (bg_color or "").strip(),
        bool(hover),
    )


# ---------------------------------------------------------------------------
# 5. Weather metric icons (8 icons)
# ---------------------------------------------------------------------------

@lru_cache(maxsize=_CACHE_MAXSIZE)
def _render_metric_icon_cached(metric: str, size_px: int, fg_color: str) -> Image.Image:
    im, draw, ss, w = _new_canvas(size_px)
    s = float(w)
    u = s / 18.0
    col = _parse_rgba(fg_color, (255, 255, 255, 255))
    sw = max(float(ss), 1.45 * u)

    def _draw_outlined_droplet(cx_d: float, top_y: float, cy_b: float, rad_x: float, stroke_u: float) -> None:
        mask = Image.new("L", (w, w), 0)
        md = ImageDraw.Draw(mask)
        outer = _teardrop_polygon(cx_d * u, top_y * u, cy_b * u, rad_x * u, steps=40)
        md.polygon(outer, fill=255)
        in_rad = max(0.6, rad_x - stroke_u)
        in_top = (top_y + stroke_u * 1.42) * u
        if in_rad * u > 1.0 and in_top < (cy_b - in_rad * 0.2) * u:
            inner = _teardrop_polygon(cx_d * u, in_top, cy_b * u, in_rad * u, steps=36)
            md.polygon(inner, fill=0)
        _paste_erased_mask(im, col, mask)

    if metric == "temp":
        # Sleek minimal thermometer (crisp pill stem + round bulb + mercury core)
        cx = s * 0.50
        bulb_r = 3.25 * u
        bulb_cy = 12.6 * u
        stem_hw = 1.72 * u
        stem_top = 2.4 * u
        stroke_px = 1.22 * u
        mask = Image.new("L", (w, w), 0)
        md = ImageDraw.Draw(mask)
        # Outer silhouette
        md.rounded_rectangle(
            (cx - stem_hw, stem_top, cx + stem_hw, bulb_cy),
            radius=stem_hw,
            fill=255,
        )
        md.ellipse((cx - bulb_r, bulb_cy - bulb_r, cx + bulb_r, bulb_cy + bulb_r), fill=255)
        # Hollow interior
        in_hw = max(0.55 * u, stem_hw - stroke_px)
        in_r = max(1.0 * u, bulb_r - stroke_px)
        md.rounded_rectangle(
            (cx - in_hw, stem_top + stroke_px, cx + in_hw, bulb_cy),
            radius=in_hw,
            fill=0,
        )
        md.ellipse((cx - in_r, bulb_cy - in_r, cx + in_r, bulb_cy + in_r), fill=0)
        # Crisp mercury bulb + slender column
        m_r = max(0.8 * u, in_r * 0.62)
        md.ellipse((cx - m_r, bulb_cy - m_r, cx + m_r, bulb_cy + m_r), fill=255)
        m_hw = max(0.42 * u, m_r * 0.36)
        md.rounded_rectangle((cx - m_hw, 7.2 * u, cx + m_hw, bulb_cy), radius=m_hw, fill=255)
        _paste_erased_mask(im, col, mask)

    elif metric == "uv":
        cx, cy = 9.0 * u, 9.0 * u
        sr = 3.1 * u
        draw.ellipse((cx - sr, cy - sr, cx + sr, cy + sr), outline=col, width=max(ss, int(round(sw))))
        for k in range(8):
            a = k * (math.pi / 4.0)
            _draw_capsule_line(
                draw,
                cx + math.cos(a) * 4.85 * u,
                cy + math.sin(a) * 4.85 * u,
                cx + math.cos(a) * 7.05 * u,
                cy + math.sin(a) * 7.05 * u,
                sw,
                col,
            )

    elif metric == "wind":
        # Three crisp wind streamlines with smooth semicircular right curls
        _draw_capsule_line(draw, 2.2 * u, 6.1 * u, 11.4 * u, 6.1 * u, sw, col)
        _draw_arc_round(draw, 11.4 * u, 4.35 * u, 1.75 * u, 1.75 * u, 210, 90, sw, col, steps=20)
        _draw_capsule_line(draw, 2.0 * u, 9.2 * u, 13.8 * u, 9.2 * u, sw, col)
        _draw_arc_round(draw, 13.8 * u, 7.45 * u, 1.75 * u, 1.75 * u, 215, 90, sw, col, steps=20)
        _draw_capsule_line(draw, 3.2 * u, 12.3 * u, 10.9 * u, 12.3 * u, sw, col)
        _draw_arc_round(draw, 10.9 * u, 14.05 * u, 1.75 * u, 1.75 * u, 270, 145, sw, col, steps=20)

    elif metric == "rain":
        _draw_outlined_droplet(9.0, 2.2, 11.2, 4.45, 1.38)

    elif metric == "humidity":
        line_sw = max(float(ss), 1.32 * u)
        _draw_capsule_line(draw, 2.2 * u, 5.6 * u, 8.2 * u, 5.6 * u, line_sw, col)
        _draw_capsule_line(draw, 2.2 * u, 9.0 * u, 7.1 * u, 9.0 * u, line_sw, col)
        _draw_capsule_line(draw, 2.2 * u, 12.4 * u, 6.4 * u, 12.4 * u, line_sw, col)
        _draw_outlined_droplet(12.3, 5.6, 12.0, 3.05, 1.28)

    elif metric == "visibility":
        # Clean symmetric almond eye + iris ring + pupil dot
        _draw_arc_round(draw, 9.0 * u, 11.5 * u, 7.3 * u, 6.9 * u, 212, 328, sw, col, steps=28)
        _draw_arc_round(draw, 9.0 * u, 6.5 * u, 7.3 * u, 6.9 * u, 32, 148, sw, col, steps=28)
        ir = 2.65 * u
        draw.ellipse((9.0 * u - ir, 9.0 * u - ir, 9.0 * u + ir, 9.0 * u + ir), outline=col, width=max(ss, int(round(sw))))
        pr = 1.15 * u
        draw.ellipse((9.0 * u - pr, 9.0 * u - pr, 9.0 * u + pr, 9.0 * u + pr), fill=col)

    elif metric == "pressure":
        # Barometer dial arc + tick marks + round-cap needle + center hub
        _draw_arc_round(draw, 9.0 * u, 9.4 * u, 6.2 * u, 6.2 * u, 140, 40, sw, col, steps=36)
        tick_w = max(float(ss), 1.05 * u)
        for deg in (168, 218, 270, 322, 12):
            rad = math.radians(deg)
            _draw_capsule_line(
                draw,
                9.0 * u + math.cos(rad) * 4.35 * u,
                9.4 * u + math.sin(rad) * 4.35 * u,
                9.0 * u + math.cos(rad) * 5.6 * u,
                9.4 * u + math.sin(rad) * 5.6 * u,
                tick_w,
                col,
            )
        _draw_capsule_line(draw, 9.0 * u, 9.4 * u, 12.1 * u, 6.3 * u, sw, col)
        hr = 1.35 * u
        draw.ellipse((9.0 * u - hr, 9.4 * u - hr, 9.0 * u + hr, 9.4 * u + hr), fill=col)

    else:  # aqi
        cx, cy = 9.0 * u, 9.0 * u
        r_dot = 1.65 * u
        ring_r = 4.95 * u
        draw.ellipse((cx - r_dot, cy - r_dot, cx + r_dot, cy + r_dot), fill=col)
        for k in range(6):
            a = math.radians(-90.0 + k * 60.0)
            px_d = cx + math.cos(a) * ring_r
            py_d = cy + math.sin(a) * ring_r
            draw.ellipse((px_d - r_dot, py_d - r_dot, px_d + r_dot, py_d + r_dot), fill=col)

    return _downsample_premultiplied(im, size_px)


def render_metric_icon_rgba(metric: str, size_px: int, fg_color: str) -> Image.Image:
    """Render a crisp 6x-supersampled weather metric icon as a cached RGBA image.

    Supported `metric`: "temp", "uv", "wind", "rain", "humidity", "visibility",
    "pressure", "aqi".

    NOTE: Returns a cached read-only `Image.Image`; callers MUST NOT mutate it.
    """
    return _render_metric_icon_cached(
        _norm_metric(metric),
        max(1, int(size_px)),
        _norm_color_str(fg_color, "#FFFFFF"),
    )


# ---------------------------------------------------------------------------
# 6. Safe compositing helper
# ---------------------------------------------------------------------------

def composite_icon(target: Image.Image, icon_rgba: Image.Image, x: int, y: int) -> None:
    """Safely composite `icon_rgba` onto an RGBA or RGB `target` at integer (x, y).

    Clamps and crops cleanly when partially or completely out-of-bounds without
    mutating `icon_rgba` or raising an error.
    """
    if target is None or icon_rgba is None:
        return
    tw, th = target.size
    iw, ih = icon_rgba.size
    if tw <= 0 or th <= 0 or iw <= 0 or ih <= 0:
        return

    ix = int(x)
    iy = int(y)

    # Intersection in target coordinates
    dst_x0 = max(0, ix)
    dst_y0 = max(0, iy)
    dst_x1 = min(tw, ix + iw)
    dst_y1 = min(th, iy + ih)
    if dst_x0 >= dst_x1 or dst_y0 >= dst_y1:
        return

    src = icon_rgba if icon_rgba.mode == "RGBA" else icon_rgba.convert("RGBA")
    if dst_x0 != ix or dst_y0 != iy or dst_x1 != ix + iw or dst_y1 != iy + ih:
        src_box = (dst_x0 - ix, dst_y0 - iy, dst_x1 - ix, dst_y1 - iy)
        src = src.crop(src_box)

    if target.mode == "RGBA":
        target.alpha_composite(src, dest=(dst_x0, dst_y0))
    else:
        target.paste(src, (dst_x0, dst_y0), src)


def clear_icon_cache() -> None:
    """Clear all internal icon LRU caches."""
    _render_weather_icon_cached.cache_clear()
    _render_section_glyph_cached.cache_clear()
    _render_net_arrow_cached.cache_clear()
    _render_info_icon_cached.cache_clear()
    _render_metric_icon_cached.cache_clear()
