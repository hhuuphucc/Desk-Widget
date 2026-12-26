"""Tests for Google Calendar boilerplate description filtering."""

from __future__ import annotations

from datetime import datetime
import unittest

from calendar_client import clean_event_description, extract_meeting_links, parse_ics_for_date


class CleanEventDescriptionTests(unittest.TestCase):
    def test_empty_and_none(self) -> None:
        self.assertEqual(clean_event_description(""), "")
        self.assertEqual(clean_event_description("   \n\n\u00a0  "), "")
        self.assertEqual(clean_event_description(None), "")  # type: ignore[arg-type]

    def test_vi_screenshot_wrapped_two_lines(self) -> None:
        raw = (
            "Để ẩn các ngày lễ kỷ niệm, hãy chuyển đến phần Cài đặt Lịch Google >\n"
            "Ngày lễ ở Việt Nam"
        )
        self.assertEqual(clean_event_description(raw), "")

    def test_vi_variants_and_crlf_and_literal_backslash_n(self) -> None:
        samples = [
            "Để ẩn các ngày lễ kỷ niệm, hãy chuyển đến phần Cài đặt Lịch Google > Ngày lễ ở Việt Nam",
            "Để ẩn các ngày lễ kỷ niệm, hãy chuyển đến phần Cài đặt Lịch Google >\r\nNgày lễ ở Việt Nam\r\n",
            r"Để ẩn các ngày lễ kỷ niệm, hãy chuyển đến phần Cài đặt Lịch Google >\nNgày lễ ở Việt Nam",
            "Để ẩn ngày lễ, hãy chuyển đến phần Cài đặt Lịch Google > Ngày lễ ở Nhật Bản",
            "Để ẩn các ngày lễ, hãy vào Cài đặt Lịch Google > Ngày lễ ở Hoa Kỳ",
            "Để ẩn ngày lễ trong Google Calendar, hãy mở Cài đặt Lịch Google > Holidays in Japan",
            "Để ẩn các sự kiện này, hãy chuyển đến phần Cài đặt Lịch Google > Ngày lễ ở Việt Nam.",
            "Để ẩn các ngày lễ kỷ niệm, hãy chuyển đến phần Cài đặt Lịch Google.",
            "Để\u00a0ẩn\u00a0các\u00a0ngày\u00a0lễ\u00a0kỷ\u00a0niệm,\u00a0hãy\u00a0chuyển\u00a0đến\u00a0phần\u00a0"
            "Cài\u00a0đặt\u00a0Lịch\u00a0Google\u00a0&gt;\nNgày lễ ở Việt Nam",
            "Để ẩn các ngày lễ kỷ niệm, hãy chuyển đến phần\nCài đặt Lịch Google\n> Ngày lễ ở Việt Nam",
        ]
        for s in samples:
            with self.subTest(sample=s):
                self.assertEqual(clean_event_description(s), "")

    def test_vi_nfd_unicode_variant(self) -> None:
        import unicodedata

        nfd = unicodedata.normalize(
            "NFD",
            "Để ẩn các ngày lễ kỷ niệm, hãy chuyển đến phần Cài đặt Lịch Google >\nNgày lễ ở Việt Nam",
        )
        self.assertEqual(clean_event_description(nfd), "")

    def test_vi_optional_demonstrative_nay_preserves_user_notes(self) -> None:
        boilerplate_only = [
            "Để ẩn các ngày lễ kỷ niệm này, hãy chuyển đến phần Cài đặt Lịch Google > Ngày lễ ở Việt Nam",
            "Để ẩn các ngày lễ kỷ niệm này, hãy chuyển đến phần Cài đặt Lịch Google >\nNgày lễ ở Việt Nam",
            "Để ẩn các ngày lễ này, hãy chuyển đến phần Cài đặt Lịch Google > Ngày lễ ở Việt Nam",
            "Để ẩn ngày kỷ niệm này, hãy chuyển đến phần Cài đặt Lịch Google > Ngày lễ ở Việt Nam",
        ]
        for s in boilerplate_only:
            with self.subTest(sample=s):
                self.assertEqual(clean_event_description(s), "")

        mixed = (
            "Ghi chú quan trọng: chuẩn bị quà\n\n"
            "Để ẩn các ngày lễ kỷ niệm này, hãy chuyển đến phần Cài đặt Lịch Google > "
            "Ngày lễ ở Việt Nam\n\n"
            "Hẹn gặp lúc 19:00."
        )
        self.assertEqual(
            clean_event_description(mixed),
            "Ghi chú quan trọng: chuẩn bị quà\n\nHẹn gặp lúc 19:00.",
        )

    def test_en_observances_holidays_countries_html_and_nbsp(self) -> None:
        samples = [
            "To hide observances, go to Google Calendar Settings > Holidays in United States",
            "To hide observances, go to Google Calendar Settings >\nHolidays in Japan",
            "To hide holidays, go to Google Calendar Settings > Holidays in Vietnam",
            "To hide these events, go to Google Calendar Settings > Holidays in United Kingdom",
            "To hide public holidays, go to Google Calendar Settings > Public holidays in Germany.",
            "To hide religious holidays, go to Google Calendar Settings &gt; Christian Holidays",
            "To hide observances, go to Google Calendar Settings&#62; Holidays in US",
            "To\u00a0hide\u00a0observances,\u00a0go\u00a0to\u00a0Google\u00a0Calendar\u00a0Settings&nbsp;&gt;\n"
            "Holidays\u00a0in\u00a0Japan",
            "To hide observances, go to Google Calendar\nSettings >\r\nHolidays in United States",
            r"To hide observances, go to Google Calendar Settings >\nHolidays in United States",
            "To hide this event, go to Google Calendar Settings > Holidays in Canada.",
            "To hide holidays, go to Google Calendar Settings.",
        ]
        for s in samples:
            with self.subTest(sample=s):
                self.assertEqual(clean_event_description(s), "")

    def test_mixed_real_note_and_boilerplate_preserves_note(self) -> None:
        note_above = (
            "Mua hoa và quà sớm\n\n"
            "Để ẩn các ngày lễ kỷ niệm, hãy chuyển đến phần Cài đặt Lịch Google >\n"
            "Ngày lễ ở Việt Nam"
        )
        self.assertEqual(clean_event_description(note_above), "Mua hoa và quà sớm")

        note_below = (
            "To hide observances, go to Google Calendar Settings >\n"
            "Holidays in Vietnam\n\n"
            "Dinner with family at 19:00."
        )
        self.assertEqual(clean_event_description(note_below), "Dinner with family at 19:00.")

        note_both = (
            "Line 1\n\n"
            "Để ẩn các ngày lễ kỷ niệm, hãy chuyển đến phần Cài đặt Lịch Google >\n"
            "Ngày lễ ở Việt Nam\n\n\n"
            "Line 2"
        )
        self.assertEqual(clean_event_description(note_both), "Line 1\n\nLine 2")

        note_adjacent_single_newline = (
            "Để ẩn các ngày lễ kỷ niệm, hãy chuyển đến phần Cài đặt Lịch Google >\n"
            "Ngày lễ ở Việt Nam\n"
            "Lưu ý: Đặt bàn trước 10h"
        )
        self.assertEqual(clean_event_description(note_adjacent_single_newline), "Lưu ý: Đặt bàn trước 10h")

        note_literal_nl = (
            r"Family dinner at 7pm\n\n"
            r"To hide observances, go to Google Calendar Settings >\nHolidays in United States"
        )
        self.assertEqual(clean_event_description(note_literal_nl), "Family dinner at 7pm")

    def test_normal_descriptions_untouched_and_blank_lines_trimmed(self) -> None:
        normal = (
            "Agenda:\n"
            "- Review roadmap\n"
            "- Demo https://meet.google.com/abc-defg-hij\n"
            "\n"
            "Notes: Path C:\\notes\\q4.txt\n"
            "Check a &gt; b threshold."
        )
        self.assertEqual(clean_event_description(normal), normal)

        noisy_blanks = "\n\n\nFirst paragraph.\n\n\n\nSecond paragraph.\n\n"
        self.assertEqual(clean_event_description(noisy_blanks), "First paragraph.\n\nSecond paragraph.")

        unrelated_settings = "See Google Calendar Settings > Notifications to turn on reminders."
        self.assertEqual(clean_event_description(unrelated_settings), unrelated_settings)

    def test_end_to_end_ics_parse_cleans_description_and_keeps_links(self) -> None:
        ics = "\n".join(
            [
                "BEGIN:VCALENDAR",
                "VERSION:2.0",
                "BEGIN:VEVENT",
                "UID:holiday-vi-1",
                "SUMMARY:Ngày Phụ nữ Việt Nam",
                "DTSTART;VALUE=DATE:20261020",
                "DTEND;VALUE=DATE:20261021",
                r"DESCRIPTION:Để ẩn các ngày lễ kỷ niệm\, hãy chuyển đến phần Cài đặt Lịch Google >\nNgày lễ ở Việt Nam",
                "END:VEVENT",
                "BEGIN:VEVENT",
                "UID:holiday-us-2",
                "SUMMARY:Thanksgiving",
                "DTSTART;VALUE=DATE:20261020",
                "DTEND;VALUE=DATE:20261021",
                r"DESCRIPTION:Bring pie!\n\nTo hide observances\, go to Google Calendar Settings >\nHolidays in United States",
                "END:VEVENT",
                "BEGIN:VEVENT",
                "UID:meeting-3",
                "SUMMARY:Team Sync",
                "DTSTART;TZID=Asia/Ho_Chi_Minh:20261020T090000",
                "DTEND;TZID=Asia/Ho_Chi_Minh:20261020T100000",
                r"DESCRIPTION:Join Zoom: https://zoom.us/j/12345678901\n\nTo hide these events\, go to Google Calendar Settings > Holidays in Vietnam",
                "END:VEVENT",
                "BEGIN:VEVENT",
                "UID:meeting-4",
                "SUMMARY:Explicit Conference",
                "DTSTART;TZID=Asia/Ho_Chi_Minh:20261020T110000",
                "DTEND;TZID=Asia/Ho_Chi_Minh:20261020T120000",
                "X-GOOGLE-CONFERENCE:https://meet.google.com/xyz-uvwx-rst",
                r"DESCRIPTION:Để ẩn các ngày lễ kỷ niệm\, hãy chuyển đến phần Cài đặt Lịch Google >\nNgày lễ ở Việt Nam",
                "END:VEVENT",
                "END:VCALENDAR",
            ]
        )
        now = datetime(2026, 10, 20, 8, 0)
        summary = parse_ics_for_date([("Holidays", ics)], now=now, tz_name="Asia/Ho_Chi_Minh")
        by_uid = {ev.uid: ev for ev in summary.events_today}

        self.assertEqual(by_uid["holiday-vi-1"].description, "")
        self.assertEqual(by_uid["holiday-us-2"].description, "Bring pie!")

        ev_sync = by_uid["meeting-3"]
        self.assertEqual(ev_sync.description, "Join Zoom: https://zoom.us/j/12345678901")
        self.assertEqual(ev_sync.conference_url, "https://zoom.us/j/12345678901")
        self.assertEqual(
            extract_meeting_links(ev_sync),
            [("Mở Zoom", "https://zoom.us/j/12345678901")],
        )

        ev_conf = by_uid["meeting-4"]
        self.assertEqual(ev_conf.description, "")
        self.assertEqual(ev_conf.conference_url, "https://meet.google.com/xyz-uvwx-rst")
        self.assertEqual(
            extract_meeting_links(ev_conf),
            [("Mở Meet", "https://meet.google.com/xyz-uvwx-rst")],
        )

    def test_ics_meeting_link_extracted_even_before_cleaning(self) -> None:
        ics = "\n".join(
            [
                "BEGIN:VCALENDAR",
                "VERSION:2.0",
                "BEGIN:VEVENT",
                "UID:edge-link-1",
                "SUMMARY:Observance Stream",
                "DTSTART;TZID=Asia/Ho_Chi_Minh:20261020T140000",
                "DTEND;TZID=Asia/Ho_Chi_Minh:20261020T150000",
                # URL placed on the breadcrumb line right after '>' to verify extraction precedes cleaning
                r"DESCRIPTION:To hide observances\, go to Google Calendar Settings > https://meet.google.com/abc-defg-hij",
                "END:VEVENT",
                "END:VCALENDAR",
            ]
        )
        now = datetime(2026, 10, 20, 8, 0)
        summary = parse_ics_for_date([("Test", ics)], now=now, tz_name="Asia/Ho_Chi_Minh")
        ev = summary.events_today[0]
        self.assertEqual(ev.description, "")
        self.assertEqual(ev.conference_url, "https://meet.google.com/abc-defg-hij")
        self.assertEqual(
            extract_meeting_links(ev),
            [("Mở Meet", "https://meet.google.com/abc-defg-hij")],
        )


if __name__ == "__main__":
    unittest.main()
