"""PhoneStage engine: runs UxPlay, keeps settings and controls the phone's window.

No interface code lives here; phonestage.py serves the page that uses it.

Copyright (C) 2026 Jayce. Licensed under the GNU GPL v3 or later.
AirPlay receiving is done by UxPlay: https://github.com/FDH2/UxPlay
"""
import ctypes
import json
import os
import queue
import random
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

APP = "PhoneStage"
WINDOW_TITLE = "PhoneStage - Phone Screen"  # what you pick in Discord / OBS
IS_WIN = sys.platform == "win32"
DATA = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local/share") / APP
SETTINGS = DATA / "settings.json"
TICK = 0.5  # seconds between checks on UxPlay

QUALITY = {
    "720": ["-s", "1280x720@60"],
    "1080": ["-s", "1920x1080@60"],
    "1440": ["-s", "2560x1440@60"],
    "4k": ["-h265", "-s", "3840x2160@60"],
}
DEFAULTS = {"name": APP, "quality": "1080", "lowLag": True, "sound": True,
            "usePin": True, "pin": ""}


# ---- settings ---------------------------------------------------------------
def clean_name(text):
    """AirPlay name: plain ASCII, and never something UxPlay reads as an option."""
    text = re.sub(r"[^A-Za-z0-9 _.-]", "", text).strip().lstrip("-").strip()
    return text[:40].strip() or APP


def upgrade(saved):
    """Settings saved by the first version used other names."""
    for old, new in (("low_lag", "lowLag"), ("use_pin", "usePin")):
        if old in saved:
            saved.setdefault(new, saved[old])
    quality = saved.get("quality")
    if isinstance(quality, str) and quality not in QUALITY:
        for key in QUALITY:
            if quality.lower().startswith(key):  # "1080p, 60 fps (recommended)"
                saved["quality"] = key
    return saved


def load_settings():
    settings = dict(DEFAULTS)
    try:
        saved = upgrade(json.loads(SETTINGS.read_text(encoding="utf-8")))
        settings.update({k: v for k, v in saved.items()
                         if k in DEFAULTS and type(v) is type(DEFAULTS[k])})
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    if settings["quality"] not in QUALITY:
        settings["quality"] = DEFAULTS["quality"]
    if not re.fullmatch(r"[1-9][0-9]{3}", settings["pin"]):
        settings["pin"] = str(random.randint(1000, 9999))
    settings["name"] = clean_name(settings["name"])
    return settings


def save_settings(settings):
    DATA.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(settings, indent=2), encoding="utf-8")


def check_settings(changes):
    """Return a safe copy of changes sent by the page, or raise ValueError."""
    if not isinstance(changes, dict) or not changes:
        raise ValueError("No settings were sent.")
    safe = {}
    for key, value in changes.items():
        if key in ("lowLag", "sound", "usePin") and isinstance(value, bool):
            safe[key] = value
        elif key == "quality" and isinstance(value, str) and value in QUALITY:
            safe[key] = value
        elif key == "name" and isinstance(value, str):
            safe[key] = clean_name(value)
        else:
            raise ValueError(f"The setting {str(key)[:20]!r} or its value isn't allowed.")
    return safe


# ---- UxPlay -------------------------------------------------------------------
def find_uxplay():
    override = os.environ.get("PHONESTAGE_UXPLAY")
    if override:
        return override
    for path in (Path(sys.executable).parent / "uxplay.exe",
                 Path(r"C:\msys64\ucrt64\bin\uxplay.exe")):
        if path.exists():
            return str(path)
    return shutil.which("uxplay")


def build_command(exe, s, debug=False):
    cmd = [exe, "-n", clean_name(s["name"]), "-nh", *QUALITY[s["quality"]],
           "-fps", "60", "-nohold", "-key", str(DATA / "key.pem")]
    if IS_WIN:
        cmd += ["-vs", "d3d11videosink"]
    if s["lowLag"]:
        cmd += ["-vsync", "no"]
    if not s["sound"]:
        cmd += ["-as", "0"]
    if s["usePin"]:
        cmd += ["-pin", s["pin"], "-reg", str(DATA / "phones.txt")]
    if debug:  # detailed log, for finding connection problems
        cmd += ["-d", "1"]
    return cmd


