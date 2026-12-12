#!/usr/bin/env python3
"""
PhoneDeck — a control deck for many phones at once.

Discovers phones over ADB and runs one scrcpy per device, embedding each
scrcpy window *inside* the app: the stream is reparented into the device
card's video area (X11), rendered by scrcpy itself with its native input
(click = tap, drag = swipe, right-click = Back, keyboard types into the
phone). Any view can be popped out into a separate window — the same window
is reparented, the stream never restarts — and popped back in again.

The deck watches over the streams (auto-restart, resume on reconnect) and
shows live battery / status on polished dark cards. A hard-refresh button
re-scans devices, revives stuck streams and reaps orphan windows — no need
to close and reopen the app.

Linux is the primary target (X11/XWayland; embedding and tiling need
xdotool). Without xdotool — or on Windows — streams simply run as their
own scrcpy windows.

Single file; needs PySide6 plus scrcpy + adb on PATH (xdotool for embedded
views and window tiling).
"""

from __future__ import annotations

import collections
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from typing import Optional

from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtCore import Qt, Signal, QThread, QTimer

APP_NAME = "PhoneDeck"
APP_VERSION = "1.3.1"

IS_WINDOWS = sys.platform.startswith("win")
IS_LINUX = sys.platform.startswith("linux")

# --------------------------------------------------------------------------
# Palette / styling
# --------------------------------------------------------------------------

C_BG = "#0e1015"
C_PANEL = "#14171f"
C_CARD = "#161a23"
C_BORDER = "#232938"
C_BORDER_HI = "#2e3648"
C_TEXT = "#dfe3ec"
C_MUTED = "#8b93a7"
C_ACCENT = "#10b981"
C_ACCENT_HI = "#34d399"
C_DANGER = "#ef4444"
C_WARN = "#f59e0b"
C_OK = "#22c55e"
C_IDLE = "#64748b"

QSS = f"""
* {{ outline: none; }}
QMainWindow, QDialog {{ background: {C_BG}; }}
QWidget {{ color: {C_TEXT};
  font-family: "Inter", "Segoe UI", "Cantarell", "Noto Sans", "Ubuntu", sans-serif;
  font-size: 13px; }}
QToolTip {{ background: {C_PANEL}; color: {C_TEXT}; border: 1px solid {C_BORDER_HI};
  border-radius: 6px; padding: 6px 8px; }}

#Toolbar {{ background: {C_PANEL}; border-bottom: 1px solid {C_BORDER}; }}
#AppName {{ font-size: 17px; font-weight: 700; letter-spacing: 0.3px; }}
#AppSub {{ color: {C_MUTED}; font-size: 11px; }}
#CountLabel {{ color: {C_MUTED}; font-size: 12px; }}

QPushButton {{
  background: #1b1f2a; border: 1px solid #2a3040; border-radius: 8px;
  padding: 7px 14px; color: {C_TEXT}; font-weight: 500;
}}
QPushButton:hover {{ background: #232937; border-color: #3a4256; }}
QPushButton:pressed {{ background: #171b24; }}
QPushButton:disabled {{ color: #565d6e; background: #14171f; border-color: #20242f; }}

#PrimaryBtn {{ background: {C_ACCENT}; color: #05130d; border: none; font-weight: 700; }}
#PrimaryBtn:hover {{ background: {C_ACCENT_HI}; }}
#PrimaryBtn:pressed {{ background: #0ea271; }}
#PrimaryBtn:disabled {{ background: #1c2a25; color: #4c5a54; }}

#DangerBtn {{ background: #2a1719; border-color: #4b2327; color: #fca5a5; }}
#DangerBtn:hover {{ background: #3a1d20; border-color: #6b2d33; }}

#ToggleBtn:checked {{ background: #10352a; border-color: {C_ACCENT}; color: {C_ACCENT_HI}; }}

QFrame#Card {{ background: {C_CARD}; border: 1px solid {C_BORDER}; border-radius: 12px; }}
QFrame#SettingsPanel {{ background: #12151d; border: 1px solid {C_BORDER}; border-radius: 10px; }}

QLabel#CardTitle {{ font-size: 15px; font-weight: 700; }}
QLabel#CardSub {{ color: {C_MUTED}; font-size: 11.5px; }}
QLabel#StateLabel {{ font-size: 12px; font-weight: 600; }}
QLabel#UpLabel {{ color: {C_MUTED}; font-size: 11px; }}
QLabel#HintLabel {{ color: {C_WARN}; font-size: 11.5px; }}

QComboBox {{
  background: #1b1f2a; border: 1px solid #2a3040; border-radius: 7px;
  padding: 4px 8px; color: {C_TEXT}; min-height: 20px;
}}
QComboBox:hover {{ border-color: #3a4256; }}
QComboBox::drop-down {{ border: none; width: 18px; }}
QComboBox QAbstractItemView {{
  background: {C_PANEL}; border: 1px solid {C_BORDER_HI}; border-radius: 8px;
  selection-background-color: #10352a; selection-color: {C_ACCENT_HI};
}}
QCheckBox {{ spacing: 7px; color: {C_TEXT}; }}
QCheckBox::indicator {{
  width: 16px; height: 16px; border-radius: 4px;
  border: 1px solid #3a4256; background: #1b1f2a;
}}
QCheckBox::indicator:checked {{ background: {C_ACCENT}; border-color: {C_ACCENT}; }}

QSlider::groove:horizontal {{ height: 4px; background: #262b36; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {C_ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{
  width: 12px; height: 12px; margin: -4px 0; border-radius: 6px;
  background: #dfe4ec; border: none;
}}
QSlider::handle:horizontal:hover {{ background: #ffffff; }}
QSlider::sub-page:horizontal:disabled {{ background: #343b4a; }}
QSlider::handle:horizontal:disabled {{ background: #4a5162; }}

QScrollArea {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #2a3040; border-radius: 5px; min-height: 40px; }}
QScrollBar::handle:vertical:hover {{ background: #3a4256; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}

QStatusBar {{ background: {C_PANEL}; border-top: 1px solid {C_BORDER}; color: {C_MUTED}; }}
QStatusBar QLabel {{ color: {C_MUTED}; font-size: 11.5px; }}

#EmptyTitle {{ font-size: 18px; font-weight: 700; color: {C_TEXT}; }}
#EmptyBody {{ font-size: 13px; color: {C_MUTED}; }}
#EmptyHint {{ font-size: 12px; color: #5c6478; }}
"""

# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------


def config_dir() -> str:
    if IS_WINDOWS:
        base = os.environ.get("APPDATA", os.path.expanduser("~"))
        return os.path.join(base, "PhoneDeck")
    base = os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config"))
    return os.path.join(base, "PhoneDeck")


DEFAULT_CONFIG = {
    "ui": {"geometry": None, "auto_tile": True, "popout_geoms": {}},
    "poll_interval_s": 3.0,
    "autostart_streams": False,   # start every online stream when the app opens
    "defaults": {
        "bitrate": "4M",
        "max_size": 0,          # 0 = native resolution
        "audio": False,
        "stay_awake": True,
        "borderless": False,
        "auto_restart": True,
    },
    "restart_base_s": 2.0,
    "restart_cap_s": 30.0,
    "devices": {},              # serial -> partial opts overrides
    "tools": {"adb": "", "scrcpy": "", "ffmpeg": ""},
}


def deep_merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


class Config:
    def __init__(self):
        self.path = os.path.join(config_dir(), "config.json")
        self.data = json.loads(json.dumps(DEFAULT_CONFIG))
        self.load()

    def load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                user = json.load(f)
            self.data = deep_merge(DEFAULT_CONFIG, user)
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            pass

    def save(self):
        try:
            os.makedirs(config_dir(), exist_ok=True)
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=2)
        except OSError:
            pass

    @property
    def defaults(self) -> dict:
        return self.data["defaults"]

    def device_opts(self, serial: str) -> dict:
        return self.data["devices"].get(serial, {})

    def set_device_opts(self, serial: str, opts: dict):
        self.data["devices"][serial] = {k: v for k, v in opts.items() if v is not None}

    def effective_opts(self, serial: str) -> "StreamOpts":
        merged = deep_merge(self.defaults, self.device_opts(serial))
        return StreamOpts(
            bitrate=str(merged.get("bitrate", "4M")),
            max_size=int(merged.get("max_size", 0) or 0),
            audio=bool(merged.get("audio", False)),
            stay_awake=bool(merged.get("stay_awake", True)),
            borderless=bool(merged.get("borderless", False)),
            auto_restart=bool(merged.get("auto_restart", True)),
        )


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------


def run_cmd(cmd: list, timeout: float = 8.0) -> Optional[subprocess.CompletedProcess]:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (subprocess.TimeoutExpired, OSError):
        return None


def friendly_model(manufacturer: str, model: str, serial: str) -> str:
    m = (model or "").replace("_", " ").strip()
    brand = (manufacturer or "").strip().title()
    if m and brand.lower() not in m.lower():
        return f"{brand} {m}"
    return m or serial[:12]


