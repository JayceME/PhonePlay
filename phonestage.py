"""PhoneStage - shows an iPhone's screen in a window you can stream.

A small web server for this computer only. It serves ui.html to an app window and
passes its requests to engine.py.

Copyright (C) 2026 Jayce. Licensed under the GNU GPL v3 or later.
"""
import ctypes
import hmac
import json
import os
import secrets
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from engine import APP, DATA, IS_WIN, Engine

HERE = Path(__file__).resolve().parent
MAX_BODY = 4096
FILES = {"/": ("ui.html", "text/html; charset=utf-8"),
         "/favicon.ico": ("phonestage.ico", "image/x-icon")}  # Edge's taskbar icon
POLICY = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
          "font-src data:; img-src 'self' data:; connect-src 'self'; "
          "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, engine):
        super().__init__(("127.0.0.1", 0), Handler)  # port 0: any free port
        self.engine = engine
        self.token = secrets.token_urlsafe(32)
        self.host = f"127.0.0.1:{self.server_port}"
        self.last_seen = 0.0

    @property
    def address(self):
        return f"http://{self.host}/?t={self.token}"

    def handle_error(self, request, client_address):
        pass  # the page went away mid-reply; there is no console to print to


class Handler(BaseHTTPRequestHandler):
    timeout = 10

    def log_message(self, *args):
        pass

    def reply(self, status, body=b"", kind="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", POLICY)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def allowed(self, api):
        # A website that points its own name at 127.0.0.1 sends its own Host.
        if self.headers.get_all("Host") != [self.server.host]:
            self.reply(403, {"error": "Unexpected host."})
            return False
        token = self.headers.get("X-Token", "").encode()
        if api and not hmac.compare_digest(token, self.server.token.encode()):
            self.reply(403, {"error": "Wrong or missing token."})
            return False
        return True

    def do_GET(self):
        path = self.path.partition("?")[0]
        if not self.allowed(path.startswith("/api/")):
            return
        if path == "/api/state":
            self.server.last_seen = time.monotonic()
            self.reply(200, self.server.engine.snapshot())
        elif path in FILES:
            name, kind = FILES[path]
            self.reply(200, (HERE / name).read_bytes(), kind)
        else:
            self.reply(404, {"error": "Not found."})

    def do_POST(self):
        # Read what was sent before any reply. Hanging up on unread data can make
        # Windows drop the reply too.
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        sent = self.rfile.read(min(length, 2 * MAX_BODY)) if length > 0 else b""
        if not self.allowed(True):
            return
        engine = self.server.engine
        actions = {
            "/api/start": lambda body: engine.start(),
            "/api/stop": lambda body: engine.stop(),
            "/api/unfill": lambda body: engine.unfill(),
            "/api/hotspot": lambda body: engine.open_hotspot(),
            "/api/log": lambda body: engine.open_log(),
            "/api/settings": engine.change_settings,
            "/api/fill": lambda body: engine.fill(body.get("monitor")),
        }
        action = actions.get(self.path)
        if not action:
            self.reply(404, {"error": "Not found."})
            return
        try:
            if not 0 <= length <= MAX_BODY:
                self.reply(413, {"error": "Request too large."})
                return
            body = json.loads(sent or b"{}")
            if not isinstance(body, dict):
                raise ValueError("Expected an object.")
            action(body)
        except ValueError as err:
            self.reply(400, {"error": str(err)})
        except RuntimeError as err:
            self.reply(409, {"error": str(err)})
        except OSError as err:
            self.reply(500, {"error": str(err)})
        else:
            self.reply(200, {})


# ---- the window -----------------------------------------------------------------
def find_edge():
    for folder in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        path = Path(os.environ.get(folder, "")) / "Microsoft/Edge/Application/msedge.exe"
        if os.environ.get(folder) and path.exists():
            return str(path)
    return None


def open_window(address):
    """Open the page as an app window. Returns Edge's process, or None."""
    edge = find_edge() if IS_WIN else None
    if edge:
        try:
            return subprocess.Popen([
                edge, f"--app={address}", "--window-size=1120,700",
                f"--user-data-dir={DATA / 'Edge'}",
                "--no-first-run", "--no-default-browser-check",
                "--disable-extensions", "--disable-sync", "--disable-background-mode",
                # Keep the page's twice-a-second check going behind other windows.
                "--disable-background-timer-throttling"])
        except OSError:
            pass
    webbrowser.open(address)
    return None


def windows_of(pid=None, title=None):
    """Visible top-level windows with this process ID or exact title."""
    from ctypes import wintypes as w
    user = ctypes.WinDLL("user32")
    found = []

    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def visit(hwnd, _):
        if user.IsWindowVisible(w.HWND(hwnd)):
            owner, text = w.DWORD(), ctypes.create_unicode_buffer(200)
            user.GetWindowThreadProcessId(w.HWND(hwnd), ctypes.byref(owner))
            user.GetWindowTextW(w.HWND(hwnd), text, 200)
            if owner.value == pid or (title and text.value == title):
                found.append(hwnd)
        return True

    user.EnumWindows(visit, 0)
    return found


def wait_until_closed(server, edge):
    """Return once the app window has gone."""
    opened, missing, seen_window = time.monotonic(), 0, False
    while True:
        time.sleep(0.5)
        if edge and edge.poll() is None:
            # Edge can linger for a while after its last window closes.
            if windows_of(pid=edge.pid):
                seen_window, missing = True, 0
            elif seen_window:
                missing += 1
                if missing >= 3:
                    edge.terminate()
                    return
        elif edge and seen_window:
            return
        else:
            # The default browser, or Edge handing over to a copy already open: all
            # we can see is the page's regular check. Browsers slow that to once a
            # minute for a hidden tab, so allow longer than that.
            quiet = time.monotonic() - max(server.last_seen, opened)
            if quiet > 90:
                return


def already_open():
    """True if PhoneStage is running, after bringing its window to the front."""
    if not IS_WIN:
        return False
    kernel, user = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("user32")
    kernel.CreateMutexW.restype = ctypes.c_void_p
    already_open.mutex = kernel.CreateMutexW(None, False, "Local\\PhoneStage")
    if ctypes.get_last_error() != 183:  # ERROR_ALREADY_EXISTS
        return False
    for hwnd in windows_of(title=APP):
        hwnd = ctypes.c_void_p(hwnd)
        if user.IsIconic(hwnd):
            user.ShowWindow(hwnd, 9)  # restore
        user.SetForegroundWindow(hwnd)
    return True


def run():
    if already_open():
        return
    engine = Engine(debug="--debug" in sys.argv)
    try:
        server = Server(engine)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        if "--start" in sys.argv:  # begin waiting for the phone straight away
            engine.start()
        wait_until_closed(server, open_window(server.address))
        server.shutdown()
    finally:
        engine.close()


def main():
    if IS_WIN:
        try:  # real pixel sizes, so "Fill screen" is exact on scaled displays
            ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
        except OSError:
            pass
    try:
        run()
    except Exception as err:
        if not IS_WIN:
            raise
        ctypes.WinDLL("user32").MessageBoxW(
            None, f"PhoneStage couldn't open.\n\n{err}\n\nRun install.bat again. "
                  "If that doesn't help, restart the laptop.", APP, 0x10)


if __name__ == "__main__":
    main()
