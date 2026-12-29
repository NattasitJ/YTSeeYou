"""Opens YouTube links in muted Tor Browser tabs or windows. No window code here; see YTSeeYou.pyw."""
import ctypes
import json
import os
import re
import socket
import string
import subprocess
import time
from ctypes import wintypes
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

PORT = 2828  # Marionette's fixed default port
MAX_MESSAGE_BYTES = 16 * 1024 * 1024
START_TIMEOUT = 90
EXIT_GRACE = 60  # installing an update at startup closes the browser for a while
CLOSE_TIMEOUT = 20
TOR_TIMEOUT = 5 * 60


class UserError(Exception):
    """An error whose message is written for the user and can be shown as is."""


class Cancelled(Exception):
    pass


# ---------------------------------------------------------------- YouTube links

YOUTUBE_HOSTS = ("youtube.com", "youtube-nocookie.com", "youtu.be")


def normalize_url(text):
    """Return the link as https, or None if it is not a YouTube link. "https://" may be omitted."""
    text = text.strip()
    if not text or re.search(r"[\s\x00-\x1f\\]", text):
        return None
    if not re.match(r"[a-zA-Z][a-zA-Z0-9+.-]*:(//|[^0-9])", text):
        text = "https://" + text
    try:
        parts = urlsplit(text)
        host, port = (parts.hostname or "").lower(), parts.port
    except ValueError:
        return None
    default_port = {"https": 443, "http": 80}.get(parts.scheme)
    if default_port is None or port not in (None, default_port) or "@" in parts.netloc:
        return None
    if not re.fullmatch(r"[a-z0-9.-]+", host):
        return None
    if not any(host == h or host.endswith("." + h) for h in YOUTUBE_HOSTS):
        return None
    return parts._replace(scheme="https", netloc=host).geturl()


def video_id(url):
    """Return the id of the video a normalized link points to, or None for channels, playlists and so on."""
    parts = urlsplit(url)
    if parts.hostname == "youtu.be":
        found = parts.path[1:].rstrip("/")
    elif match := re.fullmatch(r"/(?:shorts|live|embed|v)/([^/]+)/?", parts.path):
        found = match[1]
    elif parts.path.rstrip("/") == "/watch":
        found = parse_qs(parts.query).get("v", [""])[0]
    else:
        return None
    return found if re.fullmatch(r"[A-Za-z0-9_-]{11}", found) else None


def start_seconds(url):
    """Return the start time in a link such as ...&t=90, t=90s or t=1h2m3s, or 0."""
    query = parse_qs(urlsplit(url).query)
    text = (query.get("t") or query.get("start") or [""])[0]
    match = re.fullmatch(r"(?:([0-9]{1,2})h)?(?:([0-9]{1,3})m)?(?:([0-9]{1,5})s?)?", text)
    hours, minutes, seconds = (int(n or 0) for n in match.groups()) if match else (0, 0, 0)
    return hours * 3600 + minutes * 60 + seconds


def parse_links(text):
    """Read one link per line, ignoring blank lines. A video listed more than once is kept once."""
    links = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        url = normalize_url(line)
        if url is None:
            raise UserError("ลิงก์นี้ไม่ใช่ลิงก์ YouTube ที่ถูกต้อง:\n" + line.strip())
        links.setdefault(video_id(url) or url, url)
    if not links:
        raise UserError("กรุณาใส่ URL ของวิดีโอ YouTube")
    return list(links.values())


# ------------------------------------------------------- the installed Tor Browser


def is_tor_browser(exe):
    """True only for Tor Browser's firefox.exe, so ordinary Firefox is never used by mistake."""
    exe = Path(exe or "")
    return exe.name.lower() == "firefox.exe" and exe.is_file() and (exe.parent / "TorBrowser").is_dir()


def find_tor_browser():
    home = Path.home()
    roots = [home / "Desktop", home / "Downloads"]
    roots += [Path(os.environ[v]) for v in
              ("OneDrive", "LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)") if os.environ.get(v)]
    if os.environ.get("OneDrive"):
        roots.append(Path(os.environ["OneDrive"]) / "Desktop")
    fixed_drive = 3
    roots += [Path(d + ":\\") for d in string.ascii_uppercase
              if ctypes.windll.kernel32.GetDriveTypeW(d + ":\\") == fixed_drive]
    for root in roots:
        exe = root / "Tor Browser" / "Browser" / "firefox.exe"
        if is_tor_browser(exe):
            return str(exe)
    return ""


