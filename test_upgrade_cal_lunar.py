"""Comprehensive tests for Stage 1 lunar_vi.py and calendar_client.py upgrades.

Uses synthetic/public fixtures only — zero personal data, zero network calls.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import os
import statistics
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from calendar_client import (  # noqa: E402
    DEFAULT_CALENDAR_COLORS,
    LOCAL_CALENDAR_ID,
    CalendarClient,
    CalendarEvent,
    CalendarSource,
    event_occurrence_key,
    find_due_local_reminders,
    find_due_reminders,
    local_events_to_ics,
    normalize_calendar_configs,
    normalize_color_hex,
    parse_ics_for_date,
)
from lunar_vi import (  # noqa: E402
    LunarAlmanac,
    LunarDate,
    MAX_SUPPORTED_YEAR,
    MIN_SUPPORTED_YEAR,
    SolarTermInfo,
    _NAP_AM_30,
    _SAO_28,
    _SOLAR_TERMS,
    _ZODIAC_DEITIES,
    _resolve_holiday,
    get_lunar_almanac,
    solar_to_lunar,
    solar_to_lunar_uncached,
)


# Independent reference table of Vietnamese Tết Nguyên Đán (UTC+7, Hồ Ngọc Đức /
# published Vietnamese almanacs). Includes Vietnam-vs-China UTC+7 divergence years
# (1985: VN Jan 21 vs CN Feb 20; 2007: VN Feb 17 vs CN Feb 18; 2030: VN Feb 2 vs CN Feb 3).
TET_REFERENCE_VI: list[tuple[date, int, str]] = [
    (date(1800, 1, 25), 1800, "Canh Thân"),
    (date(1900, 1, 31), 1900, "Canh Tý"),
    (date(1984, 2, 2), 1984, "Giáp Tý"),
    (date(1985, 1, 21), 1985, "Ất Sửu"),
    (date(2000, 2, 5), 2000, "Canh Thìn"),
    (date(2007, 2, 17), 2007, "Đinh Hợi"),
    (date(2020, 1, 25), 2020, "Canh Tý"),
    (date(2023, 1, 22), 2023, "Quý Mão"),
    (date(2024, 2, 10), 2024, "Giáp Thìn"),
    (date(2025, 1, 29), 2025, "Ất Tỵ"),
    (date(2026, 2, 17), 2026, "Bính Ngọ"),
    (date(2027, 2, 6), 2027, "Đinh Mùi"),
    (date(2028, 1, 26), 2028, "Mậu Thân"),
    (date(2029, 2, 13), 2029, "Kỷ Dậu"),
    (date(2030, 2, 2), 2030, "Canh Tuất"),
    (date(2031, 1, 23), 2031, "Tân Hợi"),
    (date(2033, 1, 31), 2033, "Quý Sửu"),
    (date(2100, 2, 9), 2100, "Canh Thân"),
]

# Expected leap months (lunar_year -> list of (month, first_solar_date)).
# Note: 1984 has NO leap month under Vietnam UTC+7 rules (unlike China UTC+8).
LEAP_MONTH_REFERENCE_VI: dict[int, list[tuple[int, date]]] = {
    1800: [(4, date(1800, 5, 23))],
    1900: [(8, date(1900, 9, 24))],
    1984: [],
    2020: [(4, date(2020, 5, 23))],
    2023: [(2, date(2023, 3, 22))],
    2025: [(6, date(2025, 7, 25))],
    2028: [(5, date(2028, 6, 23))],
    2033: [(11, date(2033, 12, 22))],
    2100: [],
}


class TestLunarVi(unittest.TestCase):
    def setUp(self) -> None:
        solar_to_lunar.cache_clear()

    def test_tet_reference_table(self) -> None:
        for solar_d, expected_year, expected_can_chi in TET_REFERENCE_VI:
            with self.subTest(solar_date=solar_d.isoformat()):
                ld = solar_to_lunar(solar_d)
                self.assertTrue(ld.supported)
                self.assertEqual((ld.day, ld.month, ld.year), (1, 1, expected_year))
                self.assertFalse(ld.is_leap)
                self.assertEqual(ld.can_chi_year, expected_can_chi)
                self.assertEqual(ld.holiday_vi, "Tết Nguyên Đán")
                self.assertEqual(ld.holiday_en, "Lunar New Year (Tết)")
                # Day before Tết must be 29 or 30 of month 12 of previous lunar year
                eve = solar_to_lunar(solar_d - timedelta(days=1))
                self.assertEqual((eve.month, eve.year), (12, expected_year - 1))
                self.assertIn(eve.day, (29, 30))

    def test_leap_months_reference(self) -> None:
        for lunar_year, expected_leaps in LEAP_MONTH_REFERENCE_VI.items():
            with self.subTest(lunar_year=lunar_year):
                found: list[tuple[int, date]] = []
                cur = date(lunar_year, 1, 1)
                end = date(lunar_year + 1, 2, 28)
                while cur <= end:
                    ld = solar_to_lunar(cur)
                    if ld.is_leap and ld.year == lunar_year and ld.day == 1:
                        found.append((ld.month, cur))
                    cur += timedelta(days=1)
                self.assertEqual(found, expected_leaps)

    def test_leap_month_lengths_and_holiday_suppression(self) -> None:
        # 2020 leap 4 (May 23..Jun 20 = 29 days), 2023 leap 2 (Mar 22..Apr 19 = 29 days),
        # 2025 leap 6 (Jul 25..Aug 22 = 29 days)
        cases = [
            (date(2020, 5, 23), 4, 29),
            (date(2023, 3, 22), 2, 29),
            (date(2025, 7, 25), 6, 29),
            (date(2028, 6, 23), 5, 29),
        ]
        for start_d, leap_month, expected_days in cases:
            seen_days = 0
            cur = start_d
            while True:
                ld = solar_to_lunar(cur)
                if not (ld.is_leap and ld.month == leap_month):
                    break
                seen_days += 1
                self.assertEqual(ld.day, seen_days)
                if ld.day == 1:
                    self.assertEqual(ld.holiday_vi, "Mùng 1")
                    self.assertEqual(ld.holiday_en, "New Moon (1st Lunar Day)")
                elif ld.day == 15:
                    self.assertEqual(ld.holiday_vi, "Rằm")
                    self.assertEqual(ld.holiday_en, "Full Moon (15th Lunar Day)")
                else:
                    self.assertEqual(ld.holiday_vi, "")
                    self.assertEqual(ld.holiday_en, "")
                cur += timedelta(days=1)
            self.assertEqual(seen_days, expected_days)

        # Direct rule check: NO specific holiday may repeat in any leap month
        for day, month in [(1, 1), (15, 1), (10, 3), (15, 4), (5, 5), (15, 7), (15, 8), (23, 12)]:
            h_vi, h_en = _resolve_holiday(day, month, is_leap=True)
            if day == 1:
                self.assertEqual((h_vi, h_en), ("Mùng 1", "New Moon (1st Lunar Day)"))
            elif day == 15:
                self.assertEqual((h_vi, h_en), ("Rằm", "Full Moon (15th Lunar Day)"))
            else:
                self.assertEqual((h_vi, h_en), ("", ""))

    def test_29_and_30_day_months_continuity(self) -> None:
        # Walk continuously through 2023..2026 verifying every lunar month is 29 or 30 days
        # and both lengths appear.
        month_lengths: dict[tuple[int, int, bool], int] = {}
        cur = date(2023, 1, 22)  # 1/1/2023 lunar
        end = date(2026, 2, 16)  # eve of 1/1/2026 lunar
        prev_ld: LunarDate | None = None
        while cur <= end:
            ld = solar_to_lunar(cur)
            self.assertTrue(ld.supported)
            key = (ld.year, ld.month, ld.is_leap)
            month_lengths[key] = max(month_lengths.get(key, 0), ld.day)
            if prev_ld is not None:
                if (ld.year, ld.month, ld.is_leap) == (prev_ld.year, prev_ld.month, prev_ld.is_leap):
                    self.assertEqual(ld.day, prev_ld.day + 1)
                else:
                    self.assertEqual(ld.day, 1)
                    self.assertIn(prev_ld.day, (29, 30))
            prev_ld = ld
            cur += timedelta(days=1)

        lengths = set(month_lengths.values())
        self.assertEqual(lengths, {29, 30})
        self.assertIn((2023, 2, True), month_lengths)
        self.assertIn((2025, 6, True), month_lengths)

    def test_specific_holidays_and_overrides(self) -> None:
        # Find each holiday inside lunar year 2024 (Giáp Thìn) and check exact labels
        expected_by_lunar = {
            (1, 1): ("Tết Nguyên Đán", "Lunar New Year (Tết)"),
            (15, 1): ("Rằm tháng Giêng", "First Full Moon Festival"),
            (1, 2): ("Mùng 1", "New Moon (1st Lunar Day)"),
            (15, 2): ("Rằm", "Full Moon (15th Lunar Day)"),
            (10, 3): ("Giỗ Tổ Hùng Vương", "Hung Kings' Commemoration Day"),
            (15, 4): ("Phật Đản", "Vesak (Buddha's Birthday)"),
            (5, 5): ("Đoan Ngọ", "Duanwu Festival"),
            (15, 7): ("Vu Lan", "Vu Lan Festival"),
            (15, 8): ("Trung Thu", "Mid-Autumn Festival"),
            (23, 12): ("Ông Công Ông Táo", "Kitchen Gods' Day"),
        }
        found: dict[tuple[int, int], tuple[str, str]] = {}
        cur = date(2024, 2, 10)
        end = date(2025, 1, 28)
        while cur <= end:
            ld = solar_to_lunar(cur)
            if (ld.day, ld.month) in expected_by_lunar and not ld.is_leap:
                found[(ld.day, ld.month)] = (ld.holiday_vi, ld.holiday_en)
            cur += timedelta(days=1)
        self.assertEqual(found, expected_by_lunar)

    def test_can_chi_accuracy(self) -> None:
        cases = [
            (date(1984, 2, 2), "Giáp Tý", "Bính Dần", "Bính Dần"),
            (date(2024, 2, 10), "Giáp Thìn", "Bính Dần", "Giáp Thìn"),
            (date(2025, 1, 29), "Ất Tỵ", "Mậu Dần", "Mậu Tuất"),
            (date(2026, 2, 17), "Bính Ngọ", "Canh Dần", "Nhâm Tuất"),
        ]
        for d, cy, cm, cd in cases:
            with self.subTest(date=d.isoformat()):
                ld = solar_to_lunar(d)
                self.assertEqual(ld.can_chi_year, cy)
                self.assertEqual(ld.can_chi_month, cm)
                self.assertEqual(ld.can_chi_day, cd)

    def test_boundaries_and_out_of_range(self) -> None:
        self.assertEqual(MIN_SUPPORTED_YEAR, 1800)
        self.assertEqual(MAX_SUPPORTED_YEAR, 2199)

        # Out-of-range dates never raise and return supported=False
        for bad_d in (date(1799, 12, 31), date(1700, 1, 1), date(2200, 1, 1), date(2500, 6, 15)):
            ld = solar_to_lunar(bad_d)
            self.assertFalse(ld.supported)
            self.assertEqual((ld.day, ld.month, ld.year), (0, 0, 0))
            self.assertEqual(ld.holiday_vi, "")
            self.assertEqual(solar_to_lunar_uncached(bad_d).supported, False)

        # In-range year boundaries (solar year 1800 Jan 1 falls in lunar year 1799)
        d_start = solar_to_lunar(date(1800, 1, 1))
        self.assertTrue(d_start.supported)
        self.assertEqual(d_start.year, 1799)
        self.assertEqual(d_start.month, 12)

        d_end = solar_to_lunar(date(2199, 12, 31))
        self.assertTrue(d_end.supported)
        self.assertEqual(d_end.year, 2199)

        # Solar Dec 31 -> Jan 1 continuity
        dec31 = solar_to_lunar(date(2025, 12, 31))
        jan01 = solar_to_lunar(date(2026, 1, 1))
        self.assertEqual(dec31.month, jan01.month)
        self.assertEqual(jan01.day, dec31.day + 1)

        # datetime input behaves identically to date input
        dt = datetime(2025, 1, 29, 23, 59, 59, tzinfo=timezone(timedelta(hours=-5)))
        self.assertEqual(solar_to_lunar(dt), solar_to_lunar(date(2025, 1, 29)))

    def test_cached_and_uncached_speed_benchmark(self) -> None:
        # 400 diverse dates spanning 1800-2199
        sample_dates = [
            date(1800 + i, ((i * 7) % 12) + 1, ((i * 11) % 28) + 1)
            for i in range(400)
        ]

        # Honest uncached benchmark
        uncached_ms: list[float] = []
        for d in sample_dates:
            t0 = time.perf_counter()
            res = solar_to_lunar_uncached(d)
            uncached_ms.append((time.perf_counter() - t0) * 1000.0)
            self.assertTrue(res.supported)

        # Cached benchmark (warm once, then measure hits)
        solar_to_lunar.cache_clear()
        for d in sample_dates:
            solar_to_lunar(d)
        cached_ms: list[float] = []
        for d in sample_dates:
            t0 = time.perf_counter()
            res = solar_to_lunar(d)
            cached_ms.append((time.perf_counter() - t0) * 1000.0)
            self.assertTrue(res.supported)

        uncached_med = statistics.median(uncached_ms)
        uncached_p95 = sorted(uncached_ms)[int(0.95 * (len(uncached_ms) - 1))]
        cached_med = statistics.median(cached_ms)
        cached_p95 = sorted(cached_ms)[int(0.95 * (len(cached_ms) - 1))]
        print(
            f"\n[BENCH lunar_vi] n={len(sample_dates)} | "
            f"uncached median={uncached_med:.4f} ms p95={uncached_p95:.4f} ms | "
            f"cached median={cached_med:.4f} ms p95={cached_p95:.4f} ms"
        )
        self.assertLess(uncached_med, 0.1)
        self.assertLess(cached_med, 0.1)


class TestLunarAlmanac(unittest.TestCase):
    def setUp(self) -> None:
        solar_to_lunar.cache_clear()
        get_lunar_almanac.cache_clear()

    def test_sample_image_2025_02_21(self) -> None:
        alm = get_lunar_almanac(date(2025, 2, 21))
        self.assertIsInstance(alm, LunarAlmanac)
        self.assertTrue(alm.supported)
        self.assertEqual((alm.day, alm.month, alm.year, alm.is_leap), (24, 1, 2025, False))
        self.assertEqual(alm.month_name_vi, "Tháng Giêng")
        self.assertEqual(alm.month_days, 30)
        self.assertEqual(alm.month_size_code, "Đ")
        self.assertEqual(alm.can_chi_year, "Ất Tỵ")
        self.assertEqual(alm.can_chi_month, "Mậu Dần")
        self.assertEqual(alm.can_chi_day, "Tân Dậu")
        self.assertEqual(alm.can_chi_hour_ty, "Mậu Tý")
        self.assertEqual(
            alm.auspicious_hour_branches,
            ("Tý", "Dần", "Mão", "Ngọ", "Mùi", "Dậu"),
        )
        self.assertEqual(
            alm.auspicious_hours,
            (
                "Tý (23–01)",
                "Dần (03–05)",
                "Mão (05–07)",
                "Ngọ (11–13)",
                "Mùi (13–15)",
                "Dậu (17–19)",
            ),
        )
        self.assertEqual(alm.day_zodiac_status, "Hắc Đạo")
        self.assertEqual(alm.day_zodiac_deity, "Huyền Vũ")
        self.assertEqual(alm.nap_am_vi, "Thạch Lựu Mộc")
        self.assertEqual(alm.hanh_vi, "Mộc")
        self.assertEqual(alm.truc_name, "Nguy")
        self.assertEqual((alm.sao_name, alm.sao_type), ("Lâu", "Tốt"))
        self.assertEqual(alm.huong_xuat_hanh_hy, "Tây Nam")
        self.assertEqual(alm.huong_xuat_hanh_tai, "Tây Nam")
        self.assertIn("Mão", alm.tuoi_xung_vi)

        # Solar terms in Feb 2025 (UTC+7) within ±1 minute of reference
        self.assertEqual(len(alm.solar_terms_in_month), 2)
        lx, vt = alm.solar_terms_in_month
        self.assertIsInstance(lx, SolarTermInfo)
        self.assertEqual((lx.name_vi, lx.meaning_vi), ("Lập xuân", "Đầu xuân"))
        self.assertEqual((vt.name_vi, vt.meaning_vi), ("Vũ thủy", "Ẩm ướt"))
        tz_vn = timezone(timedelta(hours=7))
        self.assertLessEqual(
            abs((lx.dt_utc7 - datetime(2025, 2, 3, 21, 11, tzinfo=tz_vn)).total_seconds()),
            60.0,
        )
        self.assertLessEqual(
            abs((vt.dt_utc7 - datetime(2025, 2, 18, 17, 7, tzinfo=tz_vn)).total_seconds()),
            60.0,
        )
        self.assertIsNotNone(alm.solar_term_current)
        self.assertEqual(alm.solar_term_current.name_vi, "Vũ thủy")

    def test_reference_dates_2024_2026_and_truc_boundaries(self) -> None:
        # (date, can_chi_day, hour_ty, deity, status, nap_am, hanh, truc, sao, sao_type, hy, tai)
        cases = [
            (
                date(2024, 2, 10),
                "Giáp Thìn",
                "Giáp Tý",
                "Kim Quỹ",
                "Hoàng Đạo",
                "Phúc Đăng Hỏa",
                "Hỏa",
                "Mãn",
                "Đê",
                "Xấu",
                "Đông Bắc",
                "Đông Nam",
            ),
            (
                date(2025, 1, 29),
                "Mậu Tuất",
                "Nhâm Tý",
                "Tư Mệnh",
                "Hoàng Đạo",
                "Bình Địa Mộc",
                "Mộc",
                "Thu",
                "Sâm",
                "Tốt",
                "Đông Nam",
                "Chính Bắc",
            ),
            # Mid-day solar term transition: Lập xuân 2025 at 21:10 on Feb 3 -> both Feb 3 & 4 are Trực Mãn
            (
                date(2025, 2, 3),
                "Quý Mão",
                "Nhâm Tý",
                "Chu Tước",
                "Hắc Đạo",
                "Kim Bạc Kim",
                "Kim",
                "Mãn",
                "Trương",
                "Tốt",
                "Đông Nam",
                "Chính Bắc",
            ),
            (
                date(2025, 2, 4),
                "Giáp Thìn",
                "Giáp Tý",
                "Kim Quỹ",
                "Hoàng Đạo",
                "Phúc Đăng Hỏa",
                "Hỏa",
                "Mãn",
                "Dực",
                "Xấu",
                "Đông Bắc",
                "Đông Nam",
            ),
            # Early-morning solar term transition: Lập xuân 2026 at 03:02 on Feb 4 -> both Feb 3 & 4 are Trực Nguy
            (
                date(2026, 2, 3),
                "Mậu Thân",
                "Nhâm Tý",
                "Tư Mệnh",
                "Hoàng Đạo",
                "Đại Trạch Thổ",
                "Thổ",
                "Nguy",
                "Dực",
                "Xấu",
                "Đông Nam",
                "Chính Bắc",
            ),
            (
                date(2026, 2, 4),
                "Kỷ Dậu",
                "Giáp Tý",
                "Câu Trận",
                "Hắc Đạo",
                "Đại Trạch Thổ",
                "Thổ",
                "Nguy",
                "Chẩn",
                "Tốt",
                "Đông Bắc",
                "Chính Nam",
            ),
            (
                date(2026, 2, 17),
                "Nhâm Tuất",
                "Canh Tý",
                "Tư Mệnh",
                "Hoàng Đạo",
                "Đại Hải Thủy",
                "Thủy",
                "Thành",
                "Thất",
                "Tốt",
                "Chính Nam",
                "Tây Bắc",
            ),
        ]
        for (
            d,
            cc_day,
            cc_ty,
            deity,
            status,
            nap_am,
            hanh,
            truc,
            sao,
            sao_type,
            hy,
            tai,
        ) in cases:
            with self.subTest(date=d.isoformat()):
                alm = get_lunar_almanac(d)
                self.assertEqual(alm.can_chi_day, cc_day)
                self.assertEqual(alm.can_chi_hour_ty, cc_ty)
                self.assertEqual(alm.day_zodiac_deity, deity)
                self.assertEqual(alm.day_zodiac_status, status)
                self.assertEqual(alm.nap_am_vi, nap_am)
                self.assertEqual(alm.hanh_vi, hanh)
                self.assertEqual(alm.truc_name, truc)
                self.assertEqual((alm.sao_name, alm.sao_type), (sao, sao_type))
                self.assertEqual(alm.huong_xuat_hanh_hy, hy)
                self.assertEqual(alm.huong_xuat_hanh_tai, tai)

    def test_solar_terms_accuracy_2024_2026_and_2020_2030_structure(self) -> None:
        tz_vn = timezone(timedelta(hours=7))
        refs = [
            (2024, 2, "Lập xuân", datetime(2024, 2, 4, 15, 27, tzinfo=tz_vn)),
            (2024, 2, "Vũ thủy", datetime(2024, 2, 19, 11, 13, tzinfo=tz_vn)),
            (2025, 2, "Lập xuân", datetime(2025, 2, 3, 21, 10, tzinfo=tz_vn)),
            (2025, 2, "Vũ thủy", datetime(2025, 2, 18, 17, 6, tzinfo=tz_vn)),
            (2025, 3, "Xuân phân", datetime(2025, 3, 20, 16, 1, 25, tzinfo=tz_vn)),
            (2025, 6, "Hạ chí", datetime(2025, 6, 21, 9, 42, 11, tzinfo=tz_vn)),
            (2025, 9, "Thu phân", datetime(2025, 9, 23, 1, 19, 16, tzinfo=tz_vn)),
            (2025, 12, "Đông chí", datetime(2025, 12, 21, 22, 3, 1, tzinfo=tz_vn)),
            (2026, 2, "Lập xuân", datetime(2026, 2, 4, 3, 2, tzinfo=tz_vn)),
            (2026, 2, "Vũ thủy", datetime(2026, 2, 18, 22, 52, tzinfo=tz_vn)),
        ]
        for yy, mm, name_vi, expected_dt in refs:
            with self.subTest(term=f"{yy}-{mm:02d} {name_vi}"):
                alm = get_lunar_almanac(date(yy, mm, 15))
                matches = [t for t in alm.solar_terms_in_month if t.name_vi == name_vi]
                self.assertEqual(len(matches), 1)
                self.assertLessEqual(abs((matches[0].dt_utc7 - expected_dt).total_seconds()), 60.0)

        # Every month in 2020..2030 must have exactly 2 chronologically sorted solar terms
        for yy in range(2020, 2031):
            for mm in range(1, 13):
                terms = get_lunar_almanac(date(yy, mm, 15)).solar_terms_in_month
                self.assertEqual(len(terms), 2, msg=f"{yy}-{mm:02d}")
                self.assertLess(terms[0].dt_utc7, terms[1].dt_utc7)
                self.assertEqual((terms[0].dt_utc7.year, terms[0].dt_utc7.month), (yy, mm))
                self.assertEqual((terms[1].dt_utc7.year, terms[1].dt_utc7.month), (yy, mm))

    def test_tables_giao_thua_han_thuc_and_leap_month_names(self) -> None:
        self.assertEqual(len(_NAP_AM_30), 30)
        self.assertEqual(len(_SAO_28), 28)
        self.assertEqual(len(_ZODIAC_DEITIES), 12)
        self.assertEqual(len(_SOLAR_TERMS), 24)

        # Dynamic Giao thừa: 30-day (Đ) and 29-day (T) Month 12
        gt_30 = get_lunar_almanac(date(2024, 2, 9))
        self.assertEqual((gt_30.day, gt_30.month, gt_30.month_days, gt_30.month_size_code), (30, 12, 30, "Đ"))
        self.assertEqual(gt_30.holiday_vi, "Giao thừa")
        self.assertEqual(solar_to_lunar(date(2024, 2, 9)).holiday_vi, "Giao thừa")

        gt_29 = get_lunar_almanac(date(2025, 1, 28))
        self.assertEqual((gt_29.day, gt_29.month, gt_29.month_days, gt_29.month_size_code), (29, 12, 29, "T"))
        self.assertEqual(gt_29.holiday_vi, "Giao thừa")
        self.assertEqual(solar_to_lunar(date(2025, 1, 28)).holiday_vi, "Giao thừa")

        # Day before a 30-day Giao thừa must NOT be Giao thừa
        self.assertEqual(get_lunar_almanac(date(2024, 2, 8)).holiday_vi, "")

        # Hàn Thực (3/3) present in non-leap month, suppressed in leap month
        found_ht = False
        cur = date(2025, 1, 29)
        while cur <= date(2025, 5, 1):
            alm = get_lunar_almanac(cur)
            if (alm.day, alm.month) == (3, 3) and not alm.is_leap:
                self.assertEqual(alm.holiday_vi, "Hàn Thực")
                found_ht = True
                break
            cur += timedelta(days=1)
        self.assertTrue(found_ht)
        self.assertEqual(_resolve_holiday(3, 3, is_leap=True, month_days=29), ("", ""))
        self.assertEqual(_resolve_holiday(30, 12, is_leap=True, month_days=30), ("", ""))

        # Leap month name & Canh Ngọ Nạp Âm spot check
        leap_alm = get_lunar_almanac(date(2025, 7, 25))
        self.assertTrue(leap_alm.is_leap)
        self.assertEqual(leap_alm.month_name_vi, "Tháng Sáu nhuận")
        self.assertEqual((leap_alm.month_days, leap_alm.month_size_code), (29, "T"))

        # Find a Canh Ngọ day in 2025 and verify Lộ Bàng Thổ / Thổ
        found_cn = False
        cur = date(2025, 1, 1)
        while cur <= date(2025, 4, 1):
            alm = get_lunar_almanac(cur)
            if alm.can_chi_day == "Canh Ngọ":
                self.assertEqual((alm.nap_am_vi, alm.hanh_vi), ("Lộ Bàng Thổ", "Thổ"))
                found_cn = True
                break
            cur += timedelta(days=1)
        self.assertTrue(found_cn)

    def test_almanac_boundaries_cache_and_parity(self) -> None:
        self.assertEqual(solar_to_lunar.cache_info().maxsize, 512)
        self.assertEqual(get_lunar_almanac.cache_info().maxsize, 512)

        for bad_d in (date(1799, 12, 31), date(2200, 1, 1)):
            alm = get_lunar_almanac(bad_d)
            self.assertFalse(alm.supported)
            self.assertIsNone(alm.solar_term_current)
            self.assertEqual(alm.solar_terms_in_month, ())

        # Pre-1970 (1800-01-01) and far-future (2199-12-31) work cleanly on Windows
        a_start = get_lunar_almanac(date(1800, 1, 1))
        a_end = get_lunar_almanac(date(2199, 12, 31))
        self.assertTrue(a_start.supported)
        self.assertTrue(a_end.supported)
        self.assertIsNotNone(a_start.solar_term_current)
        self.assertEqual(len(a_start.solar_terms_in_month), 2)
        self.assertEqual(len(a_end.solar_terms_in_month), 2)

        # Parity with solar_to_lunar across 2025
        cur = date(2025, 1, 1)
        while cur <= date(2025, 12, 31):
            ld = solar_to_lunar(cur)
            alm = get_lunar_almanac(cur)
            self.assertEqual(
                (ld.day, ld.month, ld.year, ld.is_leap, ld.can_chi_year, ld.can_chi_month, ld.can_chi_day, ld.holiday_vi, ld.holiday_en),
                (alm.day, alm.month, alm.year, alm.is_leap, alm.can_chi_year, alm.can_chi_month, alm.can_chi_day, alm.holiday_vi, alm.holiday_en),
            )
            cur += timedelta(days=1)

        # datetime input matches date input
        dt = datetime(2025, 2, 21, 23, 59, 59, tzinfo=timezone(timedelta(hours=7)))
        self.assertEqual(get_lunar_almanac(dt), get_lunar_almanac(date(2025, 2, 21)))


class TestCalendarClientUpgrade(unittest.TestCase):
    def test_constants_and_positional_compat(self) -> None:
        self.assertEqual(
            DEFAULT_CALENDAR_COLORS,
            (
                "#2B6CB0",
                "#D97706",
                "#0F766E",
                "#9333EA",
                "#DC2626",
                "#0284C7",
                "#16A34A",
                "#DB2777",
            ),
        )
        self.assertEqual(LOCAL_CALENDAR_ID, "local")

        # Positional CalendarSource
        src = CalendarSource("Work", "https://example.com/a.ics", True)
        self.assertEqual((src.name, src.url, src.enabled, src.id, src.color), ("Work", "https://example.com/a.ics", True, "", ""))

        # Positional CalendarEvent (6 required + legacy defaults)
        now = datetime(2026, 12, 25, 9, 0, tzinfo=timezone(timedelta(hours=7)))
        ev = CalendarEvent("Meeting", now, now + timedelta(hours=1), False, False, True)
        self.assertEqual(ev.source_id, "")
        self.assertEqual(ev.source_color, "")
        self.assertEqual(ev.source_kind, "ics")

    def test_normalize_color_hex(self) -> None:
        self.assertEqual(normalize_color_hex("#2b6cb0", "#000000"), "#2B6CB0")
        self.assertEqual(normalize_color_hex("d97706", "#000000"), "#D97706")
        self.assertEqual(normalize_color_hex("#0fa", "#000000"), "#00FFAA")
        self.assertEqual(normalize_color_hex("not-a-color", "#123456"), "#123456")
        self.assertEqual(normalize_color_hex("", "invalid"), DEFAULT_CALENDAR_COLORS[0])

    def test_normalize_calendar_configs_ids_colors_duplicates_legacy(self) -> None:
        # Legacy ical_urls migration
        leg = normalize_calendar_configs(None, legacy_ical_urls=["https://example.com/1.ics", "https://example.com/2.ics"])
        self.assertEqual(len(leg), 2)
        self.assertEqual(leg[0]["color"], DEFAULT_CALENDAR_COLORS[0])
        self.assertEqual(leg[1]["color"], DEFAULT_CALENDAR_COLORS[1])
        self.assertNotEqual(leg[0]["id"], leg[1]["id"])

        # Duplicate names (different URLs) & exact duplicate URLs never collide
        dups = normalize_calendar_configs(
            [
                {"name": "Work", "url": "https://example.com/a.ics"},
                {"name": "Work", "url": "https://example.com/b.ics"},
                {"name": "Work", "url": "https://example.com/b.ics"},
                {"name": "Disabled", "url": "https://example.com/c.ics", "enabled": False},
                {"id": "local", "name": "Fake Local", "url": "https://example.com/d.ics"},
            ]
        )
        ids = [c["id"] for c in dups]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertNotIn(LOCAL_CALENDAR_ID, ids)
        self.assertFalse(dups[3]["enabled"])

        # Preserves explicit id and color across rename
        renamed = normalize_calendar_configs(
            [{"id": "custom-1", "name": "New Name", "url": "https://example.com/a.ics", "color": "#16a34a"}]
        )
        self.assertEqual(renamed[0]["id"], "custom-1")
        self.assertEqual(renamed[0]["color"], "#16A34A")

        # Avoids colliding default color with explicit local_color
        with_local = normalize_calendar_configs(
            [{"name": "A", "url": "https://example.com/a.ics"}],
            local_color=DEFAULT_CALENDAR_COLORS[0],
        )
        self.assertNotEqual(with_local[0]["color"].upper(), DEFAULT_CALENDAR_COLORS[0].upper())

    def test_fetch_cache_month_switch_and_duplicate_names(self) -> None:
        ics_a = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:evt-a-1
SUMMARY:Standup A
DTSTART;TZID=Asia/Ho_Chi_Minh:20261225T090000
DTEND;TZID=Asia/Ho_Chi_Minh:20261225T093000
RRULE:FREQ=DAILY
END:VEVENT
BEGIN:VEVENT
UID:evt-a-overnight
SUMMARY:Overnight Deploy
DTSTART;TZID=Asia/Ho_Chi_Minh:20261231T230000
DTEND;TZID=Asia/Ho_Chi_Minh:20270101T020000
END:VEVENT
END:VCALENDAR
"""
        ics_b = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:evt-b-1
