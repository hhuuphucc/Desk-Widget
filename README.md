# Desk Widget

**English** · [Tiếng Việt](#tiếng-việt) · [Important Notes (`INFO.md`)](INFO.md) · *"A small, open-source passion project built for fun and non-commercial use."*

> ### Download & Run — No Git or Python Required / Tải về chạy ngay (Không cần Git hay Python)
> - **All Releases:** [**GitHub Releases (Latest)**](https://github.com/hhuuphucc/Desk-Widget/releases/latest)
> - **Windows 10/11 (`.exe`):** [**Download `desk-widget-windows-x64.exe`**](https://github.com/hhuuphucc/Desk-Widget/releases/latest/download/desk-widget-windows-x64.exe) *(First run SmartScreen: **More info → Run anyway**)*
> - **Uninstall Commands (Windows):** [**Download `UNINSTALL.txt`**](https://github.com/hhuuphucc/Desk-Widget/releases/latest/download/UNINSTALL.txt) *(or see [Complete Uninstall](#complete-uninstall-remove-100-of-app-downloaded-files--local-data))*
> - **Notes & Troubleshooting:** Read [**`INFO.md`**](INFO.md) for IP geolocation/VPN exceptions, WAQI token storage, lunar calendar scope/caveats, network speed sampling, lock/snap behavior, and Windows runtime notes.

---

## English

A lightweight E-Ink-inspired desktop widget for **Windows 10/11** built with Python (`Tkinter` + `Pillow`). Refreshes in the background every **60 seconds**, automatically syncs location, weather, and calendar timezone via IP, and supports **English / Vietnamese** and **`°C` / `°F`**.

### Key Features

- **6 Visual Styles & Auto Light/Dark Themes (Instant In-Place Preview):**
  - **Aqua Splash (`aqua`):** Glacial-aqua rounded Bento glass cards built around **PANTONE 14-4812 TCX (`#85CED1`)**.
  - **Pixel (`pixel`):** Soft pastel Material 3 Bento cards.
  - **Xiaomi HyperOS (`xiaomi`):** Crisp HyperOS glass layout.
  - **Ocean Calm / Mist Blue (`botanical`):** Soothing mist-blue soft paper palette with clean column spacing and circular logo / background support.
  - **Paper Serif (`serif`):** Textured cold-pressed paper card with `Palatino Linotype Bold` headings + `Segoe UI` body text.
  - **Sans E-Ink (`sans`):** Minimal high-contrast 3-color E-Ink style (`Segoe UI`, Black / White / Red).
  - **Theme Modes:** `auto` (automatically switches Light/Dark based on local sunrise & sunset at your configured location and timezone, including seasonal DST changes), `system` (follow Windows Light or Dark appearance automatically), `light`, or `dark`. Switching style or theme updates **both the desktop widget and the Settings window immediately in-place** without flickering or reopening.
- **Multi-Source Calendar, Stable Colors & Vietnamese Lunar Calendar:**
  - Manage multiple independent `.ics` calendars with **stable source IDs** and custom **`#RRGGBB` colors** (plus `local_calendar_color` for personal reminders). Colors stay attached across renames, duplicate calendar names, language switches, and theme changes; legacy configs without IDs/colors migrate automatically.
  - Automatically updates calendar & header clock timezone based on IP location when travelling abroad (when IP geolocation is enabled), with automatic seasonal Daylight Saving Time (DST) handling.
  - **1-Month Solar Grid with Multi-Source Dots:** The month grid displays **Solar dates only** with up to **3 distinct borderless circular dots** representing up to 3 enabled calendar sources (in config order, then personal reminders). Desktop renders auto-contrasted chosen colors; ESL export keeps the strict 3-color E-Ink palette.
  - **Vietnamese Lunar Calendar (Hồ Ngọc Đức, UTC+7):** Clicking any date opens the upgraded **`DialogPalette` Day Detail popup** showing Solar date, Vietnamese Lunar date (day/month/year + leap-month marker), Can Chi (year/day), and major holidays (*Tết Nguyên Đán* 1/1, *Rằm tháng Giêng* 15/1, *Giỗ Tổ Hùng Vương* 10/3, *Phật Đản* 15/4, *Đoan Ngọ* 5/5, *Vu Lan* 15/7, *Trung Thu* 15/8, *Ông Công Ông Táo* 23/12, plus *Mùng 1* / *Rằm*; leap months show only *Mùng 1* / *Rằm*). Target range is **1800–2199** (see [`INFO.md`](INFO.md) for verified sample coverage and the pre-1968 UTC+8 meridian caveat).
  - **Upgraded Day Detail & Pill `+ Add reminder`:** Lists all sources with color dots and 1-click launch buttons (`Zoom`, `Discord`, `Google Meet`, `Teams`, `Zalo`, `Telegram`, `Messenger`, `Slack`, `Google Docs/Sheets/Slides/Drive`, `Notion`, `Figma`, `GitHub`, `YouTube`, `Google Maps`, etc.). Personal events support **All-day / Timed**, recurrence, **Location + `Maps`**, and flexible alerts (**Snooze 5m**) with automatic duplicate-reminder suppression so ICS sync never double-alerts personal entries.
- **Day/Night Weather, Parallel Fetch, Optional WAQI & Prioritized Alert Badges:**
  - Auto-detects location & timezone via IP or allows manual city lookup / coordinates / timezone. Instant **`°C` ↔ `°F`** switching.
  - **Day/Night Icons & Sunrise/Sunset Row:** Fetches `is_day` (current/hourly) and `sunrise`/`sunset` (daily) directly from Open-Meteo Forecast in the location's timezone, independent of your UI light/dark theme. Nighttime WMO 0–1 renders `moon` and WMO 2 renders `partly_night` on the widget face, popup hero icon, and hourly strip. Weather popup displays a dedicated sunrise/sunset row (`Rise 06:15 · Set 17:32`), falling back to cached `renderer.sun_times` if API fields are missing.
  - **Parallel Fetch (`max_workers=3`):** Fetches Forecast + Air Quality (2 default requests) plus optional WAQI (at most 1 extra request) concurrently with separate connect/read/overall timeouts so one slow source never discards valid data from another, and stale responses after config changes are dropped.
  - **Optional WAQI Station Token (Windows DPAPI):** Open-Meteo **CAMS** is the default. In **Settings → Weather & System**, you can optionally enter a masked WAQI token with **`(i)`** info and **Clear**. Tokens are stored encrypted via **Windows DPAPI** (`%LOCALAPPDATA%\desk-widget\.waqi_secret.bin`), with a clearly indicated **session-only fallback** if DPAPI is unavailable. `waqi_token` is **never** written in plaintext to `config.json` or `config.example.json`. Readings older than `3.0 h` (or `>15 min` ahead) are rejected as stale; clearing the token immediately stops using WAQI data.
  - **Factual Attribution (No Fabricated `%` Accuracy):** Clearly labels `Open-Meteo CAMS (~11 km / ~40 km grid)` + grid distance, or `WAQI` + agency + station name + timestamp + `haversine_km` distance when valid station data is active. Hourly series & forecasts stay CAMS-sourced without inventing station pollutant concentrations.
  - **Interactive 24h Charts (8 Metrics) & Prioritized AQI/UV Badge:** Shows at most **one** face badge when `US AQI ≥ 101` or `UV ≥ 6.0`. When both cross thresholds, priority uses threshold-tier count (`AQI: 101/151/201/301` vs `UV: 6/8/11`; tie → AQI — e.g., AQI `135` & UV `8.2` shows **UV**, AQI `165` & UV `8.2` shows **AQI**), while both alerts stay in the popup. Clicking the badge jumps straight to today's `us_aqi` or `uv` metric via `initial_metric`.
- **Real-Time System Monitor, Network Speed & 60s Sparkline:**
  - **4-Row `SYSTEM` Card (`RAM / CPU / GPU / NET`):** Keeps the temperature readout clickable for `°C` ↔ `°F` and ultra-light partial repainting (`patch_widget_system_stats`).
  - **Zero-Subprocess Thermal & Network Sampling:** Reads CPU/system thermal zone temperature in-process via Windows **PDH (`pdh.dll`)** (~0.25 ms, zero subprocess churn) and network throughput via `psutil.net_io_counters()` + `time.monotonic()` to measure **total machine traffic** (not per-app usage). Displays decimal SI units (`KB/s = 1,000 B/s`, auto-scaling to `MB/s`), clamping `< 1 KB/s → 0` for clean display and repaint signature consistency while preserving raw values for calculation.
  - **Single Periodic Sampler & 60s History:** One periodic sampler maintains a bounded 60-second `deque` shared by the widget face and popups.
  - **Upgraded Popups & On-Demand `60s Chart`:** All 4 popups (`RAM`, `CPU`, `GPU`, `NET`) use `DialogPalette`. Clicking **`60s Chart`** next to **Refresh** expands a 2× supersampled smooth gradient sparkline refreshed every **2 seconds** (chart only — does not re-scan processes). The chart is **hidden by default**, expands cleanly within the monitor work area, distinguishes download/upload curves by color & label, and renders honest gaps / missing-GPU notices without fabricating data.
- **Lock Position & Multi-Monitor Edge Snap:**
  - **`lock_position` (default `false`):** Toggle immediately from the **System Tray**, **right-click menu**, or **Settings → Weather & System** — synced across all controls and persisted right away (cancelling other Settings edits does **not** revert lock state). Locks drag-repositioning while keeping double-click Settings, right-click, and all interactive hit regions active.
  - **`edge_snap` (default `true`, applies on Save):** Snaps to monitor work-area edges/corners (`rcWork` via Win32 `ctypes` `MonitorFromWindow` / `GetMonitorInfoW`) within **`16 px`**, supporting multi-monitor layouts, negative coordinates, mixed DPI, and taskbars on any edge. Startup, resize, and monitor-disconnect events clamp the widget back inside visible space even when locked or when snapping is disabled.
- **Windows System Tray & Low-Idle Hidden Mode:**
  - **Native Win32 Tray:** Uses `ctypes` (`Shell_NotifyIconW`, `CreatePopupMenu`, `TrackPopupMenu`) on a dedicated message thread with a hidden top-level window listening for **`TaskbarCreated`** to automatically re-register the icon after Explorer restarts. If icon registration fails (`tray_lost`), the widget auto-restores so you are never locked out.
  - **Bilingual Tray Menu:** `Show / Hide widget`, `Refresh now`, `Settings`, `Lock position` (checkmark), and `Quit`. Left-clicking the tray icon quickly toggles visibility.
  - **Hide vs Send-to-Back:** **Hide** withdraws the window cleanly and pauses **all** widget face repaints (full and partial — **0 repaints while hidden**) while reminders, snooze, and background data refreshes stay active. Restoring resets system sampling baselines, marks a chart gap, and performs one clean redraw. **Settings** can still be opened while hidden.

---

### Requirements

- **OS:** Windows 10 / Windows 11.
- **Python (when running from source):** Python 3.10+ (check **Add Python to PATH** during installation).
- **Dependencies:** Listed in [requirements.txt](requirements.txt) (`Pillow`, `requests`, `python-dateutil`, `psutil`).

---

### Installation & Launch

#### Option A: Standalone Windows Executable (Download & Run — No Python Required)
- Download the pre-built release from [**GitHub Releases**](https://github.com/hhuuphucc/Desk-Widget/releases/latest) (built automatically via [`.github/workflows/release.yml`](.github/workflows/release.yml)):
  - Double-click `desk-widget-windows-x64.exe`.
  - *First-run notice:* Since the app is not commercially code-signed yet, **Windows SmartScreen** may appear — click **More info → Run anyway**.
- Or package it yourself on Windows:
  ```powershell
  pip install -r requirements.txt pyinstaller
  python build_app.py --public
  ```
  Outputs `dist/desk-widget.exe`. Personal configs and custom logos are saved automatically in `%APPDATA%\desk-widget`. `--public` excludes personal asset files (`emblem_*`, `custom_*`, `config.json`, `session.json`, `.waqi_secret.bin`, `*.ics`, `widget.pid`) from the staged bundle.

#### Option B: Run from Source (Windows)
```powershell
git clone https://github.com/hhuuphucc/Desk-Widget.git desk-widget
cd desk-widget
pip install -r requirements.txt
copy config.example.json config.json
```
- **Background launch (recommended, no console window):** Double-click `start_widget.vbs`.
- **Console launch (with logs):** Double-click `run_widget.bat` or run `python widget.py`.

*(Single-instance mode: launching again verifies exact script/EXE path, PID, and creation time before asking the older instance to exit gracefully — it will never kill unrelated processes just because their name contains `widget.py` or `desk-widget`.)*

---

### Setup & Customization

Double-click any empty area on the widget (or **Right-click / Tray → `Settings...`**):

1. **Header Title & Alignment:** Set any display title and align **Left / Center / Right**.
2. **Add Google Calendar Links & Colors:**
   - Open [Google Calendar](https://calendar.google.com) → **Settings** → pick your calendar → scroll to **Integrate calendar**.
   - Click the eye icon or Copy button on **Secret address in iCal format** (avoid masked `••••` bullets).
   - Click **`+ Add calendar`** in the **Calendars** tab, enter a name, pick a `#RRGGBB` color swatch (plus a separate color for personal reminders), paste the URL, then click **Save & Refresh**.
3. **Weather, Optional WAQI, Lock & Edge Snap:**
   - Auto-location & IP timezone sync is enabled by default; uncheck to unlock `City`, `Find coordinates`, `Lat/Lon`, and the scrollable **34-zone world timezone** picker.
   - Optionally enter a **WAQI** token in the masked field (see **`(i)`** info for Windows DPAPI / session-only storage notes; click **Clear** to remove and revert immediately to Open-Meteo CAMS).
   - Toggle **Lock position** (effective immediately & synced with tray/right-click menu) and **Edge snap (16 px)** (applied on **Save**).
4. **In Settings (`5` Tabs) vs Quick Menus:**
   - **Settings (`5` Tabs):** `Appearance`, `Title, Logo & Bg`, `Calendars`, `Weather & System`, and `About`.
   - **Right-Click Menu / System Tray:** `Show/Hide widget` (tray), `Refresh now`, `Settings...`, `Lock position` (checkmark), `Check for updates (v2.0.0)...`, and `Quit`.

### Quick Interactions

| Action | Behavior |
|---|---|
| **Drag & Drop** | Reposition widget with optional `16 px` multi-monitor edge snap (blocked while locked) |
| **Click calendar day** | Open upgraded Day Detail popup (Solar + Vietnamese Lunar, Can Chi, holidays, source color dots, pill `+ Add reminder`) |
| **Click `TODAY` / `Upcoming` event row** | View full event title and details when truncated |
| **Click colored pill (`Open Zoom`, `Open Meet`...)** | Launch meeting link or document directly |
| **Click weather summary or day (`Mon..Sun`)** | Open interactive 24h weather & AQI chart popup (8 metrics + sunrise/sunset row) |
| **Click AQI / UV badge** | Jump directly to today's `us_aqi` or `uv` chart tab |
| **Click temperature next to `SYSTEM`** | Toggle `°C` ↔ `°F` immediately |
| **Click `RAM` / `CPU` / `GPU` / `NET` row** | Open detail popup (processes + **`60s Chart`** toggle) |
| **Left-click Windows tray icon** | Quickly toggle Hide / Show widget |
| **Press `Esc`** | Close active popup |
| **Double-click** (empty space) | Open Settings |
| **Right-click** | Open quick context menu |

### Project Structure

```text
desk-widget/
├── INFO.md              # User guide, platform notes & caveats
├── widget.py            # Tkinter UI, interactions, 5-tab Settings, reminders & auto-start
├── modern_ui.py         # DialogPalette, anti-aliased controls, resize handles, dropdowns & live retheming
├── renderer.py          # Pillow HiDPI renderer (6 Light/Dark styles, solar grid, 4-row SYSTEM, badge)
├── lunar_vi.py          # Pure-Python Vietnamese lunar calendar (Hồ Ngọc Đức, UTC+7, 1800–2199)
├── calendar_client.py   # .ics / embed URL fetcher, stable IDs/colors, dedup & meeting-link detector
├── weather_client.py    # Open-Meteo parallel fetch, optional WAQI (DPAPI), badge priority & IP geo
├── weather_chart.py     # HiDPI 24h spline chart renderer, day/night icons, UV & factual AQI advisories
├── system_client.py     # RAM/CPU/GPU + in-process PDH thermal + psutil net speed & 60s sampler deque
├── system_chart.py      # 2× supersampled 60s smooth gradient sparkline renderer (RAM/CPU/GPU/NET)
├── tray_manager.py      # Win32 ctypes tray (TaskbarCreated) & rcWork multi-monitor snap
├── updater.py           # App copyright metadata, GitHub Releases checker & Windows asset selector
├── build_app.py         # PyInstaller standalone packaging script (.exe, hardened --public)
├── config.example.json  # Public config template (no waqi_token, no personal data)
├── requirements.txt     # Python package dependencies
├── start_widget.vbs     # Silent background launcher for Windows
├── run_widget.bat       # Console launcher for Windows debugging
├── UNINSTALL.txt        # Safe copy-paste Windows uninstall commands (exact process matching)
├── test_widget.py       # Core automated unit tests
├── test_upgrade_*.py    # Upgrade test suites (weather, cal_lunar, sys_net, tray, renderer, charts, integration)
└── assets/              # Optional local visual assets (personal files excluded from Git & --public builds)
```

### Complete Uninstall (Remove 100% of App, Downloaded Files & Local Data)

`desk-widget` does not modify the Windows Registry or install background system services. You can also download [`UNINSTALL.txt`](UNINSTALL.txt) from [GitHub Releases](https://github.com/hhuuphucc/Desk-Widget/releases/latest). To remove it completely without risking unrelated Python processes:

1. **Quit & Turn off Auto-Start:** Right-click the widget → **Settings...** → uncheck **Auto-start** → **Save**, then **Quit** *(or run the exact commands below)*.
2. **Windows (`.exe` or Source) — PowerShell:**
   ```powershell
   Get-CimInstance Win32_Process -Filter "Name='desk-widget.exe'" -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
   Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -match '(?i)(?:^|\s)(?:"(?:[^"]*\\)?widget\.py"|(?:[^\s"]*\\)?widget\.py)(?:\s|$)' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
   Remove-Item "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup\desk-widget.lnk" -Force -ErrorAction SilentlyContinue
   Remove-Item (Join-Path ([Environment]::GetFolderPath('Desktop')) 'desk-widget.lnk') -Force -ErrorAction SilentlyContinue
   Remove-Item "$env:APPDATA\desk-widget" -Recurse -Force -ErrorAction SilentlyContinue
   Remove-Item "$env:LOCALAPPDATA\desk-widget\.waqi_secret.bin" -Force -ErrorAction SilentlyContinue
   Remove-Item "$env:LOCALAPPDATA\desk-widget" -Force -ErrorAction SilentlyContinue
   Remove-Item (Join-Path $HOME 'Downloads\desk-widget*.exe') -Force -ErrorAction SilentlyContinue
   Remove-Item (Join-Path ([Environment]::GetFolderPath('Desktop')) 'desk-widget*.exe') -Force -ErrorAction SilentlyContinue
   ```
   *(CMD commands are listed in [`UNINSTALL.txt`](UNINSTALL.txt). Delete your cloned source folder if running from source.)*

### Unit Tests

```powershell
python -m unittest discover -s . -p "test*.py" -v
```

---

## Tiếng Việt

[English](#english) · **Tiếng Việt** · [Lưu ý & Hướng dẫn chi tiết (`INFO.md`)](INFO.md#tiếng-việt)

> **Tải về chạy ngay (Không cần cài Git hay Python):**
> - **Trang phát hành:** [**GitHub Releases (Bản mới nhất)**](https://github.com/hhuuphucc/Desk-Widget/releases/latest)
> - **Windows 10/11 (`.exe`):** [**Tải `desk-widget-windows-x64.exe`**](https://github.com/hhuuphucc/Desk-Widget/releases/latest/download/desk-widget-windows-x64.exe) *(Lần đầu nếu SmartScreen hỏi: **More info → Run anyway**)*
> - **Lệnh gỡ cài đặt sạch (Windows):** [**Tải `UNINSTALL.txt`**](https://github.com/hhuuphucc/Desk-Widget/releases/latest/download/UNINSTALL.txt) *(hoặc xem mục [Gỡ bỏ hoàn toàn](#gỡ-bỏ-hoàn-toàn-ứng-dụng-xóa-sạch-app-đã-tải--dữ-liệu-khi-không-dùng-nữa))*
> - **Lưu ý quan trọng khi dùng:** Xem file [**`INFO.md`**](INFO.md#tiếng-việt) để biết chi tiết về định vị IP/VPN, kho lưu token WAQI DPAPI, phạm vi lịch âm Hồ Ngọc Đức, đo tốc độ mạng, khóa/bám cạnh và lưu ý vận hành trên Windows.

Widget để bàn nhỏ gọn cho **Windows 10/11** (`Tkinter` + `Pillow`), hỗ trợ **6 phong cách giao diện Light/Dark đồng bộ** (**`Aqua Splash` (`aqua`, PANTONE 14-4812 TCX `#85CED1`)**, `Pixel`, `Xiaomi HyperOS`, `Ocean Calm / Mist Blue`, `Paper Serif`, `Sans`). Tự động làm mới mỗi **60 giây** ở luồng nền, tự đồng bộ múi giờ theo IP và hỗ trợ **Tiếng Việt / English** cùng **`°C` / `°F`**.

### Tính năng chính

- **6 phong cách giao diện & chế độ Sáng/Tối (Đổi màu trực tiếp tức thì):**
  - **Aqua Splash (`aqua`):** Bento kính tông xanh aqua băng dịu mắt theo màu chuẩn **PANTONE 14-4812 TCX (`#85CED1`)**.
  - **Pixel (`pixel`)**, **Xiaomi HyperOS (`xiaomi`)**, **Ocean Calm / Mist Blue (`botanical`)**, **Paper Serif (`serif`)** (`Palatino Linotype Bold` + `Segoe UI`), và **Sans E-Ink (`sans`)** (3 màu Đen – Trắng – Đỏ).
  - **Chế độ màu:** `auto` (theo giờ mặt trời mọc/lặn tại vị trí & múi giờ cài đặt, tự theo DST), `system` (theo giao diện Sáng/Tối Windows), `light`, hoặc `dark`. Đổi trực tiếp cả widget lẫn cửa sổ Cài đặt tại chỗ.
- **Lịch âm Việt Nam, ID/Màu nguồn lịch bền vững & Nhắc nhanh:**
  - **ID bền vững & Màu `#RRGGBB`:** Gắn `id` và màu riêng cho từng lịch `.ics` cùng `local_calendar_color` cho Nhắc riêng. Giữ nguyên màu khi đổi tên lịch, trùng tên lịch, đổi ngôn ngữ hoặc đổi chủ đề; tự đọc cấu hình cũ không có ID/màu.
  - **Lưới tháng dương lịch + Tối đa 3 chấm nguồn không viền:** Lưới tháng **chỉ hiện số ngày dương**, bên dưới hiện tối đa **3 chấm tròn không viền** của 3 nguồn khác nhau đang bật (theo thứ tự cấu hình rồi đến Nhắc riêng) và tự cân bằng tương phản. Giữ màu trên desktop và giữ bảng 3 màu khi xuất ESL.
  - **Âm lịch Việt Nam (Hồ Ngọc Đức, UTC+7):** Popup ngày (nâng cấp sang **`DialogPalette`**) hiển thị cả **Dương lịch và Âm lịch Việt Nam**, đánh dấu tháng nhuận, Can Chi (năm/ngày) và các ngày lễ (*Tết Nguyên Đán* 1/1, *Rằm tháng Giêng* 15/1, *Giỗ Tổ Hùng Vương* 10/3, *Phật Đản* 15/4, *Đoan Ngọ* 5/5, *Vu Lan* 15/7, *Trung Thu* 15/8, *Ông Công Ông Táo* 23/12, *Mùng 1*, *Rằm*; tháng nhuận chỉ hiện *Mùng 1*/*Rằm*). Phạm vi mục tiêu **1800–2199** (xem [`INFO.md`](INFO.md#tiếng-việt) về mẫu kiểm chứng và lưu ý trước năm 1968).
  - **Popup chi tiết nâng cấp & nút pill `+ Thêm nhắc`:** Liệt kê đủ nguồn, chấm màu, nút mở nhanh ứng dụng họp/tài liệu (`Zoom`, `Meet`, `Teams`, `Discord`, `Zalo`, `Telegram`, `Maps`...), hỗ trợ lặp lại, **Nhắc lại 5 phút** và chống báo trùng sự kiện cá nhân từ ICS.
- **Thời tiết Ngày/Đêm, Tải song song, WAQI tùy chọn & Badge ưu tiên:**
  - **Icon ngày/đêm & hàng Mọc/Lặn:** Lấy `is_day` (hiện tại/giờ) và `sunrise`/`sunset` (ngày) trong request Forecast theo múi giờ địa điểm (độc lập giao diện sáng/tối). Ban đêm WMO 0–1 vẽ `moon`, WMO 2 vẽ `partly_night`. Popup hiển thị hàng ổn định (`Mọc 06:15 · Lặn 17:32`), tự fallback sang `renderer.sun_times` có cache nếu API thiếu trường.
  - **Tải song song (`max_workers=3`):** Gọi đồng thời Forecast + Air Quality (2 request mặc định) và thêm tối đa 1 request WAQI khi bật, có timeout kết nối/đọc/tổng riêng và loại bỏ kết quả cũ sau khi đổi cấu hình.
  - **WAQI tùy chọn (Windows DPAPI):** Mặc định dùng **Open-Meteo CAMS**. Trong tab **Thời tiết & Hệ thống** có ô nhập token bị che, nút **`(i)`** và nút **Xóa**. Lưu mã hóa bằng **Windows DPAPI** (`%LOCALAPPDATA%\desk-widget\.waqi_secret.bin`), fallback **chỉ trong phiên** khi DPAPI chưa khả dụng — **không bao giờ** ghi rõ `waqi_token` vào `config.json` hoặc `config.example.json`. Dữ liệu trạm cũ quá `3,0 giờ` (hoặc lệch tương lai `>15 phút`) bị từ chối.
  - **Ghi nguồn thực tế (Không gán `%` độ chính xác thiếu căn cứ):** Ghi rõ `Open-Meteo CAMS (~11 km / ~40 km)` hoặc `WAQI` + cơ quan cung cấp + tên trạm + giờ đo + khoảng cách `haversine_km`. Chuỗi giờ và dự báo luôn giữ theo CAMS.
  - **Badge ưu tiên & Biểu đồ 24h (8 mục):** Hiện tối đa 1 badge khi `US AQI ≥ 101` hoặc `UV ≥ 6,0`. Khi cả hai cùng vượt ngưỡng, đếm số mốc đạt được (`AQI: 101/151/201/301`, `UV: 6/8/11`; hòa → chọn AQI — ví dụ AQI `135` & UV `8,2` chọn **UV**; AQI `165` & UV `8,2` chọn **AQI**). Bấm badge mở thẳng hôm nay tại `us_aqi` hoặc `uv` (`initial_metric`).
- **Giám sát nhiệt độ PDH, Tốc độ mạng không subprocess & Biểu đồ 60 giây:**
  - **Thẻ `HỆ THỐNG` 4 dòng (`RAM / CPU / GPU / NET`):** Giữ vùng bấm đổi `°C` ↔ `°F` và cơ chế vá cục bộ nhẹ (`patch_widget_system_stats`).
  - **Đo nhiệt độ nội tiến trình Windows PDH (`pdh.dll`) & tốc độ mạng `psutil.net_io_counters()` + `time.monotonic()`:** Không chạy subprocess nền, không rò handle, đo tổng lưu lượng toàn máy (không tách từng app), đơn vị thập phân SI (`KB/s = 1.000 B/s`, tự đổi `MB/s`), hiển thị `< 1 KB/s → 0` (giữ giá trị gốc để tính toán).
  - **Một nguồn lấy mẫu định kỳ duy nhất** nuôi `deque` 60 giây dùng chung cho mặt widget và popup.
  - **Nút `Biểu đồ 60s`:** Cả 4 popup dùng `DialogPalette`. Biểu đồ **ẩn mặc định**; khi mở sẽ giãn popup trong vùng làm việc, vẽ **2×** mượt chuyển sắc và **chỉ vẽ lại biểu đồ mỗi 2 giây** (không quét lại tiến trình). Hiện rõ khoảng trống/GPU thiếu, không bịa dữ liệu.
- **Khóa vị trí & Bám cạnh đa màn hình:**
  - **`lock_position` (mặc định `false`):** Bật/tắt từ Khay hệ thống, menu chuột phải hoặc Cài đặt — lưu và đồng bộ dấu tick **ngay lập tức** (bấm Hủy các chỉnh sửa khác không đảo khóa). Chỉ chặn kéo di chuyển; giữ nhấn đúp, chuột phải và mọi vùng bấm.
  - **`edge_snap` (mặc định `true`, áp dụng khi Lưu):** Hút vào cạnh/góc `rcWork` (Win32 `ctypes` `MonitorFromWindow` / `GetMonitorInfoW`) trong **`16 px`**, hỗ trợ đa màn hình, tọa độ âm, khác DPI và taskbar mọi cạnh. Khi khởi động, đổi cỡ hoặc tháo màn hình, tự đưa cửa sổ về vùng nhìn thấy kể cả khi đang khóa.
- **Khay hệ thống Windows & Chế độ ẩn 0 repaint:**
  - **Win32 `ctypes`:** (`Shell_NotifyIconW`, `CreatePopupMenu`, `TrackPopupMenu`) trên luồng thông điệp riêng với cửa sổ ẩn cấp cao nhất nhận **`TaskbarCreated`** để tự đăng ký lại icon khi Explorer khởi động lại; nếu mất icon không khôi phục được (`tray_lost`), tự hiện lại cửa sổ.
  - **Menu Việt/Anh:** `Hiện/Ẩn widget`, `Làm mới ngay`, `Cài đặt`, `Khóa vị trí` (dấu tick), `Thoát`. Bấm trái icon khay để ẩn/hiện nhanh.
  - **Ẩn khác với Ẩn ra sau:** Khi **Ẩn**, chặn hoàn toàn cả vá cục bộ lẫn vẽ toàn bộ mặt widget (**0 lượt vẽ khi ẩn**) trong khi nhắc lịch, báo lại và làm mới nền vẫn chạy. Khi hiện lại sẽ đặt lại mốc đo, đánh dấu khoảng trống và vẽ mới 1 lần. Vẫn mở được **Cài đặt** khi đang ẩn.

### Yêu cầu hệ thống

- **Hệ điều hành:** Windows 10 / Windows 11.
- **Python (nếu chạy từ mã nguồn):** Python 3.10+ (tích **Add Python to PATH**).
- **Thư viện:** Xem [requirements.txt](requirements.txt) (`Pillow`, `requests`, `python-dateutil`, `psutil`).

### Hướng dẫn cài đặt & khởi chạy

#### Cách 1: Chạy trực tiếp bản đóng gói sẵn (Không cần cài Python)
- Tải file dựng sẵn tại [**GitHub Releases**](https://github.com/hhuuphucc/Desk-Widget/releases/latest) (build tự động qua [`.github/workflows/release.yml`](.github/workflows/release.yml)):
  - Nhấn đúp `desk-widget-windows-x64.exe` *(lần đầu SmartScreen: **More info → Run anyway**)*.
- Tự đóng gói từ mã nguồn:
  ```powershell
  pip install -r requirements.txt pyinstaller
  python build_app.py --public
  ```
  Cờ `--public` tự loại bỏ `emblem_*`, `custom_*`, `config.json`, `session.json`, `.waqi_secret.bin`, `*.ics`, `widget.pid` khỏi tài nguyên đóng gói. Dữ liệu cá nhân lưu ngoài file chạy tại `%APPDATA%\desk-widget`.

#### Cách 2: Chạy từ mã nguồn trên Windows
```powershell
git clone https://github.com/hhuuphucc/Desk-Widget.git desk-widget
cd desk-widget
pip install -r requirements.txt
copy config.example.json config.json
```
- **Chạy ngầm:** Nhấn đúp `start_widget.vbs`.
- **Chạy kèm log:** Nhấn đúp `run_widget.bat` hoặc `python widget.py`.

*(Đơn tiến trình an toàn: khi mở lại, app xác minh đúng đường dẫn script/EXE, PID và thời điểm tạo trước khi yêu cầu phiên cũ tự thoát — không bao giờ tắt nhầm tiến trình khác chỉ vì trùng chuỗi con.)*

### Thao tác nhanh trên Widget

| Thao tác | Chức năng |
|---|---|
| **Kéo thả** | Di chuyển widget, hỗ trợ hút cạnh `16 px` đa màn hình (chặn khi đang khóa) |
| **Click ô ngày** | Mở popup chi tiết (Dương + Âm lịch Việt Nam, Can Chi, lễ, chấm màu, pill `+ Thêm nhắc`) |
| **Click dòng sự kiện** | Xem đầy đủ tiêu đề & nút mở nhanh app |
| **Click vùng thời tiết / `T2..CN`** | Mở biểu đồ tương tác 24h (8 mục + hàng Mọc/Lặn) |
| **Click badge AQI / UV** | Nhảy thẳng tới mục `us_aqi` hoặc `uv` hôm nay |
| **Click nhiệt độ cạnh `HỆ THỐNG`** | Đổi nhanh `°C` ↔ `°F` |
| **Click thanh `RAM` / `CPU` / `GPU` / `NET`** | Mở popup chi tiết & nút bật/tắt `Biểu đồ 60s` |
| **Bấm trái icon khay (Windows)** | Ẩn / Hiện nhanh widget |
| **Nhấn `Esc`** | Đóng popup |
| **Nhấn đúp** (vùng trống) | Mở Cài đặt |
| **Chuột phải** | Mở menu nhanh |

### Gỡ bỏ hoàn toàn ứng dụng (Xóa sạch app đã tải & dữ liệu khi không dùng nữa)

`desk-widget` **không ghi vào Windows Registry** và không cài dịch vụ nền hệ thống. Bạn cũng có thể tải [`UNINSTALL.txt`](UNINSTALL.txt) từ [GitHub Releases](https://github.com/hhuuphucc/Desk-Widget/releases/latest). Các lệnh dưới đây **chỉ dừng đúng `desk-widget.exe` hoặc `widget.py`** (không đụng `test_widget.py` hay app khác):

1. **Thoát app & Tắt tự khởi động:** Chuột phải → **Cài đặt...** → bỏ tích **Tự mở cùng Windows** → **Lưu**, sau đó **Thoát**.
2. **Windows (`.exe` hoặc mã nguồn) — PowerShell:**
   ```powershell
   Get-CimInstance Win32_Process -Filter "Name='desk-widget.exe'" -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
   Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -match '(?i)(?:^|\s)(?:"(?:[^"]*\\)?widget\.py"|(?:[^\s"]*\\)?widget\.py)(?:\s|$)' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
   Remove-Item "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup\desk-widget.lnk" -Force -ErrorAction SilentlyContinue
   Remove-Item (Join-Path ([Environment]::GetFolderPath('Desktop')) 'desk-widget.lnk') -Force -ErrorAction SilentlyContinue
   Remove-Item "$env:APPDATA\desk-widget" -Recurse -Force -ErrorAction SilentlyContinue
   Remove-Item "$env:LOCALAPPDATA\desk-widget\.waqi_secret.bin" -Force -ErrorAction SilentlyContinue
   Remove-Item "$env:LOCALAPPDATA\desk-widget" -Force -ErrorAction SilentlyContinue
   Remove-Item (Join-Path $HOME 'Downloads\desk-widget*.exe') -Force -ErrorAction SilentlyContinue
   Remove-Item (Join-Path ([Environment]::GetFolderPath('Desktop')) 'desk-widget*.exe') -Force -ErrorAction SilentlyContinue
   ```
   *(Lệnh CMD có sẵn trong [`UNINSTALL.txt`](UNINSTALL.txt). Xóa thêm thư mục mã nguồn nếu chạy từ source.)*

### Kiểm tra hoạt động (Unit Tests)

```powershell
python -m unittest discover -s . -p "test*.py" -v
```