_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
_kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
_kernel32.QueryFullProcessImageNameW.argtypes = (
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
_kernel32.K32EnumProcesses.argtypes = (
    ctypes.POINTER(wintypes.DWORD), wintypes.DWORD, ctypes.POINTER(wintypes.DWORD))


def is_running(exe):
    """True if a process was started from exactly this file."""
    pids = (wintypes.DWORD * 16384)()
    used = wintypes.DWORD()
    if not _kernel32.K32EnumProcesses(pids, ctypes.sizeof(pids), ctypes.byref(used)):
        raise ctypes.WinError(ctypes.get_last_error())
    wanted = os.path.normcase(os.path.realpath(exe))
    path = ctypes.create_unicode_buffer(32768)
    query_limited_information = 0x1000
    for pid in pids[:used.value // ctypes.sizeof(wintypes.DWORD)]:
        handle = _kernel32.OpenProcess(query_limited_information, False, pid)
        if not handle:
            continue
        try:
            size = wintypes.DWORD(len(path))
            if (_kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size))
                    and os.path.normcase(path.value) == wanted):
                return True
        finally:
            _kernel32.CloseHandle(handle)
    return False


# ------------------------------------------------------------------- Marionette


class MarionetteError(Exception):
    """The browser refused a command."""


class Marionette:
    """Minimal client for Firefox's built-in control protocol: "length:json" messages over local TCP."""

    def __init__(self, port=PORT, timeout=60, connect_timeout=1):
        self._last_id = 0
        self._sock = socket.create_connection(("127.0.0.1", port), connect_timeout)
        try:
            self._sock.settimeout(timeout)
            self._file = self._sock.makefile("rb")
            hello = self._read()
            if not isinstance(hello, dict) or hello.get("marionetteProtocol") != 3:
                raise ConnectionError("unexpected greeting on the Marionette port")
        except BaseException:
            self.close()
            raise

    def set_timeout(self, seconds):
        self._sock.settimeout(seconds)

    def send(self, command, **params):
        self._last_id += 1
        body = json.dumps([0, self._last_id, command, params]).encode()
        self._sock.sendall(b"%d:%s" % (len(body), body))
        reply = self._read()
        if not isinstance(reply, list) or len(reply) != 4 or reply[:2] != [1, self._last_id]:
            raise ConnectionError("unexpected reply from Marionette")
        if reply[2]:
            raise MarionetteError(f"{reply[2].get('error')}: {reply[2].get('message')}")
        return reply[3]

    def execute(self, script, *args):
        return self.send("WebDriver:ExecuteScript", script=script, args=list(args))["value"]

    def _read(self):
        digits = b""
        while (char := self._file.read(1)) != b":":
            if not char:
                raise ConnectionError("the browser closed the connection")
            digits += char
            if not char.isdigit() or len(digits) > 8:
                raise ConnectionError("malformed Marionette message")
        if not digits or int(digits) > MAX_MESSAGE_BYTES:
            raise ConnectionError("malformed Marionette message")
        body = self._file.read(int(digits))
        if len(body) < int(digits):
            raise ConnectionError("the browser closed the connection")
        try:
            return json.loads(body)
        except ValueError as e:
            raise ConnectionError("malformed Marionette message") from e

    def close(self):
        if hasattr(self, "_file"):
            self._file.close()
        self._sock.close()


# --------------------------------------------------------- scripts run in the browser

# Marionette changes some preferences for test runs, including switching off automatic updates.
# Put them back right away, since they would otherwise stay in the user's profile, and keep
# later starts from applying them. The variable would reopen the control port after a restart.
RESTORE_PREFS = """
const { RecommendedPreferences } = ChromeUtils.importESModule(
    'chrome://remote/content/shared/RecommendedPreferences.sys.mjs');
if (RecommendedPreferences.isInitialized) RecommendedPreferences.restoreAllPreferences();
Services.prefs.clearUserPref('remote.prefs.recommended.applied');
Services.prefs.setBoolPref('remote.prefs.recommended', false);
Services.env.set('MOZ_MARIONETTE', '');
Services.prefs.savePrefFile(null);
return true;"""

