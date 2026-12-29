"""Plays YouTube videos in the user's own Chrome through YouTube's official embedded player.

Chrome has no switch for "open this page muted", but the embedded player does. It only works inside
a web page, so a tiny server on this computer hands Chrome one page per video.
"""
import subprocess
import threading
import winreg
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

from ytseeyou_core import UserError, video_id, start_seconds

# What a screen does when its video ends.
STOP, REPEAT, NEXT = "stop", "repeat", "next"

# The page places its own window: a grid that fills the screen, overlapping evenly once the cells
# get smaller than a window can be. In an ordinary tab Chrome ignores the resize and move calls.
PAGE = """<!doctype html>
<html lang="th"><meta charset="utf-8"><title>YTSeeYou %(number)d</title>
<style>html, body, iframe { margin: 0; width: 100%%; height: 100%%; border: 0; display: block; background: #000 }</style>
<iframe src="https://www.youtube.com/embed/%(video)s?autoplay=%(autoplay)d&amp;mute=1&amp;start=%(start)d%(loop)s" allowfullscreen
  allow="autoplay; fullscreen; encrypted-media; picture-in-picture; clipboard-write; web-share"
  referrerpolicy="strict-origin-when-cross-origin"></iframe>
<script>
const index = %(number)d - 1, count = %(count)d;
const columns = Math.ceil(Math.sqrt(count)), rows = Math.ceil(count / columns);
const width = Math.max(Math.floor(screen.availWidth / columns), 500);
const height = Math.max(Math.floor(screen.availHeight / rows), 340);
const place = (cell, cells, start, room) => start + (cells > 1 ? Math.round(cell * room / (cells - 1)) : 0);
resizeTo(width, height);
moveTo(place(index %% columns, columns, screen.availLeft, screen.availWidth - width),
       place(Math.floor(index / columns), rows, screen.availTop, screen.availHeight - height));
</script></html>"""


def render_page(query):
    """Return the page for a query string made by page_query, or None if it is not a valid one."""
    fields = {name: values[0] for name, values in parse_qs(query).items()}
    video = video_id("https://youtu.be/" + fields.get("v", ""))
    numbers = [fields.get(name, "") for name in ("start", "number", "count")]
    if not video or not all(n.isascii() and n.isdecimal() and len(n) < 7 for n in numbers):
        return None
    start, number, count = map(int, numbers)
    if not 1 <= number <= count:
        return None
    playlist = [video_id("https://youtu.be/" + v) for v in fields["loop"].split(",")] if "loop" in fields else []
    if not all(playlist):
        return None
    # The player only loops a playlist, and starts with its first video rather than the one in the address.
    loop = "&amp;loop=1&amp;playlist=" + ",".join(playlist) if playlist else ""
    return PAGE % {"video": video, "autoplay": "autoplay" in fields, "start": start, "loop": loop,
                   "number": number, "count": count}


def page_query(urls, index, at_end=STOP, autoplay=True):
    """Describe the page for urls[index]. With NEXT it goes on through the other links and around again."""
    fields = {"v": video_id(urls[index]), "start": start_seconds(urls[index]),
              "number": index + 1, "count": len(urls)}
    if autoplay:
        fields["autoplay"] = 1
    if at_end != STOP:
        playlist = urls[index:] + urls[:index] if at_end == NEXT else [urls[index]]
        fields["loop"] = ",".join(map(video_id, playlist))
    return urlencode(fields)


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        page = render_page(urlsplit(self.path).query)
        body = (page or "").encode()
        self.send_response(200 if page else 404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass  # There is no console to write to.


def find_chrome():
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            exe = winreg.QueryValue(hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe")
        except OSError:
            continue
        if Path(exe.strip('"')).is_file():
            return exe.strip('"')
    return ""


class ChromePlayer:
    def __init__(self, extra_args=()):
        self._extra_args = list(extra_args)
        self._server = None

    def open_muted(self, urls, separate_windows, at_end=STOP, autoplay=True):
        """Open each video once, muted, in its own window or in tabs of one new window."""
        for url in urls:
            if not video_id(url):
                raise UserError("ลิงก์นี้ไม่ใช่ลิงก์ของวิดีโอ จึงเปิดใน Chrome ไม่ได้:\n" + url)
        chrome = find_chrome()
        if not chrome:
            raise UserError("ไม่พบ Google Chrome ในเครื่องนี้")
        if self._server is None:
            self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
            threading.Thread(target=self._server.serve_forever, daemon=True).start()

        base = f"http://127.0.0.1:{self._server.server_port}/?"
        pages = [base + page_query(urls, i, at_end, autoplay) for i in range(len(urls))]
        commands = [["--app=" + page] for page in pages] if separate_windows else [["--new-window", *pages]]
        try:
            for command in commands:
                subprocess.Popen([chrome, *self._extra_args, *command])
        except OSError as e:
            raise UserError(f"เปิด Chrome ไม่ได้\n\n{e}") from e