SUMMARY:Standup B
DTSTART;TZID=Asia/Ho_Chi_Minh:20261225T090000
DTEND;TZID=Asia/Ho_Chi_Minh:20261225T093000
END:VEVENT
END:VCALENDAR
"""
        local_ev = {
            "id": "loc-1",
            "title": "Personal Note",
            "start_date": "2026-12-25",
            "end_date": "2026-12-25",
            "all_day": False,
            "start_time": "09:05",
            "end_time": "09:30",
            "notify_enabled": False,
        }

        with tempfile.TemporaryDirectory() as tmp:
            path_a = os.path.join(tmp, "a.ics")
            path_b = os.path.join(tmp, "b.ics")
            with open(path_a, "w", encoding="utf-8") as f:
                f.write(ics_a)
            with open(path_b, "w", encoding="utf-8") as f:
                f.write(ics_b)

            client = CalendarClient()
            sources = [
                {"id": "work-1", "name": "Work", "url": path_a, "color": "#2B6CB0"},
                {"id": "work-2", "name": "Work", "url": path_b, "color": "#D97706"},
            ]
            s_dec = client.fetch(
                sources,
                tz_name="Asia/Ho_Chi_Minh",
                view_year=2026,
                view_month=12,
                local_events=[local_ev],
                local_label="Nhắc riêng",
                local_color="#9333EA",
            )
            dec25 = s_dec.events_by_date[date(2026, 12, 25)]
            self.assertEqual(len(dec25), 3)
            by_title = {e.title: e for e in dec25}
            self.assertEqual((by_title["Standup A"].source_id, by_title["Standup A"].source_color, by_title["Standup A"].source_kind), ("work-1", "#2B6CB0", "ics"))
            self.assertEqual((by_title["Standup B"].source_id, by_title["Standup B"].source_color, by_title["Standup B"].source_kind), ("work-2", "#D97706", "ics"))
            self.assertEqual((by_title["Personal Note"].source_id, by_title["Personal Note"].source_color, by_title["Personal Note"].source_kind), (LOCAL_CALENDAR_ID, "#9333EA", "local"))

            # Occurrence keys distinguish duplicate calendar names
            self.assertNotEqual(event_occurrence_key(by_title["Standup A"]), event_occurrence_key(by_title["Standup B"]))

            # Overnight event appears on Dec 31 AND Jan 1 after cache month switch with full metadata
            dec31 = s_dec.events_by_date[date(2026, 12, 31)]
            self.assertTrue(any(e.title == "Overnight Deploy" and e.source_id == "work-1" and e.source_color == "#2B6CB0" for e in dec31))

            s_jan = client.render_month_from_cache("Asia/Ho_Chi_Minh", 2027, 1)
            jan01 = s_jan.events_by_date[date(2027, 1, 1)]
            ov_jan = [e for e in jan01 if e.title == "Overnight Deploy"]
            self.assertEqual(len(ov_jan), 1)
            self.assertEqual((ov_jan[0].source_id, ov_jan[0].source_color, ov_jan[0].source_kind), ("work-1", "#2B6CB0", "ics"))
            # Recurring daily event also keeps metadata in Jan 2027
            rec_jan = [e for e in jan01 if e.title == "Standup A"]
            self.assertEqual(len(rec_jan), 1)
            self.assertTrue(rec_jan[0].is_recurring)
            self.assertEqual(rec_jan[0].source_color, "#2B6CB0")

            # Legacy 2-tuple _local_payload still yields source_kind="local"
            client._local_payload = ("Nhắc riêng", local_events_to_ics([local_ev], tz_name="Asia/Ho_Chi_Minh"))
            s_legacy = client.render_month_from_cache("Asia/Ho_Chi_Minh", 2026, 12)
            loc_ev = [e for e in s_legacy.events_by_date[date(2026, 12, 25)] if e.title == "Personal Note"][0]
            self.assertEqual((loc_ev.source_id, loc_ev.source_kind), (LOCAL_CALENDAR_ID, "local"))

    def test_find_due_reminders_skips_local_events(self) -> None:
        tz_vn = timezone(timedelta(hours=7))
        now = datetime(2026, 12, 25, 8, 55, tzinfo=tz_vn)
        ics_ev = CalendarEvent(
            title="ICS Sync",
            start=datetime(2026, 12, 25, 9, 0, tzinfo=tz_vn),
            end=datetime(2026, 12, 25, 9, 30, tzinfo=tz_vn),
            is_all_day=False,
            is_done=False,
            is_ongoing=False,
            calendar_name="Work",
            source_id="work-1",
            source_color="#2B6CB0",
            source_kind="ics",
        )
        local_ev_obj = CalendarEvent(
            title="Local Reminder",
            start=datetime(2026, 12, 25, 9, 2, tzinfo=tz_vn),
            end=datetime(2026, 12, 25, 9, 30, tzinfo=tz_vn),
            is_all_day=False,
            is_done=False,
            is_ongoing=False,
            calendar_name="Nhắc riêng",
            source_id=LOCAL_CALENDAR_ID,
            source_color="#9333EA",
            source_kind="local",
        )
        due = find_due_reminders([ics_ev, local_ev_obj], now=now, minutes_before=15)
        self.assertEqual([item[1].title for item in due], ["ICS Sync"])

        # Round-trip via local_events_to_ics -> legacy parse_ics_for_date([("Personal", ics)])
        local_cfg = {
            "id": "loc-disabled",
            "title": "Silent Local",
            "start_date": "2026-12-25",
            "end_date": "2026-12-25",
            "all_day": False,
            "start_time": "09:05",
            "end_time": "09:30",
            "notify_enabled": False,
        }
        ics_str = local_events_to_ics([local_cfg], tz_name="Asia/Ho_Chi_Minh")
        parsed = parse_ics_for_date([("Personal", ics_str)], now=now, tz_name="Asia/Ho_Chi_Minh")
        self.assertEqual(len(parsed.events_today), 1)
        self.assertEqual(parsed.events_today[0].source_kind, "local")
        self.assertEqual(parsed.events_today[0].source_id, LOCAL_CALENDAR_ID)
        # Global reminder checker MUST skip it even though it starts in 10 minutes
        self.assertEqual(find_due_reminders(parsed.events_today, now=now, minutes_before=15), [])
        # Local reminder checker respects notify_enabled=False
        self.assertEqual(find_due_local_reminders([local_cfg], now=now, tz_name="Asia/Ho_Chi_Minh"), [])

        # Enabled local reminder carries local metadata
        local_enabled = dict(local_cfg, id="loc-on", notify_enabled=True, notify_value=15, notify_unit="minutes")
        due_loc = find_due_local_reminders([local_enabled], now=now, tz_name="Asia/Ho_Chi_Minh", local_color="#0F766E")
        self.assertEqual(len(due_loc), 1)
        self.assertEqual((due_loc[0][1].source_id, due_loc[0][1].source_color, due_loc[0][1].source_kind), (LOCAL_CALENDAR_ID, "#0F766E", "local"))

    def test_legacy_parse_ics_string_and_tuple_compat(self) -> None:
        raw = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:u1
SUMMARY:Legacy Event
DTSTART;TZID=Asia/Ho_Chi_Minh:20261225T100000
DTEND;TZID=Asia/Ho_Chi_Minh:20261225T110000
END:VEVENT
END:VCALENDAR
"""
        now = datetime(2026, 12, 25, 8, 0, tzinfo=timezone(timedelta(hours=7)))
        s1 = parse_ics_for_date([raw], now=now, tz_name="Asia/Ho_Chi_Minh")
        self.assertEqual(s1.events_today[0].calendar_name, "")
        self.assertEqual(s1.events_today[0].source_kind, "ics")

        s2 = parse_ics_for_date([("Personal", raw)], now=now, tz_name="Asia/Ho_Chi_Minh")
        self.assertEqual(s2.events_today[0].calendar_name, "Personal")
        self.assertEqual(s2.events_today[0].source_kind, "ics")


if __name__ == "__main__":
    unittest.main()