# Returns '' once Tor is connected, otherwise the name of the current stage.
TOR_STAGE = """
let module;
try { module = ChromeUtils.importESModule('moz-src:///toolkit/modules/TorConnect.sys.mjs'); }
catch (e) { module = ChromeUtils.importESModule('resource://gre/modules/TorConnect.sys.mjs'); }
const { TorConnect } = module;
return TorConnect.shouldShowTorConnect ? String(TorConnect.stageName || 'Unknown') : '';"""

# The tab is muted while still blank, so the video can never make a sound first.
_ADD_MUTED_TAB = """
function addMutedTab(win, url) {
    const tab = win.gBrowser.addTab('about:blank', {
        triggeringPrincipal: Services.scriptSecurityManager.getSystemPrincipal(),
        inBackground: true,
    });
    const browser = tab.linkedBrowser;
    if (!browser.audioMuted) tab.toggleMuteAudio();
    if (!browser.audioMuted) { win.gBrowser.removeTab(tab); return null; }
    browser.loadURI(Services.io.newURI(url), {
        triggeringPrincipal: Services.scriptSecurityManager.createNullPrincipal({}),
    });
    return tab;
}
const recent = Services.wm.getMostRecentWindow('navigator:browser');
"""

OPEN_MUTED_TAB = _ADD_MUTED_TAB + """
const [url, select] = arguments;
const tab = addMutedTab(recent, url);
if (tab && select) recent.gBrowser.selectedTab = tab;
return !!tab;"""

# Opens window number `index` of `count`, laid out as a grid that fills the screen.
# With many windows the cells get smaller than a window can be, so the windows overlap evenly instead.
OPEN_MUTED_WINDOW = _ADD_MUTED_TAB + """
const [url, index, count] = arguments;
const { availLeft, availTop, availWidth, availHeight } = recent.screen;
return (async () => {
    const win = recent.OpenBrowserWindow();
    await new Promise(resolve => {
        const topic = 'browser-delayed-startup-finished';
        Services.obs.addObserver(function ready(subject) {
            if (subject !== win) return;
            Services.obs.removeObserver(ready, topic);
            resolve();
        }, topic);
    });
    const startPage = win.gBrowser.selectedTab;
    const tab = addMutedTab(win, url);
    if (!tab) { win.close(); return false; }
    win.gBrowser.selectedTab = tab;
    win.gBrowser.removeTab(startPage);

    const columns = Math.ceil(Math.sqrt(count)), rows = Math.ceil(count / columns);
    win.resizeTo(Math.max(Math.floor(availWidth / columns), 500), Math.max(Math.floor(availHeight / rows), 400));
    const place = (cell, cells, start, room) => start + (cells > 1 ? Math.round(cell * room / (cells - 1)) : 0);
    win.moveTo(place(index % columns, columns, availLeft, availWidth - win.outerWidth),
               place(Math.floor(index / columns), rows, availTop, availHeight - win.outerHeight));
    return true;
})();"""

# Delayed, because the session has to be ended before the server stops.
STOP_MARIONETTE = """
const { Marionette } = ChromeUtils.importESModule(
    'chrome://remote/content/components/Marionette.sys.mjs');
Services.wm.getMostRecentWindow('navigator:browser').setTimeout(() => Marionette.uninit(), 500);
return true;"""


