"""Tests for ytseeyou_core. They never start a browser and never use Marionette's real port.

Run: python -B -m unittest test_ytseeyou_core
"""
import json
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import ytseeyou_core as core

WATCH = "https://www.youtube.com/watch?v=abc"


class LinkTests(unittest.TestCase):
    def test_accepted(self):
        for text, expected in (
            (WATCH, WATCH),
            ("  " + WATCH + "\t", WATCH),
            ("https://youtu.be/abc?t=5", "https://youtu.be/abc?t=5"),
            ("https://www.youtube.com/shorts/abc", "https://www.youtube.com/shorts/abc"),
            ("https://www.youtube.com/live/abc", "https://www.youtube.com/live/abc"),
            ("https://www.youtube.com/playlist?list=PL1", "https://www.youtube.com/playlist?list=PL1"),
            ("https://m.youtube.com/watch?v=abc", "https://m.youtube.com/watch?v=abc"),
            ("https://music.youtube.com/watch?v=abc", "https://music.youtube.com/watch?v=abc"),
            ("https://www.youtube-nocookie.com/embed/abc", "https://www.youtube-nocookie.com/embed/abc"),
            ("youtube.com/watch?v=abc", "https://youtube.com/watch?v=abc"),
            ("youtube.com:443/watch?v=abc", "https://youtube.com/watch?v=abc"),
            ("http://www.youtube.com/watch?v=abc", WATCH),
            ("http://www.youtube.com:80/watch?v=abc", WATCH),
            ("HTTPS://WWW.YouTube.COM/watch?v=aBc", "https://www.youtube.com/watch?v=aBc"),
            (WATCH + "&list=PL1&t=1m#frag", WATCH + "&list=PL1&t=1m#frag"),
            ("www.youtube.com/redirect?q=https://example.com",
             "https://www.youtube.com/redirect?q=https://example.com"),
        ):
            with self.subTest(text):
                self.assertEqual(core.normalize_url(text), expected)

    def test_rejected(self):
        for text in (
            "", "   ", "hello", "https://", "https://example.com/watch?v=abc", "https://vimeo.com/1",
            "https://youtube.com.evil.com/watch", "https://notyoutube.com/watch", "https://evil.com/youtube.com",
            "evil.com/https://youtube.com", "https://evil.com?youtube.com", "https://evil.com#.youtube.com",
            "https://youtube.com@evil.com/", "youtube.com@evil.com", "https://user:pw@youtube.com/",
            "https://evil.com\\@youtube.com/", "https://evil.com\\.youtube.com/", "https:\\\\youtube.com\\watch",
            "javascript:alert(1)", "javascript://youtube.com/%0aalert(1)", "file:///C:/youtube.com",
            "file://youtube.com/x", "ftp://youtube.com/", "data:text/html,youtube.com", "about:blank",
            "https://youtube.com:8080/", "https://youtube.com:80/", "http://youtube.com:443/",
            "youtube.com:8080/watch", "https://youtube.com:99999/", "https://youtube.com:x/",
            "https://youtube.com/watch?v=a b", "https://youtube.com/\nwatch", "https://you\ttube.com/",
            "https://youtube.com/\x00", "https://[youtube.com/", "https://y\u043eutube.com/",
        ):
            with self.subTest(text):
                self.assertIsNone(core.normalize_url(text))

    def test_parse_links(self):
        self.assertEqual(core.parse_links(f"\n {WATCH} \r\n\n  \nyoutu.be/x\n"), [WATCH, "https://youtu.be/x"])
        self.assertEqual(core.parse_links(f"{WATCH}\n{WATCH}"), [WATCH])
        for text, in_message in (("", "URL"), (" \n\t\n", "URL"), (f"{WATCH}\n evil.com \n", "evil.com")):
            with self.subTest(text), self.assertRaises(core.UserError) as caught:
                core.parse_links(text)
            self.assertIn(in_message, str(caught.exception))

    def test_video_id_and_start(self):
        for url, video, start in (
            ("https://www.youtube.com/watch?v=aqz-KE-bpKQ&list=PL1&t=1m30s", "aqz-KE-bpKQ", 90),
            ("https://youtu.be/aqz-KE-bpKQ?t=95", "aqz-KE-bpKQ", 95),
            ("https://m.youtube.com/shorts/aqz-KE-bpKQ", "aqz-KE-bpKQ", 0),
            ("https://www.youtube.com/live/aqz-KE-bpKQ/?t=1h2m3s", "aqz-KE-bpKQ", 3723),
            ("https://www.youtube.com/watch?v=aqz-KE-bpKQ&t=soon", "aqz-KE-bpKQ", 0),
            ("https://www.youtube.com/watch?v=short", None, 0),
            ("https://www.youtube.com/playlist?list=PL1", None, 0),
            ("https://www.youtube.com/@channel", None, 0),
            ("https://youtu.be/", None, 0),
        ):
            with self.subTest(url):
                self.assertEqual((core.video_id(url), core.start_seconds(url)), (video, start))

    def test_repeated_video_is_kept_once(self):
        links = core.parse_links("https://youtu.be/aqz-KE-bpKQ\nyoutube.com/watch?v=aqz-KE-bpKQ&t=5\nyoutu.be/eRsGyueVLvQ")
        self.assertEqual(links, ["https://youtu.be/aqz-KE-bpKQ", "https://youtu.be/eRsGyueVLvQ"])


