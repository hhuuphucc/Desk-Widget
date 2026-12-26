"""Real-time Windows CPU, RAM, GPU usage & temperature inspector."""

from __future__ import annotations

import atexit
from collections import deque
import ctypes
from dataclasses import dataclass
import glob
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import psutil

IS_WINDOWS = sys.platform == "win32"

NET_KB_BYTES = 1000.0
NET_MB_BYTES = 1_000_000.0
DEFAULT_HISTORY_WINDOW_SEC = 60.0
DEFAULT_HISTORY_MAXLEN = 300
DEFAULT_MIN_NET_DT_SEC = 0.05
DEFAULT_MAX_NET_DT_SEC = 15.0


@dataclass
class SystemStats:
    cpu_pct: int
    ram_pct: int
    ram_used_gb: float
    ram_total_gb: float
    gpu_pct: int | None
    gpu_name: str
    gpu_vram_used_mb: int | None = None
    gpu_vram_total_mb: int | None = None
    cpu_temp_c: float | None = None
    gpu_temp_c: float | None = None
    net_down_bytes_per_sec: float | None = None
    net_up_bytes_per_sec: float | None = None


@dataclass(frozen=True)
class SystemSample:
    ts_mono: float
    ram_pct: int
    cpu_pct: int
    gpu_pct: int | None
    net_down_bps: float | None
    net_up_bps: float | None
    is_gap: bool = False


def quantize_net_bps(bps: float | None) -> int:
    """Quantize raw bytes/sec into a monotonic integer bucket matching ``format_net_speed``.

    Exact quantization contract (decimal SI units: 1 KB/s = 1,000 B/s, 1 MB/s = 1,000,000 B/s):
    - ``None``, bool, non-numeric, non-finite (NaN/Inf), or negative values -> ``-1`` (displays ``"--"``).
    - ``0.0 <= bps < 1000.0`` -> ``0`` (displays ``"0 KB/s"``).
    - ``1000.0 <= bps < 1_000_000.0`` -> ``int(bps // 1000.0)`` in ``1..999`` (displays ``"<q> KB/s"``).
    - ``bps >= 1_000_000.0`` -> half-up rounded tenths of MB/s mapped to multiples of ``100``
      (``floor(bps / 100_000.0 + 0.5) * 100``, yielding ``1000, 1100, 1200, ...`` and
      displaying ``"1.0 MB/s"``, ``"1.1 MB/s"``, ``"1.2 MB/s"``, ...).

    Guarantee: for all inputs ``a, b``, ``quantize_net_bps(a) == quantize_net_bps(b)``
    if and only if ``format_net_speed(a) == format_net_speed(b)``.
    """
    if bps is None or isinstance(bps, bool) or not isinstance(bps, (int, float)):
        return -1
    val = float(bps)
    if not math.isfinite(val) or val < 0.0:
        return -1
    if val < NET_KB_BYTES:
        return 0
    if val < NET_MB_BYTES:
        return int(val // NET_KB_BYTES)
    mb_tenths = int(math.floor((val / 100_000.0) + 0.5))
    return mb_tenths * 100


def format_net_speed(bps: float | None, lang: str = "vi") -> str:
    """Format total machine network throughput (B/s) using decimal KB/s and MB/s units.

    Derived directly from ``quantize_net_bps`` so UI text and change-detection signatures
    never disagree.
    """
    _ = lang
    q = quantize_net_bps(bps)
    if q < 0:
        return "--"
    if q < 1000:
        return f"{q} KB/s"
    mb_tenths = q // 100
    return f"{mb_tenths // 10}.{mb_tenths % 10} MB/s"


def _read_net_counters() -> tuple[int, int] | None:
    """Read total machine network byte counters via psutil without subprocesses."""
    try:
        counters = psutil.net_io_counters()
    except Exception:
        return None
    if counters is None:
        return None
    try:
        recv = int(counters.bytes_recv)
        sent = int(counters.bytes_sent)
    except Exception:
        return None
    if recv < 0 or sent < 0:
        return None
    return recv, sent


def _short_gpu_name(raw: str) -> str:
    name = (
        raw.replace("NVIDIA GeForce ", "")
        .replace(" Laptop GPU", "")
        .replace("AMD Radeon ", "")
        .replace("Intel(R) ", "")
        .strip()
    )
    return name[:18] if name else "GPU"


class _NvmlUtil(ctypes.Structure):
    _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]


class _NvmlMem(ctypes.Structure):
    _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]