class TorSession:
    """Starts Tor Browser and opens muted videos in it. Blocking; use from one thread at a time."""

    def __init__(self):
        self._client = None
        self._started_exe = None

    def open_muted(self, exe, urls, report, cancel, separate_windows=False):
        """Open every link in its own muted tab or window.

        report(text) shows progress; cancel is a threading.Event.
        """
        try:
            self._ensure_connected(exe, report)
            self._check(cancel)
            self._wait_for_tor(report, cancel)
            for i, url in enumerate(urls):
                self._check(cancel)
                report(f"กำลังเปิดจอที่ {i + 1}/{len(urls)} ...")
                if separate_windows:
                    muted = self._execute(OPEN_MUTED_WINDOW, url, i, len(urls))
                else:
                    muted = self._execute(OPEN_MUTED_TAB, url, i == 0)
                if muted is not True:
                    raise UserError("ปิดเสียงไม่สำเร็จ จึงหยุดเปิดวิดีโอ")
                if i < len(urls) - 1:
                    cancel.wait(0.5)
        except OSError as e:
            self._disconnect()
            raise UserError("การเชื่อมต่อกับ Tor Browser หลุด (อาจถูกปิดไปแล้ว) กรุณาลองใหม่") from e
        except MarionetteError as e:
            raise UserError(f"Tor Browser ไม่ยอมรับคำสั่ง อาจเป็นเพราะเวอร์ชันเปลี่ยนไป\n\n{e}") from e

    def close(self):
        """Close the control port so nothing else can use it. Tor Browser and its tabs stay open.

        Returns False if the port may still be open, which lasts until Tor Browser exits.
        """
        try:
            if self._started_exe is None or not is_running(self._started_exe):
                return True
            if self._client is None:
                self._connect(CLOSE_TIMEOUT)
            self._client.set_timeout(CLOSE_TIMEOUT)
            self._execute(STOP_MARIONETTE)
            self._client.send("WebDriver:DeleteSession")
            return True
        except (OSError, MarionetteError, UserError):
            return not is_running(self._started_exe)
        finally:
            self._disconnect()

    # Deliberately not cancellable: once the browser has started, its preferences must be restored.
    def _ensure_connected(self, exe, report):
        running = is_running(exe)
        started_here = self._started_exe == exe
        if self._client and running and started_here:
            return
        self._disconnect()

        port_open = _port_is_open()
        if running and not (started_here and port_open):
            raise UserError("Tor Browser เปิดอยู่แล้ว กรุณาปิดก่อน แล้วกดเปิดใหม่อีกครั้ง\n"
                            "(โปรแกรมปิดเสียงได้เฉพาะ Tor Browser ที่เปิดจากโปรแกรมนี้)")
        if not running:
            if port_open:
                raise UserError(f"พอร์ต {PORT} ถูกโปรแกรมอื่นใช้อยู่ กรุณาปิดโปรแกรมนั้นก่อน")
            report("กำลังเปิด Tor Browser ...")
            try:
                subprocess.Popen([exe, "--marionette", "--remote-allow-system-access"], cwd=os.path.dirname(exe))
            except OSError as e:
                raise UserError(f"เปิด Tor Browser ไม่ได้\n\n{e}") from e
            self._started_exe = exe

        started = time.monotonic()
        while not _port_is_open():
            waited = time.monotonic() - started
            if waited > START_TIMEOUT or (waited > EXIT_GRACE and not is_running(exe)):
                raise UserError("Tor Browser ไม่ตอบสนอง กรุณาปิด Tor Browser แล้วลองใหม่")
            time.sleep(0.3)
        self._connect(timeout=60)

    # One session is kept for as long as we are connected: starting another one would wait for the
    # current tab to finish loading. The browser ends the session itself when the connection closes.
    def _connect(self, timeout):
        self._client = Marionette(timeout=timeout)
        try:
            self._client.send("WebDriver:NewSession", unhandledPromptBehavior="ignore")
            self._select_any_window()
            self._client.execute(RESTORE_PREFS)
        except BaseException:
            self._disconnect()
            raise

    def _execute(self, script, *args):
        self._select_any_window()
        return self._client.execute(script, *args)

    def _select_any_window(self):
        """The window used last time may have been closed, so pick one that exists now."""
        reply = self._client.send("WebDriver:GetWindowHandles")
        handles = reply["value"] if isinstance(reply, dict) else reply
        if not handles:
            raise UserError("ไม่พบหน้าต่างของ Tor Browser กรุณาปิด Tor Browser แล้วลองใหม่")
        self._client.send("WebDriver:SwitchToWindow", handle=handles[0], focus=False)
        self._client.send("Marionette:SetContext", value="chrome")

    def _wait_for_tor(self, report, cancel):
        deadline = time.monotonic() + TOR_TIMEOUT
        while stage := self._execute(TOR_STAGE):
            if time.monotonic() > deadline:
                raise UserError("เชื่อมต่อเครือข่าย Tor ไม่สำเร็จภายใน 5 นาที")
            report("กำลังเชื่อมต่อเครือข่าย Tor ..." if stage in ("Bootstrapping", "Loading")
                   else "กรุณากดปุ่ม Connect ในหน้าต่าง Tor Browser")
            cancel.wait(1)
            self._check(cancel)

    def _disconnect(self):
        if self._client:
            self._client.close()
        self._client = None

    @staticmethod
    def _check(cancel):
        if cancel.is_set():
            raise Cancelled


def _port_is_open():
    try:
        socket.create_connection(("127.0.0.1", PORT), 0.3).close()
        return True
    except OSError:
        return False