def explain(line):
    """Turn UxPlay's first reported problem into what happened and what to do."""
    low = line.lower()
    if "video pipeline" in low:
        return ("The phone's video couldn't start. Press Try again. "
                "If it happens again, pick a lower quality first.")
    if "dnssd" in low or "socket" in low:
        return ("PhoneStage couldn't use the network. Check Wi-Fi is on, "
                "then press Try again.")
    if "not found" in low:
        return ("Part of the video software is missing. Run install.bat again, "
                "then press Try again.")
    return "UxPlay stopped by itself. Press Try again, or Show details to see why."


# ---- Windows ------------------------------------------------------------------
class PhoneWindow:
    """Finds and controls the video window UxPlay opens (Windows only)."""

    GWL_STYLE = -16
    FRAME = 0x00C00000 | 0x00040000 | 0x00080000  # caption, resize border, menu
    SWP_FRAMECHANGED = 0x0020

    def __init__(self):
        from ctypes import wintypes as w
        self.w = w
        u = self.u = ctypes.WinDLL("user32", use_last_error=True)
        self.ENUM = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        self.MON = ctypes.WINFUNCTYPE(w.BOOL, w.HMONITOR, w.HDC,
                                      ctypes.POINTER(w.RECT), w.LPARAM)
        u.EnumWindows.argtypes = [self.ENUM, w.LPARAM]
        u.EnumDisplayMonitors.argtypes = [w.HDC, ctypes.c_void_p, self.MON, w.LPARAM]
        u.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
        u.IsWindowVisible.argtypes = [w.HWND]
        u.GetWindowRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
        u.SetWindowTextW.argtypes = [w.HWND, w.LPCWSTR]
        u.GetWindowLongPtrW.argtypes = [w.HWND, ctypes.c_int]
        u.GetWindowLongPtrW.restype = ctypes.c_ssize_t
        u.SetWindowLongPtrW.argtypes = [w.HWND, ctypes.c_int, ctypes.c_ssize_t]
        u.SetWindowLongPtrW.restype = ctypes.c_ssize_t
        u.SetWindowPos.argtypes = [w.HWND, w.HWND] + [ctypes.c_int] * 4 + [w.UINT]
        u.ShowWindow.argtypes = [w.HWND, ctypes.c_int]
        self.old_rect = None

    def rect(self, hwnd):
        r = self.w.RECT()
        self.u.GetWindowRect(hwnd, ctypes.byref(r))
        return r.left, r.top, r.right - r.left, r.bottom - r.top

    def find(self, pid):
        best, best_area = None, 10000  # ignore tiny helper windows

        def visit(hwnd, _):
            nonlocal best, best_area
            owner = self.w.DWORD()
            self.u.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if owner.value == pid and self.u.IsWindowVisible(hwnd):
                _x, _y, width, height = self.rect(hwnd)
                if width * height > best_area:
                    best, best_area = hwnd, width * height
            return True

        self.u.EnumWindows(self.ENUM(visit), 0)
        return best

    def monitors(self):
        found = []

        def visit(_monitor, _dc, rect, _):
            r = rect.contents
            found.append((r.left, r.top, r.right - r.left, r.bottom - r.top))
            return True

        self.u.EnumDisplayMonitors(None, None, self.MON(visit), 0)
        return found

    def rename(self, hwnd):
        self.u.SetWindowTextW(hwnd, WINDOW_TITLE)

    def fill(self, hwnd, monitor):
        self.u.ShowWindow(hwnd, 9)  # un-maximise first
        if self.old_rect is None:
            self.old_rect = self.rect(hwnd)
        style = self.u.GetWindowLongPtrW(hwnd, self.GWL_STYLE)
        self.u.SetWindowLongPtrW(hwnd, self.GWL_STYLE, style & ~self.FRAME)
        self.u.SetWindowPos(hwnd, None, *monitor, self.SWP_FRAMECHANGED)

    def restore(self, hwnd):
        style = self.u.GetWindowLongPtrW(hwnd, self.GWL_STYLE)
        self.u.SetWindowLongPtrW(hwnd, self.GWL_STYLE, style | self.FRAME)
        rect = self.old_rect or (100, 100, 1280, 720)
        self.u.SetWindowPos(hwnd, None, *rect, self.SWP_FRAMECHANGED)
        self.old_rect = None


