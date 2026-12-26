# Important Notes & Complete User Guide / Lưu ý đầy đủ (`INFO.md`)

**English** · [Tiếng Việt](#tiếng-việt) · [Back to `README.md`](README.md)

---

## English

Comprehensive Windows guide covering visual styles (`Aqua Splash` / **PANTONE 14-4812 TCX `#85CED1`**), location/IP detection, day/night weather & WAQI token storage, Vietnamese lunar calendar & source colors, in-process thermal/network sampling & 60s sparkline, lock position & edge snap, and Win32 system tray.

### 1. Travelling Anywhere in the World (`Auto-detect via IP`)

When **`Auto-detect location & calendar timezone via IP`** is enabled in **Settings**:

- Whenever you connect to Wi-Fi or a new network — once the default `15`-minute cache expires or when you click **Refresh now** — the widget re-queries public IP geolocation (`ipwho.is`, fallback `ip-api.com`) to update **City/Region**, **`Lat/Lon`**, 7-day forecast (via **Open-Meteo**), and **Clock & Calendar Timezone**.
- **Two normal IP-geolocation exceptions:** (1) **Mobile 4G/5G / regional ISPs** may report a central gateway city; (2) **VPN / Proxy** reports the VPN exit server's city, weather, and timezone.

### 2. Pinning Any City, Province, or State Manually

1. Open **Settings** (double-click empty area or **Right-click / Tray → `Settings...`**).
2. **Uncheck** `Auto-detect location & timezone via IP` to unlock `City`, `Find coordinates`, `Lat/Lon`, and the scrollable **34-zone `Timezone`** dropdown.
3. Enter a place name and press **`Enter`** or click **`Find coordinates`** (Open-Meteo Geocoding API, first popular match `count=1`; use clear spelling or type exact `Lat/Lon` for ambiguous names).

### 3. Weather, Day/Night Icons, Optional WAQI & Alert Badge Rules

- **Day/Night Icons & Sunrise/Sunset Row:**
  - `is_day` (current/hourly) and `sunrise`/`sunset` (daily) are requested directly from Open-Meteo Forecast using the **forecast location's date and timezone**, independent of your selected UI Light/Dark theme.
  - Nighttime WMO 0–1 uses `moon`; WMO 2 uses `partly_night` on the widget face, popup hero icon, and hourly strip. Weekday summary tiles keep daytime representative icons.
  - The weather popup shows a stable row (e.g., `Rise 06:15 · Set 17:32`). If API fields are missing, it falls back to cached `renderer.sun_times`. Polar/missing sun times are handled cleanly, and valid `0` values are distinguished from missing data.
- **Parallel Fetch (`max_workers=3`):**
  - Fresh weather fetches run Forecast and Air Quality concurrently (2 default requests) plus at most 1 WAQI request when enabled, with separate connect (`4s`), read (`6–8s`), and overall (`10s`) deadlines. One slow or failing source never discards valid data from another, and stale results after city/token/WAQI changes are ignored.
- **Optional WAQI Station Token & Secret Storage:**
  - **Open-Meteo CAMS** is always the default.
  - In **Settings → Weather & System**, the WAQI token field is masked and accompanied by an **`(i)`** info button and **Clear**.
  - **Storage priority:** (1) **Windows DPAPI** encrypted file at `%LOCALAPPDATA%\desk-widget\.waqi_secret.bin`, or (2) **session-only memory fallback** clearly labeled in the UI if DPAPI is unavailable. `weather.waqi_token` is **never** written in plaintext to `config.json` or included in `config.example.json`.
  - Requests go over HTTPS only; raw URLs containing tokens or raw exceptions are never displayed. Clearing the token immediately disables WAQI usage.
- **WAQI Freshness & Factual Attribution (No Fabricated `%` Claims):**
  - Station readings strictly older than **`3.0 hours`** (or **`>15 min`** in the future) are rejected as stale.
  - **No fabricated accuracy percentages** are shown. When active, WAQI displays `WAQI`, station provider/agency, station name, measurement timestamp, and `haversine_km` distance (not claiming "nearest station"). Default CAMS displays `Open-Meteo CAMS (~11 km / ~40 km grid)` and grid distance. Hourly curves and forecasts remain CAMS-sourced; station AQI is never converted into µg/m³ pollutant values.
- **Single Prioritized AQI / UV Badge:**
  - At most **one** badge appears on the widget face when current valid **US AQI ≥ 101** or **UV ≥ 6.0**.
  - When both exceed thresholds, display priority counts how many severity milestones each has crossed: **US AQI (`101, 151, 201, 301`)** vs **UV (`6, 8, 11`)**. Higher count wins; **ties go to AQI** (e.g., AQI `135` [1] & UV `8.2` [2] → **UV**; AQI `165` [2] & UV `8.2` [2] → **AQI**). Both alerts remain visible inside the popup. Clicking the badge opens today directly at `us_aqi` or `uv` via `initial_metric`.
- Click the temperature readout next to `SYSTEM` anytime to toggle **`°C` ↔ `°F`**.

### 4. Vietnamese Lunar Calendar, Stable Calendar IDs & Colors

- **Algorithm & Scope (`lunar_vi.py`):**
  - Pure-Python implementation of **Dr. Hồ Ngọc Đức's** astronomical Vietnamese lunar calendar algorithm (*based on Jean Meeus, Astronomical Algorithms*) fixed at **UTC+7 (Hanoi meridian)** regardless of the widget's currently viewed calendar timezone.
  - Target supported range: **1800-01-01 to 2199-12-31**. Dates outside this range safely display Solar dates and events without raising errors.
  - **Verified sample coverage:** Tested against 18 published Vietnamese *Tết Nguyên Đán* reference dates (1800–2100, including Vietnam-vs-China UTC+7 divergence years 1985, 2007, 2030), leap months (including 1984 having no leap month in UTC+7, plus 2020/2023/2025/2028/2033), 29/30-day month boundaries, year boundaries, and out-of-range dates.
  - **Pre-1968 caveat:** Official historical Vietnamese calendars before 1968 occasionally referenced other meridians (e.g., UTC+8), which can shift dates by 1 day when a new moon or major solar term falls between 23:00 and 24:00 UTC+7.
- **Display & Holiday Rules:**
  - The **month grid shows Solar dates only**. The upgraded **`DialogPalette` Day Detail popup** shows Solar + Vietnamese Lunar date, leap-month marker, Can Chi (year/day), and holidays: *Tết Nguyên Đán* (1/1), *Rằm tháng Giêng* (15/1), *Giỗ Tổ Hùng Vương* (10/3), *Phật Đản* (15/4), *Đoan Ngọ* (5/5), *Vu Lan* (15/7), *Trung Thu* (15/8), *Ông Công Ông Táo* (23/12), plus generic *Mùng 1* / *Rằm*. Specific holidays override *Mùng 1*/*Rằm*. **Leap months show only *Mùng 1* and *Rằm*.**
- **Stable Source IDs, `#RRGGBB` Colors & 3-Dot Rule:**
  - Every calendar source carries a stable `id` (e.g., `"cal-personal"`) and `#RRGGBB` `color` across `CalendarSource`, `CalendarEvent`, config, ICS cache, and month navigation. Personal reminders use reserved `id="local"` and `local_calendar_color`.
  - Legacy configs (`ical_urls`, name/URL pairs without IDs/colors) migrate automatically with default palette colors assigned in order. Changing names, duplicating calendar names, switching language, or changing theme preserves your chosen color.
  - Each month cell shows up to **3 distinct borderless circular source dots** (enabled sources in config order, then personal reminders) with automatic contrast adjustment across all 6 styles including **`Aqua Splash` (`#85CED1`)** and custom backgrounds. **ESL export strictly keeps the 3-color E-Ink palette**.
- **Day Detail Popup, `+ Add reminder` & Deduplication:**
  - Upgraded to `DialogPalette` with a pill **`+ Add reminder`** button calling the shared event editor and single reload path (no double redraw; Cancel leaves data untouched). Generic `.ics` reminders suppress duplicate notifications for personal events that already have custom reminder rules or muted alerts.

### 5. Real-Time System Monitor, Network Speed & 60s Sparkline

- **4-Row `SYSTEM` Card (`RAM / CPU / GPU / NET`):** Keeps the clickable temperature readout and lightweight partial repainting (`patch_widget_system_stats`).
- **In-Process Thermal & Zero-Subprocess Network Speed (`system_client.py`):**
  - Reads thermal zone temperature in-process via Windows **PDH (`pdh.dll` via `ctypes`, `PdhAddEnglishCounterW`)** at ~0.25 ms/read with zero subprocess spawning or handle churn (throttled `typeperf` fallback only if PDH is unavailable).
  - Uses `psutil.net_io_counters()` + `time.monotonic()` to compute exact byte deltas over elapsed seconds (**no subprocess spawning**).
  - Measures **total machine network traffic** (not per-app usage).
  - Displays decimal **SI units** (`KB/s = 1,000 B/s`, auto-scaling to `MB/s`). Values **`< 1 KB/s`** display as `0` and use the same quantization in `_stats_sig` to avoid jitter repaints, while keeping raw `net_down_bytes_per_sec` / `net_up_bytes_per_sec` for calculations.
  - Gracefully handles first sample, counter reset/decrease, missing network interface, invalid elapsed interval, and wake-from-sleep gaps.
- **Single Periodic Sampler & 60s Sparkline (`system_chart.py`):**
  - One periodic sampler maintains a bounded 60-second `deque` (~30 samples at 2s interval; scales naturally with other intervals, storing unchanged readings too).
  - All 4 popups (`RAM`, `CPU`, `GPU`, `NET`) use `DialogPalette`. Clicking **`60s Chart`** next to **Refresh** toggles a **2× supersampled** smooth gradient sparkline refreshed every **2 seconds** (chart only — does **not** re-scan processes).
  - **Hidden by default.** Shows current, average, and peak of valid samples, distinguishes Download/Upload curves by color & label, and renders honest gaps / missing-GPU notices without inventing data. Timers cancel automatically on collapse, popup switch, hide, or quit.
- **Hardware Notes:**
  - **Windows + NVIDIA GPU:** Direct `nvml.dll` (throttled `nvidia-smi` fallback every 15s) for GPU %, VRAM, and temp.
  - **Windows Intel/AMD iGPU only:** GPU % and VRAM may stay `0%` / `0.0/0.0G` because NVML is NVIDIA-specific.
  - `svchost.exe (N)` and `MemCompression` on Windows are normal OS processes/memory compression.

### 6. Lock Position & Multi-Monitor Edge Snap

- **`lock_position` (default `false`):** Toggle anytime from the **System Tray**, **right-click menu**, or **Settings → Weather & System**. Applies and saves **immediately**, synced across all checkboxes (even while Settings is open). **Cancelling** other Settings edits does **not** revert lock state. Locking blocks dragging and saving coordinates while keeping double-click Settings, right-click, and all hit regions active.
- **`edge_snap` (default `true`, applies on Save):** Snaps to monitor work-area edges/corners within **`16 px`** (`rcWork` via Win32 `ctypes` `MonitorFromWindow` / `GetMonitorInfoW`). Supports multi-monitor dragging across boundaries, negative coordinates, mixed DPI, and taskbars on any edge. Startup, resize, and monitor-disconnect events clamp the widget and popups back inside visible space even when locked or when snapping is disabled.

### 7. Windows System Tray, Hidden Mode & Safe Lifecycle

- **Windows Win32 Tray (`tray_manager.py`):** Uses `ctypes` `Shell_NotifyIconW`, `CreatePopupMenu`, and `TrackPopupMenu` on a dedicated message thread with a hidden **top-level** window listening for **`TaskbarCreated`** to automatically re-register after Explorer restarts. Commands flow through a thread-safe queue into Tk (`root.after`). If registration fails (`tray_lost`), the widget auto-restores. All Win32 handles (`HMENU`, owned `HICON`, `HWND`, window class) are destroyed on shutdown.
- **Menu & Hide Behavior:** Bilingual VI/EN menu (`Show/Hide widget`, `Refresh now`, `Settings`, `Lock position`, `Quit`). Left-clicking the tray icon toggles visibility quickly. **Hide** withdraws the window and pauses **all** face repaints (full + partial = **0 repaints while hidden**) while reminders, snooze, and needed background refreshes stay active. Restoring resets sampling baselines, marks a chart gap, and performs one clean redraw. **Hide** is distinct from **Send behind** (desktop z-order).
- **Safe Instance Replacement & Shutdown:** Replaces only verified older instances matching exact script/EXE path, PID, and creation time — never terminates unrelated processes matching substrings like `widget.py` or `desk-widget`. On quit, cancels late callbacks, closes child popups, deletes tray resources, and removes only its own PID file.

### 8. Storage, Privacy & License

- **Verified on Windows 10/11:** Full unit suites, Windows 125% DPI visual audit, Win32 tray (`Shell_NotifyIconW` + `TaskbarCreated`/`tray_lost`), DPAPI secret storage, multi-monitor `rcWork` snap, and PyInstaller `.exe` build.
- **Storage & Privacy:** Personal `config.json`, custom images/icons, and `widget.pid` live in `%APPDATA%\desk-widget`. Optional WAQI secret lives in `%LOCALAPPDATA%\desk-widget\.waqi_secret.bin` (Windows DPAPI). No login is required.
- **First-Run Warnings:** Windows SmartScreen (**More info → Run anyway**).
- **License:** Open-source under **MIT License** — **`Copyright (c) 2026 hhuuphucc`**.

---

## Tiếng Việt

[English](#english) · **Tiếng Việt** · [Quay lại `README.md`](README.md)

Tổng hợp đầy đủ lưu ý thực tế trên Windows về 6 phong cách giao diện (gồm **`Aqua Splash` — PANTONE 14-4812 TCX `#85CED1`**), định vị IP, thời tiết ngày/đêm & token WAQI DPAPI, lịch âm Việt Nam & màu nguồn, đo nhiệt độ PDH / tốc độ mạng & biểu đồ 60 giây, khóa vị trí & bám cạnh, cùng khay hệ thống Win32.

### 1. Khi đi sang tỉnh / thành / bang / nước khác (Bật `Tự động theo IP`)

Khi bật **`Tự động cập nhật vị trí & múi giờ lịch theo mạng IP`**, sau khi hết cache `15` phút hoặc khi bấm **`Làm mới ngay`**, widget dò lại `ipwho.is` (dự phòng `ip-api.com`) để cập nhật **Thành phố/Vùng**, **`Lat/Lon`**, dự báo 7 ngày (**Open-Meteo**) và **Múi giờ**. 2 ngoại lệ bình thường: (1) mạng 4G/5G/nhà mạng tỉnh báo trạm tổng; (2) đang bật VPN/Proxy sẽ báo vị trí máy chủ VPN.

### 2. Khi muốn cố định bất kỳ thành phố nào trên thế giới

Mở **Cài đặt** → **bỏ tích** `Tự động lấy vị trí & múi giờ theo IP` → nhập tên thành phố, nhấn **`Enter`** hoặc **`Tìm tọa độ`** (`count=1` từ Open-Meteo Geocoding; nên gõ tên quốc tế rõ ràng hoặc tự nhập `Lat/Lon`) hoặc chọn trong **34 múi giờ thế giới**.

### 3. Thời tiết Ngày/Đêm, WAQI tùy chọn & Quy tắc Badge

- **Icon ngày/đêm & Hàng Mọc/Lặn:**
  - `is_day` (hiện tại/giờ) và `sunrise`/`sunset` (ngày) lấy trực tiếp trong request Forecast theo **ngày và múi giờ địa điểm dự báo**, độc lập với chế độ sáng/tối bạn chọn.
  - Ban đêm WMO 0–1 dùng `moon`, WMO 2 dùng `partly_night`. Ô tổng hợp ngày trong tuần giữ biểu tượng đại diện ban ngày.
  - Popup hiện hàng ổn định (ví dụ `Mọc 06:15 · Lặn 17:32`), tự fallback sang `renderer.sun_times` có cache nếu API thiếu trường. Phân biệt rõ số `0` hợp lệ với thiếu dữ liệu.
- **Tải song song (`max_workers=3`):** Gọi đồng thời Forecast + Air Quality (2 request mặc định) và thêm tối đa 1 request WAQI nếu bật, có timeout kết nối (`4s`), đọc (`6–8s`) và hạn chờ tổng (`10s`). Một nguồn chậm/lỗi không làm mất dữ liệu hợp lệ của nguồn khác, và kết quả cũ sau khi đổi nơi/token/tắt WAQI bị bỏ qua.
- **Token WAQI & Windows DPAPI:**
  - **Open-Meteo CAMS** luôn là mặc định. Tab **Thời tiết & Hệ thống** có ô token bị che, nút **`(i)`** và nút **Xóa**.
  - Ưu tiên lưu mã hóa bằng **Windows DPAPI** (`%LOCALAPPDATA%\desk-widget\.waqi_secret.bin`), hoặc **chỉ trong phiên** (ghi rõ trên giao diện) khi DPAPI chưa khả dụng. Không bao giờ ghi rõ `waqi_token` vào `config.json` hoặc `config.example.json`. Xóa token sẽ ngừng dùng dữ liệu WAQI ngay.
- **Ngưỡng độ cũ WAQI & Ghi nguồn thực tế (Không bịa `%` chính xác):**
  - Số liệu trạm cũ hơn **`3,0 giờ`** (hoặc lệch tương lai `>15 phút`) bị từ chối.
  - Không gán phần trăm độ chính xác khi thiếu bằng chứng. Khi dùng WAQI, ghi rõ `WAQI`, cơ quan cung cấp, tên trạm, thời điểm đo và khoảng cách `haversine_km` (không cam kết "trạm gần nhất"). Mặc định ghi `Open-Meteo CAMS (lưới ~11 km / ~40 km)` kèm khoảng cách. Chuỗi giờ/dự báo giữ theo CAMS, không đổi AQI trạm thành µg/m³.
- **Badge ưu tiên duy nhất (AQI / UV):**
  - Hiện tối đa **1 badge** khi `US AQI ≥ 101` hoặc `UV ≥ 6,0`. Nếu cả hai cùng vượt ngưỡng, đếm số mốc đạt được: **US AQI (`101, 151, 201, 301`)** so với **UV (`6, 8, 11`)**. Điểm cao hơn thắng; **hòa chọn AQI** (ví dụ AQI `135` [1] & UV `8,2` [2] → **UV**; AQI `165` [2] & UV `8,2` [2] → **AQI**). Popup vẫn giữ cả hai cảnh báo. Bấm badge mở thẳng hôm nay tại `us_aqi` hoặc `uv` (`initial_metric`).
- Bấm dòng nhiệt độ cạnh **`HỆ THỐNG`** để đổi nhanh **`°C` ↔ `°F`**.

### 4. Lịch âm Việt Nam, ID & Màu lịch bền vững

- **Thuật toán & Phạm vi (`lunar_vi.py`):**
  - Triển khai thuần Python theo quy tắc thiên văn **Hồ Ngọc Đức** (*dựa trên Jean Meeus, Astronomical Algorithms*) cố định theo **UTC+7 (kinh tuyến Hà Nội)** dù đang xem lịch ở múi giờ khác.
  - Phạm vi mục tiêu: **1800–2199** (ngoài phạm vi vẫn hiển thị ngày dương và sự kiện bình thường).
  - **Mức bao phủ kiểm chứng:** Đã đối chiếu 18 ngày Tết Nguyên Đán tham chiếu (1800–2100, gồm các năm lệch VN/TQ do UTC+7 như 1985, 2007, 2030), tháng nhuận (gồm năm 1984 không nhuận theo UTC+7 và các năm 2020/2023/2025/2028/2033), tháng 29/30 ngày, biên năm và ngoài phạm vi.
  - **Lưu ý trước 1968:** Lịch chính thức trước 1968 đôi khi dùng kinh tuyến khác (như UTC+8), nên có thể lệch 1 ngày nếu điểm sóc/trung khí rơi vào khoảng 23:00–24:00 UTC+7.
- **Hiển thị & Quy tắc lễ:**
  - Lưới tháng **chỉ hiện số ngày dương**. Popup ngày (`DialogPalette`) hiện Dương lịch + Âm lịch Việt Nam, tháng nhuận, Can Chi năm/ngày và lễ: *Tết Nguyên Đán* (1/1), *Rằm tháng Giêng* (15/1), *Giỗ Tổ Hùng Vương* (10/3), *Phật Đản* (15/4), *Đoan Ngọ* (5/5), *Vu Lan* (15/7), *Trung Thu* (15/8), *Ông Công Ông Táo* (23/12), cùng *Mùng 1* / *Rằm*. Tên lễ cụ thể ưu tiên hơn *Mùng 1*/*Rằm*. **Tháng nhuận chỉ hiện *Mùng 1* và *Rằm*.**
- **ID bền vững, Màu `#RRGGBB` & Quy tắc 3 chấm:**
  - Gắn `id` và màu `#RRGGBB` cho từng nguồn lịch (Nhắc riêng dùng `id="local"` và `local_calendar_color`). Đọc được cấu hình cũ (`ical_urls`, thiếu ID/màu). Đổi tên, trùng tên, đổi ngôn ngữ hoặc đổi chủ đề vẫn giữ nguyên màu.
  - Ô ngày hiển thị tối đa **3 chấm tròn không viền** của 3 nguồn khác nhau đang bật (theo thứ tự cấu hình rồi đến Nhắc riêng) với tự cân bằng tương phản trên cả 6 giao diện (gồm **`Aqua Splash` `#85CED1`** và ảnh nền tùy chỉnh). **Xuất ESL giữ bảng 3 màu**.
- **Popup ngày & Chống nhắc trùng:** Nâng cấp `DialogPalette` và nút pill **`+ Thêm nhắc`** dùng chung luồng lưu (không vẽ lại 2 lần, Hủy không đổi dữ liệu). Nhắc chung `.ics` không báo trùng sự kiện cá nhân đã có quy tắc riêng hoặc đã tắt thông báo.

### 5. Giám sát hệ thống, Tốc độ mạng & Biểu đồ 60 giây

- **Thẻ `HỆ THỐNG` 4 dòng (`RAM / CPU / GPU / NET`)** vẫn dùng vá cục bộ nhẹ (`patch_widget_system_stats`).
- **Nhiệt độ PDH nội tiến trình & tốc độ mạng không subprocess (`system_client.py`):**
  - Đọc vùng nhiệt qua **Windows PDH (`pdh.dll` qua `ctypes`, `PdhAddEnglishCounterW`)** ~0,25 ms/lần, không spawn subprocess hay rò handle (`typeperf` chỉ làm dự phòng giới hạn 60s nếu PDH lỗi).
  - Dùng `psutil.net_io_counters()` + `time.monotonic()`, đo **tổng lưu lượng máy** (không suy ra theo từng app), đơn vị **SI thập phân** (`KB/s = 1.000 B/s`, tự đổi `MB/s`). Dưới **`1 KB/s`** hiển thị `0` đồng bộ với `_stats_sig` (giữ giá trị gốc để tính toán). Xử lý an toàn lần đo đầu, bộ đếm giảm, thiếu card mạng, khoảng thời gian lỗi và sau khi máy thức dậy.
- **Một nguồn lấy mẫu & Biểu đồ 60s (`system_chart.py`):** `deque` giới hạn 60 giây (~30 mẫu ở chu kỳ 2s). Cả 4 popup dùng `DialogPalette`; nút **`Biểu đồ 60s`** ẩn mặc định. Khi mở sẽ vẽ **2×** mượt chuyển sắc, **chỉ cập nhật biểu đồ mỗi 2 giây** (không quét lại tiến trình), hiện hiện tại/trung bình/đỉnh, phân biệt 2 đường mạng bằng màu & nhãn và **không bịa dữ liệu** cho GPU thiếu hoặc khoảng trống chưa đo.
- **Khác biệt phần cứng:** Windows NVIDIA dùng `nvml.dll` (dự phòng `nvidia-smi` giới hạn 15s); Intel/AMD iGPU có thể giữ `0%` GPU/VRAM. `svchost.exe (N)` và `MemCompression` là cơ chế bình thường của Windows.

### 6. Khóa vị trí & Bám cạnh đa màn hình

- **`lock_position` (mặc định `false`):** Bật/tắt từ Khay hệ thống, menu chuột phải hoặc Cài đặt; áp dụng và lưu **ngay**, đồng bộ dấu tick mọi nơi (kể cả khi Cài đặt đang mở). **Hủy** các chỉnh sửa khác không đảo khóa. Chỉ chặn kéo di chuyển, giữ nguyên nhấn đúp, chuột phải và vùng bấm.
- **`edge_snap` (mặc định `true`, áp dụng khi Lưu):** Hút cạnh/góc trong **`16 px`** theo `rcWork` (Win32 `ctypes` `MonitorFromWindow` / `GetMonitorInfoW`), hỗ trợ kéo qua màn hình, tọa độ âm, khác DPI và taskbar mọi cạnh. Khởi động/đổi cỡ/tháo màn hình luôn đưa cửa sổ về vùng nhìn thấy kể cả khi đang khóa.

### 7. Khay hệ thống Windows, Chế độ ẩn & Vòng đời an toàn

- **Windows Win32 (`tray_manager.py`):** `ctypes` `Shell_NotifyIconW`, `CreatePopupMenu`, `TrackPopupMenu`, luồng thông điệp riêng với cửa sổ ẩn cấp cao nhất nhận **`TaskbarCreated`** tự đăng ký lại icon. Lệnh đưa qua hàng đợi về luồng Tk (`root.after`). Nếu `tray_lost`, tự khôi phục cửa sổ. Mọi handle Win32 (`HMENU`, `HICON` tự cấp, `HWND`, class) đều được giải phóng khi thoát.
- **Menu & Ẩn:** Menu Việt/Anh (`Hiện/Ẩn widget`, `Làm mới ngay`, `Cài đặt`, `Khóa vị trí`, `Thoát`). Bấm trái icon khay để ẩn/hiện nhanh. **Ẩn** chặn cả vá cục bộ lẫn vẽ toàn bộ mặt widget (**0 lượt vẽ khi ẩn**), vẫn giữ nhắc lịch, báo lại và làm mới nền. Khi hiện lại đặt lại mốc đo, đánh dấu khoảng trống và vẽ mới 1 lần.
- **Thay thế đơn tiến trình an toàn:** Xác minh đúng đường dẫn script/EXE, PID và thời điểm tạo trước khi yêu cầu tự thoát — không dừng nhầm tiến trình chứa chuỗi con `widget.py` hoặc `desk-widget`.

### 8. Lưu trữ, Riêng tư & Bản quyền

- **Xác minh trên Windows 10/11:** Bộ test tự động, kiểm tra DPI 125%, khay Win32 (`Shell_NotifyIconW` + `TaskbarCreated`/`tray_lost`), DPAPI, bám cạnh đa màn hình `rcWork` và đóng gói `.exe` PyInstaller.
- **Nơi lưu dữ liệu:** `%APPDATA%\desk-widget`. Token WAQI tùy chọn lưu tại `%LOCALAPPDATA%\desk-widget\.waqi_secret.bin` (Windows DPAPI). Không cần đăng nhập.
- **Cảnh báo OS lần đầu:** Windows SmartScreen (**More info → Run anyway**).
- **Bản quyền:** **MIT License** — **`Copyright (c) 2026 hhuuphucc`**.
