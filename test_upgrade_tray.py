"""Comprehensive unit & safety tests for tray_manager.py."""

from __future__ import annotations

import ctypes
import os
import queue
import sys
import types
import unittest
from unittest import mock

import tray_manager as tm


class TestWorkAreaGeometry(unittest.TestCase):
    """Part A — Multi-monitor work-area selection, snapping, and clamping."""

    def test_single_monitor_basic(self) -> None:
        monitors = [(0, 0, 1920, 1040)]
        self.assertEqual(tm.get_work_area_for_rect(100, 100, 480, 224, monitors=monitors), (0, 0, 1920, 1040))
        self.assertEqual(tm.snap_rect_to_work_area(100, 100, 480, 224, monitors=monitors), (100, 100))
        self.assertEqual(tm.clamp_rect_to_visible_work_area(100, 100, 480, 224, monitors=monitors), (100, 100))

    def test_taskbar_on_all_four_edges(self) -> None:
        # Bottom taskbar (40px)
        bottom_tb = [(0, 0, 1920, 1040)]
        self.assertEqual(tm.snap_rect_to_work_area(500, 1040 - 224 - 12, 480, 224, monitors=bottom_tb), (500, 1040 - 224))
        self.assertEqual(tm.clamp_rect_to_visible_work_area(500, 900, 480, 224, monitors=bottom_tb), (500, 1040 - 224))

        # Top taskbar (48px)
        top_tb = [(0, 48, 1920, 1080)]
        self.assertEqual(tm.snap_rect_to_work_area(500, 60, 480, 224, monitors=top_tb), (500, 48))
        self.assertEqual(tm.clamp_rect_to_visible_work_area(500, 10, 480, 224, monitors=top_tb), (500, 48))

        # Left taskbar (64px)
        left_tb = [(64, 0, 1920, 1080)]
        self.assertEqual(tm.snap_rect_to_work_area(75, 200, 480, 224, monitors=left_tb), (64, 200))
        self.assertEqual(tm.clamp_rect_to_visible_work_area(10, 200, 480, 224, monitors=left_tb), (64, 200))

        # Right taskbar (64px)
        right_tb = [(0, 0, 1856, 1080)]
        self.assertEqual(tm.snap_rect_to_work_area(1856 - 480 - 15, 200, 480, 224, monitors=right_tb), (1856 - 480, 200))
        self.assertEqual(tm.clamp_rect_to_visible_work_area(1600, 200, 480, 224, monitors=right_tb), (1856 - 480, 200))

    def test_snap_exact_16px_boundary_all_edges(self) -> None:
        m = [(0, 0, 1920, 1040)]
        w, h = 480, 224

        # Left edge: 15, 16 snap; 17 does not
        self.assertEqual(tm.snap_rect_to_work_area(15, 300, w, h, threshold=16, monitors=m), (0, 300))
        self.assertEqual(tm.snap_rect_to_work_area(16, 300, w, h, threshold=16, monitors=m), (0, 300))
        self.assertEqual(tm.snap_rect_to_work_area(17, 300, w, h, threshold=16, monitors=m), (17, 300))
        # Outside by 16 snaps; outside by 17 does not
        self.assertEqual(tm.snap_rect_to_work_area(-16, 300, w, h, threshold=16, monitors=m), (0, 300))
        self.assertEqual(tm.snap_rect_to_work_area(-17, 300, w, h, threshold=16, monitors=m), (-17, 300))

        # Right edge
        rx = 1920 - w
        self.assertEqual(tm.snap_rect_to_work_area(rx - 15, 300, w, h, threshold=16, monitors=m), (rx, 300))
        self.assertEqual(tm.snap_rect_to_work_area(rx - 16, 300, w, h, threshold=16, monitors=m), (rx, 300))
        self.assertEqual(tm.snap_rect_to_work_area(rx - 17, 300, w, h, threshold=16, monitors=m), (rx - 17, 300))

        # Top edge
        self.assertEqual(tm.snap_rect_to_work_area(300, 15, w, h, threshold=16, monitors=m), (300, 0))
        self.assertEqual(tm.snap_rect_to_work_area(300, 16, w, h, threshold=16, monitors=m), (300, 0))
        self.assertEqual(tm.snap_rect_to_work_area(300, 17, w, h, threshold=16, monitors=m), (300, 17))

        # Bottom edge
        by = 1040 - h
        self.assertEqual(tm.snap_rect_to_work_area(300, by - 15, w, h, threshold=16, monitors=m), (300, by))
        self.assertEqual(tm.snap_rect_to_work_area(300, by - 16, w, h, threshold=16, monitors=m), (300, by))
        self.assertEqual(tm.snap_rect_to_work_area(300, by - 17, w, h, threshold=16, monitors=m), (300, by - 17))

    def test_corner_snap(self) -> None:
        m = [(0, 0, 1920, 1040)]
        w, h = 480, 224
        self.assertEqual(tm.snap_rect_to_work_area(10, 12, w, h, monitors=m), (0, 0))
        self.assertEqual(tm.snap_rect_to_work_area(1920 - w - 16, 16, w, h, monitors=m), (1920 - w, 0))
        self.assertEqual(tm.snap_rect_to_work_area(16, 1040 - h - 14, w, h, monitors=m), (0, 1040 - h))
        self.assertEqual(
            tm.snap_rect_to_work_area(1920 - w - 5, 1040 - h - 7, w, h, monitors=m),
            (1920 - w, 1040 - h),
        )

    def test_dual_monitor_negative_coords_and_seam_drag(self) -> None:
        # Left secondary monitor in negative X, primary on right
        monitors = [
            (0, 0, 1920, 1040),
            (-1920, 0, 0, 1040),
        ]
        w, h = 480, 224

        # Window mostly on left negative monitor selects it
        self.assertEqual(tm.get_work_area_for_rect(-1200, 100, w, h, monitors=monitors), (-1920, 0, 0, 1040))

        # Outer edges still snap
        self.assertEqual(tm.snap_rect_to_work_area(-1910, 10, w, h, monitors=monitors), (-1920, 0))
        self.assertEqual(tm.snap_rect_to_work_area(1920 - w - 12, 1030 - h, w, h, monitors=monitors), (1920 - w, 1040 - h))

        # Interior seam at x=0 must NOT trap cross-monitor drag
        self.assertEqual(tm.snap_rect_to_work_area(10, 300, w, h, monitors=monitors), (10, 300))
        self.assertEqual(tm.snap_rect_to_work_area(-w - 10, 300, w, h, monitors=monitors), (-w - 10, 300))

    def test_mixed_size_monitors_seam_and_non_overlapping_edge(self) -> None:
        # Primary 1920x1040 + smaller right monitor vertically offset [300..1020]
        monitors = [
            (0, 0, 1920, 1040),
            (1920, 300, 3200, 1020),
        ]
        w, h = 480, 224

        # Dragging at y=400 overlaps right monitor -> seam does NOT snap X
        self.assertEqual(tm.snap_rect_to_work_area(1920 - w - 8, 400, w, h, monitors=monitors), (1920 - w - 8, 400))

        # Dragging at y=10 (above right monitor's top=300) -> NO monitor abuts -> outer edge snaps!
        self.assertEqual(tm.snap_rect_to_work_area(1920 - w - 8, 10, w, h, monitors=monitors), (1920 - w, 0))

    def test_vertical_dual_monitors_negative_y(self) -> None:
        monitors = [
            (0, 0, 1920, 1040),
            (0, -1080, 1920, 0),
        ]
        w, h = 480, 224
        self.assertEqual(tm.get_work_area_for_rect(400, -600, w, h, monitors=monitors), (0, -1080, 1920, 0))
        # Crossing y=0 seam does not snap Y
        self.assertEqual(tm.snap_rect_to_work_area(400, 10, w, h, monitors=monitors), (400, 10))
        self.assertEqual(tm.snap_rect_to_work_area(400, -h - 10, w, h, monitors=monitors), (400, -h - 10))
        # Outer top of upper monitor DOES snap
        self.assertEqual(tm.snap_rect_to_work_area(400, -1070, w, h, monitors=monitors), (400, -1080))

    def test_clamp_after_monitor_disconnect(self) -> None:
        remaining = [(0, 0, 1920, 1040)]
        w, h = 480, 224

        # Saved on removed right monitor
        self.assertEqual(tm.clamp_rect_to_visible_work_area(2400, 200, w, h, monitors=remaining), (1920 - w, 200))
        # Saved on removed left monitor (negative coords)
        self.assertEqual(tm.clamp_rect_to_visible_work_area(-800, 200, w, h, monitors=remaining), (0, 200))
        # Saved above top edge
        self.assertEqual(tm.clamp_rect_to_visible_work_area(200, -500, w, h, monitors=remaining), (200, 0))
        # Saved below bottom edge
        self.assertEqual(tm.clamp_rect_to_visible_work_area(200, 1600, w, h, monitors=remaining), (200, 1040 - h))

    def test_clamp_oversized_window(self) -> None:
        monitors = [(100, 40, 1380, 760)]  # 1280x720 work area
        # Wider and taller than work area -> anchored to top-left of work area
        self.assertEqual(tm.clamp_rect_to_visible_work_area(500, 300, 1600, 900, monitors=monitors), (100, 40))
        # Wider only -> x anchored, y clamped normally
        self.assertEqual(tm.clamp_rect_to_visible_work_area(500, 600, 1600, 300, monitors=monitors), (100, 460))
        # Taller only -> x clamped normally, y anchored
        self.assertEqual(tm.clamp_rect_to_visible_work_area(1200, 300, 400, 900, monitors=monitors), (980, 40))

    def test_monitor_dict_specs_with_separate_rcmonitor_and_rcwork(self) -> None:
        monitors = [
            {
                "work_area": (0, 0, 1920, 1040),
                "monitor_area": (0, 0, 1920, 1080),
                "is_primary": True,
            },
            {
                "work_area": (1920, 40, 3840, 1080),
                "monitor_area": (1920, 0, 3840, 1080),
                "is_primary": False,
            },
        ]
        # Rect sitting in the top taskbar strip of the second monitor still selects it
        self.assertEqual(tm.get_work_area_for_rect(2200, 5, 480, 224, monitors=monitors), (1920, 40, 3840, 1080))
        self.assertEqual(tm.clamp_rect_to_visible_work_area(2200, 5, 480, 224, monitors=monitors), (2200, 40))

    @unittest.skipUnless(sys.platform == "win32", "Windows live monitor check")
    def test_live_windows_monitor_work_areas_sanity(self) -> None:
        areas = tm.list_monitor_work_areas()
        self.assertIsInstance(areas, list)
        self.assertGreaterEqual(len(areas), 1)
        for wl, wt, wr, wb in areas:
            self.assertIsInstance(wl, int)
            self.assertGreater(wr, wl)
            self.assertGreater(wb, wt)
        primary_work = tm.get_work_area_for_rect(100, 100, 480, 224)
        self.assertEqual(len(primary_work), 4)
        self.assertGreater(primary_work[2], primary_work[0])
        self.assertGreater(primary_work[3], primary_work[1])