def wifi_name():
    """Name of the Wi-Fi network in use, or "" if there isn't one or it's hidden."""
    if not IS_WIN:
        return ""
    try:
        wlan = ctypes.WinDLL("wlanapi")
    except OSError:
        return ""
    ptr, dword = ctypes.c_void_p, ctypes.c_ulong
    wlan.WlanEnumInterfaces.argtypes = [ptr, ptr, ptr]
    wlan.WlanQueryInterface.argtypes = [ptr, ptr, ctypes.c_int, ptr, ptr, ptr, ptr]
    wlan.WlanFreeMemory.argtypes = [ptr]
    wlan.WlanCloseHandle.argtypes = [ptr, ptr]
    handle, version, adapters = ptr(), dword(), ptr()
    if wlan.WlanOpenHandle(2, None, ctypes.byref(version), ctypes.byref(handle)):
        return ""
    try:
        if wlan.WlanEnumInterfaces(handle, None, ctypes.byref(adapters)):
            return ""
        try:
            count = dword.from_address(adapters.value).value
            for i in range(count):
                # WLAN_INTERFACE_INFO is 532 bytes, after an 8-byte list header.
                guid = ptr(adapters.value + 8 + 532 * i)
                size, info = dword(), ptr()
                if wlan.WlanQueryInterface(handle, guid, 7, None,  # 7: current connection
                                           ctypes.byref(size), ctypes.byref(info), None):
                    continue
                raw = ctypes.string_at(info, size.value)
                wlan.WlanFreeMemory(info)
                # State, mode and profile name take 520 bytes; then length and name.
                length = int.from_bytes(raw[520:524], "little")
                if int.from_bytes(raw[:4], "little") == 1 and 0 < length <= 32:
                    return raw[524:524 + length].decode("utf-8", "replace")
        finally:
            wlan.WlanFreeMemory(adapters)
    finally:
        wlan.WlanCloseHandle(handle, None)
    return ""