def popen_kwargs() -> dict:
    kw = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "stdin": subprocess.DEVNULL}
    if IS_WINDOWS:
        kw["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    else:
        kw["start_new_session"] = True
    return kw


# --------------------------------------------------------------------------
# ADB layer
# --------------------------------------------------------------------------


@dataclass
class DeviceState:
    serial: str
    state: str = "unknown"       # device / offline / unauthorized / ...
    model: str = ""
    manufacturer: str = ""
    android: str = ""
    res_w: int = 0
    res_h: int = 0
    battery: Optional[int] = None
    charging: bool = False
    vol_level: Optional[int] = None   # music-stream index (None = not read yet)
    vol_max: int = 0
    muted: bool = False
    transport: str = "?"         # USB / Network / ?

    @property
    def name(self) -> str:
        return friendly_model(self.manufacturer, self.model, self.serial)

    @property
    def short_serial(self) -> str:
        s = self.serial
        return s if len(s) <= 14 else s[:6] + "…" + s[-4:]

    @property
    def aspect(self) -> float:
        if self.res_w > 0 and self.res_h > 0:
            return self.res_w / self.res_h
        return 9.0 / 19.5

    @property
    def vol_pct(self) -> Optional[int]:
        if self.vol_level is not None and self.vol_max > 0:
            return max(0, min(100, round(self.vol_level * 100 / self.vol_max)))
        return None

    @property
    def online(self) -> bool:
        return self.state == "device"

    def res_label(self) -> str:
        if self.res_w and self.res_h:
            return f"{self.res_w}×{self.res_h}"
        return "?"


def parse_adb_devices(text: str) -> list:
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.lower().startswith("list of devices"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        serial, state = parts[0], parts[1]
        tokens = {}
        for tok in parts[2:]:
            if ":" in tok:
                k, v = tok.split(":", 1)
                tokens[k] = v
        transport = "USB" if any(p.startswith("usb:") for p in parts[2:]) else (
            "Network" if state == "device" else "?")
        out.append(DeviceState(
            serial=serial, state=state,
            model=tokens.get("model", ""), transport=transport,
        ))
    return out


class Adb:
    def __init__(self, path: str):
        self.path = path
        self._enrich_cache = {}     # serial -> {fields..., ts}
        self._enrich_ttl = 300.0
        self._batt_cache = {}       # serial -> (level, charging) last known good
        self._audio_cache = {}      # serial -> {level, max, muted} last known good
        self._disp_cache = {}       # serial -> (ts, (w, h) | None) display size

    def clear_caches(self):
        """Drop cached model/resolution reads so a hard refresh re-probes
        every device (battery / audio fallbacks are kept on purpose)."""
        self._enrich_cache.clear()
        self._disp_cache.clear()

    def devices(self) -> list:
        r = run_cmd([self.path, "devices", "-l"], timeout=8)
        if r is None or r.returncode != 0:
            return []
        return parse_adb_devices(r.stdout)

    def version_line(self) -> str:
        r = run_cmd([self.path, "version"], timeout=5)
        if r and r.stdout:
            return r.stdout.splitlines()[0].strip()
        return "adb ?"

    def battery(self, serial: str):
        """Live battery read; falls back to the last known value on failure."""
        r = run_cmd([self.path, "-s", serial, "shell", "dumpsys", "battery"], timeout=5)
        if r and r.returncode == 0:
            text = r.stdout
            level = None
            charging = False
            m = re.search(r"\blevel:\s*(-?\d+)", text)
            if m:
                level = max(0, min(100, int(m.group(1))))
            m = re.search(r"\bstatus:\s*(\d+)", text)
            if m:
                charging = m.group(1) in ("2", "5")  # charging / full
            if not charging and re.search(r"(USB|AC) powered:\s*true", text):
                charging = True
            if level is not None:
                self._batt_cache[serial] = (level, charging)
                return level, charging
        return self._batt_cache.get(serial, (None, False))

    def cached_battery(self, serial: str):
        return self._batt_cache.get(serial, (None, False))

    def audio_info(self, serial: str):
        """Music-stream volume/mute from `dumpsys audio`; falls back to the
        last known good read so the UI never blanks on a failed poll."""
        r = run_cmd([self.path, "-s", serial, "shell", "dumpsys", "audio"], timeout=8)
        if r and r.returncode == 0:
            idx = r.stdout.find("- STREAM_MUSIC:")
            if idx >= 0:
                seg = r.stdout[idx:idx + 600]
                m_cur = re.search(r"\bstreamVolume:\s*(\d+)", seg)
                if m_cur:
                    m_max = re.search(r"\bMax:\s*(\d+)", seg)
                    m_mut = re.search(r"\bMuted:\s*(true|false)", seg)
                    info = {"level": int(m_cur.group(1)),
                            "max": int(m_max.group(1)) if m_max else 0,
                            "muted": bool(m_mut and m_mut.group(1) == "true")}
                    self._audio_cache[serial] = info
                    return dict(info)
        return dict(self._audio_cache.get(serial, {}))

    def cached_audio(self, serial: str):
        return dict(self._audio_cache.get(serial, {}))

    def volume_keys(self, serial: str, up: int = 0, down: int = 0) -> bool:
        """Hardware volume keys (24=UP, 25=DOWN). The only reliable setter
        without root: the `media volume` CLI is missing on Android 12+."""
        parts = (["input keyevent 24"] * max(0, int(up))
                 + ["input keyevent 25"] * max(0, int(down)))
        if not parts:
            return True
        r = run_cmd([self.path, "-s", serial, "shell", "; ".join(parts)], timeout=30)
        return bool(r and r.returncode == 0)

    def mute_toggle(self, serial: str) -> bool:
        """KEYCODE_VOLUME_MUTE = 164. (27 is KEYCODE_CAMERA — never use it.)"""
        r = run_cmd([self.path, "-s", serial, "shell", "input keyevent 164"], timeout=10)
        return bool(r and r.returncode == 0)

    # -- touch injection for the embedded video views -------------------------
    def tap(self, serial: str, x: int, y: int) -> bool:
        r = run_cmd([self.path, "-s", serial, "shell",
                     f"input tap {int(x)} {int(y)}"], timeout=10)
        return bool(r and r.returncode == 0)

    def swipe(self, serial: str, x1: int, y1: int, x2: int, y2: int,
              ms: int = 300) -> bool:
        r = run_cmd([self.path, "-s", serial, "shell",
                     f"input swipe {int(x1)} {int(y1)} {int(x2)} {int(y2)} "
                     f"{max(60, int(ms))}"], timeout=15)
        return bool(r and r.returncode == 0)

    def keyevent(self, serial: str, code) -> bool:
        c = int(code) if isinstance(code, int) else str(code)
        r = run_cmd([self.path, "-s", serial, "shell",
                     f"input keyevent {c}"], timeout=10)
        return bool(r and r.returncode == 0)

    def display_size(self, serial: str):
        """Current display size (override wins over physical) for mapping
        normalized video coordinates into `input tap/swipe` space. Short
        cache — orientation can change at any time."""
        now = time.time()
        hit = self._disp_cache.get(serial)
        if hit and now - hit[0] < 20.0:
            return hit[1]
        size = None
        r = run_cmd([self.path, "-s", serial, "shell", "wm size"], timeout=6)
        if r and r.returncode == 0:
            m = re.search(r"Override size:\s*(\d+)x(\d+)", r.stdout)
            if not m:
                m = re.search(r"Physical size:\s*(\d+)x(\d+)", r.stdout)
            if m:
                size = (int(m.group(1)), int(m.group(2)))
        self._disp_cache[serial] = (now, size)
        return size

    def enrich(self, serial: str) -> dict:
        """Manufacturer, Android version, screen size — cached per device."""
        now = time.time()
        hit = self._enrich_cache.get(serial)
        if hit and now - hit.get("ts", 0) < self._enrich_ttl:
            return hit
        script = "getprop ro.product.manufacturer; getprop ro.build.version.release; wm size"
        r = run_cmd([self.path, "-s", serial, "shell", script], timeout=6)
        info = {"manufacturer": "", "android": "", "res_w": 0, "res_h": 0, "ts": now}
        if r and r.returncode == 0:
            lines = [l.strip() for l in r.stdout.splitlines() if l.strip()]
            if len(lines) >= 1:
                info["manufacturer"] = lines[0]
            if len(lines) >= 2:
                info["android"] = lines[1]
            sizes = re.findall(r"(\d+)x(\d+)", r.stdout)
            if sizes:
                w, h = sizes[-1]   # override size wins when both present
                info["res_w"], info["res_h"] = int(w), int(h)
        self._enrich_cache[serial] = info
        return info


# --------------------------------------------------------------------------
# Device poller (background thread)
# --------------------------------------------------------------------------


class DevicePoller(QThread):
    snapshot = Signal(list)      # list[DeviceState]
    error = Signal(str)

    def __init__(self, adb: Adb, interval: float = 3.0, parent=None):
        super().__init__(parent)
        self.adb = adb
        self.interval = max(1.0, float(interval))
        self._stop = False
        self._force = False
        self._tick = 0

    def stop(self):
        self._stop = True

    def request_now(self):
        self._force = True

    def run(self):
        while not self._stop:
            t0 = time.time()
            try:
                devices = self.adb.devices()
                self._tick += 1
                for d in devices:
                    if d.state == "device":
                        info = self.adb.enrich(d.serial)
                        d.manufacturer = info["manufacturer"]
                        d.android = info["android"]
                        d.res_w = info["res_w"]
                        d.res_h = info["res_h"]
                        if self._tick % 2 == 1:      # live read every ~6s
                            d.battery, d.charging = self.adb.battery(d.serial)
                            ainfo = self.adb.audio_info(d.serial)
                            d.vol_level = ainfo.get("level")
                            d.vol_max = ainfo.get("max", 0)
                            d.muted = bool(ainfo.get("muted", False))
                        else:
                            # in-between ticks: keep showing the last known %
                            d.battery, d.charging = self.adb.cached_battery(d.serial)
                            ainfo = self.adb.cached_audio(d.serial)
                            d.vol_level = ainfo.get("level")
                            d.vol_max = ainfo.get("max", 0)
                            d.muted = bool(ainfo.get("muted", False))
                self.snapshot.emit(devices)
            except Exception as e:  # pragma: no cover
                self.error.emit(str(e))
            remain = self.interval - (time.time() - t0)
            while remain > 0 and not self._stop:
                if self._force:
                    break
                step_ms = min(250, max(40, int(remain * 1000)))
                self.msleep(step_ms)
                remain -= step_ms / 1000.0
            self._force = False


# --------------------------------------------------------------------------
# Grid layout
# --------------------------------------------------------------------------


def compute_layout(count: int, area_w: float, area_h: float,
                   aspects: list, gap: float = 10.0) -> list:
    """Pick cols/rows maximizing per-window area; fit each window's own aspect
    into its cell (centered). Returns outer rects (x, y, w, h) in desktop coords."""
    if count <= 0:
        return []
    avg_a = sum(aspects) / len(aspects) if aspects else 0.46
    best = None
    best_score = None
    for cols in range(1, count + 1):
        rows = math.ceil(count / cols)
        cell_w = (area_w - gap * (cols - 1)) / cols
        cell_h = (area_h - gap * (rows - 1)) / rows
        if cell_w <= 20 or cell_h <= 20:
            continue
        w = min(cell_w, cell_h * avg_a)
        score = (w * (w / avg_a), -rows, -cols)
        if best_score is None or score > best_score:
            best_score = score
            best = (cols, rows, cell_w, cell_h)
    if best is None:
        return []
    cols, rows, cell_w, cell_h = best
    block_w = cols * cell_w + (cols - 1) * gap
    block_h = rows * cell_h + (rows - 1) * gap
    ox = (area_w - block_w) / 2
    oy = (area_h - block_h) / 2
    rects = []
    for i in range(count):
        r, c = divmod(i, cols)
        # fit this window's own aspect into the cell so scrcpy never has to
        # re-resize afterwards (mixed portrait/landscape stays clean)
        a = aspects[i] if i < len(aspects) and aspects[i] > 0.05 else avg_a
        w = min(cell_w, cell_h * a)
        h = w / a
        x = ox + c * (cell_w + gap) + (cell_w - w) / 2
        y = oy + r * (cell_h + gap) + (cell_h - h) / 2
        rects.append((int(x), int(y), int(w), int(h)))
    return rects


# --------------------------------------------------------------------------
# Window tilers
# --------------------------------------------------------------------------


class X11Tiler:
    name = "xdotool"

    def __init__(self):
        self.xdotool = shutil.which("xdotool")
        self.available = bool(self.xdotool) and bool(os.environ.get("DISPLAY"))

    def screen_area(self):
        if not self.available:
            return (0, 0, 1920, 1080)
        r = run_cmd([self.xdotool, "getdisplaygeometry"], timeout=4)
        try:
            w, h = (int(v) for v in r.stdout.split())
            return (0, 0, w, h)
        except (ValueError, AttributeError, TypeError):
            return (0, 0, 1920, 1080)

    def find_window(self, title: str, retries: int = 10, delay: float = 0.35):
        if not self.available:
            return None
        pattern = "^" + re.escape(title) + "$"
        for _ in range(retries):
            r = run_cmd([self.xdotool, "search", "--onlyvisible", "--name", pattern], timeout=4)
            if r and r.stdout.strip():
                try:
                    return int(r.stdout.strip().splitlines()[0].strip())
                except ValueError:
                    pass
            time.sleep(delay)
        return None

    def frame_extents(self, wid: int):
        """_NET_FRAME_EXTENTS = (left, right, top, bottom); zeros when unknown."""
        xprop = shutil.which("xprop")
        if not xprop:
            return (0, 0, 0, 0)
        r = run_cmd([xprop, "-id", str(wid), "_NET_FRAME_EXTENTS"], timeout=4)
        if r and r.stdout:
            m = re.search(r"=\s*(\d+),\s*(\d+),\s*(\d+),\s*(\d+)", r.stdout)
            if m:
                return tuple(int(g) for g in m.groups())
        return (0, 0, 0, 0)

    def window_geometry(self, wid: int):
        """Client-area geometry (x, y, w, h) of a window, or None."""
        if not self.available:
            return None
        r = run_cmd([self.xdotool, "getwindowgeometry", "--shell", str(wid)], timeout=4)
        if not r:
            return None
        vals = {}
        for line in r.stdout.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                vals[k.strip()] = v.strip()
        try:
            return (int(vals["X"]), int(vals["Y"]),
                    int(vals["WIDTH"]), int(vals["HEIGHT"]))
        except (KeyError, ValueError):
            return None

    def place(self, wid: int, rect, borderless: bool = False) -> bool:
        if not self.available:
            return False
        x, y, w, h = rect
        if not borderless:
            l, rgt, t, b = self.frame_extents(wid)
            # put the *outer frame* on the cell: shrink client accordingly
            x += l
            y += t
            w = max(80, w - l - rgt)
            h = max(80, h - t - b)
        ok = True
        for args in (["windowmove", str(wid), str(int(x)), str(int(y))],
                     ["windowsize", str(wid), str(int(w)), str(int(h))]):
            rr = run_cmd([self.xdotool] + args, timeout=4)
            if rr is None or rr.returncode != 0:
                ok = False
        return ok


class WinTiler:
    name = "win32"

    def __init__(self):
        self.available = IS_WINDOWS
        self._user32 = None
        if IS_WINDOWS:
            try:
                import ctypes
                self._user32 = ctypes.windll.user32
            except Exception:
                self.available = False

    def screen_area(self):
        if not self.available:
            return (0, 0, 1920, 1080)
        import ctypes

        class RECT(ctypes.Structure):
            _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                        ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

        rect = RECT()
        self._user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0)  # SPI_GETWORKAREA
        return (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)

    def find_window(self, title: str, retries: int = 10, delay: float = 0.35):
        if not self.available:
            return None
        for _ in range(retries):
            hwnd = self._user32.FindWindowW(None, title)
            if hwnd:
                return int(hwnd)
            time.sleep(delay)
        return None

    def window_geometry(self, wid: int):
        if not self.available:
            return None
        import ctypes

        class RECT(ctypes.Structure):
            _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                        ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

        rect = RECT()
        if not self._user32.GetWindowRect(int(wid), ctypes.byref(rect)):
            return None
        return (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)

    def place(self, wid: int, rect, borderless: bool = False) -> bool:
        if not self.available:
            return False
        x, y, w, h = rect
        SWP_NOZORDER = 0x0004
        SWP_NOACTIVATE = 0x0010
        return bool(self._user32.SetWindowPos(wid, None, int(x), int(y),
                                              int(w), int(h),
                                              SWP_NOZORDER | SWP_NOACTIVATE))


def make_tiler():
    return WinTiler() if IS_WINDOWS else X11Tiler()


# --------------------------------------------------------------------------
# Stream management
# --------------------------------------------------------------------------


@dataclass
class StreamOpts:
    bitrate: str = "4M"
    max_size: int = 0
    audio: bool = False
    stay_awake: bool = True
    borderless: bool = False
    auto_restart: bool = True


def window_title(serial: str) -> str:
    return f"PhoneDeck::{serial}"


def build_scrcpy_cmd(scrcpy: str, serial: str, opts: StreamOpts, pos=None) -> list:
    cmd = [scrcpy, "-s", serial, f"--window-title={window_title(serial)}"]
    if opts.max_size and opts.max_size > 0:
        cmd += ["-m", str(opts.max_size)]
    if opts.bitrate:
        cmd += ["-b", str(opts.bitrate)]
    if not opts.audio:
        cmd.append("--no-audio")
    if opts.stay_awake:
        cmd.append("--stay-awake")
    if opts.borderless:
        cmd.append("--window-borderless")
    if pos:
        cmd += [f"--window-x={pos[0]}", f"--window-y={pos[1]}"]
    return cmd


@dataclass
class StreamState:
    serial: str
    running: bool = False
    desired: bool = False          # user wants it up (drives auto-resume)
    ever_started: bool = False
    blocked: bool = False          # auto-restart off + stream ended -> manual only
    pid: Optional[int] = None
    started_at: float = 0.0
    attempts: int = 0
    next_retry: float = 0.0
    last_exit: Optional[int] = None
    message: str = ""


# --------------------------------------------------------------------------
# Embedded video pipeline
# --------------------------------------------------------------------------

# Embedding = reparenting scrcpy's own window into the app; that needs X11
# tooling. Without it, streams run as their own top-level windows.
EMBED_SUPPORTED = IS_LINUX


def x_search_window(xdotool: str, title: str) -> Optional[int]:
    """Window id of the (first) window whose title matches, else None."""
    r = run_cmd([xdotool, "search", "--name", "^" + re.escape(title) + "$"],
                timeout=4)
    if r and r.stdout.strip():
        try:
            return int(r.stdout.strip().splitlines()[0].strip())
        except ValueError:
            pass
    return None


def x_reparent(xdotool: str, wid: int, parent_wid: int) -> bool:
    r = run_cmd([xdotool, "windowreparent", str(wid), str(parent_wid)],
                timeout=4)
    return bool(r and r.returncode == 0)


def x_move_resize(xdotool: str, wid: int, x: int, y: int, w: int, h: int) -> bool:
    run_cmd([xdotool, "windowmove", str(wid), str(x), str(y)], timeout=4)
    r = run_cmd([xdotool, "windowsize", str(wid), str(w), str(h)], timeout=4)
    return bool(r and r.returncode == 0)


def x_window_geometry(xdotool: str, wid: int):
    """(x, y, w, h) of a window's client area, or None if it cannot be read."""
    r = run_cmd([xdotool, "getwindowgeometry", "--shell", str(wid)], timeout=4)
    if not r:
        return None
    vals = {}
    for line in r.stdout.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            vals[k.strip()] = v.strip()
    try:
        return (int(vals["X"]), int(vals["Y"]),
                int(vals["WIDTH"]), int(vals["HEIGHT"]))
    except (KeyError, ValueError):
        return None


def x_window_gone(xdotool: str, wid: int) -> bool:
    r = run_cmd([xdotool, "getwindowname", str(wid)], timeout=4)
    return r is None or r.returncode != 0


class StreamFeed(QtCore.QObject):
    """One scrcpy process per device, with its video window embedded in the app.

    scrcpy renders the phone screen into its own SDL window. PhoneDeck finds
    that window (by its unique title) and *reparents* it into the device
    card's video host widget — the stream then lives inside PhoneDeck,
    rendered by scrcpy itself, with scrcpy's native input (click = tap,
    drag = swipe, right-click = Back, keyboard types into the phone).

    Popping out reparents the same window into the popped-out window and
    re-embedding reparents it back — the scrcpy process, and therefore the
    stream, never restarts.

    scrcpy sizes its own window to the video's aspect ratio (including on
    rotation); `geometry` reports that, and the card adapts its video area
    so landscape games get a landscape view instead of a letterboxed strip.
    """
    died = Signal(str)             # pipeline stopped unexpectedly
    geometry = Signal(int, int)    # scrcpy window size (w, h) — video aspect
    embedded = Signal(bool)        # window reparented into the app (or not)

    def __init__(self, scrcpy: str, serial: str, opts, parent=None):
        super().__init__(parent)
        self.scrcpy_path = scrcpy
        self.serial = serial
        self.opts = opts
        self.scrcpy_proc: Optional[subprocess.Popen] = None
        self._stop = False
        self._host = None               # QWidget the window is embedded into
        self._wid: Optional[int] = None
        self._embedded_parent: Optional[int] = None
        self._win_size = None           # last observed (w, h)
        self._last_host_size = None     # host size we last forced the child to
        self._lock = threading.Lock()
        self._watch: Optional[threading.Thread] = None
        self._scrcpy_log = None
        self.xdotool = shutil.which("xdotool")

    # -- lifecycle -------------------------------------------------------------
    @property
    def alive(self) -> bool:
        if self._stop:
            return False
        p = self.scrcpy_proc
        return p is not None and p.poll() is None

    @property
    def window_size(self):
        return self._win_size

    @property
    def is_embedded(self) -> bool:
        return self._wid is not None and self._embedded_parent is not None

    def start(self) -> bool:
        self._stop = False
        if not self.xdotool or not os.environ.get("DISPLAY"):
            self.died.emit("no X11 tooling (xdotool/DISPLAY) — cannot embed")
            return False
        cmd = build_scrcpy_cmd(self.scrcpy_path, self.serial, self.opts)
        cmd.append("--window-borderless")   # clean embedded child window
        env = dict(os.environ)
        env["SDL_VIDEODRIVER"] = "x11"
        kw = popen_kwargs()
        kw["env"] = env
        logdir = os.path.join(config_dir(), "logs")
        try:
            os.makedirs(logdir, exist_ok=True)
            safe = re.sub(r"[^A-Za-z0-9_.-]", "_", self.serial)
            self._scrcpy_log = open(os.path.join(logdir, f"{safe}.scrcpy.log"), "wb")
            kw["stderr"] = self._scrcpy_log
        except OSError:
            self._scrcpy_log = None
        try:
            self.scrcpy_proc = subprocess.Popen(cmd, **kw)
        except OSError as e:
            self._kill()
            self.died.emit(f"failed to start scrcpy: {e}")
            return False
        self._watch = threading.Thread(target=self._watch_loop, daemon=True)
        self._watch.start()
        return True

    def _report_window_size(self, w: int, h: int):
        """Emit a window-size observation as the video's aspect — unless it
        is just the forced-host echo (the size we last forced the child to),
        which carries no orientation information."""
        if self._last_host_size == (w, h):
            return
        self.geometry.emit(w, h)

    def register_host(self, widget):
        """Embed the scrcpy window into `widget` (a card view or pop-out)."""
        with self._lock:
            self._host = widget
            try:
                host_wid = int(widget.winId())
            except (RuntimeError, TypeError, ValueError):
                host_wid = None
            if (self._wid is not None and host_wid is not None
                    and self._embedded_parent != host_wid):
                self._embed_locked(widget)

    def detach_host(self, widget=None):
        with self._lock:
            if widget is None or self._host is widget:
                self._host = None

    def stop(self):
        self._stop = True
        self._kill()
        if self._scrcpy_log is not None:
            try:
                self._scrcpy_log.close()
            except OSError:
                pass
            self._scrcpy_log = None

    def _kill(self):
        p = self.scrcpy_proc
        if p is not None:
            try:
                p.terminate()
                try:
                    p.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    p.kill()
            except OSError:
                pass

    # -- embedding -------------------------------------------------------------
    def _embed_locked(self, widget) -> bool:
        try:
            host_wid = int(widget.winId())
        except (RuntimeError, TypeError, ValueError):
            return False
        # report scrcpy's own window size before overwriting it: scrcpy
        # sizes its window to the video (and re-sizes on rotation) — that is
        # the source of truth for the card's video area
        geo = x_window_geometry(self.xdotool, self._wid)
        if geo and geo[2] > 0 and geo[3] > 0 \
                and self._win_size != (geo[2], geo[3]):
            self._win_size = (geo[2], geo[3])
            self._report_window_size(geo[2], geo[3])
        ok = x_reparent(self.xdotool, self._wid, host_wid)
        if ok:
            w, h = max(1, widget.width()), max(1, widget.height())
            x_move_resize(self.xdotool, self._wid, 0, 0, w, h)
            self._embedded_parent = host_wid
            self._win_size = (w, h)   # forced size — not a video-size signal
            self._last_host_size = (w, h)
            self.embedded.emit(True)
        return ok

    # -- watch thread ------------------------------------------------------------
    def _report_death(self):
        reason = "stream ended"
        lf = self._scrcpy_log
        if lf is not None:
            try:
                lf.flush()
                with open(lf.name, "rb") as f:
                    f.seek(max(0, os.fstat(f.fileno()).st_size - 4000))
                    tail = f.read().decode("utf-8", "replace")
                good = [l for l in tail.splitlines() if l.strip()]
                if good:
                    reason = good[-1].strip()[:140]
            except OSError:
                pass
        rc = self.scrcpy_proc.poll() if self.scrcpy_proc is not None else None
        self.died.emit(f"{reason} (exit {rc})" if rc is not None else reason)

    def _watch_loop(self):
        title = window_title(self.serial)
        started = time.time()
        missing_since: Optional[float] = None
        while not self._stop:
            proc = self.scrcpy_proc
            if proc is not None and proc.poll() is not None:
                self._report_death()
                return

            wid = self._wid
            if wid is not None and x_window_gone(self.xdotool, wid):
                with self._lock:
                    self._wid = None
                    self._embedded_parent = None
                missing_since = time.time()
            elif wid is None:
                if missing_since is None:
                    if time.time() - started > 45:
                        self.died.emit("stream window never appeared")
                        return
                elif time.time() - missing_since > 15:
                    self.died.emit("stream window disappeared")
                    return
                found = x_search_window(self.xdotool, title)
                if found is not None:
                    with self._lock:
                        self._wid = found
                        host = self._host
                    missing_since = None
                    # scrcpy maps its window at a placeholder size first, then
                    # resizes it to the video's aspect ratio when the first
                    # frame arrives (and again on rotation). Give it a moment
                    # to settle, then report that size BEFORE we force the
                    # host's size — the card adapts to the real orientation
                    # instead of letterboxing into a placeholder-shaped box.
                    time.sleep(1.2)
                    if self._stop:
                        return
                    geo0 = x_window_geometry(self.xdotool, found)
                    if geo0 and geo0[2] > 0 and geo0[3] > 0:
                        self._win_size = (geo0[2], geo0[3])
                        self._report_window_size(geo0[2], geo0[3])
                    if host is not None:
                        # pre-position over the host, then embed — minimises
                        # the flash of the standalone window. Move only: the
                        # resize to the host size happens inside _embed_locked,
                        # AFTER it has reported scrcpy's native window size.
                        try:
                            gp = host.mapToGlobal(QtCore.QPoint(0, 0))
                            sw = geo0[2] if (geo0 and geo0[2] > 0) else 640
                            sh = geo0[3] if (geo0 and geo0[3] > 0) else 360
                            x_move_resize(self.xdotool, found, gp.x(), gp.y(),
                                          sw, sh)
                        except (RuntimeError, AttributeError):
                            pass
                        self._embed_locked(host)
                time.sleep(0.4)
                continue

            with self._lock:
                host = self._host
            # (re-)embed whenever the host changed or the window is detached
            if host is not None:
                try:
                    host_wid = int(host.winId())
                except (RuntimeError, TypeError, ValueError):
                    host_wid = None
                if host_wid is not None and self._embedded_parent != host_wid:
                    with self._lock:
                        self._embed_locked(host)

            # track geometry — scrcpy sizes its window to the video's aspect
            # ratio; that is the source of truth for the card's video area
            geo = x_window_geometry(self.xdotool, wid)
            if geo and geo[2] > 0 and geo[3] > 0:
                if self._win_size is None or self._win_size != (geo[2], geo[3]):
                    self._win_size = (geo[2], geo[3])
                    self._report_window_size(geo[2], geo[3])

            # keep the child window filling its host widget — but only when
            # the host itself changed size; a scrcpy-side resize (rotation)
            # is handled by the geometry tracker above, not overwritten here
            if host is not None and self.is_embedded:
                try:
                    hw, hh = max(1, host.width()), max(1, host.height())
                except RuntimeError:
                    hw = hh = 0
                if hw and hh and (hw, hh) != self._last_host_size:
                    self._last_host_size = (hw, hh)
                    x_move_resize(self.xdotool, wid, 0, 0, hw, hh)
                    self._win_size = (hw, hh)
            time.sleep(0.5)


class StreamManager(QtCore.QObject):
    changed = Signal(str)          # serial — state changed, UI refresh
    note = Signal(str)             # status-bar message
    geometry = Signal(str, int, int)   # serial, video w, h (from scrcpy window)

    def __init__(self, config: Config, scrcpy_path: str, parent=None):
        super().__init__(parent)
        self.config = config
        self.scrcpy = scrcpy_path
        self.states = {}
        self.procs = {}
        self.feeds = {}            # serial -> StreamFeed (embedded mode)
        self.logfiles = {}
        self.device_online = lambda serial: False   # replaced by MainWindow
        self._watchdog = QTimer(self)
        self._watchdog.setInterval(1000)
        self._watchdog.timeout.connect(self._tick)
        self._watchdog.start()

    def state(self, serial: str) -> StreamState:
        st = self.states.get(serial)
        if st is None:
            st = StreamState(serial=serial)
            self.states[serial] = st
        return st

    def is_running(self, serial: str) -> bool:
        st = self.state(serial)
        if not st.running:
            return False
        feed = self.feeds.get(serial)
        if feed is not None:
            return feed.alive
        proc = self.procs.get(serial)
        return bool(proc is not None and proc.poll() is None)

    def _auto_restart_ok(self, serial: str) -> bool:
        try:
            return bool(self.config.effective_opts(serial).auto_restart)
        except Exception:
            return True

    # -- control -------------------------------------------------------------
    def start(self, serial: str, opts=None, pos=None, desired: bool = True) -> bool:
        opts = opts or self.config.effective_opts(serial)
        st = self.state(serial)
        if desired:
            st.desired = True
        if self.is_running(serial):
            return True
        if not self.scrcpy:
            st.message = "scrcpy not found — install scrcpy to stream"
            self.changed.emit(serial)
            return False
        embed_ok = EMBED_SUPPORTED and shutil.which("xdotool") \
            and bool(os.environ.get("DISPLAY"))
        if embed_ok:
            return self._start_feed(serial, opts, desired)
        return self._start_windowed(serial, opts, pos, desired)

    def _start_feed(self, serial: str, opts, desired: bool) -> bool:
        st = self.state(serial)
        if not self.device_online(serial):
            st.message = "Device offline — stream starts when it reconnects"
            self.changed.emit(serial)
            return False
        feed = StreamFeed(self.scrcpy, serial, opts, parent=self)
        feed.died.connect(lambda reason, s=serial: self._on_feed_died(s, reason))
        feed.geometry.connect(
            lambda w, h, s=serial: self.geometry.emit(s, w, h))
        if not feed.start():
            self.feeds.pop(serial, None)
            return False
        self.feeds[serial] = feed
        self.procs[serial] = feed.scrcpy_proc
        st.running = True
        st.ever_started = True
        st.blocked = False
        st.pid = feed.scrcpy_proc.pid if feed.scrcpy_proc else None
        st.started_at = time.time()
        st.last_exit = None
        st.message = ""
        if desired:
            st.attempts = 0
            st.next_retry = 0.0
        self.note.emit(f"Started stream · {st.serial[:12]}")
        self.changed.emit(serial)
        return True

    def _start_windowed(self, serial: str, opts, pos, desired: bool) -> bool:
        """Fallback (Windows, or no xdotool): one scrcpy window per device."""
        st = self.state(serial)
        if not self.device_online(serial):
            st.message = "Device offline — stream starts when it reconnects"
            self.changed.emit(serial)
            return False
        cmd = build_scrcpy_cmd(self.scrcpy, serial, opts, pos=pos)
        # keep the last run's stderr per device for debugging exit reasons
        logf = None
        try:
            log_dir = os.path.join(config_dir(), "logs")
            os.makedirs(log_dir, exist_ok=True)
            safe = re.sub(r"[^A-Za-z0-9_.-]", "_", serial)
            logf = open(os.path.join(log_dir, f"{safe}.log"), "wb")
        except OSError:
            logf = None
        kw = popen_kwargs()
        if IS_LINUX and os.environ.get("DISPLAY"):
            # force X11 (XWayland) so stream windows land where the tiler works
            env = dict(os.environ)
            env["SDL_VIDEODRIVER"] = "x11"
            kw["env"] = env
        if logf is not None:
            kw["stderr"] = logf
        try:
            proc = subprocess.Popen(cmd, **kw)
        except OSError as e:
            if logf:
                logf.close()
            st.message = f"Failed to start scrcpy: {e}"
            self.changed.emit(serial)
            return False
        if logf is not None:
            self.logfiles[serial] = logf
        self.procs[serial] = proc
        st.running = True
        st.ever_started = True
        st.blocked = False
        st.pid = proc.pid
        st.started_at = time.time()
        st.last_exit = None
        st.message = ""
        if desired:
            st.attempts = 0
            st.next_retry = 0.0
        self.note.emit(f"Started stream · {st.serial[:12]}")
        self.changed.emit(serial)
        return True

    def stop(self, serial: str, quiet: bool = False) -> bool:
        st = self.state(serial)
        st.desired = False
        st.next_retry = 0.0
        st.attempts = 0
        st.blocked = False
        feed = self.feeds.pop(serial, None)
        if feed is not None:
            feed.stop()
        proc = self.procs.pop(serial, None)
        lf = self.logfiles.pop(serial, None)
        if lf is not None:
            try:
                lf.close()
            except OSError:
                pass
        if proc is not None:
            try:
                proc.terminate()
                try:
                    proc.wait(timeout=2.5)
                except subprocess.TimeoutExpired:
                    proc.kill()
            except OSError:
                pass
        was = st.running
        st.running = False
        st.pid = None
        st.started_at = 0.0
        if not quiet:
            st.message = ""
            self.note.emit(f"Stopped stream · {serial[:12]}")
        self.changed.emit(serial)
        return was

    def stop_all(self, quiet: bool = True):
        for serial in list(self.procs.keys()):
            self.stop(serial, quiet=quiet)
        for feed in list(self.feeds.values()):
            feed.stop()
        self.feeds.clear()
        for st in self.states.values():
            st.desired = False
            st.next_retry = 0.0
            st.blocked = False

    def restart(self, serial: str) -> bool:
        self.stop(serial, quiet=True)
        return self.start(serial)

    def reconcile(self, devices: dict) -> list:
        """Hard-refresh pass: every desired stream whose device is online gets
        restarted *now* — backoff and auto-restart-block states are ignored.
        Returns the serials that were (re)started."""
        restarted = []
        for serial in list(self.states.keys()):
            st = self.state(serial)
            if not st.desired or self.is_running(serial):
                continue
            d = devices.get(serial)
            if not (d and d.online):
                continue
            st.blocked = False
            st.attempts = 0
            st.next_retry = 0.0
            restarted.append(serial)
        for serial in restarted:
            self.start(serial)
        return restarted

    # -- watchdog --------------------------------------------------------------
    def _on_feed_died(self, serial: str, reason: str):
        st = self.state(serial)
        feed = self.feeds.pop(serial, None)
        already = serial not in self.procs
        self.procs.pop(serial, None)
        if feed is not None:
            feed.stop()
        if already and not st.running:
            return                      # the proc-exit path handled it
        st.running = False
        st.pid = None
        if not st.desired:
            st.message = ""
            self.changed.emit(serial)
            return
        if not self._auto_restart_ok(serial):
            st.blocked = True
            st.next_retry = 0.0
            st.message = "Stream ended — auto-restart is off for this device"
            self.changed.emit(serial)
            return
        now = time.time()
        base = float(self.config.data.get("restart_base_s", 2.0))
        cap = float(self.config.data.get("restart_cap_s", 30.0))
        if st.started_at and now - st.started_at > 120:
            st.attempts = 0             # stable long enough -> reset backoff
        st.attempts += 1
        delay = min(cap, base * (2 ** (st.attempts - 1)))
        st.next_retry = now + delay
        st.message = f"{reason} — restarting in {delay:.0f}s"
        self.changed.emit(serial)

    def _tick(self):
        now = time.time()
        base = float(self.config.data.get("restart_base_s", 2.0))
        cap = float(self.config.data.get("restart_cap_s", 30.0))
        for serial in list(self.states.keys()):
            st = self.state(serial)
            proc = self.procs.get(serial)

            if proc is not None:
                rc = proc.poll()
                if rc is None:
                    continue
                # scrcpy exited on its own (device pulled, crash, ...)
                uptime = now - st.started_at if st.started_at else 0.0
                self.procs.pop(serial, None)
                feed = self.feeds.pop(serial, None)
                if feed is not None:
                    feed.stop()
                lf = self.logfiles.pop(serial, None)
                if lf is not None:
                    try:
                        lf.close()
                    except OSError:
                        pass
                st.running = False
                st.pid = None
                st.last_exit = rc
                if uptime > 120:
                    st.attempts = 0            # stable long enough -> reset backoff
                if not st.desired:
                    st.message = ""
                    self.changed.emit(serial)
                    continue
                if not self.device_online(serial):
                    st.message = "Device offline — stream resumes when reconnected"
                    st.next_retry = 0.0
                    self.changed.emit(serial)
                    continue
                if not self._auto_restart_ok(serial):
                    st.blocked = True
                    st.next_retry = 0.0
                    st.message = "Stream exited — auto-restart is off for this device"
                    self.changed.emit(serial)
                    continue
                st.attempts += 1
                delay = min(cap, base * (2 ** (st.attempts - 1)))
                st.next_retry = now + delay
                st.message = f"Stream exited (code {rc}) — restarting in {delay:.0f}s"
                self.changed.emit(serial)
                continue

            # no process: desired streams get resumed / retried here
            if not st.desired or st.running or not st.ever_started:
                continue
            if st.blocked:
                continue
            if not self.device_online(serial):
                msg = "Device offline — stream resumes when reconnected"
                if st.message != msg:
                    st.message = msg
                    self.changed.emit(serial)
                continue
            if st.next_retry == 0.0:
                # came back online after an offline period -> resume now
                self.note.emit(f"Resuming stream · {serial[:12]}")
                self.start(serial, desired=True)
                continue
            if now >= st.next_retry:
                st.next_retry = 0.0
                self.note.emit(f"Auto-restarting stream · {serial[:12]} "
                               f"(attempt {st.attempts})")
                self.start(serial, desired=True)
            else:
                left = max(0, int(st.next_retry - now))
                msg = f"Restarting in {left}s…"
                if st.message != msg:
                    st.message = msg
                    self.changed.emit(serial)


# --------------------------------------------------------------------------
# UI widgets
# --------------------------------------------------------------------------


def _paint_volume(p: QtGui.QPainter, pct, muted: bool):
    """Shared speaker-icon painting (widget + button icon)."""
    active = (not muted) and pct is not None and pct > 0
    col = QtGui.QColor(C_ACCENT_HI if active else C_MUTED)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    p.setPen(QtCore.Qt.PenStyle.NoPen)
    p.setBrush(col)
    p.drawRect(QtCore.QRectF(2, 6.5, 3.5, 5))          # speaker back
    tri = QtGui.QPolygonF([QtCore.QPointF(5.5, 6.5), QtCore.QPointF(10, 2.5),
                           QtCore.QPointF(10, 15.5), QtCore.QPointF(5.5, 11.5)])
    p.drawPolygon(tri)                                 # speaker cone
    if active:
        pen = QtGui.QPen(col)
        pen.setWidthF(1.5)
        pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        if pct > 5:
            p.drawArc(QtCore.QRectF(11.5, 5.5, 5.5, 7), -60 * 16, 120 * 16)
        if pct > 40:
            p.drawArc(QtCore.QRectF(13.5, 3, 8, 12), -55 * 16, 110 * 16)
        if pct > 75:
            p.drawArc(QtCore.QRectF(15.5, 0.5, 10.5, 17), -50 * 16, 100 * 16)
    if muted:
        pen = QtGui.QPen(QtGui.QColor(C_DANGER))
        pen.setWidthF(1.8)
        pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawLine(QtCore.QPointF(13, 5), QtCore.QPointF(21, 13))


class VolumeWidget(QtWidgets.QWidget):
    """Painted speaker icon — wave bars follow the level, slash when muted."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(26, 18)
        self._pct = None
        self._muted = False

    def set_values(self, pct, muted: bool):
        self._pct = pct
        self._muted = muted
        self.update()

    def paintEvent(self, ev):  # noqa: N802
        p = QtGui.QPainter(self)
        _paint_volume(p, self._pct, self._muted)
        p.end()


_VOL_ICONS = {}


def volume_icon(muted: bool) -> QtGui.QIcon:
    """Small painted speaker icon for the card mute button (cached)."""
    if muted not in _VOL_ICONS:
        pm = QtGui.QPixmap(26, 18)
        pm.fill(QtCore.Qt.GlobalColor.transparent)
        pp = QtGui.QPainter(pm)
        _paint_volume(pp, 0 if muted else 60, muted)
        pp.end()
        _VOL_ICONS[muted] = QtGui.QIcon(pm)
    return _VOL_ICONS[muted]


class BatteryWidget(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.level = None
        self.charging = False
        self.setFixedSize(46, 18)

    def set_values(self, level, charging: bool):
        self.level, self.charging = level, charging
        self.update()

    def paintEvent(self, ev):  # noqa: N802
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        body = QtCore.QRectF(0.5, (h - 13) / 2, w - 8.5, 12)
        p.setPen(QtGui.QPen(QtGui.QColor(C_MUTED), 1.4))
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(body, 3.5, 3.5)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(QtGui.QColor(C_MUTED))
        p.drawRoundedRect(QtCore.QRectF(w - 6.5, (h - 5) / 2, 3.5, 5), 1.5, 1.5)
        if self.level is not None:
            frac = max(0.0, min(1.0, self.level / 100.0))
            fill_w = max(2.0, (body.width() - 3) * frac)
            color = C_OK if self.level >= 50 else (C_WARN if self.level >= 20 else C_DANGER)
            if self.charging:
                color = C_ACCENT_HI
            p.setBrush(QtGui.QColor(color))
            inner = QtCore.QRectF(body.left() + 1.5, body.top() + 1.5,
                                  fill_w, body.height() - 3)
            p.drawRoundedRect(inner, 2, 2)
            if self.charging and fill_w > 8:
                p.setBrush(QtGui.QColor("#05130d"))
                cx, cy = body.left() + 1.5 + fill_w / 2, body.center().y()
                bolt = QtGui.QPolygonF([
                    QtCore.QPointF(cx + 1.5, cy - 4), QtCore.QPointF(cx - 2, cy + 0.5),
                    QtCore.QPointF(cx + 0.2, cy + 0.5), QtCore.QPointF(cx - 1.5, cy + 4),
                    QtCore.QPointF(cx + 2, cy - 0.5), QtCore.QPointF(cx - 0.2, cy - 0.5),
                ])
                p.drawPolygon(bolt)
        p.end()


class FlowLayout(QtWidgets.QLayout):
    """Wraps fixed-width cards into rows that reflow with the viewport."""

    def __init__(self, spacing: int = 14, margin: int = 2, parent=None):
        super().__init__(parent)
        self.setContentsMargins(margin, margin, margin, margin)
        self._spacing = spacing
        self._items = []

    def addItem(self, item):  # noqa: N802
        self._items.append(item)

    def count(self):  # noqa: N802
        return len(self._items)

    def itemAt(self, i):  # noqa: N802
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):  # noqa: N802
        if 0 <= i < len(self._items):
            self._items.pop(i)
            return True
        return False

    def hasHeightForWidth(self):  # noqa: N802
        return True

    def heightForWidth(self, w):  # noqa: N802
        return self._do_layout(w, test=True)

    def sizeHint(self):  # noqa: N802
        return QtCore.QSize(360, self._do_layout(720, test=True))

    def setGeometry(self, rect):  # noqa: N802
        super().setGeometry(rect)
        self._do_layout(rect.width(), test=False)

    def _do_layout(self, width: int, test: bool) -> int:
        sp = self._spacing
        cr = self.contentsRect()
        x, y = cr.x(), cr.y()
        row_h = 0
        for item in self._items:
            wdg = item.widget()
            if wdg is None or wdg.isHidden():
                continue
            sz = wdg.sizeHint()
            # never place narrower/shorter than the widget's fixed minimums —
            # using sizeHint alone made cards draw over each other
            w = max(sz.width(), wdg.minimumWidth())
            h = max(sz.height(), wdg.minimumHeight())
            if w <= 0 or h <= 0:
                continue
            if x > cr.x() and x + w > cr.x() + cr.width():
                x = cr.x()
                y += row_h + sp
                row_h = 0
            if not test:
                wdg.setGeometry(x, y, w, h)
            x += w + sp
            row_h = max(row_h, h)
        return y + row_h - cr.y() + self.contentsMargins().bottom()


class VideoView(QtWidgets.QWidget):
    """Host widget for a device's embedded scrcpy window.

    The scrcpy process renders the phone screen into its own X11 window;
    PhoneDeck reparents that window into this widget (see StreamFeed), so
    the video lives inside the app and all input goes through scrcpy's
    native handling (click = tap, drag = swipe, right-click = Back,
    keyboard types into the phone). This widget only paints the placeholder
    shown while no stream window covers it.
    """

    def __init__(self, serial: str, parent=None):
        super().__init__(parent)
        self.serial = serial
        self._feed = None
        self._placeholder = "Stream offline"
        self.setMinimumSize(150, 96)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setToolTip("Click / drag to control the phone — right-click = Back")

    # -- feed binding ----------------------------------------------------------
    def set_feed(self, feed):
        if self._feed is not None and self._feed is not feed:
            self._feed.detach_host(self)
        self._feed = feed
        if feed is not None:
            feed.register_host(self)
        self.update()

    def set_placeholder(self, text: str):
        if self._placeholder != text:
            self._placeholder = text
            self.update()

    # -- painting ----------------------------------------------------------------
    def paintEvent(self, ev):  # noqa: N802
        p = QtGui.QPainter(self)
        p.fillRect(self.rect(), QtGui.QColor("#0a0c11"))
        if self._placeholder:
            p.setPen(QtGui.QColor(C_MUTED))
            f = p.font()
            f.setPointSizeF(10.0)
            p.setFont(f)
            p.drawText(self.rect(), QtCore.Qt.AlignmentFlag.AlignCenter,
                       self._placeholder)
        p.end()


class PopoutWindow(QtWidgets.QWidget):
    """Detached single-stream window. Closing it re-embeds the stream into
    the card — the feed itself keeps running either way."""
    reembed = Signal(str)

    def __init__(self, serial: str, device_name: str, aspect: float = 0.46,
                 parent=None):
        super().__init__(parent, Qt.WindowType.Window)
        self.serial = serial
        self.setWindowTitle(window_title(serial))   # the tiler finds us by name
        self.setWindowIcon(make_app_icon())

        head = QtWidgets.QHBoxLayout()
        head.setSpacing(8)
        lbl = QtWidgets.QLabel(device_name or serial)
        lbl.setObjectName("CardTitle")
        btn_re = QtWidgets.QPushButton("⧉  Re-embed")
        btn_re.setToolTip("Move the stream back into the PhoneDeck card "
                          "(the stream keeps running)")
        btn_re.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_re.clicked.connect(lambda: self.reembed.emit(self.serial))
        head.addWidget(lbl)
        head.addStretch(1)
        head.addWidget(btn_re)

        self.video = VideoView(serial)
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 10)
        root.setSpacing(8)
        root.addLayout(head)
        root.addWidget(self.video, 1)

        # sane default: fit the device aspect inside 1280x820
        a = max(0.2, min(4.0, aspect or 0.46))
        h, w = 820.0, 820.0 * a
        if w > 1280.0:
            w, h = 1280.0, 1280.0 / a
        self.resize(max(320, int(w)), max(240, int(h)))

    def closeEvent(self, ev):  # noqa: N802
        self.reembed.emit(self.serial)
        ev.accept()


class DeviceCard(QtWidgets.QFrame):
    WIDTH = 336

    toggle_clicked = Signal(str)
    restart_clicked = Signal(str)
    popout_clicked = Signal(str)
    opts_changed = Signal(str, dict)
    volume_set = Signal(str, int)     # serial, target percent
    mute_toggle = Signal(str)         # serial

    def __init__(self, serial: str, parent=None):
        super().__init__(parent)
        self.serial = serial
        self.setObjectName("Card")
        self.setFixedWidth(self.WIDTH)
        self._dev = None
        self._st = StreamState(serial=serial)
        self._opts_visible = False
        self._vol_drag = False
        self._popped = False          # stream shown in a popped-out window
        self._cur_aspect = 9.0 / 19.5
        self._build_ui()

    # -- construction ----------------------------------------------------------
    def _build_ui(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(8)

        head = QtWidgets.QHBoxLayout()
        head.setSpacing(9)
        self.dot = QtWidgets.QLabel()
        self.dot.setFixedSize(11, 11)
        titles = QtWidgets.QVBoxLayout()
        titles.setSpacing(1)
        self.title = QtWidgets.QLabel(self.serial[:16])
        self.title.setObjectName("CardTitle")
        self.title.setMinimumWidth(0)
        self.sub = QtWidgets.QLabel("")
        self.sub.setObjectName("CardSub")
        self.sub.setMinimumWidth(0)
        titles.addWidget(self.title)
        titles.addWidget(self.sub)
        head.addLayout(titles)
        head.addStretch(1)
        self.batt_icon = BatteryWidget()
        self.batt_label = QtWidgets.QLabel("")
        self.batt_label.setObjectName("CardSub")
        head.addWidget(self.batt_icon, 0, Qt.AlignmentFlag.AlignVCenter)
        head.addWidget(self.batt_label, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(head)

        srow = QtWidgets.QHBoxLayout()
        self.state_label = QtWidgets.QLabel("Scanning…")
        self.state_label.setObjectName("StateLabel")
        self.up_label = QtWidgets.QLabel("")
        self.up_label.setObjectName("UpLabel")
        srow.addWidget(self.state_label)
        srow.addStretch(1)
        srow.addWidget(self.up_label)
        root.addLayout(srow)

        # control row first — always visible without scrolling
        acts = QtWidgets.QHBoxLayout()
        acts.setSpacing(8)
        self.btn_toggle = QtWidgets.QPushButton("▶  Start stream")
        self.btn_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle.clicked.connect(lambda: self.toggle_clicked.emit(self.serial))
        self.btn_restart = QtWidgets.QPushButton("⟳")
        self.btn_restart.setFixedWidth(38)
        self.btn_restart.setToolTip("Restart stream")
        self.btn_restart.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_restart.clicked.connect(lambda: self.restart_clicked.emit(self.serial))
        self.btn_popout = QtWidgets.QPushButton("⧉")
        self.btn_popout.setFixedWidth(38)
        self.btn_popout.setToolTip("Pop the stream out into its own window")
        self.btn_popout.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_popout.setEnabled(False)
        self.btn_popout.clicked.connect(lambda: self.popout_clicked.emit(self.serial))
        self.btn_opts = QtWidgets.QPushButton("▾")
        self.btn_opts.setFixedWidth(38)
        self.btn_opts.setToolTip("Stream settings for this device")
        self.btn_opts.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_opts.clicked.connect(self._toggle_opts)
        acts.addWidget(self.btn_toggle)
        acts.addWidget(self.btn_restart)
        acts.addWidget(self.btn_popout)
        acts.addWidget(self.btn_opts)
        acts.addStretch(1)
        root.addLayout(acts)

        # embedded live video — the stream runs headless (scrcpy --no-window);
        # frames are rendered here. Pop-out detaches it into its own window.
        self._video_w = self.WIDTH - 32
        self._video_h = self._video_height_for(self._cur_aspect)
        self.video = VideoView(self.serial)
        self.video.set_placeholder("Stream offline — press ▶ to start")
        self.video.setFixedSize(self._video_w, self._video_h)
        root.addWidget(self.video)

        # volume row: icon + slider + pct + mute toggle (phone media volume)
        vrow = QtWidgets.QHBoxLayout()
        vrow.setSpacing(8)
        self.vol_icon = VolumeWidget()
        self.vol_slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.vol_slider.setRange(0, 100)
        self.vol_slider.setEnabled(False)
        self.vol_slider.setToolTip("Phone media volume — drag and release to apply")
        self.vol_slider.sliderPressed.connect(self._vol_press)
        self.vol_slider.sliderReleased.connect(self._vol_commit)
        self.vol_pct_label = QtWidgets.QLabel("–")
        self.vol_pct_label.setObjectName("CardSub")
        self.vol_pct_label.setFixedWidth(36)
        self.vol_pct_label.setAlignment(
            QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
        self.btn_mute = QtWidgets.QPushButton()
        self.btn_mute.setFixedSize(34, 26)
        self.btn_mute.setIcon(volume_icon(False))
        self.btn_mute.setToolTip("Mute / unmute phone media volume")
        self.btn_mute.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mute.clicked.connect(lambda: self.mute_toggle.emit(self.serial))
        vrow.addWidget(self.vol_icon)
        vrow.addWidget(self.vol_slider, 1)
        vrow.addWidget(self.vol_pct_label)
        vrow.addWidget(self.btn_mute)
        root.addLayout(vrow)

        self.hint = QtWidgets.QLabel("")
        self.hint.setObjectName("HintLabel")
        self.hint.setWordWrap(True)
        # always reserve the hint line so card height never changes when a
        # status message appears/disappears (prevents grid reflow jumping)
        self.hint.setFixedHeight(32)
        root.addWidget(self.hint)

        # per-device settings panel (hidden until ▾)
        self.panel = QtWidgets.QFrame()
        self.panel.setObjectName("SettingsPanel")
        self.panel.hide()
        p_root = QtWidgets.QGridLayout(self.panel)
        p_root.setContentsMargins(12, 10, 12, 10)
        p_root.setHorizontalSpacing(10)
        p_root.setVerticalSpacing(7)

        self.cmb_bitrate = QtWidgets.QComboBox()
        self.cmb_bitrate.addItems(["2M", "4M", "8M", "16M"])
        self.cmb_maxsize = QtWidgets.QComboBox()
        self.cmb_maxsize.addItem("Native", 0)
        for v in (1920, 1600, 1280, 960):
            self.cmb_maxsize.addItem(str(v), v)
        self.chk_audio = QtWidgets.QCheckBox("Audio")
        self.chk_awake = QtWidgets.QCheckBox("Stay awake")
        self.chk_restart = QtWidgets.QCheckBox("Auto-restart")
        self.chk_borderless = QtWidgets.QCheckBox("Borderless")

        p_root.addWidget(QtWidgets.QLabel("Bitrate"), 0, 0)
        p_root.addWidget(self.cmb_bitrate, 0, 1)
        p_root.addWidget(QtWidgets.QLabel("Max size"), 1, 0)
        p_root.addWidget(self.cmb_maxsize, 1, 1)
        p_root.addWidget(self.chk_audio, 0, 2, 1, 2)
        p_root.addWidget(self.chk_awake, 1, 2)
        p_root.addWidget(self.chk_restart, 2, 2)
        p_root.addWidget(self.chk_borderless, 2, 3)
        note = QtWidgets.QLabel("Changes apply on next start / restart.")
        note.setObjectName("CardSub")
        p_root.addWidget(note, 3, 0, 1, 4)

        for chk in (self.chk_audio, self.chk_awake, self.chk_restart, self.chk_borderless):
            chk.stateChanged.connect(self._emit_opts)
        self.cmb_bitrate.currentIndexChanged.connect(lambda _=0: self._emit_opts())
        self.cmb_maxsize.currentIndexChanged.connect(lambda _=0: self._emit_opts())

        root.addWidget(self.panel)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed,
                           QtWidgets.QSizePolicy.Policy.Preferred)
        self._refresh()
        # lock a stable collapsed height so poll updates never reflow the grid;
        # the video area grows/shrinks with the device orientation instead
        self._chrome_h = max(self.sizeHint().height() - self._video_h, 120)
        self._base_h = self._chrome_h + self._video_h
        self.setFixedHeight(self._base_h)

    # -- embedded video sizing ---------------------------------------------------
    def _video_height_for(self, aspect: float) -> int:
        h = int(round(self._video_w / max(0.2, aspect)))
        # clamp so a row of cards stays on screen; very tall/short streams
        # letterbox slightly inside the area — pop out for a full-size view
        return max(120, min(560, h))

    def set_video_aspect(self, fw: int, fh: int):
        """Resize the video area to the stream's real orientation/aspect
        (fw/fh come from the scrcpy window, which scrcpy sizes to the video)."""
        if fw <= 0 or fh <= 0:
            return
        self.set_video_height(self._video_height_for(fw / fh))

    def set_video_height(self, h: int):
        if h == self._video_h:
            return
        self._chrome_h = self._base_h - self._video_h
        self._video_h = h
        self.video.setFixedSize(self._video_w, h)
        self._base_h = self._chrome_h + h
        self.setFixedHeight(self._base_h + (self.panel.sizeHint().height()
                                            if self._opts_visible else 0))
        w = self
        while w is not None:
            w.updateGeometry()
            w = w.parentWidget()

    def set_popped(self, popped: bool):
        self._popped = popped
        self._refresh()

    def _toggle_opts(self):
        self._opts_visible = not self._opts_visible
        self.panel.setVisible(self._opts_visible)
        self.btn_opts.setText("▴" if self._opts_visible else "▾")
        if self._opts_visible:
            self.setFixedHeight(self._base_h + self.panel.sizeHint().height())
        else:
            self.setFixedHeight(self._base_h)
        # nudge ancestors so the flow layout re-measures our new size
        w = self
        while w is not None:
            w.updateGeometry()
            w = w.parentWidget()

    def _emit_opts(self):
        if not self._opts_visible:
            return
        opts = {
            "bitrate": self.cmb_bitrate.currentText(),
            "max_size": self.cmb_maxsize.currentData() or 0,
            "audio": self.chk_audio.isChecked(),
            "stay_awake": self.chk_awake.isChecked(),
            "auto_restart": self.chk_restart.isChecked(),
            "borderless": self.chk_borderless.isChecked(),
        }
        self.opts_changed.emit(self.serial, opts)

    # -- state -----------------------------------------------------------------
    def _dot(self, color: str):
        self.dot.setStyleSheet(
            f"background:{color}; border-radius:5px;"
            "border:1px solid rgba(255,255,255,0.14);")

    HW_STATES = {
        "unauthorized": ("Unauthorized", C_WARN,
                         "Unlock the phone and accept the RSA fingerprint prompt."),
        "offline": ("Offline", C_DANGER,
                    "adb lists this device as offline — try reconnecting the cable."),
        "no permissions": ("No permissions", C_WARN,
                           "udev rules missing or adb server conflict: "
                           "adb kill-server && adb devices"),
        "bootloader": ("Bootloader", C_WARN, "Device is in bootloader / fastboot mode."),
        "recovery": ("Recovery", C_WARN, "Device is in recovery mode."),
        "sideload": ("Sideload", C_WARN, "Device is in sideload mode."),
    }

    def apply_device(self, d: DeviceState):
        self._dev = d
        full_name = d.name
        self.title.setText(
            self.title.fontMetrics().elidedText(
                full_name, Qt.TextElideMode.ElideRight, 160))
        self.title.setToolTip(full_name)
        bits = [d.short_serial]
        if d.android:
            bits.append(f"Android {d.android}")
        if d.res_w:
            bits.append(d.res_label())
        if d.transport and d.transport != "?":
            bits.append(d.transport)
        sub_text = "  ·  ".join(bits)
        self.sub.setText(
            self.sub.fontMetrics().elidedText(
                sub_text, Qt.TextElideMode.ElideRight, 192))
        self.sub.setToolTip(f"{full_name}\n{d.serial}")
        self.batt_icon.set_values(d.battery, d.charging)
        self.batt_label.setText(f"{d.battery}%" if d.battery is not None else "")
        pct = d.vol_pct
        if pct is not None:
            self.vol_slider.setEnabled(True)
            self.vol_slider.setToolTip(
                f"Phone media volume — {d.vol_level}/{d.vol_max}"
                + (" (muted)" if d.muted else ""))
            if not self._vol_drag and self.vol_slider.value() != pct:
                self.vol_slider.blockSignals(True)
                self.vol_slider.setValue(pct)
                self.vol_slider.blockSignals(False)
            self.vol_pct_label.setText(f"{pct}%")
        else:
            self.vol_slider.setEnabled(False)
            self.vol_pct_label.setText("–")
        self.vol_icon.set_values(pct, d.muted)
        self.btn_mute.setIcon(volume_icon(d.muted))
        a = d.aspect
        if abs(a - self._cur_aspect) > 0.04:
            self._cur_aspect = a
            self.set_video_height(self._video_height_for(a))
        self._refresh()

    def apply_stream(self, st: StreamState):
        self._st = st
        self._refresh()

    def _refresh(self):
        st, d = self._st, self._dev
        # toggle button
        if st.running:
            self.btn_toggle.setText("■  Stop")
            self.btn_toggle.setEnabled(True)
            self.btn_toggle.setStyleSheet(
                "background:#2a1719; border:1px solid #4b2327; color:#fca5a5;")
        else:
            self.btn_toggle.setText("▶  Start stream")
            self.btn_toggle.setStyleSheet("")
            self.btn_toggle.setEnabled(d is not None and d.online)
        # state line + hint
        if st.running:
            label, color, hint = "Streaming", C_OK, ""
        elif st.message:
            low = st.message.lower()
            color = C_WARN if any(k in low for k in ("restarting", "resume", "offline")) \
                else C_DANGER
            label = st.message.split("—")[0].strip()
            hint = st.message
        elif st.desired:
            label, color, hint = "Starting…", C_WARN, ""
        elif d is None:
            label, color, hint = "Scanning…", C_MUTED, ""
        elif not d.online:
            hw = self.HW_STATES.get(d.state, (d.state.title() or "Unknown", C_DANGER, ""))
            label, color, hint = hw[0], hw[1], hw[2]
        else:
            label, color, hint = "Connected", C_IDLE, ""
        self.state_label.setText(label)
        self.state_label.setStyleSheet(f"color:{color};")
        self._dot(color)
        self.hint.setText(hint)  # space always reserved; no visibility flips
        # video placeholder + pop-out button follow the stream state
        if self._popped:
            self.video.set_placeholder("Popped out — re-embed with ⧉")
        elif st.running:
            self.video.set_placeholder("")
        elif st.desired:
            self.video.set_placeholder("Starting…")
        elif d is None:
            self.video.set_placeholder("Waiting for device…")
        else:
            self.video.set_placeholder("Stream offline — press ▶ to start")
        self.btn_popout.setEnabled(st.running or self._popped)
        self.btn_popout.setToolTip(
            "Re-embed the stream into this card" if self._popped
            else "Pop the stream out into its own window")

    def set_uptime(self, seconds: float):
        if seconds <= 0:
            self.up_label.setText("")
            return
        seconds = int(seconds)
        h, rem = divmod(seconds, 3600)
        m, s = divmod(rem, 60)
        txt = f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"
        self.up_label.setText(f"up {txt}")

    def _vol_press(self):
        self._vol_drag = True

    def _vol_commit(self):
        self._vol_drag = False
        self.volume_set.emit(self.serial, self.vol_slider.value())

    def load_opts(self, opts: StreamOpts):
        self.cmb_bitrate.setCurrentText(opts.bitrate)
        idx = self.cmb_maxsize.findData(opts.max_size)
        if idx >= 0:
            self.cmb_maxsize.setCurrentIndex(idx)
        self.chk_audio.setChecked(opts.audio)
        self.chk_awake.setChecked(opts.stay_awake)
        self.chk_restart.setChecked(opts.auto_restart)
        self.chk_borderless.setChecked(opts.borderless)


class SettingsDialog(QtWidgets.QDialog):
    def __init__(self, config: Config, parent=None):
        super().__init__(parent)
        self.config = config
        self.setWindowTitle("PhoneDeck settings")
        self.setModal(True)
        self.setMinimumWidth(440)
        form = QtWidgets.QFormLayout()
        form.setContentsMargins(18, 16, 18, 12)
        form.setSpacing(10)

        self.cmb_bitrate = QtWidgets.QComboBox()
        self.cmb_bitrate.addItems(["2M", "4M", "8M", "16M"])
        self.cmb_maxsize = QtWidgets.QComboBox()
        self.cmb_maxsize.addItem("Native", 0)
        for v in (1920, 1600, 1280, 960):
            self.cmb_maxsize.addItem(str(v), v)
        self.chk_audio = QtWidgets.QCheckBox("Enable audio in streams")
        self.chk_awake = QtWidgets.QCheckBox("Keep device awake while streaming")
        self.chk_restart = QtWidgets.QCheckBox("Auto-restart streams that exit / resume on reconnect")
        self.chk_borderless = QtWidgets.QCheckBox("Borderless stream windows")
        self.chk_tile = QtWidgets.QCheckBox("Auto-tile windows after starting streams")
        self.chk_autostart = QtWidgets.QCheckBox(
            "Start all online streams automatically when PhoneDeck opens")

        d = config.defaults
        self.cmb_bitrate.setCurrentText(str(d.get("bitrate", "4M")))
        idx = self.cmb_maxsize.findData(int(d.get("max_size", 0) or 0))
        self.cmb_maxsize.setCurrentIndex(max(0, idx))
        self.chk_audio.setChecked(bool(d.get("audio", False)))
        self.chk_awake.setChecked(bool(d.get("stay_awake", True)))
        self.chk_restart.setChecked(bool(d.get("auto_restart", True)))
        self.chk_borderless.setChecked(bool(d.get("borderless", False)))
        self.chk_tile.setChecked(bool(config.data["ui"].get("auto_tile", True)))
        self.chk_autostart.setChecked(bool(config.data.get("autostart_streams", False)))

        form.addRow("Default bitrate", self.cmb_bitrate)
        form.addRow("Default max size", self.cmb_maxsize)
        form.addRow("", self.chk_audio)
        form.addRow("", self.chk_awake)
        form.addRow("", self.chk_restart)
        form.addRow("", self.chk_borderless)
        form.addRow("", self.chk_tile)
        form.addRow("", self.chk_autostart)

        btns = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok |
            QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        root = QtWidgets.QVBoxLayout(self)
        root.addLayout(form)
        root.addWidget(btns)

    def apply(self):
        d = self.config.defaults
        d["bitrate"] = self.cmb_bitrate.currentText()
        d["max_size"] = self.cmb_maxsize.currentData() or 0
        d["audio"] = self.chk_audio.isChecked()
        d["stay_awake"] = self.chk_awake.isChecked()
        d["auto_restart"] = self.chk_restart.isChecked()
        d["borderless"] = self.chk_borderless.isChecked()
        self.config.data["ui"]["auto_tile"] = self.chk_tile.isChecked()
        self.config.data["autostart_streams"] = self.chk_autostart.isChecked()
        self.config.save()


# --------------------------------------------------------------------------
# Window finder helper (keeps xdotool searches off the UI thread)
# --------------------------------------------------------------------------


class _CallJob(QtCore.QThread):
    """Run a blocking callable (adb key ops) off the UI thread."""
    done = Signal(object)   # None on success, Exception on failure

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn

    def run(self):
        try:
            self.fn()
            self.done.emit(None)
        except Exception as e:  # noqa: BLE001
            self.done.emit(e)


class _WindowFinder(QThread):
    result = Signal(int, str, bool, int, int)  # wid, serial, borderless, client w, h

    def __init__(self, tiler, serial: str, title: str, borderless: bool, parent=None):
        super().__init__(parent)
        self.tiler = tiler
        self.serial = serial
        self.title = title
        self.borderless = borderless

    def run(self):
        wid = self.tiler.find_window(self.title, retries=10, delay=0.35)
        w = h = 0
        if wid:
            # let scrcpy settle the window onto its video size before measuring,
            # and sanity-check the aspect — a transient startup geometry would
            # poison the whole grid computation
            time.sleep(0.9)
            for _ in range(3):
                geo = self.tiler.window_geometry(wid)
                if geo and geo[2] >= 100 and geo[3] >= 100:
                    a = geo[2] / geo[3]
                    if 0.2 <= a <= 6.0:
                        w, h = geo[2], geo[3]
                        break
                time.sleep(0.7)
        self.result.emit(wid or 0, self.serial, self.borderless, w, h)


# --------------------------------------------------------------------------
# Main window
# --------------------------------------------------------------------------


class MainWindow(QtWidgets.QMainWindow):
    def __init__(self, config: Config, autostart: bool = False):
        super().__init__()
        self.config = config
        self._autostart = autostart or bool(config.data.get("autostart_streams"))
        self._autostart_done = False
        self.setWindowTitle(f"{APP_NAME} — {APP_VERSION}")
        self.setWindowIcon(make_app_icon())
        self.resize(1024, 640)

        # tools ------------------------------------------------------------------
        adb_path = config.data["tools"].get("adb") or shutil.which("adb") or ""
        scrcpy_path = config.data["tools"].get("scrcpy") or shutil.which("scrcpy") or ""
        self.adb_path = adb_path
        self.scrcpy_path = scrcpy_path
        self.adb = Adb(adb_path) if adb_path else None
        self.tiler = make_tiler()

        self.devices = {}
        self.cards = {}
        self.popouts = {}          # serial -> PopoutWindow
        self._flow_items = {}
        self._order = []
        self._finders = []
        self._tile_pending = 0
        self._tile_placed = 0
        self._tile_serials = []
        self._tile_meas = {}
        self._jobs = []           # live _CallJob threads (kept alive by parent)
        self._muted_all = False   # toolbar mute-all state

        # stream manager (watchdog only needs a QCoreApplication event loop) -----
        self.manager = StreamManager(config, scrcpy_path, parent=self)
        self.manager.device_online = self._device_online
        self.manager.changed.connect(self._on_stream_changed)
        self.manager.geometry.connect(self._on_feed_geometry)
        self.manager.note.connect(lambda m: self.statusBar().showMessage(m, 5000))

        self._build_ui()
        self._restore_geometry()

        # poller last so snapshot handling finds a built UI ----------------------
        self.poller = None
        if self.adb:
            self.poller = DevicePoller(self.adb, config.data.get("poll_interval_s", 3.0),
                                       parent=self)
            self.poller.snapshot.connect(self._on_snapshot)
            self.poller.error.connect(lambda e: self.statusBar().showMessage(f"ADB error: {e}", 6000))
            self.poller.start()

        self._uptime_timer = QTimer(self)
        self._uptime_timer.setInterval(1000)
        self._uptime_timer.timeout.connect(self._tick_uptimes)
        self._uptime_timer.start()

        if not adb_path:
            self.statusBar().showMessage("adb not found — install Android platform-tools", 12000)
        if not scrcpy_path:
            self.statusBar().showMessage("scrcpy not found — install scrcpy to stream devices", 12000)
        elif EMBED_SUPPORTED and not (shutil.which("xdotool")
                                      and os.environ.get("DISPLAY")):
            self.statusBar().showMessage(
                "xdotool not found — streams open as separate windows instead "
                "of embedded views", 14000)
        if not self.tiler.available:
            self.statusBar().showMessage("Window tiling unavailable (needs xdotool + DISPLAY)", 9000)
        # clean up scrcpy windows orphaned by a previous (crashed) session
        QTimer.singleShot(4000, self._reap_orphan_windows)

    # -- UI construction ---------------------------------------------------------
    def _build_ui(self):
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        vroot = QtWidgets.QVBoxLayout(central)
        vroot.setContentsMargins(0, 0, 0, 0)
        vroot.setSpacing(0)

        toolbar = QtWidgets.QFrame()
        toolbar.setObjectName("Toolbar")
        tb = QtWidgets.QHBoxLayout(toolbar)
        tb.setContentsMargins(16, 10, 16, 10)
        tb.setSpacing(10)

        logo = QtWidgets.QLabel("▮▯")
        logo.setStyleSheet(f"color:{C_ACCENT_HI}; font-size:20px;")
        name_box = QtWidgets.QVBoxLayout()
        name_box.setSpacing(0)
        app_label = QtWidgets.QLabel(APP_NAME)
        app_label.setObjectName("AppName")
        sub_label = QtWidgets.QLabel(f"v{APP_VERSION} · multi-phone scrcpy deck")
        sub_label.setObjectName("AppSub")
        name_box.addWidget(app_label)
        name_box.addWidget(sub_label)

        self.count_label = QtWidgets.QLabel("scanning…")
        self.count_label.setObjectName("CountLabel")

        self.btn_start_all = QtWidgets.QPushButton("▶  Start all")
        self.btn_start_all.setObjectName("PrimaryBtn")
        self.btn_start_all.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_start_all.clicked.connect(self.start_all)
        self.btn_stop_all = QtWidgets.QPushButton("■  Stop all")
        self.btn_stop_all.setObjectName("DangerBtn")
        self.btn_stop_all.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_stop_all.clicked.connect(self.stop_all)
        self.btn_tile = QtWidgets.QPushButton("▦  Tile windows")
        self.btn_tile.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_tile.setToolTip("Arrange all stream windows into a grid")
        self.btn_tile.clicked.connect(lambda: self.tile_all(notify=True))
        self.btn_autotile = QtWidgets.QPushButton("Auto-tile")
        self.btn_autotile.setObjectName("ToggleBtn")
        self.btn_autotile.setCheckable(True)
        self.btn_autotile.setChecked(bool(self.config.data["ui"].get("auto_tile", True)))
        self.btn_autotile.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_autotile.toggled.connect(self._on_autotile_toggled)
        self.btn_mute_all = QtWidgets.QPushButton("Mute all")
        self.btn_mute_all.setToolTip("Mute or unmute media volume on every phone")
        self.btn_mute_all.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mute_all.clicked.connect(self._toggle_mute_all)
        self.btn_refresh = QtWidgets.QPushButton("⟳")
        self.btn_refresh.setFixedWidth(38)
        self.btn_refresh.setToolTip("Hard refresh — re-scan devices & restart streams now")
        self.btn_refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_refresh.clicked.connect(self._refresh_now)
        self.btn_settings = QtWidgets.QPushButton("⚙")
        self.btn_settings.setFixedWidth(38)
        self.btn_settings.setToolTip("Settings")
        self.btn_settings.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_settings.clicked.connect(self.open_settings)

        tb.addWidget(logo)
        tb.addLayout(name_box)
        tb.addSpacing(14)
        tb.addWidget(self.count_label)
        tb.addStretch(1)
        tb.addWidget(self.btn_start_all)
        tb.addWidget(self.btn_stop_all)
        tb.addWidget(self.btn_tile)
        tb.addWidget(self.btn_autotile)
        tb.addWidget(self.btn_mute_all)
        tb.addWidget(self.btn_refresh)
        tb.addWidget(self.btn_settings)
        vroot.addWidget(toolbar)

        self.stack = QtWidgets.QStackedWidget()
        vroot.addWidget(self.stack, 1)

        # empty state
        empty = QtWidgets.QWidget()
        ev = QtWidgets.QVBoxLayout(empty)
        ev.addStretch(1)
        icon = QtWidgets.QLabel("📱")
        icon.setStyleSheet("font-size:44px;")
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        t = QtWidgets.QLabel("No devices found")
        t.setObjectName("EmptyTitle")
        t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        b = QtWidgets.QLabel("Connect a phone with USB debugging enabled and accept\n"
                             "the RSA fingerprint prompt on its screen.")
        b.setObjectName("EmptyBody")
        b.setAlignment(Qt.AlignmentFlag.AlignCenter)
        h = QtWidgets.QLabel("PhoneDeck polls adb automatically every few seconds.\n"
                             "Run  adb devices  if a phone should show up here.")
        h.setObjectName("EmptyHint")
        h.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ev.addWidget(icon)
        ev.addSpacing(8)
        ev.addWidget(t)
        ev.addSpacing(4)
        ev.addWidget(b)
        ev.addSpacing(10)
        ev.addWidget(h)
        ev.addStretch(1.4)
        self.stack.addWidget(empty)

        # card grid
        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.viewport().setStyleSheet("background:transparent;")
        self._container = QtWidgets.QWidget()
        self.flow = FlowLayout(spacing=14, parent=self._container)
        self._container.setLayout(self.flow)
        self.scroll.setWidget(self._container)
        self.stack.addWidget(self.scroll)
        self.stack.setCurrentIndex(0)

        # status bar
        sb = self.statusBar()
        tools_bits = []
        if self.adb_path:
            tools_bits.append(self.adb.version_line())
        if self.scrcpy_path:
            r = run_cmd([self.scrcpy_path, "--version"], timeout=5)
            if r and r.stdout:
                tools_bits.append(r.stdout.splitlines()[0].strip())
        self.tools_label = QtWidgets.QLabel("  ·  ".join(tools_bits) or "adb / scrcpy not found")
        sb.addWidget(self.tools_label)
        self.right_status = QtWidgets.QLabel("")
        sb.addPermanentWidget(self.right_status)

    def _restore_geometry(self):
        geo = self.config.data["ui"].get("geometry")
        if geo:
            try:
                self.restoreGeometry(QtGui.QByteArray.fromBase64(geo.encode()))
            except Exception:
                pass

    def closeEvent(self, ev):  # noqa: N802
        running = list(self.manager.procs.keys())
        if running:
            ans = QtWidgets.QMessageBox.question(
                self, "Stop streams?",
                f"{len(running)} stream(s) are running.\n"
                "Stop them and quit PhoneDeck?",
                QtWidgets.QMessageBox.StandardButton.Yes |
                QtWidgets.QMessageBox.StandardButton.Cancel)
            if ans != QtWidgets.QMessageBox.StandardButton.Yes:
                ev.ignore()
                return
        # remember where the user put each popped-out window
        geoms = self.config.data["ui"].setdefault("popout_geoms", {})
        for serial, win in self.popouts.items():
            try:
                geoms[serial] = bytes(win.saveGeometry().toBase64()).decode()
            except Exception:
                pass
        for win in list(self.popouts.values()):
            win.video.set_feed(None)
            win.close()
        self.manager.stop_all(quiet=True)
        if self.poller:
            self.poller.stop()
            self.poller.wait(2000)
        self.config.data["ui"]["geometry"] = bytes(self.saveGeometry().toBase64()).decode()
        self.config.save()
        ev.accept()

    # -- data flow -----------------------------------------------------------------
    def _device_online(self, serial: str) -> bool:
        d = self.devices.get(serial)
        return bool(d and d.online)

    def _on_snapshot(self, devices: list):
        new_map = {d.serial: d for d in devices}
        for serial in new_map:
            if serial not in self._order:
                self._order.append(serial)
        self._order = [s for s in self._order if s in new_map]

        for serial in list(self.cards.keys()):
            if serial not in new_map:
                card = self.cards.pop(serial)
                item = self._flow_items.pop(serial, None)
                if item is not None:
                    idx = self.flow.indexOf(item)
                    if idx >= 0:
                        self.flow.takeAt(idx)
                card.deleteLater()

        self.devices = new_map
        for serial, d in new_map.items():
            card = self.cards.get(serial)
            if card is None:
                card = DeviceCard(serial, parent=self._container)
                card.toggle_clicked.connect(self._on_toggle)
                card.restart_clicked.connect(self._on_restart)
                card.popout_clicked.connect(self._on_popout)
                card.opts_changed.connect(self._on_card_opts)
                card.volume_set.connect(self._set_volume)
                card.mute_toggle.connect(self._toggle_mute)
                card.load_opts(self.config.effective_opts(serial))
                self.cards[serial] = card
                item = QtWidgets.QWidgetItem(card)
                self.flow.addItem(item)
                self._flow_items[serial] = item
            card.apply_device(d)
            st = self.manager.state(serial)
            card.apply_stream(st)
            self._bind_views(serial)
            if st.running and st.started_at:
                card.set_uptime(time.time() - st.started_at)

        self._update_counts()
        self.stack.setCurrentIndex(1 if self.cards else 0)

        if (self._autostart and not self._autostart_done
                and any(d.online for d in devices)):
            self._autostart_done = True
            QTimer.singleShot(600, self.start_all)

    def _on_card_opts(self, serial: str, opts: dict):
        self.config.set_device_opts(serial, opts)
        self.config.save()

    def _on_feed_geometry(self, serial: str, w: int, h: int):
        """scrcpy sized its window to the video's aspect — adapt the card's
        video area so the stream is never letterboxed into the wrong shape."""
        card = self.cards.get(serial)
        if card is None:
            return
        # a size equal to the card's current video area is the forced-host
        # echo, not a video-size change — ignoring it stops the card from
        # reverting to the wrong shape when a forced size is re-reported
        if w == card.video.width() and h == card.video.height():
            return
        card.set_video_aspect(w, h)

    def _on_stream_changed(self, serial: str):
        card = self.cards.get(serial)
        if card:
            card.apply_stream(self.manager.state(serial))
        self._bind_views(serial)
        self._update_counts()

    def _on_toggle(self, serial: str):
        if self.manager.is_running(serial):
            self.manager.stop(serial)
        else:
            self.manager.start(serial)
            if serial in self.popouts:      # only popped-out streams are windows
                self._schedule_tile(2.0)
                self._schedule_tile(4.5)

    def _on_restart(self, serial: str):
        was_popped = serial in self.popouts
        self.manager.stop(serial, quiet=True)
        if not self.manager.start(serial) and was_popped:
            self._reembed(serial)
        elif was_popped:
            self._schedule_tile(2.0)

    # -- embedded video / pop-out ------------------------------------------------
    def _bind_views(self, serial: str):
        """Point the card's (and popped-out window's) video view at the feed
        when one exists — or detach it when the stream stops."""
        feed = self.manager.feeds.get(serial)
        card = self.cards.get(serial)
        if card is not None:
            card.video.set_feed(feed)
            if feed is None and self.manager.state(serial).running:
                card.video.set_placeholder(
                    "Streaming in its own window — install xdotool for embedded views")
        win = self.popouts.get(serial)
        if win is not None:
            win.video.set_feed(feed)

    def _bind_all_views(self):
        for serial in list(self.cards.keys()):
            self._bind_views(serial)

    def _on_popout(self, serial: str):
        if serial in self.popouts:
            self._reembed(serial)
            return
        card = self.cards.get(serial)
        d = self.devices.get(serial)
        name = (d.name if d else None) or serial[:12]
        aspect = d.aspect if d else 9.0 / 19.5
        win = PopoutWindow(serial, name, aspect=aspect, parent=None)
        win.reembed.connect(self._reembed)
        win.destroyed.connect(lambda _o, s=serial: self._on_popout_destroyed(s))
        # restore the user's saved geometry if present
        geo = self.config.data["ui"].setdefault("popout_geoms", {}).get(serial)
        if geo:
            try:
                win.setGeometry(QtGui.QByteArray.fromBase64(geo.encode()))
            except Exception:
                pass
        self.popouts[serial] = win
        self._bind_views(serial)
        win.show()
        win.raise_()
        win.activateWindow()
        if card is not None:
            card.set_popped(True)
        self._schedule_tile(1.6)
        self.statusBar().showMessage(
            f"Popped out {name} — stream keeps running; ⧉ on the card re-embeds",
            5000)

    def _on_popout_destroyed(self, serial: str):
        self.popouts.pop(serial, None)
        card = self.cards.get(serial)
        if card is not None:
            card.set_popped(False)

    def _reembed(self, serial: str):
        """Bring the popped-out stream back into the card (stream untouched)."""
        win = self.popouts.pop(serial, None)
        card = self.cards.get(serial)
        feed = self.manager.feeds.get(serial)
        if card is not None and feed is not None:
            # reparent the scrcpy window into the card FIRST — when the
            # pop-out's X window is destroyed it would take the child with it
            card.video.set_feed(feed)
        if win is not None:
            win.reembed.disconnect(self._reembed)
            win.video.set_feed(None)
            win.close()
            win.deleteLater()
        if card is not None:
            card.set_popped(False)
        self._bind_views(serial)

    def _on_autotile_toggled(self, checked: bool):
        self.config.data["ui"]["auto_tile"] = checked
        self.config.save()
        if checked:
            self.tile_all(notify=False)

    def _refresh_now(self):
        """Hard refresh: re-scan devices, clear stale lookups, and force every
        desired stream whose device is online to restart *now* (ignoring any
        auto-restart backoff or offline-block state). Equivalent to closing
        and reopening the app, without losing window geometry or settings."""
        if self.adb:
            self.adb.clear_caches()
        # force a reflow so any changed card heights are re-measured
        for w in self._flow_items.values():
            if w.widget() is not None:
                w.widget().updateGeometry()
        self.flow.update()
        if self.poller:
            self.poller.request_now()
        # give the fresh scan a moment to populate self.devices, then reconcile
        QTimer.singleShot(900, self._hard_reconcile)
        self.statusBar().showMessage("Hard refresh — re-scanning devices…", 3000)

    def _hard_reconcile(self):
        restarted = self.manager.reconcile(self.devices)
        n = len(restarted)
        if n:
            self.statusBar().showMessage(
                f"Hard refresh done — {n} stream(s) restarted", 5000)
        else:
            self.statusBar().showMessage("Hard refresh done", 3000)

    def _update_counts(self):
        online = sum(1 for d in self.devices.values() if d.online)
        streaming = len(self.manager.procs)
        total = len(self.devices)
        if total == 0:
            self.count_label.setText("no devices")
        else:
            self.count_label.setText(
                f"{total} device(s) · {online} online · {streaming} streaming")
        self.right_status.setText(
            f"{online}/{total} online" + (f" · {streaming} streaming" if streaming else ""))
        self.btn_start_all.setEnabled(online > 0 and bool(self.scrcpy_path))
        self.btn_stop_all.setEnabled(streaming > 0)

    def _tick_uptimes(self):
        now = time.time()
        for serial, card in self.cards.items():
            st = self.manager.state(serial)
            if st.running and st.started_at:
                card.set_uptime(now - st.started_at)
            else:
                card.set_uptime(0)

    # -- actions ---------------------------------------------------------------------
    def start_all(self):
        online = [s for s in self._order if s in self.devices and self.devices[s].online]
        if not online:
            self.statusBar().showMessage("No online devices to start", 4000)
            return
        if not self.scrcpy_path:
            self.statusBar().showMessage("scrcpy not found — cannot start streams", 6000)
            return
        rects = self._compute_layout_for(online)
        for i, serial in enumerate(online):
            pos = (rects[i][0], rects[i][1]) if i < len(rects) else None
            QTimer.singleShot(i * 350, lambda s=serial, p=pos: self.manager.start(s, pos=p))
        self._schedule_tile(2.2)
        self._schedule_tile(5.0)

    def stop_all(self):
        self.manager.stop_all(quiet=False)
        self.statusBar().showMessage("All streams stopped", 4000)

    def _schedule_tile(self, after_s: float):
        if not self.config.data["ui"].get("auto_tile", True):
            return
        QTimer.singleShot(int(after_s * 1000), lambda: self.tile_all(notify=False))

    def _compute_layout_for(self, serials: list):
        area = self._tile_area()
        aspects = []
        for s in serials:
            d = self.devices.get(s)
            aspects.append(d.aspect if d else 0.46)
        rects = compute_layout(len(serials), area[2], area[3], aspects)
        return [(x + area[0], y + area[1], w, h) for x, y, w, h in rects]

    def _tile_area(self):
        """Tile target screen: one WITHOUT the PhoneDeck window when several
        monitors exist (feeds get a whole monitor, the deck stays alone on its
        own); the deck's screen otherwise. Origin included — callers offset."""
        try:
            app = QtGui.QGuiApplication
            screens = app.screens()
            if not screens:
                return self.tiler.screen_area()
            # global position of our own window (X coords are the truth here)
            cx = cy = None
            try:
                geo = self.tiler.window_geometry(self.winId())
                if geo:
                    cx, cy = geo[0] + geo[2] // 2, geo[1] + geo[3] // 2
            except Exception:
                pass
            if cx is None:
                c = self.geometry().center()
                cx, cy = c.x(), c.y()
            deck_pt = QtCore.QPoint(cx, cy)
            if len(screens) > 1:
                for s in screens:
                    if not s.geometry().contains(deck_pt):
                        g = s.availableGeometry()
                        return (g.x(), g.y(), g.width(), g.height())
            s = app.screenAt(deck_pt) or app.primaryScreen() or screens[0]
            g = s.availableGeometry()
            return (g.x(), g.y(), g.width(), g.height())
        except Exception:
            pass
        return self.tiler.screen_area()

    def tile_all(self, notify: bool = True):
        # only popped-out streams exist as windows now — embedded views live
        # inside the deck and are never tiled
        serials = [s for s in self.manager.procs.keys() if s in self.popouts]
        if not serials:
            if notify:
                self.statusBar().showMessage("No popped-out stream windows to tile", 3000)
            return
        if not self.tiler.available:
            if notify:
                self.statusBar().showMessage("Tiling unavailable on this system", 4000)
            return
        # Measure each stream window's *real* on-screen shape first, then grid
        # to those shapes — pop-outs keep video aspect, so fitting the measured
        # shape means nobody fights over resizes afterwards.
        self._tile_serials = list(serials)
        self._tile_meas = {}
        for serial in serials:
            finder = _WindowFinder(self.tiler, serial, window_title(serial),
                                   False, parent=self)   # pop-outs stay decorated
            finder.result.connect(self._on_window_measured)
            finder.finished.connect(
                lambda f=finder: self._finders.remove(f) if f in self._finders else None)
            self._finders.append(finder)
            finder.start()
        self._tile_pending = len(serials)
        self._tile_placed = 0
        if notify:
            self.statusBar().showMessage(f"Tiling {len(serials)} window(s)…", 3000)
        QTimer.singleShot(12000, self._finalize_tile)  # safety net

    @QtCore.Slot(int, str, bool, int, int)
    def _on_window_measured(self, wid: int, serial: str, borderless: bool,
                            w: int, h: int):
        if not self._tile_serials or serial not in self._tile_serials:
            return  # stale finder from an earlier tile pass
        self._tile_meas[serial] = (wid, borderless, w, h)
        if len(self._tile_meas) >= len(self._tile_serials):
            self._finalize_tile()

    def _finalize_tile(self):
        serials, self._tile_serials = self._tile_serials, []
        self._tile_pending = 0
        if not serials:
            return
        area = self._tile_area()
        aspects = []
        for s in serials:
            m = self._tile_meas.get(s)
            if m and m[2] > 40 and m[3] > 40:
                aspects.append(m[2] / m[3])          # real on-screen shape
            else:
                d = self.devices.get(s)
                aspects.append(d.aspect if d else 0.46)
        rects = compute_layout(len(serials), area[2], area[3], aspects)
        for i, s in enumerate(serials):
            m = self._tile_meas.get(s)
            if m and m[0] and i < len(rects):
                x, y, w, h = rects[i]
                self.tiler.place(m[0], (x + area[0], y + area[1], w, h),
                                 borderless=m[1])
                self._tile_placed += 1
        if self._tile_placed == 0:
            self.statusBar().showMessage(
                "Couldn't locate the popped-out windows for tiling — pop the "
                "streams out again (⧉) to re-tile them", 12000)

    def _reap_orphan_windows(self):
        """Close PhoneDeck:: stream windows orphaned by a previous session
        (crash / kill). Popped-out windows of *this* session are kept."""
        try:
            if not isinstance(self.tiler, X11Tiler) or not self.tiler.available:
                return
            mine = set()
            for win in self.popouts.values():
                try:
                    mine.add(int(win.winId()))
                except (RuntimeError, TypeError, ValueError):
                    pass
            serials = set(self.devices.keys()) | set(self.manager.states.keys())
            closed = 0
            for serial in serials:
                feed = self.manager.feeds.get(serial)
                proc = self.manager.procs.get(serial)
                if (feed is not None and feed.alive) or \
                        (proc is not None and proc.poll() is None):
                    continue   # this session owns the stream — its embedded
                               # child window (or windowed fallback) stays
                pat = "^" + re.escape(window_title(serial)) + "$"
                r = run_cmd([self.tiler.xdotool, "search", "--onlyvisible",
                             "--name", pat], timeout=4)
                if not r or not r.stdout.strip():
                    continue
                for line in r.stdout.split():
                    try:
                        wid = int(line)
                    except ValueError:
                        continue
                    if wid in mine:
                        continue
                    run_cmd([self.tiler.xdotool, "windowclose", str(wid)],
                            timeout=4)
                    closed += 1
            if closed:
                self.statusBar().showMessage(
                    f"Closed {closed} orphaned stream window(s) from a previous "
                    "session", 6000)
        except Exception:
            pass

    # -- audio / volume -----------------------------------------------------------
    def _run_async(self, fn, ok_msg: str = ""):
        job = _CallJob(fn, parent=self)
        self._jobs.append(job)

        def _finished(res):
            if job in self._jobs:
                self._jobs.remove(job)
            if isinstance(res, Exception):
                self.statusBar().showMessage(f"Audio action failed: {res}", 6000)
            elif ok_msg:
                self.statusBar().showMessage(ok_msg, 3500)

        job.done.connect(_finished)
        job.start()

    def _set_volume(self, serial: str, pct: int):
        d = self.devices.get(serial)
        if not d or not self.adb or d.vol_level is None or d.vol_max <= 0:
            return  # volume still unknown — slider stays disabled until read
        target = round(pct * d.vol_max / 100)
        delta = target - d.vol_level
        adb, poller = self.adb, self.poller
        name = d.name

        def job():
            if delta > 0:
                adb.volume_keys(serial, up=delta)
            elif delta < 0:
                adb.volume_keys(serial, down=-delta)
            poller.request_now()

        self._run_async(job, ok_msg=f"{name} → {pct}%")

    def _toggle_mute(self, serial: str):
        d = self.devices.get(serial)
        if not d or not self.adb:
            return
        adb, poller = self.adb, self.poller

        def job():
            adb.mute_toggle(serial)
            poller.request_now()

        self._run_async(job)

    def _toggle_mute_all(self):
        online = [d for d in self.devices.values() if d.online]
        if not online or not self.adb:
            self.statusBar().showMessage("No online phones to control", 3000)
            return
        adb, poller = self.adb, self.poller
        if not self._muted_all:
            targets = [d.serial for d in online if not d.muted]
            msg = f"Muted {len(targets)} phone(s)"
        else:
            targets = [d.serial for d in online if d.muted]
            msg = f"Unmuted {len(targets)} phone(s)"
        self._muted_all = not self._muted_all
        self.btn_mute_all.setText("Unmute all" if self._muted_all else "Mute all")

        def job():
            for s in targets:
                adb.mute_toggle(s)
            poller.request_now()

        self._run_async(job, ok_msg=msg)

    # -- settings --------------------------------------------------------------------
    def open_settings(self):
        dlg = SettingsDialog(self.config, parent=self)
        if dlg.exec():
            dlg.apply()
            self.btn_autotile.setChecked(bool(self.config.data["ui"].get("auto_tile", True)))
            for serial, card in self.cards.items():
                card.load_opts(self.config.effective_opts(serial))
            self.statusBar().showMessage(
                "Settings saved — applies to new / restarted streams", 5000)