class TestTrayMenuAndHeadless(unittest.TestCase):
    """Part B — Menu labels, queue emission, and headless safety."""

    def test_no_tkinter_imported(self) -> None:
        # Ensure tray_manager itself never pulls in tkinter
        self.assertNotIn("tkinter", vars(tm))

    def test_menu_labels_vi_and_en(self) -> None:
        vi_vis = tm.build_menu_items(lang="vi", visible=True, locked=False)
        self.assertEqual(
            vi_vis,
            [
                ("toggle_visible", "Ẩn widget", False),
                ("refresh_now", "Làm mới ngay", False),
                ("open_settings", "Cài đặt", False),
                ("toggle_lock", "Khóa vị trí", False),
                ("separator", "", False),
                ("quit", "Thoát", False),
            ],
        )
        vi_hid = tm.build_menu_items(lang="vi", visible=False, locked=True)
        self.assertEqual(vi_hid[0], ("toggle_visible", "Hiện widget", False))
        self.assertEqual(vi_hid[3], ("toggle_lock", "Khóa vị trí", True))

        en_vis = tm.build_menu_items(lang="en", visible=True, locked=True)
        self.assertEqual(
            en_vis,
            [
                ("toggle_visible", "Hide widget", False),
                ("refresh_now", "Refresh now", False),
                ("open_settings", "Settings", False),
                ("toggle_lock", "Lock position", True),
                ("separator", "", False),
                ("quit", "Quit", False),
            ],
        )
        en_hid = tm.build_menu_items(lang="en", visible=False, locked=False)
        self.assertEqual(en_hid[0], ("toggle_visible", "Show widget", False))
        self.assertEqual(en_hid[3], ("toggle_lock", "Lock position", False))

    def test_unsupported_backend_fallback(self) -> None:
        q: queue.Queue[str] = queue.Queue()
        with mock.patch.object(tm, "_IS_WINDOWS", False):
            tray = tm.TrayManager(q)
        self.assertEqual(tray.backend_name, "none")
        self.assertFalse(tray.is_available)
        self.assertTrue(bool(tray.last_error))
        self.assertFalse(tray.start())
        tray.update_state(False, True, "en")
        tray.stop()

    def test_event_queue_emission_and_stopping_guard(self) -> None:
        q: queue.Queue[str] = queue.Queue()
        tray = tm.TrayManager(q)
        for ev in ("toggle_visible", "refresh_now", "open_settings", "toggle_lock", "quit", "tray_lost"):
            tray._emit_event(ev)
        tray._emit_event("not_a_valid_event")
        got = []
        while not q.empty():
            got.append(q.get_nowait())
        self.assertEqual(got, ["toggle_visible", "refresh_now", "open_settings", "toggle_lock", "quit", "tray_lost"])

        tray._stopping = True
        tray._emit_event("toggle_visible")
        self.assertTrue(q.empty())

    def test_simulate_taskbar_created_success_after_retry(self) -> None:
        q: queue.Queue[str] = queue.Queue()
        tray = tm.TrayManager(q)
        tray._icon_added = True
        tray._started = True

        attempts = [False, True]

        def fake_register() -> bool:
            return attempts.pop(0)

        with mock.patch.object(tray, "_register_tray_icon", side_effect=fake_register):
            tray._taskbar_retry_delay_s = 0.0
            ok = tray.simulate_taskbar_created()

        self.assertTrue(ok)
        self.assertTrue(tray._icon_added)
        self.assertFalse(tray._tray_lost)
        self.assertEqual(tray.last_error, "")
        self.assertTrue(q.empty())

    def test_simulate_taskbar_created_exhausted_emits_tray_lost(self) -> None:
        q: queue.Queue[str] = queue.Queue()
        tray = tm.TrayManager(q)
        tray._icon_added = True
        tray._started = True
        tray._taskbar_max_retries = 3
        tray._taskbar_retry_delay_s = 0.0

        call_count = 0

        def fail_register() -> bool:
            nonlocal call_count
            call_count += 1
            return False

        with mock.patch.object(tray, "_register_tray_icon", side_effect=fail_register):
            ok = tray.simulate_taskbar_created()

        self.assertFalse(ok)
        self.assertEqual(call_count, 3)
        self.assertFalse(tray.is_available)
        self.assertTrue(bool(tray.last_error))
        self.assertEqual(q.get_nowait(), "tray_lost")
        self.assertTrue(q.empty())

    def test_simulate_tray_lost(self) -> None:
        q: queue.Queue[str] = queue.Queue()
        tray = tm.TrayManager(q)
        tray.simulate_tray_lost()
        self.assertFalse(tray.is_available)
        self.assertEqual(q.get_nowait(), "tray_lost")
        self.assertIn("lost", tray.last_error.lower())