# ---- the engine -----------------------------------------------------------------
class Engine:
    """States: ready, starting, waiting, live, error. Safe to use from any thread."""

    def __init__(self, debug=False):
        self.lock = threading.RLock()
        self.debug = debug
        self.s = load_settings()
        self.proc = None
        self.lines = queue.Queue()
        self.state = "ready"
        self.error = ""
        self.last = ""
        self.live_since = 0.0
        self.window = PhoneWindow() if IS_WIN else None
        self.monitors = self.window.monitors() if self.window else []
        self.filled = None  # (window, monitor rectangle)
        self.wifi = ""
        self.closing = threading.Event()
        self.threads = [threading.Thread(target=f, daemon=True)
                        for f in (self.watch, self.watch_wifi)]
        for thread in self.threads:
            thread.start()

    # -- what the page sees
    def snapshot(self):
        with self.lock:
            rects = self.monitors
            filled = self.filled and self.filled[1]
            return {
                "state": self.state, "error": self.error, "name": self.s["name"],
                "pin": self.s["pin"], "usePin": self.s["usePin"],
                "quality": self.s["quality"], "lowLag": self.s["lowLag"],
                "sound": self.s["sound"], "wifi": self.wifi,
                "monitors": [{"w": m[2], "h": m[3]} for m in rects],
                "filled": rects.index(filled) if filled in rects else None,
                "seconds": int(time.monotonic() - self.live_since) if self.state == "live" else 0,
            }

    def change_settings(self, changes):
        safe = check_settings(changes)
        with self.lock:
            if self.proc:
                raise RuntimeError("Press Stop before changing settings.")
            self.s.update(safe)
            try:
                save_settings(self.s)
            except OSError:
                pass  # still used now; start() reports a folder it can't write to

    # -- running UxPlay
    def fail(self, message):
        self.state, self.error = "error", message

    def start(self):
        with self.lock:
            if self.proc:
                return
            exe = find_uxplay()
            if not exe:
                self.fail("UxPlay isn't installed. Run install.bat, then press Try again.")
                return
            env = dict(os.environ)
            env["PATH"] = str(Path(exe).parent) + os.pathsep + env.get("PATH", "")
            # An empty options file, so a personal .uxplayrc can't change our settings.
            env["UXPLAYRC"] = str(DATA / "uxplayrc")
            log = None
            try:
                save_settings(self.s)
                (DATA / "uxplayrc").write_text("")
                log = open(DATA / "log.txt", "w", encoding="utf-8")
                self.proc = subprocess.Popen(
                    build_command(exe, self.s, self.debug), env=env, cwd=DATA,
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    creationflags=0x08000000 if IS_WIN else 0)  # no console window
            except OSError as err:
                if log:
                    log.write(f"Couldn't start UxPlay: {err}\n")
                    log.close()
                self.fail("Windows wouldn't start UxPlay. Restart the laptop, then press "
                          "Try again. If it still fails, run install.bat.")
                return
            self.last = self.error = ""
            self.lines = queue.Queue()
            threading.Thread(target=self.read, args=(self.proc, self.lines, log),
                             daemon=True).start()
            self.state = "starting"

    @staticmethod
    def read(proc, lines, log):
        with log, proc.stdout:
            for raw in proc.stdout:
                line = raw.decode("utf-8", "replace").rstrip()
                log.write(line + "\n")
                log.flush()
                lines.put(line)

    def stop(self):
        with self.lock:
            proc, self.proc = self.proc, None
            if proc and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(3)
                except subprocess.TimeoutExpired:
                    proc.kill()
            self.forget_window()
            self.state, self.error = "ready", ""

    def close(self):
        self.closing.set()
        self.stop()

    # -- watching it
    def watch(self):
        while not self.closing.wait(TICK):
            with self.lock:
                if not self.closing.is_set():
                    self.tick()

    def watch_wifi(self):
        while True:
            self.wifi = wifi_name()
            if self.closing.wait(5):
                return

    def tick(self):
        if self.window:
            self.monitors = self.window.monitors()
        if not self.proc:
            return
        closed = self.proc.poll() is not None
        while not self.lines.empty():
            line = self.lines.get_nowait().strip()
            # The first problem reported is the useful one if UxPlay stops.
            if not self.last and ("not found" in line
                                  or "error" in line.lower().replace("mirror", "")):
                self.last = line
            if self.state == "starting" and "Initialized server socket" in line:
                self.state = "waiting"
            elif not self.window and "connection request from" in line:
                self.go_live()
        # UxPlay keeps running if its video part fails, so stop it ourselves.
        if closed or "failed to create video pipeline" in self.last:
            message = explain(self.last)
            self.stop()
            self.fail(message)
        elif self.window:
            self.watch_window()

    def go_live(self):
        if self.state != "live":
            self.state, self.live_since = "live", time.monotonic()

    def watch_window(self):
        """The phone's window appears on connect and closes on disconnect."""
        hwnd = self.window.find(self.proc.pid)
        if hwnd:
            self.window.rename(hwnd)
            self.go_live()
            if self.filled and self.filled[0] == hwnd and self.filled[1] not in self.monitors:
                self.window.old_rect = None  # its monitor was unplugged or resized
                self.unfill()
        elif self.state == "live":
            self.forget_window()
            self.state = "waiting"

    # -- window buttons
    def forget_window(self):
        self.filled = None
        if self.window:
            self.window.old_rect = None

    def fill(self, index):
        with self.lock:
            if type(index) is not int or not 0 <= index < len(self.monitors):
                raise ValueError("That screen isn't connected any more.")
            hwnd = self.proc and self.window and self.window.find(self.proc.pid)
            if not hwnd:
                raise RuntimeError("Connect your phone first.")
            if self.filled and self.filled[0] != hwnd:
                self.window.old_rect = None
            self.window.fill(hwnd, self.monitors[index])
            self.filled = (hwnd, self.monitors[index])

    def unfill(self):
        with self.lock:
            hwnd = self.proc and self.window and self.window.find(self.proc.pid)
            if hwnd and self.filled and hwnd == self.filled[0]:
                self.window.restore(hwnd)
            self.filled = None

    # -- help buttons
    def open_hotspot(self):
        if IS_WIN:
            os.startfile("ms-settings:network-mobilehotspot")

    def open_log(self):
        path = DATA / "log.txt"
        if not path.exists():
            DATA.mkdir(parents=True, exist_ok=True)
            path.write_text((self.error or "UxPlay hasn't been started yet.") + "\n",
                            encoding="utf-8")
        if IS_WIN:
            os.startfile(path)