_NVML_FATAL_ERRORS = frozenset({
    1,   # NVML_ERROR_UNINITIALIZED
    2,   # NVML_ERROR_INVALID_ARGUMENT
    4,   # NVML_ERROR_NO_PERMISSION
    6,   # NVML_ERROR_NOT_FOUND
    9,   # NVML_ERROR_DRIVER_NOT_LOADED
    12,  # NVML_ERROR_LIB_NOT_FOUND
    14,  # NVML_ERROR_CORRUPTED_INFOROM
    15,  # NVML_ERROR_GPU_IS_LOST
    16,  # NVML_ERROR_RESET_REQUIRED
    18,  # NVML_ERROR_DRIVER_VERSION_MISMATCH
})
_NVIDIA_SMI_FALLBACK_COOLDOWN_SEC = 60.0


class _NvmlReader:
    """Zero-subprocess NVIDIA GPU telemetry via Windows nvml.dll (~0.4ms/call vs ~60ms nvidia-smi.exe)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._lib = None
        self._handle = None
        self._gpu_name: str = ""
        self._failed: bool = False
        self._closed: bool = False
        self._last_vram: tuple[int, int] | None = None
        self._last_temp_c: float | None = None

    @staticmethod
    def _configure_lib(lib) -> None:
        lib.nvmlInit_v2.argtypes = []
        lib.nvmlInit_v2.restype = ctypes.c_int
        lib.nvmlShutdown.argtypes = []
        lib.nvmlShutdown.restype = ctypes.c_int
        lib.nvmlDeviceGetHandleByIndex_v2.argtypes = [ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p)]
        lib.nvmlDeviceGetHandleByIndex_v2.restype = ctypes.c_int
        lib.nvmlDeviceGetName.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint]
        lib.nvmlDeviceGetName.restype = ctypes.c_int
        lib.nvmlDeviceGetUtilizationRates.argtypes = [ctypes.c_void_p, ctypes.POINTER(_NvmlUtil)]
        lib.nvmlDeviceGetUtilizationRates.restype = ctypes.c_int
        lib.nvmlDeviceGetMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(_NvmlMem)]
        lib.nvmlDeviceGetMemoryInfo.restype = ctypes.c_int
        lib.nvmlDeviceGetTemperature.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_uint)]
        lib.nvmlDeviceGetTemperature.restype = ctypes.c_int

    def _try_open_path(self, path: str) -> bool:
        if not os.path.exists(path):
            return False
        lib = None
        initialized = False
        try:
            lib = ctypes.CDLL(path)
            self._configure_lib(lib)
            if lib.nvmlInit_v2() != 0:
                return False
            initialized = True
            handle = ctypes.c_void_p()
            if lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(handle)) != 0 or not handle.value:
                lib.nvmlShutdown()
                return False
            name_buf = ctypes.create_string_buffer(96)
            gname = "NVIDIA GPU"
            if lib.nvmlDeviceGetName(handle, name_buf, 96) == 0:
                gname = _short_gpu_name(name_buf.value.decode("utf-8", errors="replace"))
            self._lib = lib
            self._handle = handle
            self._gpu_name = gname
            return True
        except Exception:
            if initialized and lib is not None:
                try:
                    lib.nvmlShutdown()
                except Exception:
                    pass
            return False

    def _ensure_init_locked(self) -> bool:
        if self._handle is not None and self._lib is not None:
            return True
        if self._failed or self._closed or not IS_WINDOWS:
            return False
        sys_root = os.environ.get("SystemRoot", r"C:\Windows")
        primary_candidates = (
            os.path.join(sys_root, "System32", "nvml.dll"),
            r"C:\Program Files\NVIDIA Corporation\NVSMI\nvml.dll",
        )
        for path in primary_candidates:
            if self._try_open_path(path):
                return True
        ds_pattern = os.path.join(sys_root, "System32", "DriverStore", "FileRepository", "nv*", "nvml.dll")
        for path in glob.glob(ds_pattern):
            if self._try_open_path(path):
                return True
        self._failed = True
        return False

    def _ensure_init(self) -> bool:
        with self._lock:
            return self._ensure_init_locked()

    def _reset_handle_locked(self) -> None:
        lib = self._lib
        self._lib = None
        self._handle = None
        if lib is not None:
            try:
                lib.nvmlShutdown()
            except Exception:
                pass

    def read(self) -> tuple[int, str, int | None, int | None, float | None] | None:
        with self._lock:
            if not self._ensure_init_locked():
                return None
            try:
                util = _NvmlUtil()
                mem = _NvmlMem()
                temp_val = ctypes.c_uint()
                rc_util = int(self._lib.nvmlDeviceGetUtilizationRates(self._handle, ctypes.byref(util)))
                rc_mem = int(self._lib.nvmlDeviceGetMemoryInfo(self._handle, ctypes.byref(mem)))
                rc_temp = int(self._lib.nvmlDeviceGetTemperature(self._handle, 0, ctypes.byref(temp_val)))

                if (
                    rc_util in _NVML_FATAL_ERRORS
                    or rc_mem in _NVML_FATAL_ERRORS
                    or rc_temp in _NVML_FATAL_ERRORS
                ):
                    self._reset_handle_locked()
                    self._failed = True
                    return None

                if rc_mem == 0:
                    v_used: int | None = int(round(mem.used / (1024 * 1024)))
                    v_total: int | None = int(round(mem.total / (1024 * 1024)))
                    self._last_vram = (v_used, v_total)
                elif self._last_vram is not None:
                    v_used, v_total = self._last_vram
                else:
                    v_used, v_total = None, None

                if rc_temp == 0 and 0 <= temp_val.value <= 130:
                    gpu_temp_c: float | None = float(temp_val.value)
                    self._last_temp_c = gpu_temp_c
                else:
                    gpu_temp_c = self._last_temp_c

                if rc_util == 0:
                    return max(0, min(100, int(util.gpu))), self._gpu_name, v_used, v_total, gpu_temp_c

                # On NVIDIA Optimus laptops, nvmlDeviceGetUtilizationRates returns 999
                # (NVML_ERROR_UNKNOWN) while the dGPU sleeps in idle/low-power mode, even
                # though nvmlDeviceGetMemoryInfo / nvmlDeviceGetTemperature still succeed.
                # Report 0% utilization in-process instead of spawning nvidia-smi.exe
                # (which costs ~22 MiB USS, ~250 handles, and wakes the dGPU).
                if rc_mem == 0 or rc_temp == 0 or self._last_vram is not None:
                    return 0, self._gpu_name, v_used, v_total, gpu_temp_c

                return None
            except Exception:
                return None

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._reset_handle_locked()


class _PdhFmtCounterValue(ctypes.Structure):
    _fields_ = [("CStatus", ctypes.c_ulong), ("doubleValue", ctypes.c_double)]


class _PdhFmtCounterValueItemW(ctypes.Structure):
    _fields_ = [("szName", ctypes.c_wchar_p), ("FmtValue", _PdhFmtCounterValue)]


_PDH_FMT_DOUBLE = 0x00000200
_PDH_MORE_DATA = 0x800007D2
_TYPEPERF_FALLBACK_COOLDOWN_SEC = 60.0
_typeperf_last_attempt_at: float = 0.0
_typeperf_last_temp_c: float | None = None
_typeperf_lock = threading.Lock()


class _PdhThermalReader:
    """In-process Windows PDH thermal zone reader (zero subprocess spawning, ~0.25 ms/read)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._pdh = None
        self._query = ctypes.c_void_p()
        self._counter = ctypes.c_void_p()
        self._ready = False
        self._failed = False

    def _ensure_init_locked(self) -> bool:
        if self._ready:
            return True
        if self._failed or not IS_WINDOWS:
            return False
        try:
            pdh = ctypes.WinDLL("pdh.dll", use_last_error=True)
            pdh.PdhOpenQueryW.argtypes = [ctypes.c_wchar_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_void_p)]
            pdh.PdhOpenQueryW.restype = ctypes.c_long
            pdh.PdhAddEnglishCounterW.argtypes = [
                ctypes.c_void_p,
                ctypes.c_wchar_p,
                ctypes.c_size_t,
                ctypes.POINTER(ctypes.c_void_p),
            ]
            pdh.PdhAddEnglishCounterW.restype = ctypes.c_long
            pdh.PdhCollectQueryData.argtypes = [ctypes.c_void_p]
            pdh.PdhCollectQueryData.restype = ctypes.c_long
            pdh.PdhGetFormattedCounterArrayW.argtypes = [
                ctypes.c_void_p,
                ctypes.c_ulong,
                ctypes.POINTER(ctypes.c_ulong),
                ctypes.POINTER(ctypes.c_ulong),
                ctypes.c_void_p,
            ]
            pdh.PdhGetFormattedCounterArrayW.restype = ctypes.c_long
            pdh.PdhCloseQuery.argtypes = [ctypes.c_void_p]
            pdh.PdhCloseQuery.restype = ctypes.c_long

            query = ctypes.c_void_p()
            if pdh.PdhOpenQueryW(None, 0, ctypes.byref(query)) != 0 or not query:
                self._failed = True
                return False
            counter = ctypes.c_void_p()
            if pdh.PdhAddEnglishCounterW(
                query,
                r"\Thermal Zone Information(*)\Temperature",
                0,
                ctypes.byref(counter),
            ) != 0 or not counter:
                pdh.PdhCloseQuery(query)
                self._failed = True
                return False
            self._pdh = pdh
            self._query = query
            self._counter = counter
            self._ready = True
            return True
        except Exception:
            self._failed = True
            return False

    def read(self) -> float | None:
        with self._lock:
            if not self._ensure_init_locked():
                return None
            try:
                if self._pdh.PdhCollectQueryData(self._query) != 0:
                    return None
                buf_sz = ctypes.c_ulong(0)
                item_cnt = ctypes.c_ulong(0)
                status = self._pdh.PdhGetFormattedCounterArrayW(
                    self._counter,
                    _PDH_FMT_DOUBLE,
                    ctypes.byref(buf_sz),
                    ctypes.byref(item_cnt),
                    None,
                )
                if (status & 0xFFFFFFFF) != _PDH_MORE_DATA or buf_sz.value == 0:
                    return None
                buf = ctypes.create_string_buffer(buf_sz.value)
                status = self._pdh.PdhGetFormattedCounterArrayW(
                    self._counter,
                    _PDH_FMT_DOUBLE,
                    ctypes.byref(buf_sz),
                    ctypes.byref(item_cnt),
                    buf,
                )
                if status != 0 or item_cnt.value == 0:
                    return None
                items = ctypes.cast(buf, ctypes.POINTER(_PdhFmtCounterValueItemW))
                c_vals: list[float] = []
                for idx in range(int(item_cnt.value)):
                    item = items[idx]
                    if item.FmtValue.CStatus != 0:
                        continue
                    num = float(item.FmtValue.doubleValue)
                    if not math.isfinite(num):
                        continue
                    if 200.0 <= num <= 430.0:
                        c_vals.append(num - 273.15)
                    elif 10.0 <= num <= 125.0:
                        c_vals.append(num)
                if c_vals:
                    return round(max(c_vals), 1)
                return None
            except Exception:
                return None

    def close(self) -> None:
        with self._lock:
            pdh = self._pdh
            query = self._query
            self._pdh = None
            self._query = ctypes.c_void_p()
            self._counter = ctypes.c_void_p()
            self._ready = False
            if pdh is not None and query:
                try:
                    pdh.PdhCloseQuery(query)
                except Exception:
                    pass