@unittest.skipUnless(sys.platform == "win32", "Windows-only ctypes & Win32 tests")
class TestWin32SafetyAndLifecycle(unittest.TestCase):
    """Verify Win32 64-bit struct sizes, callbacks, cleanup, and safe live lifecycle."""

    def test_win32_struct_sizes_64bit(self) -> None:
        is_64 = ctypes.sizeof(ctypes.c_void_p) == 8
        self.assertEqual(ctypes.sizeof(tm.RECT), 16)
        self.assertEqual(ctypes.sizeof(tm.MONITORINFO), 40)
        if is_64:
            self.assertEqual(ctypes.sizeof(tm.NOTIFYICONDATAW), 976)
            self.assertEqual(ctypes.sizeof(tm.WNDCLASSEXW), 80)
            self.assertEqual(ctypes.sizeof(tm.LRESULT), 8)
            self.assertEqual(ctypes.sizeof(tm.WPARAM), 8)
            self.assertEqual(ctypes.sizeof(tm.LPARAM), 8)
            self.assertEqual(ctypes.sizeof(tm.HWND), 8)
        else:
            self.assertEqual(ctypes.sizeof(tm.NOTIFYICONDATAW), 956)

    def test_win32_api_argtypes_and_restype_configured(self) -> None:
        apis = tm._get_win32_apis()
        user32 = apis["user32"]
        shell32 = apis["shell32"]
        kernel32 = apis["kernel32"]

        for fn_name in (
            "MonitorFromRect",
            "MonitorFromWindow",
            "GetMonitorInfoW",
            "EnumDisplayMonitors",
            "RegisterClassExW",
            "UnregisterClassW",
            "CreateWindowExW",
            "DestroyWindow",
            "DefWindowProcW",
            "GetMessageW",
            "TranslateMessage",
            "DispatchMessageW",
            "PostQuitMessage",
            "PostMessageW",
            "RegisterWindowMessageW",
            "CreatePopupMenu",
            "AppendMenuW",
            "TrackPopupMenu",
            "DestroyMenu",
            "SetForegroundWindow",
            "GetCursorPos",
            "LoadImageW",
            "LoadIconW",
            "DestroyIcon",
            "GetSystemMetrics",
        ):
            fn = getattr(user32, fn_name)
            self.assertIsNotNone(fn.argtypes, f"user32.{fn_name} missing argtypes")
        self.assertIsNotNone(shell32.Shell_NotifyIconW.argtypes)
        self.assertIsNotNone(kernel32.GetModuleHandleW.argtypes)

    def test_win32_mocked_callbacks_menu_and_cleanup(self) -> None:
        q: queue.Queue[str] = queue.Queue()
        tray = tm.TrayManager(q, lang="vi", visible=True, locked=True)
        tray._hwnd = 0x12345
        tray._icon_added = True
        tray._taskbar_created_msg = 0xC123

        calls: list[tuple[str, tuple]] = []

        class FakeUser32:
            def CreatePopupMenu(self) -> int:
                calls.append(("CreatePopupMenu", ()))
                return 0x999

            def AppendMenuW(self, hmenu: int, flags: int, cmd_id: int, text: str | None) -> int:
                calls.append(("AppendMenuW", (hmenu, flags, cmd_id, text)))
                return 1

            def GetCursorPos(self, pt_ptr) -> int:
                calls.append(("GetCursorPos", ()))
                pt_ptr._obj.x = 120
                pt_ptr._obj.y = 340
                return 1

            def SetForegroundWindow(self, hwnd: int) -> int:
                calls.append(("SetForegroundWindow", (hwnd,)))
                return 1

            def TrackPopupMenu(self, hmenu, flags, x, y, reserved, hwnd, rect) -> int:
                calls.append(("TrackPopupMenu", (hmenu, flags, x, y, hwnd)))
                return tm._CMD_TOGGLE_LOCK

            def PostMessageW(self, hwnd: int, msg: int, wp: int, lp: int) -> int:
                calls.append(("PostMessageW", (hwnd, msg, wp, lp)))
                return 1

            def DestroyMenu(self, hmenu: int) -> int:
                calls.append(("DestroyMenu", (hmenu,)))
                return 1

            def DestroyWindow(self, hwnd: int) -> int:
                calls.append(("DestroyWindow", (hwnd,)))
                return 1

            def PostQuitMessage(self, code: int) -> None:
                calls.append(("PostQuitMessage", (code,)))

            def DefWindowProcW(self, hwnd: int, msg: int, wp: int, lp: int) -> int:
                calls.append(("DefWindowProcW", (hwnd, msg, wp, lp)))
                return 0

        class FakeShell32:
            def Shell_NotifyIconW(self, msg: int, nid_ptr) -> int:
                calls.append(("Shell_NotifyIconW", (msg, int(nid_ptr._obj.hWnd))))
                return 1

        fake_apis = {"user32": FakeUser32(), "shell32": FakeShell32(), "kernel32": mock.Mock()}
        with mock.patch.object(tm, "_get_win32_apis", return_value=fake_apis):
            # Left click -> toggle_visible
            tray._win32_wnd_proc(0x12345, tm.WM_TRAYICON, 0, tm.WM_LBUTTONUP)
            self.assertEqual(q.get_nowait(), "toggle_visible")

            # Right click -> menu shown with SetForegroundWindow, MF_CHECKED, WM_NULL, DestroyMenu
            tray._win32_wnd_proc(0x12345, tm.WM_TRAYICON, 0, tm.WM_RBUTTONUP)
            self.assertEqual(q.get_nowait(), "toggle_lock")

            call_names = [c[0] for c in calls]
            fg_idx = call_names.index("SetForegroundWindow")
            tpm_idx = call_names.index("TrackPopupMenu")
            null_idx = next(i for i, c in enumerate(calls) if c[0] == "PostMessageW" and c[1][1] == tm.WM_NULL)
            dm_idx = call_names.index("DestroyMenu")
            self.assertLess(fg_idx, tpm_idx)
            self.assertLess(tpm_idx, null_idx)
            self.assertLess(null_idx, dm_idx)

            lock_appends = [c[1] for c in calls if c[0] == "AppendMenuW" and c[1][2] == tm._CMD_TOGGLE_LOCK]
            self.assertEqual(len(lock_appends), 1)
            self.assertTrue(lock_appends[0][1] & tm.MF_CHECKED)
            self.assertEqual(lock_appends[0][3], "Khóa vị trí")

            # TaskbarCreated triggers re-registration (NIM_ADD)
            calls.clear()
            tray._win32_wnd_proc(0x12345, 0xC123, 0, 0)
            self.assertIn(("Shell_NotifyIconW", (tm.NIM_ADD, 0x12345)), calls)

            # WM_COMMAND triggers mapped event
            tray._win32_wnd_proc(0x12345, tm.WM_COMMAND, tm._CMD_OPEN_SETTINGS, 0)
            self.assertEqual(q.get_nowait(), "open_settings")

            # WM_CLOSE -> DestroyWindow
            calls.clear()
            tray._win32_wnd_proc(0x12345, tm.WM_CLOSE, 0, 0)
            self.assertIn(("DestroyWindow", (0x12345,)), calls)

            # WM_DESTROY -> NIM_DELETE + PostQuitMessage(0)
            calls.clear()
            tray._win32_wnd_proc(0x12345, tm.WM_DESTROY, 0, 0)
            self.assertIn(("Shell_NotifyIconW", (tm.NIM_DELETE, 0x12345)), calls)
            self.assertIn(("PostQuitMessage", (0,)), calls)

            # After stopping, callbacks emit nothing
            tray._stopping = True
            tray._win32_wnd_proc(0x12345, tm.WM_TRAYICON, 0, tm.WM_LBUTTONUP)
            tray._win32_wnd_proc(0x12345, tm.WM_COMMAND, tm._CMD_QUIT, 0)
            self.assertTrue(q.empty())

    def test_win32_thread_uses_toplevel_window_not_hwnd_message(self) -> None:
        q: queue.Queue[str] = queue.Queue()
        tray = tm.TrayManager(q)

        create_args: list[tuple] = []
        destroy_icon_calls: list[int] = []
        unregister_calls: list[str] = []

        class FakeUser32:
            def RegisterWindowMessageW(self, name: str) -> int:
                return 0xC555

            def RegisterClassExW(self, wc_ptr) -> int:
                return 42

            def CreateWindowExW(self, exstyle, cls_name, title, style, x, y, w, h, parent, menu, hinst, param) -> int:
                create_args.append((parent, style, cls_name))
                return 0x7777

            def GetSystemMetrics(self, idx: int) -> int:
                return 16

            def LoadIconW(self, hinst, res) -> int:
                return 0xABCD

            def DestroyWindow(self, hwnd: int) -> int:
                return 1

            def GetMessageW(self, msg_ptr, hwnd, fmin, fmax) -> int:
                return 0  # immediately exit loop

            def TranslateMessage(self, msg_ptr) -> int:
                return 1

            def DispatchMessageW(self, msg_ptr) -> int:
                return 0

            def DestroyIcon(self, hicon: int) -> int:
                destroy_icon_calls.append(hicon)
                return 1

            def UnregisterClassW(self, cls_name: str, hinst) -> int:
                unregister_calls.append(cls_name)
                return 1

        class FakeShell32:
            def Shell_NotifyIconW(self, msg: int, nid_ptr) -> int:
                return 1

        class FakeKernel32:
            def GetModuleHandleW(self, name) -> int:
                return 0x400000

        fake_apis = {"user32": FakeUser32(), "shell32": FakeShell32(), "kernel32": FakeKernel32()}
        with mock.patch.object(tm, "_get_win32_apis", return_value=fake_apis):
            ok = tray.start()
            self.assertTrue(ok)
            tray.stop()

        self.assertEqual(len(create_args), 1)
        parent_hwnd, _style, cls_name = create_args[0]
        # Top-level window has parent None (NOT HWND_MESSAGE = -3)
        self.assertIsNone(parent_hwnd)
        # Shared system icon MUST NOT be passed to DestroyIcon
        self.assertEqual(destroy_icon_calls, [])
        # Window class MUST be unregistered on exit
        self.assertEqual(unregister_calls, [cls_name])

    def test_win32_owned_icon_is_destroyed_on_exit(self) -> None:
        q: queue.Queue[str] = queue.Queue()
        icon_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app_icon.ico")
        if not os.path.isfile(icon_path):
            self.skipTest("app_icon.ico not present")
        tray = tm.TrayManager(q, icon_path=icon_path)
        destroy_icon_calls: list[int] = []

        class FakeUser32:
            def RegisterWindowMessageW(self, name: str) -> int:
                return 0xC555

            def RegisterClassExW(self, wc_ptr) -> int:
                return 42

            def CreateWindowExW(self, *args) -> int:
                return 0x8888

            def GetSystemMetrics(self, idx: int) -> int:
                return 16

            def LoadImageW(self, *args) -> int:
                return 0xBEEF

            def DestroyWindow(self, hwnd: int) -> int:
                return 1

            def GetMessageW(self, msg_ptr, hwnd, fmin, fmax) -> int:
                return 0

            def TranslateMessage(self, msg_ptr) -> int:
                return 1

            def DispatchMessageW(self, msg_ptr) -> int:
                return 0

            def DestroyIcon(self, hicon: int) -> int:
                destroy_icon_calls.append(hicon)
                return 1

            def UnregisterClassW(self, cls_name: str, hinst) -> int:
                return 1

            def PostMessageW(self, hwnd, msg, wp, lp) -> int:
                return 1

        class FakeShell32:
            def Shell_NotifyIconW(self, msg: int, nid_ptr) -> int:
                return 1

        class FakeKernel32:
            def GetModuleHandleW(self, name) -> int:
                return 0x400000

        fake_apis = {"user32": FakeUser32(), "shell32": FakeShell32(), "kernel32": FakeKernel32()}
        with mock.patch.object(tm, "_get_win32_apis", return_value=fake_apis):
            self.assertTrue(tray.start())
            tray.stop()

        self.assertEqual(destroy_icon_calls, [0xBEEF])

    def test_win32_destroy_window_called_when_wm_destroy_skipped(self) -> None:
        """If GetMessageW exits early without WM_DESTROY, finally still destroys HWND."""
        q: queue.Queue[str] = queue.Queue()
        tray = tm.TrayManager(q)
        destroyed_hwnds: list[int] = []
        unregistered: list[str] = []

        class FakeUser32:
            def RegisterWindowMessageW(self, name: str) -> int:
                return 0xC555

            def RegisterClassExW(self, wc_ptr) -> int:
                return 42

            def CreateWindowExW(self, *args) -> int:
                return 0x7799

            def GetSystemMetrics(self, idx: int) -> int:
                return 16

            def LoadIconW(self, hinst, res) -> int:
                return 0xABCD

            def DestroyWindow(self, hwnd: int) -> int:
                destroyed_hwnds.append(hwnd)
                return 1

            def GetMessageW(self, msg_ptr, hwnd, fmin, fmax) -> int:
                return -1  # simulate error exit without WM_DESTROY

            def UnregisterClassW(self, cls_name: str, hinst) -> int:
                unregistered.append(cls_name)
                return 1

            def PostMessageW(self, hwnd, msg, wp, lp) -> int:
                return 1

        class FakeShell32:
            def Shell_NotifyIconW(self, msg: int, nid_ptr) -> int:
                return 1

        class FakeKernel32:
            def GetModuleHandleW(self, name) -> int:
                return 0x400000

        fake_apis = {"user32": FakeUser32(), "shell32": FakeShell32(), "kernel32": FakeKernel32()}
        with mock.patch.object(tm, "_get_win32_apis", return_value=fake_apis):
            self.assertTrue(tray.start())
            tray.stop()

        self.assertEqual(destroyed_hwnds, [0x7799])
        self.assertEqual(len(unregistered), 1)
        self.assertIsNone(tray._hwnd)
        self.assertIsNone(tray._hicon)

    def test_live_windows_tray_start_update_stop(self) -> None:
        """Safe real Windows smoke test: always cleans up via finally: tray.stop()."""
        q: queue.Queue[str] = queue.Queue()
        icon_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app_icon.ico")
        if not os.path.isfile(icon_path):
            icon_path = ""
        tray = tm.TrayManager(q, icon_path=icon_path, lang="vi", visible=True, locked=False)
        try:
            started = tray.start()
            if started:
                self.assertEqual(tray.backend_name, "win32")
                self.assertTrue(tray.is_available)
                self.assertIsNotNone(tray._hwnd)
                self.assertGreater(tray._taskbar_created_msg, 0)
                tray.update_state(visible=False, locked=True, lang="en")
            else:
                # Non-interactive session may disallow Shell_NotifyIconW; verify graceful error.
                self.assertTrue(bool(tray.last_error))
        finally:
            tray.stop()
        self.assertIsNone(tray._thread)
        self.assertIsNone(tray._hwnd)
        self.assertFalse(tray._icon_added)


if __name__ == "__main__":
    unittest.main(verbosity=2)