# --------------------------------------------------------------------------
# Icon
# --------------------------------------------------------------------------


def icon_pixmap(size: int = 64) -> QtGui.QPixmap:
    pm = QtGui.QPixmap(size, size)
    pm.fill(QtCore.Qt.GlobalColor.transparent)
    p = QtGui.QPainter(pm)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    s = size / 64.0
    p.setPen(QtCore.Qt.PenStyle.NoPen)
    p.setBrush(QtGui.QColor("#12151d"))
    p.drawRoundedRect(QtCore.QRectF(2 * s, 2 * s, 60 * s, 60 * s), 14 * s, 14 * s)
    cols = [C_ACCENT_HI, "#60a5fa", "#f59e0b"]
    xs = [10, 26, 42]
    for x, c in zip(xs, cols):
        p.setBrush(QtGui.QColor(c))
        p.drawRoundedRect(QtCore.QRectF(x * s, 16 * s, 12 * s, 32 * s), 3 * s, 3 * s)
        p.setBrush(QtGui.QColor("#12151d"))
        p.drawRoundedRect(QtCore.QRectF((x + 2) * s, 19 * s, 8 * s, 24 * s), 1.5 * s, 1.5 * s)
        p.setBrush(QtGui.QColor(c))
        p.drawEllipse(QtCore.QPointF((x + 6) * s, 45.5 * s), 1.2 * s, 1.2 * s)
    p.end()
    return pm