_PDH_THERMAL = _PdhThermalReader()
atexit.register(_PDH_THERMAL.close)


def _read_nvidia_gpu() -> tuple[int, str, int, int, float | None] | None:
    if not shutil.which("nvidia-smi"):
        return None
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2,
            creationflags=flags,
            check=False,
        )
        if proc.returncode != 0:
            return None
        out = (proc.stdout or "").strip()
        if not out:
            return None
        first_line = out.splitlines()[0]
        parts = [p.strip() for p in first_line.split(",")]
        if len(parts) < 4:
            return None
        name = _short_gpu_name(parts[0])
        util = max(0, min(100, int(round(float(parts[1])))))
        v_used = int(round(float(parts[2])))
        v_total = int(round(float(parts[3])))
        gpu_temp_c: float | None = None
        if len(parts) >= 5:
            try:
                t_val = float(parts[4])
                if 0.0 <= t_val <= 130.0:
                    gpu_temp_c = round(t_val, 1)
            except Exception:
                pass
        return util, name, v_used, v_total, gpu_temp_c
    except Exception:
        return None


def _read_cpu_temp_c() -> float | None:
    """Read CPU/system thermal zone temperature in Celsius without elevated privileges."""
    try:
        if hasattr(psutil, "sensors_temperatures"):
            temps_map = psutil.sensors_temperatures(fahrenheit=False) or {}
            preferred = ("coretemp", "k10temp", "zenpower", "cpu_thermal", "acpitz")
            cands: list[float] = []
            for key in preferred:
                for entry in temps_map.get(key, []):
                    if 10.0 <= entry.current <= 125.0:
                        cands.append(float(entry.current))
            if not cands:
                for entries in temps_map.values():
                    for entry in entries:
                        if 10.0 <= entry.current <= 125.0:
                            cands.append(float(entry.current))
            if cands:
                return round(max(cands), 1)
    except Exception:
        pass

    if IS_WINDOWS:
        # Primary: in-process Windows PDH (zero subprocess spawn, ~0.25 ms/read, flat handles).
        pdh_temp = _PDH_THERMAL.read()
        if pdh_temp is not None:
            return pdh_temp

        # Rare fallback: throttled typeperf subprocess (at most once per 60s) if PDH unavailable.
        global _typeperf_last_attempt_at, _typeperf_last_temp_c
        now_m = time.monotonic()
        with _typeperf_lock:
            if (
                _typeperf_last_attempt_at > 0.0
                and (now_m - _typeperf_last_attempt_at) < _TYPEPERF_FALLBACK_COOLDOWN_SEC
            ):
                return _typeperf_last_temp_c
            _typeperf_last_attempt_at = now_m
        try:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = subprocess.run(
                ["typeperf", r"\Thermal Zone Information(*)\Temperature", "-sc", "1"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=3,
                creationflags=flags,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout:
                lines = [l for l in proc.stdout.splitlines() if l.startswith('"')]
                if len(lines) >= 2:
                    vals = [v.strip('" ') for v in lines[-1].split('","')][1:]
                    c_vals: list[float] = []
                    for v in vals:
                        if not v:
                            continue
                        try:
                            num = float(v)
                        except ValueError:
                            continue
                        if 200.0 <= num <= 430.0:
                            c_vals.append(num - 273.15)
                        elif 10.0 <= num <= 125.0:
                            c_vals.append(num)
                    if c_vals:
                        res = round(max(c_vals), 1)
                        with _typeperf_lock:
                            _typeperf_last_temp_c = res
                        return res
        except Exception:
            pass
    return None


def top_ram_processes(limit: int = 12) -> list[dict]:
    """Return top applications grouped by executable name consuming RAM."""
    total_bytes = psutil.virtual_memory().total
    grouped: dict[str, dict] = {}
    for proc in psutil.process_iter(["pid", "name", "memory_info"]):
        try:
            name = proc.info["name"] or f"PID {proc.info['pid']}"
            if name.lower() in ("system idle process", "registry"):
                continue
            mem = proc.info["memory_info"]
            if not mem:
                continue
            rss = mem.rss
            entry = grouped.setdefault(name, {"name": name, "rss": 0, "count": 0})
            entry["rss"] += rss
            entry["count"] += 1
        except Exception:
            continue

    ranked = sorted(grouped.values(), key=lambda x: -x["rss"])[:limit]
    for item in ranked:
        item["mb"] = round(item["rss"] / (1024 * 1024), 1)
        item["pct"] = round((item["rss"] / total_bytes) * 100.0, 1) if total_bytes else 0.0
    return ranked


def top_cpu_processes(sample_sec: float = 1.5, limit: int = 12) -> list[dict]:
    """Sample per-process CPU usage across logical cores while excluding profiler self-scan overhead."""
    cores = psutil.cpu_count(logical=True) or 1
    my_pid = os.getpid()
    try:
        self_proc = psutil.Process(my_pid)
    except Exception:
        self_proc = None

    def _self_cpu_total() -> float:
        if self_proc is None:
            return 0.0
        try:
            ct = self_proc.cpu_times()
            return float(ct.user + ct.system)
        except Exception:
            return 0.0

    if sample_sec >= 0.8:
        # Let popup creation / click redraw settle before sampling t0
        time.sleep(0.15)

    scan_cpu_cost = 0.0
    sc_a0 = _self_cpu_total()
    t0_map: dict[int, tuple[str, float, float]] = {}
    for p in psutil.process_iter(["pid", "name", "cpu_times"]):
        try:
            pid = p.info["pid"]
            name = p.info["name"] or ""
            if not name or name.lower() in ("system idle process", "idle"):
                continue
            ct = p.info["cpu_times"]
            if ct is None:
                continue
            t0_map[pid] = (name, ct.user + ct.system, time.perf_counter())
        except Exception:
            continue
    scan_cpu_cost += max(0.0, _self_cpu_total() - sc_a0)

    time.sleep(max(0.1, float(sample_sec)))

    sc_b0 = _self_cpu_total()
    snaps_t1: list[tuple[int, str, float, float, float, float]] = []
    for p in psutil.process_iter(["pid", "name", "cpu_times"]):
        try:
            pid = p.info["pid"]
            if pid not in t0_map:
                continue
            name, prev_t, prev_wall = t0_map[pid]
            ct = p.info["cpu_times"]
            if ct is None:
                continue
            snaps_t1.append((pid, name, prev_t, prev_wall, ct.user + ct.system, time.perf_counter()))
        except Exception:
            continue
    scan_cpu_cost += max(0.0, _self_cpu_total() - sc_b0)

    grouped: dict[str, dict] = {}
    for pid, name, prev_t, prev_wall, cur_t, cur_wall in snaps_t1:
        elapsed = max(0.05, cur_wall - prev_wall)
        delta = max(0.0, cur_t - prev_t)
        if pid == my_pid:
            delta = max(0.0, delta - scan_cpu_cost)
        pct = (delta / (elapsed * cores)) * 100.0
        if pct <= 0.05:
            continue
        disp_name = f"{name} [Widget]" if pid == my_pid else name
        entry = grouped.setdefault(disp_name, {"name": disp_name, "pct": 0.0, "count": 0})
        entry["pct"] += pct
        entry["count"] += 1

    ranked = sorted(grouped.values(), key=lambda x: -x["pct"])[:limit]
    for item in ranked:
        item["pct"] = round(min(100.0, item["pct"]), 1)
    return ranked


def top_gpu_processes(limit: int = 12) -> tuple[list[dict], list[dict]]:
    """Return (dedicated_gpu_apps, system_gpu_apps)."""
    if not IS_WINDOWS:
        return [], top_cpu_processes(sample_sec=0.4, limit=limit)

    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    # 1. NVIDIA discrete GPU processes (pmon catches both Compute and Graphics)
    nvidia_apps: list[dict] = []
    try:
        proc = subprocess.run(
            ["nvidia-smi", "pmon", "-c", "1", "-s", "um"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=3,
            creationflags=flags,
            check=False,
        )
        out = proc.stdout if proc.returncode == 0 and proc.stdout else ""
        for line in out.splitlines():
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            parts = s.split()
            if len(parts) >= 11 and parts[1].isdigit():
                pid = int(parts[1])
                ptype = parts[2]
                sm = 0 if parts[3] == "-" else int(float(parts[3]))
                fb_mb = 0 if parts[9] == "-" else int(float(parts[9]))
                cmd = parts[-1]
                try:
                    cmd = psutil.Process(pid).name()
                except Exception:
                    pass
                nvidia_apps.append({"name": cmd, "pid": pid, "type": ptype, "pct": sm, "vram_mb": fb_mb})
    except Exception:
        pass

    # 2. Windows GPU Engine performance counters (captures iGPU + dGPU apps like browsers/IDE)
    win_grouped: dict[str, dict] = {}
    try:
        proc = subprocess.run(
            ["typeperf", r"\GPU Engine(*)\Utilization Percentage", "-sc", "1"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=6,
            creationflags=flags,
            check=False,
        )
        out = proc.stdout if proc.returncode == 0 and proc.stdout else ""
        lines = [l for l in out.splitlines() if l.startswith('"')]
        if len(lines) >= 2:
            headers = [h.strip('"') for h in lines[0].split('","')]
            vals = [v.strip('" ') for v in lines[1].split('","')]
            by_pid: dict[int, float] = {}
            for h, v in zip(headers[1:], vals[1:]):
                if not v:
                    continue
                val = float(v)
                if val <= 0.05:
                    continue
                m = re.search(r"pid_(\d+)", h)
                if m:
                    pid = int(m.group(1))
                    by_pid[pid] = max(by_pid.get(pid, 0.0), val)
            for pid, val in by_pid.items():
                try:
                    pname = psutil.Process(pid).name()
                except Exception:
                    pname = f"PID {pid}"
                entry = win_grouped.setdefault(pname, {"name": pname, "pct": 0.0, "count": 0})
                entry["pct"] += val
                entry["count"] += 1
    except Exception:
        pass

    win_ranked = sorted(win_grouped.values(), key=lambda x: -x["pct"])[:limit]
    for item in win_ranked:
        item["pct"] = round(min(100.0, item["pct"]), 1)

    return nvidia_apps[:limit], win_ranked


class SystemMonitor:
    def __init__(
        self,
        history_window_sec: float = DEFAULT_HISTORY_WINDOW_SEC,
        history_maxlen: int = DEFAULT_HISTORY_MAXLEN,
        min_net_dt_sec: float = DEFAULT_MIN_NET_DT_SEC,
        max_net_dt_sec: float = DEFAULT_MAX_NET_DT_SEC,
    ) -> None:
        self._cpu_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._prev_cpu_times = psutil.cpu_times()
        self._last_cpu_at: float = time.monotonic()
        self._last_cpu_pct: int = 0
        self._gpu_name: str = "GPU"
        self._nvml = _NvmlReader() if IS_WINDOWS else None
        self._cpu_temp_c: float | None = None
        self._cpu_temp_checked_at: float = 0.0
        self._last_gpu_info: tuple[int | None, str, int | None, int | None, float | None] | None = None
        self._gpu_checked_at: float = 0.0
        self._history_window_sec: float = max(1.0, float(history_window_sec))
        self._min_net_dt_sec: float = max(0.0, float(min_net_dt_sec))
        self._max_net_dt_sec: float = max(self._min_net_dt_sec + 0.1, float(max_net_dt_sec))
        self._net_baseline: tuple[int, int, float] | None = None
        self._last_net_down_bps: float | None = None
        self._last_net_up_bps: float | None = None
        self._pending_gap: bool = False
        self._history: deque[SystemSample] = deque(maxlen=max(1, int(history_maxlen)))
        self._latest_stats: SystemStats | None = None

    def close(self) -> None:
        """Release optional native telemetry handles (NVML)."""
        if self._nvml is not None:
            try:
                self._nvml.close()
            except Exception:
                pass

    def _prune_history_locked(self, now_m: float) -> None:
        cutoff = now_m - self._history_window_sec
        while self._history and self._history[0].ts_mono < cutoff:
            self._history.popleft()

    def _sample_net_locked(self, now_m: float) -> tuple[float | None, float | None, bool]:
        """Compute total machine download/upload B/s from monotonic deltas. Caller holds _state_lock."""
        counters = _read_net_counters()
        pending_gap = self._pending_gap
        self._pending_gap = False

        if counters is None:
            self._net_baseline = None
            self._last_net_down_bps = None
            self._last_net_up_bps = None
            return None, None, pending_gap

        recv, sent = counters
        if self._net_baseline is None:
            self._net_baseline = (recv, sent, now_m)
            self._last_net_down_bps = None
            self._last_net_up_bps = None
            return None, None, pending_gap

        prev_recv, prev_sent, prev_ts = self._net_baseline
        dt = now_m - prev_ts

        if dt < 0.0:
            self._net_baseline = (recv, sent, now_m)
            self._last_net_down_bps = None
            self._last_net_up_bps = None
            return None, None, True

        if dt == 0.0 or dt < self._min_net_dt_sec:
            self._last_net_down_bps = None
            self._last_net_up_bps = None
            return None, None, pending_gap

        if dt > self._max_net_dt_sec:
            self._net_baseline = (recv, sent, now_m)
            self._last_net_down_bps = None
            self._last_net_up_bps = None
            return None, None, True

        if recv < prev_recv or sent < prev_sent:
            self._net_baseline = (recv, sent, now_m)
            self._last_net_down_bps = None
            self._last_net_up_bps = None
            return None, None, True

        down_bps = (recv - prev_recv) / dt
        up_bps = (sent - prev_sent) / dt
        self._net_baseline = (recv, sent, now_m)
        self._last_net_down_bps = down_bps
        self._last_net_up_bps = up_bps
        return down_bps, up_bps, pending_gap

    def reset_net_baseline(self, mark_gap: bool = True) -> None:
        """Clear network baseline (e.g. when resuming from hidden/paused mode).

        When ``mark_gap`` is True, records an honest discontinuity marker so the 60s chart
        breaks across the pause instead of interpolating a fake spike or drop.
        """
        now_m = time.monotonic()
        with self._state_lock:
            self._net_baseline = None
            self._last_net_down_bps = None
            self._last_net_up_bps = None
            if mark_gap:
                self._pending_gap = True
                if self._history:
                    prev = self._history[-1]
                    if not prev.is_gap:
                        self._history.append(
                            SystemSample(
                                ts_mono=now_m,
                                ram_pct=prev.ram_pct,
                                cpu_pct=prev.cpu_pct,
                                gpu_pct=prev.gpu_pct,
                                net_down_bps=None,
                                net_up_bps=None,
                                is_gap=True,
                            )
                        )
                    self._prune_history_locked(now_m)

    def latest(self) -> SystemStats | None:
        """Return the most recently recorded periodic SystemStats snapshot, if any."""
        with self._state_lock:
            return self._latest_stats

    def get_history(self, window_sec: float = DEFAULT_HISTORY_WINDOW_SEC) -> list[SystemSample]:
        """Return samples within the trailing ``window_sec`` monotonic seconds."""
        if window_sec <= 0.0:
            return []
        now_m = time.monotonic()
        cutoff = now_m - float(window_sec)
        with self._state_lock:
            self._prune_history_locked(now_m)
            return [s for s in self._history if s.ts_mono >= cutoff]

    def sample_periodic(self, include_cpu_temp: bool = True) -> SystemStats:
        """Single periodic sampling entry point updating network delta, cache, and 60s history."""
        return self.read(sample_interval=None, include_cpu_temp=include_cpu_temp, record_history=True)

    def _read_cpu_pct_safe(self, sample_interval: float | None = None) -> int:
        if sample_interval is not None and sample_interval > 0:
            time.sleep(sample_interval)
        with self._cpu_lock:
            now_m = time.monotonic()
            # Keep baseline shared across threads (psutil.cpu_percent keys per-thread tid!)
            if (now_m - self._last_cpu_at) < 0.25:
                return self._last_cpu_pct
            cur = psutil.cpu_times()
            prev = self._prev_cpu_times
            self._prev_cpu_times = cur
            self._last_cpu_at = now_m
            if prev is None or prev._fields != cur._fields:
                return self._last_cpu_pct
            deltas = {f: max(0.0, float(getattr(cur, f)) - float(getattr(prev, f))) for f in cur._fields}
            tot = sum(deltas.values())
            if sys.platform.startswith("linux"):
                tot -= deltas.get("guest", 0.0) + deltas.get("guest_nice", 0.0)
            if tot <= 0.0:
                return self._last_cpu_pct
            idle = deltas.get("idle", 0.0) + deltas.get("iowait", 0.0)
            busy = max(0.0, tot - idle)
            val = max(0, min(100, int(round((busy / tot) * 100.0))))
            self._last_cpu_pct = val
            return val

    def read(
        self,
        sample_interval: float | None = None,
        include_cpu_temp: bool = True,
        record_history: bool = False,
    ) -> SystemStats:
        cpu = self._read_cpu_pct_safe(sample_interval=sample_interval)
        vm = psutil.virtual_memory()
        ram_pct = max(0, min(100, int(round(vm.percent))))
        ram_used = vm.used / (1024 ** 3)
        ram_total = vm.total / (1024 ** 3)
        now_m = time.monotonic()

        if include_cpu_temp and (
            self._cpu_temp_checked_at == 0.0 or (now_m - self._cpu_temp_checked_at) >= 30.0
        ):
            self._cpu_temp_checked_at = now_m
            t_c = _read_cpu_temp_c()
            if t_c is not None:
                self._cpu_temp_c = t_c

        gpu_info = self._nvml.read() if self._nvml is not None else None
        if gpu_info is None:
            # Fallback to spawning nvidia-smi.exe at most once per 60s if nvml.dll is unavailable
            if self._last_gpu_info is None or (now_m - self._gpu_checked_at) >= _NVIDIA_SMI_FALLBACK_COOLDOWN_SEC:
                self._gpu_checked_at = now_m
                smi = _read_nvidia_gpu()
                self._last_gpu_info = smi if smi is not None else (None, self._gpu_name, None, None, None)
            gpu_pct, gpu_name, v_used, v_total, gpu_temp_c = self._last_gpu_info
        else:
            gpu_pct, gpu_name, v_used, v_total, gpu_temp_c = gpu_info
            self._gpu_name = gpu_name

        with self._state_lock:
            if record_history:
                sample_ts = time.monotonic()
                down_bps, up_bps, is_gap = self._sample_net_locked(sample_ts)
                stats = SystemStats(
                    cpu_pct=cpu,
                    ram_pct=ram_pct,
                    ram_used_gb=ram_used,
                    ram_total_gb=ram_total,
                    gpu_pct=gpu_pct,
                    gpu_name=gpu_name,
                    gpu_vram_used_mb=v_used,
                    gpu_vram_total_mb=v_total,
                    cpu_temp_c=self._cpu_temp_c,
                    gpu_temp_c=gpu_temp_c,
                    net_down_bytes_per_sec=down_bps,
                    net_up_bytes_per_sec=up_bps,
                )
                self._history.append(
                    SystemSample(
                        ts_mono=sample_ts,
                        ram_pct=ram_pct,
                        cpu_pct=cpu,
                        gpu_pct=gpu_pct,
                        net_down_bps=down_bps,
                        net_up_bps=up_bps,
                        is_gap=is_gap,
                    )
                )
                self._prune_history_locked(sample_ts)
                self._latest_stats = stats
                return stats

            down_bps = self._last_net_down_bps
            up_bps = self._last_net_up_bps

        return SystemStats(
            cpu_pct=cpu,
            ram_pct=ram_pct,
            ram_used_gb=ram_used,
            ram_total_gb=ram_total,
            gpu_pct=gpu_pct,
            gpu_name=gpu_name,
            gpu_vram_used_mb=v_used,
            gpu_vram_total_mb=v_total,
            cpu_temp_c=self._cpu_temp_c,
            gpu_temp_c=gpu_temp_c,
            net_down_bytes_per_sec=down_bps,
            net_up_bytes_per_sec=up_bps,
        )
