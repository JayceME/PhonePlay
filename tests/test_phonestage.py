"""Run: C:\\msys64\\ucrt64\\bin\\python.exe tests/test_phonestage.py   (no iPhone needed)"""
import http.client, json, os, socket, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
TEMP = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["LOCALAPPDATA"] = TEMP.name  # never touch the real settings
sys.path.insert(0, str(HERE.parent))
import engine, phonestage

engine.TICK = 0.1


def fake(mode):
    return mock.patch.multiple(
        engine, find_uxplay=lambda: sys.executable,
        build_command=lambda exe, s, debug: [exe, str(HERE / "fake_uxplay.py"), mode])


class Case(unittest.TestCase):
    def setUp(self):
        engine.SETTINGS.unlink(missing_ok=True)
        self.engine = engine.Engine()
        self.server = phonestage.Server(self.engine)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.engine.close(); self.server.shutdown(); self.server.server_close()

    def ask(self, method, path, body=None, token=True, host=None):
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        headers = {"Host": host or self.server.host}
        if token:
            headers["X-Token"] = self.server.token if token is True else token
        c.request(method, path, body if isinstance(body, (bytes, type(None))) else json.dumps(body), headers)
        r = c.getresponse(); data = r.read(); c.close()
        return r.status, json.loads(data) if "json" in r.headers["Content-Type"] else data

    def until(self, state, seconds=12):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            s = self.ask("GET", "/api/state")[1]
            if s["state"] == state:
                return s
            time.sleep(0.05)
        self.fail(f"never reached {state}; still {s}")


