"""Pure-Pillow 2x-supersampled 60-second telemetry sparkline renderer (RAM/CPU/GPU/NET).

Zero Tkinter dependency so headless CI, tests, and background render workers can use this
module safely. Matches all 6 Desk Widget styles (aqua, pixel, xiaomi, botanical, serif,
sans) across Light/Dark themes and VI/EN localization.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import math
import os
import sys
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from system_client import (
    DEFAULT_HISTORY_WINDOW_SEC,
    DEFAULT_MAX_NET_DT_SEC,
    SystemSample,
    format_net_speed,
)

VALID_KINDS = ("ram", "cpu", "gpu", "net")
VALID_STYLES = ("aqua", "pixel", "xiaomi", "botanical", "serif", "sans")
MIN_NET_CEILING_BPS = 10_000.0  # 10 KB/s (decimal SI) so 0 traffic sits cleanly on baseline
_SS = 2  # 2x supersampling for crisp anti-aliased lines and typography


@dataclass(frozen=True)
class _ChartTheme:
    style: str
    is_dark: bool
    bg: tuple[int, int, int]
    card_bg: tuple[int, int, int]
    border: tuple[int, int, int]
    grid: tuple[int, int, int]
    baseline: tuple[int, int, int]
    ink: tuple[int, int, int]
    muted: tuple[int, int, int]
    accent_ram: tuple[int, int, int]
    accent_cpu: tuple[int, int, int]
    accent_gpu: tuple[int, int, int]
    net_down: tuple[int, int, int]
    net_up: tuple[int, int, int]
    badge_bg: tuple[int, int, int]
    corner_radius: int
    use_serif: bool
    gap_hatch: tuple[int, int, int]


def _hex(h: str) -> tuple[int, int, int]:
    s = h.strip().lstrip("#")
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))


def _mix(
    c1: tuple[int, int, int], c2: tuple[int, int, int], t: float
) -> tuple[int, int, int]:
    u = max(0.0, min(1.0, float(t)))
    return (
        int(round(c1[0] + (c2[0] - c1[0]) * u)),
        int(round(c1[1] + (c2[1] - c1[1]) * u)),
        int(round(c1[2] + (c2[2] - c1[2]) * u)),
    )


def _norm_style(style: str) -> str:
    st = (style or "aqua").strip().lower()
    if st == "esl":
        return "sans"
    return st if st in VALID_STYLES else "aqua"


def _norm_kind(kind: str) -> str:
    k = (kind or "cpu").strip().lower()
    return k if k in VALID_KINDS else "cpu"


def _norm_lang(lang: str) -> str:
    return "en" if (lang or "vi").strip().lower().startswith("en") else "vi"


def _get_theme(style: str, is_dark: bool) -> _ChartTheme:
    st = _norm_style(style)
    if st == "sans":
        if is_dark:
            return _ChartTheme(
                style=st,
                is_dark=True,
                bg=_hex("#1D1E1C"),
                card_bg=_hex("#252623"),
                border=_hex("#454742"),
                grid=_hex("#343632"),
                baseline=_hex("#4B4D47"),
                ink=_hex("#ECECE7"),
                muted=_hex("#A2A29B"),
                accent_ram=_hex("#C9CFC4"),
                accent_cpu=_hex("#E85B52"),
                accent_gpu=_hex("#D8A657"),
                net_down=_hex("#D2D2CA"),
                net_up=_hex("#E85B52"),
                badge_bg=_hex("#31332E"),
                corner_radius=6,
                use_serif=False,
                gap_hatch=_hex("#3B3D38"),
            )
        return _ChartTheme(
            style=st,
            is_dark=False,
            bg=_hex("#E6E6E2"),
            card_bg=_hex("#EEEEEA"),
            border=_hex("#B2B2AC"),
            grid=_hex("#D2D2CC"),
            baseline=_hex("#9C9C96"),
            ink=_hex("#181818"),
            muted=_hex("#555552"),
            accent_ram=_hex("#3C3C38"),
            accent_cpu=_hex("#BD261E"),
            accent_gpu=_hex("#6E542B"),
            net_down=_hex("#2B2B28"),
            net_up=_hex("#BD261E"),
            badge_bg=_hex("#DCDCD6"),
            corner_radius=6,
            use_serif=False,
            gap_hatch=_hex("#C8C8C2"),
        )

    if st == "serif":
        if is_dark:
            return _ChartTheme(
                style=st,
                is_dark=True,
                bg=_hex("#15171A"),
                card_bg=_hex("#1C1F24"),
                border=_hex("#343940"),
                grid=_hex("#272C33"),
                baseline=_hex("#3E454E"),
                ink=_hex("#ECEFF4"),
                muted=_hex("#A8B2BE"),
                accent_ram=_hex("#7E9BB8"),
                accent_cpu=_hex("#C88D55"),
                accent_gpu=_hex("#84A98C"),
                net_down=_hex("#7E9BB8"),
                net_up=_hex("#C88D55"),
                badge_bg=_hex("#242931"),
                corner_radius=8,
                use_serif=True,
                gap_hatch=_hex("#2C323B"),
            )
        return _ChartTheme(
            style=st,
            is_dark=False,
            bg=_hex("#F7F7F5"),
            card_bg=_hex("#FFFFFF"),
            border=_hex("#CFD5DC"),
            grid=_hex("#E4E7EB"),
            baseline=_hex("#B7C0C9"),
            ink=_hex("#181B20"),
            muted=_hex("#4C5560"),
            accent_ram=_hex("#4E657A"),
            accent_cpu=_hex("#A66A38"),
            accent_gpu=_hex("#4A7A68"),
            net_down=_hex("#3A6B91"),
            net_up=_hex("#B8622E"),
            badge_bg=_hex("#ECEFF2"),
            corner_radius=8,
            use_serif=True,
            gap_hatch=_hex("#D8DDE3"),
        )

    if st == "botanical":
        if is_dark:
            return _ChartTheme(
                style=st,
                is_dark=True,
                bg=_hex("#0F171D"),
                card_bg=_hex("#162129"),
                border=_hex("#2C3D4B"),
                grid=_hex("#202E39"),
                baseline=_hex("#354857"),
                ink=_hex("#E8F1F6"),
                muted=_hex("#9FB4C2"),
                accent_ram=_hex("#69B3D6"),
                accent_cpu=_hex("#5CC4A2"),
                accent_gpu=_hex("#D68F5E"),
                net_down=_hex("#5CB3DC"),
                net_up=_hex("#E08D52"),
                badge_bg=_hex("#1D2E3A"),
                corner_radius=10,
                use_serif=False,
                gap_hatch=_hex("#253644"),
            )
        return _ChartTheme(
            style=st,
            is_dark=False,
            bg=_hex("#F6FAFC"),
            card_bg=_hex("#FFFFFF"),
            border=_hex("#C2D4E0"),
            grid=_hex("#DCE7EE"),
            baseline=_hex("#A7BFCF"),
            ink=_hex("#18242C"),
            muted=_hex("#496170"),
            accent_ram=_hex("#2B6E90"),
            accent_cpu=_hex("#2A7E66"),
            accent_gpu=_hex("#B5673B"),
            net_down=_hex("#2176A3"),
            net_up=_hex("#C4632D"),
            badge_bg=_hex("#E2EFF6"),
            corner_radius=10,
            use_serif=False,
            gap_hatch=_hex("#CEE0EA"),
        )

    if st == "pixel":
        if is_dark:
            return _ChartTheme(
                style=st,
                is_dark=True,
                bg=_hex("#141218"),
                card_bg=_hex("#1D1A24"),
                border=_hex("#3B3842"),
                grid=_hex("#2B2635"),
                baseline=_hex("#49454F"),
                ink=_hex("#E6E0E9"),
                muted=_hex("#CAC4D0"),
                accent_ram=_hex("#CBBFFF"),
                accent_cpu=_hex("#7FD0E6"),
                accent_gpu=_hex("#F2B8B5"),
                net_down=_hex("#7CCEE6"),
                net_up=_hex("#E892C5"),
                badge_bg=_hex("#2B2536"),
                corner_radius=4,
                use_serif=False,
                gap_hatch=_hex("#312C3C"),
            )
        return _ChartTheme(
            style=st,
            is_dark=False,
            bg=_hex("#F3EEF9"),
            card_bg=_hex("#FAF8FD"),
            border=_hex("#CEC1E2"),
            grid=_hex("#E0D7EE"),
            baseline=_hex("#B5A6CF"),
            ink=_hex("#1D1B20"),
            muted=_hex("#49454F"),
            accent_ram=_hex("#6750A4"),
            accent_cpu=_hex("#2F789E"),
            accent_gpu=_hex("#B3425E"),
            net_down=_hex("#2872A8"),
            net_up=_hex("#B83B78"),
            badge_bg=_hex("#EADDFF"),
            corner_radius=4,
            use_serif=False,
            gap_hatch=_hex("#D5C9E8"),
        )

    if st == "xiaomi":
        if is_dark:
            return _ChartTheme(
                style=st,
                is_dark=True,
                bg=_hex("#08090C"),
                card_bg=_hex("#12151C"),
                border=_hex("#282D3A"),
                grid=_hex("#1D222D"),
                baseline=_hex("#343B4C"),
                ink=_hex("#F4F6FA"),
                muted=_hex("#A5AEBF"),
                accent_ram=_hex("#38BDF8"),
                accent_cpu=_hex("#FF6900"),
                accent_gpu=_hex("#A78BFA"),
                net_down=_hex("#34B4F6"),
                net_up=_hex("#FF7417"),
                badge_bg=_hex("#1C212C"),
                corner_radius=12,
                use_serif=False,
                gap_hatch=_hex("#232936"),
            )
        return _ChartTheme(
            style=st,
            is_dark=False,
            bg=_hex("#F3F4F6"),
            card_bg=_hex("#FFFFFF"),
            border=_hex("#D4D9E2"),
            grid=_hex("#E5E8EE"),
            baseline=_hex("#C2C8D4"),
            ink=_hex("#191C22"),
            muted=_hex("#505662"),
            accent_ram=_hex("#0284C7"),
            accent_cpu=_hex("#FF6900"),
            accent_gpu=_hex("#7C3AED"),
            net_down=_hex("#0284C7"),
            net_up=_hex("#EA580C"),
            badge_bg=_hex("#ECEFF4"),
            corner_radius=12,
            use_serif=False,
            gap_hatch=_hex("#D8DCE5"),
        )

    # Default: aqua (PANTONE 14-4812 TCX Aqua Splash #85CED1)
    if is_dark:
        return _ChartTheme(
            style="aqua",
            is_dark=True,
            bg=_hex("#0D191C"),
            card_bg=_hex("#152529"),
            border=_hex("#264147"),
            grid=_hex("#1F3439"),
            baseline=_hex("#2E4E55"),
            ink=_hex("#ECF9FA"),
            muted=_hex("#92B8BE"),
            accent_ram=_hex("#4CD4A8"),
            accent_cpu=_hex("#85CED1"),
            accent_gpu=_hex("#6BAEF0"),
            net_down=_hex("#85CED1"),
            net_up=_hex("#FF9F0A"),
            badge_bg=_hex("#183A40"),
            corner_radius=10,
            use_serif=False,
            gap_hatch=_hex("#20373C"),
        )
    return _ChartTheme(
        style="aqua",
        is_dark=False,
        bg=_hex("#F1FAFA"),
        card_bg=_hex("#FFFFFF"),
        border=_hex("#C5E2E5"),
        grid=_hex("#DCEEF0"),
        baseline=_hex("#B3D4D8"),
        ink=_hex("#0E2A30"),
        muted=_hex("#3B626B"),
        accent_ram=_hex("#2E9D76"),
        accent_cpu=_hex("#147D86"),
        accent_gpu=_hex("#3B82C4"),
        net_down=_hex("#147D86"),
        net_up=_hex("#D97706"),
        badge_bg=_hex("#D4F0F2"),
        corner_radius=10,
        use_serif=False,
        gap_hatch=_hex("#CBE3E6"),
    )


@lru_cache(maxsize=96)
def _load_font(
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
        if serif:
            fn = "DejaVuSerif-Bold.ttf" if (is_bold or is_semi) else "DejaVuSerif.ttf"
        else:
            fn = "DejaVuSans-Bold.ttf" if (is_bold or is_semi) else "DejaVuSans.ttf"
        candidates.append(f"/usr/share/fonts/truetype/dejavu/{fn}")
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, max(8, int(size_px)))
            except Exception:
                continue
    return ImageFont.load_default()


def _valid_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    f = float(val)
    if not math.isfinite(f) or f < 0.0:
        return None
    return f


def _extract_attr(sample: SystemSample, attr: str) -> float | None:
    if getattr(sample, "is_gap", False):
        return None
    return _valid_float(getattr(sample, attr, None))


def _sort_samples(samples: list[SystemSample] | tuple[SystemSample, ...] | None) -> list[SystemSample]:
    if not samples:
        return []
    valid: list[SystemSample] = []
    for s in samples:
        ts = getattr(s, "ts_mono", None)
        if ts is None or isinstance(ts, bool) or not isinstance(ts, (int, float)):
            continue
        if math.isfinite(float(ts)):
            valid.append(s)
    valid.sort(key=lambda s: float(s.ts_mono))
    return valid


def _window_bounds(
    ordered: list[SystemSample], window_sec: float = DEFAULT_HISTORY_WINDOW_SEC
) -> tuple[float, float] | None:
    if not ordered:
        return None
    t_end = float(ordered[-1].ts_mono)
    t_start = t_end - max(1.0, float(window_sec))
    return t_start, t_end


def _build_segments(
    ordered: list[SystemSample],
    attr: str,
    t_start: float,
    t_end: float,
    max_gap_sec: float = DEFAULT_MAX_NET_DT_SEC,
) -> tuple[list[list[tuple[float, float]]], int]:
    """Split a series into contiguous valid (ts_mono, value) segments.

    ALWAYS skips ``is_gap=True`` markers (never using their copied prev values!),
    skips invalid/None values, and breaks segments whenever consecutive samples are
    separated by more than ``max_gap_sec``. Returns ``(segments, gap_break_count)``.
    """
    segments: list[list[tuple[float, float]]] = []
    cur: list[tuple[float, float]] = []
    gap_breaks = 0
    saw_gap_since_valid = False
    is_pct = attr in ("ram_pct", "cpu_pct", "gpu_pct")

    for s in ordered:
        ts = float(s.ts_mono)
        if ts < t_start - 1e-6 or ts > t_end + 1e-6:
            continue
        if getattr(s, "is_gap", False):
            if cur:
                segments.append(cur)
                cur = []
                saw_gap_since_valid = True
            gap_breaks += 1
            continue
        val = _valid_float(getattr(s, attr, None))
        if val is None:
            if cur:
                segments.append(cur)
                cur = []
                saw_gap_since_valid = True
            continue
        if is_pct:
            val = max(0.0, min(100.0, val))

        if cur:
            dt = ts - cur[-1][0]
            if dt > max_gap_sec:
                segments.append(cur)
                cur = [(ts, val)]
                gap_breaks += 1
                saw_gap_since_valid = False
                continue
            if dt <= 1e-6:
                cur[-1] = (ts, val)
                continue
        elif saw_gap_since_valid:
            saw_gap_since_valid = False
        cur.append((ts, val))

    if cur:
        segments.append(cur)
    return segments, gap_breaks


def _summarize_segments(segments: list[list[tuple[float, float]]]) -> dict[str, Any]:
    pts = [pt for seg in segments for pt in seg]
    if not pts:
        return {
            "now": None,
            "avg": None,
            "peak": None,
            "min": None,
            "valid_count": 0,
        }
    vals = [v for _, v in pts]
    return {
        "now": pts[-1][1],
        "avg": sum(vals) / len(vals),
        "peak": max(vals),
        "min": min(vals),
        "valid_count": len(vals),
    }


def compute_sparkline_stats(
    kind: str,
    samples: list[SystemSample],
    gpu_available: bool = True,
    *,
    window_sec: float = DEFAULT_HISTORY_WINDOW_SEC,
    max_gap_sec: float = DEFAULT_MAX_NET_DT_SEC,
) -> dict[str, Any]:
    """Compute honest summary statistics for a 60s system sparkline.

    Always excludes ``is_gap=True`` markers and ``None``/invalid values. Never fabricates ``0``.

    Returns dict with:
    - ``kind``: normalized ``"ram" | "cpu" | "gpu" | "net"``
    - ``unit``: ``"%"`` for ram/cpu/gpu, ``"B/s"`` for net
    - ``state``: ``"ok" | "empty" | "gpu_unavailable"``
    - ``valid_count``: count of valid samples contributing to stats
    - ``gap_count``: count of gap markers or ``dt > max_gap_sec`` breaks inside the window
    - ``has_gaps``: bool
    - ``window_sec``: float
    - For ``ram``/``cpu``/``gpu``: ``now``, ``avg``, ``peak``, ``min`` as ``float | None``.
    - For ``net``: ``down`` and ``up`` sub-dicts (each with ``now``, ``avg``, ``peak``, ``min``,
      ``valid_count``) plus top-level ``now``, ``avg``, ``peak``, ``min`` as
      ``{"down": ..., "up": ...}`` when ``valid_count > 0`` else ``None``.
    """
    k = _norm_kind(kind)
    win = max(1.0, float(window_sec))
    ordered = _sort_samples(samples)
    bounds = _window_bounds(ordered, win)

    if k == "gpu" and not gpu_available:
        return {
            "kind": k,
            "unit": "%",
            "state": "gpu_unavailable",
            "now": None,
            "avg": None,
            "peak": None,
            "min": None,
            "valid_count": 0,
            "gap_count": 0,
            "has_gaps": False,
            "window_sec": win,
        }

    if bounds is None:
        if k == "net":
            empty_s = {"now": None, "avg": None, "peak": None, "min": None, "valid_count": 0}
            return {
                "kind": k,
                "unit": "B/s",
                "state": "empty",
                "now": None,
                "avg": None,
                "peak": None,
                "min": None,
                "down": dict(empty_s),
                "up": dict(empty_s),
                "valid_count": 0,
                "gap_count": 0,
                "has_gaps": False,
                "window_sec": win,
            }
        return {
            "kind": k,
            "unit": "%",
            "state": "gpu_unavailable" if k == "gpu" else "empty",
            "now": None,
            "avg": None,
            "peak": None,
            "min": None,
            "valid_count": 0,
            "gap_count": 0,
            "has_gaps": False,
            "window_sec": win,
        }

    t_start, t_end = bounds

    if k == "net":
        down_segs, down_gaps = _build_segments(ordered, "net_down_bps", t_start, t_end, max_gap_sec)
        up_segs, up_gaps = _build_segments(ordered, "net_up_bps", t_start, t_end, max_gap_sec)
        down_st = _summarize_segments(down_segs)
        up_st = _summarize_segments(up_segs)
        gap_count = max(down_gaps, up_gaps)
        valid_ts = {
            round(float(s.ts_mono), 6)
            for s in ordered
            if t_start - 1e-6 <= float(s.ts_mono) <= t_end + 1e-6
            and not getattr(s, "is_gap", False)
            and (_valid_float(s.net_down_bps) is not None or _valid_float(s.net_up_bps) is not None)
        }
        valid_count = len(valid_ts)
        has_data = valid_count > 0
        return {
            "kind": k,
            "unit": "B/s",
            "state": "ok" if has_data else "empty",
            "now": {"down": down_st["now"], "up": up_st["now"]} if has_data else None,
            "avg": {"down": down_st["avg"], "up": up_st["avg"]} if has_data else None,
            "peak": {"down": down_st["peak"], "up": up_st["peak"]} if has_data else None,
            "min": {"down": down_st["min"], "up": up_st["min"]} if has_data else None,
            "down": down_st,
            "up": up_st,
            "valid_count": valid_count,
            "gap_count": gap_count,
            "has_gaps": gap_count > 0,
            "window_sec": win,
        }

    attr = {"ram": "ram_pct", "cpu": "cpu_pct", "gpu": "gpu_pct"}[k]
    segs, gap_count = _build_segments(ordered, attr, t_start, t_end, max_gap_sec)
    st = _summarize_segments(segs)
    if st["valid_count"] == 0:
        state = "gpu_unavailable" if k == "gpu" else "empty"
    else:
        state = "ok"
    return {
        "kind": k,
        "unit": "%",
        "state": state,
        "now": st["now"],
        "avg": st["avg"],
        "peak": st["peak"],
        "min": st["min"],
        "valid_count": st["valid_count"],
        "gap_count": gap_count,
        "has_gaps": gap_count > 0,
        "window_sec": win,
    }


def _compute_net_ceiling(max_bps: float) -> float:
    """Pick a clean decimal SI ceiling >= 10 KB/s with comfortable headroom."""
    raw = max(MIN_NET_CEILING_BPS, float(max_bps) * 1.18)
    exp = math.floor(math.log10(raw))
    base = 10.0 ** exp
    scaled = raw / base
    for step in (1.0, 2.0, 5.0, 10.0):
        if scaled <= step + 1e-9:
            return max(MIN_NET_CEILING_BPS, step * base)
    return max(MIN_NET_CEILING_BPS, 10.0 * base)


def _pchip_sample_xy(
    points: list[tuple[float, float]],
    y_min: float,
    y_max: float,
    step_px: float = 3.0,
) -> list[tuple[float, float]]:
    """Non-uniform Fritsch-Carlson monotone cubic Hermite (PCHIP) spline in screen coords.

    Zero overshoot guarantees curve stays strictly inside ``[y_min, y_max]``.
    """
    n = len(points)
    if n <= 2:
        return list(points)

    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    hs = [xs[i + 1] - xs[i] for i in range(n - 1)]
    if any(h <= 1e-6 for h in hs):
        return list(points)

    deltas = [(ys[i + 1] - ys[i]) / hs[i] for i in range(n - 1)]
    slopes = [0.0] * n

    for k in range(1, n - 1):
        d0, d1 = deltas[k - 1], deltas[k]
        if d0 * d1 > 0.0:
            w1 = 2.0 * hs[k] + hs[k - 1]
            w2 = hs[k] + 2.0 * hs[k - 1]
            slopes[k] = (w1 + w2) / (w1 / d0 + w2 / d1)

    def _edge_slope(h0: float, h1: float, d0: float, d1: float) -> float:
        m = ((2.0 * h0 + h1) * d0 - h0 * d1) / (h0 + h1)
        if m * d0 <= 0.0:
            return 0.0
        if (d0 * d1 < 0.0) and (abs(m) > 3.0 * abs(d0)):
            return 3.0 * d0
        return m

    slopes[0] = _edge_slope(hs[0], hs[1], deltas[0], deltas[1])
    slopes[-1] = _edge_slope(hs[-1], hs[-2], deltas[-1], deltas[-2])

    out: list[tuple[float, float]] = []
    for k in range(n - 1):
        x0, y0 = xs[k], ys[k]
        x1, y1 = xs[k + 1], ys[k + 1]
        h = hs[k]
        m0, m1 = slopes[k], slopes[k + 1]
        sub = max(2, min(28, int(math.ceil(abs(x1 - x0) / max(1.0, step_px)))))
        for j in range(sub):
            t = j / sub
            t2 = t * t
            t3 = t2 * t
            h00 = 2.0 * t3 - 3.0 * t2 + 1.0
            h10 = t3 - 2.0 * t2 + t
            h01 = -2.0 * t3 + 3.0 * t2
            h11 = t3 - t2
            x = x0 + t * h
            y = h00 * y0 + h10 * h * m0 + h01 * y1 + h11 * h * m1
            if y < y_min:
                y = y_min
            elif y > y_max:
                y = y_max
            out.append((x, y))
    out.append((xs[-1], max(y_min, min(y_max, ys[-1]))))
    return out


def _draw_gradient_fill(
    base_rgba: Image.Image,
    curve_pts: list[tuple[float, float]],
    plot_y1: int,
    plot_y2: int,
    color_rgb: tuple[int, int, int],
    top_alpha: int,
    bottom_alpha: int = 8,
) -> None:
    """Fill under a contiguous curve segment with a fast vertical alpha gradient."""
    if len(curve_pts) < 2:
        return
    h = max(2, plot_y2 - plot_y1 + 1)
    min_x = max(0, int(math.floor(min(p[0] for p in curve_pts))))
    max_x = min(base_rgba.width - 1, int(math.ceil(max(p[0] for p in curve_pts))))
    if max_x <= min_x:
        return
    w = max_x - min_x + 1

    # Mask clipped to segment bounding box for speed
    mask = Image.new("L", (w, h), 0)
    md = ImageDraw.Draw(mask)
    poly = [(curve_pts[0][0] - min_x, plot_y2 - plot_y1)]
    poly.extend((x - min_x, y - plot_y1) for x, y in curve_pts)
    poly.append((curve_pts[-1][0] - min_x, plot_y2 - plot_y1))
    md.polygon(poly, fill=255)

    # Fast C-level 1xH vertical gradient scaled to bbox width
    strip = Image.new("L", (1, h))
    # Build tiny alpha ramp using top valid y of the segment so fill looks rich even at low values
    seg_top_y = max(0, min(h - 1, int(math.floor(min(p[1] for p in curve_pts) - plot_y1))))
    ramp = [0] * h
    span = max(1, (h - 1) - seg_top_y)
    for py in range(seg_top_y, h):
        t = (py - seg_top_y) / span
        # Gentle ease so fill fades smoothly toward baseline
        ramp[py] = int(round(top_alpha * ((1.0 - t) ** 1.35) + bottom_alpha * (t ** 1.35)))
    for py in range(0, seg_top_y):
        ramp[py] = top_alpha
    strip.putdata(ramp)
    grad = strip.resize((w, h), Image.Resampling.NEAREST)

    # Combine polygon mask with vertical gradient via composite
    alpha_mask = Image.composite(grad, Image.new("L", (w, h), 0), mask)
    overlay = Image.new("RGBA", (w, h), (*color_rgb, 255))
    overlay.putalpha(alpha_mask)
    base_rgba.alpha_composite(overlay, dest=(min_x, plot_y1))


def _draw_dashed_hline(
    draw: ImageDraw.ImageDraw,
    x1: int,
    x2: int,
    y: int,
    color: tuple[int, int, int, int],
    dash: int,
    gap: int,
    width: int,
) -> None:
    x = x1
    step = dash + gap
    while x < x2:
        xe = min(x2, x + dash)
        draw.line([(x, y), (xe, y)], fill=color, width=width)
        x += step


def _draw_gap_ticks(
    draw: ImageDraw.ImageDraw,
    segments: list[list[tuple[float, float]]],
    t_start: float,
    t_end: float,
    plot_x1: float,
    plot_x2: float,
    plot_y1: float,
    plot_y2: float,
    theme: _ChartTheme,
    ss: int,
) -> None:
    """Subtly mark empty break spans between disjoint valid segments without drawing a fake line."""
    if len(segments) < 2:
        return
    span_t = max(1e-6, t_end - t_start)
    pw = plot_x2 - plot_x1
    tick_rgb = _mix(theme.card_bg, theme.muted, 0.42 if theme.is_dark else 0.36)
    tick_col = (*tick_rgb, 255)
    for i in range(len(segments) - 1):
        gx1 = plot_x1 + ((segments[i][-1][0] - t_start) / span_t) * pw
        gx2 = plot_x1 + ((segments[i + 1][0][0] - t_start) / span_t) * pw
        if gx2 - gx1 < 3 * ss:
            continue
        # Soft vertical dotted boundary ticks on the break edges
        for bx in (gx1 + ss, gx2 - ss):
            y = int(round(plot_y1 + 2 * ss))
            ye = int(round(plot_y2 - 2 * ss))
            while y < ye:
                draw.line([(bx, y), (bx, min(ye, y + 3 * ss))], fill=tick_col, width=max(1, ss))
                y += 7 * ss


def _fmt_pct(val: float | None) -> str:
    if val is None or not math.isfinite(val):
        return "--"
    return f"{int(round(val))}%"


def _text_w(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont | ImageFont.FreeTypeFont) -> int:
    try:
        box = draw.textbbox((0, 0), text, font=font)
        return int(box[2] - box[0])
    except Exception:
        return len(text) * 6


def _text_h(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont | ImageFont.FreeTypeFont) -> int:
    try:
        box = draw.textbbox((0, 0), text, font=font)
        return int(box[3] - box[1])
    except Exception:
        return 10


def _draw_empty_state(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    plot_x1: int,
    plot_y1: int,
    plot_x2: int,
    plot_y2: int,
    theme: _ChartTheme,
    message: str,
    sub_message: str,
    font_msg: ImageFont.ImageFont | ImageFont.FreeTypeFont,
    font_sub: ImageFont.ImageFont | ImageFont.FreeTypeFont,
    is_gpu_missing: bool,
    ss: int,
) -> None:
    """Render an honest empty or GPU-unavailable state with zero fake curve/baseline."""
    cx = (plot_x1 + plot_x2) // 2
    cy = (plot_y1 + plot_y2) // 2
    box_w = max(80 * ss, min(plot_x2 - plot_x1 - 12 * ss, int((plot_x2 - plot_x1) * 0.88)))
    box_h = max(36 * ss, min(plot_y2 - plot_y1 - 8 * ss, 54 * ss))
    bx1 = cx - box_w // 2
    by1 = cy - box_h // 2
    bx2 = cx + box_w // 2
    by2 = cy + box_h // 2

    # Dashed inner placeholder frame (clearly signals "no data", never a flat 0% line)
    frame_col = (*theme.border, 190)
    dash = 5 * ss
    gap = 4 * ss
    _draw_dashed_hline(draw, bx1 + 4 * ss, bx2 - 4 * ss, by1, frame_col, dash, gap, max(1, ss))
    _draw_dashed_hline(draw, bx1 + 4 * ss, bx2 - 4 * ss, by2, frame_col, dash, gap, max(1, ss))

    # Centered subtle status dot / icon mark
    icon_col = (*_mix(theme.muted, theme.accent_gpu if is_gpu_missing else theme.accent_cpu, 0.35), 220)
    mw = _text_w(draw, message, font_msg)
    mh = _text_h(draw, message, font_msg)
    has_sub = bool(sub_message) and (plot_y2 - plot_y1) >= 48 * ss
    sh = _text_h(draw, sub_message, font_sub) if has_sub else 0
    total_h = mh + (3 * ss + sh if has_sub else 0)
    top_y = cy - total_h // 2

    if is_gpu_missing:
        # Small crossed-circle symbol left of message if room allows
        r = max(4 * ss, mh // 2)
        if mw + r * 3 + 12 * ss < box_w:
            ix = cx - (mw + r * 2 + 6 * ss) // 2 + r
            iy = top_y + mh // 2 + ss
            draw.ellipse([ix - r, iy - r, ix + r, iy + r], outline=icon_col, width=max(1, ss + ss // 2))
            off = int(round(r * 0.65))
            draw.line([(ix - off, iy + off), (ix + off, iy - off)], fill=icon_col, width=max(1, ss + ss // 2))
            tx = ix + r + 6 * ss
            draw.text((tx, top_y), message, font=font_msg, fill=(*theme.ink, 225))
        else:
            draw.text((cx - mw // 2, top_y), message, font=font_msg, fill=(*theme.ink, 225))
    else:
        draw.text((cx - mw // 2, top_y), message, font=font_msg, fill=(*theme.ink, 225))

    if has_sub:
        sw = _text_w(draw, sub_message, font_sub)
        draw.text((cx - sw // 2, top_y + mh + 4 * ss), sub_message, font=font_sub, fill=(*theme.muted, 215))


def _render_series_segments(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    segments: list[list[tuple[float, float]]],
    t_start: float,
    t_end: float,
    y_min: float,
    y_max: float,
    plot_x1: float,
    plot_y1: float,
    plot_x2: float,
    plot_y2: float,
    color_rgb: tuple[int, int, int],
    is_dark: bool,
    line_width: int,
    fill_top_alpha: int,
    fill_bottom_alpha: int,
    ss: int,
    draw_end_dot: bool = True,
) -> None:
    span_t = max(1e-6, t_end - t_start)
    span_y = max(1e-6, y_max - y_min)
    pw = plot_x2 - plot_x1
    ph = plot_y2 - plot_y1

    def _to_xy(ts: float, val: float) -> tuple[float, float]:
        fx = max(0.0, min(1.0, (ts - t_start) / span_t))
        fy = max(0.0, min(1.0, (val - y_min) / span_y))
        return (plot_x1 + fx * pw, plot_y2 - fy * ph)

    screen_segs = [[_to_xy(ts, val) for ts, val in seg] for seg in segments if seg]
    if not screen_segs:
        return

    # 1. Fill pass first so strokes always sit sharply above gradients
    for pts in screen_segs:
        if len(pts) >= 2:
            smooth = _pchip_sample_xy(pts, plot_y1, plot_y2, step_px=3.0)
            _draw_gradient_fill(
                canvas,
                smooth,
                int(round(plot_y1)),
                int(round(plot_y2)),
                color_rgb,
                top_alpha=fill_top_alpha,
                bottom_alpha=fill_bottom_alpha,
            )

    # 2. Crisp stroke pass (and single-point markers) with soft pre-mixed halo
    stroke_col = (*color_rgb, 255)
    halo_base = (20, 22, 26) if is_dark else (255, 255, 255)
    halo_col = (*_mix(halo_base, color_rgb, 0.34 if is_dark else 0.24), 255)
    ring_col = (255, 255, 255, 255) if not is_dark else (24, 26, 30, 255)

    for s_idx, pts in enumerate(screen_segs):
        is_last_seg = s_idx == len(screen_segs) - 1
        if len(pts) == 1:
            px, py = pts[0]
            hr = 5.0 * ss
            r = 2.8 * ss
            draw.ellipse([px - hr, py - hr, px + hr, py + hr], fill=halo_col)
            draw.ellipse([px - r - ss, py - r - ss, px + r + ss, py + r + ss], fill=ring_col)
            draw.ellipse([px - r, py - r, px + r, py + r], fill=stroke_col)
            continue
        smooth = _pchip_sample_xy(pts, plot_y1, plot_y2, step_px=2.5)
        draw.line(smooth, fill=stroke_col, width=line_width, joint="curve")
        if draw_end_dot and is_last_seg:
            px, py = pts[-1]
            hr = 4.6 * ss
            r = 2.5 * ss
            draw.ellipse([px - hr, py - hr, px + hr, py + hr], fill=halo_col)
            draw.ellipse([px - r - ss * 0.8, py - r - ss * 0.8, px + r + ss * 0.8, py + r + ss * 0.8], fill=ring_col)
            draw.ellipse([px - r, py - r, px + r, py + r], fill=stroke_col)


def render_system_sparkline(
    kind: str,
    samples: list[SystemSample],
    width: int,
    height: int,
    style: str = "aqua",
    is_dark: bool = True,
    lang: str = "vi",
    gpu_available: bool = True,
) -> Image.Image:
    """Render a 2x-supersampled 60-second sparkline chart for RAM, CPU, GPU, or NET.

    Honest data contract:
    - Always skips ``is_gap=True`` samples for plotting and summary statistics.
    - Leaves blank visual breaks across ``is_gap=True`` markers, ``None`` values, or ``dt > 15s``.
    - Renders localized empty / GPU-unavailable states with zero fabricated curves or zeros.
    - For ``kind="net"``, draws two distinct labeled series (Download ↓ and Upload ↑) using
      decimal SI units (KB/s = 1000 B/s, MB/s = 1,000,000 B/s) via ``format_net_speed``.
    """
    k = _norm_kind(kind)
    st = _norm_style(style)
    lg = _norm_lang(lang)
    is_en = lg == "en"
    w = max(80, int(width))
    h = max(56, int(height))

    theme = _get_theme(st, bool(is_dark))
    ss = _SS
    sw, sh = w * ss, h * ss

    canvas = Image.new("RGBA", (sw, sh), (*theme.card_bg, 255))
    # Fill outer corners with style bg if rounded card
    if theme.corner_radius > 0:
        outer = Image.new("RGBA", (sw, sh), (*theme.bg, 255))
        card_mask = Image.new("L", (sw, sh), 0)
        cm_draw = ImageDraw.Draw(card_mask)
        cm_draw.rounded_rectangle(
            [0, 0, sw - 1, sh - 1],
            radius=theme.corner_radius * ss,
            fill=255,
        )
        outer.paste(canvas, (0, 0), card_mask)
        canvas = outer

    draw = ImageDraw.Draw(canvas, "RGBA")
    draw.rounded_rectangle(
        [0, 0, sw - 1, sh - 1],
        radius=theme.corner_radius * ss,
        outline=(*theme.border, 255),
        width=max(1, ss),
    )

    stats = compute_sparkline_stats(k, samples, gpu_available=gpu_available)
    ordered = _sort_samples(samples)
    bounds = _window_bounds(ordered, DEFAULT_HISTORY_WINDOW_SEC)

    compact = h < 92 or w < 250
    ui_s = 1.0 if compact else max(1.0, min(1.45, min(w / 460.0, h / 220.0)))
    axis_col = _mix(theme.muted, theme.ink, 0.35)
    pad_x = int(round((9 if compact else 12 * ui_s) * ss))
    pad_top = int(round((6 if compact else 8 * ui_s) * ss))
    pad_bot = int(round((6 if compact else 8 * ui_s) * ss))

    font_title = _load_font(int(round((10.5 if compact else 12.5 * ui_s) * ss)), bold=True, serif=theme.use_serif)
    font_stat = _load_font(int(round((9.5 if compact else 11.0 * ui_s) * ss)), serif=theme.use_serif, weight="semibold")
    font_stat_b = _load_font(int(round((9.5 if compact else 11.0 * ui_s) * ss)), bold=True, serif=theme.use_serif)
    font_axis = _load_font(int(round((8.5 if compact else 10.5 * ui_s) * ss)), serif=theme.use_serif, weight="semibold")
    font_empty = _load_font(int(round((10.5 if compact else 12.0 * ui_s) * ss)), bold=True, serif=theme.use_serif)

    # Header strings & layout
    lbl_now = "Now" if is_en else "Hiện tại"
    lbl_avg = "Avg" if is_en else "TB"
    lbl_peak = "Peak" if is_en else "Đỉnh"
    lbl_gap = "gap" if is_en else "gián đoạn"

    header_h = int(round((16 if compact else max(22.0, 22.0 * ui_s)) * ss))
    if k == "net" and not compact:
        header_h = int(round(max(24.0, 24.0 * ui_s) * ss))

    if k == "net":
        down_lbl = "Down" if is_en else "Tải xuống"
        up_lbl = "Up" if is_en else "Tải lên"
        down_now_s = format_net_speed(stats["down"]["now"], lg) if stats["down"]["now"] is not None else "--"
        up_now_s = format_net_speed(stats["up"]["now"], lg) if stats["up"]["now"] is not None else "--"

        # Draw compact legend pills in header
        hy = pad_top
        pill_h = header_h - 2 * ss
        x_cur = pad_x
        pills = (
            (theme.net_down, "↓", f"↓ {down_lbl if w >= 330 else ('Dn' if is_en else 'Xuống')} {down_now_s}", down_now_s),
            (theme.net_up, "↑", f"↑ {up_lbl if w >= 330 else ('Up' if is_en else 'Lên')} {up_now_s}", up_now_s),
        )
        for col, arrow, txt, val_s in pills:
            tw = _text_w(draw, txt, font_stat_b)
            pw = tw + int(round(18 * ui_s * ss))
            if x_cur + pw > sw - pad_x:
                short_txt = f"{arrow} {val_s}"
                tw = _text_w(draw, short_txt, font_stat_b)
                pw = tw + int(round(16 * ui_s * ss))
                txt = short_txt
            pill_fill = _mix(theme.card_bg, col, 0.17 if theme.is_dark else 0.12)
            pill_outline = _mix(theme.card_bg, col, 0.56 if theme.is_dark else 0.48)
            draw.rounded_rectangle(
                [x_cur, hy, x_cur + pw, hy + pill_h],
                radius=pill_h // 2,
                fill=(*pill_fill, 255),
                outline=(*pill_outline, 255),
                width=max(1, ss // 2),
            )
            dr = 2.9 * ui_s * ss
            dcx = x_cur + int(round(7 * ui_s * ss))
            dcy = hy + pill_h // 2
            draw.ellipse([dcx - dr, dcy - dr, dcx + dr, dcy + dr], fill=(*col, 255))
            draw.text((x_cur + int(round(13 * ui_s * ss)), dcy), txt, font=font_stat_b, fill=(*theme.ink, 255), anchor="lm")
            x_cur += pw + int(round(6 * ui_s * ss))

        # Right-side peak/avg summary when space permits
        if stats["state"] == "ok" and w >= 340:
            peak_d = format_net_speed(stats["down"]["peak"], lg) if stats["down"]["peak"] is not None else "--"
            peak_u = format_net_speed(stats["up"]["peak"], lg) if stats["up"]["peak"] is not None else "--"
            meta_txt = f"{lbl_peak}: ↓ {peak_d} · ↑ {peak_u}"
            mw = _text_w(draw, meta_txt, font_axis)
            if x_cur + mw + 4 * ss <= sw - pad_x:
                draw.text(
                    (sw - pad_x - mw, hy + pill_h // 2),
                    meta_txt,
                    font=font_axis,
                    fill=(*axis_col, 255),
                    anchor="lm",
                )
    else:
        title_map = {"ram": "RAM", "cpu": "CPU", "gpu": "GPU"}
        accent = {"ram": theme.accent_ram, "cpu": theme.accent_cpu, "gpu": theme.accent_gpu}[k]
        hy = pad_top
        dr = 3.5 * ui_s * ss
        title_txt = title_map[k]
        th_t = _text_h(draw, title_txt, font_title)
        line_cy = hy + max(th_t, int(round(14 * ui_s * ss))) // 2
        draw.ellipse([pad_x, line_cy - dr, pad_x + dr * 2, line_cy + dr], fill=(*accent, 255))
        draw.text((pad_x + dr * 2 + int(round(6 * ui_s * ss)), line_cy - th_t // 2 - ss // 2), title_txt, font=font_title, fill=(*theme.ink, 255))
        left_end = pad_x + dr * 2 + int(round(6 * ui_s * ss)) + _text_w(draw, title_txt, font_title) + 8 * ss

        if stats["has_gaps"] and stats["state"] == "ok" and w >= 300:
            gt = f"· {lbl_gap}"
            gtw = _text_w(draw, gt, font_axis)
            gth = _text_h(draw, gt, font_axis)
            draw.text((left_end, line_cy - gth // 2), gt, font=font_axis, fill=(*axis_col, 240))
            left_end += gtw + 6 * ss

        if stats["state"] == "ok":
            items = (
                (lbl_now, _fmt_pct(stats["now"]), True),
                (lbl_avg, _fmt_pct(stats["avg"]), False),
                (lbl_peak, _fmt_pct(stats["peak"]), False),
            )
            rx = sw - pad_x
            # Render right-aligned stats only if they fit cleanly without colliding with title
            segs_txt: list[tuple[str, str, bool, int, int]] = []
            total_w = 0
            sep_w = int(round(11 * ui_s * ss))
            for idx, (lbl, val, is_bold) in enumerate(items):
                vf = font_stat_b if is_bold else font_stat
                lw = _text_w(draw, f"{lbl} ", font_axis)
                vw = _text_w(draw, val, vf)
                segs_txt.append((lbl, val, is_bold, lw, vw))
                total_w += lw + vw + (sep_w if idx > 0 else 0)
            if total_w > sw - left_end - 8 * ss and len(segs_txt) == 3:
                segs_txt = segs_txt[:1]
                total_w = segs_txt[0][3] + segs_txt[0][4]
            cx = rx - total_w
            for idx, (lbl, val, is_bold, lw, vw) in enumerate(segs_txt):
                if idx > 0:
                    cx += sep_w
                vf = font_stat_b if is_bold else font_stat
                lh = _text_h(draw, lbl, font_axis)
                vh = _text_h(draw, val, vf)
                draw.text((cx, line_cy - lh // 2), f"{lbl} ", font=font_axis, fill=(*axis_col, 255))
                draw.text(
                    (cx + lw, line_cy - vh // 2 - (ss // 2 if is_bold else 0)),
                    val,
                    font=vf,
                    fill=(*(accent if is_bold else theme.ink), 255),
                )
                cx += lw + vw
        elif stats["state"] == "gpu_unavailable":
            na_txt = "--"
            nw = _text_w(draw, na_txt, font_stat_b)
            nh = _text_h(draw, na_txt, font_stat_b)
            draw.text((sw - pad_x - nw, line_cy - nh // 2), na_txt, font=font_stat_b, fill=(*axis_col, 240))
        else:
            na_txt = "--"
            nw = _text_w(draw, na_txt, font_stat_b)
            nh = _text_h(draw, na_txt, font_stat_b)
            draw.text((sw - pad_x - nw, line_cy - nh // 2), na_txt, font=font_stat_b, fill=(*axis_col, 240))

    # Plot box geometry (measured from real font heights/widths so bold/scaled labels never clip)
    sample_x_h = _text_h(draw, "Hiện tại", font_axis)
    axis_bottom_h = (11 * ss) if compact else max(16 * ss, sample_x_h + 7 * ss)
    plot_y1 = pad_top + header_h + (3 if compact else int(round(5 * ui_s))) * ss
    plot_y2 = sh - pad_bot - axis_bottom_h
    if plot_y2 - plot_y1 < 18 * ss:
        plot_y2 = sh - pad_bot - 2 * ss

    if k == "net":
        max_seen = 0.0
        if stats["down"]["peak"] is not None:
            max_seen = max(max_seen, float(stats["down"]["peak"]))
        if stats["up"]["peak"] is not None:
            max_seen = max(max_seen, float(stats["up"]["peak"]))
        y_min = 0.0
        y_max = _compute_net_ceiling(max_seen)
        y_ticks = [
            (0.0, "0"),
            (y_max * 0.5, format_net_speed(y_max * 0.5, lg)),
            (y_max, format_net_speed(y_max, lg)),
        ]
    else:
        y_min = 0.0
        y_max = 100.0
        y_ticks = [(0.0, "0%"), (50.0, "50%"), (100.0, "100%")]

    left_axis_w = max(_text_w(draw, lbl, font_axis) for _, lbl in y_ticks) + int(round(8 * ui_s * ss))
    plot_x1 = pad_x + (left_axis_w if stats["state"] == "ok" else 4 * ss)
    plot_x2 = sw - pad_x

    # Empty / GPU unavailable states
    if stats["state"] != "ok" or bounds is None:
        if stats["state"] == "gpu_unavailable":
            msg = "GPU data unavailable" if is_en else "Không có dữ liệu GPU"
            sub = "No telemetry detected" if is_en else "Không phát hiện cảm biến GPU"
            _draw_empty_state(
                canvas, draw, pad_x + 4 * ss, plot_y1, plot_x2 - 4 * ss, plot_y2,
                theme, msg, sub, font_empty, font_axis, is_gpu_missing=True, ss=ss,
            )
        else:
            msg = "Collecting data..." if is_en else "Đang thu thập dữ liệu..."
            sub = "Waiting for valid 60s samples" if is_en else "Đang chờ mẫu hợp lệ trong 60 giây"
            _draw_empty_state(
                canvas, draw, pad_x + 4 * ss, plot_y1, plot_x2 - 4 * ss, plot_y2,
                theme, msg, sub, font_empty, font_axis, is_gpu_missing=False, ss=ss,
            )
        out = canvas.convert("RGB").resize((w, h), Image.Resampling.LANCZOS)
        return out

    t_start, t_end = bounds

    # Horizontal gridlines + Y labels
    for val, lbl in y_ticks:
        fy = (val - y_min) / max(1e-6, y_max - y_min)
        gy = int(round(plot_y2 - fy * (plot_y2 - plot_y1)))
        if val <= y_min + 1e-6:
            draw.line([(plot_x1, gy), (plot_x2, gy)], fill=(*theme.baseline, 255), width=max(1, ss))
        else:
            _draw_dashed_hline(
                draw, plot_x1, plot_x2, gy,
                (*theme.grid, 235), dash=4 * ss, gap=3 * ss, width=max(1, ss),
            )
        lh = _text_h(draw, lbl, font_axis)
        lw = _text_w(draw, lbl, font_axis)
        ly = max(plot_y1 - lh // 2, min(plot_y2 - lh // 2, gy - lh // 2))
        draw.text((plot_x1 - int(round(6 * ui_s * ss)) - lw, ly), lbl, font=font_axis, fill=(*axis_col, 255))

    # Plot series
    line_w = max(2, int(round((1.9 if compact else 2.2 * ui_s) * ss)))
    if k == "net":
        down_segs, _ = _build_segments(ordered, "net_down_bps", t_start, t_end)
        up_segs, _ = _build_segments(ordered, "net_up_bps", t_start, t_end)
        # Gap break ticks (use union / whichever has segments)
        _draw_gap_ticks(draw, down_segs if len(down_segs) >= len(up_segs) else up_segs,
                        t_start, t_end, plot_x1, plot_x2, plot_y1, plot_y2, theme, ss)
        # Draw Download fill + stroke first, then Upload clearly on top with distinct color
        _render_series_segments(
            canvas, draw, down_segs, t_start, t_end, y_min, y_max,
            plot_x1, plot_y1, plot_x2, plot_y2,
            theme.net_down, theme.is_dark,
            line_width=line_w,
            fill_top_alpha=72 if theme.is_dark else 58,
            fill_bottom_alpha=6,
            ss=ss,
        )
        _render_series_segments(
            canvas, draw, up_segs, t_start, t_end, y_min, y_max,
            plot_x1, plot_y1, plot_x2, plot_y2,
            theme.net_up, theme.is_dark,
            line_width=max(2, line_w - (0 if compact else 0)),
            fill_top_alpha=52 if theme.is_dark else 40,
            fill_bottom_alpha=4,
            ss=ss,
        )
    else:
        attr = {"ram": "ram_pct", "cpu": "cpu_pct", "gpu": "gpu_pct"}[k]
        accent = {"ram": theme.accent_ram, "cpu": theme.accent_cpu, "gpu": theme.accent_gpu}[k]
        segs, _ = _build_segments(ordered, attr, t_start, t_end)
        _draw_gap_ticks(draw, segs, t_start, t_end, plot_x1, plot_x2, plot_y1, plot_y2, theme, ss)
        _render_series_segments(
            canvas, draw, segs, t_start, t_end, y_min, y_max,
            plot_x1, plot_y1, plot_x2, plot_y2,
            accent, theme.is_dark,
            line_width=line_w,
            fill_top_alpha=88 if theme.is_dark else 68,
            fill_bottom_alpha=8,
            ss=ss,
        )

    # X-axis time ticks anchored to real 60s window ending at newest sample's ts_mono
    if sh - plot_y2 >= 11 * ss:
        x_lbl_y = plot_y2 + 4 * ss
        lbl_left = "-60s"
        lbl_mid = "-30s"
        lbl_right = "Now" if is_en else "Hiện tại"
        mid_x = (plot_x1 + plot_x2) // 2
        # Left
        draw.text((plot_x1, x_lbl_y), lbl_left, font=font_axis, fill=(*axis_col, 255))
        # Mid
        mw = _text_w(draw, lbl_mid, font_axis)
        draw.text((mid_x - mw // 2, x_lbl_y), lbl_mid, font=font_axis, fill=(*axis_col, 255))
        # Right
        rw = _text_w(draw, lbl_right, font_axis)
        draw.text((plot_x2 - rw, x_lbl_y), lbl_right, font=font_axis, fill=(*theme.ink, 255))

    return canvas.convert("RGB").resize((w, h), Image.Resampling.LANCZOS)


__all__ = [
    "VALID_KINDS",
    "VALID_STYLES",
    "MIN_NET_CEILING_BPS",
    "compute_sparkline_stats",
    "render_system_sparkline",
]
