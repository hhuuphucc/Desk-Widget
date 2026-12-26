"""Astronomical Vietnamese lunar calendar & perpetual almanac (pure Python, zero dependencies).

Algorithm references:
    - Hồ Ngọc Đức, "Thuật toán tính âm lịch Việt Nam" (Astronomical Vietnamese
      Lunar Calendar Algorithm), based on Jean Meeus, *Astronomical Algorithms*
      (Willmann-Bell, 1998).
      Reference: https://www.informatik.uni-leipzig.de/~duc/amlich/
    - Apparent geocentric solar longitude for the 24 Solar Terms (Tiết khí):
      VSOP87D truncated Earth heliocentric longitude series (Meeus, Appendix III /
      NREL SPA Table A.4), FK5 equinox correction, IAU nutation in longitude
      (Meeus Ch. 22), eccentricity-aware aberration, and Espenak & Meeus
      (NASA) ΔT polynomials. Accurate to < 1 minute (UTC+7) across 1800–2199.

License / Reuse notice:
    The underlying astronomical algorithm and reference tables published by
    Dr. Hồ Ngọc Đức are freely reusable for open-source and non-commercial
    software with attribution to the author. This module is a clean pure-Python
    implementation following those published equations with fixed Vietnam
    standard time (UTC+7).

Scope & caveats:
    - Target supported solar date range: 1800-01-01 through 2199-12-31.
    - Fixed UTC+7 (Hanoi meridian) is applied uniformly across the entire range,
      matching modern Vietnamese civil calendar rules (post-1967) and standard
      Vietnamese astronomical almanacs. Historical official calendars before
      1968 occasionally used other reference meridians (e.g., UTC+8), which
      can shift dates when a new moon or major solar term falls between 23:00
      and 24:00 UTC+7.
    - Solar dates outside 1800–2199 return ``LunarDate(..., supported=False)`` /
      ``LunarAlmanac(..., supported=False)`` without raising an exception.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
import math

VIETNAM_TZ_OFFSET = 7.0
VIETNAM_TZ = timezone(timedelta(hours=7))
MIN_SUPPORTED_YEAR = 1800
MAX_SUPPORTED_YEAR = 2199

_CAN = ("Giáp", "Ất", "Bính", "Đinh", "Mậu", "Kỷ", "Canh", "Tân", "Nhâm", "Quý")
_CHI = ("Tý", "Sửu", "Dần", "Mão", "Thìn", "Tỵ", "Ngọ", "Mùi", "Thân", "Dậu", "Tuất", "Hợi")

_MONTH_NAMES_VI = (
    "",
    "Tháng Giêng",
    "Tháng Hai",
    "Tháng Ba",
    "Tháng Tư",
    "Tháng Năm",
    "Tháng Sáu",
    "Tháng Bảy",
    "Tháng Tám",
    "Tháng Chín",
    "Tháng Mười",
    "Tháng Một",
    "Tháng Chạp",
)

_HOUR_RANGES = (
    "23–01",
    "01–03",
    "03–05",
    "05–07",
    "07–09",
    "09–11",
    "11–13",
    "13–15",
    "15–17",
    "17–19",
    "19–21",
    "21–23",
)

# 12 Thần Sát (Thanh Long cycle starting at Thanh Long branch of each lunar month).
_ZODIAC_DEITIES = (
    ("Thanh Long", "Hoàng Đạo"),
    ("Minh Đường", "Hoàng Đạo"),
    ("Thiên Hình", "Hắc Đạo"),
    ("Chu Tước", "Hắc Đạo"),
    ("Kim Quỹ", "Hoàng Đạo"),
    ("Thiên Đức", "Hoàng Đạo"),
    ("Bạch Hổ", "Hắc Đạo"),
    ("Ngọc Đường", "Hoàng Đạo"),
    ("Thiên Lao", "Hắc Đạo"),
    ("Huyền Vũ", "Hắc Đạo"),
    ("Tư Mệnh", "Hoàng Đạo"),
    ("Câu Trận", "Hắc Đạo"),
)

# Offsets from Thanh Long start branch that are Hoàng Đạo (0, 1, 4, 5, 7, 10).
_HOANG_DAO_OFFSETS = frozenset((0, 1, 4, 5, 7, 10))

# 12 Trực (Kiến Trừ thập nhị thần), anchored to Solar Term month branch.
_TRUC_NAMES = (
    "Kiến",
    "Trừ",
    "Mãn",
    "Bình",
    "Định",
    "Chấp",
    "Phá",
    "Nguy",
    "Thành",
    "Thu",
    "Khai",
    "Bế",
)

# 60-year Sexagenary cycle Nạp Âm (30 pairs; each consecutive pair shares one entry).
_NAP_AM_30: tuple[tuple[str, str], ...] = (
    ("Hải Trung Kim", "Kim"),       # 0: Giáp Tý, Ất Sửu
    ("Lư Trung Hỏa", "Hỏa"),        # 1: Bính Dần, Đinh Mão
    ("Đại Lâm Mộc", "Mộc"),         # 2: Mậu Thìn, Kỷ Tỵ
    ("Lộ Bàng Thổ", "Thổ"),         # 3: Canh Ngọ, Tân Mùi
    ("Kiếm Phong Kim", "Kim"),      # 4: Nhâm Thân, Quý Dậu
    ("Sơn Đầu Hỏa", "Hỏa"),         # 5: Giáp Tuất, Ất Hợi
    ("Giản Hạ Thủy", "Thủy"),       # 6: Bính Tý, Đinh Sửu
    ("Thành Đầu Thổ", "Thổ"),       # 7: Mậu Dần, Kỷ Mão
    ("Bạch Lạp Kim", "Kim"),        # 8: Canh Thìn, Tân Tỵ
    ("Dương Liễu Mộc", "Mộc"),      # 9: Nhâm Ngọ, Quý Mùi
    ("Tuyền Trung Thủy", "Thủy"),   # 10: Giáp Thân, Ất Dậu
    ("Ốc Thượng Thổ", "Thổ"),       # 11: Bính Tuất, Đinh Hợi
    ("Tích Lịch Hỏa", "Hỏa"),       # 12: Mậu Tý, Kỷ Sửu
    ("Tùng Bách Mộc", "Mộc"),       # 13: Canh Dần, Tân Mão
    ("Trường Lưu Thủy", "Thủy"),    # 14: Nhâm Thìn, Quý Tỵ
    ("Sa Trung Kim", "Kim"),        # 15: Giáp Ngọ, Ất Mùi
    ("Sơn Hạ Hỏa", "Hỏa"),          # 16: Bính Thân, Đinh Dậu
    ("Bình Địa Mộc", "Mộc"),        # 17: Mậu Tuất, Kỷ Hợi
    ("Bích Thượng Thổ", "Thổ"),     # 18: Canh Tý, Tân Sửu
    ("Kim Bạc Kim", "Kim"),         # 19: Nhâm Dần, Quý Mão
    ("Phúc Đăng Hỏa", "Hỏa"),       # 20: Giáp Thìn, Ất Tỵ
    ("Thiên Hà Thủy", "Thủy"),      # 21: Bính Ngọ, Đinh Mùi
    ("Đại Trạch Thổ", "Thổ"),       # 22: Mậu Thân, Kỷ Dậu
    ("Thoa Xuyến Kim", "Kim"),      # 23: Canh Tuất, Tân Hợi
    ("Tang Đố Mộc", "Mộc"),         # 24: Nhâm Tý, Quý Sửu
    ("Đại Khê Thủy", "Thủy"),       # 25: Giáp Dần, Ất Mão
    ("Sa Trung Thổ", "Thổ"),        # 26: Bính Thìn, Đinh Tỵ
    ("Thiên Thượng Hỏa", "Hỏa"),    # 27: Mậu Ngọ, Kỷ Mùi
    ("Thạch Lựu Mộc", "Mộc"),       # 28: Canh Thân, Tân Dậu
    ("Đại Hải Thủy", "Thủy"),       # 29: Nhâm Tuất, Quý Hợi
)

# Nhị Thập Bát Tú (28 lunar mansions), indexed by (JDN + 11) % 28.
# Verified against Vietnamese almanacs across 2024–2026:
#   2024-02-10 -> Đê, 2025-01-29 -> Sâm, 2025-02-21 -> Lâu,
#   2026-02-03 -> Dực, 2026-02-17 -> Thất.
_SAO_28: tuple[tuple[str, str], ...] = (
    ("Giác", "Tốt"),
    ("Cang", "Xấu"),
    ("Đê", "Xấu"),
    ("Phòng", "Tốt"),
    ("Tâm", "Xấu"),
    ("Vĩ", "Tốt"),
    ("Cơ", "Tốt"),
    ("Đẩu", "Tốt"),
    ("Ngưu", "Xấu"),
    ("Nữ", "Xấu"),
    ("Hư", "Xấu"),
    ("Nguy", "Xấu"),
    ("Thất", "Tốt"),
    ("Bích", "Tốt"),
    ("Khuê", "Xấu"),
    ("Lâu", "Tốt"),
    ("Vị", "Tốt"),
    ("Mão", "Xấu"),
    ("Tất", "Tốt"),
    ("Chủy", "Xấu"),
    ("Sâm", "Tốt"),
    ("Tỉnh", "Tốt"),
    ("Quỷ", "Xấu"),
    ("Liễu", "Xấu"),
    ("Tinh", "Xấu"),
    ("Trương", "Tốt"),
    ("Dực", "Xấu"),
    ("Chẩn", "Tốt"),
)

# Hỷ Thần & Tài Thần directions indexed by Day Can (0=Giáp .. 9=Quý).
# Standard Vietnamese Lịch Vạn Niên (Hiệp Kỷ Biện Phương Thư).
_HY_THAN_BY_CAN = (
    "Đông Bắc",   # Giáp
    "Tây Bắc",    # Ất
    "Tây Nam",    # Bính
    "Chính Nam",  # Đinh
    "Đông Nam",   # Mậu
    "Đông Bắc",   # Kỷ
    "Tây Bắc",    # Canh
    "Tây Nam",    # Tân
    "Chính Nam",  # Nhâm
    "Đông Nam",   # Quý
)

_TAI_THAN_BY_CAN = (
    "Đông Nam",    # Giáp
    "Đông Nam",    # Ất
    "Chính Đông",  # Bính
    "Chính Đông",  # Đinh
    "Chính Bắc",   # Mậu
    "Chính Nam",   # Kỷ
    "Tây Nam",     # Canh
    "Tây Nam",     # Tân
    "Tây Bắc",     # Nhâm
    "Chính Bắc",   # Quý
)

# 24 Solar Terms (Tiết khí) indexed by k = lon_deg // 15 (0 = Xuân phân 0° .. 23 = Kinh trập 345°).
# Tuple: (name_vi, meaning_vi, name_en)
_SOLAR_TERMS: tuple[tuple[str, str, str], ...] = (
    ("Xuân phân", "Giữa xuân", "Vernal Equinox"),
    ("Thanh minh", "Trong sáng", "Clear and Bright"),
    ("Cốc vũ", "Mưa rào", "Grain Rain"),
    ("Lập hạ", "Đầu hạ", "Start of Summer"),
    ("Tiểu mãn", "Lũ nhỏ", "Grain Buds"),
    ("Mang chủng", "Chòm sao", "Grain in Ear"),
    ("Hạ chí", "Giữa hạ", "Summer Solstice"),
    ("Tiểu thử", "Nóng nhẹ", "Minor Heat"),
    ("Đại thử", "Nóng oi", "Major Heat"),
    ("Lập thu", "Đầu thu", "Start of Autumn"),
    ("Xử thử", "Mưa ngâu", "End of Heat"),
    ("Bạch lộ", "Nắng nhạt", "White Dew"),
    ("Thu phân", "Giữa thu", "Autumnal Equinox"),
    ("Hàn lộ", "Mát mẻ", "Cold Dew"),
    ("Sương giáng", "Sương mù", "Frost's Descent"),
    ("Lập đông", "Đầu đông", "Start of Winter"),
    ("Tiểu tuyết", "Tuyết nhẹ", "Minor Snow"),
    ("Đại tuyết", "Tuyết dày", "Major Snow"),
    ("Đông chí", "Giữa đông", "Winter Solstice"),
    ("Tiểu hàn", "Rét nhẹ", "Minor Cold"),
    ("Đại hàn", "Rét đậm", "Major Cold"),
    ("Lập xuân", "Đầu xuân", "Start of Spring"),
    ("Vũ thủy", "Ẩm ướt", "Rain Water"),
    ("Kinh trập", "Sâu nở", "Awakening of Insects"),
)

# Approximate day-of-year (since Jan 1) offset for solar term k (starting from k=0 Xuân phân ~ day 79).
# Used only as a starting seed for Newton-Raphson root finding.
_J2000_UTC = datetime(2000, 1, 1, 12, 0, tzinfo=timezone.utc)

# VSOP87D truncated Earth heliocentric longitude series (radians * 1e8).
# Source: Jean Meeus, *Astronomical Algorithms* (2nd ed., 1998), Appendix III /
# NREL Solar Position Algorithm Table A.4.
_VSOP_L0: tuple[tuple[int, float, float], ...] = (
    (175347046, 0.0, 0.0),
    (3341656, 4.6692568, 6283.07585),
    (34894, 4.62610, 12566.1517),
    (3497, 2.7441, 5753.3849),
    (3418, 2.8289, 3.5231),
    (3136, 3.6277, 77713.7715),
    (2676, 4.4181, 7860.4194),
    (2343, 6.1352, 3930.2097),
    (1324, 0.7425, 11506.7698),
    (1273, 2.0371, 529.6910),
    (1199, 1.1096, 1577.3435),
    (990, 5.233, 5884.927),
    (902, 2.045, 26.298),
    (857, 3.508, 398.149),
    (780, 1.179, 5223.694),
    (753, 2.533, 5507.553),
    (505, 4.583, 18849.228),
    (492, 4.205, 775.523),
    (357, 2.920, 0.067),
    (317, 5.849, 11790.629),
    (284, 1.899, 796.298),
    (271, 0.315, 10977.079),
    (243, 0.345, 5486.778),
    (206, 4.806, 2544.314),
    (205, 1.869, 5573.143),
    (202, 2.458, 6069.777),
)
_VSOP_L1: tuple[tuple[int, float, float], ...] = (
    (628331966747, 0.0, 0.0),
    (206059, 2.678235, 6283.07585),
    (4303, 2.6351, 12566.1517),
    (425, 1.590, 3.523),
    (119, 5.796, 26.298),
    (109, 2.966, 1577.344),
    (93, 2.59, 18849.23),
    (72, 1.14, 529.69),
    (68, 1.87, 398.15),
    (67, 4.41, 5507.55),
    (59, 2.89, 5223.69),
    (56, 2.17, 155.42),
    (45, 0.40, 796.30),
    (36, 0.47, 775.52),
    (29, 2.65, 7.11),
    (21, 5.34, 0.98),
)
_VSOP_L2: tuple[tuple[int, float, float], ...] = (
    (52919, 0.0, 0.0),
    (8720, 1.0721, 6283.0758),
    (309, 0.867, 12566.152),
    (27, 0.05, 3.52),
    (16, 5.19, 26.30),
    (16, 3.68, 155.42),
    (10, 0.76, 18849.23),
)
_VSOP_L3: tuple[tuple[int, float, float], ...] = (
    (289, 5.844, 6283.076),
    (35, 0.0, 0.0),
    (17, 5.49, 12566.15),
)
_VSOP_L4: tuple[tuple[int, float, float], ...] = ((114, 3.142, 0.0),)
_VSOP_L5: tuple[tuple[int, float, float], ...] = ((1, 3.14, 0.0),)

# Specific Vietnamese lunar holidays: (day, month) -> (holiday_vi, holiday_en).
# Applied only in non-leap months; overrides generic Mùng 1 / Rằm labels.
# Dynamic Giao thừa (last day of month 12: 29 or 30) is handled in _resolve_holiday.
_HOLIDAYS: dict[tuple[int, int], tuple[str, str]] = {
    (1, 1): ("Tết Nguyên Đán", "Lunar New Year (Tết)"),
    (15, 1): ("Rằm tháng Giêng", "First Full Moon Festival"),
    (3, 3): ("Hàn Thực", "Cold Food Festival"),
    (10, 3): ("Giỗ Tổ Hùng Vương", "Hung Kings' Commemoration Day"),
    (15, 4): ("Phật Đản", "Vesak (Buddha's Birthday)"),
    (5, 5): ("Đoan Ngọ", "Duanwu Festival"),
    (15, 7): ("Vu Lan", "Vu Lan Festival"),
    (15, 8): ("Trung Thu", "Mid-Autumn Festival"),
    (23, 12): ("Ông Công Ông Táo", "Kitchen Gods' Day"),
}

_NEW_MOON_LABEL = ("Mùng 1", "New Moon (1st Lunar Day)")
_FULL_MOON_LABEL = ("Rằm", "Full Moon (15th Lunar Day)")
_GIAO_THUA_LABEL = ("Giao thừa", "Lunar New Year's Eve")


@dataclass(frozen=True)
class LunarDate:
    day: int
    month: int
    year: int
    is_leap: bool
    can_chi_year: str
    can_chi_month: str
    can_chi_day: str
    holiday_vi: str
    holiday_en: str
    supported: bool = True


@dataclass(frozen=True)
class SolarTermInfo:
    index: int
    lon_deg: int
    name_vi: str
    meaning_vi: str
    name_en: str
    dt_utc7: datetime
    time_vi: str
    formatted_vi: str


@dataclass(frozen=True)
class LunarAlmanac:
    day: int
    month: int
    year: int
    is_leap: bool
    month_name_vi: str
    month_days: int
    month_size_code: str
    can_chi_year: str
    can_chi_month: str
    can_chi_day: str
    can_chi_hour_ty: str
    auspicious_hours: tuple[str, ...]
    auspicious_hour_branches: tuple[str, ...]
    day_zodiac_status: str
    day_zodiac_deity: str
    nap_am_vi: str
    hanh_vi: str
    truc_name: str
    sao_name: str
    sao_type: str
    huong_xuat_hanh_hy: str
    huong_xuat_hanh_tai: str
    tuoi_xung_vi: str
    solar_term_current: SolarTermInfo | None
    solar_terms_in_month: tuple[SolarTermInfo, ...]
    holiday_vi: str
    holiday_en: str
    supported: bool = True


_UNSUPPORTED = LunarDate(
    day=0,
    month=0,
    year=0,
    is_leap=False,
    can_chi_year="",
    can_chi_month="",
    can_chi_day="",
    holiday_vi="",
    holiday_en="",
    supported=False,
)

_UNSUPPORTED_ALMANAC = LunarAlmanac(
    day=0,
    month=0,
    year=0,
    is_leap=False,
    month_name_vi="",
    month_days=0,
    month_size_code="",
    can_chi_year="",
    can_chi_month="",
    can_chi_day="",
    can_chi_hour_ty="",
    auspicious_hours=(),
    auspicious_hour_branches=(),
    day_zodiac_status="",
    day_zodiac_deity="",
    nap_am_vi="",
    hanh_vi="",
    truc_name="",
    sao_name="",
    sao_type="",
    huong_xuat_hanh_hy="",
    huong_xuat_hanh_tai="",
    tuoi_xung_vi="",
    solar_term_current=None,
    solar_terms_in_month=(),
    holiday_vi="",
    holiday_en="",
    supported=False,
)


def jd_from_date(dd: int, mm: int, yy: int) -> int:
    """Compute the Julian Day Number (JDN) for a Gregorian/Julian calendar date."""
    a = (14 - mm) // 12
    y = yy + 4800 - a
    m = mm + 12 * a - 3
    jd = dd + (153 * m + 2) // 5 + 365 * y + y // 4 - y // 100 + y // 400 - 32045
    if jd < 2299161:
        jd = dd + (153 * m + 2) // 5 + 365 * y + y // 4 - 32083
    return jd


def _delta_t_seconds(year_decimal: float) -> float:
    """Espenak & Meeus (NASA) ΔT = TT - UT polynomials in seconds (1800–2200+)."""
    y = year_decimal
    if 2005.0 <= y < 2050.0:
        t = y - 2000.0
        return 62.92 + 0.32217 * t + 0.005589 * t * t
    if 2050.0 <= y < 2150.0:
        return -20.0 + 32.0 * ((y - 1820.0) / 100.0) ** 2 - 0.5628 * (2150.0 - y)
    if 1986.0 <= y < 2005.0:
        t = y - 2000.0
        return (
            63.86
            + 0.3345 * t
            - 0.060374 * t * t
            + 0.0017275 * t**3
            + 0.000651814 * t**4
            + 0.00002373599 * t**5
        )
    if 1961.0 <= y < 1986.0:
        t = y - 1975.0
        return 45.45 + 1.067 * t - t * t / 260.0 - t**3 / 718.0
    if 1941.0 <= y < 1961.0:
        t = y - 1950.0
        return 29.07 + 0.407 * t - t * t / 233.0 + t**3 / 2547.0
    if 1920.0 <= y < 1941.0:
        t = y - 1920.0
        return 21.20 + 0.84493 * t - 0.076100 * t * t + 0.0020936 * t**3
    if 1900.0 <= y < 1920.0:
        t = y - 1900.0
        return -2.79 + 1.494119 * t - 0.0598939 * t * t + 0.0061966 * t**3 - 0.000197 * t**4
    if 1860.0 <= y < 1900.0:
        t = y - 1860.0
        return (
            7.62
            + 0.5737 * t
            - 0.251754 * t * t
            + 0.01680668 * t**3
            - 0.0004473624 * t**4
            + t**5 / 233174.0
        )
    if 1800.0 <= y < 1860.0:
        t = y - 1800.0
        return (
            13.72
            - 0.332447 * t
            + 0.0068612 * t * t
            + 0.0041116 * t**3
            - 0.00037436 * t**4
            + 0.0000121272 * t**5
            - 0.0000001699 * t**6
            + 0.000000000875 * t**7
        )
    u = (y - 1820.0) / 100.0
    return -20.0 + 32.0 * u * u


def _vsop_sum(terms: tuple[tuple[int, float, float], ...], tau: float) -> float:
    return sum(a * math.cos(b + c * tau) for a, b, c in terms)


def apparent_solar_longitude_deg(jd_ut: float) -> float:
    """Return apparent geocentric solar ecliptic longitude in degrees [0, 360) for JD (UT)."""
    year_est = 2000.0 + (jd_ut - 2451545.0) / 365.25
    jde = jd_ut + _delta_t_seconds(year_est) / 86400.0
    tau = (jde - 2451545.0) / 365250.0
    tau2 = tau * tau
    tau3 = tau2 * tau

    l_rad = (
        _vsop_sum(_VSOP_L0, tau)
        + _vsop_sum(_VSOP_L1, tau) * tau
        + _vsop_sum(_VSOP_L2, tau) * tau2
        + _vsop_sum(_VSOP_L3, tau) * tau3
        + _vsop_sum(_VSOP_L4, tau) * (tau3 * tau)
        + _vsop_sum(_VSOP_L5, tau) * (tau3 * tau2)
    ) * 1e-8
    theta_deg = (math.degrees(l_rad) + 180.0) % 360.0

    # VSOP87 dynamical equinox -> FK5 frame (Meeus Ch. 25, eq. 25.9).
    theta_fk5 = theta_deg - 0.09033 / 3600.0

    # Nutation in longitude Δψ (Meeus Ch. 22 leading terms).
    t_cen = tau * 10.0
    t2 = t_cen * t_cen
    dr = math.pi / 180.0
    omega = (125.04452 - 1934.136261 * t_cen + 0.0020708 * t2) * dr
    l_sun = (280.4665 + 36000.7698 * t_cen) * dr
    l_moon = (218.3165 + 481267.8813 * t_cen) * dr
    d_psi_deg = (
        -17.20 * math.sin(omega)
        - 1.32 * math.sin(2.0 * l_sun)
        - 0.23 * math.sin(2.0 * l_moon)
        + 0.21 * math.sin(2.0 * omega)
    ) / 3600.0

    # Aberration including Earth-Sun distance eccentricity factor (-20.4898" / R).
    m_sun = (357.52911 + 35999.05029 * t_cen - 0.0001537 * t2) * dr
    r_au = 1.00014 - 0.01671 * math.cos(m_sun) - 0.00014 * math.cos(2.0 * m_sun)
    aberr_deg = (-20.4898 / r_au) / 3600.0

    return (theta_fk5 + d_psi_deg + aberr_deg) % 360.0


def _jd_ut_to_dt_utc7(jd_ut: float) -> datetime:
    """Convert Julian Day (UT) to timezone-aware UTC+7 datetime safely for 1800–2199."""
    # Avoid datetime.fromtimestamp() because Windows raises OSError for pre-1970 timestamps.
    return (_J2000_UTC + timedelta(days=jd_ut - 2451545.0)).astimezone(VIETNAM_TZ)


def _format_solar_term_info(term_k: int, dt_utc7: datetime) -> SolarTermInfo:
    k = term_k % 24
    name_vi, meaning_vi, name_en = _SOLAR_TERMS[k]
    time_vi = f"{dt_utc7.hour:02d}g{dt_utc7.minute:02d} ngày {dt_utc7.day:02d}/{dt_utc7.month:02d}"
    return SolarTermInfo(
        index=k,
        lon_deg=k * 15,
        name_vi=name_vi,
        meaning_vi=meaning_vi,
        name_en=name_en,
        dt_utc7=dt_utc7,
        time_vi=time_vi,
        formatted_vi=f"{name_vi} ({meaning_vi}): {time_vi}",
    )


def _solve_solar_term_jd(target_deg: float, jd_approx: float) -> float:
    """Find exact JD (UT) where apparent solar longitude equals target_deg (Newton-Raphson)."""
    x = jd_approx
    for _ in range(12):
        f = (apparent_solar_longitude_deg(x) - target_deg + 180.0) % 360.0 - 180.0
        if abs(f) < 1e-9:
            return x
        f_hi = (apparent_solar_longitude_deg(x + 1e-4) - target_deg + 180.0) % 360.0 - 180.0
        f_lo = (apparent_solar_longitude_deg(x - 1e-4) - target_deg + 180.0) % 360.0 - 180.0
        deriv = (f_hi - f_lo) / 2e-4
        if abs(deriv) < 1e-6:
            deriv = 0.985647
        step = f / deriv
        x -= step
        if abs(step) < 1e-8:
            break
    return x


@lru_cache(maxsize=512)
def _solar_term_info_cached(year: int, term_k: int) -> SolarTermInfo:
    """Return the exact SolarTermInfo (UTC+7) for term_k (0..23) in Gregorian year."""
    k = term_k % 24
    target_deg = k * 15.0
    # Approximate calendar position using mean solar motion from J2000 vernal equinox.
    jd_jan1 = jd_from_date(1, 1, year) - 0.5
    lon_jan1 = apparent_solar_longitude_deg(jd_jan1)
    delta_deg = (target_deg - lon_jan1) % 360.0
    jd_approx = jd_jan1 + delta_deg / 0.985647
    jd_exact = _solve_solar_term_jd(target_deg, jd_approx)
    dt_utc7 = _jd_ut_to_dt_utc7(jd_exact)
    return _format_solar_term_info(k, dt_utc7)


@lru_cache(maxsize=64)
def _solar_terms_in_month_cached(year: int, month: int) -> tuple[SolarTermInfo, ...]:
    """Return all solar terms (normally 2) occurring in Gregorian (year, month) in UTC+7."""
    # Map solar month (1..12) to the two solar terms falling in that month.
    # Jan: 19 (Tiểu hàn), 20 (Đại hàn); Feb: 21 (Lập xuân), 22 (Vũ thủy); Mar: 23 (Kinh trập), 0 (Xuân phân); ...
    first_k = (17 + month * 2) % 24
    found: list[SolarTermInfo] = []
    for offset in (0, 1):
        info = _solar_term_info_cached(year, (first_k + offset) % 24)
        if info.dt_utc7.year == year and info.dt_utc7.month == month:
            found.append(info)
    # Fallback guard in case of rare boundary drift
    if len(found) < 2:
        for k in range(24):
            info = _solar_term_info_cached(year, k)
            if info.dt_utc7.year == year and info.dt_utc7.month == month and info not in found:
                found.append(info)
    found.sort(key=lambda item: item.dt_utc7)
    return tuple(found)


def _solar_term_at_noon(yy: int, mm: int, dd: int) -> tuple[SolarTermInfo, int]:
    """Return (active SolarTermInfo, solar_term_month_chi_idx) evaluated at 12:00 UTC+7."""
    # Local noon (12:00 UTC+7) is 05:00 UTC = JDN - 0.5 + 5/24.
    jdn = jd_from_date(dd, mm, yy)
    jd_noon_ut = jdn - 0.5 + (12.0 - VIETNAM_TZ_OFFSET) / 24.0
    lon_noon = apparent_solar_longitude_deg(jd_noon_ut)
    term_k = int(math.floor(lon_noon / 15.0)) % 24
    # Solar-term month branch: Lập xuân (315°, k=21) -> Dần (2), Kinh trập (345°, k=23) -> Mão (3), ...
    # Tiểu hàn (285°, k=19) -> Sửu (1).
    term_month_chi_idx = (int(math.floor((lon_noon - 315.0) / 30.0)) + 2) % 12
    # Resolve exact timestamp of this active solar term (may have started in previous calendar year).
    dt_noon_utc7 = _jd_ut_to_dt_utc7(jd_noon_ut)
    info = _solar_term_info_cached(yy, term_k)
    if info.dt_utc7 > dt_noon_utc7:
        info = _solar_term_info_cached(yy - 1, term_k)
    return info, term_month_chi_idx


def _get_new_moon_day(k: int, time_zone: float = VIETNAM_TZ_OFFSET) -> int:
    """Return the JDN of the k-th new moon since 1900-01-01 in the given UTC offset."""
    t = k / 1236.85
    t2 = t * t
    t3 = t2 * t
    dr = math.pi / 180.0
    jd1 = 2415020.75933 + 29.53058868 * k + 0.0001178 * t2 - 0.000000155 * t3
    jd1 += 0.00033 * math.sin((166.56 + 132.87 * t - 0.009173 * t2) * dr)
    m = 359.2242 + 29.10535608 * k - 0.0000333 * t2 - 0.00000347 * t3
    mpr = 306.0253 + 385.81691806 * k + 0.0107306 * t2 + 0.00001236 * t3
    f = 21.2964 + 390.67050646 * k - 0.0016528 * t2 - 0.00000239 * t3
    c1 = (0.1734 - 0.000393 * t) * math.sin(m * dr) + 0.0021 * math.sin(2 * dr * m)
    c1 = c1 - 0.4068 * math.sin(mpr * dr) + 0.0161 * math.sin(dr * 2 * mpr)
    c1 = c1 - 0.0004 * math.sin(dr * 3 * mpr)
    c1 = c1 + 0.0104 * math.sin(dr * 2 * f) - 0.0051 * math.sin(dr * (m + mpr))
    c1 = c1 - 0.0074 * math.sin(dr * (m - mpr)) + 0.0004 * math.sin(dr * (2 * f + m))
    c1 = c1 - 0.0004 * math.sin(dr * (2 * f - m)) - 0.0006 * math.sin(dr * (2 * f + mpr))
    c1 = c1 + 0.0010 * math.sin(dr * (2 * f - mpr)) + 0.0005 * math.sin(dr * (2 * mpr + m))
    if t < -11:
        deltat = 0.001 + 0.000839 * t + 0.0002261 * t2 - 0.00000845 * t3 - 0.000000081 * t * t3
    else:
        deltat = -0.000278 + 0.000265 * t + 0.000262 * t2
    jd_new = jd1 + c1 - deltat
    return int(math.floor(jd_new + 0.5 + time_zone / 24.0))


def _get_sun_longitude(jdn: int, time_zone: float = VIETNAM_TZ_OFFSET) -> int:
    """Return the solar longitude sector (0..11, each 30 deg) at local midnight of JDN."""
    t = (jdn - 2451545.5 - time_zone / 24.0) / 36525.0
    t2 = t * t
    dr = math.pi / 180.0
    m = 357.52910 + 35999.05030 * t - 0.0001559 * t2 - 0.00000048 * t * t2
    l0 = 280.46645 + 36000.76983 * t + 0.0003032 * t2
    dl = (1.914600 - 0.004817 * t - 0.000014 * t2) * math.sin(dr * m)
    dl += (0.019993 - 0.000101 * t) * math.sin(dr * 2 * m) + 0.000290 * math.sin(dr * 3 * m)
    lon = (l0 + dl) * dr
    lon -= math.pi * 2 * math.floor(lon / (math.pi * 2))
    return int(math.floor(lon / math.pi * 6))


def _get_lunar_month_11(yy: int, time_zone: float = VIETNAM_TZ_OFFSET) -> int:
    """Return the JDN of the start of the 11th lunar month containing winter solstice."""
    off = jd_from_date(31, 12, yy) - 2415021
    k = int(math.floor(off / 29.530588853))
    nm = _get_new_moon_day(k, time_zone)
    if _get_sun_longitude(nm, time_zone) >= 9:
        nm = _get_new_moon_day(k - 1, time_zone)
    return nm


def _get_leap_month_offset(a11: int, time_zone: float = VIETNAM_TZ_OFFSET) -> int:
    """Return the offset (1..13) of the leap month following lunar month 11 starting at a11."""
    k = int(math.floor((a11 - 2415021.076998695) / 29.530588853 + 0.5))
    i = 1
    arc = _get_sun_longitude(_get_new_moon_day(k + i, time_zone), time_zone)
    while True:
        last = arc
        i += 1
        arc = _get_sun_longitude(_get_new_moon_day(k + i, time_zone), time_zone)
        if not (arc != last and i < 14):
            break
    return i - 1


def _resolve_holiday(
    day: int,
    month: int,
    is_leap: bool,
    month_days: int | None = None,
) -> tuple[str, str]:
    """Return (holiday_vi, holiday_en). In leap months only Mùng 1 / Rằm apply."""
    if not is_leap:
        if month == 12 and month_days is not None and day == month_days:
            return _GIAO_THUA_LABEL
        spec = _HOLIDAYS.get((day, month))
        if spec is not None:
            return spec
    if day == 1:
        return _NEW_MOON_LABEL
    if day == 15:
        return _FULL_MOON_LABEL
    return ("", "")


def _compute_lunar_core(
    yy: int,
    mm: int,
    dd: int,
) -> tuple[int, int, int, bool, int, int]:
    """Compute (lunar_day, lunar_month, lunar_year, is_leap, day_number, month_days)."""
    day_number = jd_from_date(dd, mm, yy)
    k = int(math.floor((day_number - 2415021.076998695) / 29.530588853))
    month_start = _get_new_moon_day(k + 1, VIETNAM_TZ_OFFSET)
    if month_start > day_number:
        month_start = _get_new_moon_day(k, VIETNAM_TZ_OFFSET)
        next_month_start = _get_new_moon_day(k + 1, VIETNAM_TZ_OFFSET)
    else:
        next_month_start = _get_new_moon_day(k + 2, VIETNAM_TZ_OFFSET)

    month_days = next_month_start - month_start

    a11 = _get_lunar_month_11(yy, VIETNAM_TZ_OFFSET)
    b11 = a11
    if a11 >= month_start:
        lunar_year = yy
        a11 = _get_lunar_month_11(yy - 1, VIETNAM_TZ_OFFSET)
    else:
        lunar_year = yy + 1
        b11 = _get_lunar_month_11(yy + 1, VIETNAM_TZ_OFFSET)

    lunar_day = day_number - month_start + 1
    diff = int(math.floor((month_start - a11) / 29))
    is_leap = False
    lunar_month = diff + 11
    if b11 - a11 > 365:
        leap_month_diff = _get_leap_month_offset(a11, VIETNAM_TZ_OFFSET)
        if diff >= leap_month_diff:
            lunar_month = diff + 10
            if diff == leap_month_diff:
                is_leap = True

    if lunar_month > 12:
        lunar_month -= 12
    if lunar_month >= 11 and diff < 4:
        lunar_year -= 1

    return lunar_day, lunar_month, lunar_year, is_leap, day_number, month_days


def _convert_ymd(yy: int, mm: int, dd: int) -> LunarDate:
    if yy < MIN_SUPPORTED_YEAR or yy > MAX_SUPPORTED_YEAR:
        return _UNSUPPORTED

    lunar_day, lunar_month, lunar_year, is_leap, day_number, month_days = _compute_lunar_core(
        yy, mm, dd
    )
    can_chi_year = f"{_CAN[(lunar_year + 6) % 10]} {_CHI[(lunar_year + 8) % 12]}"
    can_chi_month = f"{_CAN[(lunar_year * 12 + lunar_month + 3) % 10]} {_CHI[(lunar_month + 1) % 12]}"
    can_chi_day = f"{_CAN[(day_number + 9) % 10]} {_CHI[(day_number + 1) % 12]}"
    holiday_vi, holiday_en = _resolve_holiday(lunar_day, lunar_month, is_leap, month_days)

    return LunarDate(
        day=lunar_day,
        month=lunar_month,
        year=lunar_year,
        is_leap=is_leap,
        can_chi_year=can_chi_year,
        can_chi_month=can_chi_month,
        can_chi_day=can_chi_day,
        holiday_vi=holiday_vi,
        holiday_en=holiday_en,
        supported=True,
    )


def _compute_almanac_ymd(yy: int, mm: int, dd: int) -> LunarAlmanac:
    if yy < MIN_SUPPORTED_YEAR or yy > MAX_SUPPORTED_YEAR:
        return _UNSUPPORTED_ALMANAC

    lunar_day, lunar_month, lunar_year, is_leap, day_number, month_days = _compute_lunar_core(
        yy, mm, dd
    )

    month_name_vi = _MONTH_NAMES_VI[lunar_month]
    if is_leap:
        month_name_vi = f"{month_name_vi} nhuận"
    month_size_code = "Đ" if month_days >= 30 else "T"

    day_can_idx = (day_number + 9) % 10
    day_chi_idx = (day_number + 1) % 12

    can_chi_year = f"{_CAN[(lunar_year + 6) % 10]} {_CHI[(lunar_year + 8) % 12]}"
    can_chi_month = f"{_CAN[(lunar_year * 12 + lunar_month + 3) % 10]} {_CHI[(lunar_month + 1) % 12]}"
    can_chi_day = f"{_CAN[day_can_idx]} {_CHI[day_chi_idx]}"
    # Ngũ Thử Độn: start-of-day Tý hour stem from day stem.
    can_chi_hour_ty = f"{_CAN[((day_can_idx % 5) * 2) % 10]} Tý"

    # Giờ Hoàng Đạo (Thanh Long cycle by Day Chi), sorted chronologically Tý..Hợi.
    hour_tl_start = (((day_chi_idx - 2) % 6) * 2) % 12
    good_indices = sorted((hour_tl_start + off) % 12 for off in _HOANG_DAO_OFFSETS)
    auspicious_hour_branches = tuple(_CHI[i] for i in good_indices)
    auspicious_hours = tuple(f"{_CHI[i]} ({_HOUR_RANGES[i]})" for i in good_indices)

    # 12 Thần Sát (Hoàng Đạo / Hắc Đạo) by Lunar Month & Day Chi.
    day_tl_start = ((lunar_month - 1) % 6) * 2
    deity_idx = (day_chi_idx - day_tl_start) % 12
    day_zodiac_deity, day_zodiac_status = _ZODIAC_DEITIES[deity_idx]

    # Sexagenary cycle Nạp Âm & Hành (Giáp Tý = 0 .. Quý Hợi = 59).
    sexagenary_idx = (day_number + 49) % 60
    nap_am_vi, hanh_vi = _NAP_AM_30[sexagenary_idx // 2]

    # Solar Terms (Tiết khí) & 12 Trực strictly from Solar Term month branch at 12:00 UTC+7.
    solar_term_current, term_month_chi_idx = _solar_term_at_noon(yy, mm, dd)
    solar_terms_in_month = _solar_terms_in_month_cached(yy, mm)
    truc_name = _TRUC_NAMES[(day_chi_idx - term_month_chi_idx) % 12]

    # Nhị Thập Bát Tú (28 lunar mansions) anchored to verified JDN % 28 cycle.
    sao_name, sao_type = _SAO_28[(day_number + 11) % 28]

    # Hướng xuất hành (Hỷ Thần / Tài Thần) by Day Can.
    huong_xuat_hanh_hy = _HY_THAN_BY_CAN[day_can_idx]
    huong_xuat_hanh_tai = _TAI_THAN_BY_CAN[day_can_idx]

    # Tuổi xung (Lục xung + Thiên khắc Địa xung stems of opposing branch).
    opp_chi = _CHI[(day_chi_idx + 6) % 12]
    tuoi_xung_vi = f"{_CAN[(day_can_idx + 4) % 10]} {opp_chi}, {_CAN[(day_can_idx + 6) % 10]} {opp_chi}"

    holiday_vi, holiday_en = _resolve_holiday(lunar_day, lunar_month, is_leap, month_days)

    return LunarAlmanac(
        day=lunar_day,
        month=lunar_month,
        year=lunar_year,
        is_leap=is_leap,
        month_name_vi=month_name_vi,
        month_days=month_days,
        month_size_code=month_size_code,
        can_chi_year=can_chi_year,
        can_chi_month=can_chi_month,
        can_chi_day=can_chi_day,
        can_chi_hour_ty=can_chi_hour_ty,
        auspicious_hours=auspicious_hours,
        auspicious_hour_branches=auspicious_hour_branches,
        day_zodiac_status=day_zodiac_status,
        day_zodiac_deity=day_zodiac_deity,
        nap_am_vi=nap_am_vi,
        hanh_vi=hanh_vi,
        truc_name=truc_name,
        sao_name=sao_name,
        sao_type=sao_type,
        huong_xuat_hanh_hy=huong_xuat_hanh_hy,
        huong_xuat_hanh_tai=huong_xuat_hanh_tai,
        tuoi_xung_vi=tuoi_xung_vi,
        solar_term_current=solar_term_current,
        solar_terms_in_month=solar_terms_in_month,
        holiday_vi=holiday_vi,
        holiday_en=holiday_en,
        supported=True,
    )


@lru_cache(maxsize=512)
def _solar_to_lunar_cached(yy: int, mm: int, dd: int) -> LunarDate:
    return _convert_ymd(yy, mm, dd)


@lru_cache(maxsize=512)
def _get_lunar_almanac_cached(yy: int, mm: int, dd: int) -> LunarAlmanac:
    return _compute_almanac_ymd(yy, mm, dd)


def solar_to_lunar_uncached(d: date) -> LunarDate:
    """Convert a solar date to Vietnamese lunar date (UTC+7) without caching."""
    return _convert_ymd(d.year, d.month, d.day)


def solar_to_lunar(d: date) -> LunarDate:
    """Convert a solar date to Vietnamese lunar date (UTC+7) with bounded LRU cache."""
    return _solar_to_lunar_cached(d.year, d.month, d.day)


def get_lunar_almanac(d: date) -> LunarAlmanac:
    """Return full Vietnamese perpetual calendar almanac (Lịch Vạn Niên) for solar date d."""
    return _get_lunar_almanac_cached(d.year, d.month, d.day)


solar_to_lunar.cache_info = _solar_to_lunar_cached.cache_info  # type: ignore[attr-defined]
solar_to_lunar.cache_clear = _solar_to_lunar_cached.cache_clear  # type: ignore[attr-defined]
get_lunar_almanac.cache_info = _get_lunar_almanac_cached.cache_info  # type: ignore[attr-defined]
get_lunar_almanac.cache_clear = _get_lunar_almanac_cached.cache_clear  # type: ignore[attr-defined]