def make_app_icon() -> QtGui.QIcon:
    return QtGui.QIcon(icon_pixmap(64))


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------


def acquire_instance_lock():
    """Single-instance guard. Returns an open file handle (kept alive for the
    duration of the lock) or None when another PhoneDeck already holds it."""
    try:
        os.makedirs(config_dir(), exist_ok=True)
        fh = open(os.path.join(config_dir(), "phonedeck.lock"), "a+")
        if IS_WINDOWS:
            import msvcrt
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        fh.seek(0)
        fh.truncate()
        fh.write(str(os.getpid()))
        fh.flush()
        return fh
    except OSError:
        return None


def main() -> int:
    # On hybrid X11/Wayland sessions, keep everything in XWayland so the
    # xdotool-based window tiler can see and arrange the stream windows.
    if IS_LINUX and os.environ.get("DISPLAY") and "QT_QPA_PLATFORM" not in os.environ:
        os.environ["QT_QPA_PLATFORM"] = "xcb"
    app = QtWidgets.QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setDesktopFileName("phonedeck")
    app.setStyleSheet(QSS)

    lock = acquire_instance_lock()
    if lock is None:
        QtWidgets.QMessageBox(
            None, APP_NAME, "PhoneDeck is already running.",
            QtWidgets.QMessageBox.StandardButton.Ok).exec()
        return 1

    config = Config()
    autostart = ("--autostart" in sys.argv) or \
        os.environ.get("PHONDECK_AUTOSTART", "") == "1"
    win = MainWindow(config, autostart=autostart)
    win.show()
    rc = app.exec()
    config.save()
    return rc


if __name__ == "__main__":
    sys.exit(main())