class IsTorBrowserTests(unittest.TestCase):
    def test_is_tor_browser(self):
        with tempfile.TemporaryDirectory() as temp:
            def make(name, exe, marker):
                folder = Path(temp, name)
                folder.mkdir()
                if exe:
                    (folder / exe).touch()
                if marker == "dir":
                    (folder / "TorBrowser").mkdir()
                elif marker == "file":
                    (folder / "TorBrowser").touch()
                return folder

            tor = make("tor", "firefox.exe", "dir")
            for path, expected in (
                (tor / "firefox.exe", True),
                (str(tor / "FIREFOX.EXE"), True),
                (make("plain firefox", "firefox.exe", None) / "firefox.exe", False),
                (make("marker is a file", "firefox.exe", "file") / "firefox.exe", False),
                (make("other program", "other.exe", "dir") / "other.exe", False),
                (make("exe missing", None, "dir") / "firefox.exe", False),
                (tor, False),
                ("", False),
                (None, False),
            ):
                with self.subTest(path=path):
                    self.assertIs(core.is_tor_browser(path), expected)


def frame(message):
    body = message if isinstance(message, bytes) else json.dumps(message, ensure_ascii=False).encode()
    return b"%d:%s" % (len(body), body)


class FakeServer:
    """Accepts one client on a free loopback port, greets it and answers each command with replies[i]."""

    def __init__(self, *replies, greeting=frame({"applicationType": "gecko", "marionetteProtocol": 3}), chunk=None):
        self.replies, self.greeting, self.chunk = replies, greeting, chunk
        self.received = []
        self.release = threading.Event()
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.listener.settimeout(5)
        self.port = self.listener.getsockname()[1]
        self.thread = threading.Thread(target=self.serve, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.release.set()
        self.thread.join(5)
        self.listener.close()

    def serve(self):
        with self.listener.accept()[0] as conn, conn.makefile("rb") as reader:
            conn.settimeout(5)
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self.write(conn, self.greeting)
            for reply in self.replies:
                size = b""
                while (char := reader.read(1)) not in (b":", b""):
                    size += char
                if not size:
                    return
                self.received.append(json.loads(reader.read(int(size))))
                if reply is None:  # stay silent, but keep the connection open
                    self.release.wait(5)
                    return
                self.write(conn, reply)

    def write(self, conn, data):
        step = self.chunk or max(len(data), 1)
        for i in range(0, len(data), step):
            conn.sendall(data[i:i + step])
            if self.chunk:
                time.sleep(0.001)


class MarionetteTests(unittest.TestCase):
    def connect(self, server, timeout=5):
        client = core.Marionette(port=server.port, timeout=timeout)
        self.addCleanup(client.close)
        return client

    def test_commands_and_replies(self):
        thai = "วิดีโอ 🎬"
        for chunk in (None, 1, 3):
            with self.subTest(chunk=chunk), FakeServer(
                    frame([1, 1, None, {"value": thai}]), frame([1, 2, None, ["w1"]]), chunk=chunk) as server:
                client = self.connect(server)
                self.assertEqual(client.execute("return arguments[0]", thai, 1), thai)
                self.assertEqual(client.send("WebDriver:GetWindowHandles"), ["w1"])
                self.assertEqual(server.received, [
                    [0, 1, "WebDriver:ExecuteScript", {"script": "return arguments[0]", "args": [thai, 1]}],
                    [0, 2, "WebDriver:GetWindowHandles", {}]])

    def test_error_reply_keeps_the_connection_usable(self):
        error = {"error": "no such window", "message": "gone", "stacktrace": ""}
        with FakeServer(frame([1, 1, error, None]), frame([1, 2, None, {"value": 7}])) as server:
            client = self.connect(server)
            with self.assertRaisesRegex(core.MarionetteError, "no such window: gone"):
                client.execute("x")
            self.assertEqual(client.execute("y"), 7)

    def test_bad_greeting(self):
        for greeting in (frame({"marionetteProtocol": 2}), frame({}), frame([]), b"HTTP/1.1 400\r\n", b"9:{}", b""):
            with self.subTest(greeting), FakeServer(greeting=greeting) as server:
                with self.assertRaises(ConnectionError):
                    self.connect(server)

    def test_bad_reply(self):
        for name, reply in (
            ("wrong id", frame([1, 99, None, {}])),
            ("not a reply", frame([0, 1, None, {}])),
            ("wrong shape", frame({"value": 1})),
            ("not json", frame(b"{oops")),
            ("not utf-8", frame(b'"\xff\xfe"')),
            ("length is not a number", b"abc:{}"),
            ("negative length", b"-1:{}"),
            ("empty length", b":{}"),
            ("length too long", b"123456789:{}"),
            ("length over the limit", b"%d:{}" % (core.MAX_MESSAGE_BYTES + 1)),
            ("closed in the length", b"12"),
            ("closed in the body", b"50:[1,1,null,{}]"),
            ("closed without a reply", b""),
        ):
            with self.subTest(name), FakeServer(reply) as server:
                client = self.connect(server)
                with self.assertRaises(ConnectionError):
                    client.send("X")

    def test_timeout(self):
        with FakeServer(None) as server:
            client = self.connect(server)
            client.set_timeout(0.2)
            with self.assertRaises(TimeoutError):
                client.send("X")


SCRIPTS = {core.RESTORE_PREFS: "restore", core.TOR_STAGE: "stage", core.OPEN_MUTED_TAB: "tab", core.OPEN_MUTED_WINDOW: "window",
           core.STOP_MARIONETTE: "stop"}


class FastEvent(threading.Event):
    def wait(self, timeout=None):
        return self.is_set()


class FakeBrowser:
    """Stands in for Tor Browser's process, its control port and the Marionette client."""

    def __init__(self):
        self.running = self.port_open = False
        self.log = []      # what happened, in order
        self.tabs = []
        self.stages = []   # Tor stages to report before "connected"
        self.clients = []
        self.hooks = {}    # step name -> function called when that step runs

    def step(self, name):
        self.log.append(name)
        if name in self.hooks:
            return self.hooks[name]()

    def popen(self, args, **_):
        self.running = self.port_open = True
        self.args = args
        self.step("start")

    def exit(self):
        self.running = self.port_open = False

    def connect(self, *_, **__):
        if not self.port_open:
            raise ConnectionRefusedError
        client = FakeClient(self)
        self.clients.append(client)
        self.step("connect")
        return client


class FakeClient:
    def __init__(self, browser):
        self.browser = browser
        self.closed = False

    def check(self):
        if self.closed or not self.browser.port_open or self is not self.browser.clients[-1]:
            raise ConnectionResetError

    def set_timeout(self, seconds):
        pass

    def send(self, command, **params):
        self.check()
        self.browser.step(command.partition(":")[2])
        return ["window"] if command == "WebDriver:GetWindowHandles" else {"value": None}

    def execute(self, script, *args):
        self.check()
        name = SCRIPTS[script]
        result = self.browser.step(name)
        self.check()
        if result is not None:
            return result
        if name == "stage":
            return self.browser.stages.pop(0) if self.browser.stages else ""
        if name == "tab":
            self.browser.tabs.append(args)
        return True

    def close(self):
        self.closed = True


class TorSessionTests(unittest.TestCase):
    EXE = r"C:\Tor Browser\Browser\firefox.exe"
    URLS = ["https://youtu.be/1", "https://youtu.be/2", "https://youtu.be/3"]

    def setUp(self):
        self.browser = FakeBrowser()
        for target, name, fake in (
            (core, "Marionette", self.browser.connect),
            (core, "is_running", lambda exe: self.browser.running),
            (core, "_port_is_open", lambda: self.browser.port_open),
            (core.subprocess, "Popen", self.browser.popen),
        ):
            patcher = mock.patch.object(target, name, fake)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.session = core.TorSession()
        self.cancel = FastEvent()
        self.reports = []

    def open(self, urls=None):
        self.session.open_muted(self.EXE, urls or self.URLS, self.reports.append, self.cancel)

    def assert_disconnected(self):
        self.assertIsNone(self.session._client)
        self.assertTrue(all(client.closed for client in self.browser.clients))

    def test_restores_preferences_before_opening_tabs(self):
        self.browser.stages = ["Loading", "Start", "Bootstrapping"]
        self.open()
        log = self.browser.log
        self.assertEqual(self.browser.args, [self.EXE, "--marionette", "--remote-allow-system-access"])
        self.assertEqual(self.browser.tabs, [(url, i == 0) for i, url in enumerate(self.URLS)])
        self.assertLess(log.index("restore"), log.index("stage"))
        self.assertLess(max(i for i, step in enumerate(log) if step == "stage"), log.index("tab"))

    def test_separate_windows(self):
        windows = []
        self.browser.hooks["window"] = lambda: windows.append(1)
        self.session.open_muted(self.EXE, self.URLS, self.reports.append, self.cancel, separate_windows=True)
        self.assertEqual((len(windows), self.browser.tabs), (3, []))
        self.browser.hooks["window"] = lambda: False
        with self.assertRaises(core.UserError):
            self.session.open_muted(self.EXE, self.URLS, self.reports.append, self.cancel, separate_windows=True)

    def test_connection_is_reused(self):
        self.open()
        self.open()
        self.assertEqual([self.browser.log.count(s) for s in ("start", "connect", "restore", "tab")], [1, 1, 1, 6])

    def test_cancel_during_startup_still_restores_preferences(self):
        for step in ("start", "connect", "NewSession"):
            with self.subTest(step):
                self.setUp()
                self.browser.hooks[step] = self.cancel.set
                with self.assertRaises(core.Cancelled):
                    self.open()
                self.assertIn("restore", self.browser.log)
                self.assertEqual(self.browser.tabs, [])

    def test_cancel_while_waiting_for_tor(self):
        self.browser.stages = ["Start"] * 5
        self.browser.hooks["stage"] = self.cancel.set
        with self.assertRaises(core.Cancelled):
            self.open()
        self.assertEqual(self.browser.tabs, [])

    def test_cancel_between_tabs(self):
        self.browser.hooks["tab"] = lambda: self.cancel.set() if len(self.browser.tabs) == 1 else None
        with self.assertRaises(core.Cancelled):
            self.open()
        self.assertEqual([url for url, _ in self.browser.tabs], self.URLS[:2])

    def test_refuses_to_start(self):
        for name, running, port_open in (("already running", True, False), ("already running, port open", True, True),
                                         ("port taken", False, True)):
            with self.subTest(name):
                self.browser.running, self.browser.port_open = running, port_open
                with self.assertRaises(core.UserError):
                    self.open()
                self.assertEqual(self.browser.log, [])

    def test_stops_when_a_tab_cannot_be_muted(self):
        self.browser.hooks["tab"] = lambda: False
        with self.assertRaises(core.UserError):
            self.open()
        self.assertEqual(self.browser.log.count("tab"), 1)

    def test_refused_command_is_a_user_error(self):
        def refuse():
            raise core.MarionetteError("javascript error: x")
        self.browser.hooks["stage"] = refuse
        with self.assertRaisesRegex(core.UserError, "javascript error: x"):
            self.open()
        self.assertIsNotNone(self.session._client, "one refused command must not drop the connection")

    def test_browser_that_cannot_start_is_reported(self):
        with mock.patch.object(core.subprocess, "Popen", side_effect=PermissionError("blocked")):
            with self.assertRaisesRegex(core.UserError, "blocked"):
                self.open()

    def test_close_reports_a_port_left_open(self):
        self.open()
        with mock.patch.object(self.session, "_execute", side_effect=TimeoutError):
            self.assertFalse(self.session.close())
        self.assert_disconnected()

    def test_lost_connection_then_reconnects(self):
        def drop():
            raise ConnectionResetError
        for name, lose, starts in (("connection dropped", drop, 1), ("browser closed", None, 2)):
            with self.subTest(name):
                self.setUp()
                self.browser.hooks["tab"] = lose or self.browser.exit
                with self.assertRaises(core.UserError):
                    self.open()
                self.assert_disconnected()
                self.browser.hooks.clear()
                self.open()
                self.assertEqual(len(self.browser.tabs), 3)
                self.assertEqual(self.browser.log.count("start"), starts)
                self.assertEqual(self.browser.log.count("connect"), 2)
                self.assertEqual(self.browser.log.count("restore"), 2)

    def test_close_stops_marionette(self):
        self.open()
        self.session.close()
        self.assertEqual(self.browser.log[-2:], ["stop", "DeleteSession"])
        self.assertEqual(self.browser.log.count("connect"), 1)
        self.assert_disconnected()

    def test_close_reconnects_to_stop_marionette(self):
        self.open()
        self.session._disconnect()
        self.session.close()
        self.assertEqual(self.browser.log.count("stop"), 1)
        self.assert_disconnected()

    def test_close_without_a_usable_browser(self):
        self.session.close()  # nothing was ever started
        self.assertEqual(self.browser.log, [])
        for name, running in (("browser exited", False), ("port gone", True)):
            with self.subTest(name):
                self.setUp()
                self.open()
                self.browser.running, self.browser.port_open = running, False
                self.session.close()
                self.assertNotIn("stop", self.browser.log)
                self.assert_disconnected()


if __name__ == "__main__":
    unittest.main()