class Security(Case):
    def test_token_needed_for_every_api_request(self):
        for bad in (False, "wrong", self.server.token[:-1]):
            self.assertEqual(self.ask("GET", "/api/state", token=bad)[0], 403)
            for action in ("start", "stop", "fill", "unfill", "settings", "hotspot", "log"):
                self.assertEqual(self.ask("POST", "/api/" + action, {}, token=bad)[0], 403)
        self.assertEqual(self.engine.state, "ready")

    def test_unexpected_host_rejected_even_with_token(self):
        for host in ("evil.example", f"localhost:{self.server.server_port}", "127.0.0.1", "127.0.0.1:1"):
            self.assertEqual(self.ask("GET", "/api/state", host=host)[0], 403)
            self.assertEqual(self.ask("GET", "/", host=host)[0], 403)

    def test_only_listens_on_this_computer(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        lan = socket.gethostbyname(socket.gethostname())
        if lan != "127.0.0.1":
            with self.assertRaises(OSError):
                socket.create_connection((lan, self.server.server_port), 1).close()

    def test_token_and_port_change_each_launch(self):
        other = phonestage.Server(self.engine)
        self.assertNotEqual(other.token, self.server.token)
        self.assertNotEqual(other.server_port, self.server.server_port)
        other.server_close()

    def test_other_files_are_not_served(self):
        for path in ("/engine.py", "/../engine.py", "/settings.json", "/api/pin"):
            self.assertEqual(self.ask("GET", path)[0], 404)

    def test_page_and_icon_are_served(self):
        self.assertIn(b"PhoneStage interface", self.ask("GET", "/?t=x", token=False)[1])
        self.assertEqual(self.ask("GET", "/favicon.ico", token=False)[1][:4], b"\0\0\1\0")


class Settings(Case):
    def test_bad_values_refused_and_nothing_changes(self):
        before = dict(self.engine.s)
        for bad in ({"quality": "8k"}, {"quality": ["1080"]}, {"lowLag": "yes"}, {"sound": 1}, {"name": 5},
                    {"pin": "0000"}, {"exe": "calc"}, {"sound": False, "x": 1}, {}, [], b"not json"):
            self.assertEqual(self.ask("POST", "/api/settings", bad)[0], 400, bad)
        self.assertEqual(self.ask("POST", "/api/settings", b"x" * 5000)[0], 413)
        self.assertEqual(self.engine.s, before)

    def test_name_cannot_become_an_option_or_command(self):
        for text, want in (("-vs evil", "vs evil"), ('a" & calc', "a  calc"), ("--", "PhoneStage"), ("Jay's TV", "Jays TV")):
            self.assertEqual(self.ask("POST", "/api/settings", {"name": text})[0], 200)
            self.assertEqual(self.ask("GET", "/api/state")[1]["name"], want)
            cmd = engine.build_command("uxplay", self.engine.s)
            self.assertEqual(cmd[1:3], ["-n", want])

    def test_saved_and_loaded_again(self):
        self.ask("POST", "/api/settings", {"quality": "4k", "sound": False})
        s = engine.load_settings()
        self.assertEqual((s["quality"], s["sound"], s["pin"]), ("4k", False, self.engine.s["pin"]))

    def test_first_version_settings_carry_over(self):
        engine.save_settings({"name": "Desk", "quality": "1440p, 60 fps (sharpest on a QHD monitor)",
                              "low_lag": False, "use_pin": True, "sound": True, "pin": "4821"})
        self.assertEqual(engine.load_settings(), {"name": "Desk", "quality": "1440", "lowLag": False,
                                                  "sound": True, "usePin": True, "pin": "4821"})

    def test_uxplay_options(self):
        s = {"name": "PhoneStage", "quality": "1080", "lowLag": True, "sound": True, "usePin": True, "pin": "4821"}
        self.assertEqual(engine.build_command("x", s), [
            "x", "-n", "PhoneStage", "-nh", "-s", "1920x1080@60", "-fps", "60", "-nohold", "-key",
            str(engine.DATA / "key.pem"), "-vs", "d3d11videosink",
            "-vsync", "no", "-pin", "4821",
            "-reg", str(engine.DATA / "phones.txt")])


class Running(Case):
    def test_whole_session(self):
        with fake("ok"):
            began = time.monotonic(); self.ask("POST", "/api/start")
            self.assertLess(time.monotonic() - began, 1, "start blocked the page")
            self.until("waiting")
            self.assertEqual(self.ask("POST", "/api/settings", {"sound": False})[0], 409)
            self.assertEqual(self.ask("POST", "/api/fill", {"monitor": 0})[0], 409)
            self.assertLessEqual(self.until("live")["seconds"], 1)
            w = self.engine.window; hwnd = w.find(self.engine.proc.pid); before = w.rect(hwnd)
            self.assertIn(hwnd, phonestage.windows_of(title=engine.WINDOW_TITLE))  # a real one may be open too
            for bad in (99, -1, "0", True, None):
                self.assertEqual(self.ask("POST", "/api/fill", {"monitor": bad})[0], 400)
            self.assertEqual(self.ask("POST", "/api/fill", {"monitor": 0})[0], 200)
            self.assertEqual(w.rect(hwnd), self.engine.monitors[0])
            self.assertEqual(self.ask("GET", "/api/state")[1]["filled"], 0)
            self.ask("POST", "/api/unfill")
            self.assertEqual(w.rect(hwnd), before)
            self.assertIsNone(self.ask("GET", "/api/state")[1]["filled"])
            time.sleep(1.2)
            self.assertGreaterEqual(self.ask("GET", "/api/state")[1]["seconds"], 1)
            self.until("waiting")  # the phone disconnects, ready to reconnect
            proc = self.engine.proc
            self.ask("POST", "/api/stop")
            self.assertEqual(self.until("ready")["seconds"], 0)
            self.assertIsNotNone(proc.poll(), "UxPlay still running after Stop")

    def test_unplugged_monitor_puts_the_window_back(self):
        with fake("ok"):
            self.engine.start(); self.until("live")
            real = self.engine.monitors
            extra = (0, 0, 1000, 700)
            with mock.patch.object(self.engine.window, "monitors", lambda: real + [extra]):
                time.sleep(0.3)
                self.assertEqual(len(self.ask("GET", "/api/state")[1]["monitors"]), len(real) + 1)
                self.ask("POST", "/api/fill", {"monitor": len(real)})
            time.sleep(0.4)
            s = self.ask("GET", "/api/state")[1]
            self.assertEqual((len(s["monitors"]), s["filled"]), (len(real), None))

    def test_errors_say_what_to_do(self):
        for mode, words in (("crash", "Check Wi-Fi"), ("novideo", "video couldn't start")):
            with fake(mode):
                self.engine.start(); error = self.until("error")["error"]
                self.assertIn(words, error); self.assertIn("Try again", error)
                self.assertIsNone(self.engine.proc)
        with mock.patch.object(engine, "find_uxplay", lambda: None):
            self.ask("POST", "/api/start")
            self.assertIn("install.bat", self.until("error")["error"])

    def test_closing_stops_uxplay(self):
        with fake("ok"):
            self.engine.start(); self.until("waiting"); proc = self.engine.proc
            self.engine.close()
            self.assertIsNotNone(proc.poll())


if __name__ == "__main__":
    unittest.main(verbosity=1)
